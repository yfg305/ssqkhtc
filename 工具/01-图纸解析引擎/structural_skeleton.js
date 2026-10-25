/**
 * structural_skeleton.js — 整楼结构骨架构建器
 * 
 * 将场景图 + 混凝土强度等级 + 配筋信息
 * 整合成完整结构骨架
 * 
 * 用法: node structural_skeleton.js
 */

const fs = require("fs");
const path = require("path");

const PROJECT_DIR = "H:/aiyfg/S2地块1号厂房";
const SG_DIR = PROJECT_DIR + "/_图纸解析/_temp/重新解析";

// ============================================================
// 读取所有输入数据
// ============================================================

// 1. 场景图（用墙柱图的）
const sceneGraph = JSON.parse(fs.readFileSync(SG_DIR + "/1#厂房墙柱定位图及配筋详图_scene_graph.json", "utf-8"));

// 2. 原始图纸数据（提取dimensions中的配筋信息）
const rawData = JSON.parse(fs.readFileSync(SG_DIR + "/1#厂房墙柱定位图及配筋详图_data.json", "utf-8"));

// 3. 混凝土强度等级
const wallColData = JSON.parse(fs.readFileSync(PROJECT_DIR + "/_图纸解析/wall_column_data.json", "utf-8"));

// 4. 事实层
const facts = fs.readFileSync(PROJECT_DIR + "/_事实层/CURRENT_FACTS.md", "utf-8");

// ============================================================
// 提取配筋信息 from dimensions
// ============================================================

// 墙柱配筋表数据
const wallReinfMap = {};  // { "450X450": ["Φ6@450X450", "Φ6@450X450", ...] }

for (const d of rawData.dimensions || []) {
  const dim = d.dimension;
  const text = d.text || "";
  
  // 清理AutoCAD转义符
  const cleanText = text
    .replace(/%%131/g, "Φ")   // 一级钢
    .replace(/%%132/g, "Φ")   // 二级钢
    .replace(/%%130/g, "Φ")   // 其他
    .replace(/%%c/ig, "Φ")
    .replace(/%%d/ig, "°")
    .replace(/%%p/ig, "±")
    .replace(/\uE932/g, "Φ")  // 特殊Unicode钢筋符号
    .replace(/\uE9F5/g, "Φ")  // 另一个钢筋符号
    .replace(//g, "Φ");
  
  if (!wallReinfMap[dim]) wallReinfMap[dim] = [];
  wallReinfMap[dim].push(cleanText);
}

// 去重
const uniqueReinf = {};
for (const [dim, texts] of Object.entries(wallReinfMap)) {
  uniqueReinf[dim] = [...new Set(texts)];
}

// ============================================================
// 构建整楼结构骨架
// ============================================================

// 从场景图中提取构件
const components = sceneGraph.components || [];

// 从混凝土等级表构建楼层映射
const floorGrades = {};
for (const g of wallColData.concrete_grades || []) {
  floorGrades[g.floor] = {
    beam: g.beam,
    column: g.column,
    wall: g.wall,
  };
}

// 按楼层分组的构件
const floorComponents = {};
const allComponentTypes = {};

for (const c of components) {
  allComponentTypes[c.type] = (allComponentTypes[c.type] || 0) + 1;
  
  // 简单分组：低区（B1F~3F）、中区（4F~7F）、高区（8F~屋顶）
  let zone = "未分区";
  if (c.id.match(/^KZ(1[0-9]|20)$/)) zone = "中高区";
  else if (c.id.match(/^KZ(1[0-9])$/)) zone = "中区";
  else zone = "低区";
  
  if (!floorComponents[zone]) floorComponents[zone] = [];
  floorComponents[zone].push(c.id);
}

// 提取配筋间距规格
const reinfSpecs = Object.keys(uniqueReinf).sort();
const reinfDetails = reinfSpecs.map(k => ({ spacing: k, texts: uniqueReinf[k] }));

// ============================================================
// 提取事实层中的关键参数
// ============================================================

const keyFacts = {};
const factLines = facts.split("\n");
for (const line of factLines) {
  const trimmed = line.trim();
  if (trimmed.includes("结构体系") && trimmed.includes("框架")) {
    keyFacts.structureSystem = trimmed.replace(/^[-*\s]+/, "").replace(/\*\*/g, "");
  }
  if (trimmed.includes("抗震设防") || trimmed.includes("7度")) {
    keyFacts.seismicGrade = trimmed.replace(/^[-*\s]+/, "").replace(/\*\*/g, "");
  }
  if (trimmed.includes("设计使用年限")) {
    keyFacts.designLife = trimmed.replace(/^[-*\s]+/, "").replace(/\*\*/g, "");
  }
  if (trimmed.includes("安全等级")) {
    keyFacts.safetyLevel = trimmed.replace(/^[-*\s]+/, "").replace(/\*\*/g, "");
  }
}

// ============================================================
// 输出完整结构骨架
// ============================================================

const skeleton = {
  // === 项目信息 ===
  project: "S2地块1号厂房（三溪科创城生产用房1）",
  schema_version: "1.0-structural-skeleton",
  build_time: new Date().toISOString(),

  // === 结构体系 ===
  structure: {
    system: keyFacts.structureSystem || "框架-剪力墙结构",
    seismic: keyFacts.seismicGrade || "7度抗震设防",
    design_life: keyFacts.designLife || "50年",
    safety_level: keyFacts.safetyLevel || "二级",
  },

  // === 竖向构件（墙柱） ===
  vertical_components: {
    frame_columns: {
      count: components.filter(c => c.type === "frame_column").length,
      list: components.filter(c => c.type === "frame_column").map(c => c.id),
      grade_by_floor: floorGrades,
    },
    restrained_edge_elements: {
      count: components.filter(c => c.type === "restrained_edge").length,
      list: components.filter(c => c.type === "restrained_edge").map(c => c.id),
    },
    constructed_edge_elements: {
      count: components.filter(c => c.type === "constructed_edge").length,
      list: components.filter(c => c.type === "constructed_edge").map(c => c.id),
    },
  },

  // === 楼层面板 ===
  slab_floors: Object.keys(floorGrades).map(floor => ({
    floor,
    concrete_grade: floorGrades[floor],
  })),

  // === 配筋信息（从图纸提取） ===
  reinforcement: {
    wall_column_reinforcement: reinfDetails,
    total_unique_specs: reinfDetails.length,
  },

  // === 拓扑关系 ===
  topology: {
    total_relations: sceneGraph.relations.length,
    // 按组件类型统计连接
    by_type: {
      frame_column_connections: sceneGraph.relations.filter(r => r.subject.startsWith("KZ")).length,
      edge_element_connections: sceneGraph.relations.filter(r => r.subject.startsWith("GBZ") || r.subject.startsWith("YBZ")).length,
    },
    // KZ的连接簇
    kz_clusters: (() => {
      const clusters = {};
      for (const r of sceneGraph.relations) {
        if (r.subject.startsWith("KZ")) {
          if (!clusters[r.subject]) clusters[r.subject] = [];
          clusters[r.subject].push(r.object);
        }
      }
      return Object.fromEntries(
        Object.entries(clusters).map(([k, v]) => [k, [...new Set(v)]])
      );
    })(),
  },

  // === 统计 ===
  statistics: {
    total_components: components.length,
    component_breakdown: allComponentTypes,
    total_relations: sceneGraph.relations.length,
    floor_count: Object.keys(floorGrades).length,
    drawings_count: 8,
    specs_reinforcement: reinfDetails.length,
  },
};

// 写入文件
const outputPath = PROJECT_DIR + "/_图纸解析/结构骨架_S2地块1号厂房.json";
fs.writeFileSync(outputPath, JSON.stringify(skeleton, null, 2), "utf-8");
console.log("✅ 结构骨架输出:", outputPath);
console.log("");

// ============================================================
// 打印人类可读摘要
// ============================================================

console.log("╔══════════════════════════════════════════════════════╗");
console.log("║  S2地块1号厂房 — 整楼结构骨架                        ║");
console.log("╚══════════════════════════════════════════════════════╝");
console.log("");

console.log("【结构体系】");
console.log(`  结构形式: ${skeleton.structure.system}`);
console.log(`  抗震设防: ${skeleton.structure.seismic}`);
console.log(`  设计使用年限: ${skeleton.structure.design_life}`);
console.log(`  安全等级: ${skeleton.structure.safety_level}`);
console.log("");

console.log("【竖向构件】");
console.log(`  框架柱(KZ):       ${skeleton.vertical_components.frame_columns.count}个`);
console.log(`  约束边缘构件(YBZ): ${skeleton.vertical_components.restrained_edge_elements.count}个`);
console.log(`  构造边缘构件(GBZ): ${skeleton.vertical_components.constructed_edge_elements.count}个`);
console.log("");

console.log("【混凝土强度等级（逐层递变）】");
for (const s of skeleton.slab_floors) {
  console.log(`  ${s.floor}: 梁=${s.concrete_grade.beam}, 柱=${s.concrete_grade.column}, 墙=${s.concrete_grade.wall}`);
}
console.log("");

console.log("【拓扑连接】");
console.log(`  总关系数: ${skeleton.topology.total_relations}`);
console.log(`  框架柱间连接: ${skeleton.topology.by_type.frame_column_connections}条`);
console.log(`  边缘构件间连接: ${skeleton.topology.by_type.edge_element_connections}条`);
console.log("");
console.log("  框架柱相邻关系:");
for (const [kz, neighbors] of Object.entries(skeleton.topology.kz_clusters)) {
  console.log(`    ${kz} ↔ ${neighbors.join(", ")}`);
}
console.log("");

console.log("【配筋规格（从图纸提取）】");
for (const r of skeleton.reinforcement.wall_column_reinforcement) {
  console.log(`  ${r.spacing}: ${r.texts.join(", ")}`);
}
console.log("");

console.log("【跨图纸整合统计】");
console.log(`  总构件数: ${skeleton.statistics.total_components}`);
console.log(`  总关系数: ${skeleton.statistics.total_relations}`);
console.log(`  楼层数: ${skeleton.statistics.floor_count}`);
console.log(`  图纸数: ${skeleton.statistics.drawings_count}`);
console.log(`  配筋规格数: ${skeleton.statistics.specs_reinforcement}`);
