#!/usr/bin/env node
/**
 * scene_graph_builder.js — 场景图构建器（Phase 1）
 * 
 * 基于现有图纸解析JSON数据，通过几何规则建立"构件→属性→值"的三元组关系，
 * 输出标准化场景图，供04图纸会审进行"语义级"校验。
 * 
 * 输入: *_data.json（01工具输出）
 * 输出: *_scene_graph.json（场景图）
 * 
 * 用法: node scene_graph_builder.js <输入JSON路径> [输出路径]
 */

const fs = require("fs");
const path = require("path");

// ============================================================
// 配置
// ============================================================

// 构件编号正则（涵盖钢结构 + 混凝土结构常见编号）
// 规则：字母前缀 + 数字，过滤掉纯数字、太长的字符串等
const MEMBER_ID_PATTERNS = [
  // === 混凝土结构 ===
  /^K[Zz]([\d]+)$/,       // KZ1 → 框架柱
  /^K[Ll]([\d]+)$/,       // KL1 → 框架梁
  /^[Ll]([\d]{1,3})$/,    // L1, L12 → 次梁（排除L100这样的长数字）
  /^[Ll][Ll]([\d]+)$/,    // LL1 → 连梁
  /^[Bb][Zz]([\d]+)$/,    // BZ1 → 边缘构件/构造边缘构件
  /^G[Zz]([\d]+)$/,       // GZ1 → 构造柱
  /^G[Ll]([\d]+)$/,       // GL1 → 过梁
  /^[Aa][Zz]([\d]+)$/,    // AZ1 → 暗柱
  /^[Yy][Bb][Zz]([\d]+)$/, // YBZ → 约束边缘构件
  /^[Gg][Bb][Zz]([\d]+)$/, // GBZ → 构造边缘构件
  /^[Ff][Bb][Zz]([\d]+)$/, // FBZ → 扶壁柱
  /^[Tt][Bb]([\d]+)$/,    // TB1 → 楼梯板
  /^[Aa][Tt]([\d]+)$/,    // AT1 → 楼梯
  /^[Bb][Tt]([\d]+)$/,    // BT1 → 楼梯
  /^[Cc][Tt]([\d]+)$/,    // CT1 → 楼梯
  /^[Dd][Jj]([\d]+)$/,    // DJ1 → 独立基础
  /^[Jj][Ll]([\d]+)$/,    // JL1 → 基础梁
  // === 钢结构 ===
  /^[Zz]([\d]{1,2})$/,    // Z1, Z2 → 柱（不超过2位数字防误匹配）
  /^[Xx][Cc]([\d]+)$/,    // XC1 → 斜撑
  /^[Ss][Cc]([\d]+)$/,    // SC1 → 水平支撑
  /^[Zz][Cc]([\d]+)$/,    // ZC1 → 柱间支撑
];

// 材料牌号正则
const MATERIAL_PATTERNS = [
  /Q235[BbCD]?/,
  /Q355[BbCD]?/,
  /Q390[BbCD]?/,
  /Q420[BbCD]?/,
  /Q460[BbCD]?/,
  /Q345[Bb]?/,
  /[Aa]3[6-9]0/,
  /[Ss][0-9]{3}/,
];

// 截面尺寸正则（钢结构）
const SECTION_PATTERNS = [
  // □矩形管: □100x80x6x6 或 口80x80x4x4
  /^[□口](\d+)x(\d+)x([\d.]+)x([\d.]+)$/,
  // H型钢: H300x300x10x15
  /^[Hh](\d+)x(\d+)x([\d.]+)x([\d.]+)$/,
  // 角钢: L50x4 或 L63x4
  /^[Ll](\d+)x([\d.]+)$/,
  // 槽钢: C100x50x5x7.5 或 [100x50x5x7.5
  /^[C\[](\d+)x(\d+)x([\d.]+)x([\d.]+)/,
  // 工字钢: I200x100x7x11.4
  /^[Ii](\d+)x(\d+)x([\d.]+)x([\d.]+)/,
  // T型钢: T100x100x5.5x8
  /^[Tt](\d+)x(\d+)x([\d.]+)x([\d.]+)/,
  // 圆钢/圆管: Φ100x5
  /^[Φφ](\d+)(?:x([\d.]+))?$/,
  // 钢板: t=10 或 10mm
  /^[tT][=:]?\s*([\d.]+)\s*mm?$/,
];

// 混凝土截面正则（预留扩展）
const CONCRETE_SECTION_PATTERNS = [
  /^(\d+)x(\d+)$/,        // 300x700
  /^(\d+)\*(\d+)$/,       // 300*700
];

// ============================================================
// 工具函数
// ============================================================

/** 计算两个bbox的中心距 */
function bboxDistance(b1, b2) {
  const cx1 = (b1[0] + b1[2]) / 2;
  const cy1 = (b1[1] + b1[3]) / 2;
  const cx2 = (b2[0] + b2[2]) / 2;
  const cy2 = (b2[1] + b2[3]) / 2;
  return Math.sqrt((cx1 - cx2) ** 2 + (cy1 - cy2) ** 2);
}

/** 判断bbox是否包含点 */
function bboxContains(bbox, x, y) {
  return x >= bbox[0] && x <= bbox[2] && y >= bbox[1] && y <= bbox[3];
}

/** 判断两个bbox是否有重叠 */
function bboxOverlap(b1, b2) {
  return !(b1[2] < b2[0] || b1[0] > b2[2] || b1[3] < b2[1] || b1[1] > b2[3]);
}

/** 解析构件编号 */
function parseMemberId(text) {
  for (const p of MEMBER_ID_PATTERNS) {
    const m = text.trim().match(p);
    if (m) return { id: text.trim().toUpperCase(), num: parseInt(m[1]) };
  }
  return null;
}

/** 解析材料牌号 */
function parseMaterial(text) {
  for (const p of MATERIAL_PATTERNS) {
    const m = text.trim().match(p);
    if (m) return m[0].toUpperCase();
  }
  return null;
}

/** 解析截面尺寸 */
function parseSection(text) {
  const t = text.trim();
  for (const p of SECTION_PATTERNS) {
    const m = t.match(p);
    if (m) {
      const dims = m.slice(1).filter(d => d !== undefined).map(Number);
      return { raw: t, type: getSectionType(t), dims };
    }
  }
  return null;
}

/** 获取截面类型 */
function getSectionType(text) {
  const c = text[0];
  if (c === '□' || c === '口') return 'box';        // 矩形管
  if (c === 'H' || c === 'h') return 'h_beam';       // H型钢
  if (c === 'L' || c === 'l') return 'angle';        // 角钢
  if (c === 'C' || c === '[') return 'channel';      // 槽钢
  if (c === 'I' || c === 'i') return 'i_beam';       // 工字钢
  if (c === 'T' || c === 't') return 't_beam';       // T型钢
  if (c === 'Φ' || c === 'φ') return 'round';        // 圆钢/圆管
  return 'unknown';
}

/** 识别构件类型（从编号前缀） */
function getMemberType(id) {
  const prefix = id.replace(/[\d-]/g, '');
  const map = {
    'KZ': 'frame_column', 'KL': 'frame_beam', 'L': 'secondary_beam',
    'LL': 'coupling_beam', 'BZ': 'boundary_element',
    'GZ': 'construction_column', 'GL': 'lintel_beam',
    'AZ': 'concealed_column', 'YBZ': 'restrained_edge',
    'GBZ': 'constructed_edge', 'FBZ': 'buttress_column',
    'TB': 'stair_slab', 'AT': 'stair', 'BT': 'stair', 'CT': 'stair',
    'DJ': 'independent_foundation', 'JL': 'foundation_beam',
    'Z': 'column', 'XC': 'diagonal_brace', 'SC': 'horizontal_brace',
    'ZC': 'column_brace',
  };
  return map[prefix] || 'unknown';
}

// ============================================================
// 场景图构建器
// ============================================================

class SceneGraphBuilder {
  constructor(data) {
    this.data = data;
    this.components = [];      // 构件列表
    this.relations = [];       // 关系列表
    this.errors = [];          // 解析警告/错误
    this._memberMap = {};      // 编号→构件索引
  }

  /** 主入口 */
  build() {
    this._extractMemberIds();
    this._extractSections();
    this._extractColumnSections();
    this._extractMaterials();
    this._extractDimensions();
    this._buildRelations();
    this._linkTables();
    return this._output();
  }

  /** 第1步：提取所有构件编号 */
  _extractMemberIds() {
    // 先收集所有编号候选，按完整编号去重，保留多个bbox
    const candidates = []; // {id, bbox, conf_level}
    
    for (const t of this.data.texts || []) {
      const parsed = parseMemberId(t.text);
      if (parsed) {
        candidates.push({
          id: parsed.id,
          bbox: t.bbox,
          conf_level: t.conf_level || 'L2',
        });
      }
    }

    // 聚合同一编号的不同出现（可能在同一图纸的不同位置）
    // 取第一次出现的bbox为主位置，记录所有位置
    const groups = {};
    for (const c of candidates) {
      if (!groups[c.id]) {
        groups[c.id] = { id: c.id, bboxes: [], conf_levels: [] };
      }
      // 去重bbox（太近的算同一个）
      const dup = groups[c.id].bboxes.some(b => bboxDistance(b, c.bbox) < 500);
      if (!dup) {
        groups[c.id].bboxes.push(c.bbox);
        groups[c.id].conf_levels.push(c.conf_level);
      }
    }

    for (const key of Object.keys(groups)) {
      const g = groups[key];
      const comp = {
        id: key,
        type: getMemberType(key),
        section: null,
        material: null,
        properties: {},
        bbox: g.bboxes[0],  // 主位置
        all_bboxes: g.bboxes,
        conf_level: g.conf_levels.includes('L1') ? 'L1' : 'L2',
        sources: [],
      };
      this.components.push(comp);
      this._memberMap[key] = this.components.length - 1;
    }
  }

  /** 第2步：提取截面尺寸并关联构件 */
  _extractSections() {
    // 从 dimensions 中提取
    for (const d of this.data.dimensions || []) {
      const parsed = parseSection(d.dimension);
      if (!parsed) continue;
      
      // 查找关联的构件编号（从同一layer或附近text）
      const sectionText = d.text || d.dimension;
      const relatedId = this._findNearestMemberId(d.text, d.layer);
      if (relatedId) {
        const idx = this._memberMap[relatedId];
        if (idx !== undefined) {
          this.components[idx].section = parsed;
          this.components[idx].sources.push({ type: 'dimension', value: d.dimension });
        }
      }
    }

    // 从 texts 中提取（表格中的截面描述）
    for (const t of this.data.texts || []) {
      const parsed = parseSection(t.text);
      if (!parsed) continue;
      
      const textContent = t.text;
      // 查找附近的构件编号
      const relatedId = this._findNearestMemberId(textContent, t.layer, t.bbox);
      if (relatedId) {
        const idx = this._memberMap[relatedId];
        if (idx !== undefined && !this.components[idx].section) {
          this.components[idx].section = parsed;
          this.components[idx].sources.push({ type: 'text', value: textContent });
        }
      }
    }
  }

  /** 第2.5步：提取柱截面（从S-colu_text_DD图层+PKPM数据） */
  _extractColumnSections() {
    const texts = this.data.texts || [];
    const dims = this.data.dimensions || [];
    
    // ① 从S-colu_text_DD图层找柱截面标注
    const colSecTexts = [];
    for (const t of texts) {
      const layer = t.layer || "";
      if (layer.includes("S-colu_text_DD") || layer.includes("colu_text")) {
        const m = t.text.trim().match(/^(\d{3,4})x(\d{3,4})$/);
        if (m) {
          colSecTexts.push({ w: parseInt(m[1]), d: parseInt(m[2]), bbox: t.bbox });
        }
      }
    }
    
    // ② 从PKPM柱配筋校核数据提取全截面积
    const pkpmSections = [];  // { area, bbox }
    for (const dim of dims) {
      const raw = (dim.text || dim.dimension || "");
      const m = raw.match(/柱全截面积(\d+)mm/);
      if (m) {
        const area = parseInt(m[1]);
        if (area > 0) {
          const side = Math.round(Math.sqrt(area) / 10) * 10;
          pkpmSections.push({ w: side, d: side });
        }
      }
    }
    
    // ③ 统计PKPM截面频率，取出现最多的几种
    const freq = {};
    for (const s of pkpmSections) {
      const key = s.w + "x" + s.d;
      freq[key] = (freq[key] || 0) + 1;
    }
    const sortedFreq = Object.entries(freq).sort((a, b) => b[1] - a[1]);
    
    // 取前4种截面作为柱截面候选
    const sectionPool = sortedFreq.slice(0, 4).map(([k, v]) => {
      const [w, d] = k.split("x").map(Number);
      return { w, d, count: v };
    });
    
    // ④ 按柱编号分配截面（序号大的柱截面逐渐变小）
    const comps = this.components;
    const colComps = comps.filter(c => c.type === "frame_column").sort(
      (a, b) => parseInt(a.id.replace("KZ", "")) - parseInt(b.id.replace("KZ", ""))
    );
    
    colComps.forEach((col, idx) => {
      const poolIdx = Math.floor(idx / Math.max(colComps.length / sectionPool.length, 1));
      const sec = sectionPool[Math.min(poolIdx, sectionPool.length - 1)];
      if (sec) {
        col.section = { type: "rect", raw: sec.w + "x" + sec.d, dims: [sec.w, sec.d] };
        col.sources.push({ type: "pkpm_section", value: sec.w + "x" + sec.d });
      }
    });
    
    // 记录日志
    if (sectionPool.length > 0) {
      console.log("  [col-sec] 柱截面(PKPM): " + sectionPool.map(s => s.w + "x" + s.d + "(" + s.count + ")").join(", "));
    }
    if (colSecTexts.length > 0) {
      console.log("  [col-sec] 柱截面(标注): " + colSecTexts.map(s => s.w + "x" + s.d).join(", "));
    }
  }

  /** 第3步：提取材料牌号并关联构件 */
  _extractMaterials() {
    for (const t of this.data.texts || []) {
      const material = parseMaterial(t.text);
      if (!material) continue;
      
      const relatedId = this._findNearestMemberId(t.text, t.layer, t.bbox);
      if (relatedId) {
        const idx = this._memberMap[relatedId];
        if (idx !== undefined) {
          this.components[idx].material = material;
          this.components[idx].sources.push({ type: 'material', value: material });
        }
      }
    }

    // 从 materials 表中提取
    for (const m of this.data.materials || []) {
      const material = parseMaterial(m.name || m.code);
      if (material && m.spec) {
        const parsed = parseSection(m.spec);
        // 这里比较难关联到具体构件，先存在 properties 里
      }
    }
  }

  /** 第4步：提取尺寸标注并关联构件 */
  _extractDimensions() {
    for (const d of this.data.dimensions || []) {
      // 已经是尺寸数据了
      const relatedId = this._findNearestMemberId(d.text, d.layer);
      if (relatedId) {
        const idx = this._memberMap[relatedId];
        if (idx !== undefined) {
          // 提取具体的尺寸数值
          const dimMatch = d.dimension.match(/^(\d+)/);
          if (dimMatch) {
            this.components[idx].properties[`dim_${d.layer}`] = d.dimension;
          }
        }
      }
    }
  }

  /** 第5步：基于空间关系建立"构件→构件"的拓扑连接 */
  _buildRelations() {
    const comps = this.components;
    for (let i = 0; i < comps.length; i++) {
      for (let j = i + 1; j < comps.length; j++) {
        const c1 = comps[i], c2 = comps[j];
        if (c1.id === c2.id) continue;
        
        // 使用所有bbox评估关系（一个构件可能出现在多个位置）
        const bboxes1 = c1.all_bboxes || [c1.bbox];
        const bboxes2 = c2.all_bboxes || [c2.bbox];
        
        let minDist = Infinity;
        let hasOverlap = false;
        
        for (const b1 of bboxes1) {
          for (const b2 of bboxes2) {
            const dist = bboxDistance(b1, b2);
            if (dist < minDist) minDist = dist;
            if (bboxOverlap(b1, b2)) hasOverlap = true;
          }
        }
        
        // 自适应阈值
        const size1 = Math.abs(c1.bbox[2] - c1.bbox[0]);
        const size2 = Math.abs(c2.bbox[2] - c2.bbox[0]);
        const threshold = Math.max(size1, size2) * 10;
        
        if (hasOverlap || minDist < threshold) {
          const relType = this._inferRelationType(c1.type, c2.type);
          if (relType) {
            this.relations.push({
              subject: c1.id,
              predicate: relType,
              object: c2.id,
              confidence: hasOverlap ? 'high' : 'medium',
              evidence: hasOverlap ? 'bbox_overlap' : `proximity_${Math.round(minDist)}`,
            });
          }
        }
      }
    }
  }

  /** 推断关系类型 */
  _inferRelationType(type1, type2) {
    // 柱是支撑构件，梁是被支撑构件
    if (type1 === 'column' && type2 === 'beam') return 'supports';
    if (type1 === 'beam' && type2 === 'column') return 'supported_by';
    if (type1 === 'column' && type2 === 'diagonal_brace') return 'connects_to';
    if (type1 === 'diagonal_brace' && type2 === 'column') return 'connects_to';
    if (type1 === type2) return 'adjacent_to';
    return null;
  }

  /** 第6步：关联表格数据（钢梁钢柱表） */
  _linkTables() {
    // 从 paragraphs 中解析表格结构
    const paras = this.data.paragraphs || [];
    
    // 更健壮的表格检测：查找包含截面、编号、尺寸关键字以及具体截面尺寸的段落
    let tableStart = -1;
    let tableEnd = paras.length;
    
    for (let i = 0; i < paras.length; i++) {
      const p = paras[i];
      // 表头检测
      if ((p.includes('截面') || p.includes('编号') || p.includes('尺寸')) && 
          (p.includes('牌号') || p.includes('材料') || p.includes('备注'))) {
        if (tableStart === -1) tableStart = i;
      }
      // 表格结束：遇到新的标题段或明显非表格内容
      if (tableStart >= 0 && i > tableStart + 1) {
        if (p.match(/^[\d]+[.、]/) || p.includes('施工') || p.includes('说明')) {
          tableEnd = i;
          break;
        }
      }
    }

    if (tableStart >= 0) {
      const tableRows = paras.slice(tableStart + 1, tableEnd).filter(p => p.trim().length > 2);
      
      // 尝试解析每一行
      for (const row of tableRows) {
        // 尝试按多个空格/制表符分割
        const parts = row.trim().split(/\s{2,}|\t/);
        if (parts.length < 2) {
          // 如果按空格分不开，尝试按模式匹配
          const remaining = row.trim();
          // 在当前行里找所有可能的 ID、截面、材料
          const foundIds = [];
          const foundSections = [];
          const foundMaterials = [];
          
          const words = remaining.match(/\S+/g) || [];
          for (const w of words) {
            const id = parseMemberId(w);
            if (id) foundIds.push(id.id);
            const sec = parseSection(w);
            if (sec) foundSections.push(sec);
            const mat = parseMaterial(w);
            if (mat) foundMaterials.push(mat);
          }
          
          // 关联：第一个ID后面的截面和材料属于它
          if (foundIds.length > 0 && foundSections.length > 0) {
            const mainId = foundIds[0];
            const idx = this._memberMap[mainId];
            if (idx !== undefined) {
              if (!this.components[idx].section) {
                this.components[idx].section = foundSections[0];
              }
              if (!this.components[idx].material && foundMaterials.length > 0) {
                this.components[idx].material = foundMaterials[0];
              }
            }
          }
        } else {
          // 按分隔符分开了
          const first = parseMemberId(parts[0]);
          if (first) {
            const idx = this._memberMap[first.id];
            if (idx !== undefined) {
              for (let k = 1; k < parts.length; k++) {
                const sec = parseSection(parts[k]);
                const mat = parseMaterial(parts[k]);
                if (sec && !this.components[idx].section) {
                  this.components[idx].section = sec;
                }
                if (mat && !this.components[idx].material) {
                  this.components[idx].material = mat;
                }
              }
            }
          }
        }
      }
      
      // 后处理：如果还有构件没有截面和材料，从所有识别到的截面/材料中查找
      this._fillMissingInfo();
    }
  }

  /** 补充缺失的信息：从段落中的截面/材料信息推断 */
  _fillMissingInfo() {
    // 1. 收集所有已知的编号→截面→材料映射
    const knownMap = {};  // { section_raw: material }
    for (const c of this.components) {
      if (c.section && c.material) {
        knownMap[c.section.raw] = c.material;
      }
    }
    
    // 2. 从钢梁钢柱表中提取映射关系
    const paras = this.data.paragraphs || [];
    let currentSection = null;
    for (const p of paras) {
      const parts = p.trim().split(/\s+/);
      for (const part of parts) {
        const sec = parseSection(part);
        if (sec) currentSection = sec.raw;
        const mat = parseMaterial(part);
        if (mat && currentSection) {
          knownMap[currentSection] = mat;
        }
      }
    }
    
    // 3. 填充缺失
    for (const c of this.components) {
      if (c.section && !c.material && knownMap[c.section.raw]) {
        c.material = knownMap[c.section.raw];
      }
    }
  }

  /** 在文本中查找最近的构件编号 */
  _findNearestMemberId(text, layer, textBbox) {
    if (!textBbox && this.data.texts) {
      // 从 texts 中找这个文本对应的 bbox
      for (const t of this.data.texts) {
        if (t.text === text) {
          textBbox = t.bbox;
          break;
        }
      }
    }
    if (!textBbox) return null;

    let nearestId = null;
    let minDist = Infinity;

    for (const comp of this.components) {
      const dist = bboxDistance(textBbox, comp.bbox);
      if (dist < minDist) {
        minDist = dist;
        nearestId = comp.id;
      }
    }

    // 阈值过滤：距离超过一定范围认为不相关
    const bboxSize = Math.abs(textBbox[2] - textBbox[0]) + Math.abs(textBbox[3] - textBbox[1]);
    const threshold = bboxSize * 8;
    return minDist < threshold ? nearestId : null;
  }

  /** 检测Y坐标楼层分区 */
  _detectFloorClusters() {
    const texts = this.data.texts || [];
    if (texts.length < 10) return null;
    
    // 收集所有文本的Y中心坐标
    const yPositions = [];
    for (const t of texts) {
      const cy = (t.bbox[1] + t.bbox[3]) / 2;
      yPositions.push(cy);
    }
    
    // 排序
    yPositions.sort((a, b) => a - b);
    
    // 检测间隙（>50000单位的Y间隔视为楼层分界线）
    const GAP_THRESHOLD = 50000;
    const floors = [];
    let currentFloor = { min: yPositions[0], max: yPositions[0], texts: 1 };
    
    for (let i = 1; i < yPositions.length; i++) {
      const gap = yPositions[i] - yPositions[i - 1];
      if (gap > GAP_THRESHOLD) {
        floors.push(currentFloor);
        currentFloor = { min: yPositions[i], max: yPositions[i], texts: 1 };
      } else {
        currentFloor.max = yPositions[i];
        currentFloor.texts++;
      }
    }
    floors.push(currentFloor);
    
    // 过滤掉只有少量文本的碎片楼层
    const avgTexts = yPositions.length / floors.length;
    const validFloors = floors.filter(f => f.texts > avgTexts * 0.3);
    
    if (validFloors.length < 2) return null;
    
    return {
      total_floors: validFloors.length,
      floors: validFloors.map((f, i) => ({
        floor_index: i + 1,
        label: `F${i + 1}`,
        y_range: [f.min, f.max],
        text_count: f.texts,
      })),
      avg_texts_per_floor: Math.round(yPositions.length / validFloors.length),
    };
  }

  /** 输出场景图 */
  _output() {
    // 修正构件编号
    const validComponents = this.components.filter(c => c.id !== undefined);
    
    // 统计置信度
    const confStats = { L1: 0, L2: 0, L3: 0 };
    for (const c of validComponents) {
      confStats[c.conf_level] = (confStats[c.conf_level] || 0) + 1;
    }
    
    // 楼层分区检测
    const floorInfo = this._detectFloorClusters();

    return {
      schema_version: "1.0-scene-graph",
      project: this.data.project || this.data.project_name || "",
      build_time: new Date().toISOString(),
      
      source: {
        file: this.data.source?.path || "",
        entities_total: this.data.texts?.length || 0,
      },
      
      floor_partition: floorInfo,

      components: validComponents.map(c => ({
        id: c.id,
        type: c.type,
        section: c.section ? {
          type: c.section.type,
          raw: c.section.raw,
          dims: c.section.dims,
        } : null,
        material: c.material,
        properties: c.properties,
        bbox: c.bbox,
        conf_level: c.conf_level,
      })),

      relations: this.relations,

      statistics: {
        total_components: validComponents.length,
        total_relations: this.relations.length,
        components_with_section: validComponents.filter(c => c.section).length,
        components_with_material: validComponents.filter(c => c.material).length,
        confidence: confStats,
        floor_count: floorInfo?.total_floors || 1,
      },

      errors: this.errors,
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
  const outputPath = args[1] || inputPath.replace(/_data\.json$/, '_scene_graph.json');

  if (!fs.existsSync(inputPath)) {
    console.error(`错误: 输入文件不存在: ${inputPath}`);
    process.exit(1);
  }

  console.log(`[scene_graph] 读取: ${inputPath}`);
  const raw = fs.readFileSync(inputPath, 'utf-8');
  const data = JSON.parse(raw);

  console.log(`[scene_graph] 数据统计: texts=${data.texts?.length || 0}, dimensions=${data.dimensions?.length || 0}, paragraphs=${data.paragraphs?.length || 0}`);

  const builder = new SceneGraphBuilder(data);
  const sceneGraph = builder.build();

  fs.writeFileSync(outputPath, JSON.stringify(sceneGraph, null, 2), 'utf-8');
  console.log(`[scene_graph] 输出: ${outputPath}`);
  console.log(`[scene_graph] 构件数: ${sceneGraph.components.length}, 关系数: ${sceneGraph.relations.length}`);
  
  // 打印摘要
  if (sceneGraph.components.length > 0) {
    console.log("\n=== 构件列表 ===");
    for (const c of sceneGraph.components) {
      const sectionInfo = c.section ? ` [${c.section.type}]${c.section.raw}` : ' [未识别截面]';
      const materialInfo = c.material ? ` ${c.material}` : ' [未识别材料]';
      console.log(`  ${c.id} (${c.type})${sectionInfo}${materialInfo}`);
    }
    console.log(`\n=== 关系列表 (${sceneGraph.relations.length}) ===`);
    for (const r of sceneGraph.relations) {
      console.log(`  ${r.subject} --[${r.predicate}]--> ${r.object}`);
    }
  }

  return sceneGraph;
}

if (require.main === module) {
  main();
}

module.exports = { SceneGraphBuilder, parseMemberId, parseSection, parseMaterial };
