#!/usr/bin/env python3
"""
llm_review.py — 解析成果智能会审（v2.3，专业模板驱动）

基于 01 解析的结构化数据做图纸会审：
1. 按图纸名识别专业 → 加载对应会审模板（references/会审模板/*.json）
2. LLM 按模板检查项分析解析内容，输出风险分级问题
3. 输出规范表格（Markdown 表 + 可选 Excel）

用法:
  py scripts/llm_review.py <解析成果目录或_data.json> [--out 会审问题清单.md]
"""
import os, sys, json, re, glob, argparse
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
TOOL_DIR = SCRIPT_DIR.parent
TECH_DIR = TOOL_DIR.parent.parent
TPL_DIR = TOOL_DIR / "references" / "会审模板"

# 复用 LLM 多通道（agnes 主）
_03_SCRIPTS = TECH_DIR / "工具" / "03-方案编制流水线" / "scripts"
sys.path.insert(0, str(_03_SCRIPTS))
from content_generator import call_llm

RISK_KEYWORDS = {
    '重大风险': ['违规', '疏散', '耐火', '抗震', '荷载', '结构安全', '消防', '强条', '不满足', '超限', '严重'],
    '一般冲突': ['矛盾', '不一致', '冲突', '缺失', '不全', '不合理', '疑似'],
    '文字笔误': ['笔误', '错字', '编号错误', '版本'],
}


def classify_risk(text):
    for level, kws in RISK_KEYWORDS.items():
        if any(k in text for k in kws):
            return level
    return '一般冲突'


def load_templates():
    """加载全部会审模板"""
    tpls = []
    for p in sorted(TPL_DIR.glob('*.json')):
        try:
            t = json.load(open(p, encoding='utf-8'))
            tpls.append(t)
        except Exception:
            continue
    return tpls


def match_template(paper_name, tpls):
    """按图纸名关键词匹配专业模板"""
    for t in tpls:
        if any(k in paper_name for k in t.get('keywords', [])):
            return t
    # 回退通用模板
    for t in tpls:
        if t.get('name') == '通用专业':
            return t
    return tpls[0] if tpls else None


def load_parse_results(input_path):
    if os.path.isdir(input_path):
        files = sorted(glob.glob(os.path.join(input_path, '*_data.json')))
        if not files:
            files = sorted(glob.glob(os.path.join(input_path, 'project_data.json')))
    elif os.path.isfile(input_path):
        files = [input_path]
    else:
        return []
    results = []
    for f in files:
        try:
            data = json.load(open(f, encoding='utf-8'))
            texts = [t.get('text', '') for t in data.get('texts', []) if isinstance(t, dict) and t.get('text')]
            materials = data.get('materials', [])
            tb = data.get('title_block', {})
            results.append({
                'name': os.path.basename(f).replace('_data.json', ''),
                'texts': texts, 'materials': materials, 'title_block': tb,
            })
        except Exception:
            continue
    return results


def review_one(doc, checks, cfg=None):
    """LLM 按模板检查项会审单份解析成果"""
    sample = doc['texts'][:300]
    joined = '\n'.join(sample)
    if len(joined) > 6000:
        joined = joined[:6000]
    materials_txt = '；'.join(f"{m.get('code','')}{m.get('name','')}{m.get('spec','')}"
                              for m in doc['materials'][:50])
    tb = '；'.join(f"{k}:{v}" for k, v in doc['title_block'].items() if k != 'source' and v)

    issues = []
    for chk in checks:
        user = f"""以下是图纸「{doc['name']}」解析出的结构化内容：

【设计说明/文本】
{joined}

【材料做法表】
{materials_txt}

【标题栏】
{tb}

请针对「{chk['name']}」进行图纸会审检查：{chk['question']}
如发现问题，逐条列出：问题内容 + 依据 + 修改建议，并判断严重程度（严重/一般/轻微）。
如无问题，只回答：无问题。"""
        ans = call_llm("你是资深图纸会审工程师，基于图纸解析数据审查，严谨客观。", user)
        if not ans or '无问题' in ans or '没有问题' in ans:
            continue
        for seg in re.split(r'\n(?=\d+[.、]|[-\*])', ans):
            seg = seg.strip()
            if len(seg) < 15 or '无问题' in seg:
                continue
            # 提取修改建议（如有"建议"/"应"后内容）
            suggest = ''
            m = re.search(r'(建议[：:].*|应[^，。；]{0,20})', seg)
            if m:
                suggest = m.group(0)[:60]
            issues.append({
                'check': chk['name'], 'risk': classify_risk(seg),
                'detail': seg[:250], 'suggest': suggest,
            })
    return issues


def build_markdown_table(all_issues):
    """按规范会审表格式输出 Markdown 表格"""
    lines = ['# 图纸会审问题清单（智能会审）', '']
    lines.append(f"> 共 {len(all_issues)} 项问题 | 风险分级：重大/一般/笔误")
    lines.append('')
    lines.append('| 序号 | 图号 | 图纸名称 | 专业 | 问题位置 | 问题内容 | 风险等级 | 修改建议 |')
    lines.append('|:---:|:---:|------|:---:|------|------|:---:|------|')
    for i, it in enumerate(all_issues, 1):
        paper = it['paper']
        lines.append(f"| {i} | - | {paper[:30]} | {it.get('tpl','通用')} | 见内容 | {it['detail'][:60]} | {it['risk']} | {it.get('suggest','')[:40]} |")
    lines.append('')
    # 风险汇总
    from collections import Counter
    stat = Counter(it['risk'] for it in all_issues)
    lines.append('## 风险汇总')
    lines.append(f"- 重大风险：{stat.get('重大风险', 0)} 项")
    lines.append(f"- 一般冲突：{stat.get('一般冲突', 0)} 项")
    lines.append(f"- 文字笔误：{stat.get('文字笔误', 0)} 项")
    lines.append('')
    # 明细
    for i, it in enumerate(all_issues, 1):
        lines.append(f"### {i}. 【{it['risk']}】{it['paper'][:35]} - {it['check']}")
        lines.append(f"问题：{it['detail']}")
        if it.get('suggest'):
            lines.append(f"建议：{it['suggest']}")
        lines.append('')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(description='04-图纸会审 解析成果智能会审（专业模板驱动）')
    parser.add_argument('input', help='解析成果目录 或 *_data.json')
    parser.add_argument('--out', default='', help='输出会审问题清单路径（md）')
    args = parser.parse_args()

    docs = load_parse_results(args.input)
    if not docs:
        print(f"⚠️ 未找到解析成果: {args.input}")
        sys.exit(1)
    tpls = load_templates()
    print(f"📄 {len(docs)} 份解析成果 | {len(tpls)} 个专业模板\n")

    all_issues = []
    for doc in docs:
        tpl = match_template(doc['name'], tpls)
        checks = tpl.get('checks', []) if tpl else []
        print(f"  会审: {doc['name'][:40]}（{tpl['name'] if tpl else '通用'}，{len(checks)}项）...", end=' ')
        issues = review_one(doc, checks)
        for it in issues:
            it['paper'] = doc['name']
            it['tpl'] = tpl['name'] if tpl else '通用'
        print(f"{len(issues)} 项")
        all_issues.extend(issues)

    content = build_markdown_table(all_issues)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(content, encoding='utf-8')
        print(f"\n✅ 会审问题清单: {args.out}")
    else:
        print(content)


if __name__ == '__main__':
    main()
