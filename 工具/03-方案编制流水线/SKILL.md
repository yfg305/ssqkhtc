---
name: 施工方案编制流水线
description: 全自动方案编制（模板驱动+随补随更+断点续传）。5步流程：填表→方案清单→大纲→内容填充→Word输出。需配图位置标记【插入图片：关键词】占位符，由建人格调度06统一配图。
compatibility:
  require_tools:
    - Agent
    - Bash
    - Read
    - Write
    - Edit
    - Glob
---

# 施工方案编制流水线

## 启动条件
用户触发关键词"编制方案/施工方案/方案清单/专项方案/施组"。两种模式：
- **模板驱动**（推荐）：用户填项目信息登记表，自动编制
- **自动填表**（新）：图纸解析完成后，自动从成果提取项目信息填入登记表
- **直接给资料**：用户直接提供项目概况，整理后走流程

## 智能生成模式（v2.3，推荐）

**通用方案生成引擎（数据驱动，一个引擎吃所有模板）**：

```bash
py scripts/scheme_generator.py <full_project_data.json> --template 外墙脚手架 --out 方案.md  # 单个方案
py scripts/scheme_generator.py <full_project_data.json> --all --project 项目名   # 按危大判定一键生成全部
py scripts/scheme_generator.py --list        # 列出可用模板
```

**方案模板库**：`references/方案模板/*.json`（12 个：施组/深基坑/高支模/脚手架/塔吊/钢筋/混凝土/防水/幕墙/钢结构/机电/装饰装修）
- **新方案类型 = 新增一个模板 JSON，不写代码**（章节+内容要点+篇幅）
- 模板章节来源：《常见施工方案大纲模板.md》

**LLM 多通道自动切换**（`scripts/content_generator.py` 提供 call_llm 基础能力）：
- 主通道：**Agnes agnes-2.5-flash**（稳定、无限制）
- 备用通道：**OpenCode Go deepseek-v4-flash**（订阅制，可能限流）
- 任一通道失败自动切换；空内容也判失败

**数据准备**：`full_project_data.json` 现在由脚本生成，不再靠人工拼：

```bash
py scripts/build_full_project_data.py \
  --excel <项目信息登记表.xlsx> \
  --project-info <project_info.json> \
  --out full_project_data.json
```

- 数据源：登记表 xlsx（人工填写，权威）优先，`project_info.json`（01 图纸提取）只补空缺字段
- 校验：`py scripts/build_full_project_data.py --check full_project_data.json` 验证是否满足 build_context 契约
- 在 `run_workflow.py` 中对应 **stage 03d**（数据准备），位于 02 与 03t 之间

> **数据契约**（2026-10-24 修定）：`build_context()` 要求 `project` 为 **dict**、`buildings` 为 **list**、
> `structure/geology/mep` 为 **dict**。而 01 图纸解析产物（project_data.json schema v1.1）的 `project`
> 是**字符串**（项目名），两者不能直接对接——此前直接喂会抛
> `AttributeError: 'str' object has no attribute 'items'`。现已在 `build_context()` 中做类型容错降级，
> 但正式流程仍应走 `build_full_project_data.py` 生成完整数据。

> ⚠️ 教训：**不为每个方案写生成脚本**（曾为施组/脚手架各写一个，已废弃）。方案=通用引擎+模板 JSON，两者解耦。

## 5步流水线

| 步骤 | 动作 | 产出 |
|:----:|------|------|
| 0 | 接收输入→确定项目名→备份原资料→读登记表 | `00_user_input/` |
| 1 | 基于登记表生成方案清单 | `02_scheme_list/` |
| 2 | 逐方案生成三级大纲+关键参数 | `03_outlines/` |
| 3 | 引用图纸数据+规范逐章填充 | `04_content/` |
| 4a | 方案自检：`py scripts/scheme_selfcheck.py 04_content/<方案>.md --project <项目路径>` | 自检报告 |
| 4b | 校核（规范引用/参数一致性/占位符完整性）→ 转Word **双版本** | `05_word_docs/*_内部版.docx + *_交付版.docx` |

**[v2.2] 双版本输出**：`py scripts/md_to_docx.py <04_content> <05_word_docs> --project <项目名> --dual`
- `*_内部版.docx`：保留【来源：xxx】标注，供内部审核/审计
- `*_交付版.docx`：去除标注的正式方案，可交付业主/监理

**断点续传**（含哈希防过期）：每步完成更新 `_progress.json`。
  恢复时先执行 `py scripts/hash_check.py auto <项目路径>` 查验上游数据是否变更：
  - 哈希一致 → 直接从断点继续
  - 哈希不一致 → 自动重载project_data.json和有效规范清单，标记依赖步骤需重跑

## 自动填表模式（新增：图纸解析成果 → 登记表）

在标准5步流程前，可先自动生成登记表，省去人工填表：

```
01图纸解析引擎跑完全部图纸 → 项目级汇总 project_data.json
        ↓
py scripts/extract_project_info.py <项目级汇总或解析输出目录> --out project_info.json
        # 提取技能：从成果中提取中立字段（图签/表格/总说明分层），不碰模板
        ↓
py scripts/fill_template.py project_info.json --template references/项目信息登记表模板.xlsx
        # 填写工具：按 references/template_mapping.json 映射填进模板
        ↓
项目信息登记表（自动填写）.xlsx + 填写说明报告
```

**设计原则**（提取与填写解耦）：
1. `extract_project_info.py` 只负责从解析成果提取事实，输出中立字段名，不知道模板长什么样
2. `references/template_mapping.json` 承载"中立字段→模板标签"映射，模板换版只改映射表
3. 三层提取：汇总字段直取（置信度最高）→ 图签/表格结构化提取 → 文本正则兑底
4. 宁缺毋滥：提取不到就留空待人工，不填错误值
5. 每个字段记录来源（图纸+置信度），输出填写说明报告供人工复核

**输入兼容**：
- 项目级汇总 project_data.json（pages 形态 / 键值汇总形态）
- 单图 *_data.json 系列（目录自动扫描聚合）

**填写说明报告**会列出：已填写字段（含来源）、已提取但模板无对应项、留空待人工项。

## 占位符模式（配图由建人格调度）

C仅负责标记占位符，不执行配图。

```
C填充时在需配图位置标记：【插入图片：关键词】
→ Word文档含占位符，由建人格统一调度06-智能配图工具
  06工具：扫描全文 → 细部做法库匹配关键词 → 嵌入图片
→ 图片嵌入完毕 → 交付D验证图片相符性
→ 匹配失败时，建人格保留【图片待定】标记，文字描述兜底
```

> 注意：`scripts/match_detail_images.py` 脚本已迁至 `06-智能配图/` 目录，
> 不再属于03工具范围。

## 新增脚本说明

| 脚本 | 用途 | 调用时机 |
|------|------|----------|
| `scripts/hash_check.py` | 断点哈希校验，对比上游数据一致性 | 恢复时自动调用 |
| `scripts/scheme_selfcheck.py` | 方案自检（7项：大纲完整/参数匹配/规范版本/尺寸逻辑/占位符/危大触发/参数溯源） | 步骤4a |
| `scripts/scheme_trigger.py` | 危大工程参数触发判定（住建部37号令，专家论证级别） | 步骤1 方案清单生成前 |
| `scripts/calc_check.py` | 方案参数化验算（高支模立杆轴力/步距上限/混凝土强度） | 步骤4a 后 |
| `scripts/md_to_docx.py` | MD→Word（--dual 双版本：内部版带标注/交付版去标注） | 步骤4b |
| `scripts/content_generator.py` | **内容生成引擎**：LLM 逐章生成方案（多通道自动切换） | 步骤3 内容填充 |

## 接口契约

| 输入 | 来源 | 路径 |
|------|------|------|
| 图纸解析数据 | A调用01工具 | `_图纸解析/project_data.json` |
| 资料汇编 | B检索 | `_资料汇编/` |
| 有效规范清单 | 建人格维护（须为现行版） | `_事实层/有效规范清单.md` |
| 完整项目数据 | 登记表+图纸合并 | `full_project_data.json` |

| 产出 | 路径 | 格式 |
|------|------|:----:|
| 方案Word文档（双版本） | `_方案编制/{方案名}_内部版.docx / _交付版.docx` | .docx |
| 交付PDF | `_方案编制/{方案名}_交付版.pdf`（Word COM 导出） | .pdf |
| 中间Markdown | `_方案编制/{方案名}.md` | MD |

## 重点约束

1. 启动门限：原始可用→搭框架；验证可用→填核心参数
2. 引用规范必须来自有效规范清单.md（**现行版**），标注编号+条款号+核查日期
3. 图片匹配失败用文字描述兜底
4. D审核退回上限2轮
5. **LLM 生成失败自动切换通道**（Agnes ↔ OpenCode Go），连续失败跳过章节事后补
6. Word文档含封面页（项目名/方案名/编制/审核/审批人占位）
7. **交付前必须过自检**（scheme_selfcheck）——❌ 错误为硬拦截，⚠️ 警告须人工确认

---

## LLM API 配置与换机恢复（重要）

**两个 API 的配置统一在 `技术部/_配置/llm_api.json`**（不硬编码在脚本里）：

| Provider | 用途 | key 位置 |
|----------|------|---------|
| **Agnes**（主） | 方案生成用 `agnes-2.5-flash`；标题栏看图用 `agnes-2.0-flash` | `llm_api.json → providers.agnes` |
| **OpenCode Go**（备） | 方案生成备用 `deepseek-v4-flash`（订阅制，可能限流，需浏览器 UA） | `llm_api.json → providers.opencode_go` |

**换电脑/重装恢复步骤**：
1. 从备份恢复 `技术部/_配置/llm_api.json`（备份：`H:\aiyfg\backups\技术部图纸解析引擎-20260810.zip` 及 F 盘副份）
2. 脚本自动读取（content_generator 优先读 llm_api.json，无则用内置默认）
3. 01 引擎的标题栏 VLM 读的是 `01-图纸解析引擎/config.json → vl_api` 段（需同步填 Agnes 配置）
4. 验证：`python 技术部/_脚本/check_workspace.py`

> ⚠️ llm_api.json 含 API key，属敏感文件，只随备份保存，勿外发/勿传公开仓库。

---

## 防复发问题清单（实战沉淀 2026-08-10，v2.2/v2.3）

> 以下问题均已在 S2地块施工组织设计实战中发现并解决，**遇到同类问题直接按此处理，不再排查**。

### 1. LLM 生成通道问题

| 问题 | 表现 | 解决方案 |
|------|------|---------|
| **deepseek 返回空 content** | 通道报 OK 但 0 字（reasoning 挤占 max_tokens） | call_llm 判空视为失败 → 自动切换 Agnes |
| **OpenCode Go 限流** | 连续请求后 403/超时 | 多通道配置：Agnes 主 + OpenCode Go 备，自动切换 |
| **Agnes 路径 403** | base_url 缺 `/v1` | Agnes 用 `https://api.agnes-ai.cn/v1`（OpenAI 兼容） |
| **无 UA 被拦截 403** | Cloudflare 防护（OpenCode Go） | 请求头带 `User-Agent: Mozilla/5.0`；Agnes 不需要 |
| **Agnes 模型选择** | agnes-image-2.1-flash 是纯生成模型，chat 不可用 | 文本/多模态用 `agnes-2.5-flash`（实测稳定）；看图用 agnes-2.0-flash |

### 2. 规范引用时效（LLM 幻觉与旧版）

| 问题 | 解决方案 |
|------|---------|
| LLM 引用**已废止旧版规范**（如 JGJ 130-2011、JGJ 46-2005、GB 50242-2002） | 自检拦截（❌）→ 替换为现行版（JGJ/T 130-2024、JGJ/T 46-2024、GB 50242-2023） |
| LLM **幻觉规范号**（TC6012/BX1/DX001 等不存在编号） | 自检拦截 + 清理；生成 prompt 应约束"只引用有效规范清单中的规范" |
| 设备型号误判为规范号（QTZ塔吊/SC升降机/HRB钢筋/ZL装载机/DN管径/C30强度/PM指标） | scheme_selfcheck 的 NON_SPEC 排除列表（持续补充） |
| 规范清单外引用 | **降级为 ⚠️ 警告**（清单可能不全），已废止才是 ❌ 错误 |
| GB 550xx 强制规范表格式不同（实施日期列） | 清单提取需兼容两种表格式（状态列"现行/废止" + 日期列） |
| 有效规范清单必须**现行版** | 从《现行建筑规范标准目录.md》提取现行版重建；旧版规范（JGJ 130-2011 等）不得写入 |

### 3. 大纲与结构

| 问题 | 解决方案 |
|------|---------|
| 施工组织设计与专项方案章节用词不同 | 大纲必需章节支持同义词：施组用"主要施工方案选择"，专项方案用"施工方法" |
| GB/T 50502 版本 | 引用 **GB/T 50502-2009**（现行版）。⚠️ 系统内曾出现"2025 版"表述，经核实 2025 版不存在（2024-10 才发起修订征集），属幻觉传播，白名单以 2009 为准 |

### 4. 内容生成

| 问题 | 解决方案 |
|------|---------|
| 方案内容少（25万m²项目才 8 页） | 用 scheme_generator.py LLM 逐章生成（实测 91~93 页）；数据要合并登记表+图纸（full_project_data.json） |
| **每个方案写一个生成脚本（错误模式）** | **已废弃**。统一用 scheme_generator.py 通用引擎 + references/方案模板/*.json（12 个模板）。新方案=加模板 JSON，不写代码 |
| 单体明细缺失 | 登记表模板有完整单体数据（面积/层数/高度），提取进 full_project_data |
| 生成章节失败（限流/超时） | 失败章节事后补（--template 重跑）；单章重试 3-4 次+等待；多通道自动切换 |
| 危大方案触发后未自动生成 | `--all` 联动 scheme_trigger：触发名 ↔ 模板 trigger 匹配，一键生成全部 |

### 5. 双版本输出

| 问题 | 解决方案 |
|------|---------|
| 方案带【来源：xxx】标注不能对外 | md_to_docx.py `--dual`：内部版（保留标注）+ 交付版（去除标注） |
| 行内标注（参数来源：xx）残留 | 交付版正则同时清除 `【来源】`块 + `（参数）来源：`行内标注 |
| docx→PDF | Word COM 导出（`SaveAs wdFormatPDF=17`）；先杀残留 WINWORD 进程再导出避免 RPC 失败 |
| **md_to_docx 单文件模式报 PermissionError** | [v2.3 已修] 旧版把输出**目录**当 docx_path 传（`doc.save(目录)` 崩溃）；应构造 `{stem}.docx` 文件路径 |

### 6. 智能配图（06/07）

| 问题 | 解决方案 |
|------|---------|
| 参考资料 junction 悬空（目标被移动） | 目标目录移动后 junction 失效（is_dir=False）；改为**实体目录**（2建/3参考资料 内容已并入 技术部/参考资料） |
| 细部做法图集丢失 | F 盘素材库有完整源（`_素材库/03-施工资料大包/.../细部做法工艺图解11册` 14 册），已恢复 |
| 扫描版图集无法全文搜关键词定位页 | 渲染候选页用视觉确认（read 看图）；正文页（p40+）多为节点图+工艺说明页 |
| 配图匹配不到（图片库无对应关键词） | 引擎标【图片待定】不编造（设计行为）；建图库时文件名/分类写清可检索关键词 |
| **配图来源单一（仅本地图库）** | [v2.3] 四通道：①图库 ②**历史方案图片库**（F盘已审核方案，4591张）③图集按需提取（大模型定位页码）④网络搜索（多引擎+VLM确认）；配图引擎 --use-spec / --use-web |
| 历史方案图片库 | 从 F:\项目工具台（S2地块方案 829张）+ F:\技术知识体系\01施组（范本/专家论证方案 3754张）提取；清理 WMF/EMF 伪装图后有效 3329 张；`scripts/extract_scheme_images.py` 可继续扩充 |
| **图片以方案名命名无法按内容查找** | [v2.3 已修] `scripts/label_images.py`：VLM（agnes-2.0-flash）识别图片内容 → 按内容命名文件 + 打 labels 标签；配图引擎 match_image 搜索含 labels。实测「连墙杆」命中「剪力墙/连墙杆/脚手架/预埋管」图 ✅ |
| **docx 提取的 WMF/EMF 伪装图**（魔数异常，VLM/配图无法用） | [v2.3 已修] extract_scheme_images.py 提取时校验魔数（PNG/JPEG/GIF 才入库）；已清理 1254 张异常图；label_images 跳过非标图 |
| 全库批量识别耗时 | 3329 张 VLM 识别约 2 小时（限速防限流），分批跑：`label_images.py --category 脚手架 --limit 100 --rename` |
| **资料检索分散（文件/图集/方案/图片/规范各一个索引）** | [v2.3] 02 工具新增 `search_all.py` 统一多源检索：一次搜索全覆盖五源（实测「连墙件」→ CAD构造图+方案+图片 15 条）；B 角色主用此入口 |
| **LLM 分类匹配选错图**（如连墙件选到计算书力学图） | [v2.3 已修] match_image_llm：LLM 选分类后，类内 VLM 确认遍历（前8张，第一张通过的返回）——实测正确拒绝企业logo/效果图/地图，选到吊篮安全防护图 |
| 网络图是否匹配占位符 | VLM（agnes-2.0-flash）看图确认——实测正确拒绝'堆放管道'、接受'浇筑场景' |
| 网络图版权 | ⚠️ 正式方案优先图库/历史方案/图集（权威）；网络图仅作示意，注意来源 |
| **图集通道 LLM 定位可能不准**（图集无对应专业内容时） | [v2.3 已修] find_spec_image 提取后加 **VLM 确认**：页面内容与关键词不匹配 → 返回 None → 自动落通道4（网络）。实测：连墙件 → 图集定位到模板页 → VLM 拒绝（非连墙件）→ 历史方案/网络找到精准图 |
| **三通道实测（连墙件节点大样）** | ①图库无 ②图集定位到模板对拉螺栓（VLM 拒绝）③网络 VLM 确认'连墙件2步3跨'布置图 ✅ ④历史方案库：悬挑阳台脚手架方案图（脚手架类，最权威）——历史方案图库是首选图源 |
| 06 路径指向 OH-Works | 已修为 `技术部/参考资料`（SKILL/build_index/docstring） |
