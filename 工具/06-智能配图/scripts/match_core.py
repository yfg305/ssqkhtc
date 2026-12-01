"""
06-智能配图 — 匹配打分核心（v2.4）

为什么单独拆出来：原来 `配图引擎.py:match_image` 的打分只有一句
`score = sum(1 for kw in keywords if kw in searchable)`——关键词出现在
分类/文件名/标签里各算 1 分，没有权重、没有区分度、平分先到先得。
结果就是「有这个词但不对题」的图会抢走位置，而且永远说不清为什么选了它。

这一版把打分拆成四件事，每件都可解释：

  1. 同义词归一（synonyms.py）——「盘扣支架」和「盘扣式脚手架」在同一词面上比
  2. 字段权重——文件名 1.6 > 名称 1.4 > 分类 1.0 > 内容标签 0.9
  3. IDF 降权——图库里到处都有的词（如「施工」）自动变轻，稀有词变重
  4. 平分裁决——分数相同不靠"先到先得"，按文件名命中数、路径长度依次比；
     仍平且允许联网时，交给 VLM 看图裁决

对外接口：
    build_context(index)     -> 预计算（IDF、归一后的字段）
    score_image(...)         -> 单张图得分明细
    match_image(keywords, index, ...) -> 最佳图（可返回排名）
    explain(...)             -> 人读的得分解说（可追溯）
"""
import math
import os

try:
    from synonyms import normalize as syn_normalize, canonical_hits
except Exception:  # 同义词表缺失时退化为原文比较，不影响可用性
    def syn_normalize(t):
        return t or ""

    def canonical_hits(t):
        return []

FIELD_WEIGHTS = (("filename", 1.6), ("name", 1.4), ("category", 1.0), ("labels", 0.9))
CANON_BONUS = 1.3          # 同义词标准词命中，比裸切片可信
TIE_EPS = 1e-6


def _fields(img):
    """把一张图的四个可搜字段归一化后返回"""
    labels = " ".join(img.get("labels") or [])
    return {
        "filename": syn_normalize(os.path.basename(img.get("filename") or img.get("path") or "")),
        "name": syn_normalize(img.get("name") or ""),
        "category": syn_normalize(img.get("category") or ""),
        "labels": syn_normalize(labels),
    }


def build_context(index):
    """预计算：N、每张图归一后的四个字段、归一整串（用于 df 查询）"""
    images = (index or {}).get("images") or []
    ctx = {"n": len(images), "blobs": [], "df_cache": {}, "fields": {}}
    for i, img in enumerate(images):
        f = _fields(img)
        ctx["fields"][i] = f
        ctx["blobs"].append(" ".join(f.values()))
    return ctx


def _tokens_of_blob(blob):
    """从已归一的 blob 里切出候选 token（2–6 字中文片段 + 西文词）"""
    import re
    toks = re.findall(r"[\u4e00-\u9fff]{2,6}", blob or "")
    toks += [w.lower() for w in re.findall(r"[A-Za-z]{3,}", blob or "")]
    return toks


def build_tokens(keywords):
    """占位符 → 待比 token 列表 [(token, 权重系数)]

    - 同义词标准词（来自 synonyms.canonical_hits）权重 CANON_BONUS
    - 原始切片权重 1.0
    - 去重时取最大权重
    """
    weights = {}
    for kw in keywords or []:
        if not kw:
            continue
        for canon in canonical_hits(kw):
            weights[canon] = max(weights.get(canon, 0), CANON_BONUS)
        for tok in _tokens_of_blob(syn_normalize(kw)):
            weights.setdefault(tok, 1.0)
        if kw not in weights:
            weights[kw] = 1.0
    return list(weights.items())


def _idf(tok, ctx):
    """IDF：按“有多少张图的字段里包含这个 token”统计文档频率。

    注意：必须用**包含**而不是**等于**——关键词是子串，用整切 token 列表比
    会找不到短于该 token 的图，IDF 归 0，命中直接丢失（v2.4 修过的坑）。
    """
    n = max(ctx.get("n", 0), 1)
    cache = ctx.setdefault("df_cache", {})
    if tok not in cache:
        df = sum(1 for blob in ctx.get("blobs", []) if tok in blob)
        cache[tok] = df
    df = cache[tok]
    if df == 0:
        return 0.0
    return math.log(1 + n / df)


def _len_factor(tok):
    """长词更具体：2字0.67 / 3字1.0 / 4字1.33 / 6字以上2.0"""
    return min(len(tok), 6) / 3.0


def score_image(idx, img, tokens, ctx):
    """返回 (总分, 明细[(token, 字段, 得分)])"""
    f = ctx["fields"].get(idx) or _fields(img)
    total, detail = 0.0, []
    for tok, w_src in tokens:
        idf = _idf(tok, ctx)
        if idf <= 0:
            continue
        hit_field, hit_w = None, 0.0
        for fname, fw in FIELD_WEIGHTS:
            if tok in f[fname]:
                if fw > hit_w:
                    hit_field, hit_w = fname, fw
        if not hit_field:
            continue
        s = w_src * _len_factor(tok) * idf * hit_w
        total += s
        detail.append((tok, hit_field, round(s, 3)))
    return total, detail


def rank_images(keywords, index, ctx=None, topn=5):
    """返回 [(score, img, detail)]，按分数降序；平分时按文件名命中数、路径长度再排"""
    images = (index or {}).get("images") or []
    if not images:
        return []
    ctx = ctx or build_context(index)
    tokens = build_tokens(keywords)
    if not tokens:
        return []
    scored = []
    for i, img in enumerate(images):
        s, detail = score_image(i, img, tokens, ctx)
        if s <= 0:
            continue
        fn_hits = sum(1 for _, fld, _ in detail if fld == "filename")
        path = img.get("path") or ""
        scored.append((s, fn_hits, -len(path), img, detail))
    if not scored:
        return []
    scored.sort(key=lambda x: (round(x[0], 6), x[1], x[2]), reverse=True)
    return [{"score": s, "img": img, "detail": d, "filename_hits": fh} for s, fh, _, img, d in scored[:topn]]


def match_image(keywords, index, ctx=None, verify=False, topn=5):
    """返回最佳图 dict 或 None。

    verify=True 时：若第一名与第二名分数几乎相同，取前 3 张交给 VLM 看图裁决，
    VLM 全部拒绝则仍返回第一名（宁可配错也要留痕，报告里会标"平分未决"）。
    """
    ranked = rank_images(keywords, index, ctx=ctx, topn=topn)
    if not ranked:
        return None
    top = ranked[0]
    if verify and len(ranked) > 1 and abs(top["score"] - ranked[1]["score"]) < TIE_EPS:
        try:
            from network_image import vlm_verify
            ph = "、".join(keywords)
            for cand in ranked[:3]:
                ok, desc = vlm_verify(ph, cand["img"]["path"])
                print(f"    平分裁决 VLM[{os.path.basename(cand['img'].get('filename', ''))[:24]}]: "
                      f"{'✅' if ok else '❌'} {desc[:30]}")
                if ok:
                    return _with_trace(cand)
        except Exception as e:
            print(f"    [提示] 平分裁决未能联网（{type(e).__name__}），按打分取第一")
    return _with_trace(top)


def _with_trace(ranked_item):
    """把得分与命中明细挂到返回的图对象上（写进配图报告，可追溯）"""
    img = dict(ranked_item["img"])
    img["_score"] = round(ranked_item["score"], 3)
    img["_detail"] = ranked_item["detail"]
    return img


def explain(keywords, index, topn=3):
    """人读版得分解说：为什么选了这张、第二名差在哪（写进配图报告，可追溯）"""
    ranked = rank_images(keywords, index, topn=topn)
    if not ranked:
        return f"  「{'、'.join(keywords)}」：图库里没有任何 token 命中"
    lines = []
    for k, r in enumerate(ranked, 1):
        img = r["img"]
        parts = " + ".join(f"{tok}@{fld}({s})" for tok, fld, s in r["detail"])
        lines.append(f"  #{k} {r['score']:.2f}  {os.path.basename(img.get('filename') or '')}"
                     f"  [{img.get('category') or '根目录'}]  {parts}")
    return "\n".join(lines)


if __name__ == "__main__":
    # 自检：同义词能否把不同叫法对上
    demo_index = {"images": [
        {"category": "脚手架工程", "name": "盘扣式脚手架搭设", "filename": "盘扣架_搭设.jpg", "path": "a/盘扣架_搭设.jpg"},
        {"category": "脚手架工程", "name": "普通钢管脚手架", "filename": "钢管架.jpg", "path": "a/钢管架.jpg"},
        {"category": "混凝土工程", "name": "混凝土浇筑", "filename": "浇筑_泵车.jpg", "path": "a/浇筑_泵车.jpg"},
        {"category": "防水工程", "name": "止水钢板安装", "filename": "止水钢板.jpg", "path": "a/止水钢板.jpg"},
    ]}
    for kw in (["盘扣支架"], ["砼浇筑"], ["后浇带止水钢板"], ["悬挑脚手架"]):
        print(f"== {'、'.join(kw)}")
        print(explain(kw, demo_index))
