"""
06-智能配图 — 方案配图引擎
扫描方案 Word(.docx)，提取【插入图片：关键词】占位符，
在 技术部/参考资料/ 图片库中按关键词匹配图片，插入到占位符位置。
输出配图版 Word。

用法：
    py scripts/配图引擎.py <方案.docx> [--out 输出配图版.docx] [--index 索引路径]
    # 默认输出 {方案名}_配图版.docx 到同一目录; 索引默认读 image_index.json

处理逻辑：
    1. 逐段扫描，找到含【插入图片：关键词】的段落
    2. 从段落中移除占位符文字（保留其它文字）
    3. 在段落后插入图片段（inline 图片 + 图注）
    4. 匹配不到 → 保留【图片待定：关键词】标记（不AI生图、不编造）

维护：建人格（06 工具主操）
"""
import re
import sys
import os
import json
import argparse
from pathlib import Path

import docx
from docx.shared import Inches, Pt, RGBColor

# ---------- 路径自动推导 ----------
SCRIPT_DIR = Path(__file__).parent.resolve()
SKILL_DIR = SCRIPT_DIR.parent                  # 06-智能配图
TECH_DIR = SKILL_DIR.parent.parent             # 技术部根目录
INDEX_PATH = SKILL_DIR / "image_index.json"     # 图片索引
DIAGRAM_DIR = SKILL_DIR / "diagrams"             # [v2.5] 示意图库（make_diagram.py 产出）

PLACEHOLDER_RE = re.compile(r"【插入图片[:：]?\s*([^】]*)】")
STOP_WORDS = {"插入", "图片", "参考", "来源", "根据", "项目", "实际", "情况",
              "绘制", "节点", "详图", "大样", "示意", "工艺", "施工", "图"}
IMAGE_WIDTH_INCHES = 5.5

# [v2.4] 匹配打分升级：同义词归一 + IDF 降权 + 字段权重 + 平分裁决（见 match_core.py）
import match_core


def synonyms_terms(text):
    """取文本里的同义词标准词（synonyms.py 的 canonical_hits）；表缺失时返回空表"""
    try:
        return match_core.canonical_hits(text)
    except Exception:
        return []


def load_index(path):
    p = Path(path)
    if not p.exists():
        print(f"[警告] 图片索引不存在: {path}")
        print("        请先运行: py scripts/build_index.py")
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def extract_keywords(text):
    """从占位符文字提取匹配关键词。例：'施工总平面布置图' -> ['施工总平面','布置图']

    [v2.4] 额外带上同义词标准词（如「盘扣支架」→「盘扣式脚手架」），
    让不同叫法能在同一词面上比较。
    """
    text = text.strip()
    # 显式'关键词：'标注优先
    m = re.search(r"关键词[：:]\s*(.+)", text)
    if m:
        kw = [k.strip() for k in re.split(r"[、,，/]", m.group(1)) if k.strip()]
        for canon in synonyms_terms(text):
            if canon not in kw:
                kw.append(canon)
        return kw
    # 去除杂质
    text = re.sub(r"来源[：:]\S+", "", text)
    text = re.sub(r"参考[：:]\S+", "", text)
    text = re.sub(r"插入图片", "", text)
    words = re.findall(r"[\u4e00-\u9fff]{2,5}", text)
    seen, kw = set(), []
    for w in words:
        if w not in STOP_WORDS and w not in seen:
            seen.add(w)
            kw.append(w)
    for canon in synonyms_terms(text):
        if canon not in seen:
            seen.add(canon)
            kw.append(canon)
    return kw[:6]


def match_image(keywords, index, verify=False):
    """按关键词在图片索引中匹配，返回 {category,filename,path} 或 None

    [v2.4] 打分交给 match_core：同义词归一 + 字段权重 + IDF 降权 + 平分裁决。
    旧实现是纯子串计数（score=命中的关键词个数），无权重、无平分处理。
    """
    if not index or not index.get("images") or not keywords:
        return None
    ctx = match_core.build_context(index)
    img = match_core.match_image(keywords, index, ctx=ctx, verify=verify)
    if img is None:
        return None
    # 命中位置与得分明细挂在返回值上，便于配图报告里说清楚"为什么选这张"
    if isinstance(img, dict):
        img.setdefault("_match_keywords", keywords)
    return img


def match_image_llm(placeholder_text, index, verify=True):
    """[v2.3] LLM 语义匹配：理解占位符 → 从图库分类中选最相关（历史方案图片库）
    分类聚合摘要 → LLM 选类 → 类内：文件名关键词优先 → VLM 确认遍历（防错图）
    """
    if not index or not index.get("images"):
        return None
    # 分类聚合（按 category 末级）
    cats = {}
    for img in index["images"]:
        cat = (img.get('category') or '根目录').split('/')[-1]
        cats.setdefault(cat, []).append(img)
    summary_lines = []
    for cat, imgs in cats.items():
        names = sorted({os.path.basename(i['path']).split('_img')[0] for i in imgs})[:2]
        summary_lines.append(f"- {cat}类: {len(imgs)}张 (来源: {'、'.join(names)})")
    summary = '\n'.join(summary_lines)

    sys.path.insert(0, os.path.join(SCRIPT_DIR, '..', '..', '03-方案编制流水线', 'scripts'))
    try:
        from content_generator import call_llm
    except Exception:
        return None
    prompt = f"""你是工程配图专家。方案中有配图需求【{placeholder_text}】。
以下图片库分类：
{summary}

请判断该需求最可能属于哪个分类（输出分类名），若都不合适输出"无"。
只输出分类名。"""
    ans = call_llm("你是工程配图专家，只输出分类名。", prompt)
    if not ans:
        return None
    target_cat = None
    for cat in cats:
        if cat in ans:
            target_cat = cat
            break
    if not target_cat:
        return None
    pool = cats[target_cat]
    kws = extract_keywords(placeholder_text)
    # 1. 文件名含关键词的优先（方案名/文件名带节点词）
    for img in pool:
        if any(kw and kw in img.get('filename', '') for kw in kws):
            return img
    # 2. VLM 确认遍历（类内前 8 张，第一张通过的返回）——防选错图
    if verify:
        try:
            from network_image import vlm_verify_ex
            confirmed = 0
            for img in pool[:8]:
                status, desc = vlm_verify_ex(placeholder_text, img['path'])
                mark = {'pass': '✅', 'reject': '❌', 'unknown': '❔'}[status]
                print(f"    VLM确认[{img['filename'][:30]}]: {mark} {desc[:30]}")
                if status == 'pass':
                    return img
                if status == 'reject':
                    confirmed += 1
            # [v2.4] 一张都没确认通过：宁可留待定，也不拿“同分类第一张”凑数
            # （旧版这里 return pool[0]，实测把【悬挑架搭设】错配成盘扣架图）
            if confirmed < len(pool[:8]):
                print("    ⚠️ VLM 无法确认（通道不可用），本处留【图片待定】")
            else:
                print("    ✗ 类内图片经 VLM 全部否决，留【图片待定】")
            return None
        except Exception as e:
            print(f"    ⚠️ VLM 确认异常（{type(e).__name__}），本处留【图片待定】")
            return None
    return pool[0] if pool else None


def _strip_placeholder_runs(paragraph):
    """从段落文本中移除【插入图片：...】占位符，保留其它文字"""
    full = paragraph.text
    new_text = PLACEHOLDER_RE.sub("", full).strip()
    if new_text == full:
        return
    # 重建段落：清空原run，重建文字
    for run in list(paragraph.runs):
        run._r.getparent().remove(run._r)
    paragraph.add_run(new_text)


def process_docx(docx_path, out_path, index, use_spec=False, use_web=False, verify_match=False,
                 use_diagram=False, include_demo_diagrams=False, no_llm=False, no_qa_report=False):
    """处理方案 docx：占位符 → 图库 → 图集(大模型) → 网络搜索(VLM确认) → 示意图
    use_spec=True: 图库无匹配则图集按需提取
    use_web=True: 图集也无则网络搜索（多引擎+VLM确认）
    默认同时输出一份配图 QA 报告（Markdown），供 05 审核抽查；no_qa_report=True 关掉
    """
    doc = docx.Document(str(docx_path))
    placeholders = [(p, m.group(1).strip())
                    for p in doc.paragraphs
                    for m in [PLACEHOLDER_RE.search(p.text)] if m]

    if use_spec:
        sys.path.insert(0, str(SCRIPT_DIR))
        from find_spec_image import find_spec_page, extract_spec_page_image, load_ref_index
        ref_index = load_ref_index()
    if use_web:
        sys.path.insert(0, str(SCRIPT_DIR))
        from network_image import find_network_image
    diagram_index = None
    if use_diagram:
        sys.path.insert(0, str(SCRIPT_DIR))
        import diagram_lib
        diagram_index = diagram_lib.load_diagram_index(DIAGRAM_DIR, include_demo=include_demo_diagrams)
        print(f"    示意图库：{len(diagram_index['images'])} 张（{'含' if include_demo_diagrams else '不含'}示例）")

    matched, report = 0, []
    records = []
    for para, ph_text in placeholders:
        keywords = extract_keywords(ph_text)
        img = match_image(keywords, index, verify=verify_match) if keywords else None
        img_source = '库'

        # 通道1b：精确匹配无 → LLM 语义匹配（历史方案图片库分类）
        # 注：这一步每个未命中占位符都会调一次大模型，网络不通时会逐个超时，
        #     整份方案可能卡几十分钟 → 用 --no-llm 关掉
        if not img and not no_llm and index and index.get('images'):
            img = match_image_llm(ph_text, index)
            if img:
                img_source = '库(LLM语义匹配)'

        # 通道2：图库无匹配 → 图集按需提取（大模型定位页码 + VLM 确认）

        # 通道2：图库无匹配 → 图集按需提取（大模型定位页码 + VLM 确认）
        if not img and use_spec:
            loc = find_spec_page(ph_text, ref_index) if ref_index else None
            if loc:
                spec_img = extract_spec_page_image(loc.get('pdf'), loc.get('page', 1), keyword=ph_text, verify=True)
                if spec_img and os.path.exists(spec_img):
                    img = {'category': '图集提取', 'filename': os.path.basename(spec_img),
                           'name': loc.get('book', '图集'), 'path': spec_img}
                    img_source = f"图集《{loc.get('book', '')[:20]}》p{loc.get('page')}"

        # 通道3：图集也无 → 网络搜索（多引擎+VLM确认）
        if not img and use_web:
            web_img = find_network_image(ph_text)
            if web_img:
                img = {'category': '网络搜索', 'filename': os.path.basename(web_img),
                       'name': ph_text, 'path': web_img}
                img_source = '网络搜索(VLM确认)'

        # 通道4：以上都无 → 已生成的示意图兜底（v2.5）
        # 位置放在最后：实拍图 > 图集扫描页 > 网络确认图 > 示意图，不能用示意图顶掉实拍
        if not img and use_diagram:
            dimg = match_image(keywords, diagram_index, verify=False) if diagram_index else None
            if dimg:
                img = dimg
                img_source = '示意图(非实拍)'

        if img:
            # 移除占位符文字
            _strip_placeholder_runs(para)
            # 在段落后插图片段
            from docx.oxml.ns import qn
            new_p = doc.add_paragraph()
            para._p.addnext(new_p._p)          # 移到占位符段之后
            new_p.add_run().add_picture(img["path"], width=Inches(IMAGE_WIDTH_INCHES))
            # 图注段（图注放在图片段后）
            cap_p = doc.add_paragraph()
            cap_p.alignment = 1                 # 居中
            # 图注用占位符原文（不用扩写后的关键词表，避免把同义词表泄露到方案里）
            cap = f"图：{ph_text}"
            if img.get("schematic"):
                # 示意图必须自报身份，不冒充现场照片（红线）
                # v2.5.1：依据里的内层括号转逗号，避免图注出现「（…（…））」双层括号
                _src = (img.get("source") or "待补")[:40]
                _src = _src.replace("（", "，").replace("）", "")
                cap += f"（示意图，非实拍；依据：{_src}）"
            cr = cap_p.add_run(cap)
            cr.font.size = Pt(9)
            cr.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
            new_p._p.addnext(cap_p._p)          # 图注在图片后
            matched += 1
            _score = img.get("_score")
            _detail = img.get("_detail") or []
            _why = " + ".join(f"{t}@{f}({s})" for t, f, s in _detail) if _detail else ""
            report.append(f"  ✓ [{img['category'] or '根目录'}] {img['filename']}  <- {ph_text} "
                          f"(来源:{img_source}, 得分:{_score}, 命中:{_why})")
            records.append({"idx": len(records) + 1, "ph": ph_text, "status": "已配",
                            "source": img_source, "category": img['category'] or '根目录',
                            "filename": img['filename'], "score": _score, "why": _why,
                            "caption": cap, "schematic": bool(img.get("schematic"))})
        else:
            # 匹配失败：占位符替换为待定标记
            _replace_placeholder_with_pending(para, ph_text)
            report.append(f"  ✗ 无匹配: {ph_text}（已标【图片待定】）")
            records.append({"idx": len(records) + 1, "ph": ph_text, "status": "待定",
                            "source": "", "category": "", "filename": "",
                            "score": None, "why": "", "caption": "", "schematic": False})

    doc.save(str(out_path))
    qa_path = None
    if not no_qa_report:
        qa_path = Path(str(out_path)).with_name(Path(str(out_path)).stem + "_配图QA.md")
        try:
            _write_qa_report(qa_path, docx_path, out_path, records, {
                "args": " ".join(f"--{k}" for k, v in (
                    ("use-spec", use_spec), ("use-web", use_web), ("verify-match", verify_match),
                    ("use-diagram", use_diagram),
                    ("include-demo-diagrams", include_demo_diagrams), ("no-llm", no_llm)) if v) or "（默认）",
                "index_n": len((index or {}).get("images", [])),
                "diag_n": len(diagram_index["images"]) if diagram_index else 0,
                "width": IMAGE_WIDTH_INCHES,
            })
        except Exception as e:      # 报告写失败不能拖垮配图
            print(f"[警告] QA 报告写入失败：{e}")
            qa_path = None
    print(f"\n{'='*60}")
    print(f"处理完成: {len(placeholders)} 个占位符, 匹配 {matched} 个")
    print(f"输出: {out_path}")
    if qa_path:
        print(f"QA 报告: {qa_path}")
    print("报告:")
    for line in report:
        print(line)
    return {"total": len(placeholders), "matched": matched, "qa_report": str(qa_path) if qa_path else None}


def _write_qa_report(path, docx_path, out_path, records, meta):
    """输出可追溯的配图 QA 报告（Markdown）。

    目的：让 05 审核抽查时能逐张往上追——这张图从哪来、得分多少、命中什么、图注写了什么。
    以前引擎只打印「匹配 N 个」，抽查时无法对账，这是 v2.5.1 补的缺口。
    """
    from datetime import datetime

    def esc(s):
        return str(s if s is not None else "-").replace("|", "\\|") or "-"

    total = len(records)
    matched = sum(1 for r in records if r["status"] == "已配")
    pend = [r for r in records if r["status"] == "待定"]
    schem = [r for r in records if r.get("schematic")]
    rate = f"{matched / total:.0%}" if total else "-"

    L = ["# 配图 QA 报告\n"]
    L.append(f"- 生成时间：{datetime.now():%Y-%m-%d %H:%M}")
    L.append(f"- 样张：`{docx_path}`")
    L.append(f"- 配图版输出：`{out_path}`")
    L.append(f"- 通道参数：{meta['args']}")
    L.append(f"- 图片索引：{meta['index_n']} 条；示意图库：{meta['diag_n']} 张")
    L.append(f"- 插图宽度：{meta['width']} 英寸（不超过版心）\n")

    L.append("## 一、汇总\n")
    L.append("| 占位符 | 已配 | 待定 | 配图率 | 其中示意图 |")
    L.append("|:---:|:---:|:---:|:---:|:---:|")
    L.append(f"| {total} | {matched} | {len(pend)} | {rate} | {len(schem)} |\n")

    L.append("## 二、逐张对账（抽查用）\n")
    if records:
        L.append("| # | 占位符原文 | 状态 | 来源类型 | 文件 | 得分 | 命中明细 |")
        L.append("|:--:|:---|:--:|:---|:---|:--:|:---|")
        for r in records:
            L.append("| {} | {} | {} | {} | {} | {} | {} |".format(
                r["idx"], esc(r["ph"]), r["status"], esc(r["source"] or "待定"),
                esc(r["filename"] or "-"),
                "-" if r["score"] is None else r["score"], esc(r["why"])))
    else:
        L.append("（全文无占位符）")
    L.append("")

    L.append("## 三、图注正文（逐字校对用）\n")
    caps = [r for r in records if r["caption"]]
    if caps:
        for r in caps:
            mark = " **【示意图】**" if r.get("schematic") else ""
            L.append(f"{r['idx']}. {r['caption']}{mark}")
    else:
        L.append("（无）")
    L.append("")

    L.append("## 四、待定清单（必须人工补图）\n")
    if pend:
        for r in pend:
            L.append(f"- #{r['idx']} 【图片待定：{r['ph']}】")
        L.append("\n> 待定项在配图版里已标为【图片待定：关键词】，交付前不得带着这个标记出正式稿。")
    else:
        L.append("无待定项。")
    L.append("")

    L.append("## 五、审核抽查要点\n")
    L.append("1. 抽查任意 3 行：文件名能否在 `参考资料/`（或图集/示意图库）里找到同名文件——找不到就不合格")
    L.append("2. 看「命中明细」：关键词是否真的对应图内容，不能只看分数（关键词碰巧对上但图不对题，是本类工具最常见的错）")
    L.append("3. 看「图注正文」：与上图是否一致、有无错别字、有无多余括号")
    if schem:
        L.append("4. 示意图另查三条：图注带「示意图，非实拍」与依据出处；")
        L.append("   图上数字/工序能对回方案正文与该图同名 `.json` 记录；`.json` 确实存在于 `diagrams/`（查不到留档＝不可复核）")
    L.append("")
    L.append("---")
    L.append("本报告由 `配图引擎.py` 自动生成，不靠人工回忆；参数 `--no-qa-report` 可关闭。")

    Path(path).write_text("\n".join(L), encoding="utf-8")
    return path


def _replace_placeholder_with_pending(para, ph_text):
    """把占位符替换为【图片待定：关键词】标记，保留其它文字"""
    full = para.text
    new_text = PLACEHOLDER_RE.sub(f"【图片待定：{ph_text}】", full)
    for run in list(para.runs):
        run._r.getparent().remove(run._r)
    para.add_run(new_text)


def main():
    parser = argparse.ArgumentParser(description="06-智能配图 - 方案配图引擎")
    parser.add_argument("docx", nargs="?", help="方案Word文档路径（仅 --debug-match 时可省）")
    parser.add_argument("--out", help="输出配图版路径（默认同目录 {名}_配图版.docx）")
    parser.add_argument("--index", default=str(INDEX_PATH), help="图片索引路径")
    parser.add_argument("--use-spec", action="store_true", help="图库无匹配时用大模型在图集中定位并提取（按需取图）")
    parser.add_argument("--use-web", action="store_true", help="图库/图集均无匹配时网络搜索（多引擎+VLM确认）")
    parser.add_argument("--verify-match", action="store_true", help="打分平局时调 VLM 看图裁决（需联网）")
    parser.add_argument("--no-llm", action="store_true", help="跳过通道1b（LLM 语义匹配）；大模型不可用或想快速跑完时用，只走同义词/IDF 精确匹配")
    parser.add_argument("--use-diagram", action="store_true", help="[v2.5] 以上通道都无匹配时，用已生成的示意图兜底（图注自报“示意图，非实拍”）")
    parser.add_argument("--include-demo-diagrams", action="store_true", help="允许把 demo:true 的示例示意图纳入（默认排除，防止示例数据混入正式方案）")
    parser.add_argument("--no-qa-report", action="store_true", help="[v2.5.1] 不生成配图 QA 报告（默认在配图版旁输出 {名}_配图QA.md，供 05 抽查）")
    parser.add_argument("--debug-match", help="只做匹配不写文档：给定占位符文字，打印得分排名与命中明细", )
    args = parser.parse_args()

    docx_path = Path(args.docx) if args.docx else None
    if args.debug_match:
        index = load_index(args.index)
        kws = extract_keywords(args.debug_match)
        print(f"关键词: {kws}")
        print(match_core.explain(kws, index, topn=5))
        return
    if not docx_path.exists():
        print(f"[错误] 文件不存在: {docx_path}")
        return
    out_path = args.out or str(docx_path.with_name(f"{docx_path.stem}_配图版.docx"))
    index = load_index(args.index)
    process_docx(docx_path, out_path, index, use_spec=args.use_spec, use_web=args.use_web,
                 verify_match=args.verify_match, use_diagram=args.use_diagram,
                 include_demo_diagrams=args.include_demo_diagrams, no_llm=args.no_llm,
                 no_qa_report=args.no_qa_report)


if __name__ == "__main__":
    main()
