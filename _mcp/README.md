# 技术部 MCP 服务端（v2.0）

把技术部能力暴露为 MCP 工具，供 Hana / Claude Desktop / Cursor 等客户端调用。

**v2.0 起只做一件事：转发 `_脚本/tech.py`。** 不再各自拼脚本参数——参数一旦有两份实现，就会漂移（2026-09 的 MCP 配置事故即由此而来）。

## 文件

| 文件 | 说明 |
|---|---|
| `server.py` | MCP over stdio，逐行 JSON-RPC 2.0，零第三方依赖 |
| 本文件 | 注册位置、工具清单、自测方法 |

## 九个工具

工具名与 v1 保持一致，客户端配置无需改动：

| 工具 | 对应 `tech.py` | 说明 |
|---|---|---|
| `init_project` | `init` | 初始化项目骨架（含 `_造价/`） |
| `run_workflow` | `run` | 整链流水线 |
| `parse_drawing` | `parse <file>` | 单张图纸解析 |
| `parse_drawing_directory` | `parse <dir>` | 批量解析目录 |
| `search_specs` | `search` | 资料检索 |
| `audit_project` | `audit` | 图纸会审出表 |
| `delivery_check` | `deliver --json` | 交付门禁，有阻断项时 `isError=True` |
| `get_project_status` | `status --json` | 项目阶段状态 |
| `list_projects` | `projects --json` | 项目列表 |

## 注册位置

```
C:\Users\Administrator\.hanako\plugin-data\mcp\config.json
  global.mcp.connectors[] → name = "技术部"（id = connector）
    args    = ["H:\\aiyfg\\技术部\\_mcp\\server.py"]
    timeout = 900
    permissionMode = review-all
    trustReadOnlyHint = false
```

改 `server.py` 路径或超时后需要重启 Hana 才会重新拉起进程。

## 自测

不要用 PowerShell 管道喂 JSON——首行会被加 BOM（server 已做 `lstrip("\ufeff")` 兜底，但仍建议用 Python 直连）：

```powershell
py C:\Users\Administrator\AppData\Local\Temp\opencode\mcp_smoke.py
```

期望：5 条响应，`tools/list` 返回 9 个工具，`delivery_check demo` 返回 `isError=True`。

手工最小验证（Python 直连 stdio）：

```powershell
$env:PYTHONIOENCODING='utf-8'
'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}',
'{"jsonrpc":"2.0","id":2,"method":"tools/list"}' | py H:\aiyfg\技术部\_mcp\server.py
```

## 设计约束

1. **不重复业务逻辑**——参数拼接只在 `tech.py`，MCP 只做参数映射与结果渲染。
2. **如实报错**——脚本缺失、依赖缺失、执行失败、门禁拦截，一律 `isError=True`，绝不伪造成功。
3. **解释器继承**——用 `sys.executable` 调子进程，绕开「`python` 不在 PATH」的历史坑。
4. **UTF-8 强制**——子进程设 `PYTHONIOENCODING=utf-8` / `PYTHONUTF8=1`，避免中文 Windows 下管道乱码。

## 历史

旧版 `H:\aiyfg\OH-Works\MCP技术部\server.py`（v1.0，各工具自己拼脚本参数）已改名为
`server.py.v1.archived-20261025`，仅作追溯，不再使用。`OH-Works` 是数据区，MCP 属于平台层，故迁回 `技术部/_mcp/`。
