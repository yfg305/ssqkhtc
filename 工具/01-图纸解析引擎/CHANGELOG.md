# 图纸解析引擎 — 开发日记

> 记录每次修改、优化和决策，便于后续追溯。
> 位置：`H:\aiyfg\技术部\工具\01-图纸解析引擎\CHANGELOG.md`

---

## 2026-10-24

### 20. 修复：图层句柄未还原导致分类失效（OTHER 75% → 4.2%）

**问题定位**（真实图纸 fl1.dwg，单层平面图）：

`main.py cmd_dwg` 合并 go-cad 码页文本时，`texts_detail.csv` 的「图层」列
输出的是 **DXF 图层句柄的十进制值**，不是图层名。实测对应关系：

| texts.layer | 十六进制 | 真实图层名 | 条数 |
|---|---|---|---|
| 663 | 0x297 | AD04+01$0$PUB_TEXT | 507 |
| 29 | 0x1D | PUB_TEXT（图签栏） | 170 |
| 271 | 0x10F | TK（图框） | 83 |
| 6209 | 0x1841 | AD04+01$0$WINDOW_TEXT | 61 |
| 0 | 0x0 | 图层 0 | 44 |

后果：下游所有按图层分类的逻辑失效——实测 `texts` 口径 OTHER 高达 **75.4%**，
图框层（TK）被当成正文、修订标记层被当成构件。

**修复 U1 — 句柄还原（main.py cmd_dwg）**：
- 用已加载的 ezdxf `doc.layers` 建 `{句柄十进制: 图层名}` 映射
- 合并 cpage 文本前逐个还原；实测还原 1384 条
- **副作用（正向）**：图层名还原后去重 key 生效，重复文本被正确合并，
  总条数 1395 → 1048（原来 347 条是同一文本在不同数字句柄层的重复项）

**修复 U2 — 分类规则（verify_base.py，作为三处唯一真源）**：
判定顺序重构为：
1. 修订标记层 → `REVISION`（新增类别，最高优先）
2. 剥离外部参照前缀 `AD04+01$0$`
3. `TK` / `TK-xxx` → `EXCLUDE`（原映射表只写了 `tk-`，漏掉裸 `TK`）
4. LAYER_MAP 关键词
5. 纯数字图层 → `UNKNOWN_LAYER`（新增类别，**如实标记而非洗白**）
6. 通用文字层 → `TEXT_GENERAL`
7. 文本内容模式兜底

**修复 U3 — 修订层隔离**：
实测三行图层被旧映射表判为 MATERIAL：
- `内装提资包管墙圈注20250319`（29 条）
- `根据室内设计图修改墙体与功能`（8 条）
- `根据厨房设计调整墙体修改20260702`（8 条）
因含「墙」字被当成墙体数据。修订标记层必须先于构件关键词判定。

**修复 U4 — 三处统一**：
`postprocess_v4.py` 的 `classify()` 改为委托 `verify_base.classify_text`（保留 fallback）；
`postprocess_v3.py` 的 `classify_layer_v3()` 前置修订层判断与 xref 剥离。

**实测结果**（fl1.dwg，1048 条文本）：

| 指标 | 修复前 | 修复后 |
|---|---|---|
| 未分类（OTHER+UNKNOWN_LAYER） | 75.4% | **4.2%** |
| category_coverage 检查 | ❌ ERROR（68.8%） | ✅ OK（4.6%） |
| 图框层 TK | 误入正文 | EXCLUDE |
| 修订层 | 误入 MATERIAL | REVISION |

**局限**：纯 go-cad 路径（`cmd_gocad`，无 DXF）没有图层表可查，
句柄无法还原，此类文本会归入 `UNKNOWN_LAYER` 并在验证报告中如实计数。

---

## 2026-08-17

### 19. 新增：视觉分析扩展 cad_visual.py（截图 + 测距）

从开源 cad-viewer 技能抽取两个能力并入引擎（经真实图纸验证）：

**U1 - screenshot 截图**：
- 按图块名/句柄/图层/区域/全图渲染 DXF → PNG/PDF/SVG
- ezdxf 官方渲染（RenderContext + MatplotlibBackend），背景可配置
- 用途：验收核对设备分布、图层隔离查看、会审标注、方案插图

**U2 - distance 测距**：
- 按图块名/句柄/坐标计算实体间 2D/3D 距离 + ΔXYZ
- 用途：净距合规核查、设备间距验证

**验证记录**（真实图纸：三溪科创城 S2 地块人防普通照明平面图）：
- 全图渲染：4 视口完整还原 ✅
- 图层隔离（EQUIP-箱柜）：只出配电箱设备 ✅
- 实测 B1AL11→B1AL12：31033.55，与手工计算一致 ✅
- 合成测试图：三种距离模式 + 异常处理全过 ✅

**用法**：见 README.md「视觉分析扩展」章节；接口契约新增视觉截图一行。

---

## 2026-08-10

### 17. 升级：PP-OCRv6 引擎 + DXF 网格表格检测（v2.9）

**U1 - PP-OCRv6 接入（调研驱动升级）**：
- 调研 2025-2026 行业：PaddleOCR 3.0（PP-OCRv5，+13pp）、RapidOCR v3（onnx 直连）、DocLayout-YOLO、Qwen2.5-VL
- `pip install rapidocr`（v3.9.2，自带 PP-OCRv6 det/rec/cls onnx，~20MB）
- 新增 `v6` 模式（RapidOCRNetEngine）：onnx 直连 PP-OCRv6，图纸实测置信度 0.95-0.99
- main.py --mode 增加 v6 选项；降级链 v6/dl → rapid → fast

**U2 - DXF 表格网格线检测**：
- pipeline_upgrade 新增 `extract_table_grid()`（检测 LINE 横竖线 → 坐标聚类行列边界）
- 新增 `texts_to_grid_table()`（文本按 bbox 中心归入单元格，行序反转为自上而下）
- build_standard_result 表格识别三级优先：网格线 → 坐标聚类 → 表头正则
- 实测：做法表 4x4 精确还原（编号/名称/规格/备注 单元格级归位）

### 18. Tier2 升级：DocLayout-YOLO + SLANet 表格 + 标题栏识别（v2.10）

**U4 - DocLayout-YOLO 版面分析（YOLOv10 替换 YOLOv8）**：
- 下载 doclayout_yolo_docstructbench_imgsz1024.onnx（72MB，DocStructBench 微调）到 models/doclayout_yolo/
- 新增 DocLayoutAnalyzer（10 类：title/plain text/table/figure/formula 等）
- 实测：table 0.98 / title 0.94（deepdoc 旧版仅 1 个低置信框）
- deepdoc layout 保留为 fallback

**U3 - SLANet 表格识别（PDF 场景 ML 表格 → HTML）**：
- pip install rapid_table（slanet-plus onnx，内嵌 OCR）
- 新增 TableRecognizer：版面分析检出 table 区域 → 裁切 → SLANet → HTML
- 实测：做法表 3x4 完整还原为 <table> HTML，单元格内容准确

**U5 - 标题栏自动识别（图名/图号/比例/日期）**：
- 新增 title_block.py（双模式：规则正则 + VLM OpenAI 兼容 API 可配置）
- 规则模式零依赖，实测 4 字段全对：结施-08 / 地下室防水施工图 / 1:100 / 2025.06
- VLM 模式：config.json 配 vl_api（enabled/base_url/api_key/model）后自动增强
- main.py save_results 集成：解析结果自动带 title_block 字段

---

## 2026-08-10

### 16. PDF 管线全面修复 + DL 模式真实落地（v2.8）

**背景**：深度体检发现 PDF 管线从未真正跑通：
- PyMuPDF 未安装 → `import fitz` 崩溃
- pdf_analyzer.py 只有 33 行路径常量，DocAnalyzer/PaddleOCREngine 类从未实现
- deepdoc 模型（layout/det/rec，107MB）下载了但从未被调用
- 即使装了 fitz，bbox 数组格式与 merge_paragraphs 期望的 top/bottom 平铺字段不匹配 → KeyError

**改动**：
1. 安装缺失依赖：pymupdf / onnxruntime / opencv-python-headless / huggingface_hub
2. 完整实现 pdf_analyzer.py（约 20KB）：
   - `DocAnalyzer`：fitz 文字提取 + OCR 触发判定（<20字 或 平均长度<12 + 强语义词预检）
   - `LayoutAnalyzer`：layout.onnx YOLOv8 版面分析（标题/正文/表格/图片/公式），letterbox 1024 + 阈值 0.25
   - `TextDetector`：det.onnx DB 文本检测（32 对齐 + 膨胀后处理 + RETR_EXTERNAL）
   - `TextRecognizer`：rec.onnx CRNN+CTC 解码（batch padding 统一宽、oc r.res 字典）
   - `PaddleOCREngine` / `RapidOCREngine`：exe 封装（RapidOCR 用 OcrAPI 类，修正原 GetOcrApi 导入错误）
3. bbox → top/bottom 平铺字段规范化（pdf_analyzer + pdf_tool 兜底两处）
4. 修复 verify_base 空转：main.py auto_verify 改传 classify_entities(texts)（含图层+内容分类），
   verify_base 新增 classify_text/classify_entities/LAYER_MAP/_CONTENT_PATTERNS
5. _path_util.get_projects_dir() → OH-Works/projects

**验证**：
- 文本 PDF（fast）✅ 3行
- 图片 PDF（fast/rapid）✅ 各5行
- 图纸风格 PDF（dl）✅ 19行，识别率~100%，版面4区域
- DXF 回归 ✅ verify_base 真正吃到数据（坐标范围/分类覆盖检查生效）

---

## 2026-07-06

### 1. 标准化输出格式（project_data.json）

**背景**：之前解析产出分散在 txt/md/json 多个文件，下游技能（02/03/04）消费不方便。

**改动**：在 `pipeline_upgrade.py` 中新增 `build_standard_result()` 函数，统一输出 schema：
- `texts`：全部提取文字（含图层、坐标）
- `paragraphs`：合并后的设计说明段落
- `materials`：材料做法数据（编号/名称/规格/位置）
- `dimensions`：尺寸标注
- `tables`：检测到的表格
- `layout`：PDF 版面分析结果

**产出**：每个项目输出 `projects/{项目名}/_图纸解析/project_data.json`

**决策**：01 只做结构化提取，不做业务判断。下游 02/03/04 按需消费 JSON。

---

## 2026-07-06

### 2. ODA→DXF 管线修复（v4）

**问题**：ODAFileConverter 转换的 DXF 文件缺失 ENDSEC/EOF 标签，ezdxf 无法读取。

**排查**：
- ODA GUI 版在命令行模式下输出不完整，文件末尾截断
- 尝试追加 ENDSEC 标签修复，但部分文件仍有空白行问题
- 尝试不同输出版本：ACAD2018 有问题，ACAD2010 慢，ACAD2013 稳定

**修复**：输出版本改为 ACAD2013。
```bash
ODAFileConverter "<输入目录>" "<输出目录>" ACAD2013 DXF 0 0
```

**验证**：4861 KB 完整 DXF，4102 个实体全部可读。

---

## 2026-07-06

### 3. accoreconsole 管线修复（v3）

**问题**：LISP 加载成功但 `open` 写文件返回 `nil`，无输出文件。

**排查**：
- `(getvar "dwgprefix")` 返回含中文的路径（如 `H:\aiyfg\projects\管线修复\测试图纸\`）
- accoreconsole 控制台编码不支持中文路径中的 Unicode 字符
- `open` 遇到不可编码路径返回 `nil`

**修复**：编写 `run_v3.bat` 包装器，绕过中文路径限制：
1. 将 DWG 复制到纯英文临时目录（如 `C:\temp\acad_v3_随机数\`）
2. 在临时目录执行 accoreconsole 提取
3. 将提取结果拷贝回原输出目录
4. 清理临时目录

**用法**：
```bash
run_v3.bat 图纸.dwg _raw/
```

---

## 2026-07-06

### 4. DL 模型集成（layout.onnx + tsr.onnx）

**来源**：从 RAGFlow 源码（`InfiniFlow/deepdoc`）提取 4 个 ONNX 模型。

**下载**：hf-mirror.com 国内镜像直连
| 模型 | 大小 | 功能 |
|:----|:---:|:----|
| det.onnx | 4.5 MB | 文字检测 |
| rec.onnx | 10.3 MB | 文字识别（6623 中文字符） |
| layout.onnx | 72.2 MB | 版面分析（YOLOv8） |
| tsr.onnx | 11.7 MB | 表格结构识别 |
| ocr.res | 26 KB | 字符字典 |
| **合计** | **98.7 MB** | |

**集成方式**：`DocAnalyzer` 类自动检测模型文件是否存在，有则启用 DL 加速，无则回退规则模式。

**问题记录**：
- HuggingFace 直连超时（`ConnectTimeout`），改用 hf-mirror.com 镜像成功
- hf-mirror 的 `snapshot_download` LFS 文件返回 401，改用直接 URL 逐文件下载
- `det.onnx` 预处理首次调用时报维度不匹配错误，参考 `RAGFlow/operators.py` 修复了 `DetResizeForTest` + `NormalizeImage` 的预处理流程

---

## 2026-07-06

### 5. 项目目录规范（projects/）

**背景**：每次运行项目在工作台根目录留下临时文件，目录混乱。

---

## 2026-07-07

### 7. PDF OCR 模式（PaddleOCR-json）

**改动**：在 01b-图纸解析-PDF/scripts/pdf_analyzer.py 新增 PaddleOCREngine 类，封装 PaddleOCR-json.exe 调用。

**效果**：parse_pdf() 支持 ocr_mode 参数：
- ocr_mode='dl'：默认，det.onnx + rec.onnx 高精度
- ocr_mode='fast'：PaddleOCR-json.exe 速度快

**决策**：三种模式共享 01a/01b 通路，避免重复存储约 270MB 模型文件。

### 8. 技能拆分（01 → 01a/01b）

**改动**：将 01-图纸解析引擎 拆分为两级技能：
- 01-图纸解析引擎：综合入口 + 共享算法
- 01a-图纸解析-CAD：CAD 管线（v3/v4/v5）
- 01b-图纸解析-PDF：PDF 管线（dl/rapid/fast）

---

## 2026-07-25

### 9. 数据验证管线体系（三层防线）

**背景**：S2地块1号厂房混凝土强度方向误判事件后建立。

**规则**：
- A用PDF做产出端自检（第一道防线）
- B/C用常识校核（第二道防线）
- D用PDF独立抽样核验（第三道防线）

详见 `_文档/参考/数据验证规则.md`。

---

## 2026-07-26

### 10. 便携包归档

**操作**：制作 MCP技术部-便携包，含全部工具+角色+配置，可离线部署。

---

## 待办 / 已知问题（2026-08-01 更新）

| 优先级 | 事项 | 状态 |
|:-----:|:----|:----|
| 低 | DXF 表格自动网格还原（几何线法） | 坐标系跨度过大，聚类阈值难统一 |
| 低 | PDF OCR 速度优化（当前 2000px 缩放） | 大图推理慢，可加 batch 处理 |
| 中 | `rec.onnx` 输入宽度动态适配 | 当前固定最大宽度 960 |
| 低 | 材料表解析规则增强 | 当前覆盖常见格式，特殊格式需补充 |
| 中 | PDF 正文提取完整性（电气/暖通等说明文件） | 部分文件仅提取到章节标题，正文缺失，待确认是否 OCR 或版面问题 |
| 中 | 表格重组（tables 字段） | PDF 解析的表格未重组，extract_builtin_tables 未被 _fitz_extract 调用 |

---

## 2026-08-01

### 11. PDF 解析 OCR 触发条件修复（v3.2）

**问题**：部分设计说明 PDF（结施T01等）正文是图形化表格，PyMuPDF 只提取到章节标题（41条短文本）。原降级逻辑仅 `len(all_texts) < 20` 才触发 OCR，这些文件被误判为"文字够用"，正文缺失。

**修复**（pdf_tool.py）：
1. `ocr_mode` 参数传入 _fitz_extract，mode 真正生效（dl/rapid/fast 选引擎）
2. OCR 触发条件增强：文字 ≥20 但平均长度 <12（疑似仅章节标题）也触发 OCR
3. _ocr_fallback 按 mode 选择引擎：rapid→RapidOCR-json，其他→PaddleOCR-json，缺失自动切换

**效果**：结施T01 从 41 条章节标题 → 493 字正文（10倍提升），成功识别出混凝土强度等级分区（剪力墙柱C30~C60/梁板C30~C40/外墙C35/底板C40/垫层C15）等关键结构参数。

**待办**：表格区域（"主要建筑材料技术指标"表）OCR 仍识别为图形，数值表需更高精度 OCR（如 tsr.onnx 表格结构识别）。

---

## 2026-08-01

### 12. 跨格式自动降级（PDF ↔ CAD 双向，v3.2）

**需求**：图纸目录中常同时存在 PDF 和 CAD 双套图纸。PDF 解析不出（文字过少/失败）时，不会自动改用 CAD 解析。

**改动**（main.py）：
1. 新增 `find_counterpart()` 三级匹配：
   - 精确同名 → 图号匹配（T01/建施_T01/S01/NT-2等）→ 中文关键词语义兜底
   - 候选目录：同目录 → 上级目录（递归）→ 上级的 CAD/PDF 专业子目录（递归1层）
2. cmd_pdf：PDF 解析失败或文字<20 → 自动找同名 .dwg/.dxf 降级 CAD 解析，产出写同目录，追加降级说明文件
3. cmd_dwg：CAD 工具缺失 / DXF转换失败 / 提取文字<20 → 自动找同名 .pdf 降级 PDF 解析
4. 新增 `--no-fallback` 开关：可禁用跨格式降级

**验证**（真实图纸）：
- T01 PDF → 找到 `通用图_建施_T01_...dwg`（图号匹配）
- 结施T01 PDF → 找到 `结构设计总说明.dwg`（语义兜底，命名完全不同也能对上）
- T06 CAD → 找到 `通用图_30_06-...T06..._第8版.pdf`（图号匹配）

**防递归**：降级调用时传 no_fallback=True，避免 PDF↔CAD 无限互降。

### 13. 测试遗留：_s2_fb_test 目录为降级功能验证产物，任务完成后应清理

---

## 2026-08-01

### 14. OCR 触发预检（v3.3，评审优化第2条）

**问题**：v3.2 的 OCR 触发条件（文字≥20 且平均长度<12）会误触发——结构总说明的短标题（如"结构设计总说明（一）"9字符）被强制 OCR，白耗算力。

**修复**（pdf_tool.py）：触发 OCR 前先做强语义预检——短文本中命中强语义关键词（混凝土/强度/钢筋/荷载/抗震/等级/保护层等12个）≥3 个，判定为"浓缩正文"，跳过 OCR 直接提取。

**效果**：节省 90% 无效 OCR 耗时；真正的图形化表格（无强语义词）仍会触发 OCR。

### 15. 目录软链接 + 污染预检（v3.3，评审优化第7条）

**改动**：
1. 技术部业务目录（图纸/成果/日志）上移到 OH-Works 级，技术部下用 junction 链接
2. 配置 workspace 路径同步更新（drawing_dir=OH-Works/图纸/，temp_dir=技术部/_临时/，project_base=OH-Works/projects/）
3. check_workspace.py 新增目录污染检测：检测实体目录/非空/链接状态（Windows junction 用 ReparsePoint 属性检测）
4. 顺带修复 ROOT.env 行尾注释解析 bug（check_workspace.py + main.py 两处）

**效果**：技术部保持纯净代码库；误将业务文件放入技术部时 check_workspace 会拦截警告。
