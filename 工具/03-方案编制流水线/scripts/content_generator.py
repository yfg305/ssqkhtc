#!/usr/bin/env python3
"""
content_generator.py — 施工组织设计内容生成引擎（v2.3）

用平台 LLM 逐章生成详细方案内容，注入项目数据 + 规范依据 + 内容要点。
解决"方案内容少"问题：按章节 LLM 深度生成，目标 40+ 页。

用法:
  py scripts/content_generator.py <full_project_data.json> --out 方案.md [--llm-base URL] [--llm-key KEY] [--llm-model MODEL]
"""
import os, sys, json, re, time, urllib.request

# ════════════════════════════════════════════════════════════════
# LLM 配置（OpenAI 兼容；主通道 + 备用通道自动切换）
# [v2.3] 优先从 _配置/llm_api.json 读取（换机恢复只需此文件），无则用内置默认
# ════════════════════════════════════════════════════════════════
import os as _os

def _load_providers():
    """从 _配置/llm_api.json 读取 provider 配置（Agnes 主 + OpenCode Go 备）

    [2026-10-24] 密钥来源优先级：环境变量 > llm_api.json。
    代码内不再写死任何密钥；环境变量名：AGNES_API_KEY / OPENCODE_GO_API_KEY。
    """
    candidates = [
        _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), '..', '..', '..', '_配置', 'llm_api.json'),
        r'H:\aiyfg\技术部\_配置\llm_api.json',
    ]
    for p in candidates:
        if _os.path.exists(p):
            try:
                cfg = json.load(open(p, encoding='utf-8'))
                prov = cfg.get('providers', {})
                return [
                    {
                        "name": "agnes",
                        "base_url": prov['agnes']['base_url'],
                        "api_key": _os.environ.get("AGNES_API_KEY") or prov['agnes'].get('api_key', ''),
                        "model": prov['agnes']['chat_model'],
                    },
                    {
                        "name": "opencode-go",
                        "base_url": prov['opencode_go']['base_url'],
                        "api_key": _os.environ.get("OPENCODE_GO_API_KEY") or prov['opencode_go'].get('api_key', ''),
                        "model": prov['opencode_go']['chat_model'],
                    },
                ]
            except Exception:
                break
    # 内置默认（llm_api.json 不存在时）：密钥仅从环境变量取，不写死
    return [
        {
            "name": "agnes",
            "base_url": "https://api.agnes-ai.cn/v1",
            "api_key": _os.environ.get("AGNES_API_KEY", ""),
            "model": "agnes-2.5-flash",
        },
        {
            "name": "opencode-go",
            "base_url": "https://opencode.ai/zen/go/v1",
            "api_key": _os.environ.get("OPENCODE_GO_API_KEY", ""),
            "model": "deepseek-v4-flash",
        },
    ]

LLM_PROVIDERS = _load_providers()

SYSTEM_PROMPT = """你是资深施工组织设计工程师，具有 20 年大型工业建筑（25万m²级）施工组织设计编制经验。
你编写的施工组织设计内容专业、详实、可落地，严格遵循现行国家规范。内容要具体到可执行：有数据、有措施、有流程、有责任人。
不要输出空话套话，每一条措施都要有可操作性。输出为 Markdown 格式。

【规范引用纪律】以下四条为硬规定，违反即视为不合格：
1. 只能引用真实存在且现行有效的规范，写法必须“标准号-年份”，如「GB 50204-2015」「GB 55030-2022」。
2. 严禁臆造版本年份：同一标准只允许出现一个版本号，且必须是现行版。不确定是否存在新版时，写“按现行版本执行”，不要自行编年份。
3. 本项目携带的《现行建筑规范标准目录》是唯一权威版本依据；与此目录冲突时，一律以目录为准。
4. 优先引用 GB 550xx 系列全文强制规范；引用老版标准时，同时注明对应的 GB 550xx 上位规范。"""


def call_llm(system, user, cfg=None, max_tokens=2500):
    """调用 LLM（OpenAI 兼容）。
    多 provider 自动切换：主通道失败（限流/超时/错误）→ 切备用通道。
    cfg: 单个 provider dict；None 时按 LLM_PROVIDERS 顺序尝试
    """
    providers = [cfg] if cfg else LLM_PROVIDERS
    last_err = None
    for p in providers:
        url = p["base_url"].rstrip('/') + "/chat/completions"
        payload = {
            "model": p["model"],
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0.3,
            "max_tokens": max_tokens,
        }
        # 当前 provider 最多试 3 次，连续失败切换
        for attempt in range(3):
            try:
                req = urllib.request.Request(
                    url, data=json.dumps(payload).encode('utf-8'),
                    headers={"Content-Type": "application/json",
                             "Authorization": "Bearer " + p["api_key"],
                             "User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = json.loads(r.read().decode('utf-8'))
                content = data["choices"][0]["message"].get("content") or ""
                if content.strip():
                    return content
                # 空内容（reasoning 模型挤占 token）→ 视为失败，切换通道
                last_err = f"{p.get('name')} 返回空内容"
                time.sleep(2)
            except Exception as e:
                last_err = str(e)[:100]
                time.sleep(2 + attempt * 3)
        print(f"  ⚠️ {p.get('name')} 通道失败({last_err})，切换备用...", end=' ')
    return None


# ════════════════════════════════════════════════════════════════
# 13 章大纲 + 生成提示
# ════════════════════════════════════════════════════════════════

def build_context(data):
    """构建数据上下文文本

    [2026-10-24 修复] 字段类型容错：
    此前 data['project'] 若不是 dict，直接 .items() 会抛
    AttributeError: 'str' object has no attribute 'items'。
    而 01 图纸解析产出（project_data.json schema v1.1）的 project 就是字符串（项目名），
    导致 01→→03 直接对接必崩。此处做降级兼容：
      - project 是字符串 → 当作项目名称处理
      - 其余聚合字段非 dict → 当空处理
    完整的项目数据仍应由 build_full_project_data.py 从登记表生成。
    """
    proj = data.get('project', {})
    if isinstance(proj, str):
        proj = {'项目名称': proj} if proj.strip() else {}
    elif not isinstance(proj, dict):
        proj = {}

    def _dict(v):
        return v if isinstance(v, dict) else {}

    lines = []
    lines.append("【项目基本信息】")
    for k, v in proj.items():
        if k == '------':
            continue
        if v:
            lines.append(f"- {k}：{v}")
    lines.append("\n【各单体明细】")
    _buildings = data.get('buildings')
    if not isinstance(_buildings, list):
        _buildings = []
    for b in _buildings:
        if not isinstance(b, dict):
            continue
        lines.append(f"- {b.get('name')}：建筑面积 {b.get('area')} m²，"
                     f"地上 {b.get('floors')} 层，建筑高度 {b.get('height')}，"
                     f"主要功能 {b.get('func')}")
    lines.append("\n【结构设计】")
    for k, v in _dict(data.get('structure')).items():
        if v and len(str(v)) < 80:
            lines.append(f"- {k}：{v}")
    lines.append("\n【地质条件】")
    for k, v in _dict(data.get('geology')).items():
        if k == '------':
            continue
        if isinstance(v, list):
            for item in v[:8]:
                lines.append(f"- {item}")
        elif v and len(str(v)) < 80:
            lines.append(f"- {k}：{v}")
    lines.append("\n【机电安装】")
    for k, v in _dict(data.get('mep')).items():
        if v and len(str(v)) < 80:
            lines.append(f"- {k}：{v}")
    return "\n".join(lines)


# 每章: (标题, 内容要点, 篇幅要求)
CHAPTERS = [
    ("1. 编制依据", """列出本施工组织设计的全部编制依据，包括：
1) 国家标准规范（GB/T 50502-2009《建筑施工组织设计规范》、GB 55001/55002/55008/55023/55030/55032/55034 等 GB 550xx 系列全文强制规范）
2) 本项目施工图纸（列出图纸范围：建筑总说明、结构设计总说明、总平面图、节能专篇等）
3) 主要图集（22G101 平法图集等）
4) 岩土工程勘察报告
5) 主要法律法规（建筑法、安全生产法、建设工程质量管理条例等）
每条依据给出完整规范编号和名称。""", "详细列出，不少于 25 条依据"),

    ("2. 工程概况", """根据项目数据编写完整的工程概况，包括：
1) 工程建设概况：项目名称、地点、建设单位性质、工程规模（总建筑面积约 22.4 万 m²）、单体组成
2) 建筑设计概况：功能布局、层数、高度、耐火等级、防水等级
3) 结构设计概况：结构形式、抗震设防烈度、设计使用年限、基础形式、桩基类型、主要混凝土强度等级、抗渗等级
4) 机电安装概况：给排水、电气、暖通、消防、智能化系统概况
5) 自然条件概况：地质分层（逐层描述）、地下水位、场地类别
6) 各单体明细表（Markdown 表格：单体名称/建筑面积/层数/高度/功能）
所有数据引用项目数据，标注【来源：登记表/图纸】""", "内容详实，各单体逐一描述，含明细表"),

    ("3. 施工部署", """编写施工部署，包括：
1) 项目组织机构：项目经理部架构（项目经理/技术负责人/各职能部门），岗位职责说明，用文字描述组织架构
2) 施工区段划分：按 6 个单体划分施工区段，说明划分原则
3) 施工顺序安排：总体施工顺序（桩基→基础→主体→砌体→装修→室外），各单体间的流水关系
4) 施工总进度计划：总工期 18 个月，分阶段目标（桩基/基础/主体/装修各阶段时间安排）
5) 主要施工机械配置：塔吊、桩机、混凝土泵车等数量与布置原则""", "详实，含进度阶段划分"),

    ("4. 施工准备", """编写施工准备，包括：
1) 技术准备：图纸会审、方案编制计划、测量控制网建立、试验检验计划
2) 现场准备：三通一平、临建布置（办公/生活/加工棚/堆场）、临时用电用水
3) 资源准备：劳动力计划（各工种分阶段人数）、主要材料计划（混凝土/钢筋/桩材）、机械设备进场计划
4) 开工条件核查清单""", "具体到计划项"),

    ("5. 主要施工方案选择", """针对本项目特点选择主要施工方案并简述，包括：
1) 桩基工程：PHC 管桩（AB 型）静压施工方案要点（试桩、压桩顺序、接桩、送桩、检测）
2) 土方及基坑工程：根据地质条件（杂填土/粉质黏土/花岗岩）选择支护与降水方案
3) 混凝土工程：预拌混凝土泵送、大体积混凝土温控（地下室底板）、抗渗混凝土（P8）施工要点
4) 钢筋工程：连接方式选择（直径≤16 搭接、≥16 机械连接/套筒）、保护层控制
5) 模板工程：框架柱墙/梁板模板体系选择
6) 防水工程：地下室/屋面/卫生间防水做法及节点处理
7) 钢结构（如有）：吊装方案
8) 节能工程：按节能专篇要求的外墙保温、屋面保温施工要点
每项注明选择理由和施工要点。""", "每项不少于 150 字"),

    ("6. 施工总平面布置", """编写施工总平面布置，包括：
1) 布置原则：满足施工需要、安全文明、减少二次搬运
2) 临时设施布置：办公区、生活区、钢筋加工棚、木工棚、材料堆场位置原则
3) 现场道路与出入口：循环道路、大门设置、洗车台
4) 施工机械布置：塔吊覆盖范围、桩机行走路线
5) 临时用水用电布置：接驳点、配电房、消防设施
6) 分阶段平面调整说明""", "内容具体"),

    ("7. 施工进度计划及保证措施", """编写进度保证措施，包括：
1) 总进度计划说明：18 个月总工期，关键线路（桩基→地下室→主体→装修）
2) 保证措施：组织措施（领导小组）、技术措施（流水施工、工艺优化）、经济措施（奖罚）、资源保障
3) 进度滞后应对预案""", "措施具体可执行"),

    ("8. 质量保证体系及措施", """编写质量保证措施，包括：
1) 质量目标：一次验收合格，争创优质工程
2) 质量保证体系：三检制、样板引路、技术交底、隐蔽工程验收
3) 过程控制要点：原材料检验、混凝土浇筑质量控制、钢筋隐蔽验收、防水细部节点控制
4) 质量通病防治：裂缝、渗漏、空鼓等防治措施
5) 资料管理：同步归档要求""", "内容详实"),

    ("9. 安全管理体系及措施", """编写安全管理措施，包括：
1) 安全目标：杜绝重大安全事故
2) 安全保证体系：责任制、教育培训、安全检查
3) 危大工程管理：深基坑/高支模/起重吊装/脚手架等专项方案与专家论证要求（按住建部37号令）
4) 分部分项安全技术措施：高处作业、临边洞口防护、临时用电、机械安全
5) 塔吊/升降机等特种设备管理
6) 安全检查与奖惩""", "内容详实"),

    ("10. 绿色施工及环境保护措施", """编写绿色施工措施，包括：
1) 环境保护：扬尘/噪声/污水/固废控制
2) 节材节水节能：预拌混凝土/预拌砂浆、节水设施
3) 文明施工：现场围挡、材料码放、标识标牌
4) 绿色施工评价要求""", "内容具体"),

    ("11. 季节性施工措施", """编写季节性施工措施，包括：
1) 雨季施工：基坑排水、混凝土防雨、材料防护
2) 高温施工：混凝土养护、作业时间调整、防暑
3) 台风/暴雨（珠海地区）：防台防汛预案、临时设施加固
4) 冬季施工（如有）：混凝土保温养护""", "结合珠海地区特点"),

    ("12. 应急救援预案", """编写应急救援预案，包括：
1) 应急组织机构与职责
2) 重大危险源辨识（基坑坍塌/高处坠落/起重伤害/触电/火灾）
3) 各危险源专项应急措施
4) 应急物资与设备清单
5) 应急演练计划""", "内容详实"),

    ("13. 附录", """列出方案附录清单，包括：
1) 施工总进度计划表说明
2) 施工总平面布置图说明
3) 主要材料/机械/劳动力计划表
4) 需要编制的专项施工方案清单（含危大工程专家论证清单）
5) 计算书清单（高支模/脚手架验算等）""", "清单式"),
]


def generate(data, out_path, cfg=None):
    ctx = build_context(data)
    results = []
    total = len(CHAPTERS)

    print(f"开始生成施工组织设计（{total} 章，LLM: {'/'.join(p['model'] for p in LLM_PROVIDERS)}，自动切换）\n")
    for idx, (title, points, length) in enumerate(CHAPTERS, 1):
        user = f"""项目数据：
{ctx}

请编写章节【{title}】。
内容要求：{points}
篇幅要求：{length}。正文用 Markdown（## 为章标题，### 为节标题），数据引用处标注【来源：登记表/图纸】。"""

        print(f"  [{idx}/{total}] 生成 {title} ...", end=' ', flush=True)
        content = call_llm(SYSTEM_PROMPT, user, cfg)
        if content:
            # 清理 LLM 可能的 markdown 包裹
            content = content.strip()
            if content.startswith('```'):
                content = re.sub(r'^```\w*\n?', '', content)
                content = re.sub(r'\n?```$', '', content)
            results.append((title, content))
            print(f"✅ {len(content)} 字")
        else:
            print("❌ 失败（重试3次后跳过）")
        time.sleep(0.5)

    # 组装输出
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write("# 三溪科创城SX-18用地产业用房建设项目施工组织设计\n\n")
        f.write(f"> 编制依据：GB/T 50502-2009《建筑施工组织设计规范》及 GB 550xx 系列规范\n> 编制方式：智能生成（数据注入 + 规范约束）\n\n")
        f.write("---\n\n")
        for title, content in results:
            f.write(content + "\n\n---\n\n")
    print(f"\n✅ 方案已生成: {out_path}（{len(results)} 章）")

    # 统计
    total_chars = sum(len(c) for _, c in results)
    print(f"   总字数: {total_chars}（约 {total_chars // 500} 页）")


def main():
    import argparse
    parser = argparse.ArgumentParser(description='施工组织设计内容生成引擎')
    parser.add_argument('data', help='full_project_data.json 路径')
    parser.add_argument('--out', default='', help='输出方案路径')
    parser.add_argument('--llm-base', default='', help='LLM base_url')
    parser.add_argument('--llm-key', default='', help='LLM api_key')
    parser.add_argument('--llm-model', default='', help='LLM model')
    args = parser.parse_args()

    cfg = None  # None = 使用 LLM_PROVIDERS 多通道自动切换
    if args.llm_base or args.llm_key or args.llm_model:
        cfg = dict(LLM_PROVIDERS[0])
        if args.llm_base:
            cfg['base_url'] = args.llm_base
        if args.llm_key:
            cfg['api_key'] = args.llm_key
        if args.llm_model:
            cfg['model'] = args.llm_model

    data = json.load(open(args.data, encoding='utf-8'))
    out = args.out or os.path.join(os.path.dirname(args.data), '施工组织设计方案_智能生成.md')
    generate(data, out, cfg)


if __name__ == '__main__':
    main()
