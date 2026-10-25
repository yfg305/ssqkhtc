---
name: 01b-图纸解析-PDF
description: PDF 图纸/文档专用解析管线。支持 DL 模型（高精度）和 PaddleOCR-json（快速）两种 OCR 模式，输出结构化数据。用户明确提及"解析PDF""提取PDF""PDF图纸"时触发。
---

# 01b-图纸解析-PDF — PDF 管线

## 三种 OCR 模式

| 模式 | 技术方案 | 精度 | 速度 | 依赖 |
|:----|:--------|:---:|:----|:----|
| `v6`（推荐） | **PP-OCRv6**（rapidocr 库 onnx 直连，2026 最新） | 最高 | 较快 | pip install rapidocr（模型自动下载，~20MB） |
| `dl` | deepdoc ONNX（layout 版面分析 + det+rec） | 高 | 较慢 | onnxruntime, opencv, deepdoc 模型 |
| `rapid` | RapidOCR-json.exe（PP-OCRv4） | 高 | 较快 | 仅需 exe 文件，模型内置 |
| `fast` | PaddleOCR-json.exe v1.4（PP-OCRv3） | 够用 | 快 | 仅需 exe 文件 |

自动降级策略：`v6/dl → rapid → fast`，末位失败报错。

## 处理流程

```
PDF 文件
  │
  ▼ PyMuPDF 渲染为图片
  │
  ├── layout.onnx → 版面分析 → 标题/正文/表格/图片
  │
  └── OCR ──┬─ det+rec.onnx（DL 模式，高精度）
             │
             └─ PaddleOCR-json.exe（快速模式，轻量）
```

## 使用方法

```python
from pdf_analyzer import DocAnalyzer

# v6 模式（推荐，PP-OCRv6 最高精度）
result = DocAnalyzer('图纸.pdf', ocr_mode='v6').analyze(max_pages=3)

# DL 模式（deepdoc onnx + 版面分析）
result = DocAnalyzer('图纸.pdf', ocr_mode='dl').analyze(max_pages=3)

# RapidOCR 模式（PP-OCRv4，精度与速度均衡）
result = DocAnalyzer('图纸.pdf', ocr_mode='rapid').analyze(max_pages=3)

# Fast 模式（PaddleOCR-json v1.4，快速）
result = DocAnalyzer('图纸.pdf', ocr_mode='fast').analyze(max_pages=3)
```

> 命令行入口：`python main.py pdf 图纸.pdf 输出目录 --mode v6|dl|rapid|fast`
> 自动降级：`v6/dl → rapid → fast → 报错`

## 接口契约

| 产出 | 路径 | 格式 |
|------|------|:----:|
| 结构化数据 | `{项目}/_图纸解析/project_data.json` | JSON |
| 全文文本 | `{项目}/_图纸解析/{图纸名}_全文.txt` | TXT |
| 版面布局 | `project_data.json → layout[]` | JSON |

## 依赖安装

```bash
# DL 模式需要
pip install pymupdf onnxruntime opencv-python-headless numpy

# rapid / fast 模式仅需
pip install pymupdf numpy
# + RapidOCR-json.exe / PaddleOCR-json.exe（已内置在 01a-图纸解析-CAD 中）
```

## 日常养护（建人格代管，原角色 A）

建人格负责以下L1日常养护和L2方案切换，不动L3核心代码：
- **deepdoc 模型缺失** → 从 hf-mirror.com 下载 InfiniFlow/deepdoc，放 models/deepdoc/
- **单模式崩溃** → 切备用模式（dl→rapid→fast自动降级）
- **RapidOCR-json 崩溃** → 检查 exe 路径，仍崩溃则换 fast 模式
- **PaddleOCR-json 闪退** → 检查 exe 路径，回退路径在 `_PPOCR_EXE` 变量中
- **onnxruntime 版本冲突** → pip install onnxruntime==1.27.0
- **内存不足** → 降低 max_pages 参数或缩小 Matrix 缩放因子
- **所有模式都走不通** → 升级建人格，不自己改核心代码
