# -*- coding: utf-8 -*-
"""
工期编排引擎 — 施工进度计划自动编制（工期登记模板驱动）
================================================================
核心思路：一个"工期登记模板"（工期登记模板.json）登记所有数据：
  ① 工程概况（栋数/地下室/总建筑面积/结构类型）
  ② 单方指标（面积→工程量的产能/含量）
  ③ 主工序链（每道工序的推算方式）
  ④ 专业子工序（图纸识别到专业后自动叠加）

流程：
  用户登记模板（或 -from-project 从图纸自动提取工程概况填模板）
    → 面积推算工程量 → 工程量/产能推算各工序工期 → CPM 关键路径
    → 合同工期校验（不满足自动压缩）→ 输出计划表 + 甘特图

用法：
  # 直接读模板（人工登记）
  python schedule_planner.py --template ../工期登记模板.json --out-dir 输出

  # 图纸驱动：先分析工程概况填模板，再编工期
  python schedule_planner.py --template ../工期登记模板.json --from-project project_data.json --out-dir 输出

依赖：纯 Python 标准库，无第三方
"""

import argparse
import csv
import json
import os
import re
import sys
from datetime import datetime, timedelta


# ==================== CPM 引擎 ====================

class Activity:
    def __init__(self, aid, name, duration, predecessors=None):
        self.id = aid
        self.name = name
        self.duration = duration
        self.predecessors = predecessors or []
        self.successors = []
        self.early_start = 0
        self.early_finish = 0
        self.late_start = 0
        self.late_finish = 0
        self.total_float = 0
        self.is_critical = False


class CPMEngine:
    def __init__(self, activities):
        self.activities = {a.id: a for a in activities}
        for a in activities:
            for pred in a.predecessors:
                if pred in self.activities:
                    self.activities[pred].successors.append(a.id)

    def calculate(self):
        acts = self.activities
        if not acts:
            raise ValueError("没有工序可分析")
        in_degree = {aid: len(a.predecessors) for aid, a in acts.items()}
        queue = [aid for aid, d in in_degree.items() if d == 0]
        processed = []
        while queue:
            aid = queue.pop(0)
            processed.append(aid)
            a = acts[aid]
            a.early_start = max((acts[p].early_finish for p in a.predecessors), default=0)
            a.early_finish = a.early_start + a.duration
            for s in a.successors:
                in_degree[s] -= 1
                if in_degree[s] == 0:
                    queue.append(s)
        if len(processed) != len(acts):
            raise ValueError("存在循环依赖或孤立工序，请检查前置关系")
        project_duration = max(a.early_finish for a in acts.values())
        for a in acts.values():
            a.late_finish = project_duration
            a.late_start = project_duration - a.duration
        for aid in reversed(processed):
            a = acts[aid]
            if a.successors:
                a.late_finish = min(acts[s].late_start for s in a.successors)
                a.late_start = a.late_finish - a.duration
        for a in acts.values():
            a.total_float = a.late_start - a.early_start
            a.is_critical = abs(a.total_float) < 0.001
        return project_duration

    def critical_path(self):
        crit = [a for a in self.activities.values() if a.is_critical]
        if not crit:
            return []
        crit_ids = {a.id for a in crit}
        starts = [a for a in crit if not any(p in crit_ids for p in a.predecessors)]
        path = []
        cur = starts[0] if starts else crit[0]
        while cur:
            path.append(cur.id)
            succs = [self.activities[s] for s in cur.successors if s in crit_ids]
            cur = succs[0] if succs else None
        return path


# ==================== 工程概况分析（从图纸数据提取） ====================

def analyze_overview(project_data):
    """从 project_data.json 提取工程概况：栋数/地下室/总建筑面积/单栋面积/结构类型"""
    texts = ""
    if isinstance(project_data, dict):
        for t in project_data.get("texts", []) or []:
            if isinstance(t, dict):
                texts += str(t.get("text", "")) + " "
        for p in project_data.get("paragraphs", []) or []:
            texts += str(p) + " "
        for t in project_data.get("tables", []) or []:
            if isinstance(t, dict):
                for r in t.get("rows", []) or []:
                    if isinstance(r, dict):
                        texts += " ".join(str(v) for v in r.values()) + " "

    overview = {"栋数": None, "有地下室": False, "总建筑面积(㎡)": None, "单栋面积(㎡)": None, "结构类型": "厂房"}

    m = re.search(r"(?:共|含|有)?\s*(\d+)\s*栋", texts)
    if m:
        overview["栋数"] = int(m.group(1))

    if re.search(r"地下\s*(?:室|一层|两层)|人防", texts):
        overview["有地下室"] = True

    # 面积（支持 "5万㎡" / "20000平方米" / "50000m²"）
    m = re.search(r"([\d,，.]+)\s*万?(?:平方米|平方|平米|㎡|m²)", texts)
    if m:
        val = float(m.group(1).replace(",", "").replace("，", ""))
        # 判断是否带万
        start = max(m.start() - 4, 0)
        if "万" in texts[start:m.start()]:
            val *= 10000
        overview["总建筑面积(㎡)"] = int(val)
    elif m := re.search(r"(?:建筑|占地)面积[约为：\s]*([\d,，.]+)", texts):
        overview["总建筑面积(㎡)"] = int(float(m.group(1).replace(",", "").replace("，", "")))

    if re.search(r"钢结构|钢构|钢柱|钢厂房", texts):
        overview["结构类型"] = "钢结构厂房"
    elif re.search(r"框架|剪力墙|框剪", texts):
        overview["结构类型"] = "住宅框架" if re.search(r"住宅|栋|楼", texts) else "公建"
    else:
        overview["结构类型"] = "厂房"

    if overview["总建筑面积(㎡)"] and overview["栋数"]:
        overview["单栋面积(㎡)"] = int(overview["总建筑面积(㎡)"] / overview["栋数"])

    return overview, texts


def identify_specialties(project_data):
    """识别图纸包含的专业"""
    SPECIALTY_KEYWORDS = {
        "结构": ["结施", "结构", "桩", "承台", "钢构", "主体", "基础", "配筋"],
        "建筑": ["建施", "建筑", "砌体", "墙体", "屋面", "防水", "幕墙", "门窗"],
        "电气": ["电施", "电气", "强电", "弱电", "照明", "桥架", "配电箱"],
        "给排水": ["水施", "给排水", "给水", "排水", "消火栓", "雨污"],
        "暖通": ["暖施", "暖通", "通风", "空调", "风管", "防排烟"],
        "消防": ["消防", "喷淋", "烟感", "火灾报警", "应急疏散"],
        "室外": ["室外", "园林", "景观", "道路", "管网", "绿化", "海绵"],
    }
    all_text = ""
    if isinstance(project_data, dict):
        for t in project_data.get("texts", []) or []:
            if isinstance(t, dict):
                all_text += str(t.get("text", "")) + " "
        for p in project_data.get("paragraphs", []) or []:
            all_text += str(p) + " "
    specialties = set()
    evidence = []
    for spec, keywords in SPECIALTY_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in all_text)
        if hits >= 2:
            specialties.add(spec)
            evidence.append(f"{spec}(命中{hits}词)")
    return specialties, evidence


# ==================== 模板驱动：面积→工程量→工期推算 ====================

def load_template(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def resolve_indicator(template, struct_type=None):
    """取单方指标"""
    ind_collection = template.get("单方指标", {}).get("结构类型", {})
    struct = struct_type or template.get("工程概况", {}).get("结构类型", "厂房")
    # 匹配已定义的结构类型
    for key in ind_collection:
        if struct in key or key in struct:
            return ind_collection[key]
    # 兜底第一个
    if ind_collection:
        return list(ind_collection.values())[0]
    return {}


def estimate_duration(rule, single_area, ind, floors=None, pile_count=None, bld_count=1):
    """按推算规则计算单道工序工期（方法论驱动因子：层数/桩数/单栋面积）
    - 主体：层数 × 每层天数（现浇7/装配8，首顶层+2~3，转换层+20）
    - 桩基：桩数 ÷ (台数×日产能)
    - 砌体/装饰：单栋面积 + 含量/日产能 或 装修系数
    - 面积系数：单栋面积（每1000㎡约base天，超大放缓）
    """
    cal_type = rule.get("推算", "固定")
    area = single_area if single_area else 10000

    if cal_type == "固定":
        return max(3, int(rule.get("固定天数", 20)))

    if cal_type == "层数":
        # 主体结构：层数 × 每层天数
        f = floors or 1
        per_floor = rule.get("每层天数", 7)  # 现浇7/装配8
        # 首层/顶层修正：非严格，取首层+顶层各+2天
        base = f * per_floor
        if f >= 2:
            base += 4  # 首层+顶层各+2
        elif f == 1:
            base += 2
        # 装配式/结构类型修正系数
        coef = 1.0
        if rule.get("装配式"):
            coef = rule.get("装配系数", 0.95)  # 装配率60%×0.95
        return max(10, int(round(base * coef)))

    if cal_type == "桩基":
        # 桩数 ÷ (台数×日产能)，片数用桩总数
        if pile_count:
            machines = rule.get("桩机台数", 2)
            daily = rule.get("日产能根", 20)  # PHC软土20根/台/天
            return max(7, int(round(pile_count / (machines * daily))))
        # 无桩数时退化为单栋面积估算
        return max(15, int(area / 1500))

    if cal_type == "面积系数":
        coeff = rule.get("面积系数", rule.get("系数", 0.01))
        base_days = max(10, int((area / 1000) * coeff))
        if area > 50000:
            base_days = max(base_days, int(30 + (area - 50000) / 1000 * coeff * 0.5))
        return base_days

    if cal_type == "钢含量":
        steel_t = area * ind.get("钢含量(kg/㎡)", 55) / 1000
        daily = ind.get("钢吊装产能(t/天)", 80)
        return max(15, int(round(steel_t / daily, 0)))

    if cal_type == "混凝土":
        vol = area * ind.get("混凝土(m³/㎡)", 0.32)
        daily = ind.get("混凝土产能(m³/天)", 150)
        return max(15, int(round(vol / daily, 0)))

    if cal_type == "砌体":
        vol = area * ind.get("砌体(m³/㎡)", 0.12)
        daily = ind.get("砌体产能(m³/天)", 180)
        return max(15, int(round(vol / daily, 0)))

    if cal_type == "楼承板":
        bd = area * ind.get("楼承板(㎡/㎡)", 0.9)
        daily = ind.get("楼承板产能(㎡/天)", 1200) or 1
        return max(10, int(round(bd / daily, 0)))

    if cal_type == "装修":
        # 装饰装修：单栋面积 + 装修标准系数
        base_days = max(30, int(area / 1200))
        coef = rule.get("装修系数", 1.0)  # 低0.95/一般1.0/中级1.05/高级1.20
        return max(20, int(round(base_days * coef)))

    if cal_type == "砌体系数":
        return max(10, int(area / 2000 * rule.get("系数", 0.5)))

    return max(5, int(rule.get("固定天数", 20)))


def build_library_from_template(template, specialties=None):
    """从模板生成工序库（方法论驱动因子）
    核心：多栋并行 → 主体工序用【单栋面积】+【层数】，桩基用桩数
    不再用总建筑面积推所有工序时长
    """
    overview = template.get("工程概况", {})
    total_area = overview.get("总建筑面积(㎡)") or 10000
    bld_count = max(int(overview.get("栋数", 1)), 1)
    # 单栋面积：多栋并行时主体工序按单栋推算
    single_area = overview.get("单栋面积(㎡)") or (total_area if bld_count <= 1 else total_area / bld_count)
    floors = overview.get("层数") or overview.get("标准层层数") or 1
    pile_count = overview.get("桩数") or None
    ind = resolve_indicator(template, overview.get("结构类型"))
    specialties = specialties or set()

    library = []
    # 主工序链：主体工序传入单栋面积/层数/桩数
    for rule in template.get("主工序链", []):
        dur = estimate_duration(rule, single_area, ind, floors=floors, pile_count=pile_count, bld_count=bld_count)
        library.append({"id": rule["id"], "name": rule["name"], "duration": dur,
                        "predecessors": rule.get("前置", [])})

    # 专业子工序：图纸识别到才叠加（单栋面积）
    for spec, rules in template.get("专业子工序", {}).items():
        if spec not in specialties:
            continue
        prefix = {"建筑": "ARCH", "电气": "ELE", "给排水": "WAT", "暖通": "HVAC", "消防": "FIR"}.get(spec, "SUB")
        for i, rule in enumerate(rules):
            dur = estimate_duration(rule, single_area, ind)
            library.append({"id": f"{prefix}{i+1}", "name": rule["name"], "duration": dur,
                            "predecessors": ["G"]})
        last_id = f"{prefix}{len(rules)}"
        for act in library:
            if act["id"] == "K":  # 验收
                if last_id not in act["predecessors"]:
                    act["predecessors"].append(last_id)

    return library


def build_schedule(template, specialties=None):
    """核心：从模板构建满足合同工期的进度计划"""
    overview = template.get("工程概况", {})
    start_date = overview.get("开工日期", "2026-01-01")
    contract_days = int(overview.get("合同工期(天)", 365))

    library = build_library_from_template(template, specialties)

    # 依次尝试整体缩放直至满足合同工期
    activities = library
    result = None
    attempts = 0
    for iteration in range(12):
        attempts += 1
        engine = CPMEngine([Activity(a["id"], a["name"], a["duration"], a["predecessors"]) for a in activities])
        total = engine.calculate()
        if total <= contract_days:
            result = (engine, activities, total)
            break
        factor = contract_days / total if total > 0 else 1.0
        activities = [dict(a, duration=max(3, int(round(a["duration"] * factor)))) for a in library]

    if result is None:
        engine = CPMEngine([Activity(a["id"], a["name"], a["duration"], a["predecessors"]) for a in activities])
        total = engine.calculate()
        result = (engine, activities, total)

    engine, final_activities, final_total = result
    path = engine.critical_path()
    start = datetime.strptime(start_date, "%Y-%m-%d")

    rows = []
    for aid in sorted(engine.activities.keys()):
        a = engine.activities[aid]
        rows.append({
            "工序ID": aid,
            "工序名称": a.name,
            "持续时间(天)": a.duration,
            "最早开始": (start + timedelta(days=a.early_start)).strftime("%Y-%m-%d"),
            "最早完成": (start + timedelta(days=a.early_finish)).strftime("%Y-%m-%d"),
            "最晚开始": (start + timedelta(days=a.late_start)).strftime("%Y-%m-%d"),
            "最晚完成": (start + timedelta(days=a.late_finish)).strftime("%Y-%m-%d"),
            "总时差(天)": a.total_float,
            "是否关键": "★" if a.is_critical else "",
        })

    summary = {
        "项目名称": overview.get("项目名称", ""),
        "开工日期": start_date,
        "合同工期(天)": contract_days,
        "计划总工期(天)": final_total,
        "计划竣工日期": (start + timedelta(days=final_total)).strftime("%Y-%m-%d"),
        "是否满足合同": "✅ 满足" if final_total <= contract_days else f"⚠️ 超期 {final_total - contract_days} 天",
        "总建筑面积(㎡)": overview.get("总建筑面积(㎡)", ""),
        "栋数": overview.get("栋数", ""),
        "有地下室": "有" if overview.get("有地下室") else "无",
        "关键路径": " → ".join(f"{a}({engine.activities[a].name})" for a in path),
        "压缩尝试次数": attempts,
    }
    return rows, summary


# ==================== 输出 ====================

def export_csv(rows, path):
    if not rows:
        return
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def export_gantt(rows, summary, path):
    html = ["<!DOCTYPE html><html><head><meta charset='utf-8'><title>工期计划甘特图</title>",
            "<style>body{font-family:Microsoft YaHei,sans-serif;margin:20px;background:#fff}",
            "table{border-collapse:collapse;width:100%;font-size:13px}",
            "th,td{border:1px solid #ddd;padding:6px 8px;text-align:left}",
            "th{background:#f0f4f8;position:sticky;top:0}",
            ".gantt{background:#f9fafb;margin-top:10px;position:relative}",
            ".gantt-row{height:28px;position:relative;border-bottom:1px solid #eee}",
            ".gantt-label{position:absolute;left:0;width:200px;line-height:28px;padding-left:8px;font-size:12px;white-space:nowrap;overflow:hidden}",
            ".gantt-bar{position:absolute;height:18px;top:5px;border-radius:3px;font-size:10px;line-height:18px;text-align:center;color:#fff}",
            ".crit{background:#e74c3c}.noncrit{background:#3498db}",
            "</style></head><body>"]
    html.append("<h2>施工进度计划 — 甘特图</h2>")
    html.append("<table>")
    for k, v in summary.items():
        html.append(f"<tr><th style='width:150px'>{k}</th><td>{v}</td></tr>")
    html.append("</table>")

    start = datetime.strptime(summary["开工日期"], "%Y-%m-%d")
    total = int(summary["计划总工期(天)"])
    scale = 900 / total if total > 0 else 1

    html.append("<div class='gantt'>")
    for r in rows:
        es = (datetime.strptime(r["最早开始"], "%Y-%m-%d") - start).days
        dur = int(r["持续时间(天)"])
        crit = r["是否关键"] == "★"
        left = 200 + es * scale
        width = max(dur * scale - 1, 8)
        cls = "crit" if crit else "noncrit"
        html.append(f"<div class='gantt-row'><span class='gantt-label'>{r['工序ID']} {r['工序名称']}</span>")
        html.append(f"<div class='gantt-bar {cls}' style='left:{left:.0f}px;width:{width:.0f}px' title='{r['工序名称']}: {r['最早开始']}~{r['最早完成']}'>{dur}d</div></div>")
    html.append("</div>")
    html.append("<p style='color:#e74c3c;font-size:12px'>红色=关键路径工序 蓝色=非关键工序</p>")
    html.append("</body></html>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(html))


# ==================== 主入口 ====================

def main():
    parser = argparse.ArgumentParser(description="工期编排引擎 — 工期登记模板驱动")
    parser.add_argument("--template", required=True, help="工期登记模板 JSON 路径")
    parser.add_argument("--from-excel", default="", help="可选：项目信息登记表 xlsx（03方案编制共用），自动提取工程概况")
    parser.add_argument("--from-project", default="", help="可选：图纸解析 project_data.json，自动提取工程概况+识别专业")
    parser.add_argument("--out-dir", default=".", help="输出目录")
    args = parser.parse_args()

    if not os.path.exists(args.template):
        print(f"[错误] 模板不存在: {args.template}")
        return
    template = load_template(args.template)

    specialties = None

    # 数据源 1：项目信息登记表 xlsx（与 03 方案编制同源）
    if args.from_excel:
        if not os.path.exists(args.from_excel):
            print(f"[错误] 项目信息登记表不存在: {args.from_excel}")
            return
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from excel_template import read_excel_overview, merge_overview_into_template
        excel_overview = read_excel_overview(args.from_excel)
        merge_overview_into_template(template, excel_overview)
        print(f"📊 项目登记表: 总建面 {excel_overview.get('总建筑面积(㎡)')}㎡ | {excel_overview.get('栋数')} 栋 | 合同工期 {excel_overview.get('合同工期(天)')} 天")
        print(f"    单体: {[s['名称'] for s in excel_overview.get('单体清单', [])]}")
        print(f"    工程概况已回填模板")

    # 数据源 2：图纸解析数据（项目概况 + 专业识别）
    if args.from_project:
        if not os.path.exists(args.from_project):
            print(f"[错误] project_data.json 不存在: {args.from_project}")
            return
        with open(args.from_project, encoding="utf-8") as f:
            project_data = json.load(f)
        overview, _ = analyze_overview(project_data)
        specialties, evidence = identify_specialties(project_data)
        for k, v in overview.items():
            if v is not None and v is not False:
                template["工程概况"][k] = v
        print(f"📐 图纸分析: {overview}")
        print(f"   识别专业: {specialties} {evidence}")
        print(f"   工程概况已回填模板")

    overview = template.get("工程概况", {})
    print(f"📅 工期编排: 开工 {overview.get('开工日期')} | 合同工期 {overview.get('合同工期(天)')} 天 | 总面积 {overview.get('总建筑面积(㎡)')}㎡")

    rows, summary = build_schedule(template, specialties)
    print(f"  计划总工期: {summary['计划总工期(天)']} 天 | {summary['是否满足合同']}")
    print(f"  计划竣工: {summary['计划竣工日期']}")
    print(f"  关键路径: {summary['关键路径'][:90]}...")

    os.makedirs(args.out_dir, exist_ok=True)
    csv_path = os.path.join(args.out_dir, "工期计划表.csv")
    html_path = os.path.join(args.out_dir, "甘特图.html")
    export_csv(rows, csv_path)
    export_gantt(rows, summary, html_path)
    print(f"\n✅ 输出:")
    print(f"  计划表: {os.path.abspath(csv_path)}")
    print(f"  甘特图: {os.path.abspath(html_path)}")

    return rows, summary


if __name__ == "__main__":
    main()
