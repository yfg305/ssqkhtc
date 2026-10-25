const fs = require("fs");

// 支持命令行参数: node table_parser_v2.js <input_json>
const inputPath = process.argv[2];
if (!inputPath || !fs.existsSync(inputPath)) {
  console.error("用法: node table_parser_v2.js <input_data.json>");
  process.exit(1);
}

const data = JSON.parse(fs.readFileSync(inputPath, "utf-8"));

// 1. 分离不同图层的文本
const beamIds = [];    // S-beam_numb / S-beam_text_ver → 梁编号
const stirrups = [];   // S-beam_text_hcpt / S-beam_text_vcpt → 箍筋
const rebars = [];     // S-beam_text_xxx → 纵筋

for (const t of data.texts) {
  const raw = t.text.trim();
  const text = raw.replace(/[]/g, "Φ");  // 统一钢筋符号
  const layer = t.layer || "";
  
  // 梁编号（含可能截面）
  if (text.match(/^(KL|L|LL|WKL|XL|KZL)\d+/i)) {
    beamIds.push({ text: raw, layer, bbox: t.bbox, conf: t.conf_level });
  }
  // 箍筋（含@或#符号）
  else if ((text.includes("@") || text.includes("#")) && text.length < 30 && text.length > 3) {
    stirrups.push({ text, layer, bbox: t.bbox });
  }
  // 纵筋（含Φ数字或;分隔）
  else if ((text.includes("Φ") || text.includes(";")) && text.match(/\d+Φ/) && text.length < 30 && text.length > 3) {
    rebars.push({ text, layer, bbox: t.bbox });
  }
}

// 2. 计算bbox中心
function center(b) { 
  return [(b[0]+b[2])/2, (b[1]+b[3])/2]; 
}
function dist(p1, p2) {
  return Math.sqrt((p1[0]-p2[0])**2 + (p1[1]-p2[1])**2);
}

// 3. 对每个梁编号，找最近的箍筋和纵筋
const beamMap = {};
for (const b of beamIds) {
  const bc = center(b.bbox);
  
  // 提取编号
  const idMatch = b.text.match(/^(KL|L|LL|WKL|XL|KZL)\d+/i);
  if (!idMatch) continue;
  const id = idMatch[0].toUpperCase();
  
  // 提取截面（可能在同一个文本里）
  const secMatch = b.text.match(/(\d{3,4})x(\d{3,4})/);
  let section = secMatch ? secMatch[0] : null;
  
  // 提取跨数
  const spanMatch = b.text.match(/\((\d+)\)/);
  const span = spanMatch ? parseInt(spanMatch[1]) : null;
  
  // 找最近箍筋
  let nearestStirrup = null, minSDist = Infinity;
  for (const s of stirrups) {
    const sc = center(s.bbox);
    const d = dist(bc, sc);
    if (d < minSDist) { minSDist = d; nearestStirrup = s; }
  }
  
  // 找最近纵筋
  let nearestRebar = null, minRDist = Infinity;
  for (const r of rebars) {
    const rc = center(r.bbox);
    const d = dist(bc, rc);
    if (d < minRDist) { minRDist = d; nearestRebar = r; }
  }
  
  // 阈值过滤（放宽对纵筋的限制——原位标注可能在远处）
  const bboxSize = Math.abs(b.bbox[2]-b.bbox[0]) + Math.abs(b.bbox[3]-b.bbox[1]);
  const threshold = bboxSize * 15;
  const farThreshold = bboxSize * 100;  // 纵筋放宽10倍
  
  // 保存
  if (!beamMap[id]) {
    beamMap[id] = { 
      id, section, span, 
      stirrup: minSDist < threshold ? nearestStirrup?.text.replace(/[#]/g, '') : null,
      rebar: minRDist < farThreshold ? nearestRebar?.text : null,
      near_section: null,
      sources: [{ text: b.text, layer: b.layer }],
    };
  }
}

// 4. 补充基准截面（200x400等通用尺寸）
for (const t of data.texts) {
  const text = t.text.trim();
  const secMatch = text.match(/^(\d{3,4})x(\d{3,4})$/);
  if (secMatch) {
    const sec = secMatch[0];
    // 找最近梁编号
    const tc = center(t.bbox);
    let nearestId = null, minDist = Infinity;
    for (const [id, bm] of Object.entries(beamMap)) {
      // 找beamIds中对应位置的坐标
      for (const bi of beamIds) {
        if (bi.text.toUpperCase().startsWith(id)) {
          const bc = center(bi.bbox);
          const d = dist(tc, bc);
          if (d < minDist) { minDist = d; nearestId = id; }
        }
      }
    }
    if (nearestId && !beamMap[nearestId].section) {
      beamMap[nearestId].section = sec;
    }
  }
}

// 5. 输出
const entries = Object.values(beamMap).sort((a, b) => {
  const nA = parseInt(a.id.match(/\d+/)?.[0] || 0);
  const nB = parseInt(b.id.match(/\d+/)?.[0] || 0);
  const prefixA = a.id.replace(/\d+/g, '');
  const prefixB = b.id.replace(/\d+/g, '');
  if (prefixA !== prefixB) return prefixA.localeCompare(prefixB);
  return nA - nB;
});

console.log(`梁总数: ${entries.length}`);
console.log(`含截面: ${entries.filter(e => e.section).length}`);
console.log(`含箍筋: ${entries.filter(e => e.stirrup).length}`);
console.log(`含纵筋: ${entries.filter(e => e.rebar).length}`);
console.log("");

// 打印有完整数据的梁（编号+截面+箍筋+纵筋）
console.log("=== 完整数据的梁 ===");
for (const e of entries) {
  if (e.section && e.stirrup && e.rebar) {
    console.log(`  ${e.id}: 截面=${e.section}, 箍筋=${e.stirrup}, 纵筋=${e.rebar} (${e.span || "?"}跨)`);
  }
}

// 含截面但不完整
console.log("\n=== 有截面但缺配筋的梁 ===");
for (const e of entries) {
  if (e.section && (!e.stirrup || !e.rebar)) {
    const s = e.stirrup || "无箍筋";
    const r = e.rebar || "无纵筋";
    console.log(`  ${e.id}: 截面=${e.section}, 箍筋=${s}, 纵筋=${r} (${e.span || "?"}跨)`);
  }
}

// 输出场景图增强
const outPath = inputPath.replace(/_data\.json$/, '_beam_table.json');
const output = {
  schema_version: "1.1-beam-table",
  project: "1#厂房梁配筋图",
  parse_method: "坐标最近邻关联(多图层)",
  beams: entries,
  total: entries.length,
  stats: {
    with_section: entries.filter(e => e.section).length,
    with_stirrup: entries.filter(e => e.stirrup).length,
    with_rebar: entries.filter(e => e.rebar).length,
    complete: entries.filter(e => e.section && e.stirrup && e.rebar).length,
  },
};
fs.writeFileSync(outPath, JSON.stringify(output, null, 2), "utf-8");
console.log(`\n✅ 输出: ${outPath}`);
