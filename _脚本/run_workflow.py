# -*- coding: utf-8 -*-
"""
run_workflow.py — 技术部自动化流水线串联引擎 (v1.0)

把技术部的独立工具模块按 data_flow 顺序串成一条自动化流水线：
    init_project → 01图纸解析 ‖ 02资料检索 → 03方案触发+方案生成 → 04会审
    → 05审核 → 06配图 → 09工期编排 → delivery_check → 汇总交付

每个环节即一个独立工具模块，可单独跑（--stage），也可整链跑（--all）。
运行时做: 项目初始化 / 依赖门禁 / 阶段调度 / 状态推进 / 事件日志 / 降级容错。

用法:
  python run_workflow.py --all    --project <项目名> --info <project_info.json>
  python run_workflow.py --stage 01 --project <项目名> --file <图纸文件>
  python run_workflow.py --list
"""
import argparse, json, os, subprocess, sys, time
from pathlib import Path

# 控制台编码兜底：中文 Windows 控制台/管道默认 GBK，输出中文阶段名会乱码或崩溃。
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# ---------------- 路径配置（跟随 workspace_root） ----------------
def _load_workspace_root():
    """从 _配置/ROOT.env 读取 workspace_root，读取失败退回默认值。
    迁移唯一入口是 ROOT.env，本脚本不应另写死路径。"""
    default = "H:/aiyfg"
    try:
        env = Path(__file__).parent.parent / "_配置" / "ROOT.env"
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

WORKSPACE = _load_workspace_root()
TECH_ROOT = Path(WORKSPACE) / "技术部"
OH = Path(WORKSPACE) / "OH-Works"
PROJECTS = OH / "projects"
PYTHON = sys.executable  # 用当前解释器调工具；也可指定专用 venv

# 阶段定义: 序号 -> (名称, 说明)
STAGES = {
    "init": "项目初始化",
    "01":   "图纸解析引擎 (CAD/PDF, 需环境)",
    "02":   "资料检索 / 自动提取项目信息",
    "03d":  "数据准备（登记表 → full_project_data.json）",
    "03t":  "方案触发判定 (scheme_trigger)",
    "03":   "方案生成 (scheme_generator)",
    "04":   "图纸会审（出表，需已有问题清单）",
    "05":   "审核闭环（人工阶段，无脚本）",
    "06":   "智能配图",
    "09":   "工期编排",
    "del":  "交付门禁 (delivery_check)",
}

TOOLS = {
    "01":  TECH_ROOT / "工具/01-图纸解析引擎/main.py",
    "02":  TECH_ROOT / "工具/02-资料检索/scripts/extract_project_info.py",
    "03d": TECH_ROOT / "工具/03-方案编制流水线/scripts/build_full_project_data.py",
    "03t": TECH_ROOT / "工具/03-方案编制流水线/scripts/scheme_trigger.py",
    "03":  TECH_ROOT / "工具/03-方案编制流水线/scripts/scheme_generator.py",
    "04":  TECH_ROOT / "工具/04-图纸会审/scripts/生成会审表.py",
    "06":  TECH_ROOT / "工具/06-智能配图/scripts/配图引擎.py",
    "09":  TECH_ROOT / "工具/09-工期编排/scripts/schedule_planner.py",
    "del": TECH_ROOT / "_脚本/delivery_check.py",
}

# 登记表模板（03d 找不到项目自己的登记表时使用，会得到示例数据）
REG_TEMPLATE = TECH_ROOT / "工具/03-方案编制流水线/references/项目信息登记表模板.xlsx"

EVENTS_LOG = TECH_ROOT / "日志/流水线事件.log"


# ---------------- 依赖门禁 ----------------
def check_import(mod):
    try:
        import importlib.util
        return importlib.util.find_spec(mod) is not None
    except Exception:
        return False

def env_gate(stage):
    """返回 (ok, 缺失依赖列表)"""
    need = {
        "01": ["fitz", "cv2", "onnxruntime", "rapidocr_onnxruntime", "ezdxf"],
        "02": ["openpyxl"],
        "03d": ["openpyxl"],
        "03": ["docx"],
        "09": ["openpyxl"],
        "04": ["openpyxl"],
        "06": ["PIL"],
    }
    miss = [m for m in need.get(stage, []) if not check_import(m)]
    return (len(miss) == 0, miss)


# ---------------- 日志 / 状态 ----------------
def log(msg):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line)
    try:
        with open(EVENTS_LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass

def update_status(project, stage, status, note=""):
    pj = PROJECTS / project
    stf = pj / "_STATUS.json"
    st = {"updated": time.strftime("%Y-%m-%d %H:%M:%S"), "stages": {}}
    if stf.exists():
        try:
            st = json.loads(stf.read_text(encoding="utf-8"))
        except Exception:
            pass
    st["stages"][stage] = {"status": status, "note": note, "t": st["updated"]}
    stf.parent.mkdir(parents=True, exist_ok=True)
    stf.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------- 项目初始化 ----------------
def init_project(name):
    root = PROJECTS / name
    for sub in ("_图纸解析", "_资料汇编", "_方案编制", "_审核意见", "_造价", "_事实层"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    log(f"[init] 项目 {name} 初始化完成 @ {root}")
    update_status(name, "init", "ok")
    return root


# ---------------- 阶段执行 ----------------
def run_stage(stage, project, project_info=None, drawing=None, out=None, extra=None, template=None):
    ok, miss = env_gate(stage)
    if stage in ("01",) and not ok:
        log(f"[{stage}] ⚠️ 依赖缺失 {'; '.join(miss)}，图纸解析需要 AutoCAD/OCR 环境，标记 SKIPPED")
        update_status(project, stage, "skipped", f"缺 {' '.join(miss)}")
        return False

    root = PROJECTS / project
    cmd = []
    if stage == "01":
        if not drawing:
            log(f"[01] 未提供图纸文件，跳过（请用 --file 指定 .dwg/.pdf）")
            update_status(project, stage, "skipped", "无图纸输入")
            return False
        cmd = [PYTHON, str(TOOLS["01"]), "pdf" if drawing.lower().endswith(".pdf") else "dwg",
               drawing, str(root / "_图纸解析")]
    elif stage == "02":
        # 从 01 解析成果提取中立项目信息（project_info.json）
        src = root / "_图纸解析"
        if not src.exists() or not any(src.iterdir()):
            log("[02] _图纸解析 为空，无解析成果可提取，跳过")
            update_status(project, stage, "skipped", "无解析成果")
            return False
        cmd = [PYTHON, str(TOOLS["02"]), str(src),
               "--out", str(root / "_资料汇编/project_info.json")]
    elif stage == "03d":
        # 登记表 → full_project_data.json（03 真正的入参，此前无任何脚本产出这个文件）
        excel = root / "项目信息登记表.xlsx"
        used_template = False
        if not excel.exists():
            excel = REG_TEMPLATE
            used_template = True
        if not excel.exists():
            log("[03d] 找不到登记表也无模板，跳过")
            update_status(project, stage, "skipped", "无登记表")
            return False
        info = project_info or str(root / "_资料汇编/project_info.json")
        cmd = [PYTHON, str(TOOLS["03d"]), "--excel", str(excel)]
        if os.path.exists(info):
            cmd += ["--project-info", info]
        cmd += ["--out", str(root / "_方案编制/full_project_data.json")]
        if used_template:
            log("[03d] ⚠️ 项目目录无 项目信息登记表.xlsx，改用模板示例数据（输出为模板样例，非本项目真实数据）")
    elif stage == "03t":
        pi = project_info or str(root / "_资料汇编/project_info.json")
        if not os.path.exists(pi):
            log(f"[03t] 未找到 project_info.json（{pi}），跳过")
            update_status(project, stage, "skipped", "无 project_info")
            return False
        cmd = [PYTHON, str(TOOLS["03t"]), pi, "--json"]
    elif stage == "03":
        # 数据源优先级：full_project_data.json > project_info > project_data.json
        # [2026-10-24 修复] 原先默认传 project_data.json，而 03 的 build_context
        # 要求 project 为 dict，01 产物里是字符串，必崩
        cand = [root / "_方案编制/full_project_data.json"]
        if project_info:
            cand.append(Path(project_info))
        cand.append(root / "_图纸解析/project_data.json")
        data = next((str(c) for c in cand if c and Path(c).exists()), None)
        if not data:
            log("[03] 无可用输入数据（full_project_data / project_info / project_data 均缺失），跳过")
            update_status(project, stage, "skipped", "无输入数据")
            return False
        tpl = template or "施工组织设计"
        cmd = [PYTHON, str(TOOLS["03"]), data, "--template", tpl, "--project", project,
               "--out", str(root / f"_方案编制/{tpl}.docx")]
        if not ok:
            log(f"[03] ⚠️ 依赖缺失({'; '.join(miss)})，方案生成将降级为框架提示")
            update_status(project, stage, "degraded", f"缺 {' '.join(miss)}")
            return False
    elif stage == "04":
        md = root / "_审核意见" / "会审问题清单.md"
        if not md.exists():
            log("[04] 未找到 _审核意见/会审问题清单.md（该清单需会审分析产出），标记 pending")
            update_status(project, stage, "pending", "缺会审问题清单.md")
            return False
        cmd = [PYTHON, str(TOOLS["04"]), str(md), str(root / "_审核意见/会审表.xlsx")]
    elif stage == "05":
        log("[05] 审核闭环为人工/AI 阶段：验证引擎在 01 目录 verify_base.py，"
            "判定标准在角色意识形态，无独立可执行入口")
        update_status(project, stage, "manual", "人工阶段，无脚本")
        return False
    elif stage == "06":
        # 智能配图：找 _方案编制 下的 docx（跳过已配图版），扫描【插入图片：关键词】占位符→嵌入
        sdir = root / "_方案编制"
        cand = [p for p in sdir.glob("*.docx") if "_配图版" not in p.name] if sdir.exists() else []
        if not cand:
            log("[06] _方案编制 无待配图 docx（或目录不存在），跳过")
            update_status(project, stage, "skipped", "无待配图方案")
            return False
        src = str(cand[0])
        out = src.replace(".docx", "_配图版.docx")
        idx = TECH_ROOT / "工具/06-智能配图/image_index.json"
        cmd = [PYTHON, str(TOOLS["06"]), src, "--out", out]
        if idx.exists():
            cmd += ["--index", str(idx)]
        else:
            log("[06] ⚠️ 未找到 image_index.json，配图引擎将退回图集/网络通道（或全部【图片待定】）")
    elif stage == "09":
        tmpl = TECH_ROOT / "工具/09-工期编排/工期登记模板.json"
        # 数据源优先：项目自己的登记表（工程概况最准）> 图纸解析产物
        excel = root / "项目信息登记表.xlsx"
        cmd = [PYTHON, str(TOOLS["09"]), "--template", str(tmpl)]
        if excel.exists():
            cmd += ["--from-excel", str(excel)]
        else:
            ddir = root / "_图纸解析"
            # [2026-10-24 修复] 原先写死 project_data.json，实际产物常名为 {图名}_data.json
            cand = [ddir / "project_data.json"]
            if ddir.exists():
                cand += sorted(ddir.glob("*_data.json"))
            src = next((c for c in cand if c.exists()), None)
            if not src:
                log("[09] 既无项目登记表也无解析数据（*_data.json），跳过")
                update_status(project, stage, "skipped", "无输入数据")
                return False
            cmd += ["--from-project", str(src)]
        cmd += ["--out-dir", str(root / "_方案编制")]
    elif stage == "del":
        cmd = [PYTHON, str(TOOLS["del"]), str(root), "--json"]
    else:
        log(f"[{stage}] 阶段 {STAGES.get(stage, stage)} 暂未绑定可执行脚本，标记 pending")
        update_status(project, stage, "pending", "无调用入口")
        return False

    log(f"[{stage}] 执行: {' '.join(cmd)}")
    try:
        tmo = 900 if stage == "03" else 300  # 方案生成逐章 LLM，耗时较长
        # 子脚本强制 UTF-8 输出，避免中文 Windows 下管道按 GBK 写入导致乱码。
        child_env = os.environ.copy()
        child_env["PYTHONIOENCODING"] = "utf-8"
        child_env["PYTHONUTF8"] = "1"
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=tmo, env=child_env)
        tail = (r.stdout[-800:] + "\n[stderr] " + r.stderr[-400:]).strip()
        log(f"[{stage}] 完成 rc={r.returncode}\n{tail}")
        update_status(project, stage, "ok" if r.returncode == 0 else "fail", tail[:200])
        return r.returncode == 0
    except subprocess.TimeoutExpired:
        log(f"[{stage}] 超时")
        update_status(project, stage, "timeout")
        return False


# ---------------- 主流程 ----------------
def main():
    ap = argparse.ArgumentParser(description="技术部自动化流水线")
    ap.add_argument("--all", action="store_true", help="跑完整链")
    ap.add_argument("--stage", help="只跑某阶段 (01/02/03d/03t/03/04/05/06/09/del)")
    ap.add_argument("--project", default="demo", help="项目名")
    ap.add_argument("--info", help="project_info.json 路径")
    ap.add_argument("--file", help="图纸文件 (01 用)")
    ap.add_argument("--template", default="", help="03 方案模板名（默认 施工组织设计）")
    ap.add_argument("--list", action="store_true", help="列出阶段")
    args = ap.parse_args()

    if args.list:
        for k, v in STAGES.items():
            print(f"{k:5} {v}")
        return

    if args.all:
        init_project(args.project)
        seq = ["01", "02", "03d", "03t", "03", "04", "06", "09", "del"]
        log(f"=== 启动整链流水线: {' → '.join(seq)} ===")
        for s in seq:
            run_stage(s, args.project, project_info=args.info, drawing=args.file, template=args.template)
        log(f"=== 整链跑完，状态看板见 {PROJECTS/args.project/'_STATUS.json'} ===")
    elif args.stage:
        run_stage(args.stage, args.project, project_info=args.info, drawing=args.file, template=args.template)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()