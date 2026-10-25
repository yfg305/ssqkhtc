#!/usr/bin/env python3
"""
scheme_trigger.py — 危大工程参数触发规则（v2.2）

输入 project_info.json（登记表/图纸提取的中立字段），按住建部37号令及
GB 550xx 阈值，判定项目需要编制哪些专项方案、哪些需专家论证。

用法:
  py scripts/scheme_trigger.py <project_info.json> [--json]
"""
import os, sys, re, json

# ════════════════════════════════════════════════════════════════
# 危大工程触发规则（住建部37号令 + GB 550xx）
# param_key: project_info 中的数据路径（如 structure.foundation_depth）
# ════════════════════════════════════════════════════════════════

RULES = [
    {
        "scheme": "深基坑支护及降水专项方案",
        "param_key": ("structure.foundation_depth", "project.foundation_depth", "buildings.foundation_depth"),
        "condition_min": 3,
        "expert_threshold": 5,  # 开挖深度≥5m 需专家论证
        "basis": "住建部令37号：基坑开挖深度≥3m 需专项方案；≥5m 需专家论证",
    },
    {
        "scheme": "土方开挖专项方案",
        "param_key": ("structure.foundation_depth", "project.foundation_depth", "buildings.foundation_depth"),
        "condition_min": 3,
        "expert_threshold": 5,
        "basis": "住建部令37号：土方开挖深度≥3m 需专项方案；≥5m 需专家论证",
    },
    {
        "scheme": "高支模专项施工方案",
        "param_key": ("structure.max_span", "project.max_span"),
        "condition_min": 18,
        "expert_threshold": 18,  # 跨度≥18m 需专家论证
        "basis": "住建部令37号：模板支撑跨度≥18m 需专家论证",
    },
    {
        "scheme": "脚手架工程专项方案",
        "param_key": ("project.building_height", "structure.building_height", "buildings.height"),
        "condition_min": 24,
        "expert_threshold": 50,  # 搭设高度≥50m 需专家论证
        "basis": "住建部令37号：脚手架搭设高度≥24m 需专项方案；≥50m 需专家论证",
    },
    {
        "scheme": "起重吊装专项方案",
        "param_key": ("project.max_lift", "structure.max_lift"),
        "condition_min": 10,
        "expert_threshold": 100,  # 非常规起重量≥100kN 需专家论证
        "basis": "住建部令37号：起重吊装非常规起重量≥10kN 需专项方案；≥100kN 需专家论证",
    },
    {
        "scheme": "钢结构安装专项方案",
        "param_key": ("structure.max_span", "project.max_span"),
        "condition_min": 36,
        "expert_threshold": 36,
        "basis": "住建部令37号：钢结构吊装跨度≥36m 需专家论证",
    },
    {
        "scheme": "人工挖孔桩专项方案",
        "param_key": ("structure.pile_type", "project.pile_type"),
        "keyword": "人工挖孔",
        "expert_threshold": None,
        "basis": "住建部令37号：人工挖孔桩工程需专项方案",
    },
    {
        "scheme": "塔吊安拆专项方案",
        "always": True,
        "expert_threshold": None,
        "basis": "GB 55023-2022/JGJ 196：塔吊安拆必须编制专项方案",
    },
    {
        "scheme": "大体积混凝土专项方案",
        "always": True,
        "expert_threshold": None,
        "basis": "GB 50496：大体积混凝土浇筑需专项方案",
    },
]


def get_value(info, key_paths):
    """从 project_info 分层结构取值（支持多候选路径，第一个取到即返回）"""
    if isinstance(key_paths, str):
        key_paths = (key_paths,)
    for key_path in key_paths:
        parts = key_path.split('.')
        cur = info
        for part in parts:
            if isinstance(cur, dict):
                cur = cur.get(part, {})
            else:
                cur = None
                break
        if isinstance(cur, dict):
            v = cur.get('value')
        else:
            v = cur
        if v is not None and str(v).strip():
            return v
    return None


def to_number(v):
    if v is None:
        return None
    m = re.search(r'\d+(?:\.\d+)?', str(v))
    return float(m.group(0)) if m else None


def trigger_schemes(info):
    """判定方案清单"""
    results = []
    for rule in RULES:
        # 触发判定
        if rule.get('always'):
            triggered = True
        elif rule.get('keyword'):
            v = get_value(info, rule['param_key'])
            triggered = bool(v and rule['keyword'] in str(v))
        else:
            val = to_number(get_value(info, rule['param_key']))
            triggered = val is not None and val >= rule['condition_min']

        if not triggered:
            continue
        # 专家论证判定
        expert = False
        if rule.get('expert_threshold') is not None:
            val = to_number(get_value(info, rule['param_key']))
            if val is not None and val >= rule['expert_threshold']:
                expert = True
        results.append({
            'scheme': rule['scheme'],
            'expert_review': expert,
            'basis': rule['basis'],
        })
    return results


def main():
    import argparse
    parser = argparse.ArgumentParser(description='危大工程参数触发判定')
    parser.add_argument('info', help='project_info.json 路径')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()

    if not os.path.exists(args.info):
        print(f"错误: {args.info} 不存在")
        sys.exit(1)

    with open(args.info, 'r', encoding='utf-8') as f:
        info = json.load(f)

    results = trigger_schemes(info)

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
        return

    print("=" * 60)
    print("危大工程参数触发判定（住建部37号令 + GB 550xx）")
    print("=" * 60)
    if not results:
        print("\n  ℹ️ 当前登记表数据未触发危大工程专项方案（数据不足时请人工补充）")
        print("  💡 提示：登记表需包含 基坑深度/最大跨度/建筑高度/桩基类型 等参数")
        return

    print(f"\n  触发 {len(results)} 个专项方案:")
    for r in results:
        tag = "🔴 需专家论证" if r['expert_review'] else "🟡 专项方案"
        print(f"  {tag} | {r['scheme']}")
        print(f"        依据: {r['basis']}")
    print("\n  💡 下一步: 依据本清单生成方案清单 02_scheme_list/")


if __name__ == '__main__':
    main()
