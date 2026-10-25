#!/usr/bin/env python3
"""
hash_check.py — 断点续传上游数据哈希校验

断点续传恢复时，自动比对 project_data.json 和有效规范清单的 MD5 哈希值。
上游图纸/规范发生更新则自动重新加载数据，杜绝使用过期数据编制方案。

与_data_hash.json 配合使用：
  解析完成后 → 计算哈希 → 写入_data_hash.json
  断点恢复时 → 读取_data_hash.json → 对比当前哈希 → 不一致则标记过期

用法:
  py scripts/hash_check.py save <项目路径>          # 保存当前哈希
  py scripts/hash_check.py check <项目路径>          # 校验哈希一致性
  py scripts/hash_check.py auto <项目路径>           # 自动模式：校验→不一致则重载
"""

import os, sys, json, hashlib
from pathlib import Path


def file_md5(filepath):
    """计算文件MD5"""
    if not filepath or not os.path.exists(filepath):
        return None
    h = hashlib.md5()
    with open(filepath, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            h.update(chunk)
    return h.hexdigest()


def get_hash_file(project_dir):
    """获取哈希记录文件路径"""
    return os.path.join(project_dir, "_data_hash.json")


def get_expected_files(project_dir):
    """获取需要校验的上游文件列表"""
    return {
        "project_data": os.path.join(project_dir, "_图纸解析", "project_data.json"),
        "valid_specs": os.path.join(project_dir, "_事实层", "有效规范清单.md"),
    }


def save_hashes(project_dir):
    """保存当前上游文件哈希值"""
    files = get_expected_files(project_dir)
    hashes = {}
    all_found = True
    for key, path in files.items():
        h = file_md5(path)
        if h:
            hashes[key] = h
            print(f"  ✅ {key}: {os.path.basename(path)} → MD5={h[:12]}...")
        else:
            hashes[key] = None
            print(f"  ⚠️ {key}: 文件不存在或无法读取")
            all_found = False

    hash_file = get_hash_file(project_dir)
    record = {
        "files": hashes,
        "description": "上游数据哈希快照。断点续传时对比此值判断数据是否变更。"
    }
    with open(hash_file, 'w', encoding='utf-8') as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
    print(f"  📝 哈希已保存: {hash_file}")
    return all_found


def check_hashes(project_dir):
    """校验当前上游文件哈希与保存值是否一致"""
    hash_file = get_hash_file(project_dir)
    if not os.path.exists(hash_file):
        print(f"  ❌ 未找到哈希记录: {hash_file}")
        print(f"     请先运行: py scripts/hash_check.py save <项目路径>")
        return {"changed": True, "reason": "no_hash_record", "details": {}}

    with open(hash_file, 'r', encoding='utf-8') as f:
        saved = json.load(f)

    files = get_expected_files(project_dir)
    changed_keys = []
    details = {}

    for key, path in files.items():
        saved_hash = saved.get("files", {}).get(key)
        current_hash = file_md5(path)

        details[key] = {
            "path": path,
            "saved_hash": saved_hash[:12] + "..." if saved_hash else None,
            "current_hash": current_hash[:12] + "..." if current_hash else None,
            "exists": current_hash is not None
        }

        if saved_hash != current_hash:
            changed_keys.append(key)
            details[key]["changed"] = True
            print(f"  🔄 {key}: 已变更 (保存={saved_hash[:12] if saved_hash else 'N/A'}... → 当前={current_hash[:12] if current_hash else 'N/A'}...)")
        else:
            details[key]["changed"] = False
            print(f"  ✅ {key}: 一致 ({current_hash[:12] if current_hash else 'N/A'}...)")

    result = {
        "changed": len(changed_keys) > 0,
        "changed_keys": changed_keys,
        "reason": "data_updated" if changed_keys else "up_to_date",
        "details": details
    }

    if not changed_keys:
        print(f"\n  ✅ 所有上游数据未变更，可直接从断点继续")
    else:
        print(f"\n  ⚠️ 以下数据已变更，建议重新加载: {', '.join(changed_keys)}")

    return result


def auto_reload(project_dir):
    """自动模式：校验一致性→不一致则标记需要重载"""
    result = check_hashes(project_dir)

    if result["changed"]:
        print(f"\n  🔄 检测到上游数据变更，标记断点数据过期...")
        # 标记_progress.json中的对应步骤为"需重载"
        progress_file = None
        for p in [os.path.join(project_dir, "_progress.json"),
                  os.path.join(project_dir, "scheme_pipeline", os.path.basename(project_dir), "_progress.json")]:
            if os.path.exists(p):
                progress_file = p
                break

        if progress_file:
            with open(progress_file, 'r', encoding='utf-8') as f:
                progress = json.load(f)

            progress["_hash_check"] = {
                "status": "data_changed",
                "changed_keys": result["changed_keys"],
                "message": f"上游数据已变更({', '.join(result['changed_keys'])})，请重新执行依赖步骤",
                "auto_reload_pending": True
            }

            with open(progress_file, 'w', encoding='utf-8') as f:
                json.dump(progress, f, ensure_ascii=False, indent=2)
            print(f"  ✅ 已标记_progress.json，方案编制将重新加载上游数据")
        else:
            print(f"  ⚠️ 未找到_progress.json，请在启动时手动确认数据有效性")

        return {"reload_needed": True, "changed_keys": result["changed_keys"]}
    else:
        print(f"\n  ✅ 数据一致，直接继续")
        return {"reload_needed": False, "changed_keys": []}


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("用法:")
        print("  py scripts/hash_check.py save   <项目路径>    # 保存当前哈希")
        print("  py scripts/hash_check.py check  <项目路径>    # 校验哈希一致性")
        print("  py scripts/hash_check.py auto   <项目路径>    # 自动校验+标记")
        sys.exit(1)

    command = sys.argv[1]
    project_dir = sys.argv[2]

    if not os.path.isdir(project_dir):
        print(f"❌ 项目目录不存在: {project_dir}")
        sys.exit(1)

    print(f"\n{'='*50}")
    print(f"  断点哈希校验 — {command.upper()}")
    print(f"{'='*50}")

    if command == "save":
        save_hashes(project_dir)
    elif command == "check":
        check_hashes(project_dir)
    elif command == "auto":
        auto_reload(project_dir)
    else:
        print(f"❌ 未知命令: {command}")
        sys.exit(1)
