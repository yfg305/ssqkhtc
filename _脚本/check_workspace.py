#!/usr/bin/env python3
"""工作区根路径校验与迁移工具

用法:
  py check_workspace.py              # 校验当前配置一致性
  py check_workspace.py --migrate D:/new_root  # 迁移到新路径

校验内容:
  1. ROOT.env 与 角色-工具适配.config.json 的 workspace_root 是否一致
  2. 路径是否含中文/空格/特殊符号
  3. 路径指向的目录是否存在
"""
import os, sys, json, re
from pathlib import Path

# 控制台编码兜底：中文 Windows 默认 GBK 控制台无法打印 ✅/⚠️/❌ 等字符，
# 会导致脚本在最后输出阶段崩溃（UnicodeEncodeError）。统一转 UTF-8 输出。
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

TECH_DIR = Path(__file__).parent.parent.resolve()
ROOT_ENV = TECH_DIR / "_配置" / "ROOT.env"
CONFIG_JSON = TECH_DIR / "_配置" / "角色-工具适配.config.json"

def read_root_env():
    """读取 ROOT.env 中的 workspace_root"""
    if not ROOT_ENV.exists():
        return None, "ROOT.env 不存在"
    with open(ROOT_ENV, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line.startswith('workspace_root'):
                parts = line.split('=', 1)
                if len(parts) >= 2:
                    val = parts[1].strip()
                    # [v3.3] 去除行尾注释（# 之后）
                    if '#' in val:
                        val = val.split('#', 1)[0].strip()
                    val = val.strip('"').strip("'").strip()
                    if val:
                        return val, None
        return None, "ROOT.env 中未找到 workspace_root 定义"
    return None, "读取失败"

def read_config_root():
    """读取 config.json 中的 workspace_root.value"""
    if not CONFIG_JSON.exists():
        return None, "角色-工具适配.config.json 不存在"
    try:
        with open(CONFIG_JSON, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
        val = cfg.get('workspace_root', {}).get('value', '')
        if val:
            return val, None
        return None, "配置文件中未找到 workspace_root.value"
    except Exception as e:
        return None, f"配置文件读取失败: {e}"

def check_path_valid(path):
    """检查路径是否合法"""
    issues = []
    if re.search(r'[\u4e00-\u9fff\s]', path):
        issues.append("含中文或空格")
    if not os.path.isdir(path):
        issues.append("目录不存在")
    return issues

def do_migrate(new_root):
    """迁移 workspace_root 到新路径"""
    new_root = new_root.replace('\\', '/').rstrip('/')
    
    # 检查新路径合法性
    issues = check_path_valid(new_root)
    if issues:
        print(f"❌ 新路径有问题: {', '.join(issues)}")
        return False
    
    updates = []
    
    # 1. 更新 ROOT.env
    if ROOT_ENV.exists():
        lines = []
        with open(ROOT_ENV, 'r', encoding='utf-8') as f:
            for line in f:
                if line.startswith('workspace_root'):
                    lines.append(f'workspace_root = "{new_root}"\n')
                else:
                    lines.append(line)
        with open(ROOT_ENV, 'w', encoding='utf-8') as f:
            f.writelines(lines)
        updates.append("ROOT.env")
    else:
        print("⚠️  ROOT.env 不存在，已跳过")
    
    # 2. 更新 config.json
    if CONFIG_JSON.exists():
        with open(CONFIG_JSON, 'r', encoding='utf-8') as f:
            cfg = json.load(f)
        cfg['workspace_root']['value'] = new_root
        with open(CONFIG_JSON, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        updates.append("角色-工具适配.config.json")
    else:
        print("⚠️  角色-工具适配.config.json 不存在，已跳过")
    
    if updates:
        print(f"✅ 已更新: {', '.join(updates)}")
        print(f"   新根路径: {new_root}")
    return True

def main():
    import argparse
    parser = argparse.ArgumentParser(description="工作区根路径校验与迁移工具")
    parser.add_argument("--migrate", metavar="新根路径", help="迁移到指定新路径")
    parser.add_argument("--quiet", action="store_true", help="安静模式")
    args = parser.parse_args()
    
    if args.migrate:
        success = do_migrate(args.migrate)
        sys.exit(0 if success else 1)
    
    # 校验模式
    env_root, env_err = read_root_env()
    cfg_root, cfg_err = read_config_root()
    
    all_ok = True
    
    # 检查文件存在性
    if not ROOT_ENV.exists():
        print("❌  ROOT.env 不存在")
        all_ok = False
    if not CONFIG_JSON.exists():
        print("❌  角色-工具适配.config.json 不存在")
        all_ok = False
    
    if not all_ok:
        sys.exit(1)
    
    # 读取结果
    print(f"ROOT.env 中的 workspace_root:         {env_root or '未找到'}")
    print(f"角色-工具适配.config.json 中的值:      {cfg_root or '未找到'}")
    
    # 一致性检查
    if env_root and cfg_root:
        if env_root == cfg_root:
            print("✅ 两处配置一致")
        else:
            print(f"❌ 配置不一致！ROOT.env={env_root}  !=  config.json={cfg_root}")
            print(f"   请运行: py check_workspace.py --migrate {env_root or cfg_root}")
            all_ok = False
    
    # 路径合法性检查
    for label, root in [("ROOT.env", env_root), ("config.json", cfg_root)]:
        if not root: continue
        issues = check_path_valid(root)
        if issues:
            print(f"⚠️  {label} 路径问题: {', '.join(issues)}")
            all_ok = False
    
    # 路径格式检查
    for label, root in [("ROOT.env", env_root), ("config.json", cfg_root)]:
        if not root: continue
        if '\\' in root:
            print(f"⚠️  {label} 路径包含反斜杠，建议统一使用正斜杠 /")
            all_ok = False
    
    # [v3.3] 目录污染检测：技术部是代码库，业务数据（图纸/成果/日志）上移到 OH-Works 级，技术部下为 junction 链接
    business_dirs = ['图纸', '成果', '日志']
    tech_dir = os.path.join(env_root or '', '技术部') if env_root else ''
    works_dir = os.path.join(env_root or '', 'OH-Works') if env_root else ''
    if tech_dir and os.path.isdir(tech_dir):
        def _is_link(path):
            """判断是否为链接（Windows junction 用 ReparsePoint 属性检测）"""
            if os.path.islink(path):
                return True
            try:
                import ctypes
                FILE_ATTRIBUTE_REPARSE_POINT = 0x400
                attrs = ctypes.windll.kernel32.GetFileAttributesW(path)
                return bool(attrs != -1 and (attrs & FILE_ATTRIBUTE_REPARSE_POINT))
            except Exception:
                return False
        for bd in business_dirs:
            full = os.path.join(tech_dir, bd)
            if os.path.isdir(full):
                if _is_link(full):
                    print(f"✅  技术部/{bd}/ 是 junction 链接（指向 OH-Works/{bd}/）")
                else:
                    items = [i for i in os.listdir(full) if i.lower() != 'readme.md']
                    if items:
                        print(f"❌  技术部/{bd}/ 是实体目录且非空（{len(items)}项）！业务文件应放 OH-Works/{bd}/，此处应改为 junction 链接")
                        all_ok = False
                    else:
                        print(f"⚠️  技术部/{bd}/ 是空实体目录，建议改为 junction 链接指向 OH-Works/{bd}/")
            else:
                print(f"⚠️  技术部/{bd}/ 缺失（建议创建 junction 指向 OH-Works/{bd}/）")
    if works_dir and os.path.isdir(works_dir):
        for bd in business_dirs + ['projects']:
            full = os.path.join(works_dir, bd)
            if os.path.isdir(full):
                items = os.listdir(full)
                print(f"✅  OH-Works/{bd}/ 存在（{'空' if not items else f'{len(items)}项'}）")
            else:
                print(f"⚠️  OH-Works/{bd}/ 缺失（建议创建）")
    
    if all_ok:
        print("✅ 所有校验通过")
        sys.exit(0)
    else:
        print("\n迁移命令: py check_workspace.py --migrate <新路径>")
        sys.exit(1)

if __name__ == "__main__":
    main()
