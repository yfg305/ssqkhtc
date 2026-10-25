#!/usr/bin/env python3
"""
图纸解析后处理 v3 — 技术部可用级别
功能：
1. 优化分类规则（图层映射+内容辅助），OTHER降至合理范围
2. 基于坐标聚类的表格结构化还原（做法表/材料表/门窗表）
3. 设计说明按专业合并去重
4. 按技术部使用场景输出整合文件
5. [v5新增] 验证闭环：提取后自动校验质量，生成验证报告
"""

import os, re, json, sys
from collections import defaultdict, Counter
from itertools import groupby

# 引入验证引擎（同级目录下的 verify_base.py）
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from verify_base import Verifier, batch_verify, print_summary_table
    HAS_VERIFIER = True
except ImportError:
    print("⚠️  verify_base.py 未找到，跳过验证闭环")
    HAS_VERIFIER = False

# ========== 配置（通过命令行参数传入）==========
if len(sys.argv) >= 3:
    RAW_DIR = sys.argv[1]
    OUT_DIR = sys.argv[2]
elif len(sys.argv) == 2:
    RAW_DIR = sys.argv[1]
    OUT_DIR = os.path.join(os.getcwd(), "_图纸解析", "output")
else:
    RAW_DIR = input("请输入 _raw 目录路径: ").strip()
    OUT_DIR = input("请输入输出目录路径: ").strip() or os.path.join(os.getcwd(), "_图纸解析", "output")
RAW_DIR = RAW_DIR.rstrip('\\/')
OUT_DIR = OUT_DIR.rstrip('\\/')
os.makedirs(OUT_DIR, exist_ok=True)
print(f"  RAW_DIR = {RAW_DIR}")
print(f"  OUT_DIR = {OUT_DIR}")

# ========== 图层语义映射表（v3 全面覆盖） ==========
# 精确映射：图层名关键词 → 语义类别
LAYER_MAP = {
    # 图框（排除）
    'tk-图框': 'EXCLUDE', 'tk-图签': 'EXCLUDE', 'title_block': 'EXCLUDE',
    '图框': 'EXCLUDE', '图签': 'EXCLUDE', '标题栏': 'EXCLUDE', '审核栏': 'EXCLUDE',
    '会签栏': 'EXCLUDE', 'menu': 'EXCLUDE', 'menu-': 'EXCLUDE', 'tuli': 'EXCLUDE',
    '图例': 'EXCLUDE', 'border': 'EXCLUDE',
    
    # 设计说明 / 注释
    '说明': 'DESIGN_NOTE', 'com': 'DESIGN_NOTE', 'note': 'DESIGN_NOTE',
    'remark': 'DESIGN_NOTE', '注释': 'DESIGN_NOTE',
    
    # 尺寸标注
    'dim': 'DIMENSION', '尺寸': 'DIMENSION', '标注': 'DIMENSION',
    
    # 标高
    '标高': 'ELEVATION', 'elev': 'ELEVATION',
    
    # 轴线
    'axis': 'AXIS', '轴线': 'AXIS',
    
    # 材料 / 做法 / 构件
    '材料': 'MATERIAL', '做法': 'MATERIAL', '构造': 'MATERIAL',
    '门窗': 'MATERIAL', 'door': 'MATERIAL', 'window': 'MATERIAL',
    '墙': 'MATERIAL', 'wall': 'MATERIAL', '柱': 'MATERIAL',
    '梁': 'MATERIAL', '板': 'MATERIAL', '钢筋': 'MATERIAL', '配筋': 'MATERIAL',
    '洁具': 'MATERIAL', '家具': 'MATERIAL',
    
    # 设备参数
    '设备': 'EQUIPMENT', 'equip': 'EQUIPMENT', '器具': 'EQUIPMENT',
    '灯具': 'EQUIPMENT', '开关': 'EQUIPMENT', '插座': 'EQUIPMENT',
    '风机': 'EQUIPMENT', '空调': 'EQUIPMENT', '水泵': 'EQUIPMENT',
    
    # 装修专业
    '天花': 'FINISH', '吊顶': 'FINISH', '地面': 'FINISH', '墙面': 'FINISH',
    'floor': 'FINISH', 'ceiling': 'FINISH', 'rc-': 'FINISH', 'fc-': 'FINISH',
    
    # 电气
    'elect': 'ELECTRICAL', '电气': 'ELECTRICAL', '照明': 'ELECTRICAL',
    '弱电': 'ELECTRICAL', '配电': 'ELECTRICAL', 'tel_': 'ELECTRICAL',
    
    # 给排水
    'plumb': 'PLUMBING', '给水': 'PLUMBING', '排水': 'PLUMBING',
    '消防': 'PLUMBING', '喷淋': 'PLUMBING', '消火栓': 'PLUMBING',
    
    # 暖通
    'acs_': 'HVAC', 'daikin': 'HVAC', '暖通': 'HVAC', '通风': 'HVAC',
    '排烟': 'HVAC', '空调': 'HVAC', '风管': 'HVAC',
    
    # 索引 / 编号
    '索引': 'LABEL', '编号': 'LABEL', '标号': 'LABEL', '代号': 'LABEL',
    'element': 'LABEL', '标记': 'LABEL',
    
    # 审图 / 修改
    '审图': 'COMMENT', '修改': 'COMMENT', '意见': 'COMMENT',
    'comment': 'COMMENT', '批注': 'COMMENT', '强审': 'COMMENT',
    '会审': 'COMMENT',
    
    # 其他专业
    'build': 'ARCH', 'arch': 'ARCH', 'struct': 'STRUCT',
    'stair': 'STRUCT',
}

# 用于内容辅助分类的模式
CONTENT_PATTERNS = [
    ('DIMENSION', re.compile(r'^[\d.]+x[\d.]+|Φ|%%[cC]|φ|∅')),  # 配筋/截面尺寸
    ('DIMENSION', re.compile(r'^\d{3,5}$')),                      # 纯数字（可能是尺寸）
    ('DIMENSION', re.compile(r'^[±≤≥×]\d')),                      # 公差
    ('MATERIAL', re.compile(r'^[A-Z]\d{2,}|^\d+[A-Z]')),          # 材料编号（C25、Q235等）
    ('MATERIAL', re.compile(r'^[a-zA-Z]{2,}\d{3,}')),             # 图集号（18R417等）
    ('ELEVATION', re.compile(r'^[±]\d+\.\d{3}')),                 # 标高值（±0.000等）
    ('ELEVATION', re.compile(r'^\d+\.\d{3}$')),                   # 标高值
]


def classify_layer_v3(layer_name, text=''):
    """优化版分类：图层名映射 + 内容辅助

    [2026-10-24] 前置两道与 verify_base 一致的规则：
      ① 修订标记层优先（避免“修改墙体”被当成构件）
      ② 剥离外部参照前缀 AD04+01$0$
    """
    raw = (layer_name or '').strip()
    if raw and re.search(r'修改|圈注|提资|意见|变更|修订|订正|联系单|补充图|会签|洽商|签证', raw):
        return 'REVISION'
    ln = re.sub(r'^.*?\$0?\$', '', raw).lower().strip()
    
    # 1. 精确关键词匹配图层映射表
    for key, category in LAYER_MAP.items():
        if key in ln:
            return category
    
    # 2. 图层名通用模式
    if re.match(r'^\d+-', ln):      # 数字前缀层（如 5-RC-天花灯具）
        return 'FINISH'
    if ln in ('0', 'a', 'b', 'c'):  # 默认/辅助层，靠内容判断
        pass  # 继续到内容判断
    if re.match(r'^ad\d+', ln):     # 户型图块层
        return 'LABEL'
    if ln.startswith('x_'):         # 参照层
        return 'LABEL'
    if ln == 'defpoints':
        return 'COMMENT'
    
    # 3. 基于文本内容辅助分类（针对0/A/B等默认图层）
    if text:
        for cat, pattern in CONTENT_PATTERNS:
            if pattern.search(text):
                return cat
    
    # 4. 文本内容关键词辅助
    if text:
        t = text
        if any(k in t for k in ['混凝土', '砂浆', '钢筋', '钢筋', '钢材', '等级', '强度']):
            return 'MATERIAL'
        if any(k in t for k in ['m²', 'm³', 'kw', 'kw', 'mm²', '%']):
            return 'EQUIPMENT'
        if any(k in t for k in ['详见', '参见', '图集', '规范', '标准']):
            return 'DESIGN_NOTE'
        if len(t) > 80:
            return 'DESIGN_NOTE'
    
    return 'OTHER'


# ========== 解析 extract.txt ==========
def parse_extract(filepath):
    """解析单张图纸的_extract.txt"""
    results = []
    content = None
    for enc in ['gb18030', 'gbk', 'utf-8']:
        try:
            with open(filepath, 'r', encoding=enc) as f:
                content = f.read()
            break
        except:
            continue
    if content is None:
        return results
    
    lines = content.split('\n')
    in_entities = False
    
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line.startswith('SECTION\tENTITIES'):
            in_entities = True
            continue
        elif line.startswith('SECTION'):
            in_entities = False
            continue
        
        if in_entities:
            # 只支持制表符分隔，避免文本中空格导致错位
            parts = line.split('\t')
            if len(parts) >= 5:
                ent_type = parts[0]
                layer = parts[1]
                text = parts[2]
                try:
                    x = float(parts[3])
                    y = float(parts[4])
                except ValueError:
                    continue  # 坐标异常则跳过该行
                
                category = classify_layer_v3(layer, text)
                if category == 'EXCLUDE':
                    continue
                
                results.append({
                    'ent_type': ent_type, 'layer': layer, 'text': text,
                    'x': x, 'y': y, 'category': category
                })
    return results


# ========== 表格结构还原（坐标聚类） ==========
def extract_tables(entities, paper_name):
    """基于坐标聚类还原表格结构"""
    if len(entities) < 10:
        return None
    
    # 只取短文本（表格单元格一般是短文本）
    cells = [e for e in entities if 1 < len(e['text']) < 60]
    if len(cells) < 8:
        return None
    
    # Y坐标聚类（同一行的Y坐标相近）
    y_threshold = 50  # 同一行的Y坐标允许偏差
    cells_sorted = sorted(cells, key=lambda e: (-e['y'], e['x']))
    
    rows = []
    current_row = [cells_sorted[0]]
    for cell in cells_sorted[1:]:
        if abs(cell['y'] - current_row[-1]['y']) <= y_threshold:
            current_row.append(cell)
        else:
            if len(current_row) >= 3:  # 至少3列才算有效行
                rows.append(sorted(current_row, key=lambda e: e['x']))
            current_row = [cell]
    if len(current_row) >= 3:
        rows.append(sorted(current_row, key=lambda e: e['x']))
    
    if len(rows) >= 3:  # 至少3行才算表格
        # 提取表头
        header = [c['text'][:30] for c in rows[0]]
        data_rows = []
        for row in rows[1:]:
            data_rows.append([c['text'][:60] for c in row])
        return {
            'paper': paper_name,
            'rows': len(rows),
            'cols': len(header),
            'header': header,
            'data': data_rows[:20]  # 最多20行
        }
    return None


# ========== 设计说明合并去重 ==========
def merge_design_notes(by_cat, all_data):
    """按专业合并设计说明文本，去除重复段落"""
    # 从文件名判断专业
    def detect_profession(name):
        if '暖通' in name or '空调' in name or '通风' in name or '排烟' in name:
            return '暖通'
        if '水' in name or '排水' in name or '消防' in name or '喷淋' in name or '给水' in name:
            return '给排水'
        if '电气' in name or '电' in name or '照明' in name or '弱电' in name or '配电' in name:
            return '电气'
        if '装修' in name or '装' in name or '室内' in name or '宿舍' in name or '生产用' in name:
            return '装修'
        return '其他'
    
    notes = by_cat.get('DESIGN_NOTE', [])
    by_prof = defaultdict(list)
    for n in notes:
        prof = detect_profession(n.get('paper', ''))
        by_prof[prof].append(n['text'])
    
    result = {}
    for prof, texts in by_prof.items():
        # 去重：用集合去重，保留顺序
        seen = set()
        unique = []
        for t in texts:
            t_clean = t.strip()
            if t_clean and t_clean not in seen:
                seen.add(t_clean)
                unique.append(t_clean)
        result[prof] = '\n'.join(unique)
    return result


# ════════════════════════════════════════════════════════════════
# 验证闭环：修复策略表
# ════════════════════════════════════════════════════════════════

def apply_fix_and_reextract(entities, report, out_dir):
    """
    根据验证报告的修复建议，执行自动修复并重新验证。
    返回 (fixed_entities, was_modified, fix_log)。
    """
    if not HAS_VERIFIER:
        return entities, False, []
    
    from verify_base import AutoFixEngine
    fixes = AutoFixEngine.analyze(report)
    fix_log = []
    modified = False
    
    for fix in fixes:
        if fix.action_type == "update_layer_map":
            # 这里不动态改 LAYER_MAP（需要代码级修改），改为输出建议
            fix_log.append(f"[提示] 需补充图层映射: {fix.description}")
            modified = True
        elif fix.action_type == "retry_encoding":
            # 编码问题：尝试用另一种编码重新读取 extract.txt
            fix_log.append(f"[提示] 编码问题: {fix.description}")
            modified = True
        elif fix.action_type == "adjust_table_params":
            yt = fix.params.get("y_threshold", 30)
            fix_log.append(f"[自动] 调整表格聚类阈值至 y_threshold={yt}")
            # 但这里不能直接重试，因为已在流程末尾
            modified = True
    
    return entities, modified, fix_log


# ========== 主流程 ==========
print("=" * 70)
print("图纸解析后处理 v3 — 技术部可用级")
if HAS_VERIFIER:
    print("                           [验证闭环: 已启用]")
else:
    print("                           [验证闭环: 未启用 — 安装 verify_base.py 可启用]")
print("=" * 70)

# 1. 读取
print("\n读取 extract.txt...")
extract_files = sorted([f for f in os.listdir(RAW_DIR) if f.endswith('_extract.txt')])
print(f"找到 {len(extract_files)} 个文件")

all_data = []
for fname in extract_files:
    fpath = os.path.join(RAW_DIR, fname)
    base_name = fname.replace('_extract.txt', '')
    entities = parse_extract(fpath)
    if entities:
        all_data.append((base_name, entities))

total_ents = sum(len(e) for _, e in all_data)
print(f"解析完成：{len(all_data)} 张图纸，{total_ents} 条实体")

# 2. 分类统计
by_cat = defaultdict(list)
for paper_name, entities in all_data:
    for ent in entities:
        ent['paper'] = paper_name
        by_cat[ent['category']].append(ent)

print("\n类别分布：")
cat_names = {
    'DESIGN_NOTE': '设计说明', 'DIMENSION': '尺寸标注', 'ELEVATION': '标高',
    'AXIS': '轴线', 'MATERIAL': '材料/构件', 'EQUIPMENT': '设备参数',
    'FINISH': '装修构件', 'ELECTRICAL': '电气标注', 'PLUMBING': '给排水标注',
    'HVAC': '暖通标注', 'LABEL': '编号标注', 'COMMENT': '审图/修改意见',
    'ARCH': '建筑标注', 'STRUCT': '结构标注', 'OTHER': '其他'
}
for cat, name in cat_names.items():
    count = len(by_cat.get(cat, []))
    if count > 0:
        papers = len(set(e['paper'] for e in by_cat[cat]))
        print(f"  {name:10s}: {count:>6} 条 ({papers}张图)")
other_count = len(by_cat.get('OTHER', []))
other_pct = other_count / total_ents * 100
print(f"\nOTHER 占比: {other_pct:.1f}% ({other_count}/{total_ents})")

# 3. 提取表格数据
print("\n提取表格结构...")
all_tables = []
for paper_name, entities in all_data:
    # 找可能含表格的图纸（材料/做法类标注多的）
    table_candidates = [e for e in entities if e['category'] in ('MATERIAL', 'EQUIPMENT', 'LABEL')]
    if len(table_candidates) > 15:
        table = extract_tables(table_candidates, paper_name)
        if table:
            all_tables.append(table)
print(f"还原表格 {len(all_tables)} 个")

# 4. 合并设计说明
print("合并设计说明...")
merged_notes = merge_design_notes(by_cat, all_data)
for prof, text in merged_notes.items():
    print(f"  {prof}: {len(text)} 字符")

# ========== 输出文件 ==========

# ════════════════════════════════════════════════════════════════
# 第5步: 验证闭环 — 检查提取质量
# ════════════════════════════════════════════════════════════════

VERIFY_REPORT_DIR = os.path.join(OUT_DIR, "_验证报告")

if HAS_VERIFIER and all_data:
    print(f"\n{'='*70}")
    print("验证闭环: 开始提取质量检查")
    print(f"{'='*70}")
    
    # 构造验证数据
    verify_inputs = []
    for paper_name, entities in all_data:
        # 找该图纸对应的表格
        paper_tables = [t for t in all_tables if t.get('paper') == paper_name]
        meta = {
            'paper_name': paper_name,
            'table': paper_tables[0] if paper_tables else None,
        }
        verify_inputs.append((paper_name, entities, meta))
    
    # 批量验证
    reports = batch_verify(verify_inputs, pipeline="v3", out_dir=VERIFY_REPORT_DIR)
    
    # 打印汇总
    print_summary_table(reports)
    
    # 对低分图纸尝试自动修复
    low_score_reports = [r for r in reports if r.score < 60]
    if low_score_reports:
        print(f"\n{'='*70}")
        print(f"⚠️  发现 {len(low_score_reports)} 张低分图纸(评分<60)，尝试自动修复...")
        for r in low_score_reports:
            print(f"  {r.paper_name[:45]}: score={r.score:.0f}")
            fixes = Verifier().auto_fix(r)
            for fix in fixes:
                print(f"    建议: {fix.description}")
            # 将修复建议写入验证报告末尾
            report_path = os.path.join(VERIFY_REPORT_DIR, f"verify_{re.sub(r'[<>:"/\\\\|?*]', '_', r.paper_name[:50])}.md")
            try:
                with open(report_path, 'a', encoding='utf-8') as f:
                    f.write("\n## 自动修复建议\n\n")
                    for fix in fixes:
                        f.write(f"- {fix.description} [{fix.action_type}]\n")
                        if fix.expected_improvement:
                            f.write(f"  → 预期效果: {fix.expected_improvement}\n")
            except:
                pass
else:
    print("\n⚠️  验证闭环未运行 (verify_base.py 未安装或数据为空)")


# ════════════════════════════════════════════════════════════════
# 输出文件
# ════════════════════════════════════════════════════════════════

# v3_01 图纸数据库总览
with open(os.path.join(OUT_DIR, "v3_01_图纸数据库总览.md"), 'w', encoding='utf-8') as f:
    # 在总览头部加入质量摘要
    f.write("> 生成时间: " + __import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S') + "\n")
    if HAS_VERIFIER and reports:
        avg_score = sum(r.score for r in reports) / len(reports)
        total_err = sum(len(r.errors) for r in reports)
        total_warn = sum(len(r.warnings) for r in reports)
        f.write("> 提取质量: ")
        f.write(f"评分均值 {avg_score:.0f}/100 | ")
        f.write(f"ERROR {total_err} 项 | WARNING {total_warn} 项\n")
        f.write(f"> 验证报告: _验证报告/\n")
    f.write("\n")
    f.write("# 图纸数据库总览\n\n")
    f.write(f"> 项目：三溪科创城SX-18用地产业用房建设项目\n")
    f.write(f"> 图纸：{len(all_data)} 张 | 实体：{total_ents} 条\n")
    f.write(f"> 生成时间：{__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
    f.write("---\n\n## 数据量统计\n\n")
    f.write("| 类别 | 数量 | 涉及图纸 | 说明 |\n|:----:|:----:|:--------:|------|\n")
    for cat, name in cat_names.items():
        count = len(by_cat.get(cat, []))
        if count > 0:
            papers = len(set(e['paper'] for e in by_cat[cat]))
            f.write(f"| {name} | {count} | {papers}张 | |\n")
    f.write(f"\n## 图纸清单\n\n")
    f.write("| 序号 | 图纸文件 | 实体数 | 主要类别 |\n|:----:|:--------:|:------:|:--------:|\n")
    for idx, (paper, ents) in enumerate(all_data, 1):
        cats = Counter(e['category'] for e in ents)
        main_cat = cats.most_common(1)[0][0] if cats else ''
        main_name = cat_names.get(main_cat, main_cat)
        f.write(f"| {idx} | {paper[:50]} | {len(ents)} | {main_name} |\n")
print("✅ v3_01_图纸数据库总览.md")

# v3_02 设计说明（按专业合并）
with open(os.path.join(OUT_DIR, "v3_02_设计说明.md"), 'w', encoding='utf-8') as f:
    f.write("# 设计说明\n\n")
    f.write("> 按专业合并去重\n\n")
    for prof in ['装修', '暖通', '给排水', '电气', '其他']:
        text = merged_notes.get(prof, '')
        if text:
            f.write(f"\n---\n## 【{prof}】\n\n{text}\n")
print("✅ v3_02_设计说明.md")

# v3_03 标注数据（按类别组织）
with open(os.path.join(OUT_DIR, "v3_03_标注数据.md"), 'w', encoding='utf-8') as f:
    f.write("# 标注数据\n\n")
    f.write("> 尺寸标注 / 材料构件 / 设备参数 / 装修 / 电气 / 给排水 / 暖通\n\n")
    
    for cat in ['DIMENSION', 'MATERIAL', 'EQUIPMENT', 'FINISH', 'ELECTRICAL', 'PLUMBING', 'HVAC', 'ELEVATION', 'AXIS', 'LABEL']:
        items = by_cat.get(cat, [])
        if not items:
            continue
        name = cat_names.get(cat, cat)
        f.write(f"\n---\n## {name}（{len(items)}条）\n\n")
        
        # 按图纸分组
        by_paper = defaultdict(list)
        for item in items:
            by_paper[item['paper']].append(item)
        
        for paper, ents in sorted(by_paper.items()):
            f.write(f"### {paper[:45]}\n\n")
            f.write("| 图层 | 内容 |\n|:----:|:----:|\n")
            for e in ents[:80]:
                txt = e['text'][:200].replace('\n', ' ')
                if txt.strip():
                    f.write(f"| {e['layer']} | {txt} |\n")
            if len(ents) > 80:
                f.write(f"| ... | *还有{len(ents)-80}条* |\n")
print("✅ v3_03_标注数据.md")

# v3_04 表格数据（结构化）
with open(os.path.join(OUT_DIR, "v3_04_表格数据.md"), 'w', encoding='utf-8') as f:
    f.write("# 表格数据（结构化还原）\n\n")
    f.write(f"> 基于坐标聚类还原 | 共 {len(all_tables)} 个表格\n\n")
    
    if not all_tables:
        f.write("（未识别到结构化表格）\n")
    else:
        for t in all_tables:
            f.write(f"\n---\n### {t['paper'][:50]}\n")
            f.write(f"_{t['rows']}行 × {t['cols']}列_\n\n")
            # 表头
            f.write("| " + " | ".join(t['header']) + " |\n")
            f.write("|" + "|".join(["---"] * t['cols']) + "|\n")
            # 数据行
            for row in t['data']:
                padded = row + [''] * (t['cols'] - len(row))
                f.write("| " + " | ".join(padded) + " |\n")
print("✅ v3_04_表格数据.md")

# v3_05 审图意见与批注
with open(os.path.join(OUT_DIR, "v3_05_审图意见与批注.md"), 'w', encoding='utf-8') as f:
    f.write("# 审图意见与修改批注\n\n")
    items = by_cat.get('COMMENT', [])
    f.write(f"> 共 {len(items)} 条\n\n")
    
    by_paper = defaultdict(list)
    for item in items:
        by_paper[item['paper']].append(item)
    
    for paper, ents in sorted(by_paper.items()):
        f.write(f"\n### {paper[:50]}\n\n")
        for e in ents:
            txt = e['text'][:300]
            f.write(f"- [{e['layer']}] ({e['x']:.1f}, {e['y']:.1f}): {txt}\n")
print("✅ v3_05_审图意见与批注.md")

print(f"\n{'='*70}")
print("全部完成！输出文件：")
all_outputs = sorted(os.listdir(OUT_DIR))
for f in all_outputs:
    if f.startswith('v3') or f.startswith('_验证'):
        fpath = os.path.join(OUT_DIR, f)
        if os.path.isfile(fpath):
            size = os.path.getsize(fpath)
            print(f"  {f}  ({size/1024:.1f} KB)")
        elif os.path.isdir(fpath):
            nfiles = len([x for x in os.listdir(fpath) if os.path.isfile(os.path.join(fpath, x))])
            print(f"  {f}/  ({nfiles} 个文件)")
