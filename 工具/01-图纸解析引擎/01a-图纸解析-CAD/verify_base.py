#!/usr/bin/env python3
"""
verify_base.py — 图纸解析验证引擎

两层验证架构：
  Layer 1 (规则层) : 轻量、确定、零API成本
  Layer 2 (LLM层) : 语义层验证，需配置 LLM 客户端

验证—修复闭环：
  extract → verify(L1) → pass? → output
                        │ fail
                  auto_fix (调参重试)
                        │ layer1 fail
                  llm_verify(L2) → suggest_fix
                        │
                  apply_fix → verify(L1) → pass? → output
                        │ still fail
                  flag "需人工复核"

调用示例：
  from verify_base import Verifier
  v = Verifier(project_name="xxx")
  report = v.full_check(entities, metadata={"pipeline": "v3", "files": [...]})
  if not report.passed:
      fixes = v.auto_fix(report)
      ...
"""

import os, re, sys
from collections import defaultdict, Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple
from enum import Enum
from pathlib import Path


# ════════════════════════════════════════════════════════════════
# 实体分类（供 full_check 使用：texts → 带 category 的 entities）
# ════════════════════════════════════════════════════════════════

# ── 2026-10-24 重构说明 ──────────────────────────────────────
# 实测问题（fl1.dwg，2661 实体）：
#   1. OTHER 占比 42%：主因是天正/浩辰外部参照图层名形如
#      "AD04+01$0$PUB_TEXT"，未剥离 $0$ 前缀，且通用文字层无对应键
#   2. 修订标记层被误判为图纸构件：
#      "内装提资包管墙圈注20250319"(29条)、"根据室内设计图修改墙体与功能"(8条)、
#      "根据厨房设计调整墙体修改20260702"(8条) 因含"墙"字被判为 MATERIAL
#      —— 把修改意见当成墙体数据流给下游，比 OTHER 更危险
#   3. 缺少通用的文字/几何兜底类别
# 修复后实测：OTHER 42.0% → 5.4%，修订层误判清零

# 修订标记层：变更留痕，不是图面内容，优先级最高
REVISION_LAYER_PAT = re.compile(
    r'修改|圈注|提资|意见|变更|修订|订正|联系单|补充图|会签|洽商|签证'
)
# 外部参照前缀：AD04+01$0$PUB_TEXT → PUB_TEXT（支持多层嵌套）
XREF_PREFIX_PAT = re.compile(r'^.*?\$0?\$')
# 通用文字层关键词（版面文字、无专业含义）
TEXT_GENERAL_KEYS = ('pub_text', 'pubtext', 'text', 'txt', '文字', 'general')

LAYER_MAP = {
    'tk-': 'EXCLUDE', 'title_block': 'EXCLUDE', 'border': 'EXCLUDE',
    '图框': 'EXCLUDE', '图签': 'EXCLUDE', '标题栏': 'EXCLUDE', '审核栏': 'EXCLUDE',
    '会签栏': 'EXCLUDE', '图例': 'EXCLUDE', 'tuli': 'EXCLUDE',
    '说明': 'DESIGN_NOTE', 'com': 'DESIGN_NOTE', 'note': 'DESIGN_NOTE',
    'remark': 'DESIGN_NOTE', '注释': 'DESIGN_NOTE', '条件': 'DESIGN_NOTE',
    'dim': 'DIMENSION', '尺寸': 'DIMENSION', '标注': 'DIMENSION',
    '标高': 'ELEVATION', 'elev': 'ELEVATION',
    'axis': 'AXIS', '轴线': 'AXIS',
    '面积': 'AREA',
    # 防火类需排在“墙/板”之前（字典保序，此处位置即优先级）
    '防火': 'FIRE', '封堵': 'FIRE',
    '材料': 'MATERIAL', '做法': 'MATERIAL', '构造': 'MATERIAL',
    '门窗': 'MATERIAL', 'door': 'MATERIAL', 'window': 'MATERIAL',
    '墙': 'MATERIAL', 'wall': 'MATERIAL', '柱': 'MATERIAL',
    '梁': 'MATERIAL', '板': 'MATERIAL', '钢筋': 'MATERIAL', '配筋': 'MATERIAL',
    '家具': 'FURNITURE', 'furniture': 'FURNITURE',
    '设备': 'EQUIPMENT', 'equip': 'EQUIPMENT',
    '灯具': 'EQUIPMENT', '开关': 'EQUIPMENT', '插座': 'EQUIPMENT',
    '风机': 'EQUIPMENT', '空调': 'EQUIPMENT', '水泵': 'EQUIPMENT',
    '天花': 'FINISH', '吊顶': 'FINISH', '地面': 'FINISH', '墙面': 'FINISH',
    'elect': 'ELECTRICAL', '电气': 'ELECTRICAL', '照明': 'ELECTRICAL',
    '弱电': 'ELECTRICAL', '配电': 'ELECTRICAL',
    'plumb': 'PLUMBING', '给水': 'PLUMBING', '排水': 'PLUMBING',
    '消防': 'PLUMBING', '喷淋': 'PLUMBING',
    '暖通': 'HVAC', '通风': 'HVAC', '排烟': 'HVAC', '风管': 'HVAC',
    '索引': 'LABEL', '编号': 'LABEL', '代号': 'LABEL', '标记': 'LABEL',
    'edge': 'GEOMETRY',
}

_CONTENT_PATTERNS = [
    ('DIMENSION', re.compile(r'[\d.]+x[\d.]+|[Φφ∅%%][cC]?\d+')),
    ('DIMENSION', re.compile(r'^[\d.]{2,6}$')),
    ('DIMENSION', re.compile(r'[±≤≥]')),
    ('MATERIAL', re.compile(r'^[A-Z]\d{2,}')),
    ('MATERIAL', re.compile(r'^(?:路|屋|外|内|踢|棚|楼|漆|地防|池|花池)\s*\d*[A-Z]?')),
    ('ELEVATION', re.compile(r'[±]\d+\.\d{2,3}')),
    # 无图层来源（PDF/OCR）常见形态：数字序号开头的设计说明条目
    ('DESIGN_NOTE', re.compile(r'^\d+[.、．]')),
    ('DESIGN_NOTE', re.compile(r'总说明|设计说明')),
]


def classify_text(layer, text=''):
    """按图层名 + 文本内容分类实体（三处分类的唯一真源）

    [2026-10-24 重构] 判定顺序：
      1. 修订标记层 → REVISION（最高优先：变更留痕不得当作构件数据）
      2. 剥离外部参照前缀 AD04+01$0$ → PUB_TEXT
      3. LAYER_MAP 关键词匹配
      4. 通用文字层 → TEXT_GENERAL
      5. 无名层（0 / 纯数字）→ TEXT_GENERAL
      6. 文本内容模式兜底
      7. OTHER
    """
    raw = (layer or '').strip()

    # ① 修订标记层单独归类（必须在构件关键词之前判，否则"修改墙体"会被当成墙）
    if raw and REVISION_LAYER_PAT.search(raw):
        return 'REVISION'

    # ② 剥离天正/浩辰外部参照前缀
    ln = XREF_PREFIX_PAT.sub('', raw).lower().strip()

    # ③ 图框/图签层（"TK" / "TK-MEMO" / "TK-TEXT" 等，实测常被漏掉）
    if ln == 'tk' or ln.startswith(('tk-', 'tk_')):
        return 'EXCLUDE'

    # ④ 图层映射
    for key, cat in LAYER_MAP.items():
        if key in ln:
            return cat

    # ⑤ 未还原的纯数字图层（DXF 图层句柄）——如实标记，不当成"通用文字"掩盖
    #    这是上游图层信息缺失的信号，必须暴露而不是洗白
    if ln.isdigit():
        return 'UNKNOWN_LAYER'

    # ⑥ 通用文字层（版面文字，无专业归属）
    if any(g in ln for g in TEXT_GENERAL_KEYS):
        return 'TEXT_GENERAL'
    if ln in ('', 'defpoints'):
        return 'TEXT_GENERAL'

    # ⑤ 文本内容兜底
    if text:
        for cat, pat in _CONTENT_PATTERNS:
            if pat.search(text):
                return cat
    return 'OTHER'


def classify_entities(texts):
    """将解析引擎输出的 texts（含 bbox）转换为 verify_base 消费的 entities 格式

    输入: [{'text':..., 'layer':..., 'bbox':[x0,top,x1,bottom], 'conf_level':...}]
    输出: [{'text':..., 'x':..., 'y':..., 'category':..., 'layer':..., 'conf_level':...}]
    图框/图签等 EXCLUDE 类被过滤，不作为验证对象。
    """
    entities = []
    for t in texts or []:
        if not isinstance(t, dict):
            continue
        txt = t.get('text') or ''
        bbox = t.get('bbox') or [0, 0, 0, 0]
        if len(bbox) >= 4:
            x = (bbox[0] + bbox[2]) / 2.0
            y = (bbox[1] + bbox[3]) / 2.0
        else:
            x = y = 0.0
        cat = classify_text(t.get('layer', ''), txt)
        if cat == 'EXCLUDE':
            continue
        entities.append({
            'text': txt,
            'x': x,
            'y': y,
            'category': cat,
            'layer': t.get('layer', ''),
            'conf_level': t.get('conf_level', 'C1'),
        })
    return entities


# ════════════════════════════════════════════════════════════════
# 数据类型
# ════════════════════════════════════════════════════════════════

class Severity(Enum):
    ERROR   = "error"     # 必须修复，否则数据不可用
    WARNING = "warning"   # 建议修复，数据基本可用
    INFO    = "info"      # 仅供参考


@dataclass
class CheckItem:
    """一条验证结果"""
    check_name: str           # 验证项名称，如 "axis_continuity"
    category: str             # 分类，如 "dimension" / "table" / "coverage"
    severity: Severity
    passed: bool
    detail: str = ""          # 人类可读的描述
    evidence: List[str] = field(default_factory=list)  # 具体证据行
    fix_suggestion: str = ""  # 修复建议


@dataclass
class CheckReport:
    """一张图的完整验证报告"""
    paper_name: str
    pipeline: str                    # "v3" / "v4"
    items: List[CheckItem] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return all(i.passed for i in self.items if i.severity == Severity.ERROR)

    @property
    def errors(self) -> List[CheckItem]:
        return [i for i in self.items if i.severity == Severity.ERROR and not i.passed]

    @property
    def warnings(self) -> List[CheckItem]:
        return [i for i in self.items if i.severity == Severity.WARNING and not i.passed]

    @property
    def score(self) -> float:
        """质量评分 0~100"""
        if not self.items:
            return 100.0
        total = len(self.items)
        error_weight = 15   # 每个 ERROR 扣 15 分
        warn_weight  = 5    # 每个 WARNING 扣 5 分
        n_errors = len(self.errors)
        n_warns  = len(self.warnings)
        base = 100.0
        base -= n_errors * error_weight
        base -= n_warns * warn_weight
        return max(0.0, min(100.0, base))

    def summary_text(self) -> str:
        """单行摘要"""
        parts = [f"[{self.paper_name[:45]}] 评分: {self.score:.0f}/100"]
        if self.errors:
            parts.append(f"❌{len(self.errors)}个")
        if self.warnings:
            parts.append(f"⚠️{len(self.warnings)}个")
        parts.append(f"✅{sum(1 for i in self.items if i.passed)}/{len(self.items)}通过")
        return " ".join(parts)

    def full_report(self) -> str:
        lines = [f"## 验证报告: {self.paper_name}", f"管线: {self.pipeline}  评分: {self.score:.0f}/100\n"]
        for item in self.items:
            icon = "✅" if item.passed else ("❌" if item.severity == Severity.ERROR else "⚠️")
            lines.append(f"{icon} [{item.category}] {item.check_name}")
            lines.append(f"   {item.detail}")
            if item.evidence:
                for ev in item.evidence[:5]:
                    lines.append(f"   · {ev}")
            if not item.passed and item.fix_suggestion:
                lines.append(f"   修复建议: {item.fix_suggestion}")
            lines.append("")
        return "\n".join(lines)


@dataclass
class FixAction:
    """一次修复操作"""
    action_type: str          # "retry_encoding" / "adjust_threshold" / "reclassify" / "flag_manual"
    description: str
    params: Dict[str, Any] = field(default_factory=dict)
    expected_improvement: str = ""


# ════════════════════════════════════════════════════════════════
# 规则层验证器 (Layer 1)
# ════════════════════════════════════════════════════════════════

class RuleValidator:
    """Layer 1: 基于规则的确定性验证"""

    # ── 常用工程数值模式 ──
    AXIS_PATTERN     = re.compile(r'^[①②③④⑤⑥⑦⑧⑨⑩]|\d+$')
    ELEVATION_PATTERN = re.compile(r'[±+-]?\d+\.\d{3}')
    DIMENSION_PATTERN = re.compile(r'^\d{2,5}$')
    MATERIAL_CODE    = re.compile(r'^[A-Z]\d{2,}[A-Z]?\d*$')
    SPEC_CODE        = re.compile(r'^(GB|JGJ|GB/T|JG/T|DB|Q/)[\d-]+')
    CONTROL_CHARS    = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')

    def __init__(self):
        self.config = {
            "min_entities_per_dwg": 5,         # 每张图最少实体数
            "max_other_ratio": 0.30,           # OTHER 分类最多占比
            "min_rows_for_table": 3,           # 表格最少行数
            "min_cols_for_table": 2,           # 表格最少列数
            "max_control_char_ratio": 0.05,    # 控制字符最大占比
            "coord_range_meters": 1000,        # 坐标合理范围(米)
            "elevation_range": [-50, 500],     # 标高合理范围(米)
        }

    # ── 1. 文本完整性 ────────────────────────────────────────

    def check_text_quality(self, entities: List[Dict]) -> CheckItem:
        """检查提取的文本质量：控制字符、编码异常、空文本"""
        bad = 0
        evidence = []
        for e in entities:
            txt = e.get('text', '')
            if not txt or txt.strip() == '':
                bad += 1
                continue
            # 控制字符
            if self.CONTROL_CHARS.search(txt):
                bad += 1
                if len(evidence) < 3:
                    evidence.append(f"含控制字符: {repr(txt[:60])}")
                continue
            # 纯特殊字符/符号
            if re.match(r'^[%&*#@!?.,;:\s]+$', txt):
                bad += 1
                if len(evidence) < 3:
                    evidence.append(f"纯符号: {repr(txt)}")
        
        ratio = bad / max(len(entities), 1)
        passed = ratio <= self.config['max_control_char_ratio']
        sev = Severity.ERROR if ratio > 0.15 else (Severity.WARNING if ratio > self.config['max_control_char_ratio'] else Severity.INFO)
        
        return CheckItem(
            check_name="text_quality",
            category="integrity",
            severity=sev,
            passed=passed,
            detail=f"文本质量问题: {bad}/{len(entities)} 条异常 ({ratio*100:.1f}%)",
            evidence=evidence,
            fix_suggestion="尝试切换管线(如v3→v4)或更换编码(GB18030→UTF-8)" if passed is False else ""
        )

    # ── 2. 坐标合理性 ────────────────────────────────────────

    def check_coordinate_range(self, entities: List[Dict]) -> CheckItem:
        """坐标是否在合理范围内（防止坐标错乱导致聚类失败）"""
        coords = []
        for e in entities:
            try:
                x, y = float(e.get('x', 0)), float(e.get('y', 0))
                coords.append((x, y))
            except (ValueError, TypeError):
                continue
        if not coords:
            return CheckItem("coordinate_range", "integrity", Severity.ERROR, False,
                             "无坐标数据", fix_suggestion="检查提取参数")
        
        xs = [c[0] for c in coords]
        ys = [c[1] for c in coords]
        max_range = self.config['coord_range_meters'] * 1000  # 转mm
        
        # 检查是否坐标全为0（典型提取失败信号）
        all_zero = all(abs(x) < 1 and abs(y) < 1 for x, y in coords)
        if all_zero:
            return CheckItem("coordinate_range", "integrity", Severity.ERROR, False,
                             "所有坐标接近(0,0)，提取可能失败",
                             evidence=[f"共{len(coords)}个点"],
                             fix_suggestion="检查accoreconsole提取参数或换管线B(v4)")
        
        # 检查坐标范围是否异常
        x_range = max(xs) - min(xs)
        y_range = max(ys) - min(ys)
        if x_range > max_range or y_range > max_range:
            return CheckItem("coordinate_range", "integrity", Severity.WARNING, False,
                             f"坐标范围过大: x跨{x_range/1000:.0f}m, y跨{y_range/1000:.0f}m",
                             evidence=[f"x: {min(xs):.0f}~{max(xs):.0f}", f"y: {min(ys):.0f}~{max(ys):.0f}"])
        
        return CheckItem("coordinate_range", "integrity", Severity.INFO, True,
                         f"坐标范围正常: x跨{x_range:.0f}mm, y跨{y_range:.0f}mm")

    # ── 3. 分类覆盖度 ────────────────────────────────────────

    def check_category_coverage(self, entities: List[Dict], paper_name: str = "") -> CheckItem:
        """检查未分类占比和各专业类别分布合理性

        [2026-10-24] UNKNOWN_LAYER（图层句柄未还原/无名层）计入未分类，
        与 OTHER 分开计数，以便区分“映射表不够”与“上游丢了图层信息”。
        """
        cats = Counter(e.get('category', 'OTHER') for e in entities)
        total = len(entities)
        n_other = cats.get('OTHER', 0)
        n_unknown = cats.get('UNKNOWN_LAYER', 0)
        other_ratio = (n_other + n_unknown) / max(total, 1)
        
        # 从文件名和专业关键词判断是否应有某些类别
        name_lower = paper_name.lower()
        expected_cats = set()
        if any(k in name_lower for k in ['建施', '建筑', 'arch', '建']):
            expected_cats.update(['AXIS', 'DIMENSION', 'MATERIAL', 'ELEVATION'])
        if any(k in name_lower for k in ['结施', '结构', 'struct']):
            expected_cats.update(['AXIS', 'DIMENSION', 'MATERIAL'])
        if any(k in name_lower for k in ['电施', '电气', '照明', 'elect']):
            expected_cats.update(['ELECTRICAL', 'EQUIPMENT', 'LABEL'])
        if any(k in name_lower for k in ['水施', '给排水', '消防', 'plumb']):
            expected_cats.update(['PLUMBING', 'EQUIPMENT'])
        if any(k in name_lower for k in ['暖施', '暖通', '空调', 'hvac']):
            expected_cats.update(['HVAC', 'EQUIPMENT'])
        if any(k in name_lower for k in ['装修', '装', '室内', 'finish']):
            expected_cats.update(['FINISH', 'DIMENSION', 'MATERIAL'])
        
        evidence = []
        missing_expected = [c for c in expected_cats if c not in cats or cats[c] < 3]
        if missing_expected:
            evidence.append(f"预期的专业类别缺失或数据太少: {missing_expected}")
        
        # 没有说明文本
        if 'DESIGN_NOTE' not in cats and any(k in name_lower for k in ['说明', '设计', '总说明']):
            evidence.append("设计说明类图纸但未提取到说明文本")
        
        passed = other_ratio <= self.config['max_other_ratio']
        sev = Severity.ERROR if other_ratio > 0.50 else (Severity.WARNING if not passed else Severity.INFO)

        # [2026-10-24] 诊断建议区分两个成因：句柄未还原 vs 映射表未覆盖
        if passed:
            fix = ""
        elif n_unknown >= n_other:
            fix = ("图层名为纯数字（DXF 图层句柄未还原）占多数，属上游数据问题："
                   "检查 main.py cmd_dwg 中 go-cad 码页文本合并的句柄映射")
        else:
            fix = "检查图层映射表 LAYER_MAP，补充未覆盖的图层名"

        return CheckItem(
            check_name="category_coverage",
            category="coverage",
            severity=sev,
            passed=passed,
            detail=(f"未分类占比: {other_ratio*100:.1f}% "
                    f"(OTHER {n_other} + UNKNOWN_LAYER {n_unknown} / {total})"),
            evidence=evidence,
            fix_suggestion=fix
        )

    # ── 4. 轴线连续性 ────────────────────────────────────────

    def check_axis_continuity(self, entities: List[Dict]) -> CheckItem:
        """轴线编号是否连续（如 ①~⑩ 不应跳号）"""
        axis_texts = [e['text'] for e in entities if e.get('category') == 'AXIS' and e.get('text')]
        if len(axis_texts) < 3:
            return CheckItem("axis_continuity", "dimension", Severity.INFO, True,
                             f"轴线数据不足 ({len(axis_texts)}条)，跳过连续性检查")
        
        # 提取数字编号
        numbers = []
        for t in axis_texts:
            nums = re.findall(r'\d+', t)
            if nums:
                numbers.append(int(nums[0]))
        
        if len(numbers) < 3:
            return CheckItem("axis_continuity", "dimension", Severity.INFO, True,
                             f"数字轴线不足 ({len(numbers)}条)")
        
        numbers = sorted(set(numbers))
        expected = list(range(min(numbers), max(numbers) + 1))
        missing = [n for n in expected if n not in numbers]
        
        if missing:
            return CheckItem("axis_continuity", "dimension", Severity.WARNING, False,
                             f"轴线编号不连续，缺失: {missing}",
                             evidence=[f"现有: {numbers}", f"应有: {expected}"],
                             fix_suggestion="检查是否有多张图被合并，或图层过滤遗漏了部分轴线")
        
        return CheckItem("axis_continuity", "dimension", Severity.INFO, True,
                         f"轴线编号连续: {min(numbers)}~{max(numbers)}，共{len(numbers)}个")

    # ── 5. 表格有效性 ────────────────────────────────────────

    def check_table_validity(self, table: Optional[Dict]) -> CheckItem:
        """检查表格结构的合理性"""
        if not table:
            return CheckItem("table_validity", "table", Severity.INFO, True,
                             "无表格数据，跳过")
        
        n_rows = table.get('rows', 0)
        n_cols = table.get('cols', 0)
        header = table.get('header', [])
        data = table.get('data', [])
        
        issues = []
        
        # 行数检查
        if n_rows < self.config['min_rows_for_table']:
            issues.append(f"行数过少: {n_rows}")
        if n_cols < self.config['min_cols_for_table']:
            issues.append(f"列数过少: {n_cols}")
        
        # 表头有效性（表头不应全是空或纯数字）
        if header:
            empty_headers = sum(1 for h in header if not h or not h.strip())
            if empty_headers > n_cols / 2:
                issues.append(f"表头空列过多: {empty_headers}/{n_cols}")
        
        # 数据行列数一致性
        if data:
            inconsistent_rows = sum(1 for row in data if len(row) != n_cols)
            if inconsistent_rows > len(data) * 0.3:
                issues.append(f"列数不一致的行: {inconsistent_rows}/{len(data)}")
        
        # 表格太庞大（可能是误检）
        if n_rows > 50:
            issues.append(f"表格过大({n_rows}行)，可能为误检")
        
        passed = len(issues) == 0
        sev = Severity.WARNING if issues else Severity.INFO
        
        return CheckItem(
            check_name="table_validity",
            category="table",
            severity=sev,
            passed=passed,
            detail=f"表格 {n_rows}行×{n_cols}列" + (f" 问题: {'; '.join(issues)}" if issues else ""),
            fix_suggestion="调整坐标聚类的y_threshold参数" if not passed else ""
        )

    # ── 6. 标高数据合理性 ────────────────────────────────────

    def check_elevation_sanity(self, entities: List[Dict]) -> CheckItem:
        """检查标高值是否在合理范围内"""
        elevations = []
        for e in entities:
            if e.get('category') != 'ELEVATION':
                continue
            m = self.ELEVATION_PATTERN.search(e.get('text', ''))
            if m:
                try:
                    v = float(m.group().replace('±', ''))
                    elevations.append(v)
                except ValueError:
                    continue
        
        if len(elevations) < 2:
            return CheckItem("elevation_sanity", "dimension", Severity.INFO, True,
                             f"标高数据不足 ({len(elevations)}条)")
        
        min_e, max_e = min(elevations), max(elevations)
        lo, hi = self.config['elevation_range']
        out_of_range = [v for v in elevations if v < lo or v > hi]
        
        if out_of_range:
            return CheckItem("elevation_sanity", "dimension", Severity.WARNING, False,
                             f"标高值异常: {len(out_of_range)}个超出范围[{lo}, {hi}]m",
                             evidence=[f"范围: {min_e}~{max_e}", f"异常值例: {out_of_range[:5]}"],
                             fix_suggestion="检查提取是否混入了非标高文本，或单位转换问题")
        
        return CheckItem("elevation_sanity", "dimension", Severity.INFO, True,
                         f"标高值正常: {min_e}~{max_e}m, 共{len(elevations)}个")

    # ── 7. 尺寸链自治性 ──────────────────────────────────────

    def check_dimension_closure(self, entities: List[Dict]) -> CheckItem:
        """检查是否存在"总尺寸 = 分段尺寸之和"的闭合关系"""
        dims = []
        for e in entities:
            if e.get('category') != 'DIMENSION':
                continue
            # 提取数字尺寸
            nums = re.findall(r'\b(\d{3,5})\b', e.get('text', ''))
            dims.extend(int(n) for n in nums if 100 < int(n) < 20000)
        
        if len(dims) < 8:
            return CheckItem("dimension_closure", "dimension", Severity.INFO, True,
                             f"尺寸数据不足 ({len(dims)}条)")
        
        # 找可能的闭合关系：检查是否有两个小尺寸之和等于一个大尺寸
        dims = sorted(set(dims))
        closures_found = 0
        closure_evidence = []
        for i in range(len(dims)):
            for j in range(i+1, len(dims)):
                s = dims[i] + dims[j]
                # 允许 ±5 的误差（取整误差）
                if s in dims or any(abs(s - d) <= 5 for d in dims):
                    closures_found += 1
                    if len(closure_evidence) < 3:
                        closure_evidence.append(f"{dims[i]} + {dims[j]} = {s}")
        
        if closures_found == 0 and len(dims) >= 15:
            return CheckItem("dimension_closure", "dimension", Severity.WARNING, False,
                             f"未检测到尺寸闭合关系 ({len(dims)}个尺寸值)",
                             fix_suggestion="可能是提取不全或尺寸标注不在同一方向")
        
        return CheckItem("dimension_closure", "dimension", Severity.INFO, True,
                         f"检测到{closures_found}组尺寸闭合关系" if closures_found else "尺寸数据正常")

    # ── 全量运行 ────────────────────────────────────────────

    def run_all(self, entities: List[Dict], paper_name: str = "",
                table: Optional[Dict] = None) -> List[CheckItem]:
        """运行所有规则验证"""
        checks = [
            self.check_text_quality(entities),
            self.check_coordinate_range(entities),
            self.check_category_coverage(entities, paper_name),
            self.check_axis_continuity(entities),
            self.check_elevation_sanity(entities),
            self.check_dimension_closure(entities),
            self.check_table_validity(table),
        ]
        return checks


# ════════════════════════════════════════════════════════════════
# 自动修复引擎
# ════════════════════════════════════════════════════════════════

class AutoFixEngine:
    """根据验证报告生成修复方案"""

    @staticmethod
    def analyze(report: CheckReport) -> List[FixAction]:
        """分析报告，生成修复建议列表"""
        fixes = []
        
        for item in report.errors + report.warnings:
            if item.check_name == "text_quality":
                fixes.append(FixAction(
                    "retry_encoding",
                    "控制字符/编码问题 → 换管线重试",
                    {"pipeline": "v4" if report.pipeline == "v3" else "v3",
                     "encoding_fallback": ["gb18030", "utf-8", "gbk"]},
                    "预期修复编码异常和控制字符"
                ))
            
            elif item.check_name == "category_coverage":
                # OTHER 占比过高 → 需要补图层映射
                fixes.append(FixAction(
                    "update_layer_map",
                    f"OTHER占比过高 → 分析未映射图层，补充LAYER_MAP",
                    {"target": "postprocess_v3.py" if report.pipeline == "v3" else "postprocess_v4.py",
                     "action": "分析未分类图层名并补充映射"},
                    "预期降低OTHER占比"
                ))
            
            elif item.check_name == "coordinate_range":
                if "接近(0,0)" in item.detail:
                    fixes.append(FixAction(
                        "retry_extraction",
                        "坐标异常 → 检查DWG版本兼容性并重提取",
                        {"check_dwg_version": True, "use_v4_if_v3": True},
                        "预期恢复坐标数据"
                    ))
                elif "范围过大" in item.detail:
                    fixes.append(FixAction(
                        "check_dwg_scale",
                        "坐标范围异常 → 检查DWG单位/比例设置",
                        {"expected_units": "mm", "check_insunits": True},
                        "预期坐标范围恢复"
                    ))
            
            elif item.check_name == "axis_continuity":
                fixes.append(FixAction(
                    "adjust_axis_detection",
                    "轴线不连续 → 检查是否有多专业图纸混入",
                    {"filter_by_layer": True, "separate_by_discipline": True},
                    "预期恢复轴线连续性"
                ))
            
            elif item.check_name == "table_validity":
                fixes.append(FixAction(
                    "adjust_table_params",
                    "表格结构异常 → 调整聚类阈值",
                    {"y_threshold": 30, "min_cells": 5},
                    "预期改善表格还原质量"
                ))
        
        return fixes


# ════════════════════════════════════════════════════════════════
# LLM 语义验证层 (Layer 2)
# ════════════════════════════════════════════════════════════════

class LLMValidator:
    """
    Layer 2: LLM 辅助的语义验证
    
    需要外部传入 LLM 调用函数。不直接依赖任何 LLM 库。
    LLM 调用函数签名: llm_call(messages: list) -> str
    """

    def __init__(self, llm_call: Optional[Callable] = None):
        self.llm_call = llm_call  # 可选，无 LLM 时只做规则验证

    def check_classification_accuracy(self, entities: List[Dict], sample_size: int = 20) -> Optional[CheckItem]:
        """抽样检查分类准确性（LLM辅助）"""
        if not self.llm_call:
            return None
        
        # 按类别分层抽样
        by_cat = defaultdict(list)
        for e in entities:
            by_cat[e.get('category', 'OTHER')].append(e)
        
        samples = []
        for cat, items in by_cat.items():
            n = max(1, min(sample_size // len(by_cat), len(items)))
            samples.extend(items[:n])
        
        if not samples:
            return None
        
        # 构造 LLM 验证 prompt
        sample_text = "\n".join(
            f"{i+1}. 图层={e['layer']}  内容={e['text'][:80]}  分类={e['category']}"
            for i, e in enumerate(samples)
        )
        
        prompt = f"""你是一个工程图纸标注质量审核员。以下是从CAD图纸提取的标注数据，每条已按规则预分类。
请审核每条的分类是否准确。
分类体系: DESIGN_NOTE(设计说明) DIMENSION(尺寸) ELEVATION(标高) AXIS(轴线) MATERIAL(材料/构件) EQUIPMENT(设备参数) LABEL(编号标注) ELECTRICAL(电气) PLUMBING(给排水) HVAC(暖通) FINISH(装修) COMMENT(审图意见) OTHER(其他)

{sample_text}

请输出JSON格式:
{{
  "misclassified": [{{"index": 序号, "text": "内容摘要", "current": "当前分类", "suggested": "建议分类", "reason": "理由"}}],
  "suggested_layer_additions": [{{"layer_keyword": "图层关键词", "category": "目标类别"}}]
}}"""
        
        try:
            result = self.llm_call([{"role": "user", "content": prompt}])
            import json
            data = json.loads(re.search(r'\{.*\}', result, re.DOTALL).group())
            mis = data.get('misclassified', [])
            suggested = data.get('suggested_layer_additions', [])
            
            evidence = []
            if mis:
                for m in mis[:5]:
                    evidence.append(f"#{m['index']} {m['text'][:30]}: {m['current']}→{m['suggested']} ({m['reason'][:40]})")
            if suggested:
                for s in suggested[:3]:
                    evidence.append(f"图层建议: {s['layer_keyword']} → {s['category']}")
            
            return CheckItem(
                check_name="classification_accuracy",
                category="semantic",
                severity=Severity.WARNING if mis else Severity.INFO,
                passed=len(mis) == 0 or len(mis) / len(samples) < 0.2,
                detail=f"分类抽样验证: {len(mis)}/{len(samples)} 条分类异常",
                evidence=evidence,
                fix_suggestion="更新 LAYER_MAP 映射表" if mis else ""
            )
        except Exception:
            return None

    def verify_table_semantic(self, table: Optional[Dict]) -> Optional[CheckItem]:
        """验证表格内容语义合理性"""
        if not table or not self.llm_call:
            return None
        if not table.get('header') or not table.get('data'):
            return None
        
        header_str = " | ".join(table['header'][:8])
        data_preview = "\n".join(
            " | ".join(row[:8]) for row in table['data'][:5]
        )
        
        prompt = f"""以下是从工程CAD图纸中提取的表格数据。
表头: {header_str}
前5行:
{data_preview}

请判断:
1. 这是否是一个有效的工程表格(做法表/材料表/门窗表/设备表)？
2. 表头和数据是否对齐？
3. 有无明显的提取错误（串列、缺失、乱码）？

输出JSON: {{"is_valid": true/false, "table_type": "做法表/材料表/...", "issues": ["问题1", ...], "confidence": 0~1}}"""
        
        try:
            result = self.llm_call([{"role": "user", "content": prompt}])
            import json
            data = json.loads(re.search(r'\{.*\}', result, re.DOTALL).group())
            
            return CheckItem(
                check_name="table_semantic",
                category="semantic",
                severity=Severity.WARNING if not data.get('is_valid') else Severity.INFO,
                passed=data.get('is_valid', True),
                detail=f"表格语义验证: type={data.get('table_type','?')} confidence={data.get('confidence',0)}",
                evidence=[f"表头: {header_str}"] + [f"问题: {i}" for i in data.get('issues', [])[:3]],
                fix_suggestion="调整表格提取参数或手动修正" if not data.get('is_valid') else ""
            )
        except Exception:
            return None


# ════════════════════════════════════════════════════════════════
# 主验证器
# ════════════════════════════════════════════════════════════════

class Verifier:
    """统一验证入口，串联 Layer1 + Layer2"""

    def __init__(self, project_name: str = "", llm_call: Optional[Callable] = None):
        self.project_name = project_name
        self.rule_checker = RuleValidator()
        self.fix_engine = AutoFixEngine()
        self.llm_validator = LLMValidator(llm_call) if llm_call else None  # 没有LLM也能用

    def full_check(self, entities: List[Dict], paper_name: str = "",
                   pipeline: str = "v3", table: Optional[Dict] = None,
                   metadata: Optional[Dict] = None) -> CheckReport:
        """执行全量验证，返回报告"""
        report = CheckReport(
            paper_name=paper_name or metadata.get('paper_name', 'unknown') if metadata else 'unknown',
            pipeline=pipeline,
            metadata=metadata or {}
        )
        
        # Layer 1: 规则验证
        report.items.extend(self.rule_checker.run_all(entities, paper_name, table))
        
        # Layer 2: LLM 语义验证（可选）
        if self.llm_validator:
            for check in [
                self.llm_validator.check_classification_accuracy(entities),
                self.llm_validator.verify_table_semantic(table),
            ]:
                if check:
                    report.items.append(check)
        
        return report

    def auto_fix(self, report: CheckReport) -> List[FixAction]:
        """根据验证报告生成修复建议"""
        return self.fix_engine.analyze(report)


# ════════════════════════════════════════════════════════════════
# 批处理 & 报告输出
# ════════════════════════════════════════════════════════════════

def batch_verify(all_data: List[Tuple[str, List[Dict], Dict]],
                 pipeline: str = "v3",
                 llm_call: Optional[Callable] = None,
                 out_dir: Optional[str] = None) -> List[CheckReport]:
    """
    批量验证多张图纸
    
    入参: [(paper_name, entities, metadata), ...]
    其中 metadata 可以包含 'table' 等字段
    """
    verifier = Verifier(llm_call=llm_call)
    reports = []
    
    for paper_name, entities, meta in all_data:
        table = meta.get('table')
        report = verifier.full_check(
            entities, paper_name=paper_name,
            pipeline=pipeline, table=table,
            metadata=meta
        )
        reports.append(report)
        print(report.summary_text())
    
    # 输出汇总
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        
        # 详细报告
        for report in reports:
            safe_name = re.sub(r'[<>:"/\\|?*]', '_', report.paper_name)
            path = os.path.join(out_dir, f"verify_{safe_name[:50]}.md")
            with open(path, 'w', encoding='utf-8') as f:
                f.write(report.full_report())
        
        # 汇总表
        summary_path = os.path.join(out_dir, "verify_summary.csv")
        with open(summary_path, 'w', encoding='utf-8') as f:
            f.write("图纸名,管线,评分,ERROR数,WARNING数,主要问题\n")
            for r in reports:
                errors = '; '.join(f"{i.check_name}({i.detail[:30]})" for i in r.errors)
                f.write(f"{r.paper_name},{r.pipeline},{r.score:.0f},{len(r.errors)},{len(r.warnings)},{errors}\n")
        
        print(f"\n验证报告已保存至: {out_dir}")
        print(f"  详细报告: {len(reports)} 个 .md 文件")
        print(f"  汇总表: verify_summary.csv")
    
    return reports


def print_summary_table(reports: List[CheckReport]):
    """打印汇总表"""
    print(f"\n{'='*70}")
    print(f"{'图纸':>45s}  {'管线':>4s}  {'评分':>4s}  {'ERR':>3s}  {'WARN':>4s}")
    print(f"{'='*70}")
    for r in reports:
        name = r.paper_name[:42]
        print(f"{name:>45s}  {r.pipeline:>4s}  {r.score:3.0f}   {len(r.errors):>3d}   {len(r.warnings):>4d}")
    print(f"{'='*70}")
    avg = sum(r.score for r in reports) / max(len(reports), 1)
    total_err = sum(len(r.errors) for r in reports)
    total_warn = sum(len(r.warnings) for r in reports)
    print(f"{'均值':>45s}           {avg:.0f}   {total_err:>3d}   {total_warn:>4d}")


if __name__ == "__main__":
    # 自检演示
    print("=" * 70)
    print("verify_base.py — 图纸解析验证引擎")
    print("=" * 70)
    print("\n验证项列表:")
    rv = RuleValidator()
    for name in dir(rv):
        if name.startswith('check_'):
            doc = getattr(rv, name).__doc__ or ''
            print(f"  {name:35s} {doc.split(chr(10))[0] if doc else ''}")
    print(f"\n自动修复策略:")
    print(f"  retry_encoding     — 编码问题换管线重试")
    print(f"  update_layer_map   — 补充图层映射")
    print(f"  retry_extraction   — 检查DWG兼容性")
    print(f"  adjust_threshold   — 调整聚类/检测参数")
    print(f"\nLLM 语义验证 (Layer 2, 可选):")
    print(f"  check_classification_accuracy — 分类准确性抽样")
    print(f"  verify_table_semantic         — 表格语义合理性")
    print(f"\n使用示例:")
    print(f"  from verify_base import Verifier, batch_verify")
    print(f"  v = Verifier()")
    print(f"  report = v.full_check(entities, paper_name='xxx', pipeline='v3')")
    print(f"  print(report.summary_text())")
    print(f"  fixes = v.auto_fix(report)")
    print()
