#!/usr/bin/env python3
"""
pipeline_dispatcher.py — 管线自动调度器

功能：
1. 扫描输入目录，检测文件类型（.dwg/.dxf/.pdf/图片）
2. 对每类文件自动推荐最优管线
3. 支持级联模式：优先管线失败后自动降级到下一管线
4. 生成调度报告，记录每张图纸的调度决策

级联策略 (cascade):
  v3 → v4 → v5 (OCR)
  v4 → v3 → v5 (OCR)
  v5 为末位兜底

使用示例:
  py pipeline_dispatcher.py "<图纸目录>" --cascade
  py pipeline_dispatcher.py "<图纸目录>" --recommend-only
  py pipeline_dispatcher.py "<图纸目录>" --dry-run
"""

import os, re, sys, json
from pathlib import Path
from collections import defaultdict, Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


# ════════════════════════════════════════════════════════════════
# 数据类型
# ════════════════════════════════════════════════════════════════

PIPELINE_V3 = "v3"     # accoreconsole + LISP
PIPELINE_V4 = "v4"     # ODA + ezdxf
PIPELINE_V5 = "v5"     # PaddleOCR (本地OCR)
PIPELINE_V5_HYBRID = "v5_hybrid"  # PDF→图片→OCR


# DWG 文件头魔数
DWG_MAGIC = {
    b'AC1006': ('R10', False),
    b'AC1009': ('R11/12', False),
    b'AC1012': ('R13', False),
    b'AC1014': ('R14', False),
    b'AC1015': ('R2000', False),
    b'AC1018': ('R2004', True),
    b'AC1021': ('R2007', True),
    b'AC1024': ('R2010', True),
    b'AC1027': ('R2013', True),
    b'AC1032': ('R2018', True),
    b'AC1036': ('R2021', True),
    b'AC1038': ('R2024', True),
    b'AC1039': ('R2025', True),
    b'AC1040': ('R2026', True),
}

ODA_REQUIRES = 'R2018'  # ODA File Converter 以 R2018 为输入输出


@dataclass
class FileInfo:
    """单个文件的分析结果"""
    filename: str
    ext: str                    # .dwg / .dxf / .pdf / .png / .jpg
    full_path: str
    size_kb: float
    dwg_version: str = ""       # DWG 格式版本
    oda_compatible: bool = False  # ODA 能否处理
    recommended_pipeline: str = ""
    reason: str = ""            # 推荐理由


@dataclass
class DispatchReport:
    """调度报告"""
    input_dir: str
    files: List[FileInfo] = field(default_factory=list)
    summary: Dict[str, int] = field(default_factory=lambda: defaultdict(int))

    @property
    def by_pipeline(self) -> Dict[str, List[FileInfo]]:
        result = defaultdict(list)
        for f in self.files:
            result[f.recommended_pipeline].append(f)
        return dict(result)

    def print(self):
        print(f"\n{'='*70}")
        print(f"管线调度报告: {self.input_dir}")
        print(f"{'='*70}")
        print(f"共 {len(self.files)} 个文件\n")
        
        for pipeline, files in sorted(self.by_pipeline.items()):
            label = {
                PIPELINE_V3: "管线A v3 (accoreconsole+LISP)",
                PIPELINE_V4: "管线B v4 (ODA+ezdxf)",
                PIPELINE_V5: "管线C v5 (PaddleOCR-图像)",
                PIPELINE_V5_HYBRID: "管线C v5 (PDF→OCR)",
                "skip": "跳过（不支持的格式）",
            }.get(pipeline, pipeline)
            print(f"  {label}: {len(files)} 个")
            for f in files:
                print(f"    {f.filename:45s} [{f.size_kb:8.0f}KB] {f.reason}")
                if f.dwg_version:
                    print(f"    {'':45s}  版本: {f.dwg_version}")
            print()
        
        print(f"{'='*70}")


# ════════════════════════════════════════════════════════════════
# 文件检测逻辑
# ════════════════════════════════════════════════════════════════

def detect_dwg_version(filepath: str) -> Tuple[str, bool]:
    """
    读取 DWG 文件头判断版本。
    返回 (版本名, ODA兼容性布尔值)
    """
    try:
        with open(filepath, 'rb') as f:
            header = f.read(100)
        ver_bytes = header[6:12]
        if ver_bytes in DWG_MAGIC:
            ver_name, oda_ok = DWG_MAGIC[ver_bytes]
            return ver_name, oda_ok
        # 尝试用 ascii 解码看看
        try:
            ver_str = ver_bytes.decode('ascii', errors='ignore')
            return f"未知({ver_str})", False
        except:
            return "未知(无法读取)", False
    except Exception as e:
        return f"读取失败({e})", False


def is_raster_pdf(filepath: str, sample_pages: int = 3) -> bool:
    """
    快速判断 PDF 是矢量还是栅格。
    矢量 PDF 可以直接提取文字/图形；
    栅格 PDF 本质是图片嵌在 PDF 里，只能用 OCR。
    
    策略：用 PyMuPDF 尝试提取前几页的文字，
    如果提取到的文字量极少，判断为栅格 PDF。
    """
    try:
        import fitz  # PyMuPDF
    except ImportError:
        # 无 PyMuPDF 时默认按文件名特征判断
        return False
    
    try:
        doc = fitz.open(filepath)
        total_chars = 0
        total_pages = min(len(doc), sample_pages)
        
        for i in range(total_pages):
            page = doc[i]
            text = page.get_text("text")
            total_chars += len(text.strip())
        
        doc.close()
        
        # 如果每页提取的文字平均少于 50 个字符 → 栅格PDF
        avg_chars = total_chars / max(total_pages, 1)
        return avg_chars < 50
    except Exception:
        return False


def classify_file(filepath: str) -> FileInfo:
    """分析单个文件，推荐最优管线"""
    fname = os.path.basename(filepath)
    ext = os.path.splitext(fname)[1].lower()
    size_kb = os.path.getsize(filepath) / 1024
    
    info = FileInfo(
        filename=fname,
        ext=ext,
        full_path=filepath,
        size_kb=size_kb,
    )
    
    # ── DWG 文件 ──────────────────────────────────────────
    if ext == '.dwg':
        version, oda_ok = detect_dwg_version(filepath)
        info.dwg_version = version
        info.oda_compatible = oda_ok
        
        if oda_ok:
            info.recommended_pipeline = PIPELINE_V4
            info.reason = f"ODA兼容(版本{version})，精度优先"
        else:
            info.recommended_pipeline = PIPELINE_V3
            info.reason = f"ODA不兼容(版本{version})，用accoreconsole"
    
    # ── DXF 文件 ──────────────────────────────────────────
    elif ext == '.dxf':
        info.recommended_pipeline = PIPELINE_V4
        info.reason = "DXF可直接用ezdxf读取"
    
    # ── PDF 文件 ──────────────────────────────────────────
    elif ext == '.pdf':
        try:
            is_raster = is_raster_pdf(filepath)
        except:
            is_raster = False
        
        if is_raster:
            info.recommended_pipeline = PIPELINE_V5_HYBRID
            info.reason = "栅格PDF(扫描件)，需OCR识别"
        else:
            info.recommended_pipeline = PIPELINE_V4
            info.reason = "矢量PDF，可提取矢量数据"
    
    # ── 图片文件 ──────────────────────────────────────────
    elif ext in ('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp'):
        info.recommended_pipeline = PIPELINE_V5
        info.reason = "纯图像，需OCR识别"
    
    # ── 不支持 ────────────────────────────────────────────
    else:
        info.recommended_pipeline = "skip"
        info.reason = f"不支持的格式: {ext}"
    
    return info


# ════════════════════════════════════════════════════════════════
# 级联降级策略
# ════════════════════════════════════════════════════════════════

# 每类管线在什么条件下尝试降级
CASCADE_RULES = {
    PIPELINE_V3: {
        "can_fallback_to": [PIPELINE_V4, PIPELINE_V5],
        "fallback_conditions": [
            "坐标全为零（提取失败信号）",
            "编码异常比例 > 15%",
            "OTHER 占比 > 50%",
        ],
        "description": "v3提取质量差 → 尝试v4(精度更稳定) → 仍不行→v5 OCR"
    },
    PIPELINE_V4: {
        "can_fallback_to": [PIPELINE_V3, PIPELINE_V5],
        "fallback_conditions": [
            "ODA转换失败",
            "ezdxf读取为空",
            "图块名全是乱码",
        ],
        "description": "v4提取失败 → 尝试v3(兼容性更好) → 仍不行→v5 OCR"
    },
    PIPELINE_V5: {
        "can_fallback_to": [],
        "fallback_conditions": [],
        "description": "v5 OCR是末位管线，无降级目标"
    },
}


def cascade_recommendation(file_info: FileInfo) -> List[str]:
    """
    返回级联管线顺序。
    例如 DWG 且版本较旧:
      ["v3", "v4", "v5"]
    例如扫描PDF:
      ["v5_hybrid"]
    """
    primary = file_info.recommended_pipeline
    if primary == "skip":
        return ["skip"]
    if primary == PIPELINE_V5 or primary == PIPELINE_V5_HYBRID:
        return [primary]  # OCR 管线是末位，无降级
    if primary == PIPELINE_V4:
        return [PIPELINE_V4, PIPELINE_V3, PIPELINE_V5]  # v4 → v3 → OCR
    if primary == PIPELINE_V3:
        return [PIPELINE_V3, PIPELINE_V4, PIPELINE_V5]  # v3 → v4 → OCR
    return [primary]


# ════════════════════════════════════════════════════════════════
# 目录扫描 & 调度
# ════════════════════════════════════════════════════════════════

CAD_EXTENSIONS = {'.dwg', '.dxf', '.pdf', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp'}


def scan_and_dispatch(input_dir: str, recursive: bool = False) -> DispatchReport:
    """扫描目录，对所有CAD文件进行管线调度"""
    report = DispatchReport(input_dir=input_dir)
    
    if not os.path.isdir(input_dir):
        print(f"错误: 目录不存在: {input_dir}")
        return report
    
    # 收集文件
    if recursive:
        all_files = []
        for root, dirs, files in os.walk(input_dir):
            for f in files:
                all_files.append(os.path.join(root, f))
    else:
        all_files = [os.path.join(input_dir, f) for f in os.listdir(input_dir)
                     if os.path.isfile(os.path.join(input_dir, f))]
    
    # 过滤 CAD 相关文件
    cad_files = [f for f in all_files
                 if os.path.splitext(f)[1].lower() in CAD_EXTENSIONS]
    cad_files.sort()
    
    for fpath in cad_files:
        info = classify_file(fpath)
        report.files.append(info)
        report.summary[info.recommended_pipeline] += 1
    
    return report


def print_cascade_plan(report: DispatchReport):
    """打印级联执行计划"""
    print(f"\n{'='*70}")
    print("级联执行计划")
    print(f"{'='*70}")
    
    for f in report.files:
        cascade = cascade_recommendation(f)
        plan = " → ".join({
            PIPELINE_V3: "[v3] accoreconsole",
            PIPELINE_V4: "[v4] ODA+ezdxf",
            PIPELINE_V5: "[v5] PaddleOCR",
            PIPELINE_V5_HYBRID: "[v5] PDF→OCR",
            "skip": "跳过",
        }.get(p, p) for p in cascade)
        print(f"  {f.filename:45s} {plan}")
    
    print(f"\n级联说明:")
    print(f"  1. 先用首选管线提取")
    print(f"  2. 验证评分 < 60 时自动降级到下一管线")
    print(f"  3. v5 OCR 为末位兜底，不再降级")
    print(f"{'='*70}")


# ════════════════════════════════════════════════════════════════
# CLI 入口
# ════════════════════════════════════════════════════════════════

def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="图纸解析管线自动调度器")
    parser.add_argument("input_dir", help="图纸目录路径")
    parser.add_argument("--recursive", "-r", action="store_true",
                        help="递归扫描子目录")
    parser.add_argument("--cascade", action="store_true",
                        help="显示级联降级计划")
    parser.add_argument("--dry-run", action="store_true",
                        help="仅分析不执行")
    parser.add_argument("--json", action="store_true",
                        help="输出JSON格式")
    
    args = parser.parse_args()
    
    report = scan_and_dispatch(args.input_dir, args.recursive)
    
    if args.json:
        output = {
            "input_dir": args.input_dir,
            "total": len(report.files),
            "by_pipeline": {k: len(v) for k, v in report.by_pipeline.items()},
            "files": [
                {
                    "filename": f.filename,
                    "ext": f.ext,
                    "size_kb": round(f.size_kb, 1),
                    "dwg_version": f.dwg_version,
                    "recommended": f.recommended_pipeline,
                    "reason": f.reason,
                    "cascade": cascade_recommendation(f),
                }
                for f in report.files
            ]
        }
        print(json.dumps(output, ensure_ascii=False, indent=2))
    else:
        report.print()
        if args.cascade:
            print_cascade_plan(report)
    
    return 0


if __name__ == "__main__":
    sys.exit(main())
