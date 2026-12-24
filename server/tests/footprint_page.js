// The footprint in Chrome through Playwright, for test_footprint_page.py: the page of a sim server (port) holding ES
// trades of one morning (A: a buy stack, B and C touch its zone, D trades through it, E: a sell stack, F: an ask against
// an empty row), walked as a trader would at 1400 x 800 or at 390 x 844 (a phone). Footprint settings saved before
// (two tabs, each its own) load as they were; the Studies box turns it on; the stacked zones, the imbalance marks in Bid x
// Ask, Delta and Volume and zoomed out, and the statistics rows are read back from the screen's pixels; the minimum
// difference from the panel, Against an empty row and the statistics rows from Settings… (the Indicators dialog); a
// reload keeps them, and the other tab keeps its own. Screenshots into <shots>. Logs one JSON line ({ skip } when
// Playwright or its Chrome isn't there).
//     node footprint_page.js <port> <shots dir> <data JSON: { t: [bar open times A..F], p0, old: [tab 1's, tab 2's] }> <desktop|phone>
'use strict';
const [port, shots, dataJson, only] = process.argv.slice(2);
const DATA = JSON.parse(dataJson);
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const BASE = `http://127.0.0.1:${port}/?symbol=ES`;
const out = { errors: [] };

async function device(browser, name, vp, phone) {
  const ctx = await browser.newContext({ viewport: vp, deviceScaleFactor: 2, serviceWorkers: 'block', timezoneId: 'America/Chicago', isMobile: phone, hasTouch: phone });
  // a browser from before these settings: two ES 5m tabs, each with footprint settings of its own (minVol: always 0)
  await ctx.addInitScript((old) => {
    if (sessionStorage.getItem('seeded')) return;
    sessionStorage.setItem('seeded', '1');
    const look = (fp) => ({ cs: {}, barsOff: false, rth: false, scale: '', fp, amt: '' });
    localStorage.setItem('fpSet', JSON.stringify(old[0]));
    localStorage.setItem('chartTabs', JSON.stringify([{ id: 'fpa', sym: 'ES', spec: '5m', look: look(old[0]) }, { id: 'fpb', sym: 'ES', spec: '5m', look: look(old[1]) }]));
    localStorage.setItem('chartTab', '0');
    localStorage.setItem('sym', 'ES');
    localStorage.setItem('spec', '5m');
  }, DATA.old);
  const page = await ctx.newPage();
  page.on('pageerror', (e) => out.errors.push(`${name}: ${e.message}`));
  let navAt = 0;
  page.on('framenavigated', (f) => { if (f === page.mainFrame()) navAt = Date.now(); });
  const load = async () => {   // loaded and settled: a first visit may load it again
    do {
      await page.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && chart.paneSize(0).height > 50 && S.loadedSym === S.symbol
        && S.spec === '5m', null, { timeout: 30000 });
      await page.waitForTimeout(300);
    } while (Date.now() - navAt < 1500);
    await page.waitForTimeout(500);
  };
  const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
  // the bars A..F in view at sp px a bar, A second (clear of the statistics rows' labels); then their footprints in.
  // Nothing over the chart: the pointer off it (no crosshair), no toast.
  const view = async (sp) => {
    await page.mouse.move(vp.width - 2, 2);
    await page.evaluate(([t, sp]) => {
      const i = S.bars.findIndex((b) => b.t === t), ts = chart.timeScale();
      ts.applyOptions({ barSpacing: sp });
      ts.scrollToPosition(i - 1.6 + ts.width() / sp - (S.bars.length - 1), false);   // the right edge's place, in bars from the last
      $('#toast').classList.remove('show');
    }, [DATA.t[0], sp]);
    await page.waitForFunction((ts) => ts.every((t) => S.fp.has(S.bars.find((b) => b.t === t)?.seq)), DATA.t, { timeout: 30000 });
    await page.waitForTimeout(300);
    await page.evaluate(() => $('#toast').classList.remove('show'));
    await settle();
  };
  // where things are on the screen: bar k's (of A..F) middle and its cells' edges, a price's y
  const geo = () => page.evaluate((ts0) => {
    const c = $('#chart').getBoundingClientRect(), left = c.left + chart.priceScale('left').width(), ts = chart.timeScale(), sp = ts.options().barSpacing;
    const bars = ts0.map((t) => {
      const i = S.bars.findIndex((b) => b.t === t), x = left + ts.logicalToCoordinate(i), l = x - sp / 2 + 1, cx0 = l + 8;
      return { i, x, cx0, cw: x + sp / 2 - 1 - cx0 };
    });
    return { bars, top: c.top, left, right: left + chart.paneSize(0).width, bottom: c.top + chart.paneSize(0).height, sp };
  }, DATA.t);
  const y = (price) => page.evaluate(([p]) => $('#chart').getBoundingClientRect().top + candles.priceToCoordinate(p), [price]);
  const tickPrice = (k) => (DATA.p0 + k) * 0.25;
  // the color most of a strip w x 1 has, at (x, y)
  const px = async (x, yy, w = 4) => {
    const png = await page.screenshot({ clip: { x: Math.round(x), y: Math.round(yy), width: w, height: 1 } });
    return page.evaluate(async (b64) => {
      const im = new Image(); im.src = `data:image/png;base64,${b64}`; await im.decode();
      const c = document.createElement('canvas'); c.width = im.width; c.height = 1;
      const g = c.getContext('2d'); g.drawImage(im, 0, 0);
      const d = g.getImageData(0, 0, im.width, 1).data, n = {};
      for (let i = 0; i < d.length; i += 4) { const k = `${d[i]},${d[i + 1]},${d[i + 2]}`; n[k] = (n[k] || 0) + 1; }
      return Object.entries(n).sort((a, b) => b[1] - a[1])[0][0].split(',').map(Number);
    }, png.toString('base64'));
  };
  const shot = (file) => page.screenshot({ path: `${shots}/${name}_${file}.png` });
  return { ctx, page, load, settle, view, geo, y, px, shot, tickPrice };
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    for (const [name, vp, phone, sp] of [['desktop', { width: 1400, height: 800 }, false, 80], ['phone', { width: 390, height: 844 }, true, 40]]) {
      if (only && name !== only) continue;   // each on a server of its own: the settings follow the workspace to every device
      const d = await device(browser, name, vp, phone), { page } = d, o = out[name] = {};
      await page.goto(BASE);
      await d.load();
      // ---- the settings saved before, each tab's ----
      o.loaded = await page.evaluate(() => ({ tab: S.tab, set: S.fpSet }));
      // ---- on from the Studies menu: its box; Bid x Ask. Its panel shows the settings ----
      await page.evaluate(() => {
        for (const k of ['amt', 'ifthen', 'lines', 'gap', 'hema']) if (S.st[k]) { S.st[k] = false; studiesChanged(k); }
        openSt(true);
        stOpen = 'fp';
        renderStudiesMenu();
      });
      o.loaded.ui = await page.evaluate(() => ({ rows: $('#fp-rows').value, ratio: $('#fp-ratio').value, poc: $('#fp-poc').checked, min: $('#fp-min').value }));
      await page.click('#st-list .st-row[data-id="fp"] input[type=checkbox]');
      await page.evaluate(() => openSt(false));
      o.mode = await page.evaluate(() => S.st.fp);
      await d.view(sp);
      // ---- the stacked zones: A's buy zone ends at D (B and C only touch it), E's sell zone is still on ----
      o.zones = await page.evaluate(([t0, t5]) => {
        const i0 = S.bars.findIndex((b) => b.t === t0), i5 = S.bars.findIndex((b) => b.t === t5);
        return fpZones(S.bars, (q) => S.fp.get(q), i0, i5, 1, { ...S.fpSet, tick: 0.25 }).map((z) => ({ ...z, i: z.i - i0, end: z.end == null ? null : z.end - i0 }));
      }, [DATA.t[0], DATA.t[5]]);
      let g = await d.geo();
      o.sp = g.sp;
      const [A, B, , D, E, F] = g.bars;
      const yBuy = await d.y(d.tickPrice(2)), ySell = await d.y(d.tickPrice(11)), yAbove = await d.y(d.tickPrice(14.5));
      o.pixels = {
        buyZoneInB: await d.px(B.x - g.sp / 2 + 3, yBuy, 3),          // the gap left of B's cells, at the zone: tinted blue
        buyZoneAfterD: await d.px(E.x - g.sp / 2 + 3, yBuy, 3),       // left of E's cells: ended at D
        sellZoneRight: await d.px(F.x + g.sp, ySell, 20),            // right of F, at E's zone: tinted red
        aboveSellZone: await d.px(F.x + g.sp, yAbove, 20),           // above it: the background
        background: await page.evaluate(() => S.cs.bg),
      };
      await d.shot('1_bidask_zones');
      // ---- the imbalance marks on A's cells (buy, right edge) and E's (sell, left edge), in each mode ----
      const yA = await d.y(d.tickPrice(2)), yE = await d.y(d.tickPrice(11));
      o.marks = {};
      for (const mode of ['bidask', 'delta', 'volume']) {
        await page.evaluate((m) => { S.st.fp = m; studiesChanged('fp'); }, mode);
        await d.view(sp);
        g = await d.geo();
        o.marks[mode] = { buy: await d.px(g.bars[0].cx0 + g.bars[0].cw - 3, yA, 1), sell: await d.px(g.bars[4].cx0 + 2, yE, 1),
          none: await d.px(g.bars[1].cx0 + g.bars[1].cw - 3, await d.y(d.tickPrice(5)), 1) };
        if (mode === 'delta') await d.shot('2_delta_marks');
      }
      // too narrow for the numbers (38 px): the marks still there
      await d.view(38);
      g = await d.geo();
      o.marks.narrow = { buy: await d.px(g.bars[0].cx0 + g.bars[0].cw - 3, await d.y(d.tickPrice(2)), 1), sp: g.sp };
      await d.shot('3_no_numbers');
      // zoomed out (20 px): ticks beside the candles
      await d.view(20);
      g = await d.geo();
      o.marks.zoomedOut = { sp: g.sp, buy: await d.px(g.bars[0].x + 7, await d.y(d.tickPrice(2)), 2), sell: await d.px(g.bars[4].x - 8, await d.y(d.tickPrice(11)), 2) };
      await d.shot('4_zoomed_out');
      // ---- the statistics rows: volume, delta and cumulative delta at the bottom; the bars above them ----
      await d.view(sp);
      g = await d.geo();
      const rowY = (r) => g.bottom - (3 * 14 + 3) + 2 + r * 14 + 3;   // a row's upper part (its number in the middle)
      o.stats = {
        values: await page.evaluate((ts) => { const i = S.bars.findIndex((b) => b.t === ts[0]); return fpStatValues(S.bars, (q) => S.fp.get(q), i, i + 5, S.fpSet.stats); }, DATA.t),
        minmax: await page.evaluate((ts) => ts.map((t) => { const f = S.fp.get(S.bars.find((b) => b.t === t).seq); return [f.dmin, f.dmax]; }), DATA.t),
        deltaA: await d.px(g.bars[0].x + g.sp / 2 - 7, rowY(1), 4), deltaE: await d.px(g.bars[4].x + g.sp / 2 - 7, rowY(1), 4),   // clear of the number
        margin: await page.evaluate(() => chart.priceScale('right').options().scaleMargins.bottom),
        band: await page.evaluate(() => fpStatsHeight(S.fpSet.stats.length) / chart.paneSize(0).height),
        lowestBar: await page.evaluate((ts) => Math.max(...ts.map((t) => candles.priceToCoordinate(S.bars.find((b) => b.t === t).l))), DATA.t),
        paneH: await page.evaluate(() => chart.paneSize(0).height),
      };
      // ---- the minimum difference from the panel: 60 leaves no stack (40 against 1 or 2 is under 60 more) ----
      await page.evaluate(() => { openSt(true); stOpen = 'fp'; renderStudiesMenu(); });
      await page.fill('#fp-min', '60');
      await page.dispatchEvent('#fp-min', 'change');
      o.min60 = await page.evaluate(([t0, t5]) => {
        const i0 = S.bars.findIndex((b) => b.t === t0), i5 = S.bars.findIndex((b) => b.t === t5);
        return { set: S.fpSet.minDiff, zones: fpZones(S.bars, (q) => S.fp.get(q), i0, i5, 1, { ...S.fpSet, tick: 0.25 }).length, info: $('#fp-info').textContent };
      }, [DATA.t[0], DATA.t[5]]);
      await page.fill('#fp-min', '10');
      await page.dispatchEvent('#fp-min', 'change');
      await page.evaluate(() => document.querySelector('#st-list .st-row[data-id="fp"]')?.scrollIntoView({ block: 'start' }));
      await d.settle();
      await d.shot('5_studies_panel');
      o.panelOverflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      // ---- Settings…: the Indicators dialog. Against an empty row on, all seven statistics rows; OK ----
      await page.click('#fp-set');
      await page.waitForSelector('#ind-dlg:not([hidden])');
      o.dialog = await page.evaluate(() => ({ title: $('#ind-dlg .ind-title').textContent,
        groups: [...document.querySelectorAll('#ind-dlg .ind-body details summary')].map((x) => x.firstChild.textContent),
        overflow: document.documentElement.scrollWidth - innerWidth }));
      await d.shot('6_settings_dialog');
      // 1 row is no stack: refused, the row marked, nothing saved; 3 again
      await page.fill('[id="ind-fp-stack"]', '1');
      await page.dispatchEvent('[id="ind-fp-stack"]', 'change');
      await page.click('#ind-dlg .ind-apply');
      await page.waitForTimeout(300);
      o.stack1 = await page.evaluate(() => ({ bad: !!document.querySelector('#ind-dlg .set[data-name="stack"]')?.classList.contains('bad'), stack: S.fpSet.stack,
        toast: $('#toast').textContent }));
      await page.fill('[id="ind-fp-stack"]', '3');
      await page.dispatchEvent('[id="ind-fp-stack"]', 'change');
      await page.check('[id="ind-fp-empty"]');
      for (const k of ['dpct', 'dmin', 'dmax', 'dchg']) await page.check(`[id="ind-fp-st_${k}"]`);
      await page.click('#ind-dlg .ind-ok');
      await page.waitForFunction(() => $('#ind-dlg').hidden, null, { timeout: 10000 });
      await d.view(sp);
      g = await d.geo();
      o.after = await page.evaluate((t5) => ({ set: S.fpSet, buyF: [...fpImbOf(S.fp.get(S.bars.find((b) => b.t === t5).seq), 1, S.fpSet).buy] }), DATA.t[5]);
      o.after.markF = await d.px(g.bars[5].cx0 + g.bars[5].cw - 3, await d.y(d.tickPrice(6)), 1);
      o.after.margin = await page.evaluate(() => chart.priceScale('right').options().scaleMargins.bottom);
      await d.shot('7_stats_all');
      // ---- a reload keeps them; the other tab kept its own, and has them still after a visit ----
      await page.reload();
      await d.load();
      o.reloaded = await page.evaluate(() => ({ set: S.fpSet, fp: S.st.fp }));
      await page.evaluate(() => openTab(1));
      await d.load();
      o.tab2 = await page.evaluate(() => ({ tab: S.tab, set: S.fpSet }));
      await page.evaluate(() => openTab(0));
      await d.load();
      o.back = await page.evaluate(() => S.fpSet);
      await d.ctx.close();
    }
  } catch (e) {
    out.error = `${e.message}\n${e.stack}`;
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
