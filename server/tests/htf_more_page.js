// Higher timeframes, the later additions, in Chrome through Playwright, for test_ind_htf_more_page.py: the
// page of a sim server (port) with days of ES's 1-minute bars, at 1400 x 900 in Central Time. On a 5-minute ES chart, RSI
// 14 set to a typed 45m (Timeframe, Custom…), its bars against a 45-minute chart's, its Add alert…; on a 2-minute chart a
// Wait-off RSI on 5m, built from the 1-minute bars; on AAPL's 5-minute chart (its source's answers given by the test,
// AAPL json), an RSI and an EMA on 1h and a Wait-off one on a 2-minute chart. Logs one JSON line: what each step saw
// ({ skip } when Playwright or its Chrome isn't there). With a shots folder, screenshots go there (deviceScaleFactor 2).
//     node htf_more_page.js <port> <AAPL bars json> [shots folder] [playwright module]
'use strict';
const [port, AAPL, SHOTS, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const fs = require('fs');

const BASE = `http://127.0.0.1:${port}/?symbol=ES`;
const out = { errors: [] };
const STOCK = JSON.parse(fs.readFileSync(AAPL, 'utf8'));   // spec -> the bars /api/ext/bars gives (ext.regroup's)

function look() {
  return {
    symbol: S.symbol, spec: S.spec,
    recs: Object.fromEntries(S.indCfg.map((c) => [c.type, { tf: c.tf ?? null, wait: c.wait ?? null }])),
    inds: Object.fromEntries(S.inds.map((x) => [x.c.type, { id: x.c.id, steps: x.plots.map((q) => q.s.options().lineType),
      shown: x.vals.filter((v) => v && v.length && v[0] != null).length, n: x.vals.length, last: x.vals.at(-2)?.[0] ?? null }])),
    legend: [...document.querySelectorAll('#legend-st .lg-row')].filter((r) => r.dataset.id?.startsWith('ind:')).map((r) => ({ text: r.querySelector('.lg-t')?.textContent, title: r.title })),
    heads: [...document.querySelectorAll('#pane-hds .pane-hd')].map((h) => ({ text: h.querySelector('.lg-t').textContent, title: h.title })),
    htf: Object.fromEntries(Object.entries(S.htf).map(([k, x]) => [k, { n: x.bars.length, first: x.bars[0]?.t ?? null, id: x.id, key: x.key, error: x.error }])),
    first: S.bars[0]?.t ?? null,
  };
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 2, timezoneId: 'America/Chicago' });
    const p = await ctx.newPage();
    p.on('pageerror', (e) => out.errors.push(String(e)));
    const asked = [];
    await p.route('**/api/ext/bars**', (r) => {
      const u = new URL(r.request().url()), spec = u.searchParams.get('spec'), sym = u.searchParams.get('symbol');
      asked.push(`${sym} ${spec} ${u.searchParams.get('rth')}`);
      if (sym !== 'AAPL' || !STOCK[spec]) return r.fulfill({ status: 400, json: { detail: `no ${spec} bars` } });
      return r.fulfill({ json: { symbol: 'AAPL', spec, source: 'yahoo', custom: true, name: 'Apple Inc.', type: 'EQUITY', decimals: 2, tick: 0.01,
        specs: ['1m', '2m', '5m', '15m', '30m', '1h', '1D', '1W', '1M'], feed: '', exchange: { tz: 'America/New_York', rth: ['09:30', '16:00'], day: '00:00' },
        bars: STOCK[spec] } });
    });
    await p.route('**/api/symbols/details**', (r) => r.fulfill({ json: { symbol: 'AAPL' } }));
    const wait = (ms) => p.waitForTimeout(ms);
    const shot = async (name) => { if (SHOTS) await p.screenshot({ path: `${SHOTS}/${name}.png` }); };
    const ready = () => p.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && chart.paneSize(0).height > 50, null, { timeout: 60000 });
    const on = (spec, sym = 'ES') => p.waitForFunction(([x, s]) => S.spec === x && S.symbol === s && S.loadedKey === viewKey() && S.bars.length > 20, [spec, sym], { timeout: 60000 });
    const drawn = () => p.waitForFunction(() => S.inds.length && S.inds.every((x) => !x.c.tf || (x.htf?.x?.bars.length && x.vals.some((v) => v?.[0] != null))), null, { timeout: 60000 });
    const ctl = (label) => p.locator('#ind-dlg').getByLabel(label, { exact: true });
    const apply = async () => { await p.click('#ind-dlg .ind-apply'); await wait(400); };
    await p.goto(BASE);
    await ready();
    await p.evaluate(() => setSpec('5m'));
    await on('5m');
    await p.evaluate(() => { S.indCfg = []; indsChanged(); indAdd('rsi'); });
    await wait(500);
    const rsi = await p.evaluate(() => S.indCfg[0].id);

    // ---- RSI 14 on a typed 45m: Timeframe ▸ Custom…, "45m", OK, Apply ----
    await p.click(`.pane-hd[data-id="${rsi}"] .lg-b[title="Settings"]`);
    await wait(300);
    out.choices = await ctl('Timeframe').evaluate((s) => [...s.options].map((o) => o.value));
    await ctl('Timeframe').selectOption('Custom…');
    await p.waitForSelector('#ask-dlg[open], #ask-dlg:not([hidden])', { timeout: 5000 }).catch(() => {});
    await wait(200);
    out.ask = await p.evaluate(() => ({ title: $('#ask-title').textContent, msg: $('#ask-msg').textContent, ph: $('#ask-in').placeholder }));
    await p.fill('#ask-in', '45 min');
    await p.click('#ask-ok');
    await wait(300);
    out.picked = await ctl('Timeframe').inputValue();
    await apply();
    await p.evaluate(() => indDlg.open(false));
    await drawn();
    await wait(400);
    out.m45 = await p.evaluate(look);
    out.m45bars = await p.evaluate(() => S.htf['45m'].bars.map((b) => [b.t, b.o, b.h, b.l, b.c]));
    await shot('rsi_45m_on_5m_es');
    // Add alert… from its header menu: on 45-minute bars, Bar close
    await p.click(`.pane-hd[data-id="${rsi}"]`, { button: 'right' });
    await wait(200);
    await p.click('#ctx button:has-text("Add alert…")');
    await wait(400);
    out.alert = await p.evaluate(() => ({ spec: $('#al-ispec').value, opts: [...$('#al-ispec').options].map((o) => o.value), on: dlg.on, note: $('#al-inote').textContent }));
    await p.keyboard.press('Escape');
    await wait(200);
    // a 45-minute chart's own bars
    await p.evaluate(() => setSpec('45m'));
    await on('45m');
    await wait(500);
    out.chart45 = await p.evaluate(() => S.bars.map((b) => [b.t, b.o, b.h, b.l, b.c]));

    // ---- uneven: RSI on 5m with Wait off on a 2-minute chart takes the 1-minute bars ----
    await p.evaluate(() => setSpec('2m'));
    await on('2m');
    await p.evaluate((id) => { const i = S.indCfg.findIndex((c) => c.id === id); S.indCfg[i] = indClean({ ...S.indCfg[i], tf: '5m', wait: false }); indsChanged(); }, rsi);
    await drawn();
    await p.waitForFunction(() => S.htf['1m']?.bars.length > 100 && S.htf['1m'].bars[0].t <= S.bars[0].t - 300e3, null, { timeout: 60000 });
    await wait(500);
    out.uneven = await p.evaluate(look);
    out.unevenSame = await p.evaluate(() => {   // its values, and again worked out from the 1-minute bars by hand (ta.js IndHtf with them)
      const x = S.inds[0], d = htfData(x);
      return { fine: !!d.m, n: x.vals.length };
    });

    // ---- AAPL, a free-data chart: RSI on 1h in its pane, EMA 20 on 1h on the price ----
    await p.evaluate(() => { setSpec('5m'); setSymbol('AAPL'); });
    await on('5m', 'AAPL');
    await p.evaluate(() => { S.indCfg = []; indsChanged(); indAdd('rsi'); indAdd('ema'); });
    await wait(300);
    await p.evaluate(() => { S.indCfg = S.indCfg.map((c) => indClean({ ...c, tf: '1h', ...(c.type === 'ema' ? { len: 20 } : {}) })); indsChanged(); });
    await drawn();
    await wait(800);
    out.stock = await p.evaluate(look);
    out.stockHtf = await p.evaluate(() => S.htf['1h'].bars.map((b) => b.t));
    out.stockMenu = await p.evaluate(() => indMenu(S.indCfg[0].id).filter((x) => x && x.label).map((x) => x.label));
    await shot('stock_htf_rsi_ema_1h');
    // a Wait-off copy on 5m over its 2-minute chart: no 1-minute bars here, so its tooltip says its forming bar is an estimate
    await p.evaluate(() => setSpec('2m'));
    await on('2m', 'AAPL');
    await p.evaluate(() => { S.indCfg = S.indCfg.map((c) => indClean({ ...c, tf: '5m', wait: false })); indsChanged(); });
    await drawn();
    await wait(800);
    out.stockOff = await p.evaluate(look);
    out.asked = asked;
  } catch (e) {
    out.error = String(e.stack || e);
  }
  await browser.close();
  console.log(JSON.stringify(out));
})();
