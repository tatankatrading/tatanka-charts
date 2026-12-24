// The newer standard indicators and the ready-made sessions in Chrome through Playwright, for test_ind_more_page.py: the page
// of a sim server (port) with four weeks of ES, CL and GC minutes, walked as a trader would, in bar replay at a set time.
// Each found in the Studies search by the name people use and ticked on; what it draws and says; Save data; a preset, a
// setting changed in the dialog, the formula of the pivots; the ADR alert's dialog; replay stepped on and set back; a
// reload; the sessions on ES, CL and GC; a phone by touch and a tablet. Logs one JSON line ({ skip } when Playwright or
// its Chrome isn't there). With a shots folder, screenshots go there.
//     node ind_more_page.js <port> <replay CT 'YYYY-MM-DDTHH:MM'> <shots folder> [playwright module]
'use strict';
const fs = require('fs'), path = require('path');
const [port, at, SHOTS, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const out = { errors: [], search: {} };
// what people type, and the row it should bring up first
const NAMES = { fractal: 'swing', 'zig zag': 'zigzag', adr: 'adr', 'ema cloud': 'macross', kaufman: 'kama', ttm: 'squeeze', choppiness: 'chop', bandwidth: 'bbw', aroon: 'aroon',
  'volume delta': 'delta', 'money flow': 'cmf', 'accumulation': 'adl', 'pivot point': 'pivots', woodie: 'r:Woodie', 'fibonacci pivot': 'r:Fibonacci', demark: 'r:DeMark', awesome: 'r:ao', ao: 'r:ao', williams: 'willr', macd: 'macd',
  london: 'r:sessions', asia: 'r:sessions', killzone: 'r:sessions', overnight: 'r:night' };

(async () => {
  let browser, where = 'start';
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  async function open(width, height, touch = false) {
    const ctx = await browser.newContext({ viewport: { width, height }, serviceWorkers: 'block', timezoneId: 'America/Chicago', hasTouch: touch, isMobile: touch, deviceScaleFactor: touch ? 2 : 1, acceptDownloads: true });
    const p = await ctx.newPage(), d = { ctx, p };
    p.on('pageerror', (e) => out.errors.push(`${where}: ${e.message}`));
    let navAt = 0;
    p.on('framenavigated', (f) => { if (f === p.mainFrame()) navAt = Date.now(); });
    d.ready = async () => {   // loaded and settled: a first visit may load the page again
      do {
        await p.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 20 && chart.paneSize(0).height > 50 && S.loadedKey === viewKey(), null, { timeout: 60000 });
        await p.waitForTimeout(300);
      } while (Date.now() - navAt < 1500);
      await p.waitForTimeout(400);
    };
    // a picture: no crosshair, no message over it
    d.shot = async (name) => { if (!SHOTS) return; if (!touch) await p.mouse.move(2, 2); await p.evaluate(() => { $('#toast').classList.remove('show'); }); await p.waitForTimeout(400); await p.screenshot({ path: path.join(SHOTS, `indicators_${name}.png`) }); };
    d.replay = async (t) => {
      await p.evaluate((x) => { replayStart(ctInputToMs(x)); }, t);
      await p.waitForFunction((x) => S.replay && !S.replay.busy && S.replay.at === ctInputToMs(x) && S.bars.length > 20 && S.bars.at(-1).t < S.replay.at, t, { timeout: 60000 });
      await p.waitForTimeout(900);
    };
    d.show = async (sym) => {   // that symbol, all hours (the devices share what was open last)
      await p.evaluate((x) => { if (S.rth) setRth(false); if (S.symbol !== x) setSymbol(x); }, sym);
      await p.waitForFunction((x) => S.symbol === x && !S.rth && S.loadedKey === viewKey() && S.bars.length > 20, sym, { timeout: 60000 });
    };
    // the Tatanka studies and every indicator off, for a picture of what is looked at
    d.clear = () => p.evaluate(() => {
      for (const k of Object.keys(S.st)) if (typeof S.st[k] === 'boolean' && S.st[k] && k !== '_preset') { S.st[k] = false; studiesChanged(k); }
      if (S.st.fp !== 'off') { S.st.fp = 'off'; studiesChanged('fp'); }
      S.indCfg = []; indsChanged(); openSt(false);
    });
    d.view = async (bars, right = 8) => { await p.evaluate(([n, r]) => { const L = S.bars.length; chart.timeScale().setVisibleLogicalRange({ from: L - n, to: L + r }); }, [bars, right]); await p.waitForTimeout(400); };
    d.legend = () => p.evaluate(() => Object.fromEntries([...document.querySelectorAll('#legend-st .lg-row, #pane-hds .pane-hd')].map((e) => [S.indCfg.find((c) => `ind:${c.id}` === e.dataset.id || c.id === e.dataset.id)?.type || e.dataset.id,
      (e.querySelector('.lg-t') || e).textContent.trim()])));
    await p.goto(`http://127.0.0.1:${port}/?symbol=ES`);
    await d.ready();
    return d;
  }
  // what a page drew: every bar, each copy's values and turns
  const drawn = (p) => p.evaluate(() => ({ at: S.replay?.at ?? null, bars: S.bars.map((b) => [b.t, b.o, b.h, b.l, b.c, b.v, b.nd && !b.d ? null : b.d]),
    inds: Object.fromEntries(S.inds.map((x) => [x.c.type, { last: x.vals.at(-1), title: indTitle(x.c), turns: indTurns(x).map((t) => [t.t, t.i, t.side, t.p, t.was ?? null, t.at ?? null]) }])) }));
  const wide = (p) => p.evaluate(() => Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - innerWidth);
  try {
    // ==== the PC ====
    let d = await open(2000, 1590), { p } = d;
    where = 'search';
    await d.clear();
    await d.replay(at);
    await p.evaluate(() => openSt(true));
    for (const [q] of Object.entries(NAMES)) {
      await p.fill('#st-q', q);
      await p.waitForTimeout(40);
      out.search[q] = await p.evaluate(() => [...document.querySelectorAll('#st-list .st-row')].slice(0, 6).map((r) => { const it = stItem(r.dataset.id); return it?.ind || it?.key || r.dataset.id; }));
    }
    where = 'put on';
    for (const q of ['fractal', 'zig zag', 'adr', 'ema cloud', 'kaufman', 'ttm', 'choppiness', 'bandwidth', 'aroon', 'volume delta', 'chaikin', 'accumulation']) {
      await p.fill('#st-q', q);
      const box = p.locator('#st-list .st-row input[type=checkbox]').first();
      await box.check();
      await p.waitForTimeout(60);
    }
    await p.fill('#st-q', 'awesome');
    await d.shot('search');
    await p.fill('#st-q', '');
    await p.evaluate(() => openSt(false));
    await p.waitForTimeout(500);
    out.on = await p.evaluate(() => S.indCfg.map((c) => c.type));
    out.drawn = await drawn(p);
    out.legend = await d.legend();
    out.tags = await p.evaluate(() => S.inds.filter((x) => x.c.type === 'adr').flatMap((x) => x.plots.filter((q) => q.show).map((q) => indPlotLabel(IND_DEFS.adr, q.pl))));

    where = 'save data';
    await p.evaluate(() => chartExport.open('bars'));
    await p.waitForSelector('#csv-dlg:not([hidden])');
    await p.waitForTimeout(300);
    await p.setChecked('#csv-lines input', true);
    const [file] = await Promise.all([p.waitForEvent('download', { timeout: 60000 }), p.click('#csv-go')]);
    out.csv = path.join(SHOTS || '/tmp', 'ind_more.csv');
    await file.saveAs(out.csv);
    await p.evaluate(() => { if (!document.querySelector('#csv-dlg').hidden) document.querySelector('#csv-dlg .ind-close').click(); });

    where = 'pictures';
    const some = async (types, name, bars) => {
      await p.evaluate((list) => { S.indCfg = indsFrom(list.map((x, i) => ({ v: 2, id: `p${i}`, ...x }))); indsChanged(); }, types);
      await p.waitForTimeout(500);
      await d.view(bars);
      await d.shot(name);
    };
    await some([{ type: 'adr' }, { type: 'swing' }], 'adr_swings', 210);
    out.adrLegend = (await d.legend()).adr;
    await some([{ type: 'zigzag' }, { type: 'macross' }, { type: 'squeeze' }, { type: 'delta' }], 'zigzag_cross_squeeze_delta', 210);
    await some([{ type: 'kama' }, { type: 'chop' }, { type: 'bbw' }, { type: 'aroon' }, { type: 'cmf' }, { type: 'adl' }], 'panes', 210);
    await some([{ type: 'pivots', ma: { kind: 'woodie' } }, { type: 'supertrend' }], 'pivots_supertrend', 300);
    out.pivots = (await drawn(p)).inds.pivots;

    // ==== the dialog: a preset, then a setting typed ====
    where = 'dialog';
    await some([{ type: 'swing' }, { type: 'macd' }, { type: 'adr' }], 'before_dialog', 210);
    const load = async (id, name) => {
      await p.evaluate((x) => { indOpenSettings(x); }, id);
      await p.waitForSelector('#ind-dlg:not([hidden])');
      const v = await p.evaluate((n) => [...document.querySelectorAll('#ind-dlg .ind-tpl option')].find((o) => o.textContent.includes(n))?.value, name);
      await p.selectOption('#ind-dlg .ind-tpl', v);
      await p.waitForTimeout(150);
    };
    await load('p0', 'Williams fractals');
    await d.shot('dialog_swings');
    await p.click('#ind-dlg .ind-apply');
    await p.waitForTimeout(300);
    await load('p1', 'Awesome Oscillator');
    await p.click('#ind-dlg .ind-apply');
    await p.waitForTimeout(300);
    out.presets = await p.evaluate(() => { const [w, m] = S.indCfg; return { swing: w.len, macd: [m.fast, m.slow, m.smooth, m.src, m.ma], name: indTitle(m) }; });
    out.awesome = { ...(await drawn(p)).inds.macd };
    await p.evaluate(() => { indOpenSettings('p2'); });
    await p.waitForTimeout(250);
    out.adrDialog = await p.evaluate(() => [...document.querySelectorAll('#ind-dlg .ind-body details:first-of-type .ind-row, #ind-dlg .ind-body details:first-of-type label')].map((x) => x.textContent.trim().slice(0, 40)).filter(Boolean));
    await d.shot('dialog_adr');
    await p.click('#ind-dlg .ind-cancel');
    await p.evaluate(() => { S.indCfg = S.indCfg.map((c) => (c.type === 'macd' ? indClean({ ...c, type: 'zigzag', id: 'zz' }) : c)); indsChanged(); });
    await p.waitForTimeout(300);

    // ==== replay: on by 30 bars, then back 2 hours; the same as loading there ====
    where = 'replay';
    const turns = () => p.evaluate(() => S.inds.map((x) => [x.c.type, indTurns(x).map((t) => [t.t, t.side, t.p]), x.vals.at(-1)]));
    for (let i = 0; i < 30; i++) await p.evaluate(() => { replayStep(); });
    await p.waitForTimeout(300);
    out.stepped = { at: await p.evaluate(() => S.replay.at), got: await turns() };
    await p.evaluate(() => { indsChanged(); });   // (worked out again from all the bars)
    await p.waitForTimeout(300);
    out.stepped.fresh = await turns();
    const back = await p.evaluate(() => S.replay.at - 4 * 3600e3);
    await p.evaluate((t) => { replayStart(t); }, back);
    await p.waitForFunction((t) => S.replay && !S.replay.busy && S.replay.at === t && S.bars.at(-1).t < t, back, { timeout: 60000 });
    await p.waitForTimeout(700);
    out.back = { at: back, got: await turns(), last: await p.evaluate(() => S.bars.at(-1).t) };
    await p.evaluate(() => { replayExit(); });
    await d.ready();

    // ==== the ADR alert ====
    where = 'alert';
    await p.click('#legend-st .lg-row[data-id="ind:p2"]', { button: 'right' });
    await p.waitForTimeout(150);
    await p.click('#ctx button:has-text("Add alert")');
    await p.waitForTimeout(250);
    const start = () => p.evaluate(() => [$('#al-iline').value, $('#al-op').value, $('#al-vs').value, $('#al-vsv').value]);
    out.alert = await p.evaluate(() => ({ spec: $('#al-ispec').value, on: dlg.on, note: $('#al-inote').textContent, lines: [...$('#al-iline').options].map((o) => o.textContent) }));
    await d.shot('alert_adr');
    out.alert.start = [await start()];
    await p.selectOption('#al-iline', 'used');   // starts as one that can fire: 100 percent, crossing up
    await p.waitForTimeout(100);
    out.alert.start.push(await start());
    await p.click('#al-ok');
    await p.waitForFunction(() => S.alerts.length > 0 && $('#al-dlg').hidden, null, { timeout: 15000 });
    out.alert.saved = await p.evaluate(() => [S.alerts[0].params, describe(S.alerts[0])[0]]);
    await p.evaluate(async () => { for (const a of S.alerts) await api('DELETE', `/api/alerts/${a.id}`); });

    // ==== the sessions, on each market ====
    where = 'sessions';
    await d.clear();
    await p.evaluate(() => openSt(true));
    await p.fill('#st-q', 'london');
    await p.locator('#st-list .st-row[data-id="orng"] input[type=checkbox]').check();
    await p.evaluate(() => { openSt(false); legendSettings('orng'); });
    await p.waitForSelector('#ind-dlg:not([hidden])');
    out.sets = await p.evaluate(() => [...document.querySelectorAll('#ind-dlg .ind-tpl option')].map((o) => o.textContent).filter((x) => x.startsWith('Load: ')));
    await p.selectOption('#ind-dlg .ind-tpl', { label: 'Load: Asia, London, New York' });
    await p.waitForTimeout(150);
    out.rows = await p.evaluate(() => [...document.querySelectorAll('#ind-dlg .orwins .lvl')].map((r) => [...r.querySelectorAll('select, input[type=text]')].map((x) => (x.tagName === 'SELECT' ? x.selectedOptions[0].textContent : x.value))));
    await d.shot('dialog_sessions');
    await p.click('#ind-dlg .ind-apply');
    // a window that would end before it starts is refused, and says so
    const len = p.locator('#ind-dlg .orwins .lvl').nth(2).locator('select').first();
    await len.selectOption({ label: 'To RTH open' });
    await p.waitForTimeout(100);
    out.refused = await p.evaluate(() => [$('#toast').textContent, orOf('orng').wins[2].to]);
    await p.click('#ind-dlg .ind-cancel');
    out.sessions = {};
    for (const sym of ['ES', 'CL', 'GC']) {
      await p.evaluate((s) => { if (S.symbol !== s) setSymbol(s); }, sym);
      await p.waitForFunction((s) => S.symbol === s && S.loadedKey === viewKey(), sym, { timeout: 60000 });
      await d.replay(at);
      await p.waitForFunction(() => !S.orm.busy && orDayCount() >= 5 && S.orx.orng?.days.length >= 3, null, { timeout: 60000 });
      await p.waitForTimeout(500);
      await d.view(330, 14);
      out.sessions[sym] = await p.evaluate(() => ({ days: S.orx.orng.days.map((x) => ({ day: x.day, wins: x.wins.map((w) => w && { start: w.start, end: w.end, lineEnd: w.lineEnd, hi: w.hi, lo: w.lo, done: w.done }) })),
        labels: S.orx.orng.items.filter((x) => x.label).map((x) => x.label), legend: document.querySelector('#legend-st .lg-row[data-id="orng"]')?.textContent || '',
        cells: orDataCells(S.bars.length - 1).map((x) => x[0]) }));
      await d.shot(`sessions_${sym}`);
      await p.evaluate(() => { replayExit(); });
      await d.ready();
    }
    // an alert from it: the window's name and where it ends go with the line
    await p.evaluate(() => { openAlertDialog({ src: 'orng', or: 'orng' }); });
    await p.waitForTimeout(200);
    out.orAlert = await p.evaluate(() => ({ lines: (dlg.orLines || []).map((x) => orAlertName({ ...x.line, rth: x.rth })), first: dlg.orLines?.[0]?.line }));
    await p.evaluate(() => closeAlertDialog());

    // ==== ready made: found by their own name, on with a tick and off again; the pivots' formula in their row ====
    where = 'ready made';
    await p.evaluate(() => { setSymbol('ES'); });
    await p.waitForFunction(() => S.symbol === 'ES' && S.loadedKey === viewKey(), null, { timeout: 60000 });
    await d.clear();
    const orWas = await p.evaluate(() => S.orSet);
    await p.evaluate(() => { S.orSet = {}; orSave(); S.st.orng = true; studiesChanged('orng'); openSt(true); });
    const now = () => p.evaluate(() => ({ inds: S.indCfg.map((c) => [indTitle(c), c.ma ?? null]), ors: orKeys().filter((k) => S.st[k]).map((k) => [k, orOf(k).wins.map((w) => w.name || w.min), OR_LEVELS.filter(([x]) => orOf(k).levels[x].on).length]) }));
    const find = async (q) => { await p.fill('#st-q', q); await p.waitForTimeout(60); return p.locator('#st-list .st-row').first(); };
    out.ready = { first: await now() };
    for (const q of ['woodie', 'awesome', 'asia']) {
      const row = await find(q);
      await row.locator('input[type=checkbox]').check();
      await p.waitForTimeout(200);
      out.ready[q] = { on: await now(), ticked: await (await find(q)).locator('input[type=checkbox]').isChecked() };
      if (q === 'woodie') continue;
      await p.locator('#st-list .st-row').first().locator('input[type=checkbox]').uncheck();
      await p.waitForTimeout(200);
      out.ready[q].off = await now();
    }
    const panel = async (id, q) => { await p.fill('#st-q', q); await p.waitForTimeout(60); if (!(await p.locator(`#st-list .st-row.open[data-id="${id}"]`).count())) await p.locator(`#st-list .st-row[data-id="${id}"] .st-name`).click(); await p.waitForTimeout(100); };
    const hint = () => p.evaluate(() => document.querySelector('#st-list .stp[data-p="ind"] .hint').textContent);
    await panel('i:pivots', 'pivot point');
    out.ready.name = await p.evaluate(() => { const e = document.querySelector('#st-list .ind-nm'); return e.clientWidth; });
    await d.shot('ready_pivots');
    await p.locator('#st-list .row.ind select').nth(1).selectOption({ label: 'DeMark' });
    out.ready.formula = await now();
    out.ready.hints = [await hint()];
    for (const [id, q] of [['i:ema', 'ema'], ['i:rsi', 'rsi'], ['i:delta', 'volume delta']]) { await panel(id, q); out.ready.hints.push(await hint()); }
    await panel('orng', 'opening range');
    await d.shot('ready_sessions');
    await p.click('#or-sets button:has-text("Overnight")');
    await p.waitForTimeout(200);
    out.ready.button = { ...(await now()), off: await p.evaluate(() => [...document.querySelectorAll('#or-sets button')].map((b) => b.disabled)) };

    // ==== both sets with the pivots: no name on another's ====
    where = 'names of the sets';
    await d.replay(at);
    await p.evaluate(() => { for (const it of ST_READY.filter((x) => x.set)) orReady(it.set); openSt(false); resetView(); });
    await p.waitForFunction(() => orKeys().filter((k) => S.st[k]).length === 3 && orNames().length >= 8, null, { timeout: 60000 });
    await p.waitForTimeout(600);
    out.boxes = await p.evaluate(() => { const ctx = document.createElement('canvas').getContext('2d'); ctx.font = '10px system-ui, sans-serif';
      return [...orNames().map((b) => [b.x0, b.x1, b.top, b.top + b.h]), ...indNameSpots(ctx, chart.timeScale().width()).map((x) => [x.x, x.x + x.w, x.y - 10, x.y])]; });
    await d.shot('names_sessions');

    // ==== the dialog: ZigZag's size goes with its unit; Momentum's two colors are off while its four are on ====
    where = 'settings that go together';
    await p.evaluate(() => { openSt(false); for (const k of orKeys()) { S.st[k] = false; studiesChanged(k); } S.indCfg = indsFrom([{ v: 2, id: 'zz', type: 'zigzag' }, { v: 2, id: 'sq', type: 'squeeze' }]); indsChanged(); indOpenSettings('zz'); });
    const size = () => p.inputValue('#ind-dlg .set[data-name="size"] input');
    out.unit = [await size()];
    for (const u of ['Points', 'Percent']) { await p.selectOption('#ind-dlg .set[data-name="ma_by"] select', u); out.unit.push(await size()); }
    await p.click('#ind-dlg .set[data-name="ma_by"] .undo');
    out.unit.push(await size());
    await p.fill('#ind-dlg .set[data-name="size"] input', '2');
    await p.press('#ind-dlg .set[data-name="size"] input', 'Tab');
    await p.selectOption('#ind-dlg .set[data-name="ma_by"] select', 'Percent');
    out.unit.push(await size());
    out.zzRow = await p.evaluate(() => [...document.querySelectorAll('#ind-dlg .set[data-name="p4"] .plot input, #ind-dlg .set[data-name="p4"] .plot select')].map((x) => x.type));
    await p.click('#ind-dlg .ind-cancel');
    // a yen future's size, 0.00003, is read whole in the Studies row's box and in the alert dialog's (the box's room, what it needs)
    out.small = await p.evaluate(() => {
      const was = S.indCfg, room = (e) => [e.value, e.clientWidth, e.scrollWidth];
      S.indCfg = indsFrom([{ v: 2, id: 'zz', type: 'zigzag', size: 0.00003, ma: { by: 'points' } }]); indsChanged();
      stOpen = 'i:zigzag'; openSt(true);
      const row = document.querySelector('#st-menu .row.ind input[type=number]'), got = [row && room(row)];
      openSt(false);
      openAlertDialog({ src: 'i:zigzag', ind: S.indCfg[0] });
      got.push(room($('#al-ip-size')));
      closeAlertDialog();
      S.indCfg = was; indsChanged();
      return got;
    });
    await p.evaluate(() => { indOpenSettings('sq'); });
    const grey = () => p.evaluate(() => ['p0', 'c4_0'].map((n) => [...document.querySelectorAll(`#ind-dlg .set[data-name="${n}"] input[type=color]`)].every((x) => x.disabled)));
    out.grey = [await grey()];
    await p.click('#ind-dlg .set[data-name="four"] input');
    out.grey.push(await grey());
    await p.click('#ind-dlg .ind-cancel');

    // ==== the names stay off the newest bars; a ZigZag with no turn in view says so and leaves the bars their height; ADR on its own scale is in view ====
    where = 'names';
    const put = async (list) => { await p.evaluate((l) => { S.indCfg = indsFrom(l.map((x, i) => ({ v: 2, id: `n${i}`, ...x }))); indsChanged(); resetView(); }, list); await p.waitForTimeout(500); };
    const range = () => p.evaluate(() => { const h = chart.panes()[pp()].getHeight(); return [candles.coordinateToPrice(0), candles.coordinateToPrice(h)]; });
    d.names = () => p.evaluate(() => { const ctx = document.createElement('canvas').getContext('2d'), ts = chart.timeScale(); ctx.font = '10px system-ui, sans-serif'; const end = ts.logicalToCoordinate(S.bars.length - 1) + ts.options().barSpacing / 2;
      return { end, width: ts.width(), at: indNameSpots(ctx, ts.width()).map((x) => [x.text, x.x, x.x + x.w, x.y]) }; });
    await put([]);
    const bare = await range();
    await put([{ type: 'adr' }, { type: 'swing' }]);
    out.names = await d.names();
    await d.shot('names');
    await put([{ type: 'zigzag', size: 40, ma: { by: 'percent' } }, { type: 'zigzag', size: 1.2, ma: { by: 'percent' } }]);
    out.away = { bare, range: await range(), legend: await p.evaluate(() => [...document.querySelectorAll('#legend-st .lg-row .lg-t')].map((e) => e.textContent.trim()).filter((x) => x.startsWith('ZigZag'))),
      turn: await p.evaluate(() => { const t = indTurns(S.inds[1]).at(-1); return t && [t.i, t.p, S.bars.length]; }) };
    if (out.away.turn) {   // scrolled to it: no longer said
      await p.evaluate((i) => { chart.timeScale().setVisibleLogicalRange({ from: i - 50, to: i + 50 }); }, out.away.turn[0]);
      await p.waitForTimeout(400);
      out.away.seen = await p.evaluate(() => [...document.querySelectorAll('#legend-st .lg-row .lg-t')].map((e) => e.textContent.trim()).filter((x) => x.startsWith('ZigZag'))[1]);
    }
    await put([{ type: 'adr', pane: { scale: 'own' } }]);
    out.ownScale = await p.evaluate(() => { const h = chart.panes()[pp()].getHeight(), x = S.inds[0]; return x.at.scale && x.plots.filter((q) => q.pl.kind === 'level').map((q) => q.s.priceToCoordinate(x.vals.at(-1)[q.pl.i]) / h); });
    await put([{ type: 'aroon' }]);
    out.aroon = await p.evaluate(() => { const s = S.inds[0].plots[0].s, r = document.querySelector('#pane-hds .pane-hd').getBoundingClientRect(), top = s.getPane().getHTMLElement().getBoundingClientRect().top; return [s.priceToCoordinate(100), r.bottom - top]; });

    // ==== a stock's chart: Delta says why it is empty, and can be taken off ====
    where = 'stock';
    await p.evaluate(() => { replayExit(); S.indCfg = indsFrom([{ v: 2, id: 'dl', type: 'delta' }, { v: 2, id: 'cv', type: 'cvd' }]); indsChanged(); setSymbol('SPX'); });
    await p.waitForFunction(() => S.symbol === 'SPX' && S.loadedKey === viewKey() && S.bars.length > 20, null, { timeout: 60000 });
    await p.waitForTimeout(800);
    out.stock = { header: await d.legend() };
    await p.evaluate(() => { openSt(true); });
    await panel('i:delta', 'volume delta');
    const boxes = () => p.evaluate(() => [...document.querySelectorAll('#st-list .st-row')].filter((r) => ['i:delta', 'i:cvd'].includes(r.dataset.id)).map((r) => [r.dataset.id, r.querySelector('input').checked, r.querySelector('input').disabled]));
    Object.assign(out.stock, { boxes: await boxes(), more: await p.evaluate(() => document.querySelector('#st-list .ind-more').hidden), hint: await hint() });
    await d.shot('stock_delta');
    await p.locator('#st-list .st-row[data-id="i:delta"] > input').uncheck();
    await p.waitForTimeout(200);
    Object.assign(out.stock, { after: await boxes(), left: await p.evaluate(() => S.indCfg.map((c) => c.type)) });
    await p.evaluate(() => { openSt(false); setSymbol('ES'); });
    await p.waitForFunction(() => S.symbol === 'ES' && S.loadedKey === viewKey(), null, { timeout: 60000 });

    // ==== a reload keeps them ====
    where = 'reload';
    await p.evaluate((was) => { S.orSet = was; orSave(); S.st.orng = true; studiesChanged('orng'); S.indCfg = indsFrom([{ v: 2, id: 'a1', type: 'adr', len: 10 }, { v: 2, id: 'a2', type: 'swing', len: 2 }, { v: 2, id: 'a3', type: 'squeeze' }, { v: 2, id: 'a4', type: 'zigzag', size: 2, ma: { by: 'percent' } }]); indsChanged(); }, orWas);
    await p.waitForTimeout(1500);
    const kept = () => p.evaluate(() => [S.symbol, S.indCfg.map((c) => [c.type, c.len ?? c.size, c.ma ?? null]), orOf('orng').wins.map((w) => [w.name, w.start, w.to])]);
    out.before = await kept();
    await p.reload();
    await d.ready();
    out.after = await kept();

    // ==== hours only: the night's windows have nothing, the ADR is of regular hours ====
    where = 'rth';
    await p.evaluate(() => { setRth(true); });
    await p.waitForFunction(() => S.rth && S.loadedKey === viewKey() && S.bars.length > 20, null, { timeout: 60000 });
    await d.replay(at);
    await p.waitForFunction(() => S.orx.orng?.days.length >= 2, null, { timeout: 60000 });
    out.rth = await p.evaluate(() => ({ wins: S.orx.orng.days.at(-1).wins.map((w) => !!w), adr: S.inds[0].vals.at(-1) }));
    await d.ctx.close();

    // ==== a phone, by touch ====
    where = 'phone';
    d = await open(390, 844, true); ({ p } = d);
    await d.clear();
    await d.show('GC');
    // as it opens, before any zoom: the marks have their letters (under 2 px a bar) and the levels' names keep off the bars
    d.names = () => p.evaluate(() => { const ctx = document.createElement('canvas').getContext('2d'), ts = chart.timeScale(); ctx.font = '10px system-ui, sans-serif'; const r = ts.getVisibleLogicalRange(), end = ts.logicalToCoordinate(S.bars.length - 1) + ts.options().barSpacing / 2;
      const of = (x) => { const st = indTurnsState(x); return [st.turns.filter((t) => t.i >= r.from && t.i <= r.to).length, [...indTurnTexts(ctx, st, (i) => ts.logicalToCoordinate(i), r).values()].map((t) => t.text)]; };
      return { spacing: ts.options().barSpacing, end, width: ts.width(), at: indNameSpots(ctx, ts.width()).map((x) => [x.text, x.x, x.x + x.w, x.y]), marks: S.inds.filter((x) => x.marks).map(of) }; });
    await p.evaluate(() => { S.indCfg = indsFrom(['adr', 'swing', 'zigzag'].map((type, i) => ({ v: 2, id: `f${i}`, type }))); indsChanged(); resetView(); });
    await p.waitForTimeout(700);
    const phoneNames = await d.names();
    await d.shot('phone_opens');
    await d.replay(at);
    await p.evaluate(() => { S.indCfg = indsFrom(['adr', 'zigzag', 'macross', 'squeeze'].map((type, i) => ({ v: 2, id: `f${i}`, type }))); indsChanged(); });
    await p.waitForTimeout(700);
    await d.view(90, 6);
    out.phone = { wide: [await wide(p)], names: phoneNames };
    await d.shot('phone');
    await p.evaluate(() => openSt(true));
    await p.fill('#st-q', 'fractal');
    await p.locator('#st-list .st-row input[type=checkbox]').first().tap();
    await p.waitForTimeout(300);
    out.phone.on = await p.evaluate(() => S.indCfg.map((c) => c.type));
    out.phone.wide.push(await wide(p));
    await d.shot('phone_search');
    await p.evaluate(() => { openSt(false); indOpenSettings('f1'); });
    await p.waitForTimeout(400);
    out.phone.wide.push(await wide(p));
    await d.shot('phone_dialog');
    await p.locator('#ind-dlg .ind-cancel').tap();
    await p.evaluate(() => { S.indCfg = []; indsChanged(); S.st.orng = true; studiesChanged('orng'); legendSettings('orng'); });
    await p.waitForTimeout(400);
    await p.selectOption('#ind-dlg .ind-tpl', { label: 'Load: Asia, London, New York' });
    await p.waitForTimeout(200);
    out.phone.wide.push(await wide(p));
    out.phone.rows = await p.evaluate(() => { const b = document.querySelector('#ind-dlg').getBoundingClientRect(); return [...document.querySelectorAll('#ind-dlg .orwins .lvl > *')].filter((x) => x.offsetWidth && x.getBoundingClientRect().right > b.right + 1).length; });
    await p.evaluate(() => document.querySelector('#ind-dlg .orwins').scrollIntoView());
    await d.shot('phone_sessions_dialog');
    await p.locator('#ind-dlg .ind-ok').tap();
    await p.waitForFunction(() => S.orx.orng?.days.length >= 1 && S.orx.orng.days.at(-1).wins.length === 3, null, { timeout: 60000 });
    await p.waitForTimeout(500);
    await d.view(260, 10);
    await d.shot('phone_sessions');
    await d.ctx.close();

    // ==== a tablet ====
    where = 'tablet';
    d = await open(1024, 1366, true); ({ p } = d);
    await d.clear();
    await d.show('GC');
    await d.replay(at);
    await p.evaluate(() => { S.indCfg = indsFrom(['adr', 'zigzag', 'squeeze', 'delta'].map((type, i) => ({ v: 2, id: `t${i}`, type }))); indsChanged(); });
    await p.waitForTimeout(700);
    await d.view(170, 8);
    out.tablet = await wide(p);
    await d.shot('tablet');
    await p.locator('#st-btn').tap();
    await p.waitForTimeout(200);
    out.menu = await p.evaluate(() => { const r = $('#st-menu').getBoundingClientRect(); return [r.left, r.right, innerWidth]; });
    await p.fill('#st-q', 'pivot');
    await d.shot('tablet_menu');
    await d.ctx.close();
  } catch (e) { out.error = `${where}: ${e.stack}`; }
  console.log(JSON.stringify(out));
  await browser.close();
})();
