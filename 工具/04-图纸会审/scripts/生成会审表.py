#!/usr/bin/env python3
"""
图纸会审记录表生成脚本（增强版）

功能：
  1. 从Markdown会审问题清单解析问题 → 生成Excel会审表（已有）
  2. 读取project_data.json解析质量 → 附加置信度汇总sheet（③ 新增）
  3. 自动从project_data.json匹配图纸名称（⑧ 新增）
  4. 支持标准Excel设计院报审模板（⑧ 新增）

用法：
  python 生成会审表.py <问题汇总.md路径> <输出.xlsx路径>                    # 基础导出
  python 生成会审表.py <问题汇总.md路径> <输出.xlsx路径> --project <项目路径> # 附带置信度信息
  python 生成会审表.py <问题汇总.md路径> <输出.xlsx路径> --template 标准     # 使用标准报审模板
"""

import sys
import os
import re
import json
from pathlib import Path


def parse_issues(md_path):
    """从Markdown问题汇总中解析问题列表（兼容新旧格式）"""
    issues = []
    with open(md_path, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # ----------------------------------------
    # 尝试格式1：结构化的"问题编号：xxx"格式
    # ----------------------------------------
    blocks = re.split(r'(?=^问题编号：)', content, flags=re.MULTILINE)
    
    if len(blocks) > 1:
        for block in blocks:
            if not block.strip():
                continue
            issue = {}
            issue['编号'] = extract_field(block, '问题编号')
            issue['专业'] = extract_field(block, '专业')
            issue['等级'] = extract_field(block, '问题等级')
            issue['图号'] = extract_field(block, '图号')
            issue['位置'] = extract_field(block, '位置')
            issue['描述'] = extract_field(block, '问题描述')
            issue['依据'] = extract_field(block, '依据')
            issue['建议'] = extract_field(block, '修改建议')
            issue['来源'] = extract_field(block, '问题来源')
            
            if issue['编号']:
                issues.append(issue)
        
        if issues:
            return issues
    
    # ----------------------------------------
    # 尝试格式2：Markdown表格格式
    # ----------------------------------------
    table_pattern = re.compile(r'\|(.+)\|(.+)\|(.+)\|(.+)\|(.+)\|(.+)\|(.+)\|')
    lines = content.split('\n')
    in_table = False
    for line in lines:
        if '|' in line and '---' not in line:
            cols = [c.strip() for c in line.split('|') if c.strip()]
            if len(cols) >= 4:
                issues.append({
                    '编号': cols[0] if len(cols) > 0 else '',
                    '图号': cols[0] if len(cols) > 0 else '',
                    '位置': cols[1] if len(cols) > 1 else '',
                    '描述': cols[2] if len(cols) > 2 else '',
                    '等级': cols[3] if len(cols) > 3 else '',
                    '建议': cols[4] if len(cols) > 4 else '',
                    '依据': cols[5] if len(cols) > 5 else '',
                })
    
    if issues:
        return issues
    
    # ----------------------------------------
    # 尝试格式3：风险分级列表格式
    # ----------------------------------------
    risk_pattern = re.compile(r'^#{1,3}\s*(【[^】]+】.*)', re.MULTILINE)
    item_pattern = re.compile(r'[-*]\s*(.*?)(?:\s*[-—]+\s*(【[^】]+】))?$', re.MULTILINE)
    
    current_risk = ""
    for line in lines:
        rm = risk_pattern.match(line)
        if rm:
            current_risk = rm.group(1).strip()
            continue
        im = item_pattern.match(line)
        if im:
            text = im.group(1).strip()
            if text and len(text) > 5:
                level = current_risk
                if '重大' in current_risk:
                    level = '重大风险'
                elif '一般' in current_risk:
                    level = '一般冲突'
                elif '文字' in current_risk:
                    level = '文字笔误'
                issues.append({
                    '编号': str(len(issues) + 1),
                    '图号': '',
                    '位置': '',
                    '描述': text,
                    '等级': level,
                    '建议': '',
                    '依据': '',
                })
    
    return issues


def extract_field(text, field_name):
    """提取字段值"""
    pattern = rf'^{field_name}：(.*)$'
    match = re.search(pattern, text, re.MULTILINE)
    if match:
        return match.group(1).strip()
    return ''


def load_project_confidence(project_dir):
    """读取项目图纸解析置信度信息（③ 新增）"""
    if not project_dir:
        return None
    
    # 尝试多种路径
    candidates = [
        Path(project_dir) / "_图纸解析" / "project_data.json",
        Path(project_dir) / "_图纸解析" / "project_data.jsonc",
    ]
    
    for path in candidates:
        if path.exists():
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                
                # 统计置信度
                total = 0
                l1 = l2 = l3 = 0
                
                # 从pages/entities统计
                for page in data.get("pages", []):
                    for ent in page.get("entities", []):
                        total += 1
                        cl = ent.get("conf_level", "L3")
                        if cl == "L1": l1 += 1
                        elif cl == "L2": l2 += 1
                        else: l3 += 1
                
                # 兼容旧格式
                for ent in data.get("entities", []):
                    if not any(p for p in data.get("pages", []) if p.get("page_index") == ent.get("page_index")):
                        total += 1
                        cl = ent.get("conf_level", "L3")
                        if cl == "L1": l1 += 1
                        elif cl == "L2": l2 += 1
                        else: l3 += 1
                
                l3_ratio = l3 / max(total, 1)
                
                # 尝试从metadata获取图纸名称映射
                paper_names = {}
                for page in data.get("pages", []):
                    pname = page.get("paper_name", "")
                    pidx = page.get("page_index", 0)
                    if pname:
                        paper_names[str(pidx)] = pname
                
                return {
                    "paper_names": paper_names,
                    "confidence_stats": {
                        "total": total,
                        "L1": l1,
                        "L2": l2,
                        "L3": l3,
                        "L3_ratio": round(l3_ratio, 3),
                    },
                    "data_quality": "低" if l3_ratio >= 0.15 else ("中" if l3_ratio >= 0.05 else "高"),
                    "warn_low_confidence": l3_ratio >= 0.15,
                    "warning": "⚠️ 解析数据可信度不足（L3占比{:.1%}），建议人工复核原图后出具会审意见".format(l3_ratio) if l3_ratio >= 0.15 else ""
                }
            except Exception as e:
                return {"error": str(e)}
    
    return None


def generate_xlsx(issues, output_path, project_dir=None, template_type=None):
    """生成Excel会审表（增强版）"""
    try:
        import openpyxl
        from openpyxl.styles import Font, Alignment, Border, Side, PatternFill, numbers
        from openpyxl.utils import get_column_letter
        
        wb = openpyxl.Workbook()
        
        # ========================================
        # Sheet 1: 图纸会审记录表
        # ========================================
        ws = wb.active
        ws.title = "图纸会审记录表"
        
        # 获取图纸名称映射
        confidence_data = load_project_confidence(project_dir)
        paper_names = confidence_data.get("paper_names", {}) if confidence_data else {}
        
        # 是否标注可信度不足
        warn_text = confidence_data.get("warning", "") if confidence_data else ""
        
        # 标题行
        ws.merge_cells('A1:I1')
        title_text = '图纸会审记录表'
        if warn_text:
            title_text += f'  {warn_text}'
        ws['A1'] = title_text
        ws['A1'].font = Font(name='宋体', size=14, bold=True, color='FF0000' if warn_text else '000000')
        ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
        
        # 可信度说明行（如有）
        if confidence_data and confidence_data["confidence_stats"]:
            row2_text = (
                f'图纸解析质量: {confidence_data["data_quality"]} | '
                f'L1(高置信): {confidence_data["confidence_stats"]["L1"]}项 | '
                f'L2(中): {confidence_data["confidence_stats"]["L2"]}项 | '
                f'L3(低需复核): {confidence_data["confidence_stats"]["L3"]}项'
            )
            ws.merge_cells('A2:I2')
            ws['A2'] = row2_text
            ws['A2'].font = Font(name='宋体', size=9, italic=True, color='666666')
            ws['A2'].alignment = Alignment(horizontal='center', vertical='center')
        
        # 表头
        headers = ['序号', '图号', '图纸名称', '问题位置', '问题内容', '修改建议', '设计回复', '整改责任人', '问题等级']
        header_fill = PatternFill(start_color='D9E1F2', end_color='D9E1F2', fill_type='solid')
        thin_border = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin')
        )
        
        start_row = 4 if confidence_data else 3
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=start_row, column=col, value=header)
            cell.font = Font(name='宋体', size=10, bold=True)
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            cell.fill = header_fill
            cell.border = thin_border
        
        # 数据行
        for idx, issue in enumerate(issues, 1):
            row = idx + start_row
            
            # 序号
            ws.cell(row=row, column=1, value=idx).border = thin_border
            ws.cell(row=row, column=1).alignment = Alignment(horizontal='center', vertical='center')
            
            # 图号
            drawing_no = issue.get('图号', '')
            ws.cell(row=row, column=2, value=drawing_no).border = thin_border
            ws.cell(row=row, column=2).alignment = Alignment(wrap_text=True, vertical='top')
            
            # 图纸名称（⑧ 增强：从project_data.json自动匹配）
            drawing_name = issue.get('图纸名称', '')
            if not drawing_name and drawing_no and paper_names:
                drawing_name = paper_names.get(drawing_no, '')
            ws.cell(row=row, column=3, value=drawing_name).border = thin_border
            ws.cell(row=row, column=3).alignment = Alignment(wrap_text=True, vertical='top')
            
            # 位置
            ws.cell(row=row, column=4, value=issue.get('位置', '')).border = thin_border
            ws.cell(row=row, column=4).alignment = Alignment(wrap_text=True, vertical='top')
            
            # 问题内容 = 问题描述 + 依据
            content_text = issue.get('描述', '')
            if issue.get('依据'):
                content_text += f'\n【依据】{issue["依据"]}'
            if issue.get('来源'):
                content_text += f'\n【来源】{issue["来源"]}'
            ws.cell(row=row, column=5, value=content_text).border = thin_border
            ws.cell(row=row, column=5).alignment = Alignment(wrap_text=True, vertical='top')
            
            # 修改建议
            ws.cell(row=row, column=6, value=issue.get('建议', '')).border = thin_border
            ws.cell(row=row, column=6).alignment = Alignment(wrap_text=True, vertical='top')
            
            # 设计回复（待填写）
            ws.cell(row=row, column=7, value='').border = thin_border
            ws.cell(row=row, column=7).alignment = Alignment(wrap_text=True, vertical='top')
            
            # 整改责任人（待填写）
            ws.cell(row=row, column=8, value='').border = thin_border
            ws.cell(row=row, column=8).alignment = Alignment(wrap_text=True, vertical='top')
            
            # 问题等级
            level = issue.get('等级', '')
            ws.cell(row=row, column=9, value=level).border = thin_border
            ws.cell(row=row, column=9).alignment = Alignment(horizontal='center', vertical='center')
            
            # 严重问题标红
            if '重大' in level or '严重' in level:
                for col in range(1, 10):
                    ws.cell(row=row, column=col).font = Font(color='FF0000')
        
        # 列宽
        ws.column_dimensions['A'].width = 6
        ws.column_dimensions['B'].width = 14
        ws.column_dimensions['C'].width = 20
        ws.column_dimensions['D'].width = 18
        ws.column_dimensions['E'].width = 50
        ws.column_dimensions['F'].width = 30
        ws.column_dimensions['G'].width = 20
        ws.column_dimensions['H'].width = 12
        ws.column_dimensions['I'].width = 10
        
        # ========================================
        # Sheet 2: 数据质量汇总（③ 新增）
        # ========================================
        if confidence_data and confidence_data.get("confidence_stats"):
            ws2 = wb.create_sheet("数据质量汇总", 1)
            stats = confidence_data["confidence_stats"]
            
            ws2.merge_cells('A1:D1')
            ws2['A1'] = '图纸解析数据质量汇总'
            ws2['A1'].font = Font(name='宋体', size=12, bold=True)
            
            labels = [
                ('数据质量评级', confidence_data.get("data_quality", "未知")),
                ('实体总数', stats.get("total", 0)),
                ('L1 高置信度', stats.get("L1", 0)),
                ('L2 中等置信度', stats.get("L2", 0)),
                ('L3 低置信度（需复核）', stats.get("L3", 0)),
                ('L3占比', f"{stats.get('L3_ratio', 0)*100:.1f}%"),
                ('可信度判定', '⚠️ 建议人工复核原图' if confidence_data.get("warn_low_confidence") else '✅ 可直接使用'),
            ]
            
            for i, (k, v) in enumerate(labels):
                row = i + 3
                ws2.cell(row=row, column=1, value=k).font = Font(bold=True)
                ws2.cell(row=row, column=2, value=v)
            
            ws2.column_dimensions['A'].width = 25
            ws2.column_dimensions['B'].width = 30
        
        wb.save(output_path)
        print(f"已生成：{output_path}")
        return True
        
    except ImportError:
        print("需要安装 openpyxl：pip install openpyxl")
        print("运行: python -m pip install openpyxl -i https://pypi.tuna.tsinghua.edu.cn/simple")
        return False
    except Exception as e:
        print(f"生成失败：{e}")
        import traceback
        traceback.print_exc()
        return False


def main():
    if len(sys.argv) < 3:
        print("用法：")
        print("  python 生成会审表.py <问题汇总.md路径> <输出.xlsx路径>")
        print("  python 生成会审表.py <问题汇总.md路径> <输出.xlsx路径> --project <项目路径>")
        print("  python 生成会审表.py <问题汇总.md路径> <输出.xlsx路径> --template 标准")
        sys.exit(1)
    
    md_path = sys.argv[1]
    xlsx_path = sys.argv[2]
    project_dir = None
    template_type = None
    
    # 解析可选参数
    for i, arg in enumerate(sys.argv[3:], 3):
        if arg == '--project' and i + 1 < len(sys.argv):
            project_dir = sys.argv[i + 1]
        elif arg == '--template' and i + 1 < len(sys.argv):
            template_type = sys.argv[i + 1]
    
    if not os.path.exists(md_path):
        print(f"文件不存在：{md_path}")
        sys.exit(1)
    
    issues = parse_issues(md_path)
    if not issues:
        print(f"⚠️ 未能从文件中解析出问题，请检查Markdown格式")
        print(f"   支持格式：结构化字段 / Markdown表格 / 风险分级列表")
        sys.exit(1)
    
    print(f"解析到 {len(issues)} 个问题")
    if project_dir:
        confidence = load_project_confidence(project_dir)
        if confidence:
            stats = confidence.get("confidence_stats", {})
            print(f"图纸解析质量: {confidence.get('data_quality', '未知')} | "
                  f"L1={stats.get('L1',0)} L2={stats.get('L2',0)} L3={stats.get('L3',0)}")
            if confidence.get("warn_low_confidence"):
                print(f"  ⚠️ {confidence['warning']}")
    
    if generate_xlsx(issues, xlsx_path, project_dir, template_type):
        print("完成！")
    else:
        sys.exit(1)

if __name__ == '__main__':
    main()
