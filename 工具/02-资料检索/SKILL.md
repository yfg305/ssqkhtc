---
name: 02-资料检索
description: 资料检索与自动填表底座。一次搜索覆盖文件/图集/方案/图片/规范五源；从 01 图纸解析成果自动提取中立字段并填入项目信息登记表。当用户提到"查资料/检索/找规范/搜图集/填登记表/自动填表"时触发。
compatibility:
  require_tools:
    - Read
    - Write
    - Bash
    - Grep
    - Glob
---

# 02-资料检索

B 角色的工具底座。两条主线：**五源检索** 与 **成果→登记表自动填写**。

## 一、统一检索

```bash
py scripts/search_all.py <关键词> [--source all|files|specs|knowledge|images|norms] [--top N]
```

| 源 | 数据来自 | 索引文件 | 缺失时表现 |
|:--|:--|:--|:--|
| 文件 | F 盘技术知识体系/项目工具台/AI智能化 文件名 | `03-方案编制流水线/file_index.json` | 该源 0 命中，其余源不受影响 |
| 图集 | 细部做法图集目录 | `03-方案编制流水线/reference_index.json` | 同上 |
| 方案 | 方案知识库全文 | `参考资料/方案知识库/` | 同上 |
| 图片 | 历史方案图 VLM 标签 | `06-智能配图/image_index.json` | 同上 |
| 规范 | 现行建筑规范标准目录 | `references/` | 同上 |

> **索引缺失不报错**：`search_all.py` 逐源容错，缺哪个源就少哪一段结果，不会中断整次检索。
> 重建命令见文末「索引重建」。

## 二、自动填表（方案编制前置步骤）

```
01 图纸解析产出 project_data.json（或 _图纸解析/ 目录）
        ↓  py scripts/extract_project_info.py <成果目录或json> --out project_info.json
project_info.json（中立字段 + 来源 + 置信度）
        ↓  py scripts/fill_template.py project_info.json --template <登记表.xlsx>
项目信息登记表（自动填写）.xlsx + _填写说明.md
        ↓  py ../03-方案编制流水线/scripts/build_full_project_data.py --excel <登记表.xlsx>
full_project_data.json（03 方案生成的正式入参）
```

### 置信度纪律（2026-10-24 修订）

图签字段（图名/图号/比例/日期）必须过 `assess_title_value()` 校验后才落盘：

| 字段 | 判 C2 条件 | 否则 |
|:--|:--|:--|
| 比例 | 匹配 `1:N` 形式 | C3，标注「疑为图签模板文字」 |
| 日期 | 可解析出年+月且 1≤月≤12 | C3，标注「日期不可解析或月份越界」 |
| 项目全称 | 不以"平面图/立面图/详图/目录"结尾且长度>4 | C3，标注「疑为图名，非项目全称」 |
| 图纸编号 | 形如"建施4512" | C3，标注「图号格式异常」 |

**来源标注如实**：01 引擎规则提取写 `title_block(规则)`，VLM 识别才写 `title_block(VLM)`。禁止把规则结果标成 VLM。

> 依据：真实图纸实测中，规则提取曾把"FROM DRAWING(ENCLUDING CAD FILES)."当比例、"2009.24"当日期、"一层平面图"当项目全称，且全部标成 C1 最高可信——错误值带最高可信标签流入下游，比缺值更危险。

## 三、索引重建

```bash
# 文件索引（扫 F 盘技术知识体系/项目工具台/AI智能化）
py ../03-方案编制流水线/scripts/index_files.py            # 全量
py ../03-方案编制流水线/scripts/index_files.py --incremental

# 图集索引
py ../03-方案编制流水线/scripts/build_index.py

# 图片索引
py ../06-智能配图/scripts/build_index.py --rebuild
```

## 接口契约

| 产出 | 路径 | 格式 | 消费者 |
|:--|:--|:--:|:--|
| 资料汇编 | `{project}/_资料汇编/` | Markdown | C（03） |
| project_info.json | `{project}/_资料汇编/project_info.json` | JSON v2.0 | 03d（build_full_project_data）、03t（scheme_trigger） |
| 登记表 | 任务指定路径 | xlsx | 03d |
| 填写说明 | 登记表同目录 `_填写说明.md` | Markdown | 建人格 / D（审核） |

## 使用要点

1. 输入是**解析成果**，不是原始图纸；优先生成结构化字段，文本正则只作兜底
2. 宁缺毋滥：提取不到留空待人工，不填错误值
3. 每个字段记录来源（图纸/图签/表格 + 置信度），供人工复核
4. 模板换版只改 `references/template_mapping.json`，脚本不动

## 依赖

`openpyxl`（读写 xlsx）、`fitz`（图集与方案库 PDF 定位）。

## 养护（B）

| 问题 | 处理 | 等级 |
|:--|:--|:--:|
| 索引文件损坏/缺失 | 按上节「索引重建」重跑 | L1 |
| 文件源 0 命中 | 检查 F 盘目录是否挂载，再重建索引 | L1 |
| 提取结果大量为空 | 检查输入成果质量、扩充提取规则 | L2 |
| 模板标签匹配不上 | 检查 `references/template_mapping.json` | L1 |
| 规范官网不可达 | 标注"状态待确认，建议与设计院核实" | L1 |
| 所有检索源都空 | 升级建人格 | L3 |
