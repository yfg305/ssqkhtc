"""
技能管理器 - 图纸解析引擎的插件式技能加载系统

工作原理：
1. 通用解析产出的 _data.json 送入技能管理器
2. 扫描文本内容，自动识别匹配的专业技能
3. 匹配到的技能自动执行深度解析
4. 未匹配的技能不加载、不执行
"""

import os, sys, json, subprocess, re, time
from pathlib import Path

# 技能目录（__init__.py 就在 _skills/ 下，父目录即技能根）
SKILLS_DIR = Path(__file__).parent


def scan_skills():
    """扫描_skills目录，返回所有可用技能的元信息"""
    skills = []
    if not SKILLS_DIR.exists():
        return skills
    
    for skill_dir in sorted(SKILLS_DIR.iterdir()):
        if not skill_dir.is_dir():
            continue
        manifest = skill_dir / "skill.json"
        if manifest.exists():
            try:
                with open(manifest, 'r', encoding='utf-8') as f:
                    info = json.load(f)
                info["_dir"] = str(skill_dir)
                skills.append(info)
            except:
                pass
    return skills


def match_skill(skill_info, data):
    """判断_data.json是否匹配某个技能"""
    trigger = skill_info.get("trigger", {})
    mode = trigger.get("mode", "manual")
    
    if mode == "manual":
        return False  # 仅手动触发
    
    if mode == "auto":
        patterns = trigger.get("patterns", [])
        min_matches = trigger.get("min_matches", 3)
        keywords = trigger.get("keywords", [])
        
        # 从texts中收集所有文本内容
        all_texts = []
        for t in data.get("texts", []):
            text = t.get("text", "")
            if text and len(text) < 50:  # 过滤太长的文本
                all_texts.append(text)
        
        # 统计匹配次数
        match_count = 0
        for text in all_texts:
            for p in patterns:
                if re.search(p, text):
                    match_count += 1
                    break  # 一个文本只计一次
        
        # 检查关键词（放款条件）
        keyword_hit = 0
        full_text = " ".join(all_texts)
        for kw in keywords:
            if kw in full_text:
                keyword_hit += 1
        
        # 判定条件：模式匹配≥阈值，或 关键词命中≥2且模式匹配≥1
        matched = match_count >= min_matches
        if not matched and keyword_hit >= 2 and match_count >= 1:
            matched = True
        
        if matched:
            return {
                "matched": True,
                "match_count": match_count,
                "keyword_hits": keyword_hit,
                "reason": f"编号匹配{match_count}次" if match_count >= min_matches else f"编号{match_count}次+关键词{keyword_hit}个"
            }
    
    return False


def run_skill(skill_info, json_path, out_dir):
    """执行某个技能的全部脚本"""
    name = skill_info.get("name", "unknown")
    scripts = skill_info.get("scripts", {})
    skill_dir = skill_info.get("_dir", "")
    
    print(f"\n  🧠 [{name}] 技能已激活，开始深度解析...")
    
    # 找Node.js
    node_exe = None
    builtin_node = Path("H:/aiyfg/_tools/node/node.exe")
    if builtin_node.exists():
        node_exe = str(builtin_node)
    else:
        node_exe = os.environ.get("NODE_PATH") or "node"
    
    # 遍历执行所有脚本
    for script_name, script_file in scripts.items():
        # 优先在技能目录下找，再回退到工具根目录
        script_path = Path(skill_dir) / script_file
        if not script_path.exists():
            script_path = Path(__file__).parent.parent / script_file
        if not script_path.exists():
            print(f"    ⚠️ 脚本未找到: {script_file}")
            continue
        
        # 确定输出路径
        if script_name == "scene_graph":
            output = str(json_path).replace("_data.json", "_scene_graph.json")
        elif script_name == "beam_table":
            output = str(json_path).replace("_data.json", "_beam_table.json")
        else:
            output = str(json_path).replace("_data.json", f"_{script_name}.json")
        
        print(f"    → {script_name}...", end=" ")
        try:
            ret = subprocess.run(
                [node_exe, str(script_path), str(json_path), output],
                capture_output=True, text=True, timeout=120
            )
            # 提取关键信息
            for line in ret.stdout.split("\n"):
                line = line.strip()
                if any(kw in line for kw in ["构件数", "梁总数", "关系数", "输出:", "含截面", "含箍筋", "含纵筋"]):
                    print(line)
                    break
            else:
                print("完成")
        except Exception as e:
            print(f"失败: {e}")
    
    print(f"  ✅ [{name}] 深度解析完成")


def auto_detect_and_run(json_path, out_dir, force_skills=None):
    """
    自动检测_data.json并运行匹配的技能
    
    参数:
        json_path: _data.json路径
        out_dir: 输出目录
        force_skills: 强制运行的技能名称列表（手动触发）
    """
    if not os.path.exists(json_path):
        print(f"  ⚠️ 文件不存在: {json_path}")
        return
    
    # 读取_data.json
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    # 扫描可用技能
    all_skills = scan_skills()
    if not all_skills:
        print("  ℹ️ 未安装任何技能包")
        return
    
    # 匹配技能
    activated = []
    for skill in all_skills:
        name = skill.get("name", "?")
        
        # 手动指定
        if force_skills and name in force_skills:
            activated.append((skill, True, "手动指定"))
            continue
        
        # 自动匹配
        result = match_skill(skill, data)
        if result:
            activated.append((skill, False, result["reason"]))
    
    # 执行被激活的技能
    if not activated:
        return
    
    for skill, is_forced, reason in activated:
        name = skill.get("name", "?")
        label = skill.get("label", name)
        if is_forced:
            print(f"  🎯 用户指定技能: {label}")
        else:
            print(f"  🎯 自动识别: {label}（{reason}）")
        run_skill(skill, json_path, out_dir)
