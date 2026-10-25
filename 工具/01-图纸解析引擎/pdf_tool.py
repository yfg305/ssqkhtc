#!/usr/bin/env python3
"""PDF 解析工具（打包用）"""
import sys, os, json, tempfile

# 尝试加载01b PDF管线，失败则用PyMuPDF兜底
_pdf_backend = None
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '01b-图纸解析-PDF', 'scripts'))
try:
    from pdf_analyzer import DocAnalyzer, PaddleOCREngine as _OCR
    _pdf_backend = "full"
except ImportError:
    try:
        import fitz
        _pdf_backend = "fitz"
    except ImportError:
        _pdf_backend = None


def parse_pdf(pdf_path, project_name, max_pages=3, ocr_mode='fast'):
    """PDF解析入口，自动降级"""
    if _pdf_backend == "full":
        from pdf_analyzer import DocAnalyzer, PaddleOCREngine
        analyzer = DocAnalyzer(pdf_path, ocr_mode=ocr_mode)
        return analyzer.analyze(max_pages=max_pages)
    else:
        # PyMuPDF兜底：提取文字+坐标；mode 传给兜底以控制 OCR 触发
        return _fitz_extract(pdf_path, project_name, max_pages, ocr_mode=ocr_mode)


def _fitz_extract(pdf_path, project_name, max_pages, ocr_fallback=True, ocr_mode='fast'):
    """使用PyMuPDF提取PDF文字，文字过少时自动触发OCR。
    [v3.2] ocr_mode 参数生效：
      - 提取文字 < 20 → 强制 OCR
      - 文字量 >= 20 但疑似只有章节标题（平均长度短）→ 也触发 OCR（正文可能在图形化表格里）
    """
    import fitz
    doc = fitz.open(pdf_path)
    all_texts = []
    for page_idx in range(min(len(doc), max_pages)):
        page = doc[page_idx]
        blocks = page.get_text("dict")["blocks"]
        for block in blocks:
            if block["type"] != 0:
                continue
            for line in block["lines"]:
                for span in line["spans"]:
                    text = span["text"].strip()
                    if text:
                        b = span["bbox"]
                        all_texts.append({
                            "type": "text",
                            "text": text,
                            "bbox": [b[0], b[1], b[2], b[3]],
                            "page_index": page_idx,
                            "conf_level": "L1",
                        })
    
    # 文字过少 → 自动触发OCR降级；[v3.2] 或文字很多但平均长度短（疑似只有章节标题，正文在图形化表格里）
    # [v3.3] 预检：短文本但命中强语义关键词 → 判为浓缩正文，跳过 OCR 避免误触发
    avg_len = sum(len(t["text"]) for t in all_texts) / max(len(all_texts), 1)
    only_titles = len(all_texts) >= 20 and avg_len < 12
    need_ocr = len(all_texts) < 20 or only_titles
    if need_ocr and only_titles:
        # 强语义预检：浓缩正文通常含多个强语义词（混凝土强度/钢筋/荷载/抗震/等级等）
        strong_kws = ["混凝土", "强度", "钢筋", "荷载", "抗震", "等级", "保护层", "耐火", "防水", "桩基", "砌体", "砂浆"]
        joined = "\n".join(t["text"] for t in all_texts)
        hit = sum(1 for kw in strong_kws if kw in joined)
        if hit >= 3:
            print(f"  ℹ️ 文字{len(all_texts)}条但平均长度{avg_len:.1f}，命中强语义关键词{hit}个，判为浓缩正文，跳过OCR")
            need_ocr = False
    if ocr_fallback and need_ocr:
        reason = f"PyMuPDF仅提取{len(all_texts)}字" if len(all_texts) < 20 else f"文字{len(all_texts)}条但平均长度{avg_len:.1f}（疑似仅章节标题）"
        print(f"  ⚠️ {reason}，触发OCR降级({ocr_mode})...")
        ocr_texts = _ocr_fallback(doc, max_pages, ocr_mode=ocr_mode)
        if ocr_texts:
            # OCR结果去重合并（按文本内容去重）
            existing = set(t["text"] for t in all_texts)
            for t in ocr_texts:
                if t["text"] not in existing:
                    existing.add(t["text"])
                    all_texts.append(t)
            print(f"  ✅ OCR补充后共{len(all_texts)}字")
    
    doc.close()
    # [修复 v3.1] 用共享 build_standard_result 构建标准成果：
    # 内部含 extract_builtin_tables（bbox坐标重建表格）+ 段落合并 + 材料/尺寸提取
    try:
        sys.path.insert(0, os.path.dirname(__file__))
        from pipeline_upgrade import merge_paragraphs, paragraphs_to_text, build_standard_result
        # [修复 v2.8] bbox 数组 → top/bottom 平铺字段（旧版直接传 bbox 导致 merge_paragraphs KeyError）
        norm = []
        for t in all_texts:
            bbox = t.get('bbox') or [0, 0, 0, 0]
            nt = dict(t)
            nt['x0'], nt['top'], nt['x1'], nt['bottom'] = bbox[0], bbox[1], bbox[2], bbox[3]
            norm.append(nt)
        paras_list = merge_paragraphs(norm, max_gap_ratio=0.5)
        paragraphs = paragraphs_to_text(paras_list)
        result = build_standard_result(project_name, msp=None, texts=norm, paragraphs=paragraphs)
        result['source'] = {'path': pdf_path, 'type': 'pdf'}
        result['metadata']['pages'] = max_pages
        return result
    except Exception as e:
        # 兜底：build_standard_result 失败时退回原始结构
        return {
            "project": project_name,
            "schema_version": "1.1",
            "source": {"path": pdf_path, "type": "pdf"},
            "metadata": {"text_count": len(all_texts), "pages": max_pages},
            "texts": all_texts,
            "paragraphs": [t["text"] for t in all_texts[:500]],
            "dimensions": [],
            "layout": [],
        }


def _ocr_fallback(doc, max_pages, ocr_mode='fast'):
    """使用 OCR 引擎识别 PDF 页面图像。
    [v3.2] ocr_mode 选择引擎：
      - rapid: RapidOCR-json_v0.2.0（PP-OCRv4）
      - fast:  PaddleOCR-json_v1.4.1（PP-OCRv3）
      - dl:    优先 PaddleOCR-json（deepdoc 模型未封装时）
    """
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(__file__),
            "01a-图纸解析-CAD", "用到的软件", "ocr_service"))
        from PPOCR_api import GetOcrApi
    except ImportError:
        print("  ⚠️ OCR引擎未安装，跳过")
        return None

    ocr_service = os.path.join(os.path.dirname(__file__),
        "01a-图纸解析-CAD", "用到的软件", "ocr_service")
    # 按 mode 选引擎；rapid 优先用 RapidOCR-json，其余用 PaddleOCR-json
    if ocr_mode == 'rapid':
        ocr_exe = os.path.join(ocr_service, "RapidOCR-json_v0.2.0", "RapidOCR-json.exe")
    else:
        ocr_exe = os.path.join(ocr_service, "PaddleOCR-json_v1.4.1", "PaddleOCR-json.exe")
    if not os.path.exists(ocr_exe):
        # 兜底：另一个引擎
        alt = os.path.join(ocr_service, "RapidOCR-json_v0.2.0", "RapidOCR-json.exe") if ocr_mode != 'rapid' else os.path.join(ocr_service, "PaddleOCR-json_v1.4.1", "PaddleOCR-json.exe")
        if os.path.exists(alt):
            ocr_exe = alt
        else:
            print(f"  ⚠️ OCR引擎未找到: {ocr_exe}")
            return None

    try:
        ocr = GetOcrApi(ocr_exe)
    except Exception as e:
        print(f"  ⚠️ OCR引擎启动失败: {e}")
        return None
    
    all_texts = []
    for page_idx in range(min(len(doc), max_pages)):
        page = doc[page_idx]
        # 2倍缩放渲染（平衡速度和精度）
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
        img_path = os.path.join(tempfile.gettempdir(), f"_ocr_page_{page_idx}.png")
        pix.save(img_path)
        
        try:
            res = ocr.run(img_path)
            if res.get("code") == 100:
                for item in res.get("data", []):
                    text = item.get("text", "").strip()
                    score = item.get("score", 0)
                    if text and score >= 0.3:
                        box = item.get("box", [])
                        all_texts.append({
                            "type": "text",
                            "text": text,
                            "bbox": [box[0][0], box[0][1], box[2][0], box[2][1]] if len(box) >= 4 else [0,0,0,0],
                            "page_index": page_idx,
                            "conf_level": "L2" if score < 0.8 else "L1",
                        })
        except:
            pass
        finally:
            try: os.remove(img_path)
            except: pass
    
    return all_texts
