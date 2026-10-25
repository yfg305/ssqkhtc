#!/usr/bin/env python3
"""
extract_scheme_images.py — 历史方案图片提取入库（v2.3）

从已编制/审核通过的施工方案 docx 中提取内嵌图片，按方案类型分类存入
技术部/参考资料/历史方案图片/，作为配图的权威图源（比网络图可靠）。

用法:
  py scripts/extract_scheme_images.py <方案docx目录> [--out 分类库目录]
"""
import os, sys, re, json, glob, argparse
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
TOOL_DIR = SCRIPT_DIR.parent
TECH_DIR = TOOL_DIR.parent.parent
OUT_DIR = TECH_DIR / "参考资料" / "历史方案图片"

# 方案类型识别：文件名/路径关键词 → 分类
TYPE_RULES = [
    ('防水', ['防水', '止水']),
    ('桩基', ['桩', '管桩', 'PHC']),
    ('钢筋', ['钢筋']),
    ('模板', ['模板', '铝模']),
    ('脚手架', ['脚手架', '外架', '爬架']),
    ('混凝土', ['混凝土']),
    ('深基坑', ['基坑', '支护', '土方']),
    ('塔吊', ['塔吊', '塔机', '起重']),
    ('安全', ['安全', '消防', '文明']),
    ('绿色', ['绿色', '环保', '节能']),
    ('装饰装修', ['装饰', '装修', '幕墙']),
    ('机电', ['机电', '电气', '给排水', '暖通', '消防水']),
    ('砌体', ['砌体', '砌筑']),
    ('施组', ['施工组织', '施组']),
    ('其他', []),
]


def classify(path):
    """按路径/文件名关键词判断方案类型"""
    text = str(path)
    for cat, kws in TYPE_RULES:
        if any(k in text for k in kws):
            return cat
    return '其他'


def extract_docx_images(docx_path, out_dir):
    """提取 docx 内嵌图片，返回保存的图片路径列表"""
    try:
        import docx
        from docx.oxml.ns import qn
    except ImportError:
        return []
    saved = []
    stem = Path(docx_path).stem
    try:
        d = docx.Document(str(docx_path))
        # 收集图片关系
        rels = {}
        for rel in d.part.rels.values():
            if "image" in rel.reltype:
                rels[rel.rId] = rel.target_part
        # 找 body 中的图片位置（带上下文）
        images = []
        for i, rel_id in enumerate(rels):
            part = rels[rel_id]
            ext = os.path.splitext(part.partname)[1] or '.png'
            if ext.lower() not in ('.png', '.jpg', '.jpeg', '.gif', '.webp'):
                ext = '.png'
            img_bytes = part.blob
            if len(img_bytes) < 5000:
                continue
            # [v2.3] 魔数校验：docx 内嵌可能为 WMF/EMF 等非标准格式，伪 png 无法用
            magic = img_bytes[:8]
            valid = (magic[:4] == b'\x89PNG' or magic[:3] == b'\xff\xd8\xff'
                     or magic[:3] == b'GIF' or magic[:4] == b'RIFF')
            if not valid:
                continue
            out_path = out_dir / f"{stem}_img{i:02d}{ext}"
            with open(out_path, 'wb') as f:
                f.write(img_bytes)
            saved.append(str(out_path))
    except Exception as e:
        print(f"  ⚠️ {Path(docx_path).name}: {e}")
    return saved


def main():
    parser = argparse.ArgumentParser(description='历史方案图片提取入库')
    parser.add_argument('scheme_dir', help='方案 docx 目录（递归扫描）')
    parser.add_argument('--out', default=str(OUT_DIR), help='分类库输出目录')
    parser.add_argument('--limit', type=int, default=0, help='最多处理方案数（0=全部）')
    args = parser.parse_args()

    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)

    docx_files = sorted(glob.glob(os.path.join(args.scheme_dir, '**', '*.docx'), recursive=True))
    # 排除 Word 临时文件 ~$
    docx_files = [f for f in docx_files if not os.path.basename(f).startswith('~$')]
    if args.limit:
        docx_files = docx_files[:args.limit]

    print(f"扫描到 {len(docx_files)} 个方案 docx，提取图片...")
    total = 0
    for f in docx_files:
        cat = classify(f)
        cat_dir = out_root / cat
        cat_dir.mkdir(parents=True, exist_ok=True)
        saved = extract_docx_images(f, cat_dir)
        if saved:
            total += len(saved)
            print(f"  [{cat}] {Path(f).name[:40]}: {len(saved)} 张")
    print(f"\n完成: 共提取 {total} 张图片 → {out_root}")

    # 生成统计
    stat = {}
    for d in out_root.iterdir():
        if d.is_dir():
            n = len(list(d.glob('*.*')))
            if n:
                stat[d.name] = n
    print("分类统计:", stat)


if __name__ == '__main__':
    main()
