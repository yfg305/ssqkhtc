"""
07-图片采集 — 从 PDF 提取页面为图片，存入 参考资料 分类目录
适用：规范图集、细部做法图解等。渲染指定页/范围为清晰图片，按要求存放到分类。

用法：
    # 提取单页
    py scripts/extract.py --pdf "<图集PDF路径>" --pages 43 --category 基础工程
    # 提取范围
    py scripts/extract.py --pdf "<路径>" --pages 45-47 --category 混凝土工程 --name 混凝土浇筑
    # 提取多组页（逗号分隔）
    py scripts/extract.py --pdf "path" --pages "10,15,20-22" --category 钢筋工程

输出：技术部/参考资料/{分类}/{名称}_{页码}.png
      （未指定 --name 时用图集文件名 + 页码）
"""
import sys
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.resolve()))
from _paths import REF_DIR, RENDER_DPI, OUTPUT_FORMAT, CATEGORY_HINTS


def parse_pages(spec):
    """'10'/'5-8'/'10,15,20-22' -> [10] / [5,6,7,8] / 展开列表"""
    pages = []
    for part in str(spec).replace(" ", "").split(","):
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            pages.extend(range(int(a), int(b) + 1))
        else:
            pages.append(int(part))
    return sorted(set(pages))


def ensure_category(category):
    """返回分类目录，不存在则创建"""
    if not category:
        return REF_DIR
    cat_dir = REF_DIR / category
    cat_dir.mkdir(parents=True, exist_ok=True)
    return cat_dir


def render_and_save(pdf_path, pages, category, name, dpi):
    import fitz
    doc = fitz.open(str(pdf_path))
    max_pages = doc.page_count
    cat_dir = ensure_category(category)
    base = name or Path(pdf_path).stem
    # 清理文件名非法字符
    import re
    base = re.sub(r'[\\/:*?"<>|]', "_", base)
    saved = []

    for pno in pages:
        if pno < 1 or pno > max_pages:
            print(f"  [跳过] 第{pno}页超出范围(1-{max_pages})")
            continue
        page = doc[pno - 1]
        mat = fitz.Matrix(dpi / 72, dpi / 72)
        pix = page.get_pixmap(matrix=mat)
        out = cat_dir / f"{base}_p{pno:03d}.{OUTPUT_FORMAT}"
        pix.save(str(out))
        saved.append(out)
        print(f"  ✓ 已保存: {out}  ({pix.width}x{pix.height})")

    doc.close()
    return saved


def main():
    parser = argparse.ArgumentParser(description="07-图片采集 - PDF页面提取")
    parser.add_argument("--pdf", required=True, help="PDF图集路径")
    parser.add_argument("--pages", required=True, help="页码: 10 / 5-8 / 10,15,20-22")
    parser.add_argument("--category", help="目标分类目录(存到参考资料/{分类}/)，不指定则存根目录")
    parser.add_argument("--name", help="图片文件名前缀(默认用图集文件名)")
    parser.add_argument("--dpi", type=int, default=RENDER_DPI, help=f"渲染清晰度(默认{RENDER_DPI})")
    args = parser.parse_args()

    pdf = Path(args.pdf)
    if not pdf.exists():
        print(f"[错误] PDF 不存在: {pdf}")
        sys.exit(1)

    pages = parse_pages(args.pages)
    if not pages:
        print("[错误] 页码范围无效")
        sys.exit(1)

    print(f"PDF: {pdf}")
    print(f"页码范围: {pages}")
    print(f"目标分类: {args.category or '(参考资料根目录)'}")

    if args.category and args.category in CATEGORY_HINTS:
        print(f"分类【{args.category}】相关关键词参考: {CATEGORY_HINTS[args.category]}")

    saved = render_and_save(pdf, pages, args.category, args.name, args.dpi)
    print(f"\n提取完成: {len(saved)} 张 → {ensure_category(args.category)}")

    if saved:
        print("\n提示: 图片已入库，请运行 06 索引导入:")
        print("  py ../06-智能配图/scripts/build_index.py --rebuild")


if __name__ == "__main__":
    main()
