# 校验规则仓库 `_verify_rules/`

## 定位
集中存放技术部所有工具的校验规则配置，01~05工具共用一套规则定义。
审核闭环（05）维护人可在此目录自主修改审核阈值、风险判定标准，无需审批。

## 目录结构（当前实际）

```
_verify_rules/
├── README.md                        # 本文件
├── schema/                          # JSON Schema 定义
│   └── project_data.json.schema     # project_data.json 的字段规范
└── thresholds/                      # 量化判定阈值配置
    └── common.json                  # 通用阈值（L1/L2/L3置信度区间等）
```

> **说明**：README 曾描述过 `specs/`（规范有效性清单）和 `rules/`（按工具分类规则）目录，但实际未创建。若后续需要「规范编号白名单校验」（当前由 03 的 references/现行建筑规范标准目录.md 承担）或「按工具分类的校验规则」，再按需补充。

## 使用方式

各工具启动时从本目录读取对应的规则配置：
```python
import json
with open("_verify_rules/schema/project_data.json.schema") as f:
    schema = json.load(f)
```

维护人修改阈值后无需通知其他角色，下次工具运行时自动生效。

## 维护规则

- 阈值调整：05 维护人自主修改，无需审批
- 新增规则：需经建人格确认后在 rules/ 下添加
- 删除规则：需确认无其他工具依赖
- **新增目录（如 specs/ rules/）**：需经 建人格 确认，并同步更新本 README
