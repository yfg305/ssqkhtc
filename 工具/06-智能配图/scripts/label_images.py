#!/usr/bin/env python3
"""
label_images.py — 历史方案图片内容识别与重命名（v2.3）

用 VLM（agnes-2.0-flash）识别图片内容，按内容打标签并重命名文件。
解决"图片以方案名命名导致无法按内容查找"的问题。

用法:
  py scripts/label_images.py [--category 脚手架] [--limit 50] [--rename]
  py scripts/label_images.py --all        # 全库（分批，限速）
"""
import os, sys, json, re, base64, time, urllib.request, argparse
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
SKILL_DIR = SCRIPT_DIR.parent
TECH_DIR = SKILL_DIR.parent.parent
LIB_DIR = TECH_DIR / "参考资料" / "历史方案图片"
INDEX_PATH = SKILL_DIR / "image_index.json"

# VLM 配置（密钥优先环境变量 AGNES_API_KEY，其次 llm_api.json → agnes）
def _vl_cfg():
    env_key = os.environ.get('AGNES_API_KEY', '')
    p = TECH_DIR / "_配置" / "llm_api.json"
    if p.exists():
        try:
            cfg = json.load(open(p, encoding='utf-8'))
            prov = cfg['providers']['agnes']
            return {'base_url': prov['base_url'], 'api_key': env_key or prov.get('api_key', ''),
                    'model': prov.get('vision_model', 'agnes-2.0-flash')}
        except Exception:
            pass
    return {'base_url': 'https://api.agnes-ai.cn/v1',
            'api_key': env_key,
            'model': 'agnes-2.0-flash'}


def label_image(img_path, cfg):
    """VLM 识别图片内容，返回关键词列表（如 ['脚手架','连墙件','节点']）"""
    try:
        with open(img_path, 'rb') as f:
            b64 = base64.b64encode(f.read()).decode()
        payload = {
            "model": cfg["model"],
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}},
                    {"type": "text", "text": "这是一张建筑工程施工图片。请识别图中主要内容，输出 2-4 个中文关键词（用空格分隔），描述图中展示的工程构件/工艺/节点。只输出关键词。"},
                ],
            }],
            "max_tokens": 50,
            "temperature": 0.1,
        }
        req = urllib.request.Request(
            cfg["base_url"] + "/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + cfg["api_key"]})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.loads(r.read().decode())
        ans = data["choices"][0]["message"]["content"]
        kws = [w.strip() for w in re.split(r'[\s,，、]+', ans) if w.strip() and len(w.strip()) >= 2][:4]
        return kws
    except Exception:
        return []


def process(index, category=None, limit=0, rename=True, sleep=1.0):
    """识别图片内容 → 打标签 → （可选）重命名文件"""
    cfg = _vl_cfg()
    images = index.get('images', [])
    if category:
        images = [i for i in images if category in i.get('category', '')]
    todo = [i for i in images if not i.get('labels')]
    if limit:
        todo = todo[:limit]

    print(f"待识别: {len(todo)} 张（分类过滤: {category or '全部'}）")
    done, renamed = 0, 0
    for i, img in enumerate(todo):
        path = img.get('path', '')
        if not os.path.exists(path):
            continue
        kws = label_image(path, cfg)
        if not kws:
            continue
        img['labels'] = kws
        # 重命名文件：内容标签 + 原序号
        if rename:
            old = path
            ext = os.path.splitext(old)[1]
            stem = os.path.splitext(os.path.basename(old))[0]
            # 保留原方案名前缀的一部分，避免重名：{首标签}_{原文件名后段}
            label0 = re.sub(r'[\\/:*?"<>|]', '_', kws[0])
            new_name = f"{label0}_{stem[-25:]}"
            new_name = re.sub(r'[\\/:*?"<>|]', '_', new_name)
            new_path = os.path.join(os.path.dirname(old), new_name + ext)
            try:
                if old != new_path:
                    os.rename(old, new_path)
                    img['path'] = new_path
                    img['filename'] = os.path.basename(new_path)
                    img['name'] = label0
                    renamed += 1
            except Exception:
                pass
        done += 1
        if (i + 1) % 10 == 0:
            print(f"  已处理 {i+1}/{len(todo)}，重命名 {renamed}")
        time.sleep(sleep)  # 限速防 API 限流

    # 保存索引
    json.dump(index, open(INDEX_PATH, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print(f"\n完成: 识别 {done} 张，重命名 {renamed} 张")
    print(f"索引已更新: {INDEX_PATH}")


def main():
    parser = argparse.ArgumentParser(description='历史方案图片内容识别与重命名')
    parser.add_argument('--category', default='', help='只处理指定分类（如 脚手架）')
    parser.add_argument('--limit', type=int, default=0, help='最多处理张数（0=全部）')
    parser.add_argument('--rename', action='store_true', help='按内容重命名文件')
    parser.add_argument('--sleep', type=float, default=1.0, help='请求间隔秒（防限流）')
    parser.add_argument('--all', action='store_true', help='全库处理')
    args = parser.parse_args()

    index = json.load(open(INDEX_PATH, encoding='utf-8'))
    process(index, category=args.category, limit=args.limit,
            rename=args.rename, sleep=args.sleep)


if __name__ == '__main__':
    main()
