#!/usr/bin/env python3
"""
gocad_adapter.py — go-cad 能力适配层（4 项功能集成到 01 图纸解析引擎）

将 cadtools.exe（Go 二进制，unitedrhino/go-cad 封装）的 4 项独有能力
包装为 01 引擎可导入的 Python 模块，输出格式与 build_standard_result() 兼容。

4 项能力：
  1. parse_dwg()         — DWG 位级直解 R9~R2018，不依赖 ODA File Converter
  2. smart_split()       — 智能拆图，自动识别图框并输出独立 PNG/SVG
  3. extract_cpage_texts() — 全码页文本提取（GBK/UTF-16/Latin），含图层+坐标
  4. render_visual()     — 内置渲染（免 matplotlib），整图全览 + SVG 矢量

调用方式：
  import gocad_adapter as ga

  # 一键走完整 go-cad 管线（输出 01 引擎 schema）
  result = ga.integrate_into_pipeline("图纸.dwg")
  print(result["metadata"]["text_count"])

  # 或单项调用
  texts = ga.extract_cpage_texts("图纸.dwg")
  sheets = ga.smart_split("图纸.dwg")
  render = ga.render_visual("图纸.dwg", out_dir="render_out")

配置：
  config.json 中可设 "gocad_exe": "H:/aiyfg/go-cad-tools/cadtools.exe"
  也可通过环境变量 GOCAD_EXE 指定，或把 exe 放到 01 引擎目录下 gocad/cadtools.exe
"""

import subprocess
import json
import os
import csv
import shutil
import tempfile
from pathlib import Path
from typing import Optional, List, Dict, Any


# ============================================================
# 工具路径
# ============================================================

def find_gocad_exe(config: dict = None) -> Optional[str]:
    """查找 cadtools.exe 路径

    优先级：
    1. config['gocad_exe']
    2. 环境变量 GOCAD_EXE
    3. 本目录下 gocad/cadtools.exe
    4. H:\\aiyfg\\go-cad-tools\\cadtools.exe（默认项目路径）
    """
    candidates = []

    if config and config.get("gocad_exe"):
        candidates.append(config["gocad_exe"])

    if os.environ.get("GOCAD_EXE"):
        candidates.append(os.environ["GOCAD_EXE"])

    base_dir = Path(__file__).parent
    candidates.append(str(base_dir / "gocad" / "cadtools.exe"))
    candidates.append(str(base_dir / "gocad" / "cadtools64.exe"))
    candidates.append(r"H:\aiyfg\go-cad-tools\cadtools.exe")

    for p in candidates:
        if p and os.path.exists(p):
            return os.path.normpath(p)
    return None


def _run_cadtools(exe: str, dwg_path: str, out_dir: str, timeout: int = 300) -> int:
    """运行 cadtools.exe，捕获 stdout/stderr，返回退出码。

    cadtools CLI: cadtools <file_or_dir> <out_dir>
    """
    cmd = [exe, dwg_path, out_dir]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, timeout=timeout, text=True,
            encoding="utf-8", errors="replace"
        )
        # 打印 go-cad 的关键输出行
        for line in (proc.stdout or "").strip().splitlines():
            line = line.strip()
            if line:
                print(f"  [go-cad] {line}")
        if proc.returncode != 0 and proc.stderr:
            for line in (proc.stderr or "").strip().splitlines()[:5]:
                print(f"  [go-cad ⚠️] {line.strip()}")
        return proc.returncode
    except subprocess.TimeoutExpired:
        print(f"  [go-cad] 超时（{timeout}s）")
        return -1
    except Exception as e:
        print(f"  [go-cad] 调用失败: {e}")
        return -1


def _load_config() -> dict:
    """读取 01 引擎 config.json"""
    cfg_file = Path(__file__).parent / "config.json"
    if cfg_file.exists():
        try:
            with open(cfg_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}


# ============================================================
# 内部：读取 go-cad 输出文件
# ============================================================

def _read_summary(out_dir: str, stem: str) -> Optional[dict]:
    """读取 summary.json，返回对应文件的 FileResult 字典"""
    summary_path = Path(out_dir) / "summary.json"
    if not summary_path.exists():
        return None
    try:
        with open(summary_path, "r", encoding="utf-8") as f:
            results = json.load(f)
        if isinstance(results, list):
            for r in results:
                if r.get("source", "").lower().endswith(
                    (f".dwg", f".dxf")
                ) and stem.lower() in r.get("source", "").lower():
                    return r
            # 保底：取第一个
            return results[0] if results else None
        elif isinstance(results, dict):
            return results
    except Exception:
        pass
    return None


def _read_detail_csv(out_dir: str, stem: str) -> List[dict]:
    """读取 texts_detail.csv，返回 [{text, layer, x, y}] 列表"""
    csv_path = Path(out_dir) / stem / "texts_detail.csv"
    if not csv_path.exists():
        return []
    rows = []
    try:
        with open(csv_path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                text = (row.get("文本内容") or row.get("text") or "").strip()
                if not text:
                    continue
                layer = row.get("图层") or row.get("layer") or ""
                try:
                    x = float(row.get("X") or row.get("x") or 0)
                except (ValueError, TypeError):
                    x = 0.0
                try:
                    y = float(row.get("Y") or row.get("y") or 0)
                except (ValueError, TypeError):
                    y = 0.0
                rows.append({"text": text, "layer": layer, "x": x, "y": y})
    except Exception:
        pass
    return rows


# ============================================================
# 功能 1：DWG 直接解析（不依赖 ODA）
# ============================================================

def parse_dwg(dwg_path: str, out_dir: str = None,
              config: dict = None) -> Optional[dict]:
    """DWG 位级直解，输出 01 引擎 project_data.json 格式。

    适用场景：
    - ODA 未安装或转换失败时的自动降级
    - 不想装 ODA 的轻量部署
    - 旧版 DWG（ODA 不支持的版本）

    Args:
        dwg_path:  DWG/DXF 文件路径
        out_dir:   输出目录（默认 01 引擎 output/<stem>/）
        config:    01 引擎 config dict（用于查找 gocad_exe）

    Returns:
        01 引擎 schema dict，或 None（失败）
    """
    cfg = config if config is not None else _load_config()
    exe = find_gocad_exe(cfg)
    if not exe:
        print("  [go-cad] cadtools.exe 未找到，无法直解 DWG")
        return None

    dwg_path = str(Path(dwg_path).resolve())
    stem = Path(dwg_path).stem

    if not out_dir:
        out_dir = str(Path(__file__).parent / "output" / f"{stem}_gocad")
    out_dir = str(Path(out_dir).resolve())
    os.makedirs(out_dir, exist_ok=True)

    rc = _run_cadtools(exe, dwg_path, out_dir, timeout=180)
    if rc != 0:
        print(f"  [go-cad] DWG 解析失败 (rc={rc})")
        return None

    # 读取明细 CSV（含图层+坐标）
    details = _read_detail_csv(out_dir, stem)
    # 读取 summary
    summary = _read_summary(out_dir, stem)

    # 转换为 01 引擎 schema
    result = _convert_to_project_data(dwg_path, details, summary, out_dir)
    result["_go_cad_out"] = out_dir
    result["metadata"]["engine"] = "go-cad"
    result["metadata"]["conf_level"] = "C1"  # go-cad 直解 DWG 二进制，置信度高

    print(f"  [go-cad] DWG 直接解析完成: {len(result.get('texts', []))} 条文字")
    return result


# ============================================================
# 功能 2：智能拆图（自动识别图框）
# ============================================================

def smart_split(dwg_path: str, out_dir: str = None,
                config: dict = None) -> Optional[dict]:
    """自动识别图框，输出每张子图的 PNG。

    Args:
        dwg_path: DWG/DXF 文件路径
        out_dir:  输出目录
        config:   01 引擎 config

    Returns:
        {
          "source": str,
          "out_dir": str,
          "full_png": str,          # 整图全览 PNG 路径
          "sheets": [
              {"index": int, "title": str, "png": str, "svg": str}
          ]
        } 或 None
    """
    cfg = config if config is not None else _load_config()
    exe = find_gocad_exe(cfg)
    if not exe:
        print("  [go-cad] cadtools.exe 未找到")
        return None

    dwg_path = str(Path(dwg_path).resolve())
    stem = Path(dwg_path).stem

    if not out_dir:
        out_dir = str(Path(__file__).parent / "output" / f"{stem}_split")
    out_dir = str(Path(out_dir).resolve())
    os.makedirs(out_dir, exist_ok=True)

    rc = _run_cadtools(exe, dwg_path, out_dir, timeout=300)
    if rc != 0:
        print(f"  [go-cad] 拆图失败 (rc={rc})")
        return None

    # 收集输出
    sub = Path(out_dir) / stem
    sheets_dir = sub / "sheets"
    # 整图全览 PNG 写在 sheets/ 子目录
    full_png_candidate = sheets_dir / "00_full.png"
    full_png_fallback = sub / "00_full.png"
    result = {
        "source": dwg_path,
        "out_dir": out_dir,
        "full_png": str(full_png_candidate) if full_png_candidate.exists()
                     else (str(full_png_fallback) if full_png_fallback.exists() else ""),
        "svg": str(sub / "drawing.svg") if (sub / "drawing.svg").exists() else "",
        "sheets": [],
    }

    sheets_dir = sub / "sheets"
    if sheets_dir.exists():
        for png in sorted(sheets_dir.glob("*.png")):
            idx = int(png.stem.split("_")[0]) if png.stem[2:3].isdigit() else 0
            title = "_".join(png.stem.split("_")[1:]) if "_" in png.stem else "全图"
            svg_path = str(sheets_dir / (png.stem.rsplit(".", 1)[0] + ".svg"))
            result["sheets"].append({
                "index": idx,
                "title": title,
                "png": str(png),
                "svg": svg_path if os.path.exists(svg_path) else "",
            })

    print(f"  [go-cad] 智能拆图: {len(result['sheets'])} 张子图 → {out_dir}")
    return result


# ============================================================
# 功能 3：码页完整文本提取（含图层+坐标）
# ============================================================

def extract_cpage_texts(dwg_path: str,
                        config: dict = None) -> Optional[List[dict]]:
    """全码页文本提取（GBK/UTF-16/Latin），输出含图层和坐标的列表。

    与 ezdxf 提取结果配合使用：ezdxf 提取为主，go-cad 补充 ezdxf 漏掉的
    非默认码页文本。

    Args:
        dwg_path: DWG/DXF 文件路径
        config:   01 引擎 config

    Returns:
        [{"text": str, "layer": str|int, "x": float, "y": float}, ...] 或 None
    """
    cfg = config if config is not None else _load_config()
    exe = find_gocad_exe(cfg)
    if not exe:
        return None

    dwg_path = str(Path(dwg_path).resolve())
    stem = Path(dwg_path).stem
    tmp_dir = tempfile.mkdtemp(prefix="gocad_txt_")

    try:
        rc = _run_cadtools(exe, dwg_path, tmp_dir, timeout=120)
        if rc != 0:
            return None

        texts = _read_detail_csv(tmp_dir, stem)
        print(f"  [go-cad] 码页文本: {len(texts)} 条")
        return texts if texts else None
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


# ============================================================
# 功能 4：视觉截图（内置渲染，免 matplotlib）
# ============================================================

def render_visual(dwg_path: str, out_dir: str = None,
                  config: dict = None) -> Optional[dict]:
    """内置 PNG/SVG 渲染，不需要安装 matplotlib。

    适用场景：
    - 快速查看整图（不装 matplotlib 的机器）
    - 输出 SVG 矢量供 AI/后处理使用
    - 整图全览作为 YOLO 检测输入

    Args:
        dwg_path:  DWG/DXF 文件路径
        out_dir:   输出目录
        config:    01 引擎 config

    Returns:
        {"full_png": str, "svg": str, "out_dir": str} 或 None
    """
    cfg = config if config is not None else _load_config()
    exe = find_gocad_exe(cfg)
    if not exe:
        print("  [go-cad] cadtools.exe 未找到")
        return None

    dwg_path = str(Path(dwg_path).resolve())
    stem = Path(dwg_path).stem

    if not out_dir:
        out_dir = str(Path(__file__).parent / "output" / f"{stem}_render")
    out_dir = str(Path(out_dir).resolve())
    os.makedirs(out_dir, exist_ok=True)

    rc = _run_cadtools(exe, dwg_path, out_dir, timeout=300)
    if rc != 0:
        return None

    sub = Path(out_dir) / stem
    sheets_dir = sub / "sheets"
    full_png = str(sheets_dir / "00_full.png") if (sheets_dir / "00_full.png").exists() else str(sub / "00_full.png")
    svg_path = str(sub / "drawing.svg")

    result = {
        "source": dwg_path,
        "out_dir": out_dir,
        "full_png": full_png,
        "svg": svg_path if os.path.exists(svg_path) else "",
    }
    print(f"  [go-cad] 渲染完成: {'PNG' if result['full_png'] else ''} "
          f"{'SVG' if result['svg'] else ''} → {out_dir}")
    return result


# ============================================================
# 一键集成：完整 go-cad 管线 → 01 引擎 schema
# ============================================================

def integrate_into_pipeline(dwg_path: str, out_dir: str = None,
                            config: dict = None,
                            ezdxf_texts: List[dict] = None) -> Optional[dict]:
    """一键集成：跑 go-cad 全管线 + 可选合并 ezdxf 提取结果。

    当 ezdxf_texts 不为空时，将 go-cad 补充文本（go-cad 有而 ezdxf 没有的）
    合并进结果，取并集。

    Args:
        dwg_path:    DWG/DXF 文件
        out_dir:     输出目录
        config:      01 引擎 config
        ezdxf_texts: ezdxf 提取的 texts 列表（可选，用于合并）

    Returns:
        01 引擎 project_data.json 格式 dict，或 None
    """
    cfg = config if config is not None else _load_config()

    # 基础解析
    result = parse_dwg(dwg_path, out_dir, cfg)
    if result is None:
        return None

    # 补充码页文本
    cpage_texts = extract_cpage_texts(dwg_path, cfg)

    # 合并 ezdxf 结果（如果提供）
    if ezdxf_texts:
        result = _merge_ezdxf_and_gocad(result, ezdxf_texts, cpage_texts)

    # 重新算段落（如果有合并）
    try:
        sys_path = str(Path(__file__).parent)
        if sys_path not in __import__("sys").path:
            import sys
            sys.path.insert(0, sys_path)
        from pipeline_upgrade import merge_paragraphs, paragraphs_to_text
        paras = merge_paragraphs(result.get("texts", []), max_gap_ratio=0.5)
        result["paragraphs"] = paragraphs_to_text(paras)
    except Exception:
        pass

    result["metadata"]["text_count"] = len(result.get("texts", []))
    result["metadata"]["engine"] = "go-cad + " + ("ezdxf" if ezdxf_texts else "cpage")

    print(f"  [go-cad] 集成完成: {result['metadata']['text_count']} 条文字")
    return result


# ============================================================
# 内部：schema 转换 + 合并逻辑
# ============================================================

def _bbox_from_point(text: str, x: float, y: float, h: float = 1.0) -> list:
    """从插入点坐标生成 01 引擎 bbox 格式 [x0, top, x1, bottom]"""
    tw = max(len(text), 1) * h * 0.7
    return [round(x, 2), round(y - h, 2), round(x + tw, 2), round(y, 2)]


def _convert_to_project_data(dwg_path: str,
                             details: List[dict],
                             summary: Optional[dict],
                             out_dir: str) -> dict:
    """将 go-cad 输出转换为 01 引擎 build_standard_result 格式"""

    stem = Path(dwg_path).stem
    result = {
        "project": stem,
        "schema_version": "1.1",
        "source": {
            "path": dwg_path,
            "type": "dwg_gocad",
        },
        "metadata": {},
        "texts": [],
        "paragraphs": [],
        "tables": [],
        "materials": [],
        "dimensions": [],
        "layout": [],
    }

    # 从 details（CSV）填充 texts
    for d in details:
        text = d.get("text", "").strip()
        if not text or len(text) <= 1:
            continue
        layer = d.get("layer", "")
        x = float(d.get("x", 0) or 0)
        y = float(d.get("y", 0) or 0)
        # 不精确知道字高，用 h=1 估算 bbox
        result["texts"].append({
            "text": text,
            "layer": str(layer) if layer else "",
            "bbox": _bbox_from_point(text, x, y, h=1.0),
            "conf_level": "C1",
            "_source": "go-cad",
        })

    # 补充 summary 中 all_texts 里有但 details 没有的（兜底）
    if summary and "all_texts" in summary:
        existing = {t["text"] for t in result["texts"]}
        for t in summary["all_texts"]:
            if t not in existing and t.strip() and len(t.strip()) > 1:
                result["texts"].append({
                    "text": t,
                    "layer": "",
                    "bbox": [0, 0, 0, 0],
                    "conf_level": "C1",
                    "_source": "go-cad-summary",
                })

    result["metadata"]["text_count"] = len(result["texts"])
    result["metadata"]["conf_level"] = "C1"
    result["metadata"]["engine"] = "go-cad"

    # 段落合并
    try:
        import sys
        sys.path.insert(0, str(Path(__file__).parent))
        from pipeline_upgrade import merge_paragraphs, paragraphs_to_text
        paras = merge_paragraphs(result["texts"], max_gap_ratio=0.5)
        result["paragraphs"] = paragraphs_to_text(paras)
    except Exception:
        result["paragraphs"] = [t["text"] for t in result["texts"]]

    return result


def _merge_ezdxf_and_gocad(gocad_result: dict,
                           ezdxf_texts: List[dict],
                           cpage_texts: Optional[List[dict]]) -> dict:
    """将 ezdxf 提取结果（主）与 go-cad 补充文本（辅）合并。

    策略：
    - ezdxf_texts 为主（有完整 bbox/layer 信息）
    - go-cad 补充 ezdxf 没有的文本（码页差异）
    - 去重：text.strip() + layer 作为 key
    """
    merged = list(ezdxf_texts)
    seen = {
        (t.get("text", "").strip(), str(t.get("layer", "")))
        for t in ezdxf_texts
    }

    # 从 go-cad 结果补
    for t in gocad_result.get("texts", []):
        key = (t.get("text", "").strip(), str(t.get("layer", "")))
        if key not in seen:
            merged.append(t)
            seen.add(key)

    # 从 cpage_texts 补（go-cad 直接读 CSV 的补充层）
    if cpage_texts:
        for t in cpage_texts:
            text = t.get("text", "").strip()
            if not text or len(text) <= 1:
                continue
            key = (text, str(t.get("layer", "")))
            if key not in seen:
                merged.append({
                    "text": text,
                    "layer": str(t.get("layer", "")),
                    "bbox": _bbox_from_point(text,
                                             float(t.get("x", 0) or 0),
                                             float(t.get("y", 0) or 0)),
                    "conf_level": "C1",
                    "_source": "go-cad-cpage",
                })
                seen.add(key)

    gocad_result["texts"] = merged
    return gocad_result


# ============================================================
# CLI（直接运行本文件测试）
# ============================================================

if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="go-cad 适配器")
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("find", help="查找 cadtools.exe")

    p_parse = sub.add_parser("parse", help="DWG 直解（不依赖 ODA）")
    p_parse.add_argument("file")
    p_parse.add_argument("--out")

    p_split = sub.add_parser("split", help="智能拆图")
    p_split.add_argument("file")
    p_split.add_argument("--out")

    p_txt = sub.add_parser("texts", help="码页文本提取")
    p_txt.add_argument("file")

    p_render = sub.add_parser("render", help="视觉截图（免 matplotlib）")
    p_render.add_argument("file")
    p_render.add_argument("--out")

    args = parser.parse_args()

    if args.cmd == "find":
        print(f"cadtools.exe: {find_gocad_exe() or '未找到'}")
    elif args.cmd == "parse":
        r = parse_dwg(args.file, args.out)
        print(json.dumps(r, ensure_ascii=False, indent=2) if r else "解析失败")
    elif args.cmd == "split":
        r = smart_split(args.file, args.out)
        print(json.dumps(r, ensure_ascii=False, indent=2) if r else "拆图失败")
    elif args.cmd == "texts":
        t = extract_cpage_texts(args.file)
        for item in (t or [])[:30]:
            print(f"  [{item.get('layer','')}] {item['text'][:60]}  "
                  f"({item.get('x',0):.0f}, {item.get('y',0):.0f})")
        print(f"共 {len(t or [])} 条")
    elif args.cmd == "render":
        r = render_visual(args.file, args.out)
        print(json.dumps(r, ensure_ascii=False, indent=2) if r else "渲染失败")
    else:
        parser.print_help()
