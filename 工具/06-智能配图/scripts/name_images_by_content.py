#!/usr/bin/env python3
"""
name_images_by_content.py — 历史方案图片内容重命名（v2.3）

用 VLM（agnes-2.0-flash）看图，为图片生成内容名（如"连墙件节点大样"），
重命名文件为 {内容名}_{序号}.png，解决"按方案名命名无法按内容查找"的问题。

用法:
  py scripts/name_images_by_content.py [--dir 分类目录] [--limit N] [--dry-run]
"""
import os, sys, re, json, base64, time, argparse, urllib.request

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_LLM_CONFIG = os.path.join(_SCRIPT_DIR, '..', '..', '..', '_配置', 'llm_api.json')


def load_agnes():
    cfg = json.load(open(_LLM_CONFIG, encoding='utf-8'))
    return cfg['providers']['agnes']


def vlm_describe(img_path, agnes, max_retries=3):
    """VLM 看图生成内容名（2-6 字名词短语），带重试与退避（防限流）"""
    import io
    from PIL import Image
    last_err = None
    for attempt in range(max_retries):
        try:
            ext = os.path.splitext(img_path)[1].lower()
            mime = 'image/png' if ext == '.png' else 'image/jpeg'
            with open(img_path, 'rb') as f:
                raw = f.read()
            if len(raw) > 300 * 1024:  # >300KB 缩小加速
                try:
                    img = Image.open(io.BytesIO(raw))
                    img.thumbnail((480, 480))
                    buf = io.BytesIO()
                    if ext == '.png':
                        img.save(buf, 'PNG')
                    else:
                        img.convert('RGB').save(buf, 'JPEG', quality=80)
                    raw = buf.getvalue()
                except Exception:
                    pass
            b64 = base64.b64encode(raw).decode()
            payload = {
                "model": agnes['vision_model'],
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                        {"type": "text", "text": "用 2~6 个中文字概括这张工程图片的核心内容（如：连墙件节点、剪刀撑设置、防水卷材搭接、塔吊基础）。只输出名词短语，不要标点。"},
                    ],
                }],
                "max_tokens": 30,
                "temperature": 0.1,
            }
            req = urllib.request.Request(
                agnes['base_url'] + '/chat/completions',
                data=json.dumps(payload).encode(),
                headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + agnes['api_key']})
            with urllib.request.urlopen(req, timeout=60) as r:
                data = json.loads(r.read().decode())
            ans = data['choices'][0]['message']['content'].strip()
            ans = re.sub(r'[\\/:*?"<>|，。、\s]+', '', ans)[:10]
            return ans or '未识别'
        except Exception as e:
            last_err = e
            time.sleep(5 + attempt * 5)  # 退避重试
    return None



def main():
    parser = argparse.ArgumentParser(description='历史方案图片内容重命名')
    parser.add_argument('--dir', default=r'H:\aiyfg\技术部\参考资料\历史方案图片',
                        help='图片库根目录或具体分类目录')
    parser.add_argument('--limit', type=int, default=0, help='处理上限（0=全部）')
    parser.add_argument('--dry-run', action='store_true', help='只打印不改名')
    args = parser.parse_args()

    agnes = load_agnes()
    # 收集图片
    if os.path.isdir(args.dir):
        exts = ('.png', '.jpg', '.jpeg', '.gif', '.webp')
        images = []
        for root, dirs, files in os.walk(args.dir):
            for fn in files:
                if fn.lower().endswith(exts) and '_img' in fn:
                    images.append(os.path.join(root, fn))
    else:
        images = [args.dir]
    images.sort()
    if args.limit:
        images = images[:args.limit]
    print(f"待重命名 {len(images)} 张图片（VLM 识别）...")

    renamed, failed, skipped = 0, 0, 0
    for i, path in enumerate(images, 1):
        d = os.path.dirname(path)
        base = os.path.basename(path)
        # 已按内容命名（无 _img）跳过
        if '_img' not in base:
            skipped += 1
            continue
        if args.dry_run:
            print(f"  [模拟] {base}")
            continue
        name = vlm_describe(path, agnes)
        if not name:
            failed += 1
            print(f"  ✗ {base}: VLM 失败")
            continue
        # 新文件名：{内容名}_{原序号}，保留扩展名
        ext = os.path.splitext(base)[1]
        seq = re.search(r'_img(\d+)', base)
        seq_str = seq.group(1) if seq else str(i)
        new_base = f"{name}_{seq_str}{ext}"
        new_path = os.path.join(d, new_base)
        # 冲突则加后缀
        n = 1
        while os.path.exists(new_path) and os.path.abspath(new_path) != os.path.abspath(path):
            new_path = os.path.join(d, f"{name}_{seq_str}_{n}{ext}")
            n += 1
        if os.path.abspath(new_path) == os.path.abspath(path):
            skipped += 1
            continue
        os.rename(path, new_path)
        renamed += 1
        if renamed % 10 == 0 or renamed <= 3:
            print(f"  ✓ {base} → {new_base}")
        time.sleep(0.3)  # 限流缓冲

    print(f"\n完成: 重命名 {renamed}, 跳过 {skipped}, 失败 {failed}")
    print("提示: 重命名后重建索引: py scripts/build_index.py --rebuild")


if __name__ == '__main__':
    main()
