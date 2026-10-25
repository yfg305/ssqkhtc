#!/usr/bin/env python3
"""
search_all.py — 02-资料检索 统一多源检索（v2.3）

一次搜索覆盖全部知识源：
  1. 文件索引   file_index.json         （F盘技术知识体系/项目工具台 2.2万文件名）
  2. 图集目录   reference_index.json    （20 册图集目录页文本）
  3. 方案知识库 knowledge_index.json    （205 方案 447万字全文）
  4. 图片库     image_index.json        （3329 张，含 VLM 内容标签）
  5. 规范目录   现行建筑规范标准目录.md  （GB 550xx/行业标准）

用法:
  py scripts/search_all.py 防水卷材
  py scripts/search_all.py 连墙件 --source images      # 只看图片
  py scripts/search_all.py 高支模 --top 5              # 每源 top N
"""
import os, sys, json, re, argparse
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
TOOL_DIR = SCRIPT_DIR.parent                        # 02-资料检索
TECH_DIR = TOOL_DIR.parent.parent                   # 技术部
_03 = TECH_DIR / "工具" / "03-方案编制流水线"
_06 = TECH_DIR / "工具" / "06-智能配图"

SOURCES = {
    'files':   _03 / "file_index.json",
    'specs':   _03 / "reference_index.json",
    'knowledge': TECH_DIR / "参考资料" / "方案知识库" / "knowledge_index.json",
    'images':  _06 / "image_index.json",
    'norms':   _03 / "references" / "现行建筑规范标准目录.md",
}


def search_files(kw, top):
    """文件索引搜索（F盘文件名）"""
    p = SOURCES['files']
    if not p.exists():
        return []
    try:
        idx = json.load(open(p, encoding='utf-8'))
    except Exception:
        return []
    hits = []
    for f in idx.get('files', []):
        if kw in f.get('name', '') or kw in f.get('stem', ''):
            hits.append({'name': f.get('name', ''), 'path': f.get('full_path', ''),
                         'size': f.get('size_kb', 0)})
            if len(hits) >= top:
                break
    return hits


def search_specs(kw, top):
    """图集目录搜索（20 册图集目录文本）"""
    p = SOURCES['specs']
    if not p.exists():
        return []
    try:
        idx = json.load(open(p, encoding='utf-8'))
    except Exception:
        return []
    hits = []
    for src in idx.get('sources', []):
        for bname, book in src.get('books', {}).items():
            found = False
            for t in book.get('toc_texts', {}).values():
                if kw in t.get('flat', '') or kw in t.get('raw', ''):
                    found = True
                    break
            if found:
                hits.append({'name': bname, 'path': book.get('pdf_file', ''),
                             'pages': book.get('total_pages', 0), 'source': '图集'})
                if len(hits) >= top:
                    break
    return hits


def search_knowledge(kw, top):
    """方案知识库搜索（方案名 + 全文命中）"""
    p = SOURCES['knowledge']
    if not p.exists():
        return []
    try:
        idx = json.load(open(p, encoding='utf-8'))
    except Exception:
        return []
    hits = []
    for s in idx.get('schemes', []):
        if kw in s.get('name', ''):
            hits.append({'name': s['name'], 'path': s.get('path', ''),
                         'chars': s.get('chars', 0), 'source': '方案知识库(名)'})
            if len(hits) >= top:
                break
    # 全文命中（未满 top 时）
    if len(hits) < top:
        for s in idx.get('schemes', []):
            if kw in s.get('name', ''):
                continue
            try:
                text = open(s['path'], encoding='utf-8').read()
                pos = text.find(kw)
                if pos >= 0:
                    snippet = text[max(0, pos - 30):pos + 60].replace('\n', ' ')
                    hits.append({'name': s['name'], 'path': s.get('path', ''),
                                 'snippet': snippet, 'source': '方案知识库(全文)'})
                    if len(hits) >= top:
                        break
            except Exception:
                continue
    return hits


def search_images(kw, top):
    """图片库搜索（VLM 内容标签 + 文件名）"""
    p = SOURCES['images']
    if not p.exists():
        return []
    try:
        idx = json.load(open(p, encoding='utf-8'))
    except Exception:
        return []
    hits = []
    for i in idx.get('images', []):
        labels = ' '.join(i.get('labels') or [])
        searchable = f"{i.get('category','')} {i.get('filename','')} {labels}"
        if kw in searchable:
            hits.append({'name': i.get('filename', ''), 'path': i.get('path', ''),
                         'category': i.get('category', ''), 'labels': i.get('labels', []),
                         'source': '图片'})
            if len(hits) >= top:
                break
    return hits


def search_norms(kw, top):
    """规范目录搜索"""
    p = SOURCES['norms']
    if not p.exists():
        return []
    hits = []
    for line in open(p, encoding='utf-8'):
        if kw in line and '|' in line:
            hits.append({'name': line.strip().strip('|').strip(), 'source': '规范'})
            if len(hits) >= top:
                break
    return hits


SEARCHERS = {
    'files': ('📁 文件', search_files),
    'specs': ('📚 图集', search_specs),
    'knowledge': ('📖 方案', search_knowledge),
    'images': ('🖼️ 图片', search_images),
    'norms': ('📜 规范', search_norms),
}


def main():
    parser = argparse.ArgumentParser(description='02-资料检索 统一多源检索')
    parser.add_argument('keyword', help='检索关键词')
    parser.add_argument('--source', default='all', choices=['all'] + list(SEARCHERS.keys()),
                        help='限定来源（默认全部）')
    parser.add_argument('--top', type=int, default=5, help='每源最大结果数')
    args = parser.parse_args()

    print(f"🔍 统一检索: 「{args.keyword}」")
    print('=' * 60)
    total = 0
    for key, (label, fn) in SEARCHERS.items():
        if args.source != 'all' and args.source != key:
            continue
        try:
            hits = fn(args.keyword, args.top)
        except Exception as e:
            hits = []
        if hits:
            print(f"\n{label} 命中 {len(hits)}:")
            for h in hits:
                name = h.get('name', '')[:60]
                path = h.get('path', '')
                extra = h.get('snippet', '') or h.get('labels', '')
                if extra:
                    print(f"   · {name}  {str(extra)[:40]}")
                else:
                    print(f"   · {name}")
                if path and 'source' in h and h['source'] == '文件':
                    print(f"     {path[:80]}")
            total += len(hits)
    print(f"\n{'=' * 60}")
    print(f"共命中 {total} 条。需要看详情可用对应工具打开。")


if __name__ == '__main__':
    main()
