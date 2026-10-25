#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fill_template.py — project_info.json → 项目信息登记表模板 填写工具

输入: extract_project_info.py 产出的 project_info.json
      + 登记表模板.xlsx + 映射表 template_mapping.json
输出: 填好的 项目信息登记表.xlsx + 填写说明报告

设计原则:
    1. 本工具不知道图纸长什么样，只负责"把中立数据映射填进模板"
    2. 映射关系全部在 template_mapping.json 中，模板换版只改映射表
    3. 填写时保留模板原有内容（模板预填的默认值不覆盖空值）

用法:
    py fill_template.py <project_info.json> [--template 模板xlsx] [--mapping 映射表] [--out 输出xlsx]
"""
import sys
import os
import re
import json
from datetime import datetime

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PIPELINE_DIR = os.path.dirname(SCRIPT_DIR)
REFERENCES_DIR = os.path.join(PIPELINE_DIR, "references")

# [v2.1] 模板单一来源：权威模板在 03-方案编制流水线/references，02 通过相对路径引用
_TEMPLATE_NAME = "项目信息登记表模板.xlsx"
_T03_REFERENCES = os.path.join(os.path.dirname(PIPELINE_DIR), "03-方案编制流水线", "references")

def _find_template():
    """查找登记表模板：优先本工具 references（兼容旧布局），权威在 03"""
    for base in (REFERENCES_DIR, _T03_REFERENCES):
        p = os.path.join(base, _TEMPLATE_NAME)
        if os.path.exists(p):
            return p
    return os.path.join(_T03_REFERENCES, _TEMPLATE_NAME)

DEFAULT_TEMPLATE = _find_template()
DEFAULT_MAPPING = os.path.join(REFERENCES_DIR, "template_mapping.json")


def normalize_label(label):
    """标准化标签：去掉单位括号和常见前后缀，用于模糊匹配"""
    s = str(label)
    s = re.sub(r'（.*?）', '', s)
    s = re.sub(r'\(.*?\)', '', s)
    s = s.replace(' ', '')
    s = s.replace('\n', '')
    return s


# [v2.2] 占位假数据识别：模板预填的纯数字串/无意义短值（123/456/789 等）
_PLACEHOLDER_RE = re.compile(r'^\d{1,4}$')

def is_placeholder(value):
    """判定模板预填值是否为占位假数据（纯数字串或空）。
    占位值允许被图纸提取值覆盖；真实预填值（含中文/带单位）保留。
    """
    if value is None:
        return True
    s = str(value).strip()
    if not s:
        return True
    if _PLACEHOLDER_RE.match(s):
        return True
    # 单字符/标点
    if len(s) == 1 and not s.isdigit():
        return False
    return False


def get_nested(data, key_path):
    """按 'a.b.c' 路径取值，返回 None 表示无值"""
    cur = data
    for part in key_path.split('.'):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur


def apply_transform(value, transform):
    """按映射表 transform 处理值"""
    if not transform or value is None:
        return value
    v = str(value).strip()
    if transform == 'add_unit_m2':
        return v if re.search(r'm2|m²|㎡|平方米', v) else v + ' m²'
    if transform == 'add_unit_mm':
        return v if 'mm' in v else v + ' mm'
    if transform == 'add_unit_m':
        return v if re.search(r'\bm\b|米', v) else v + ' m'
    if transform == 'add_unit_kN':
        return v if re.search(r'kN|KN|千牛', v) else v + ' kN'
    if transform == 'add_unit_kPa':
        return v if re.search(r'kPa|KPa|千帕', v) else v + ' kPa'
    if transform == 'add_unit_s':
        return v if v.endswith('s') else v + ' s'
    return v


def load_mapping(mapping_path):
    with open(mapping_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def load_project_info(info_path):
    with open(info_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def collect_fill_values(info, mapping):
    """把 project_info + 映射表 展开为 [(label_norm, value, key, type)]"""
    values = []
    for m in mapping.get('mappings', []):
        if m.get('type') == 'building':
            values.append(('__BUILDINGS__', None, m.get('key'), 'building'))
            continue
        val = get_nested(info, m['key'])
        if val is None:
            continue
        # val 可能是 {value:..., desc:...} 结构 或 纯字符串
        raw = val.get('value') if isinstance(val, dict) else val
        if raw is None or raw == '':
            continue
        raw = apply_transform(raw, m.get('transform'))
        values.append((normalize_label(m['label']), str(raw), m['key'], m.get('type', 'value')))
    return values


def find_template_cells(wb, norm_label):
    """在模板中查找标签单元格（精确匹配优先，模糊次之）。
    返回 [(ws, row, col)] 候选列表
    """
    candidates = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if cell.value is None:
                    continue
                v = str(cell.value).strip()
                if not v or len(v) > 40:
                    continue
                nv = normalize_label(v)
                if nv == norm_label:
                    return [(ws, cell.row, cell.column, 'exact')]
                if len(nv) >= 4 and len(norm_label) >= 4 and (nv in norm_label or norm_label in nv):
                    candidates.append((ws, cell.row, cell.column, 'fuzzy'))
    return candidates


def fill_buildings(wb, info, fill_log):
    """填写单体建筑信息表"""
    buildings = info.get('buildings', [])
    if not buildings:
        return 0

    ws = None
    for s in wb.worksheets:
        if '单体' in s.title or '建筑信息' in s.title:
            ws = s
            break
    if ws is None:
        return 0

    # 表头行（含 单体名称/层数/高度/功能 等）
    header_row = None
    headers = {}
    for row in ws.iter_rows(min_row=1, max_row=6):
        row_vals = [c.value for c in row]
        if any('单体名称' in str(v) for v in row_vals if v):
            header_row = row[0].row
            for cell in row:
                if cell.value:
                    headers[cell.column] = normalize_label(str(cell.value))
            break
    if header_row is None:
        return 0

    col_name = next((c for c, h in headers.items() if '名称' in h or '单体' in h), 1)
    col_area = next((c for c, h in headers.items() if '面积' in h), None)
    col_layers = next((c for c, h in headers.items() if '层数' in h and '地下' not in h), None)
    col_ug = next((c for c, h in headers.items() if '层数' in h and '地下' in h), None)
    col_height = next((c for c, h in headers.items() if '高度' in h), None)
    col_struct = next((c for c, h in headers.items() if '结构' in h), None)
    col_func = next((c for c, h in headers.items() if '功能' in h), None)

    # 找到第一个空行
    start = header_row + 1
    existing_names = set()
    for row in ws.iter_rows(min_row=start, max_row=start + 30):
        v = row[col_name - 1].value if len(row) >= col_name else None
        if v:
            existing_names.add(normalize_label(str(v)))
        else:
            break

    count = 0
    r = start
    for b in buildings:
        name = b.get('name', '') if isinstance(b, dict) else str(b)
        if not name or normalize_label(name) in existing_names:
            continue
        ws.cell(row=r, column=col_name, value=name)
        if col_area and b.get('area'):
            ws.cell(row=r, column=col_area, value=str(b['area']))
        if col_layers and b.get('above_ground_floors'):
            ws.cell(row=r, column=col_layers, value=str(b['above_ground_floors']))
        if col_ug and b.get('underground_floors'):
            ws.cell(row=r, column=col_ug, value=str(b['underground_floors']))
        if col_height and b.get('height'):
            ws.cell(row=r, column=col_height, value=str(b['height']))
        if col_struct and b.get('structure'):
            ws.cell(row=r, column=col_struct, value=str(b['structure']))
        if col_func and b.get('func'):
            ws.cell(row=r, column=col_func, value=str(b['func']))
        fill_log.append(f"单体[{name}]: 层数={b.get('above_ground_floors','空')} 高度={b.get('height','空')} 功能={b.get('func','空')} 来源={b.get('source','')}")
        r += 1
        count += 1
    return count


def main():
    import argparse
    parser = argparse.ArgumentParser(description='project_info.json → 登记表模板 填写工具')
    parser.add_argument('info', help='extract_project_info.py 产出的 project_info.json')
    parser.add_argument('--template', default=DEFAULT_TEMPLATE, help='登记表模板xlsx路径')
    parser.add_argument('--mapping', default=DEFAULT_MAPPING, help='映射表json路径')
    parser.add_argument('--out', default='', help='输出xlsx路径')
    args = parser.parse_args()

    if not os.path.exists(args.info):
        print(f"错误: project_info.json 不存在 {args.info}")
        sys.exit(1)
    if not os.path.exists(args.template):
        print(f"错误: 模板不存在 {args.template}")
        sys.exit(1)

    print("=" * 60)
    print("project_info.json → 登记表模板 填写")
    print("=" * 60)

    print(f"\n[1/4] 加载数据")
    info = load_project_info(args.info)
    mapping = load_mapping(args.mapping)
    print(f"  project_info: {args.info}")
    print(f"  映射表: {args.mapping} ({len(mapping.get('mappings', []))} 条映射)")

    print(f"\n[2/4] 展开填写值")
    fill_values = collect_fill_values(info, mapping)
    print(f"  可填写: {len(fill_values)} 项")

    print(f"\n[3/4] 填写模板: {args.template}")
    import openpyxl
    wb = openpyxl.load_workbook(args.template)

    fill_log = []
    matched = 0
    unmatched = []

    for norm_label, value, key, ftype in fill_values:
        if ftype == 'building':
            continue
        cells = find_template_cells(wb, norm_label)
        if cells:
            ws, row, col, mode = cells[0]
            target = ws.cell(row=row, column=col + 1)
            cur = target.value
            # [v2.2] 占位假数据识别：模板预填值若是占位（纯数字串/空），用图纸提取值覆盖
            if is_placeholder(cur):
                if cur is not None:
                    fill_log.append(f"{norm_label} = {value}  [覆盖占位数据 '{cur}' -> {value}]")
                else:
                    fill_log.append(f"{norm_label} = {value}  [{mode}匹配 {ws.title}!{row}行]")
                target.value = value
                matched += 1
            else:
                # 真实预填值保留（模板优先），记录提取值供人工参考
                fill_log.append(f"{norm_label} 保留预填 '{cur}'（图纸提取 '{value}' 未覆盖）")
        else:
            unmatched.append((norm_label, value, key))

    building_count = fill_buildings(wb, info, fill_log)

    # 4. 保存
    if args.out:
        out_path = args.out
    else:
        info_dir = os.path.dirname(os.path.abspath(args.info))
        out_path = os.path.join(info_dir, '项目信息登记表（自动填写）.xlsx')
    wb.save(out_path)

    print(f"\n[4/4] 已保存: {out_path}")
    print(f"  填写字段: {matched} 项 | 单体: {building_count} 栋 | 未匹配模板: {len(unmatched)} 项")

    # 填写说明报告
    report_path = os.path.splitext(out_path)[0] + '_填写说明.md'
    with open(report_path, 'w', encoding='utf-8') as f:
        f.write(f"# 项目信息登记表自动填写说明\n\n")
        f.write(f"- 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        f.write(f"- 数据来源: {args.info}\n")
        f.write(f"- 模板: {args.template}\n")
        f.write(f"- 自动填写: {matched} 项 + {building_count} 栋单体\n\n")
        f.write("## 已填写字段\n\n")
        for line in fill_log:
            f.write(f"- {line}\n")
        f.write(f"\n## 已提取但模板无对应位置\n\n")
        if unmatched:
            for label, value, key in unmatched:
                f.write(f"- {label} ({key}) = {value}\n")
        else:
            f.write("- (无)\n")
        f.write(f"\n## 留空待人工填写\n\n")
        for mf in mapping.get('manual_fields', []):
            f.write(f"- {mf}\n")

    print(f"  填写说明: {report_path}")

    print("\n" + "=" * 60)
    print("填写摘要:")
    for line in fill_log[:30]:
        print(f"  ✓ {line}")
    if len(fill_log) > 30:
        print(f"  ... 共 {len(fill_log)} 条")
    if unmatched:
        print("未匹配模板:")
        for label, value, key in unmatched:
            print(f"  ⚠ {label} = {value} (模板无此字段: {key})")
    print("=" * 60)


if __name__ == '__main__':
    main()
