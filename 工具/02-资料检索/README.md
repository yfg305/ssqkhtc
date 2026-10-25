# 02-资料检索

> B角色的工具底座。原为纯检索能力，现补充「成果→登记表」自动填写脚本（2026-08-01 新增，v2.1 升级）。

## 工具链

| 组件 | 说明 | 养护 |
|------|------|:----:|
| **统一检索** | `scripts/search_all.py`：一次搜索覆盖 文件/图集/方案知识库/图片/规范 五源（v2.3） | B |
| 内置搜索能力 | Hanako 平台的 web_search + 文件搜索 | B（异常直接升级） |
| F盘文件索引 | `{workspace_root}/技术部/工具/03-方案编制流水线/file_index.json`（2026-08-10 重建：技术知识体系/项目工具台/AI智能化，~2.2万文件） | B（自主重建，运行 index_files.py） |
| 提取技能 | `scripts/extract_project_info.py`：图纸解析成果 → 中立字段 project_info.json（v2.1：置信度过滤/单位清洗/title_block VLM 联动） | B（规则优化） |
| 填写工具 | `scripts/fill_template.py`：project_info.json → 登记表模板 | B（映射维护） |
| 模板映射表 | `references/template_mapping.json`：中立字段↔模板标签 映射（100 条） | B（模板换版只改这里） |

## 检索流程

```
收到检索指令 → py scripts/search_all.py <关键词> [--source 限定] [--top N]
```

五源全覆盖（v2.3）：
1. **文件**：F盘技术知识体系/项目工具台 文件名（2.2万）
2. **图集**：细部做法 20 册图集目录
3. **方案**：方案知识库 205 方案 447 万字（全文命中带上下文）
4. **图片**：3329 张历史方案图（VLM 内容标签）
5. **规范**：现行建筑规范标准目录

实测：「连墙件」→ 文件(DWG构造图)+方案(编制指南/施组)+图片(剖面图/柱间斜撑) 15 条；「防水卷材」→ 文件+方案+图片+规范 11 条。

## 自动填表流程（B 编制方案前的前置步骤）

```
01图纸解析引擎跑完全部图纸 → 项目级汇总 project_data.json（含 title_block VLM 标题栏）
        ↓
py scripts/extract_project_info.py <成果目录或汇总JSON> --out project_info.json
        # 提取：图签/表格/总说明分层 + title_block VLM 联动（图名/图号/比例/日期/单位）
        ↓
py scripts/fill_template.py project_info.json --template <登记表模板.xlsx> --out 项目信息登记表（自动填写）.xlsx
        # 填写：按 references/template_mapping.json 映射填进模板
        ↓
项目信息登记表（自动填写）.xlsx + _填写说明.md（含来源标注）
```

**使用要点**：
1. 输入是**解析成果**（01引擎产物），不是原始图纸；优先消费成果里的结构化字段（汇总字段 > 图签/表格 > 文本正则兜底）
2. 宁缺毋滥：提取不到就留空待人工，不填错误值
3. 每个字段记录来源（图纸+置信度），填写说明报告供人工复核
4. 模板换版/改字段 → 只改 `references/template_mapping.json`，脚本不动

## 输出契约

| 产出 | 路径 | 格式 | 消费者 |
|------|------|:----:|:------:|
| 资料汇编 | `{project}/_资料汇编/` | Markdown | C（方案编制） |
| 登记表 | 按任务指定路径 | xlsx | C（方案编制） |
| 填写说明 | 登记表同目录 `_填写说明.md` | Markdown | 建人格/D（审核） |

## 索引重建

```bash
python {workspace_root}/1创建/4综合完成/_工具/技术部/工具/03-方案编制流水线/scripts/index_files.py           # 全量重建
python {workspace_root}/1创建/4综合完成/_工具/技术部/工具/03-方案编制流水线/scripts/index_files.py --incremental  # 增量更新
```

> ⚠️ 索引最后更新于 2026-07-11，可能已过期。B 使用前先核对索引时效，必要时重建。

## 养护（B）

| 问题 | 处理方式 | 等级 |
|------|---------|:----:|
| 索引文件损坏 | `技术部/工具/03-方案编制流水线/scripts/index_files.py` 重建 | L1 |
| 搜索不可用 | 升级建人格（内置能力无切换方案） | L3 |
| 规范官网不可达 | 标注"状态待确认，建议与设计院核实" | L1 |
| 提取结果大量为空 | 检查输入成果质量/扩充提取规则 | L2 |
| 模板标签匹配不上 | 检查 `template_mapping.json` 映射 | L1 |
