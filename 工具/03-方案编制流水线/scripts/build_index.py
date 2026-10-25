"""
参考资料全文索引构建工具

扫描 `参考资料/` 下所有子目录（每个子目录为一个资料源），
对每个PDF做目录页OCR，建立全文索引。
后期加新资料到参考资料目录下，重跑本脚本即可自动纳入。
"""
import os, re, json, time
from pathlib import Path

# ---------- 配置 ----------
SCRIPT_DIR = Path(__file__).parent.resolve()
SKILL_DIR = SCRIPT_DIR.parent
TECH_DIR = SKILL_DIR.parent.parent  # 技术部根目录
# [v2.1] 参考资料统一在 技术部/参考资料（细部做法工艺图解/建筑施工手册 已 junction 链接纳入）
REF_DIRS = [
    TECH_DIR / "参考资料",
]
EXCLUDE_DIRS = {'paddleocr_models', 'paddleocr_models_bak', '__pycache__'}
INDEX_PATH = SKILL_DIR / "reference_index.json"
# ---------- 配置结束 ----------
# [v2.3] 已清理 Tesseract OCR 依赖（未安装）：目录页识别仅用 PDF 文本层 + 兜底
#        如需 OCR 增强（扫描版图集目录），安装 Tesseract 后另行实现
import fitz


def scan_sources(ref_dir):
    """扫描参考资料下所有有效子目录（每个子目录为一个资料源）"""
    sources = []
    for d in sorted(ref_dir.iterdir()):
        if d.is_dir() and d.name not in EXCLUDE_DIRS:
            pdfs = sorted(d.glob("*.pdf"))
            if pdfs:
                sources.append({
                    "source_dir": d.name,
                    "source_label": d.name,  # 可手动改成友好名称
                    "path": d,
                    "pdfs": pdfs
                })
                print(f"  📂 [{d.name}] → {len(pdfs)} 册PDF")
    return sources


def find_toc_pages(doc, max_scan=30):
    """找目录页：仅用 PDF 文本层（扫描版无文本层时走兜底范围）"""
    toc_set = set()
    in_toc = False
    
    for i in range(min(max_scan, doc.page_count)):
        page = doc[i]
        text = page.get_text()
        if len(text.strip()) < 20:
            continue
        
        has_mulu = '目录' in text[:200]
        has_chapter_num = bool(re.search(r'第[一二三四五六七八九十\d]+[章节篇讲]', text[:300]))
        has_code_num = bool(re.search(r'\d{4,6}\s+\S', text[:300]))
        is_toc = has_mulu or (has_chapter_num and has_code_num)
        
        if is_toc:
            toc_set.add(i)
            in_toc = True
        elif in_toc and len(toc_set) >= 2:
            break
    
    if not toc_set:
        toc_set = set(range(9, min(15, doc.page_count)))
    return sorted(toc_set)


def extract_book_index(pdf_path, source_dir):
    """提取单册索引（目录页：文本层优先，OCR 兜底）"""
    name_stem = pdf_path.stem
    book_short = re.sub(r'^\d+[、，,\s]+', '', name_stem)
    
    print(f"    [扫描] {book_short} ...", end=' ', flush=True)
    t0 = time.time()
    
    doc = fitz.open(pdf_path)
    total = doc.page_count
    toc_pages = find_toc_pages(doc)
    
    toc_texts = {}
    for p in toc_pages:
        page = doc[p]
        text = page.get_text()
        clean_lines = [l.strip() for l in text.split('\n') if l.strip()]
        raw = ' '.join(clean_lines)
        flat = re.sub(r'\s+', '', raw)
        toc_texts[p + 1] = {"raw": raw, "flat": flat}
    
    doc.close()
    elapsed = time.time() - t0
    print(f"{len(toc_texts)}页 ({elapsed:.0f}s)")
    
    return {
        "source_dir": source_dir,
        "book_name": book_short,
        "pdf_file": pdf_path.name,
        "total_pages": total,
        "toc_pages": [p+1 for p in toc_pages],
        "toc_texts": toc_texts
    }


def main():
    import argparse
    parser = argparse.ArgumentParser(description='参考资料全文索引构建')
    parser.add_argument('--source', type=str, help='只处理指定资料源目录名')
    args = parser.parse_args()
    
    print("=" * 60)
    print("参考资料 - 全文索引构建")
    print("=" * 60)
    
    # [v2.1] 多目录扫描
    sources = []
    for ref_dir in REF_DIRS:
        print(f"\n扫描目录: {ref_dir}")
        if not ref_dir.exists():
            print(f"  ⚠ 目录不存在，跳过")
            continue
        sources.extend(scan_sources(ref_dir))
    if not sources:
        print("⚠ 参考资料目录下未找到含PDF的子目录")
        return
    
    if args.source:
        sources = [s for s in sources if s['source_dir'] == args.source]
        print(f"限定资料源: {args.source}")
    
    total_pdfs = sum(len(s['pdfs']) for s in sources)
    print(f"\n共 {len(sources)} 个资料源，{total_pdfs} 册PDF\n")
    
    # 构建索引：保持 source 层级
    index_sources = []
    total_books = 0
    total_pages = 0
    
    for src in sources:
        print(f"━━━ {src['source_dir']} ━━━")
        books = {}
        for pdf_path in src['pdfs']:
            try:
                result = extract_book_index(pdf_path, src['source_dir'])
                books[result['book_name']] = result
            except Exception as e:
                print(f"    ✗ 失败: {pdf_path.name} - {e}")
        
        index_sources.append({
            "source_dir": src['source_dir'],
            "source_label": src['source_label'],
            "book_count": len(books),
            "books": books
        })
        total_books += len(books)
        total_pages += sum(len(b['toc_texts']) for b in books.values())
        print()
    
    index = {
        "version": "3.1",
        "generated": time.strftime("%Y-%m-%d %H:%M"),
        "ref_dirs": [str(r) for r in REF_DIRS],
        "sources": index_sources
    }
    
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(INDEX_PATH, 'w', encoding='utf-8') as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
    
    print(f"{'='*60}")
    print(f"完成！索引已保存: {INDEX_PATH}")
    print(f"共 {len(sources)} 个资料源，{total_books} 册，{total_pages} 个目录页")
    print(f"后期加新资料到参考目录下后，重跑本脚本即可纳入索引")


if __name__ == "__main__":
    main()
