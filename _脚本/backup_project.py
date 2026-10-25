#!/usr/bin/env python3
"""项目关键文件备份脚本

每日自动备份 _STATUS.json + _事实层/ 到指定备份目录。
仅备份不可再生的关键文件（图纸和方案产物重新跑即可）。

用法:
  py backup_project.py <项目目录> [备份目录]
  
  备份目录默认：{workspace_root}/技术部/项目备份/
"""
import os, sys, shutil
from datetime import datetime
from pathlib import Path

DEFAULT_BACKUP = Path(__file__).parent / "项目备份"

def backup_project(project_dir, backup_dir=None):
    project = Path(project_dir)
    if not project.is_dir():
        print(f"❌ 项目目录不存在: {project}")
        return False
    
    backup_root = Path(backup_dir) if backup_dir else DEFAULT_BACKUP
    backup_root.mkdir(parents=True, exist_ok=True)
    
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_root / f"{project.name}_{ts}"
    backup_path.mkdir(parents=True, exist_ok=True)
    
    # 只备份关键文件
    patterns = [
        "_STATUS.json",
        "_事实层/",
        "_审核意见/",
    ]
    
    for pattern in patterns:
        src = project / pattern
        if src.exists():
            dst = backup_path / pattern.rstrip('/')
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
                count = len(list(dst.rglob('*')))
                print(f"  ✅ {pattern} ({count} 文件)")
            else:
                shutil.copy2(src, dst)
                print(f"  ✅ {pattern}")
        else:
            print(f"  ⚠️  {pattern} 不存在")
    
    # 清理旧备份：保留最近7天
    cutoff = datetime.now().timestamp() - 7 * 86400
    for old in backup_root.glob(f"{project.name}_*"):
        if old.is_dir():
            try:
                mtime = old.stat().st_mtime
                if mtime < cutoff:
                    shutil.rmtree(old)
                    print(f"  🗑️  清理旧备份: {old.name}")
            except:
                pass
    
    print(f"\n✅ 备份完成: {backup_path}")
    return True

def main():
    import argparse
    parser = argparse.ArgumentParser(description="项目关键文件备份")
    parser.add_argument("project_dir", help="项目目录路径")
    parser.add_argument("backup_dir", nargs='?', help="备份目录（可选）")
    args = parser.parse_args()
    
    backup_project(args.project_dir, args.backup_dir)

if __name__ == "__main__":
    main()
