#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_full_project_data.py — 登记表 → full_project_data.json 合并器（v1.0）

【为什么需要这个脚本】
03 方案编制流水线（scheme_generator → content_generator.build_context）吃的是
full_project_data.json，其结构为：
    {project: {键值对}, buildings: [{name,area,floors,height,func}], structure:{}, geology:{}, mep:{} ...}

而 01 图纸解析产出的是 project_data.json（schema v1.1，project 是字符串项目名），
02 自动填表产出的是 project_info.json（中立字段，带置信度）。
三者 schema 各不相同，中间缺一个"合并"环节 —— 本脚本补的正是这一环。

【数据来源与优先级】
  登记表 xlsx（人工填写，权威）  >  project_info.json（图纸提取，补空缺）
  即：登记表已有值不覆盖，只补登记表留空的字段。

用法:
  py scripts/build_full_project_data.py --excel <登记表.xlsx> --out full_project_data.json
  py scripts/build_full_project_data.py --excel <登记表.xlsx> --project-info <project_info.json> --out xxx.json
  py scripts/build_full_project_data.py --check <full_project_data.json>   # 校验结构是否满足 03 需要
"""
import os, sys, json, argparse
from datetime import datetime

try:
    import openpyxl
except ImportError:
    openpyxl = None


# ════════════════════════════════════════════════════════════════
# 分节标题识别：这些行不是字段，是章节标题
# ════════════════════════════════════════════════════════════════
SECTION_PREFIX = ('一、', '二、', '三、', '四、', '五、', '六、', '七、', '八、',
                  '九、', '十、', '十一、', '十二、', '十三、', '十四、', '十五、')


def is_section_label(label):
    """判断 A 列是否为章节标题而非字段名"""
    if not label:
        return True
    s = label.strip()
    if s.startswith(SECTION_PREFIX):
        return True
    # "8.1 给排水系统" / "1.1 xxx" 这种小节标题
    head = s.split(' ')[0]
    if head and head[0].isdigit() and '.' in head and not s.replace('.', '').replace(' ', '').isdigit():
        if len(s) <= 12 and '（' not in s:
            return True
    return False


def safe_cell(v):
    if v is None:
        return ''
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return str(v).strip()


def read_sheets(xlsx_path):
    """读取工作簿，返回 {sheet_name: [[cell_str, ...], ...]}"""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    out = {}
    for sn in wb.sheetnames:
        ws = wb[sn]
        rows = []
        for row in ws.iter_rows(min_row=1, values_only=True):
            vals = [safe_cell(v) for v in row]
            while vals and vals[-1] == '':
                vals.pop()
            if any(vals):
                rows.append(vals)
        out[sn] = rows
    wb.close()
    return out


def pairs_from_sheet(rows):
    """label-value 型工作表 → {label: value}（跳过章节标题与空值行）"""
    d = {}
    for row in rows:
        if len(row) < 2:
            continue
        label, value = row[0].strip(), row[1].strip()
        if not label or not value:
            continue
        if is_section_label(label):
            continue
        # 去掉 label 里的单位后缀干扰，保留原样作为键（03 只做展示）
        d[label] = value
    return d


def buildings_from_sheet(rows):
    """单体建筑信息表 → [{name, area, floors, height, func, ...}]"""
    if not rows:
        return []
    # 找表头行：含"单体名称"的那一行
    header_idx, header = None, None
    for i, row in enumerate(rows):
        if row and '单体名称' in row[0]:
            header_idx, header = i, row[:]
            break
    if header is None:
        return []

    def col(*keys):
        for k in keys:
            for j, h in enumerate(header):
                if k in h:
                    return j
        return None

    ci_name = col('单体名称', '名称')
    ci_area = col('建筑面积')
    ci_fg = col('层数(地上)', '地上')
    ci_bg = col('层数(地下)', '地下')
    ci_h = col('建筑高度', '高度')
    ci_st = col('结构类型')
    ci_fd = col('基础形式')
    ci_el = col('标高')
    ci_fn = col('主要功能', '功能')

    def get(row, idx):
        if idx is None or idx >= len(row):
            return ''
        v = row[idx].strip()
        return '' if v.startswith('说明') else v

    out = []
    for row in rows[header_idx + 1:]:
        if not row or not row[0].strip():
            continue
        name = get(row, ci_name)
        if not name or name.startswith('说明') or name.startswith('注'):
            continue
        out.append({
            'name': name,
            'area': get(row, ci_area),
            'floors': get(row, ci_fg),
            'floors_below': get(row, ci_bg),
            'height': get(row, ci_h),
            'structure_type': get(row, ci_st),
            'foundation': get(row, ci_fd),
            'elevation': get(row, ci_el),
            'func': get(row, ci_fn),
        })
    return out


def build(xlsx_path, project_info_path=None):
    if openpyxl is None:
        raise RuntimeError('缺少 openpyxl，请先 pip install openpyxl')
    if not os.path.exists(xlsx_path):
        raise FileNotFoundError('登记表不存在: %s' % xlsx_path)

    sh = read_sheets(xlsx_path)
    g = lambda *names: next((sh[n] for n in names if n in sh), [])

    data = {
        'schema_version': '1.0-full-project-data',
        'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'source_excel': xlsx_path,
        'project': pairs_from_sheet(g('项目基本信息')),
        'buildings': buildings_from_sheet(g('单体建筑信息')),
        'structure': pairs_from_sheet(g('结构设计参数')),
        'geology': pairs_from_sheet(g('地质条件')),
        'environment': pairs_from_sheet(g('周边环境与场地', '周边环境与场地条件')),
        'temp_facility': pairs_from_sheet(g('临设与机械')),
        'mep': pairs_from_sheet(g('机电各专业')),
        'organization': pairs_from_sheet(g('组织与材料')),
        'special_schemes': pairs_from_sheet(g('专项方案要求')),
    }

    # ── 合并 project_info.json（图纸提取结果，只补空缺）──
    if project_info_path and os.path.exists(project_info_path):
        try:
            pi = json.load(open(project_info_path, encoding='utf-8'))
            filled = []
            proj = pi.get('project', {}) or {}
            for key, wrap in proj.items():
                val = wrap.get('value') if isinstance(wrap, dict) else wrap
                if not val:
                    continue
                # 目标字段名映射（project_info 用英文键）
                target = {'name': '项目全称', 'drawing_code': '图纸编号',
                          'scale': '图纸比例', 'drawing_date': '图纸日期'}.get(key)
                if target and not data['project'].get(target):
                    data['project'][target] = str(val).strip()
                    filled.append(target)
            # 单体补空缺
            if not data['buildings']:
                for b in pi.get('buildings', []) or []:
                    if b.get('name'):
                        data['buildings'].append({
                            'name': b.get('name', ''), 'area': b.get('area', ''),
                            'floors': b.get('above_ground_floors', ''),
                            'floors_below': '', 'height': b.get('height', ''),
                            'structure_type': '', 'foundation': '',
                            'elevation': '', 'func': b.get('func', ''),
                        })
            data['merged_from_project_info'] = filled
        except Exception as e:
            data['merge_warning'] = 'project_info 合并失败: %s' % e

    return data


def check(path):
    """校验 full_project_data.json 是否满足 03 build_context 的期望"""
    d = json.load(open(path, encoding='utf-8'))
    issues = []
    proj = d.get('project')
    if not isinstance(proj, dict):
        issues.append('project 必须是 dict（当前 %s）—— 03 会崩' % type(proj).__name__)
    bl = d.get('buildings')
    if not isinstance(bl, list):
        issues.append('buildings 必须是 list（当前 %s）' % type(bl).__name__)
    for k in ('structure', 'geology', 'mep'):
        if not isinstance(d.get(k, {}), dict):
            issues.append('%s 必须是 dict' % k)
    print('文件:', path)
    print('project 字段数:', len(proj) if isinstance(proj, dict) else '-')
    print('单体数:', len(bl) if isinstance(bl, list) else '-')
    for k in ('structure', 'geology', 'mep', 'environment', 'organization', 'special_schemes'):
        v = d.get(k) or {}
        print('  %-18s %d 项' % (k, len(v) if isinstance(v, dict) else 0))
    if issues:
        print('\n❌ 不满足 03 契约:')
        for i in issues:
            print('   -', i)
        return False
    print('\n✅ 满足 03 build_context 契约')
    return True


def main():
    ap = argparse.ArgumentParser(description='登记表 → full_project_data.json 合并器')
    ap.add_argument('--excel', help='项目信息登记表 xlsx 路径')
    ap.add_argument('--project-info', default='', help='可选：02 提取的 project_info.json（补空缺）')
    ap.add_argument('--out', default='full_project_data.json', help='输出路径')
    ap.add_argument('--check', default='', help='校验已有 full_project_data.json')
    args = ap.parse_args()

    if args.check:
        sys.exit(0 if check(args.check) else 1)

    if not args.excel:
        ap.print_help()
        print('\n错误：缺少 --excel 或 --check')
        sys.exit(2)

    data = build(args.excel, args.project_info or None)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print('✅ 已生成:', args.out)
    print('   项目字段 %d 项 / 单体 %d 个 / 结构 %d 项 / 地质 %d 项 / 机电 %d 项'
          % (len(data['project']), len(data['buildings']), len(data['structure']),
             len(data['geology']), len(data['mep'])))
    if data.get('merged_from_project_info'):
        print('   图纸数据补充字段:', ', '.join(data['merged_from_project_info']))


if __name__ == '__main__':
    main()
