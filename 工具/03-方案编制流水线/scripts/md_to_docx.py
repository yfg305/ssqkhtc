"""
施工方案 Markdown → Word (.docx) 转换脚本
支持中文排版规范：宋体正文、黑体标题、标准页边距、表格、列表、图片占位符
"""

import re
import os
from datetime import date
from docx import Document
from docx.shared import Pt, Inches, Cm, RGBColor, Emu
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.section import WD_ORIENT
from docx.oxml.ns import qn, nsdecls
from docx.oxml import parse_xml


def set_cell_shading(cell, color):
    """设置单元格底色"""
    shading_elm = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{color}"/>')
    cell._tc.get_or_add_tcPr().append(shading_elm)


def md_to_docx(md_path, docx_path, project_name="", scheme_name="", clean=False):
    """
    将Markdown格式的施工方案转换为Word文档

    Args:
        md_path: Markdown文件路径
        docx_path: 输出的Word文档路径
        project_name: 项目名称（用于封面）
        scheme_name: 方案名称（用于封面）
        clean: [v2.2] True=交付版（去除【来源：xxx】等内部标注，可对外使用）；False=内部版（保留标注可审计）
    """
    doc = Document()

    # ============ 页面设置 ============
    for section in doc.sections:
        section.top_margin = Cm(2.54)
        section.bottom_margin = Cm(2.54)
        section.left_margin = Cm(3.17)
        section.right_margin = Cm(3.17)

    # ============ 样式设置 ============
    # 正文样式 - 宋体 小四 (12pt)
    style = doc.styles['Normal']
    font = style.font
    font.name = '宋体'
    font.size = Pt(12)
    style.element.rPr.rFonts.set(qn('w:eastAsia'), '宋体')
    pf = style.paragraph_format
    pf.line_spacing_rule = WD_LINE_SPACING.ONE_POINT_FIVE
    pf.space_after = Pt(0)
    pf.space_before = Pt(0)

    # 标题样式
    heading_configs = {
        1: {'font': '黑体', 'size': Pt(22), 'bold': True, 'align': WD_ALIGN_PARAGRAPH.CENTER},
        2: {'font': '黑体', 'size': Pt(18), 'bold': True, 'align': WD_ALIGN_PARAGRAPH.LEFT},
        3: {'font': '黑体', 'size': Pt(15), 'bold': True, 'align': WD_ALIGN_PARAGRAPH.LEFT},
        4: {'font': '黑体', 'size': Pt(14), 'bold': True, 'align': WD_ALIGN_PARAGRAPH.LEFT},
    }

    for level, config in heading_configs.items():
        try:
            heading_style = doc.styles[f'Heading {level}']
            heading_font = heading_style.font
            heading_font.name = config['font']
            heading_font.size = config['size']
            heading_font.bold = config['bold']
            heading_style.element.rPr.rFonts.set(qn('w:eastAsia'), config['font'])
            hpf = heading_style.paragraph_format
            hpf.alignment = config['align']
            hpf.space_before = Pt(12)
            hpf.space_after = Pt(6)
        except KeyError:
            pass

    # ============ 读取Markdown内容 ============
    with open(md_path, 'r', encoding='utf-8') as f:
        content = f.read()

    # [v2.2] 交付版去标注：移除【来源：xxx】【参数依据：xxx】等内部标注（保留正文）
    if clean:
        content = re.sub(r'【(?:来源|参数依据|数据来源|依据|引自|标注)[^】]*】', '', content)
        # 行内标注（（参数）来源：xxx）去除
        content = re.sub(r'[（(][^）)]*来源[：:][^）)]*[)）]', '', content)
        content = re.sub(r'[（(][^）)]*(?:参数依据|数据依据)[：:][^）)]*[)）]', '', content)
        # 清理连续空行
        content = re.sub(r'\n{3,}', '\n\n', content)

    # ============ 添加封面（可选） ============
    if project_name or scheme_name:
        # 添加几个空行
        for _ in range(6):
            doc.add_paragraph('')

        # 项目名称
        if project_name:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(project_name)
            run.font.name = '黑体'
            run.font.size = Pt(16)
            run.font.bold = True
            run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')

        # 空行
        doc.add_paragraph('')

        # 方案名称
        if scheme_name:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            scheme_name_display = scheme_name.replace('.md', '').replace('_', '')
            run = p.add_run(scheme_name_display)
            run.font.name = '黑体'
            run.font.size = Pt(22)
            run.font.bold = True
            run.element.rPr.rFonts.set(qn('w:eastAsia'), '黑体')

        # 空行
        for _ in range(3):
            doc.add_paragraph('')

        # 编制单位等信息
        today_str = date.today().strftime('%Y年%m月%d日')
        info_items = [
            ('编制单位', ''),
            ('编制人', ''),
            ('审核人', ''),
            ('审批人', ''),
            ('编制日期', today_str),
        ]
        for label, _ in info_items:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(f'{label}：_______________')
            run.font.name = '宋体'
            run.font.size = Pt(14)
            run.element.rPr.rFonts.set(qn('w:eastAsia'), '宋体')

        # 分页
        doc.add_page_break()

    # ============ 解析并生成正文 ============
    lines = content.split('\n')

    i = 0
    in_table = False
    table_data = []
    in_code_block = False
    in_list = False

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # 代码块
        if stripped.startswith('```'):
            in_code_block = not in_code_block
            i += 1
            continue
        if in_code_block:
            i += 1
            continue

        # 空行
        if stripped == '':
            # 表格结束
            if in_table and table_data:
                _create_table(doc, table_data)
                table_data = []
                in_table = False
            i += 1
            continue

        # 表格行
        if stripped.startswith('|') and stripped.endswith('|'):
            cells = [c.strip() for c in stripped.split('|')[1:-1]]
            # 跳过表头分隔行 (|---|---|)
            if re.match(r'^[\s\-:]+\|?$', stripped.replace('|', '').strip()):
                in_table = True
                i += 1
                continue
            table_data.append(cells)
            in_table = True
            i += 1
            continue

        # 表格结束处理
        if in_table and table_data:
            if not stripped.startswith('|'):
                _create_table(doc, table_data)
                table_data = []
                in_table = False
                # 不要 i++，让当前行继续处理

        # 图片处理：支持Markdown图片和占位符
        img_match = re.match(r'^!\[(.*?)\]\((.*?)\)$', stripped)
        if img_match:
            alt_text = img_match.group(1)
            img_path = img_match.group(2)
            # 尝试多种路径解析
            resolved = None
            candidates = [
                img_path,
                os.path.join(os.path.dirname(md_path), img_path),
                os.path.join(os.path.dirname(os.path.dirname(md_path)), img_path),
            ]
            for cand in candidates:
                abs_cand = os.path.abspath(cand)
                if os.path.exists(abs_cand):
                    resolved = abs_cand
                    break
            
            if resolved:
                try:
                    p = doc.add_paragraph()
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    run = p.add_run()
                    run.add_picture(resolved, width=Inches(5.5))
                    # 添加图名
                    if alt_text:
                        caption = doc.add_paragraph()
                        caption.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        cap_run = caption.add_run(f'图：{alt_text}')
                        cap_run.font.size = Pt(10)
                        cap_run.font.name = '宋体'
                        cap_run.element.rPr.rFonts.set(qn('w:eastAsia'), '宋体')
                except Exception as e:
                    # 图片插入失败，降级为文本
                    p = doc.add_paragraph()
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    run = p.add_run(f'[图片插入失败: {alt_text}]')
                    run.font.color.rgb = RGBColor(255, 0, 0)
                    run.font.italic = True
            else:
                # 图片文件不存在
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                run = p.add_run(f'[图片未找到: {alt_text}]')
                run.font.color.rgb = RGBColor(255, 0, 0)
                run.font.italic = True
            i += 1
            continue

        # 旧式图片占位符兼容
        if '【插入图片' in stripped:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(f'[{stripped}]')
            run.font.color.rgb = RGBColor(255, 0, 0)
            run.font.italic = True
            run.font.size = Pt(10)
            i += 1
            continue

        # 标题
        heading_match = re.match(r'^(#{1,4})\s+(.+)$', stripped)
        if heading_match:
            level = len(heading_match.group(1))
            text = heading_match.group(2)
            doc.add_heading(text, level=min(level, 4))
            i += 1
            continue

        # 无序列表
        if stripped.startswith('- ') or stripped.startswith('* '):
            text = re.sub(r'^[-*+]\s+', '', stripped)
            p = doc.add_paragraph(style='List Bullet')
            _add_runs(p, text)
            i += 1
            continue

        # 有序列表
        ordered_match = re.match(r'^\d+[\.\、\)]\s+(.+)$', stripped)
        if ordered_match:
            text = ordered_match.group(1)
            p = doc.add_paragraph(style='List Number')
            _add_runs(p, text)
            i += 1
            continue

        # 常规段落
        if stripped:
            p = doc.add_paragraph()
            _add_runs(p, stripped)
            # 设置首行缩进
            pf = p.paragraph_format
            pf.first_line_indent = Pt(24)

        i += 1

    # 处理末尾的表格
    if in_table and table_data:
        _create_table(doc, table_data)

    # ============ 保存 ============
    doc.save(docx_path)
    print(f'[OK] 已生成: {docx_path}')
    return docx_path


def _add_runs(p, text, base_bold=False):
    """把含 **粗体** 标记的文本写入段落，按标记交替设置加粗。

    修复点：原实现只在"常规段落"分支处理粗体，且是整段加粗；
    无序/有序列表分支直接 continue，导致 ** 原样写入 Word。
    """
    if not text:
        return
    for part in re.split(r'(\*\*.+?\*\*)', text):
        if not part:
            continue
        if len(part) > 4 and part.startswith('**') and part.endswith('**'):
            r = p.add_run(part[2:-2])
            r.bold = True
        else:
            r = p.add_run(part)
            if base_bold:
                r.bold = True


def _create_table(doc, table_data):
    """在Word文档中创建格式化表格"""
    if not table_data:
        return

    rows = len(table_data)
    cols = max(len(r) for r in table_data)

    table = doc.add_table(rows=rows, cols=cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.style = 'Table Grid'

    for row_idx, row_data in enumerate(table_data):
        for col_idx in range(cols):
            cell = table.cell(row_idx, col_idx)
            text = row_data[col_idx] if col_idx < len(row_data) else ''
            cell.text = ''
            _add_runs(cell.paragraphs[0], text)

            # 格式化
            for paragraph in cell.paragraphs:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                for run in paragraph.runs:
                    run.font.name = '宋体'
                    run.font.size = Pt(10)
                    run.element.rPr.rFonts.set(qn('w:eastAsia'), '宋体')

            # 表头行加粗+底色
            if row_idx == 0:
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.font.bold = True
                set_cell_shading(cell, 'D9E2F3')

    doc.add_paragraph('')  # 表后空行


def batch_convert(input_dir, output_dir, project_name="", clean=False):
    """批量转换目录下所有Markdown文件为Word文档"""
    import glob

    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    md_files = sorted(glob.glob(os.path.join(input_dir, '*.md')))

    # 排除非方案文件
    exclude_patterns = ['project_elements', 'scheme_list', 'review_report', 'index']
    md_files = [f for f in md_files
                if not any(p in os.path.basename(f) for p in exclude_patterns)]

    results = []
    for md_path in md_files:
        basename = os.path.basename(md_path)
        docx_name = basename.replace('.md', '.docx')
        docx_path = os.path.join(output_dir, docx_name)

        try:
            scheme_name = basename.replace('.md', '')
            md_to_docx(md_path, docx_path, project_name, scheme_name, clean=clean)
            results.append((basename, '成功'))
        except Exception as e:
            print(f'[FAIL] 转换失败: {basename} - {str(e)}')
            results.append((basename, f'失败: {str(e)}'))

    return results


def convert_dual_versions(md_path, output_dir, project_name="", scheme_name=""):
    """[v2.2] 双版本输出：内部版（带来源标注，可审计）+ 交付版（去标注，可对外）

    输出:
      {方案名}_内部版.docx   含【来源：xxx】标注，供内部审核/审计
      {方案名}_交付版.docx   去除标注的正式方案，可交付业主/监理
    """
    import glob

    if os.path.isdir(md_path):
        md_files = sorted(glob.glob(os.path.join(md_path, '*.md')))
        exclude_patterns = ['project_elements', 'scheme_list', 'review_report', 'index']
        md_files = [f for f in md_files
                    if not any(p in os.path.basename(f) for p in exclude_patterns)]
    else:
        md_files = [md_path]

    results = []
    for f in md_files:
        basename = os.path.basename(f)
        sname = scheme_name or basename.replace('.md', '')
        stem = os.path.splitext(basename)[0]
        # 内部版
        internal_path = os.path.join(output_dir, f'{stem}_内部版.docx')
        # 交付版
        deliver_path = os.path.join(output_dir, f'{stem}_交付版.docx')
        try:
            md_to_docx(f, internal_path, project_name, sname, clean=False)
            md_to_docx(f, deliver_path, project_name, sname, clean=True)
            results.append((basename, f'✅ 双版本: {stem}_内部版.docx + {stem}_交付版.docx'))
        except Exception as e:
            results.append((basename, f'失败: {str(e)}'))
    return results


if __name__ == '__main__':
    import sys
    import argparse

    parser = argparse.ArgumentParser(description='MD → Word 施工方案转换')
    parser.add_argument('input', help='输入目录或Markdown文件')
    parser.add_argument('output', help='输出目录')
    parser.add_argument('--project', default='', help='项目名称（封面用）')
    parser.add_argument('--clean', action='store_true', help='交付版：去除【来源】标注')
    parser.add_argument('--dual', action='store_true', help='双版本：内部版（带标注）+ 交付版（去标注）')
    args = parser.parse_args()

    if not os.path.exists(args.output):
        os.makedirs(args.output)

    if args.dual:
        results = convert_dual_versions(args.input, args.output, args.project)
        print(f'\n双版本转换完成: 共 {len(results)} 个文件')
        for name, status in results:
            print(f'  [{status}]')
    elif os.path.isdir(args.input):
        results = batch_convert(args.input, args.output, args.project, clean=args.clean)
        print(f'\n转换完成: 共 {len(results)} 个文件')
        for name, status in results:
            print(f'  [{status}] {name}')
    elif os.path.isfile(args.input):
        # [v2.3] 修复：单文件模式 docx_path 必须是文件路径（旧版误传目录导致 PermissionError）
        stem = os.path.splitext(os.path.basename(args.input))[0]
        docx_path = os.path.join(args.output, stem + '.docx')
        md_to_docx(args.input, docx_path, args.project, '', clean=args.clean)
    else:
        print(f'错误: 未找到输入路径 {args.input}')
        sys.exit(1)
