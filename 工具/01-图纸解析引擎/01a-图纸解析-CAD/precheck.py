#!/usr/bin/env python3
"""
precheck.py — 提取前预检

在正式调用 accoreconsole / ODA 之前，对 DWG 源文件做快速健康检查。
避免在不可读、版本不兼容、内容为空的文件上浪费提取时间。

用法:
  python precheck.py "<图纸目录>"
  python precheck.py "<图纸目录>" --min-files 5 --min-size-kb 10
"""

import os, sys, re
from pathlib import Path
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


# ════════════════════════════════════════════════════════════════
# 数据类型
# ════════════════════════════════════════════════════════════════

class PrecheckStatus:
    PASS = "✅"
    WARN = "⚠️"
    FAIL = "❌"
    INFO = "ℹ️"


@dataclass
class PrecheckItem:
    status: str      # PrecheckStatus.PASS / WARN / FAIL
    title: str
    detail: str = ""
    suggestion: str = ""


@dataclass
class PrecheckReport:
    dwg_dir: str
    items: List[PrecheckItem] = field(default_factory=list)
    
    @property
    def passed(self) -> bool:
        """是否所有关键项通过（WARN也算通过）"""
        return not any(i.status == PrecheckStatus.FAIL for i in self.items)
    
    def print(self):
        print(f"\n{'='*70}")
        print(f"预检报告: {self.dwg_dir}")
        print(f"{'='*70}")
        for item in self.items:
            print(f"  {item.status} {item.title}")
            if item.detail:
                print(f"    {item.detail}")
            if item.suggestion:
                print(f"    → {item.suggestion}")
        print(f"{'='*70}")
        if self.passed:
            print(f"  {PrecheckStatus.PASS} 预检通过，可以开始提取")
        else:
            print(f"  {PrecheckStatus.FAIL} 预检未通过，请修复后重试")
        print()


# ════════════════════════════════════════════════════════════════
# 预检函数
# ════════════════════════════════════════════════════════════════

# DWG 文件头魔数（用于快速判定是否为真正的 DWG 文件）
DWG_MAGIC = {
    b'AC1006': 'ACAD R10',
    b'AC1009': 'ACAD R11/12',
    b'AC1012': 'ACAD R13',
    b'AC1014': 'ACAD R14',
    b'AC1015': 'ACAD 2000',
    b'AC1018': 'ACAD 2004',
    b'AC1021': 'ACAD 2007',
    b'AC1024': 'ACAD 2010',
    b'AC1027': 'ACAD 2013',
    b'AC1032': 'ACAD 2018',
    b'AC1036': 'ACAD 2021',
    b'AC1038': 'ACAD 2024',
    b'AC1039': 'ACAD 2025',
    b'AC1040': 'ACAD 2026',
}

# 已知对 ODA 兼容性不好的版本（需要 AutoCAD 管线）
ODA_PROBLEMATIC_VERSIONS = ['ACAD R10', 'ACAD R11/12', 'ACAD R13', 'ACAD R14']

# 常见的可疑小文件阈值
MIN_DWG_SIZE_KIB = 5       # 小于 5KB 的 DWG 一般是空文件或模板
MIN_DIR_FILE_COUNT = 1      # 最少应有一个文件


def check_directory_exists(dwg_dir: str) -> PrecheckItem:
    """检查目录是否存在"""
    if not os.path.isdir(dwg_dir):
        return PrecheckItem(PrecheckStatus.FAIL, "目录不存在",
                            f"路径: {dwg_dir}")
    return PrecheckItem(PrecheckStatus.PASS, "目录可访问",
                        f"路径: {dwg_dir}")


def check_file_count(dwg_dir: str, min_files: int) -> PrecheckItem:
    """检查文件数量"""
    dwg_files = [f for f in os.listdir(dwg_dir)
                 if f.lower().endswith('.dwg') and os.path.isfile(os.path.join(dwg_dir, f))]
    # 也检查 DXF
    dxf_files = [f for f in os.listdir(dwg_dir)
                 if f.lower().endswith('.dxf') and os.path.isfile(os.path.join(dwg_dir, f))]
    all_cad = dwg_files + dxf_files
    
    if not all_cad:
        return PrecheckItem(PrecheckStatus.FAIL, "未找到 DWG/DXF 文件",
                            f"目录 '{dwg_dir}' 中没有 .dwg 或 .dxf 文件",
                            "确认图纸目录是否正确，或检查文件扩展名")
    
    detail = f"找到 {len(dwg_files)} 个 DWG"
    if dxf_files:
        detail += f" + {len(dxf_files)} 个 DXF"
    
    if len(all_cad) < min_files:
        return PrecheckItem(PrecheckStatus.WARN, "CAD 文件数量偏少",
                            f"{detail}，期望至少 {min_files} 个",
                            "确认提取范围是否完整，或调整 --min-files 参数")
    
    return PrecheckItem(PrecheckStatus.PASS, "文件数量正常",
                        f"{detail}")


def check_dwg_sizes(dwg_dir: str, min_size_kib: int) -> PrecheckItem:
    """检查 DWG 文件大小是否合理"""
    dwg_files = [f for f in os.listdir(dwg_dir)
                 if f.lower().endswith('.dwg') and os.path.isfile(os.path.join(dwg_dir, f))]
    
    if not dwg_files:
        return PrecheckItem(PrecheckStatus.INFO, "无 DWG 文件，跳过大小检查",
                            "使用 DXF 文件时无需检查")
    
    small_files = []
    for fname in dwg_files:
        fpath = os.path.join(dwg_dir, fname)
        size_kb = os.path.getsize(fpath) / 1024
        if size_kb < min_size_kb:
            small_files.append((fname, size_kb))
    
    if small_files:
        evidence = "; ".join(f"{name}({size:.0f}KB)" for name, size in small_files[:5])
        if len(small_files) > 5:
            evidence += f" 等{len(small_files)}个"
        return PrecheckItem(PrecheckStatus.WARN, f"发现 {len(small_files)} 个疑似空文件",
                            f"小于 {min_size_kb}KB: {evidence}",
                            "这些 DWG 可能是空白文件、模板或损坏文件，建议在 AutoCAD 中打开确认")
    
    return PrecheckItem(PrecheckStatus.PASS, "DWG 文件大小正常",
                        f"共 {len(dwg_files)} 个文件均大于 {min_size_kb}KB")


def check_dwg_versions(dwg_dir: str) -> PrecheckItem:
    """检查 DWG 版本兼容性"""
    dwg_files = [f for f in os.listdir(dwg_dir)
                 if f.lower().endswith('.dwg') and os.path.isfile(os.path.join(dwg_dir, f))]
    
    if not dwg_files:
        return PrecheckItem(PrecheckStatus.INFO, "无 DWG 文件，跳过版本检查")
    
    version_counts = {}
    unknown = 0
    problematic = []
    
    for fname in dwg_files:
        fpath = os.path.join(dwg_dir, fname)
        try:
            with open(fpath, 'rb') as f:
                header = f.read(100)
            ver_str = header[6:12].decode('ascii', errors='ignore')
            version = DWG_MAGIC.get(ver_str.encode(), f"未知({ver_str})")
            version_counts[version] = version_counts.get(version, 0) + 1
            
            # 对 AutoCAD 要求 HEADER 版本低于 R2000 的情况做标记
            if version in ODA_PROBLEMATIC_VERSIONS:
                problematic.append(fname)
        except Exception:
            unknown += 1
    
    detail_parts = [f"{v}: {c}个" for v, c in sorted(version_counts.items())]
    detail = " | ".join(detail_parts)
    
    if unknown > 0:
        detail += f" | 无法读取: {unknown}个"
    
    if problematic:
        return PrecheckItem(PrecheckStatus.WARN, f"发现 {len(problematic)} 个低版本 DWG",
                            f"版本低于 R2000，可能无法被 ODA 正确读取: {problematic[:3]}",
                            "建议使用 AutoCAD 管线(v3)处理这些文件，或升级保存为较新版本")
    
    # 检查是否包含高版本文件
    high_versions = [v for v in version_counts.keys() if '2021' in str(v) or '2024' in str(v) or '2025' in str(v) or '2026' in str(v)]
    note = ""
    if high_versions and not any('2018' in str(v) or '2013' in str(v) or '2010' in str(v) or '2007' in str(v) or '2004' in str(v) or '2000' in str(v) for v in version_counts.keys()):
        note = "（如使用管线B v4，ODA 默认输出 ACAD2018 格式）"
    
    return PrecheckItem(PrecheckStatus.PASS, "DWG 版本兼容性检查通过",
                        f"{detail}{note}")


# ════════════════════════════════════════════════════════════════
# 新增预检：加密/损坏检测 + 外部参照检测
# ════════════════════════════════════════════════════════════════

def check_dwg_integrity(dwg_dir: str) -> PrecheckItem:
    """检查 DWG 文件是否加密、损坏或含外部参照"""
    dwg_files = [f for f in os.listdir(dwg_dir)
                  if f.lower().endswith('.dwg') and os.path.isfile(os.path.join(dwg_dir, f))]
    if not dwg_files:
        return PrecheckItem(PrecheckStatus.INFO, "无 DWG 文件，跳过完整性检查")
    
    encrypted = []
    damaged = []
    has_xref = []
    
    for fname in dwg_files:
        fpath = os.path.join(dwg_dir, fname)
        try:
            with open(fpath, 'rb') as f:
                header = f.read(20)
            # DWG 魔数：第6-11字节应为 ACXXXX 格式
            magic = header[6:12]
            if not magic or not (magic[0:2] == b'AC'):
                damaged.append(fname)
                continue
            # 检测加密标志：第20字节附近有特定加密标记
            # 常见加密DWAG文件的头部字节特征与非加密文件不同
            if len(header) >= 14 and header[13] in (0x46, 0x47):
                encrypted.append(fname)
        except Exception:
            damaged.append(fname)
    
    
    evidence = []
    
    if damaged:
        evidence.append(f"疑似损坏或格式异常: {', '.join(damaged[:5])}")
    
    if encrypted:
        evidence.append(f"可能加密: {', '.join(encrypted[:5])}")
    
    if not evidence:
        return PrecheckItem(PrecheckStatus.PASS, "DWG 完整性检查通过",
                            f"{len(dwg_files)} 个文件均正常")
    
    return PrecheckItem(PrecheckStatus.WARN, f"发现 {len(encrypted)+len(damaged)} 个异常 DWG",
                        " | ".join(evidence),
                        "加密文件需解密后处理；损坏文件需重新导出或修复")


def check_xref(dwg_dir: str) -> PrecheckItem:
    """检查 DWG 文件是否包含外部参照（Xref）"""
    import struct
    dwg_files = [f for f in os.listdir(dwg_dir)
                  if f.lower().endswith('.dwg') and os.path.isfile(os.path.join(dwg_dir, f))]
    if not dwg_files:
        return PrecheckItem(PrecheckStatus.INFO, "无 DWG 文件，跳过外部参照检查")
    
    xref_files = []
    for fname in dwg_files[:20]:  # 只检查前20个，避免耗时过长
        fpath = os.path.join(dwg_dir, fname)
        try:
            with open(fpath, 'rb') as f:
                content = f.read(4096)
            # 在文件头搜索 Xref 关键字(ASCII)
            if b'Xref' in content or b'EXTERNALREF' in content or b'xref' in content:
                xref_files.append(fname)
        except:
            pass
    
    if xref_files:
        return PrecheckItem(PrecheckStatus.INFO, f"发现 {len(xref_files)} 个文件含外部参照",
                            f"含Xref: {', '.join(xref_files[:5])}",
                            "外部参照文件需一并提供，否则解析可能不完整。建议在AutoCAD中绑定(BIND)后重新导出")
    
    return PrecheckItem(PrecheckStatus.PASS, "外部参照检查通过",
                        "未检测到外部参照")


def check_filename_convention(dwg_dir: str) -> PrecheckItem:
    """检查文件名是否规范（含中文或专业代号）"""
    dwg_files = [f for f in os.listdir(dwg_dir)
                 if f.lower().endswith('.dwg') and os.path.isfile(os.path.join(dwg_dir, f))]
    
    if not dwg_files:
        return PrecheckItem(PrecheckStatus.INFO, "无 DWG 文件，跳过文件名检查")
    
    # 检查常见的专业代号前缀
    discipline_patterns = {
        '建施': '建筑',
        '结施': '结构', 
        '电施': '电气',
        '水施': '给排水',
        '暖施': '暖通',
        '装修': '装修',
        '装施': '装修',
        '总施': '总图',
    }
    
    unnamed = []
    disciplines = set()
    
    for fname in dwg_files:
        name_no_ext = os.path.splitext(fname)[0]
        found = False
        for prefix, disc in discipline_patterns.items():
            if prefix in name_no_ext:
                disciplines.add(disc)
                found = True
                break
        if not found and not re.match(r'^\d', name_no_ext):
            unnamed.append(fname)
    
    if unnamed:
        sample = unnamed[:5]
        return PrecheckItem(PrecheckStatus.INFO, f"有 {len(unnamed)} 个文件无专业前缀",
                            f"示例: {sample}",
                            "不影响提取，但建议文件命名统一为'专业-图纸名.dwg'格式")
    
    detail = f"涵盖专业: {', '.join(sorted(disciplines))}" if disciplines else ""
    return PrecheckItem(PrecheckStatus.PASS, "文件名规范", detail)


def check_output_directory(out_dir: Optional[str]) -> PrecheckItem:
    """检查输出目录是否可写"""
    if not out_dir:
        return PrecheckItem(PrecheckStatus.INFO, "未指定输出目录，跳过检查")
    
    try:
        os.makedirs(out_dir, exist_ok=True)
        test_file = os.path.join(out_dir, '.precheck_write_test')
        with open(test_file, 'w') as f:
            f.write('ok')
        os.remove(test_file)
        return PrecheckItem(PrecheckStatus.PASS, "输出目录可写", f"路径: {out_dir}")
    except Exception as e:
        return PrecheckItem(PrecheckStatus.FAIL, "输出目录不可写",
                            f"路径: {out_dir}",
                            f"请检查权限或磁盘空间: {e}")


# ════════════════════════════════════════════════════════════════
# 主入口
# ════════════════════════════════════════════════════════════════

def precheck(dwg_dir: str, min_files: int = 1, min_size_kb: int = 10,
             out_dir: Optional[str] = None) -> PrecheckReport:
    """执行所有预检项"""
    report = PrecheckReport(dwg_dir=dwg_dir)
    
    report.items.append(check_directory_exists(dwg_dir))
    if not os.path.isdir(dwg_dir):
        return report  # 目录不存在则不继续检查
    
    report.items.append(check_file_count(dwg_dir, min_files))
    report.items.append(check_dwg_sizes(dwg_dir, min_size_kb))
    report.items.append(check_dwg_versions(dwg_dir))
    report.items.append(check_dwg_integrity(dwg_dir))   # 新增：加密/损坏检测
    report.items.append(check_xref(dwg_dir))             # 新增：外部参照检测
    report.items.append(check_filename_convention(dwg_dir))
    
    if out_dir:
        report.items.append(check_output_directory(out_dir))
    
    return report


def export_report(report, out_path):
    """将预检报告导出为 MD 文件"""
    from datetime import datetime
    lines = [f"# 预检报告\n"]
    lines.append(f"> 扫描目录：{report.dwg_dir}\n")
    lines.append(f"> 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
    lines.append(f"共 {len(report.items)} 项检查\n\n")
    for item in report.items:
        icon = "✅" if item.passed else ("❌" if item.status == PrecheckStatus.FAIL else "⚠️")
        lines.append(f"{icon} **{item.title}**\n")
        if item.detail:
            lines.append(f"   {item.detail}\n")
        if item.suggestion:
            lines.append(f"   → {item.suggestion}\n")
        lines.append("\n")
    lines.append(f"**结论**：{'✅ 预检通过' if report.passed else '❌ 预检未通过'}\n")
    with open(out_path, 'w', encoding='utf-8') as f:
        f.writelines(lines)
    print(f"  预检报告已导出: {out_path}")


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="图纸提取预检工具")
    parser.add_argument("dwg_dir", help="DWG 图纸目录路径")
    parser.add_argument("--min-files", type=int, default=1,
                        help="期望的最少文件数量 (默认: 1)")
    parser.add_argument("--min-size-kb", type=int, default=10,
                        help="DWG 文件最小合理大小 KB (默认: 10)")
    parser.add_argument("--out-dir", default=None,
                        help="输出目录（可选，检查是否可写）")
    parser.add_argument("--quiet", action="store_true",
                        help="安静模式（仅输出关键行）")
    parser.add_argument("--out-report", metavar="输出路径",
                        help="导出预检报告为MD文件")
    
    args = parser.parse_args()
    
    report = precheck(args.dwg_dir, args.min_files, args.min_size_kb, args.out_dir)
    
    if args.out_report:
        export_report(report, args.out_report)
    if not args.quiet:
        report.print()
    
    # 返回码：0=通过，1=失败
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
