"""
工程资料 - 文件名索引构建

扫描指定目录下的所有文件，建立"文件名→路径"的轻量索引。
不读文件内容、不做OCR，仅记录文件元信息用于关键词搜索。

运行方式：
  py index_files.py                              # 索引默认目录
  py index_files.py --dir "F:\其他目录"            # 添加自定义目录

输出: file_index.json （< 1MB，即使几万个文件也极小）
"""
import os, re, json, time, argparse
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
SKILL_DIR = SCRIPT_DIR.parent
INDEX_PATH = SKILL_DIR / "file_index.json"

# 默认扫描目录（可追加）——2026-08-10 更新：原 F:\工作学习/技术总工工作目录 重装后已不存在
DEFAULT_DIRS = [
    r"F:\技术知识体系",   # 核心技术资料库（1.7万文件）
    r"F:\项目工具台",     # 项目资料与工具
    r"F:\AI智能化",       # AI 资料
]

# 排除的目录名（不扫描这些子目录）
EXCLUDE_DIRS = {'_gsdata_', '__pycache__', '.git', '.svn', 'node_modules', 'System Volume Information'}

# 排除的文件扩展名（不索引）
EXCLUDE_EXTS = {'.exe', '.dll', '.sys', '.tmp', '.lnk', '.ini', '.log', '.dat'}

# 用于关键词搜索的文件扩展名（编制方案时最可能参考的类型）
SEARCHABLE_EXTS = {'.pdf', '.docx', '.doc', '.xlsx', '.xls', '.pptx', '.ppt',
                   '.dwg', '.dxf', '.jpg', '.jpeg', '.png', '.gif', '.bmp',
                   '.txt', '.md', '.html', '.htm'}


def scan_directory(root_path):
    """递归扫描目录，返回文件列表"""
    results = []
    root = Path(root_path)
    if not root.exists():
        print(f"  ⚠ 目录不存在: {root_path}")
        return results
    
    total = 0
    for dirpath, dirnames, filenames in os.walk(root):
        # 排除黑名单目录
        dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
        
        rel_dir = os.path.relpath(dirpath, root)
        if rel_dir == '.':
            rel_dir = ''
        
        for filename in filenames:
            ext = os.path.splitext(filename)[1].lower()
            if ext in EXCLUDE_EXTS:
                continue
            
            full_path = os.path.join(dirpath, filename)
            try:
                size = os.path.getsize(full_path)
                # 只记录文件大小（KB/MB），不读内容
                results.append({
                    "name": filename,
                    "stem": os.path.splitext(filename)[0],  # 无扩展名，用于搜索
                    "ext": ext,
                    "dir": rel_dir,
                    "full_path": full_path,
                    "size_kb": round(size / 1024, 1),
                    "is_searchable": ext in SEARCHABLE_EXTS
                })
                total += 1
            except (OSError, PermissionError):
                pass
    
    return results


def main():
    parser = argparse.ArgumentParser(description='工程资料文件名索引')
    parser.add_argument('--add-dir', type=str, action='append', help='额外添加扫描目录')
    args = parser.parse_args()
    
    print("=" * 60)
    print("工程资料 - 文件名索引构建")
    print("=" * 60)
    
    scan_dirs = list(DEFAULT_DIRS)
    if args.add_dir:
        scan_dirs.extend(args.add_dir)
    
    all_files = []
    for d in scan_dirs:
        print(f"扫描: {d}")
        files = scan_directory(d)
        all_files.extend(files)
        print(f"  → {len(files)} 个文件")
    
    # 按目录分组统计
    from collections import Counter
    ext_stats = Counter(f['ext'] for f in all_files)
    searchable = [f for f in all_files if f['is_searchable']]
    
    index = {
        "version": "1.0",
        "generated": time.strftime("%Y-%m-%d %H:%M"),
        "scanned_dirs": scan_dirs,
        "total_files": len(all_files),
        "searchable_files": len(searchable),
        "ext_stats": dict(ext_stats.most_common(20)),
        "files": all_files
    }
    
    with open(INDEX_PATH, 'w', encoding='utf-8') as f:
        json.dump(index, f, ensure_ascii=False, indent=2)
    
    print(f"\n{'='*60}")
    print(f"索引已保存: {INDEX_PATH}")
    print(f"总文件数: {all_files}")
    print(f"可搜索文件: {len(searchable)}")
    print(f"文件大小: {os.path.getsize(INDEX_PATH) / 1024:.1f} KB")
    print(f"\n文件类型分布:")
    for ext, count in ext_stats.most_common(10):
        print(f"  {ext:8s} {count} 个")


if __name__ == "__main__":
    main()

