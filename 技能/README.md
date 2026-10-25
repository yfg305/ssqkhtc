# 技术部技能源（单一来源）

本目录是技术部 4 个技能的**唯一正文来源**。Hana 与 OpenCode 里的副本由脚本生成，不手改。

## 技能清单

| id | Hana 显示名 | 作用 | Hana 分类 |
|---|---|---|---|
| `tech-dept-workflow` | 技术部工作流程 | 总控：判断任务属于哪一步，调对应 `tech.py` 子命令 | ④工具与协作 |
| `dwg-parser` | DWG图纸解析器 | 图纸解析（01），DWG/DXF/PDF | ①图纸与数据 |
| `scheme-pipeline` | 施工方案编制流水线 | 方案编制（03），登记表→数据→Word | ②方案编制 |
| `drawing-review` | 图纸会审系统 | 图纸会审（04），出问题清单与会审表 | ①图纸与数据 |

四个技能都只做三件事：**何时触发、调哪条 `tech.py` 命令、怎么解读结果**。业务逻辑一律在 `_脚本/tech.py` 与 `工具/` 下的脚本里。

## 同步

```powershell
py H:\aiyfg\技术部\_脚本\sync_skills.py          # 生成/更新两平台副本
py H:\aiyfg\技术部\_脚本\sync_skills.py --check  # 只检查，不一致返回 1
```

生成的副本：

```
Hana      C:\Users\Administrator\.hanako\skills\建筑\<分类>\<id>\SKILL.md   （name 用中文）
OpenCode  H:\aiyfg\.agents\skills\工程CAD\<id>\SKILL.md                      （name 用英文 id）
```

## 规则

1. **只改本目录**。平台目录里的 `SKILL.md` 是生成物，下次同步会被覆盖。
2. front matter 的 `name` 在源文件里写**中文**；OpenCode 副本由脚本改成英文 id。
3. 新增技能：在本目录建 `<id>/SKILL.md`，再到 `_脚本/sync_skills.py` 的 `SKILLS` 字典登记分类。
4. 改完必须 `--check` 全绿，否则两平台会跑不同版本。

## 历史

2026-10-25 前，同一批技能在 3 个位置各有手抄副本（Hana 顶层英文、Hana 分类目录、OpenCode 两套树），改一处不同步其余。本次去重把 14 份旧副本（含 `.bak` / `.broken-20260920`）归档到：

```
H:\aiyfg\_清理备份\技术部_技能去重_20261025\
```

现存 12 份 = 源 4 + Hana 4 + OpenCode 4，全部由 `sync_skills.py` 生成。
