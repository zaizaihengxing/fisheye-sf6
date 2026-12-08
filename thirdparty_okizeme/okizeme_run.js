/* 压起身引擎调用包装（本仓库自写；引擎本体在 okizeme_engine.js 原样保留）。
   用法：node okizeme_run.js 参数.json   参数见 README 注释；结果 JSON 打到 stdout。 */
const fs = require('fs');
const path = require('path');
const Engine = require('./okizeme_engine.js');

const argFile = process.argv[2];
if (!argFile) {
  console.error('usage: node okizeme_run.js params.json');
  process.exit(1);
}
const p = JSON.parse(fs.readFileSync(argFile, 'utf-8'));
const dataPath = p.dataPath || path.join(__dirname, '..', 'data', 'okizeme_thirdparty.json');
const db = JSON.parse(fs.readFileSync(dataPath, 'utf-8'));
const source = db[p.char + '_' + (p.mode || 'classic')];
if (!source) {
  console.error(JSON.stringify({ error: 'no data for ' + p.char + '_' + (p.mode || 'classic') }));
  process.exit(1);
}
try {
  const out = Engine.calculate(source, {
    H: p.H, lower: p.lower, upper: p.upper, delay: p.delay, gap: p.gap,
    count: p.count, counter: !!p.counter, burnout: !!p.burnout,
    levels: p.levels || [0, 0, 0],
    banWhiff: p.banWhiff || ['OD', 'SA', 'Buff'],
    banEnd: p.banEnd || ['OD', 'LD', 'Buff'],
  }, () => {});
  const moves = out.moves.map(m => ({ mn: m.mn, ipt: m.ipt, W: m.W }));
  const r = { states: out.states, total: out.total, warnings: out.warnings, moves };
  const cats = {};
  for (const [k, rows] of Object.entries(out.result)) {
    cats[k] = rows.map(row => {
      const seq = (row.path || []).map(id => moves[id]);
      const end = row.end !== undefined ? { mn: moves[row.end].mn, ipt: moves[row.end].ipt } : null;
      return { type: row.type, remaining: row.remaining, delay: row.delay, gap: row.gap,
               block: row.block, hit: row.hit, inv: row.inv, reversal: row.reversal,
               impact: row.impact, back: row.back, seq, end };
    });
  }
  r.categories = cats;
  console.log(JSON.stringify(r, null, 1));
} catch (e) {
  console.error(JSON.stringify({ error: String(e.message || e) }));
  process.exit(1);
}
