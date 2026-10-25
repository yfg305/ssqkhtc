#!/usr/bin/env python3
"""
title_block.py — 图纸标题栏自动识别（图名/图号/比例/日期）

双模式：
  1. 规则模式（默认，零依赖）：对解析文本做正则提取
  2. VLM 模式（可配置）：裁切标题栏区域图片 → 调 VL API（OpenAI 兼容）→ 结构化提取

配置（01 引擎 config.json）：
```json
"vl_api": {
    "enabled": false,
    "base_url": "https://.../v1",
    "api_key": "",
    "model": "qwen-vl-plus"
}
```
"""
import os, re, json, base64, urllib.request

# ════════════════════════════════════════════════════════════════
# 规则模式
# ════════════════════════════════════════════════════════════════

# 图号：专业前缀 + 编号（建施-01 / 结施_T01 / 电施01 / 总施-001）
CODE_PATTERNS = [
    r'(?:建施|结施|电施|水施|暖施|弱电|总施|人防)[-—_\s]*[T]?\d{1,4}',
    r'(?:D|E|M|P|S|A)[-—]\d{2,4}',
    r'(?:T|S|NT)[-—_]?\d{2,3}',
]
# 图名：专业图纸名称
NAME_PATTERNS = [
    r'[\u4e00-\u9fa5]{2,14}(?:平面图|立面图|剖面图|详图|大样图|节点图|布置图|设计说明|总说明|系统图|配电图|给排水平面图|防雷接地图)',
]
# 比例
SCALE_PATTERNS = [
    r'1\s*[:：]\s*\d{1,4}(?:\.\d+)?',
    r'比例\s*[:：]?\s*\d+\s*[:：]\s*\d+',
]
# 日期
DATE_PATTERNS = [
    r'(?:20|19)\d{2}\s*[-./年]\s*\d{1,2}\s*[-./月]\s*\d{1,2}\s*日?',
    r'(?:20|19)\d{2}\s*\.\s*\d{1,2}',
    r'(?:20|19)\d{2}年\d{1,2}月',
]

FIELD_LABELS = {
    '图号': ['图号', '图纸编号', '编号', 'DWG NO'],
    '图名': ['图名', '名称', '图纸名称', 'DRAWING NAME'],
    '比例': ['比例', 'SCALE'],
    '日期': ['日期', 'DATE', '设计日期', '出图日期'],
}

VLM_PROMPT = """你是工程图纸标题栏识别专家。请从这张图纸标题栏图片中提取以下字段，只输出 JSON：
{"图名": "", "图号": "", "比例": "", "日期": "", "设计单位": "", "建设单位": "", "阶段": ""}
无法确定的字段留空字符串。"""


def _find_with_label(text_lines, field):
    """先按字段标签行查找（如「图号：建施-01」），再全文正则"""
    labels = FIELD_LABELS.get(field, [])
    for line in text_lines:
        for lab in labels:
            if lab in line:
                # 取标签后的内容
                rest = line.split(lab, 1)[1].lstrip('：: ')
                if rest and not rest.startswith('图名'):
                    return rest.strip()
    return None


def extract_title_block_rules(texts):
    """规则模式提取标题栏信息

    texts: 解析结果 texts（含 text/bbox）或纯文本行列表
    返回: {'图名':..., '图号':..., '比例':..., '日期':..., 'source': 'rules'}
    """
    if not texts:
        return {}
    # 兼容 dict 列表或字符串列表
    if isinstance(texts[0], dict):
        lines = [t.get('text', '') for t in texts]
    else:
        lines = [str(t) for t in texts]

    info = {}
    # 1. 带标签的行优先
    for field in ['图号', '图名', '比例', '日期']:
        val = _find_with_label(lines, field)
        if val:
            info[field] = val

    joined = '\n'.join(lines)
    # 2. 正则兜底
    for field, patterns in [('图号', CODE_PATTERNS), ('图名', NAME_PATTERNS),
                            ('比例', SCALE_PATTERNS), ('日期', DATE_PATTERNS)]:
        if field in info:
            continue
        for pat in patterns:
            m = re.search(pat, joined)
            if m:
                info[field] = m.group(0).strip()
                break

    info['source'] = 'rules'
    return info


# ════════════════════════════════════════════════════════════════
# VLM 模式（OpenAI 兼容 API）
# ════════════════════════════════════════════════════════════════

def _img_to_base64(img_path):
    with open(img_path, 'rb') as f:
        return base64.b64encode(f.read()).decode('utf-8')


def recognize_title_block_vlm(img_path, cfg, timeout=60):
    """调用 VL API 识别标题栏（OpenAI 兼容 chat/completions，图片 base64）

    cfg: {'base_url':..., 'api_key':..., 'model':...}
    返回: {'图名':..., '图号':..., ...} 或 {}（失败）
    """
    base_url = (cfg.get('base_url') or '').rstrip('/')
    api_key = cfg.get('api_key') or ''
    model = cfg.get('model') or ''
    if not base_url or not api_key or not model:
        return {'error': 'VL API 未配置完整'}

    url = base_url + '/chat/completions'
    b64 = _img_to_base64(img_path)
    payload = {
        "model": model,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                {"type": "text", "text": VLM_PROMPT},
            ],
        }],
        "temperature": 0.1,
        "max_tokens": 300,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json',
                 'Authorization': f'Bearer {api_key}'},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        if e.code == 403:
            # 部分网关（Cloudflare）拦截无 UA 请求，带 UA 重试一次
            req2 = urllib.request.Request(
                url,
                data=json.dumps(payload).encode('utf-8'),
                headers={'Content-Type': 'application/json',
                         'Authorization': f'Bearer {api_key}',
                         'User-Agent': 'Mozilla/5.0'},
            )
            try:
                with urllib.request.urlopen(req2, timeout=timeout) as r2:
                    data = json.loads(r2.read().decode('utf-8'))
            except Exception as e2:
                return {'error': str(e2)}
        else:
            return {'error': str(e)}
    except Exception as e:
        return {'error': str(e)}
    try:
        content = data['choices'][0]['message']['content']
        # 提取 JSON（可能被 markdown 包裹）
        m = re.search(r'\{[\s\S]*\}', content)
        if m:
            info = json.loads(m.group(0))
            info['source'] = 'vlm'
            return info
        return {'raw': content, 'source': 'vlm'}
    except Exception as e:
        return {'error': str(e)}


# ════════════════════════════════════════════════════════════════
# 统一入口
# ════════════════════════════════════════════════════════════════

# [v2.3] 统一 VL 配置源：优先 _配置/llm_api.json（agnes.vision_model），fallback 01 引擎 config.json 的 vl_api 段
_TECH_CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', '..', '_配置', 'llm_api.json')
_01_CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'config.json')

def load_vl_config():
    """加载标题栏 VLM 配置（{enabled, base_url, api_key, model}）。
    统一从 _配置/llm_api.json 读取（agnes.vision_model），不存在则回退 01 引擎 config.json 的 vl_api。
    """
    # 1. 优先 llm_api.json
    if os.path.exists(_TECH_CONFIG):
        try:
            cfg = json.load(open(_TECH_CONFIG, encoding='utf-8'))
            agnes = cfg.get('providers', {}).get('agnes', {})
            if agnes.get('api_key'):
                return {
                    'enabled': True,
                    'base_url': agnes.get('base_url', 'https://api.agnes-ai.cn/v1'),
                    'api_key': agnes['api_key'],
                    'model': agnes.get('vision_model', 'agnes-2.0-flash'),
                    'source': 'llm_api.json',
                }
        except Exception:
            pass
    # 2. fallback：01 引擎 config.json 的 vl_api
    if os.path.exists(_01_CONFIG):
        try:
            cfg = json.load(open(_01_CONFIG, encoding='utf-8'))
            v = cfg.get('vl_api') or {}
            if v.get('api_key'):
                v['source'] = '01-config.json'
                return v
        except Exception:
            pass
    return {'enabled': False}


def extract_title_block(texts, page=None, vl_cfg=None, tmp_dir=None, pdf_path=None):
    """统一入口：规则模式 + 可选 VLM 增强

    texts: 解析文本（dict 列表或字符串列表）
    page: fitz.Page（VLM 模式裁切标题栏区域用，可选）
    pdf_path: PDF 文件路径（page 未传时自动打开取第一页，可选）
    vl_cfg: VL API 配置（None 或 {base_url, api_key, model, enabled}）
    """
    info = extract_title_block_rules(texts)

    # VLM 增强：配置启用且有页面对象时
    if vl_cfg and vl_cfg.get('enabled'):
        import fitz
        _doc = None
        if page is None and pdf_path and os.path.exists(pdf_path):
            try:
                _doc = fitz.open(pdf_path)
                if len(_doc) > 0:
                    page = _doc[0]
            except Exception:
                page = None
        if page is not None:
            import tempfile
            tmp_dir = tmp_dir or tempfile.gettempdir()
            # 裁切页面底部 28%（标题栏通常位置）+ 右侧
            rect = page.rect
            bottom = fitz.Rect(rect.x0 + rect.width * 0.15, rect.y0 + rect.height * 0.72,
                               rect.x1, rect.y1)
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), clip=bottom)
            img_path = os.path.join(tmp_dir, '_title_block.png')
            pix.save(img_path)
            try:
                vlm_info = recognize_title_block_vlm(img_path, vl_cfg)
                if vlm_info and 'error' not in vlm_info:
                    # VLM 结果优先，规则结果补缺
                    for k, v in vlm_info.items():
                        if k != 'source' and v:
                            info[k] = v
                    info['source'] = 'rules+vlm'
            finally:
                try:
                    os.remove(img_path)
                except Exception:
                    pass
        if _doc is not None:
            try:
                _doc.close()
            except Exception:
                pass

    return info
