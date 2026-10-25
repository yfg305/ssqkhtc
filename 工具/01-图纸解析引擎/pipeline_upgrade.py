#!/usr/bin/env python3
"""
01-图纸解析引擎 — 共享算法模块
提供给 01a-图纸解析-CAD 和 01b-图纸解析-PDF 共用的基础算法。
"""

import os, re, json
import numpy as np
from collections import Counter
from functools import cmp_to_key

# ============================================================
# 文本盒排序
# ============================================================

def sort_Y_firstly(boxes, threshold=10):
    def cmp(c1, c2):
        diff = c1["top"] - c2["top"]
        if abs(diff) < threshold:
            diff = c1.get("x0", 0) - c2.get("x0", 0)
        return diff
    return sorted(boxes, key=cmp_to_key(cmp))

def sort_X_firstly(boxes, threshold=10):
    def cmp(c1, c2):
        diff = c1.get("x0", 0) - c2.get("x0", 0)
        if abs(diff) < threshold:
            diff = c1["top"] - c2["top"]
        return diff
    return sorted(boxes, key=cmp_to_key(cmp))

def nms(boxes, scores, iou_threshold=0.45):
    if len(boxes) == 0:
        return []
    x1 = boxes[:, 0]; y1 = boxes[:, 1]; x2 = boxes[:, 2]; y2 = boxes[:, 3]
    areas = (x2 - x1) * (y2 - y1)
    order = scores.argsort()[::-1]
    keep = []
    while order.size > 0:
        i = order[0]
        keep.append(i)
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        w = np.maximum(0.0, xx2 - xx1)
        h = np.maximum(0.0, yy2 - yy1)
        inter = w * h
        ovr = inter / (areas[i] + areas[order[1:]] - inter)
        inds = np.where(ovr <= iou_threshold)[0]
        order = order[inds + 1]
    return keep

# ============================================================
# 段落合并
# ============================================================

def merge_paragraphs(texts, max_gap_ratio=0.3):
    if not texts:
        return []
    # [修复 v2.2] 先按坐标排序再合并：DXF 实体顺序 ≠ 阅读顺序，
    # 旧版直接按输入顺序合并导致做法表/多栏文本段落被拆散、顺序错乱。
    texts = sort_Y_firstly(texts, threshold=10)
    paragraphs = []
    current = [texts[0]]
    for i in range(1, len(texts)):
        prev_bottom = texts[i - 1].get("bottom", 0)
        curr_top = texts[i].get("top", 0)
        curr_h = texts[i].get("bottom", 0) - curr_top
        gap = curr_top - prev_bottom
        if gap < curr_h * max_gap_ratio and curr_h > 0:
            current.append(texts[i])
        else:
            paragraphs.append(current)
            current = [texts[i]]
    if current:
        paragraphs.append(current)
    return paragraphs

def paragraphs_to_text(paragraphs):
    result = []
    for para in paragraphs:
        para = sort_Y_firstly(para)
        result.append(" ".join(b.get("text", "") for b in para))
    return result

# ============================================================
# 文本分类
# ============================================================

def classify_text_block(text):
    if not text:
        return "Ot"
    text = text.strip()
    patterns = [
        (r"^(20|19)\d{2}[年/-]\d{1,2}[月/-]\d{1,2}日*$", "Dt"),
        (r"^[0-9.,+%/ -]+$", "Nu"),
        (r"^[0-9A-Z/._~-]+$", "Ca"),
        (r"^[A-Za-z][A-Za-z' -]+$", "En"),
        (r"^[0-9.,+-]+[0-9A-Za-z/$￥%<>()' -]+$", "NE"),
        (r"^.$", "Sg"),
    ]
    for pat, label in patterns:
        if re.search(pat, text):
            return label
    tokens = [t for t in text.split() if len(t) > 1]
    if len(tokens) > 3:
        return "Lx" if len(tokens) >= 12 else "Tx"
    return "Ot"

# ============================================================
# 文本提取工具
# ============================================================

def build_bbox(x0, y0, x1, y1, text="", **kwargs):
    return {"x0": x0, "top": y0, "x1": x1, "bottom": y1,
            "w": x1 - x0, "h": y1 - y0, "text": text, **kwargs}

# ============================================================
# 材料/尺寸/表格数据提取
# ============================================================

def extract_materials_from_text(texts, paragraphs):
    import re
    materials = []
    seen_codes = set()
    code_pat = re.compile(r'([A-Z]{2}[-_]?[0-9]{2,}[a-z]?)')
    # [修复 v2.2] 增加中文做法编号：屋1 / 外2 / 楼3 / 内4 / 踢5 / 棚6 / 漆1 / 地防2 / 路3 等
    # [修复 v2.2.1] 支持多字前缀（地防）+ 字母后缀（楼5A/楼13A）
    cn_code_pat = re.compile(r'^((?:路|屋|外|内|踢|棚|楼|漆|地防|池|花池)\s*\d*[A-Z]?)\s*[:：]')

    for para in paragraphs:
        matches = list(code_pat.finditer(para))
        if len(matches) < 2:
            continue
        parts = code_pat.split(para)
        i = 0
        while i < len(parts):
            if code_pat.match(parts[i]):
                code = parts[i]
                if code in seen_codes:
                    i += 1; continue
                seen_codes.add(code)
                desc = parts[i + 1].strip() if i + 1 < len(parts) else ''
                desc = re.sub(r'\s+', ' ', desc)
                mat = {'code': code, 'name': '', 'spec': '', 'location': ''}
                words = desc.split()
                for wi, w in enumerate(words):
                    if re.match(r'^\d+', w) and ('*' in w or 'x' in w or 'X' in w):
                        mat['spec'] = w
                        if wi >= 2: mat['location'] = words[0]; mat['name'] = ' '.join(words[1:wi])
                        elif wi == 1: mat['name'] = words[0]
                    elif re.match(r'^\d+mm$', w):
                        mat['spec'] = mat['spec'] or w
                        if not mat['name'] and wi > 0: mat['name'] = words[0]
                if not mat['name']: mat['name'] = desc[:20]
                materials.append(mat)
            i += 1

    for t in texts:
        txt = t.get('text', '').strip()
        m = code_pat.match(txt)
        if m and m.group(1) not in seen_codes:
            seen_codes.add(m.group(1))
            materials.append({'code': m.group(1), 'name': '', 'spec': '', 'location': ''})
            continue
        # [修复 v2.2] 中文做法编号标题 → 记为做法条目
        mc = cn_code_pat.match(txt)
        if mc and mc.group(1) not in seen_codes:
            seen_codes.add(mc.group(1))
            name = txt[mc.end():].strip() or ''
            materials.append({'code': mc.group(1), 'name': name, 'spec': '', 'location': ''})
    return materials

def extract_dimensions(texts):
    import re
    dims = []
    for pat in [r'\d+[xX*]\d+', r'\d+[xX*]\d+[xX*]\d+', r'\d+mm', r'\d+\.\d+m']:
        for t in texts:
            for m in re.findall(pat, t.get('text', '')):
                dims.append({'dimension': m, 'text': t.get('text',''), 'layer': t.get('layer','')})
    return dims

def extract_tables_from_text(texts, paragraphs):
    import re
    tables = []
    header_pats = [r'材料编号.*材料名称.*材料规格', r'编号.*名称.*规格.*耐火', r'代号.*名称.*规格.*用途']
    for para in paragraphs:
        if any(re.search(p, para) for p in header_pats):
            tables.append({
                'name': para[:30],
                'headers': re.split(r'\s+', para.strip()),
                'rows': [{'cell': cell} for cell in para.split() if cell.strip()]
            })
    return tables


# ============================================================
# [修复 v2.2] 坐标驱动的表格重建（做法表/通用表格）
# ============================================================

def _clean_dxf_text(t):
    """清理 DXF 文本中的 CAD 控制码，还原可读内容。"""
    if not t:
        return t
    import re
    t = t.replace('\\P', '\n').replace('\\p', '\n')
    # 字体/颜色/宽度/高度/对齐等控制码: \fSimSun|b0|i0|c134|p2; \C1; \W0.7; \A1; \H0.7x; \S2^;
    t = re.sub(r'\\[A-Za-z][^;]*;', '', t)
    t = re.sub(r'\\[A-Za-z]+', '', t)
    t = re.sub(r'xsm[\d.,]+;', '', t)
    t = re.sub(r'xse[\d.,]+[;,]?', '', t)
    t = re.sub(r'pxsm[\d.,]+;', '', t)
    t = re.sub(r'pxse[\d.,]+[;,]?', '', t)
    t = re.sub(r'qj;|s\*,q\*;|ps\*;', '', t)
    t = t.replace('{', '').replace('}', '')
    t = t.replace('^J', '').replace('%%%', '%').replace('%%C', 'φ').replace('%%', '%')
    t = re.sub(r'\s+', ' ', t).strip()
    return t


def extract_builtin_tables(texts):
    """基于 bbox 坐标重建表格结构，适用于做法表等多栏表格。

    策略：
      1. 按 X 坐标聚类出「分栏」（column）
      2. 每个分栏内按 Y 坐标排序成「行」
      3. 识别做法编号标题（如 屋1：xxx / 外2：xxx / 楼3：xxx）作为表头行
      4. 输出 [{name, headers, rows: [{cell, bbox}]}]

    该函数不依赖固定表头正则，可识别施工做法表、材料表、选用表等。
    """
    if not texts:
        return []
    import re

    # 做法编号/条目标题
    # [修复 v2.2.1] 支持多字前缀（地防）+ 字母后缀（楼5A/楼13A）
    code_re = re.compile(r'^(?:路|屋|外|内|踢|棚|楼|漆|地防|池|花池)\s*\d*[A-Z]?\s*[:：]')
    # 章节标题（一、二、…）
    sec_re = re.compile(r'^[\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341]+、')

    def _center(box):
        return ((box.get('x0', 0) + box.get('x1', 0)) / 2.0,
                (box.get('top', 0) + box.get('bottom', 0)) / 2.0)

    items = []
    for t in texts:
        txt = _clean_dxf_text(t.get('text') or '').strip()
        if not txt:
            continue
        items.append({'text': txt, 'bbox': t, 'cx': _center(t)[0], 'cy': _center(t)[1]})

    # 用做法编号标题的 X 定位分栏中心
    code_items = [it for it in items if code_re.match(it['text'])]
    if not code_items:
        return []

    col_centers = []
    for it in sorted(code_items, key=lambda x: x['cx']):
        if not col_centers or abs(col_centers[-1] - it['cx']) > 6000:
            col_centers.append(it['cx'])
        else:
            # 合并到最近栏
            col_centers[-1] = (col_centers[-1] + it['cx']) / 2.0

    tables = []
    for col_x in sorted(col_centers):
        col_items = [it for it in items if abs(it['cx'] - col_x) < 5000]
        col_items.sort(key=lambda x: x['cy'], reverse=True)

        rows = []
        cur_code = None
        for it in col_items:
            txt = it['text']
            if sec_re.match(txt):
                rows.append({'code': '章节', 'name': txt, 'cells': [txt]})
                cur_code = None
            elif code_re.match(txt):
                cur_code = txt.split(':')[0].split('：')[0] if ':' in txt or '：' in txt else txt[:3]
                rows.append({'code': cur_code, 'name': txt, 'cells': [txt]})
            elif cur_code:
                # 属于当前做法的描述行
                if rows and rows[-1]['code'] == cur_code:
                    rows[-1]['cells'].append(txt)
                else:
                    rows.append({'code': cur_code, 'name': cur_code, 'cells': [txt]})
            else:
                rows.append({'code': '', 'name': txt, 'cells': [txt]})

        if rows:
            tables.append({
                'name': f'分栏_{int(col_x)}',
                'headers': ['做法编号', '名称/做法内容'],
                'rows': [{'code': r['code'], 'name': r['name'],
                          'content': ' '.join(r['cells'])} for r in rows]
            })
    return tables

# ============================================================
# [v2.9] 表格网格线检测（DXF 图形级表格结构）
# ============================================================

def extract_table_grid(msp, line_tol=5, min_len=10):
    """检测 DXF modelspace 中的表格网格线（横/竖 LINE 实体），返回行列边界。

    基于坐标聚类，不依赖文本内容。返回:
      {'rows': [y1, y2, ...], 'cols': [x1, x2, ...]}  纵向边界列表（升序）
    识别不到网格时返回 None。
    """
    if msp is None:
        return None
    h_y, v_x = [], []
    for e in msp:
        if e.dxftype() != 'LINE':
            continue
        start, end = e.dxf.start, e.dxf.end
        x1, y1, x2, y2 = start.x, start.y, end.x, end.y
        dx, dy = abs(x2 - x1), abs(y2 - y1)
        if dx < line_tol and dy >= min_len:      # 竖线
            v_x.append((x1 + x2) / 2.0)
        elif dy < line_tol and dx >= min_len:    # 横线
            h_y.append((y1 + y2) / 2.0)
    if len(h_y) < 2 or len(v_x) < 2:
        return None

    def _cluster(vals, gap):
        vals = sorted(vals)
        groups = [[vals[0]]]
        for v in vals[1:]:
            if v - groups[-1][-1] <= gap:
                groups[-1].append(v)
            else:
                groups.append([v])
        return [sum(g) / len(g) for g in groups]

    rows = _cluster(h_y, line_tol * 2)
    cols = _cluster(v_x, line_tol * 2)
    if len(rows) < 2 or len(cols) < 2:
        return None
    return {'rows': rows, 'cols': cols}


def texts_to_grid_table(texts, grid):
    """把文本实体按 bbox 中心归入网格单元格，重建表格。

    texts: 含 x0/top/x1/bottom 的文本实体
    grid:  extract_table_grid 的输出
    返回: [{row: i, col: j, text: str, code: str}] 单元格列表
    """
    rows, cols = grid['rows'], grid['cols']
    cells = []
    for t in texts:
        txt = (t.get('text') or '').strip()
        if not txt:
            continue
        cx = (t.get('x0', 0) + t.get('x1', 0)) / 2.0
        cy = (t.get('top', 0) + t.get('bottom', 0)) / 2.0
        # 定位所在行（y 轴，注意 DXF y 向上，行号从上往下=大y到小y）
        row_idx = None
        for i in range(len(rows) - 1):
            y_lo, y_hi = min(rows[i], rows[i + 1]), max(rows[i], rows[i + 1])
            if y_lo <= cy <= y_hi:
                row_idx = i
                break
        col_idx = None
        for j in range(len(cols) - 1):
            x_lo, x_hi = min(cols[j], cols[j + 1]), max(cols[j], cols[j + 1])
            if x_lo <= cx <= x_hi:
                col_idx = j
                break
        if row_idx is not None and col_idx is not None:
            # 行序反转为自上而下（DXF y 向上，表头通常在顶部）
            cells.append({'row': (len(rows) - 2) - row_idx, 'col': col_idx, 'text': txt})
    if not cells:
        return None
    return cells


# ============================================================
# [v3.3] go-cad 码页文本合并
# ============================================================

def merge_gocad_texts(ezdxf_texts, gocad_texts):
    """合并 ezdxf 提取结果（主）与 go-cad 码页文本（辅），取并集。

    策略：
    - ezdxf_texts 为主，保留其完整 bbox/layer/h 信息
    - go-cad 补充 ezdxf 漏掉的文本（非默认码页场景）
    - 去重 key: text.strip() + str(layer)
    - go-cad 补充条目 bbox 用插入点估算（h=1.0 默认）

    Args:
        ezdxf_texts:  ezdxf extract_texts_from_dxf 输出的 list
        gocad_texts:  go-cad extract_cpage_texts 输出的 list
                      [{text, layer, x, y}, ...]

    Returns:
        合并后的 texts list（ezdxf 格式）
    """
    if not gocad_texts:
        return ezdxf_texts

    # 建立去重集合
    seen = set()
    for t in ezdxf_texts:
        seen.add((t.get('text', '').strip(), str(t.get('layer', ''))))

    merged = list(ezdxf_texts)

    for t in gocad_texts:
        text = t.get('text', '').strip()
        if not text or len(text) <= 1:
            continue
        layer = str(t.get('layer', ''))
        key = (text, layer)
        if key in seen:
            continue
        x = float(t.get('x', 0) or 0)
        y = float(t.get('y', 0) or 0)
        h = 1.0  # go-cad 不导出字高，用默认值
        tw = len(text) * h * 0.7
        merged.append({
            'x0': x, 'top': y - h, 'x1': x + tw, 'bottom': y,
            'w': tw, 'h': h,
            'text': text, 'layer': layer,
            '_source': 'go-cad-cpage',
        })
        seen.add(key)

    return merged


# ============================================================
# 标准化输出
# ============================================================

def build_standard_result(project_name, dxf_path=None, msp=None, texts=None, paragraphs=None, ocr_layout=None):
    result = {
        'project': project_name,
        'schema_version': '1.1',  # 升级：增加conf_level字段
        'source': {'path': dxf_path or '', 'type': 'dxf' if dxf_path and dxf_path.endswith('.dxf') else 'unknown'},
        'metadata': {},
        'texts': [], 'paragraphs': [], 'tables': [], 'materials': [], 'dimensions': [], 'layout': [],
    }
    if msp is not None:
        layers = Counter(getattr(e.dxf, 'layer', '?') for e in msp)
        result['metadata'] = {
            'entity_count': len(list(msp)),
            'layer_count': len(layers),
            'layers': [{'name': k, 'count': v} for k, v in layers.most_common()],
        }
    if texts:
        conf_level = 'C1'  # 默认C1（图纸解析引擎输出的数据一般清晰可读）
        # 如果是OCR结果且置信度较低，降为C2
        if ocr_layout:
            # OCR模式下，如果有大量低置信度文本则标记为C2
            low_conf = sum(1 for t in texts if t.get('confidence', 1) < 0.8)
            if low_conf > len(texts) * 0.3:
                conf_level = 'C2'
            elif low_conf > len(texts) * 0.6:
                conf_level = 'C3'
        result['texts'] = [{'text': t.get('text',''), 'layer': t.get('layer',''),
                            'bbox': [t.get('x0',0), t.get('top',0), t.get('x1',0), t.get('bottom',0)],
                            'conf_level': conf_level} for t in texts]
        result['metadata']['text_count'] = len(result['texts'])
        result['metadata']['conf_level'] = conf_level
    if paragraphs:
        result['paragraphs'] = paragraphs
    if texts:
        result['materials'] = extract_materials_from_text(texts, paragraphs or [])
        result['dimensions'] = extract_dimensions(texts)
    if texts:
        # [v2.9] 表格识别三级优先：DXF网格线检测 → 坐标聚类 → 表头正则
        grid_table = None
        if msp is not None:
            try:
                grid = extract_table_grid(msp)
                if grid:
                    cells = texts_to_grid_table(texts, grid)
                    if cells:
                        grid_table = {
                            'name': '网格表格（图形线检测）',
                            'rows': grid['rows'],
                            'cols': grid['cols'],
                            'cells': cells,
                        }
            except Exception:
                pass
        if grid_table:
            result['tables'] = [grid_table]
        else:
            # [修复 v2.2] 优先用坐标驱动的表格重建；识别不到时退回旧表头匹配
            builtin = extract_builtin_tables(texts)
            result['tables'] = builtin if builtin else extract_tables_from_text(texts, paragraphs)
    if ocr_layout:
        result['layout'] = ocr_layout
        result['source']['type'] = 'pdf'
    return result
