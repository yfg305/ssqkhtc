#!/usr/bin/env python3
"""
图纸解析工具箱 — 命令行入口
打包为 EXE 后可不依赖 Python 环境直接运行。

用法:
  图纸解析工具箱.exe dwg <文件.dwg> [输出目录]
  图纸解析工具箱.exe pdf <文件.pdf> [输出目录] [--mode fast|dl]
  图纸解析工具箱.exe gui          (启动图形界面)
"""
import sys, os, json, argparse, tempfile, re
from pathlib import Path

# ═══════════════════════════════════════════════════════════
# [修复 v2.2] 输出编码兜底：避免 GBK 控制台打印 emoji/特殊符号时
# UnicodeEncodeError 崩溃（如 ⚠️ 在 gbk 环境抛异常导致整进程中断）
# ═══════════════════════════════════════════════════════════
def _safe_stdout():
    """统一 stdout/stderr 编码为 UTF-8，无法编码时用替换符而不崩溃。"""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None:
            continue
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

_safe_stdout()


def sp(*args, **kwargs):
    """安全打印：任何环境/编码下都不抛 UnicodeEncodeError。"""
    try:
        print(*args, **kwargs)
    except UnicodeEncodeError:
        try:
            # 降级：把不可编码字符替换后再打印
            msg = " ".join(str(a) for a in args)
            safe = msg.encode("utf-8", errors="replace").decode("utf-8", errors="replace")
            print(safe.encode(sys.stdout.encoding or "utf-8", errors="replace")
                  .decode(sys.stdout.encoding or "utf-8", errors="replace"))
        except Exception:
            pass
    except Exception:
        pass

# 获取 exe 所在目录（打包后适用）
if getattr(sys, 'frozen', False):
    BASE_DIR = Path(sys.executable).parent
else:
    BASE_DIR = Path(__file__).parent

CONFIG_FILE = BASE_DIR / "config.json"
ROOT_ENV_FILE = BASE_DIR.parent.parent / "_配置" / "ROOT.env"


def _load_root():
    """读取根环境变量，用于路径迁移。迁移时只需改 ROOT.env"""
    try:
        sys.path.insert(0, str(BASE_DIR))
        from _path_util import get_workspace_root
        return get_workspace_root()
    except:
        pass
    root = str(BASE_DIR.parent.parent).replace('\\', '/')
    if ROOT_ENV_FILE.exists():
        try:
            with open(ROOT_ENV_FILE, 'r', encoding='utf-8') as f:
                for line in f:
                    if line.startswith('workspace_root'):
                        parts = line.split('=')
                        if len(parts) >= 2:
                            val = parts[1].strip()
                            if '#' in val:  # 去行尾注释
                                val = val.split('#', 1)[0].strip()
                            val = val.strip('"').strip("'").strip()
                            if val:
                                root = val.replace('\\', '/')
        except:
            pass
    return root.rstrip('/')


# ============================================================
# 路径检测与配置
# ============================================================

# 默认配置模板
DEFAULT_CONFIG = {
    "oda_converter": "",
    "autocad_console": "",
    "autocad_version": "2026",
    "explode_blocks": False,  # [修复 v2.2] 默认关闭 AutoCAD 炸块，避免无交互环境超时
}


def _config_backup():
    """自动备份配置文件到临时目录"""
    if not CONFIG_FILE.exists():
        return
    from datetime import datetime
    backup_dir = BASE_DIR.parent / "临时" / "_config_backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = backup_dir / f"config_backup_{ts}.json"
    import shutil
    shutil.copy2(CONFIG_FILE, backup_path)
    # 只保留最近10份备份
    backups = sorted(backup_dir.glob("config_backup_*.json"))
    for old in backups[:-10]:
        old.unlink()


def _load_config():
    """读取配置文件，不存在则创建默认配置"""
    # 启动时自动备份
    _config_backup()
    
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except:
            pass
    # 创建默认配置
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(DEFAULT_CONFIG, f, ensure_ascii=False, indent=2)
    return dict(DEFAULT_CONFIG)


def _find_oda(config):
    """自动检测 ODA File Converter 路径"""
    # 1. 优先使用配置
    if config.get("oda_converter") and os.path.exists(config["oda_converter"]):
        return config["oda_converter"]

    # 2. 扫描注册表
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"SOFTWARE\ODA\ODAFileConverter")
        i = 0
        while True:
            try:
                ver = winreg.EnumKey(key, i)
                sub = winreg.OpenKey(key, ver)
                path = winreg.QueryValueEx(sub, "InstallPath")[0]
                exe = os.path.join(path, "ODAFileConverter.exe")
                if os.path.exists(exe):
                    return exe
                i += 1
            except WindowsError:
                break
    except:
        pass

    # 3. 扫描常见安装目录
    common_paths = [
        r"C:\Program Files\ODA\ODAFileConverter 27.1.0\ODAFileConverter.exe",
        r"C:\Program Files\ODA\ODAFileConverter 27.0.0\ODAFileConverter.exe",
        r"C:\Program Files\ODA\ODAFileConverter 26.0.0\ODAFileConverter.exe",
        r"D:\Program Files\ODA\ODAFileConverter 27.1.0\ODAFileConverter.exe",
    ]
    for p in common_paths:
        if os.path.exists(p):
            return p

    return None


def _find_acad(config):
    """自动检测 AutoCAD accoreconsole 路径"""
    # 1. 优先使用配置
    if config.get("autocad_console") and os.path.exists(config["autocad_console"]):
        return config["autocad_console"]

    # 2. 扫描注册表
    ver = config.get("autocad_version", "2026")
    import winreg
    try:
        key_path = r"SOFTWARE\Autodesk\AutoCAD\R" + ver
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path)
        i = 0
        while True:
            try:
                prod = winreg.EnumKey(key, i)
                sub = winreg.OpenKey(key, prod + r"\CLSID\AppId")
                app_id = winreg.QueryValueEx(sub, "AppId")[0]
                app_key = winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,
                                         "CLSID\\" + app_id + "\\LocalServer32")
                path = winreg.QueryValueEx(app_key, "")[0]
                base = os.path.dirname(path)
                exe = os.path.join(base, "accoreconsole.exe")
                if os.path.exists(exe):
                    return exe
                i += 1
            except WindowsError:
                break
    except:
        pass

    # 3. 扫描常见目录
    for v in ['2026', '2025', '2024']:
        p = rf"C:\Program Files\Autodesk\AutoCAD {v}\accoreconsole.exe"
        if os.path.exists(p):
            return p

    return None


def get_tool_paths():
    """获取工具路径，返回 {oda, acad} 字典

    [修复 v2.2] 不再自动写回 config.json：
    - 旧版会自动把检测到的 AutoCAD/ODA 路径写回配置文件，
      导致用户手动清空 autocad_console 后下次运行又被自动填回，
      进而每次都触发"炸块"超时步骤。
    - 现在仅在内存中返回检测结果，写不写回由用户显式控制。
    """
    config = _load_config()
    oda = _find_oda(config)
    acad = _find_acad(config)

    # 显式禁用判断：config 中 autocad_console 为空字符串时视为用户主动禁用
    if not config.get("autocad_console"):
        acad = None

    # [修复 v2.2] 不再自动写回 config —— 注释掉原写回逻辑
    # updated = False
    # if oda and not config.get("oda_converter"):
    #     config["oda_converter"] = oda
    #     updated = True
    # if acad and not config.get("autocad_console"):
    #     config["autocad_console"] = acad
    #     updated = True
    # if updated:
    #     with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
    #         json.dump(config, f, ensure_ascii=False, indent=2)

    return {"oda": oda, "acad": acad}


def validate_against_schema(result, json_path):
    """① 自动Schema校验：对照_verify_rules/schema校验字段完整性"""
    schema_path = BASE_DIR.parent / "_verify_rules" / "schema" / "project_data.json.schema"
    if not schema_path.exists():
        # 改用技术部根目录下的路径
        schema_path = BASE_DIR.parent.parent / "_verify_rules" / "schema" / "project_data.json.schema"
    if not schema_path.exists():
        print(f"  ⚠️ Schema文件不存在: {schema_path}，跳过校验")
        return {
            "passed": False,
            "errors": [f"Schema文件不存在: {schema_path}"],
            "warnings": [],
            "confidence_stats": {"total": 0, "C1": 0, "C2": 0, "C3": 0, "C3_ratio": 0},
            "data_quality": "未知"
        }

    try:
        with open(schema_path, 'r', encoding='utf-8') as f:
            schema = json.load(f)
    except:
        return {"passed": False, "errors": ["Schema文件读取失败"]}

    errors = []
    warnings = []

    # 检查必填字段
    for req in schema.get("required", []):
        if req not in result:
            # 标记为C3（低置信度）
            result.setdefault("_schema_issues", {})[req] = {"status": "missing", "conf_level": "C3"}
            errors.append(f"必填字段缺失: {req} → 已标记C3")

    # 检查字段类型
    props = schema.get("properties", {})
    for key, prop in props.items():
        if key in result and "type" in prop:
            val = result[key]
            expected = prop["type"]
            if expected == "array" and not isinstance(val, list):
                warnings.append(f"字段类型异常: {key} 期望array, 实际 {type(val).__name__}")
            elif expected == "object" and not isinstance(val, dict):
                warnings.append(f"字段类型异常: {key} 期望object, 实际 {type(val).__name__}")
            elif expected == "string" and not isinstance(val, str):
                warnings.append(f"字段类型异常: {key} 期望string, 实际 {type(val).__name__}")
            elif expected == "integer" and not isinstance(val, (int, float)):
                warnings.append(f"字段类型异常: {key} 期望integer, 实际 {type(val).__name__}")

    # 统计置信度（v1.2 适配：实际输出为 texts/paragraphs 形态，兼容旧 pages/entities）
    entity_list = result.get("texts", []) or result.get("pages", []) or result.get("entities", [])
    total = len(entity_list)
    c1 = sum(1 for e in entity_list if isinstance(e, dict) and e.get("conf_level") == "C1")
    c2 = sum(1 for e in entity_list if isinstance(e, dict) and e.get("conf_level") == "C2")
    c3 = sum(1 for e in entity_list if isinstance(e, dict) and e.get("conf_level") == "C3")

    c3_ratio = c3 / max(total, 1)

    report = {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "confidence_stats": {
            "total": total,
            "C1": c1,
            "C2": c2,
            "C3": c3,
            "C3_ratio": round(c3_ratio, 3)
        },
        "data_quality": "低" if c3_ratio >= 0.15 else ("中" if c3_ratio >= 0.05 else "高")
    }

    # 将校验报告写入同目录
    report_path = json_path.parent / f"{json_path.stem}_schema_report.json"
    with open(report_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    return report


def auto_verify(result, out_dir, src_name):
    """② 解析后自动验证：Schema校验 + verify_base验证"""
    stem = Path(src_name).stem
    json_path = out_dir / f"{stem}_data.json"

    # ① Schema校验
    print(f"  🔍 执行Schema校验...")
    schema_report = validate_against_schema(result, json_path)
    if schema_report["errors"]:
        print(f"    ❌ {len(schema_report['errors'])} 项字段问题 (已标记L3)")
        for e in schema_report["errors"][:3]:
            print(f"       - {e}")
    print(f"    数据质量: {schema_report['data_quality']}")
    print(f"    置信度: C1={schema_report['confidence_stats']['C1']} "
          f"C2={schema_report['confidence_stats']['C2']} "
          f"C3={schema_report['confidence_stats']['C3']}")

    # ② 尝试调用verify_base
    try:
        verify_base_dir = BASE_DIR / "01a-图纸解析-CAD"
        if verify_base_dir.exists():
            sys.path.insert(0, str(verify_base_dir))
            from verify_base import Verifier, classify_entities
            v = Verifier(project_name=stem)
            # [修复 v2.8] 实体来源：从 texts 转换（含图层分类），旧版取 pages/entities 恒为空导致验证空转
            entities = classify_entities(result.get('texts', []))
            report = v.full_check(
                entities,
                metadata={
                    "pipeline": result.get("pipeline", "unknown"),
                    "source": src_name,
                    "schema_report": schema_report
                }
            )
            ver_path = out_dir / f"{stem}_verification_report.json"
            with open(ver_path, 'w', encoding='utf-8') as f:
                json.dump(report, f, ensure_ascii=False, indent=2, default=str)
            print(f"    ✅ verify_base验证完成: {ver_path.name}")
    except Exception as e:
        print(f"    ⚠️ verify_base验证跳过: {e}")


def save_results(result, out_dir, src_name):
    """保存解析结果：JSON + TXT + 自动验证"""
    stem = Path(src_name).stem

    # JSON 格式
    json_path = out_dir / f"{stem}_data.json"
    with open(json_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"  JSON: {json_path}")

    # TXT 格式（全文文本）
    txt_path = out_dir / f"{stem}_全文.txt"
    with open(txt_path, 'w', encoding='utf-8') as f:
        f.write(f"{'='*60}\n")
        f.write(f"图纸解析报告 — {result.get('project', stem)}\n")
        f.write(f"{'='*60}\n\n")
        f.write(f"来源: {src_name}\n")
        f.write(f"文字: {result['metadata'].get('text_count', 0)} 行\n")
        f.write(f"材料: {len(result.get('materials', []))} 条\n")
        f.write(f"段落: {len(result.get('paragraphs', []))} 段\n")

        # 材料表
        if result.get('materials'):
            f.write(f"\n{'='*60}\n材料做法表\n{'='*60}\n\n")
            for m in result['materials']:
                f.write(f"  {m.get('code','')}  {m.get('name','')}  {m.get('spec','')}  {m.get('location','')}\n")

        # 段落
        if result.get('paragraphs'):
            f.write(f"\n{'='*60}\n设计说明段落\n{'='*60}\n\n")
            for i, p in enumerate(result['paragraphs']):
                if p.strip():
                    f.write(f"[段{i+1}] {p}\n\n")

        # 全文
        f.write(f"\n{'='*60}\n全文\n{'='*60}\n\n")
        for t in result.get('texts', []):
            f.write(t.get('text', '') + '\n')
    print(f"  TXT: {txt_path}")

    # ③ 自动验证（Schema校验 + verify_base）
    auto_verify(result, out_dir, src_name)

    # [v2.10] 标题栏识别（规则模式 + VLM 增强）
    try:
        sys.path.insert(0, os.path.join(BASE_DIR, '01b-图纸解析-PDF', 'scripts'))
        from title_block import extract_title_block, load_vl_config
        # [v2.3] VL 配置统一从 _配置/llm_api.json 读取（不再依赖 01 config.json 的 vl_api）
        vl_cfg = load_vl_config()
        tb = extract_title_block(result.get('texts', []), page=None,
                                 vl_cfg=vl_cfg,
                                 pdf_path=src_name if src_name.lower().endswith('.pdf') else None)
        if tb:
            result['title_block'] = tb
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(result, f, ensure_ascii=False, indent=2)
            shown = {k: v for k, v in tb.items() if k != 'source'}
            print(f"  📋 标题栏: {shown}")
    except Exception as e:
        print(f"  ⚠️ 标题栏识别跳过: {e}")

    return json_path, txt_path


def run_skill_pipeline(json_path, out_dir, force_skills=None):
    """技能管理器入口：自动检测并执行匹配的专业技能"""
    skills_module = os.path.join(os.path.dirname(__file__), '_skills', '__init__.py')
    if not os.path.exists(skills_module):
        print("  ⚠️ 技能管理器未安装，跳过深度解析")
        return
    
    sys.path.insert(0, os.path.dirname(skills_module))
    import importlib.util
    spec = importlib.util.spec_from_file_location("skills_manager", skills_module)
    sm = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sm)
    
    sm.auto_detect_and_run(json_path, out_dir, force_skills)


# ═══════════════════════════════════════════════════════════
# 跨格式降级：按图号/关键词智能匹配对应格式文件（v3.2 新增）
# ═══════════════════════════════════════════════════════════

# 图号正则：专业前缀 + 图纸编号（T01/结施_T01/S01/NT-2/目录01等）
_CODE_PATTERN = re.compile(r'(?:建施|结施|电施|水施|暖通|弱电|人防|通用图)?[_\-]?(?:T|S|NT)[_\-]?\d{1,3}|目录\d{1,3}|[A-Z]{2,4}-\d{1,3}', re.IGNORECASE)

def extract_code(name):
    """从文件名提取图号标识，如 建施_T01 / T02 / S01 / NT-2"""
    m = _CODE_PATTERN.search(name)
    if m:
        return m.group(0)
    return None

def extract_keywords(name):
    """提取文件名中的中文关键词（用于语义兜底匹配），如 结构设计总说明"""
    # 去图号/版次/序号前缀，保留中文核心词
    import re as _re
    s = name
    s = _re.sub(r'通用图[_\d\-]*', '', s)
    s = _re.sub(r'变更-第\d+版[\d.]*KB', '', s)
    s = _re.sub(r'[_\-Vv]\d+[\.\d]*', '', s)
    # 提取 2-10 字的中文连续词
    words = _re.findall(r'[\u4e00-\u9fa5]{2,12}', s)
    # 去掉通用词
    stop = {'建筑', '施工', '设计', '图纸', '说明', '总说明'}
    words = [w for w in words if w not in stop]
    return words

def find_counterpart(src_path, target_exts, max_up=3):
    """查找与源文件对应的另一格式文件（跨格式降级）。
    
    策略（按优先级）：
      1. 精确同名：同目录下 去扩展名完全相等
      2. 图号匹配：同目录 → 上级目录 → 上级的 CAD/PDF 专业子目录（递归），按图号模糊匹配
      3. 语义兜底：按中文关键词包含匹配
    返回匹配到的 Path 或 None
    """
    from pathlib import Path
    src = Path(src_path)
    stem = src.stem
    code = extract_code(src.name)
    keywords = extract_keywords(src.name)

    # 1. 精确同名（同目录）
    for ext in target_exts:
        cand = src.parent / (stem + ext)
        if cand.exists():
            return cand

    # 收集候选目录：同目录 → 上级（含专业子目录，递归2层）
    cand_dirs = [src.parent]
    for i in range(max_up):
        parent = src.parents[i] if len(src.parents) > i else None  # [fix] parents[0]就是父目录
        if parent is None:
            break
        cand_dirs.append(parent)
        for sub in parent.iterdir():
            if sub.is_dir() and any(k in sub.name for k in ('CAD', 'cad', 'PDF', 'pdf', 'dwg', '图纸')):
                cand_dirs.append(sub)
                # 递归进子目录1层（如 CAD/通用图）
                for subsub in sub.iterdir():
                    if subsub.is_dir():
                        cand_dirs.append(subsub)

    # 2. 图号匹配（在候选目录中搜索目标格式文件）
    if code:
        code_norm = code.lower().replace('_', '').replace('-', '')
        for d in cand_dirs:
            for ext in target_exts:
                for f in d.glob('*' + ext):
                    fcode = extract_code(f.name)
                    if fcode:
                        fcode_norm = fcode.lower().replace('_', '').replace('-', '')
                        if fcode_norm == code_norm:
                            return f

    # 3. 语义兜底：关键词包含匹配
    if keywords:
        for d in cand_dirs:
            for ext in target_exts:
                for f in d.glob('*' + ext):
                    fkw = extract_keywords(f.name)
                    if keywords and fkw and (set(keywords) & set(fkw)):
                        return f

    return None


def cmd_dwg(args):
    """解析 DWG/DXF 图纸"""
    src = Path(args.file)
    if not src.exists():
        print(f"文件不存在: {src}")
        return 1

    out_dir = Path(args.out) if args.out else BASE_DIR / "output"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 自动检测工具路径
    tools = get_tool_paths()
    oda_exe = tools["oda"]

    if not oda_exe:
        print("=" * 60)
        print("错误: 未找到 ODA File Converter")
        print(f"配置文件: {CONFIG_FILE}")
        print("请安装 ODA File Converter 或在配置文件中手动设置:")
        print('  { "oda_converter": "C:/路径/ODAFileConverter.exe" }')
        print("下载地址: https://www.opendesign.com/guestfiles/oda_file_converter")
        print("=" * 60)

        # [v3.3] go-cad 降级：ODA 不可用 → 直解 DWG（不依赖 ODA）
        if not getattr(args, 'no_gocad', False):
            try:
                sys.path.insert(0, str(BASE_DIR))
                import gocad_adapter
                _cfg_gocad = _load_config()
                print(f"  [go-cad] ODA 不可用，尝试 go-cad 直接解析...")
                _gocad_result = gocad_adapter.integrate_into_pipeline(
                    str(src), str(out_dir), _cfg_gocad)
                if _gocad_result:
                    json_path, txt_path = save_results(_gocad_result, out_dir, str(src))
                    _tc = _gocad_result.get('metadata', {}).get('text_count', 0)
                    print(f"  [go-cad 降级成功] 文字: {_tc} 行")
                    # 技能管理器
                    if not (hasattr(args, 'no_skill') and args.no_skill):
                        run_skill_pipeline(json_path, out_dir)
                    return 0
                else:
                    print(f"  [go-cad] 直解失败，继续尝试 PDF 降级")
            except Exception as e:
                print(f"  [go-cad] 降级异常: {e}")

        # [v3.2] 跨格式降级：CAD 工具不可用 → 尝试同名 PDF
        if not getattr(args, 'no_fallback', False):
            counterpart = find_counterpart(str(src), ['.pdf'])
            if counterpart:
                print(f"  ⚠️ CAD 工具不可用，尝试降级 PDF 解析: {counterpart.name}")
                try:
                    pdf_args = argparse.Namespace(file=str(counterpart), out=str(out_dir),
                                                  mode=getattr(args, 'pdf_mode', 'dl'), pages=3,
                                                  no_skill=getattr(args, 'no_skill', False),
                                                  no_fallback=True)
                    return cmd_pdf(pdf_args)
                except Exception as e:
                    print(f"  ⚠️ PDF 降级异常: {e}")
        return 1

    sp(f"  ODA: {oda_exe}")

    # === [v2.1] 自动炸开所有块（天正自定义实体等）===
    # [修复 v2.2] 炸块改为 config 可配置 + 超时缩短 + 失败静默，不拖垮解析
    import subprocess, shutil
    acad_exe = tools.get("acad")
    _cfg = _load_config()
    explode_enabled = bool(_cfg.get("explode_blocks", True)) and bool(_cfg.get("autocad_console"))
    if acad_exe and explode_enabled:
        try:
            explode_lsp = Path(tempfile.gettempdir()) / "_explode_all.lsp"
            with open(explode_lsp, "w", encoding="utf-8") as f:
                f.write('(defun c:explode-all (/)' + "\n")
                f.write('  (setq ss (ssget "X" \'((0 . "INSERT"))))' + "\n")
                f.write('  (if ss (progn' + "\n")
                f.write('    (command "_.EXPLODE" ss "")' + "\n")
                f.write('    (princ (strcat "\\n已炸开" (itoa (sslength ss)) "个块"))' + "\n")
                f.write('  ) (princ "\\n无块需炸开"))' + "\n")
                f.write('  (command "_QSAVE")' + "\n")
                f.write('  (princ)' + "\n")
                f.write(')' + "\n")
                f.write('(c:explode-all)' + "\n")
            explode_scr = Path(tempfile.gettempdir()) / "_explode.scr"
            lisp_path = str(explode_lsp).replace("\\", "/")
            with open(explode_scr, "w", encoding="utf-8") as f:
                f.write(f'(load "{lisp_path}")' + "\n")
            subprocess.run([acad_exe, "/i", str(src), "/b", str(explode_scr)],
                           capture_output=True, timeout=8)
            sp("  自动炸开块完成")
        except Exception as e:
            # 失败不中断解析：非致命步骤，仅提示
            sp(f"  炸开块跳过(非致命): {type(e).__name__}: {e}")
    else:
        sp("  跳过炸开块步骤（未配置 AutoCAD 或已禁用）")

    # 转换 DWG → DXF
    # === 🔧 BUG FIX: ODA缓存问题 ===
    # 问题：_temp目录不清空 + ODA的覆盖参数为"0"（不覆盖）
    #      → 第二个DWG开始全用同一个缓存DXF
    # 修复：清空_temp目录 + 覆盖参数改为"1"
    temp_dir = out_dir / "_temp"
    if temp_dir.exists():
        shutil.rmtree(temp_dir)
    temp_dir.mkdir(parents=True)
    
    print(f"转换: {src.name} → DXF...")
    subprocess.run([oda_exe, str(src.parent), str(temp_dir), "ACAD2013", "DXF", "0", "1"],
                   capture_output=True, timeout=120)

    dxf_files = list(temp_dir.glob("*.dxf"))
    if not dxf_files:
        print("转换失败")
        # [v3.2] 跨格式降级：DXF 转换失败 → 尝试同名 PDF
        if not getattr(args, 'no_fallback', False):
            counterpart = find_counterpart(str(src), ['.pdf'])
            if counterpart:
                print(f"  ⚠️ DXF 转换失败，尝试降级 PDF 解析: {counterpart.name}")
                try:
                    pdf_args = argparse.Namespace(file=str(counterpart), out=str(out_dir),
                                                  mode=getattr(args, 'pdf_mode', 'dl'), pages=3,
                                                  no_skill=getattr(args, 'no_skill', False),
                                                  no_fallback=True)
                    return cmd_pdf(pdf_args)
                except Exception as e:
                    print(f"  ⚠️ PDF 降级异常: {e}")
        return 1

    # === 🔧 BUG FIX: 匹配对应的DXF文件 ===
    # ODA输入是目录，会转换目录下所有DWG
    # 需要按源文件名匹配对应的DXF，不能取第一个
    src_stem = src.stem  # 源文件名（不含扩展名）
    matched_dxf = None
    for dxf in dxf_files:
        if dxf.stem == src_stem or dxf.stem.startswith(src_stem):
            matched_dxf = dxf
            break
    if not matched_dxf:
        # 保底：取同目录下同名或按修改时间最新
        dxf_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        matched_dxf = dxf_files[0]
    
    # 清理其他DXF文件（避免累积）
    for dxf in dxf_files:
        if dxf != matched_dxf:
            try: dxf.unlink()
            except: pass

    # 提取文字
    sys.path.insert(0, str(BASE_DIR))
    import ezdxf
    from cad_tool import extract_texts_from_dxf, merge_paragraphs, paragraphs_to_text, build_standard_result

    doc = ezdxf.readfile(str(matched_dxf))
    msp = doc.modelspace()
    texts = extract_texts_from_dxf(msp)

    # [v3.3] go-cad 码页补充：用 go-cad 提取文本与 ezdxf 结果取并集
    # （go-cad 对非默认码页文本提取更完整，ezdxf 有时漏掉）
    _gocad_merged = False
    if not getattr(args, 'no_gocad', False):
        try:
            import gocad_adapter
            _cfg_gc = _load_config()
            _cpage = gocad_adapter.extract_cpage_texts(str(src), _cfg_gc)
            if _cpage:
                # [2026-10-24 修复] go-cad 的 texts_detail.csv 「图层」列输出的是
                # DXF 图层句柄的十进制值（如 663 = 0x297 = "AD04+01$0$PUB_TEXT"），
                # 不是图层名。直接合并会让下游所有“按图层分类”的逻辑失效
                # （实测 texts 中 OTHER 高达 75%，图框层 TK 也被当成正文）。
                # 此处用 ezdxf 已加载的图层表把句柄还原为图层名。
                _hmap = {}
                try:
                    for _lyr in doc.layers:
                        try:
                            _hmap[int(_lyr.dxf.handle, 16)] = _lyr.dxf.name
                        except (ValueError, TypeError):
                            continue
                except Exception:
                    pass
                _fixed = 0
                if _hmap:
                    for _t in _cpage:
                        _L = _t.get('layer')
                        if _L is not None and str(_L).strip().isdigit():
                            _name = _hmap.get(int(str(_L).strip()))
                            if _name:
                                _t['layer'] = _name
                                _fixed += 1
                from pipeline_upgrade import merge_gocad_texts
                texts = merge_gocad_texts(texts, _cpage)
                _gocad_merged = True
                print(f"  [go-cad] 码页文本补充: +{len(_cpage)} 条（合并后共 {len(texts)} 条），图层句柄还原 {_fixed} 条")
        except Exception as e:
            print(f"  [go-cad] 码页补充跳过: {e}")

    paras_list = merge_paragraphs(texts, max_gap_ratio=0.5)
    paragraphs = paragraphs_to_text(paras_list)
    result = build_standard_result(src.stem, str(dxf_files[0]), msp, texts, paragraphs)
    if _gocad_merged:
        result['metadata']['gocad_merged'] = True
        result['metadata']['gocad_extra_texts'] = len(texts) - result.get('metadata', {}).get('text_count', len(texts))

    # 保存
    json_path, txt_path = save_results(result, out_dir, str(src))
    text_count = result.get('metadata', {}).get('text_count', 0)
    print(f"  文字: {text_count} 行")
    
    # [v3.2] CAD 提取文字过少 → 尝试同名 PDF 补充
    if text_count < 20 and not getattr(args, 'no_fallback', False):
        counterpart = find_counterpart(str(src), ['.pdf'])
        if counterpart:
            print(f"  ⚠️ CAD 提取文字过少({text_count}条)，尝试降级 PDF 解析: {counterpart.name}")
            try:
                pdf_args = argparse.Namespace(file=str(counterpart), out=str(out_dir),
                                              mode=getattr(args, 'pdf_mode', 'dl'), pages=3,
                                              no_skill=getattr(args, 'no_skill', False),
                                              no_fallback=True)
                return cmd_pdf(pdf_args)
            except Exception as e:
                print(f"  ⚠️ PDF 降级异常: {e}")
    
    # === 技能管理器（插件式深度解析）===
    if hasattr(args, 'no_skill') and args.no_skill:
        pass  # 用户显式禁用技能
    elif hasattr(args, 'skill') and args.skill:
        run_skill_pipeline(json_path, out_dir, force_skills=[args.skill])
    elif hasattr(args, 'auto_skill') and args.auto_skill:
        run_skill_pipeline(json_path, out_dir)
    # 默认行为：自动识别（auto_skill default=True）
    
    return 0


def cmd_pdf(args):
    """解析 PDF 图纸"""
    src = Path(args.file)
    if not src.exists():
        print(f"文件不存在: {src}")
        return 1

    out_dir = Path(args.out) if args.out else BASE_DIR / "output"
    out_dir.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(BASE_DIR))
    from pdf_tool import parse_pdf

    result = parse_pdf(str(src), src.stem, max_pages=args.pages or 3, ocr_mode=args.mode or 'fast')
    text_count = result.get('metadata', {}).get('text_count', 0) if result else 0
    pdf_ok = result is not None and text_count >= 20

    # [v3.2] 跨格式降级：PDF 解析失败/文字过少 → 自动找同名 CAD
    if not pdf_ok and not getattr(args, 'no_fallback', False):
        counterpart = find_counterpart(str(src), ['.dwg', '.dxf'])
        if counterpart:
            print(f"\n  ⚠️ PDF 解析不理想（文字{text_count}条），尝试降级 CAD 解析: {counterpart.name}")
            try:
                # 复用 cmd_dwg 逻辑（构造对应参数）
                dwg_args = argparse.Namespace(
                    file=str(counterpart), out=str(out_dir),
                    skill=getattr(args, 'skill', None),
                    auto_skill=getattr(args, 'auto_skill', True),
                    no_skill=getattr(args, 'no_skill', False),
                    no_fallback=True,  # 防递归
                )
                code = cmd_dwg(dwg_args)
                if code == 0:
                    # 追加降级说明到解析报告
                    note_path = out_dir / f"{src.stem}_降级说明.txt"
                    with open(note_path, 'w', encoding='utf-8') as nf:
                        nf.write(f"PDF解析不理想(文字{text_count}条)，已降级 CAD 解析: {counterpart.name}\n")
                    print(f"  ✅ 已降级 CAD 解析完成: {counterpart.name}")
                    return 0
                print(f"  ⚠️ CAD 降级解析也失败({code})，保持 PDF 结果")
            except Exception as e:
                print(f"  ⚠️ CAD 降级异常: {e}，保持 PDF 结果")

    if result is None:
        print("解析失败")
        return 1

    json_path, txt_path = save_results(result, out_dir, str(src))
    print(f"  文字: {text_count} 行")
    
    # === 技能管理器 ===
    if not (hasattr(args, 'no_skill') and args.no_skill):
        if text_count > 0:
            run_skill_pipeline(json_path, out_dir)
    
    return 0


def cmd_gui(args):
    """启动简易图形界面"""
    import tkinter as tk
    from tkinter import filedialog, ttk, messagebox

    root = tk.Tk()
    root.title("图纸解析工具箱")
    root.geometry("600x400")

    tk.Label(root, text="图纸解析工具箱 v1.0", font=("微软雅黑", 16)).pack(pady=20)

    tk.Button(root, text="选择 DWG/DXF 图纸", command=lambda: browse_and_parse('dwg'),
              width=30, height=2).pack(pady=5)
    tk.Button(root, text="选择 PDF 图纸", command=lambda: browse_and_parse('pdf'),
              width=30, height=2).pack(pady=5)

    status = tk.StringVar(value="就绪")
    tk.Label(root, textvariable=status).pack(pady=10)

    def browse_and_parse(file_type):
        ext = "*.dwg *.dxf" if file_type == 'dwg' else "*.pdf"
        path = filedialog.askopenfilename(filetypes=[(f"{file_type.upper()}文件", ext)])
        if not path:
            return
        status.set(f"解析中: {os.path.basename(path)}...")
        root.update()

        out_dir = filedialog.askdirectory(title="选择输出目录")
        if not out_dir:
            out_dir = str(Path.home() / "Desktop" / "图纸解析输出")

        try:
            if file_type == 'dwg':
                code = cmd_dwg(argparse.Namespace(file=path, out=out_dir))
            else:
                code = cmd_pdf(argparse.Namespace(file=path, out=out_dir, mode='fast', pages=3))
            if code == 0:
                status.set(f"完成: {os.path.basename(path)}")
                messagebox.showinfo("完成", f"解析完成，输出到 {out_dir}")
            else:
                status.set("解析失败")
        except Exception as e:
            status.set(f"错误: {e}")
            messagebox.showerror("错误", str(e))

    root.mainloop()


def cmd_gocad(args):
    """[v3.3] go-cad 直接解析 DWG（不依赖 ODA）"""
    src = Path(args.file)
    if not src.exists():
        print(f"文件不存在: {src}")
        return 1

    out_dir = Path(args.out) if args.out else BASE_DIR / "output" / src.stem
    out_dir.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(BASE_DIR))
    import gocad_adapter
    cfg = _load_config()

    print(f"  [go-cad] 直接解析 DWG: {src.name}")
    result = gocad_adapter.integrate_into_pipeline(str(src), str(out_dir), cfg)
    if result is None:
        print("  [go-cad] 解析失败")
        return 1

    json_path, txt_path = save_results(result, out_dir, str(src))
    print(f"  文字: {result.get('metadata', {}).get('text_count', 0)} 行")

    if not (hasattr(args, 'no_skill') and args.no_skill):
        run_skill_pipeline(json_path, out_dir)

    return 0


def cmd_split(args):
    """[v3.3] 智能拆图（自动识别图框，输出各张子图 PNG）"""
    src = Path(args.file)
    if not src.exists():
        print(f"文件不存在: {src}")
        return 1

    out_dir = Path(args.out) if args.out else BASE_DIR / "output" / f"{src.stem}_split"
    out_dir.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(BASE_DIR))
    import gocad_adapter
    cfg = _load_config()

    print(f"  [go-cad] 智能拆图: {src.name}")
    result = gocad_adapter.smart_split(str(src), str(out_dir), cfg)
    if result is None:
        print("  [go-cad] 拆图失败")
        return 1

    print(f"  子图: {len(result.get('sheets', []))} 张")
    print(f"  整图全览: {result.get('full_png', '')}")
    print(f"  SVG:      {result.get('svg', '')}")
    print(f"  输出目录: {out_dir}")

    # 写入 JSON 汇总供下游消费
    summary_path = out_dir / f"{src.stem}_split_summary.json"
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(f"  汇总: {summary_path}")

    return 0


def cmd_render(args):
    """[v3.3] go-cad 内置渲染（免 matplotlib，整图 PNG + SVG）"""
    src = Path(args.file)
    if not src.exists():
        print(f"文件不存在: {src}")
        return 1

    out_dir = Path(args.out) if args.out else BASE_DIR / "output" / f"{src.stem}_render"
    out_dir.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(BASE_DIR))
    import gocad_adapter
    cfg = _load_config()

    print(f"  [go-cad] 渲染: {src.name}")
    result = gocad_adapter.render_visual(str(src), str(out_dir), cfg)
    if result is None:
        print("  [go-cad] 渲染失败")
        return 1

    print(f"  整图 PNG: {result.get('full_png', '')}")
    print(f"  SVG:      {result.get('svg', '')}")
    return 0


def cmd_spatial(args):
    """[v3.3] 图纸空间理解：YOLO 门窗墙检测 + 自动净距计算"""
    src = Path(args.file)
    if not src.exists():
        print(f"文件不存在: {src}")
        return 1

    out_dir = Path(args.out) if args.out else BASE_DIR / "output" / f"{src.stem}_spatial"
    out_dir.mkdir(parents=True, exist_ok=True)

    sys.path.insert(0, str(BASE_DIR))
    import spatial_engine
    cfg = _load_config()
    cfg["yolo_conf"] = args.conf

    print(f"  [spatial] 空间理解管线: {src.name}")

    # 如果有 DWG，先转 DXF
    dxf = src
    if src.suffix.lower() == '.dwg':
        print(f"  [spatial] DWG 文件，先用 ODA 转 DXF...")
        try:
            oda_exe = _get_tool_paths().get('oda')
            if not oda_exe:
                print("  [spatial] ODA 不可用，无法转 DWG，需要 DXF 输入")
                return 1
            dxf_dir = out_dir / "_temp"
            dxf_dir.mkdir(exist_ok=True)
            dxf = dxf_dir / f"{src.stem}.dxf"
            proc = subprocess.run(
                [oda_exe, "/i", str(src), "/o", str(dxf_dir), "/v", "0", "/s", "1"],
                capture_output=True, timeout=300)
            found = list(dxf_dir.glob(f"{src.stem}.*"))
            if found:
                dxf = found[0]
            else:
                print("  [spatial] ODA 转换失败")
                return 1
        except Exception as e:
            print(f"  [spatial] ODA 转换异常: {e}")
            return 1

    result = spatial_engine.run_spatial_pipeline(str(dxf), None, cfg, out_dir=str(out_dir))

    # 写入 JSON
    json_path = out_dir / f"{src.stem}_spatial.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    n_det = len(result.get("spatial_detections", []))
    n_clr = len(result.get("spatial_clearances", []))
    print(f"  检测: {n_det} 个（{result.get('spatial_metadata', {}).get('class_counts', {})}）")
    print(f"  净距: {n_clr} 条")
    print(f"  JSON: {json_path}")
    return 0


def main():
    parser = argparse.ArgumentParser(description="图纸解析工具箱")
    sub = parser.add_subparsers(dest='command')

    p_dwg = sub.add_parser('dwg', help='解析 DWG/DXF 图纸')
    p_dwg.add_argument('file', help='图纸文件路径')
    p_dwg.add_argument('out', nargs='?', help='输出目录（可选）')
    p_dwg.add_argument('--skill', '-s', type=str,
                       help='手动指定技能包名称（如 structural）')
    p_dwg.add_argument('--auto-skill', '-a', action='store_true', default=True,
                       help='自动识别图纸专业并加载对应技能（默认开启）')
    p_dwg.add_argument('--no-skill', '-n', action='store_true',
                       help='禁用技能包，仅做通用解析')
    p_dwg.add_argument('--no-fallback', action='store_true',
                       help='禁用跨格式降级（CAD解析失败时不自动找同名PDF）')
    p_dwg.add_argument('--no-gocad', action='store_true',
                       help='禁用 go-cad 码页文本补充（v3.3 新增，默认开启）')


    # [v3.3] go-cad 系列子命令
    p_gocad = sub.add_parser('gocad', help='go-cad 直接解析 DWG（不依赖 ODA）')
    p_gocad.add_argument('file', help='DWG/DXF 文件路径')
    p_gocad.add_argument('out', nargs='?', help='输出目录（可选）')
    p_gocad.add_argument('--no-skill', '-n', action='store_true',
                         help='禁用技能包')

    p_split = sub.add_parser('split', help='智能拆图（自动识别图框）')
    p_split.add_argument('file', help='DWG/DXF 文件路径')
    p_split.add_argument('out', nargs='?', help='输出目录（可选）')

    p_render = sub.add_parser('render', help='go-cad 内置渲染（免 matplotlib）')
    p_render.add_argument('file', help='DWG/DXF 文件路径')
    p_render.add_argument('out', nargs='?', help='输出目录（可选）')

    p_spatial = sub.add_parser('spatial', help='图纸空间理解（YOLO 门窗墙 + 自动净距）')
    p_spatial.add_argument('file', help='DWG/DXF 文件路径')
    p_spatial.add_argument('out', nargs='?', help='输出目录（可选）')
    p_spatial.add_argument('--conf', type=float, default=0.25,
                           help='YOLO 置信度阈值（默认 0.25）')


    p_pdf = sub.add_parser('pdf', help='解析 PDF 图纸')
    p_pdf.add_argument('file', help='PDF 文件路径')
    p_pdf.add_argument('out', nargs='?', help='输出目录（可选）')
    p_pdf.add_argument('--mode', default='dl', choices=['fast', 'dl', 'rapid', 'v6'],
                       help='OCR 模式: v6(PP-OCRv6 rapidocr, 最高) / dl(deepdoc onnx+版面) / rapid(RapidOCR-json) / fast(PaddleOCR-json)')
    p_pdf.add_argument('--no-fallback', action='store_true',
                       help='禁用跨格式降级（PDF解析失败时不自动找同名CAD）')
    p_pdf.add_argument('--pages', type=int, default=3, help='最大解析页数')

    p_gui = sub.add_parser('gui', help='启动图形界面')

    # 没有参数时默认启动 GUI
    if len(sys.argv) <= 1:
        return cmd_gui(None)

    args = parser.parse_args()

    if args.command == 'dwg':
        return cmd_dwg(args)
    elif args.command == 'gocad':
        return cmd_gocad(args)
    elif args.command == 'split':
        return cmd_split(args)
    elif args.command == 'render':
        return cmd_render(args)
    elif args.command == 'spatial':
        return cmd_spatial(args)
    elif args.command == 'pdf':
        return cmd_pdf(args)
    elif args.command == 'gui':
        return cmd_gui(args)
    else:
        parser.print_help()
        return 0


if __name__ == '__main__':
    sys.exit(main())
