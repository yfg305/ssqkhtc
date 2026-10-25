---
name: DWG图纸解析器
description: 图纸结构化提取。解析 DWG/DXF/PDF 图纸，输出文字、段落、材料表、尺寸、标题栏等结构化数据（project_data.json）。当用户提到"解析图纸""读图""提取图纸数据""CAD 提取""PDF 图纸识别""解析 DWG"时触发。
compatibility:
  require_tools:
    - Bash
    - Read
---

# DWG 图纸解析器（01 引擎）

**不要自己"看图说话"。** 图纸内容由 01 引擎提取，模型只负责调用与解读；自行描述图纸会编造尺寸、标高、构件编号。

## 入口

```powershell
# 单张
py H:\aiyfg\技术部\_脚本\tech.py parse "图纸\建施-01.dwg" --project 宿舍楼

# 整个目录（批量，逐张报进度）
py H:\aiyfg\技术部\_脚本\tech.py parse "H:\aiyfg\OH-Works\图纸\宿舍楼" --project 宿舍楼

# PDF 可指定 OCR 模式与页数
py H:\aiyfg\技术部\_脚本\tech.py parse "图纸\基础.pdf" --project 宿舍楼 --mode dl --pages 5
```

PDF OCR 模式：`dl`（默认，精度最高）、`rapid`、`v6`、`fast`。

## 产物

| 文件 | 说明 |
|---|---|
| `<项目>/_图纸解析/<图名>_data.json` | 单张图纸的结构化结果 |
| `<项目>/_图纸解析/project_data.json` | 汇总数据（01 引擎产出） |
| `<项目>/_图纸解析/*.md` | 可读摘要（若启用） |

默认输出到 `H:\aiyfg\OH-Works\projects\<项目>\_图纸解析\`；`--out` 可覆盖。

## 调用前检查

```powershell
py _脚本\tech.py doctor
```

01 依赖：`fitz`（PyMuPDF）、`cv2`、`onnxruntime`、`rapidocr-onnxruntime`、`ezdxf`，以及 DWG 转换环境（AutoCAD accoreconsole 或 ODA File Converter）。缺任何一个都会在解析阶段报错——**如实告知用户缺什么，不要绕过引擎手写结论**。

## 解析之后

- 需要项目信息 → `py _脚本\tech.py stage 02 <项目>`（从解析成果提取 `project_info.json`）
- 需要会审 → `py _脚本\tech.py audit <项目>`
- 需要方案 → 先 `stage 03d`（登记表）再 `scheme`

## 常见问题

| 现象 | 处理 |
|---|---|
| `未找到 PDF/DWG/DXF` | 检查目录与扩展名；`.zip` 需先解压 |
| DWG 转换失败 | 确认 ODA File Converter / AutoCAD 是否安装；用 `doctor` 看环境 |
| 表格/材料表缺失 | PDF 可能是扫描件，换 `--mode v6` 或 `dl` 重试 |
| 解析结果字段为空 | 图纸图层不规范；不要手工补数值，标为"图纸未提供" |

## 禁止

- 禁止根据文件名推断层数、面积、结构类型。
- 禁止把上一张图纸的数据套到当前图纸。
- 禁止在缺少解析结果时继续生成方案——那会让整份方案建立在假设上。
