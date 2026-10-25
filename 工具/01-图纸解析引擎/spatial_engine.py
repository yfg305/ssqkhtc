#!/usr/bin/env python3
"""
spatial_engine.py — 图纸空间理解引擎（v3.3 新增）

把 FloorPlanCAD 的 YOLO 门窗墙检测 + cad_visual.py 的实体距离测量
整合进 01 图纸解析引擎，输出写入 project_data.json 的 spatial_* 字段。

功能：
  1. yolo_spatial_detect()    — DXF→PNG（matplotlib）→ YOLO 检测 → 像素↔DXF 坐标换算
  2. measure_entity_distances() — 指定实体对 2D/3D 距离（调用 cad_visual.cal_distance）
  3. auto_measure_clearances()  — 自动计算 YOLO 检测到的门/窗与最近墙体的净距
  4. integrate_spatial()      — 将空间数据合并进 project_data dict
  5. run_spatial_pipeline()   — 一键走完整空间理解管线

依赖：
  - ezdxf + matplotlib（01 引擎已有）
  - ultralytics YOLO（FloorPlanCAD 已装，权重路径可配置）
  - cad_visual.py（01 引擎已有）

配置（config.json 可选扩展）：
  "yolo_model":  "H:\\aiyfg\\FloorPlanCAD\\runs\\yolo11n_floorplan_v1\\weights\\best.pt"
  "yolo_conf":   0.25
  "render_scale": 10.0   # 渲染时像素/毫米，影响 PNG 大小和检测精度
"""

import subprocess
import json
import os
import sys
import math
import tempfile
from pathlib import Path
from typing import Optional, List, Dict, Any, Tuple
from dataclasses import dataclass, asdict, field


BASE_DIR = Path(__file__).parent
CONFIG_FILE = BASE_DIR / "config.json"

# 默认路径（可被 config.json 覆盖）
DEFAULT_YOLO_MODEL = r"H:\aiyfg\FloorPlanCAD\runs\yolo11n_floorplan_v1\weights\best.pt"
DEFAULT_YOLO_CONF = 0.25
DEFAULT_RENDER_SCALE = 10.0  # 像素/毫米，10 意味着 1m 建筑距离 = 100px
CLASS_NAMES = {0: "door", 1: "window", 2: "wall"}


# ============================================================
# 配置
# ============================================================

def _load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def _get_yolo_path(config: dict) -> Optional[str]:
    p = config.get("yolo_model", DEFAULT_YOLO_MODEL)
    if p and os.path.exists(p):
        return p
    return None


def _get_render_scale(config: dict) -> float:
    return float(config.get("render_scale", DEFAULT_RENDER_SCALE))


# ============================================================
# 内部：DXF 渲染（内联，不依赖 render_dxf.py subprocess）
# ============================================================

def _render_dxf_to_png(dxf_path: str,
                       out_png: str,
                       scale: float = 10.0) -> Optional[dict]:
    """把 DXF 渲染为 PNG，返回渲染参数（用于像素↔DXF 坐标换算）。

    返回 dict:
        {
          "png": out_png,
          "png_size": [W, H],   # 像素
          "dxf_extent": [x0, y0, x1, y1],  # DXF mm
          "scale": scale,        # px/mm
          "dpi": 100
        }
    """
    import ezdxf
    from ezdxf import recover
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection

    try:
        doc, _ = recover.readfile(dxf_path)
    except Exception as e:
        print(f"  [spatial] DXF 读取失败: {e}")
        return None

    msp = doc.modelspace()

    # 递归展开块引用，收集线段和文字
    out_lines = []

    def _collect(entity, matrix=None):
        etype = entity.dxftype()
        if etype == "INSERT":
            try:
                for v in entity.virtual_entities():
                    _collect(v)
            except Exception:
                pass
            return
        try:
            if etype == "LINE":
                s = (entity.dxf.start.x, entity.dxf.start.y)
                e = (entity.dxf.end.x, entity.dxf.end.y)
                out_lines.append((s, e))
            elif etype in ("LWPOLYLINE", "POLYLINE"):
                pts = list(entity.vertices_in_wcs())
                if entity.closed:
                    pts.append(pts[0])
                for i in range(len(pts) - 1):
                    out_lines.append(((pts[i].x, pts[i].y), (pts[i+1].x, pts[i+1].y)))
            elif etype == "CIRCLE":
                cx, cy, r = entity.dxf.center.x, entity.dxf.center.y, entity.dxf.radius
                n = 36
                for i in range(n):
                    a1, a2 = i * 360 / n, (i + 1) * 360 / n
                    out_lines.append((
                        (cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1))),
                        (cx + r * math.cos(math.radians(a2)), cy + r * math.sin(math.radians(a2)))
                    ))
            elif etype == "ARC":
                cx, cy = entity.dxf.center.x, entity.dxf.center.y
                r = entity.dxf.radius
                a1, a2 = entity.dxf.start_angle, entity.dxf.end_angle
                if a2 < a1:
                    a2 += 360
                n = max(8, int((a2 - a1) / 5))
                for i in range(n):
                    ra, rb = a1 + (a2 - a1) * i / n, a1 + (a2 - a1) * (i + 1) / n
                    out_lines.append((
                        (cx + r * math.cos(math.radians(ra)), cy + r * math.sin(math.radians(ra))),
                        (cx + r * math.cos(math.radians(rb)), cy + r * math.sin(math.radians(rb)))
                    ))
        except Exception:
            pass

    for e in msp:
        try:
            _collect(e)
        except Exception:
            pass

    if not out_lines:
        print("  [spatial] 无可渲染实体，跳过空间检测")
        return None

    # 计算边界
    all_pts = []
    for s, e in out_lines:
        all_pts += [s, e]
    xs = [p[0] for p in all_pts]
    ys = [p[1] for p in all_pts]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    if x1 - x0 < 1e-6 or y1 - y0 < 1e-6:
        print("  [spatial] DXF 边界过小")
        return None

    W = int((x1 - x0) * scale)
    H = int((y1 - y0) * scale)
    W = min(W, 16000)
    H = min(H, 16000)

    fig = plt.figure(figsize=(W / 100, H / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.invert_yaxis()

    if out_lines:
        segs = [((s[0], s[1]), (e[0], e[1])) for s, e in out_lines]
        lc = LineCollection(segs, linewidths=0.5, colors="black")
        ax.add_collection(lc)

    ax.axis("off")
    fig.savefig(out_png, dpi=100, facecolor="white")
    plt.close(fig)

    print(f"  [spatial] PNG 渲染完成: {W}x{H}px  (DXF 边界 {x0:.0f},{y0:.0f} → {x1:.0f},{y1:.0f}, scale={scale} px/mm)")
    return {
        "png": out_png,
        "png_size": [W, H],
        "dxf_extent": [x0, y0, x1, y1],
        "scale": scale,
        "dpi": 100,
    }


# ============================================================
# 像素坐标 → DXF 坐标 换算
# ============================================================

def _px_to_dxf(px: float, py: float, render_info: dict) -> Tuple[float, float]:
    """把 PNG 像素坐标 (px, py) 换算回 DXF mm 坐标。

    matplotlib 渲染参数：
      x_px = (x_dxf - x0) * scale
      y_px = (y1 - y_dxf) * scale   (Y 轴翻转)
    """
    x0, y0, x1, y1 = render_info["dxf_extent"]
    scale = render_info["scale"]
    x_dxf = x0 + px / scale
    y_dxf = y1 - py / scale
    return round(x_dxf, 2), round(y_dxf, 2)


def _bbox_px_to_dxf(bbox_px: list, render_info: dict) -> dict:
    """像素 bbox [x1_px, y1_px, x2_px, y2_px] → DXF bbox + 中心点"""
    x1p, y1p, x2p, y2p = bbox_px
    x1d, y1d = _px_to_dxf(x1p, y2p, render_info)  # 注意 Y 轴翻转
    x2d, y2d = _px_to_dxf(x2p, y1p, render_info)
    x_min, x_max = min(x1d, x2d), max(x1d, x2d)
    y_min, y_max = min(y1d, y2d), max(y1d, y2d)
    w_dxf = x_max - x_min
    h_dxf = y_max - y_min
    return {
        "bbox_dxf": [round(x_min, 1), round(y_min, 1),
                     round(w_dxf, 1), round(h_dxf, 1)],
        "center_dxf": [round((x_min + x_max) / 2, 1),
                        round((y_min + y_max) / 2, 1)],
    }


# ============================================================
# 功能 1：YOLO 空间检测
# ============================================================

def yolo_spatial_detect(dxf_path: str,
                        config: dict = None,
                        out_dir: str = None) -> Optional[dict]:
    """DXF → PNG → YOLO 检测门窗墙 → 像素↔DXF 坐标换算。

    Args:
        dxf_path:  DXF 文件路径（DWG 需先经 ODA 转换）
        config:    01 引擎 config dict
        out_dir:   临时 PNG 输出目录（默认 tempfile）

    Returns:
        {
          "detections": [
            {"class": "door", "confidence": 0.87,
             "bbox_px": [x1,y1,x2,y2],
             "bbox_dxf": [x_mm,y_mm,w_mm,h_mm],
             "center_dxf": [cx_mm, cy_mm]},
            ...
          ],
          "class_counts": {"door": 12, "window": 20, "wall": 10},
          "render_info": {
            "dxf_extent": [x0,y0,x1,y1],
            "scale": 10.0,
            "png_size": [W,H],
            "png": "临时PNG路径",
          }
        } 或 None（模型/依赖缺失时）
    """
    cfg = config if config is not None else _load_config()
    model_path = _get_yolo_path(cfg)
    if not model_path:
        print(f"  [spatial] YOLO 模型未找到: {DEFAULT_YOLO_MODEL}")
        print(f"            请在 config.json 设 yolo_model 或安装 ultralytics 训练模型")
        return None

    scale = _get_render_scale(cfg)
    conf = float(cfg.get("yolo_conf", DEFAULT_YOLO_CONF))

    # 渲染 DXF → PNG
    if out_dir is None:
        out_dir = tempfile.mkdtemp(prefix="spatial_")
    out_dir = str(Path(out_dir))
    os.makedirs(out_dir, exist_ok=True)
    stem = Path(dxf_path).stem
    png_path = os.path.join(out_dir, f"{stem}_spatial.png")

    render_info = _render_dxf_to_png(dxf_path, png_path, scale)
    if not render_info:
        return None

    # 运行 YOLO
    try:
        from ultralytics import YOLO
    except ImportError:
        print("  [spatial] ultralytics 未安装（pip install ultralytics）")
        return None

    try:
        model = YOLO(model_path)
    except Exception as e:
        print(f"  [spatial] YOLO 模型加载失败: {e}")
        return None

    import cv2
    import numpy as np

    try:
        img = cv2.imdecode(np.fromfile(png_path, np.uint8), cv2.IMREAD_COLOR)
    except Exception as e:
        print(f"  [spatial] PNG 读取失败: {e}")
        return None

    h, w = img.shape[:2]
    # 推理时缩放保持长宽比
    imgsz = 1280
    rscale = imgsz / max(w, h)
    if rscale < 1:
        rw, rh = int(w * rscale), int(h * rscale)
    else:
        rw, rh = w, h
    resized = cv2.resize(img, (rw, rh))

    results = model.predict(resized, conf=conf, iou=0.4, imgsz=imgsz, verbose=False)[0]

    detections = []
    class_counts = {"door": 0, "window": 0, "wall": 0}

    if results.boxes is not None:
        for b in results.boxes:
            cls = int(b.cls[0])
            cval = float(b.conf[0])
            x1p, y1p, x2p, y2p = [v / rscale for v in b.xyxy[0].tolist()]
            bbox_px = [round(x1p, 1), round(y1p, 1), round(x2p, 1), round(y2p, 1)]
            dxf_info = _bbox_px_to_dxf(bbox_px, render_info)
            cname = CLASS_NAMES.get(cls, f"cls{cls}")
            class_counts[cname] = class_counts.get(cname, 0) + 1
            detections.append({
                "class": cname,
                "confidence": round(cval, 3),
                "bbox_px": bbox_px,
                **dxf_info,
            })

    result = {
        "detections": detections,
        "class_counts": class_counts,
        "render_info": {
            "dxf_extent": render_info["dxf_extent"],
            "scale": render_info["scale"],
            "png_size": render_info["png_size"],
            "png": png_path,
        },
    }
    print(f"  [spatial] YOLO 检测完成: "
          f"door={class_counts.get('door',0)} "
          f"window={class_counts.get('window',0)} "
          f"wall={class_counts.get('wall',0)}  (conf≥{conf})")
    return result


# ============================================================
# 功能 2：实体距离测量
# ============================================================

def measure_entity_distances(dxf_path: str,
                             entity_pairs: List[Tuple[str, str]] = None,
                             config: dict = None) -> List[dict]:
    """计算指定实体对之间的距离。

    Args:
        dxf_path:     DXF 文件
        entity_pairs: [(实体1, 实体2), ...]，实体可以用句柄或图块名
        config:       01 引擎 config

    Returns:
        [{
          "entity1": str, "entity2": str,
          "dist_2d_mm": float, "dist_3d_mm": float,
          "unit": "mm"
        }, ...]
    """
    if not entity_pairs:
        return []

    # 把 CAD 路径加进 sys.path
    sys.path.insert(0, str(BASE_DIR))
    try:
        from cad_visual import _load_doc, _find_entity_position, _get_entity_center
    except ImportError:
        print("  [spatial] cad_visual.py 不可用，距离测量跳过")
        return []

    try:
        doc = _load_doc(dxf_path)
    except Exception as e:
        print(f"  [spatial] DXF 加载失败: {e}")
        return []

    results = []
    for ent1, ent2 in entity_pairs:
        pos1 = _find_entity_position(doc, ent1)
        pos2 = _find_entity_position(doc, ent2)
        if pos1 is None:
            print(f"  [spatial] 实体未找到: '{ent1}'")
            continue
        if pos2 is None:
            print(f"  [spatial] 实体未找到: '{ent2}'")
            continue
        dx, dy, dz = pos2[0] - pos1[0], pos2[1] - pos1[1], pos2[2] - pos1[2]
        dist_2d = math.hypot(dx, dy)
        dist_3d = math.sqrt(dx**2 + dy**2 + dz**2)
        results.append({
            "entity1": ent1, "entity2": ent2,
            "dist_2d_mm": round(dist_2d, 2),
            "dist_3d_mm": round(dist_3d, 2),
            "unit": "mm",
        })

    if results:
        print(f"  [spatial] 距离测量: {len(results)} 对")
    return results


# ============================================================
# 功能 3：自动净距计算（门/窗 到最近墙体）
# ============================================================

def auto_measure_clearances(detect_result: dict,
                            threshold_mm: float = 5000) -> List[dict]:
    """从 YOLO 检测结果中自动计算门/窗到最近墙体的净距。

    策略：对每个 door/window，找最近的 wall bbox 中心，
    计算两点距离，仅保留 < threshold_mm 的结果。

    Args:
        detect_result:  yolo_spatial_detect() 的输出
        threshold_mm:  只保留净距小于此值的（避免跨房间计算）

    Returns:
        [{
          "object": "door|window",
          "center_dxf": [x, y],
          "nearest_wall_center": [x, y],
          "clearance_mm": float,
        }, ...]
    """
    dets = detect_result.get("detections", [])
    walls = [d for d in dets if d.get("class") == "wall" and d.get("center_dxf")]
    targets = [d for d in dets if d.get("class") in ("door", "window") and d.get("center_dxf")]

    if not walls or not targets:
        return []

    results = []
    for t in targets:
        tx, ty = t["center_dxf"]
        best_wall = None
        best_dist = float("inf")
        for w in walls:
            wx, wy = w["center_dxf"]
            d = math.hypot(tx - wx, ty - wy)
            if d < best_dist:
                best_dist = d
                best_wall = w

        if best_dist <= threshold_mm:
            results.append({
                "object": t.get("class", ""),
                "confidence": t.get("confidence", 0),
                "center_dxf": t["center_dxf"],
                "nearest_wall_center": best_wall["center_dxf"] if best_wall else None,
                "clearance_mm": round(best_dist, 1),
            })

    results.sort(key=lambda x: x["clearance_mm"])
    print(f"  [spatial] 自动净距计算: {len(results)} 条（≤{threshold_mm:.0f}mm）")
    return results


# ============================================================
# 功能 4：合并进 project_data
# ============================================================

def integrate_spatial(project_data: dict,
                      spatial: dict = None,
                      distances: list = None,
                      clearances: list = None) -> dict:
    """把空间数据合并进 project_data dict（schema v1.2 扩展）。

    添加字段：
      - spatial_detections[]   — YOLO 检测结果
      - spatial_clearances[]   — 门/窗到墙体净距
      - spatial_distances[]    — 指定实体对距离
      - spatial_metadata{}     — 检测参数
    """
    if spatial:
        project_data["spatial_detections"] = spatial.get("detections", [])
        ri = spatial.get("render_info", {})
        project_data["spatial_metadata"] = {
            "class_counts": spatial.get("class_counts", {}),
            "dxf_extent_mm": ri.get("dxf_extent"),
            "render_scale_px_mm": ri.get("scale"),
            "png_size_px": ri.get("png_size"),
            "conf_threshold": float(spatial.get("conf_threshold", 0.25)),
        }

    if distances:
        project_data["spatial_distances"] = distances

    if clearances:
        project_data["spatial_clearances"] = clearances

    # 更新 schema_version
    project_data["schema_version"] = "1.2"
    return project_data


# ============================================================
# 功能 5：一键管线
# ============================================================

def run_spatial_pipeline(dxf_path: str,
                         project_data: dict = None,
                         config: dict = None,
                         entity_pairs: List[Tuple[str, str]] = None,
                         out_dir: str = None) -> dict:
    """一键走完整空间理解管线，输出扩展后的 project_data。

    调用顺序：
      1. yolo_spatial_detect()  → 门窗墙检测
      2. auto_measure_clearances() → 门/窗净距
      3. measure_entity_distances() → 指定实体对距离（可选）
      4. integrate_spatial() → 合并进 project_data

    Args:
        dxf_path:      DXF 文件（DWG 需先转 DXF）
        project_data:  已有的 01 引擎 project_data dict（可为 None）
        config:        01 引擎 config
        entity_pairs:  指定要测量距离的实体对（可选）
        out_dir:       临时文件输出目录（可选）

    Returns:
        扩展后的 project_data dict（含 spatial_* 字段）
    """
    cfg = config if config is not None else _load_config()

    if project_data is None:
        project_data = {"schema_version": "1.2", "spatial_detections": [],
                        "spatial_clearances": [], "spatial_distances": [],
                        "spatial_metadata": {}}

    # 1. YOLO 检测
    spatial = yolo_spatial_detect(dxf_path, cfg, out_dir)

    # 2. 自动净距
    clearances = []
    if spatial:
        clearances = auto_measure_clearances(spatial, threshold_mm=5000)

    # 3. 指定实体距离
    distances = []
    if entity_pairs:
        distances = measure_entity_distances(dxf_path, entity_pairs, cfg)

    # 4. 合并
    integrate_spatial(project_data, spatial, distances, clearances)

    n_det = len(project_data.get("spatial_detections", []))
    print(f"  [spatial] 空间管线完成: {n_det} 个检测 "
          f"{len(project_data.get('spatial_clearances', []))} 条净距 "
          f"{len(project_data.get('spatial_distances', []))} 对指定距离")
    return project_data


# ============================================================
# CLI（直接运行本文件）
# ============================================================

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="图纸空间理解引擎")
    sub = parser.add_subparsers(dest="cmd")

    p_detect = sub.add_parser("detect", help="YOLO 门窗墙检测")
    p_detect.add_argument("dxf", help="DXF 文件路径")
    p_detect.add_argument("--conf", type=float, default=DEFAULT_YOLO_CONF)

    p_dist = sub.add_parser("dist", help="实体距离测量")
    p_dist.add_argument("dxf")
    p_dist.add_argument("--e1", help="实体1（句柄或图块名）")
    p_dist.add_argument("--e2", help="实体2")

    p_all = sub.add_parser("all", help="完整空间管线（检测+净距+距离）")
    p_all.add_argument("dxf")
    p_all.add_argument("--conf", type=float, default=DEFAULT_YOLO_CONF)

    args = parser.parse_args()

    if args.cmd == "detect":
        cfg = _load_config()
        cfg["yolo_conf"] = args.conf
        r = yolo_spatial_detect(args.dxf, cfg)
        if r:
            print(json.dumps(r, ensure_ascii=False, indent=2))
        else:
            print("检测失败（模型或依赖缺失）")
    elif args.cmd == "dist":
        cfg = _load_config()
        pairs = [(args.e1, args.e2)] if args.e1 and args.e2 else []
        r = measure_entity_distances(args.dxf, pairs, cfg)
        print(json.dumps(r, ensure_ascii=False, indent=2))
    elif args.cmd == "all":
        cfg = _load_config()
        cfg["yolo_conf"] = args.conf
        r = run_spatial_pipeline(args.dxf, None, cfg)
        print(json.dumps(r, ensure_ascii=False, indent=2))
    else:
        parser.print_help()
