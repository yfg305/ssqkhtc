#!/usr/bin/env python3
"""
extract_scheme_text.py — 历史方案全文知识库构建（v2.3）

把 F 盘技术知识体系/项目工具台的方案 docx 全文提取为文本，
按类型存入 技术部/参考资料/方案知识库/，作为方案生成的参考知识库（RAG）。

用法:
  py scripts/extract_scheme_text.py <方案docx目录> [--out 知识库目录]
"""
import os, sys, re, json, glob, argparse
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
TOOL_DIR = SCRIPT_DIR.parent
TECH_DIR = TOOL_DIR.parent.parent
OUT_DIR = TECH_DIR / "参考资料" / "方案知识库"

# 与 extract_scheme_images 同源的类型规则
TYPE_RULES = [
    ('防水', ['防水', '止水']),
    ('桩基', ['桩', '管桩', 'PHC', '基坑挖土']),
    ('钢筋', ['钢筋']),
    ('模板', ['模板', '铝模', '支撑架']),
    ('脚手架', ['脚手架', '外架', '爬架', '落地式', '悬挑式']),
    ('混凝土', ['混凝土']),
    ('深基坑', ['基坑', '支护', '土方', '暗挖', '顶管']),
    ('塔吊', ['塔吊', '塔机', '起重吊装', '盾构']),
    ('安全', ['安全', '消防', '文明', '应急']),
    ('绿色', ['绿色', '环保', '节能']),
    ('装饰装修', ['装饰', '装修', '幕墙', '门窗']),
    ('机电', ['机电', '电气', '给排水', '暖通', '通风', '空调']),
    ('砌体', ['砌体', '砌筑']),
    ('施组', ['施工组织', '施组', '总施组']),
    ('其他', []),
]


def classify(path):
    text = str(path)
    for cat, kws in TYPE_RULES:
        if any(k in text for k in kws):
            return cat
    return '其他'


def extract_docx_text(docx_path):
    """提取 docx 全文，返回 (标题, 段落列表)"""
    try:
        import docx
    except ImportError:
        return None, []
    try:
        d = docx.Document(str(docx_path))
        paras = [p.text.strip() for p in d.paragraphs if p.text and p.text.strip()]
        # 表格文本
        for table in d.tables[:20]:
            for row in table.rows[:50]:
                cells = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
                if cells:
                    paras.append(' | '.join(cells))
        return Path(docx_path).stem, paras
    except Exception:
        return None, []


def main():
    parser = argparse.ArgumentParser(description='历史方案全文知识库构建')
    parser.add_argument('scheme_dir', help='方案 docx 目录（递归扫描）')
    parser.add_argument('--out', default=str(OUT_DIR), help='知识库输出目录')
    parser.add_argument('--max-chars', type=int, default=150000, help='每个方案最大保留字数')
    args = parser.parse_args()

    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)

    docx_files = sorted(glob.glob(os.path.join(args.scheme_dir, '**', '*.docx'), recursive=True))
    docx_files = [f for f in docx_files if not os.path.basename(f).startswith('~$')]
    print(f"扫描到 {len(docx_files)} 个方案 docx，提取全文...")

    index = {'version': '1.0', 'base': str(out_root), 'schemes': []}
    total_chars = 0
    for f in docx_files:
        cat = classify(f)
        stem, paras = extract_docx_text(f)
        if not paras:
            continue
        text = '\n'.join(paras)
        if len(text) < 500:  # 太短跳过
            continue
        text = text[:args.max_chars]
        cat_dir = out_root / cat
        cat_dir.mkdir(parents=True, exist_ok=True)
        # 安全文件名
        safe = re.sub(r'[\\/:*?"<>|]', '_', stem)[:60]
        out_path = cat_dir / f"{safe}.md"
        with open(out_path, 'w', encoding='utf-8') as wf:
            wf.write(f"# {stem}\n\n> 来源: {f}\n\n")
            wf.write(text)
        total_chars += len(text)
        index['schemes'].append({
            'name': stem, 'category': cat, 'path': str(out_path),
            'chars': len(text),
        })
        if len(index['schemes']) % 50 == 0:
            print(f"  已处理 {len(index['schemes'])} 个...")

    # 保存索引
    index_path = out_root / 'knowledge_index.json'
    json.dump(index, open(index_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print(f"\n完成: {len(index['schemes'])} 个方案入库，共 {total_chars//10000} 万字")
    print(f"索引: {index_path}")

    # 分类统计
    from collections import Counter
    stat = Counter(s['category'] for s in index['schemes'])
    print("分类:", dict(stat))


if __name__ == '__main__':
    main()
