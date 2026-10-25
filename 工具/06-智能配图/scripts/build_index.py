"""
06-智能配图 — 图片索引构建工具
扫描 技术部/参考资料/ 目录，
为方案配图建立 【分类/文件名/标签 → 图片路径】 索引。

索引输出：06-智能配图/image_index.json

用法（自动推导技术部根目录，无需传参）：
    py scripts/build_index.py [--rebuild]

支持格式：.jpg .jpeg .png .gif .bmp .webp
维护：建人格（06 工具主操）
"""
import os
import re
import json
import argparse
from pathlib import Path

# ---------- 路径自动推导 ----------
SCRIPT_DIR = Path(__file__).parent.resolve()      # 06-智能配图/scripts
SKILL_DIR = SCRIPT_DIR.parent                    # 06-智能配图
TECH_DIR = SKILL_DIR.parent.parent               # 技术部根目录
REF_DIR = TECH_DIR / "参考资料"                   # 图片来源（平时闲时加入方案所需图片）
INDEX_PATH = SKILL_DIR / "image_index.json"       # 索引输出

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp"}


def normalize_name(name: str) -> str:
    """去掉扩展名、数字前缀、常见杂质，返回可匹配的干净名称"""
    stem = re.sub(r"\.(jpg|jpeg|png|gif|bmp|webp)$", "", name, flags=re.I)
    stem = re.sub(r"^\d+[、，,\s._-]+", "", stem)          # 去数字前缀（01、02、）
    stem = re.sub(r"[（(].*?[)）]", "", stem)               # 去括号备注
    return stem.strip()


def build_index(ref_dir: Path) -> dict:
    """扫描参考资料目录，建立图片索引"""
    entries = []
    if not ref_dir.exists():
        print(f"[警告] 参考资料目录不存在: {ref_dir}")
        print("        目录将自动创建。图片后续加入后会重建索引。")
        ref_dir.mkdir(parents=True, exist_ok=True)
        return {"version": "1.0", "generated": "", "base_dir": str(ref_dir), "images": []}

    for root, dirs, files in os.walk(ref_dir):
        rel_dir = os.path.relpath(root, ref_dir)
        category = "" if rel_dir == "." else rel_dir.replace("\\", "/")
        for fn in files:
            ext = Path(fn).suffix.lower()
            if ext in IMAGE_EXTS:
                full_path = os.path.join(root, fn)
                entries.append({
                    "category": category,               # 分类（子文件夹名）
                    "filename": fn,                     # 原始文件名
                    "name": normalize_name(fn),         # 干净名（匹配用）
                    "ext": ext,
                    "path": full_path,
                })

    index = {
        "version": "1.0",
        "generated": "",
        "base_dir": str(ref_dir),
        "images": entries,
    }
    return index


def main():
    parser = argparse.ArgumentParser(description="06-智能配图 - 图片索引构建")
    parser.add_argument("--rebuild", action="store_true", help="强制重建索引")
    args = parser.parse_args()

    index = build_index(REF_DIR)
    if index["images"]:
        index["generated"] = str(
            max((os.path.getmtime(i["path"]) for i in index["images"]), default=0)
        )
    else:
        index["generated"] = "0"

    # 只在无旧索引或变化时写入
    if args.rebuild or not INDEX_PATH.exists():
        INDEX_PATH.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"✓ 索引已构建: {INDEX_PATH}")
        print(f"  收录图片: {len(index['images'])} 张")
        for img in index["images"]:
            print(f"    [{img['category'] or '根目录'}] {img['filename']}")
    else:
        print(f"索引已存在，未变更。如需重建请加 --rebuild")
        print(f"  当前索引图片: {len(index['images'])} 张")


if __name__ == "__main__":
    main()
