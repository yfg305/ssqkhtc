"""
细部做法图解 - PDF全页渲染工具

将14册PDF所有页面渲染为高清PNG图片，按分册存放。
用于后续方案编制时截图插入Word文档。

输出：detail_images/{分册简称}/{页码}.png
"""
import os, re, sys, time
from pathlib import Path
import fitz  # PyMuPDF

SCRIPT_DIR = Path(__file__).parent.resolve()
SKILL_DIR = SCRIPT_DIR.parent
TECH_DIR = SKILL_DIR.parent.parent  # 技术部根目录
PDF_DIR = TECH_DIR / "参考资料" / "细部做法工艺图解"
IMG_DIR = SKILL_DIR / "detail_images"

DPI = 150  # 150dpi适合文档内嵌，约1200x1700px/页，质量清晰且文件适中


def get_book_short(pdf_name):
    """从文件名提取简短的分册名"""
    name = pdf_name.stem
    # 去掉开头的编号
    name = re.sub(r'^\d+[、，,\s]+', '', name)
    # 提取核心名称（去掉出版社、年份等）
    name = re.sub(r'\d{4}年.*', '', name)
    name = re.sub(r'（.*）', '', name)
    name = re.sub(r'\(.*\)', '', name)
    name = name.strip()
    return name


def render_book(pdf_path):
    """渲染单册PDF的所有页面"""
    book_short = get_book_short(pdf_path)
    out_dir = IMG_DIR / book_short
    out_dir.mkdir(parents=True, exist_ok=True)
    
    # 检查是否已渲染
    existing = list(out_dir.glob("*.png"))
    if existing:
        print(f"  已有 {len(existing)} 页图片，跳过")
        return True
    
    doc = fitz.open(pdf_path)
    total = doc.page_count
    
    print(f"  渲染 {total} 页...", end=' ', flush=True)
    t0 = time.time()
    
    for i in range(total):
        page = doc[i]
        pix = page.get_pixmap(dpi=DPI)
        pix.save(str(out_dir / f"{i+1:04d}.png"))
        
        if (i + 1) % 50 == 0:
            print(f"{i+1}...", end=' ', flush=True)
    
    doc.close()
    elapsed = time.time() - t0
    print(f"完成 ({elapsed:.0f}s, {total/elapsed:.0f}页/秒)")
    return True


def main():
    import argparse
    parser = argparse.ArgumentParser(description='细部做法图解 - PDF全页渲染')
    parser.add_argument('--single', type=str, help='只处理指定编号')
    parser.add_argument('--all', action='store_true', help='全部重新渲染')
    parser.add_argument('--dpi', type=int, default=150, help='渲染DPI (默认150)')
    parser.add_argument('--force', action='store_true', help='跳过确认')
    args = parser.parse_args()
    
    if args.dpi:
        global DPI
        DPI = args.dpi
    
    print("=" * 60)
    print(f"细部做法图解 - PDF全页渲染 (DPI={DPI})")
    print("=" * 60)
    
    pdf_files = sorted(PDF_DIR.glob("*.pdf"))
    if args.single:
        pdf_files = [f for f in pdf_files if f.name.startswith(args.single)]
    
    # 先计算总页数
    total_pages = 0
    for pdf_path in pdf_files:
        doc = fitz.open(pdf_path)
        total_pages += doc.page_count
        doc.close()
    
    print(f"待渲染: {len(pdf_files)} 册, 约 {total_pages} 页")
    if total_pages > 500 and not args.all and not args.single and not args.force:
        print("⚠ 大量页面渲染可能需要较长时间和磁盘空间")
        print("  建议: 用 --single 编号 逐册渲染, 或 --dpi 100 降低分辨率")
        print("  或用 --force 跳过确认")
        return
    
    print()
    for pdf_path in pdf_files:
        book_short = get_book_short(pdf_path)
        print(f"  [{pdf_path.name[:2]}] {book_short}")
        render_book(pdf_path)
    
    # 统计
    total_files = len(list(IMG_DIR.glob("**/*.png")))
    total_size = sum(f.stat().st_size for f in IMG_DIR.glob("**/*.png")) / 1024 / 1024
    print(f"\n{'='*60}")
    print(f"渲染完成！共 {total_files} 张图片, {total_size:.0f} MB")


if __name__ == "__main__":
    main()
