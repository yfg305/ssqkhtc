"""
参考资料 - 图片匹配引擎

根据方案中的图片需求描述，在所有资料源中搜索匹配的页面，
按需从PDF实时渲染图片。

索引格式支持 V2 (单层books) 和 V3 (多层sources) 兼容。
"""
import os, re, json, sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
SKILL_DIR = SCRIPT_DIR.parent
TECH_DIR = SKILL_DIR.parent.parent  # 技术部根目录
INDEX_PATH = SKILL_DIR / "reference_index.json"
REF_DIR = TECH_DIR / "参考资料"
IMG_DIR = SKILL_DIR / "detail_images"


def load_index():
    """加载索引，兼容V2和V3格式"""
    if not INDEX_PATH.exists():
        print(f"⚠ 索引文件不存在: {INDEX_PATH}")
        print("  请先运行 python build_index.py 构建索引")
        return None
    with open(INDEX_PATH, encoding='utf-8') as f:
        return json.load(f)


def iter_books(index):
    """统一迭代所有book（兼容V2/V3索引格式）"""
    if 'sources' in index:
        # V3 格式: sources[].books[]
        for src in index['sources']:
            for book_name, book in src.get('books', {}).items():
                yield book_name, book, src['source_dir']
    elif 'books' in index:
        # V2 格式: books[]
        for book_name, book in index.get('books', {}).items():
            yield book_name, book, book.get('source_dir', '')
    else:
        print(f"⚠ 索引格式无法识别")


def _render_page_from_pdf(book_name, page_num, source_dir=''):
    """从PDF实时渲染指定页面为图片，返回图片路径"""
    import fitz
    
    img_book_dir = IMG_DIR / book_name
    img_book_dir.mkdir(parents=True, exist_ok=True)
    target_path = img_book_dir / f"{page_num:04d}.png"
    
    if target_path.exists():
        return str(target_path)
    
    # 在指定资料源目录下找PDF
    search_dirs = []
    if source_dir:
        search_dirs.append(REF_DIR / source_dir)
    search_dirs.append(REF_DIR)  # 全局搜索作为fallback
    
    for search_dir in search_dirs:
        if not search_dir.exists():
            continue
        for pdf_path in sorted(search_dir.rglob("*.pdf")):
            pdf_stem = pdf_path.stem
            pdf_short = re.sub(r'^\d+[、，,\s]+', '', pdf_stem)
            if book_name[:8] in pdf_short or pdf_short[:8] in book_name or book_name[:6] in pdf_short:
                try:
                    doc = fitz.open(pdf_path)
                    if 1 <= page_num <= doc.page_count:
                        page = doc[page_num - 1]
                        pix = page.get_pixmap(dpi=150)
                        pix.save(str(target_path))
                        doc.close()
                        return str(target_path)
                    doc.close()
                except Exception:
                    pass
    return None


def search(keywords, index=None, top_k=3):
    """
    在所有资料源中搜索关键词，返回最匹配的页面
    返回: [{book, source_dir, page, img_path, ...}]
    """
    if index is None:
        index = load_index()
    if not index:
        return []
    
    results = []
    
    for book_name, book, source_dir in iter_books(index):
        total_pages = book.get('total_pages', 999)
        
        for page_str, texts in book.get('toc_texts', {}).items():
            page = int(page_str)
            flat = texts.get('flat', '')
            raw = texts.get('raw', '')
            
            match_count = 0
            matched_kw = []
            for kw in keywords:
                if kw in flat:
                    match_count += 1
                    matched_kw.append(kw)
            
            if match_count > 0:
                # 提取目标页码：在关键词附近找数字
                target_page = page
                for kw in matched_kw:
                    pos = flat.find(kw)
                    if pos > 0:
                        after_kw = flat[pos:pos+80]
                        after_nums = re.findall(r'(\d+)', after_kw)
                        valid_after = [int(n) for n in after_nums if 5 <= int(n) <= total_pages]
                        if valid_after:
                            target_page = valid_after[0]
                            break
                
                img_path = _render_page_from_pdf(book_name, target_page, source_dir)
                if not img_path:
                    img_path = _render_page_from_pdf(book_name, page, source_dir)
                
                results.append({
                    'book': book_name,
                    'source_dir': source_dir,
                    'toc_page': page,
                    'target_page': target_page,
                    'matched_keywords': matched_kw,
                    'match_count': match_count,
                    'total_kw': len(keywords),
                    'img_path': img_path,
                    'context': raw[:100] if raw else flat[:100]
                })
    
    # 按匹配率排序
    results.sort(key=lambda r: (r['match_count']/max(r['total_kw'],1), r['match_count']), reverse=True)
    return results[:top_k]


def is_placeholder_line(line):
    return '【插入图片' in line or '![](' in line


def extract_keywords_from_placeholder(line):
    """从占位符提取关键词"""
    text = line.replace('【', '').replace('】', '').replace('插入图片', '').strip()
    # 优先提取显式关键词
    kw_match = re.search(r'关键词[：:]\s*(.+?)(?:\||$)', text)
    if kw_match:
        kws = [k.strip() for k in kw_match.group(1).split('、') if k.strip()]
        if kws:
            return kws
    # 从文本中提取2-4字词
    pipe_pos = text.find('|')
    main_text = text[:pipe_pos].strip() if pipe_pos > 0 else text.strip()
    main_text = re.sub(r'来源[：:]\S+', '', main_text)
    main_text = re.sub(r'参考[：:]\S+', '', main_text)
    stop_words = {'插入', '图片', '参考', '来源', '根据', '项目', '实际', '情况', '绘制', '节点', '详图', '大样', '示意', '工艺', '施工'}
    words = re.findall(r'[\u4e00-\u9fff]{2,4}', main_text)
    keywords = [w for w in words if w not in stop_words]
    seen = set()
    unique_kws = []
    for w in keywords:
        if w not in seen:
            seen.add(w)
            unique_kws.append(w)
    return unique_kws[:3]


def batch_process(content_dir, update_files=False):
    """批量处理方案文件"""
    index = load_index()
    if not index:
        return
    
    content_path = Path(content_dir)
    md_files = sorted(content_path.glob("*.md"))
    print(f"扫描 {len(md_files)} 个方案文件...\n")
    
    total_placeholders = 0
    total_matched = 0
    
    for md_path in md_files:
        with open(md_path, encoding='utf-8') as f:
            content = f.read()
        lines = content.split('\n')
        modified_lines = []
        changed = False
        
        for line in lines:
            if is_placeholder_line(line):
                total_placeholders += 1
                keywords = extract_keywords_from_placeholder(line)
                print(f"  [{md_path.name}] 占位符: {keywords}")
                
                if keywords:
                    results = search(keywords, index, top_k=2)
                    if results:
                        total_matched += 1
                        best = results[0]
                        img_rel = os.path.relpath(best['img_path'], content_path.parent) if best['img_path'] else ''
                        src_label = f"[{best['source_dir']}]" if best['source_dir'] else ''
                        print(f"    ✓ {src_label} {best['book']} → 第{best['target_page']}页")
                        
                        if update_files and best['img_path']:
                            new_line = f"![{keywords[0] if keywords else '节点图'}]({img_rel})"
                            modified_lines.append(new_line)
                            changed = True
                            continue
                    else:
                        print(f"    ✗ 未匹配: {keywords}")
                
                if update_files:
                    modified_lines.append(line)
            else:
                modified_lines.append(line)
        
        if changed and update_files:
            with open(md_path, 'w', encoding='utf-8') as f:
                f.write('\n'.join(modified_lines))
            print(f"    → 已更新 {md_path.name}")
    
    print(f"\n{'='*60}")
    print(f"处理完成: {total_placeholders} 个占位符, 匹配 {total_matched} 个")


def list_sources(index):
    """列出索引中的所有资料源"""
    if not index:
        return
    print("已索引的资料源:")
    src_count = 0
    book_count = 0
    for book_name, book, source_dir in iter_books(index):
        print(f"  📂 [{source_dir}] {book_name} ({book['total_pages']}页)")
        src_count += 1
        book_count += 1


def main():
    import argparse
    parser = argparse.ArgumentParser(description='参考资料 - 图片匹配')
    parser.add_argument('keywords', nargs='*', help='搜索关键词')
    parser.add_argument('--batch', type=str, help='批量处理方案目录')
    parser.add_argument('--update', action='store_true', help='更新方案文件')
    parser.add_argument('--list-books', action='store_true', help='列出索引')
    args = parser.parse_args()
    
    if args.list_books:
        list_sources(load_index())
        return
    
    if args.batch:
        batch_process(args.batch, args.update)
        return
    
    if args.keywords:
        kw_list = [k.strip() for k in ' '.join(args.keywords).split(',')]
        kw_list = [k for k in kw_list if k]
        print(f"搜索: {kw_list}")
        results = search(kw_list)
        if results:
            for r in results:
                src = f"[{r['source_dir']}]" if r['source_dir'] else ''
                print(f"  {src} {r['book']} 目录{r['toc_page']}页→正文{r['target_page']}页")
                print(f"    匹配: {r['matched_keywords']}")
                print(f"    图片: {r['img_path']}")
        else:
            print("  (无匹配)")
        return
    
    print("用法: python match_detail_images.py 关键词1,关键词2")
    print("       python match_detail_images.py --batch 04_content --update")
    print("       python match_detail_images.py --list-books")


if __name__ == "__main__":
    main()
