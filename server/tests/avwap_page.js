// The anchored VWAP in Chrome through Playwright, for test_avwap_page.py: the page of a sim server (port) with ES's
// 1-minute bars, walked as a trader would. The old per-symbol anchor in a two-chart layout of ES (chart 1 takes it,
// though chart 2 loads first; the key goes, a second load takes nothing), and in three charts of ES at the end; one added on one chart of the layout by tapping a bar, one removed with
// its ✕ (the other chart untouched); on one chart, two tabs of ES (each its own); another symbol (none of ES's); the ▲
// dragged and the time typed; its settings changed in the menu and the page loaded again; the legend and the data
// window. Logs one JSON line: what each step saw ({ skip } when Playwright or its Chrome isn't there).
//     node avwap_page.js <port> [playwright module]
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
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 800 }, serviceWorkers: 'block' });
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
    const frames = (n = 2) => [...Array(n).keys()].map((i) => page.frames().find((f) => f.url().includes(`cell=${i}`))).filter(Boolean);
    // the layout's first charts' pages held back (cell 0 longest), so a later chart loads first
    const late = { 0: 2500, 1: 1200 };
    const holdBack = (on) => (on ? page.route((u) => u.searchParams.get('cell') in late, async (r) => {
      await new Promise((res) => setTimeout(res, late[new URL(r.request().url()).searchParams.get('cell')]));
      await r.continue();
    }) : page.unrouteAll({ behavior: 'wait' }));
    const loadedAt = (fs) => Promise.all(fs.map((f) => f.evaluate(() => performance.timing.domContentLoadedEventStart)));
    const avs = (f) => f.evaluate(() => ({ all: S.av.map((a) => [a.sym, a.t, !!a.old]), shown: avShown().length, lines: Object.keys(S.avx).length }));
    // a bar's middle on the screen: in a layout's chart, its frame's place in the page added
    async function barPoint(f, i, off = { x: 0, y: 0 }) {
      const p = await f.evaluate((j) => {
        chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, j - 30), to: j + 30 });
        return new Promise((r) => requestAnimationFrame(() => {
          const c = $('#chart').getBoundingClientRect();
          r({ x: c.left + chart.timeScale().logicalToCoordinate(j), y: c.top + candles.priceToCoordinate((S.bars[j].h + S.bars[j].l) / 2), t: S.bars[j].t });
        }));
      }, i);
      return { x: p.x + off.x, y: p.y + off.y, t: p.t };
    }
    const ctMs = (f, s) => f.evaluate((v) => ctInputToMs(v), s);

    await page.goto(BASE);
    await load();
    // ---- a two-chart layout of ES, its charts opened once (each keeps its own studies from then on) ----
    await page.evaluate(() => localStorage.setItem('layout', '2'));
    await page.reload();
    await load(2);
    out.cells = await Promise.all(frames().map((f) => f.evaluate(() => [S.symbol, TK_CELL])));
    // ---- the old key: one anchor for every chart of ES ----
    const t9 = await ctMs(page, '2026-11-16T09:00');
    await page.evaluate((t) => localStorage.setItem('anchor:ES', String(t)), t9);
    await holdBack(true);   // chart 2 loads first: chart 1 takes it all the same
    await page.reload();
    await load(2);
    out.migrated = await Promise.all(frames().map(avs));
    out.loadedAt = await loadedAt(frames());
    await holdBack(false);
    out.keyAfter = await page.evaluate(() => localStorage.getItem('anchor:ES'));
    await page.reload();
    await load(2);
    out.migratedAgain = await Promise.all(frames().map(avs));
    // ---- one added on the chart that has it: + Tap a bar, then the bar (the other chart untouched) ----
    const fs = frames(), a = out.migratedAgain[0].all.length ? 0 : 1, fa = fs[a], fb = fs[1 - a];
    const box = await (await fa.frameElement()).boundingBox();
    await fa.evaluate(() => avTap(null));
    const bp = await barPoint(fa, 40, { x: box.x, y: box.y });
    await page.mouse.click(bp.x, bp.y);
    await settle(fa);
    out.tapped = { a: await avs(fa), b: await avs(fb), at: bp.t };
    // removed with its ✕ in Studies ▾ > Anchored VWAP: the other one stays
    await fa.evaluate(() => { stOpen = 'avwap'; openSt(true); });
    const id = await fa.evaluate((t) => S.av.find((x) => x.t !== t).id, bp.t);
    await fa.click(`#av-list .av-card[data-id="${id}"] button[aria-label^="Remove"]`);
    await fa.evaluate(() => openSt(false));
    out.removed = { a: await avs(fa), b: await avs(fb) };
    out.layoutStore = await page.evaluate(() => {   // each chart's own, in its open tab's studies
      const tabs = (k) => JSON.parse(localStorage.getItem(k) || '[]').map((t) => (t.own?.avwaps || []).length);
      return { c0: tabs('chartTabs'), c1: tabs('c1.chartTabs') };
    });
    // ---- one chart again (the layout's first chart's studies), two tabs of ES ----
    await page.evaluate(() => localStorage.setItem('layout', '1'));
    await page.reload();
    await load();
    const n0 = (await avs(page)).all.length;
    await page.evaluate(() => addTab(S.tab, false));   // a new tab: a copy of this one's studies, open
    await page.evaluate(() => { stOpen = 'avwap'; openSt(true); });
    await page.selectOption('#av-quick', 'session');   // a quick anchor on tab 2
    const tab2 = await avs(page);
    await page.evaluate(() => openTab(0));
    await load();
    const tab1 = await avs(page);
    await page.evaluate(() => { stOpen = 'avwap'; openSt(true); });
    await page.fill('#av-at', '2026-11-16T10:00');   // a date and time typed (CT) on tab 1
    await page.click('#av-add');
    const tab1b = await avs(page);
    const t10 = await ctMs(page, '2026-11-16T10:00');
    out.tabs = { n0, tab2: tab2.all.length, tab1: tab1.all.length, tab1b: tab1b.all.map((x) => x[1]).includes(t10),
      tab2Own: await page.evaluate((t) => S.tabs[1].own.avwaps.map((x) => x.t).includes(t), t10), tab1Count: tab1b.all.length };
    // the one added on tab 1 removed: tab 2 keeps its own
    const tab2Before = await page.evaluate(() => S.tabs[1].own.avwaps.length);
    await page.evaluate((t) => legendRemove(`av:${S.av.find((x) => x.t === t).id}`), t10);
    out.tabRemove = { tab1: (await avs(page)).all.length, tab2: await page.evaluate(() => S.tabs[1].own.avwaps.length), tab2Before };
    await page.evaluate(() => openSt(false));
    // ---- several on one chart: two of its own, at the bar tapped above and at 09:30. Made here, not kept from above:
    // tab 1 still has the tapped one only when the layout's first chart took the old anchor, and either chart may
    // (whichever opens first) ----
    await page.evaluate((ts) => { S.av = S.av.filter((x) => x.sym !== 'ES'); ts.forEach((t) => avAnchor(null, t)); }, [bp.t, await ctMs(page, '2026-11-16T09:30')]);
    out.several = await page.evaluate(() => ({ shown: avShown().length, lines: Object.values(S.avx).map((x) => Object.values(x.lines).filter((l) => l.options().visible).length),
      legend: [...document.querySelectorAll('#legend-st .lg-row')].map((r) => r.textContent).filter((t) => t.startsWith('AVWAP')).length }));
    // ---- another symbol: none of ES's; back to ES: there again ----
    await page.evaluate(() => setSymbol('NQ'));
    await page.waitForFunction(() => S.loadedSym === 'NQ', null, { timeout: 30000 });
    await settle();
    out.nq = await page.evaluate(() => ({ shown: avShown().length, lines: Object.keys(S.avx).length,
      legend: [...document.querySelectorAll('#legend-st .lg-row')].some((r) => r.textContent.startsWith('AVWAP')), menu: stOn(stItem('avwap')) }));
    await page.evaluate(() => setSymbol('ES'));
    await load();
    out.es = await avs(page);
    // ---- the ▲ dragged 5 bars right moves its anchor there ----
    const drag = await page.evaluate(() => {
      const a = S.av.find((x) => x.sym === 'ES'), x = S.avx[a.id];
      chart.timeScale().setVisibleLogicalRange({ from: x.i0 - 20, to: x.i0 + 40 });
      return { id: a.id, i0: x.i0 };
    });
    await settle();
    const mk = await page.evaluate((id) => {
      const a = S.av.find((x) => x.id === id), m = avPrim.markerAt(avState(a)), c = $('#chart').getBoundingClientRect();
      return { x: c.left + m.x, y: c.top + m.y + 5, step: chart.timeScale().options().barSpacing, want: S.bars[S.avx[id].i0 + 5].t };
    }, drag.id);
    await page.mouse.move(mk.x, mk.y);
    await page.mouse.down();
    for (let k = 1; k <= 10; k++) await page.mouse.move(mk.x + mk.step * 5 * k / 10, mk.y + 2);
    await page.mouse.up();
    await settle();
    out.drag = await page.evaluate(([id, want]) => {
      const a = S.av.find((x) => x.id === id), saved = (ownTab() ? ownTab().own.avwaps : JSON.parse(localStorage.getItem('avwaps'))).find((x) => x.id === id);
      return { moved: a.t === want, saved: saved.t === want, i0: S.avx[id].i0, scroll: chart.options().handleScroll !== false };
    }, [drag.id, mk.want]);
    out.drag.from = drag.i0;
    // ---- its time typed, and TradingView's Inputs and Style changed in the menu ----
    await page.evaluate((id) => { avOpen = id; avTab = 'in'; stOpen = 'avwap'; openSt(true); }, drag.id);
    const card = `#av-list .av-card[data-id="${drag.id}"]`;
    await page.fill(`${card} input[type=datetime-local]`, '2026-11-16T11:00');
    await page.dispatchEvent(`${card} input[type=datetime-local]`, 'change');
    out.typed = await page.evaluate((id) => msToCtInput(S.av.find((x) => x.id === id).t), drag.id);
    await page.selectOption(`${card} select[aria-label="Source"]`, 'close');
    await page.selectOption(`${card} select[aria-label="Bands calculation"]`, 'pct');
    await page.locator(`${card} .av-band`).nth(1).locator('input[type=checkbox]').click();   // (the menu is drawn again: a click, not check)
    await page.locator(`${card} .av-band`).nth(1).locator('input[type=number]').fill('2.5');
    await page.locator(`${card} .av-band`).nth(1).locator('input[type=number]').dispatchEvent('change');
    await page.click(`${card} .av-tabs button:has-text("Style")`);
    const setColor = (label, v) => page.evaluate(([sel, val]) => { const e = document.querySelector(sel); e.value = val; e.dispatchEvent(new Event('change')); }, [`${card} input[aria-label="${label}"]`, v]);
    await setColor('VWAP color', '#00ff00');
    await page.selectOption(`${card} select[aria-label="VWAP width"]`, '3');
    await page.selectOption(`${card} select[aria-label="VWAP style"]`, 'dotted');
    await page.locator(`${card} input[aria-label="Fill 1 opacity %"]`).fill('20');
    await page.locator(`${card} input[aria-label="Fill 1 opacity %"]`).dispatchEvent('change');
    await page.locator(card).locator('label:has-text("Prices on the price scale") input').click();
    await page.locator(card).locator('label:has-text("Name on the line") input').click();
    const before = await page.evaluate((id) => JSON.stringify(S.av.find((x) => x.id === id)), drag.id);
    await page.evaluate(() => openSt(false));
    // ---- the page loaded again: as it was ----
    await page.reload();
    await load();
    out.reload = await page.evaluate(([id, was]) => {
      const a = S.av.find((x) => x.id === id), x = S.avx[id], o = (k) => x.lines[k].options();
      return { same: JSON.stringify(a) === was, a: { src: a.src, mode: a.mode, bands: a.bands, fill: a.fills[0].op, axis: a.axis, label: a.label, t: msToCtInput(a.t) },
        v: [o('v').color, o('v').lineWidth, o('v').lineStyle, o('v').lastValueVisible, o('v').visible], u1: [o('u1').color, o('u1').visible],
        u2: [o('u2').visible, o('l2').visible], u3: o('u3').visible };
    }, [drag.id, before]);
    // ---- the legend and the data window list its values ----
    await page.evaluate(() => { S.cs.dataWin = true; csChanged('dataWin'); legend(S.lastBar); });
    await settle();
    out.readout = await page.evaluate((id) => {
      const a = S.av.find((x) => x.id === id), v = avValues(a, S.bars.length - 1);
      return { legend: [...document.querySelectorAll('#legend-st .lg-row .lg-t')].map((r) => r.textContent).find((t) => t.startsWith(avName(a))),
        dwin: $('#dwin').textContent, name: avName(a), want: v.map(([k, x]) => [k, px(x)]) };
    }, drag.id);
    // ---- three charts of ES side by side, charts 3 and 2 loading before chart 1: the old anchor goes to chart 1 ----
    await page.evaluate((t) => { localStorage.setItem('layout', '3c'); localStorage.setItem('anchor:ES', String(t)); }, t9);
    await holdBack(true);
    await page.reload();
    await load(3);
    out.three = { cells: await Promise.all(frames(3).map((f) => f.evaluate(() => [S.symbol, TK_CELL]))),
      old: await Promise.all(frames(3).map((f) => f.evaluate(() => S.av.filter((a) => a.old).map((a) => [a.sym, a.t])))),
      loadedAt: await loadedAt(frames(3)), key: await page.evaluate(() => localStorage.getItem('anchor:ES')), t: t9 };
    await holdBack(false);
  } catch (e) {
    out.error = `${e.message}\n${e.stack}`;
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
