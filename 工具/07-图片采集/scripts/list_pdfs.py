"""
07-图片采集 — 列出资料库可用 PDF 图集
扫描 PDF_ROOTS 下的全部 PDF，显示序号、路径、页数、目录条目数。
帮助使用者选择要从中提取图片的图集。

用法：
    py scripts/list_pdfs.py [--keyword 关键词] [--with-toc]
"""
import sys
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.resolve()))
from _paths import PDF_ROOTS, PDF_ALLOWLIST


def find_pdfs():
    found = []
    for root in PDF_ROOTS:
        if not root.exists():
            print(f"[警告] 资料库目录不存在: {root}")
            continue
        for pdf in sorted(root.rglob("*.pdf")):
            if PDF_ALLOWLIST and str(pdf.relative_to(root)) not in PDF_ALLOWLIST:
                continue
            found.append(pdf)
    return found


def main():
    parser = argparse.ArgumentParser(description="列出资料库可用 PDF")
    parser.add_argument("--keyword", help="仅显示文件名含关键词的")
    parser.add_argument("--with-toc", action="store_true", help="额外显示目录条目数")
    parser.add_argument("--limit", type=int, default=0, help="最多显示数量(0=全部)")
    args = parser.parse_args()

    pdfs = find_pdfs()
    if args.keyword:
        pdfs = [p for p in pdfs if args.keyword.lower() in p.name.lower()]

    print(f"资料库: {[str(r) for r in PDF_ROOTS]}")
    print(f"共找到 {len(pdfs)} 个 PDF")
    print("-" * 70)

    try:
        import fitz
    except ImportError:
        print("错误: 未安装 PyMuPDF (fitz)。请 pip install pymupdf")
        return

    n = args.limit or len(pdfs)
    for i, pdf in enumerate(pdfs[:n], 1):
        try:
            doc = fitz.open(str(pdf))
            pages = doc.page_count
            toc_n = len(doc.get_toc())
            doc.close()
            toc_tag = f" [目录{toc_n}条]" if args.with_toc else ""
            has_toc = "【T】" if toc_n > 0 else "    "
            print(f"{i:>2}. {has_toc} {pdf}  ({pages}页){toc_tag}")
        except Exception as e:
            print(f"{i:>2}. [读取失败] {pdf}  ({e})")


if __name__ == "__main__":
    main()
