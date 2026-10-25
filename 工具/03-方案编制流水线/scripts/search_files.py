"""
工程资料 - 文件搜索工具

在 file_index.json 中搜索关键词匹配的文件名。
与细部做法图解索引配合使用，覆盖方案编制的两大类参考资料。

用法:
  py search_files.py 配电箱                     # 搜索文件名含"配电箱"的文件
  py search_files.py 配电箱 --type pdf,docx      # 限定文件类型
  py search_files.py 配电箱 --dir 施工方案         # 限定在特定子目录
  py search_files.py 配电箱 --top 20             # 显示前20个
"""
import os, re, json, sys
from pathlib import Path

# 自动获取脚本所在技能目录，迁移时无需修改
SKILL_DIR = Path(__file__).parent.parent.resolve()
FILE_INDEX_PATH = SKILL_DIR / "file_index.json"


def load_file_index():
    if not FILE_INDEX_PATH.exists():
        print(f"⚠ 文件索引不存在: {FILE_INDEX_PATH}")
        print(f"  请先运行 python index_files.py")
        return None
    with open(FILE_INDEX_PATH, encoding='utf-8') as f:
        return json.load(f)


def search_files(index, keyword, ext_filter=None, dir_filter=None, top_k=10):
    """
    在文件索引中搜索关键词
    匹配规则：文件名（不含扩展名）中包含所有关键词字词
    """
    if not index:
        return []
    
    # 分词：支持 "配电箱 安装" 或 "配电箱,安装" 格式
    kw_parts = [k.strip() for k in re.split(r'[,，\s]+', keyword) if k.strip()]
    
    # 对文件列表进行过滤
    candidates = index.get('files', [])
    
    # 类型过滤
    if ext_filter:
        exts = [e if e.startswith('.') else f'.{e}' for e in ext_filter.split(',')]
        candidates = [f for f in candidates if f.get('ext', '').lower() in exts]
    
    # 目录过滤
    if dir_filter:
        candidates = [f for f in candidates if dir_filter in f.get('dir', '')]
    
    # 关键词匹配：检查所有字词是否出现在文件名（stem）中
    results = []
    for f in candidates:
        stem = f.get('stem', '')
        # 用文件名（不含扩展名）做匹配
        match_all = all(kw in stem for kw in kw_parts)
        if match_all:
            results.append(f)
    
    # 按文件大小排序（大的优先，可能是更完整的资料）
    results.sort(key=lambda x: x.get('size_kb', 0), reverse=True)
    return results[:top_k]


def main():
    import argparse
    parser = argparse.ArgumentParser(description='工程资料搜索')
    parser.add_argument('keyword', help='搜索关键词')
    parser.add_argument('--type', type=str, help='文件类型过滤: pdf,docx,dwg等')
    parser.add_argument('--dir', type=str, help='目录过滤')
    parser.add_argument('--top', type=int, default=15, help='显示数量')
    args = parser.parse_args()
    
    index = load_file_index()
    if not index:
        return
    
    results = search_files(index, args.keyword, args.type, args.dir, args.top)
    
    print(f"搜索: {args.keyword}")
    if args.type:
        print(f"类型过滤: {args.type}")
    if args.dir:
        print(f"目录过滤: {args.dir}")
    print(f"匹配到 {len(results)} 个文件:\n")
    
    if results:
        for i, f in enumerate(results, 1):
            size_str = f"{f['size_kb']:.0f}KB" if f['size_kb'] < 1000 else f"{f['size_kb']/1024:.1f}MB"
            print(f"  [{i:2d}] {f['name']}")
            print(f"        📁 {f['dir']}  |  {size_str}")
    else:
        print("  (无匹配文件)")
    
    # 显示总览
    print(f"\n索引概览: 共 {index['total_files']} 个文件, {index['searchable_files']} 个可搜索")


if __name__ == "__main__":
    main()

