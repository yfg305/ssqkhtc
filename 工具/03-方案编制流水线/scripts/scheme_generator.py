#!/usr/bin/env python3
"""
scheme_generator.py — 通用方案生成引擎（v2.3，数据驱动）

一个引擎吃所有方案模板，不再为每个方案写脚本：
- 模板 = references/方案模板/*.json（章节 + 内容要点 + 篇幅）
- 新方案类型 = 新增一个模板 JSON，不写代码

用法:
  py scripts/scheme_generator.py <full_project_data.json> --template 外墙脚手架 --out 方案.md
  py scripts/scheme_generator.py <full_project_data.json> --all        # 按危大判定生成全部所需方案
  py scripts/scheme_generator.py <full_project_data.json> --list       # 列出可用模板
"""
import os, sys, json, re, time, glob

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from content_generator import call_llm, build_context, SYSTEM_PROMPT

_SG_SCRIPT = os.path.dirname(os.path.abspath(__file__))
_SG_03 = os.path.dirname(_SG_SCRIPT)
_SG_TOOLS = os.path.dirname(_SG_03)
_SG_TECH = os.path.dirname(_SG_TOOLS)

TEMPLATE_DIR = os.path.join(_SG_03, 'references', '方案模板')
KNOWLEDGE_INDEX = os.path.join(_SG_TECH, '参考资料', '方案知识库', 'knowledge_index.json')

# 模板名/触发名 → 知识库分类
_KNOWLEDGE_CAT = {
    '脚手架': '脚手架', '施工组织': '施组', '深基坑': '深基坑', '高支模': '模板',
    '塔吊': '塔吊', '防水': '防水', '钢筋': '钢筋', '混凝土': '混凝土',
    '安全': '安全', '机电': '机电', '幕墙': '装饰装修', '装饰': '装饰装修',
}


def load_knowledge(idx_path=KNOWLEDGE_INDEX):
    """加载方案知识库索引（不存在返回 None）"""
    if not os.path.exists(idx_path):
        return None
    try:
        with open(idx_path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def retrieve_reference(category, chapter_title, knowledge, max_chars=1000):
    """从知识库同类方案检索参考文本（按章节关键词段落匹配，RAG）"""
    if not knowledge:
        return ''
    candidates = [s for s in knowledge.get('schemes', []) if s.get('category') == category]
    if not candidates:
        return ''
    candidates.sort(key=lambda s: -s.get('chars', 0))
    # 章节标题关键词（去章节号/通用词）
    title_kws = [w for w in re.findall(r'[\u4e00-\u9fa5]{2,5}', chapter_title)]
    stop = {'施工方案', '专项方案', '专项', '方案', '工程', '编制', '施工'}
    title_kws = [w for w in title_kws if w not in stop][:3]
    refs = []
    for cand in candidates[:2]:
        try:
            text = open(cand['path'], encoding='utf-8').read()
        except Exception:
            continue
        paras = re.split(r'\n+', text)
        hits = []
        for i, p in enumerate(paras):
            if len(p) < 30:
                continue
            if title_kws and any(kw in p for kw in title_kws):
                seg = ' '.join(paras[max(0, i - 1):i + 4])
                hits.append(seg)
        if hits:
            combined = '\n'.join(hits)[:max_chars]
            if len(combined) > 200:
                refs.append(f"【参考《{cand['name']}》】\n{combined}")
    return '\n\n'.join(refs)



def list_templates():
    """列出所有可用模板"""
    tpls = []
    for p in sorted(glob.glob(os.path.join(TEMPLATE_DIR, '*.json'))):
        try:
            t = json.load(open(p, encoding='utf-8'))
            tpls.append({'file': os.path.basename(p), 'name': t.get('name', ''),
                         'trigger': t.get('trigger', ''), 'chapters': len(t.get('chapters', []) or [])})
        except Exception:
            pass
    return tpls


def find_template(name_or_file):
    """按名称/触发名/文件名查找模板"""
    for p in glob.glob(os.path.join(TEMPLATE_DIR, '*.json')):
        t = json.load(open(p, encoding='utf-8'))
        if (name_or_file in t.get('name', '') or name_or_file in t.get('trigger', '')
                or name_or_file in os.path.basename(p)):
            return t
    return None


def generate(data, template, out_path, project_name='', use_knowledge=True):
    """按模板生成方案（use_knowledge=True 注入历史方案参考，RAG 增强）"""
    chapters = template.get('chapters', [])
    ctx = build_context(data)
    # 知识库（按模板类型关联分类）
    knowledge, kb_cat = None, ''
    if use_knowledge:
        for k, v in _KNOWLEDGE_CAT.items():
            if k in template.get('name', '') or k in template.get('trigger', ''):
                kb_cat = v
                break
        if kb_cat:
            knowledge = load_knowledge()
            if knowledge:
                n = sum(1 for s in knowledge['schemes'] if s.get('category') == kb_cat)
                print(f"📚 知识库增强: 参考分类【{kb_cat}】（{n} 个历史方案）")
    title = template.get('title', template.get('name', '方案'))
    if project_name:
        title = title.replace('{项目名称}', project_name)
    else:
        title = title.replace('{项目名称}', '')
        if title.startswith('施工组织设计'):
            title = data.get('project', {}).get('项目全称', '') + title if data.get('project', {}).get('项目全称') else title

    print(f"开始生成【{template.get('name')}】（{len(chapters)} 章，LLM 多通道）\n")
    results = []
    for idx, ch in enumerate(chapters, 1):
        ch_title = ch['title']
        points = ch.get('points', '')
        length = ch.get('length', '内容详实')
        user = f"""项目数据：
{ctx}

请编写章节【{ch_title}】。
内容要求：{points}
篇幅要求：{length}。正文用 Markdown（## 为章标题，### 为节标题），数据引用处标注【来源：登记表/图纸】。
本工程最高单体建筑高度60.3m，脚手架搭设高度超50m，属于超过一定规模危大工程，需专家论证。"""
        # RAG：检索同类历史方案对应章节作参考
        if knowledge:
            ref_text = retrieve_reference(kb_cat, ch_title, knowledge)
            if ref_text:
                user += f"""

【参考：以下为同类历史方案的对应章节（来自已审核真实方案），借鉴其结构/措辞/做法，但必须结合本项目数据重写，不得照抄】
{ref_text}
"""
        print(f"  [{idx}/{len(chapters)}] 生成 {ch_title} ...", end=' ', flush=True)
        content = call_llm(SYSTEM_PROMPT, user)
        if content:
            content = content.strip()
            if content.startswith('```'):
                content = re.sub(r'^```\w*\n?', '', content)
                content = re.sub(r'\n?```$', '', content)
            results.append((ch_title, content))
            print(f"✅ {len(content)} 字")
        else:
            print("❌ 失败")
        time.sleep(0.5)

    # 组装（保留模板头部）
    header = template.get('header', '')
    with open(out_path, 'w', encoding='utf-8') as f:
        if header:
            f.write(header + '\n\n')
        else:
            f.write(f"# {title}\n\n---\n\n")
        for ch_title, content in results:
            f.write(content + "\n\n---\n\n")
    total = sum(len(c) for _, c in results)
    print(f"\n✅ 方案已生成: {out_path}（{len(results)} 章，{total} 字，约 {total//500} 页）")
    return len(results), total


def generate_all(data, out_dir, project_name=''):
    """按危大判定（scheme_trigger）生成全部所需方案"""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from scheme_trigger import trigger_schemes
    # 需要先有 project_info.json（trigger 用），用 data 构造
    triggers = trigger_schemes(data)
    trigger_names = {t['scheme'] for t in triggers}
    # 总是生成施工组织设计
    trigger_names.add('施工组织设计')

    os.makedirs(out_dir, exist_ok=True)
    generated = []
    tpls = list_templates()
    for t in tpls:
        # 模板触发名匹配
        if t['trigger'] in trigger_names or t['name'] in trigger_names or '施工组织设计' in t['name']:
            template = find_template(t['file'].replace('.json', ''))
            if not template:
                continue
            safe_name = re.sub(r'[\\/:*?"<>|]', '_', template.get('name', '方案'))
            out_path = os.path.join(out_dir, safe_name + '.md')
            try:
                n, total = generate(data, template, out_path, project_name)
                generated.append((safe_name, n, total))
            except Exception as e:
                print(f"  ⚠️ {t['name']} 生成失败: {e}")
    return generated


def main():
    import argparse
    parser = argparse.ArgumentParser(description='通用方案生成引擎（模板驱动）')
    parser.add_argument('data', nargs='?', default='', help='full_project_data.json 路径（--list 可省略）')
    parser.add_argument('--template', default='', help='方案模板名/触发名（如 外墙脚手架、施工组织设计）')
    parser.add_argument('--all', action='store_true', help='按危大判定生成全部所需方案')
    parser.add_argument('--list', action='store_true', help='列出可用模板')
    parser.add_argument('--out', default='', help='输出方案路径（--template 时用）')
    parser.add_argument('--out-dir', default='', help='输出目录（--all 时用）')
    parser.add_argument('--project', default='', help='项目名称')
    args = parser.parse_args()

    if args.list:
        print('可用方案模板:')
        for t in list_templates():
            print('  %-24s %s (触发: %s, %d 章)' % (t['file'], t['name'], t['trigger'] or '手动', t['chapters']))
        return

    if not args.data:
        parser.print_help()
        sys.exit(1)

    data = json.load(open(args.data, encoding='utf-8'))

    if args.all:
        out_dir = args.out_dir or os.path.join(os.path.dirname(args.data), '_方案编制')
        generated = generate_all(data, out_dir, args.project)
        print(f"\n{'='*60}\n共生成 {len(generated)} 个方案:")
        for name, n, total in generated:
            print(f"  ✅ {name}（{n} 章，{total} 字）")
        return

    if not args.template:
        print('请指定 --template 或 --all 或 --list')
        sys.exit(1)

    template = find_template(args.template)
    if not template:
        print(f"未找到模板: {args.template}，可用:")
        for t in list_templates():
            print('  %-24s %s' % (t['file'], t['name']))
        sys.exit(1)

    out = args.out or os.path.join(os.path.dirname(args.data), '_方案编制',
                                   re.sub(r'[\\/:*?"<>|]', '_', template.get('name', '方案')) + '.md')
    generate(data, template, out, args.project)


if __name__ == '__main__':
    main()
