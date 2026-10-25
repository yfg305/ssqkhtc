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

PLACEHOLDER_RE = re.compile(r"【插入图片[:：]?\s*([^】]*)】")
STOP_WORDS = {"插入", "图片", "参考", "来源", "根据", "项目", "实际", "情况",
              "绘制", "节点", "详图", "大样", "示意", "工艺", "施工", "图"}
IMAGE_WIDTH_INCHES = 5.5


def load_index(path):
    p = Path(path)
    if not p.exists():
        print(f"[警告] 图片索引不存在: {path}")
        print("        请先运行: py scripts/build_index.py")
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def extract_keywords(text):
    """从占位符文字提取匹配关键词。例：'施工总平面布置图' -> ['总平面','布置图']"""
    text = text.strip()
    # 显式'关键词：'标注优先
    m = re.search(r"关键词[：:]\s*(.+)", text)
    if m:
        return [k.strip() for k in re.split(r"[、,，/]", m.group(1)) if k.strip()]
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
    return kw[:4]


def match_image(keywords, index):
    """按关键词在图片索引中匹配，返回 {category,filename,path} 或 None"""
    if not index or not index.get("images"):
        return None
    best, best_score = None, 0
    for img in index["images"]:
        # [v2.3] 搜索文本含 VLM 内容标签（labels），支持按内容查找
        labels = ' '.join(img.get('labels') or [])
        searchable = f"{img.get('category','')} {img.get('name','')} {img.get('filename','')} {labels}"
        score = sum(1 for kw in keywords if kw and kw in searchable)
        if score > best_score:
            best_score, best = score, img
    return best if best_score > 0 else None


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
            from network_image import vlm_verify
            for img in pool[:8]:
                ok, desc = vlm_verify(placeholder_text, img['path'])
                print(f"    VLM确认[{img['filename'][:30]}]: {'✅' if ok else '❌'} {desc[:30]}")
                if ok:
                    return img
        except Exception:
            pass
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


def process_docx(docx_path, out_path, index, use_spec=False, use_web=False):
    """处理方案 docx：占位符 → 图库 → 图集(大模型) → 网络搜索(VLM确认)
    use_spec=True: 图库无匹配则图集按需提取
    use_web=True: 图集也无则网络搜索（多引擎+VLM确认）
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

    matched, report = 0, []
    for para, ph_text in placeholders:
        keywords = extract_keywords(ph_text)
        img = match_image(keywords, index) if keywords else None
        img_source = '库'

        # 通道1b：精确匹配无 → LLM 语义匹配（历史方案图片库分类）
        if not img and index and index.get('images'):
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
            cr = cap_p.add_run(f"图：{'、'.join(keywords) if keywords else ''}")
            cr.font.size = Pt(9)
            cr.font.color.rgb = RGBColor(0x66, 0x66, 0x66)
            new_p._p.addnext(cap_p._p)          # 图注在图片后
            matched += 1
            report.append(f"  ✓ [{img['category'] or '根目录'}] {img['filename']}  <- {ph_text} (来源:{img_source})")
        else:
            # 匹配失败：占位符替换为待定标记
            _replace_placeholder_with_pending(para, ph_text)
            report.append(f"  ✗ 无匹配: {ph_text}（已标【图片待定】）")

    doc.save(str(out_path))
    print(f"\n{'='*60}")
    print(f"处理完成: {len(placeholders)} 个占位符, 匹配 {matched} 个")
    print(f"输出: {out_path}")
    print("报告:")
    for line in report:
        print(line)
    return {"total": len(placeholders), "matched": matched}


def _replace_placeholder_with_pending(para, ph_text):
    """把占位符替换为【图片待定：关键词】标记，保留其它文字"""
    full = para.text
    new_text = PLACEHOLDER_RE.sub(f"【图片待定：{ph_text}】", full)
    for run in list(para.runs):
        run._r.getparent().remove(run._r)
    para.add_run(new_text)


def main():
    parser = argparse.ArgumentParser(description="06-智能配图 - 方案配图引擎")
    parser.add_argument("docx", help="方案Word文档路径")
    parser.add_argument("--out", help="输出配图版路径（默认同目录 {名}_配图版.docx）")
    parser.add_argument("--index", default=str(INDEX_PATH), help="图片索引路径")
    parser.add_argument("--use-spec", action="store_true", help="图库无匹配时用大模型在图集中定位并提取（按需取图）")
    parser.add_argument("--use-web", action="store_true", help="图库/图集均无匹配时网络搜索（多引擎+VLM确认）")
    args = parser.parse_args()

    docx_path = Path(args.docx)
    if not docx_path.exists():
        print(f"[错误] 文件不存在: {docx_path}")
        return
    out_path = args.out or str(docx_path.with_name(f"{docx_path.stem}_配图版.docx"))
    index = load_index(args.index)
    process_docx(docx_path, out_path, index, use_spec=args.use_spec, use_web=args.use_web)


if __name__ == "__main__":
    main()
