#!/usr/bin/env python3
"""
calc_check.py — 方案参数化验算（v2.2 计算闭环）

对方案中的关键工程参数做量化验算，拦截明显不合理数据。
当前支持：
  1. 高支模/模板支撑：立杆间距×步距 → 单杆轴力 → 对比立杆稳定承载力（简化验算）
  2. 脚手架：立杆间距合理性
  3. 荷载合理性：恒载+活载组合估算

用法:
  py scripts/calc_check.py <方案.md> [--json]
"""
import os, sys, re, json

# 立杆稳定承载力简化表（Φ48.3×3.6 Q235，按步距查 GB 51210/规范）
# 步距(m) → 稳定承载力设计值 (kN)（简化值，实际应查稳定系数表）
POLE_CAPACITY = {
    1.2: 29.0,   # 步距 1.2m
    1.5: 25.5,   # 步距 1.5m
    1.8: 21.0,   # 步距 1.8m
}

# 混凝土自重 kN/m³
CONCRETE_DENSITY = 25.0
# 模板+支撑自重估算 kN/m²
FORMWORK_DEAD = 1.5
# 施工活载 kN/m²（浇筑时）
LIVE_LOAD = 3.0


def extract_params(content):
    """从方案文本提取计算参数"""
    params = {}

    def _grab(patterns, key):
        for pat in patterns:
            m = re.search(pat, content)
            if m:
                params[key] = float(m.group(1))
                return

    _grab([r'(?:立杆|立杆间距)[^\d]{0,6}(\d{2,4})\s*mm', r'间距\s*(\d{2,4})\s*mm'], 'pole_spacing')
    _grab([r'(?:步距)[^\d]{0,6}(\d{2,4})\s*mm'], 'step')
    _grab([r'(?:板厚|楼板厚)[^\d]{0,6}(\d{1,3})\s*mm', r'厚度\s*(\d{1,3})\s*mm'], 'slab_thickness')
    _grab([r'(?:支模高度|搭设高度|支撑高度)[^\d]{0,6}(\d+(?:\.\d+)?)\s*m'], 'height')
    # 混凝土强度 C\d+
    m = re.search(r'C(\d{2,3})', content)
    if m:
        params['concrete_grade'] = int(m.group(1))
    return params


def check_high_formwork(params):
    """高支模立杆轴力简化验算"""
    issues = []
    if 'pole_spacing' not in params or 'step' not in params:
        return issues
    spacing = params['pole_spacing'] / 1000.0  # mm → m
    step = params['step'] / 1000.0

    # 板厚（默认 120mm）
    slab = params.get('slab_thickness', 120) / 1000.0

    # 荷载计算（标准组合估算）
    dead = CONCRETE_DENSITY * slab + FORMWORK_DEAD
    live = LIVE_LOAD
    q = dead + live  # kN/m²

    # 单杆承载面积（按间距平方简化，实际为纵横距乘积）
    area = spacing * spacing
    N = q * area  # 单杆轴力 kN

    # 立杆稳定承载力
    cap = POLE_CAPACITY.get(step)
    if cap is None:
        # 插值
        steps = sorted(POLE_CAPACITY.keys())
        if step <= steps[0]:
            cap = POLE_CAPACITY[steps[0]]
        elif step >= steps[-1]:
            cap = POLE_CAPACITY[steps[-1]]
        else:
            for i in range(len(steps) - 1):
                if steps[i] <= step <= steps[i + 1]:
                    ratio = (step - steps[i]) / (steps[i + 1] - steps[i])
                    cap = POLE_CAPACITY[steps[i]] * (1 - ratio) + POLE_CAPACITY[steps[i + 1]] * ratio
                    break
            else:
                cap = 25.0

    # 验算
    util = N / cap
    if util > 1.0:
        issues.append({
            "type": "高支模验算",
            "severity": "❌",
            "detail": (f"立杆轴力 N={N:.1f}kN > 稳定承载力 {cap:.1f}kN（利用率 {util:.0%}），"
                       f"立杆间距 {params['pole_spacing']:.0f}mm 或步距 {params['step']:.0f}mm 需加密！"),
        })
    elif util > 0.85:
        issues.append({
            "type": "高支模验算",
            "severity": "⚠️",
            "detail": f"立杆利用率 {util:.0%}（N={N:.1f}kN / {cap:.1f}kN），偏紧，建议复核或加密",
        })
    else:
        issues.append({
            "type": "高支模验算",
            "severity": "ℹ️",
            "detail": f"立杆利用率 {util:.0%}（N={N:.1f}kN ≤ {cap:.1f}kN），满足",
        })
    return issues


def check_spacing_sanity(params):
    """立杆/步距参数合理性"""
    issues = []
    if 'pole_spacing' in params:
        s = params['pole_spacing']
        if s > 1200:
            issues.append({"type": "支撑参数", "severity": "⚠️",
                           "detail": f"立杆间距 {s:.0f}mm 偏大（高支模常规 600~1200mm），需专项验算"})
        elif s < 300:
            issues.append({"type": "支撑参数", "severity": "⚠️",
                           "detail": f"立杆间距 {s:.0f}mm 偏小（可能过密），确认是否为加密区"})
    if 'step' in params:
        st = params['step']
        if st > 1500:
            issues.append({"type": "支撑参数", "severity": "❌",
                           "detail": f"步距 {st:.0f}mm 超过 1500mm 上限，不符合 GB 51210 要求"})
    return issues


def check_concrete(params):
    """混凝土强度等级合理性"""
    issues = []
    grade = params.get('concrete_grade')
    if grade:
        if grade < 15:
            issues.append({"type": "混凝土参数", "severity": "❌",
                           "detail": f"混凝土强度 C{grade} 低于结构最低 C15，确认是否笔误"})
        elif grade > 80:
            issues.append({"type": "混凝土参数", "severity": "⚠️",
                           "detail": f"混凝土强度 C{grade} 偏高（常规 ≤ C60），确认是否超高强混凝土"})
    return issues


def run_all(content):
    params = extract_params(content)
    issues = []
    issues.extend(check_high_formwork(params))
    issues.extend(check_spacing_sanity(params))
    issues.extend(check_concrete(params))
    return issues, params


def main():
    import argparse
    parser = argparse.ArgumentParser(description='方案参数化验算')
    parser.add_argument('scheme', help='方案Markdown路径')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()

    if not os.path.exists(args.scheme):
        print(f"错误: 文件不存在 {args.scheme}")
        sys.exit(1)

    content = open(args.scheme, 'r', encoding='utf-8').read()
    issues, params = run_all(content)

    if args.json:
        print(json.dumps(issues, ensure_ascii=False, indent=2))
        return

    print("=" * 60)
    print("方案参数化验算（计算闭环 v2.2）")
    print("=" * 60)
    print(f"  识别参数: {params if params else '（无，方案需含 立杆间距/步距/板厚 等参数）'}")
    print()
    if not issues:
        print("  ✅ 参数验算通过（或参数不足跳过）")
    for issue in issues:
        print(f"  {issue['severity']} [{issue['type']}] {issue['detail']}")

    errors = [i for i in issues if i.get('severity') == '❌']
    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    main()
