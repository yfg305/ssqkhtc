"""
读取施工方案项目信息登记表 Excel 模板，转换为结构化 Markdown 数据

用于 AI 流水线中解析用户填写的 .xlsx 登记表。
支持 9 个工作表的 label-value 和表格数据提取。

用法:
    python read_excel_template.py <Excel文件路径> [输出格式]

输出格式:
    markdown  - 结构化 Markdown（默认）
    json      - JSON 结构数据
    project   - 仅提取项目名称和核心要素（用于目录命名）
"""

import openpyxl
import sys
import os
import json
from datetime import datetime


def safe_str(val):
    """将单元格值转为字符串，None 转为空字符串"""
    if val is None:
        return ''
    if isinstance(val, (int, float)):
        if val == int(val):
            return str(int(val))
        return str(val)
    return str(val).strip()


def read_excel_sheets(excel_path):
    """读取 Excel 所有工作表，返回 {sheet_name: [row_values_list]}"""
    wb = openpyxl.load_workbook(excel_path, data_only=True)
    result = {}
    for sheet_name in wb.sheetnames:
        ws = wb[sheet_name]
        rows = []
        for row in ws.iter_rows(min_row=1, values_only=True):
            vals = [safe_str(v) for v in row]
            if any(vals):
                rows.append(vals)
        result[sheet_name] = rows
    wb.close()
    return result


def extract_project_name(sheets_data):
    """从项目基本信息表中提取项目全称"""
    if '项目基本信息' in sheets_data:
        for row in sheets_data['项目基本信息']:
            if len(row) >= 2 and '项目全称' in row[0]:
                return row[1] if row[1] else ''
    return ''


def to_markdown(sheets_data):
    """将工作表数据转为结构化 Markdown"""
    lines = []

    for sheet_name, rows in sheets_data.items():
        lines.append(f'# {sheet_name}')
        lines.append('')

        # 判断是否为表格型数据（多列，如单体建筑信息）
        max_cols = max(len(r) for r in rows) if rows else 0
        is_table = max_cols > 2

        if is_table and len(rows) > 1:
            # 表格型输出
            col_widths = []
            for ci in range(max_cols):
                col_widths.append(max(len(r[ci]) if ci < len(r) else 0 for r in rows))

            for ri, row in enumerate(rows):
                padded = []
                for ci in range(max_cols):
                    cell = row[ci] if ci < len(row) else ''
                    padded.append(cell)
                sep = ' | '
                lines.append('| ' + sep.join(padded) + ' |')
        else:
            # 标签-值型输出
            for row in rows:
                if len(row) >= 2:
                    label = row[0]
                    value = row[1]
                    if value:
                        lines.append(f'- **{label}**：{value}')
                    else:
                        lines.append(f'- **{label}**：（空）')
                elif len(row) == 1:
                    if row[0]:
                        lines.append(f'- {row[0]}')

        lines.append('')

    return '\n'.join(lines)


def to_json(sheets_data):
    """转为 JSON 结构"""
    return json.dumps(sheets_data, ensure_ascii=False, indent=2)


def to_project_summary(sheets_data):
    """提取项目名称和关键要素（用于目录命名和快速预览）"""
    project_name = extract_project_name(sheets_data)
    summary = {
        'project_name': project_name,
        'short_name': project_name.replace(' ', '').replace('项目', '')[:8] if project_name else 'default',
        'timestamp': datetime.now().strftime('%Y%m%d_%H%M%S'),
    }
    return summary


def main():
    if len(sys.argv) < 2:
        print("用法: python read_excel_template.py <Excel文件路径> [输出格式]")
        print("输出格式: markdown (默认) | json | project")
        sys.exit(1)

    excel_path = sys.argv[1]
    output_format = sys.argv[2] if len(sys.argv) > 2 else 'markdown'

    if not os.path.exists(excel_path):
        print(f"错误: 文件不存在 {excel_path}")
        sys.exit(1)

    try:
        sheets_data = read_excel_sheets(excel_path)
    except Exception as e:
        print(f"错误: 读取 Excel 失败 - {str(e)}")
        print("提示: 请确保文件为 .xlsx 格式，且未被其他程序占用")
        sys.exit(1)

    if output_format == 'json':
        print(to_json(sheets_data))
    elif output_format == 'project':
        summary = to_project_summary(sheets_data)
        print(json.dumps(summary, ensure_ascii=False))
    else:
        print(to_markdown(sheets_data))


if __name__ == '__main__':
    main()
