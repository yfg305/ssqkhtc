#!/usr/bin/env python3
"""
find_spec_image.py — 大模型图集定位器（v2.3）

方案配图时，若本地图库无匹配，用大模型从图集目录（reference_index.json）定位
"该节点做法在哪本图集第几页"，然后渲染该页提取图片——按需取图，无需预建图库。

用法（作为模块被配图引擎调用）:
    from find_spec_image import find_spec_page, extract_spec_page_image
"""
import os, sys, json, re, tempfile

# 复用 03-方案编制流水线 的 LLM 基础能力（call_llm 多通道）
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_03_SCRIPTS = os.path.join(_SCRIPT_DIR, '..', '..', '03-方案编制流水线', 'scripts')
if os.path.exists(_03_SCRIPTS):
    sys.path.insert(0, _03_SCRIPTS)
from content_generator import call_llm

REF_INDEX = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                         '03-方案编制流水线', 'reference_index.json')


def load_ref_index(path=REF_INDEX):
    """加载图集索引（20 册，含目录页文本）"""
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def build_catalog_text(idx):
    """把图集目录整理成 LLM 可读文本（每册目录页文字）"""
    parts = []
    for src in idx.get('sources', []):
        for bname, book in src.get('books', {}).items():
            # 取前 3 个目录页的文本
            tocs = list(book.get('toc_texts', {}).values())
            toc_sample = ' '.join(t.get('flat', '')[:200] for t in tocs[:2])
            parts.append(f"图集《{bname}》 PDF页数{book.get('total_pages')}: 目录摘要: {toc_sample[:300]}")
    return '\n'.join(parts)


def find_spec_page(keyword, idx=None):
    """大模型定位：关键词在哪个图集哪一页（PDF页号）。

    返回 {'book': 图集名, 'page': PDF页号, 'pdf': 图集路径} 或 None
    """
    idx = idx or load_ref_index()
    if not idx:
        return None
    catalog = build_catalog_text(idx)
    # 附带图片库文件名（可能已有人整理好的）
    prompt = f"""你是工程图集检索专家。以下是技术部图集库（每册含目录摘要）：
{catalog}

请在上述图集中查找与【{keyword}】最相关的节点做法/工艺图所在页码。
规则：
1. 根据目录摘要判断关键词属于哪册图集、哪个章节，结合章节位置估算 PDF 页号（图集正文一般从 PDF 第 10 页左右开始）
2. 只输出 JSON：{{"book": "图集名", "page": 页码(整数, PDF实际页号)}}
3. 不确定时给最可能的页码（正文章节中段），不要输出无
只输出 JSON。"""
    result = call_llm("你是工程图集检索专家，只输出 JSON。", prompt)
    if not result:
        return None
    m = re.search(r'\{[\s\S]*\}', result)
    if not m:
        return None
    try:
        info = json.loads(m.group(0))
    except Exception:
        return None
    book_name = info.get('book', '')
    page = int(info.get('page', 0))
    if not book_name or page <= 0:
        return None
    # 在索引里找图集路径（ref_dirs[0]/source_dir/pdf_file）
    ref_bases = idx.get('ref_dirs', [])
    for src in idx.get('sources', []):
        for bname, book in src.get('books', {}).items():
            if book_name in bname or bname in book_name:
                pdf_path = None
                for base in ref_bases:
                    cand = os.path.join(base, src.get('source_dir', ''), book.get('pdf_file', ''))
                    if os.path.exists(cand):
                        pdf_path = cand
                        break
                return {'book': bname, 'page': page, 'pdf': pdf_path}
    return {'book': book_name, 'page': page, 'pdf': None}


def extract_spec_page_image(pdf_path, page, out_dir=None, dpi=110, keyword=None, verify=False):
    """渲染图集指定页为图片，返回保存路径。
    [v2.3] verify=True 时用 VLM 确认页面内容与 keyword 匹配，不匹配返回 None（防错图）
    """
    import fitz
    if not pdf_path or not os.path.exists(pdf_path):
        return None
    doc = fitz.open(pdf_path)
    if page < 1 or page > doc.page_count:
        page = min(max(page, 1), doc.page_count)
    # 从 LLM 给的页向两侧找"图多的页"（渲染候选）
    candidates = list(range(max(1, page - 2), min(doc.page_count, page + 3)))
    chosen = page
    for pno in candidates:
        pix = doc[pno - 1].get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72))
        # 粗略判断：页面图像内容丰富度（非纯文字页）——用像素方差
        import numpy as np
        samples = np.frombuffer(pix.samples, dtype=np.uint8)
        if samples.std() > 40:  # 图多页方差大
            chosen = pno
            break
    out_dir = out_dir or tempfile.gettempdir()
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, f'spec_{os.path.basename(pdf_path)[:12]}_p{chosen:03d}.png')
    doc[chosen - 1].get_pixmap(matrix=fitz.Matrix(dpi / 72, dpi / 72)).save(out)
    doc.close()
    # [v2.3] VLM 确认：页面内容是否与关键词匹配（防图集定位不准插错图）
    if verify and keyword:
        try:
            sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
            from network_image import vlm_verify_ex
            # 图集是按页码粗定位的，unknown（无 VLM/通道挂）时接受但标“未确认”，
            # 明确 reject 才丢弃——这里与库内匹配不同，因为页码已由 LLM 看过目录选定
            status, desc = vlm_verify_ex(keyword, out)
            mark = {'pass': '✅', 'reject': '❌', 'unknown': '❔'}[status]
            print(f"    VLM确认[图集p{chosen}]: {mark} {desc}")
            if status == 'reject':
                try:
                    os.remove(out)
                except Exception:
                    pass
                return None
        except Exception:
            pass
    return out
