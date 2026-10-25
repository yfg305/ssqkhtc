---
name: 01-图纸解析引擎
description: 图纸解析综合调度入口。自动识别上传的文件类型（DWG/DXF/PDF/图片），调度对应的子技能进行解析，输出结构化数据。用户提及"解析图纸""读图""图纸数据"时触发。
---

# 01-图纸解析引擎 — 综合调度

根据文件类型自动调度对应的解析技能：

| 文件类型 | 调度技能 | 技术方案 |
|:--------|:--------|:---------|
| `.dwg` | 01a-图纸解析-CAD | ODA→DXF→ezdxf（主力）或 accoreconsole+LISP（备用） |
| `.dxf` | 01a-图纸解析-CAD | ezdxf 直接读取 |
| `.pdf` | 01b-图纸解析-PDF | PyMuPDF→四模式OCR：v6(PP-OCRv6 rapidocr)/dl(deepdoc)/rapid(RapidOCR-json)/fast(PaddleOCR-json) |
| `.png/.jpg` | 01b-图纸解析-PDF | 同上，三种OCR模式可选 |

## 共享模块

`pipeline_upgrade.py` 提供子技能共用的基础算法：
- 文字排序、段落合并、NMS
- 材料数据提取、尺寸标注提取
- 标准化输出格式 `build_standard_result()`

## 输出路径（接口契约）

所有解析结果写入 `{项目}/_图纸解析/project_data.json`，供后续角色消费：

| 输出项 | 路径 | 格式 | 消费者 |
|--------|------|:----:|:------:|
| 结构化图纸数据 | `{项目}/_图纸解析/project_data.json` | JSON | C（方案编制）、D（审核） |
| 全文文本 | `{项目}/_图纸解析/{图纸名}_全文.txt` | TXT | 人工查阅 |
| 验证报告 | `{项目}/_图纸解析/_验证报告/*.md` | Markdown | A（自检）、D（验证） |

> 项目基础路径为 `{workspace_root}/OH-Works/projects/{项目名}/`
