// The newer drawing tools in Chrome through Playwright, for test_drawtools_chrome.py: the page of a sim server (port)
// whose clock is `shift` seconds from this machine's, walked as a trader would, by mouse on a PC and by touch on a phone
// and an iPad. Logs one JSON line ({ skip } when Playwright or its Chrome isn't there); pictures go to `shots`.
//     node drawtools_page.js <port> <shift s> [shots folder, or -] [parts, or all] [playwright module]
'use strict';
const [port, shift, SHOTS = '-', PARTS = 'all', PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const BASE = `http://127.0.0.1:${port}/?symbol=ES`;
const out = { errors: [] };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  const open = async (width, height, { touch = false, store = {}, scale = 1 } = {}) => {
    const ctx = await browser.newContext({ viewport: { width, height }, serviceWorkers: 'block', timezoneId: 'America/Chicago', hasTouch: touch, isMobile: touch, deviceScaleFactor: scale });
    await ctx.addInitScript(({ off, store }) => {   // the server's clock; and what this device has saved
      const R = Date;
      window.Date = class extends R { constructor(...a) { if (a.length) super(...a); else super(R.now() + off); } static now() { return R.now() + off; } };
      for (const [k, v] of Object.entries(store)) if (localStorage.getItem(k) == null) localStorage.setItem(k, v);
    }, { off: Math.round(Number(shift) * 1000), store: { drawBar: '1', ...store } });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => out.errors.push(e.message));
    page.on('console', (m) => { if (m.type() === 'warning' && m.text().startsWith('drawtools')) out.errors.push(m.text()); });
    if (touch) page.cdp = await ctx.newCDPSession(page);
    return page;
  };
  const ready = (f) => f.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 20 && chart.paneSize(0).height > 50 && S.loadedSym === S.symbol
    && drawings.state.loadedFor === S.symbol && !S.liveWait, null, { timeout: 30000 });
  const load = async (page, bare = true) => {
    await page.goto(BASE);
    await ready(page);
    await page.waitForTimeout(1600);   // (a first visit may load it again)
    await ready(page);
    if (bare) await page.evaluate(() => { for (const k of Object.keys(S.st)) if (S.st[k] === true && k !== 'vol') { S.st[k] = false; studiesChanged(k); } });
    await page.waitForTimeout(300);
  };
  const shot = async (page, name) => { if (SHOTS !== '-') await page.screenshot({ path: `${SHOTS}/drawtools_${name}.png` }); };
  // the bars between two CT times brought into view, and where a time's bar and a price are in the window
  const view = async (page, a, b) => { await page.evaluate(([a, b]) => chart.timeScale().setVisibleLogicalRange({ from: barIndexTo(S.bars, ctInputToMs(a)) - 6, to: barIndexTo(S.bars, ctInputToMs(b)) + 8 }), [a, b]); await page.waitForTimeout(250); };
  const X = (page, s) => page.evaluate((s) => document.querySelector('#chart').getBoundingClientRect().left + logicalX(chart.timeScale(), barIndexTo(S.bars, ctInputToMs(s))), s);
  const area = (page) => page.evaluate(() => { const r = document.querySelector('#chart').getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width - chart.priceScale('right').width(), h: chart.paneSize(0).height }; });
  const list = (page) => page.evaluate(() => [...drawings.state.list.values()].map((d) => ({ id: d.id, type: d.type, name: drawings.nameOf(d), pts: d.pts, style: d.style })));
  const stored = (page) => page.evaluate(async () => (await api('GET', '/api/drawings/ES')).drawings);
  const clear = (page) => page.evaluate(async () => { drawings.select(null); await api('DELETE', '/api/drawings/ES'); for (const id of [...drawings.state.list.keys()]) drawings.state.list.delete(id); drawings.update(); });
  // the range profile drawn last (or this one), once its exact numbers are there: its levels and its box in bars
  const profile = async (page, id) => {
    const h = await page.waitForFunction((id) => {
      const d = id ? drawings.state.list.get(id) : [...drawings.state.list.values()].filter((x) => x.type === 'frvp').at(-1), b = d && drawings.rangeBox(d);
      return b?.ans?.exact ? { id: d.id, t: d.pts.map((p) => msToCtInput(p.t)), follow: !!d.style.follow, open: b.open, poc: b.ans.poc, vah: b.ans.vah, val: b.ans.val, total: b.ans.total, source: b.ans.source,
        x0: b.x0, x1: b.x1, y: candles.priceToCoordinate(b.ans.poc), l0: b.l0, l1: b.l1, n: S.bars.length } : null;
    }, id || null, { timeout: 30000 });
    return h.jsonValue();
  };
  const spec = async (page, s) => { await page.evaluate((s) => setSpec(s), s); await page.waitForFunction((s) => S.spec === s && S.bars.length > 3 && !S.liveWait, s, { timeout: 30000 }); await page.waitForTimeout(700); };
  const bar = (page) => page.evaluate(() => {
    const b = document.querySelector('#draw-bar'), seen = [...b.querySelectorAll('button')].filter((x) => x.offsetParent), r = b.getBoundingClientRect(), last = seen.at(-1).getBoundingClientRect();
    return { grouped: b.classList.contains('grouped'), n: seen.length, fits: b.scrollHeight <= b.clientHeight, whole: last.bottom <= r.bottom + 0.5, wide: seen.every((x) => x.getBoundingClientRect().width >= 26 && x.getBoundingClientRect().height >= 24) };
  });
  const menu = (page) => page.evaluate(() => {
    const m = document.querySelector('#dt-list');
    if (!m) return null;
    const r = m.getBoundingClientRect();
    return { items: [...m.children].map((b) => b.dataset.pick), on: m.querySelector('[aria-checked=true]')?.dataset.pick, row: m.firstChild.getBoundingClientRect().height, inside: r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight };
  });
  // a tool picked by mouse as it is there: its own button, else its group's triangle and the list
  const pick = async (page, t) => {
    const b = page.locator(`#draw-bar [data-tool=${t}]`);
    if (await b.isVisible()) { await b.click({ position: { x: 8, y: 8 } }); return; }
    const box = await page.locator(`#draw-bar .dg:has([data-tool=${t}]) .cur`).boundingBox();
    await page.mouse.click(box.x + box.width - 3, box.y + box.height - 3);
    await page.click(`#dt-list [data-pick=${t}]`);
  };
  const drag = async (page, a, b, steps = 8) => { await page.mouse.move(...a); await page.mouse.down(); await page.mouse.move(...b, { steps }); await page.mouse.up(); };
  const click = async (page, x, y) => { await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.up(); await page.waitForTimeout(120); };
  // by touch
  const touchAt = (page, type, x, y) => page.cdp.send('Input.dispatchTouchEvent', { type, touchPoints: type === 'touchEnd' ? [] : [{ x, y }] });
  const swipe = async (page, a, b, steps = 8) => {
    await touchAt(page, 'touchStart', ...a);
    for (let i = 1; i <= steps; i++) { await touchAt(page, 'touchMove', a[0] + ((b[0] - a[0]) * i) / steps, a[1] + ((b[1] - a[1]) * i) / steps); await sleep(16); }
    await touchAt(page, 'touchEnd');
    await page.waitForTimeout(150);
  };
  const tap = async (page, x, y) => { await touchAt(page, 'touchStart', x, y); await sleep(30); await touchAt(page, 'touchEnd'); await page.waitForTimeout(200); };
  const tapOn = async (page, sel) => { const l = page.locator(sel); await l.scrollIntoViewIfNeeded(); const b = await l.boundingBox(); await tap(page, b.x + b.width / 2, b.y + b.height / 2); };
  const rect = (page, sel) => page.evaluate((sel) => { const e = document.querySelector(sel), r = e && !e.hidden && e.getBoundingClientRect(); return r && r.height ? { l: r.left, t: r.top, r: r.right, b: r.bottom } : null; }, sel);
  const part = async (name, fn) => { if (PARTS === 'all' || PARTS.split(',').includes(name)) await fn(); };

  try {
    // ---- 27: each tool by mouse, picked from the column's lists; a reload keeps them all ----
    await part('tools', async () => {
      const page = await open(1400, 900);
      await load(page);
      await clear(page);
      await view(page, '2026-12-16T02:00', '2026-12-16T10:30');
      const a = await area(page), P = (fx, fy) => [a.x + a.w * fx, a.y + a.h * fy];
      const clicks = async (t, ...pts) => { await pick(page, t); for (const p of pts) await click(page, ...p); await page.waitForTimeout(150); };
      await clicks('ray', P(0.05, 0.9), P(0.15, 0.8)); await page.keyboard.press('Escape');
      await clicks('xline', P(0.1, 0.3), P(0.2, 0.36)); await page.keyboard.press('Escape');
      await clicks('ellipse', P(0.05, 0.42), P(0.2, 0.6)); await page.keyboard.press('Escape');
      await clicks('callout', P(0.3, 0.6), P(0.24, 0.12));
      out.callout = await page.evaluate(() => ({ typing: document.activeElement?.dataset.k, tag: document.activeElement?.tagName }));
      await page.keyboard.type('Failed auction\nbelow 6860');
      await page.keyboard.press('Escape');
      await page.waitForTimeout(600);
      await clicks('pitchfork', P(0.32, 0.9), P(0.36, 0.66), P(0.42, 0.8)); await page.keyboard.press('Escape');
      await clicks('schiff', P(0.46, 0.94), P(0.5, 0.7), P(0.55, 0.86)); await page.keyboard.press('Escape');
      await clicks('mschiff', P(0.62, 0.95), P(0.66, 0.72), P(0.7, 0.88)); await page.keyboard.press('Escape');
      await pick(page, 'path');
      out.pathHint = await page.evaluate(() => document.querySelector('#dt-mini')?.innerText);
      for (const p of [P(0.45, 0.3), P(0.4, 0.09), P(0.55, 0.35)]) { await click(page, ...p); await page.waitForTimeout(450); }
      await page.mouse.dblclick(...P(0.8, 0.1));
      await page.waitForTimeout(300);
      out.pathEnd = await page.evaluate(() => ({ tool: drawings.state.tool, full: drawings.state.full, pts: [...drawings.state.list.values()].at(-1).pts.length }));
      await page.keyboard.press('Escape');
      const wave = async (t, x0, y0) => { await page.mouse.move(...P(x0, y0)); await page.mouse.down(); for (let i = 1; i <= 24; i++) await page.mouse.move(...P(x0 + i * 0.006, y0 + 0.04 * Math.sin(i / 3))); await page.mouse.up(); await page.waitForTimeout(100); };
      await pick(page, 'brush'); await wave('brush', 0.65, 0.2); await wave('brush', 0.65, 0.3);
      out.brushOn = await page.evaluate(() => [drawings.state.tool, drawings.state.selected]);
      await page.keyboard.press('Escape');
      await pick(page, 'highlight'); await wave('highlight', 0.04, 0.2);
      await page.click('#dt-mini [data-act=done]');
      await pick(page, 'frvp');
      await drag(page, [await X(page, '2026-12-16T03:00'), P(0, 0.5)[1]], [await X(page, '2026-12-16T05:55'), P(0, 0.5)[1]]);
      await profile(page);
      await page.keyboard.press('Escape');
      await page.waitForTimeout(400);
      await shot(page, 'every_tool');
      out.tools = await list(page);
      await page.reload();
      await ready(page);
      await page.waitForTimeout(800);
      out.reloaded = await list(page);
      out.fpAgain = await profile(page);
      await shot(page, 'every_tool_reloaded');
      await page.context().close();
    });

    // ---- 27: a day's profile the same on 5m, 1h and D; 29: a pan from its rows moves the chart, not the profile ----
    await part('range', async () => {
      const page = await open(1400, 900);
      await load(page);
      await clear(page);
      await view(page, '2026-12-15T07:00', '2026-12-15T17:00');
      const a = await area(page), y = a.y + a.h * 0.7;
      await page.keyboard.press('Alt+KeyP');
      out.rangeHint = await page.evaluate(() => document.querySelector('#dt-mini')?.innerText);
      const from = await X(page, '2026-12-15T08:30'), to = await X(page, '2026-12-15T14:55');
      await page.mouse.move(from, y); await page.mouse.down(); await page.mouse.move((from + to) / 2, y, { steps: 5 }); await page.waitForTimeout(700);
      await shot(page, 'range_dragging');
      out.dragHint = await page.evaluate(() => document.querySelector('#dt-mini span').textContent);
      await page.mouse.move(to, y, { steps: 5 }); await page.mouse.up();
      const p = await profile(page);
      await page.waitForTimeout(300);
      await shot(page, 'range_selected');
      out.day = { m5: p };
      out.smallBar = await page.evaluate(() => { const e = document.querySelector('#draw-edit'); return { h: e.getBoundingClientRect().height, to: [...e.querySelectorAll('[data-t=to] option')].map((o) => o.text), at: e.querySelector('[data-t=to]').selectedOptions[0]?.text }; });
      await page.keyboard.press('Escape');
      await page.waitForTimeout(200);
      await shot(page, 'range_closed');
      out.server = await page.evaluate(async ([a, b]) => { const q = `symbol=ES&start=${ctInputToMs(a)}&end=${ctInputToMs(b)}&size=200&va=68&method=tv`; const r = await api('GET', `/api/range-profile?${q}`); return { poc: r.poc, vah: r.vah, val: r.val, total: r.total }; }, p.t);
      // the pan, by mouse, from its widest row
      const at = await page.evaluate((id) => { const b = drawings.rangeBox(drawings.state.list.get(id)); return { x: b.x0 + 8, y: candles.priceToCoordinate(b.ans.poc) }; }, p.id);
      const scroll = () => page.evaluate(() => chart.timeScale().getVisibleLogicalRange().from), s0 = await scroll();
      await page.mouse.move(a.x + at.x, a.y + at.y); await page.waitForTimeout(100);
      out.cursor = await page.evaluate(() => document.querySelector('#chart').style.cursor);
      await drag(page, [a.x + at.x, a.y + at.y], [a.x + at.x + 160, a.y + at.y + 10]);
      await page.waitForTimeout(700);
      out.pan = { moved: (await scroll()) - s0, selected: await page.evaluate(() => drawings.state.selected), pts: (await stored(page)).at(-1).pts.map((q) => q.t), was: (await list(page)).at(-1).pts.map((q) => q.t) };
      await view(page, '2026-12-15T07:00', '2026-12-15T17:00');
      await click(page, a.x + at.x, a.y + at.y);   // a click selects it
      out.clicked = await page.evaluate(() => drawings.state.selected);
      await page.click('#draw-edit [data-act=more]');
      await page.waitForTimeout(300);
      out.sheet = await page.evaluate(() => { const e = document.querySelector('#draw-edit'), r = e.getBoundingClientRect(); return { full: e.classList.contains('full'), in: r.bottom <= innerHeight && r.top >= 0, note: e.querySelector('[data-f=vpNote]').textContent, levels: [...e.querySelectorAll('output')].map((o) => o.textContent), wide: e.scrollWidth <= e.clientWidth }; });
      await shot(page, 'sheet');
      await page.evaluate(() => { const e = document.querySelector('#draw-edit'); e.scrollTop = e.scrollHeight; });
      await shot(page, 'sheet_end');
      // in the sheet: Delta; a line of its own at the POC, an alert at VAH; the object tree; From typed
      await page.selectOption('#draw-edit [data-k=volMode]', 'delta'); await page.waitForTimeout(500);
      await page.evaluate(() => { document.querySelector('#draw-edit').scrollTop = 0; });
      await shot(page, 'sheet_delta');
      await page.selectOption('#draw-edit [data-k=volMode]', 'total');
      await page.click('#draw-edit button[data-act=lv-line][data-lv=poc]'); await page.waitForTimeout(400);
      await page.click('#draw-edit button[data-act=lv-alert][data-lv=vah]'); await page.waitForTimeout(400);
      out.level = await page.evaluate(() => { const d = [...drawings.state.list.values()].at(-1), r = { line: [d.type, d.style.text, msToCtInput(d.pts[0].t), d.pts[0].p], alert: [!$('#al-dlg').hidden, $('#al-v1').value] }; closeAlertDialog(); drawings.showTree(true); return r; });
      await page.waitForTimeout(200);
      out.tree = await page.evaluate(() => [...document.querySelectorAll('#draw-tree .dt-row')].map((r) => [r.querySelector('.dt-name').textContent, r.querySelector('.dt-det').textContent, r.querySelector('.dt-det').title]));
      await shot(page, 'tree');
      await page.evaluate((id) => { $('#draw-tree').hidden = true; drawings.select(id); }, p.id);
      const typeFrom = async (v) => { await page.evaluate((v) => { const e = document.querySelector('#draw-edit [data-t=from]'); e.value = v; e.dispatchEvent(new Event('change', { bubbles: true })); }, v); await page.waitForTimeout(500); return (await stored(page)).find((d) => d.id === p.id).pts.map((q) => q.t); };
      out.typed = [await typeFrom('2026-12-15T09:02'), await typeFrom('2026-12-15T15:30'), await page.evaluate(() => $('#toast').textContent), await typeFrom('2026-12-15T08:30')];
      out.ct = await page.evaluate(() => ['2026-12-15T09:00', '2026-12-15T15:00', '2026-12-15T08:30'].map(ctInputToMs));
      await page.keyboard.press('Escape');
      for (const [k, s, a_, b_] of [['h1', '1h', '2026-12-14T17:00', '2026-12-16T10:00'], ['d', '1D', '2026-12-08T17:00', '2026-12-16T17:00'], ['back', '5m', '2026-12-15T07:00', '2026-12-15T17:00']]) {
        await spec(page, s);
        await view(page, a_, b_);
        out.day[k] = await profile(page, p.id);
        await shot(page, `range_${k}`);
      }
      // one drawn while the session goes on: until the close, and said so
      await clear(page);
      await view(page, '2026-12-16T07:00', '2026-12-16T10:32');
      const x0 = await X(page, '2026-12-16T08:30'), x1 = await page.evaluate(() => document.querySelector('#chart').getBoundingClientRect().left + logicalX(chart.timeScale(), S.bars.length - 1));
      await pick(page, 'frvp'); await click(page, x0, y); await page.mouse.move((x0 + x1) / 2, y); await page.waitForTimeout(200); await click(page, x1, y);
      out.open = await profile(page);
      await page.waitForTimeout(300);
      await shot(page, 'range_open');
      out.openTo = await page.evaluate(() => [...document.querySelectorAll('#draw-edit [data-t=to] option')].map((o) => o.text));
      const total = out.open.total;   // it takes in the trades that come
      out.grew = await page.waitForFunction((t) => { const b = drawings.rangeBox([...drawings.state.list.values()].at(-1)); return b?.ans && b.ans.total > t && b.ans.total; }, total, { timeout: 30000 }).then((h) => h.jsonValue());
      await page.selectOption('#draw-edit [data-t=to]', 'on');
      await page.waitForTimeout(400);
      out.follows = (await stored(page)).at(-1).style.follow;
      await page.context().close();
    });

    // ---- 28: the column flat where it fits, else grouped; its lists, by mouse and by keys ----
    await part('column', async () => {
      const page = await open(2000, 2150);
      await load(page);
      out.column = {};
      for (const [k, h] of [['2150', 2150], ['1440', 1440], ['1080', 1080], ['768', 768], ['up', 1440]]) {
        await page.setViewportSize({ width: k === '768' ? 1366 : 2000, height: h });
        await page.waitForTimeout(500);
        out.column[k] = await bar(page);
        if (k !== 'up') await shot(page, `column_${k}`);
      }
      // the lists, each group's, at 768 px; the keyboard: → opens, ↓ and Enter pick, Esc gives the focus back
      await page.setViewportSize({ width: 1366, height: 768 });
      await page.waitForTimeout(500);
      out.lists = {};
      for (const g of ['levels', 'lines', 'fibs', 'shapes', 'positions', 'measure', 'text']) {
        const box = await page.locator(`#draw-bar .dg[data-group=${g}] .cur`).boundingBox();
        await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2, { button: 'right' });
        await page.waitForTimeout(80);
        out.lists[g] = await menu(page);
        await page.keyboard.press('Escape');
      }
      await page.focus('#draw-bar .dg[data-group=lines] .cur');
      await page.keyboard.press('ArrowRight'); await page.keyboard.press('ArrowDown'); await page.keyboard.press('Enter');
      out.keys = await page.evaluate(() => ({ tool: drawings.state.tool, cur: document.querySelector('#draw-bar .dg[data-group=lines] .cur').dataset.tool, open: !!document.querySelector('#dt-list'), kept: JSON.parse(localStorage.getItem('drawGroups')).lines }));
      await page.keyboard.press('Escape');
      await page.focus('#draw-bar .dg[data-group=lines] .cur');
      await page.keyboard.press('ArrowRight'); await page.keyboard.press('Escape');
      out.back = await page.evaluate(() => [document.activeElement?.dataset.tool, !!document.querySelector('#dt-list')]);
      // a click on the active one puts it away
      await pick(page, 'rect'); const on = await page.evaluate(() => drawings.state.tool); await pick(page, 'rect');
      out.toggle = [on, await page.evaluate(() => drawings.state.tool)];
      await page.context().close();
    });

    // ---- 29, 30: by touch, a phone and an iPad ----
    const byTouch = async (name, width, height, scale) => {
      const page = await open(width, height, { touch: true, scale }), r = (out[name] = {});
      await load(page);
      await clear(page);
      await view(page, '2026-12-16T05:00', '2026-12-16T10:32');
      r.bar = await bar(page);
      r.tool0 = await page.evaluate(() => drawings.state.tool);
      await tapOn(page, '#draw-bar .dg[data-group=shapes] .cur');
      r.first = [await page.evaluate(() => drawings.state.tool), !!(await menu(page))];
      await tapOn(page, '#draw-bar .dg[data-group=shapes] .cur');
      r.list = await menu(page);
      await shot(page, `${name}_list`);
      await tapOn(page, '#dt-list [data-pick=path]');
      r.picked = [await page.evaluate(() => drawings.state.tool), !!(await menu(page))];
      const a = await area(page), P = (fx, fy) => [a.x + a.w * fx, a.y + a.h * fy];
      for (const p of [P(0.2, 0.5), P(0.4, 0.4), P(0.6, 0.55)]) { await tap(page, ...p); await page.waitForTimeout(450); }
      r.mini = await rect(page, '#dt-mini'); r.row = await rect(page, '#draw-bar'); r.said = await page.evaluate(() => document.querySelector('#dt-mini span').textContent);
      await shot(page, `${name}_path`);
      await tapOn(page, '#dt-mini [data-act=back]');
      await tap(page, ...P(0.7, 0.45));
      await tapOn(page, '#dt-mini [data-act=done]');
      await page.waitForTimeout(200);
      r.path = (await list(page)).map((d) => [d.type, d.pts.length]);
      r.after = [await page.evaluate(() => drawings.state.tool), !!(await rect(page, '#dt-mini'))];
      await clear(page);
      // a range by a drag of the finger, to the last bar
      await tapOn(page, '#draw-bar [data-tool=frvp]');
      const x0 = await X(page, '2026-12-16T08:30'), x1 = await page.evaluate(() => document.querySelector('#chart').getBoundingClientRect().left + logicalX(chart.timeScale(), S.bars.length - 1));
      await swipe(page, [x0, P(0, 0.6)[1]], [x1, P(0, 0.6)[1]]);
      r.range = await profile(page);
      await page.waitForTimeout(400);
      await shot(page, `${name}_range`);
      r.small = await rect(page, '#draw-edit');
      r.to = await page.evaluate(() => {   // the end's words in the small bar, and whether its box holds them whole
        const e = document.querySelector('#draw-edit [data-t=to]'), c = document.createElement('canvas').getContext('2d'), s = getComputedStyle(e), text = e.selectedOptions[0].text;
        c.font = `${s.fontWeight} ${s.fontSize} ${s.fontFamily}`;
        return [text, c.measureText(text).width + parseFloat(s.paddingLeft) + parseFloat(s.paddingRight) < e.clientWidth];
      });
      await tapOn(page, '#draw-edit [data-act=more]');
      await page.waitForTimeout(300);
      r.sheet = await page.evaluate(() => { const e = document.querySelector('#draw-edit'), r = e.getBoundingClientRect(); return { full: e.classList.contains('full'), l: r.left, r: r.right, b: r.bottom, scrolls: e.scrollHeight > e.clientHeight, over: getComputedStyle(e).overflowY, wide: e.scrollWidth - e.clientWidth,
        out: [...e.querySelectorAll('input, select, button, output')].filter((x) => x.offsetParent && x.getBoundingClientRect().right > r.right + 0.5).map((x) => x.dataset.k || x.dataset.act || x.dataset.t) }; });
      r.page = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
      await shot(page, `${name}_sheet`);
      await page.evaluate(() => { const e = document.querySelector('#draw-edit'); e.scrollTop = 380; });
      await shot(page, `${name}_sheet_end`);
      await page.evaluate(() => drawings.select(null));
      await page.waitForTimeout(200);
      await shot(page, `${name}_open`);
      // a pan of the finger from its rows; then a tap on them selects it
      const at = await page.evaluate((id) => { const b = drawings.rangeBox(drawings.state.list.get(id)); return { x: b.x0 + 6, y: candles.priceToCoordinate(b.ans.poc) }; }, r.range.id);
      const scroll = () => page.evaluate(() => chart.timeScale().getVisibleLogicalRange().from), s0 = await scroll();
      await swipe(page, [a.x + at.x, a.y + at.y], [a.x + at.x + 70, a.y + at.y]);
      await page.waitForTimeout(600);
      r.pan = { moved: (await scroll()) - s0, selected: await page.evaluate(() => drawings.state.selected), same: JSON.stringify((await stored(page)).at(-1).pts) === JSON.stringify((await list(page)).at(-1).pts), t: (await stored(page)).at(-1).pts.map((q) => q.t) };
      const b2 = await page.evaluate((id) => drawings.rangeBox(drawings.state.list.get(id)).x0, r.range.id);
      await tap(page, a.x + b2 + 6, a.y + at.y);
      r.tapped = await page.evaluate(() => drawings.state.selected);
      await page.evaluate(() => drawings.select(null));
      // a callout: its text box opens, in the sheet on a phone
      await tapOn(page, '#draw-bar .dg[data-group=text] .cur'); await tapOn(page, '#draw-bar .dg[data-group=text] .cur'); await tapOn(page, '#dt-list [data-pick=callout]');
      await tap(page, ...P(0.5, 0.5)); await tap(page, ...P(0.2, 0.2));
      await page.waitForTimeout(300);
      r.callout = await page.evaluate(() => ({ typing: document.activeElement?.tagName, full: document.querySelector('#draw-edit').classList.contains('full') }));
      await shot(page, `${name}_callout`);
      await page.context().close();
    };
    await part('phone', () => byTouch('phone', 390, 844, 2));
    await part('ipad', () => byTouch('ipad', 820, 1180, 1));

    // ---- 31: two pages open ----
    await part('two', async () => {
      const a = await open(1400, 900), b = await open(1200, 800);
      await load(a); await load(b);
      await clear(a);
      await a.waitForTimeout(500);
      for (const p of [a, b]) await view(p, '2026-12-15T07:00', '2026-12-15T17:00');
      const r = await area(a), y = r.y + r.h * 0.5;
      await a.keyboard.press('Alt+KeyP');
      await drag(a, [await X(a, '2026-12-15T09:00'), y], [await X(a, '2026-12-15T11:55'), y]);
      const t0 = Date.now();
      await b.waitForFunction(() => [...drawings.state.list.values()].some((d) => d.type === 'frvp'), null, { timeout: 10000 });
      const ms = Date.now() - t0, pa = await profile(a), pb = await profile(b, pa.id);
      const nums = (p) => [p.t, p.poc, p.vah, p.val, p.total];
      // an edge moved on one: the other counts the new range
      const e = await a.evaluate((id) => { const x = drawings.rangeBox(drawings.state.list.get(id)); return [x.x1, candles.priceToCoordinate(x.ans.poc) + 60]; }, pa.id);
      await drag(a, [r.x + e[0], r.y + e[1]], [await X(a, '2026-12-15T13:00'), r.y + e[1]]);
      await a.waitForTimeout(1500);
      const pa2 = await profile(a, pa.id);
      await b.waitForFunction(([id, t]) => { const d = drawings.state.list.get(id), x = d && drawings.rangeBox(d); return x?.ans?.exact && x.ans.total === t; }, [pa.id, pa2.total], { timeout: 10000 });
      out.two = { ms, a: nums(pa), b: nums(pb), a2: nums(pa2), b2: nums(await profile(b, pa.id)) };
      await a.context().close(); await b.context().close();
    });

    // ---- bar replay: a range until a close counts to the replay's clock and goes on with its steps; out of it, whole ----
    await part('replay', async () => {
      const page = await open(1400, 900);
      await load(page);
      await clear(page);
      await page.evaluate(() => replayStart(ctInputToMs('2026-12-15T10:00')));
      await page.waitForFunction(() => S.replay && !S.replay.busy && S.bars.length > 20, null, { timeout: 30000 });
      await page.waitForTimeout(800);
      await view(page, '2026-12-15T07:00', '2026-12-15T10:00');
      const a = await area(page), y = a.y + a.h * 0.6, x1 = await page.evaluate(() => document.querySelector('#chart').getBoundingClientRect().left + logicalX(chart.timeScale(), S.bars.length - 1));
      await page.keyboard.press('Alt+KeyP');
      await drag(page, [await X(page, '2026-12-15T08:30'), y], [x1, y]);
      const steps = [await profile(page)];
      await shot(page, 'replay');
      for (let i = 0; i < 2; i++) { await page.evaluate(() => replayStep()); await page.waitForTimeout(1500); steps.push(await profile(page)); }
      const want = await page.evaluate(async () => { const at = S.replay.at, r = await api('GET', `/api/range-profile?symbol=ES&start=${ctInputToMs('2026-12-15T08:30')}&end=${at}&size=200`); return { total: r.total, poc: r.poc }; });
      await page.evaluate(() => replayExit());
      await ready(page);
      await page.waitForTimeout(1500);
      await view(page, '2026-12-15T07:00', '2026-12-15T17:00');
      out.replay = { t: steps[0].t, totals: steps.map((p) => p.total), open: steps.map((p) => p.open), want, last: { total: steps[2].total, poc: steps[2].poc }, live: await profile(page) };
      await page.context().close();
    });

    // ---- 28: the lists of a layout's chart open inside its frame (last: a layout is the workspace's, on every page) ----
    await part('cells', async () => {
      const page = await open(1600, 900);
      await load(page);
      out.cells = {};
      for (const [k, n] of [['2', 2], ['4', 4]]) {
        await page.evaluate((k) => localStorage.setItem('layout', k), k);
        await page.reload();
        await page.waitForFunction((n) => document.querySelectorAll('#grid iframe').length === n, n, { timeout: 30000 });
        const frames = () => page.frames().filter((f) => /cell=\d/.test(f.url()));
        for (const f of frames()) await ready(f);
        await page.waitForTimeout(1500);
        const f = frames()[n - 1];
        await f.evaluate(() => { if (document.querySelector('#draw-bar').hidden) document.querySelector('#draw-btn').click(); });
        await page.waitForTimeout(300);
        const cur = f.locator('#draw-bar .dg[data-group=lines] .cur');
        await cur.click({ button: 'right' });
        await page.waitForTimeout(150);
        out.cells[k] = { bar: await bar(f), menu: await menu(f) };
        await shot(page, `layout_${k}`);
      }
      await page.evaluate(() => localStorage.setItem('layout', '1'));
      await page.context().close();
    });
  } catch (e) {
    out.error = `${e.message}\n${e.stack}`;
    for (const c of browser.contexts()) for (const p of c.pages()) await shot(p, 'failed').catch(() => {});
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
