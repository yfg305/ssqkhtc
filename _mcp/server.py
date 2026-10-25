# -*- coding: utf-8 -*-
"""
技术部 MCP 服务端 v2.0
======================
把「技术部」能力暴露为 MCP 工具。v2.0 起只做一件事：**转发到 _脚本/tech.py**。

为什么改成单一转发
------------------
v1.0 时每个工具自己拼 `01/main.py`、`02/search_all.py`、`03/...` 的参数，
等于把「业务入口」抄了第二份。脚本参数一改，MCP 就悄悄失效（2026-09 的
配置事故就是这么来的）。现在所有参数拼接只存在于 tech.py，本文件只负责
协议和参数映射，改动面收敛到一个地方。

协议
----
MCP over stdio，逐行 JSON-RPC 2.0：
    initialize / notifications/initialized / ping / tools/list / tools/call
零第三方依赖，只用标准库。

契约（9 个工具，名称保持与旧版一致，避免客户端配置失效）
    init_project / run_workflow / parse_drawing / parse_drawing_directory
    search_specs / audit_project / delivery_check / get_project_status / list_projects

用法
----
一般由平台拉起：python server.py
手工自测：
    '{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | python server.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SERVER_NAME = "技术部"
SERVER_VERSION = "2.0.0"
PROTOCOL_VERSION = "2024-11-05"

TECH_ROOT = Path(__file__).resolve().parent.parent      # .../技术部
WORKSPACE = TECH_ROOT.parent
TECH_PY = TECH_ROOT / "_脚本" / "tech.py"
EVENTS_LOG = TECH_ROOT / "日志" / "流水线事件.log"

DEFAULT_TIMEOUT = 300
LONG_TIMEOUT = 900


# --------------------------------------------------------------------------
# 基础设施
# --------------------------------------------------------------------------
def log(msg: str) -> None:
    try:
        EVENTS_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(EVENTS_LOG, "a", encoding="utf-8") as f:
            f.write("[%s] [mcp] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


def ok(text: str):
    return {"content": [{"type": "text", "text": text}], "isError": False}


def fail(text: str):
    return {"content": [{"type": "text", "text": text}], "isError": True}


def run_tech(args, timeout=DEFAULT_TIMEOUT):
    """调用 tech.py，返回 (rc, stdout, stderr)。"""
    cmd = [sys.executable, str(TECH_PY)] + [str(a) for a in args]
    log("exec: %s" % " ".join(cmd))
    if not TECH_PY.exists():
        return 127, "", "找不到统一入口：%s（技术部/_脚本/tech.py）" % TECH_PY

    child_env = os.environ.copy()
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["PYTHONUTF8"] = "1"
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, cwd=str(WORKSPACE),
                           env=child_env)
        return r.returncode, r.stdout or "", r.stderr or ""
    except subprocess.TimeoutExpired:
        return 124, "", "执行超时（%d 秒）：%s" % (timeout, " ".join(cmd))
    except FileNotFoundError as e:
        return 127, "", "解释器或脚本不存在：%s" % e
    except Exception as e:  # noqa: BLE001
        return 1, "", "执行异常：%s: %s" % (type(e).__name__, e)


def render(rc, out, err, head="", tail_out=3000, tail_err=1200):
    """把子命令结果整理成 MCP 文本返回。"""
    body = head
    if out:
        body += "\n--- 输出 ---\n" + out[-tail_out:]
    if err:
        body += "\n--- stderr ---\n" + err[-tail_err:]
    return ok(body) if rc == 0 else fail(body + "\n（退出码 %d）" % rc)


def tech_json(args, timeout=DEFAULT_TIMEOUT):
    """执行返回 JSON 的只读子命令，返回 (rc, data|None, raw)。"""
    rc, out, err = run_tech(args, timeout=timeout)
    data = None
    if out.strip():
        try:
            data = json.loads(out)
        except Exception:
            data = None
    return rc, data, (out + err)


# --------------------------------------------------------------------------
# 9 个工具
# --------------------------------------------------------------------------
def tool_init_project(args):
    name = args.get("project_name")
    if not name:
        return fail("缺少必填参数 project_name")
    argv = ["init", name]
    if args.get("drawing_dir"):
        argv += ["--drawing-dir", args["drawing_dir"]]
    if args.get("task_instruction"):
        argv += ["--task", args["task_instruction"]]
    if args.get("description"):
        argv += ["--desc", args["description"]]
    rc, out, err = run_tech(argv)
    return render(rc, out, err, "项目「%s」初始化结果：" % name)


def tool_run_workflow(args):
    name = args.get("project_name")
    if not name:
        return fail("缺少必填参数 project_name")
    drawing_dir = args.get("drawing_dir") or ""
    argv = ["run", name]
    if drawing_dir:
        p = Path(drawing_dir)
        if p.is_dir():
            found = []
            for ext in ("*.pdf", "*.dwg", "*.dxf"):
                found.extend(sorted(p.glob(ext)))
            if found:
                argv += ["--file", str(found[0])]
        elif p.is_file():
            argv += ["--file", str(p)]
    if args.get("project_info"):
        argv += ["--info", args["project_info"]]
    if args.get("template"):
        argv += ["--template", args["template"]]

    rc, out, err = run_tech(argv, timeout=LONG_TIMEOUT)
    head = ("项目「%s」整链流水线执行完毕。\n任务：%s\n图纸：%s\n"
            % (name, args.get("task_instruction", ""), drawing_dir or "（未提供）"))
    return render(rc, out, err, head, tail_out=4000)


def tool_parse_drawing(args):
    fp = args.get("file_path")
    if not fp:
        return fail("缺少必填参数 file_path")
    if not Path(fp).exists():
        return fail("图纸文件不存在：%s" % fp)
    if Path(fp).suffix.lower() not in (".dwg", ".dxf", ".pdf"):
        return fail("仅支持 DWG/DXF/PDF，当前：%s" % Path(fp).suffix)
    argv = ["parse", fp, "--project", args.get("project_name") or "demo"]
    if args.get("output_dir"):
        argv += ["--out", args["output_dir"]]
    if args.get("ocr_mode"):
        argv += ["--mode", args["ocr_mode"]]
    if args.get("max_pages"):
        argv += ["--pages", str(args["max_pages"])]
    rc, out, err = run_tech(argv, timeout=LONG_TIMEOUT)
    return render(rc, out, err, "图纸解析：%s" % fp, tail_out=3500)


def tool_parse_drawing_directory(args):
    d = args.get("drawing_dir")
    if not d:
        return fail("缺少必填参数 drawing_dir")
    if not Path(d).is_dir():
        return fail("图纸目录不存在：%s" % d)
    argv = ["parse", d, "--project", args.get("project_name") or "demo"]
    rc, out, err = run_tech(argv, timeout=LONG_TIMEOUT)
    return render(rc, out, err, "批量解析目录：%s" % d, tail_out=4000)


def tool_search_specs(args):
    kw = args.get("keywords")
    if not kw:
        return fail("缺少必填参数 keywords")
    argv = ["search", kw]
    if args.get("max_results"):
        argv += ["--top", str(args["max_results"])]
    if args.get("source"):
        argv += ["--source", args["source"]]
    rc, out, err = run_tech(argv)
    return render(rc, out, err, "资料检索：%s" % kw, tail_out=3500)


def tool_audit_project(args):
    name = args.get("project_name")
    if not name:
        return fail("缺少必填参数 project_name")
    rc, out, err = run_tech(["audit", name], timeout=LONG_TIMEOUT)
    return render(rc, out, err, "项目「%s」会审结果：" % name, tail_out=3500)


def tool_delivery_check(args):
    name = args.get("project_name")
    if not name:
        return fail("缺少必填参数 project_name")
    argv = ["deliver", name, "--json"]
    if args.get("auto_fix"):
        argv.append("--fix")
    rc, out, err = run_tech(argv)

    lines = []
    try:
        items = json.loads(out)
        hard = [i for i in items if "❌" in i.get("status", "")]
        soft = [i for i in items if "⚠️" in i.get("status", "")]
        lines = ["交付门禁：%s" % ("❌ 不通过" if hard else "✅ 通过"),
                 "阻断 %d 项 / 警告 %d 项" % (len(hard), len(soft)), ""]
        for i in items:
            lines.append("  %s [%s] %s" % (i.get("status", ""), i.get("check", ""), i.get("detail", "")))
    except Exception:
        lines = [out or "(无输出)"]
    text = "项目「%s」交付门禁检查完毕。\n\n" % name + "\n".join(lines)
    if err:
        text += "\n[stderr]\n" + err[-800:]
    # rc != 0 表示门禁拦截，属于「检查完成但未通过」，仍作为 isError 返回
    return ok(text) if rc == 0 else fail(text)


def tool_get_project_status(args):
    name = args.get("project_name")
    if not name:
        return fail("缺少必填参数 project_name")
    rc, data, raw = tech_json(["status", name, "--json"])
    if data is None:
        return fail(raw or "状态查询失败")
    if not data.get("started"):
        return ok("项目「%s」尚未产生 _STATUS.json（可先 init_project / run_workflow）。" % name)
    lines = ["项目「%s」当前状态：" % name, "  更新时间：%s" % data.get("updated", ""), ""]
    for k, v in (data.get("stages") or {}).items():
        note = (v.get("note") or "").replace("\n", " ")[:120]
        lines.append("  [%s] %s —— %s" % (k, v.get("status", "?"), note))
    return ok("\n".join(lines))


def tool_list_projects(args):
    rc, data, raw = tech_json(["projects", "--json"])
    if data is None:
        return fail(raw or "项目列表查询失败")
    projects = data.get("projects") or []
    if not projects:
        return ok("暂无项目。")
    lines = ["项目列表：", ""]
    for p in projects:
        if p.get("started"):
            lines.append("  · %s —— 阶段 %d，完成 %d（%s）" % (
                p["project"], p.get("stages_total", 0), p.get("stages_ok", 0), p.get("updated", "")))
        else:
            lines.append("  · %s —— 未启动" % p["project"])
    return ok("\n".join(lines))


# --------------------------------------------------------------------------
# 注册表
# --------------------------------------------------------------------------
TOOL_REGISTRY = {
    "init_project": {
        "description": "初始化工程项目骨架，创建 _图纸解析/_资料汇编/_方案编制/_审核意见/_事实层 及元信息。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_name": {"type": "string", "description": "项目名（作为 OH-Works/projects/ 下的目录名）"},
                "drawing_dir": {"type": "string", "description": "图纸目录（仅登记到事实层，不复制文件）"},
                "task_instruction": {"type": "string", "description": "任务指令，如：编制深基坑专项施工方案"},
                "description": {"type": "string", "description": "项目描述"},
            },
            "required": ["project_name"],
        },
        "handler": tool_init_project,
    },
    "run_workflow": {
        "description": "【核心】整链流水线：图纸解析→资料检索→数据准备→方案生成→会审→配图→工期→交付门禁。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_name": {"type": "string", "description": "项目名"},
                "drawing_dir": {"type": "string", "description": "图纸目录或单个图纸文件"},
                "task_instruction": {"type": "string", "description": "任务指令"},
                "project_info": {"type": "string", "description": "可选：project_info.json 路径"},
                "template": {"type": "string", "description": "可选：方案模板名（默认 施工组织设计）"},
                "force_restart": {"type": "boolean", "description": "保留字段（当前由脚本状态决定）"},
            },
            "required": ["project_name"],
        },
        "handler": tool_run_workflow,
    },
    "parse_drawing": {
        "description": "单张图纸解析（01），支持 DWG/DXF/PDF。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file_path": {"type": "string", "description": "图纸路径（.dwg/.dxf/.pdf）"},
                "project_name": {"type": "string", "description": "归属项目（默认 demo）"},
                "output_dir": {"type": "string", "description": "输出目录（默认 项目/_图纸解析）"},
                "ocr_mode": {"type": "string", "description": "PDF OCR 模式：fast/dl/rapid/v6"},
                "max_pages": {"type": "integer", "description": "PDF 最大页数"},
            },
            "required": ["file_path"],
        },
        "handler": tool_parse_drawing,
    },
    "parse_drawing_directory": {
        "description": "批量解析目录下所有 DWG/DXF/PDF。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "drawing_dir": {"type": "string", "description": "图纸目录"},
                "project_name": {"type": "string", "description": "归属项目（默认 demo）"},
            },
            "required": ["drawing_dir"],
        },
        "handler": tool_parse_drawing_directory,
    },
    "search_specs": {
        "description": "资料检索（02）：文件/图集/方案/图片/规范五源。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "keywords": {"type": "string", "description": "检索关键词"},
                "source": {"type": "string", "description": "指定来源（默认 all）"},
                "max_results": {"type": "integer", "description": "每源最大条数"},
            },
            "required": ["keywords"],
        },
        "handler": tool_search_specs,
    },
    "audit_project": {
        "description": "图纸会审（04）：缺问题清单时自动生成，再输出会审表。",
        "inputSchema": {
            "type": "object",
            "properties": {"project_name": {"type": "string", "description": "项目名"}},
            "required": ["project_name"],
        },
        "handler": tool_audit_project,
    },
    "delivery_check": {
        "description": "交付门禁检查：目录完整性/规范有效性/标点/星号/审核意见。有阻断项时返回失败。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_name": {"type": "string", "description": "项目名"},
                "auto_fix": {"type": "boolean", "description": "自动修复可修复项"},
            },
            "required": ["project_name"],
        },
        "handler": tool_delivery_check,
    },
    "get_project_status": {
        "description": "查询项目阶段状态与进度。",
        "inputSchema": {
            "type": "object",
            "properties": {"project_name": {"type": "string", "description": "项目名"}},
            "required": ["project_name"],
        },
        "handler": tool_get_project_status,
    },
    "list_projects": {
        "description": "列出所有工程项目及进度。",
        "inputSchema": {"type": "object", "properties": {}, "required": []},
        "handler": tool_list_projects,
    },
}


# --------------------------------------------------------------------------
# JSON-RPC 分发
# --------------------------------------------------------------------------
def rpc_result(msg_id, result):
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def rpc_error(msg_id, code, message):
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle(msg):
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    if method in ("notifications/initialized", "initialized", "notifications/cancelled"):
        return None

    if method == "initialize":
        return rpc_result(msg_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })

    if method == "ping":
        return rpc_result(msg_id, {})

    if method == "tools/list":
        return rpc_result(msg_id, {"tools": [
            {"name": n, "description": m["description"], "inputSchema": m["inputSchema"]}
            for n, m in TOOL_REGISTRY.items()
        ]})

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if name not in TOOL_REGISTRY:
            return rpc_error(msg_id, -32602, "未知工具：%s" % name)
        try:
            return rpc_result(msg_id, TOOL_REGISTRY[name]["handler"](arguments))
        except Exception as e:  # noqa: BLE001
            return rpc_result(msg_id, fail("工具执行异常：%s: %s" % (type(e).__name__, e)))

    if msg_id is not None:
        return rpc_error(msg_id, -32601, "未支持的方法：%s" % method)
    return None


def main():
    log("server.py v%s 启动 (pid=%d)" % (SERVER_VERSION, os.getpid()))
    try:
        for raw in sys.stdin:
            raw = raw.strip()
            if not raw:
                continue
            try:
                msg = json.loads(raw.lstrip("\ufeff"))
            except json.JSONDecodeError as e:
                sys.stdout.write(json.dumps(rpc_error(None, -32700, "JSON 解析失败：%s" % e),
                                            ensure_ascii=False) + "\n")
                sys.stdout.flush()
                continue
            resp = handle(msg)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
    except KeyboardInterrupt:
        pass
    finally:
        log("server.py 退出")


if __name__ == "__main__":
    main()
