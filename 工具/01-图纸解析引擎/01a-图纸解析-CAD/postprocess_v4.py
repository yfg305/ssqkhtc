#!/usr/bin/env python3
"""
图纸解析后处理 v4 — 基于ezdxf+DXF直接提取
管线：DWG → ODA File Converter → DXF → ezdxf → 结构化输出

相比v3的核心改进：
1. 基于DXF直接读取，不乱码
2. 可提取图块名称（INSERT），识别设备/门窗/构件
3. 可提取几何线（LINE/LWPOLYLINE），辅助表格还原
4. 输出格式与v3兼容，技术部各角色使用方式不变
"""

import os, re, sys
from collections import defaultdict, Counter
from itertools import groupby

try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from verify_base import Verifier, batch_verify, print_summary_table
    HAS_VERIFIER = True
except ImportError:
    print("⚠️  verify_base.py 未找到，跳过验证闭环")
    HAS_VERIFIER = False

# ========== 配置（通过命令行参数传入）==========
if len(sys.argv) >= 3:
    DXF_DIR = sys.argv[1].rstrip('\\/')
    OUT_DIR = sys.argv[2].rstrip('\\/')
    # 扫描DXF_DIR下所有子目录
    DXF_DIRS = [os.path.join(DXF_DIR, d) for d in sorted(os.listdir(DXF_DIR))
                if os.path.isdir(os.path.join(DXF_DIR, d))] if os.path.isdir(DXF_DIR) else [DXF_DIR]
    if not DXF_DIRS:
        DXF_DIRS = [DXF_DIR]
elif len(sys.argv) == 2:
    DXF_DIR = sys.argv[1].rstrip('\\/')
    OUT_DIR = os.path.join(os.getcwd(), "_图纸解析", "output")
    DXF_DIRS = [os.path.join(DXF_DIR, d) for d in sorted(os.listdir(DXF_DIR))
                if os.path.isdir(os.path.join(DXF_DIR, d))] if os.path.isdir(DXF_DIR) else [DXF_DIR]
    if not DXF_DIRS:
        DXF_DIRS = [DXF_DIR]
else:
    DXF_DIR = input("请输入 _dxf 目录路径: ").strip().rstrip('\\/')
    OUT_DIR = input("请输入输出目录路径: ").strip().rstrip('\\/') or os.path.join(os.getcwd(), "_图纸解析", "output")
    DXF_DIRS = [os.path.join(DXF_DIR, d) for d in sorted(os.listdir(DXF_DIR))
                if os.path.isdir(os.path.join(DXF_DIR, d))] if os.path.isdir(DXF_DIR) else [DXF_DIR]
    if not DXF_DIRS:
        DXF_DIRS = [DXF_DIR]
os.makedirs(OUT_DIR, exist_ok=True)
print(f"  DXF_DIRS = {DXF_DIRS}")
print(f"  OUT_DIR  = {OUT_DIR}")

# 表格检测上限（避免把点阵/图案误识别为表格）
MAX_TABLE_ROWS = 30
MAX_TABLE_COLS = 20

# ========== 导入ezdxf ==========
try:
    import ezdxf
except ImportError:
    print("需要安装 ezdxf: pip install ezdxf")
    sys.exit(1)

# ========== 图层语义映射（同v3） ==========
LAYER_MAP = {
    'tk-': 'EXCLUDE', 'title_block': 'EXCLUDE', 'border': 'EXCLUDE',
    '图框': 'EXCLUDE', '图签': 'EXCLUDE', '标题栏': 'EXCLUDE', '审核栏': 'EXCLUDE',
    '会签栏': 'EXCLUDE', 'menu': 'EXCLUDE', 'tuli': 'EXCLUDE', '图例': 'EXCLUDE',
    '说明': 'DESIGN_NOTE', 'com': 'DESIGN_NOTE', 'note': 'DESIGN_NOTE',
    'remark': 'DESIGN_NOTE', '注释': 'DESIGN_NOTE',
    'dim': 'DIMENSION', '尺寸': 'DIMENSION', '标注': 'DIMENSION',
    '标高': 'ELEVATION', 'elev': 'ELEVATION',
    'axis': 'AXIS', '轴线': 'AXIS',
    '材料': 'MATERIAL', '做法': 'MATERIAL', '构造': 'MATERIAL',
    '门窗': 'MATERIAL', 'door': 'MATERIAL', 'window': 'MATERIAL',
    '墙': 'MATERIAL', 'wall': 'MATERIAL', '柱': 'MATERIAL',
    '梁': 'MATERIAL', '板': 'MATERIAL', '钢筋': 'MATERIAL', '配筋': 'MATERIAL',
    '洁具': 'MATERIAL', '家具': 'MATERIAL',
    '设备': 'EQUIPMENT', 'equip': 'EQUIPMENT', '器具': 'EQUIPMENT',
    '灯具': 'EQUIPMENT', '开关': 'EQUIPMENT', '插座': 'EQUIPMENT',
    '风机': 'EQUIPMENT', '空调': 'EQUIPMENT', '水泵': 'EQUIPMENT',
    '天花': 'FINISH', '吊顶': 'FINISH', '地面': 'FINISH', '墙面': 'FINISH',
    'floor': 'FINISH', 'ceiling': 'FINISH', 'rc-': 'FINISH', 'fc-': 'FINISH',
    'elect': 'ELECTRICAL', '电气': 'ELECTRICAL', '照明': 'ELECTRICAL',
    '弱电': 'ELECTRICAL', '配电': 'ELECTRICAL', 'tel_': 'ELECTRICAL',
    'plumb': 'PLUMBING', '给水': 'PLUMBING', '排水': 'PLUMBING',
    '消防': 'PLUMBING', '喷淋': 'PLUMBING', '消火栓': 'PLUMBING',
    'acs_': 'HVAC', 'daikin': 'HVAC', '暖通': 'HVAC', '通风': 'HVAC',
    '排烟': 'HVAC', '风管': 'HVAC',
    '索引': 'LABEL', '编号': 'LABEL', '标号': 'LABEL', '代号': 'LABEL',
    'element': 'LABEL', '标记': 'LABEL',
    '审图': 'COMMENT', '修改': 'COMMENT', '意见': 'COMMENT',
    'comment': 'COMMENT', '批注': 'COMMENT', '强审': 'COMMENT', '会审': 'COMMENT',
    'build': 'ARCH', 'arch': 'ARCH', 'struct': 'STRUCT',
}

CONTENT_PATTERNS = [
    ('DIMENSION', re.compile(r'[\d.]+x[\d.]+|[Φφ∅%%][cC]?\d+')),  # 配筋/截面
    ('DIMENSION', re.compile(r'^[\d.]{2,6}$')),                     # 纯数字→尺寸
    ('DIMENSION', re.compile(r'[±≤≥]')),                            # 公差符号
    ('MATERIAL', re.compile(r'^[A-Z]\d{2,}')),                      # 材料编号
    ('ELEVATION', re.compile(r'[±]\d+\.\d{2,3}')),                 # 标高
]

# ========== 分类函数 ==========
def classify(layer, text=''):
    # [2026-10-24] 统一到 verify_base.classify_text（唯一真源）
    # 保留本地实现作 fallback，防止 verify_base 缺失时崩溃
    if HAS_VERIFIER:
        try:
            from verify_base import classify_text
            return classify_text(layer, text)
        except Exception:
            pass
    ln = (layer or '').lower().strip()
    for key, cat in LAYER_MAP.items():
        if key in ln:
            return cat
    if text:
        for cat, pat in CONTENT_PATTERNS:
            if pat.search(text):
                return cat
    return 'OTHER'

# ========== 读取DXF文件 ==========
def read_dxf(filepath):
    """读取DXF并提取所有实体"""
    try:
        doc = ezdxf.readfile(filepath)
    except Exception as e:
        print(f"  读取失败: {e}", file=sys.stderr)
        return None, []
    
    msp = doc.modelspace()
    name = os.path.basename(filepath).replace('.dxf', '')
    
    entities = []
    
    # 1. 提取 TEXT / MTEXT
    for e in msp:
        if e.dxftype() in ('TEXT', 'MTEXT'):
            try:
                txt = e.dxf.text if hasattr(e.dxf, 'text') else ''
                if not txt.strip():
                    continue
                # 清理CAD控制字符
                txt = re.sub(r'\\[PpLlXxIiOoWw].*?;|\{\\|\}|\\P', '', txt)
                txt = re.sub(r'%%[cCdD]', 'Φ', txt)
                txt = txt.strip()
                if not txt:
                    continue
                layer = e.dxf.layer
                x, y = e.dxf.insert.x, e.dxf.insert.y
                entities.append({
                    'type': e.dxftype(), 'layer': layer, 'text': txt,
                    'x': x, 'y': y, 'category': classify(layer, txt)
                })
            except:
                continue
    
    # 2. 提取 INSERT（图块）
    for e in msp:
        if e.dxftype() == 'INSERT':
            try:
                blk_name = e.dxf.name
                layer = e.dxf.layer
                x, y = e.dxf.insert.x, e.dxf.insert.y
                # 过滤系统内部块名
                if blk_name.startswith('*') or re.match(r'^A\$C', blk_name):
                    continue
                entities.append({
                    'type': 'BLOCK', 'layer': layer, 'text': f'[块]{blk_name}',
                    'x': x, 'y': y, 'category': classify(layer, blk_name)
                })
            except:
                continue
    
    # 3. 提取 LINE（用于表格线检测）
    lines_h = []  # 水平线
    lines_v = []  # 垂直线
    for e in msp:
        if e.dxftype() == 'LINE':
            try:
                start = e.dxf.start
                end = e.dxf.end
                dx = abs(end.x - start.x)
                dy = abs(end.y - start.y)
                length = max(dx, dy)
                # 过滤太短的线（<50单位）
                if length < 50:
                    continue
                # 水平线：dy很小
                if dy < 10:
                    lines_h.append(min(start.y, end.y))
                # 垂直线：dx很小
                elif dx < 10:
                    lines_v.append(min(start.x, end.x))
            except:
                continue
    
    # 4. 如果有表格线，进行表格检测并增强分类
    table_info = detect_table_region(entities, lines_h, lines_v)
    
    return name, entities, table_info, len(lines_h), len(lines_v)


def detect_table_region(entities, lines_h, lines_v):
    """利用水平线和垂直线检测表格区域"""
    if len(lines_h) < 3 or len(lines_v) < 3:
        return None
    
    # 聚类水平线Y坐标
    y_positions = sorted(set(round(y, 0) for y in lines_h))
    # 聚类垂直线X坐标
    x_positions = sorted(set(round(x, 0) for x in lines_v))
    
    if len(y_positions) >= 3 and len(x_positions) >= 3:
        return {
            'rows': len(y_positions) - 1,
            'cols': len(x_positions) - 1,
            'y_range': (min(y_positions), max(y_positions)),
            'x_range': (min(x_positions), max(x_positions))
        }
    return None


# ========== 表格结构化还原 ==========
def extract_tables(entities):
    """基于坐标聚类还原表格"""
    # 选短文本（表格单元格通常短）
    cells = [e for e in entities if e['category'] in ('MATERIAL', 'EQUIPMENT', 'LABEL', 'DIMENSION')
             and 1 < len(e['text']) < 80]
    if len(cells) < 8:
        return None
    
    # Y坐标聚类
    y_threshold = 50
    cells_sorted = sorted(cells, key=lambda e: (-e['y'], e['x']))
    
    rows = []
    current_row = [cells_sorted[0]]
    for cell in cells_sorted[1:]:
        if abs(cell['y'] - current_row[-1]['y']) <= y_threshold:
            current_row.append(cell)
        else:
            if len(current_row) >= 3:
                rows.append(sorted(current_row, key=lambda e: e['x']))
            current_row = [cell]
    if len(current_row) >= 3:
        rows.append(sorted(current_row, key=lambda e: e['x']))
    
    if len(rows) >= 3:
        header = [c['text'][:30] for c in rows[0]]
        data = []
        for row in rows[1:]:
            data.append([c['text'][:60] for c in row])
        return {'rows': len(rows), 'cols': len(header), 'header': header, 'data': data[:30]}
    return None


# ========== 设计说明合并 ==========
def merge_notes(by_cat, all_data):
    def detect_prof(name):
        if '暖通' in name or '空调' in name: return '暖通'
        if '排水' in name or '消防' in name or '给水' in name: return '给排水'
        if '电气' in name or '照明' in name or '弱电' in name: return '电气'
        if '装修' in name or '室内' in name or '宿舍' in name or '生产用' in name: return '装修'
        return '其他'
    
    notes = by_cat.get('DESIGN_NOTE', [])
    by_prof = defaultdict(list)
    for n in notes:
        by_prof[detect_prof(n.get('paper', ''))].append(n['text'])
    
    result = {}
    for prof, texts in by_prof.items():
        seen = set()
        unique = []
        for t in texts:
            tc = t.strip()
            if tc and tc not in seen:
                seen.add(tc)
                unique.append(tc)
        result[prof] = '\n'.join(unique)
    return result


# ========== 主流程 ==========
print("=" * 70)
print("图纸解析后处理 v4 — 基于ezdxf+DXF")
if HAS_VERIFIER:
    print("                           [验证闭环: 已启用]")
else:
    print("                           [验证闭环: 未启用]")
print("=" * 70)

all_dxf = []
for d in DXF_DIRS:
    if os.path.isdir(d):
        files = sorted([f for f in os.listdir(d) if f.endswith('.dxf')])
        all_dxf.extend([(f, d) for f in files])
        print(f"  {os.path.basename(d)}: {len(files)} 个")

print(f"\n读取 {len(all_dxf)} 个DXF文件...")

all_data = []
total_tables = 0

for fname, src_dir in all_dxf:
    fpath = os.path.join(src_dir, fname)
    result = read_dxf(fpath)
    if result is None:
        continue
    name, entities, table_info, lh, lv = result
    if entities:
        all_data.append((name, entities))
        if table_info and table_info['rows'] <= MAX_TABLE_ROWS and table_info['cols'] <= MAX_TABLE_COLS:
            total_tables += 1
            status = f"  {name[:45]}  {len(entities):>4}实体 [表格:{table_info['rows']}行×{table_info['cols']}列]"
        else:
            status = f"  {name[:45]}  {len(entities):>4}实体"
        print(status)

total_ents = sum(len(e) for _, e in all_data)
print(f"\n解析完成：{len(all_data)} 张图纸，{total_ents} 条实体")

# 分类统计
by_cat = defaultdict(list)
for paper_name, entities in all_data:
    for ent in entities:
        ent['paper'] = paper_name
        by_cat[ent['category']].append(ent)

cat_names = {
    'DESIGN_NOTE': '设计说明', 'DIMENSION': '尺寸标注', 'ELEVATION': '标高',
    'AXIS': '轴线', 'MATERIAL': '材料/构件', 'EQUIPMENT': '设备参数',
    'FINISH': '装修', 'ELECTRICAL': '电气', 'PLUMBING': '给排水',
    'HVAC': '暖通', 'LABEL': '编号', 'COMMENT': '审图意见',
    'ARCH': '建筑', 'STRUCT': '结构', 'OTHER': '其他'
}
print("\n类别分布：")
for cat, name in cat_names.items():
    count = len(by_cat.get(cat, []))
    if count > 0:
        papers = len(set(e['paper'] for e in by_cat[cat]))
        print(f"  {name:8s}: {count:>5} 条 ({papers}张)")

other_count = len(by_cat.get('OTHER', []))
print(f"\nOTHER占比: {other_count/max(total_ents,1)*100:.1f}%")

# 表格还原
print("\n还原表格...")
all_tables = []
for paper_name, entities in all_data:
    table = extract_tables(entities)
    if table:
        table['paper'] = paper_name
        all_tables.append(table)
print(f"  还原 {len(all_tables)} 个表格 (+{total_tables}个带几何线检测)")

# 设计说明合并
merged_notes = merge_notes(by_cat, all_data)

# ════════════════════════════════════════════════════════════════
# 验证闭环：检查提取质量
# ════════════════════════════════════════════════════════════════

VERIFY_REPORT_DIR = os.path.join(OUT_DIR, "_验证报告")
reports = []

if HAS_VERIFIER and all_data:
    print(f"\n{'='*70}")
    print("验证闭环: 开始提取质量检查")
    print(f"{'='*70}")

    verify_inputs = []
    for paper_name, entities in all_data:
        paper_tables = [t for t in all_tables if t.get('paper') == paper_name]
        meta = {
            'paper_name': paper_name,
            'table': paper_tables[0] if paper_tables else None,
        }
        verify_inputs.append((paper_name, entities, meta))

    reports = batch_verify(verify_inputs, pipeline="v4", out_dir=VERIFY_REPORT_DIR)
    print_summary_table(reports)

    low_score_reports = [r for r in reports if r.score < 60]
    if low_score_reports:
        print(f"\n{'='*70}")
        print(f"⚠️  发现 {len(low_score_reports)} 张低分图纸(评分<60)，尝试自动修复...")
        for r in low_score_reports:
            print(f"  {r.paper_name[:45]}: score={r.score:.0f}")
            fixes = Verifier().auto_fix(r)
            for fix in fixes:
                print(f"    建议: {fix.description}")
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


# ========== 输出 ==========
# 复用v3的输出格式

# v4_01 总览
with open(os.path.join(OUT_DIR, "v4_01_图纸数据库总览.md"), 'w', encoding='utf-8') as f:
    f.write("# 图纸数据库总览（DXF版）\n\n")
    f.write(f"> 项目：三溪科创城SX-18用地产业用房建设项目\n")
    f.write(f"> 图纸：{len(all_data)} 张 | 实体：{total_ents} 条\n\n")
    f.write("| 类别 | 条数 | 图纸数 |\n|:----:|:----:|:------:|\n")
    for cat, name in cat_names.items():
        count = len(by_cat.get(cat, []))
        if count > 0:
            f.write(f"| {name} | {count} | {len(set(e['paper'] for e in by_cat[cat]))} |\n")
    f.write(f"\n表格检测：{total_tables}个区域 | 表格还原：{len(all_tables)}个\n")
    f.write(f"\n## 图纸清单\n\n| 序号 | 图纸 | 实体 |\n|:---:|:----:|:---:|\n")
    for i, (p, e) in enumerate(all_data, 1):
        f.write(f"| {i} | {p[:50]} | {len(e)} |\n")
print("✅ v4_01_图纸数据库总览.md")

# v4_02 设计说明
with open(os.path.join(OUT_DIR, "v4_02_设计说明.md"), 'w', encoding='utf-8') as f:
    f.write("# 设计说明（DXF版）\n\n> 按专业合并去重\n\n")
    for prof in ['装修', '暖通', '给排水', '电气', '其他']:
        text = merged_notes.get(prof, '')
        if text:
            f.write(f"\n---\n## 【{prof}】\n\n{text}\n")
print("✅ v4_02_设计说明.md")

# v4_03 标注数据
with open(os.path.join(OUT_DIR, "v4_03_标注数据.md"), 'w', encoding='utf-8') as f:
    f.write("# 标注数据（DXF版）\n\n")
    for cat in ['DIMENSION', 'MATERIAL', 'EQUIPMENT', 'FINISH', 'ELECTRICAL', 'PLUMBING', 'HVAC', 'ELEVATION', 'AXIS', 'LABEL']:
        items = by_cat.get(cat, [])
        if not items:
            continue
        name = cat_names.get(cat, cat)
        f.write(f"\n---\n## {name}（{len(items)}条）\n\n")
        for paper, ents in sorted(defaultdict(list, {e['paper']: [] for e in items}).items()):
            paper_ents = [e for e in items if e['paper'] == paper]
            f.write(f"### {paper[:45]}\n\n")
            f.write("| 图层 | 内容 |\n|:----:|:----:|\n")
            for e in paper_ents[:80]:
                t = e['text'][:200].replace('\n', ' ')
                if t.strip():
                    f.write(f"| {e['layer']} | {t} |\n")
            if len(paper_ents) > 80:
                f.write(f"| ... | *还有{len(paper_ents)-80}条* |\n")
print("✅ v4_03_标注数据.md")

# v4_04 表格数据
with open(os.path.join(OUT_DIR, "v4_04_表格数据.md"), 'w', encoding='utf-8') as f:
    f.write("# 表格数据（DXF版）\n\n")
    f.write(f"> 坐标聚类还原 | 共 {len(all_tables)} 个表格\n\n")
    for t in all_tables:
        f.write(f"\n---\n### {t['paper'][:50]}\n_{t['rows']}行×{t['cols']}列_\n\n")
        f.write("| " + " | ".join(t['header']) + " |\n")
        f.write("|" + "|".join(["---"] * t['cols']) + "|\n")
        for row in t['data']:
            padded = row + [''] * (t['cols'] - len(row))
            f.write("| " + " | ".join(padded) + " |\n")
print("✅ v4_04_表格数据.md")

# v4_05 审图意见
with open(os.path.join(OUT_DIR, "v4_05_审图意见与批注.md"), 'w', encoding='utf-8') as f:
    f.write("# 审图意见与批注（DXF版）\n\n")
    items = by_cat.get('COMMENT', [])
    f.write(f"> 共 {len(items)} 条\n\n")
    for paper, ents in sorted(defaultdict(list, {e['paper']: [] for e in items}).items()):
        paper_ents = [e for e in items if e['paper'] == paper]
        f.write(f"\n### {paper[:50]}\n\n")
        for e in paper_ents:
            f.write(f"- [{e['layer']}] ({e['x']:.1f},{e['y']:.1f}): {e['text'][:300]}\n")
print("✅ v4_05_审图意见与批注.md")

print(f"\n{'='*70}")
print("完成！输出文件：")
for f in sorted(os.listdir(OUT_DIR)):
    if f.startswith('v4') or f.startswith('_验证'):
        fpath = os.path.join(OUT_DIR, f)
        if os.path.isfile(fpath):
            size = os.path.getsize(fpath)
            print(f"  {f}  ({size/1024:.1f} KB)")
        elif os.path.isdir(fpath):
            nfiles = len([x for x in os.listdir(fpath) if os.path.isfile(os.path.join(fpath, x))])
            print(f"  {f}/  ({nfiles} 个文件)")
