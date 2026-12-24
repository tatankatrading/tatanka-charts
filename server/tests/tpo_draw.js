// drawTpo (web/studies.js) on a made-up chart, for tests/test_tpo_width.py: every canvas call it makes, in order.
//     node tests/tpo_draw.js <studies.js> '<runs JSON>'
// Each run: { minutes, set: the settings over the defaults, edit: { profile index: fields over its own }, block: d.block
// (null: none, as an older server's), first: [a bar's CT time, bars after it]: the bar drawn at x 0 (default: the first) }.
// Prints { logs: [each run's], width: TPO_WIDTH }.
// The chart: all-hours bars of `minutes` (17:00-16:00 CT, the 16:00-17:00 break left out) from Sun Nov 1 2026 17:00 CT
// to Fri Nov 6 16:00 CT, 8 px apart; a price is 8 px a point. The profiles: an outline (Nov 3, its POC extended to the
// next session), then letters on Nov 4 (value area) and Nov 5 (value area, POC extended one bar past the last bar), as
// tpo_service.payload sends them, rows 1 point high.
const vm = require('vm'), fs = require('fs');
const [file, runsJson] = process.argv.slice(2);
const g = {};
vm.runInNewContext(fs.readFileSync(file, 'utf8') + ';this.TPO_WIDTH = typeof TPO_WIDTH === "undefined" ? null : TPO_WIDTH;', g);
const ct = (s) => Date.parse(`${s}-06:00`);
const DEFAULTS = { BoxTransparency: 0, StartColor: '#0000ff', EndColor: '#ff00ff', TextColor: '#ffffff', PocColor: '#ffff00',
  PolyColor: '#808080', VaColor: '#008080', BlockMinutes: 30, WidthMode: 'Bars', LetterWidthBars: 1.0, ProfileWidthPercent: 100 };

function chartOf(minutes) {
  const P = minutes * 60e3, bars = [];
  for (let t = ct('2026-11-01T17:00:00'); t < ct('2026-11-06T16:00:00'); t += P) {
    const h = new Date(t - 6 * 3600e3).getUTCHours();
    if (h !== 16) bars.push({ t });
  }
  return { P, bars };
}

function payload(minutes, bars, block) {
  const col = minutes * 60e3, at = (s) => ct(s), last = bars.at(-1).t;
  const letters = (counts) => counts.map((n, i) => [7000 + i, Array.from({ length: n }, (_, j) => j + (i % 2))]);
  const L = (day, counts, ext) => {
    const x0 = at(`2026-11-0${day}T08:30:00`), max = Math.max(...counts), cols = max + 5, poc = 7000 + counts.indexOf(max);
    return { mode: 'L', live: false, x0, step: 1, poc, max, cols, poc_end: ext ?? x0 + cols * col, poc_ext: ext != null,
      va: [poc + 2, poc - 2], rows: letters(counts) };
  };
  const x3 = at('2026-11-03T08:30:00'), poly = [1, 2, 4, 6, 9, 7, 5, 3, 2, 1];
  const d = { version: '1.1.0', minutes, col, ready: true, through: last, step: 1, profiles: [
    { mode: 'P', live: false, x0: x3, step: 1, poc: 7004, max: 9, cols: 12, poc_end: at('2026-11-04T14:55:00'), poc_ext: true,
      va: null, rows: poly.map((n, i) => [7000 + i, n]) },
    L(4, [1, 2, 3, 5, 7, 9, 13, 10, 8, 6, 4, 2, 1]),
    L(5, [2, 3, 6, 8, 11, 8, 5, 3, 1], last + col),
  ] };
  if (block !== null) d.block = block ?? 30;
  return d;
}

const out = [];
for (const run of JSON.parse(runsJson)) {
  const { P, bars } = chartOf(run.minutes), d = payload(run.minutes, bars, run.block);
  for (const [i, e] of Object.entries(run.edit || {})) Object.assign(d.profiles[i], e);
  for (const p of d.profiles) for (const k of Object.keys(p)) if (p[k] === '__none__') delete p[k];
  const sp = 8, first = run.first ? bars.findIndex((b) => b.t === ct(run.first[0])) + run.first[1] : 0;
  const ts = { logicalToCoordinate: (i) => (i - first) * sp, options: () => ({ barSpacing: sp }) };
  const series = { priceToCoordinate: (p) => (7100 - p) * 8 };
  const log = [];
  let path = [];
  const c = {
    fillStyle: '', strokeStyle: '', lineWidth: 1, font: '', textAlign: '', textBaseline: '', dash: [],
    save() {}, restore() {}, setLineDash(a) { this.dash = a; },
    beginPath() { path = []; }, moveTo(x, y) { path.push(['M', x, y]); }, lineTo(x, y) { path.push(['L', x, y]); }, closePath() { path.push(['Z']); },
    fill() { log.push(['fill', path, this.fillStyle]); },
    stroke() { log.push(['stroke', path, this.strokeStyle, this.lineWidth, this.dash]); },
    fillRect(x, y, w, h) { log.push(['rect', x, y, w, h, this.fillStyle]); },
    strokeRect(x, y, w, h) { log.push(['srect', x, y, w, h, this.strokeStyle, this.lineWidth]); },
    fillText(t, x, y) { log.push(['text', t, x, y, this.fillStyle, this.font]); },
  };
  const set = { ...DEFAULTS, ...run.set };
  for (const k of Object.keys(set)) if (set[k] === '__none__') delete set[k];
  g.drawTpo(c, { width: 100000, height: 2000 }, { timeScale: () => ts }, series, { tpo: d, bars, periodMs: P, set });
  out.push(log);
}
console.log(JSON.stringify({ logs: out, width: g.TPO_WIDTH }));
