// The Alerts dialog's channel conditions and "Add alert…" from every standard indicator, in Chrome through Playwright,
// for test_ind_channel_web.py: the page of a sim server (port) with bars, at 1400 x 900, then at phone widths (360 and
// 390). Logs one JSON line: what each step saw ({ skip } when Playwright or its Chrome isn't there). With a shots
// folder, screenshots go there.
//     node chan_page.js <port> [shots folder] [playwright module]
'use strict';
const [port, SHOTS, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }

const BASE = `http://127.0.0.1:${port}/?symbol=ES`;
const out = { errors: [] };

async function ready(p) {
  let navAt = 0;
  p.on('framenavigated', (f) => { if (f === p.mainFrame()) navAt = Date.now(); });
  await p.goto(BASE);
  do {   // loaded and settled: a device's first visit loads the page again with the workspace the one before it left
    await p.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 50 && chart.paneSize(0).height > 100 && !!localStorage.getItem('wsId'), null, { timeout: 60000 });
    await p.waitForTimeout(500);
  } while (Date.now() - navAt < 2000);
  await p.waitForTimeout(500);
}
// The alert dialog's state as shown.
function shown() {
  const vis = (q) => { const e = document.querySelector(q); return !!e && e.getClientRects().length > 0; };
  return { rows: { cw: vis('#al-cw'), iline: vis('#al-iline'), vs: vis('#al-vs-row'), cu: vis('#al-cu-row'), cl: vis('#al-cl-row'),
    hint: vis('#al-chan-hint'), cuv: vis('#al-cuv'), clv: vis('#al-clv') },
  op: $('#al-op').value, cw: $('#al-cw').value, cu: $('#al-cu').value, cl: $('#al-cl').value, uv: $('#al-cuv').value, lv: $('#al-clv').value,
  ops: [...$('#al-op').options].filter((o) => !o.hidden).map((o) => o.value), hint: $('#al-chan-hint').textContent };
}

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, deviceScaleFactor: 1 });
    const p = await ctx.newPage();
    p.on('pageerror', (e) => out.errors.push(String(e)));
    await ready(p);
    const shot = async (name, page = p) => { if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png` }); };
    const wait = (ms) => p.waitForTimeout(ms);
    const alertsNow = () => p.evaluate(() => S.alerts.map((a) => a.id));
    const until = (f, arg) => p.waitForFunction(f, arg, { timeout: 15000 });
    // the menu of a copy's legend row (on the price pane) or its pane's header: Add alert…
    const addAlert = async (id) => {
      const row = await p.$(`#legend-st .lg-row[data-id="ind:${id}"]`) || await p.$(`#pane-hds .pane-hd[data-id="${id}"]`);
      if (!row) return null;
      const where = await row.evaluate((e) => (e.classList.contains('pane-hd') ? 'pane' : 'legend'));
      await row.click({ button: 'right' });
      await wait(150);
      await p.click('#ctx button:has-text("Add alert")');
      await wait(200);
      return where;
    };
    const create = async () => {
      const before = await alertsNow();
      await p.click('#al-ok');
      try { await until((n) => S.alerts.length > n && $('#al-dlg').hidden, before.length); } catch { return null; }
      return p.evaluate((was) => S.alerts.find((a) => !was.includes(a.id)), before);
    };
    const clear = () => p.evaluate(async () => { for (const a of S.alerts) await api('DELETE', `/api/alerts/${a.id}`); });

    // ---- Add alert… from every indicator's copy: its legend row on the price pane, its header in a pane ----
    out.every = [];
    const types = await p.evaluate(() => Object.keys(IND_DEFS).filter(indAlerts));
    for (const [n, type] of types.entries()) {
      for (const where of ['legend', 'pane']) {
        const copy = await p.evaluate(([t, w, k]) => {
          const def = IND_DEFS[t], id = `q${k}${w[0]}`;
          // its own settings: each moved off its default (a choice: the next one)
          const params = Object.fromEntries(def.params.map(([x, , d, , hi, o]) => [x, o?.choices ? o.choices[1]
            : Math.min(hi, o?.step ? +(d * 1.5).toFixed(indDecimals(o.step)) : d + 3)]));
          // on the price pane, or in a pane of its own (Volume MA's own is the volume's: one of its own here)
          const pane = w === 'legend' ? (def.pane ? { g: 'price', scale: 'own' } : undefined) : (def.pane === true ? undefined : { g: id });
          const c = indClean({ type: t, id, v: 2, ...params, ...(pane ? { pane } : {}) });
          S.indCfg = [c];
          indsChanged();
          return c;
        }, [type, where, n]);
        await wait(250);
        const got = await addAlert(copy.id);
        const x = { type, where: got, want: {}, params: {} };
        if (got) {
          Object.assign(x, await p.evaluate((c) => ({ src: $('#al-src').value, spec: $('#al-ispec').value, line: $('#al-iline').value,
            first: indLinesOn(indClean(c))[0][1],
            want: Object.fromEntries(IND_DEFS[c.type].params.map(([k]) => [k, String(c[k])])),
            params: Object.fromEntries(IND_DEFS[c.type].params.map(([k]) => [k, $(`#al-ip-${k}`).value])) }), copy));
          // ATR, OBV and Volume MA start against a value to type: one typed
          x.against = await p.evaluate(() => ($('#al-vs').value === 'value' && !$('#al-vsv').value ? 'value to type' : $('#al-vs').value));
          if (x.against === 'value to type') await p.fill('#al-vsv', '1');
          const a = await create();
          x.created = !!a && a.params.a.ind === type;
          if (!a) { x.toast = await p.evaluate(() => $('#toast').textContent); await p.evaluate(() => closeAlertDialog()); }
          await clear();
        }
        out.every.push(x);
      }
    }

    // ---- a channel alert from a Bollinger copy's legend row ----
    const boll = await p.evaluate(() => { const c = indClean({ type: 'boll', id: 'bb1', v: 2, len: 20, dev: 2 }); S.indCfg = [c]; indsChanged(); return c; });
    await wait(400);
    await addAlert(boll.id);
    await p.selectOption('#al-op', 'enter');
    await wait(150);
    const c = await p.evaluate(shown);
    await shot('channel_dialog');
    const made = await create();
    await p.click('.tabs button[data-tab="alerts"]');
    await wait(300);
    c.list = await p.evaluate((id) => document.querySelector(`#alert-list li[data-id="${id}"] .what b`)?.textContent, made?.id);
    await shot('alert_list');
    await p.click(`#alert-list li[data-id="${made.id}"]`);   // its edit
    await wait(300);
    const e = await p.evaluate(shown);
    c.edit = { op: e.op, cw: e.cw, cu: e.cu, cl: e.cl, ...(await p.evaluate(() => ({ len: $('#al-ip-len').value, dev: $('#al-ip-dev').value }))) };
    await p.click('#al-ok');   // Save, nothing changed: the same alert (a PATCH)
    await until(() => $('#al-dlg').hidden);
    await wait(300);
    c.saved = { same: (await alertsNow()).includes(made.id), count: (await alertsNow()).length };
    await p.click(`#alert-list li[data-id="${made.id}"]`);
    await wait(300);
    await p.selectOption('#al-op', 'inside');   // another condition: a new alert in its place
    await p.click('#al-ok');
    await until((id) => $('#al-dlg').hidden && !S.alerts.some((a) => a.id === id), made.id);
    c.replaced = await p.evaluate((id) => ({ direction: S.alerts[0]?.params.direction, count: S.alerts.length, other: S.alerts[0]?.id !== id }), made.id);
    out.chan = c;
    await clear();

    // ---- RSI's, from its pane's header: between its levels ----
    const rsi = await p.evaluate(() => { const r = indClean({ type: 'rsi', id: 'rs1', v: 2 }); S.indCfg = [r]; indsChanged(); return r; });
    await wait(400);
    await addAlert(rsi.id);
    await p.selectOption('#al-op', 'outside');
    await wait(150);
    out.rsi = await p.evaluate(shown);
    await shot('channel_dialog_rsi');
    const r = await create();
    await wait(300);
    out.rsi.list = await p.evaluate((id) => document.querySelector(`#alert-list li[data-id="${id}"] .what b`)?.textContent, r?.id);
    await clear();

    // ---- a price alert has no Inside or Outside channel ----
    await p.evaluate(() => openAlertDialog({ price: 6900 }));
    await wait(200);
    out.priceOps = await p.evaluate(() => Object.fromEntries(['inside', 'outside', 'enter'].map((v) => {
      const o = $(`#al-op option[value="${v}"]`);
      return [v, [o.hidden, o.disabled]];
    })));
    await p.evaluate(() => closeAlertDialog());
    await ctx.close();

    // ---- at phone widths ----
    out.phone = {};
    for (const [w, h] of [[360, 780], [390, 844]]) {
      const pc = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
      const q = await pc.newPage();
      q.on('pageerror', (err) => out.errors.push(String(err)));
      await ready(q);
      await q.evaluate(() => { const b = indClean({ type: 'boll', id: 'bb1', v: 2, len: 20, dev: 2 }); S.indCfg = [b]; indsChanged(); openAlertDialog({ src: 'i:boll', ind: b }); });
      await q.waitForTimeout(300);
      await q.selectOption('#al-op', 'enter');
      await q.waitForTimeout(200);
      out.phone[w] = await q.evaluate(() => {
        const s = document.querySelector('#al-dlg .sheet').getBoundingClientRect();
        const outside = [...document.querySelectorAll('#al-dlg .al-body *')].filter((e) => e.getClientRects().length && /^(INPUT|SELECT|BUTTON|SPAN|SMALL|LABEL)$/.test(e.tagName))
          .map((e) => [e.id || e.className || e.tagName, e.getBoundingClientRect()]).filter(([, r]) => r.width && (r.left < s.left - 0.5 || r.right > s.right + 0.5))
          .map(([n, r]) => [n, Math.round(r.left), Math.round(r.right)]);
        return { sheet: [s.left, s.top, s.right, s.bottom], outside, scrollW: document.documentElement.scrollWidth };
      });
      await shot(`channel_dialog_${w}`, q);
      await pc.close();
    }
  } catch (e) {
    out.error = String(e.stack || e);
  }
  await browser.close();
  console.log(JSON.stringify(out));
})();
