# -*- coding: utf-8 -*-
"""
sync_skills.py — 技术部技能单一来源同步器
==========================================
技能正文只维护一份：H:\\aiyfg\\技术部\\技能\\<id>\\SKILL.md
本脚本把它同步到两个平台目录，并按平台约定改写 `name:`：

    Hana      %USERPROFILE%\\.hanako\\skills\\建筑\\<分类>\\<id>\\SKILL.md   （name 保持中文）
    OpenCode  H:\\aiyfg\\.agents\\skills\\工程CAD\\<id>\\SKILL.md           （name 改为英文 id）

用法
----
    py _脚本/sync_skills.py            # 同步
    py _脚本/sync_skills.py --check    # 只检查是否一致（不一致返回 1）

为什么要有这个脚本
------------------
2026-10 前同一批技能在 3 个目录里各有手抄副本，改一处不同步其余，
导致"技能说一套、脚本做一套"。现在副本由脚本生成，正文不允许手改。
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

ROOT = Path(__file__).resolve().parent.parent      # 技术部
SOURCE_DIR = ROOT / "技能"
HANA_ROOT = Path.home() / ".hanako" / "skills" / "建筑"
OPENCODE_ROOT = ROOT.parent / ".agents" / "skills" / "工程CAD"

# id -> (Hana 分类目录, 是否保留中文 name)
SKILLS = {
    "tech-dept-workflow": "④工具与协作",
    "dwg-parser": "①图纸与数据",
    "scheme-pipeline": "②方案编制",
    "drawing-review": "①图纸与数据",
}


def read_source(skill_id: str) -> str:
    p = SOURCE_DIR / skill_id / "SKILL.md"
    if not p.exists():
        raise FileNotFoundError("技能源文件不存在：%s" % p)
    return p.read_text(encoding="utf-8")


def with_name(text: str, name: str) -> str:
    """只替换 front matter 里的第一处 name: 行。"""
    return re.sub(r"(?m)^name:\s*.*$", "name: %s" % name, text, count=1)


def targets(skill_id: str):
    hana = HANA_ROOT / SKILLS[skill_id] / skill_id / "SKILL.md"
    opencode = OPENCODE_ROOT / skill_id / "SKILL.md"
    return [(hana, None), (opencode, skill_id)]   # None = 保持原文（中文 name）


def main():
    ap = argparse.ArgumentParser(description="同步技术部技能到 Hana / OpenCode")
    ap.add_argument("--check", action="store_true", help="只检查，不写入")
    args = ap.parse_args()

    problems = 0
    for skill_id in SKILLS:
        src = read_source(skill_id)
        for path, name in targets(skill_id):
            expected = src if name is None else with_name(src, name)
            if args.check:
                if not path.exists():
                    print("✗ 缺失  %s" % path)
                    problems += 1
                elif path.read_text(encoding="utf-8") != expected:
                    print("✗ 不同步 %s" % path)
                    problems += 1
                else:
                    print("✓ 一致  %s" % path)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(expected, encoding="utf-8")
                print("写入  %s" % path)

    if args.check:
        if problems:
            print("\n共 %d 处不一致：请运行 py _脚本/sync_skills.py" % problems)
            return 1
        print("\n全部一致。")
    else:
        print("\n同步完成（源：%s）" % SOURCE_DIR)
    return 0


if __name__ == "__main__":
    sys.exit(main())
