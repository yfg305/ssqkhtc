"""
生成施工方案项目信息登记表 Excel 模板
"""

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
import os

def create_template(output_path):
    wb = openpyxl.Workbook()

    # ==================== 样式定义 ====================
    header_font = Font(name='微软雅黑', size=14, bold=True, color='FFFFFF')
    section_font = Font(name='微软雅黑', size=11, bold=True, color='FFFFFF')
    label_font = Font(name='微软雅黑', size=10, bold=True)
    cell_font = Font(name='微软雅黑', size=10)
    note_font = Font(name='微软雅黑', size=9, italic=True, color='888888')

    header_fill = PatternFill(start_color='2F5496', end_color='2F5496', fill_type='solid')
    section_fill = PatternFill(start_color='4472C4', end_color='4472C4', fill_type='solid')
    label_fill = PatternFill(start_color='D6E4F0', end_color='D6E4F0', fill_type='solid')
    input_fill = PatternFill(start_color='FFFFFF', end_color='FFFFFF', fill_type='solid')
    note_fill = PatternFill(start_color='FFF2CC', end_color='FFF2CC', fill_type='solid')

    center_align = Alignment(horizontal='center', vertical='center', wrap_text=True)
    left_align = Alignment(horizontal='left', vertical='center', wrap_text=True)

    thin_border = Border(
        left=Side(style='thin', color='B4C6E7'),
        right=Side(style='thin', color='B4C6E7'),
        top=Side(style='thin', color='B4C6E7'),
        bottom=Side(style='thin', color='B4C6E7')
    )

    def style_cell(ws, row, col, value, font=None, fill=None, alignment=None):
        cell = ws.cell(row=row, column=col, value=value)
        cell.font = font or cell_font
        cell.fill = fill or PatternFill()
        cell.alignment = alignment or left_align
        cell.border = thin_border
        return cell

    def write_section_header(ws, row, col_span, title):
        """写入区域标题行（合并单元格）"""
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=col_span)
        cell = ws.cell(row=row, column=1, value=title)
        cell.font = section_font
        cell.fill = section_fill
        cell.alignment = center_align
        cell.border = thin_border
        for c in range(2, col_span + 1):
            ws.cell(row=row, column=c).border = thin_border
            ws.cell(row=row, column=c).fill = section_fill

    def write_label_value(ws, row, label, value="", col_span=2):
        """写入一行：左侧标签（淡蓝底），右侧填写区（白底）"""
        style_cell(ws, row, 1, label, label_font, label_fill, left_align)
        style_cell(ws, row, 2, value, cell_font, input_fill, left_align)

    def write_note(ws, row, text, col_span=2):
        """写入提示行"""
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=col_span)
        style_cell(ws, row, 1, text, note_font, note_fill, left_align)
        for c in range(2, col_span + 1):
            ws.cell(row=row, column=c).border = thin_border
            ws.cell(row=row, column=c).fill = note_fill

    # ==================== Sheet 1: 项目基本信息 ====================
    ws1 = wb.active
    ws1.title = '项目基本信息'

    col_widths_1 = [30, 50]
    for i, w in enumerate(col_widths_1, 1):
        ws1.column_dimensions[get_column_letter(i)].width = w

    # 标题
    ws1.merge_cells('A1:B1')
    c = ws1.cell(row=1, column=1, value='S2地块项目 信息登记表')
    c.font = header_font
    c.fill = header_fill
    c.alignment = center_align
    c.border = thin_border
    ws1.cell(row=1, column=2).border = thin_border
    ws1.cell(row=1, column=2).fill = header_fill

    write_note(ws1, 2, '填写说明：有的填，没有的留空。后期补充任何内容，对应方案会自动更新。')

    row = 4
    write_section_header(ws1, row, 2, '一、项目基本信息')
    items = [
        ('项目全称', ''),
        ('建设地点', '广东省珠海市'),
        ('建设单位', ''),
        ('设计单位', ''),
        ('勘察单位', '陕西工程勘察研究院有限公司'),
        ('监理单位', ''),
        ('施工单位', ''),
        ('总建筑面积（m²）', '223941.75'),
        ('占地面积（m²）', ''),
        ('结构形式', '框架、剪力墙结构'),
        ('设计使用年限', '50年'),
        ('抗震设防烈度', '7度'),
        ('建筑抗震设防类别', ''),
        ('结构安全等级', '二级'),
        ('耐火等级', '一级'),
        ('合同工期（日历天）', ''),
        ('开工日期', '2024年7月18日'),
        ('竣工日期', ''),
        ('总工期', '18个月'),
        ('质量目标', ''),
        ('安全目标', ''),
        ('文明施工目标', ''),
        ('绿色建筑目标', ''),
    ]
    for r, (label, val) in enumerate(items, row + 1):
        write_label_value(ws1, r, label, val)

    # ==================== Sheet 2: 单体建筑信息 ====================
    ws2 = wb.create_sheet('单体建筑信息')

    col_widths_2 = [22, 14, 12, 10, 14, 18, 16, 16, 18]
    for i, w in enumerate(col_widths_2, 1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    ws2.merge_cells('A1:I1')
    c = ws2.cell(row=1, column=1, value='各单体建筑信息（可增减行）')
    c.font = header_font
    c.fill = header_fill
    c.alignment = center_align

    headers = ['单体名称', '建筑面积(m²)', '层数(地上)', '层数(地下)', '建筑高度(m)',
               '结构类型', '基础形式', '±0.00绝对标高', '主要功能']
    for ci, h in enumerate(headers, 1):
        style_cell(ws2, 2, ci, h, label_font, section_fill, center_align)

    buildings = [
        ('1号生产用房', '50840.10', '3/6/9（不规则）', '0', '25/43/59.5', '框架-剪力墙', '', '', '生产用房'),
        ('2号生产用房', '70583.01', '9', '0', '60.30', '框架-剪力墙', '', '13.000m', '生产用房'),
        ('3号生产用房', '40706.07', '9', '0', '60.20', '框架-剪力墙', '', '13.000m', '生产用房'),
        ('宿舍主楼', '32117.75', '15', '0', '58.50', '框架-剪力墙', '', '12.700m', '宿舍'),
        ('宿舍配套食堂', '', '2', '0', '10.30', '', '', '', '食堂'),
        ('地下室', '29694.82', '0', '1', '', '', '', '13.000m', '人防/车库/设备房'),
    ]
    for ri, b in enumerate(buildings, 3):
        for ci, v in enumerate(b, 1):
            style_cell(ws2, ri, ci, v, cell_font, input_fill, center_align)

    # 说明行
    write_note(ws2, 10, '说明：首层层高/标准层层高等参数在下方"结构设计参数"表中填写', 9)

    # ==================== Sheet 3: 结构设计参数 ====================
    ws3 = wb.create_sheet('结构设计参数')

    col_widths_3 = [30, 50]
    for i, w in enumerate(col_widths_3, 1):
        ws3.column_dimensions[get_column_letter(i)].width = w

    ws3.merge_cells('A1:B1')
    c = ws3.cell(row=1, column=1, value='结构设计参数')
    c.font = header_font
    c.fill = header_fill
    c.alignment = center_align

    write_section_header(ws3, 3, 2, '三、结构设计参数')
    struct_items = [
        ('基础类型', '桩基+底板 / 天然基础+筏板'),
        ('桩基类型（预制管桩/灌注桩）', ''),
        ('桩径（mm）', ''),
        ('桩长（m）', ''),
        ('单桩承载力特征值（kN）', ''),
        ('筏板厚度（mm）', ''),
        ('底板厚度（mm）', ''),
        ('混凝土强度等级（基础）', ''),
        ('混凝土强度等级（柱/墙）', ''),
        ('混凝土强度等级（梁/板）', ''),
        ('混凝土强度等级（地下室）', ''),
        ('抗渗等级', ''),
        ('钢筋级别', ''),
        ('钢筋连接方式', ''),
        ('砌体材料', ''),
        ('砂浆强度等级', ''),
        ('钢结构用钢型号', ''),
        ('最大跨度（m）', ''),
        ('最大悬挑长度（m）', ''),
        ('转换层位置', ''),
        ('后浇带位置', ''),
        ('变形缝位置', ''),
        ('首层层高（m）', ''),
        ('标准层层高（m）', ''),
        ('屋面做法', ''),
        ('外墙做法', ''),
    ]
    for r, (label, val) in enumerate(struct_items, 4):
        write_label_value(ws3, r, label, val)

    # ==================== Sheet 4: 地质条件 ====================
    ws4 = wb.create_sheet('地质条件')

    col_widths_4 = [22, 50]
    for i, w in enumerate(col_widths_4, 1):
        ws4.column_dimensions[get_column_letter(i)].width = w

    ws4.merge_cells('A1:B1')
    c = ws4.cell(row=1, column=1, value='地质条件')
    c.font = header_font
    c.fill = header_fill
    c.alignment = center_align

    write_section_header(ws4, 3, 2, '四、地质条件')
    geo_items = [
        ('勘察报告名称', '三溪科创小镇SX-18用地产业用房建设项目岩土工程勘察报告'),
        ('勘察单位', '陕西工程勘察研究院有限公司'),
    ]
    for r, (label, val) in enumerate(geo_items, 4):
        write_label_value(ws4, r, label, val)

    write_section_header(ws4, 7, 2, '土层分布')
    soil_layers = [
        ('①-1 杂填土', '松散，含混凝土块/黏性土/碎石/回填砂，未完成自重固结'),
        ('①-2 素填土', '松散，黏性土/风化土回填，未完成自重固结'),
        ('② 粉质黏土', '饱和，可塑'),
        ('③ 砂质黏性土', '硬塑，遇水易软化（花岗岩残积土）'),
        ('④-1 全风化花岗岩', '硬土状，遇水易软化崩解'),
        ('④-2 强风化花岗岩', '坚硬土状，遇水易软化'),
        ('④-3 破碎中风化花岗岩', '破碎、软岩，V类'),
        ('④-4 中风化花岗岩', '较破碎'),
    ]
    for r, (label, val) in enumerate(soil_layers, 8):
        write_label_value(ws4, r, label, val)

    write_section_header(ws4, 17, 2, '地下水与岩土参数')
    geo_params = [
        ('地下水位埋深（m）', ''),
        ('地下水类型', ''),
        ('场地类别', ''),
        ('设计基本地震加速度', ''),
        ('设计地震分组', ''),
        ('特征周期（s）', ''),
        ('地基承载力特征值（kPa）', ''),
        ('桩端持力层', ''),
        ('液化判别', ''),
        ('腐蚀性评价', ''),
    ]
    for r, (label, val) in enumerate(geo_params, 18):
        write_label_value(ws4, r, label, val)

    # ==================== Sheet 5: 周边环境与场地 ====================
    ws5 = wb.create_sheet('周边环境与场地')

    col_widths_5 = [22, 50]
    for i, w in enumerate(col_widths_5, 1):
        ws5.column_dimensions[get_column_letter(i)].width = w

    ws5.merge_cells('A1:B1')
    c = ws5.cell(row=1, column=1, value='周边环境与施工场地条件')
    c.font = header_font
    c.fill = header_fill
    c.alignment = center_align

    write_section_header(ws5, 3, 2, '五、周边环境与场地条件')
    env_items = [
        ('场地周边道路情况', ''),
        ('周边既有建筑', ''),
        ('地下管线分布', ''),
        ('施工可用地面积（m²）', ''),
        ('施工出入口位置', ''),
        ('围墙范围', ''),
        ('场地内障碍物', ''),
        ('相邻地块情况', ''),
    ]
    for r, (label, val) in enumerate(env_items, 4):
        write_label_value(ws5, r, label, val)

    # ==================== Sheet 6: 施工临设与机械 ====================
    ws6 = wb.create_sheet('临设与机械')

    col_widths_6 = [22, 50]
    for i, w in enumerate(col_widths_6, 1):
        ws6.column_dimensions[get_column_letter(i)].width = w

    ws6.merge_cells('A1:B1')
    c = ws6.cell(row=1, column=1, value='施工临时设施与大型机械')
    c.font = header_font
    c.fill = header_fill
    c.alignment = center_align

    write_section_header(ws6, 3, 2, '六、施工临时设施')
    temp_items = [
        ('施工用电容量（kVA）', ''),
        ('变压器位置', ''),
        ('施工用水管径', ''),
        ('供水接驳点位置', ''),
        ('排水接驳点', ''),
        ('办公区位置及面积', ''),
        ('生活区位置及面积', ''),
        ('钢筋加工棚位置', ''),
        ('木工加工棚位置', ''),
        ('材料堆场位置', ''),
        ('现场道路布置', ''),
        ('大门位置及数量', ''),
    ]
    for r, (label, val) in enumerate(temp_items, 4):
        write_label_value(ws6, r, label, val)

    write_section_header(ws6, 17, 2, '七、大型机械设备')
    mech_items = [
        ('塔吊型号及数量', ''),
        ('塔吊臂长（m）', ''),
        ('塔吊基础形式', ''),
        ('施工升降机型号及数量', ''),
        ('汽车吊吨位', ''),
        ('混凝土泵车', ''),
        ('挖机数量', ''),
    ]
    for r, (label, val) in enumerate(mech_items, 18):
        write_label_value(ws6, r, label, val)

    # ==================== Sheet 7: 机电各专业 ====================
    ws7 = wb.create_sheet('机电各专业')

    col_widths_7 = [22, 50]
    for i, w in enumerate(col_widths_7, 1):
        ws7.column_dimensions[get_column_letter(i)].width = w

    ws7.merge_cells('A1:B1')
    c = ws7.cell(row=1, column=1, value='机电各专业概况')
    c.font = header_font
    c.fill = header_fill
    c.alignment = center_align

    systems = {
        '八、机电各专业概况': None,
        '8.1 给排水系统': [
            ('给水系统形式', ''),
            ('排水系统形式', ''),
            ('消防给水系统', ''),
            ('雨水系统', ''),
            ('管材类型', ''),
        ],
        '8.2 电气系统': [
            ('供电负荷等级', ''),
            ('变配电室位置', ''),
            ('高低压配电柜', ''),
            ('柴油发电机', ''),
            ('防雷等级', ''),
            ('弱电系统', ''),
        ],
        '8.3 暖通空调': [
            ('空调系统形式', ''),
            ('通风系统', ''),
            ('防排烟系统', ''),
            ('制冷机房位置', ''),
        ],
        '8.4 消防系统': [
            ('消防系统形式', ''),
            ('消防水池位置', ''),
            ('消防水泵房', ''),
            ('喷淋系统', ''),
            ('火灾报警系统', ''),
        ],
        '8.5 智能化系统': [
            ('智能化系统内容', ''),
        ],
    }

    row = 3
    for section, items in systems.items():
        if items is None:
            write_section_header(ws7, row, 2, section)
            row += 1
        elif section:
            write_section_header(ws7, row, 2, section)
            row += 1
            for label, val in items:
                write_label_value(ws7, row, label, val)
                row += 1

    # ==================== Sheet 8: 组织材料 ====================
    ws8 = wb.create_sheet('组织与材料')

    col_widths_8 = [22, 50]
    for i, w in enumerate(col_widths_8, 1):
        ws8.column_dimensions[get_column_letter(i)].width = w

    ws8.merge_cells('A1:B1')
    c = ws8.cell(row=1, column=1, value='施工组织架构与材料')
    c.font = header_font
    c.fill = header_fill
    c.alignment = center_align

    write_section_header(ws8, 3, 2, '九、施工组织架构')
    org_items = [
        ('项目经理', ''),
        ('技术负责人', ''),
        ('施工员（人）', ''),
        ('质量员（人）', ''),
        ('安全员（人）', ''),
        ('资料员（人）', ''),
        ('劳务分包单位', ''),
        ('高峰期施工人数', ''),
        ('劳动力组织方式', ''),
    ]
    for r, (label, val) in enumerate(org_items, 4):
        write_label_value(ws8, r, label, val)

    write_section_header(ws8, 14, 2, '十、主要材料与周转材料')
    mat_items = [
        ('混凝土供应方式', '商品混凝土'),
        ('钢筋供应方式', ''),
        ('模板体系', '木模 / 铝模 / 组合'),
        ('脚手架体系', '盘扣式 / 扣件式'),
        ('外脚手架形式', '落地式 / 悬挑式'),
        ('模板周转次数', ''),
        ('加气块/砖供应', ''),
    ]
    for r, (label, val) in enumerate(mat_items, 15):
        write_label_value(ws8, r, label, val)

    # ==================== Sheet 9: 专项要求 ====================
    ws9 = wb.create_sheet('专项方案要求')

    col_widths_9 = [22, 50]
    for i, w in enumerate(col_widths_9, 1):
        ws9.column_dimensions[get_column_letter(i)].width = w

    ws9.merge_cells('A1:B1')
    c = ws9.cell(row=1, column=1, value='专项方案编制要求')
    c.font = header_font
    c.fill = header_fill
    c.alignment = center_align

    write_section_header(ws9, 3, 2, '十一、专项方案编制要求（填"是/否"或具体要求）')
    req_items = [
        ('是否需要BIM方案', ''),
        ('是否有装配式建筑', ''),
        ('是否有钢结构', ''),
        ('是否有幕墙工程', ''),
        ('是否有精装修', ''),
        ('是否有电梯', ''),
        ('是否有光伏/绿建', ''),
        ('是否有市政管网接驳', ''),
        ('是否需专家论证（超危大）', ''),
        ('其他特殊要求', ''),
    ]
    for r, (label, val) in enumerate(req_items, 4):
        write_label_value(ws9, r, label, val)

    # 设置打印区域和页面
    for ws in [ws1, ws3, ws4, ws5, ws6, ws7, ws8, ws9]:
        ws.sheet_properties.pageSetUpPr = openpyxl.worksheet.properties.PageSetupProperties(fitToPage=True)
        ws.page_setup.orientation = 'landscape'
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0

    for ws in [ws2]:
        ws.sheet_properties.pageSetUpPr = openpyxl.worksheet.properties.PageSetupProperties(fitToPage=True)
        ws.page_setup.orientation = 'landscape'
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0

    wb.save(output_path)
    print(f'模板已生成: {output_path}')


if __name__ == '__main__':
    import sys
    out = sys.argv[1] if len(sys.argv) > 1 else 'H:/yai/scheme_pipeline/项目信息登记表模板.xlsx'
    create_template(out)
