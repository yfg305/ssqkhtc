#!/usr/bin/env python3
"""
01a-图纸解析-CAD — CAD 专用提取模块
"""
import sys, os

# 共享算法从 01 导入（上行至 01-图纸解析引擎 根目录）
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
from pipeline_upgrade import (
    sort_Y_firstly, sort_X_firstly, merge_paragraphs, paragraphs_to_text,
    extract_materials_from_text, extract_dimensions, build_standard_result
)


def extract_texts_from_dxf(msp):
    """从 ezdxf 模型空间提取所有文字（包括 DXFTEXT 和 MTEXT）"""
    texts = []
    for e in msp:
        try:
            if e.dxftype() == "TEXT":
                txt = str(getattr(e.dxf, "text", "") or "").strip()
                if not txt or len(txt) <= 1:
                    continue
                ins = getattr(e.dxf, "insert", None)
                if ins is None:
                    continue
                x, y = float(ins[0]), float(ins[1])
                h = float(getattr(e.dxf, "height", 1) or 1)
                lay = getattr(e.dxf, "layer", "")
                tw = len(txt) * h * 0.7
                texts.append({"x0": x, "top": y - h, "x1": x + tw, "bottom": y,
                              "w": tw, "h": h, "text": txt, "layer": lay})
            elif e.dxftype() == "MTEXT":
                txt = str(getattr(e.dxf, "text", "") or "").strip()
                if not txt or len(txt) <= 1:
                    continue
                ins = getattr(e.dxf, "insert", None)
                if ins is None:
                    continue
                x, y = float(ins[0]), float(ins[1])
                lay = getattr(e.dxf, "layer", "")
                texts.append({"x0": x - 10, "top": y - 10, "x1": x + 200, "bottom": y + 10,
                              "w": 210, "h": 20, "text": txt, "layer": lay})
        except Exception:
            pass
    return texts


def parse_cad(dxf_path, project_name):
    """完整的 CAD 图纸解析流程"""
    import ezdxf
    from collections import Counter
    from pathlib import Path

    doc = ezdxf.readfile(dxf_path)
    msp = doc.modelspace()

    # 提取文字
    texts = extract_texts_from_dxf(msp)

    # 段落合并
    paras_list = merge_paragraphs(texts, max_gap_ratio=0.5)
    paragraphs = paragraphs_to_text(paras_list)

    # 标准化输出
    result = build_standard_result(project_name, dxf_path, msp, texts, paragraphs)

    # 补充实体统计
    types = Counter(e.dxftype() for e in msp)
    result['metadata']['entity_types'] = dict(types.most_common())

    return result
