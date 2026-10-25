#!/usr/bin/env python3
"""CAD 解析工具（打包用）"""
import sys, os

# 共享算法引擎在 01-图纸解析引擎 同级目录
from pipeline_upgrade import (
    sort_Y_firstly, sort_X_firstly,
    merge_paragraphs, paragraphs_to_text,
    extract_materials_from_text, extract_dimensions,
    build_standard_result
)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '01a-图纸解析-CAD', 'scripts'))
from cad_extract import extract_texts_from_dxf
