// Jigsaw's trades in Chrome through Playwright, for test_jigsaw_page.py: the page of a server (port) with a folder of logs,
// walked as a trader would, on a phone and an iPad by touch and on a PC. The walk writes lines into the newest log as Jigsaw
// does. Logs one JSON line: what each step saw ({ skip } when Playwright or its Chrome isn't there); pictures go to shots.
//     node jigsaw_page.js <port> <shots> <what the test put in, JSON>
'use strict';
const fs = require('fs'), path = require('path');
const [port, OUT, PUT] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const HOST = `http://127.0.0.1:${port}/`, BASE = `${HOST}?symbol=ES`, put = JSON.parse(PUT || '{}'), out = { errors: [] };

const api = async (method, url, body) => (await fetch(HOST + url, { method, headers: { 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) })).json();
const parts = (ms) => Object.fromEntries(new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Chicago', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23' })
  .formatToParts(ms).map((x) => [x.type, x.value]));
const today = () => { const p = parts(Date.now()); return `${p.year}-${p.month}-${p.day}`; };
const clock = () => { const p = parts(Date.now()); return `${p.hour}:${p.minute}:${p.second}`; };
const newest = () => path.join(put.folder, `Ex ${today().replaceAll('-', '_')}.csv`);
const write = (lines, file = newest()) => fs.appendFileSync(file, lines.map((x) => `${x}\r\n`).join(''));
const order = (o) => [`${today()} ${clock()}`, 'Order Status', o.id, o.acct || 'LIVE-1@Broker', o.sym || put.mes, '', '', '', '', o.side, o.status || 'Filled', o.qty, o.qty, 'Limit', '', '', put.last.toFixed(2), 'DAY'].join(';');

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  let step = 'start', page = null, phone = null;
  // a step of the walk: one that fails is named (with a picture), and the walk goes on
  out.failed = [];
  const part = async (name, f) => {
    step = name;
    try { await f(); } catch (e) {
      out.failed.push(`${name}: ${e.stack.split('\n').slice(0, 5).join(' | ')}`);
      for (const p of [page, phone]) { if (p) { await p.screenshot({ path: `${OUT}/failed_${name.replace(/\W+/g, '_')}_${p === page ? 'pc' : 'phone'}.png` }).catch(() => {}); await p.evaluate(() => { if (!$('#cn-dlg').hidden) cnClose(); $('#ask-dlg').hidden = true; }).catch(() => {}); } }
    }
  };
  try {
    const ready = (p) => p.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && !!localStorage.getItem('wsId') && localStorage.getItem('wsOpened') === window.__opened, null, { timeout: 60000 });
    async function open(w, h, touch) {
      const ctx = await browser.newContext({ viewport: { width: w, height: h }, hasTouch: touch, isMobile: w < 760, serviceWorkers: 'block', timezoneId: 'America/Chicago' });
      await ctx.addInitScript(() => { window.__opened = localStorage.getItem('wsOpened'); });
      ctx.setDefaultTimeout(20000);
      const page = await ctx.newPage();
      page.on('pageerror', (e) => out.errors.push(`${w}: ${step}: ${e.message}`));
      page.on('console', (m) => { if (m.type() === 'error' && !/Failed to load resource/.test(m.text())) out.errors.push(`${w}: ${step}: ${m.text()}`); });
      await page.goto(BASE);
      await ready(page);
      return page;
    }
    const shot = async (p, name, sel) => { await p.waitForTimeout(250); await (sel ? p.locator(sel) : p).screenshot({ path: `${OUT}/jigsaw_${name}.png` }); };
    const toJournal = async (p) => { await p.evaluate(() => { document.querySelector('.tabs button[data-tab="journal"]').click(); }); await p.waitForFunction(() => JR.data && !document.querySelector('#tab-journal').classList.contains('wait'), null, { timeout: 20000 }); await p.waitForTimeout(400); };
    const line = (p) => p.evaluate(() => { const e = document.querySelector('#tab-journal .jg-line'); return e && { text: e.firstChild.textContent, button: e.lastChild.textContent, calm: e.classList.contains('calm'), after: e.previousElementSibling.className }; });
    const foot = (p) => p.evaluate(() => document.querySelector('#tab-journal .jr-note').textContent);
    const CARD = '#cn-list .cn-card[data-id="jigsaw"]';
    const card = (p) => p.evaluate((sel) => {
      const c = document.querySelector(sel), t = (e) => e.textContent.replace(/\s+/g, ' ').trim(), body = document.querySelector('#cn-list');
      if (!c) return null;
      const r = c.getBoundingClientRect(), b = body.getBoundingClientRect();
      const over = (e) => (e && e.clientWidth ? e.scrollWidth - e.clientWidth : 0);
      return { status: t(c.querySelector('.cn-status')), dot: c.querySelector('.cn-dot').className.replace('cn-dot ', ''), on: c.querySelector('.cn-hd .cn-on input').checked,
        accounts: [...c.querySelectorAll('.jg-acct')].map((a) => ({ name: t(a.querySelector('b')), on: a.querySelector('input').checked, lines: [...a.children].slice(1).map(t), n: t(a.querySelector('.jg-n')), tags: [...a.querySelectorAll('.jg-tag')].map(t) })),
        problems: [...c.querySelectorAll('.jg-prob')].map(t), good: [...c.querySelectorAll('.jg-good')].map(t), use: c.querySelector('.jg-use') && { text: t(c.querySelector('.jg-use span')), off: c.querySelector('.jg-use button').disabled },
        settings: c.querySelector('.jg-set')?.open, days: c.querySelectorAll('.jg-days > span').length, none: c.querySelectorAll('.jg-days i.none').length, costs: [...c.querySelectorAll('.jg-costs label')].map((l) => [t(l.querySelector('span')), l.querySelector('input').value, l.querySelector('input').className]),
        links: [...c.querySelectorAll('.jg-link')].map((l) => [t(l.querySelector('span')), l.querySelector('select').value]), msg: t(c.querySelector('.cn-msg')), focus: document.activeElement?.dataset?.k ?? null,
        whole: r.top >= b.top - 1 && r.bottom <= b.bottom + 1, h: Math.round(r.height), room: Math.round(b.height), top: Math.round(r.top - b.top), wide: [document.documentElement.scrollWidth - innerWidth, over(body), over(c), ...[...c.querySelectorAll('.jg *')].map((e) => (e.getBoundingClientRect().right > r.right + 1 ? 1 : 0))].filter((x) => x > 0) };
    }, CARD);
    const small = (p) => p.evaluate((sel) => [...document.querySelectorAll(`${sel} .jg button, ${sel} .jg select, ${sel} .jg input:not([type=checkbox]), ${sel} .jg-acct > label, ${sel} .cn-on`)].filter((e) => e.offsetHeight && e.offsetHeight < (e.matches('.jg-acct > label') ? 40 : 36)).map((e) => `${e.tagName} ${e.textContent} ${e.offsetHeight}`), CARD);
    const cardIn = async (p) => { await p.waitForSelector(`${CARD} .jg-acct`); await p.waitForTimeout(200); };
    const shut = (p) => p.click('#cn-close');
    const until = (p, f, arg, ms = 20000) => p.waitForFunction(f, arg, { timeout: ms, polling: 100 });
    const saved = async (p, act) => { const [r] = await Promise.all([p.waitForResponse((x) => x.url().includes('/api/jigsaw') && x.request().method() === 'PUT'), act()]); await p.waitForTimeout(150); return r.status(); };
    // what "Your fills" draws on the chart, taken down
    const drawn = (p) => p.evaluate(() => {
      const texts = [], ctx = new Proxy({}, { get: (t, k) => (k in t ? t[k] : k === 'measureText' ? () => ({ width: 80 }) : (...a) => { if (k === 'fillText') texts.push(a[0]); }), set: (t, k, v) => { t[k] = v; return true; } });
      drawFills(ctx);
      return texts;
    });
    const at = (p, day, hm) => p.evaluate(([d, t]) => { const ms = Date.parse(`${d}T${t}:00Z`), off = new Date(new Date(ms).toLocaleString('en-US', { timeZone: 'America/Chicago' })) - new Date(new Date(ms).toLocaleString('en-US', { timeZone: 'UTC' })); goToTime(ms - off); }, [day, hm]);

    // ---- no logs where they are looked for: the card from Data's + (a server of its own) --------------------------------------------------
    if (put.draft) {
      await part('draft', async () => {
        phone = await open(390, 844, true);
        await toJournal(phone);
        // with the simulator nothing is read: Add says so and is off
        await phone.route('**/api/jigsaw', async (r) => { const x = await r.fetch(); await r.fulfill({ response: x, json: { ...await x.json(), text: 'Simulator running', where: '' } }); });
        await phone.evaluate(() => cnOpen());
        await phone.tap('#cn-list .cn-sec[data-group="Data"] .cn-add');
        await phone.locator('#ctx button', { hasText: 'Jigsaw daytradr' }).tap();
        await phone.waitForSelector(`${CARD}.draft input[data-k=folder]`);
        const sim = { off: await phone.locator(`${CARD} button.primary`).isDisabled(), msg: await phone.textContent(`${CARD} .cn-msg`) };
        await phone.unroute('**/api/jigsaw'); await shut(phone);
        out.draft = { sim, line: await line(phone), foot: await foot(phone), listed: (await api('GET', 'api/connections')).connections.find((c) => c.id === 'jigsaw')?.shown };
        await phone.evaluate(() => cnOpen());
        await phone.tap('#cn-list .cn-sec[data-group="Data"] .cn-add');
        await phone.locator('#ctx button', { hasText: 'Jigsaw daytradr' }).tap();
        await phone.waitForSelector(`${CARD}.draft input[data-k=folder]`);
        await shot(phone, 'draft_phone');
        const msg = () => phone.textContent(`${CARD} .cn-msg`);
        await phone.fill(`${CARD} input[data-k=folder]`, '..\\Elsewhere'); await phone.keyboard.press('Enter'); await phone.waitForTimeout(700);
        out.draft.outside = await msg();
        await phone.fill(`${CARD} input[data-k=folder]`, 'Nothing here'); await phone.keyboard.press('Enter'); await phone.waitForTimeout(700);
        out.draft.none = await msg(); out.draft.small = await small(phone); out.draft.wide = await phone.evaluate(() => document.documentElement.scrollWidth - innerWidth);
        await shot(phone, 'draft_none_phone');
        await phone.fill(`${CARD} input[data-k=folder]`, put.other); await phone.tap(`${CARD} button.primary`);
        await phone.waitForSelector(`${CARD}:not(.draft) .jg-acct`);
        out.draft.card = await card(phone);
      });
      await browser.close();
      console.log(JSON.stringify(out));
      return;
    }

    // ---- the first run: nothing counts yet ------------------------------------------------------------------------------------------
    const asked = async (ok, what, ms = 90000) => {   // until the server's own answer is so
      for (const end = Date.now() + ms; ;) {
        if (ok(await api('GET', 'api/jigsaw'))) return;
        if (Date.now() > end) throw new Error(`waited for: ${what}`);
        await new Promise((r) => setTimeout(r, 500));
      }
    };
    await asked((d) => d.files === put.traded.length - 1 && !d.reading, 'the logs read');
    await new Promise((r) => setTimeout(r, 1500));

    await part('first, phone', async () => {
      phone = await open(390, 844, true);
      await toJournal(phone);
      out.firstPhone = { line: await line(phone), wide: await phone.evaluate(() => document.documentElement.scrollWidth - innerWidth) };
      await shot(phone, 'first_journal_phone');
      await phone.tap('#tab-journal .jg-line button');
      await cardIn(phone);
      out.firstPhone.card = await card(phone); out.firstPhone.small = await small(phone);
      await shot(phone, 'first_card_phone');
      await shut(phone);
    });

    await part('first, PC', async () => {
      page = await open(2000, 1590, false);
      await page.evaluate(() => { S.st.fills = true; fillsSchedule(0); });
      await toJournal(page);
      out.first = { line: await line(page), total: await page.evaluate(() => JR.data.total), foot: await foot(page), fills: await page.evaluate(() => S.fills.map((f) => f.account)) };
      await shot(page, 'first_journal_pc');
      const front = () => page.evaluate((s) => { const r = document.querySelector(s).getBoundingClientRect(); return !!document.elementFromPoint(r.left + r.width / 2, r.top + 40)?.closest(s); }, CARD);
      await page.evaluate(() => { jrFullOpen(); }); await page.waitForTimeout(600);
      await page.click('#jr-full .jg-line button'); await cardIn(page);
      out.first.fullFront = await front();
      await shot(page, 'first_card_full_pc');
      await page.keyboard.press('Escape');
      out.first.fullStays = await page.evaluate(() => [$('#cn-dlg').hidden, $('#jr-full').hidden]);
      await page.evaluate(() => { jrFullClose(); });
      await page.click('#tab-journal .jg-line button');
      await cardIn(page);
      out.first.front = await front();
      out.first.card = await card(page);
      await shot(page, 'first_card_pc');
      const tick = (name) => page.locator(`${CARD} .jg-acct`, { hasText: name }).locator('input');
      await tick('LIVE-1@Broker').click();
      out.first.none = (await card(page)).use;
      await tick('LIVE-1@Broker').click();
      out.first.status = await saved(page, () => page.locator(`${CARD} .jg-use button`).click());
      await page.waitForFunction((s) => !document.querySelector(`${s} .jg-use`), CARD);
      out.chosen = await card(page);
      await shot(page, 'card_pc');
      await shut(page);
      await until(page, () => JR.data?.jigsaw && !JR.data.jigsaw.line && JR.data.total > 10);
      await page.waitForTimeout(500);
      out.after = { line: await line(page), total: await page.evaluate(() => JR.data.total), foot: await foot(page), accounts: await page.evaluate(() => JR.data.accounts.map((a) => a.name)) };
    });

    await part('full view', async () => {
      const look = (p) => p.evaluate(() => ({ accounts: [...new Set(JR.data.trades.map((t) => t.account))].sort(), text: document.querySelector('#jr-full .jr-body').textContent.includes('LIVE-1@Broker'), wide: document.documentElement.scrollWidth - innerWidth }));
      await page.evaluate(() => { jrFullOpen(); }); await page.waitForTimeout(900);
      await shot(page, 'full_pc');
      await page.evaluate(() => { jrFullOpen('trades'); }); await page.waitForTimeout(500);
      out.full = await look(page);
      await shot(page, 'full_trades_pc');
      await page.evaluate(() => { jrSheetOpen(JR.data.trades.find((t) => t.symbol === 'MES' && t.account === 'LIVE-1@Broker')); }); await page.waitForTimeout(1500);
      out.sheet = await page.evaluate(() => ({ picture: $('#jr-t-nopic').hidden && $('#jr-t-pic').offsetHeight > 0, show: $('#jr-t-show').textContent, note: $('#jr-t-note').disabled }));
      await shot(page, 'sheet_pc', '#jr-dlg .sheet');
      await page.evaluate(() => { jrSheetClose(); }); await page.waitForTimeout(200);
      await page.evaluate(() => { jrFullClose(); });
      await toJournal(phone);
      await phone.evaluate(() => { jrFullOpen(); }); await phone.waitForTimeout(900);
      out.fullPhone = await look(phone);
      await shot(phone, 'full_phone');
      await phone.evaluate(() => { jrFullClose(); });
    });

    // ---- the chart: a micro's fills on ES -----------------------------------------------------------------------------------------------
    await part('chart', async () => {
      await until(page, () => S.fills.some((f) => f.account === 'LIVE-1@Broker'));
      const day = put.traded.at(-3);
      await page.evaluate(() => { setSpec('5m'); }); await page.waitForTimeout(900); await ready(page);
      await at(page, day, '10:30'); await page.waitForTimeout(600);
      out.chart = { syms: await page.evaluate(() => fillSyms()), texts: await drawn(page), off: await page.evaluate(() => S.fills.filter((f) => f.off).map((f) => f.contract)) };
      await shot(page, 'chart_pc');
      await page.click('#st-btn');
      await page.click('#st-list .st-row[data-id="fills"] .st-name');
      out.chart.note = await page.evaluate(() => { const e = document.querySelector('.jg-off'); return { text: e.textContent, seen: e.offsetHeight > 0, tick: document.querySelector('#fills-micros').checked }; });
      await shot(page, 'studies_pc');
      await page.click('#fills-micros'); await until(page, () => !S.fills.some((f) => f.symbol === 'MES'));
      out.chart.without = await drawn(page);
      await page.click('#fills-micros'); await until(page, () => S.fills.some((f) => f.symbol === 'MES'));
      await page.keyboard.press('Escape');
    });

    await part('show on chart', async () => {
      await toJournal(page);
      out.show = await page.evaluate(async () => { const t = JR.data.trades.find((x) => x.symbol === 'MES' && x.account === 'LIVE-1@Broker'); journalDraw(t); await new Promise((r) => setTimeout(r, 1200));
        const i = barIndexTo(S.bars, t.entry_ts), v = chart.timeScale().getVisibleLogicalRange(); return { symbol: S.symbol, seen: i >= v.from && i <= v.to, mark: !!jrMarkOn(), mae: t.mae }; });
      await shot(page, 'show_pc');
      await page.evaluate(() => { journalMark(null); });
    });

    // ---- a new line while the chart is open ------------------------------------------------------------------------------------------------
    await part('live', async () => {
      const old = await page.evaluate(() => S.fills.length), t0 = Date.now();
      if (!fs.existsSync(newest())) { write([order({ id: 'w0', side: 'Buy', qty: 1, status: 'Working' }).replace(/;1;1;Limit/, ';1;0;Limit')]); await page.waitForTimeout(33_000); }
      const t1 = Date.now();
      write([order({ id: 'live1', side: 'Buy', qty: 5 })]);
      await until(page, (n) => S.fills.length > n, old, 60000);
      out.live = { ms: Date.now() - t1, waited: t1 - t0, fill: await page.evaluate(() => { const f = S.fills.at(-1); return [f.symbol, f.qty, f.side, f.account]; }) };
      write([order({ id: 'live2', side: 'Sell', qty: 5 })]);
    });

    // ---- problems, questions and a name that looks like HTML --------------------------------------------------------------------------------
    await part('problems', async () => {
      write([order({ id: 'b1', side: 'Bought', qty: 1 }), order({ id: 'b2', side: 'Bought', qty: 1 }), order({ id: 'b3', side: 'Buy', qty: 1, sym: put.mes.replace('MES', 'EP') }),
        `${today()} ${clock()};Position Status;;LIVE-1@Broker;${put.mes};Long;;;2;;;;;${put.last.toFixed(2)}`,
        order({ id: 'x1', side: 'Buy', qty: 1, acct: put.xss }), order({ id: 'x2', side: 'Sell', qty: 1, acct: put.xss })]);
      await page.waitForTimeout(6000);
      write([order({ id: 'live3', side: 'Sell', qty: 2 })]);
      write(put.twin, path.join(put.folder, put.twinFile));   // an older file grows: read from there on
      await asked((d) => d.accounts.length === 5 && d.fixed.n > 0 && !d.reading, 'all of it read');
      await page.waitForTimeout(700);
      out.problem = { line: await line(page) };
      await page.evaluate(() => { jigsawOpen(); }); await cardIn(page);
      out.problem.card = await card(page); out.problem.xss = await page.evaluate((s) => [window.__xss ?? null, document.querySelectorAll(`${s} img`).length], CARD);
      await shot(page, 'problems_pc');
      const probs = page.locator(`${CARD} .jg-prob`);
      await probs.filter({ hasText: 'not understood' }).locator('button').click();
      await probs.filter({ hasText: 'put right' }).locator('button').click();
      out.problem.lists = await page.evaluate((s) => [...document.querySelectorAll(`${s} .jg-list`)].map((l) => [...l.querySelectorAll('div')].map((x) => x.textContent)), CARD);
      await shot(page, 'problems_shown_pc', CARD);
      const scrolled = () => page.evaluate((s) => { const e = document.querySelector(`${s} .jg-list`); return e.scrollTop; }, CARD);
      await page.evaluate((s) => { const e = document.querySelector(`${s} .jg-list`); e.style.maxHeight = '40px'; e.scrollTop = 30; }, CARD);
      await page.addStyleTag({ content: '.jg-list { max-height: 40px !important; }' });
      write([order({ id: 'live4', side: 'Buy', qty: 1 }), order({ id: 'live5', side: 'Sell', qty: 1 })]);
      const was = await page.evaluate((s) => { const c = document.querySelector(`${s} .jg-list`); c.dataset.old = '1'; return c.scrollTop; }, CARD);
      await until(page, (s) => !document.querySelector(`${s} .jg-list`).dataset.old, CARD, 30000);
      out.problem.scroll = [was, await scrolled()];
      await page.evaluate(() => { document.head.lastElementChild.remove(); });
      await saved(page, () => page.locator(`${CARD} .jg-list button`, { hasText: 'Seen' }).click());
      out.problem.seen = (await card(page)).problems;
      await saved(page, () => page.locator(`${CARD} .jg-prob select`).selectOption('ES'));
      await saved(page, () => page.locator(`${CARD} .jg-acct`, { hasText: '_img' }).locator('button', { hasText: 'Leave out' }).click());
      await saved(page, () => page.locator(`${CARD} .jg-acct`, { hasText: 'Copy-9@Broker' }).locator('button', { hasText: 'Count it' }).click());
      await shot(page, 'question_pc', CARD);
      await shut(page);
      await until(page, () => /counted twice/.test(document.querySelector('#tab-journal .jg-line')?.textContent || ''));
      out.twice = await line(page);
      await shot(page, 'twice_journal_pc');
      await page.click('#tab-journal .jg-line button'); await cardIn(page);
      out.question = (await card(page)).accounts.find((a) => a.name === 'Copy-9@Broker');
      await saved(page, () => page.locator(`${CARD} .jg-acct`, { hasText: 'Copy-9@Broker' }).locator('button', { hasText: 'One account' }).click());
      out.linked = (await card(page)).accounts.find((a) => a.name === 'Copy-9@Broker');
    });

    // ---- the settings ---------------------------------------------------------------------------------------------------------------------------
    await part('settings', async () => {
      await page.click(`${CARD} .jg-set > summary`);
      out.settings = await card(page);
      await page.hover(`${CARD} .jg-days > span:last-child`);
      out.settings.read = await page.textContent(`${CARD} .jg-read`);
      await shot(page, 'settings_pc', CARD);
      await page.fill(`${CARD} .jg-costs label:has-text("MES") input`, '2,5');
      out.costSaved = await saved(page, () => page.keyboard.press('Enter'));
      const c2 = await card(page); out.cost = { costs: c2.costs, msg: c2.msg, focus: c2.focus, open: c2.settings };
      await page.fill(`${CARD} .jg-costs label:has-text("MES") input`, 'x'); await page.keyboard.press('Enter'); await page.waitForTimeout(100);
      out.costBad = (await card(page)).msg;
      await page.fill(`${CARD} .jg-costs label:has-text("MES") input`, ''); await saved(page, () => page.keyboard.press('Enter'));
      out.costBack = (await card(page)).costs;
      // Escape closes Connections and saves nothing of a field half typed; closed another way, it is saved and said
      const mes = `${CARD} .jg-costs label:has-text("MES") input`, cost = async () => (await api('GET', 'api/jigsaw')).symbols.find((x) => x.symbol === 'MES').cost, toastText = () => page.evaluate(() => $('#toast').textContent);
      out.esc = [await cost()];
      await page.fill(mes, '9.9'); await page.keyboard.press('Escape'); await page.waitForTimeout(500);
      out.esc.push(await cost(), await page.evaluate(() => $('#cn-dlg').hidden));
      await page.evaluate(() => { jigsawOpen(); }); await cardIn(page); await page.click(`${CARD} .jg-set > summary`);
      out.esc.push(await page.inputValue(mes));
      await page.fill(mes, '3'); await saved(page, () => shut(page)); await page.waitForTimeout(300);
      out.esc.push(await cost(), await toastText());
      await page.evaluate(() => { jigsawOpen(); }); await cardIn(page); await page.click(`${CARD} .jg-set > summary`);
      await page.fill(mes, ''); await saved(page, () => page.keyboard.press('Enter'));
      await page.fill(`${CARD} input[data-k=folder]`, '..\\Elsewhere'); await page.keyboard.press('Enter'); await page.waitForTimeout(400);
      const c3 = await card(page); out.folderBad = { msg: c3.msg, value: await page.inputValue(`${CARD} input[data-k=folder]`) };
      await page.fill(`${CARD} input[data-k=folder]`, 'Jigsaw Trading\\TradeLogs'); await saved(page, () => page.keyboard.press('Tab')).catch(() => null);
      // a field being used is not drawn again under the hand
      await page.fill(`${CARD} input[data-k=folder]`, 'Jigsaw Trading\\Trade'); await page.waitForTimeout(6000);
      out.typing = await page.inputValue(`${CARD} input[data-k=folder]`);
      await page.fill(`${CARD} input[data-k=folder]`, 'Jigsaw Trading\\TradeLogs');
      await page.click(`${CARD} button[data-k=reread]`);
      out.ask = await page.evaluate(() => [$('#ask-title').textContent, $('#ask-msg').textContent, $('#ask-ok')?.textContent]);
        await shot(page, 'reread_pc');
      await page.click('#ask-cancel');
    });

    await part('other accounts', async () => {
      await api('PUT', 'api/journal/settings', { accounts: { live: ['Sim101'] } });
      await page.evaluate(() => { local.set('fillAcct', 'Sim101'); fillsSchedule(0); });
      await page.waitForTimeout(6000);
      const c4 = await card(page);
      out.left = { live: c4.accounts.find((a) => a.name === 'LIVE-1@Broker').lines, only: await page.evaluate((s) => document.querySelector(`${s} .jg-only`)?.textContent ?? null, CARD) };
      await shot(page, 'left_out_pc', CARD);
      await saved(page, () => page.locator(`${CARD} .jg-acct`, { hasText: 'LIVE-1@Broker' }).locator('button', { hasText: 'Add' }).click());
      await page.click(`${CARD} .jg-only button`);
      const c5 = await card(page);
      out.added = { live: c5.accounts.find((a) => a.name === 'LIVE-1@Broker').lines, only: await page.evaluate((s) => document.querySelector(`${s} .jg-only`)?.textContent ?? null, CARD), acct: await page.evaluate(() => fillAcct()) };
      await api('PUT', 'api/journal/settings', { accounts: { live: null } });
    });

    await part('off and on', async () => {
      out.switch = [await saved(page, () => page.click(`${CARD} .cn-on input`)), (await card(page)).status];
      await shut(page); await until(page, () => !/Jigsaw/.test(document.querySelector('#tab-journal .jr-note').textContent)); await page.waitForTimeout(300);
      out.switch.push(await page.evaluate(() => S.fills.some((f) => f.account === 'LIVE-1@Broker')), await line(page), await foot(page));
      await page.evaluate(() => { jigsawOpen(); }); await cardIn(page);
      await saved(page, () => page.click(`${CARD} .cn-on input`));
      await shut(page);

      // ---- the phone and the iPad on another day -------------------------------------------------------------------------------------------------
      for (const [name, w, h] of [['phone', 390, 844], ['ipad', 1024, 1366]]) {
        step = name;
        const p = await open(w, h, true);
        if (name === 'phone') phone = p;
        await p.evaluate(() => { jigsawOpen(); }); await cardIn(p);
        const got = { card: await card(p), small: await small(p) };
        await shot(p, `card_${name}`);
        await p.tap(`${CARD} .jg-set > summary`); await p.waitForTimeout(200);
        got.open = await card(p); got.smallOpen = await small(p);
        await p.evaluate((s) => { document.querySelector(`${s} .jg-set`).scrollIntoView({ block: 'start' }); }, CARD);
        await shot(p, `settings_${name}`);
        await shut(p);
        await toJournal(p); await shot(p, `journal_${name}`);
        out[name] = got;
      }
    });

    // ---- what other logs would say (the server's answers with it put in): a PC's clock an hour off, days without a file, a long name ------------------
    const LONG = 'APEX-1234567-890 Performance Account Number Two@Rithmic Paper Trading Chicago', sent = [];
    out.said = { sent };
    for (const [name, p] of [['pc', page], ['phone', phone]]) {
      await part(`said, ${name}`, async () => {
        await p.unroute('**/api/jigsaw**'); await p.route('**/api/jigsaw**', async (r) => {
          const q = r.request(), u = new URL(q.url());
          if (q.method() !== 'GET') sent.push(`${name} ${q.method()} ${u.pathname}${u.search} ${q.postData() || ''}`.trim());
          const d = await api('GET', 'api/jigsaw');
          d.checks = [{ ok: false, text: "Only 11 of the last 50 fills lie inside the chart's prices at their minute. They fit 1 hour earlier: the PC's clock set below is not the right one.", short: 'Its trades look 1 hour off', hours: -1, zones: ['America/New_York'] }];
          d.gone = ['2026-01-05', '2026-01-06'];
          Object.assign(d.accounts.find((a) => a.name === 'SIM-1'), { name: LONG, sim: true });
          Object.assign(d.accounts.find((a) => a.name === 'LIVE-1@Broker'), { blank: ['2026-01-05', '2026-01-07'], worked: [1200, '2026-01-09'] });
          d.accounts.push({ name: 'OLD-7', sim: false, take: null, same: null, linked: null, fills: 0, first: null, last: null, day: null, journal: true, ask: null, blank: ['2024-07-16', '2025-06-16'], worked: null });
          await r.fulfill({ json: d });
        });
        await p.bringToFront(); await p.evaluate(() => { jigsawOpen(); }); await cardIn(p);
        const seen = out.said[name] = await p.evaluate(([s, long]) => {
          const c = document.querySelector(s), box = (e) => { const r = e?.getBoundingClientRect(); return r ? [r.left, r.top, r.right, r.bottom].map(Math.round) : null; }, row = [...c.querySelectorAll('.jg-acct')].find((a) => a.querySelector('b').textContent === long);
          const zone = c.querySelector('button[data-k^="zone:"]'), prob = zone?.closest('.jg-prob');
          return { zone: zone?.textContent, text: box(prob?.firstChild), button: box(zone), prob: box(prob), row: box(row), name: box(row.querySelector('b')), tag: box(row.querySelector('.jg-tag')), n: box(row.querySelector('.jg-n')), tick: box(row.querySelector('input')) };
        }, [CARD, LONG]);
        seen.card = await card(p);
        await shot(p, `clock_and_long_name_${name}`);
        await saved(p, () => p.locator(`${CARD} button[data-k^="zone:"]`).click());
        await p.click(`${CARD} .jg-set > summary`);
        seen.gone = await p.evaluate((s) => document.querySelector(`${s} button[data-k=gone]`).parentElement.firstChild.textContent, CARD);
        await p.locator(`${CARD} button[data-k=gone]`).click();
        seen.ask = await p.evaluate(() => [$('#ask-title').textContent, $('#ask-msg').textContent, $('#ask-ok').textContent]);
        await shot(p, `take_out_${name}`);
        await p.click('#ask-ok'); await until(p, (s) => document.querySelector(`${s} .cn-msg`).textContent === 'Reading them again', CARD);
        await shut(p);
      });
      await p.unroute('**/api/jigsaw**');
    }

    // ---- the log taken away ------------------------------------------------------------------------------------------------------------------------
    await part('taken away', async () => {
      await page.bringToFront(); await toJournal(page);
      out.unread = { before: await line(page) };
      fs.renameSync(put.folder, `${put.folder}-gone`);
      await until(page, () => /can't be read/.test(document.querySelector('#tab-journal .jg-line')?.textContent || ''), null, 200000);
      out.unread.line = await line(page); out.unread.total = await page.evaluate(() => JR.data.total);
      await shot(page, 'unread_journal_pc');
      await shot(phone, 'unread_journal_phone');
      await page.click('#tab-journal .jg-line button'); await cardIn(page);
      out.unread.card = await card(page);
      await shot(page, 'unread_card_pc');
      fs.renameSync(`${put.folder}-gone`, put.folder);
      await shut(page);
      await until(page, () => !document.querySelector('#tab-journal .jg-line'), null, 90000);
      out.unread.back = await line(page);
    });
  } catch (e) { out.error = `${step}: ${e.stack.split('\n').slice(0, 4).join(' | ')}`; }
  await browser.close();
  console.log(JSON.stringify(out));
})();
