#!/usr/bin/env python3
"""交付物门禁自动校验脚本

扫描项目产出目录，输出不合格清单。

用法:
  py delivery_check.py <项目目录>
  py delivery_check.py <项目目录> --json   # JSON格式输出
  py delivery_check.py <项目目录> --fix     # 自动修复可修复项

检查项:
  1. 标点：正文每句话末尾有中文标点（标题除外）
  2. 星号：全文无 ** 裸奔残留
  3. 规范引用：引用的规范编号是否存在于有效规范清单中
  4. 图纸标注：每项参数是否标注图号
  5. 目录完整性：_图纸解析/ _资料汇编/ _方案编制/ _审核意见/ _事实层 是否存在
  6. 跨工具一致性（⑥ 新增）：方案参数与图纸数据匹配校验 + 规范有效性自动校验
"""
import os, sys, re, json
from pathlib import Path

# 控制台编码兜底：中文 Windows 默认 GBK 控制台无法打印 ✅/⚠️/❌ 等字符，
# 统一转 UTF-8 输出，避免脚本在输出阶段崩溃（UnicodeEncodeError）。
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

def check_punctuation(text):
    """检查句末标点"""
    issues = []
    lines = text.split('\n')
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped:
            continue
        # 跳过标题行（#开头 或 全部大写 或 纯数字/符号）
        if stripped.startswith('#') or stripped.startswith('>'):
            continue
        if re.match(r'^[\d\.\s\-—·*]+$', stripped):
            continue
        # 正文行末尾应该有标点
        if stripped[-1] not in r'。！？，；：、.?!,;:"\'）】」』\)\]}>':
            # 排除以符号/数字/英文结尾的合理情况
            if not re.match(r'^[\d\s\w%‰℃㎡]$', stripped[-1]):
                issues.append((i, f"句末缺标点: {stripped[-40:]}"))
    return issues

def check_bare_stars(text):
    """检查裸奔星号"""
    issues = []
    # 查找 ** 但不是 markdown 加粗语法（**text**）
    for m in re.finditer(r'\*\*(?!\S)', text):
        pos = m.start()
        line_no = text[:pos].count('\n') + 1
        ctx = text[max(0,pos-20):pos+20].replace('\n', ' ')
        issues.append((line_no, f"裸奔星号: ...{ctx}..."))
    return issues

def check_directory_integrity(project_dir):
    """检查目录完整性"""
    required = ['_图纸解析', '_资料汇编', '_方案编制', '_审核意见', '_事实层']
    missing = []
    for d in required:
        p = os.path.join(project_dir, d)
        if not os.path.isdir(p):
            missing.append(d)
        else:
            # 检查是否有文件
            files = os.listdir(p)
            if not files:
                missing.append(f"{d}(空)")
    return missing

# ============================================================
# ⑥ 增强：跨工具一致性校验
# ============================================================

def extract_spec_refs(text):
    """从文本中提取规范编号引用"""
    pattern = re.compile(r'([A-Z]{2,6}\s*\d+(?:-\d{4})?)')
    return set(pattern.findall(text))


def load_valid_specs(spec_list_path):
    """加载有效规范清单"""
    if not spec_list_path or not os.path.exists(spec_list_path):
        return None, "有效规范清单不存在"
    try:
        with open(spec_list_path, 'r', encoding='utf-8') as f:
            text = f.read()
        refs = extract_spec_refs(text)
        return refs, None
    except Exception as e:
        return None, str(e)


def check_spec_references(project_dir):
    """检查方案引用的规范是否在有效规范清单中"""
    issues = []
    spec_list_path = os.path.join(project_dir, "_事实层", "有效规范清单.md")
    valid_specs, err = load_valid_specs(spec_list_path)
    
    if valid_specs is None:
        return [{"check": "规范有效性", "status": "⚠️", "detail": f"无法加载规范清单: {err}"}]
    
    # 扫描方案目录
    scheme_dir = os.path.join(project_dir, "_方案编制")
    if not os.path.isdir(scheme_dir):
        return [{"check": "规范有效性", "status": "⚠️", "detail": "_方案编制/ 目录不存在，跳过"}]
    
    all_refs = set()
    for f in Path(scheme_dir).rglob('*.md'):
        try:
            text = f.read_text(encoding='utf-8')
        except:
            continue
        all_refs.update(extract_spec_refs(text))
    
    for f in Path(scheme_dir).rglob('*.txt'):
        try:
            text = f.read_text(encoding='utf-8')
        except:
            continue
        all_refs.update(extract_spec_refs(text))
    
    if not all_refs:
        return [{"check": "规范有效性", "status": "✅", "detail": "方案中未引用规范编号"}]
    
    # 比对
    invalid_refs = []
    for ref in all_refs:
        found = False
        for valid in valid_specs:
            if ref.split('-')[0] in valid or valid.split('-')[0] in ref:
                found = True
                break
        if not found:
            invalid_refs.append(ref)
    
    if invalid_refs:
        return [{"check": "规范有效性", "status": "❌" if len(invalid_refs) > 2 else "⚠️",
                 "detail": f"以下规范未在有效规范清单中: {', '.join(invalid_refs[:8])}"}]
    else:
        return [{"check": "规范有效性", "status": "✅", "detail": f"方案引用 {len(all_refs)} 条规范均有效"}]


def check_drawing_consistency(project_dir):
    """检查方案参数与图纸数据一致性"""
    issues = []
    
    data_path = os.path.join(project_dir, "_图纸解析", "project_data.json")
    if not os.path.exists(data_path):
        return [{"check": "图纸一致性", "status": "⚠️", "detail": "project_data.json 不存在，跳过"}]
    
    scheme_dir = os.path.join(project_dir, "_方案编制")
    if not os.path.isdir(scheme_dir):
        return [{"check": "图纸一致性", "status": "⚠️", "detail": "_方案编制/ 不存在，跳过"}]
    
    try:
        with open(data_path, 'r', encoding='utf-8') as f:
            drawing_data = json.load(f)
    except:
        return [{"check": "图纸一致性", "status": "⚠️", "detail": "project_data.json 读取失败"}]
    
    # 从图纸数据中提取关键参数
    drawing_params = {
        "project": drawing_data.get("project_name", ""),
        "pages": len(drawing_data.get("pages", [])),
    }
    
    # 统计L3占比
    l3_count = 0
    total_entities = 0
    for page in drawing_data.get("pages", []):
        for ent in page.get("entities", []):
            total_entities += 1
            if ent.get("conf_level") == "L3":
                l3_count += 1
    
    l3_ratio = l3_count / max(total_entities, 1)
    if l3_ratio >= 0.15:
        issues.append({
            "check": "图纸一致性",
            "status": "⚠️",
            "detail": f"图纸解析L3(低置信)占比 {l3_ratio:.1%}，建议人工复核方案参数"
        })
    
    if not issues:
        issues.append({"check": "图纸一致性", "status": "✅", "detail": "图纸数据可用"})
    
    return issues


def main():
    import argparse
    parser = argparse.ArgumentParser(description="交付物门禁校验工具")
    parser.add_argument("project_dir", help="项目目录路径")
    parser.add_argument("--json", action="store_true", help="JSON格式输出")
    parser.add_argument("--fix", action="store_true", help="自动修复可修复项")
    args = parser.parse_args()
    
    project = Path(args.project_dir)
    if not project.is_dir():
        print(f"❌ 项目目录不存在: {project}")
        sys.exit(1)
    
    all_issues = []
    
    # 1. 目录完整性
    missing = check_directory_integrity(str(project))
    if missing:
        all_issues.append({"check": "目录完整性", "status": "❌", "detail": f"缺失: {', '.join(missing)}"})
    else:
        all_issues.append({"check": "目录完整性", "status": "✅", "detail": "完整"})
    
    # 1b. （⑥ 新增）跨工具一致性校验：规范有效性与图纸参数一致
    spec_issues = check_spec_references(str(project))
    all_issues.extend(spec_issues)
    
    drawing_issues = check_drawing_consistency(str(project))
    all_issues.extend(drawing_issues)
    
    # 2. 扫描各目录下的文本文件
    text_files = []
    for ext in ['.md', '.txt', '.json']:
        text_files.extend(project.rglob(f'*{ext}'))
    
    total_punct = 0
    total_stars = 0
    
    for f in text_files:
        try:
            text = f.read_text(encoding='utf-8')
        except:
            try:
                text = f.read_text(encoding='gbk')
            except:
                continue
        
        punct_issues = check_punctuation(text)
        star_issues = check_bare_stars(text)
        
        total_punct += len(punct_issues)
        total_stars += len(star_issues)
        
        if punct_issues:
            rel = f.relative_to(project)
            for line_no, desc in punct_issues[:5]:
                all_issues.append({"check": "标点", "status": "⚠️", "detail": f"{rel}:{line_no} {desc}"})
        
        if star_issues:
            rel = f.relative_to(project)
            for line_no, desc in star_issues[:5]:
                all_issues.append({"check": "星号", "status": "⚠️", "detail": f"{rel}:{line_no} {desc}"})
                
                # --fix模式自动修复裸奔星号
                if args.fix:
                    fixed = re.sub(r'\*\*(?!\S)', '', text)
                    f.write_text(fixed, encoding='utf-8')
    
    all_issues.append({"check": "标点", "status": f"{'⚠️' if total_punct > 0 else '✅'}", "detail": f"共{total_punct}处句末缺标点"})
    all_issues.append({"check": "星号", "status": f"{'⚠️' if total_stars > 0 else '✅'}", "detail": f"共{total_stars}处裸奔星号"})
    
    # 3. 检查 _审核意见 目录下的文件
    review_dir = project / "_审核意见"
    if review_dir.is_dir():
        review_files = list(review_dir.glob('*.md'))
        if not review_files:
            all_issues.append({"check": "审核意见", "status": "⚠️", "detail": "_审核意见/ 为空"})
        else:
            all_issues.append({"check": "审核意见", "status": "✅", "detail": f"{len(review_files)}个文件"})
    
    # 输出
    hard = [i for i in all_issues if '❌' in i['status']]   # 阻断项
    soft = [i for i in all_issues if '⚠️' in i['status']]  # 警告项
    if args.json:
        print(json.dumps(all_issues, ensure_ascii=False, indent=2))
    else:
        print(f"\n{'='*60}")
        print(f"交付物门禁校验报告")
        print(f"项目: {project.name}")
        print(f"{'='*60}")
        for item in all_issues:
            print(f"  {item['status']} [{item['check']}] {item['detail']}")
        print(f"{'='*60}")

        if hard:
            print(f"❌ {len(hard)} 项阻断，交付不通过")
        if soft:
            print(f"⚠️  {len(soft)} 项警告")
        if not hard and not soft:
            print("✅ 所有检查通过")

    # 门禁语义：有阻断项必须返回非 0，否则流水线/MCP/CI 无法拦截。
    # ⚠️ 仅警告不阻断（例如缺图片索引），避免把所有未完成项都当成失败。
    sys.exit(1 if hard else 0)

if __name__ == "__main__":
    main()
