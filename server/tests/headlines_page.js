// The Headlines view, its settings and the marks on the chart in Chrome through Playwright, for test_headlines_page.py:
// the page of a sim server (port) whose database holds headlines_seed.py's headlines, walked as a trader would, on a PC
// and by touch on a phone and an iPad. New headlines are put into the database on the way (python, headlines_seed.add)
// and heard of as from the server's message. Logs one JSON line: what each step saw ({ skip } when Playwright or its
// Chrome isn't there). With a shots folder, screenshots go there.
//     node headlines_page.js <port> <database> <python> [shots folder]
'use strict';
const { execFileSync } = require('child_process');
const [port, DB, PY, SHOTS] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const BASE = `http://127.0.0.1:${port}/`;
const out = { errors: [] };
const HOSTILE = '<img src=x onerror="window.owned=1"> tariff <b>bold</b>';

const api = async (method, path, body) => {
  const r = await fetch(`${BASE}api/${path}`, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
  return r.json();
};
// rows as headlines_seed.ROWS, and the message the server sends when it has read them itself
async function add(page, rows) {
  const now = Date.now();
  execFileSync(PY, ['-c', 'import json, sys, headlines_seed as s; s.add(sys.argv[1], json.loads(sys.argv[2]), int(sys.argv[3]))', DB, JSON.stringify(rows), String(now)]);
  await page.evaluate((m) => heads.onMessage(m), { type: 'headlines', n: rows.length, from: now - Math.max(...rows.map((r) => r[0])) * 60e3 });
}

function watchMarks() {   // before the page's own code: where the last paint put each mark (a rounded box of 15 x 12)
  window.__w = localStorage.getItem('wsOpened');
  window.__marks = [];
  const orig = CanvasRenderingContext2D.prototype.roundRect;
  CanvasRenderingContext2D.prototype.roundRect = function (l, t, w, h, ...r) {
    if (w === 15 && h === 12) window.__marks.push({ x: l - 0.5 + 8, y: t - 0.5 + 6 });
    return orig.call(this, l, t, w, h, ...r);
  };
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  const shot = async (page, name, sel) => { if (SHOTS) await (sel ? page.locator(sel) : page).screenshot({ path: `${SHOTS}/headlines_${name}.png` }); };
  async function open(o = {}, query = '?symbol=ES', { setup, wanted = [] } = {}) {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, serviceWorkers: 'block', timezoneId: 'America/Chicago', ...o });
    await ctx.addInitScript(watchMarks);
    if (setup) await setup(ctx);
    const page = await ctx.newPage(), ours = (m) => !wanted.some((w) => m.includes(w));
    page.on('pageerror', (e) => { if (ours(e.message)) out.errors.push(e.message); });
    page.on('console', (m) => { const text = `${m.text()} ${m.location().url}`; if (m.type() === 'error' && ours(text)) out.errors.push(text); });
    await page.goto(BASE + query);
    return page;
  }
  const ready = (f) => f.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && S.loadedSym === S.symbol && chart.paneSize(0).height > 50, null, { timeout: 60000 });
  const settled = async (page) => { await page.waitForFunction(() => !!localStorage.getItem('wsId') && localStorage.getItem('wsOpened') === window.__w, null, { timeout: 60000 }); await ready(page); };
  const titles = (page) => page.evaluate(() => [...document.querySelectorAll('#hl-view .hl-row .hl-t')].map((e) => e.textContent));
  const toHeads = async (page) => {
    await page.evaluate(() => document.querySelector('.tabs button[data-tab="calendar"]').click());
    await page.click('.hl-switch button[data-v=heads]');
    await page.waitForSelector('.hl-row');
  };
  // the marks as painted now, in the price pane's px and on the page
  const marks = (f) => f.evaluate(async () => {
    window.__marks = [];
    econPrim.update();
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(r, 30))));
    const c = $('#chart').getBoundingClientRect(), n = new Map(window.__marks.map((m) => [m.x, m]));
    return [...n.values()].sort((a, b) => a.x - b.x).map((m) => ({ px: c.left + chart.priceScale('left').width() + m.x, py: c.top + ppTop() + m.y, up: Math.round(ppSize().height - m.y) }));
  });
  const card = (f) => f.evaluate(() => { const c = $('#hl-card'), r = c?.getBoundingClientRect(); return c && !c.hidden ? { pin: c.classList.contains('pin'), text: c.textContent, links: [...c.querySelectorAll('a')].map((a) => [a.textContent, a.getAttribute('href'), a.target, a.rel]),
    inside: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight } : null; });
  // each target's height and width as a finger finds it: the buttons, chips, boxes and the rows
  const small = (root) => page.evaluate((root) => [...document.querySelectorAll(`${root} button, ${root} select, ${root} input:not([type=checkbox]), ${root} label.chk`)].filter((e) => e.offsetParent).map((e) => {
    const r = e.getBoundingClientRect(), a = getComputedStyle(e, '::after'), grow = a.content !== 'none' && a.position === 'absolute' ? -parseFloat(a.top) - parseFloat(a.bottom) : 0;
    return { what: e.textContent.trim().slice(0, 20) || e.dataset.hl || e.placeholder || e.tagName, h: Math.round(r.height + grow) };
  }).filter((x) => x.h < 40), root);
  const newest = async (page) => (await marks(page)).at(-1);   // the last mark: the newest headline's

  let page, m;
  const failed = [];
  const step = async (name, walk) => {   // one part of the walk: when it fails, the others are walked all the same
    try { await walk(); } catch (e) {
      failed.push(`${name}: ${e.stack.split('\n').slice(0, 12).join('\n')}`);
      if (SHOTS) try { await page.screenshot({ path: `${SHOTS}/headlines_failed_${name}.png` }); } catch { /* none open */ }
    }
  };
  const after = async (fn) => {   // what the list holds once it has answered
    await Promise.all([page.waitForResponse((r) => r.url().includes('/api/headlines?'), { timeout: 15000 }), fn()]);
    await page.waitForFunction(() => !document.querySelector('.hl-list.busy'));
    return titles(page);
  };
  try {
    await step('list', async () => {
      page = await open({}, '?symbol=ES', { wanted: ['/api/headlines/feeds', '/api/headlines/settings'] });   // (a feed and words are refused on the way)
      await settled(page);
      await page.evaluate(() => document.querySelector('.tabs button[data-tab="calendar"]').click());
      out.first = await page.evaluate(() => ({ cal: !$('#cal-list').hidden && $('#cal-list').offsetHeight > 0, view: $('#hl-view').offsetHeight, title: document.querySelector('.tabs button[data-tab="calendar"]').title }));
      await page.click('.hl-switch button[data-v=heads]');
      await page.waitForSelector('.hl-row');
      out.list = await titles(page);
      out.heads = await page.evaluate(() => ({ cal: $('#cal-list').offsetHeight, chip: document.querySelector('.hl-chip.on')?.textContent, bars: document.querySelectorAll('.hl-row.new').length,
        days: document.querySelectorAll('.hl-list .cal-day').length, cells: [...document.querySelectorAll('.hl-row .hl-tm')].map((e) => e.textContent),
        marked: [...document.querySelectorAll('.hl-row mark')].map((e) => e.textContent), foot: document.querySelector('.hl-foot').textContent, keys: !document.querySelector('.hl-keys').hidden,
        first: document.querySelector('.hl-row').textContent, opens: document.querySelector('.hl-row a').title }));
      await page.reload();   // the choice is kept
      await settled(page);
      await page.evaluate(() => document.querySelector('.tabs button[data-tab="calendar"]').click());
      await page.waitForSelector('.hl-row');
      out.kept = (await titles(page)).length;
      await page.evaluate(() => { const p = $('#news-pill'); p.hidden = false; p.textContent = 'CPI in 4:00'; p.click(); });
      out.pill = await page.evaluate(() => ({ cal: $('#cal-list').offsetHeight > 0, view: $('#hl-view').offsetHeight }));

    });
    await step('gold', async () => {
      // ---- the gold bar: what came in since the list was left -----------------------------------------------------------------------
      await add(page, [[0, 'Fed calls a surprise meeting on tariffs', ['SPY'], 'alpaca', 'time', '', []]]);
      await page.click('.hl-switch button[data-v=heads]');
      await page.waitForFunction(() => document.querySelector('.hl-row .hl-t')?.textContent.startsWith('Fed calls'));
      out.gold = await page.evaluate(() => [...document.querySelectorAll('.hl-row.new .hl-t')].map((e) => e.textContent));

    });
    await step('filters', async () => {
      // ---- the filters, the search and another symbol ------------------------------------------------------------------------------------
      out.words = await after(() => page.click('.hl-chip:text("My words")'));
      await after(() => page.click('.hl-chip:text("My words")'));
      out.official = await after(() => page.selectOption('.hl-chips select', 'official'));
      await after(() => page.selectOption('.hl-chips select', ''));
      out.search = await after(() => page.fill('.hl-find input', 'nvidia chip'));
      out.nothing = await after(() => page.fill('.hl-find input', 'zebra'));
      out.empty = await page.textContent('.hl-empty');
      await shot(page, 'nothing', '#side');
      out.showAll = await after(() => page.click('.hl-empty button'));
      out.allChip = await page.evaluate(() => ({ on: document.querySelectorAll('.hl-chip.on').length, q: document.querySelector('.hl-find input').value }));
      await after(() => page.click('.hl-chip >> nth=0'));
      out.nq = await after(() => page.evaluate(() => setSymbol('NQ')));
      out.nqChip = await page.textContent('.hl-chip >> nth=0');
      await after(() => page.evaluate(() => setSymbol('ES')));
      await ready(page);

    });
    await step('text', async () => {
      // ---- other people's text, and new ones while the list is read further down -----------------------------------------------------------
      await page.evaluate(() => { document.querySelector('.hl-list').scrollTop = 160; });
      const before = await page.evaluate(() => ({ top: document.querySelector('.hl-list').scrollTop, y: document.querySelectorAll('.hl-row')[6].getBoundingClientRect().top }));
      await add(page, [[0, HOSTILE, ['SPY'], 'alpaca', 'time', '', []], [0, 'FOMC minutes are out', ['SPY'], 'alpaca', 'time', '', []]]);
      await page.waitForFunction(() => !document.querySelector('.hl-pill').hidden, null, { timeout: 15000 });
      out.scrolled = { pill: await page.textContent('.hl-pill'), before, now: await page.evaluate(() => ({ top: document.querySelector('.hl-list').scrollTop, y: document.querySelectorAll('.hl-row')[6].getBoundingClientRect().top })) };
      await page.click('.hl-pill');
      out.top = await page.evaluate(() => ({ top: document.querySelector('.hl-list').scrollTop, pill: document.querySelector('.hl-pill').hidden, first: document.querySelector('.hl-row .hl-t').textContent,
        hostile: document.querySelectorAll('.hl-row .hl-t')[1].textContent, imgs: document.querySelectorAll('#hl-view img, #hl-view b').length, owned: window.owned ?? null }));

    });
    await step('settings', async () => {
      // ---- the settings ----------------------------------------------------------------------------------------------------------------------
      await page.click('.hl-gear');
      await page.waitForFunction(() => document.querySelector('#hl-dlg [data-hl=counts]')?.textContent.includes('with them'));
      const dlg = () => page.evaluate(() => { const q = (k) => document.querySelector(`#hl-dlg [data-hl="${k}"]`); return { counts: q('counts').textContent, topic: q('topic').textContent, big: q('big').checked,
        words: [...document.querySelectorAll('#hl-dlg .hl-word .hl-nm')].map((e) => e.textContent), sources: document.querySelectorAll('#hl-dlg .hl-src').length, alert: q('alert').checked, discord: q('discord').checked,
        from: q('from').value, to: q('to').value, said: q('feed-said').hidden ? '' : q('feed-said').textContent, goes: q('goes').hidden ? '' : q('goes').textContent }; });
      out.dlg = await dlg();
      await shot(page, 'settings', '#hl-dlg .sheet');
      const big = async (on) => {   // the list once it follows the box (an answer asked for just before the box was changed is not it)
        await page.setChecked('#hl-dlg [data-hl=big]', on);
        await page.waitForFunction((on) => !document.querySelector('.hl-list.busy') && document.querySelector('.hl-list').textContent.includes('Google appeals ruling') === on, on, { timeout: 15000 });
        return titles(page);
      };
      out.noBig = await big(false);
      out.big = await big(true);
      // two words taken out one right after the other: both go
      await page.evaluate(() => { const x = [...document.querySelectorAll('#hl-dlg .hl-word .hl-x')]; x[1].click(); x[2].click(); });
      await page.waitForFunction(() => document.querySelectorAll('#hl-dlg .hl-word').length === 4);
      const typed = async (k, v) => {   // into a box: what is said under it, and what it holds then
        const sent = page.waitForResponse((r) => r.request().method() === 'PUT' && r.url().includes('/headlines/settings'), { timeout: 10000 });
        await page.fill(`#hl-dlg [data-hl="${k}"]`, v);
        await page.press(`#hl-dlg [data-hl="${k}"]`, k === 'word' ? 'Enter' : 'Tab');
        await sent;
        await page.waitForTimeout(150);
        return page.evaluate((k) => { const q = (x) => document.querySelector(`#hl-dlg [data-hl="${x}"]`), said = q(`${k}-said`); return [said.hidden ? '' : said.textContent, q(k).value, document.querySelector('#toast').classList.contains('show')]; }, k);
      };
      await page.waitForFunction(() => !document.querySelector('#toast').classList.contains('show'));
      out.typed = { bad: await typed('word', 'a + b'), good: await typed('word', 'nvidia, S&P 500'), hide: await typed('hide', 'price target, x') };
      await shot(page, 'refused', '#hl-dlg .sheet');
      await page.uncheck('#hl-dlg [data-hl=big]');   // another change made meanwhile: what was refused stays to be put right
      await page.check('#hl-dlg [data-hl=big]');
      await page.waitForTimeout(300);
      out.typed.kept = await page.inputValue('#hl-dlg [data-hl=hide]');
      out.typed.right = await typed('hide', '');
      await page.click('#hl-dlg .hl-word:nth-last-child(2) input');
      await page.check('#hl-dlg [data-hl=alert]');
      await page.waitForFunction(() => !document.querySelector('#hl-dlg [data-hl=goes]').hidden);
      out.changed = await dlg();
      out.saved = (await api('GET', 'headlines/settings')).settings;
      // the word "alert" stands over the ticks; the slow sources; Alpaca's missing keys lead to where they go
      out.cols = await page.evaluate(() => { const mid = (q) => { const r = document.querySelector(q).getBoundingClientRect(); return Math.round(r.left + r.width / 2); }; return [mid('#hl-dlg .hl-cols small'), mid('#hl-dlg .hl-word input'), mid('#hl-dlg .hl-word .hl-x')]; });
      out.slow = await page.evaluate(() => [...document.querySelectorAll('#hl-dlg .hl-src')].map((r) => [r.dataset.id, r.querySelector('.hl-slow').textContent]).filter((x) => x[1]));
      out.states = await page.evaluate(() => [...document.querySelectorAll('#hl-dlg .hl-src')].map((r) => `${r.querySelector('.hl-dot').className.slice(7)}: ${r.querySelector('.hl-st > span').textContent}`));
      await shot(page, 'settings_alert', '#hl-dlg .sheet');
      await page.click('#hl-dlg .hl-src[data-id=alpaca] .hl-st button');
      await page.waitForFunction(() => document.activeElement?.closest('#cn-list .cn-card'), null, { timeout: 10000 });
      out.toKeys = await page.evaluate(() => { const c = document.activeElement.closest('.cn-card'), r = document.activeElement.getBoundingClientRect(); return { title: c.querySelector('b').textContent, group: c.closest('.cn-sec').dataset.group, seen: document.elementFromPoint(r.left + 5, r.top + 5) === document.activeElement }; });
      await shot(page, 'keys');
      await page.evaluate(() => cnClose());
      // an address on this PC is refused; a feed's name asked for over the settings, not under them
      await page.fill('#hl-dlg [data-hl=feed-url]', `127.0.0.1:${port}/feed`);
      await page.click('#hl-dlg [data-hl=feed-add]');
      await page.waitForFunction(() => !document.querySelector('#hl-dlg [data-hl=feed-said]').hidden, null, { timeout: 15000 });
      out.refused = (await dlg()).said;
      await page.click('#hl-dlg .hl-mine button:text("Rename")');
      out.askOnTop = await page.evaluate(() => { const r = $('#ask-in').getBoundingClientRect(); return document.elementFromPoint(r.left + 20, r.top + r.height / 2) === $('#ask-in'); });
      await page.fill('#ask-in', 'My wire');
      await page.click('#ask-ok');
      await page.waitForFunction(() => [...document.querySelectorAll('#hl-dlg .hl-src .hl-nm')].some((e) => e.textContent === 'My wire'));
      await page.focus('#hl-dlg [data-hl=x]');
      await page.keyboard.press('Escape');
      out.closed = await page.evaluate(() => $('#hl-dlg').hidden);
      await api('PUT', 'headlines/settings', { words: ['Fed', 'FOMC', 'CPI', 'payrolls', 'tariff', 'OPEC'], alert: false });

    });
    await step('marks', async () => {
      await page.evaluate(() => { const d = $('#hl-dlg'); if (d) d.hidden = true; });
      // ---- the marks: put on from the Studies menu; the card, pinned; Alt+click; the picture ----------------------------------------------------
      out.marksOff = (await marks(page)).length;
      await page.evaluate(() => { openSt(true); });
      out.row = await page.evaluate(() => { const r = [...document.querySelectorAll('#st-list .st-row')].map((x) => x.dataset.id); return [r[r.indexOf('heads') - 1], r[r.indexOf('heads')]]; });
      await page.click('#st-list .st-row[data-id="heads"] input[type=checkbox]');
      await page.evaluate(() => { openSt(false); chart.timeScale().applyOptions({ barSpacing: 14 }); chart.timeScale().scrollToRealTime(); });
      await page.waitForTimeout(1500);
      out.marks = await marks(page);
      out.legend = await page.evaluate(() => [...document.querySelectorAll('#legend-st .lg-row')].map((r) => r.dataset.id).includes('heads'));
      m = await newest(page);
      await page.mouse.move(m.px, m.py);
      await page.waitForTimeout(250);
      out.hover = await card(page);
      await page.waitForTimeout(1500);   // ticks redraw the crosshair meanwhile: the card stays
      out.hoverStays = (await card(page))?.text === out.hover?.text;
      await page.mouse.move(m.px, m.py - 200);
      await page.waitForTimeout(250);
      out.hoverOff = await card(page);
      await page.mouse.click(m.px, m.py);
      await page.waitForTimeout(250);
      out.pinned = await card(page);
      await shot(page, 'marks');
      out.linkUnder = await page.evaluate(() => { const a = document.querySelector('#hl-card a').getBoundingClientRect(); return document.elementFromPoint(a.left + 10, a.top + 5)?.closest('#hl-card a') != null; });
      out.picture = await page.evaluate(() => {   // drawn with the card open: what text goes into the picture
        const texts = [], o = CanvasRenderingContext2D.prototype.fillText;
        CanvasRenderingContext2D.prototype.fillText = function (t, ...a) { texts.push(String(t)); return o.call(this, t, ...a); };
        window.__marks = [];
        try { chartImage(); } finally { CanvasRenderingContext2D.prototype.fillText = o; }
        return { n: texts.length, marks: window.__marks.length, titles: texts.filter((t) => /FOMC|minutes|tariff|Trump|Nvidia|Fed|Benzinga|onerror/i.test(t)) };
      });
      await page.keyboard.press('Escape');
      out.escaped = await card(page);
      await page.waitForTimeout(700);
      out.figure = '';   // the card of the mark that holds a release
      for (const k of out.marks) {
        await page.mouse.move(k.px, k.py);
        await page.waitForTimeout(200);
        const text = (await card(page))?.text || '';
        if (text.includes('Consumer Price Index')) { out.figure = text; await shot(page, 'card'); }
      }
      await page.mouse.move(m.px, m.py - 200);
      const alerts = () => page.evaluate(() => S.alerts.length), had = await alerts();
      await page.waitForTimeout(700);   // (two quick clicks at one place are a double click to the library)
      await page.keyboard.down('Alt');
      await page.mouse.click(m.px, m.py);
      await page.keyboard.up('Alt');
      await page.waitForFunction((n) => S.alerts.length > n, had, { timeout: 10000 });
      out.alt = { made: (await alerts()) - had, card: await card(page) };
      await page.evaluate(async () => { for (const a of await api('GET', '/api/alerts')) await api('DELETE', `/api/alerts/${a.id}`); });
      await page.evaluate(() => drawings.setTool('hline'));
      await page.waitForTimeout(700);
      await page.mouse.click(m.px, m.py);
      await page.waitForTimeout(250);
      out.drawing = await card(page);
      await page.evaluate(() => drawings.setTool('select'));
      await page.keyboard.press('Delete');   // the line just drawn, still selected
      // about this chart: more of them; the eye in the legend hides them
      await page.evaluate(() => [...document.querySelectorAll('#st-panels .stp[data-p=heads] .seg button')].find((b) => b.dataset.v === 'chart').click());
      await page.waitForTimeout(2500);
      out.marksChart = (await marks(page)).length;
      await page.evaluate(() => [...document.querySelectorAll('#st-panels .stp[data-p=heads] .seg button')].find((b) => b.dataset.v === 'key').click());
      await page.evaluate(() => hideStudy('heads', true));
      out.marksHidden = (await marks(page)).length;
      await page.evaluate(() => hideStudy('heads', false));
      await page.waitForTimeout(1500);

    });
    await step('replay', async () => {
      // ---- bar replay: the list and the marks stop at its clock, and the marks are above its bar -----------------------------------------------------
      const past = await page.evaluate(() => { const at = Date.now() - 40 * 60e3; replayStart(at - at % 60e3); return at - at % 60e3; });
      await page.waitForFunction(() => S.replay && !S.replay.busy && !document.querySelector('.hl-asof').hidden && !document.querySelector('.hl-list.busy'), null, { timeout: 30000 });
      await page.waitForTimeout(2500);
      out.replay = { when: await page.textContent('#rp-when'), asof: await page.textContent('.hl-asof'), first: (await titles(page))[0], day: (await titles(page)).includes('Statement on bank supervision'), past };
      await page.click('#rp-step');   // to the end of the next bar
      await page.waitForFunction((was) => document.querySelector('.hl-asof').textContent !== was, out.replay.asof, { timeout: 10000 });
      out.replay.step = [await page.textContent('#rp-when'), await page.textContent('.hl-asof')];
      out.replayMarks = { live: out.marks.length, now: await marks(page), bar: await page.evaluate(() => { const r = $('#replay-bar').getBoundingClientRect(); return { top: r.top, bottom: r.bottom, pane: $('#chart').getBoundingClientRect().top + ppTop() + ppSize().height }; }) };
      m = await newest(page);
      await page.mouse.click(m.px, m.py);
      await page.waitForTimeout(250);
      out.replayCard = await card(page);
      await shot(page, 'replay');
      // the bars of a jump come after the headlines: the note names the last bar all the same, once they are in
      let bars;
      const held = new Promise((ok) => { bars = ok; });   // until the headlines are in, however busy the machine is
      await page.route('**/api/replay?*', async (r) => { await held; await r.continue(); });
      await page.evaluate((at) => replayStart(at - 60 * 60e3), past);
      await page.waitForFunction(() => S.replay.busy && !document.querySelector('.hl-list.busy') && /CT$/.test(document.querySelector('.hl-asof').textContent), null, { timeout: 15000 });
      bars();
      await page.waitForFunction(() => !S.replay.busy, null, { timeout: 15000 });
      await page.waitForFunction(() => !/CT$/.test(document.querySelector('.hl-asof').textContent), null, { timeout: 8000 }).catch(() => {});   // (the test says what it shows)
      out.late = [await page.textContent('#rp-when'), await page.textContent('.hl-asof')];
      await page.unroute('**/api/replay?*');
      await page.evaluate(() => replayExit());
      await page.waitForFunction(() => !S.replay && document.querySelector('.hl-asof').hidden, null, { timeout: 30000 });
      await page.setViewportSize({ width: 2000, height: 1590 });
      await page.waitForTimeout(2500);
      await shot(page, 'pc');
      await page.context().close();

    });
    await step('phone', async () => {
      // ---- by touch: a phone, then an iPad --------------------------------------------------------------------------------------------------
      page = await open({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2 }, '?symbol=ES', { wanted: ['/api/roll-shift/SPY'] });   // (a stock has none: the app asks)
      await settled(page);
      await page.evaluate(() => { S.st.heads = true; studiesChanged('heads'); chart.timeScale().scrollToRealTime(); });
      await page.waitForTimeout(1500);
      await page.tap('.tabs .pg-more');
      await page.tap('#ctx button:has-text("Calendar")');
      await page.tap('.hl-switch button[data-v=heads]');
      await page.waitForSelector('.hl-row');
      await page.waitForTimeout(400);
      out.phone = { wide: await page.evaluate(() => [document.documentElement.scrollWidth, document.querySelector('.hl-list').scrollWidth - document.querySelector('.hl-list').clientWidth]), small: await small('#tab-calendar'),
        // a tap at the end of a title's last line, right above a ticker, is the title's
        overTags: await page.evaluate(() => {
          const list = document.querySelector('.hl-list'), n = { all: 0, wrong: [] };
          for (const b of document.querySelectorAll('.hl-row button.hl-tag')) {
            const t = b.closest('.hl-row').querySelector('.hl-t');
            t.scrollIntoView({ block: 'center' });
            const r = b.getBoundingClientRect(), k = t.getBoundingClientRect();
            for (const [x, up] of [[r.left + r.width / 2, 3], [r.left + 2, 8], [r.right - 2, 1]]) {
              n.all += 1;
              if (document.elementFromPoint(x, k.bottom - up)?.closest('.hl-t') !== t) n.wrong.push(`${b.textContent} ${up}`);
            }
            if (document.elementFromPoint(r.left + r.width / 2, r.bottom + 8) !== b) n.wrong.push(`${b.textContent} below`);
          }
          list.scrollTop = 0;
          return n;
        }),
        rows: await page.evaluate(() => Math.min(...[...document.querySelectorAll('.hl-row')].map((r) => r.offsetHeight))), site: await page.evaluate(() => document.querySelector('.hl-row .hl-site').offsetWidth > 0) };
      await shot(page, 'phone');
      await page.tap('.hl-gear');
      await page.waitForFunction(() => document.querySelector('#hl-dlg [data-hl=counts]')?.textContent.includes('with them'));
      await page.waitForTimeout(300);
      out.phoneDlg = { small: await small('#hl-dlg'), wide: await page.evaluate(() => { const s = document.querySelector('#hl-dlg .sheet').getBoundingClientRect(), b = document.querySelector('#hl-dlg .hl-set'); return [Math.round(s.left), Math.round(390 - s.right), b.scrollWidth - b.clientWidth]; }) };
      await shot(page, 'phone_settings');
      await page.evaluate(() => { const b = document.querySelector('#hl-dlg .hl-set'); b.scrollTop = b.scrollHeight; });
      await page.waitForTimeout(200);
      await shot(page, 'phone_settings_end');
      await page.tap('#hl-dlg [data-hl=x]');
      await page.tap('.hl-row .hl-tag');   // a ticker: to its chart
      await page.waitForFunction(() => S.symbol === 'SPY' && $('main').classList.contains('side-off'), null, { timeout: 10000 });
      out.phoneTag = await page.evaluate(() => S.symbol);
      await page.evaluate(() => setSymbol('ES'));
      await ready(page);
      await page.evaluate(() => chart.timeScale().scrollToRealTime());
      await page.waitForTimeout(2500);
      out.touch = {};
      const tapped = async (name) => {
        await page.waitForTimeout(1300);   // the row's height is looked at once a second
        const all = await marks(page), k = all.at(-1);
        const over = await page.evaluate(({ px, py }) => { const e = document.elementFromPoint(px, py); return !!e?.closest('#chart'); }, k);
        await page.touchscreen.tap(k.px, k.py);
        await page.waitForTimeout(500);
        const c = await card(page);
        await shot(page, `phone_marks_${name}`);
        out.touch[name] = { n: all.length, up: k.up, over, card: c };
        const top = await page.evaluate(() => { const c = $('#hl-card'); return c && !c.hidden ? c.getBoundingClientRect().top : 400; });
      await page.touchscreen.tap(k.px - 60, top - 40);   // elsewhere on the chart
        await page.waitForTimeout(500);
        out.touch[name].closed = (await card(page)) == null;
      };
      const bars = () => page.evaluate(() => ['#draw-bar', '#replay-bar'].map((q) => { const r = $(q).getBoundingClientRect(); return r.height ? [r.top, r.bottom] : null; }));
      await page.evaluate(() => { if (!$('#draw-bar').hidden) $('#draw-btn').click(); });
      await tapped('plain');
      await page.evaluate(() => $('#draw-btn').click());
      await tapped('draw');
      await page.evaluate(() => { const at = Date.now() - 20 * 60e3; replayStart(at - at % 60e3); });
      await page.waitForFunction(() => S.replay && !S.replay.busy && $('#replay-bar').offsetHeight > 0, null, { timeout: 30000 });
      await page.waitForTimeout(1500);
      await tapped('both');
      out.touch.bars = await bars();
      await page.evaluate(() => $('#draw-btn').click());
      await tapped('replay');
      out.touch.wide = await page.evaluate(() => document.documentElement.scrollWidth);
      await page.context().close();

    });
    await step('ipad', async () => {
      page = await open({ viewport: { width: 1024, height: 1366 }, hasTouch: true, isMobile: true });
      await settled(page);
      await page.evaluate(() => { S.st.heads = true; studiesChanged('heads'); chart.timeScale().scrollToRealTime(); });
      await toHeads(page);
      await page.waitForTimeout(1500);
      m = await newest(page);
      await page.touchscreen.tap(m.px, m.py);
      await page.waitForTimeout(500);
      out.ipad = { card: await card(page), small: await small('#tab-calendar'), wide: await page.evaluate(() => document.documentElement.scrollWidth) };
      await shot(page, 'ipad');
      await page.context().close();

    });
    await step('says', async () => {
      // ---- what is said when there is nothing to show, and when it is not loaded ----------------------------------------------------------------------
      const answered = (reply) => async (ctx) => { await ctx.addInitScript(() => localStorage.setItem('calView', 'heads')); await ctx.route('**/api/headlines?**', (r) => r.fulfill(reply)); };
      const says = async (reply, wanted) => {
        const p = await open({}, '?symbol=ES', { setup: answered(reply), wanted });
        await settled(p);
        await p.evaluate(() => document.querySelector('.tabs button[data-tab="calendar"]').click());
        await p.waitForFunction(() => { const e = document.querySelector('.hl-empty'); return e && e.textContent !== 'Loading…'; }, null, { timeout: 20000 });
        const text = await p.textContent('.hl-empty');
        await p.context().close();
        return text;
      };
      const none = { items: [], more: false, topic: 'ES', days: 7, idle: '', read_at: null, failing: 0, keys: true, sources: [] };
      out.says = { reading: await says({ json: none }), failing: await says({ json: { ...none, failing: 6 } }), off: await says({ json: { ...none, idle: 'off' } }), nothing: await says({ json: { ...none, read_at: Date.now() } }),
        missing: await says({ status: 404, json: { detail: 'Headlines are not loaded' } }, ['/api/headlines?']) };
      // a symbol with no words, as corn is: its button is off and dim, and all of them are there
      const one = { id: 1, t: Date.now() - 60e3, how: 'time', seen: Date.now(), title: 'Corn slips', url: '', host: '', source: 'u1', name: 'Example Wire', also: [], summary: '', tags: [], hits: [] };
      page = await open({}, '?symbol=ES', { setup: answered({ json: { ...none, items: [one], topic: null, read_at: Date.now() } }) });
      await settled(page);
      await page.evaluate(() => document.querySelector('.tabs button[data-tab="calendar"]').click());
      await page.waitForSelector('.hl-row');
      out.noWords = await page.evaluate(() => { const c = document.querySelector('.hl-chip'); const n = document.querySelector('.hl-none'); return { dim: c.classList.contains('dim'), on: c.classList.contains('on'), off: c.disabled, said: n.hidden ? '' : n.textContent, link: !!document.querySelector('.hl-row a') }; });
      await page.click('.hl-chip >> nth=0', { force: true });
      out.noWords.kept = await page.evaluate(() => local.get('hlChart', '1'));
      await shot(page, 'no_words', '#side');
      await page.context().close();
      // no keys for Alpaca: a line on them, until it is dismissed on this device; and the footer
      page = await open({}, '?symbol=ES', { setup: answered({ json: { ...none, read_at: Date.now(), failing: 1, keys: false, sources: [{ id: 'alpaca', name: 'Alpaca (Benzinga)', official: false }] } }) });
      await settled(page);
      await page.evaluate(() => document.querySelector('.tabs button[data-tab="calendar"]').click());
      await page.waitForFunction(() => !document.querySelector('.hl-keys').hidden);
      out.keys = { text: await page.textContent('.hl-keys span'), foot: await page.textContent('.hl-foot') };
      await page.click('.hl-keys .link');
      await page.waitForFunction(() => document.activeElement?.closest('#cn-list .cn-card'), null, { timeout: 10000 });
      out.keys.to = await page.evaluate(() => { const t = document.activeElement.closest('.cn-card').querySelector('b').textContent; cnClose(); return t; });
      await page.click('.hl-keys .hl-x');
      out.keys.gone = await page.evaluate(() => document.querySelector('.hl-keys').hidden && local.get('hlNoKeys', ''));
      await page.context().close();

    });
    await step('away', async () => {
      // ---- reading turned off, and the app's server not answering: both said, and the settings stay open --------------------------------------
      const row = { id: 1, t: Date.now() - 60e3, how: 'time', seen: Date.now(), title: 'Fed holds', url: '', host: '', source: 'u1', name: 'Example Wire', also: [], summary: '', tags: [], hits: [] };
      const got = { items: [row], more: false, topic: 'ES', days: 7, idle: 'off', read_at: Date.now(), failing: 2, keys: true, sources: [] };
      const foot = () => page.evaluate(() => { const f = document.querySelector('.hl-foot'); return [f.textContent, f.classList.contains('bad')]; });
      page = await open({}, '?symbol=ES', { wanted: ['/api/headlines'], setup: async (ctx) => { await ctx.addInitScript(() => localStorage.setItem('calView', 'heads')); await ctx.route('**/api/headlines?**', (r) => r.fulfill({ json: got })); } });
      await settled(page);
      await page.evaluate(() => document.querySelector('.tabs button[data-tab="calendar"]').click());
      await page.waitForSelector('.hl-row');
      out.off = await foot();
      await shot(page, 'off', '#side');
      const ctx = page.context(), gone = (r) => r.abort('connectionrefused');
      await ctx.unroute('**/api/headlines?**');
      await ctx.route('**/api/headlines**', gone);
      await ctx.route('**/api/headlines/**', gone);
      await page.fill('.hl-find input', 'chip');
      await page.waitForSelector('.hl-empty');
      out.away = { list: await page.textContent('.hl-empty'), foot: await foot() };
      await page.click('.hl-gear');
      await page.waitForFunction(() => !document.querySelector('#hl-dlg [data-hl=away]').hidden);
      out.away.dlg = await page.textContent('#hl-dlg [data-hl=away]');
      await shot(page, 'away');
      await ctx.unroute('**/api/headlines**');
      await ctx.unroute('**/api/headlines/**');
      await page.click('#hl-dlg [data-hl=away] button');
      await page.waitForFunction(() => document.querySelector('#hl-dlg [data-hl=away]').hidden && document.querySelectorAll('#hl-dlg .hl-word').length > 0, null, { timeout: 10000 });
      out.away.open = await page.evaluate(() => !$('#hl-dlg').hidden);
      await page.click('#hl-dlg [data-hl=x]');
      await page.waitForFunction(() => document.querySelector('.hl-row')?.textContent.includes('chip'), null, { timeout: 15000 });   // by itself, soon
      out.away.back = (await foot())[0];
      await page.context().close();
    });
    await step('broken', async () => {
      // ---- the page file failing: the chart and the Calendar tab as ever --------------------------------------------------------------------------------
      page = await open({}, '?symbol=ES', { setup: (ctx) => ctx.route('**/headlines.js*', (r) => r.fulfill({ contentType: 'text/javascript', body: "throw new Error('broken on purpose');" })), wanted: ['broken on purpose'] });
      await settled(page);
      await page.evaluate(() => { S.st.heads = true; studiesChanged('heads'); document.querySelector('.tabs button[data-tab="calendar"]').click(); });
      await page.waitForTimeout(500);
      out.broken = await page.evaluate(() => ({ heads: typeof heads, bars: S.bars.length > 50, cal: $('#cal-list').offsetHeight > 0, live: S.replay == null && document.querySelector('#tab-calendar').classList.contains('on') }));
      await page.context().close();
    });
    await step('many', async () => {
      // ---- more than a page comes in at once: no gap, neither in the list nor after a jump in a replay (near the end: it fills the database) ------
      page = await open({ viewport: { width: 1400, height: 900 } });
      await settled(page);
      await toHeads(page);
      const story = (from, n, step) => Array.from({ length: n }, (_, i) => [from + i * step, `Fed story ${from + i * step}`, ['SPY'], 'alpaca', 'time', '', []]);
      const all = async (q = '') => {   // what the server has for this list, page by page
        const ids = [];
        for (let before = ''; ;) {
          const r = await api('GET', `headlines?symbol=ES&chart=1&limit=500${before}${q}`);
          ids.push(...r.items.map((h) => h.id));
          if (!r.more) return ids;
          before = `&before_t=${r.items.at(-1).t}&before_id=${r.items.at(-1).id}`;
        }
      };
      const shown = () => page.evaluate(() => [...document.querySelectorAll('.hl-row')].map((r) => Number(r.dataset.id)));
      const more = async () => { while (await page.locator('.hl-older').count()) { const n = (await shown()).length; await page.click('.hl-older'); await page.waitForFunction((n) => document.querySelectorAll('.hl-row').length > n || !document.querySelector('.hl-older'), n); } };
      const same = async (q) => JSON.stringify(await shown()) === JSON.stringify(await all(q));
      out.many = {};
      await add(page, story(200, 130, 1));                       // 130 more, older ones: all loaded by Show older
      await page.waitForFunction(() => document.querySelector('.hl-older'), null, { timeout: 15000 });
      await more();
      out.many.older = [(await shown()).length > 130, await same()];
      await page.evaluate(() => { document.querySelector('.hl-list').scrollTop = 900; });
      const had = await shown();
      await add(page, story(1, 250, 0.4));                       // 250 at once, over what is read
      await page.waitForFunction(() => !document.querySelector('.hl-pill').hidden, null, { timeout: 15000 });
      out.many.pill = [await page.textContent('.hl-pill'), JSON.stringify(await shown()) === JSON.stringify(had)];
      await page.click('.hl-pill');
      out.many.page = (await shown()).length;
      await more();
      out.many.gap = [(await shown()).length > 380, await same()];
      await page.evaluate(() => { document.querySelector('.hl-list').scrollTop = 0; });
      await add(page, [[299.5, 'Fed story that came in late', ['SPY'], 'alpaca', 'time', '', []]]);   // older than the first page
      await page.waitForFunction(() => document.querySelector('.hl-list').textContent.includes('came in late'), null, { timeout: 15000 });
      out.many.late = await same();
      await add(page, [...story(0, 10, 0.01), ...story(45, 20, 0.01)]);   // some at the top, some that the first page no longer reaches
      await page.waitForFunction(() => document.querySelector('.hl-list').textContent.includes('Fed story 45.1'), null, { timeout: 15000 });
      out.many.mixed = await same();
      await api('PUT', 'headlines/settings', { hide: ['story 2*'] });   // it reaches every row, not the first page's alone
      await page.waitForFunction(() => ![...document.querySelectorAll('.hl-t')].some((t) => /story 2/.test(t.textContent)), null, { timeout: 15000 });
      out.many.hide = await same();
      await api('PUT', 'headlines/settings', { hide: [] });
      await page.waitForTimeout(2500);
      // a replay that jumps ahead over more than a page
      const go = async (min) => {
        const at = await page.evaluate((min) => { const at = Date.now() - min * 60e3; replayStart(at - at % 60e3); return at - at % 60e3; }, min);
        await page.waitForFunction(() => S.replay && !S.replay.busy, null, { timeout: 30000 });
        await page.waitForTimeout(4500);
        return at;
      };
      await go(230);
      const at = await go(4);
      await more();
      out.many.replay = [(await shown()).length > 300, await same(`&end=${at}`)];
      await page.evaluate(() => replayExit());
      await page.waitForFunction(() => !S.replay && document.querySelector('.hl-asof').hidden, null, { timeout: 30000 });
      // the marks: a card with all of its headlines, and one small question for a new one
      await page.evaluate(() => { S.st.heads = true; studiesChanged('heads'); chart.timeScale().applyOptions({ barSpacing: 1.5 }); chart.timeScale().scrollToRealTime(); });
      await page.waitForTimeout(3000);
      m = await newest(page);
      await page.mouse.move(m.px, m.py);
      await page.waitForTimeout(400);
      out.many.hover = (await card(page)).text.match(/\d+ more: .*$/)?.[0];
      await page.mouse.click(m.px, m.py);
      await page.waitForTimeout(400);
      out.many.pinned = await page.evaluate(() => { const c = $('#hl-card'); return { rows: c.querySelectorAll('.hl-c').length, scrolls: c.scrollHeight > c.clientHeight, height: c.offsetHeight }; });
      await shot(page, 'card_many');
      await page.evaluate(() => { $('#hl-card').scrollTop = 200; });
      const asked = [];
      page.on('request', (r) => { if (r.url().includes('marks=')) asked.push(r.url()); });
      page.on('response', async (r) => { if (r.url().includes('marks=')) out.many.answer = (await r.json()).items.length; });
      await add(page, [[0, 'Fed story now', ['SPY'], 'alpaca', 'time', '', []]]);
      await page.waitForTimeout(3500);
      out.many.asked = asked.length;
      out.many.scroll = await page.evaluate(() => $('#hl-card').scrollTop);
      await page.context().close();
    });
    await step('layout', async () => {
      // ---- a layout: the page around the charts has the list, its charts the marks ----------------------------------------------------------------
      page = await open();
      await settled(page);
      await page.evaluate(() => { localStorage.setItem('layout', '2'); localStorage.setItem('calView', 'heads'); });
      await page.reload();
      await page.waitForFunction(() => document.querySelectorAll('#grid iframe').length === 2, null, { timeout: 60000 });
      const frames = () => [0, 1].map((i) => page.frames().find((f) => f.url().includes(`cell=${i}`))).filter(Boolean);
      await page.waitForTimeout(3000);
      for (const f of frames()) await ready(f);
      await page.evaluate(() => document.querySelector('.tabs button[data-tab="calendar"]').click());
      await page.waitForSelector('.hl-row');
      const [fa] = frames();
      await fa.evaluate(() => { S.st.heads = true; studiesChanged('heads'); chart.timeScale().scrollToRealTime(); });
      await page.waitForTimeout(2500);
      out.layout = { rows: (await titles(page)).length, view: await fa.evaluate(() => !!document.querySelector('#hl-view')), marks: (await marks(fa)).length, around: await page.evaluate(() => window.__marks.length) };
      // a small window's charts, narrower than a phone's page is wide: their drawing tools stand beside the chart, and the marks on its edge
      await page.setViewportSize({ width: 1366, height: 768 });
      await fa.evaluate(() => { if ($('#draw-bar').hidden) $('#draw-btn').click(); chart.timeScale().scrollToRealTime(); });
      await page.waitForTimeout(2500);
      const at = await marks(fa), box = await (await fa.frameElement()).boundingBox();
      await page.mouse.move(box.x + at.at(-1).px, box.y + at.at(-1).py);
      await page.waitForTimeout(400);
      out.layout.small = { wide: await fa.evaluate(() => innerWidth), tools: await fa.evaluate(() => { const b = $('#draw-bar'); return b.offsetHeight > 0 && b.classList.contains('col'); }), up: [...new Set(at.map((k) => k.up))], card: !!(await card(fa)) };
      await shot(page, 'layout_tools');
      await page.context().close();

    });
    out.error = failed.join('\n');
  } finally { await browser.close(); }
  console.log(JSON.stringify(out));
})();
