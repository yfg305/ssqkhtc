# -*- coding: utf-8 -*-
"""
tech.py — 技术部统一命令行入口（v1.0, 2026-10-25）
====================================================
设计目标：把散落在 10 个工具里的脚本收敛成一套子命令，让
「技能」「MCP」「人工」「定时任务」四种调用方只需要记住一个入口。

原则
----
1. 不重写业务逻辑 —— 每个子命令都是对现有脚本的转发，参数与脚本一一对应。
2. 如实报错 —— 透传底层退出码与 stderr，绝不返回伪造的成功。
3. 路径唯一来源 —— workspace_root 从 _配置/ROOT.env 读取，不写死。
4. 机器可读 —— 只读类命令支持 --json，供 MCP / 技能解析。

用法
----
    py _脚本/tech.py list
    py _脚本/tech.py doctor
    py _脚本/tech.py projects
    py _脚本/tech.py status demo
    py _脚本/tech.py init 宿舍楼 --task "编制深基坑专项方案"
    py _脚本/tech.py parse 图纸/xx.dwg --project 宿舍楼
    py _脚本/tech.py search "深基坑 支护"
    py _脚本/tech.py scheme 宿舍楼 --template 施工组织设计
    py _脚本/tech.py run 宿舍楼 --file 图纸/xx.dwg
    py _脚本/tech.py deliver 宿舍楼 --json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

# 控制台编码兜底：中文 Windows 控制台/管道默认 GBK，输出中文会乱码或崩溃。
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PYTHON = sys.executable
DEFAULT_TIMEOUT = 300
LONG_TIMEOUT = 900


# --------------------------------------------------------------------------
# 路径（唯一来源：_配置/ROOT.env）
# --------------------------------------------------------------------------
def _load_workspace_root() -> str:
    default = "H:/aiyfg"
    try:
        env = Path(__file__).resolve().parent.parent / "_配置" / "ROOT.env"
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("workspace_root"):
                val = line.split("=", 1)[1].strip()
                if "#" in val:
                    val = val.split("#", 1)[0]
                val = val.strip().strip('"').strip("'")
                if val:
                    return val
    except Exception:
        pass
    return default


WORKSPACE = Path(_load_workspace_root())
TECH = WORKSPACE / "技术部"
OH = WORKSPACE / "OH-Works"
PROJECTS = OH / "projects"
SCRIPTS = TECH / "_脚本"
TOOLS = TECH / "工具"
EVENTS_LOG = TECH / "日志" / "流水线事件.log"


# --------------------------------------------------------------------------
# 工具函数
# --------------------------------------------------------------------------
def log(msg: str) -> None:
    line = "[%s] [tech] %s" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        EVENTS_LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(EVENTS_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def emit(data, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2))


def run(argv, timeout=DEFAULT_TIMEOUT, echo=True):
    """执行底层脚本，透传输出与退出码。返回 (rc, stdout, stderr)。"""
    cmd = [PYTHON] + [str(a) for a in argv]
    log("exec: %s" % " ".join(cmd))
    # 强制子进程用 UTF-8 输出：否则中文 Windows 下子脚本按 GBK 写管道，
    # 父进程按 UTF-8 读会得到乱码（scheme_generator 等未做 reconfigure 的脚本尤其明显）。
    child_env = os.environ.copy()
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["PYTHONUTF8"] = "1"
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, cwd=str(WORKSPACE),
                           env=child_env)
    except subprocess.TimeoutExpired:
        return 124, "", "执行超时（%d 秒）：%s" % (timeout, " ".join(cmd))
    except FileNotFoundError as e:
        return 127, "", "解释器或脚本不存在：%s" % e
    except Exception as e:  # noqa: BLE001
        return 1, "", "执行异常：%s: %s" % (type(e).__name__, e)

    if echo:
        if r.stdout:
            print(r.stdout, end="" if r.stdout.endswith("\n") else "\n")
        if r.stderr:
            print(r.stderr, file=sys.stderr, end="" if r.stderr.endswith("\n") else "\n")
    return r.returncode, r.stdout or "", r.stderr or ""


def need(path: Path, label: str) -> bool:
    if path.exists():
        return True
    print("【未接入】%s 的底层脚本不存在：\n  %s" % (label, path), file=sys.stderr)
    return False


def project_root(name: str) -> Path:
    return PROJECTS / name


def read_status(name: str):
    stf = project_root(name) / "_STATUS.json"
    if not stf.exists():
        return None
    try:
        return json.loads(stf.read_text(encoding="utf-8"))
    except Exception:
        return {"updated": "?", "stages": {}, "_error": "状态文件解析失败"}


def status_summary(name: str) -> dict:
    st = read_status(name)
    if st is None:
        return {"project": name, "started": False, "updated": "", "stages": {}}
    return {
        "project": name,
        "started": True,
        "updated": st.get("updated", ""),
        "stages": st.get("stages", {}),
    }


def find_scheme_docx(name: str, include_illustrated=False):
    """在项目 _方案编制 下找方案 docx；默认跳过已配图版。"""
    sdir = project_root(name) / "_方案编制"
    if not sdir.is_dir():
        return []
    out = []
    for p in sorted(sdir.glob("*.docx")):
        if not include_illustrated and "_配图版" in p.name:
            continue
        out.append(p)
    return out


def resolve_scheme_data(name: str, info=None):
    """方案生成的数据源优先级：full_project_data > project_info > project_data。"""
    root = project_root(name)
    cand = [root / "_方案编制" / "full_project_data.json"]
    if info:
        cand.append(Path(info))
    cand.append(root / "_图纸解析" / "project_data.json")
    for c in cand:
        if c and Path(c).exists():
            return str(c)
    return None


# --------------------------------------------------------------------------
# 子命令实现
# --------------------------------------------------------------------------
STAGES = [
    ("init", "项目初始化"),
    ("01", "图纸解析（CAD/PDF，需环境）"),
    ("02", "资料检索 / 提取项目信息"),
    ("03d", "数据准备（登记表 → full_project_data.json）"),
    ("03t", "方案触发判定"),
    ("03", "方案生成（Word）"),
    ("04", "图纸会审（出表）"),
    ("05", "审核闭环（人工阶段）"),
    ("06", "智能配图"),
    ("09", "工期编排"),
    ("del", "交付门禁"),
]


def cmd_list(args):
    print("技术部统一入口 tech.py\n")
    print("阶段（可用 tech.py stage <阶段> <项目> 单跑，或 tech.py run <项目> 全跑）：")
    for k, v in STAGES:
        print("  %-5s %s" % (k, v))
    print("\n子命令：")
    rows = [
        ("list", "列出阶段与子命令"),
        ("doctor", "环境自检（路径/junction/配置一致性）"),
        ("projects", "列出所有项目及进度"),
        ("status <项目>", "查看单个项目状态"),
        ("init <项目>", "初始化项目骨架"),
        ("parse <文件|目录>", "图纸解析（01），支持批量"),
        ("search <关键词>", "资料检索（02）"),
        ("scheme <项目>", "方案生成（03），--template 单个 / --all 全部 / --list 模板"),
        ("audit <项目>", "图纸会审（04），自动补问题清单后出表"),
        ("images <项目>", "智能配图（06）"),
        ("schedule <项目>", "工期编排（09）"),
        ("deliver <项目>", "交付门禁（del）"),
        ("run <项目>", "跑完整流水线"),
        ("stage <阶段> <项目>", "只跑某个阶段"),
    ]
    for a, b in rows:
        print("  %-24s %s" % (a, b))
    return 0


def cmd_doctor(args):
    script = SCRIPTS / "check_workspace.py"
    if not need(script, "doctor"):
        return 1
    rc, out, err = run([script], echo=not args.json)
    if args.json:
        emit({"ok": rc == 0, "rc": rc, "stdout": out, "stderr": err}, True)
    return rc


def cmd_projects(args):
    data = []
    if PROJECTS.is_dir():
        for p in sorted(PROJECTS.iterdir()):
            if p.is_dir():
                s = status_summary(p.name)
                stages = s["stages"]
                data.append({
                    "project": p.name,
                    "started": s["started"],
                    "updated": s["updated"],
                    "stages_total": len(stages),
                    "stages_ok": sum(1 for v in stages.values() if v.get("status") == "ok"),
                })
    if args.json:
        emit({"ok": True, "projects": data}, True)
        return 0
    if not data:
        print("暂无项目（%s）" % PROJECTS)
        return 0
    print("项目列表（%s）：\n" % PROJECTS)
    for d in data:
        if not d["started"]:
            print("  · %-24s 未启动" % d["project"])
        else:
            print("  · %-24s 阶段 %d，完成 %d（%s）"
                  % (d["project"], d["stages_total"], d["stages_ok"], d["updated"]))
    return 0


def cmd_status(args):
    s = status_summary(args.project)
    if not project_root(args.project).is_dir():
        print("项目不存在：%s（用 tech.py projects 查看）" % project_root(args.project),
              file=sys.stderr)
        return 1
    if args.json:
        emit({"ok": True, **s}, True)
        return 0
    print("项目「%s」当前状态：" % args.project)
    if not s["started"]:
        print("  尚未产生 _STATUS.json（可先 tech.py init / run）")
        return 0
    print("  更新时间：%s\n" % s["updated"])
    for k, v in s["stages"].items():
        note = (v.get("note") or "").replace("\n", " ")[:120]
        print("  [%-4s] %-8s %s" % (k, v.get("status", "?"), note))
    return 0


def cmd_init(args):
    root = project_root(args.project)
    for sub in ("_图纸解析", "_资料汇编", "_方案编制", "_审核意见", "_造价", "_事实层"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    meta = {
        "project_name": args.project,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "drawing_dir": args.drawing_dir or "",
        "task_instruction": args.task or "",
        "description": args.desc or "",
        "created_by": "tech.py",
    }
    (root / "_事实层" / "project_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("项目「%s」已初始化。\n目录：%s\n  _图纸解析 / _资料汇编 / _方案编制 / _审核意见 / _造价 / _事实层\n"
          "元信息：_事实层/project_meta.json" % (args.project, root))
    log("init %s" % args.project)
    return 0


def cmd_parse(args):
    main_py = TOOLS / "01-图纸解析引擎" / "main.py"
    if not need(main_py, "parse"):
        return 1
    src = Path(args.target)
    if not src.exists():
        print("路径不存在：%s" % src, file=sys.stderr)
        return 1

    out_dir = Path(args.out) if args.out else project_root(args.project) / "_图纸解析"
    out_dir.mkdir(parents=True, exist_ok=True)

    def one(f: Path):
        mode = "pdf" if f.suffix.lower() == ".pdf" else "dwg"
        argv = [main_py, mode, str(f), str(out_dir)]
        if mode == "pdf":
            argv += ["--mode", args.mode, "--pages", str(args.pages)]
        return run(argv, timeout=LONG_TIMEOUT, echo=True)[0]

    if src.is_dir():
        targets = []
        for ext in ("*.pdf", "*.dwg", "*.dxf"):
            targets.extend(sorted(src.glob(ext)))
        if not targets:
            print("目录下未找到 PDF/DWG/DXF：%s" % src, file=sys.stderr)
            return 1
        fails = []
        for i, f in enumerate(targets, 1):
            print("\n[%d/%d] %s" % (i, len(targets), f.name))
            if one(f) != 0:
                fails.append(f.name)
        print("\n批量解析完成：共 %d，成功 %d，失败 %d" % (len(targets), len(targets) - len(fails), len(fails)))
        if fails:
            print("失败清单：%s" % "、".join(fails), file=sys.stderr)
            return 1
        return 0

    return one(src)


def cmd_search(args):
    script = TOOLS / "02-资料检索" / "scripts" / "search_all.py"
    if not need(script, "search"):
        return 1
    rc, _, _ = run([script, args.keywords, "--source", args.source, "--top", str(args.top)])
    return rc


def cmd_scheme(args):
    script = TOOLS / "03-方案编制流水线" / "scripts" / "scheme_generator.py"
    if not need(script, "scheme"):
        return 1
    if args.list:
        return run([script, "--list"])[0]

    data = resolve_scheme_data(args.project, args.info)
    if not data:
        print("项目「%s」无可用输入数据：先跑 03d（tech.py stage 03d %s）或提供 --info。"
              % (args.project, args.project), file=sys.stderr)
        return 1
    root = project_root(args.project)
    if args.all:
        return run([script, data, "--all", "--project", args.project,
                    "--out-dir", str(root / "_方案编制")], timeout=LONG_TIMEOUT)[0]
    tpl = args.template or "施工组织设计"
    return run([script, data, "--template", tpl, "--project", args.project,
                "--out", str(root / "_方案编制" / ("%s.docx" % tpl))], timeout=LONG_TIMEOUT)[0]


def cmd_audit(args):
    """04 会审：问题清单不存在时先跑 llm_review，再生成会审表。"""
    root = project_root(args.project)
    if not root.is_dir():
        print("项目不存在：%s" % root, file=sys.stderr)
        return 1
    adir = root / "_审核意见"
    adir.mkdir(parents=True, exist_ok=True)
    md = adir / "会审问题清单.md"

    if not md.exists():
        review = TOOLS / "04-图纸会审" / "scripts" / "llm_review.py"
        src = root / "_图纸解析"
        if not review.exists() or not src.is_dir():
            print("无法生成会审问题清单：缺 llm_review.py 或 _图纸解析 成果。", file=sys.stderr)
            return 1
        print("未找到会审问题清单，先执行 llm_review …")
        rc, _, _ = run([review, str(src), "--out", str(md)], timeout=LONG_TIMEOUT)
        if rc != 0 or not md.exists():
            print("llm_review 未产出问题清单，终止。", file=sys.stderr)
            return rc or 1

    table = TOOLS / "04-图纸会审" / "scripts" / "生成会审表.py"
    if not need(table, "audit"):
        return 1
    return run([table, str(md), str(adir / "会审表.xlsx")])[0]


def cmd_images(args):
    script = TOOLS / "06-智能配图" / "scripts" / "配图引擎.py"
    if not need(script, "images"):
        return 1
    if args.docx:
        src = Path(args.docx)
    else:
        cand = find_scheme_docx(args.project)
        if not cand:
            print("项目「%s」的 _方案编制 下没有待配图 docx。" % args.project, file=sys.stderr)
            return 1
        src = cand[0]
    if not src.exists():
        print("文档不存在：%s" % src, file=sys.stderr)
        return 1
    out = args.out or str(src.with_name(src.stem + "_配图版.docx"))
    argv = [script, str(src), "--out", out]
    idx = TOOLS / "06-智能配图" / "image_index.json"
    if idx.exists():
        argv += ["--index", str(idx)]
    if args.use_spec:
        argv.append("--use-spec")
    if args.use_web:
        argv.append("--use-web")
    print("配图输入：%s" % src)
    return run(argv, timeout=LONG_TIMEOUT)[0]


def cmd_schedule(args):
    script = TOOLS / "09-工期编排" / "scripts" / "schedule_planner.py"
    if not need(script, "schedule"):
        return 1
    tmpl = Path(args.template) if args.template else TOOLS / "09-工期编排" / "工期登记模板.json"
    if not tmpl.exists():
        print("工期登记模板不存在：%s" % tmpl, file=sys.stderr)
        return 1
    root = project_root(args.project)
    argv = [script, "--template", str(tmpl)]
    if args.from_excel:
        argv += ["--from-excel", args.from_excel]
    elif args.from_project:
        argv += ["--from-project", args.from_project]
    else:
        excel = root / "项目信息登记表.xlsx"
        if excel.exists():
            argv += ["--from-excel", str(excel)]
        else:
            ddir = root / "_图纸解析"
            cand = [ddir / "project_data.json"] + (sorted(ddir.glob("*_data.json")) if ddir.is_dir() else [])
            src = next((c for c in cand if c.exists()), None)
            if not src:
                print("既无项目登记表也无解析数据，无法编排工期。", file=sys.stderr)
                return 1
            argv += ["--from-project", str(src)]
    argv += ["--out-dir", args.out_dir or str(root / "_方案编制")]
    return run(argv)[0]


def cmd_deliver(args):
    script = SCRIPTS / "delivery_check.py"
    if not need(script, "deliver"):
        return 1
    root = project_root(args.project)
    if not root.is_dir():
        print("项目不存在：%s" % root, file=sys.stderr)
        return 1
    argv = [script, str(root)]
    if args.json:
        argv.append("--json")
    if args.fix:
        argv.append("--fix")
    # --json 时只输出一份规范 JSON（run 不再回显原始 stdout）
    rc, out, _ = run(argv, echo=not args.json)
    if args.json and out.strip():
        try:
            emit(json.loads(out.strip()), True)
        except Exception:
            emit({"ok": rc == 0, "rc": rc, "stdout": out}, True)
    return rc


def cmd_run(args):
    script = SCRIPTS / "run_workflow.py"
    if not need(script, "run"):
        return 1
    argv = [script, "--all", "--project", args.project]
    if args.file:
        argv += ["--file", args.file]
    if args.info:
        argv += ["--info", args.info]
    if args.template:
        argv += ["--template", args.template]
    return run(argv, timeout=LONG_TIMEOUT)[0]


def cmd_stage(args):
    script = SCRIPTS / "run_workflow.py"
    if not need(script, "stage"):
        return 1
    argv = [script, "--stage", args.stage, "--project", args.project]
    if args.file:
        argv += ["--file", args.file]
    if args.info:
        argv += ["--info", args.info]
    if args.template:
        argv += ["--template", args.template]
    return run(argv, timeout=LONG_TIMEOUT)[0]


# --------------------------------------------------------------------------
# 参数解析
# --------------------------------------------------------------------------
def build_parser():
    ap = argparse.ArgumentParser(
        prog="tech.py",
        description="技术部统一入口：图纸解析 / 资料检索 / 方案编制 / 会审 / 配图 / 工期 / 交付门禁",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="示例：\n  py _脚本/tech.py run 宿舍楼 --file 图纸/建施.dwg\n"
               "  py _脚本/tech.py stage 09 宿舍楼\n"
               "  py _脚本/tech.py projects --json")
    sub = ap.add_subparsers(dest="cmd", metavar="<子命令>")

    p = sub.add_parser("list", help="列出阶段与子命令"); p.set_defaults(func=cmd_list)

    p = sub.add_parser("doctor", help="环境自检")
    p.add_argument("--json", action="store_true"); p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("projects", help="项目列表")
    p.add_argument("--json", action="store_true"); p.set_defaults(func=cmd_projects)

    p = sub.add_parser("status", help="项目状态")
    p.add_argument("project"); p.add_argument("--json", action="store_true"); p.set_defaults(func=cmd_status)

    p = sub.add_parser("init", help="初始化项目")
    p.add_argument("project")
    p.add_argument("--drawing-dir", dest="drawing_dir", default="")
    p.add_argument("--task", default="")
    p.add_argument("--desc", default="")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("parse", help="图纸解析（文件或目录）")
    p.add_argument("target", help="图纸文件或目录")
    p.add_argument("--project", default="demo")
    p.add_argument("--out", default="")
    p.add_argument("--mode", default="dl", choices=["fast", "dl", "rapid", "v6"])
    p.add_argument("--pages", type=int, default=3)
    p.set_defaults(func=cmd_parse)

    p = sub.add_parser("search", help="资料检索")
    p.add_argument("keywords")
    p.add_argument("--source", default="all")
    p.add_argument("--top", type=int, default=5)
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("scheme", help="方案生成")
    p.add_argument("project")
    p.add_argument("--template", default="")
    p.add_argument("--all", action="store_true")
    p.add_argument("--list", action="store_true")
    p.add_argument("--info", default="")
    p.set_defaults(func=cmd_scheme)

    p = sub.add_parser("audit", help="图纸会审出表")
    p.add_argument("project"); p.set_defaults(func=cmd_audit)

    p = sub.add_parser("images", help="智能配图")
    p.add_argument("project")
    p.add_argument("--docx", default="")
    p.add_argument("--out", default="")
    p.add_argument("--use-spec", dest="use_spec", action="store_true")
    p.add_argument("--use-web", dest="use_web", action="store_true")
    p.set_defaults(func=cmd_images)

    p = sub.add_parser("schedule", help="工期编排")
    p.add_argument("project")
    p.add_argument("--template", default="")
    p.add_argument("--from-excel", dest="from_excel", default="")
    p.add_argument("--from-project", dest="from_project", default="")
    p.add_argument("--out-dir", dest="out_dir", default="")
    p.set_defaults(func=cmd_schedule)

    p = sub.add_parser("deliver", help="交付门禁")
    p.add_argument("project")
    p.add_argument("--json", action="store_true")
    p.add_argument("--fix", action="store_true")
    p.set_defaults(func=cmd_deliver)

    p = sub.add_parser("run", help="跑完整流水线")
    p.add_argument("project")
    p.add_argument("--file", default="")
    p.add_argument("--info", default="")
    p.add_argument("--template", default="")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("stage", help="只跑某阶段")
    p.add_argument("stage", choices=[k for k, _ in STAGES])
    p.add_argument("project")
    p.add_argument("--file", default="")
    p.add_argument("--info", default="")
    p.add_argument("--template", default="")
    p.set_defaults(func=cmd_stage)

    return ap


def main():
    ap = build_parser()
    args = ap.parse_args()
    if not getattr(args, "cmd", None):
        ap.print_help()
        return 0
    try:
        return args.func(args) or 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
