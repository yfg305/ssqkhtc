---
name: 01a-图纸解析-CAD
description: CAD 图纸专用解析管线。将 DWG/DXF 图纸解析为结构化数据（文字、段落、材料表、尺寸等），输出 project_data.json。用户明确提及"解析CAD""提取CAD""CAD图纸"时触发。
---

# 01a-图纸解析-CAD — CAD 管线

双管线解析 DWG/DXF 图纸：

| 管线 | 技术栈 | 适用场景 |
|:----|:------|:---------|
| v4（主力） | ODA→DXF→ezdxf | 大多数 DWG/DXF 图纸 |
| v3（备用） | accoreconsole + LISP | ODA 处理不了的旧版图纸 |

## 使用方法

```python
import sys, os
# 自动根据脚本位置查找共享模块，迁移时无需修改
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
import ezdxf
from pipeline_upgrade import *
from scripts.cad_extract import *

dxf = '图纸.dxf'  # 先经 ODA 转换为 DXF
doc = ezdxf.readfile(dxf)
msp = doc.modelspace()
texts = extract_texts_from_dxf(msp)
result = build_standard_result('项目名', dxf, msp, texts, paragraphs)
```

## 接口契约

| 产出 | 路径 | 格式 |
|------|------|:----:|
| 解析数据 | `{项目}/_图纸解析/project_data.json` | JSON |
| 原始提取 | `_raw/*_extract.txt` | TXT |
| 后处理报告 | `_图纸解析/output/v4_*` | MD |
| 验证报告 | `_图纸解析/output/_验证报告/` | MD |
| 视觉截图 | 任意输出路径 | PNG/PDF/SVG |

## 视觉分析扩展（cad_visual.py）

`../cad_visual.py` 提供图纸可视化能力（截图 + 测距），在结构化数据之外补充视觉证据：

- **截图**：按图块/图层/区域/全图渲染 DXF → 验收核对设备分布、会审标注、方案插图
- **测距**：按图块名/句柄/坐标量 2D/3D 距离 → 净距合规核查

```python
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))
import cad_visual

# 按图层截图（只看某专业层）
result = cad_visual.render_screenshot(dxf, 'out.png', layer_name='EQUIP-箱柜')

# 区域放大
result = cad_visual.render_screenshot(dxf, 'out.png', region='x,y,w,h')

# 坐标测距
result = cad_visual.cal_distance(dxf, coord1='x1,y1', coord2='x2,y2')
```

坐标可从 `project_data.json` 的 `texts[].bbox`（取中心）获取。详见 `../README.md`。

## 依赖

- Python 3.8+ / ezdxf 1.4+ / openpyxl
- ODA File Converter 27.1+（免费，opendesign.com）
- AutoCAD 2026（v3 备用管线用，可选）
- matplotlib（cad_visual.py 截图用）

## 日常养护（建人格代管，原角色 A）

建人格负责以下L1日常养护和L2方案切换，不动L3核心代码：
- ODA路径异常 → 更新 config.json 或注册表路径
- ezdxf版本冲突 → pip install ezdxf==1.4.4
- LISP脚本失效 → 检查dwg_extract_v2.lsp和run_v3.bat的路径配置
- v4管线走不通 → 切v3（accoreconsole+LISP），都走不通升级建人格
