// Save data (CSV) in Chrome through Playwright, for test_export_page.py: the page of its sim server (port), walked as the
// owner would: a chart full of studies saved and held to what it draws, other timeframes and hours, a stock and a ratio
// (their bars given by the test), part of the chart, dates before the loaded bars with and without the lines, an answer cut
// short and one stopped, files cut at their limits, dates typed by the keyboard, a replay, saves while trades come, a chart
// holding the most bars it can, a phone by touch, the other three files, layouts of two and four charts, the keys. What the chart had is taken in the same moment as the file: a listener on
// the form's submit, before the page's own. Each file is written to the shots folder's `files`. Logs one JSON line ({ skip }
// when Playwright or its Chrome isn't there).
//     node export_page.js <port> <shots folder> [only: a section's name]
'use strict';
const fs = require('fs'), path = require('path');
const [port, SHOTS, ONLY] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const FILES = path.join(SHOTS, 'files');
fs.mkdirSync(FILES, { recursive: true });
const out = { errors: [], files: {}, took: {} };

// A free-data chart's answer (/api/ext/bars): AAPL's 5m bars of two New York days, a ratio's daily ones
function extAnswer(url) {
  const q = new URL(url).searchParams, sym = q.get('symbol'), spec = q.get('spec'), bars = [], day = 86400e3;
  const base = { symbol: sym, spec, exchange: { tz: 'America/New_York', rth: ['09:30', '16:00'], day: '00:00' }, specs: ['1m', '5m', '15m', '30m', '1h', '1D', '1W', '1M'], feed: '', custom: true };
  if (sym.includes('/')) {   // 60 trading days, stamped 17:00 CT the evening before, as the app stamps them
    for (let t = Date.UTC(2026, 8, 20, 22), k = 0; k < 60; t += day) {
      const at = t >= Date.UTC(2026, 10, 1, 12) ? t + 3600e3 : t;   // (CST from Nov 1)
      if ([5, 6].includes(new Date(t).getUTCDay())) continue;
      const c = 0.276 + Math.sin(k) / 1000;
      bars.push({ t: at, o: c, h: c + 0.0011, l: c - 0.0007, c: c + 0.0004, v: 0, seq: (k += 1) });
    }
    return { ...base, source: 'formula', name: sym, type: 'formula', decimals: 6, tick: 0.000001, bars };
  }
  if (spec === '1M') {   // a much-split stock's months since 1999, its oldest prices divided by every split (short floats, as Yahoo's)
    for (let m = 0; m < 335; m++) {
      const c = 0.0416 * 1.0245 ** m, f = (x) => Math.fround(x);
      bars.push({ t: Date.UTC(1999, 1 + m, 1) - 3600e3, o: f(c), h: f(c * 1.19), l: f(c * 0.9), c: f(c * 1.03), v: 1e6 + m, seq: m + 1 });
    }
    return { ...base, source: 'yahoo', name: 'NVIDIA', type: 'stock', decimals: 2, tick: 0.01, bars };
  }
  for (const d of [14, 15]) {
    for (let i = 0; i < 78; i++) { const c = 210 + d + Math.round(Math.sin(i) * 100) / 100; bars.push({ t: Date.UTC(2026, 11, d, 14, 30) + i * 300e3, o: c, h: c + 0.5, l: c - 0.25, c: +(c + 0.13).toFixed(2), v: 1000 + i, seq: bars.length + 1 }); }
  }
  return { ...base, source: 'yahoo', name: 'Apple Inc.', type: 'stock', decimals: 2, tick: 0.01, bars };
}

// In the page: the chart as it is now. want: { column header: [kind, ...] }, where its values are
function chartNow(want = {}) {
  const at = ([kind, a, b, f]) => {
    const s = kind === 'ind' ? S.inds.find((x) => x.c.type === a).plots[b].s : kind === 'vw' ? S.vwx[a].lines[b] : kind === 'cmp' ? cmpLines[0].series : kind === 'hema' ? S.hx.hema.line : altSeries;
    const by = new Map(s.data().map((p) => [p.time, p]));
    return S.bars.map((x) => { const p = by.get(timeOf(x)); return p == null || p.color === 'rgba(0, 0, 0, 0)' ? null : p[f || 'value'] ?? null; });
  };
  return { spec: S.spec, dec: inst().decimals, n: S.bars.length, replay: S.replay ? S.replay.at : null, forming: S.replay ? null : htfChartEnd(S.bars.length - 1),
    bars: S.bars.map((b) => [b.t, b.o, b.h, b.l, b.c, b.v, b.nd && !b.d ? null : b.d ?? null]), ends: S.bars.map((b, i) => htfChartEnd(i)),
    lines: Object.fromEntries(Object.entries(want).map(([h, w]) => [h, at(w)])) };
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  let at = '';   // the section under way, for an error's sake
  const shot = (page, name) => page.screenshot({ path: path.join(SHOTS, `export_${name}.png`) });
  async function open({ width = 2000, height = 1590, touch = false, keep = {}, url = '/?symbol=ES' } = {}) {
    const ctx = await browser.newContext({ viewport: { width, height }, serviceWorkers: 'block', timezoneId: 'America/Chicago', acceptDownloads: true, isMobile: touch, hasTouch: touch, deviceScaleFactor: touch ? 2 : 1 });
    await ctx.route('**/api/ext/bars**', (r) => r.fulfill(r.request().url().includes('ZZZZ') ? { status: 404, json: { detail: 'no data for ZZZZ' } } : { json: extAnswer(r.request().url()) }));
    await ctx.addInitScript((k) => {
      for (const [a, b] of Object.entries(k)) if (localStorage.getItem(a) === null) localStorage.setItem(a, b);
      window.__wsOpenedAtStart = localStorage.getItem('wsOpened');
      window.__want = {};
      document.addEventListener('submit', (e) => { if (e.target.closest('#csv-dlg') && window.__chartNow) window.__now = window.__chartNow(window.__want); }, true);
    }, keep);
    await ctx.addInitScript({ content: `window.__chartNow = ${chartNow.toString()};` });
    const page = await ctx.newPage(), d = { ctx, page, got: [] };
    page.on('pageerror', (e) => out.errors.push(`${at}: ${e.message}`));
    page.on('download', (x) => d.got.push(x));
    d.settled = () => page.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && S.loadedKey === viewKey() && !!localStorage.getItem('wsId')
      && localStorage.getItem('wsOpened') === window.__wsOpenedAtStart, null, { timeout: 60000 });
    d.chart = async (sym, spec, rth = false) => {   // another symbol, timeframe or hours, loaded
      await page.evaluate(([a, b, c]) => { setRth(c); setSymbol(a); setSpec(b); }, [sym, spec, rth]);
      await page.waitForFunction(([a, b, c]) => S.symbol === a && S.spec === b && S.rth === c && S.loadedKey === viewKey() && S.bars.length > 5, [sym, spec, rth], { timeout: 60000 });
      await page.waitForTimeout(700);
    };
    d.open = async (what = 'bars') => { await page.evaluate((w) => chartExport.open(w), what); await page.waitForSelector('#csv-dlg:not([hidden])'); };
    d.say = () => page.evaluate(() => { const t = (s) => document.querySelector(s)?.textContent ?? null; return { phase: document.querySelector('#csv-dlg').hidden ? 'closed' : document.querySelector('#csv-dlg').dataset.phase,
      older: t('#csv-older'), file: t('#csv-file'), err: t('#csv-err'), off: document.querySelector('#csv-go')?.disabled ?? null, notes: [...document.querySelectorAll('#csv-dlg .csv-note')].map((x) => x.textContent), toast: t('#toast') }; });
    // Save CSV: the file that comes, as text, with what the chart had at that moment
    d.save = async (key, { ms = 60000, moment = true } = {}) => {
      const n = d.got.length, t0 = Date.now();
      await page.click('#csv-go');
      while (d.got.length === n && Date.now() - t0 < ms) {
        await page.waitForTimeout(50);
        const s = await d.say();
        if (s.phase === 'choose' && s.err) throw new Error(`${at} ${key}: ${s.err}`);
      }
      if (d.got.length === n) throw new Error(`${at} ${key}: no file in ${ms} ms, ${JSON.stringify(await d.say())}`);
      out.took[key] = Date.now() - t0;
      await d.keep(key, moment);
    };
    d.keep = async (key, moment = true) => {
      const x = d.got.at(-1), file = path.join(FILES, `${key}.csv`);
      await x.saveAs(file);
      await page.waitForTimeout(80);
      out.files[key] = { name: x.suggestedFilename(), file, now: moment ? await page.evaluate(() => window.__now || null) : null, after: await d.say() };
    };
    d.close = () => page.evaluate(() => { if (!document.querySelector('#csv-dlg').hidden) document.querySelector('#csv-dlg .ind-close').click(); });
    d.dates = async (from, to) => { await page.fill('.csv-dates input[data-k=from]', from); if (to) await page.fill('.csv-dates input[data-k=to]', to); await page.waitForTimeout(450); };
    d.lines = (on) => page.setChecked('#csv-lines input', on);
    d.freeze = (on = true) => page.evaluate((o) => { window.__applyBars ||= applyBars; window.applyBars = o ? () => {} : window.__applyBars; }, on);   // no trades on the chart meanwhile
    await page.goto(`http://127.0.0.1:${port}${url}`);
    await d.settled();
    await page.waitForTimeout(1200);
    return d;
  }
  // The studies of a page, all off but these: kinds of indicators, then switches
  const studies = (page, inds, on = {}) => page.evaluate(([list, st]) => {
    for (const k of Object.keys(S.st)) if (typeof S.st[k] === 'boolean' && S.st[k] && k !== '_preset') { S.st[k] = false; studiesChanged(k); }
    S.indCfg = []; indsChanged();
    for (const c of cmpList()) cmpRemove(c);   // (an earlier page's, from the workspace)
    for (const t of list) indAdd(t);
    indDlg.close?.();
    document.querySelector('#ind-dlg:not([hidden]) .ind-close')?.click();
    for (const [k, v] of Object.entries(st)) { S.st[k] = v; studiesChanged(k); }
  }, [inds, on]);

  const SECTIONS = {
    async equals() {   // 1: a chart full of studies
      const d = await open(), { page } = d;
      await studies(page, ['ema', 'boll', 'rsi', 'macd', 'supertrend', 'sma'], { ve: true, orng: true, hema: true });
      await page.evaluate(() => {
        S.vwSet = { ...S.vwSet, ve: vwClean({ ...vwOf('ve'), bands: [{ on: true, m: 1 }, { on: true, m: 2.5 }, { on: false, m: 3 }] }, 've') }; vwSave(); vwRender(true);
        S.orSet = { ...S.orSet, orng: orClean({ ...orOf('orng'), days: 20, extOn: true, ext: [1] }, 'orng') }; orShowAll(); orRender();
        hideStudy(`ind:${S.indCfg.find((c) => c.type === 'sma').id}`, true);
        cmpAdd('NQ');
        S.cs.dataWin = true; csChanged('dataWin');
      });
      await page.waitForFunction(() => cmpLines[0]?.bars.length > 100 && S.hx.hema.data && !S.orm.busy && !S.orm.more | S.orx.orng?.days?.length >= 10, null, { timeout: 60000 }).catch(() => {});
      await page.waitForTimeout(2500);
      const ind = (t, b, f) => ['ind', t, b, f];
      await page.evaluate((w) => { window.__want = w; }, { 'VWAP (session)': ['vw', 've', 'v'], 'VWAP (session) +1 SD': ['vw', 've', 'u1'], 'VWAP (session) -1 SD': ['vw', 've', 'l1'], 'VWAP (session) +2.5 SD': ['vw', 've', 'u2'],
        'VWAP (session) -2.5 SD': ['vw', 've', 'l2'], 'HTF EMA(60 Minute,21)': ['hema'], 'EMA 21': ind('ema', 0), 'Bollinger 14 2 Upper': ind('boll', 0), 'Bollinger 14 2 Middle': ind('boll', 1), 'Bollinger 14 2 Lower': ind('boll', 2),
        'SuperTrend 10 3 Up trend': ind('supertrend', 0), 'SuperTrend 10 3 Down trend': ind('supertrend', 1), 'RSI 14 3 RSI': ind('rsi', 0), 'RSI 14 3 Avg': ind('rsi', 1),
        'MACD 12 26 9 MACD': ind('macd', 0), 'MACD 12 26 9 Signal': ind('macd', 1), 'MACD 12 26 9 Histogram': ind('macd', 2), 'NQ (compared)': ['cmp'] });
      out.defs = await page.evaluate(() => S.inds.map((x) => [x.c.type, x.plots.map((p) => indPlotLabel(IND_DEFS[x.c.type], p.pl))]));
      await page.keyboard.press('Alt+Shift+S');
      await page.waitForSelector('#csv-dlg:not([hidden])');
      await page.waitForTimeout(500);
      await shot(page, 'pc');
      await page.click('#csv-choose');
      await page.waitForTimeout(200);
      out.groups = await page.evaluate(() => ({ rows: [...document.querySelectorAll('#csv-groups .csv-opt')].map((x) => [x.querySelector('label').textContent, x.querySelector('.csv-n').textContent]), not: document.querySelector('#csv-groups p')?.textContent || '' }));
      await shot(page, 'pc_choose');
      const ticks = () => page.evaluate(() => [[...document.querySelectorAll('#csv-groups input')].filter((i) => i.checked).length, document.querySelector('#csv-lines .csv-n').textContent, getComputedStyle(document.querySelector('#csv-groups')).maxHeight]);
      out.ticks = [await ticks()];
      if (await page.locator('#csv-groups button').count()) for (const b of ['None', 'All']) { await page.click(`#csv-groups button:text-is("${b}")`); out.ticks.push(await ticks()); }
      await d.save('full');
      // the data window under the crosshair, on 20 bars over the view: its cells' texts, and the bar they are of
      out.dwin = await page.evaluate(async () => {
        const r = chart.timeScale().getVisibleLogicalRange(), i0 = Math.max(0, Math.ceil(r.from)), i1 = S.bars.length - 6, box = $('#chart').getBoundingClientRect(), got = [];
        for (let k = 0; k < 20; k++) got.push(Math.round(i0 + (i1 - i0) * k / 19));
        return { idx: got, x: got.map((i) => box.left + chart.timeScale().logicalToCoordinate(i)), y: box.top + ppTop() + ppSize().height / 2 };
      });
      out.dwin.cells = [];
      for (let k = 0; k < 20; k++) {
        await page.mouse.move(out.dwin.x[k], out.dwin.y);
        await page.waitForTimeout(60);
        out.dwin.cells.push(await page.evaluate(() => [S.bars[S.hoverIdx]?.t, [...document.querySelectorAll('#dwin > span')].map((s) => [s.querySelector('i')?.textContent || '', s.querySelector('b').textContent])]));
      }
      // one study left out of it, and a file with none
      await d.open();
      await page.click('#csv-choose');
      await page.click('#csv-groups label:has-text("MACD 12 26 9")');
      await d.save('less');
      await d.open();
      await d.lines(false);
      await d.save('plain');
      await page.evaluate(() => local.del('csvLines'));
      // the other kinds of plot: levels, a line drawn bars back, one over its last bars only, candles, dots
      await studies(page, ['pivots', 'ichimoku', 'linreg', 'cvd', 'psar', 'volma', 'adx']);
      await page.waitForTimeout(500);
      out.kinds = await page.evaluate(() => { const w = {}; for (const x of S.inds) x.plots.forEach((p, k) => { if (p.show) w[`${indTitle(x.c)}${x.plots.filter((o) => o.show).length > 1 ? ` ${indPlotLabel(IND_DEFS[x.c.type], p.pl)}` : ''}`] = ['ind', x.c.type, k, x.c.type === 'cvd' ? 'close' : 'value']; }); window.__want = w; return Object.keys(w); });
      await d.open(); await d.save('kinds');
      await d.ctx.close();
    },
    async others() {   // 2: regular hours, a day a bar, trades a bar, Heikin Ashi
      const d = await open({ width: 1400, height: 900 }), { page } = d;
      await studies(page, ['ema']);
      await page.evaluate(() => { window.__want = { 'EMA 21': ['ind', 'ema', 0] }; });
      await d.chart('ES', '5m', true);
      await d.open(); await d.save('rth');
      await d.chart('ES', '1D');
      await d.open(); await d.save('daily');
      out.files.daily.axis = await page.evaluate(() => S.bars.map((b) => tradeDate(b.t)));
      await d.chart('ES', '100t');
      await d.open(); await d.save('ticks');
      await d.chart('ES', '5m');
      await page.evaluate(() => { S.cs.style = 'ha'; csChanged('style'); window.__want = { 'EMA 21': ['ind', 'ema', 0], ...Object.fromEntries(['open', 'high', 'low', 'close'].map((f) => [`HA ${f}`, ['ha', 0, 0, f]])) }; });
      await page.waitForFunction(() => altSeries?._style === 'ha');
      await d.open(); await d.save('ha');
      await page.evaluate(() => { S.cs.style = 'candles'; csChanged('style'); });
      await d.ctx.close();
    },
    async free() {   // 3: a stock and a ratio
      const d = await open({ width: 1400, height: 900 }), { page } = d;
      await studies(page, []);
      await d.chart('AAPL', '5m');
      await d.open(); await d.save('stock');
      await d.open(); await d.dates('2026-12-01', '2026-12-31');
      out.stockSay = await d.say();
      await d.save('stockDates');
      await d.close();
      await d.chart('VIXM/VIXY', '1D');
      await d.open(); await d.save('ratio');
      await d.close();
      await d.chart('NVDA', '1M');
      await studies(page, ['ema']);
      await d.open(); await d.save('split');
      await page.evaluate(() => { setSymbol('ZZZZ'); });
      await page.waitForFunction(() => /no data/.test(S.loadNote), null, { timeout: 20000 });
      await d.open(); await page.waitForTimeout(300);
      out.noData = await d.say();
      await shot(page, 'no_data');
      await d.close();
      await d.chart('ES', '5m');
      await d.ctx.close();
    },
    async view() {   // 4: the bars in view
      const d = await open({ width: 1400, height: 900 }), { page } = d;
      await studies(page, []);
      await d.freeze();
      await page.evaluate(() => chart.timeScale().setVisibleLogicalRange({ from: 100, to: 150 }));
      await page.waitForTimeout(400);
      await d.open(); await page.check('input[name=csv-which][value=view]');
      out.viewSay = await page.evaluate(() => document.querySelectorAll('#csv-dlg .csv-n')[1].textContent);
      await d.save('view');
      await page.evaluate(() => {   // scrolled past the last bar (the library keeps a bar on the screen, so said here)
        const real = chart.timeScale.bind(chart), far = () => ({ from: S.bars.length + 5, to: S.bars.length + 100 });
        chart.timeScale = () => new Proxy(real(), { get: (t, k) => (k === 'getVisibleLogicalRange' ? far : typeof t[k] === 'function' ? t[k].bind(t) : t[k]) });
      });
      await d.open(); await page.check('input[name=csv-which][value=view]');
      out.viewNone = await d.say();
      await d.close();
      await d.ctx.close();
    },
    async older() {   // 5 and 7: dates before the loaded bars, lines off; an answer cut short, one stopped
      const d = await open({ width: 1400, height: 900 }), { page } = d;
      await studies(page, []);
      for (const [spec, rth, key] of [['5m', false, 'older5m'], ['5m', true, 'older5mRth'], ['1D', false, 'older1D'], ['1W', false, 'older1W'], ['1h', false, 'older1h'], ['15s', false, 'older15s'], ['16r', false, 'older16r']]) {
        await d.chart('ES', spec, rth);
        await d.open();
        await d.dates(key === 'older16r' ? '2026-12-14' : '2026-10-12', '2026-12-17');
        const say = await d.say();
        await d.save(key);
        out.files[key].say = say;
        await d.close();
      }
      await d.chart('ES', '5m');
      await d.open(); await d.dates('2020-01-06', '2026-12-10');   // from before anything stored
      await d.save('olderAll');
      await shot(page, 'done_note');
      await d.close();
      // no last line: no file, the message, the choices back
      await d.open(); await d.dates('2026-10-12', '2026-12-17');
      await page.route('**/api/export/bars**', async (r) => { const a = await r.fetch(); await r.fulfill({ response: a, body: (await a.text()).split('\n').filter((x) => !x.includes('"end"')).join('\n'), headers: { 'content-type': 'application/x-ndjson' } }); });
      const n = d.got.length;
      await page.click('#csv-go');
      await page.waitForFunction(() => document.querySelector('#csv-err')?.textContent, null, { timeout: 20000 });
      out.cut = { ...(await d.say()), from: await page.inputValue('.csv-dates input[data-k=from]'), files: d.got.length - n };
      await shot(page, 'cut_short');
      await page.unroute('**/api/export/bars**');
      await page.route('**/api/export/bars**', (r) => r.fulfill({ status: 404, json: { detail: 'Not Found' } }));   // an older server
      await page.click('#csv-go');
      await page.waitForFunction(() => /update it/.test(document.querySelector('#csv-err')?.textContent), null, { timeout: 20000 });
      await page.unroute('**/api/export/bars**');
      // Stop in the middle: the first line came, the rest never does
      await page.evaluate(() => {
        const real = window.fetch;
        window.fetch = (u, o) => {
          if (!String(u).includes('/api/export/bars')) return real(u, o);
          window.fetch = real;
          const line = JSON.stringify({ bars: Array.from({ length: 500 }, (_, i) => [S.bars[0].t - (500 - i) * 300e3, 6900, 6901, 6899, 6900, 5, 1]) });
          return Promise.resolve(new Response(new ReadableStream({ start(c) { c.enqueue(new TextEncoder().encode(`${line}\n`)); o.signal.addEventListener('abort', () => { window.__aborted = true; c.error(new DOMException('x', 'AbortError')); }); } })));
        };
      });
      await page.click('#csv-go');
      await page.waitForFunction(() => document.querySelector('#csv-dlg').dataset.phase === 'work' && /500/.test(document.querySelector('#csv-count').textContent), null, { timeout: 10000 });
      out.work = await page.evaluate(() => ({ say: document.querySelector('#csv-say').textContent, count: document.querySelector('#csv-count').textContent, width: document.querySelector('.csv-bar i').style.width }));
      await shot(page, 'progress');
      await page.mouse.click(20, 400);   // outside it: nothing while it works
      out.workStays = (await d.say()).phase;
      await page.click('#csv-dlg .sheet-ft button');
      await page.waitForFunction(() => document.querySelector('#csv-dlg').dataset.phase === 'choose', null, { timeout: 5000 });
      out.stopped = { ...(await d.say()), aborted: await page.evaluate(() => window.__aborted), files: d.got.length - n };
      await d.save('afterStop');
      await d.close();
      await d.open(); await page.keyboard.press('Escape');
      out.escaped = (await d.say()).phase;
      await d.ctx.close();
    },
    async limits() {   // a file cut at its limit inside the first day asked for; dates before anything stored; an opening range not drawn on the days
      const d = await open({ width: 1400, height: 900 }), { page } = d;
      await studies(page, []);
      let url = '', limit = 0;
      await page.route('**/api/export/bars**', (r) => { url = r.request().url(); return r.continue({ url: limit ? url.replace(/limit=\d+/, `limit=${limit}`) : url }); });
      const rows = async () => JSON.parse((await (await page.request.get(url)).text()).trim().split('\n').at(-1)).rows;
      for (const [key, from, less] of [['cutFirst', '2026-11-24', 100], ['cutLater', '2026-11-20', 400]]) {   // (276 bars of 5m a day)
        limit = 0;
        await d.open(); await d.dates(from, '2026-12-17'); await d.save(`${key}Whole`); await d.close();
        limit = await rows() - less;
        await d.open(); await d.dates(from, '2026-12-17'); await d.save(key); await d.close();
      }
      await page.unroute('**/api/export/bars**');
      await studies(page, ['ema'], { orng: true });
      await page.evaluate(() => { S.orSet = { ...S.orSet, orng: orClean({ ...orOf('orng'), days: 1 }, 'orng') }; orShowAll(); orRender(); });
      await page.waitForFunction(() => !S.orm.busy && S.orx.orng?.days?.length, null, { timeout: 30000 }).catch(() => {});
      await page.waitForTimeout(800);
      out.before = {};
      for (const on of [true, false]) { await d.open(); await d.lines(on); await d.dates('2020-01-06', '2020-02-06'); out.before[on ? 'lines' : 'none'] = await d.say(); await shot(page, `before_all_${on ? 'lines' : 'none'}`); await d.close(); }
      await d.open(); await d.lines(true); await d.dates('2026-12-10', '2026-12-10');
      out.rangeSay = await page.evaluate(() => document.querySelector('#csv-lines .csv-n').textContent);
      await d.save('noRange'); await d.close();
      await d.ctx.close();
    },
    async cancel() {   // Cancel as the file is just begun; another timeframe while the older bars come
      const d = await open({ width: 1400, height: 900 }), { page } = d, n = d.got.length;
      await studies(page, ['ema'], { ve: true });
      const at = () => page.evaluate(() => ({ phase: document.querySelector('#csv-dlg').hidden ? 'closed' : document.querySelector('#csv-dlg').dataset.phase, bars: S.bars.length, until: !!S.older?.until, off: document.querySelector('#csv-go')?.disabled ?? null }));
      const saveThenCancel = async (ms) => {
        await page.evaluate((t) => { document.querySelector('#csv-go').click(); setTimeout(() => [...document.querySelectorAll('#csv-dlg .sheet-ft button')].find((b) => b.textContent === 'Cancel').click(), t); }, ms);
        await page.waitForTimeout(ms + 600);
        const soon = await at();
        await page.waitForTimeout(3000);
        const later = await at();
        await d.close();
        return [soon, later];
      };
      await d.open(); await d.lines(true); await d.dates('2026-10-12', '2026-12-17');
      out.cancelLines = await saveThenCancel(100);
      // lines off: the answer's first line came, the rest never does
      await page.evaluate(() => {
        window.__real = window.fetch;
        window.fetch = (u, o) => {
          if (!String(u).includes('/api/export/bars')) return window.__real(u, o);
          return Promise.resolve(new Response(new ReadableStream({ start(c) { o.signal.addEventListener('abort', () => { window.__aborted = true; c.error(new DOMException('x', 'AbortError')); }); } })));
        };
      });
      await d.open(); await d.lines(false); await d.dates('2026-10-12', '2026-12-17');
      out.cancelStream = [...await saveThenCancel(100), await page.evaluate(() => !!window.__aborted)];
      await page.evaluate(() => { window.fetch = (u, o) => { if (String(u).includes('/api/export/bars')) window.__sig = o.signal; return window.__real(u, o); }; });
      // range bars of three months, a session at a time: many seconds of work
      await d.chart('ES', '8r');
      await d.open(); await d.lines(false); await d.dates('2026-09-21', '2026-12-17');
      await page.click('#csv-go');
      await page.waitForFunction(() => parseInt(document.querySelector('#csv-count')?.textContent, 10) > 0, null, { timeout: 30000 });
      await page.evaluate(() => { setSpec('16r'); });
      await page.waitForFunction(() => document.querySelector('#csv-err')?.textContent, null, { timeout: 30000 });
      out.changed = { ...(await d.say()), dropped: await page.evaluate(() => window.__sig.aborted) };
      await page.waitForFunction(() => S.spec === '16r' && S.loadedKey === viewKey(), null, { timeout: 30000 });
      await d.dates('2026-12-14', '2026-12-17');
      await d.save('afterChange');
      out.cancelFiles = d.got.length - n;
      await d.close();
      await d.chart('ES', '5m');
      await d.ctx.close();
    },
    async typed() {   // dates by the keyboard, From then To; the alert log's count
      const d = await open({ width: 1400, height: 900 }), { page } = d;
      await d.chart('ES', '5m');   // (the workspace can have the page before's)
      await studies(page, []);
      const box = (k) => `.csv-dates input[data-k=${k}]`;
      const boxes = () => page.evaluate(() => [...document.querySelectorAll('.csv-dates input')].map((i) => i.value));
      const tab = async (k) => { for (let n = 0; n < 6 && await page.evaluate(() => document.activeElement.dataset.k) !== k; n++) await page.keyboard.press('Tab'); };   // on to that box, as a person does
      const range = async (from, to) => {   // both, a figure at a time; what the boxes hold on the way
        const way = [];
        await page.focus(box('from')); await page.keyboard.type(from, { delay: 40 }); await tab('to'); way.push(await boxes());
        await page.keyboard.type(to, { delay: 40 }); await page.waitForTimeout(400); way.push(await boxes());
        return way;
      };
      const says = async () => ({ ...(await d.say()), boxes: await boxes(), counts: await page.evaluate(() => [...document.querySelectorAll('#csv-dlg .csv-n')].map((x) => x.textContent)) });
      await d.open(); await range('12142026', '12152026');
      out.typedBars = await range('12172026', '12182026');
      await shot(page, 'later_range');
      await d.save('typedBars');
      await d.open(); await range('12172026', '12152026');   // the wrong way round
      out.typedBack = [await says()];
      await page.focus('#csv-go'); await page.waitForTimeout(100);
      out.typedBack.push(await says());
      await range('12172026', '12152026'); await page.keyboard.press('Enter');
      for (let k = 0; k < 100 && d.got.length < 2; k++) await page.waitForTimeout(50);
      if (d.got.length === 2) await d.keep('typedEnter');
      await d.close();
      // each figure of a year, one too many, a day the month has not: a sentence, never the browser's words
      await d.open(); await range('12142026', '12152026');
      await page.focus(box('from'));
      out.typing = [];
      for (const c of '10122026') { await page.keyboard.type(c); await page.waitForTimeout(260); const s = await d.say(); out.typing.push([c, (await boxes())[0], s.file, s.older, s.err]); }
      await page.keyboard.type('20266', { delay: 40 }); await page.waitForTimeout(300);
      out.year5 = { half: await says() };
      await page.focus(box('to')); await page.waitForTimeout(100);
      out.year5.left = await says();
      await page.keyboard.type('12312026', { delay: 40 }); await page.evaluate(() => document.activeElement.blur()); await page.focus(box('to')); await page.keyboard.type('11152026', { delay: 40 }); await page.waitForTimeout(300);
      out.throughFeb31 = await boxes();
      await d.close();
      // the alert log: how many, before it is saved
      await d.open('log'); await page.waitForTimeout(400);
      out.logCounts = [await says()];
      await range('12142026', '12152026'); out.typedLog = await range('12172026', '12182026');
      out.logCounts.push(await says());
      await shot(page, 'log_none');
      await range('11242026', '12102026'); await page.waitForTimeout(300);
      out.logCounts.push(await says());
      await d.save('logCounted');
      await d.open('log'); await page.check('#csv-dlg input[type=checkbox]'); await range('11242026', '12102026'); await page.waitForTimeout(300);
      out.logCounts.push(await says());
      await shot(page, 'log_count');
      await d.save('logCountedEs');
      // the server out of reach; then another choice: what was said of the one before is gone
      await d.open('log'); await page.waitForTimeout(400);
      await page.route('**/api/export/alert-events**', (r) => r.abort());
      await page.click('#csv-go');
      await page.waitForFunction(() => document.querySelector('#csv-err')?.textContent, null, { timeout: 10000 });
      out.logUnreached = [await d.say()];
      await page.unroute('**/api/export/alert-events**');
      await page.check('input[name=csv-ev][value=dates]'); await page.waitForTimeout(300);
      out.logUnreached.push(await d.say());
      await d.close();
      await d.ctx.close();
    },
    async back() {   // 6: dates before the loaded bars with the lines: the chart loads back
      const d = await open({ width: 1400, height: 900 }), { page } = d;
      await d.chart('ES', '5m');
      await studies(page, ['ema', 'rsi'], { ve: true, hema: true, dsma: true });
      await page.waitForTimeout(1500);
      await d.freeze();
      const where = () => page.evaluate(() => { const r = chart.timeScale().getVisibleLogicalRange(); return [S.bars[Math.round(r.from)]?.t, Math.round((r.to - r.from) * 100) / 100, S.bars.length]; });
      await page.evaluate(() => chart.timeScale().setVisibleLogicalRange({ from: 1200, to: 1350 }));
      await page.waitForTimeout(500);
      out.backWas = await where();
      await d.open(); await d.dates('2026-11-16', '2026-12-11');
      out.backSay = await d.say();
      const want = { 'VWAP (session)': ['vw', 've', 'v'], 'EMA 21': ['ind', 'ema', 0], 'HTF EMA(60 Minute,21)': ['hema'], 'RSI 14 3 RSI': ['ind', 'rsi', 0], 'RSI 14 3 Avg': ['ind', 'rsi', 1] };
      await page.evaluate((w) => { const real = trimBars; window.trimBars = () => { window.__full ||= window.__chartNow(w); real(); }; }, want);   // the chart loaded back, as it is let go again
      await d.save('back');
      out.backNow = await where();
      out.files.back.now = await page.evaluate(() => window.__full || null);
      // Stop on the way back, with an answer still coming: as it was too
      await d.open(); await d.dates('2026-10-12', '2026-12-11');
      await page.click('#csv-go');
      await page.waitForFunction(() => S.bars.length > 5000 && S.older.busy, null, { timeout: 30000, polling: 20 });
      await page.click('#csv-dlg .sheet-ft button:text-is("Stop")');
      await page.waitForFunction(() => document.querySelector('#csv-dlg').dataset.phase === 'choose', null, { timeout: 5000 });
      await page.waitForTimeout(2500);
      out.backStopped = [...await where(), await page.evaluate(() => [S.barCap, S.older.until, S.loadNote])];
      await d.close();
      // and it still goes back when asked to
      out.backAgain = await page.evaluate(() => new Promise((r) => { const t = S.bars[0].t - 5 * 86400e3; olderUntil(() => S.bars[0].t <= t, () => r(S.bars.length), () => r('no')); }));
      await d.ctx.close();
    },
    async replay() {   // 8: nothing after the replay clock
      const d = await open({ width: 1400, height: 900 }), { page } = d;
      await studies(page, ['ema']);
      await page.evaluate(() => replayStart(Date.parse('2026-12-17T10:02:00-06:00')));
      await page.waitForFunction(() => S.replay && !S.replay.busy && S.bars.length > 50 && S.bars.at(-1).t < S.replay.at, null, { timeout: 60000 });
      await page.waitForTimeout(800);
      await d.open(); await d.save('replay');
      await d.open(); await d.dates('2026-10-12', '2026-12-31');
      out.replaySay = await d.say();
      await d.save('replayLines');
      await d.close();
      await d.open(); await d.lines(false); await d.dates('2026-10-12', '2026-12-31');
      await d.save('replayDates');
      await d.close();
      await page.evaluate(() => { local.del('csvLines'); replayExit(); });
      await d.ctx.close();
    },
    async live() {   // 9: while trades come, the last row is of one moment; an opening range and a 1h copy never keep it waiting
      const d = await open({ width: 1400, height: 900 }), { page } = d;
      await d.chart('ES', '1m');
      await studies(page, ['ema', 'rsi'], { orng: true });
      await page.evaluate(() => { const c = S.indCfg.find((x) => x.type === 'rsi'); S.indCfg[S.indCfg.indexOf(c)] = indClean({ ...c, tf: '1h' }); indsChanged(); });
      await page.waitForTimeout(2500);
      out.liveTrades = await page.evaluate(async () => { const a = S.bars.at(-1).v + S.bars.length; await new Promise((r) => setTimeout(r, 6000)); return S.bars.at(-1).v + S.bars.length !== a; });
      out.live = [];
      for (let k = 0; k < 10; k++) {
        await page.keyboard.press('Alt+Shift+S');
        const t0 = Date.now(), n = d.got.length;
        await page.keyboard.press('Enter');
        while (d.got.length === n && Date.now() - t0 < 30000) await page.waitForTimeout(30);
        out.live.push(Date.now() - t0);
        await d.keep(`live${k}`, false);
      }
      await d.ctx.close();
    },
    async most() {   // 10: a chart holding the most bars it can, with lines
      const d = await open({ width: 1400, height: 900 }), { page } = d;
      await studies(page, ['ema', 'boll', 'macd', 'rsi'], { ve: true });
      await d.chart('ES', '1m');
      await d.freeze();
      await d.open(); await d.dates('2026-09-21', '2026-12-18');
      out.mostSay = await d.say();
      await page.evaluate(() => { const real = trimBars; window.trimBars = () => { window.__most ||= S.bars.length; real(); }; });
      await d.save('most', { ms: 240000, moment: false });
      await d.close();
      out.mostBars = await page.evaluate(() => [window.__most, S.bars.length]);
      await page.evaluate(() => new Promise((r) => { olderUntil(() => false, r, () => r()); }));   // the chart itself taken as far back as it goes
      await page.waitForTimeout(1500);
      out.mostLoaded = await page.evaluate(() => [S.bars.length, taTradeDay(S.bars[0].t)]);
      await d.open(); await d.dates(out.mostLoaded[1], '2026-12-18');   // cut inside the first day asked for
      await d.save('mostFirst', { moment: false }); await d.close();
      out.tasks = [];
      for (let k = 0; k < 3; k++) {   // (this machine's other work can stretch any one of them)
        await d.open();
        await page.waitForTimeout(400);
        await page.evaluate(() => { window.__long = []; window.__obs?.disconnect(); window.__obs = new PerformanceObserver((l) => window.__long.push(...l.getEntries().map((e) => Math.round(e.duration)))); window.__obs.observe({ entryTypes: ['longtask'] }); });
        await d.save(`most${k}`, { moment: false });
        await page.waitForTimeout(200);
        out.tasks.push(await page.evaluate(() => Math.max(0, ...window.__long)));
        if (out.tasks.at(-1) < 500) break;
      }
      await d.ctx.close();
    },
    async phone() {   // 11: a phone, by touch
      const d = await open({ width: 390, height: 844, touch: true }), { page } = d;
      await studies(page, ['ema', 'rsi'], { ve: true, orng: true });
      await page.waitForTimeout(1500);
      const cdp = await d.ctx.newCDPSession(page), box = await page.evaluate(() => { const r = $('#chart').getBoundingClientRect(); return { x: r.left + 150, y: r.top + 140 }; });
      const finger = async () => {   // as a finger does it: hold, lift, tap the +
        await cdp.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [box] });
        await page.waitForTimeout(900);
        await cdp.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] });
        await page.waitForTimeout(250);
        if (await page.evaluate(() => $('#ctx').hidden)) await page.tap('#ax-plus');
        await page.waitForSelector('#ctx:not([hidden])', { timeout: 5000 });
      };
      await finger();
      out.phoneMenu = await page.evaluate(() => [...document.querySelectorAll('#ctx button')].map((b) => b.firstChild.textContent));
      await page.locator('#ctx button', { hasText: 'Save data (CSV)' }).scrollIntoViewIfNeeded();
      await shot(page, 'phone_menu');
      await page.tap('#ctx button:has-text("Save data (CSV)")');
      await page.waitForSelector('#csv-dlg:not([hidden])');
      await page.waitForTimeout(500);
      await shot(page, 'phone');
      const fits = () => page.evaluate(() => {
        const r = document.querySelector('#csv-dlg .sheet').getBoundingClientRect(), small = [];
        for (const e of document.querySelectorAll('#csv-dlg button, #csv-dlg label, #csv-dlg input[type=date]')) { const b = e.getBoundingClientRect(); if (b.width && b.height < 39.5) small.push([e.textContent || e.type, Math.round(b.height)]); }
        const seg = [...document.querySelectorAll('#csv-dlg .seg button')].map((b) => Math.round(b.getBoundingClientRect().top));
        const body = document.querySelector('#csv-dlg .al-body');
        return { l: r.left, r: r.right, t: r.top, b: r.bottom, w: innerWidth, h: innerHeight, sideways: document.documentElement.scrollWidth > innerWidth || body.scrollWidth > body.clientWidth + 1, wide: [document.documentElement.scrollWidth, body.scrollWidth, body.clientWidth], small, oneRow: new Set(seg).size <= 1 };
      });
      out.phoneFits = [await fits()];
      await page.tap('#csv-choose'); await page.waitForTimeout(200);
      out.phoneFits.push(await fits());
      await shot(page, 'phone_choose');
      for (const t of ['Drawings', 'Alert log', 'Alerts', 'Bars']) { await page.tap(`#csv-dlg .seg button:text-is("${t}")`); await page.waitForTimeout(250); out.phoneFits.push(await fits()); if (t === 'Alert log') await shot(page, 'phone_log'); }
      await page.evaluate(() => { window.__shared = []; navigator.canShare = (x) => x.files?.length === 1; navigator.share = async (x) => { window.__shared.push([x.files[0].name, x.files[0].type, await x.files[0].text()]); }; });
      const made = () => page.waitForFunction(() => document.querySelector('#csv-dlg').dataset.phase === 'done', null, { timeout: 30000 });
      const n = d.got.length;
      await page.tap('#csv-go'); await made(); await page.waitForTimeout(300);
      out.phoneDone = { files: d.got.length - n, buttons: await page.evaluate(() => [...document.querySelectorAll('#csv-dlg .al-body button')].map((b) => b.textContent)), fits: await fits() };
      await shot(page, 'phone_done');
      await page.tap('#csv-dlg button:text-is("Share…")');
      await page.waitForFunction(() => window.__shared.length, null, { timeout: 5000 });
      out.shared = await page.evaluate(() => window.__shared[0]);
      await page.tap('#csv-dlg button:text-is("Save file")');
      for (let k = 0; k < 100 && d.got.length === n; k++) await page.waitForTimeout(50);
      await d.keep('phone', false);
      await page.tap('#csv-dlg .sheet-ft button'); await page.waitForTimeout(200);
      out.phoneClosed = (await d.say()).phase;
      await page.evaluate(() => { window.__ib = window.chartIbkr; window.chartIbkr = () => true; });   // Interactive Brokers data on the chart
      await d.open(); await page.waitForTimeout(300);
      out.ibSays = await page.evaluate(() => !document.querySelector('#csv-ib').hidden && document.querySelector('#csv-ib').textContent);
      await page.tap('#csv-go'); await made();
      out.ibButtons = await page.evaluate(() => [...document.querySelectorAll('#csv-dlg .al-body button')].map((b) => b.textContent));
      await page.evaluate(() => { window.chartIbkr = window.__ib; });
      await d.close();
      await page.setViewportSize({ width: 360, height: 700 });
      await d.open(); await page.waitForTimeout(300);
      out.phoneNarrow = await fits();
      await d.ctx.close();
      const t = await open({ width: 1024, height: 1366, touch: true });   // an iPad, upright
      await studies(t.page, ['ema'], { ve: true });
      await t.open(); await t.page.waitForTimeout(500);
      await shot(t.page, 'ipad');
      await t.ctx.close();
    },
    async rest() {   // 12: the drawings, the alert log, the alert list
      const d = await open(), { page } = d;
      await page.evaluate(async () => {
        const bars = S.bars, n = bars.length, tool = Object.keys(DRAW_DEFAULTS), pts = (t) => Array.from({ length: { hline: 1, hray: 1, text: 1, vline: 1, long: 3, short: 3 }[t] || POINTS[t] || 2 }, (_, i) => ({ t: bars[n - 400 + i * 40].t, p: bars[n - 400].c + (t === 'short' ? -1 : 1) * [0, 6, -4][i] }));
        let k = 0;
        for (const t of tool) await api('PUT', `/api/drawings/ES/d${String(k++).padStart(2, '0')}`, { id: `d${k}`, type: t, pts: pts(t), style: { ...DRAW_DEFAULTS[t], ...(t === 'trend' ? { extendRight: true } : {}), ...(t === 'text' ? { text: '=SUM(A1)' } : {}) }, alert: { on: false, direction: 'cross', repeat: false } });
        await api('POST', '/api/alerts', { symbol: 'ES', kind: 'price', price: 6950, direction: 'cross' });
        await api('POST', '/api/alerts', { symbol: 'NQ', kind: 'level' }).catch(() => {});
      });
      await page.waitForFunction(() => drawings.state.list.size >= 10 && S.alerts.length, null, { timeout: 15000 });
      await page.evaluate(() => drawings.showTree(true));
      await page.waitForSelector('#draw-tree .dt-row');
      out.tree = await page.evaluate(() => ({ head: [...document.querySelectorAll('#draw-tree .dt-hd button')].map((b) => b.textContent), names: [...document.querySelectorAll('#draw-tree .dt-row .dt-name')].map((x) => x.textContent) }));
      await page.click('#draw-tree .dt-hd button:text-is("CSV")');
      await page.waitForTimeout(400);
      out.drawSay = await page.evaluate(() => [document.querySelector('#csv-dlg .seg .on').textContent, document.querySelector('#csv-drawn').textContent]);
      await shot(page, 'drawings');
      await d.save('drawings');
      await d.open('drawings'); await page.check('input[name=csv-by][value=point]');
      await d.save('points');
      await page.evaluate(() => { local.del('csvPoints'); drawings.showTree(false); });
      await page.click('[data-tab=alerts]');
      await page.waitForSelector('#al-csv', { state: 'visible', timeout: 5000 });
      await shot(page, 'alerts_tab');
      await page.evaluate(async () => { await api('PATCH', `/api/alerts/${S.alerts.find((a) => a.kind === 'price').id}`, { enabled: false }); });
      await page.waitForSelector('#al-clear', { state: 'visible', timeout: 5000 });
      await page.setViewportSize({ width: 1366, height: 768 });
      await page.waitForTimeout(400);
      out.alTop = await page.evaluate(() => [...document.querySelectorAll('.al-top button')].map((b) => { const r = b.getBoundingClientRect(); return [b.textContent, Math.round(r.top), Math.round(r.right)]; }));
      await shot(page, 'alerts_tab_stopped');
      await page.setViewportSize({ width: 2000, height: 1590 });
      await page.click('#al-csv');
      await page.waitForTimeout(500);
      out.logSay = await page.evaluate(() => [document.querySelector('#csv-dlg .seg .on').textContent, document.querySelector('#csv-dlg .csv-n').textContent, document.querySelector('#csv-file').textContent]);
      await d.save('log');
      await d.open('log'); await page.check('#csv-dlg input[type=checkbox]'); await d.dates('2026-10-01', '2026-10-03');
      await d.save('logPart');
      await d.open('log'); await d.dates('2020-01-01', '2020-01-02');
      await page.waitForTimeout(400);
      out.logNone = await d.say();
      await page.click('#csv-dlg .seg button:text-is("Alerts")');
      await d.save('alerts');
      out.alertsNow = await page.evaluate(() => S.alerts.map((a) => [a.id, a.symbol, describe(a)[0], trigText(a), alertState(a)[0]]));
      await d.ctx.close();
    },
    async keys() {   // 13: the keys
      const d = await open({ width: 1400, height: 900 }), { page } = d;
      const state = () => page.evaluate(() => !document.querySelector('#csv-dlg').hidden);
      await d.open(); await page.keyboard.press('Escape');
      out.keys = {};
      let n = d.got.length;
      await page.keyboard.press('Alt+Shift+S'); await page.waitForTimeout(600);
      out.keys.both = [await state(), d.got.length - n];
      await page.keyboard.press('5'); await page.keyboard.press('Alt+h');   // behind it nothing moves
      out.keys.behind = await page.evaluate(() => [S.spec, $('#quick')?.hidden ?? true, drawings.state.list.size]);
      await page.keyboard.press('Escape');
      n = d.got.length;
      await page.keyboard.press('Alt+S'); await page.waitForTimeout(900);
      out.keys.picture = [await state(), d.got.slice(n).map((x) => x.suggestedFilename().split('.').at(-1))];
      await page.evaluate(() => { goToDate(); });   // (braces: its promise ends only when the dialog is answered)
      await page.waitForSelector('#ask-dlg:not([hidden])');
      n = d.got.length;
      await page.keyboard.press('Alt+Shift+S'); await page.keyboard.press('Alt+S'); await page.waitForTimeout(500);
      out.keys.typing = [await state(), d.got.length - n];
      await page.keyboard.press('Escape');
      await page.evaluate(() => showKeys(true));
      out.keys.listed = await page.evaluate(() => [...document.querySelectorAll('#keys-dlg .k')].map((r) => r.textContent).filter((t) => /^Alt\+(Shift\+)?Ssave/.test(t)));
      await page.evaluate(() => showKeys(false));
      await page.click('#shot-btn');
      out.keys.camera = await page.evaluate(() => [...document.querySelectorAll('#ctx button')].slice(0, 2).map((b) => b.textContent));
      await page.keyboard.press('Escape');
      await page.evaluate(() => openCtx(300, 300, 6900));
      out.keys.menu = await page.evaluate(() => [...document.querySelectorAll('#ctx button')].map((b) => b.firstChild.textContent));
      await page.keyboard.press('Alt+Shift+S'); await page.waitForTimeout(300);
      out.keys.overMenu = [await state(), await page.evaluate(() => $('#ctx').hidden)];
      await d.ctx.close();
    },
    async layout() {   // 12: a layout; the last of all, as the workspace keeps it for the pages after
      // two charts: each frame saves its own; the page around them has the two alert files only
      const m = await open({ width: 1600, height: 900 });
      await m.page.evaluate(() => { localStorage.setItem('layout', '2'); localStorage.setItem('c1.sym', 'NQ'); });
      await m.page.reload();
      await m.page.waitForFunction(() => document.querySelectorAll('#grid iframe').length === 2, null, { timeout: 30000 });
      const frames = () => [0, 1].map((i) => m.page.frames().find((f) => f.url().includes(`cell=${i}`)));
      const loaded = (f) => f.waitForFunction(() => typeof S !== 'undefined' && S.bars.length > 50 && S.loadedKey === viewKey(), null, { timeout: 60000 });
      for (let i = 0; i < 2; i++) await loaded(frames()[i]);
      await m.page.waitForTimeout(2000);
      await m.page.evaluate(() => chartExport.open('bars'));
      await m.page.waitForTimeout(300);
      out.around = await m.page.evaluate(() => [...document.querySelectorAll('#csv-dlg .seg button')].map((b) => b.textContent));
      await m.page.keyboard.press('Escape');
      await m.page.evaluate(() => document.activeElement?.blur());
      await m.page.keyboard.press('Alt+Shift+S');
      out.aroundKey = (await m.say()).phase;
      const f = frames()[1];
      await f.evaluate(() => { setSymbol('NQ'); });
      await f.waitForFunction(() => S.symbol === 'NQ' && S.loadedKey === viewKey() && S.bars.length > 50, null, { timeout: 60000 });
      await f.evaluate(() => chartExport.open('bars'));
      await m.page.waitForTimeout(500);
      await shot(m.page, 'layout');
      await f.click('#csv-go');
      for (let k = 0; k < 200 && !m.got.length; k++) await m.page.waitForTimeout(50);
      await m.keep('frame', false);
      // four charts on a small PC screen: the sizes of a mouse, not of a finger
      await m.page.setViewportSize({ width: 1366, height: 768 });
      await m.page.evaluate(() => { localStorage.setItem('layout', '4'); });
      await m.page.reload();
      await m.page.waitForFunction(() => document.querySelectorAll('#grid iframe').length === 4, null, { timeout: 30000 });
      const one = () => m.page.frames().find((x) => x.url().includes('cell=0'));
      await loaded(one());
      await one().evaluate(() => { if (!S.indCfg.some((c) => c.type === 'ema')) indAdd('ema'); document.querySelector('#ind-dlg:not([hidden]) .ind-close')?.click(); });   // (with a line there is the row of the lines)
      await m.page.waitForTimeout(3000);
      await one().evaluate(() => chartExport.open('bars'));
      await m.page.waitForTimeout(500);
      out.four = await one().evaluate(() => {
        const high = (q) => [...document.querySelectorAll(q)].filter((e) => e.offsetParent).map((e) => Math.round(e.getBoundingClientRect().height)), b = document.querySelector('#csv-dlg .al-body'), r = b.getBoundingClientRect();
        return { w: innerWidth, h: innerHeight, rows: high('#csv-dlg .csv-opt label'), buttons: high('#csv-dlg button'), head: high('#csv-dlg .sheet-hd')[0], body: [b.clientHeight, b.scrollHeight, b.scrollWidth - b.clientWidth],
          seen: ['.csv-dates', '#csv-choose'].map((k) => document.querySelector(`#csv-dlg ${k}`).getBoundingClientRect().bottom <= r.bottom + 1), lab: high('#csv-dlg .bare > .csv-lab').length };
      });
      await shot(m.page, 'layout_4');
      await m.ctx.close();
    },
  };
  try {
    for (const [name, run] of Object.entries(SECTIONS)) {
      if (ONLY && !ONLY.split(',').includes(name)) continue;
      at = name;
      const t0 = Date.now();
      await run();
      out.took[`section ${name}`] = Date.now() - t0;
    }
  } catch (e) {
    out.error = `${at}: ${e.message}\n${e.stack}`;
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
