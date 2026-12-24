// The Journal in Chrome through Playwright, for test_journal_page.py: the page of a server (port) with two months of trades,
// levels and bars, walked as a trader would, on a PC (1400 x 800), a tablet (1180 x 820) and a phone (390 x 844), the last two
// by touch. Logs one JSON line: what each step saw ({ skip } when Playwright or its Chrome isn't there); pictures go to shots.
//     node journal_page.js <port> <shots> <what the test put in, JSON>
'use strict';
const fs = require('fs');
const [port, OUT, PUT] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const BASE = `http://127.0.0.1:${port}/?symbol=ES`, put = JSON.parse(PUT || '{}'), out = { errors: [] };

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  let step = 'start';
  try {
    async function open(w, h, touch) {   // the page, settled, with the Journal's first answer in
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, hasTouch: touch, isMobile: w < 760, serviceWorkers: 'block', timezoneId: 'America/Chicago', acceptDownloads: true });
      await ctx.addInitScript(() => { window.__opened = localStorage.getItem('wsOpened'); });
      const page = await ctx.newPage();
      page.on('pageerror', (e) => out.errors.push(`${w}: ${step}: ${e.message}`));
      await page.goto(BASE);
      await ready(page);
      await tab(page);
      return { ctx, page };
    }
    const ready = (p) => p.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && !!localStorage.getItem('wsId') && localStorage.getItem('wsOpened') === window.__opened, null, { timeout: 60000 });
    async function tab(p) { await p.evaluate(() => document.querySelector('.tabs button[data-tab="journal"]').click()); await idle(p); }
    // no ask of the journal's under way, and the newest answer drawn
    const idle = async (p) => { await p.waitForTimeout(60); await p.waitForFunction(() => JR.data && !jrSoonT && !document.querySelector('#tab-journal').classList.contains('wait') && !window.__asks, null, { timeout: 20000 }).catch(async () => { throw new Error(`${step}: the journal never settled`); }); await p.waitForTimeout(60); };
    const count = (p) => p.evaluate(() => { if (window.__asks != null) return; window.__asks = 0; const load = journalLoad; window.__load = load; api = ((was) => async (...a) => { const j = String(a[1]).startsWith('/api/journal/report'); if (j) window.__asks++; try { return await was(...a); } finally { if (j) setTimeout(() => { window.__asks--; }, 0); } })(api); });
    const shot = async (p, name) => { await p.screenshot({ path: `${OUT}/${name}.png` }); };
    // nothing wider than the screen: the page, the full view and an open sheet
    const wide = (p) => p.evaluate(() => { const over = (e) => (e && e.clientWidth ? e.scrollWidth - e.clientWidth : 0); return [document.documentElement.scrollWidth - innerWidth, over($('#tab-journal')), over($('#jr-full .jr-body')), over($('#jr-full .sheet-hd')), over($('#jr-dlg .al-body')), over($('#jr-set .al-body'))]; });
    const sum = (p) => p.evaluate(() => ({ n: JR.data.summary.trades, net: JR.data.summary.net, total: JR.data.total, chips: JR.only.map((x) => x.id), shown: $(JR.full ? '#jr-f-stats' : '#jr-stats').textContent }));
    const row = (p, g) => p.evaluate((id) => { const r = $(`#jr-full [data-g="${id}"]`), [dim, k] = id.split(':'), g = (dim === 'at' ? Object.values(JR.data.levels) : JR.data.groups.find((c) => c.id === dim).groups).find((x) => x.id === k); return { n: g.n, net: g.net, on: g.on, text: r.textContent, off: r.classList.contains('off') }; }, g);
    const sheet = (p) => p.evaluate(() => { const s = JR.sheet, cv = $('#jr-t-pic'); if (!s) return null; const px = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data; let ink = 0; for (let i = 3; i < px.length; i += 4) if (px[i]) ink++;
      return { id: jrId(s.t), at: $('#jr-t-at').textContent, bars: s.bars?.bars.length ?? 0, ink: ink / (px.length / 4), text: $('#jr-t-lv').textContent, state: s.t.lv.state, tags: s.t.tags, note: $('#jr-t-note').value, status: $('#jr-t-status').textContent }; });
    // the drawn trade in view: older bars can have to come first
    const inView = async (p) => { await p.waitForFunction(() => { const m = JR.mark, r = chart.timeScale().getVisibleLogicalRange(), i = m ? barIndexTo(S.bars, m.entry_ts) : -1; return i >= 0 && r && i >= r.from && i <= r.to; }, null, { timeout: 30000 }); await p.waitForTimeout(400); };
    // what is drawn on the chart: the calls of the drawing, taken down, and where the chart has those prices and times
    const drawn = (p) => p.evaluate(() => {
      const calls = [], ctx = new Proxy({}, { get: (t, k) => (k in t ? t[k] : k === 'measureText' ? () => ({ width: 80 }) : (...a) => calls.push([k, ...a.map((x) => (typeof x === 'number' ? Math.round(x * 10) / 10 : x))])), set: (t, k, v) => { t[k] = v; return true; } });
      jrMarkDraw(ctx);
      const m = JR.mark, y = (v) => Math.round(candles.priceToCoordinate(v) * 10) / 10, r = chart.timeScale().getVisibleLogicalRange(), i = m && barIndexTo(S.bars, m.entry_ts);
      return { mark: m, rings: [...new Set(calls.filter((c) => c[0] === 'arc').map((c) => c[2]))], texts: calls.filter((c) => c[0] === 'fillText').map((c) => c[1]), level: calls.filter((c) => c[0] === 'moveTo').map((c) => c[2]),
        want: m && { entry: y(m.entry), exit: m.exit == null ? null : y(m.exit), level: m.level && y(m.level.price) }, seen: m && r ? i >= r.from && i <= r.to : null, row: $('#jr-mark').hidden ? null : $('#jr-mark').textContent };
    });

    // ---- a PC -----------------------------------------------------------------------------------------------------------------
    step = 'pc';
    const { ctx, page } = await open(1400, 800, false);
    await count(page);
    await page.evaluate(() => { JR.view.live.range = 'all'; jrKeep(); jrGo(); });
    await idle(page);
    out.tab = { ...(await sum(page)), line: await page.evaluate(() => $('#tab-journal .jr-line').textContent), rows: await page.locator('#jr-list .jr-row').count(), days: await page.evaluate(() => $('#jr-days').groups.unit), wide: await wide(page) };
    await shot(page, 'pc_tab');
    // a laptop: the room under the numbers with nothing scrolled, and the height of the first trade there can be: of the ones
    // with no tags yet the highest, its level in words on a line of its own (which trade is the newest goes by the clock)
    await page.setViewportSize({ width: 1366, height: 768 }); await page.waitForTimeout(300);
    out.laptop = await page.evaluate(() => { const rows = [...document.querySelectorAll('#jr-list .jr-row')].filter((r) => !r.querySelector('.jr-tag')); return { room: $('#tab-journal .jr-scroll').getBoundingClientRect().bottom - $('#jr-list').getBoundingClientRect().top, row: Math.max(...rows.map((r) => r.offsetHeight)) }; });
    await shot(page, 'laptop_tab');
    await page.setViewportSize({ width: 1400, height: 800 }); await page.waitForTimeout(300);

    step = 'accounts';
    await page.click('#tab-journal .jr-acct');
    await page.waitForSelector('#jr-menu:not([hidden])');
    await shot(page, 'pc_accounts');
    await page.locator('#jr-menu .jr-tick', { hasText: 'Sim101' }).locator('input').click();
    await page.evaluate(() => jrAcctQ); await idle(page);
    out.left = { ...(await sum(page)), line: await page.evaluate(() => $('#tab-journal .jr-line').textContent), menu: await page.evaluate(() => !$('#jr-menu').hidden), saved: await page.evaluate(async () => (await (await fetch('/api/journal/settings')).json()).accounts) };
    await page.locator('#jr-menu .jr-tick', { hasText: 'Live-1' }).locator('button').click();
    await page.evaluate(() => jrAcctQ); await idle(page);
    out.one = { ...(await sum(page)), button: await page.textContent('#tab-journal .jr-acct') };
    await page.keyboard.press('Escape');
    out.menuShut = await page.evaluate(() => $('#jr-menu').hidden);
    await page.reload(); await ready(page); await count(page); await tab(page);
    out.kept = await sum(page);   // the choice is the server's, the period this device's

    step = 'full view';
    await page.click('#jr-open');
    await page.waitForFunction(() => !$('#jr-full').hidden && JR.data?.groups); await idle(page);
    await shot(page, 'pc_full');
    out.full = { ...(await sum(page)), wide: await wide(page), cards: await page.evaluate(() => [...document.querySelectorAll('#jr-f-cards h4')].map((x) => x.textContent)), cols: await page.locator('.jr-col').count() };
    out.r0900 = await row(page, 'tod:0900'); out.r0930 = await row(page, 'tod:0930');
    await page.click('#jr-full [data-g="tod:0900"]'); await idle(page);
    out.one0900 = { ...(await sum(page)), other: await row(page, 'tod:0930'), me: await row(page, 'tod:0900') };
    await page.click('#jr-full [data-g="tod:0930"]'); await idle(page);
    out.two = await sum(page);
    await shot(page, 'pc_full_filtered');
    step = 'a day bar';
    await page.locator('#jr-f-days').scrollIntoViewIfNeeded();
    const bars = await page.locator('#jr-f-days').boundingBox(), bar = await page.evaluate(() => { const g = $('#jr-f-days').groups, i = g.list.length - 1, d = g.list[i]; return { id: d.id, label: d.label, trades: d.trades, x: d.x }; });
    await page.mouse.move(bars.x + bar.x, bars.y + 20);
    out.dayRead = [await page.textContent('#jr-f-read'), bar.label];
    await page.mouse.click(bars.x + bar.x, bars.y + 20); await idle(page);
    out.day = { ...(await sum(page)), bar };
    step = 'jump to the trades';
    await page.click('#jr-full [data-to="trades"]'); await page.waitForTimeout(900);
    out.jump = await page.evaluate(() => { const b = $('#jr-full .jr-body'); return Math.round(document.querySelector('[data-part="trades"]').getBoundingClientRect().top - b.getBoundingClientRect().top) <= 2 || b.scrollTop + b.clientHeight >= b.scrollHeight - 2; });
    await page.click('#jr-full .jr-chips .link'); await idle(page);
    out.cleared = await sum(page);
    await page.click('#jr-full [data-to="trades"]'); await page.waitForTimeout(900);
    await shot(page, 'pc_full_trades');
    step = 'typing in the view opens nothing';
    await page.keyboard.press('n'); await page.keyboard.press('5');
    out.quick = await page.evaluate(() => $('#quick').hidden);

    // ---- a trade's sheet: its picture, tags by tap and arrow, heard by another page --------------------------------------------------
    step = 'a second page';
    const second = await ctx.newPage();
    second.on('pageerror', (e) => out.errors.push(`second: ${step}: ${e.message}`));
    await second.goto(BASE); await ready(second); await count(second); await tab(second);
    step = 'the sheet';
    await page.bringToFront();
    const first = await page.evaluate(() => { const i = JR.data.trades.findIndex((t, k, all) => k > 2 && ['touch', 'after'].includes(t.lv.state) && !t.tags.length && !t.open && all.slice(k, k + 3).every((x) => !x.note));   // (a note typed over the one of 'a note is text' would lose it)
      return { i, ids: JR.data.trades.slice(i, i + 3).map(jrId), had: JR.data.trades.slice(i, i + 3).map((t) => t.tags) }; });
    await page.locator('#jr-f-trades .jr-tr').nth(first.i + 1).click();
    await page.waitForFunction(() => JR.sheet?.bars); await page.waitForTimeout(150);
    out.sheet = await sheet(page);
    await shot(page, 'pc_sheet');
    for (let i = 0; i < 3; i++) {
      await page.locator('#jr-t-tags button', { hasText: 'Held too long' }).click();
      if (i < 2) await page.keyboard.press('ArrowRight');
      await page.waitForFunction((id) => JR.sheet && jrId(JR.sheet.t) === id, first.ids[Math.min(i + 1, 2)]);
    }
    await page.fill('#jr-t-note', 'typed here'); await page.keyboard.press('Control+Enter');
    await page.waitForFunction(() => $('#jr-t-status').textContent === 'Saved');
    out.tagged = { first, now: await sheet(page) };
    await second.waitForFunction((ids) => ids.every((id) => JR.data.trades.find((t) => jrId(t) === id)?.tags.includes('Held too long')), first.ids, { timeout: 15000 });
    out.heard = await second.evaluate((ids) => ids.map((id) => { const t = JR.data.trades.find((x) => jrId(x) === id); return [t.tags, t.note]; }), first.ids);
    await second.close();
    step = 'a note is text';
    await page.evaluate(() => { const t = JR.data.trades.find((x) => x.note.startsWith('<img')); window.__x = t && jrId(t); if (t) jrSheetClose().then(() => jrSheetOpen(t)); });
    await page.waitForFunction(() => window.__x && JR.sheet && jrId(JR.sheet.t) === window.__x);
    await page.waitForTimeout(300);
    out.xss = await page.evaluate(() => ({ ran: window.__xss ?? null, images: document.querySelectorAll('#jr-full img, #jr-dlg img, #jr-list img').length, note: $('#jr-t-note').value }));
    step = 'Esc, one at a time';
    await page.keyboard.press('Escape'); await page.waitForFunction(() => $('#jr-dlg').hidden);
    out.esc = [await page.evaluate(() => !$('#jr-full').hidden)];
    await idle(page);
    await page.keyboard.press('Escape');
    out.esc.push(await page.evaluate(() => $('#jr-full').hidden));
    await page.reload(); await ready(page); await count(page); await tab(page);
    out.again = await page.evaluate((ids) => ids.map((id) => { const t = JR.data.trades.find((x) => jrId(x) === id); return [t.tags, t.note]; }), first.ids);

    // ---- on the chart ------------------------------------------------------------------------------------------------------------------
    step = 'show on chart';
    await page.click('#jr-open'); await page.waitForFunction(() => JR.data?.groups); await idle(page);
    await page.click('#jr-full [data-g="side:long"]'); await idle(page);
    const pick = await page.evaluate(() => { const i = JR.data.trades.findIndex((t, k) => k > 8 && t.lv.state === 'after'); $('#jr-f-trades').children[i + 1].scrollIntoView({ block: 'center' }); return { i, id: jrId(JR.data.trades[i]), top: $('#jr-full .jr-body').scrollTop }; });
    await page.locator('#jr-f-trades .jr-tr').nth(pick.i + 1).click();
    await page.waitForFunction(() => JR.sheet?.bars);
    await page.click('#jr-t-show');
    await page.waitForFunction(() => JR.mark && !$('#jr-mark').hidden); await inView(page);
    out.chart = { ...(await drawn(page)), shut: await page.evaluate(() => $('#jr-full').hidden && $('#jr-dlg').hidden) };
    await shot(page, 'pc_chart');
    step = 'back';
    await page.click('#jr-mark .jr-back');
    await page.waitForFunction(() => JR.sheet && !$('#jr-dlg').hidden, null, { timeout: 15000 }); await idle(page);
    out.back = await page.evaluate((want) => ({ same: jrId(JR.sheet.t) === want.id, full: !$('#jr-full').hidden, chips: JR.only.map((x) => x.id), off: Math.abs($('#jr-full .jr-body').scrollTop - want.top) }), pick);
    await page.keyboard.press('Escape'); await page.waitForFunction(() => $('#jr-dlg').hidden); await idle(page); await page.keyboard.press('Escape');
    out.stillDrawn = (await drawn(page)).row;
    await page.evaluate(() => document.activeElement?.blur());
    await page.keyboard.press('Escape');
    out.takenOff = await page.evaluate(() => [JR.mark, $('#jr-mark').hidden]);
    step = 'a row of the tab: drawn, and off again';
    await page.evaluate(() => jrClear()); await idle(page);
    await page.locator('#jr-list .jr-row').first().click(); await page.waitForTimeout(400);
    out.rowOn = (await drawn(page)).row;
    await page.locator('#jr-list .jr-row').first().click(); await page.waitForTimeout(100);
    out.rowOff = (await drawn(page)).row;
    await page.locator('#jr-list .jr-row').first().dblclick(); await inView(page);
    out.rowDouble = (await drawn(page)).row;
    step = 'another timeframe keeps it in view';
    out.frames = [];
    for (const f of ['1m', '15m', '5m']) { await page.evaluate((x) => setSpec(x), f); await page.waitForFunction((x) => S.loadedKey?.includes(` ${x} `), f, { timeout: 20000 }); await inView(page); out.frames.push((await drawn(page)).seen); }
    step = 'out of view, its row goes back to it';
    const day = await page.evaluate(() => { const i = JR.data.trades.findIndex((t) => Date.now() - t.entry_ts > 20 * 86_400_000); journalDraw(JR.data.trades[i]); return i; }); await inView(page);
    await page.evaluate(() => goLive()); await page.waitForFunction(() => !jrMarkSeen());
    await page.locator('#jr-list .jr-row').nth(day).click(); await inView(page); out.rowBack = (await drawn(page)).seen;
    await page.locator('#jr-list .jr-row').nth(day).click(); await page.waitForTimeout(100); out.rowBackOff = (await drawn(page)).row;

    // ---- settings --------------------------------------------------------------------------------------------------------------------------
    step = 'settings';
    await page.click('#jr-open'); await page.waitForFunction(() => JR.data?.groups); await idle(page);
    out.touch0 = await row(page, 'at:touch');
    await page.click('#jr-full .jr-gear'); await page.waitForSelector('#jr-set:not([hidden])');
    await shot(page, 'pc_settings');
    out.eg = await page.textContent('#jr-set [data-eg="at"]');
    await page.fill('#jr-set [data-n="at"]', '6'); await page.press('#jr-set [data-n="at"]', 'Tab'); await page.waitForFunction(() => JR.settings.at === 6); await idle(page);
    await page.fill('#jr-set [data-n="react"]', '4'); await page.press('#jr-set [data-n="react"]', 'Tab'); await page.waitForSelector('#jr-set .jr-err:not([hidden])');
    out.refused = [await page.textContent('#jr-set .jr-err'), await page.inputValue('#jr-set [data-n="react"]')];
    await page.fill('#jr-tag-new input', 'Second test'); await page.press('#jr-tag-new input', 'Enter'); await page.waitForFunction(() => JR.settings.tags.at(-1).name === 'Second test');
    await page.locator('#jr-set .jr-tagrow', { hasText: 'Held too long' }).locator('button', { hasText: 'Rename' }).click();
    await page.waitForSelector('#ask-dlg:not([hidden])'); await page.fill('#ask-dlg input', 'Overstayed'); await page.keyboard.press('Enter');
    await page.waitForFunction(() => JR.settings.tags.some((t) => t.name === 'Overstayed') && $('#ask-dlg').hidden); await idle(page);
    out.renamed = await page.evaluate((ids) => ids.map((id) => JR.data.trades.find((x) => jrId(x) === id).tags), first.ids);
    await page.keyboard.press('Escape');
    out.touch6 = await row(page, 'at:touch');
    await page.evaluate(() => jrPutSettings({ at: 3 })); await page.evaluate(() => journalLoad()); await idle(page);
    step = 'CSV';
    const [file] = await Promise.all([page.waitForEvent('download'), page.click('#jr-full .jr-csv')]);
    const text = fs.readFileSync(await file.path(), 'utf8');
    out.csv = { name: file.suggestedFilename(), bom: text.charCodeAt(0) === 0xfeff, lines: text.split('\r\n').length - 2, total: (await sum(page)).total, xss: text.includes('<img src=x') };
    await page.keyboard.press('Escape');

    // ---- practice, and a replay ----------------------------------------------------------------------------------------------------------------
    step = 'practice';
    await page.evaluate(() => journalView({ source: 'practice' })); await idle(page);
    out.practice = { ...(await sum(page)), line: await page.evaluate(() => $('#tab-journal .jr-line').textContent), badge: await page.evaluate(() => !$('#tab-journal .jr-badge').hidden), range: await page.evaluate(() => $('#jr-range').value) };
    await shot(page, 'pc_practice');
    await page.click('#jr-open'); await page.waitForFunction(() => JR.data?.groups); await idle(page);
    out.badge = await page.evaluate(() => ['#tab-journal .jr-badge', '#jr-full .jr-badge'].map((q) => { const s = getComputedStyle($(q)); return [s.color, s.backgroundColor]; }));
    await page.keyboard.press('Escape');
    await page.evaluate(() => journalView({ source: 'practice', account: 'Practice (seen)' })); await idle(page);
    out.seen = { ...(await sum(page)), line: await page.evaluate(() => $('#tab-journal .jr-line').textContent) };
    await page.evaluate(() => jrClear()); await idle(page);
    await page.evaluate(() => journalDraw(JR.data.trades[0])); await inView(page);
    out.practiceChart = await drawn(page);
    step = 'in a replay';
    const t = await page.evaluate(() => { const x = JR.mark; replayStart(x.entry_ts + 5 * 60_000); return x; });
    await page.waitForFunction((at) => S.replay && !S.replay.busy && S.bars.length && S.bars.at(-1).t <= at + 5 * 60_000, t.entry_ts, { timeout: 20000 }); await inView(page);
    out.replay = await drawn(page);
    await shot(page, 'pc_replay');
    out.replayLater = await page.evaluate(() => { const later = { ...JR.data.trades[0], key: 'z', entry_ts: S.replay.at, exit_ts: S.replay.at + 60_000 }, was = JSON.stringify([JR.mark, chart.timeScale().getVisibleLogicalRange()]); journalDraw(later); return JSON.stringify([JR.mark, chart.timeScale().getVisibleLogicalRange()]) === was; });
    await page.evaluate(() => { replayExit(); journalMark(null); });
    await ctx.close();

    // ---- a tablet and a phone, by touch --------------------------------------------------------------------------------------------------------------
    for (const [name, w, h] of [['ipad', 1180, 820], ['phone', 390, 844]]) {
      step = name;
      const { ctx: c2, page: p } = await open(w, h, true), r = {};
      await count(p);
      await p.evaluate(() => { JR.view.live.range = 'all'; jrGo(); }); await idle(p);
      r.wide = [await wide(p)];
      await shot(p, `${name}_tab`);
      // a finger along the curve: the readout follows, nothing is picked
      const cv = await p.locator('#jr-curve').boundingBox();
      await p.touchscreen.tap(cv.x + cv.width / 2, cv.y + 40); r.tapCurve = (await sum(p)).chips;
      const rowAt = p.locator('#jr-list .jr-row').first();
      await rowAt.scrollIntoViewIfNeeded(); await rowAt.tap(); await p.waitForTimeout(700);
      r.rowOpens = await p.evaluate(() => (!$('#jr-dlg').hidden ? 'sheet' : JR.mark ? 'chart' : ''));
      if (r.rowOpens === 'sheet') { await p.waitForFunction(() => JR.sheet?.bars); await shot(p, `${name}_sheet_tab`); r.wide.push(await wide(p)); await p.tap('#jr-dlg .jr-x'); await p.waitForFunction(() => $('#jr-dlg').hidden); }
      await idle(p);
      await p.evaluate(() => journalMark(null));
      await p.locator('#jr-open').scrollIntoViewIfNeeded(); await p.tap('#jr-open'); await p.waitForFunction(() => JR.data?.groups); await idle(p);
      r.wide.push(await wide(p));
      await shot(p, `${name}_full`);
      if (name === 'phone') {
        await p.tap('#jr-full .jr-morebtn'); await p.waitForSelector('#ctx:not([hidden])'); await shot(p, 'phone_more');
        await p.locator('#ctx button', { hasText: 'Side' }).first().tap(); await p.waitForSelector('#jr-menu:not([hidden])'); await shot(p, 'phone_side');
        await p.locator('#jr-menu .jr-tick', { hasText: 'Short' }).locator('input').tap(); await idle(p);
        r.side = await sum(p); await p.touchscreen.tap(200, 700); await p.evaluate(() => { jrMenuClose(); jrClear(); }); await idle(p);
      }
      await p.tap('#jr-full [data-to="breaks"]'); await p.waitForTimeout(900); await shot(p, `${name}_breaks`);
      const g = await row(p, 'side:short');
      await p.locator('#jr-full [data-g="side:short"]').scrollIntoViewIfNeeded(); await p.tap('#jr-full [data-g="side:short"]'); await idle(p);
      r.group = { ...(await sum(p)), n0: g.n };
      await p.tap('#jr-full [data-to="trades"]'); await p.waitForTimeout(900); await shot(p, `${name}_trades`);
      const at = p.locator('#jr-f-trades [data-t]').nth(1);
      await at.tap(); await p.waitForFunction(() => JR.sheet?.bars); await p.waitForTimeout(200);
      r.sheet = await sheet(p); r.wide.push(await wide(p)); await shot(p, `${name}_sheet`);
      await p.tap('#jr-t-next'); await p.waitForFunction((id) => jrId(JR.sheet.t) !== id, r.sheet.id); await p.tap('#jr-t-prev'); await p.waitForFunction((id) => jrId(JR.sheet.t) === id, r.sheet.id);
      // every control a finger has to hit: 36 px high or more
      r.small = await p.evaluate(() => [...document.querySelectorAll('#jr-full button, #jr-full select, #jr-dlg button, #tab-journal button, #tab-journal select')].filter((b) => b.offsetWidth && b.getBoundingClientRect().height < 35.5).map((b) => `${b.className || b.id}: ${b.textContent.slice(0, 20)} ${Math.round(b.getBoundingClientRect().height)}`));
      await p.tap('#jr-t-show'); await p.waitForFunction(() => JR.mark && !$('#jr-mark').hidden); await inView(p);
      r.chart = { ...(await drawn(p)), side: await p.evaluate(() => journalOpen()) }; await shot(p, `${name}_chart`);
      r.wide.push(await wide(p));
      await p.tap('#jr-mark .jr-back'); await p.waitForFunction(() => JR.sheet && !$('#jr-dlg').hidden, null, { timeout: 15000 });
      r.back = await p.evaluate((id) => jrId(JR.sheet.t) === id && !$('#jr-full').hidden, r.sheet.id);
      out[name] = r;
      await c2.close();
    }

    // ---- a tablet upright: the drawn trade's row and the Toolkit's dashboard want the same place -------------------------------------------
    step = 'a tablet upright';
    {
      const { ctx: c4, page: p } = await open(1024, 1366, true);
      await p.waitForFunction(() => !$('#amt-dash').hidden, null, { timeout: 20000 }).catch(() => {});   // (off in a build without it)
      await p.evaluate(() => { const d = $('#amt-dash'); if (d.hidden) { d.hidden = false; d.style.cssText = 'left: 160px; top: 10px; width: 420px; height: 220px'; } });
      await p.locator('#jr-list .jr-row').first().tap(); await p.waitForFunction(() => JR.mark && !$('#jr-mark').hidden); await p.waitForTimeout(800);
      out.upright = await p.evaluate(() => { const d = $('#amt-dash').getBoundingClientRect(), m = $('#jr-mark').getBoundingClientRect(); return { dash: [d.width > 100, d.height > 50], over: m.top < d.bottom && m.bottom > d.top && m.left < d.right && m.right > d.left,
        hit: [...document.querySelectorAll('#jr-mark button')].map((b) => { const r = b.getBoundingClientRect(); return b.contains(document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2)); }) }; });
      await shot(p, 'ipad_upright_chart');
      await p.tap('#jr-mark button:last-child'); out.upright.off = await p.evaluate(() => !JR.mark);
      await c4.close();
    }

    // ---- a layout of two charts, last: the workspace it is saved in is every device's -------------------------------------------------------
    step = 'a layout of two charts';
    const { ctx: c3, page: two } = await open(1400, 800, false);
    await two.evaluate(() => { localStorage.setItem('layout', '2'); });
    await two.reload();
    await two.waitForFunction(() => document.querySelectorAll('#grid iframe').length === 2, null, { timeout: 30000 });
    const cells = () => [0, 1].map((i) => two.frames().find((f) => f.url().includes(`cell=${i}`))).filter(Boolean);
    for (const f of cells()) await f.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && S.loadedSym === S.symbol, null, { timeout: 30000 });
    await tab(two);
    await two.evaluate(() => { const t = JR.data.trades.find((x) => x.lv.state === 'touch'); journalDraw(t); });
    await two.waitForTimeout(900);
    out.layout = { marks: await Promise.all(cells().map((f) => f.evaluate(() => JR.mark && { back: !$('#jr-mark .jr-back').hidden, row: !$('#jr-mark').hidden }))), page: await two.evaluate(() => JR.mark) };
    const active = cells()[out.layout.marks.findIndex(Boolean)];
    if (active) await inView(active);
    out.layout.drawn = active ? await drawn(active) : null;
    await shot(two, 'pc_layout');
    await c3.close();
  } catch (e) { out.error = `${step}: ${e.stack || e.message}`; } finally { await browser.close(); }
  console.log(JSON.stringify(out));
})().catch((e) => { console.error(e); process.exit(1); });
