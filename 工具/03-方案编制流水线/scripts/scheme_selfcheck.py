#!/usr/bin/env python3
"""
scheme_selfcheck.py — 内置方案自检脚本

方案内容填充完成后自动运行，在D审核前提前拦截低级错误。
校验项：
  1. 图纸参数匹配度 — 方案中的关键参数是否与project_data.json一致
  2. 规范编号有效性 — 引用的规范编号是否在有效规范清单中
  3. 尺寸逻辑矛盾 — 数据单位、数值范围合理性
  4. 图片占位缺失 — 是否还有【图片待定】占位符未处理

用法:
  py scripts/scheme_selfcheck.py <方案路径> [--json]
"""

import os, sys, re, json
from pathlib import Path


# 正则：疑似尺寸数值
RE_DIMENSION = re.compile(r'(\d+(?:\.\d+)?)\s*(mm|cm|m|MPa|kN|N/mm²|℃|%)')
# 正则：规范编号引用，如 GB 50016-2014、GB/T 50502-2009、JGJ 130-2011
# [2026-10-24 修] 原正则 [A-Z]{2,6} 不识别 GB/Txxx，导致带 /T 的标准从未被收录进白名单
RE_SPEC_REF = re.compile(r'((?:GB|JGJ|CJJ|JTG|DBJ|DB)\s*/?\s*T?\s*\d{4,5}(?:\s*-\s*\d{4})?)')
# 正则：图片占位符
RE_IMAGE_PLACEHOLDER = re.compile(r'【图片待定[^】]*】|【插入图片[^】]*】')
# 正则：常见错误尺寸
RE_SUSPICIOUS_SIZE = re.compile(r'(高度|宽度|长度|厚度|深度|间距)[：:]?\s*(\d+(?:\.\d+)?)\s*(mm|cm|m)')
# [v2.2] 大纲必需章节（GB/T 50502 要求，支持同义词：施工组织设计用"主要施工方案选择"，专项方案用"施工方法"）
REQUIRED_SECTIONS = [
    ('编制依据', ('编制依据',)),
    ('工程概况', ('工程概况',)),
    ('施工部署', ('施工部署',)),
    ('施工准备', ('施工准备',)),
    ('施工方法', ('施工方法', '主要施工方案', '施工方案选择', '主要施工方法')),
    ('质量', ('质量',)),
    ('安全', ('安全',)),
]
# [v2.2] 混凝土强度等级（值级比对用）
RE_CONCRETE = re.compile(r'C\d{2,3}')


def check_outline_completeness(content, scheme_name=''):
    """[v2.2] ⑤ 大纲完整性校验：方案必须含标准大纲必需章节（支持同义词）"""
    issues = []
    missing = []
    for label, keywords in REQUIRED_SECTIONS:
        if not any(kw in content for kw in keywords):
            missing.append(label)
    if missing:
        issues.append({
            "type": "大纲完整",
            "severity": "❌" if len(missing) >= 3 else "⚠️",
            "detail": f"缺少必需章节: {', '.join(missing)}（GB/T 50502 大纲要求）",
        })
    return issues


def check_expert_trigger(content, project_data_path=None):
    """[v2.2] ⑥ 危大触发检查：登记表/图纸参数达到论证阈值时，方案应含计算书/论证内容"""
    issues = []
    if not project_data_path or not os.path.exists(project_data_path):
        return []
    try:
        # 优先读 project_info.json（含 structure 分层），其次 project_data.json
        info_path = os.path.join(os.path.dirname(project_data_path), 'project_info.json')
        if os.path.exists(info_path):
            with open(info_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        else:
            with open(project_data_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
    except Exception:
        return []

    # 从 project_info/图纸数据取关键参数（兼容 project 为字符串或 dict）
    checks = [
        ('foundation_depth', 5, '基坑深度≥5m', '深基坑专家论证内容/计算书'),
        ('max_span', 18, '跨度≥18m', '高支模计算书（承载力/稳定性验算）'),
    ]
    # 遍历各分层取参数
    def _find_param(d, key):
        """递归在 project_info 各分层中找 key（支持 structure.max_span 等）"""
        if isinstance(d, dict):
            for k, v in d.items():
                if k == key:
                    if isinstance(v, dict):
                        return v.get('value')
                    return v
                if isinstance(v, dict):
                    r = _find_param(v, key)
                    if r is not None:
                        return r
        return None

    for key, threshold, desc, require in checks:
        v = _find_param(data, key)
        if v is None:
            continue
        m = re.search(r'\d+(?:\.\d+)?', str(v))
        if not m:
            continue
        val = float(m.group(0))
        if val >= threshold:
            has_content = ('计算书' in content) or ('专家论证' in content) or ('验算' in content)
            if not has_content:
                issues.append({
                    "type": "危大触发",
                    "severity": "❌",
                    "detail": f"{desc}（当前{val}），方案应含{require}",
                })
    return issues


def check_unverified_params(content):
    """[v2.2] ⑦ 无依据参数标注：方案中未标注来源的数字参数提示人工核实"""
    issues = []
    # 找含关键参数的句子但无【来源】标注
    param_kws = ['强度等级', '厚度', '间距', '承载力', '搭设高度', '跨度', '荷载']
    lines = [l.strip() for l in content.split('\n') if l.strip()]
    unverified = []
    for line in lines:
        if not any(k in line for k in param_kws):
            continue
        if '【来源' in line or '【参数依据' in line or '依据' in line:
            continue
        if re.search(r'C\d{2,3}|\d+\s*(?:mm|m|kN|MPa)', line):
            unverified.append(line[:50])
    if len(unverified) >= 3:
        issues.append({
            "type": "参数溯源",
            "severity": "ℹ️",
            "detail": f"{len(unverified)} 处参数未标注来源（交付版会去除标注，内部版建议补充），例: {unverified[0]}...",
        })
    return issues


def check_parameter_consistency(content, project_data_path=None):
    """① 图纸参数匹配度校验"""
    issues = []
    if not project_data_path or not os.path.exists(project_data_path):
        return []

    try:
        with open(project_data_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except:
        return [{"type": "参数匹配", "severity": "⚠️", "detail": "project_data.json 无法读取，跳过参数匹配校验"}]

    # 提取图纸中的关键参数（材料做法、尺寸标注等）
    drawing_params = set()
    for page in data.get("pages", []):
        for ent in page.get("entities", []):
            if ent.get("type") in ("material", "dimension", "text"):
                text = ent.get("text", "")
                if text and len(text) > 3:
                    drawing_params.add(text.strip())

    # 提取方案中的参数引用
    scheme_params = set()
    for m in RE_DIMENSION.finditer(content):
        scheme_params.add(m.group(0).strip())

    # 检查方案中是否有明显偏离图纸的参数（简化版：仅报告匹配度统计）
    overlap = scheme_params & drawing_params if drawing_params else set()
    ratio = len(overlap) / max(len(scheme_params), 1)

    if ratio < 0.3 and len(scheme_params) > 5:
        issues.append({
            "type": "参数匹配",
            "severity": "⚠️",
            "detail": f"方案参数与图纸匹配度偏低 ({ratio:.0%})，建议核实方案中的关键数值"
        })

    return issues


def check_spec_validity(content, spec_list_path=None):
    """② 规范编号有效性校验（[v2.2] 升级：版本状态 + GB 550xx 优先级提示）"""
    issues = []
    refs = set(RE_SPEC_REF.findall(content))

    if not refs:
        return []

    if not spec_list_path or not os.path.exists(spec_list_path):
        # 无规范清单时，仅报告引用情况
        return [{"type": "规范编号", "severity": "ℹ️", "detail": f"引用 {len(refs)} 条规范，但有效规范清单不存在，无法校验"}]

    try:
        with open(spec_list_path, 'r', encoding='utf-8') as f:
            spec_text = f.read()
    except:
        return [{"type": "规范编号", "severity": "⚠️", "detail": "有效规范清单读取失败"}]

    # [2026-10-24 重写] 解析规范目录，建两张表：
    #   ① 精确表：'GB50202-2018' -> {status, name}
    #   ② 标准号表：'GB50202' -> {'2018': status, ...}
    # 旧实现的三个缺陷：
    #   a. RE_SPEC_REF 不识别 GB/Txxx → 带 /T 的标准根本没进清单；
    #   b. 前缀匹配 base in v，使 GB/T50502-2025 命中 GB/T50502-2009 而被判通过；
    #   c. 清单不存在就整段跳过，自检形同虚设。
    cat_exact = {}
    cat_base = {}
    for line in spec_text.split('\n'):
        if not line.strip().startswith('|'):
            continue
        cols = [c.strip() for c in line.strip().strip('|').split('|')]
        if not cols:
            continue
        m = RE_SPEC_REF.search(cols[0])
        if not m:
            continue
        num = m.group(1).replace(' ', '').replace('—', '-')
        name = cols[1] if len(cols) > 1 else ''
        status = '废止' if any(k in line for k in ('废止', '代替')) else '现行'
        cat_exact[num] = {'status': status, 'name': name}
        if '-' in num:
            base, year = num.rsplit('-', 1)
            cat_base.setdefault(base, {})[year] = status
        else:
            cat_base.setdefault(num, {})[''] = status

    invalid_refs = []
    deprecated_hits = []
    version_mismatch = []
    old_style_hits = []
    # [v2.2] 非规范号模式：钢筋（HRB/HPB）、机械型号（ZL/DN/TC等）、强度（C\d+）等
    NON_SPEC = re.compile(r'^(?:HRB|HPB|ZL|DN|PC|QTZ|SC|PM|TC\d{1,4}|BX|C\d{2,3}|M\d|P\d|Φ|φ)', re.I)
    for ref in refs:
        if NON_SPEC.match(ref):
            continue
        ref_norm = ref.replace(' ', '').replace('—', '-')

        # ① 精确命中（标准号+年份都在清单里）
        if ref_norm in cat_exact:
            if cat_exact[ref_norm]['status'] == '废止':
                deprecated_hits.append(ref)
            elif ref_norm.startswith(('GB50', 'JGJ')) and not ref_norm.startswith('GB550'):
                old_style_hits.append(ref)
            continue

        # ② 标准号在清单里，但年份对不上 → 版本号存疑（编造/过期）
        if '-' in ref_norm:
            base, year = ref_norm.rsplit('-', 1)
        else:
            base, year = ref_norm, ''
        if base in cat_base:
            years = cat_base[base]
            current = sorted([y for y, s in years.items() if s == '现行' and y])
            version_mismatch.append((ref, current[-1] if current else (sorted(years)[-1] if years else '')))
        else:
            invalid_refs.append(ref)

    if deprecated_hits:
        issues.append({
            "type": "规范编号",
            "severity": "❌",
            "detail": f"引用了已废止/被替代规范: {', '.join(deprecated_hits[:6])}，请核对现行版本",
        })
    if version_mismatch:
        sample = '; '.join('%s(清单现行:%s)' % (r, y) for r, y in version_mismatch[:6])
        issues.append({
            "type": "规范编号",
            "severity": "❌",
            "detail": f"{len(version_mismatch)} 处规范年份与现行目录不符: {sample}，疑为编造或过期版本",
        })
    if invalid_refs:
        issues.append({
            "type": "规范编号",
            "severity": "⚠️",  # 清单外引用→警告（清单可能不全）
            "detail": f"以下规范编号未在有效规范清单中找到: {', '.join(invalid_refs[:5])}{'...' if len(invalid_refs) > 5 else ''}",
        })
    if old_style_hits:
        issues.append({
            "type": "规范编号",
            "severity": "ℹ️",
            "detail": f"引用的老规范建议同时注明 GB 550xx 上位强制规范: {', '.join(old_style_hits[:4])}",
        })

    return issues


def check_dimension_logic(content):
    """③ 尺寸逻辑矛盾校验"""
    issues = []
    # 检查明显异常的尺寸值
    for m in RE_SUSPICIOUS_SIZE.finditer(content):
        name = m.group(1)
        value = float(m.group(2))
        unit = m.group(3)

        # 设定合理范围（根据常见建筑工程参数）
        if unit == 'mm':
            if name in ('高度', '长度', '宽度') and value < 10:
                issues.append({
                    "type": "尺寸逻辑",
                    "severity": "⚠️",
                    "detail": f"疑似异常: {name}={value}{unit}，明显偏小"
                })
            if name == '厚度' and value > 2000:
                issues.append({
                    "type": "尺寸逻辑",
                    "severity": "⚠️",
                    "detail": f"疑似异常: {name}={value}{unit}，明显偏大"
                })
        elif unit == 'm':
            if name in ('高度', '长度', '宽度') and value > 500:
                issues.append({
                    "type": "尺寸逻辑",
                    "severity": "⚠️",
                    "detail": f"疑似异常: {name}={value}{unit}，是否应为mm？"
                })

    return issues


def check_image_placeholders(content):
    """④ 图片占位缺失校验"""
    issues = []
    placeholders = RE_IMAGE_PLACEHOLDER.findall(content)

    if placeholders:
        issues.append({
            "type": "图片占位",
            "severity": "⚠️",
            "detail": f"发现 {len(placeholders)} 处图片占位符未替换: {placeholders[0][:30]}"
        })

    return issues


def run_all_checks(content, project_data_path=None, spec_list_path=None):
    """运行全部自检项（[v2.2] 新增大纲完整性/危大触发/参数溯源）"""
    all_issues = []
    all_issues.extend(check_outline_completeness(content))
    all_issues.extend(check_parameter_consistency(content, project_data_path))
    all_issues.extend(check_spec_validity(content, spec_list_path))
    all_issues.extend(check_dimension_logic(content))
    all_issues.extend(check_image_placeholders(content))
    all_issues.extend(check_expert_trigger(content, project_data_path))
    all_issues.extend(check_unverified_params(content))

    return all_issues


def print_report(issues, scheme_name):
    """打印自检报告"""
    errors = [i for i in issues if i.get('severity') == '❌']
    warnings = [i for i in issues if i.get('severity') == '⚠️']
    infos = [i for i in issues if i.get('severity') == 'ℹ️']

    print(f"\n{'='*60}")
    print(f"  方案自检报告 — {scheme_name}")
    print(f"{'='*60}")

    if not issues:
        print(f"\n  ✅ 所有检查通过，方案质量良好！")
        return True

    for issue in issues:
        icon = issue.get('severity', 'ℹ️')
        print(f"  {icon} [{issue['type']}] {issue['detail']}")

    print(f"\n  📊 总计: ❌ {len(errors)} 错误, ⚠️ {len(warnings)} 警告, ℹ️ {len(infos)} 提示")

    if errors:
        print(f"\n  ❌ 以下问题建议修复后提交D审核:")
        for e in errors:
            print(f"     - {e['detail']}")

    return len(errors) == 0


def main():
    import argparse
    parser = argparse.ArgumentParser(description="施工方案自检脚本")
    parser.add_argument("scheme_path", help="方案Markdown或TXT文件路径")
    parser.add_argument("--json", action="store_true", help="JSON格式输出")
    parser.add_argument("--project", help="项目目录路径（可选，启用图纸参数匹配）")
    args = parser.parse_args()

    path = Path(args.scheme_path)
    if not path.exists():
        print(f"❌ 文件不存在: {path}")
        sys.exit(1)

    content = path.read_text(encoding='utf-8')

    # 解析上下游路径
    project_data = None
    spec_list = None
    if args.project:
        project_dir = Path(args.project)
        pd_path = project_dir / "_图纸解析" / "project_data.json"
        if pd_path.exists():
            project_data = str(pd_path)
        sl_path = project_dir / "_事实层" / "有效规范清单.md"
        if sl_path.exists():
            spec_list = str(sl_path)

    # [2026-10-24 修复] 规范清单回退：项目内 _事实层/有效规范清单.md 不存在时，
    # 改用 03 自带的 references/现行建筑规范标准目录.md。
    # 此前无回退，导致默认情况下规范校验永远跳过（“无法校验”），编造版本号拦不住。
    if not spec_list:
        default_cat = Path(__file__).resolve().parent.parent / "references" / "现行建筑规范标准目录.md"
        if default_cat.exists():
            spec_list = str(default_cat)

    issues = run_all_checks(content, project_data, spec_list)

    if args.json:
        print(json.dumps(issues, ensure_ascii=False, indent=2))
    else:
        print_report(issues, path.name)

    errors = [i for i in issues if i.get('severity') == '❌']
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()


