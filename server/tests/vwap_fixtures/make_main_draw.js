// Writes main_draw.json: how the session and RTH VWAP were drawn before each chart had its own VWAP settings (web/app.js
// and web/studies.js of main at 1bee53d, given as arguments), for test_vwap_chart.py to hold the upgrade to. Each case is
// a chart's studies (S.st: the VWAPs on, the one set of 1σ 2σ 3σ switches for both) over the same bars; for each VWAP,
// each line's look as set on its series, whether it shows, and its points.
//     git show 1bee53d:web/app.js > /tmp/a.js; git show 1bee53d:web/studies.js > /tmp/s.js
//     node make_main_draw.js /tmp/a.js /tmp/s.js > main_draw.json
'use strict';
const fs = require('fs'), vm = require('vm');
const [appPath, studiesPath] = process.argv.slice(2);
const app = fs.readFileSync(appPath, 'utf8'), studies = fs.readFileSync(studiesPath, 'utf8');
const between = (src, a, b) => src.slice(src.indexOf(a), src.indexOf(b, src.indexOf(a)));
const vwapMath = between(studies, 'const vwapBasis', '// The bar an anchor starts on.');
const block = between(app, 'const lineOpts = ', '// ---- footprint:');
const draw = between(app, 'const timeOf = ', '// ---- anchored VWAPs, as TradingView');
const BARS = JSON.parse(fs.readFileSync(`${__dirname}/bars.json`, 'utf8'));
const CASES = { both_b1_b2: { ve: true, vr: true, b1: true, b2: true, b3: false }, session_b3: { ve: true, vr: false, b1: false, b2: false, b3: true },
  rth_plain: { ve: false, vr: true, b1: false, b2: false, b3: false }, off: { ve: false, vr: false, b1: true, b2: false, b3: false } };
const out = {};
for (const [name, st] of Object.entries(CASES)) {
  const ctx = { console, out: null };
  vm.createContext(ctx);
  vm.runInContext(`
    const L = { LineSeries: 'line', LineStyle: { Solid: 0, Dotted: 1, Dashed: 2 } };
    const made = [];
    const chart = { addSeries: (t, o) => { const s = { o: { ...o }, data: null, applyOptions(x) { Object.assign(this.o, x); }, setData(d) { this.data = d; } }; made.push(s); return s; } };
    const S = { st: ${JSON.stringify(st)}, bars: ${JSON.stringify(BARS)}, layersReady: false, ext: null, indCfg: [] };
    const isTime = () => true, drawAvwap = () => {}, avShown = () => [], instKeys = () => [], MULTI = [];
    const $ = () => ({ classList: { toggle() {} } });
    ${vwapMath}
    ${block}
    ${draw}
    setStudyData();
    applyStudyVisibility();
    const line = (s) => ({ color: s.o.color, width: s.o.lineWidth, style: s.o.lineStyle ?? 0, axis: !!s.o.lastValueVisible, visible: !!s.o.visible,
      points: s.o.visible ? s.data.map((p) => p.value ?? null) : null });
    out = Object.fromEntries(VWAPS.map((w) => [w.key, { v: line(w.mid), ...Object.fromEntries(w.bands.flatMap((b) => [[\`u\${b.k}\`, line(b.up)], [\`l\${b.k}\`, line(b.dn)]])) }]));
  `, ctx);
  out[name] = { st, lines: ctx.out };
}
console.log(JSON.stringify(out, null, 1));
