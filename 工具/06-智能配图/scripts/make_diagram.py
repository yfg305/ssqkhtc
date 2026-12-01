# -*- coding: utf-8 -*-
"""
06-智能配图 — 示意图生成通道（v2.5）

红线：**不 AI 生图**。这里只把「数据/规则」画成图，每一步都可复核：
    输入 JSON（工序、数据点、平面尺寸）→ 代码确定性绘制 → PNG + 留档 JSON + 生成记录

三条硬约束（写死在代码里，参数关不掉）：
    1. spec 必须给 source（依据出处）；没依据不出图
    2. 每张图右下角强制标注「示意图，非实拍」
    3. 全程不联网、不调任何生成模型

三种图型：
    flow   工序流程图 —— 节点按顺序串链，可加判断分支（是/否）
    curve  数据曲线  —— 测温、进度、强度发展；可标限值线
    plane  平面示意  —— 临电三级配电、总平面关系、基坑周边；矩形/圆/线/箭头/文字

用法：
    py make_diagram.py spec.json [--out 目录]     # 单张
    py make_diagram.py --demo [--out 目录]        # 生成三张示例
    py make_diagram.py --check spec.json          # 只校验不画

产物（同名三件套）：
    <name>.png    300 dpi
    <name>.json   输入原样留档（复核用）
    <name>.md     生成记录（时间、依据、校验项、图注）
"""
import argparse
import json
import os
import sys
import time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Rectangle, Circle

FONT_CANDIDATES = ["Microsoft YaHei", "SimHei", "SimSun", "FangSong"]
SCHEMATIC_MARK = "示意图，非实拍"
FIG_DPI = 300

# ---- 字号基线（v2.5.1）----
# 方案版心 5.5 英寸插图，原图 7.2～7.6 英寸宽 → 缩放约 0.72～0.76。
# 想让打印出来 ≥ 6pt，原图字号必须 ≥ 8.3pt，所以统一把最小值提到 9.5pt。
WORD_WIDTH_INCHES = 5.5
FS_TITLE = 16
FS_NODE = 11        # 缩放后 ~8.3pt
FS_NOTE = 9.5       # 缩放后 ~7.2pt（原图最小字号，不得再降）
FS_AXIS = 11
FS_TICK = 9.5
FS_LABEL = 10.5
FS_EDGE = 10
FS_WATERMARK = 11   # 免责声明，必须清楚
FS_SOURCE = 9.5

# ---- 曲线样式（v2.5.1）：颜色 + 线型 + 标记三重区分，黑白打印也要分得开 ----
# 灰度（0.299R+0.587G+0.114B）：前三条 68.9 / 145.7 / 199.7，任意两条相差 ≥ 50
CURVE_STYLES = [
    ("#1f4e79", "-", "o"),    # 深蓝 实线 圆点
    ("#e07b39", "--", "s"),   # 橙 虚线 方块
    ("#b3cde3", "-.", "^"),   # 浅蓝 点划 三角
    ("#2e7d46", ":", "D"),    # 深绿 点线 菱形
]

REQUIRED = {
    "flow": ["title", "source", "nodes"],
    "curve": ["title", "source", "series"],
    "plane": ["title", "source", "items"],
}


def _setup_font():
    from matplotlib import font_manager
    names = {f.name for f in font_manager.fontManager.ttflist}
    picked = [n for n in FONT_CANDIDATES if n in names]
    if not picked:
        raise SystemExit("[错误] 找不到中文字体（需要 Microsoft YaHei 或 SimHei），不出图以免文字变方块")
    plt.rcParams["font.sans-serif"] = picked + ["DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["axes.labelsize"] = FS_AXIS
    plt.rcParams["xtick.labelsize"] = FS_TICK
    plt.rcParams["ytick.labelsize"] = FS_TICK
    return picked[0]


# ---------------- 校验 ----------------
def validate_spec(spec):
    """返回错误列表。宁可拒绝出图，也不画一张自己都不信的图。"""
    errs = []
    if not isinstance(spec, dict):
        return ["spec 不是 JSON 对象"]
    t = spec.get("type")
    if t not in REQUIRED:
        return [f"type 必须是 flow/curve/plane 之一，收到 {t!r}"]
    for k in REQUIRED[t]:
        if not spec.get(k):
            errs.append(f"缺少必填字段 {k}（{t} 图必须有）")
    if errs:
        return errs

    if t == "flow":
        nodes = spec["nodes"]
        ids = [str(n.get("id")) for n in nodes]
        if len(set(ids)) != len(ids):
            errs.append("节点 id 有重复")
        for i, n in enumerate(nodes):
            if not str(n.get("text") or "").strip():
                errs.append(f"第 {i+1} 个节点没有文字")
            shape = n.get("shape", "box")
            if shape not in ("box", "diamond", "terminal"):
                errs.append(f"节点 {n.get('id')} 的 shape 只能是 box/diamond/terminal")
        idset = set(ids)
        for e in spec.get("edges", []):
            if len(e) < 2:
                errs.append(f"边格式应为 [from, to] 或 [from, to, 标签]: {e}")
                continue
            if str(e[0]) not in idset or str(e[1]) not in idset:
                errs.append(f"边引用了不存在的节点: {e}")

    elif t == "curve":
        # 轴必须写单位：没有单位的数据图等于没标尺，审核时无法核
        for k in ("xlabel", "ylabel"):
            v = spec.get(k) or ""
            if not spec.get("unit_optional"):
                if not v:
                    errs.append(f"curve 图必须写 {k}")
                elif "(" not in v and "（" not in v:
                    errs.append(f"{k}=\"{v}\" 没带单位（如 \"温度 (℃)\"）；确实无量纲就加 \"unit_optional\": true")
        for s in spec["series"]:
            if not s.get("name"):
                errs.append("series 里有没写 name 的曲线")
            xs, ys = s.get("x"), s.get("y")
            if xs is None or ys is None:
                errs.append(f"曲线 {s.get('name')} 缺 x 或 y")
            elif len(xs) != len(ys):
                errs.append(f"曲线 {s.get('name')} 的 x/y 点数不一致（{len(xs)} vs {len(ys)}）")
            elif not all(isinstance(v, (int, float)) for v in list(xs) + list(ys)):
                errs.append(f"曲线 {s.get('name')} 含非数字点")
        for lim in spec.get("limits", []):
            if "y" not in lim and "x" not in lim:
                errs.append(f"限值线需要 x 或 y 坐标: {lim}")
            if not lim.get("label"):
                errs.append("限值线必须写 label（审核时要能对上规范条文）")

    elif t == "plane":
        for i, it in enumerate(spec["items"]):
            kind = it.get("type")
            if kind not in ("rect", "circle", "line", "arrow", "text"):
                errs.append(f"第 {i+1} 个图元 type 非法: {kind}")
                continue
            need = {
                "rect": ("x", "y", "w", "h"),
                "circle": ("x", "y", "r"),
                "line": ("x1", "y1", "x2", "y2"),
                "arrow": ("x1", "y1", "x2", "y2"),
                "text": ("x", "y", "label"),
            }[kind]
            for k in need:
                if k not in it:
                    errs.append(f"第 {i+1} 个图元（{kind}）缺 {k}")
    return errs


# ---------------- 绘制 ----------------
def _caption_text(spec):
    # 依据里的内层括号转逗号，避免图注出现「（…（…））」双层括号
    src = str(spec["source"]).replace("（", "，").replace("）", "")
    return f"图：{spec['title']}（{SCHEMATIC_MARK}；依据：{src}）"


def _stamp(fig, spec):
    """强制水印 + 依据，参数关不掉"""
    fig.text(0.995, 0.006, SCHEMATIC_MARK, ha="right", va="bottom",
             fontsize=FS_WATERMARK, color="#888888", style="italic")
    fig.text(0.005, 0.006, f"依据：{spec['source']}", ha="left", va="bottom",
             fontsize=FS_SOURCE, color="#888888")


def _new_fig(spec, w, h):
    fig = plt.figure(figsize=(w, h), dpi=FIG_DPI)
    fig.suptitle(spec["title"], fontsize=formula_size(spec, FS_TITLE), y=0.975)
    return fig


def formula_size(spec, base):
    n = len(spec.get("title") or "")
    return max(11.5, base - max(0, (n - 16)) * 0.25)


def _draw_flow(ax, spec):
    nodes = spec["nodes"]
    edges = spec.get("edges") or [[nodes[i].get("id"), nodes[i + 1].get("id")]
                                  for i in range(len(nodes) - 1)]
    # 纵向布局：主线 nodes 依次下排；branch 标签为"否"的边往右偏
    depth = {str(nodes[0].get("id")): 0}
    for _ in range(3):  # 三轮松弛，够处理常见支线
        for e in edges:
            a, b = str(e[0]), str(e[1])
            if a in depth:
                depth[b] = max(depth.get(b, 0), depth[a] + 1)
    maxd = max(depth.values()) if depth else 0
    rows = {}
    for n in nodes:
        rows.setdefault(depth.get(str(n.get("id")), 0), []).append(n)

    pos = {}
    for d, group in rows.items():
        for k, n in enumerate(group):
            x = 0.0 if len(group) == 1 else (k - (len(group) - 1) / 2) * 3.2
            pos[str(n.get("id"))] = (x, -d * 1.5)

    bw, bh = 3.0, 0.9
    for n in nodes:
        x, y = pos[str(n.get("id"))]
        shape = n.get("shape", "box")
        note = n.get("note")
        if shape == "diamond":
            ax.add_patch(plt.Polygon([[x, y + 0.66], [x + 1.75, y], [x, y - 0.66], [x - 1.75, y]],
                                     closed=True, fc="#FFF7E6", ec="#B26B00", lw=1.3))
            ax.text(x, y, n["text"], ha="center", va="center", fontsize=FS_NODE, wrap=True)
        else:
            fc = "#EAF3FB" if shape == "box" else "#E7F6EC"
            ec = "#2F6DA8" if shape == "box" else "#2E7D46"
            ax.add_patch(FancyBboxPatch((x - bw / 2, y - bh / 2), bw, bh,
                                        boxstyle="round,pad=0.06,rounding_size=0.14",
                                        fc=fc, ec=ec, lw=1.3))
            ax.text(x, y, n["text"], ha="center", va="center", fontsize=FS_NODE, wrap=True)
        if note:
            ax.text(x, y - 0.70, note, ha="center", va="top", fontsize=FS_NOTE, color="#666666")

    def anchor(nid, other_id, box=(bw, bh)):
        """算边的起止点：从节点中心朝对方方向裁到边框上"""
        x1, y1 = pos[nid]
        x2, y2 = pos[other_id]
        dx, dy = x2 - x1, y2 - y1
        if abs(dx) < 1e-9:
            return (x1, y1 + (bh / 2 if dy < 0 else -bh / 2)), (x2, y2 + (-bh / 2 if dy < 0 else bh / 2))
        if abs(dy) < 1e-9:
            return (x1 + (bw / 2 if dx > 0 else -bw / 2), y1), (x2 + (-bw / 2 if dx > 0 else bw / 2), y2)
        # 斜向：沿方向裁到框边
        sx = (bw / 2) / abs(dx) if dx else 1e9
        sy = (bh / 2) / abs(dy) if dy else 1e9
        s = min(sx, sy)
        return (x1 + dx * s, y1 + dy * s), (x2 - dx * s, y2 - dy * s)

    for e in edges:
        a, b = str(e[0]), str(e[1])
        if a not in pos or b not in pos:
            continue
        p1, p2 = anchor(a, b)
        ax.add_patch(FancyArrowPatch(p1, p2, arrowstyle="-|>", mutation_scale=13,
                                     color="#444444", lw=1.2, shrinkA=0, shrinkB=0))
        if len(e) >= 3 and str(e[2]).strip():
            mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
            ax.text(mx + 0.20, my, str(e[2]), fontsize=FS_EDGE, color="#B26B00")

    xs = [p[0] for p in pos.values()]
    ys = [p[1] for p in pos.values()]
    ax.set_xlim(min(xs) - 2.2, max(xs) + 2.2)
    ax.set_ylim(min(ys) - 0.9, max(ys) + 0.9)
    ax.axis("off")


def _draw_curve(ax, spec):
    for i, s in enumerate(spec["series"]):
        col, ls, mk = CURVE_STYLES[i % len(CURVE_STYLES)]
        ax.plot(s["x"], s["y"],
                marker=s.get("marker") or mk,
                linestyle=s.get("linestyle") or ls,
                ms=6, lw=1.9,
                label=s["name"], color=s.get("color") or col)
    for lim in spec.get("limits", []):
        if "y" in lim:
            ax.axhline(lim["y"], ls="--", lw=1.6, color="#C0392B")
            ax.text(ax.get_xlim()[1], lim["y"], f"  {lim['label']}", va="bottom",
                    ha="right", fontsize=FS_TICK, color="#C0392B")
        if "x" in lim:
            ax.axvline(lim["x"], ls="--", lw=1.6, color="#C0392B")
            ax.text(lim["x"], ax.get_ylim()[1], lim["label"], rotation=90,
                    va="top", ha="right", fontsize=FS_TICK, color="#C0392B")
    ax.set_xlabel(spec.get("xlabel", ""), fontsize=FS_AXIS)
    ax.set_ylabel(spec.get("ylabel", ""), fontsize=FS_AXIS)
    ax.grid(alpha=0.3, ls=":")
    if len(spec["series"]) > 1 or spec["series"][0].get("name") != "数据":
        ax.legend(fontsize=FS_TICK, loc="best")


def _draw_plane(ax, spec):
    for it in spec["items"]:
        kind = it["type"]
        ls = "--" if it.get("style") == "dashed" else "-"
        color = it.get("color", "#2F6DA8")
        if kind == "rect":
            ax.add_patch(Rectangle((it["x"], it["y"]), it["w"], it["h"],
                                   fc=it.get("fc", "none"), ec=color, lw=1.4, ls=ls, alpha=0.85))
            if it.get("label"):
                ax.text(it["x"] + it["w"] / 2, it["y"] + it["h"] / 2, it["label"],
                        ha="center", va="center", fontsize=FS_LABEL)
        elif kind == "circle":
            ax.add_patch(Circle((it["x"], it["y"]), it["r"], fc=it.get("fc", "none"),
                                ec=color, lw=1.4, ls=ls, alpha=0.85))
            if it.get("label"):
                ax.text(it["x"], it["y"], it["label"], ha="center", va="center", fontsize=FS_LABEL)
        elif kind == "line":
            ax.plot([it["x1"], it["x2"]], [it["y1"], it["y2"]], ls=ls, lw=1.4, color=color)
            if it.get("label"):
                ax.text((it["x1"] + it["x2"]) / 2, (it["y1"] + it["y2"]) / 2,
                        it["label"], fontsize=FS_NOTE, color=color)
        elif kind == "arrow":
            ax.add_patch(FancyArrowPatch((it["x1"], it["y1"]), (it["x2"], it["y2"]),
                                         arrowstyle="-|>", mutation_scale=13, color=color, lw=1.3))
            if it.get("label"):
                ax.text((it["x1"] + it["x2"]) / 2, (it["y1"] + it["y2"]) / 2,
                        it["label"], fontsize=FS_NOTE, color=color)
        elif kind == "text":
            # 字号下限保护：spec 里写多小都不会破线（缩到版心后低于 6pt 就打印看不清）
            fs = max(float(it.get("size", FS_LABEL)), FS_TICK)
            ax.text(it["x"], it["y"], it["label"], fontsize=fs,
                    ha=it.get("ha", "center"), va=it.get("va", "center"), color=it.get("color", "#333333"))
    if spec.get("xlim"):
        ax.set_xlim(*spec["xlim"])
    if spec.get("ylim"):
        ax.set_ylim(*spec["ylim"])
    if spec.get("grid"):
        ax.grid(alpha=0.25, ls=":")
    ax.set_aspect(spec.get("aspect", "equal"))


def render(spec):
    _setup_font()
    t = spec["type"]
    w, h = spec.get("figsize") or {"flow": (7.2, 8.6), "curve": (7.6, 4.6), "plane": (7.6, 6.4)}[t]
    fig = _new_fig(spec, w, h)
    ax = fig.add_axes([0.10, 0.07, 0.84, 0.84])
    {"flow": _draw_flow, "curve": _draw_curve, "plane": _draw_plane}[t](ax, spec)
    _stamp(fig, spec)
    return fig


# ---------------- 输出三件套 ----------------
def build(spec_path, out_dir=None):
    spec = json.load(open(spec_path, encoding="utf-8")) if isinstance(spec_path, str) else spec_path
    errs = validate_spec(spec)
    if errs:
        print("[拒绝出图] 校验未通过：")
        for e in errs:
            print("   - " + e)
        return None
    name = spec.get("name") or spec["title"]
    name = "".join(c for c in name if c not in '\\/:*?"<>|').strip()[:40]
    out_dir = out_dir or os.path.join(os.path.dirname(os.path.abspath(
        spec_path if isinstance(spec_path, str) else __file__)), "out")
    os.makedirs(out_dir, exist_ok=True)
    png = os.path.join(out_dir, name + ".png")
    fig = render(spec)
    fig.savefig(png, dpi=FIG_DPI, facecolor="white")
    plt.close(fig)

    json.dump(spec, open(os.path.join(out_dir, name + ".json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    caption = _caption_text(spec)
    md = [
        f"# {spec['title']}（{SCHEMATIC_MARK}）",
        "",
        f"- 类型：`{spec['type']}`",
        f"- 依据：{spec['source']}",
        f"- 生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 生成方式：`make_diagram.py` 由 JSON 确定性绘制（无 AI 生图、无联网）",
        f"- 图注（插入方案时用）：`{caption}`",
        "",
        "## 复核清单",
        "",
        "- [ ] 图上的工序/数据与依据条文逐项对得上",
        "- [ ] 尺寸、间距、限值等数字均在图中可见（不是只写在方案正文里）",
        "- [ ] 已标注「示意图，非实拍」，未冒充现场照片",
        "",
        "## 输入数据（与同名 .json 一致）",
        "",
        "```json",
        json.dumps(spec, ensure_ascii=False, indent=2),
        "```",
    ]
    open(os.path.join(out_dir, name + ".md"), "w", encoding="utf-8").write("\n".join(md))
    print(f"[完成] {png}")
    print(f"       图注：{caption}")
    return {"png": png, "json": os.path.join(out_dir, name + ".json"),
            "md": os.path.join(out_dir, name + ".md"), "caption": caption}


# ---------------- 示例 ----------------
DEMOS = [
    {
        "type": "flow", "demo": True, "name": "示例-盘扣架搭设工序", "title": "盘扣式脚手架搭设工序及验收",
        "source": "JGJ 130-2011《建筑施工扣件式钢管脚手架安全技术规范》搭设顺序条文（示例，实际引用以项目方案为准）",
        "nodes": [
            {"id": "1", "text": "地基验收、铺设垫板", "shape": "terminal"},
            {"id": "2", "text": "放线定位、安放可调底座"},
            {"id": "3", "text": "立杆→横杆→斜杆逐层搭设", "note": "步距、跨距按方案"},
            {"id": "4", "text": "铺设脚手板、设防护栏杆"},
            {"id": "5", "text": "分段验收", "shape": "diamond"},
            {"id": "6", "text": "整改后复验", "shape": "box"},
            {"id": "7", "text": "验收合格挂牌使用", "shape": "terminal"},
        ],
        "edges": [["1", "2"], ["2", "3"], ["3", "4"], ["4", "5"], ["5", "6", "否"],
                  ["5", "7", "是"], ["6", "5", ""]],
    },
    {
        "type": "curve", "demo": True, "name": "示例-大体积混凝土测温", "title": "大体积混凝土测温曲线（示意数据）",
        "source": "GB 50496-2018《大体积混凝土施工标准》温控指标（示例数据，非实测）",
        "xlabel": "浇筑后时间 (h)", "ylabel": "温度 (℃)",
        "series": [
            {"name": "中心温度", "x": [0, 12, 24, 36, 48, 60, 72, 96, 120], "y": [28, 46, 58, 63, 61, 57, 52, 44, 37]},
            {"name": "表面温度", "x": [0, 12, 24, 36, 48, 60, 72, 96, 120], "y": [26, 38, 44, 46, 45, 42, 39, 35, 31]},
            {"name": "大气温度", "x": [0, 12, 24, 36, 48, 60, 72, 96, 120], "y": [22, 20, 25, 28, 27, 24, 22, 21, 20]},
        ],
        "limits": [{"y": 25, "label": "内外温差限值 25℃（需按规范核对）"}],
    },
    {
        "type": "plane", "demo": True, "name": "示例-三级配电示意", "title": "施工现场三级配电两级保护示意",
        "source": "JGJ 46-2005《施工现场临时用电安全技术规范》（示意，不替代系统图）",
        "xlim": [0, 10], "ylim": [0, 7], "aspect": "auto",
        "items": [
            {"type": "text", "x": 1.2, "y": 6.3, "label": "总配电箱（一级）", "size": 10},
            {"type": "rect", "x": 0.3, "y": 5.2, "w": 1.9, "h": 0.8, "label": "", "fc": "#EAF3FB"},
            {"type": "text", "x": 1.2, "y": 5.6, "label": "总隔离开关\n+总断路器", "size": 8.5},
            {"type": "arrow", "x1": 1.25, "y1": 5.15, "x2": 1.25, "y2": 4.2, "label": ""},
            {"type": "text", "x": 4.6, "y": 6.3, "label": "分配电箱（二级）", "size": 10},
            {"type": "rect", "x": 3.4, "y": 5.2, "w": 1.9, "h": 0.8, "fc": "#EAF3FB"},
            {"type": "text", "x": 4.35, "y": 5.6, "label": "分路隔离开关\n+漏电保护", "size": 8.5},
            {"type": "arrow", "x1": 2.25, "y1": 5.6, "x2": 3.3, "y2": 5.6, "label": ""},
            {"type": "text", "x": 8.2, "y": 6.3, "label": "开关箱（三级）", "size": 10},
            {"type": "rect", "x": 7.1, "y": 5.2, "w": 1.9, "h": 0.8, "fc": "#EAF3FB"},
            {"type": "text", "x": 8.05, "y": 5.6, "label": "一机一闸\n一漏一箱", "size": 8.5},
            {"type": "arrow", "x1": 5.4, "y1": 5.6, "x2": 7.0, "y2": 5.6, "label": ""},
            {"type": "rect", "x": 2.0, "y": 1.2, "w": 6.0, "h": 2.2, "label": "用电设备作业区（示意）",
             "style": "dashed", "fc": "#F7F7F7"},
            {"type": "arrow", "x1": 8.05, "y1": 5.15, "x2": 8.05, "y2": 3.5, "label": ""},
            {"type": "text", "x": 5.0, "y": 0.55, "label": "注：一级箱—二级箱—开关箱距离与接地做法按规范与方案执行", "size": 9},
        ],
    },
]


def main():
    ap = argparse.ArgumentParser(description="06-智能配图 示意图生成（不 AI 生图）")
    ap.add_argument("spec", nargs="?", help="spec JSON 路径")
    ap.add_argument("--out", help="输出目录（默认 scripts/out）")
    ap.add_argument("--demo", action="store_true", help="生成三张示例图")
    ap.add_argument("--check", action="store_true", help="只校验 spec，不出图")
    a = ap.parse_args()

    if a.demo:
        out = a.out or os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
        ok = 0
        for spec in DEMOS:
            r = build(spec, out)
            ok += 1 if r else 0
        print(f"\n示例 {ok}/{len(DEMOS)} 张生成成功 → {out}")
        return
    if not a.spec:
        ap.print_help()
        return
    spec = json.load(open(a.spec, encoding="utf-8"))
    if a.check:
        errs = validate_spec(spec)
        print("校验通过" if not errs else "校验未通过：\n" + "\n".join(" - " + e for e in errs))
        return
    build(a.spec, a.out)


if __name__ == "__main__":
    main()
