// The Opening range and session levels study in Chrome through Playwright, for test_orng_page.py: the page of a sim
// server (port) with ES's 1-minute bars of several days, walked as a trader would. Put on with a 15 and a 30 minute RTH
// window and 1x extensions; in replay at a time the windows are done, what it draws and its data window; the Indicators
// dialog's Days shown and Apply; a live minute with a new high moves the session's high; a reload keeps the settings; a
// new tab and a layout's other chart keep their own; an alert from its legend row. Logs one JSON line ({ skip } when
// Playwright or its Chrome isn't there).
//     node orng_page.js <port> <replay CT 'YYYY-MM-DDTHH:MM'> [playwright module]
'use strict';
const [port, at, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const BASE = `http://127.0.0.1:${port}/?symbol=ES`;
const out = { errors: [] };

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 800 }, serviceWorkers: 'block', timezoneId: 'America/Chicago' });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => out.errors.push(e.message));
    const ready = (f) => f.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 20 && chart.paneSize(0).height > 50
      && S.loadedSym === S.symbol, null, { timeout: 30000 });
    const settle = (f = page) => f.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    let navAt = 0;
    page.on('framenavigated', (f) => { if (f === page.mainFrame()) navAt = Date.now(); });
    const frames = () => [0, 1].map((i) => page.frames().find((f) => f.url().includes(`cell=${i}`))).filter(Boolean);
    async function load(cells = 0) {   // the page (and its charts), loaded and settled: a first visit may load it again
      do {
        if (cells) {
          await page.waitForFunction((n) => document.querySelectorAll('#grid iframe').length === n, cells, { timeout: 30000 });
          for (const f of frames()) await ready(f);
        } else await ready(page);
        await page.waitForTimeout(300);
      } while (Date.now() - navAt < 1500);
      await page.waitForTimeout(500);
    }
    // each copy on the chart: its settings and what it draws (the latest day's windows, its lines' labels and prices)
    const ors = (f = page) => f.evaluate(() => Object.fromEntries(orKeys().filter((k) => k in S.st).map((k) => [k, { on: !!S.st[k], name: orName(k), a: orOf(k),
      days: (S.orx[k]?.days || []).map((d) => ({ day: d.day, hi: d.hi, lo: d.lo, open: d.open, prior: d.prior, wins: d.wins.map((w) => w && { hi: w.hi, lo: w.lo, done: w.done, start: w.start, end: w.end, lineEnd: w.lineEnd }) })),
      lines: (S.orx[k]?.items || []).filter((x) => x.label).map((x) => [x.label, x.lastPrice ?? x.price]) }])));

    await page.goto(BASE);
    await load();
    // ---- put on: Studies ▾ > Opening range and session levels, the box; then its settings ----
    await page.evaluate(() => {
      for (const k of ['amt', 'ifthen', 'lines', 'gap', 'hema']) if (S.st[k]) { S.st[k] = false; studiesChanged(k); }
      openSt(true);
    });
    out.row = await page.evaluate(() => !!document.querySelector('#st-list .st-row[data-id="orng"]'));
    await page.click('#st-list .st-row[data-id="orng"] input[type=checkbox]');
    await page.evaluate(() => openSt(false));
    await page.evaluate(() => orSetOne('orng', { wins: [{ on: true, start: 'rth', min: 15, color: '#26a69a' }, { on: true, start: 'rth', min: 30, color: '#ffa726' }], extOn: true, ext: [1] }));
    await page.waitForFunction(() => S.orm.bars.length > 500, null, { timeout: 30000 });
    // ---- replay at a time both windows are done ----
    await page.evaluate((t) => replayStart(ctInputToMs(t)), at);
    await page.waitForFunction(() => S.replay && !S.replay.busy && S.bars.length > 20 && !S.orm.busy && orDayCount() >= 3 && S.orx.orng?.days.length
      && S.orx.orng.days.at(-1).wins.every((w) => w?.done), null, { timeout: 30000 });
    await settle();
    out.replay = await ors();
    out.dwin = await page.evaluate(() => { S.cs.dataWin = true; return orDataCells(S.bars.length - 1); });
    out.legend = await page.evaluate(() => document.querySelector('#legend-st .lg-row[data-id="orng"]')?.textContent || '');
    // ---- the Indicators dialog: Days shown 2, Apply ----
    await page.evaluate(() => legendSettings('orng'));
    await page.waitForSelector('#ind-dlg:not([hidden])');
    out.dialog = await page.evaluate(() => ({ title: $('#ind-dlg .ind-title').textContent, groups: [...document.querySelectorAll('#ind-dlg .ind-body details summary')].map((x) => x.firstChild.textContent),
      windows: document.querySelectorAll('#ind-dlg .orwins .lvl').length }));
    await page.fill('[id="ind-or:orng-days"]', '2');
    await page.dispatchEvent('[id="ind-or:orng-days"]', 'change');
    await page.click('#ind-dlg .ind-apply');
    await page.waitForFunction(() => S.orx.orng?.days.length === 2, null, { timeout: 30000 });
    out.days2 = (await ors()).orng.days.map((d) => d.day);
    await page.click('#ind-dlg .ind-cancel');
    await page.evaluate(() => replayExit());
    await load();
    await page.waitForFunction(() => !S.replay && S.orx.orng?.days.length === 2, null, { timeout: 30000 });
    // ---- live: a minute with a new high moves the session's high (and its step line's last value) ----
    out.live = await page.evaluate(async () => {
      const last = S.orm.bars.at(-1), d = S.orx.orng.days.at(-1), up = d.hi + 25;
      const was = { hi: d.hi, step: S.orx.orng.items.find((x) => x.k === 'step' && x.label === 'High')?.lastPrice };
      onMessage({ type: 'bars', id: S.orm.id, bars: [{ t: last.t + 60_000, o: last.c, h: up, l: last.c, c: up - 0.25 }] });   // the next minute
      const step = () => S.orx.orng.items.find((x) => x.k === 'step' && x.label === 'High')?.lastPrice, t0 = Date.now();
      do await new Promise((r) => setTimeout(r, 100)); while (step() !== up && Date.now() - t0 < 8000);   // drawn at the page's next turn (later on a busy PC)
      const now = S.orx.orng.days.at(-1);
      return { was, up, hi: now.hi, step: step(), legend: document.querySelector('#legend-st .lg-row[data-id="orng"]')?.textContent };
    });
    // ---- a reload keeps the settings ----
    await page.reload();
    await load();
    await page.waitForFunction(() => S.orx.orng?.days.length === 2, null, { timeout: 30000 });
    out.reloaded = await ors();
    // ---- a second tab of ES: its own copy; there the 30 minute window off and another copy added; tab 1 keeps its own ----
    await page.evaluate(() => addTab(S.tab, false));
    await load();
    await page.evaluate(() => { const a = orOf('orng'); orSetOne('orng', { wins: a.wins.map((w) => (w.min === 30 ? { ...w, on: false } : w)) }); orAdd(); });
    await settle();
    out.tab2 = await ors();
    await page.evaluate(() => openTab(0));
    await load();
    out.tab1 = await ors();
    // ---- Apply to all charts from tab 1: Days shown 3 on the first copy of every tab (tab 2's too); tab 2's second copy
    // keeps its own ----
    await page.evaluate(() => legendSettings('orng'));
    await page.waitForSelector('#ind-dlg:not([hidden])');
    await page.fill('[id="ind-or:orng-days"]', '3');
    await page.dispatchEvent('[id="ind-or:orng-days"]', 'change');
    await page.click('#ind-dlg .ind-all');
    await page.waitForSelector('#ask-dlg:not([hidden])');
    out.allAsk = await page.evaluate(() => $('#ask-msg').textContent);
    await page.click('#ask-ok');
    await page.waitForTimeout(800);
    out.all = await page.evaluate(() => ({ here: orOf('orng').days, tab2: S.tabs[1].own.orngs.orng.days, tab2wins: S.tabs[1].own.orngs.orng.wins.map((w) => w.on),
      tab2second: S.tabs[1].own.orngs.orng_2?.days }));
    await page.evaluate(() => indDlg.open(false));
    // ---- an alert from its legend row: its lines; the OR 15 high saved, as the server names it ----
    await page.evaluate(() => openAlertDialog({ src: 'orng', or: 'orng' }));
    out.alert = await page.evaluate(() => ({ src: $('#al-src').value, shown: !$('#al-or-row').hidden, lines: [...$('#al-orline').options].map((o) => o.text) }));
    await page.selectOption('#al-orline', { label: 'OR 15 high' });
    await page.click('#al-ok');
    await page.waitForFunction(() => $('#al-dlg').hidden, null, { timeout: 10000 });
    out.saved = await page.evaluate(async () => (await api('GET', '/api/alerts')).filter((a) => a.params.study === 'orng').map((a) => [a.params, describe(a)[0]]));
    // ---- a two-chart layout of ES: a copy added on one chart is not on the other ----
    await page.evaluate(() => localStorage.setItem('layout', '2'));
    await page.reload();
    await load(2);
    const [fa, fb] = frames();
    await fa.evaluate(() => orAdd());
    await settle(fa);
    out.layout = { a: Object.values(await ors(fa)).filter((x) => x.on).map((x) => x.name), b: Object.values(await ors(fb)).filter((x) => x.on).map((x) => x.name) };
  } catch (e) {
    out.error = `${e.message}\n${e.stack}`;
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
