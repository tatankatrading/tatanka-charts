// The chart's VWAPs in Chrome through Playwright, for test_vwap_page.py: the page of a sim server (port) with ES's
// 1-minute bars, walked as a trader would. A chart saved before (the session and RTH VWAP on, the 1σ switch) opens as
// it was; the legend rows in the lines' colors; the session VWAP's bands set in the Indicators dialog (1.5 and 2.5
// standard deviations, a fill) leave the RTH VWAP's alone; + Add another puts a weekly VWAP beside them; two tabs and a
// layout's two charts each keep their own; a reload keeps them; an alert from the weekly VWAP's legend row takes its
// band from it. Logs one JSON line: what each step saw ({ skip } when Playwright or its Chrome isn't there).
//     node vwap_page.js <port> [playwright module]
'use strict';
const [port, PW] = process.argv.slice(2);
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
    const ready = (f) => f.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && chart.paneSize(0).height > 50
      && S.loadedSym === S.symbol, null, { timeout: 30000 });
    const settle = (f = page) => f.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    let navAt = 0;
    page.on('framenavigated', (f) => { if (f === page.mainFrame()) navAt = Date.now(); });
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
    const frames = () => [0, 1].map((i) => page.frames().find((f) => f.url().includes(`cell=${i}`))).filter(Boolean);
    // each VWAP on the chart: its name, settings, and its lines as drawn (color, width, shown, last value)
    const vws = (f = page) => f.evaluate(() => Object.fromEntries(vwKeys().filter((k) => k in S.st).map((k) => [k, { on: !!S.st[k], name: vwName(k), a: vwOf(k),
      lines: S.vwx[k] ? Object.fromEntries(Object.entries(S.vwx[k].lines).map(([p, s]) => [p, [s.options().color, s.options().lineWidth, s.options().visible,
        s.data().at(-1)?.value ?? null]])) : null }])));
    const legendColors = () => page.evaluate(() => Object.fromEntries([...document.querySelectorAll('#legend-st .lg-row')]
      .filter((r) => isVw(r.dataset.id)).map((r) => { const sp = r.querySelector('.lg-t span') || r.querySelector('.lg-t'); return [r.dataset.id, [getComputedStyle(sp).color, r.textContent]]; })));

    // ---- a chart saved before: the session and RTH VWAP on, the one 1σ switch, no VWAP settings ----
    await page.goto(BASE);
    await load();
    await page.evaluate(() => {
      const st = { ...S.st, ve: true, vr: true, b1: true, b2: false, b3: false, amt: false, ifthen: false, lines: false, gap: false, hema: false };
      S.tabs[S.tab].own = { ...S.tabs[S.tab].own, st, vwaps: undefined };
      localStorage.setItem('chartTabs', JSON.stringify(S.tabs));
      localStorage.removeItem('vwaps');
    });
    await page.reload();
    await load();
    out.before = await vws();
    out.legend = await legendColors();
    // ---- the session VWAP's bands in the Indicators dialog: band 1 at 1.5, band 2 on at 2.5, fill 2 at 20% ----
    await page.evaluate(() => legendSettings('ve'));
    await page.waitForSelector('#ind-dlg:not([hidden])');
    out.dialog = await page.evaluate(() => ({ title: $('#ind-dlg .ind-title').textContent, groups: [...document.querySelectorAll('#ind-dlg .ind-body details summary')].map((x) => x.firstChild.textContent),
      list: [...document.querySelectorAll('#ind-dlg .ind-item .nm')].map((x) => x.textContent) }));
    const ctl = (name) => `[id="ind-vw:ve-${name}"]`;   // (the dialog's control for a setting of 'vw:ve')
    const setNum = async (name, v) => { await page.fill(ctl(name), String(v)); await page.dispatchEvent(ctl(name), 'change'); };
    await setNum('m1', 1.5);
    await page.check(ctl('b2'));
    await page.dispatchEvent(ctl('b2'), 'change');
    await setNum('m2', 2.5);
    await page.evaluate(() => {   // Fill 2: shown, 20%
      const row = document.querySelector('#ind-dlg .set[data-name="f2"]'), box = row.querySelector('input[type=checkbox]'), op = row.querySelector('input[type=number]');
      box.checked = true; op.value = '20'; box.dispatchEvent(new Event('change')); op.dispatchEvent(new Event('change'));
    });
    await page.click('#ind-dlg .ind-ok');
    await settle();
    out.banded = await vws();
    // ---- + Add another: a weekly VWAP beside them ----
    await page.evaluate(() => { stOpen = 've'; openSt(true); });
    out.panel = await page.evaluate(() => ({ anchor: $('#vw-anchor').value, info: $('#vw-info').textContent, more: $('#vw-more').textContent }));
    await page.click('#vw-more');
    await settle();
    out.added = await vws();
    out.menu = await page.evaluate(() => [...document.querySelectorAll('#st-list .st-row.on .st-name > span:first-child')].map((x) => x.textContent).filter((t) => t.startsWith('VWAP')));
    await page.evaluate(() => openSt(false));
    out.legend2 = await legendColors();
    out.fills = await page.evaluate(() => vwPrim.getState().map((x) => x.fills.map((f) => [f.k, f.color])));
    // ---- a reload keeps them ----
    await page.reload();
    await load();
    out.reloaded = await vws();
    // ---- two tabs of ES: the weekly one taken off on tab 2 stays on tab 1; tab 2's session bands changed, tab 1's not ----
    await page.evaluate(() => addTab(S.tab, false));
    await load();
    await page.evaluate(() => { vwRemove('vw_2'); vwSetOne('ve', { bands: [{ on: false, m: 1 }, { on: false, m: 2 }, { on: false, m: 3 }] }); });
    out.tab2 = await vws();
    await page.evaluate(() => openTab(0));
    await load();
    out.tab1 = await vws();
    // ---- an alert from the weekly VWAP's legend row: its bands, from the chart copy ----
    await page.evaluate(() => vwSetOne('vw_2', { bands: [{ on: true, m: 1.25 }, { on: true, m: 2 }, { on: false, m: 3 }] }));
    await page.evaluate(() => openAlertDialog({ src: vwStudy('vw_2'), vw: 'vw_2' }));
    out.alert = await page.evaluate(() => ({ src: $('#al-src').value, lines: [...$('#al-band').options].map((o) => [o.value, o.text]), shown: !$('#al-band-row').hidden }));
    await page.selectOption('#al-band', '-1.25');
    await page.click('#al-ok');
    await page.waitForFunction(() => $('#al-dlg').hidden, null, { timeout: 10000 });
    // ...and with Percentage bands on the copy, its +2% band
    await page.evaluate(() => vwSetOne('vw_2', { mode: 'pct' }));
    await page.evaluate(() => openAlertDialog({ src: vwStudy('vw_2'), vw: 'vw_2' }));
    await page.selectOption('#al-band', '2');
    await page.click('#al-ok');
    await page.waitForFunction(() => $('#al-dlg').hidden, null, { timeout: 10000 });
    out.saved = await page.evaluate(async () => (await api('GET', '/api/alerts')).filter((a) => a.kind === 'study').map((a) => [a.params, describe(a)[0]]));
    // ---- a two-chart layout of ES: each chart its own VWAPs ----
    await page.evaluate(() => localStorage.setItem('layout', '2'));
    await page.reload();
    await load(2);
    const [fa, fb] = frames();
    await fa.evaluate(() => { const k = vwAdd(); vwSetOne(k, { anchor: 'month' }); });
    await settle(fa);
    out.layout = { a: Object.values(await vws(fa)).filter((x) => x.on).map((x) => x.name), b: Object.values(await vws(fb)).filter((x) => x.on).map((x) => x.name) };
    // ---- Apply to all charts from chart 1's weekly VWAP: band 3 on at 3.5, green; chart 2's weekly takes it (its eye
    // kept: hidden), the monthly and the session VWAPs keep theirs; a reload keeps it ----
    await fb.evaluate(() => hideStudy('vw_2', true));
    const before = { a: await vws(fa), b: await vws(fb) };
    await fa.evaluate(() => legendSettings('vw_2'));
    await fa.waitForSelector('#ind-dlg:not([hidden])');
    const vctl = (name) => `[id="ind-vw:vw_2-${name}"]`;
    await fa.check(vctl('b3'));
    await fa.dispatchEvent(vctl('b3'), 'change');
    await fa.fill(vctl('m3'), '3.5');
    await fa.dispatchEvent(vctl('m3'), 'change');
    out.allButton = await fa.evaluate(() => !$('#ind-dlg .ind-all').hidden);
    await fa.click('#ind-dlg .ind-all');
    await fa.waitForSelector('#ask-dlg:not([hidden])');
    out.vwAllAsk = await fa.evaluate(() => $('#ask-msg').textContent);
    await fa.click('#ask-ok');
    await page.waitForTimeout(1000);
    await fa.evaluate(() => indDlg.open(false));
    const after = { a: await vws(fa), b: await vws(fb) };
    out.vwAll = { before, after };
    await page.reload();
    await load(2);
    out.vwAllReloaded = { a: await vws(frames()[0]), b: await vws(frames()[1]) };
  } catch (e) {
    out.error = `${e.message}\n${e.stack}`;
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
