#!/usr/bin/env python3
"""
01b-图纸解析-PDF — PDF 专用提取模块（DocAnalyzer）
支持三种 OCR 模式：
  - 'dl':    DL 模型（layout.onnx 版面分析 + det.onnx 文本检测 + rec.onnx 文本识别）
            onnxruntime 直连，精度最高，无需外部 exe
  - 'rapid': RapidOCR-json.exe（PP-OCRv4 模型），速度快，精度均衡
  - 'fast':  PaddleOCR-json.exe v1.4，速度快，开箱即用

自动降级策略: dl → rapid → fast，末位失败则报错
"""
import os, sys, json, math, tempfile
import numpy as np

# 共享算法从 01 导入
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
from pipeline_upgrade import merge_paragraphs, paragraphs_to_text, build_standard_result

MODEL_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models", "deepdoc")

# PaddleOCR-json 路径（自动检测，无需配置）
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
_CAD_TOOLS = os.path.join(_SCRIPT_DIR, "..", "..", "01a-图纸解析-CAD", "用到的软件", "ocr_service")
_PPOCR_EXE = os.path.join(_CAD_TOOLS, "PaddleOCR-json_v1.4.1", "PaddleOCR-json.exe")
if not os.path.exists(_PPOCR_EXE):
    _PPOCR_EXE = ""

# RapidOCR-json 路径
_RAPIDOCR_EXE = os.path.join(_CAD_TOOLS, "RapidOCR-json_v0.2.0", "RapidOCR-json.exe")
if not os.path.exists(_RAPIDOCR_EXE):
    _RAPIDOCR_EXE = ""

_RAPIDOCR_MODELS = os.path.join(os.path.dirname(_RAPIDOCR_EXE), "models") if _RAPIDOCR_EXE else ""

# ════════════════════════════════════════════════════════════════
# ONNX DL 推理（layout / det / rec）
# ════════════════════════════════════════════════════════════════
try:
    import onnxruntime as ort
    import cv2
    _ONNX_AVAILABLE = True
except ImportError:
    _ONNX_AVAILABLE = False

# deepdoc layout.onnx 类别标签（RAGFlow deepdoc 版面模型）
_LAYOUT_LABELS = {
    0: 'title',      # 标题
    1: 'paragraph',  # 正文段落
    2: 'table',      # 表格
    3: 'picture',    # 图片
    4: 'formula',    # 公式
    5: 'header_footer',  # 页眉页脚
    6: 'other',      # 其他
}


def _letterbox(img, size=1024):
    """等比缩放填充到 size×size（YOLO 惯例，灰底 114）"""
    h, w = img.shape[:2]
    r = min(size / h, size / w)
    new_w, new_h = max(1, int(round(w * r))), max(1, int(round(h * r)))
    resized = cv2.resize(img, (new_w, new_h))
    canvas = np.full((size, size, 3), 114, dtype=np.uint8)
    canvas[:new_h, :new_w] = resized
    return canvas, r


class LayoutAnalyzer:
    """deepdoc layout.onnx — YOLOv8 版面分析（标题/正文/表格/图片/公式）"""

    def __init__(self, model_dir=MODEL_DIR):
        if not _ONNX_AVAILABLE:
            raise RuntimeError("onnxruntime/cv2 未安装，无法使用 DL 模式")
        path = os.path.join(model_dir, 'layout.onnx')
        if not os.path.exists(path):
            raise RuntimeError(f"layout.onnx 不存在: {path}")
        self.sess = ort.InferenceSession(path, providers=['CPUExecutionProvider'])
        self.size = 1024

    def analyze(self, img):
        """输入 BGR 图像，返回区域列表 [{'bbox':[x1,y1,x2,y2], 'cls':int, 'conf':float, 'label':str}]"""
        canvas, r = _letterbox(img, self.size)
        x = canvas.astype(np.float32) / 255.0
        x = x.transpose(2, 0, 1)[None]  # 1,3,1024,1024
        out = self.sess.run(None, {'images': x})[0]  # 1,300,6
        boxes = out[0]
        results = []
        for b in boxes:
            conf = float(b[4])
            if conf < 0.25:
                continue
            x1, y1, x2, y2 = [float(v) / r for v in b[:4]]
            cls = int(b[5])
            results.append({
                'bbox': [x1, y1, x2, y2],
                'cls': cls,
                'conf': round(conf, 3),
                'label': _LAYOUT_LABELS.get(cls, 'other'),
            })
        return results


class TextDetector:
    """deepdoc det.onnx — DB 文本检测（概率图 → 二值化 → 轮廓）"""

    def __init__(self, model_dir=MODEL_DIR):
        if not _ONNX_AVAILABLE:
            raise RuntimeError("onnxruntime/cv2 未安装，无法使用 DL 模式")
        path = os.path.join(model_dir, 'det.onnx')
        if not os.path.exists(path):
            raise RuntimeError(f"det.onnx 不存在: {path}")
        self.sess = ort.InferenceSession(path, providers=['CPUExecutionProvider'])

    def detect(self, img, thr=0.3, max_side=2000):
        """输入 BGR 图像，返回文本框列表（四边形 4 点，原图坐标）"""
        h, w = img.shape[:2]
        # 大图降采样，控制计算量
        scale1 = 1.0
        if max(h, w) > max_side:
            scale1 = max_side / max(h, w)
            img = cv2.resize(img, (int(w * scale1), int(h * scale1)))
        # [修复] DBNet 特征金字塔要求输入尺寸为 32 的倍数，否则 onnx Add 节点广播崩溃
        h1, w1 = img.shape[:2]
        nh = int(np.ceil(h1 / 32.0) * 32)
        nw = int(np.ceil(w1 / 32.0) * 32)
        if (nh, nw) != (h1, w1):
            img = cv2.resize(img, (nw, nh))
        # 总缩放比例（原图 → 模型输入）
        scale_x = nw / max(w, 1)
        scale_y = nh / max(h, 1)

        x = img.astype(np.float32) / 255.0
        x = x.transpose(2, 0, 1)[None]
        prob = self.sess.run(None, {'x': x})[0][0, 0]  # H,W 概率图
        thr_map = cv2.threshold(prob, thr, 1, cv2.THRESH_BINARY)[1].astype(np.uint8)
        # [修复] DB 后处理：膨胀连接断裂笔画（缺此步会把文字检测成碎片，框只框住局部）
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        thr_map = cv2.dilate(thr_map, kernel, iterations=3)

        contours, _ = cv2.findContours(thr_map, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        boxes = []
        for c in contours:
            area = cv2.contourArea(c)
            if area < 20:
                continue
            rect = cv2.minAreaRect(c)
            rw, rh = rect[1]
            if min(rw, rh) < 3:
                continue
            box = cv2.boxPoints(rect)  # 4 点
            # 还原原图坐标
            box = np.array([[p[0] / scale_x, p[1] / scale_y] for p in box])
            boxes.append(box)
        # 按 y 排序（自上而下）
        boxes.sort(key=lambda b: (b[:, 1].min(), b[:, 0].min()))
        return boxes


class TextRecognizer:
    """deepdoc rec.onnx — CRNN 文本识别（CTC 解码）"""

    def __init__(self, model_dir=MODEL_DIR):
        if not _ONNX_AVAILABLE:
            raise RuntimeError("onnxruntime/cv2 未安装，无法使用 DL 模式")
        path = os.path.join(model_dir, 'rec.onnx')
        if not os.path.exists(path):
            raise RuntimeError(f"rec.onnx 不存在: {path}")
        self.sess = ort.InferenceSession(path, providers=['CPUExecutionProvider'])
        self.height = 48
        self.max_width = 512
        # 加载字典 ocr.res（每行一个字符，首行为 blank 占位）
        dict_path = os.path.join(model_dir, 'ocr.res')
        self.chars = []
        if os.path.exists(dict_path):
            raw = open(dict_path, 'rb').read()
            for enc in ('utf-8', 'gbk'):
                try:
                    lines = raw.decode(enc).splitlines()
                    break
                except UnicodeDecodeError:
                    continue
            else:
                lines = raw.decode('gbk', errors='replace').splitlines()
            self.chars = lines

    def _char_at(self, idx):
        if 0 <= idx - 1 < len(self.chars):
            return self.chars[idx - 1]  # 0=blank
        return ''

    def recognize(self, crops, batch_size=16):
        """输入文本框裁剪列表（BGR），返回识别文本列表（batch 内按最大宽 padding）"""
        if not crops:
            return []
        texts = []
        for i in range(0, len(crops), batch_size):
            batch = crops[i:i + batch_size]
            xs = []
            widths = []
            for c in batch:
                if c is None or c.size == 0:
                    continue
                h, w = c.shape[:2]
                if h == 0:
                    continue
                tw = max(4, int(w * self.height / h))
                tw = min(tw, self.max_width)
                widths.append(tw)
                xs.append(c)
            if not xs:
                continue
            # batch 内统一宽度（右侧补白，保持 [0,1] 归一化一致性）
            max_w = max(widths)
            pads = []
            for c, tw in zip(xs, widths):
                r = cv2.resize(c, (tw, self.height))
                if tw < max_w:
                    pad = np.full((self.height, max_w - tw, 3), 255, dtype=np.uint8)
                    r = np.concatenate([r, pad], axis=1)
                pads.append(r.astype(np.float32).transpose(2, 0, 1) / 255.0)
            x = np.stack(pads)
            out = self.sess.run(None, {'x': x})[0]  # N,T,6625
            for o in out:
                ids = o.argmax(-1)
                chars = []
                prev = -1
                for idx in ids:
                    if idx != prev and idx != 0:
                        ch = self._char_at(int(idx))
                        if ch:
                            chars.append(ch)
                    prev = idx
                texts.append(''.join(chars))
        return texts


# ════════════════════════════════════════════════════════════════
# DocLayout-YOLO 版面分析（YOLOv10，DocStructBench 微调，2024 上海AI Lab）
# 模型: models/doclayout_yolo/doclayout_yolo_docstructbench_imgsz1024.onnx
# ════════════════════════════════════════════════════════════════

_DOCLAYOUT_NAMES = [
    'title', 'plain text', 'abandon', 'figure', 'figure_caption',
    'table', 'table_caption', 'table_footnote', 'isolate_formula', 'formula_caption',
]


class DocLayoutAnalyzer:
    """DocLayout-YOLO 版面分析（替换 deepdoc layout，YOLOv8 → YOLOv10 架构）

    类别: title / plain text / figure / table / formula / caption 等 10 类
    """

    def __init__(self, model_dir=None):
        if not _ONNX_AVAILABLE:
            raise RuntimeError("onnxruntime/cv2 未安装")
        model_dir = model_dir or os.path.join(MODEL_DIR, '..', 'doclayout_yolo')
        path = os.path.join(model_dir, 'doclayout_yolo_docstructbench_imgsz1024.onnx')
        if not os.path.exists(path):
            raise RuntimeError(f"DocLayout-YOLO onnx 不存在: {path}")
        self.sess = ort.InferenceSession(path, providers=['CPUExecutionProvider'])
        self.stride = 32

    @staticmethod
    def _resize_and_pad(image, new_shape=1024):
        """等比缩放 + 居中填充到 stride 倍数（YOLO 惯例，灰底 114）"""
        h, w = image.shape[:2]
        if isinstance(new_shape, int):
            new_shape = (new_shape, new_shape)
        new_h, new_w = new_shape
        r = min(new_h / h, new_w / w)
        resized_h, resized_w = int(round(h * r)), int(round(w * r))
        image = cv2.resize(image, (resized_w, resized_h), interpolation=cv2.INTER_LINEAR)
        pad_w = (new_w - resized_w) % 32
        pad_h = (new_h - resized_h) % 32
        top, bottom = pad_h // 2, pad_h - pad_h // 2
        left, right = pad_w // 2, pad_w - pad_w // 2
        return cv2.copyMakeBorder(image, top, bottom, left, right,
                                  cv2.BORDER_CONSTANT, value=(114, 114, 114))

    def analyze(self, img, conf_thr=0.25):
        """输入 BGR 图像（cv2 读取），返回区域列表
        [{'bbox':[x1,y1,x2,y2], 'cls':int, 'conf':float, 'label':str}] 图像坐标（y 向下）
        """
        orig_h, orig_w = img.shape[:2]
        pix = self._resize_and_pad(img, 1024)
        x = pix.transpose(2, 0, 1)[None].astype(np.float32) / 255.0
        new_h, new_w = x.shape[2:]
        preds = self.sess.run(None, {'images': x})[0]
        preds = preds[preds[..., 4] > conf_thr]
        if len(preds) == 0:
            return []
        # 坐标还原（参考官方 inference.py scale_boxes）
        gain = min(new_h / orig_h, new_w / orig_w)
        pad_x = round((new_w - orig_w * gain) / 2 - 0.1)
        pad_y = round((new_h - orig_h * gain) / 2 - 0.1)
        boxes = preds[..., :4]
        boxes = (boxes - np.array([pad_x, pad_y, pad_x, pad_y])) / gain
        results = []
        for box, p in zip(boxes, preds):
            x1, y1, x2, y2 = [float(v) for v in box]
            cls = int(p[5])
            results.append({
                'bbox': [x1, y1, x2, y2],
                'cls': cls,
                'conf': round(float(p[4]), 3),
                'label': _DOCLAYOUT_NAMES[cls] if 0 <= cls < len(_DOCLAYOUT_NAMES) else 'other',
            })
        return results


# ════════════════════════════════════════════════════════════════
# exe OCR 引擎封装（rapid / fast）
# ════════════════════════════════════════════════════════════════

class RapidOCRNetEngine:
    """rapidocr 库直连（PP-OCRv6 onnx，2025-2026 最新），精度最高，无 exe 进程
    依赖: pip install rapidocr（自带 PP-OCRv6 det/rec/cls onnx 模型）
    """

    def __init__(self):
        try:
            from rapidocr import RapidOCR
        except ImportError:
            raise RuntimeError("rapidocr 未安装: pip install rapidocr")
        self.engine = RapidOCR()

    def run(self, img_path, min_score=0.3):
        """识别图片路径，返回 [{'text':str, 'box':[[x,y]×4], 'score':float}]"""
        res = self.engine(img_path)
        items = []
        if res is None:
            return items
        boxes = res.boxes if hasattr(res, 'boxes') else []
        txts = res.txts if hasattr(res, 'txts') else []
        scores = res.scores if hasattr(res, 'scores') else []
        for box, text, score in zip(boxes, txts, scores):
            text = (text or '').strip()
            if text and score >= min_score:
                box_list = box.tolist() if hasattr(box, 'tolist') else box
                items.append({
                    'text': text,
                    'box': box_list,
                    'score': float(score),
                })
        return items


class PaddleOCREngine:
    """封装 PaddleOCR-json.exe（fast 模式）"""

    def __init__(self, exe_path=None):
        self.exe = exe_path or _PPOCR_EXE
        self._api = None

    def _get_api(self):
        if self._api is None:
            sys.path.insert(0, _CAD_TOOLS)
            from PPOCR_api import GetOcrApi
            self._api = GetOcrApi(self.exe)
        return self._api

    def run(self, img_path, min_score=0.3):
        """识别图片路径，返回 [{'text':str, 'box':[[x,y]×4], 'score':float}]"""
        if not self.exe or not os.path.exists(self.exe):
            raise RuntimeError(f"PaddleOCR-json 不存在: {self.exe}")
        api = self._get_api()
        res = api.run(img_path)
        items = []
        if res and res.get("code") == 100:
            for it in res.get("data", []):
                text = (it.get("text") or "").strip()
                score = it.get("score", 0)
                if text and score >= min_score:
                    items.append({
                        "text": text,
                        "box": it.get("box", []),
                        "score": score,
                    })
        return items


class RapidOCREngine:
    """封装 RapidOCR-json.exe（rapid 模式）"""

    def __init__(self, exe_path=None):
        self.exe = exe_path or _RAPIDOCR_EXE
        self._api = None

    def _get_api(self):
        if self._api is None:
            sys.path.insert(0, _CAD_TOOLS)
            from RapidOCR_api import OcrAPI
            self._api = OcrAPI(self.exe)
        return self._api

    def run(self, img_path, min_score=0.3):
        if not self.exe or not os.path.exists(self.exe):
            raise RuntimeError(f"RapidOCR-json 不存在: {self.exe}")
        api = self._get_api()
        res = api.run(img_path)
        items = []
        if res and res.get("code") == 100:
            for it in res.get("data", []):
                text = (it.get("text") or "").strip()
                score = it.get("score", 0)
                if text and score >= min_score:
                    items.append({
                        "text": text,
                        "box": it.get("box", []),
                        "score": score,
                    })
        return items


# ════════════════════════════════════════════════════════════════
# RapidTable SLANet 表格结构识别
# ════════════════════════════════════════════════════════════════

class TableRecognizer:
    """RapidTable SLANet 表格结构识别（PDF 场景，无图形线时用）

    依赖: pip install rapid_table（自带 slanet-plus onnx，内嵌 OCR）
    输出: HTML 表格字符串
    """

    def __init__(self):
        try:
            from rapid_table import RapidTable, RapidTableInput, ModelType
        except ImportError:
            raise RuntimeError("rapid_table 未安装: pip install rapid_table")
        self.engine = RapidTable(RapidTableInput(model_type=ModelType.SLANETPLUS))

    def recognize(self, img):
        """输入 BGR 表格区域图像，返回 HTML 表格字符串（失败返回 None）"""
        try:
            result = self.engine(img)
            htmls = getattr(result, 'pred_htmls', [])
            return htmls[0] if htmls else None
        except Exception:
            return None


# ════════════════════════════════════════════════════════════════
# PDF 解析主类
# ════════════════════════════════════════════════════════════════

def _sanitize(obj):
    """递归把 numpy 类型转原生（JSON 序列化兜底）"""
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize(v) for v in obj]
    if isinstance(obj, np.floating):
        return float(obj)
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    return obj

class DocAnalyzer:
    """PDF 图纸解析主类：fitz 文字提取 + 三模式 OCR 增强 + layout 版面分析"""

    # 强语义关键词（浓缩正文检测，避免误触发 OCR）
    STRONG_KWS = ["混凝土", "强度", "钢筋", "荷载", "抗震", "等级", "保护层",
                  "耐火", "防水", "桩基", "砌体", "砂浆", "锚固", "箍筋", "梁", "板厚"]

    def __init__(self, pdf_path, ocr_mode='fast'):
        import fitz
        self.pdf_path = pdf_path
        self.ocr_mode = ocr_mode
        self.doc = fitz.open(pdf_path)
        self.layout_analyzer = None
        self.text_detector = None
        self.text_recognizer = None
        self._ocr_engine = None
        self._table_recognizer = None
        self._table_regions = []  # [{page_idx, bbox}] 版面分析检出的表格区域（渲染图坐标）

    def _get_layout_analyzer(self):
        """版面分析：优先 DocLayout-YOLO（YOLOv10），fallback deepdoc layout（YOLOv8）"""
        if self.layout_analyzer is None:
            try:
                self.layout_analyzer = DocLayoutAnalyzer()
            except Exception:
                try:
                    self.layout_analyzer = LayoutAnalyzer(MODEL_DIR)
                except Exception as e:
                    print(f"  ⚠️ 版面分析不可用: {e}")
        return self.layout_analyzer

    def _get_dl_pipeline(self):
        """惰性初始化 det+rec 推理器"""
        if self.text_detector is None:
            try:
                self.text_detector = TextDetector(MODEL_DIR)
                self.text_recognizer = TextRecognizer(MODEL_DIR)
            except Exception as e:
                print(f"  ⚠️ DL 文本识别不可用: {e}")
                self.text_detector = None
                self.text_recognizer = None
        return self.text_detector, self.text_recognizer

    def _get_table_recognizer(self):
        """惰性初始化 SLANet 表格识别器"""
        if self._table_recognizer is None:
            try:
                self._table_recognizer = TableRecognizer()
            except Exception as e:
                print(f"  ⚠️ SLANet 表格识别不可用: {e}")
        return self._table_recognizer

    def _collect_table_regions(self, layout_regions, page_idx):
        """从版面分析结果收集表格区域（DocLayout-YOLO table 类，过滤小框）"""
        for r in layout_regions or []:
            if r.get('label') != 'table':
                continue
            bbox = r.get('bbox') or [0, 0, 0, 0]
            w = bbox[2] - bbox[0]
            h = bbox[3] - bbox[1]
            if w < 100 or h < 40:  # 过滤过小误检
                continue
            self._table_regions.append({'page_idx': page_idx, 'bbox': bbox})

    def _recognize_tables(self):
        """对收集的表格区域执行 SLANet 识别，返回表格列表"""
        if not self._table_regions:
            return []
        recognizer = self._get_table_recognizer()
        if recognizer is None:
            return []
        import fitz
        tables = []
        for reg in self._table_regions:
            try:
                page = self.doc[reg['page_idx']]
                pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
                img_path = os.path.join(tempfile.gettempdir(), f"_table_{reg['page_idx']}.png")
                pix.save(img_path)
                try:
                    img = cv2.imdecode(np.fromfile(img_path, dtype=np.uint8), cv2.IMREAD_COLOR)
                    if img is None:
                        continue
                    x0, y0, x1, y1 = [int(v) for v in reg['bbox']]
                    x0, y0 = max(0, x0 - 4), max(0, y0 - 4)
                    x1, y1 = min(img.shape[1], x1 + 4), min(img.shape[0], y1 + 4)
                    crop = img[y0:y1, x0:x1]
                    if crop.size == 0:
                        continue
                    html = recognizer.recognize(crop)
                    if html:
                        tables.append({'name': f'SLANet表格_页{reg["page_idx"] + 1}', 'html': html})
                        print(f"  ✅ 表格识别: 页{reg['page_idx'] + 1} ({x1 - x0}x{y1 - y0}px)")
                finally:
                    try:
                        os.remove(img_path)
                    except Exception:
                        pass
            except Exception as e:
                print(f"  ⚠️ 表格识别跳过: {e}")
        return tables

    def _get_ocr_engine(self):
        """按模式返回 OCR 引擎"""
        if self._ocr_engine is None:
            if self.ocr_mode == 'v6':
                self._ocr_engine = RapidOCRNetEngine()
            elif self.ocr_mode == 'rapid':
                self._ocr_engine = RapidOCREngine()
            else:
                self._ocr_engine = PaddleOCREngine()
        return self._ocr_engine

    # ── 文字提取 ──────────────────────────────────────────────

    def _extract_fitz_text(self, max_pages):
        """fitz 文字层提取（不 OCR）"""
        import fitz
        all_texts = []
        for page_idx in range(min(len(self.doc), max_pages)):
            page = self.doc[page_idx]
            blocks = page.get_text("dict")["blocks"]
            for block in blocks:
                if block["type"] != 0:
                    continue
                for line in block["lines"]:
                    for span in line["spans"]:
                        text = span["text"].strip()
                        if text:
                            b = span["bbox"]
                            all_texts.append({
                                "type": "text",
                                "text": text,
                                "bbox": [b[0], b[1], b[2], b[3]],
                                "page_index": page_idx,
                                "conf_level": "C1",
                            })
        return all_texts

    def _needs_ocr(self, texts):
        """判定是否需要 OCR 增强"""
        if len(texts) < 20:
            return True, f"PyMuPDF仅提取{len(texts)}字"
        avg_len = sum(len(t["text"]) for t in texts) / max(len(texts), 1)
        if avg_len < 12:
            # 强语义预检：浓缩正文通常含多个强语义词，命中则跳过 OCR
            joined = "\n".join(t["text"] for t in texts)
            hit = sum(1 for kw in self.STRONG_KWS if kw in joined)
            if hit >= 3:
                return False, f"文字{len(texts)}条但平均长度{avg_len:.1f}，命中强语义关键词{hit}个，判为浓缩正文"
            return True, f"文字{len(texts)}条但平均长度{avg_len:.1f}（疑似仅章节标题）"
        return False, ""

    # ── OCR 执行 ──────────────────────────────────────────────

    def _ocr_with_exe(self, page, page_idx):
        """exe 引擎 OCR 单页"""
        import fitz
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
        img_path = os.path.join(tempfile.gettempdir(), f"_dl_ocr_page_{page_idx}.png")
        pix.save(img_path)
        try:
            engine = self._get_ocr_engine()
            items = engine.run(img_path)
            results = []
            for it in items:
                box = it.get("box", [])
                if len(box) >= 4:
                    bbox = [box[0][0], box[0][1], box[2][0], box[2][1]]
                else:
                    bbox = [0, 0, 0, 0]
                results.append({
                    "type": "text",
                    "text": it["text"],
                    "bbox": bbox,
                    "page_index": page_idx,
                    "conf_level": "C2" if it.get("score", 1) < 0.8 else "C1",
                })
            return results
        finally:
            try:
                os.remove(img_path)
            except Exception:
                pass

    def _ocr_with_dl(self, page, page_idx):
        """DL 直连 OCR（det + rec），返回 (文本列表, 版面区域列表)"""
        import fitz
        pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
        img_path = os.path.join(tempfile.gettempdir(), f"_dl_page_{page_idx}.png")
        pix.save(img_path)
        try:
            img = cv2.imread(img_path)
            if img is None:
                return [], []

            texts, layout_regions = [], []
            # 1. 版面分析
            layout = self._get_layout_analyzer()
            if layout is not None:
                try:
                    layout_regions = layout.analyze(img)
                    self._collect_table_regions(layout_regions, page_idx)
                except Exception as e:
                    print(f"  ⚠️ 版面分析失败: {e}")

            # 2. det + rec 文字识别
            detector, recognizer = self._get_dl_pipeline()
            if detector is not None and recognizer is not None:
                boxes = detector.detect(img)
                crops = []
                valid_boxes = []
                for box in boxes:
                    # 透视矫正：按 minAreaRect 转正裁剪（上下加 2px 余量防笔画贴边）
                    rect = cv2.minAreaRect(box.astype(np.float32))
                    angle = rect[2]
                    w, h = rect[1]
                    if w < h:
                        w, h = h, w
                        angle += 90
                    if w <= 2 or h <= 2:
                        continue
                    M = cv2.getRotationMatrix2D(rect[0], angle, 1.0)
                    rotated = cv2.warpAffine(img, M, (img.shape[1], img.shape[0]),
                                             flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
                    x, y = rect[0]
                    x0, y0 = int(max(0, x - w / 2 - 2)), int(max(0, y - h / 2 - 2))
                    x1, y1 = int(min(img.shape[1], x + w / 2 + 2)), int(min(img.shape[0], y + h / 2 + 2))
                    crop = rotated[y0:y1, x0:x1]
                    if crop.size == 0:
                        continue
                    crops.append(crop)
                    valid_boxes.append(box)
                texts_out = recognizer.recognize(crops)
                for box, txt in zip(valid_boxes, texts_out):
                    if not txt.strip():
                        continue
                    xs = [p[0] for p in box]
                    ys = [p[1] for p in box]
                    texts.append({
                        "type": "text",
                        "text": txt,
                        "bbox": [min(xs), min(ys), max(xs), max(ys)],
                        "page_index": page_idx,
                        "conf_level": "C2",
                        "ocr_engine": "dl",
                    })
            return texts, layout_regions
        finally:
            try:
                os.remove(img_path)
            except Exception:
                pass

    # ── 主流程 ────────────────────────────────────────────────

    @staticmethod
    def _normalize_texts(texts):
        """把 bbox 数组格式展开为 top/bottom/x0/x1 平铺字段（merge_paragraphs / build_standard_result 消费格式）"""
        norm = []
        for t in texts or []:
            bbox = t.get('bbox') or [0, 0, 0, 0]
            nt = dict(t)
            nt['x0'] = bbox[0]
            nt['top'] = bbox[1]
            nt['x1'] = bbox[2]
            nt['bottom'] = bbox[3]
            norm.append(nt)
        return norm

    def analyze(self, max_pages=3):
        """解析 PDF：提取 + OCR 增强 + 版面分析 + 标准化输出"""
        all_texts = []
        all_layouts = []
        for page_idx in range(min(len(self.doc), max_pages)):
            page = self.doc[page_idx]
            page_texts = self._extract_fitz_text(page_idx + 1)
            need_ocr, reason = self._needs_ocr(page_texts)

            if need_ocr:
                print(f"  ⚠️ 第{page_idx + 1}页: {reason}，触发OCR({self.ocr_mode})...")
                if self.ocr_mode == 'dl' and _ONNX_AVAILABLE:
                    ocr_texts, layout_regions = self._ocr_with_dl(page, page_idx)
                    all_layouts.extend(layout_regions)
                else:
                    try:
                        ocr_texts = self._ocr_with_exe(page, page_idx)
                    except Exception as e:
                        print(f"  ⚠️ {self.ocr_mode} OCR 失败({e})，尝试备用引擎...")
                        try:
                            self._ocr_engine = None
                            self.ocr_mode = 'rapid' if self.ocr_mode in ('fast', 'v6') else 'fast'
                            ocr_texts = self._ocr_with_exe(page, page_idx)
                        except Exception as e2:
                            print(f"  ⚠️ 备用 OCR 也失败: {e2}")
                            ocr_texts = []
                # 去重合并
                existing = set(t["text"] for t in page_texts)
                for t in ocr_texts:
                    if t["text"] not in existing:
                        existing.add(t["text"])
                        page_texts.append(t)
            elif self.ocr_mode == 'dl' and _ONNX_AVAILABLE:
                # 不 OCR 也尝试版面分析（仅布局信息）
                try:
                    pix = page.get_pixmap(matrix=fitz.Matrix(2, 2))
                    img_path = os.path.join(tempfile.gettempdir(), f"_dl_page_{page_idx}.png")
                    pix.save(img_path)
                    try:
                        img = cv2.imread(img_path)
                        if img is not None:
                            layout = self._get_layout_analyzer()
                            if layout is not None:
                                layout_regions = layout.analyze(img)
                                all_layouts.extend(layout_regions)
                                self._collect_table_regions(layout_regions, page_idx)
                    finally:
                        try:
                            os.remove(img_path)
                        except Exception:
                            pass
                except Exception:
                    pass

            all_texts.extend(page_texts)

        # [v2.10] SLANet 表格识别（需在 doc.close 之前，渲染页面用）
        table_htmls = []
        if self.ocr_mode == 'dl' or self._table_regions:
            table_htmls = self._recognize_tables()

        self.doc.close()

        # 规范化 bbox → top/bottom 平铺字段（修复：旧版直接传 bbox 数组导致 merge_paragraphs KeyError）
        norm_texts = self._normalize_texts(all_texts)

        # 标准化输出
        paragraphs_list = merge_paragraphs(norm_texts, max_gap_ratio=0.5)
        paragraphs = paragraphs_to_text(paragraphs_list)
        result = build_standard_result(
            os.path.splitext(os.path.basename(self.pdf_path))[0],
            texts=norm_texts,
            paragraphs=paragraphs,
            ocr_layout={'regions': all_layouts, 'mode': self.ocr_mode} if all_layouts else None,
        )
        result['source'] = {'path': self.pdf_path, 'type': 'pdf'}
        result['metadata']['pages'] = max_pages
        result['metadata']['ocr_mode'] = self.ocr_mode
        if table_htmls:
            result.setdefault('tables', []).extend(table_htmls)
        return _sanitize(result)
