import json, glob
from pathlib import Path

OUT = Path(r"H:\aiyfg\技术部\工具\01-图纸解析引擎\output")

SKIP = {
    "识别区","签 署","印刷体","PRINT","SIGNATURE","ARCHI.","COORDINATION",
    "STRUCT.","ELEC.","HVAC","GAS","PLUMBING","CURT.","DECOR.","LANDSCAPE",
    "MUNICIPAL","DO NOT SCALE","SHENZHEN","OF ARCHITECTURAL","AND RESEARCH",
    "LTD","DESIGN No.","TITLE","PROJECT","SITE","CLIENT","CONTRACT No.",
    "DATE","APPROVED","EXAMINED","REMARK","REVISION","EDITION","DRAWN No.",
    "SUBPROJECT","页","序号","图号","图名","规格","版次","修改日期","修改原因",
    "修改记录","二维","设计","工程","建设地点","建设单位","合同","图幅","子项",
    "日期","审定","审核","专业负责","建筑","结构","给排水","电气","暖通","燃气",
    "装饰","幕墙","园林","市政","人防","消防","章","出图","注册","图 别",
    "Continuous","Dote","GB_dash","A_Axis","S-grid","S-table","A-Axis","图层",
    "图例","线型","备注","page","DETAI","SECTION","PLAN","GRID","LEVEL","NOTE",
    "1:100","1:50","1:20","1:2","1:1","由于建筑","采用修正","已核实","S2",
    "H91756","三溪","SX-18","用地","珠海","产业用房","发展中心",
    "DISCLOSURE","DUPLICATION","CONTENT","IN THIS","DOCUMENT","ALLO","WITHOUT",
    "PRIOR","CONSENT","REVISON","REASON","DRAWING","No.","DRAW","此处不识别",
    "禁止填写","图 名","版 次","日 期","审 核","设 计","校 对","审 定","制 图",
    "CHIEF","ENGI.","CAPTAIN","CHECKED","SCHEMATIC","DESIGNED","CAPTAIN",
    "会 签","SHENZHEN","ARCHITECTURAL","RESEARCH","GENERAL","INSTITUTE","CO.",
    "阿瑟尔","陈龙","王荣","杨小贞","杨时旭","张旭超","何秉鑫","茹朗茜","李天桥","范慧敏",
    "李赛","李正瑞","张强","姜乙锋","结施","建施","通用图","建改","结改","图纸目录",
    "目录01","目录:","仅适用","A2图框","此行文字","默认不打印","SERIAL","No.",
    "TITLE OF DRAWINGS","图 纸 名 称","EDITION","No.","SPECS","VERSION","NO.",
    "图号","图名","版次","规格","附图","附 注","附注","序 号","序号",
    "A1+","A1","A2","A0","01","02","03","04","05","06","07","08","09","10",
}

def keep(t):
    t = t.strip()
    if len(t) < 3: return False
    for s in SKIP:
        if s.lower() in t.lower() and len(s) >= 3:
            return False
    return True

targets = [
    ("S2_建筑通用图", "通用图_建施_T01_V2.0_建筑施工图设计总说明 （一）"),
    ("S2_建筑通用图", "通用图_建施_T02_V2.0_建筑施工图设计总说明 （二）"),
    ("S2_建筑通用图", "通用图_建施_T03_V2.0_建筑施工图设计总说明 （三）"),
    ("S2_建筑通用图", "通用图_建施_T04_V2.0_建筑防火设计说明(一)"),
    ("S2_建筑通用图", "通用图_建施_T05_V2.0_建筑防火设计说明(二)"),
    ("S2_建筑通用图", "建施_T06_V2.1_建筑构造做法表（一）"),
    ("S2_建筑通用图", "建施_T07_V2.1_建筑构造做法表（二）"),
    ("S2_建筑通用图", "建施_T21_V2.0_做法说明、卸货平台大样及设备平台局部平面图"),
    ("S2_建筑通用图", "建施_T23_V2.0_墙身节点及人防集水坑大样"),
    ("S2_建筑通用图", "建施_T24_V2.0_抗风立柱卷帘门、铝合金框玻璃门及后浇带防水大样图"),
    ("S2_结构通用图", "结构设计总说明"),
    ("S2_结构通用图", "结构标准详图"),
]

for sub, name in targets:
    f = OUT / sub / name / f"{name}_gocad.json"
    if not f.exists():
        print(f"\n【{sub} / {name}】 不存在")
        continue
    data = json.load(open(f, encoding="utf-8"))
    texts = [t["text"].strip() for t in data.get("texts", []) if keep(t.get("text", ""))]
    seen = set()
    unique = []
    for x in texts:
        if x not in seen:
            seen.add(x)
            unique.append(x)
    print(f"\n{'='*55}\n【{sub} / {name}】 {len(unique)} 条\n{'='*55}")
    for t in unique[:400]:
        print(f"  {t}")
    if len(unique) > 400:
        print(f"  ... +{len(unique)-400} 条")
