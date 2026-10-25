#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cad_visual.py — 图纸视觉分析扩展（源自开源 cad-viewer 技能，2026-08-17 并入）

为 01-图纸解析引擎 新增两个能力：
  1. screenshot — 按图块/图层/区域渲染 DXF 为可视化图像（PNG/PDF/SVG）
                 用途：AI 视觉复核、会审标注、方案插图
  2. distance  — 按图块名/句柄/坐标计算实体间 2D/3D 距离
                 用途：净距合规核查、设备间距验证

依赖：ezdxf、matplotlib（引擎已有）
用法：
  python cad_visual.py screenshot <dxf> --block-name 10KV.GenSet.01 --radius 5000 -o shot.png
  python cad_visual.py screenshot <dxf> --layer-name EC.SingleLine -o layer.png
  python cad_visual.py screenshot <dxf> --region "100,200,5000,4000" -o region.png
  python cad_visual.py screenshot <dxf> -o full.png
  python cad_visual.py distance <dxf> --entity1 10KV.GenSet.01IncomingHV --entity2 10KV.RouteA-01Incoming.BreakerHV
  python cad_visual.py distance <dxf> --coord1 "100,200" --coord2 "500,600"

输出：JSON 到 stdout（status/success 或 status/error），与 01 引擎其他工具一致
"""

import sys
import os
import json
import math
import argparse


def _load_doc(dxf_path):
    """加载 DXF 文档（与 cad_extract 一致，只支持 DXF；DWG 需先经 ODA 转换）"""
    import ezdxf
    if not os.path.exists(dxf_path):
        raise FileNotFoundError(f"文件不存在: {dxf_path}")
    try:
        doc = ezdxf.readfile(dxf_path)
    except Exception as e:
        raise ValueError(f"无法读取 DXF（确认已通过 ODAFileConverter 从 DWG 转换）: {e}")
    return doc


def _get_unit_name(doc):
    """读取图纸单位（工程常用毫米 mm）"""
    try:
        ins = doc.header.get("$INSUNITS", 0)
        units = {0: "无单位", 1: "英寸", 2: "英尺", 4: "毫米", 5: "厘米", 6: "米"}
        return units.get(int(ins), f"代码{ins}")
    except Exception:
        return "未知"


# ==================== distance 功能 ====================

def _get_entity_center(entity):
    """获取实体中心/插入点坐标（支持 INSERT/LINE/CIRCLE/ARC/TEXT/MTEXT/LWPOLYLINE）"""
    try:
        etype = entity.dxftype()
        if etype == "INSERT":
            return (entity.dxf.insert.x, entity.dxf.insert.y, entity.dxf.insert.z)
        elif etype == "LINE":
            return ((entity.dxf.start.x + entity.dxf.end.x) / 2,
                    (entity.dxf.start.y + entity.dxf.end.y) / 2, 0)
        elif etype in ("CIRCLE", "ARC"):
            return (entity.dxf.center.x, entity.dxf.center.y, entity.dxf.center.z)
        elif etype in ("TEXT", "MTEXT"):
            if hasattr(entity.dxf, "insert"):
                return (entity.dxf.insert.x, entity.dxf.insert.y, 0)
        elif etype == "LWPOLYLINE":
            pts = entity.get_points("xy")
            if pts:
                return (sum(p[0] for p in pts) / len(pts),
                        sum(p[1] for p in pts) / len(pts), 0)
        elif etype == "POINT":
            return (entity.dxf.location.x, entity.dxf.location.y, 0)
    except Exception:
        pass
    return None


def _find_entity_position(doc, identifier):
    """通过 handle 或 block_name 查找实体位置"""
    # 先尝试按 handle（句柄）查找
    try:
        entity = doc.entitydb.get(identifier)
        if entity:
            pos = _get_entity_center(entity)
            if pos:
                return pos
    except Exception:
        pass
    # 再按 block name 查找 INSERT（图块实例，可能有多个，取第一个）
    msp = doc.modelspace()
    for entity in msp.query("INSERT"):
        if entity.dxf.name == identifier:
            return (entity.dxf.insert.x, entity.dxf.insert.y, entity.dxf.insert.z)
    return None


def cal_distance(dxf_path, entity1="", entity2="", coord1="", coord2=""):
    """计算两个实体/坐标之间的 2D 和 3D 距离"""
    doc = _load_doc(dxf_path)

    def _resolve_point(identifier, coord):
        if coord:
            try:
                parts = [float(x) for x in coord.split(",")]
                return tuple(parts + [0.0] * (3 - len(parts)))
            except ValueError:
                return None
        if identifier:
            return _find_entity_position(doc, identifier)
        return None

    pos1 = _resolve_point(entity1, coord1)
    pos2 = _resolve_point(entity2, coord2)

    if pos1 is None:
        return {"status": "error", "message": f"无法定位第一个实体/坐标: '{entity1 or coord1}'"}
    if pos2 is None:
        return {"status": "error", "message": f"无法定位第二个实体/坐标: '{entity2 or coord2}'"}

    dx = pos2[0] - pos1[0]
    dy = pos2[1] - pos1[1]
    dz = (pos2[2] - pos1[2]) if len(pos1) > 2 and len(pos2) > 2 else 0.0

    dist_2d = math.hypot(dx, dy)
    dist_3d = math.sqrt(dx ** 2 + dy ** 2 + dz ** 2)

    return {
        "status": "success",
        "point1": {"x": round(pos1[0], 4), "y": round(pos1[1], 4), "z": round(pos1[2], 4) if len(pos1) > 2 else 0},
        "point2": {"x": round(pos2[0], 4), "y": round(pos2[1], 4), "z": round(pos2[2], 4) if len(pos2) > 2 else 0},
        "distance_2d": round(dist_2d, 4),
        "distance_3d": round(dist_3d, 4),
        "delta_x": round(dx, 4),
        "delta_y": round(dy, 4),
        "delta_z": round(dz, 4),
        "unit": _get_unit_name(doc),
    }


# ==================== screenshot 功能 ====================

def _resolve_view_region(doc, block_name="", handle="", layer_name="", region="", radius=None):
    """确定截图窗口 (start_x, start_y, width, height)；返回 None 表示全图"""
    msp = doc.modelspace()
    radius = radius or 2000

    if region:
        parts = [float(x) for x in region.split(",")]
        if len(parts) != 4:
            raise ValueError("--region 格式应为 'x,y,w,h'")
        return tuple(parts)

    if block_name:
        for entity in msp.query("INSERT"):
            if entity.dxf.name == block_name:
                ip = entity.dxf.insert
                return (ip.x - radius, ip.y - radius, radius * 2, radius * 2)
        raise ValueError(f"未找到名为 '{block_name}' 的图块")

    if handle:
        try:
            entity = doc.entitydb.get(handle)
            if entity and entity.dxftype() == "INSERT":
                ip = entity.dxf.insert
                return (ip.x - radius, ip.y - radius, radius * 2, radius * 2)
        except Exception:
            pass
        raise ValueError(f"无法通过 handle '{handle}' 找到 INSERT 实体")

    if layer_name:
        ents = msp.query(f'*[layer=="{layer_name}"]')
        if len(ents) == 0:
            raise ValueError(f"图层 '{layer_name}' 上没有实体")
        min_x = min_y = float("inf")
        max_x = max_y = float("-inf")
        for e in ents:
            try:
                if e.dxftype() == "INSERT":
                    px, py = e.dxf.insert.x, e.dxf.insert.y
                    min_x, min_y = min(min_x, px), min(min_y, py)
                    max_x, max_y = max(max_x, px), max(max_y, py)
                elif e.dxftype() == "LINE":
                    for pt in (e.dxf.start, e.dxf.end):
                        min_x, min_y = min(min_x, pt.x), min(min_y, pt.y)
                        max_x, max_y = max(max_x, pt.x), max(max_y, pt.y)
                elif e.dxftype() in ("CIRCLE", "ARC"):
                    c = e.dxf.center
                    r = e.dxf.radius
                    min_x, min_y = min(min_x, c.x - r), min(min_y, c.y - r)
                    max_x, max_y = max(max_x, c.x + r), max(max_y, c.y + r)
                elif e.dxftype() == "LWPOLYLINE":
                    for p in e.get_points("xy"):
                        min_x, min_y = min(min_x, p[0]), min(min_y, p[1])
                        max_x, max_y = max(max_x, p[0]), max(max_y, p[1])
            except Exception:
                continue
        if min_x == float("inf"):
            raise ValueError("无法计算图层的边界框")
        padding = radius
        return (min_x - padding, min_y - padding,
                (max_x - min_x) + padding * 2, (max_y - min_y) + padding * 2)

    # 全图
    return None


def render_screenshot(dxf_path, output_path, block_name="", handle="", layer_name="",
                      region="", radius=None, pixel_size=3000, background="#FFFFFF"):
    """按图块/图层/区域渲染 DXF 为图像（ezdxf 官方渲染，PNG/PDF/SVG）"""
    doc = _load_doc(dxf_path)
    msp = doc.modelspace()

    window = _resolve_view_region(doc, block_name, handle, layer_name, region, radius)

    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from ezdxf.addons.drawing import RenderContext, Frontend
        from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
    except ImportError:
        return {"status": "error",
                "message": "matplotlib 未安装，无法渲染截图。安装: pip install matplotlib"}

    os.makedirs(os.path.dirname(os.path.abspath(output_path)) or ".", exist_ok=True)

    fig_size = pixel_size / 100  # dpi=100 时 figsize=pixel/100 英寸
    fig = plt.figure(figsize=(fig_size, fig_size))
    ax = fig.add_axes([0, 0, 1, 1])

    ctx = RenderContext(doc)
    backend = MatplotlibBackend(ax)
    backend.set_background(background)
    frontend = Frontend(ctx, backend)
    frontend.draw_layout(msp, finalize=True)

    if window is not None:
        start_x, start_y, width, height = window
        ax.set_xlim(start_x, start_x + width)
        ax.set_ylim(start_y, start_y + height)

    ext = os.path.splitext(output_path)[1].lower()
    fmt = {"png": "png", ".pdf": "pdf", ".svg": "svg"}.get(ext, "png")
    fig.savefig(output_path, format=fmt, dpi=100)
    plt.close(fig)

    if not os.path.exists(output_path):
        return {"status": "error", "message": "截图文件未生成"}

    return {
        "status": "success",
        "output": os.path.abspath(output_path),
        "file_size_kb": round(os.path.getsize(output_path) / 1024, 1),
        "method": "matplotlib",
        "window": None if window is None else {
            "x": round(window[0], 1), "y": round(window[1], 1),
            "w": round(window[2], 1), "h": round(window[3], 1),
        },
        "unit": _get_unit_name(doc),
    }


# ==================== CLI ====================

def main():
    parser = argparse.ArgumentParser(description="图纸视觉分析：截图 + 距离计算")
    sub = parser.add_subparsers(dest="command", required=True)

    # screenshot 子命令
    ps = sub.add_parser("screenshot", help="渲染 DXF 为图像")
    ps.add_argument("file", help="DXF 文件路径")
    ps.add_argument("--block-name", default="", help="按图块名居中截图")
    ps.add_argument("--handle", default="", help="按实体句柄截图")
    ps.add_argument("--layer-name", default="", help="按图层边界框截图")
    ps.add_argument("--region", default="", help="自定义区域 x,y,w,h")
    ps.add_argument("--radius", type=float, default=None, help="扩展半径/边距")
    ps.add_argument("--pixel-size", type=int, default=3000, help="输出像素尺寸")
    ps.add_argument("--output", "-o", default="", help="输出路径（png/pdf/svg）")
    ps.add_argument("--background", default="#FFFFFF", help="背景色")

    # distance 子命令
    pd = sub.add_parser("distance", help="计算实体间距离")
    pd.add_argument("file", help="DXF 文件路径")
    pd.add_argument("--entity1", default="", help="第一个实体（图块名或句柄）")
    pd.add_argument("--entity2", default="", help="第二个实体（图块名或句柄）")
    pd.add_argument("--coord1", default="", help="第一个坐标 x,y[,z]")
    pd.add_argument("--coord2", default="", help="第二个坐标 x,y[,z]")

    args = parser.parse_args()

    if args.command == "screenshot":
        if not args.output:
            print(json.dumps({"status": "error", "message": "缺少 --output 输出路径"},
                             ensure_ascii=False))
            sys.exit(1)
        result = render_screenshot(args.file, args.output,
                                   block_name=args.block_name, handle=args.handle,
                                   layer_name=args.layer_name, region=args.region,
                                   radius=args.radius, pixel_size=args.pixel_size,
                                   background=args.background)
    elif args.command == "distance":
        result = cal_distance(args.file, args.entity1, args.entity2,
                              args.coord1, args.coord2)
    else:
        result = {"status": "error", "message": "未知命令"}

    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result.get("status") == "success" else 1)


if __name__ == "__main__":
    main()