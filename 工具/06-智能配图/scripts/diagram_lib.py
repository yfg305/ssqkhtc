# -*- coding: utf-8 -*-
"""示意图库索引（v2.5）：把 diagrams/*.json 变成可匹配的"图库"，供配图引擎兜底取图。

为什么不直接扫 PNG：示意图的价值在**它依据哪条规范、画了哪些工序**，
这些写在同名 .json/.md 里。按 json 建索引，才能用和实拍图库同一套打分逻辑匹配，
也才能在图注里带出"依据 xxx（示意图，非实拍）"。

安全阀：
    spec 里 "demo": true 的示例图默认**不进**索引——
    示例数据是编的，混进正式方案就是把编的数字当现场实测，这是红线。
"""
import glob
import json
import os

SCHEMATIC_TAG = "示意图，非实拍"


def _spec_texts(spec):
    """把 spec 里所有可检索文字捞出来（标题、依据、节点、标签、轴名）"""
    parts = [spec.get("title") or "", spec.get("source") or ""]
    if spec.get("name"):
        parts.append(spec["name"])
    for n in spec.get("nodes") or []:
        parts.append(str(n.get("text") or ""))
        if n.get("note"):
            parts.append(str(n["note"]))
    for s in spec.get("series") or []:
        parts.append(str(s.get("name") or ""))
    for it in spec.get("items") or []:
        if it.get("label"):
            parts.append(str(it["label"]))
    parts += [spec.get("xlabel") or "", spec.get("ylabel") or ""]
    return [p for p in parts if p]


def load_diagram_index(diagrams_dir, include_demo=False):
    """返回 {"images": [...]}，与 image_index.json 同构，可直接喂给 match_core"""
    images = []
    if not diagrams_dir or not os.path.isdir(diagrams_dir):
        return {"images": images}
    for jp in sorted(glob.glob(os.path.join(diagrams_dir, "*.json"))):
        try:
            spec = json.load(open(jp, encoding="utf-8"))
        except Exception:
            continue
        if spec.get("demo") and not include_demo:
            continue
        png = os.path.splitext(jp)[0] + ".png"
        if not os.path.exists(png):
            continue
        images.append({
            "category": "示意图",
            "name": spec.get("title") or os.path.basename(png),
            "filename": os.path.basename(png),
            "path": png,
            "labels": _spec_texts(spec),
            "schematic": True,
            "source": spec.get("source") or "",
            "kind": spec.get("type"),
        })
    return {"images": images}


def count(diagrams_dir, include_demo=False):
    return len(load_diagram_index(diagrams_dir, include_demo)["images"])


if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    d = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "diagrams")
    for flag in (False, True):
        idx = load_diagram_index(d, include_demo=flag)
        print(f"include_demo={flag}: {len(idx['images'])} 张")
        for im in idx["images"]:
            print(f"   [{im['kind']}] {im['filename']}  依据={im['source'][:40]}")
