# 01-图纸解析引擎

所有下游工作的数据起点。CAD/PDF 三管线自动降级，输出结构化 project_data.json。

入口：`main.py`（命令行），`pipeline_dispatcher.py`（调度器）
详见目录内 SKILL.md 和各模块说明。

## 视觉分析扩展（cad_visual.py，2026-08-17 新增）

在结构化解析之外，提供图纸**可视化**能力，供验收核对、会审标注、方案插图使用：

| 能力 | 命令 | 用途 |
|:----|:----|:----|
| 截图 | `cad_visual.py screenshot <dxf> [--block-name/--layer-name/--region] -o out.png` | 按图块/图层/区域/全图渲染 DXF 为图像（PNG/PDF/SVG），图层隔离查看设备分布 |
| 测距 | `cad_visual.py distance <dxf> --entity1/--coord1 --entity2/--coord2` | 按图块名/句柄/坐标计算实体间 2D/3D 距离，净距合规核查 |

```bash
# 按图层截图（只看配电箱，过滤其他层）
python cad_visual.py screenshot 图纸.dxf --layer-name EQUIP-箱柜 -o 箱柜分布.png

# 区域放大（x,y,w,h）
python cad_visual.py screenshot 图纸.dxf --region "100,200,5000,4000" -o 区域.png

# 配电箱间距离（坐标来自 project_data.json 的 texts[].bbox 中心）
python cad_visual.py distance 图纸.dxf --coord1 "188152,147667" --coord2 "215310,132650"
```

**使用注意**：
- 只接受 DXF（DWG 需先经 ODA 转换，main.py dwg 命令已内置转换链）
- 图块名在施工图中常为匿名哈希（$equip$xxxx），按名查图块不可靠时用坐标模式
- 坐标可从解析产物的 `texts[].bbox`（`[x0,y0,x1,y1]` 取中心）获取
- `--region` 带负数坐标时需用引号包裹（PowerShell 会拆参数）

## 日常养护（建人格代管，原角色 A）

- 视觉分析输出异常 → 检查 ezdxf/matplotlib 是否安装
- 截图全黑 → 检查背景色参数 / 是否用了非 DXF 输入
- 测距找不到图块 → 改用坐标模式（bbox 中心）
