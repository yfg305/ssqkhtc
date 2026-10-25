# -*- coding: utf-8 -*-
"""
sync_roles.py — 技术部角色注册同步器
====================================
把 `技术部/角色/` 下的源文件组装成 Hana 的 agent 文件：

    角色/persona-建人格.md + 角色/ishiki-建人格.md  →  agents/<建人格>/AGENTS.md
    角色/ishiki-造价工程师.md                       →  agents/<造价工程师>/AGENTS.md
    角色/描述-<角色>.md                             →  agents/<角色>/description.md

为什么这么做
------------
2026-10 前注册版 AGENTS.md 只有人格、没有技术部运行协议，而 `角色/ishiki-*.md`
另存一份协议，两边靠手抄同步，必然漂移（实测差异 143 行）。现在注册文件由
源文件生成，只允许改源文件。

用法
----
    py _脚本/sync_roles.py            # 同步（缺 agent 目录时自动创建）
    py _脚本/sync_roles.py --check    # 只检查是否一致
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent          # 技术部
ROLE_DIR = ROOT / "角色"
AGENTS_ROOT = Path.home() / ".hanako" / "agents"

HEADER = ("<!-- 本文件由 技术部/_脚本/sync_roles.py 生成，请勿手改。\n"
          "     修改 角色/persona-*.md 或 角色/ishiki-*.md 后运行：\n"
          "     py H:\\aiyfg\\技术部\\_脚本\\sync_roles.py -->\n\n")

# 角色名 -> 源文件列表（按顺序拼接）、描述文件、新建时的 agent 目录名
ROLES = {
    "建人格": {
        "sources": ["persona-建人格.md", "ishiki-建人格.md"],
        "description": "描述-建人格.md",
        "new_agent_id": None,          # 已注册，按 config 里的 name 查找
    },
    "造价工程师": {
        "sources": ["ishiki-造价工程师.md"],
        "description": "描述-造价工程师.md",
        "new_agent_id": "agent-mudi9zj1",
    },
}

AGENT_NAME_RE = re.compile(r"(?m)^\s{2}name:\s*(.+?)\s*$")


def read_text(p: Path) -> str:
    if not p.exists():
        raise FileNotFoundError("源文件不存在：%s" % p)
    return p.read_text(encoding="utf-8")


def compose_agents_md(role: str) -> str:
    parts = [HEADER.rstrip("\n")]
    for name in ROLES[role]["sources"]:
        parts.append(read_text(ROLE_DIR / name).strip())
    return "\n\n---\n\n".join(parts) + "\n"


def compose_description(role: str) -> str:
    return read_text(ROLE_DIR / ROLES[role]["description"]).strip() + "\n"


def find_agent(role: str):
    """在 agents/ 下按 config.yaml 的 agent.name 找角色目录。"""
    if not AGENTS_ROOT.is_dir():
        return None
    for d in sorted(AGENTS_ROOT.iterdir()):
        cfg = d / "config.yaml"
        if not cfg.is_file():
            continue
        try:
            m = AGENT_NAME_RE.search(cfg.read_text(encoding="utf-8"))
        except Exception:
            continue
        if m and m.group(1).strip() == role:
            return d
    return None


def create_agent(role: str, agent_id: str) -> Path:
    """以 建人格 的 config.yaml 为模板新建角色目录。"""
    base = find_agent("建人格")
    if base is None:
        raise RuntimeError("找不到建人格 agent，无法作为新建模板")
    dst = AGENTS_ROOT / agent_id
    if dst.exists():
        return dst
    for sub in ("memory", "sessions", "desk", "book", "avatars", "activity", "heartbeat"):
        (dst / sub).mkdir(parents=True, exist_ok=True)

    cfg = (base / "config.yaml").read_text(encoding="utf-8")
    cfg = re.sub(r"(?m)^(\s{2})name:\s*.*$", r"\1name: %s" % role, cfg, count=1)
    (dst / "config.yaml").write_text(cfg, encoding="utf-8")

    (dst / "AGENTS.md").write_text(compose_agents_md(role), encoding="utf-8")
    (dst / "description.md").write_text(compose_description(role), encoding="utf-8")
    (dst / "AGENTS.public.md").write_text(compose_description(role), encoding="utf-8")
    (dst / "pinned.md").write_text("", encoding="utf-8")
    (dst / "pinned-memory.json").write_text("[]\n", encoding="utf-8")
    return dst


def main():
    ap = argparse.ArgumentParser(description="同步技术部角色到 Hana agent")
    ap.add_argument("--check", action="store_true", help="只检查，不写入")
    args = ap.parse_args()

    if not AGENTS_ROOT.is_dir():
        print("找不到 Hana agents 目录：%s" % AGENTS_ROOT, file=sys.stderr)
        return 1

    problems = 0
    for role, spec in ROLES.items():
        agent_dir = find_agent(role)
        if agent_dir is None:
            if args.check:
                print("✗ 未注册  %s" % role)
                problems += 1
                continue
            agent_dir = create_agent(role, spec["new_agent_id"])
            print("新建 agent  %s -> %s" % (role, agent_dir))

        expected_md = compose_agents_md(role)
        expected_desc = compose_description(role)
        targets = [(agent_dir / "AGENTS.md", expected_md),
                   (agent_dir / "description.md", expected_desc)]

        for path, expected in targets:
            if args.check:
                if not path.exists():
                    print("✗ 缺失    %s" % path)
                    problems += 1
                elif path.read_text(encoding="utf-8") != expected:
                    print("✗ 不同步  %s" % path)
                    problems += 1
                else:
                    print("✓ 一致    %s" % path)
            else:
                path.write_text(expected, encoding="utf-8")
                print("写入      %s" % path)

    if args.check:
        if problems:
            print("\n共 %d 处不一致：运行 py _脚本/sync_roles.py" % problems)
            return 1
        print("\n全部一致。")
    else:
        print("\n同步完成。新建的角色需重启 Hana（或在设置页刷新）后可见。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
