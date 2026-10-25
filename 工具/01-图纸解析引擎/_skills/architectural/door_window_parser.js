#!/usr/bin/env node
/**
 * door_window_parser.js — 建筑门窗表解析器
 * 
 * 从建筑图纸_data.json中提取门窗编号、尺寸、类型，
 * 输出结构化的门窗表。
 * 
 * 用法: node door_window_parser.js <输入JSON路径> [输出路径]
 */

const fs = require("fs");
const path = require("path");

// ============================================================
// 门窗编号识别规则
// ============================================================

const DOOR_PATTERNS = [
  { pattern: /^FM([甲乙丙级]{1,2})(\d{3,4})?$/, type: "fire_door", label: "防火门" },
  { pattern: /^M(\d{3,4})$/, type: "door", label: "门" },
  { pattern: /^TLM(\d{3,4})$/, type: "sliding_door", label: "推拉门" },
  { pattern: /^H(M|LM)(\d{3,4})$/, type: "household_door", label: "户门" },
  { pattern: /^J(M|LM)(\d{3,4})$/, type: "rolling_door", label: "卷帘门" },
  { pattern: /^M(\w)(\d{3,4})$/, type: "door", label: "门" },
  { pattern: /^\d{3,4}M(\d{2})$/, type: "door", label: "门" },
];

const WINDOW_PATTERNS = [
  { pattern: /^C(\d{3,4})$/, type: "window", label: "窗" },
  { pattern: /^LC(\d{3,4})$/, type: "french_window", label: "落地窗" },
  { pattern: /^MLC(\d{3,4})$/, type: "door_window", label: "门联窗" },
  { pattern: /^TC(\d{3,4})$/, type: "bay_window", label: "凸窗" },
  { pattern: /^BYC(\d{3,4})$/, type: "louver", label: "百叶窗" },
  { pattern: /^YC(\d{3,4})$/, type: "louver_window", label: "百叶窗" },
];

// ============================================================
// 解析器
// ============================================================

class DoorWindowParser {
  constructor(data) {
    this.data = data;
    this.doors = [];
    this.windows = [];
  }

  parse() {
    const texts = this.data.texts || [];
    const seenIds = new Set();

    for (const t of texts) {
      const raw = t.text.trim();
      const text = raw.replace(/[]/g, "Φ").replace(/[#]/g, "");
      
      // 尝试匹配门
      for (const dp of DOOR_PATTERNS) {
        const m = text.match(dp.pattern);
        if (m) {
          const id = m[0];
          if (seenIds.has(id)) break;
          seenIds.add(id);
          
          const dim = m[1] && m[1].length >= 3 ? m[1] : null;
          this.doors.push({
            id,
            type: dp.type,
            label: dp.label,
            fire_rating: dp.type === "fire_door" ? (m[1] || "乙级") : null,
            spec: dim ? `${dim.substring(0,2)}00x${dim.substring(2)}00` : null,
            bbox: t.bbox,
          });
          break;
        }
      }
      
      // 尝试匹配窗
      for (const wp of WINDOW_PATTERNS) {
        const m = text.match(wp.pattern);
        if (m) {
          const id = m[0];
          if (seenIds.has(id)) break;
          seenIds.add(id);
          
          const dim = m[1] && m[1].length >= 3 ? m[1] : null;
          this.windows.push({
            id,
            type: wp.type,
            label: wp.label,
            spec: dim ? `${dim.substring(0,2)}00x${dim.substring(2)}00` : null,
            bbox: t.bbox,
          });
          break;
        }
      }
    }

    return {
      doors: this.doors,
      windows: this.windows,
      statistics: {
        total_doors: this.doors.length,
        fire_doors: this.doors.filter(d => d.type === "fire_door").length,
        total_windows: this.windows.length,
        total_openings: this.doors.length + this.windows.length,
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
    console.error("用法: node door_window_parser.js <输入JSON路径> [输出路径]");
    process.exit(1);
  }

  const inputPath = path.resolve(args[0]);
  const outputPath = args[1] || inputPath.replace(/_data\.json$/, "_door_window_table.json");

  if (!fs.existsSync(inputPath)) {
    console.error(`错误: 输入文件不存在: ${inputPath}`);
    process.exit(1);
  }

  const raw = fs.readFileSync(inputPath, "utf-8");
  const data = JSON.parse(raw);

  const parser = new DoorWindowParser(data);
  const result = parser.parse();

  // 组装输出
  const output = {
    schema_version: "1.0-door-window-table",
    project: data.project || data.project_name || "",
    source: "door_window_parser (建筑技能包)",
    ...result,
  };

  fs.writeFileSync(outputPath, JSON.stringify(output, null, 2), "utf-8");
  console.log(`[door-win] 输出: ${outputPath}`);
  console.log(`[door-win] 门: ${result.statistics.total_doors} (防火门: ${result.statistics.fire_doors})`);
  console.log(`[door-win] 窗: ${result.statistics.total_windows}`);
  console.log(`[door-win] 总计: ${result.statistics.total_openings} 个门窗洞口`);

  if (result.doors.length > 0) {
    console.log("\n门窗列表:");
    for (const d of result.doors.slice(0, 15)) {
      console.log(`  ${d.id} [${d.label}] ${d.spec || ""} ${d.fire_rating ? "("+d.fire_rating+")" : ""}`);
    }
    for (const w of result.windows.slice(0, 10)) {
      console.log(`  ${w.id} [${w.label}] ${w.spec || ""}`);
    }
  }
}

if (require.main === module) {
  main();
}

module.exports = { DoorWindowParser };
