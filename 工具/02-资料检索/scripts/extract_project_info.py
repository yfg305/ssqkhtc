#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
extract_project_info.py — 项目级解析成果 → 中立项目信息提取技能

输入: 01图纸解析引擎跑完所有图纸后生成的 项目级汇总 project_data.json
      （pages 形态：每页 paper_name + entities，entity 含 type/text/conf_level）
      兼容单图 *_data.json 系列（目录或单文件）
输出: project_info.json（中立字段命名，不依赖任何登记表模板）

设计原则（v2.0 重构）:
    1. 提取对象 = 解析成果，不是图纸原文。优先吃成果里的结构化字段
    2. 分层提取（按 entity.type）:
       - title_block  → 图签: 项目名/设计单位/建设单位/图号
       - table/table_cell → 表格: 报建指标(总建筑面积/占地/停车位)
       - label        → 键值标签: 结构参数(C35/P8/HRB400...)
       - text         → 文本兜底（正则键值提取）
    3. 图纸聚焦: 建筑/结构总说明优先（信息密度最高），其他专业说明次之
    4. 宁缺毋滥: 提取不到就留空，交人工补，不填错误值
    5. 每个字段记录: value + source(图纸) + confidence + desc

用法:
    py extract_project_info.py <项目级project_data.json 或 解析输出目录> [--out project_info.json]

输出结构:
    {
      "schema_version": "2.0",
      "project": { name/location/owner/designer/... },
      "buildings": [...],
      "structure": {...},
      "geology": {...},
      "mep": {...},
      "environment": {...},
      "materials": {...},
      "sources": [ {field, desc, value, source, confidence} ]
    }
"""
import sys
import os
import re
import json
import glob
from datetime import datetime

# ═══════════════════════════════════════════════════════════
# 文本清洗
# ═══════════════════════════════════════════════════════════
def clean_text(raw):
    """清洗 CAD/OCR 文本：去除 DXF 控制码，保留可读内容"""
    if not raw:
        return ''
    s = str(raw)
    s = re.sub(r'\\[A-Za-z][^;\\]*;', '', s)
    s = re.sub(r'\\[A-Za-z]\d*\.?\d*[x]?', '', s)
    s = re.sub(r'\{[^}]*\}', '', s)
    s = re.sub(r'\\P', '\n', s)
    s = re.sub(r'[\\/]{1,2}[A-Za-z][\d.]*', '', s)
    s = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', s)
    s = s.replace('\u3000', ' ').replace('', '').replace('√', '')
    lines = [re.sub(r'\s+', ' ', ln).strip() for ln in s.split('\n')]
    return '\n'.join([ln for ln in lines if ln])


# ═══════════════════════════════════════════════════════════
# 加载解析成果
# ═══════════════════════════════════════════════════════════
def load_parse_results(input_path):
    """加载解析成果。
    输入: 项目级 project_data.json（pages形态） 或 解析输出目录(*_data.json系列) 或 单文件
    """
    json_files = []
    if os.path.isdir(input_path):
        proj = os.path.join(input_path, 'project_data.json')
        if os.path.exists(proj):
            json_files = [proj]
        else:
            json_files = sorted(glob.glob(os.path.join(input_path, '*_data.json')))
            if not json_files:
                json_files = sorted(glob.glob(os.path.join(input_path, '*.json')))
    elif os.path.isfile(input_path):
        json_files = [input_path]
    else:
        print(f"错误: 输入路径不存在 {input_path}")
        sys.exit(1)

    if not json_files:
        print(f"错误: 未找到解析JSON文件: {input_path}")
        sys.exit(1)

    results = []
    for jf in json_files:
        try:
            with open(jf, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception as e:
            print(f"  ⚠️ 跳过 {os.path.basename(jf)}: {e}")
            continue
        results.append(parse_one_json(jf, data))
    if not results:
        print("错误: 所有JSON解析失败")
        sys.exit(1)
    return results


def parse_one_json(path, data):
    """把一份JSON解析为统一结构。
    优先 pages 形态（项目级汇总），兼容 build_standard_result 形态（单图）。
    """
    rec = {
        'source': path,
        'project': data.get('project') or data.get('project_name') or '',
        'pages': [],          # [ {paper_name, entities: [ {type,text,layer,conf} ]} ]
        'texts': [],          # 非pages形态的平铺文本
        'paragraphs': [],
        'tables': [],         # [ {paper, title, rows} ]
        'materials': [],
        'title_block': data.get('title_block') or {},  # [v2.1] 01引擎 VLM 标题栏结果
        'summary': None,      # 键值汇总形态的原始对象
    }

    # ── pages 形态（项目级汇总）──
    pages = data.get('pages')
    if isinstance(pages, list) and pages:
        for page in pages:
            if not isinstance(page, dict):
                continue
            pname = page.get('paper_name') or page.get('name') or '未知图纸'
            entities = []
            for e in page.get('entities', []) or []:
                if not isinstance(e, dict):
                    continue
                txt = e.get('text') or e.get('dimension') or ''
                if not txt:
                    continue
                entities.append({
                    'type': e.get('type', 'text'),
                    'text': clean_text(txt),
                    'layer': e.get('layer', ''),
                    'conf': e.get('conf_level', e.get('confidence', 'C1')),
                    'bbox': e.get('bbox', None),
                })
            rec['pages'].append({'paper_name': pname, 'entities': entities})
        # 全局 entities（兼容）
        for e in data.get('entities', []) or []:
            if isinstance(e, dict) and (e.get('text') or e.get('dimension')):
                rec['texts'].append({'type': e.get('type', 'text'),
                                     'text': clean_text(e.get('text') or e.get('dimension')),
                                     'layer': e.get('layer', ''),
                                     'conf': e.get('conf_level', e.get('confidence', 'C1')),
                                     'source': '全局entities'})
        return rec

    # ── 键值汇总形态（人工/半自动汇总的 project_data.json，如装修项目样例）──
    # 特征：顶层含 project_full_name / designer / scope / overview 等结构化字段
    summary_keys = [k for k in ('project_full_name', 'designer', 'overview', 'scope',
                                'status', 'fire_zones', 'drawing_ref', 'current_date') if k in data]
    if summary_keys:
        rec['summary'] = data  # 保留整个汇总对象，由后续映射直接消费
        return rec

    # ── build_standard_result 形态（单图）──
    paper_name = os.path.basename(path).replace('_data.json', '').replace('project_data', '项目汇总')
    entities = []
    for t in data.get('texts', []) or []:
        txt = t.get('text', '') if isinstance(t, dict) else str(t)
        if txt:
            entities.append({'type': 'text', 'text': clean_text(txt),
                             'layer': t.get('layer', '') if isinstance(t, dict) else '',
                             'conf': t.get('conf_level', t.get('confidence', 'C1')) if isinstance(t, dict) else 'C1',
                             'bbox': t.get('bbox', None)})
    rec['pages'].append({'paper_name': paper_name, 'entities': entities})

    for p in data.get('paragraphs', []) or []:
        if isinstance(p, str):
            rec['paragraphs'].append(clean_text(p))
        elif isinstance(p, dict) and p.get('text'):
            rec['paragraphs'].append(clean_text(p['text']))
    for t in data.get('tables', []) or []:
        if isinstance(t, dict):
            rows = t.get('rows', t.get('data', []))
            if rows:
                rec['tables'].append({'paper': paper_name, 'title': t.get('title', ''), 'rows': rows})
        elif isinstance(t, list):
            rec['tables'].append({'paper': paper_name, 'title': '', 'rows': t})
    for m in data.get('materials', []) or []:
        if isinstance(m, dict):
            rec['materials'].append(m)
    return rec


# ═══════════════════════════════════════════════════════════
# 图纸聚焦与语料构建
# ═══════════════════════════════════════════════════════════
# 图纸类型优先级：总说明最高
NOTE_PRIORITY = [
    (r'建筑.*总说明|总说明.*建筑|建筑施工图设计总说明', '建筑总说明'),
    (r'结构.*总说明|总说明.*结构|结构设计总说明', '结构总说明'),
    (r'建筑防火设计说明', '防火说明'),
    (r'暖通.*总说明|通风工程施工图设计总说明|暖通.*设计说明', '暖通说明'),
    (r'电气.*说明|弱电.*说明|电气施工图设计说明', '电气说明'),
    (r'给排水.*说明|给水.*说明|给排水及消防施工图设计说明', '给排水说明'),
    (r'总平面', '总平面图'),
    (r'图纸目录', '图纸目录'),
]


def classify_paper(name):
    """识别图纸类型，返回 (类型, 优先级)。总说明类优先级最高"""
    for pat, label in NOTE_PRIORITY:
        if re.search(pat, name):
            return label, len(NOTE_PRIORITY) - NOTE_PRIORITY.index((pat, label))
    return '其他', 0


def build_corpus(results):
    """构建分层语料：
    - by_type: {图纸类型: [实体]} 按类型聚合（总说明优先）
    - all_text: 平铺文本（含来源/类型）
    - tables: 表格列表
    - project_names: 项目名候选
    """
    by_type = {}
    all_text = []
    tables = []
    project_names = set()

    for rec in results:
        if rec['project']:
            project_names.add(rec['project'])
        for page in rec['pages']:
            pname = page['paper_name']
            ptype, prio = classify_paper(pname)
            by_type.setdefault(ptype, []).extend(page['entities'])
            for e in page['entities']:
                all_text.append({'text': e['text'], 'source': pname, 'type': ptype,
                                 'conf': e['conf'], 'ent_type': e['type'], 'layer': e['layer']})
        for tb in rec['tables']:
            tables.append(tb)
    # 排序：高优先级类型在前
    ordered = sorted(by_type.items(), key=lambda kv: classify_paper(kv[0])[1], reverse=True)
    return dict(ordered), all_text, tables, list(project_names)


# ═══════════════════════════════════════════════════════════
# 结构化字段提取（按 entity.type）
# ═══════════════════════════════════════════════════════════
# 单位特征
ORG_SUFFIX = re.compile(r'(?:有限公司|研究院|设计院|集团|中心|事务所|公司|总院|勘察院|大学)')

# ════════════════════════════════════════════════════════════════
# [2026-10-24 新增] 图签字段置信度校验
#
# 背景：title_block 规则提取会把图签模板文字当成有效值，实测中的典型错值：
#   比例 = "FROM DRAWING(ENCLUDING CAD FILES)."   ← 图签模板英文字
#   日期 = "2009.24"                              ← 月份 24 不存在
#   项目全称 = "一层平面图"                         ← 这是图名，不是项目名
# 这些值此前一律标 C1（最高可信），会直接流入下游而不被质疑。
#
# 原则：值本身不自洽、或明显是模板文字/图名 → 降级，绝不给 C1。
# 同时把来源如实标注（rules / vlm），不再把规则结果冒充 VLM。
# ════════════════════════════════════════════════════════════════
_TITLE_NAME_PAT = re.compile(r'(平面图|立面图|剖面图|详图|大样图|布置图|系统图|总平面图|设计说明|图纸目录|目录)$')


def assess_title_value(field, value):
    """校验图签字段值合理性。返回 (清洗后值, 置信度, 说明)"""
    if not value:
        return value, 'C3', '空值'
    v = str(value).replace('\r', ' ').replace('\n', ' ').strip()
    v = re.sub(r'\s{2,}', ' ', v)
    note = ''

    if field == 'scale':
        if re.search(r'1\s*[:：]\s*\d{1,4}', v):
            return v, 'C2', ''
        return v, 'C3', '非 1:N 形式，疑为图签模板文字'

    if field == 'drawing_date':
        m = re.search(r'(\d{4})\s*[.\-/年]\s*(\d{1,2})', v)
        if m and 1 <= int(m.group(2)) <= 12:
            return '%s.%s' % (m.group(1), m.group(2).zfill(2)), 'C2', ''
        return v, 'C3', '日期不可解析或月份越界'

    if field == 'name':
        if _TITLE_NAME_PAT.search(v) or len(v) <= 4:
            return v, 'C3', '疑为图名/图纸名称，非项目全称'
        return v, 'C2', ''

    if field == 'drawing_code':
        if re.search(r'[\u4e00-\u9fa5]{1,6}[-\s]?\d{1,4}', v):
            return v, 'C2', ''
        return v, 'C3', '图号格式异常'

    return v, 'C2', ''



def extract_titleblocks(by_type):
    """从 title_block 类型实体 + 图签文本中提取图签信息。
    返回: {项目名候选, 单位候选 {designer/owner/surveyor/...}}
    """
    title_info = {'project_names': [], 'units': {}}
    # 收集 title_block 类型实体 + 各类型图纸中的短文本
    candidates = []
    for e in by_type.get('其他', []) + by_type.get('图纸目录', []):
        if e.get('ent_type') == 'title_block' or e.get('ent_type') == 'label':
            candidates.append(e)
    # 图签文本通常很短，从所有文本中找含单位特征的短文本
    for ptype in ('建筑总说明', '结构总说明', '防火说明', '其他'):
        for e in by_type.get(ptype, []):
            txt = e['text'].strip()
            if 4 <= len(txt) <= 40 and re.search(r'(?:有限公司|研究院|设计院|集团|中心|事务所|公司|总院)', txt):
                candidates.append(e)
            # 项目名特征：需含 项目/工程/用地 且不含干扰词
            if 8 <= len(txt) <= 45 and re.search(r'(?:项目|工程|用地)', txt) and not re.search(r'[，。；;：:（()]', txt) \
               and not re.search(r'(?:提示|说明|存在|分部分项|编制|监测|采取|应采用|应满足)', txt):
                title_info['project_names'].append(txt)

    for e in candidates:
        txt = e['text'].strip()
        for kw, key in [('设计单位', 'designer'), ('建设单位', 'owner'), ('勘察单位', 'surveyor'),
                        ('监理单位', 'supervisor'), ('施工单位', 'contractor')]:
            if kw in txt:
                m = re.search(r'([\u4e00-\u9fa5A-Za-z0-9（）()·]{4,40}(?:有限公司|研究院|设计院|集团|中心|事务所|公司|总院))', txt)
                if m:
                    pos_kw = txt.find(kw)
                    pos_name = txt.find(m.group(1))
                    if abs(pos_name - pos_kw) <= 10:
                        # [v2.1] 单位名称清洗（截断补全/去乱字）
                        clean_name = normalize_org_name(m.group(1))
                        if clean_name:
                            title_info['units'][key] = {'value': clean_name, 'source': e.get('layer', '图签'),
                                                        'confidence': 'C2'}
        # 图名特征：项目全称
        m = re.search(r'^([\u4e00-\u9fa5A-Za-z0-9（）()\-·]{8,45}(?:项目|工程))$', txt)
        if m:
            title_info['project_names'].append(m.group(1))
    return title_info


def extract_from_tables(tables):
    """从表格中提取指标（报建指标表、材料表等）"""
    out = {}
    trace = []
    for tb in tables:
        rows = tb.get('rows', []) if isinstance(tb, dict) else tb
        paper = tb.get('paper', '') if isinstance(tb, dict) else ''
        if not rows:
            continue
        for row in rows:
            if not isinstance(row, list):
                continue
            cells = [clean_text(str(c)) for c in row if c is not None]
            # [v2.1] 表格行质量过滤：含下划线/乱码字符的行跳过（OCR 列错位来源）
            bad_chars = re.compile(r'[_]{1,}|[^\u4e00-\u9fa5A-Za-z0-9，。；、（）()\-:：/%×xX.·°\s]')
            if any(bad_chars.search(c) for c in cells if len(c) > 1):
                continue
            row_str = ' '.join(cells)
            # 报建指标
            for key, label, pat, unit in [
                ('total_area', '总建筑面积', r'总建筑面积[^\d]*([\d,，]+\.?\d*)', 'm²'),
                ('site_area', '占地面积', r'(?:规划用地面积|占地面积)[^\d]*([\d,，]+\.?\d*)', 'm²'),
                ('site_area', '占地面积', r'用地面积[^\d]*([\d,，]+\.?\d*)', 'm²'),
            ]:
                m = re.search(pat, row_str)
                if m and key not in out:
                    val = m.group(1).replace(',', '').replace('，', '')
                    out[key] = {'value': val + ' ' + unit, 'desc': label, 'source': paper, 'confidence': 'C1'}
                    trace.append({'field': key, 'desc': label, 'value': val + ' ' + unit, 'source': paper, 'confidence': 'C1'})
            # 桩信息（材料表/说明表）
            m = re.search(r'(?:PHC|预制管桩|灌注桩|管桩|预应力管桩)[^，。；;]{0,10}', row_str)
            if m and 'pile_type' not in out:
                out['pile_type'] = {'value': m.group(0).strip(), 'desc': '桩基类型', 'source': paper, 'confidence': 'C2'}
                trace.append({'field': 'pile_type', 'desc': '桩基类型', 'value': m.group(0).strip(), 'source': paper, 'confidence': 'C2'})
    return out, trace


# ═══════════════════════════════════════════════════════════
# 文本正则兜底（对按类型聚合后的语料）
# ═══════════════════════════════════════════════════════════
CONF_ORDER = {"L1": 3, "L2": 2, "L3": 1, "C1": 3, "C2": 2, "C3": 1}

# 负特征前缀：以这些词开头的基本是正文句片段
BAD_PREFIX = re.compile(r'^(?:应|应当|需|须|必须|不得|不宜|建议|要求|应符|应满|按|按照|当|凡|如|若|确保|满足|以及|和|及|或|并|但|对|为|于|在|由|经|本|该|其|的|与|委托|提供|确认|编制|施工|设计|采取|执行|符合|验收|监测|处理|报审|报批|送|包括|其中|详见|见)')
BAD_WORDS = re.compile(r'(?:编制|专项方案|监测方案|报审|报批|委托|应当|必须|不得|应报|应送|应提交|应满足|施工前|施工期间|基坑监测|承担|负责|组织|送审|报送|验收合格|应经|应符|采取|利用原有|存在危险|分部分项|提示|满足要求|相关要求|有关规定|采用后|措施后|做法后)')
VALUE_KEYWORDS = re.compile(r'(?:框架|剪力墙|框剪|钢结构|桩|筏板|承台|独基|条基|天然|管桩|灌注|PHC|预应力|钻孔|挖孔|度|年|层|C\d+|P\d+|M\d+|HRB|HPB|加气|陶粒|页岩|砖|套筒|直螺纹|机械连接|焊接|搭接|涂料|面砖|幕墙|真石漆|平屋面|坡屋面|岩|土|砂|砾|泥|水|电|暖|消防|喷淋|报警|空调|风|绿化|停车|泵|发电机|配电|卷帘|防雷|智能化|人防|车库)')


def is_good_value(v, require_keyword=False, conf='C1'):
    """[v2.1] 增加 conf 过滤：低置信（C2/C3/L2/L3）文本不参与字段提取（OCR 乱字来源）"""
    if not v:
        return False
    if conf not in ('C1', 'L1', ''):
        return False
    v = v.strip()
    if len(v) < 1 or len(v) > 30:
        return False
    # [v2.1] 明显 OCR 乱码：下划线、连续重复字符、中英混杂标点
    if '_' in v or re.search(r'(.)\1{3,}', v) or re.search(r'[A-Za-z]{3,}[，。；]', v):
        return False
    if re.match(r'^[（(\\/,，。；;、：:\s]', v):
        return False
    if re.search(r'(?:，。；;、|及|和|或|与|等|的|为|采用|应|需|须|当|若|在|于)$', v):
        return False
    if BAD_PREFIX.match(v):
        return False
    if BAD_WORDS.search(v):
        return False
    if require_keyword and not VALUE_KEYWORDS.search(v):
        return False
    return True


# [v2.1] 单位名称后处理：截断补全 + OCR 乱字过滤
_ORG_TRUNCATE_SUFFIX = ['有限公', '设计总院', '建筑设计研究总院', '勘察设计研究院', '研究院']

def normalize_org_name(name):
    """单位名称清洗：截断补全（有限公→有限公司）、去明显 OCR 乱字（连续重复/下划线）"""
    if not name:
        return ''
    n = name.strip()
    if not n:
        return ''
    # 截断补全：以常见后缀开头片段结尾时补全
    for suf in _ORG_TRUNCATE_SUFFIX:
        if n.endswith(suf) and not n.endswith('公司') and not n.endswith('院') and not n.endswith('所'):
            n = n + ('司' if suf == '有限公' else '')
            break
    # 明显 OCR 乱字：连续重复 2+、下划线、单字重复
    if re.search(r'[_]{2,}|(.)\1{3,}', n):
        return ''
    return n


# (中立键, 描述, [正则], require_keyword, require_org)
PROJECT_PATTERNS = [
    ('name', '项目全称', [r'(?:项目|工程)[全称名称]{1,3}[:：]\s*([^\n，。;；]{4,60})'], True, False),
    ('location', '建设地点', [r'(?:建设地点|工程地点|项目地址|工程地址)[:：]?\s*([^\n，。;；]{4,50})',
                              r'(?:位于|地处)([^\n，。;；]{4,40}(?:区|市|县)[^\n，。;；]{0,20})'], True, False),
    ('owner', '建设单位', [r'(?:建设单位|业主单位|发包单位)[:：]\s*([^\n，。;；]{4,40})'], False, True),
    ('designer', '设计单位', [r'(?:设计单位|设计院)[:：]\s*([^\n，。;；]{4,40})'], False, True),
    ('surveyor', '勘察单位', [r'(?:勘察单位|岩土工程勘察)[:：]\s*([^\n，。;；]{4,40})'], False, True),
    ('supervisor', '监理单位', [r'(?:监理单位)[:：]\s*([^\n，。;；]{4,40})'], False, True),
    ('contractor', '施工单位', [r'(?:施工单位|承包单位|总承包)[:：]\s*([^\n，。;；]{4,40})'], False, True),
    ('total_area', '总建筑面积', [r'(?:总建筑面积)[:：]?\s*([\d,，]+\.?\d*)\s*(?:m2|m²|㎡|平方米)?'], True, False),
    ('site_area', '占地面积', [r'(?:规划用地面积|占地面积|用地面积)[:：]?\s*([\d,，]+\.?\d*)\s*(?:m2|m²|㎡|平方米)?'], True, False),
    ('structure_type', '结构形式', [r'(?:结构形式|结构体系|主体结构)[:：]?\s*([^\n，。;；]{2,30})',
                                     r'采用([^\n，。;；]{2,30}(?:框架|剪力墙|框剪|钢结构)[^\n，。;；]{0,10})'], True, False),
    ('design_life', '设计使用年限', [r'(?:设计使用年限)[:：]?\s*([^\n，。;；]{2,20})'], True, False),
    ('seismic_intensity', '抗震设防烈度', [r'(?:抗震设防烈度|设防烈度)[:：]?\s*([^\n，。;；]{2,10})'], True, False),
    ('seismic_category', '建筑抗震设防类别', [r'(?:抗震设防类别|建筑抗震设防类别)[:：]?\s*([^\n，。;；]{2,10})'], True, False),
    ('safety_grade', '结构安全等级', [r'(?:结构安全等级|安全等级)[:：]?\s*([^\n，。;；]{2,10})'], True, False),
    ('fire_grade', '耐火等级', [r'(?:耐火等级)[:：]?\s*([^\n，。;；]{2,10})'], True, False),
    ('duration_days', '合同工期(日历天)', [r'(?:合同工期)[:：]?\s*(\d{2,4})\s*(?:日历天|天)?'], True, False),
    ('start_date', '开工日期', [r'(?:开工日期|计划开工)[:：]?\s*([\d年月日]{6,20})'], True, False),
    ('end_date', '竣工日期', [r'(?:竣工日期|计划竣工)[:：]?\s*([\d年月日]{6,20})'], True, False),
    ('duration_total', '总工期', [r'(?:总工期)[:：]?\s*([^\n，。;；]{2,20})'], True, False),
]

STRUCTURE_PATTERNS = [
    ('foundation_type', '基础类型', [r'(?:基础类型|基础形式)[:：]?\s*([^\n，。;；]{2,30}(?:桩|筏板|承台|独基|条基|天然)[^\n，。;；]{0,10})'], True, False),
    ('pile_type', '桩基类型', [r'(?:桩基类型|桩类型|桩型)[:：]?\s*([^\n，。;；]{2,20}(?:管桩|灌注桩|PHC|预应力|钻孔|人工挖孔)[^\n，。;；]{0,10})',
                               r'([^\n]{0,10}(?:PHC|预制管桩|灌注桩|管桩)[^\n]{0,15})'], True, False),
    ('pile_diameter', '桩径(mm)', [r'桩径[:：]?\s*([\d]+)\s*mm', r'D\s*=\s*(\d{3,4})'], True, False),
    ('pile_length', '桩长(m)', [r'桩长[:：]?\s*([\d.]+)\s*m', r'有效桩长\s*([\d.]+)\s*m'], True, False),
    ('pile_bearing_capacity', '单桩承载力特征值(kN)', [r'(?:单桩承载力特征值|承载力特征值)[:：]?\s*([\d]+)\s*(?:kN|KN|千牛)?'], True, False),
    ('raft_thickness', '筏板厚度(mm)', [r'(?:筏板厚度|筏板)[:：]?\s*([\d]+)\s*mm'], True, False),
    ('slab_thickness', '底板厚度(mm)', [r'(?:底板厚度|地下室底板厚)[:：]?\s*([\d]+)\s*mm'], True, False),
    ('concrete_foundation', '混凝土强度等级-基础', [r'(?:基础|承台|桩基).{0,10}(?:混凝土|砼)强度等级[:：]?\s*(C\d+)', r'基础.{0,6}(?:砼|混凝土)\s*(C\d+)'], True, False),
    ('concrete_column_wall', '混凝土强度等级-柱/墙', [r'(?:柱|墙).{0,6}(?:混凝土|砼)强度等级[:：]?\s*(C\d+)'], True, False),
    ('concrete_beam_slab', '混凝土强度等级-梁/板', [r'(?:梁|板).{0,6}(?:混凝土|砼)强度等级[:：]?\s*(C\d+)'], True, False),
    ('concrete_basement', '混凝土强度等级-地下室', [r'(?:地下室).{0,10}(?:混凝土|砼)强度等级[:：]?\s*(C\d+)'], True, False),
    ('waterproof_grade', '抗渗等级', [r'抗渗等级[:：]?\s*(P\d+)', r'(?:抗渗|防水混凝土)\s*(P\d+)'], True, False),
    ('rebar_grade', '钢筋级别', [r'(?:钢筋级别|钢筋种类)[:：]?\s*([^\n，。;；]{2,30}(?:HRB|HPB)[^\n，。;；]{0,15})'], True, False),
    ('rebar_connection', '钢筋连接方式', [r'(?:钢筋连接方式|钢筋连接)[:：]?\s*([^\n，。;；]{2,30}(?:套筒|直螺纹|机械连接|焊接|搭接)[^\n，。;；]{0,10})'], True, False),
    ('masonry_material', '砌体材料', [r'(?:砌体材料|砌块|墙体材料)[:：]?\s*([^\n，。;；]{2,20}(?:加气|陶粒|混凝土空心|页岩|实心砖)[^\n，。;；]{0,10})'], True, False),
    ('mortar_grade', '砂浆强度等级', [r'(?:砂浆强度等级|砌筑砂浆)[:：]?\s*(M\d+(?:\.\d)?)'], True, False),
    ('steel_grade', '钢结构用钢型号', [r'(?:钢结构用钢|用钢型号|钢材牌号)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('max_span', '最大跨度(m)', [r'(?:最大跨度)[:：]?\s*([\d.]+)\s*m'], True, False),
    ('max_cantilever', '最大悬挑长度(m)', [r'(?:最大悬挑|悬挑长度)[:：]?\s*([\d.]+)\s*m'], True, False),
    ('transfer_floor', '转换层位置', [r'转换层[:：]?\s*([^\n，。;；]{2,20})'], True, False),
    ('post_cast_strip', '后浇带位置', [r'后浇带[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('deformation_joint', '变形缝位置', [r'变形缝[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('first_floor_height', '首层层高(m)', [r'首层层高[:：]?\s*([\d.]+)\s*m', r'一层层高[:：]?\s*([\d.]+)\s*m'], True, False),
    ('standard_floor_height', '标准层层高(m)', [r'标准层层高[:：]?\s*([\d.]+)\s*m', r'标准层高[:：]?\s*([\d.]+)\s*m'], True, False),
    ('roofing', '屋面做法', [r'(?:屋面做法|屋面)[:：]?\s*([^\n，。;；]{2,20}(?:平屋面|坡屋面|种植|保温|防水)[^\n，。;；]{0,10})'], True, False),
    ('external_wall', '外墙做法', [r'(?:外墙做法|外墙)[:：]?\s*([^\n，。;；]{2,20}(?:涂料|面砖|幕墙|真石漆)[^\n，。;；]{0,10})'], True, False),
]

GEOLOGY_PATTERNS = [
    ('report_name', '勘察报告名称', [r'《([^》]{4,50}(?:勘察|地勘)[^》]{0,20})》',
                                     r'(?:勘察报告名称|勘察报告)[:：]?\s*([^\n，。;；]{4,50})'], True, False),
    ('groundwater_depth', '地下水位埋深(m)', [r'(?:地下水位埋深|地下水位)[:：]?\s*([\d.]+)\s*m'], True, False),
    ('groundwater_type', '地下水类型', [r'(?:地下水类型)[:：]?\s*([^\n，。;；]{2,20})'], True, False),
    ('site_class', '场地类别', [r'(?:场地类别|场地土类别)[:：]?\s*([^\n，。;；]{2,10})'], True, False),
    ('seismic_acceleration', '设计基本地震加速度', [r'(?:设计基本地震加速度|地震加速度)[:：]?\s*([\d.]+g)'], True, False),
    ('seismic_group', '设计地震分组', [r'(?:设计地震分组|地震分组)[:：]?\s*([^\n，。;；]{2,10})'], True, False),
    ('characteristic_period', '特征周期(s)', [r'(?:特征周期)[:：]?\s*([\d.]+)\s*s'], True, False),
    ('bearing_capacity', '地基承载力特征值(kPa)', [r'(?:地基承载力特征值)[:：]?\s*([\d]+)\s*(?:kPa|KPa|千帕)?'], True, False),
    ('pile_bearing_layer', '桩端持力层', [r'(?:桩端持力层|持力层)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('liquefaction', '液化判别', [r'(?:液化判别|液化)[:：]?\s*([^\n，。;；]{2,20})'], True, False),
    ('corrosion', '腐蚀性评价', [r'(?:腐蚀性评价|腐蚀性)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
]

MEP_PATTERNS = [
    ('water_supply', '给水系统形式', [r'(?:给水系统|给水方式)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('drainage', '排水系统形式', [r'(?:排水系统|排水方式)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('fire_water', '消防给水系统', [r'(?:消防给水|消火栓系统)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('rainwater', '雨水系统', [r'(?:雨水系统|雨水)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('pipe_material', '管材类型', [r'(?:管材|管材类型)[:：]?\s*([^\n，。;；]{2,40}(?:PPR|PE|PVC|镀锌|衬塑|铸铁|钢塑)[^\n，。;；]{0,15})'], True, False),
    ('power_load_grade', '供电负荷等级', [r'(?:供电负荷等级|负荷等级)[:：]?\s*([^\n，。;；]{2,10})'], True, False),
    ('substation_location', '变配电室位置', [r'(?:变配电室|变配电房|配电房)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('lightning_grade', '防雷等级', [r'(?:防雷等级|防雷类别|建筑物防雷)[:：]?\s*([^\n，。;；]{2,10})'], True, False),
    ('weak_current', '弱电系统', [r'(?:弱电系统|弱电)[:：]?\s*([^\n，。;；]{2,40})'], True, False),
    ('ac_system', '空调系统形式', [r'(?:空调系统|空调形式)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('ventilation', '通风系统', [r'(?:通风系统|通风方式)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('smoke_exhaust', '防排烟系统', [r'(?:防排烟系统|防排烟)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('fire_system', '消防系统形式', [r'(?:消防系统|消防形式)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('fire_tank_location', '消防水池位置', [r'(?:消防水池)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('fire_pump_room', '消防水泵房', [r'(?:消防水泵房|水泵房)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('sprinkler', '喷淋系统', [r'(?:喷淋系统|自动喷淋|自动喷水)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('fire_alarm', '火灾报警系统', [r'(?:火灾报警系统|火灾自动报警)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('intelligent', '智能化系统内容', [r'(?:智能化系统|智能化)[:：]?\s*([^\n，。;；]{2,40})'], True, False),
]

ENV_PATTERNS = [
    ('road', '场地周边道路情况', [r'(?:场地周边道路|周边道路)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('adjacent_buildings', '周边既有建筑', [r'(?:周边既有建筑|周边建筑|相邻建筑)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('underground_pipes', '地下管线分布', [r'(?:地下管线|管线分布)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('usable_area', '施工可用地面积(m2)', [r'(?:施工可用地面积|可用地面积)[:：]?\s*([\d,，]+\.?\d*)\s*(?:m2|m²|㎡)?'], True, False),
    ('site_entrance', '施工出入口位置', [r'(?:施工出入口|出入口位置|车行入口)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('fence', '围墙范围', [r'(?:围墙范围|围墙)[:：]?\s*(?!(?:高度|做法|材料|采用|长度))([^\n，。;；]{2,30})'], True, False),
    ('obstacles', '场地内障碍物', [r'(?:场地内障碍物|障碍物)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
    ('neighboring_plot', '相邻地块情况', [r'(?:相邻地块)[:：]?\s*([^\n，。;；]{2,30})'], True, False),
]

MATERIAL_PATTERNS = [
    ('concrete_supply', '混凝土供应方式', [r'(?:混凝土供应方式|商品混凝土)[:：]?\s*([^\n，。;；]{2,20})'], True, False),
    ('rebar_supply', '钢筋供应方式', [r'(?:钢筋供应方式)[:：]?\s*([^\n，。;；]{2,20})'], True, False),
    ('formwork', '模板体系', [r'(?:模板体系|模板)[:：]?\s*([^\n，。;；]{2,20}(?:木模|铝模|组合)[^\n，。;；]{0,10})'], True, False),
    ('scaffold', '脚手架体系', [r'(?:脚手架体系|脚手架)[:：]?\s*([^\n，。;；]{2,20}(?:盘扣|扣件|轮扣)[^\n，。;；]{0,10})'], True, False),
    ('external_scaffold', '外脚手架形式', [r'(?:外脚手架形式|外架)[:：]?\s*([^\n，。;；]{2,20}(?:落地|悬挑|爬架)[^\n，。;；]{0,10})'], True, False),
]

BUILDING_PATTERNS = [
    (r'(\d+号?[^_/\\，。；;]{0,8}生产用房)', '生产用房'),
    (r'(\d+号?宿舍(?:主楼|楼)?)', '宿舍'),
    (r'(宿舍配套食堂|食堂)', '食堂'),
    (r'(地下室)', '地下室'),
    (r'(\d+号?厂房)', '厂房'),
]


class Extractor:
    def __init__(self, by_type, all_text, tables, project_names):
        self.by_type = by_type
        self.all_text = all_text
        self.tables = tables
        self.project_names = list(project_names)
        self.trace = []

    def search_in(self, entities, patterns):
        """在指定实体列表中搜索，返回 (value, source, conf) 列表"""
        results = []
        for e in entities:
            for pat in patterns:
                for m in re.finditer(pat, e['text']):
                    v = m.group(1).strip() if m.groups() else m.group(0).strip()
                    if v:
                        results.append((v, e['layer'] or e.get('source', ''), e['conf']))
                        break
        return results

    def extract_rules(self, rules, preferred_types):
        """按图纸类型优先级提取。preferred_types: ['建筑总说明','结构总说明',...]"""
        out = {}
        for rule in rules:
            if len(rule) == 5:
                key, desc, patterns, require_kw, require_org = rule
            else:
                key, desc, patterns = rule
                require_kw, require_org = False, False
            # 先在优选类型中找
            results = []
            for ptype in preferred_types:
                if ptype in self.by_type:
                    results = self.search_in(self.by_type[ptype], patterns)
                    if results:
                        break
            # 再在所有文本中找
            if not results:
                results = self.search_in(self.all_text, patterns)
            if require_org:
                results = [r for r in results if ORG_SUFFIX.search(r[0])]
            results = [r for r in results if is_good_value(r[0], require_keyword=require_kw, conf=r[2])]
            if results:
                results.sort(key=lambda r: CONF_ORDER.get(r[2], 1), reverse=True)
                b = results[0]
                # [v2.1] 单位类字段做名称清洗
                value = normalize_org_name(b[0]) if require_org else b[0]
                if not value:
                    continue
                out[key] = {'value': value, 'desc': desc, 'source': b[1], 'confidence': b[2]}
                self.trace.append({'field': key, 'desc': desc, 'value': value, 'source': b[1], 'confidence': b[2]})
        return out

    def extract_buildings(self):
        buildings = {}
        seen = set()
        for t in self.all_text:
            for pat, func in BUILDING_PATTERNS:
                for m in re.finditer(pat, t['text']):
                    name = m.group(1)
                    if name in seen:
                        continue
                    seen.add(name)
                    layer_m = re.search(r'([\d]+)\s*层', t['text'])
                    height_m = re.search(r'建筑高度[^\d]*([\d.]+)\s*m', t['text'])
                    buildings[name] = {'name': name, 'func': func,
                                       'above_ground_floors': layer_m.group(1) if layer_m else '',
                                       'height': height_m.group(1) if height_m else '',
                                       'source': t['source']}
                    self.trace.append({'field': f'building/{name}', 'desc': '单体识别',
                                       'value': f"{name}({func})", 'source': t['source'], 'confidence': 'C2'})
        return list(buildings.values())


def extract_summary_fields(results):
    """从键值汇总形态的成果中直接提取结构化字段（不碰图纸文本）
    装修项目样例: project_full_name/designer/overview/scope/fire_zones 等
    返回 (project_dict, buildings_list, trace)
    """
    project = {}
    buildings = []
    trace = []
    for rec in results:
        sm = rec.get('summary')
        if not sm:
            continue
        # 直接映射：汇总里已有的键值就是提取结果
        direct_map = [
            ('project_full_name', 'name', '项目全称'),
            ('project', 'name', '项目全称'),
            ('designer', 'designer', '设计单位'),
            ('status', 'status', '工程状态'),
            ('scope', 'scope', '工程范围'),
        ]
        for src_key, dst_key, desc in direct_map:
            v = sm.get(src_key)
            if v and isinstance(v, str) and v.strip() and dst_key not in project:
                project[dst_key] = {'value': v.strip(), 'desc': desc, 'source': '项目级汇总', 'confidence': 'C1'}
                trace.append({'field': dst_key, 'desc': desc, 'value': v.strip(), 'source': '项目级汇总', 'confidence': 'C1'})
        # overview 子字段
        ov = sm.get('overview')
        if isinstance(ov, dict):
            for k, v in ov.items():
                if isinstance(v, str) and v.strip() and k not in project:
                    project[k] = {'value': v.strip(), 'desc': f'overview.{k}', 'source': '项目级汇总', 'confidence': 'C1'}
                    trace.append({'field': k, 'desc': f'overview.{k}', 'value': v.strip(), 'source': '项目级汇总', 'confidence': 'C1'})
        # fire_zones → 单体信息补充
        fz = sm.get('fire_zones')
        if isinstance(fz, dict):
            area_total = 0.0
            for floor, zones in fz.items():
                if not isinstance(zones, dict):
                    continue
                for zname, zinfo in zones.items():
                    if isinstance(zinfo, dict) and isinstance(zinfo.get('area_m2'), (int, float)):
                        area_total += float(zinfo['area_m2'])
            if area_total > 0:
                project['fire_zone_area_total'] = {'value': f"{area_total:,.2f} m²", 'desc': '防火分区总面积', 'source': '项目级汇总', 'confidence': 'C1'}
                trace.append({'field': 'fire_zone_area_total', 'desc': '防火分区总面积', 'value': f"{area_total:,.2f} m²", 'source': '项目级汇总', 'confidence': 'C1'})
    return project, buildings, trace


def main():
    import argparse
    parser = argparse.ArgumentParser(description='项目级解析成果 → 中立项目信息提取')
    parser.add_argument('input', help='项目级project_data.json 或 解析输出目录')
    parser.add_argument('--out', default='', help='输出project_info.json路径')
    args = parser.parse_args()

    print("=" * 60)
    print("解析成果 → 项目信息提取技能 (中立字段 v2.0)")
    print("=" * 60)

    print(f"\n[1/4] 加载解析成果: {args.input}")
    results = load_parse_results(args.input)
    for r in results:
        n_pages = len(r['pages'])
        n_ents = sum(len(p['entities']) for p in r['pages'])
        print(f"    - {os.path.basename(r['source'])} (pages={n_pages}, entities={n_ents})")

    print(f"\n[2/4] 构建分层语料（总说明优先）")
    by_type, all_text, tables, project_names = build_corpus(results)
    for ptype, ents in by_type.items():
        print(f"    [{ptype}] {len(ents)} 实体")
    print(f"    表格: {len(tables)} 个")

    print(f"\n[3/4] 分层提取")
    ex = Extractor(by_type, all_text, tables, project_names)

    # 键值汇总形态：直接消费成果字段（不碰图纸文本）
    summary_project, summary_buildings, summary_trace = extract_summary_fields(results)
    ex.trace.extend(summary_trace)

    # 图签提取（title_block / 单位名）
    title_info = extract_titleblocks(by_type)
    project = ex.extract_rules(PROJECT_PATTERNS, ['建筑总说明', '结构总说明', '防火说明', '总平面图', '其他'])
    # 汇总字段优先覆盖（成果字段置信度最高）
    for k, v in summary_project.items():
        project[k] = v
    # 图签单位补全
    for k, v in title_info['units'].items():
        if k not in project:
            project[k] = v
            ex.trace.append({'field': k, 'desc': v['desc'], 'value': v['value'], 'source': v['source'], 'confidence': v['confidence']})

    structure = ex.extract_rules(STRUCTURE_PATTERNS, ['结构总说明', '建筑总说明'])
    geology = ex.extract_rules(GEOLOGY_PATTERNS, ['结构总说明'])
    mep = ex.extract_rules(MEP_PATTERNS, ['给排水说明', '电气说明', '暖通说明', '防火说明'])
    environment = ex.extract_rules(ENV_PATTERNS, ['总平面图'])
    materials = ex.extract_rules(MATERIAL_PATTERNS, ['建筑总说明', '结构总说明'])

    # 表格提取
    table_info, table_trace = extract_from_tables(tables)
    for k, v in table_info.items():
        if k not in project:
            project[k] = v
    ex.trace.extend(table_trace)

    buildings = ex.extract_buildings()

    # [v2.1] 消费 01 引擎 title_block（图名/图号/比例/日期）
    # [2026-10-24] 来源如实标注，并过置信度校验；此前不分来源一律写 title_block(VLM)/C1
    title_block_info = {}
    title_block_source = 'rules'
    for rec in results:
        tb = rec.get('title_block') or {}
        if tb.get('source'):
            title_block_source = str(tb['source'])
        for k, v in tb.items():
            if k == 'source' or not v:
                continue
            title_block_info.setdefault(k, v)
    if title_block_info:
        tb_label = 'title_block(VLM)' if str(title_block_source).lower() == 'vlm' else 'title_block(规则)'
        tb_map = {'图名': ('name', '项目全称'), '图号': ('drawing_code', '图纸编号'),
                  '比例': ('scale', '图纸比例'), '日期': ('drawing_date', '图纸日期'),
                  '设计单位': ('designer', '设计单位'), '建设单位': ('owner', '建设单位')}
        for tb_key, (dst_key, desc) in tb_map.items():
            raw = title_block_info.get(tb_key)
            if not raw:
                continue
            v, conf, note = assess_title_value(dst_key, raw)
            # 同名冲突时：已有的图签来源值不覆盖，保留先到的
            if dst_key in project and dst_key in ('name', 'designer', 'owner'):
                old = project[dst_key]
                if isinstance(old, dict) and str(old.get('source', '')).startswith('title_block'):
                    continue
            entry = {'value': v, 'desc': desc, 'source': tb_label, 'confidence': conf}
            if note:
                entry['note'] = note
            project[dst_key] = entry
            tr = {'field': dst_key, 'desc': desc, 'value': v, 'source': tb_label, 'confidence': conf}
            if note:
                tr['note'] = note
            ex.trace.append(tr)

    # 项目名兜底
    if not project.get('name'):
        if title_info['project_names']:
            project['name'] = {'value': title_info['project_names'][0], 'desc': '项目全称', 'source': '图签', 'confidence': 'C2'}
            ex.trace.append({'field': 'name', 'desc': '项目全称', 'value': title_info['project_names'][0], 'source': '图签', 'confidence': 'C2'})
        elif project_names:
            project['name'] = {'value': sorted(project_names, key=len, reverse=True)[0], 'desc': '项目全称', 'source': 'project字段', 'confidence': 'C2'}

    result = {
        'schema_version': '2.0',
        'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'input': args.input,
        'project': project,
        'buildings': buildings,
        'structure': structure,
        'geology': geology,
        'mep': mep,
        'environment': environment,
        'materials': materials,
        'sources': ex.trace,
    }

    if args.out:
        out_path = args.out
    else:
        out_dir = args.input if os.path.isdir(args.input) else os.path.dirname(args.input)
        out_path = os.path.join(out_dir, 'project_info.json')
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"\n[4/4] 已保存: {out_path}")
    n = len(ex.trace)
    print(f"  提取字段: {n} 项")
    print("\n提取摘要:")
    for tr in ex.trace[:30]:
        print(f"  ✓ {tr['desc']}: {tr['value']}  [{tr['source']} {tr['confidence']}]")
    if n > 30:
        print(f"  ... 共 {n} 项")
    print("=" * 60)


if __name__ == '__main__':
    main()
