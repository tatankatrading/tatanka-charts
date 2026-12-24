// Order flow alerts in Chrome through Playwright, for test_flow_alerts_page.py: the page of a sim server (port) holding ES
// trades of the session before this one (test_footprint_page.py's six bars: a buy stack at 09:00, a sell stack at 09:20), walked
// as a trader would at 1400 x 800 or at 390 x 844 by touch (a phone). From the Footprint panel's Add alert…: the form with the
// chart's own rules; every condition's form fits; Try it finds the two bars and marks them (read back from the screen's
// pixels), its pill over nothing; Create, the list's words, Edit and Save with nothing changed; an alert that comes in while the
// page is open gets its tag, its words on a hover or a tap, the switch hides it; the zone an alert watches is a band; a real big
// trade alert fires on the sim's own trades; an index offers none of it; and the page with flowalerts.js blocked works.
// Screenshots into <shots>. Logs one JSON line ({ skip } when Playwright or its Chrome isn't there).
//     node flow_alerts_page.js <port> <shots dir> <data JSON: { t: [bar open times A..F], p0 }> <desktop|phone>
'use strict';
const [port, shots, dataJson, name] = process.argv.slice(2);
const DATA = JSON.parse(dataJson), phone = name === 'phone', vp = phone ? { width: 390, height: 844 } : { width: 1400, height: 800 };
let chromium;
try { ({ chromium } = require('playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const BASE = `http://127.0.0.1:${port}/?symbol=ES`;
const out = { errors: [] };

async function open(browser, block) {
  const ctx = await browser.newContext({ viewport: vp, deviceScaleFactor: 2, serviceWorkers: 'block', timezoneId: 'America/Chicago', isMobile: phone, hasTouch: phone });
  await ctx.addInitScript(() => {
    if (sessionStorage.getItem('seeded')) return;
    sessionStorage.setItem('seeded', '1');
    localStorage.setItem('sym', 'ES');
    localStorage.setItem('spec', '5m');
    localStorage.setItem('fpSet', JSON.stringify({ rows: '1', ratio: 250, poc: false }));
  });
  if (block) await ctx.route('**/flowalerts.js*', (r) => r.abort());
  const page = await ctx.newPage();
  page.on('pageerror', (e) => out.errors.push(`${block ? 'blocked: ' : ''}${e.message}`));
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
  await page.goto(BASE);
  await load();
  return { ctx, page, load };
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    // ---- the page without the file: the chart, the socket, a price alert; nothing of order flow offered ----
    const b = await open(browser, true);
    out.blocked = await b.page.evaluate(() => { openAlertDialog({ price: S.lastBar.c }); const f = [...$('#al-src').options].some((o) => o.value.startsWith('f:')); closeAlertDialog();
      return { bars: S.bars.length, live: S.ws?.readyState, offered: f, on: flowOn(), adds: document.querySelectorAll('.flow-add').length }; });
    await b.ctx.close();

    const { ctx, page, load } = await open(browser, false);
    const shot = (file) => page.screenshot({ path: `${shots}/${name}_${file}.png` });
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    const press = (sel) => (phone ? page.tap(sel) : page.click(sel));
    const toastOff = () => page.evaluate(() => $('#toast').classList.remove('show'));
    await page.evaluate(() => {
      for (const k of ['amt', 'ifthen', 'lines', 'gap', 'hema', 'lf']) if (S.st[k]) { S.st[k] = false; studiesChanged(k); }
      S.st.fp = 'bidask';
      studiesChanged('fp');
    });
    const view = async (sp) => {   // the bars A..F in view, sp px a bar
      if (!phone) await page.mouse.move(vp.width - 2, 2);
      await page.evaluate(([t, sp]) => {
        const i = S.bars.findIndex((b) => b.t === t), ts = chart.timeScale();
        ts.applyOptions({ barSpacing: sp });
        ts.scrollToPosition(i - 1.6 + ts.width() / sp - (S.bars.length - 1), false);
      }, [DATA.t[0], sp]);
      await page.waitForTimeout(400);
      await toastOff();
      await settle();
    };
    // the color most of a strip w x 1 has, at (x, y) of the page
    const px = async (x, y, w = 4) => {
      const png = await page.screenshot({ clip: { x: Math.round(x), y: Math.round(y), width: w, height: 1 } });
      return page.evaluate(async (b64) => {
        const im = new Image(); im.src = `data:image/png;base64,${b64}`; await im.decode();
        const c = document.createElement('canvas'); c.width = im.width; c.height = 1;
        const g = c.getContext('2d'); g.drawImage(im, 0, 0);
        const d = g.getImageData(0, 0, im.width, 1).data, n = {};
        for (let i = 0; i < d.length; i += 4) { const k = `${d[i]},${d[i + 1]},${d[i + 2]}`; n[k] = (n[k] || 0) + 1; }
        return Object.entries(n).sort((a, z) => z[1] - a[1])[0][0].split(',').map(Number);
      }, png.toString('base64'));
    };
    // the tags as drawn, on the page, each with the color of its edge's middle and of its inside beside the letter
    const marks = async (tried) => {
      await settle();
      const at = await page.evaluate((t) => { const c = $('#chart').getBoundingClientRect(), left = c.left + chart.priceScale('left').width();
        return FLOW.marks.filter((m) => m.tried === t && !m.arrow).map((m) => ({ x: left + m.x, y: c.top + m.y, w: m.w, h: m.h, letter: m.letter, side: m.side, bar: S.bars[flowBar(m.hits[0])]?.t })); }, tried);
      const got = [];
      for (const m of at) got.push({ letter: m.letter, side: m.side, bar: DATA.t.indexOf(m.bar), x: m.x, y: m.y, inside: await px(m.x - m.w / 2 + 2.5, m.y + 3, 1), edge: await px(m.x - m.w / 2, m.y, 1) });
      return got;
    };
    const fits = () => page.evaluate(() => {
      const body = $('#al-dlg .al-body'), box = body.getBoundingClientRect(), bad = [];
      for (const e of body.querySelectorAll('*')) { const r = e.getBoundingClientRect(); if (r.width && r.height && (r.right > box.right + 0.5 || r.left < box.left - 0.5)) bad.push(e.id || e.textContent.slice(0, 20)); }
      const s = $('#al-form').getBoundingClientRect();
      return { bad, scroll: body.scrollWidth - body.clientWidth, page: document.documentElement.scrollWidth - innerWidth, sheet: s.left >= 0 && s.right <= innerWidth && s.top >= 0 && s.bottom <= innerHeight };
    });

    // ---- from the Footprint panel: Add alert… ----
    await page.evaluate(() => { openSt(true); stOpen = 'fp'; renderStudiesMenu(); });
    await page.evaluate(() => $('.stp[data-p="fp"] .flow-add')?.scrollIntoView({ block: 'center' }));
    await settle();
    await shot('1_footprint_panel');
    await press('.stp[data-p="fp"] .flow-add');
    await page.waitForSelector('#al-dlg:not([hidden])');
    out.stack = await page.evaluate(() => ({ src: $('#al-src').value, menu: $('#st-menu').hidden, spec: $('#al-fspec').value, rows: $('#al-frows').value, ratio: $('#al-fratio').value, diff: $('#al-fdiff').value,
      stack: $('#al-fstack').value, own: $('#al-ffp-t').textContent, use: $('#al-fuse').hidden, group: $('#al-src').selectedOptions[0].parentElement.label, trig: $('#al-trig').selectedOptions[0].textContent }));
    out.fits = {};
    for (const t of ['big', 'stack', 'zone', 'delta', 'cvd', 'div', 'vol']) {   // every condition's form, with all it can show
      await page.selectOption('#al-src', `f:${t}`);
      await page.waitForTimeout(t === 'big' ? 700 : 60);
      out.fits[t] = [await fits()];
      await page.evaluate(() => { $('#al-dlg .al-body').scrollTop = 0; });
      await shot(`2_form_${t}`);
      await page.evaluate((k) => {
        const set = (id, v) => { const e = $(id); if (e && !e.closest('[hidden]')) { e.value = v; e.dispatchEvent(new Event('change', { bubbles: true })); } };
        set('#al-fnear', 'price'); set('#al-fhrs', k === 'big' ? 'tell' : 'rth'); set('#al-trig', 'custom'); set('#al-fag', 'value');
        if (k === 'delta') $('#al-funit button[data-v="pct"]').click();
      }, t);
      out.fits[t].push(await fits());
      for (const id of { big: ['#al-fmin'], delta: ['#al-fn', '#al-fvol'], cvd: ['#al-fval'] }[t] || []) out.numbers = { ...out.numbers, [id]: await page.evaluate((id) => {   // room for the number and the word, in px
        const e = $(id), cs = getComputedStyle(e), c = document.createElement('canvas').getContext('2d'); c.font = `${cs.fontSize} ${cs.fontFamily}`;
        return [e.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - (e.type === 'number' ? 18 : 0), ...['13200', e.placeholder].map((s) => Math.ceil(c.measureText(s).width))];
      }, id) };
    }
    await shot('3_form_all_it_can_show');
    await page.evaluate(() => closeAlertDialog());

    // ---- Try it on recent trades: the two bars, marked; the pill ----
    await view(phone ? 40 : 80);
    await page.evaluate(() => openAlertDialog({ src: 'f:stack' }));
    await press('#al-ftry');
    await page.waitForFunction(() => $('#al-ftried').textContent && !$('#al-ftry').disabled, null, { timeout: 60000 });
    out.tried = { line: await page.evaluate(() => $('#al-ftried').textContent), fits: await fits() };
    await page.evaluate(() => $('#al-ftried').scrollIntoView({ block: 'center' }));
    await shot('4_try_it');
    await page.evaluate(() => closeAlertDialog());
    out.tried.pill = await page.evaluate(() => ({ text: $('#flow-pill span').textContent, hidden: $('#flow-pill').hidden }));
    await view(phone ? 40 : 80);
    out.tried.marks = await marks(true);
    await shot('5_tried_on_the_chart');
    out.bg = await page.evaluate(() => S.cs.bg);
    // the drawing row, its editor and the replay bar open: the pill on none of them
    const clash = () => page.evaluate(() => {
      const p = $('#flow-pill').getBoundingClientRect(), hit = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && !(r.right <= p.left || r.left >= p.right || r.bottom <= p.top || r.top >= p.bottom); };
      return { on: ['#draw-bar', '#draw-edit', '#replay-bar'].filter((id) => !$(id).hidden), over: ['#draw-bar', '#draw-edit', '#replay-bar'].filter((id) => !$(id).hidden && hit($(id))),
        inside: p.left >= 0 && p.right <= innerWidth && p.top >= 0 && p.bottom <= innerHeight, top: p.top,
        stats: $('#chart').getBoundingClientRect().top + ppTop() + ppSize().height - fpStatsHeight(S.fpSet.stats.length) - p.bottom, h: p.height, x: $('#flow-pill button').getBoundingClientRect().width };
    });
    out.pill = [await clash()];
    await page.evaluate(() => { showDrawBar(true); flowPill(); });
    await settle();
    out.pill.push(await clash());
    await page.evaluate(() => { $('#replay-bar').hidden = false; $('#draw-edit').hidden = false; flowPill(); });
    await settle();
    out.pill.push(await clash());
    await shot('6_pill_over_the_bars');
    await page.evaluate((p) => { $('#replay-bar').hidden = true; $('#draw-edit').hidden = true; if (p) showDrawBar(false); flowPill(); }, phone);
    await press('#flow-pill button');
    await settle();
    out.pillOff = { hidden: await page.evaluate(() => $('#flow-pill').hidden), marks: (await marks(true)).length };

    // ---- Create; the list; Edit and Save with nothing changed ----
    await page.evaluate(() => openAlertDialog({ src: 'f:zone' }));
    await page.selectOption('#al-fspec', '5m');
    await press('#al-ok');
    await page.waitForFunction(() => $('#al-dlg').hidden && S.alerts.some((a) => a.kind === 'flow'), null, { timeout: 15000 });
    await toastOff();
    await page.evaluate(() => { setSide(true); document.querySelector('.tabs [data-tab="alerts"]').click(); });
    await page.waitForFunction(() => /zone/.test($('#alert-list small.now')?.textContent || ''), null, { timeout: 30000 });
    out.list = await page.evaluate(() => { const li = $('#alert-list li'); return { id: li.dataset.id, cond: li.querySelector('b').textContent, details: li.querySelector('small').textContent, now: li.querySelector('.now').textContent,
      wide: $('#tab-alerts').scrollWidth - $('#tab-alerts').clientWidth, sw: $('#flow-tags').checked }; });
    await shot('7_the_list');
    await press('#alert-list li .what');
    await page.waitForSelector('#al-dlg:not([hidden])');
    out.edit = await page.evaluate(() => ({ src: $('#al-src').value, title: $('#al-title').textContent }));
    await press('#al-ok');
    await page.waitForFunction(() => $('#al-dlg').hidden, null, { timeout: 15000 });
    await page.waitForTimeout(500);
    out.saved = await page.evaluate(() => S.alerts.filter((a) => a.kind === 'flow').map((a) => String(a.id)));

    // ---- the zone it watches: a band to the right edge, when the chart's own footprint draws none ----
    await page.evaluate((p) => { S.st.fp = 'off'; studiesChanged('fp'); if (p) setSide(false); }, phone);
    await page.waitForFunction(() => chart.paneSize(0).width > 200, null, { timeout: 10000 });   // (a phone's chart had no width behind the list)
    await page.waitForTimeout(500);
    await view(phone ? 40 : 80);
    await page.waitForFunction(() => Object.values(FLOW.status).some((s) => s.zones?.length), null, { timeout: 20000 });
    await settle();
    const zone = await page.evaluate(() => { const c = $('#chart').getBoundingClientRect(), z = Object.values(FLOW.status).find((s) => s.zones?.length).zones[0];
      const y = (p) => c.top + candles.priceToCoordinate(p); return { z, x: c.left + chart.priceScale('left').width() + chart.paneSize(0).width, mid: y((z.lo + z.hi) / 2), above: y(z.hi + 2), n: Object.values(FLOW.status).find((s) => s.zones).zones.length }; });
    out.zone = zone;
    Object.assign(out.zone, { in: await px(zone.x - 60, zone.mid, 10), out: await px(zone.x - 60, zone.above, 10) });
    await shot('8_the_zone_watched');

    // ---- an alert that comes in: its tag at once, its words, the switch ----
    await page.evaluate(([t, mine]) => {   // (of the one alert there is: another's would not be drawn)
      const ev = (id, type, at, closed, side, price, text) => ({ id, alert_id: mine, symbol: 'ES', ts: at, price, message: `${text} (last 1.00)`, flow: [{ alert_id: mine, type, spec: '5m', rth: 0, at, t, closed, side, price, lo: null, hi: null, val: 1, text }] });
      const p = S.bars.find((b) => b.t === t).c;
      onMessage({ type: 'alert', event: ev(9001, 'delta', t + 300e3, 1, 1, null, 'ES 5m bar 09:00: delta +118 (91% of 130)') });
      onMessage({ type: 'alert', event: ev(9002, 'big', t + 60e3, 0, -1, p, 'ES big sell: 142 at 1.00') });
    }, [DATA.t[1], Number(out.saved[0])]);
    await page.waitForFunction(() => FLOW.hits.size >= 2, null, { timeout: 5000 });
    await page.evaluate(() => $('#fired-ok').click());
    await toastOff();
    out.tags = await marks(false);
    out.arrow = await page.evaluate(() => { const m = FLOW.marks.filter((o) => o.arrow), h = m[0]?.hits[0]; return [m.length, m[0]?.side, h && Math.abs(m[0].y - candles.priceToCoordinate(h.price)) < 1]; });
    await shot('9_tags');
    const delta = out.tags.find((m) => m.letter === 'Δ');
    if (phone) await page.touchscreen.tap(delta.x, delta.y); else await page.mouse.move(delta.x, delta.y);
    await page.waitForTimeout(400);
    out.words = await page.evaluate(() => ({ tip: $('#flow-tip').hidden ? '' : $('#flow-tip').textContent, toast: $('#toast').classList.contains('show') ? $('#toast').textContent : '' }));
    out.tip = await page.evaluate(() => { const r = $('#flow-tip').getBoundingClientRect(); return r.width ? [r.left >= 0, r.right <= $('#chart').getBoundingClientRect().left + chart.priceScale('left').width() + ppSize().width, r.bottom <= innerHeight] : null; });
    await shot('10_its_words');
    if (!phone) await page.mouse.move(vp.width - 2, 2);
    await toastOff();
    await page.evaluate(() => { $('#flow-tags').click(); });
    await settle();
    out.hidden = (await marks(false)).length;
    await page.evaluate(() => { $('#flow-tags').click(); });
    await settle();
    out.shown = (await marks(false)).length;
    // a big trade alert on the sim's own trades: made, fired by the server, heard, marked, stored
    const id = await page.evaluate(() => api('POST', '/api/alerts', { symbol: 'ES', kind: 'flow', flow: { type: 'big', min: 10, side: 'any' }, repeat: true, note: '' }).then((a) => a.id));
    await page.waitForFunction((k) => [...FLOW.hits.values()].some((h) => h.alert_id === k), id, { timeout: 60000 });
    out.live = await page.evaluate((k) => ({ ev: S.events.find((e) => e.alert_id === k)?.message, hit: [...FLOW.hits.values()].find((h) => h.alert_id === k) }), id);
    // a reload: the tags come back from the server; the alert deleted: gone, its message stays in the log
    await page.reload();
    await load();
    await page.waitForFunction((k) => [...FLOW.hits.values()].some((h) => h.alert_id === k), id, { timeout: 20000 }).then(() => { out.kept = true; }, () => { out.kept = false; });
    const mine = () => page.evaluate((k) => FLOW.marks.filter((m) => m.hits.some((h) => h.alert_id === k)).length, id);
    await page.evaluate(() => { chart.timeScale().scrollToRealTime(); });
    await page.waitForFunction((k) => FLOW.marks.some((m) => m.hits.some((h) => h.alert_id === k)), id, { timeout: 10000 }).catch(() => {});
    out.gone = [await mine()];
    await page.evaluate((k) => api('DELETE', `/api/alerts/${k}`), id);
    await page.waitForFunction((k) => !S.alerts.some((a) => a.id === k), id, { timeout: 10000 });
    await page.waitForTimeout(1200);
    out.gone.push(await mine(), await page.evaluate((k) => S.events.some((e) => e.alert_id === k), id));
    // ---- an index offers none of it ----
    out.index = await page.evaluate(() => { openAlertDialog({ sym: 'SPX', price: 6900 }); const o = [...$('#al-src').options].filter((x) => x.value.startsWith('f:')); const r = [o.length, o.every((x) => x.hidden && x.disabled), $('#al-src optgroup[label="Order flow"]').hidden]; closeAlertDialog(); return r; });
    await ctx.close();
  } catch (e) {
    out.error = `${e.message}\n${e.stack}`;
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
