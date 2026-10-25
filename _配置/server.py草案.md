# server.py 草案（最小可用版本）

> **状态：✅ 已落地（2026-09-20），本草案归档留存，不再更新。**
> **实际结果：** server.py 已上线（9 个工具：init_project / run_workflow / parse_drawing /
> parse_drawing_directory / search_specs / audit_project / delivery_check / get_project_status /
> list_projects），零第三方依赖 stdio JSON-RPC，用 sys.executable 调子脚本绕开 python 不在 PATH 的历史坑。
> 现行实现见 `H:\aiyfg\OH-Works\MCP技术部\server.py`。
>
> 以下为 2026-08-12 草案原文（含当时的问题定位与接口契约，接口契约仍具参考价值）。

**状态：** 待梦路拍板  
**整合时间：** 2026-08-12 19:00  
**整合者：** 建人格  

---

## 问题定位

- **根因：** `H:\aiyfg\OH-Works\MCP技术部\server.py` **存在**（395行），但启动失败
- **失败原因：** MCP配置使用 `python server.py`，但 `python` 不在PATH中
- **现状：** `OH-Works\` 目录仅含 `MCP技术部\` 子目录，其他为空
- **确认：** `H:\aiyfg\技术部\` 是主仓库，工具脚本完整
- **修复方向：** 修正MCP配置中的python路径（使用完整路径或添加PATH）

---

## MCP 配置当前状态

| 连接器 | 状态 | 命令 | 问题 |
|--------|------|------|------|
| tdx-mcp | running ✅ | tdx-mcp.exe | 正常 |
| tdx-mcp-pypi | running ✅ | tdx-mcp.exe | 正常 |
| tushareMcp | running ✅ | streamable-http | 正常 |
| 技术部 | stopped ❌ | python server.py | server.py 不存在 |
| agnes-mcp | running ✅ | agnes_mcp.py | 正常 |

---

## 工具链路径对照

| 工具 | 配置路径 | 实际存在 | 维护者 |
|------|---------|---------|--------|
| 00 工作流 | 工具/00-技术部工作流/SKILL.md | ✅ | 建人格 |
| 01 图纸解析 | 工具/01-图纸解析引擎/main.py | ✅ | A |
| 02 资料检索 | 工具/02-资料检索/scripts/ | ✅ | B |
| 03 方案编制 | 工具/03-方案编制流水线/scripts/ | ✅ | C |
| 04 图纸会审 | 工具/04-图纸会审/scripts/ | ✅ | A |
| 05 审核闭环 | _verify_rules/ | ✅ | D |
| 06 智能配图 | 工具/06-智能配图/scripts/ | ✅ | 建人格 |
| 07 图片采集 | 工具/07-图片采集/scripts/ | ✅ | 建人格 |

---

## server.py 接口契约（已确认）

### 01 图纸解析 — role_c_parse_drawings

**输入：**
```json
{
  "drawing_path": "H:\\path\\to\\图纸.dwg",
  "project_name": "项目名"
}
```

**输出：**
- `H:\\aiyfg\\_图纸解析\\project_data.json`（结构化参数）
- 非标图纸时追加 `_图纸解析\\非标备注.md`（含C1/C2/C3分级）
- 每条输出标注【图号+版次】

**测试用例：**
1. 正常DWG路径 → 生成project_data.json，检查关键参数提取
2. 路径不存在 → 返回错误"图纸文件不存在"
3. 格式不支持 → 返回错误"仅支持DWG/PDF格式"

---

### 02 资料检索 — role_c_retrieve_specs

**输入：**
```json
{
  "query": "规范名称或关键词",
  "type": "国标|行标|地标|企标",
  "region": "全国|具体省市（地标用）",
  "need_status_check": true
}
```

**输出：**
- 规范编号 + 条款号 + 内容摘要
- 状态核查：现行/废止/局部修订（标注修订编号和来源）
- 多来源差异点如实列出，不做取舍
- 检索词清单（命中/未命中）

**测试用例：**
1. 正常查询 → 返回规范信息 + 状态核查结果
2. 规范不存在 → 返回错误"未找到匹配规范"
3. 状态无法确认 → 标注"状态待确认，建议与设计院核实"

---

### 03 方案编制 — role_c_compile_plan

**输入：**
```json
{
  "project_name": "项目名称",
  "input_data": "H:\\aiyfg\\_图纸解析\\project_data.json",
  "template_path": "H:\\aiyfg\\_模板库\\方案章节模板.md",
  "output_path": "H:\\aiyfg\\_方案编制\\xxx方案.docx",
  "chapters": ["第一章 工程概况", "第二章 编制依据", "..."]
}
```

**输出：**
- Word文档（按 `_模板库/输出格式模板.md` 章节结构）
- 核心参数填入情况：已填/待填（标注缺什么）
- 图片嵌入状态：已嵌入/占位（标注图片名）

**测试用例：**
1. 正常路径 → 生成Word，检查章节结构对不对
2. 缺input_data → 返回错误"project_data.json不存在"
3. 缺template → 返回错误"模板文件不存在"

---

### 04-07 工具（待确认）

C建议暂时不占坑，等梦路回来确认范围再补。

---

## 技术实现建议

**协议：** jsonrpc + sys.stdin/stdout（stdio模式）

**最小可用版本：**
- 先实现 `role_c_parse_drawings`，指向 `H:\aiyfg\技术部\工具\01-图纸解析引擎\main.py`
- 其余工具返回"待接入"占位
- server.py 放在 `H:\aiyfg\OH-Works\MCP技术部\server.py`

**完整版本：**
- 实现全部7个工具函数
- 统一的错误处理和日志输出
- 启动时自检工具路径可用性

---

## 验收checklist（D预检）

| 检查项 | 标准 |
|--------|------|
| MCP协议 | jsonrpc + sys.stdin/stdout，stdio模式 |
| 工具函数映射 | role_c_* 命名规范，指向正确路径 |
| 参数传递 | 输入schema清晰，输出格式统一 |
| 错误处理 | 工具缺失时返回明确错误信息，不崩溃 |
| 最小可用 | role_c_parse_drawings 能调通01引擎即算通过 |

---

## 第3轮终审触发链

```
server.py到位 → MCP恢复 → A回填核心参数 → C更新V4 → D出终审
```

**当前阻塞：** MCP stopped，A无法回填混凝土等级/钢筋级别/防雷类别/变压器容量等核心参数。

**第3轮触发条件：**
- MCP恢复 → A回填核心参数 → C更新V4 → D出终审

---

## 待梦路决策

1. **确认主仓库** → `H:\aiyfg\技术部\` 是主仓库，`OH-Works\` 是项目输出目录
2. **修复MCP配置** → 将 `python server.py` 改为完整路径（如 `C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe server.py`）
3. **04-07范围** → 本次是否包含，还是等后续需求再补

**注意：** server.py已完整实现（395行），包含init_project、parse_drawing、search_specs、audit_project、delivery_check、get_project_status、list_projects、run_workflow等8个工具函数。无需重写，只需修复启动配置。

---

**整合备注：**
- A确认：01引擎路径无误，等server.py到位后可直接调用
- B确认：02检索脚本就绪，input/output schema已明确
- C确认：03编译流水线第五章预留完毕，参数一到立刻填
- D确认：第2轮审核已通过，第3轮终审模板就位，等MCP恢复后触发
