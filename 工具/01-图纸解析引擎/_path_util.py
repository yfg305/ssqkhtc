#!/usr/bin/env python3
"""
技术部路径工具 — 所有脚本统一从此文件读取根路径。
迁移时只需修改 ROOT.env 中的 workspace_root，所有脚本自动跟随。
"""
import os, sys
from pathlib import Path

TECH_DIR = Path(__file__).parent.parent.resolve()   # 技术部根目录
ROOT_ENV_FILE = TECH_DIR / "_配置" / "ROOT.env"
DEFAULT_ROOT = TECH_DIR.parent                      # 默认 workspace_root = H:/aiyfg


def get_workspace_root():
    """读取 ROOT.env 中的 workspace_root，迁移时只需改这个文件"""
    root = str(DEFAULT_ROOT).replace('\\', '/')
    if ROOT_ENV_FILE.exists():
        try:
            with open(ROOT_ENV_FILE, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if line.startswith('workspace_root') and '=' in line:
                        val = line.split('=', 1)[1].strip().strip('"').strip("'")
                        if val:
                            root = val.replace('\\', '/')
        except:
            pass
    return root.rstrip('/')


def get_tech_dir():
    """返回技术部目录路径"""
    return str(TECH_DIR).replace('\\', '/')


def get_projects_dir():
    """返回项目成果根目录（业务数据位于 OH-Works 级）"""
    return f"{get_workspace_root()}/OH-Works/projects"


def get_project_dir(project_name):
    """返回指定项目的目录"""
    return f"{get_projects_dir()}/{project_name}"


def resolve_path(relative_path):
    """将相对路径解析为绝对路径（相对于 workspace_root）"""
    return f"{get_workspace_root()}/{relative_path.lstrip('/')}"


# 导出为模块级别的便捷变量
WORKSPACE_ROOT = get_workspace_root()
PROJECTS_DIR = get_projects_dir()
TECH = get_tech_dir()
