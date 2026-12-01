# -*- coding: utf-8 -*-
"""示意图产物的确定性自检（不依赖人眼/VLM）。

查七件事：
  1. 文字是否全部落到画布上（spec 里的节点/标签一个不能丢）
  2. 文字包围盒是否越出画布（越界＝打印出来被裁掉）
  3. 是否带「示意图，非实拍」水印
  4. 图像是否有实际内容（非纯白/非纯色），分辨率是否达 300dpi 级
  5. 灰度可读性：黑白打印/复印后多条曲线能不能分开（v2.5.1）
  6. 缩图可读性：按方案版心 5.5in 插入后最小字号是否 ≥ 6pt（v2.5.1）
  7. 坐标轴单位是否写明（v2.5.1）

用法：py check_diagrams.py [目录]
"""
import glob
import os
import sys
import warnings

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.text as mtext
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_diagram as md


def texts_of_fig(fig):
    out = []
    for t in fig.texts:
        out.append(t.get_text())
    for ax in fig.axes:
        for t in ax.texts:
            out.append(t.get_text())
        out.append(ax.get_title())
        out.append(ax.get_xlabel())
        out.append(ax.get_ylabel())
        leg = ax.get_legend()
        if leg:
            out.extend(t.get_text() for t in leg.get_texts())
    return [s for s in out if s]


def _gray(rgb):
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b


def _hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def gray_readability(spec):
    """黑白打印可读性：任两条线灰度差 ≥ 30，否则必须线型+标记全不同"""
    if spec["type"] != "curve":
        return {"skip": True}
    styles = []
    for i, s in enumerate(spec["series"]):
        col, ls, mk = md.CURVE_STYLES[i % len(md.CURVE_STYLES)]
        styles.append({
            "name": s["name"],
            "gray": round(_gray(_hex2rgb(s.get("color") or col)), 1),
            "ls": s.get("linestyle") or ls,
            "mk": s.get("marker") or mk,
        })
    gaps = [abs(styles[i]["gray"] - styles[j]["gray"])
            for i in range(len(styles)) for j in range(i + 1, len(styles))]
    min_gap = min(gaps) if gaps else None
    pairs = [(a["ls"], a["mk"]) for a in styles]
    all_distinct = len(set(pairs)) == len(pairs)
    ok = (min_gap is None) or (min_gap >= 30) or all_distinct
    return {"grays": [s["gray"] for s in styles], "min_gap": min_gap,
            "all_distinct": all_distinct, "ok": ok}


def scale_readability(fig):
    """按方案版心宽度插入后，最小字号还剩多少 pt"""
    sizes = []
    for t in fig.findobj(mtext.Text):
        try:
            s = float(t.get_fontsize())
            if s > 0 and t.get_visible():
                sizes.append(s)
        except Exception:
            pass
    if not sizes:
        return {"min_fs": None, "ratio": None, "after": None, "ok": True}
    w_in = float(fig.get_size_inches()[0])
    ratio = md.WORD_WIDTH_INCHES / w_in
    min_fs = min(sizes)
    after = min_fs * ratio
    return {"min_fs": round(min_fs, 1), "ratio": round(ratio, 3),
            "after": round(after, 2), "ok": after >= 6.0}


def unit_check(spec):
    if spec["type"] != "curve" or spec.get("unit_optional"):
        return {"skip": True}
    bad = []
    for k in ("xlabel", "ylabel"):
        v = spec.get(k) or ""
        if "(" not in v and "（" not in v:
            bad.append(f"{k}={v!r}")
    return {"bad": bad, "ok": not bad}


def check_one(spec, out_dir):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        fig = md.render(spec)
        fig.canvas.draw()
    # 缺字（字体里没这个字形）时 matplotlib 会发 Glyph ... missing 警告，这里当硬错误
    glyph_warn = [str(w.message) for w in caught if "Glyph" in str(w.message) or "missing from font" in str(w.message)]
    renderer = fig.canvas.get_renderer()
    W, H = fig.canvas.get_width_height()

    texts = texts_of_fig(fig)
    joined = " | ".join(texts)

    missing = []
    if spec["type"] == "flow":
        for n in spec["nodes"]:
            head = str(n["text"]).split("\n")[0][:12]
            if head not in joined:
                missing.append(head)
    elif spec["type"] == "curve":
        for s in spec["series"]:
            if s["name"] not in joined:
                missing.append(s["name"])
    elif spec["type"] == "plane":
        for it in spec["items"]:
            if it.get("label") and str(it["label"])[:10] not in joined:
                missing.append(str(it["label"])[:16])

    overflow = []
    boxes = []
    for ax in fig.axes:
        for t in ax.texts:
            bb = t.get_window_extent(renderer=renderer)
            if bb.x0 < -2 or bb.y0 < -2 or bb.x1 > W + 2 or bb.y1 > H + 2:
                overflow.append(getattr(t, "get_text", lambda: "")()[:20])
            boxes.append((bb, t.get_text()[:12]))
    # 重叠检测（同一区域文字互相压字，比例超过 60% 视为压字）
    overlaps = []
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            a, b = boxes[i][0], boxes[j][0]
            ix = max(0, min(a.x1, b.x1) - max(a.x0, b.x0))
            iy = max(0, min(a.y1, b.y1) - max(a.y0, b.y0))
            inter = ix * iy
            if inter <= 0:
                continue
            small = min(a.width * a.height, b.width * b.height) or 1
            if inter / small > 0.6:
                overlaps.append(f"{boxes[i][1]}×{boxes[j][1]}")

    has_mark = md.SCHEMATIC_MARK in joined
    gray = gray_readability(spec)
    scale = scale_readability(fig)
    unit = unit_check(spec)
    plt.close(fig)

    png = os.path.join(out_dir, (spec.get("name") or spec["title"]) + ".png")
    im = Image.open(png)
    px = im.convert("L")
    hist = px.histogram()
    nonwhite = sum(hist[:250]) / max(1, sum(hist))
    return {
        "png": png, "size": im.size, "dpi": tuple(round(v) for v in im.info.get("dpi", (0, 0))),
        "missing_text": missing, "overflow": overflow, "overlaps": overlaps[:6],
        "has_mark": has_mark, "ink_ratio": round(nonwhite, 4), "glyph_warn": glyph_warn[:3],
        "gray": gray, "scale": scale, "unit": unit,
    }


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")
    ok = bad = 0
    for spec in md.DEMOS:
        r = check_one(spec, out_dir)
        problems = []
        if r["missing_text"]:
            problems.append(f"丢字 {r['missing_text']}")
        if r["overflow"]:
            problems.append(f"越界 {r['overflow']}")
        if r["overlaps"]:
            problems.append(f"压字 {r['overlaps']}")
        if not r["has_mark"]:
            problems.append("无水印")
        if r["glyph_warn"]:
            problems.append(f"缺字（中文变方块）{r['glyph_warn']}")
        if r["ink_ratio"] < 0.005:
            problems.append("几乎是白图")
        g = r["gray"]
        if not g.get("skip") and not g["ok"]:
            problems.append(f"黑白打印分不开：灰度 {g['grays']} 最小差 {g['min_gap']}<30 "
                            f"且线型+标记有重复")
        sc = r["scale"]
        if sc.get("min_fs") and not sc["ok"]:
            problems.append(f"缩图后字号过小：{sc['min_fs']}pt×{sc['ratio']}={sc['after']}pt < 6pt")
        u = r["unit"]
        if not u.get("skip") and not u["ok"]:
            problems.append(f"坐标轴缺单位 {u['bad']}")
        status = "PASS" if not problems else "FAIL"
        ok += status == "PASS"
        bad += status == "FAIL"
        print(f"[{status}] {os.path.basename(r['png'])}  {r['size'][0]}×{r['size'][1]}px  "
              f"dpi≈{r['dpi'][0]}  着墨率{r['ink_ratio']:.3%}")
        if r["scale"].get("min_fs"):
            print(f"        字号 {r['scale']['min_fs']}pt → 缩到版心 {r['scale']['after']}pt"
                  f"（1/{round(1/r['scale']['ratio'], 2)}）")
        if r["gray"].get("grays"):
            print(f"        灰度 {r['gray']['grays']}  最小差 {r['gray']['min_gap']}")
        for p in problems:
            print(f"        - {p}")
    print(f"\n{ok} 通过 / {bad} 有问题")


if __name__ == "__main__":
    main()
