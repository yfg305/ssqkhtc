# -*- coding: utf-8 -*-
"""
excel_template.py — 从《项目信息登记表模板.xlsx》读取工程概况与工程量，驱动工期推算
与 03-方案编制流水线 共用同一份项目信息登记表（数据源一致）

读取逻辑（对齐方案编制流水线的项目信息登记表结构）：
  sheet "项目基本信息"：总建筑面积/占地面积/结构形式/合同工期/开工日期/总工期
  sheet "单体建筑信息"：各单体面积/层数/结构类型/基础形式 → 汇总栋数、地下室、单栋面积
  sheet "结构设计参数"：桩类型/桩径/层高/跨度 → 用于工程量精细化
  sheet "机电各专业"  ：给排水/电气/暖通/消防 → 识别专业
"""
import re


def read_excel_overview(xlsx_path):
    """读取项目信息登记表 xlsx，返回工期推算所需的工程概况"""
    import openpyxl

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    overview = {
        "项目名称": "",
        "总建筑面积(㎡)": None,
        "占地面积(㎡)": None,
        "结构类型": "厂房",
        "合同工期(天)": None,
        "开工日期": "",
        "栋数": 0,
        "有地下室": False,
        "单栋面积(㎡)": None,
        "单体清单": [],   # [{名称,面积,层数,地下层数,结构类型,基础形式}]
    }

    # 1. 项目基本信息
    if "项目基本信息" in wb.sheetnames:
        ws = wb["项目基本信息"]
        kv = {}
        for row in ws.iter_rows(values_only=True):
            if not row or not row[0] or row[0] is None:
                continue
            key = str(row[0]).strip()
            # 跳过标题/说明/章节行
            if key.startswith(("2地块", "项目信息登记表")) or key.startswith("填写说明") or key.startswith("一、") or key.startswith("二、") or key.startswith("三、") or key.startswith("四、"):
                continue
            if len(row) > 1 and row[1] is not None:
                kv[key] = row[1]
            else:
                kv[key] = ""
        overview["项目名称"] = kv.get("项目全称", "")
        # 总建筑面积（兼容全角/半角括号、有无空格）
        area_key = next((k for k in kv if "总建筑面积" in k or "总建筑面" in k), None)
        overview["总建筑面积(㎡)"] = _to_float(kv.get(area_key)) if area_key else None
        area_key2 = next((k for k in kv if "占地面积" in k), None)
        overview["占地面积(㎡)"] = _to_float(kv.get(area_key2)) if area_key2 else None
        overview["结构类型"] = _infer_structure(kv.get("结构形式", ""))
        # 合同工期：优先"合同工期（日历天）"，其次"总工期"（支持 18个月/540天）
        contract_key = next((k for k in kv if "合同工期" in k and "总" not in k), None)
        total_key = next((k for k in kv if "总工期" in k), None)
        contract_days = _parse_contract_days(kv.get(contract_key)) if contract_key else None
        if not contract_days:
            contract_days = _parse_contract_days(kv.get(total_key))
        overview["合同工期(天)"] = contract_days
        # 开工日期
        overview["开工日期"] = _parse_date(kv.get("开工日期", "")) or _parse_date(kv.get("合同工期", ""))

    # 2. 单体建筑信息
    if "单体建筑信息" in wb.sheetnames:
        ws = wb["单体建筑信息"]
        header = None
        for row in ws.iter_rows(values_only=True):
            if not row or not row[0]:
                continue
            first = str(row[0]).strip()
            if first.startswith("各单体") or first.startswith("说明"):
                continue
            if header is None:
                # 识别表头行
                if first == "单体名称":
                    header = [str(c).strip() if c else "" for c in row]
                continue
            else:
                # 数据行
                name = first
                if not name or name.startswith("各单体") or name.startswith(("1号", "2号", "3号", "宿舍", "地下室")):
                    # 判断是否为数据
                    if not name or name.startswith(("各单体", "说明", "后浇带")):
                        continue
                area = _to_float(row[1]) if len(row) > 1 else None
                up_floors = _to_float(row[2]) if len(row) > 2 else None
                under_floors = _to_float(row[3]) if len(row) > 3 else 0
                struct = str(row[5]).strip() if len(row) > 5 and row[5] else ""
                found = str(row[6]).strip() if len(row) > 6 and row[6] else ""
                overview["单体清单"].append({
                    "名称": name, "面积": area, "层数": up_floors,
                    "地下层数": under_floors, "结构类型": struct, "基础形式": found,
                })
                overview["栋数"] += 1
                if under_floors and under_floors > 0:
                    overview["有地下室"] = True

    # 汇总单栋面积（总面积/栋数）
    if overview["总建筑面积(㎡)"] and overview["栋数"]:
        overview["单栋面积(㎡)"] = round(overview["总建筑面积(㎡)"] / overview["栋数"], 1)

    # 取最高地上层数作为主体层数（主体工期由最高栋决定）
    floors = [b["层数"] for b in overview["单体清单"] if b.get("层数")]
    if floors:
        overview["层数"] = int(max(floors))

    # 桩数估算：±0.00以下的桩数 ≈ 单栋面积 / 每根桩承载面积（经验：桩间距~2.5m，约6㎡/根）
    if overview["总建筑面积(㎡)"]:
        # 粗略：桩数 ≈ 单栋面积/8㎡每根 × 栋数 的上限（受地库/承台影响）
        pile_area = overview.get("单栋面积(㎡)") or overview["总建筑面积(㎡)"]
        per_pile = 8.0  # ㎡/根（经验）
        overview["桩数"] = int(max(100, pile_area / per_pile))

    wb.close()
    return overview


def _to_float(v):
    if v is None:
        return None
    s = str(v).replace(",", "").replace("，", "").strip()
    if not s:
        return None
    m = re.search(r"[\d.]+", s)
    if m:
        return float(m.group())
    return None


def _infer_structure(struct_str):
    if not struct_str:
        return "厂房"
    if "钢" in struct_str:
        return "钢结构厂房"
    if "框架" in struct_str or "剪力墙" in struct_str:
        return "住宅框架" if ("宿舍" in struct_str or "住宅" in struct_str) else "公建"
    return "厂房"


def _parse_contract_days(s):
    if not s:
        return None
    s = str(s).strip()
    m = re.search(r"(\d+)\s*[个]?月", s)
    if m:
        return int(m.group(1)) * 30  # 1月≈30天
    m = re.search(r"(\d+)\s*天", s)
    if m:
        return int(m.group(1))
    m = re.search(r"(\d+)", s)
    if m:
        return int(m.group(1))
    return None


def _parse_date(s):
    if not s:
        return ""
    s = str(s).strip()
    m = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    # 兼容 xlsx 日期对象
    if hasattr(s, "strftime"):
        return s.strftime("%Y-%m-%d")
    return s


def merge_overview_into_template(template, excel_overview):
    """把 Excel 读取的工程概况合并进工期登记模板"""
    ov = template.setdefault("工程概况", {})
    for k in ["项目名称", "总建筑面积(㎡)", "占地面积(㎡)", "结构类型", "合同工期(天)", "开工日期", "栋数", "有地下室", "单栋面积(㎡)", "层数", "桩数"]:
        v = excel_overview.get(k)
        if v is not None:
            ov[k] = v
    return template
