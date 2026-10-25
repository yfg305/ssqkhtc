#!/usr/bin/env node
/**
 * scene_graph_builder.js — 建筑专业场景图构建器
 * 
 * 从建筑图纸_data.json中提取建筑构件（房间/门窗/楼梯/电梯等），
 * 输出建筑场景图。
 * 
 * 用法: node scene_graph_builder.js <输入JSON路径> [输出路径]
 */

const fs = require("fs");
const path = require("path");

// ============================================================
// 建筑构件识别规则
// ============================================================

// 房间类型识别
const ROOM_PATTERNS = [
  { pattern: /消防电梯|疏散|前室/, type: "fire_evacuation", label: "消防疏散区" },
  { pattern: /配电房|配电|电井|强弱电/, type: "electrical_room", label: "配电间" },
  { pattern: /电梯|梯厅/, type: "elevator", label: "电梯" },
  { pattern: /楼梯|梯间|疏散梯/, type: "staircase", label: "楼梯间" },
  { pattern: /卫生间|厕所|洗手间|盥洗/, type: "restroom", label: "卫生间" },
  { pattern: /厨房|备餐/, type: "kitchen", label: "厨房" },
  { pattern: /客厅|起居/, type: "living_room", label: "客厅" },
  { pattern: /卧室|寝/, type: "bedroom", label: "卧室" },
  { pattern: /阳台|露台/, type: "balcony", label: "阳台" },
  { pattern: /走道|走廊|过道/, type: "corridor", label: "走道" },
  { pattern: /门厅|大堂|入口/, type: "lobby", label: "门厅" },
  { pattern: /办公室|会议室|资料/, type: "office", label: "办公" },
  { pattern: /仓库|库房|储藏/, type: "storage", label: "储藏" },
  { pattern: /机房|空调|设备/, type: "equipment_room", label: "设备间" },
  { pattern: /庭院|花园|架空/, type: "courtyard", label: "庭院" },
  { pattern: /管道|管井|水井/, type: "pipe_shaft", label: "管井" },
  { pattern: /弱电间|强电间/, type: "electrical_shaft", label: "电井" },
];

// 门窗编号识别
const DOOR_PATTERNS = [
  /^M(\d{3,4})$/i,       // M1021 → 门
  /^FM(\w+)/i,            // FM甲/乙/丙 → 防火门
  /^TLM(\d+)/i,           // TLM1824 → 推拉门
  /^H(M|LM)(\d+)/i,       // HM/HLM → 户门
  /^J(M|LM)(\d+)/i,       // JM → 卷帘门
];

const WINDOW_PATTERNS = [
  /^C(\d{3,4})$/i,        // C1815 → 窗
  /^LC(\d+)/i,             // LC1824 → 落地窗
  /^MLC(\d+)/i,            // MLC → 门联窗
  /^TC(\d+)/i,             // TC → 凸窗
  /^BYC(\d+)/i,            // BYC → 百叶窗
];

// 楼层/分区名称识别
const FLOOR_PATTERNS = [
  /^(\d+)层平面图$/,
  /^(屋面|屋顶|地下|夹层|架空)层/,
];

// ============================================================
// 工具函数
// ============================================================

function bboxDistance(b1, b2) {
  const cx1 = (b1[0] + b1[2]) / 2;
  const cy1 = (b1[1] + b1[3]) / 2;
  const cx2 = (b2[0] + b2[2]) / 2;
  const cy2 = (b2[1] + b2[3]) / 2;
  return Math.sqrt((cx1 - cx2) ** 2 + (cy1 - cy2) ** 2);
}

// ============================================================
// 建筑场景图构建器
// ============================================================

class ArchitecturalSceneGraph {
  constructor(data) {
    this.data = data;
    this.rooms = [];
    this.doors = [];
    this.windows = [];
    this.stairs = [];
    this.elevators = [];
    this.floor_info = null;
  }

  build() {
    this._extractRooms();
    this._extractDoors();
    this._extractWindows();
    this._extractFloorInfo();
    this._extractCirculation();
    return this._output();
  }

  /** 提取房间/功能区 */
  _extractRooms() {
    for (const t of this.data.texts || []) {
      const text = t.text.trim();
      for (const rp of ROOM_PATTERNS) {
        if (rp.pattern.test(text)) {
          this.rooms.push({
            name: text,
            type: rp.type,
            label: rp.label,
            bbox: t.bbox,
            conf_level: t.conf_level || "L2",
          });
          break;
        }
      }
    }
    // 去重
    const seen = new Set();
    this.rooms = this.rooms.filter(r => {
      const key = r.name;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }

  /** 提取门编号 */
  _extractDoors() {
    for (const t of this.data.texts || []) {
      const text = t.text.trim();
      for (const dp of DOOR_PATTERNS) {
        const m = text.match(dp);
        if (m) {
          const type = text.startsWith("FM") ? "fire_door" : "door";
          const fire_rating = text.startsWith("FM") ? text.replace(/^FM/i, "").trim() : null;
          this.doors.push({
            id: text,
            type,
            fire_rating,
            bbox: t.bbox,
            conf_level: t.conf_level || "L2",
          });
          break;
        }
      }
    }
  }

  /** 提取窗编号 */
  _extractWindows() {
    for (const t of this.data.texts || []) {
      const text = t.text.trim();
      for (const wp of WINDOW_PATTERNS) {
        const m = text.match(wp);
        if (m) {
          const type = text.startsWith("LC") ? "french_window" :
                       text.startsWith("MLC") ? "door_window" :
                       text.startsWith("TC") ? "bay_window" :
                       text.startsWith("BYC") ? "louver" : "window";
          this.windows.push({
            id: text,
            type,
            bbox: t.bbox,
            conf_level: t.conf_level || "L2",
          });
          break;
        }
      }
    }
  }

  /** 提取楼层信息 */
  _extractFloorInfo() {
    for (const t of this.data.texts || []) {
      const text = t.text.trim();
      for (const fp of FLOOR_PATTERNS) {
        const m = text.match(fp);
        if (m) {
          this.floor_info = {
            name: text,
            floor_num: parseInt(m[1]) || null,
            bbox: t.bbox,
          };
          return;  // 取第一个即可
        }
      }
    }
  }

  /** 提取交通核信息 */
  _extractCirculation() {
    // 从room中分离楼梯和电梯
    this.stairs = this.rooms.filter(r => r.type === "staircase");
    this.elevators = this.rooms.filter(r => r.type === "elevator");
  }

  _output() {
    return {
      schema_version: "1.0-architectural-scene",
      project: this.data.project || this.data.project_name || "",
      build_time: new Date().toISOString(),
      source: { file: this.data.source?.path || "" },

      floor: this.floor_info,

      spaces: {
        total_rooms: this.rooms.length,
        rooms: this.rooms.map(r => ({
          name: r.name,
          type: r.type,
          label: r.label,
          bbox: r.bbox,
        })),
      },

      openings: {
        total_doors: this.doors.length,
        doors: this.doors.map(d => ({
          id: d.id,
          type: d.type,
          fire_rating: d.fire_rating,
        })),
        total_windows: this.windows.length,
        windows: this.windows.map(w => ({
          id: w.id,
          type: w.type,
        })),
      },

      circulation: {
        stairs: this.stairs.length,
        elevators: this.elevators.length,
      },

      statistics: {
        total_spaces: this.rooms.length,
        total_doors: this.doors.length,
        total_windows: this.windows.length,
        floor: this.floor_info?.name || "未知",
      },
    };
  }
}

// ============================================================
// 命令行入口
// ============================================================

function main() {
  const args = process.argv.slice(2);
  if (args.length < 1) {
    console.error("用法: node scene_graph_builder.js <输入JSON路径> [输出路径]");
    process.exit(1);
  }

  const inputPath = path.resolve(args[0]);
  const outputPath = args[1] || inputPath.replace(/_data\.json$/, "_scene_graph.json");

  if (!fs.existsSync(inputPath)) {
    console.error(`错误: 输入文件不存在: ${inputPath}`);
    process.exit(1);
  }

  const raw = fs.readFileSync(inputPath, "utf-8");
  const data = JSON.parse(raw);

  const builder = new ArchitecturalSceneGraph(data);
  const sceneGraph = builder.build();

  fs.writeFileSync(outputPath, JSON.stringify(sceneGraph, null, 2), "utf-8");
  console.log(`[arch-sg] 输出: ${outputPath}`);
  console.log(`[arch-sg] 房间/功能区: ${sceneGraph.spaces.total_rooms}`);
  console.log(`[arch-sg] 门: ${sceneGraph.openings.total_doors}`);
  console.log(`[arch-sg] 窗: ${sceneGraph.openings.total_windows}`);
  console.log(`[arch-sg] 楼梯: ${sceneGraph.circulation.stairs}, 电梯: ${sceneGraph.circulation.elevators}`);
}

if (require.main === module) {
  main();
}

module.exports = { ArchitecturalSceneGraph };
