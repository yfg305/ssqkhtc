#!/usr/bin/env python3
"""
network_image.py — 配图网络搜索通道（v2.3）

方案配图的第三通道：多引擎搜索找图 → 下载候选 → VLM 看图确认 → 返回匹配图片。
图库、图集都没有时启用（--web）。

流程：
  1. 多引擎搜索"关键词 节点做法/施工工艺 图"
  2. 从搜索结果页提取图片 URL（bing/baidu 图片 HTML 解析）
  3. 下载候选图片到临时目录
  4. VLM（agnes-2.0-flash）看图确认："这张图是否展示【关键词】相关内容？"
  5. 返回最佳匹配图片路径
"""
import os, sys, re, json, time, urllib.request, urllib.parse, tempfile

# 复用 LLM 通道（VLM 确认用 agnes-2.0-flash 视觉）
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_03_SCRIPTS = os.path.join(_SCRIPT_DIR, '..', '..', '03-方案编制流水线', 'scripts')
if os.path.exists(_03_SCRIPTS):
    sys.path.insert(0, _03_SCRIPTS)
try:
    from content_generator import call_llm
    _LLM_OK = True
except Exception:
    _LLM_OK = False

_UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
_SEARCH_BASES = [
    ('bing', 'https://www.bing.com/images/search?q={q}&qft=+filterui:photo-photo'),
    ('baidu', 'https://image.baidu.com/search/acjson?tn=resultjson_com&word={q}&pn=0&rn=20'),
]


def _http_get(url, timeout=20):
    req = urllib.request.Request(url, headers=_UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception:
        return None


def search_image_urls(keyword, limit=8):
    """多引擎搜图片，返回候选图片 URL 列表"""
    q = urllib.parse.quote(keyword)
    urls = []
    # 1. Bing 图片搜索（HTML 解析 murl）
    html = _http_get(_SEARCH_BASES[0][1].format(q=q))
    if html:
        text = html.decode('utf-8', errors='ignore')
        murls = re.findall(r'm="([^"]+\.(?:jpg|jpeg|png|webp))"', text)
        urls.extend(murls[:limit])
        if not murls:  # 兜底：murl 变体
            murls = re.findall(r'mediaurl=([^&"]+)', text)
            urls.extend([urllib.parse.unquote(u) for u in murls[:limit]])
    # 2. 百度图片（acjson API）
    data = _http_get(_SEARCH_BASES[1][1].format(q=q))
    if data:
        try:
            j = json.loads(data.decode('utf-8', errors='ignore'))
            for item in j.get('data', []):
                if isinstance(item, dict) and item.get('thumbURL'):
                    urls.append(item['thumbURL'])
        except Exception:
            pass
    # 去重 + 过滤小图标
    seen, result = set(), []
    for u in urls:
        if u and u not in seen and len(u) < 300:
            seen.add(u)
            result.append(u)
    return result[:limit]


def download_image(url, out_dir=None, index=0):
    """下载图片到临时目录，返回本地路径"""
    out_dir = out_dir or tempfile.gettempdir()
    os.makedirs(out_dir, exist_ok=True)
    ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    if ext not in ('.jpg', '.jpeg', '.png', '.webp'):
        ext = '.png'
    path = os.path.join(out_dir, f'web_img_{index}{ext}')
    data = _http_get(url, timeout=15)
    if not data or len(data) < 5000:  # 过滤过小/失败
        return None
    # 校验魔数（jpg/png）
    if data[:3] == b'\xff\xd8\xff' or data[:8] == b'\x89PNG\r\n\x1a\n':
        with open(path, 'wb') as f:
            f.write(data)
        return path
    return None


def vlm_verify(keyword, img_path):
    """VLM 看图确认：图片是否展示关键词相关内容。返回 (bool, 描述)"""
    if not _LLM_OK:
        return True, '（无 VLM，跳过确认）'
    import base64
    try:
        with open(img_path, 'rb') as f:
            b64 = base64.b64encode(f.read()).decode()
        # 用 agnes vision 通道（content_generator 是文本通道，这里直连 agnes）
        payload = {
            "model": "agnes-2.0-flash",
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b64}},
                    {"type": "text", "text": f"这张图是否展示【{keyword}】相关的工程节点/工艺/示意图？只回答：是 或 否，加一句说明。"},
                ],
            }],
            "max_tokens": 100,
            "temperature": 0.1,
        }
        cfg = None
        try:
            cfg = json.load(open(os.path.join(os.path.dirname(_SCRIPT_DIR), '..', '..', '_配置', 'llm_api.json'), encoding='utf-8'))
            prov = cfg['providers']['agnes']
            req = urllib.request.Request(
                prov['base_url'] + '/chat/completions',
                data=json.dumps(payload).encode(),
                headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + prov['api_key']})
            with urllib.request.urlopen(req, timeout=60) as r:
                data2 = json.loads(r.read().decode())
            ans = data2['choices'][0]['message']['content']
            return ('是' in ans[:5]), ans[:40]
        except Exception:
            return True, '（VLM 确认失败，默认采用）'
    except Exception:
        return True, '（图片读取失败）'


def find_network_image(keyword, out_dir=None, verify=True):
    """网络搜图主入口：搜索→下载→VLM确认→返回最佳图片路径"""
    print(f"    🌐 网络搜图: {keyword} ...")
    urls = search_image_urls(keyword)
    if not urls:
        print(f"    ✗ 无搜索结果")
        return None
    print(f"    找到 {len(urls)} 个候选 URL，下载并确认...")
    for i, url in enumerate(urls[:5]):
        path = download_image(url, out_dir, i)
        if not path:
            continue
        if verify:
            ok, desc = vlm_verify(keyword, path)
            print(f"      VLM确认[{os.path.basename(path)}]: {'✅' if ok else '❌'} {desc}")
            if ok:
                return path
        else:
            return path
    print(f"    ✗ 候选图片均未通过确认")
    return None
