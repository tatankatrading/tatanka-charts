// The TPO Profile's Extend VAH/VAL and VAH/VAL labels on price axis in Chrome through Playwright, for
// test_tpo_va_extend.py: the page of a sim server (port) with ES's stored minutes of 12 days, a 30m ES chart with the TPO
// Profile on, saved with Show Developing, Show Value Area and Extend POC on (settings saved before the two existed:
// Extend VAH/VAL off, the labels on), replayed from replayAt (epoch ms) of a stored day, so a developing profile is there
// at any time of day. drawTpo's horizontal lines are recorded as the page draws them (the POC's and the value area's),
// with the price axis tags: Extend VAH/VAL off, then on (a redraw, the server not asked), a price alert a tick from the
// extended VAH (the tags stack), the labels off and on (a redraw), Show Value Area off, and the settings dialog's
// Visuals rows. Screenshots in shots. Logs one JSON line ({ skip } when Playwright or its Chrome isn't there).
//     node tpo_va_extend_page.js <port> <screenshot dir> <replayAt> [playwright module]
'use strict';
const [port, shots, replayAt, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const out = { errors: [] };

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, serviceWorkers: 'block', timezoneId: 'America/Chicago' });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => out.errors.push(e.message));
    page.on('console', (m) => { if (m.type() === 'error') out.errors.push(`console: ${m.text()}`); });
    const BASE = `http://127.0.0.1:${port}`;
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    const loaded = () => page.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 5 && S.loadedSym === S.symbol, null, { timeout: 60000 });
    // The page's last drawTpo: each horizontal line it stroked, [x1, x2, y, color, width, dash] (drawTpo is a global of
    // studies.js, a classic script: the wrapper records what the canvas is asked to stroke, and draws it all the same).
    await page.addInitScript(() => {
      window.tpoStrokes = [];
      const wrap = () => {
        const draw = window.drawTpo;
        if (typeof draw !== 'function' || draw.wrapped) return;
        window.drawTpo = function (c, ...rest) {
          const log = [];
          let path = [];
          const rec = new Proxy(c, {
            get(t, k) {
              if (k === 'beginPath') return () => { path = []; t.beginPath(); };
              if (k === 'moveTo' || k === 'lineTo') return (x, y) => { path.push([x, y]); t[k](x, y); };
              if (k === 'stroke') {
                return () => {
                  if (path.length === 2 && path[0][1] === path[1][1]) log.push([path[0][0], path[1][0], path[0][1], t.strokeStyle, t.lineWidth, t.getLineDash()]);
                  t.stroke();
                };
              }
              const v = t[k];
              return typeof v === 'function' ? v.bind(t) : v;
            },
            set(t, k, v) { t[k] = v; return true; },
          });
          const r = draw.call(this, rec, ...rest);
          window.tpoStrokes = log;
          return r;
        };
        window.drawTpo.wrapped = true;
      };
      document.addEventListener('DOMContentLoaded', wrap);
    });
    // The tags on the price axis now (laid out again for the lists as they are) and the profiles they are of: each
    // profile's POC and value area, their coordinates, where its lines start (x of x0) and the latest bar's end.
    const axis = () => page.evaluate(() => {
      axisStack.laid = false;
      axisStack.layout();
      const where = (t) => (axisStack.pos.has(t) ? axisStack.pos.get(t) : null);
      const mine = axisStack.owners.get(tpoPrim) || [], d = S.tpo;
      const X = (ms) => { const x = amtTimeX(chart.timeScale(), S.bars, ms, specSeconds(S.spec) * 1000); return x == null ? null : Math.round(x); };
      const Y = (p) => candles.priceToCoordinate(p);
      const all = [...axisStack.owners.entries()].flatMap(([o, tags]) => tags.filter((t) => where(t) != null)
        .map((t) => ({ tpo: o === tpoPrim, at: where(t), raw: t.raw(), text: t.text?.() })));
      let anchor = null;
      try { anchor = axisStack.anchor ? axisStack.anchor() : null; } catch { anchor = null; }
      return {
        tpo: mine.map((t) => ({ text: t.text(), back: t.backColor(), fg: t.textColor(), raw: t.raw(), at: where(t), visible: t.visible() })),
        all, anchor, height: axisStack.height, through: d?.through ?? null, col: d?.col ?? null, latest: d ? X(d.through + d.col) : null,
        profiles: d ? d.profiles.map((p) => ({ live: p.live, mode: p.mode, poc: p.poc, va: p.va, poc_ext: p.poc_ext, poc_end: p.poc_end,
          ext_end: p.ext_end, xL: X(p.x0), pocY: Y(p.poc), vaY: p.va ? p.va.map(Y) : null,
          pocYr: Math.round(Y(p.poc)), vaYr: p.va ? p.va.map((v) => Math.round(Y(v))) : null })) : [],   // as drawTpo rounds them
        strokes: window.tpoStrokes, set: { ExtendVa: S.tpoSet.ExtendVa, VaAxisLabel: S.tpoSet.VaAxisLabel, VaColor: S.tpoSet.VaColor },
      };
    });
    // The colors in a tag's box on the price axis as drawn (a screenshot of it): [[r,g,b], share], most first.
    const colors = async (y) => {
      const box = await page.evaluate((yy) => {
        const r = $('#chart').getBoundingClientRect(), left = chart.priceScale('left').width(), pw = chart.paneSize().width;
        return { x: r.left + left + pw + 3, y: r.top + yy - 5, width: chart.priceScale('right').width() - 6, height: 10 };
      }, y);
      const png = await page.screenshot({ clip: box });
      return page.evaluate(async (b64) => {
        const img = new Image();
        img.src = `data:image/png;base64,${b64}`;
        await img.decode();
        const c = document.createElement('canvas');
        c.width = img.width; c.height = img.height;
        const g = c.getContext('2d');
        g.drawImage(img, 0, 0);
        const px = g.getImageData(0, 0, c.width, c.height).data, n = {};
        for (let i = 0; i < px.length; i += 4) { const k = `${px[i]},${px[i + 1]},${px[i + 2]}`; n[k] = (n[k] || 0) + 1; }
        return Object.entries(n).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k, v]) => [k.split(',').map(Number), v / (px.length / 4)]);
      }, png.toString('base64'));
    };
    const tpoAnswer = (prev) => page.waitForFunction((p) => S.tpo && S.tpo !== p && !tpoBusy, prev, { timeout: 30000 });
    const answerNow = () => page.evaluateHandle(() => S.tpo);
    const same = (prev) => page.evaluate((p) => S.tpo === p, prev);
    const zoom = () => page.evaluate(() => chart.timeScale().setVisibleLogicalRange({ from: S.bars.length - 90, to: S.bars.length + 8 }));
    const redraw = async () => { await page.evaluate(() => tpoPrim.update()); await settle(); await settle(); };

    await page.goto(`${BASE}/?symbol=ES`);
    await loaded();
    out.wrapped = await page.evaluate(() => !!drawTpo.wrapped);
    await page.evaluate(() => setSpec('30m'));
    await page.waitForFunction(() => S.spec === '30m' && S.loadedSym === S.symbol && S.bars?.length > 5, null, { timeout: 60000 });
    // the chart's TPO settings as saved before the two existed: nothing about them
    const old = { ShowLive: true, ShowValueArea: true, ExtendPoc: true };
    await page.evaluate((o) => tabSetSave('tpo', o), old);
    out.saved = await page.evaluate(() => ({ tab: tabSet().tpo, ext: S.tpoSet.ExtendVa, label: S.tpoSet.VaAxisLabel }));
    // the TPO Profile alone (the NinjaTrader chart set off: its tags and tables would crowd the screenshots)
    await page.evaluate(() => {
      for (const k of NT_CHART_SET) if (S.st[k]) { S.st[k] = false; studiesChanged(k); }
      if (!S.st.tpo) { S.st.tpo = true; studiesChanged('tpo'); }
    });
    // ---- the settings dialog: both boxes in Visuals, beside the POC's ----
    await page.evaluate(() => openInd('tpo'));
    await page.waitForSelector('.set[data-name="ExtendVa"]', { timeout: 10000 });
    out.dialog = await page.evaluate(() => {
      const row = (n) => document.querySelector(`.set[data-name="${n}"]`);
      const names = [...row('ExtendVa').closest('details').querySelectorAll('.set')].map((r) => r.dataset.name);
      const of = (n) => ({ group: row(n).closest('details').dataset.group, label: row(n).querySelector('label').textContent,
        checked: row(n).querySelector('input[type=checkbox]').checked });
      return { names, ExtendVa: of('ExtendVa'), VaAxisLabel: of('VaAxisLabel') };
    });
    await page.evaluate(() => document.querySelector('.set[data-name="ExtendVa"]').scrollIntoView({ block: 'center' }));
    await settle();
    await page.screenshot({ path: `${shots}/tpo_va_settings.png` });
    await page.keyboard.press('Escape');
    // ---- replay from replayAt: the developing profile, the last completed session's lines drawn through it ----
    await page.evaluate((at) => replayStart(at), Number(replayAt));
    await page.waitForFunction(() => S.replay && !S.replay.busy && S.replay.idx > 0 && S.tpo?.profiles?.some((p) => p.live && p.va) && !tpoBusy,
      null, { timeout: 60000 });
    await zoom();
    await redraw();
    out.off = await axis();   // Extend VAH/VAL off (the default): the developing VAH and VAL tagged, no extended ones
    await page.screenshot({ path: `${shots}/tpo_va_extend_off.png` });
    // ---- Extend VAH/VAL on: a redraw, the server not asked again (the same answer) ----
    let prev = await answerNow();
    await page.evaluate((o) => tabSetSave('tpo', { ...o, ExtendVa: true }), old);
    await redraw();
    out.on = { ...(await axis()), same: await same(prev) };
    out.on.colors = [];
    for (const t of out.on.tpo) out.on.colors.push(await colors(t.at));
    await page.screenshot({ path: `${shots}/tpo_va_extended.png` });
    // ---- a price alert a tick above the extended VAH: its tag and the TPO's stack, none covers another ----
    const last = out.on.profiles.filter((p) => !p.live).at(-1);
    const alert = await page.evaluate(async ([b, p]) => (await (await fetch(`${b}/api/alerts`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ symbol: 'ES', kind: 'price', price: p + 0.25, direction: 'cross' }) })).json()), [BASE, last.va[0]]);
    await page.waitForFunction(() => alertLevels().length > 0, null, { timeout: 10000 });
    await redraw();
    out.stacked = await axis();
    out.stacked.alert = await page.evaluate(() => {
      axisStack.laid = false;
      axisStack.layout();
      const t = axisStack.owners.get(alertPrim)?.[0];
      return t ? { at: axisStack.pos.get(t), raw: t.raw(), text: t.text() } : null;
    });
    await page.screenshot({ path: `${shots}/tpo_va_stacked.png` });
    await page.evaluate(async ([b, id]) => fetch(`${b}/api/alerts/${id}`, { method: 'DELETE' }), [BASE, alert.id]);
    await page.waitForFunction(() => alertLevels().length === 0, null, { timeout: 10000 });
    // ---- the labels off: no VAH/VAL tag, the lines as they were, the server not asked; on again ----
    prev = await answerNow();
    await page.evaluate((o) => tabSetSave('tpo', { ...o, ExtendVa: true, VaAxisLabel: false }), old);
    await redraw();
    out.labelOff = { ...(await axis()), same: await same(prev) };
    await page.evaluate((o) => tabSetSave('tpo', { ...o, ExtendVa: true }), old);
    await redraw();
    out.labelOn = { ...(await axis()), same: await same(prev) };
    // ---- Show Value Area off (the server asked: no value area in its answer): no VAH/VAL lines, no tags ----
    await page.evaluate((o) => tabSetSave('tpo', { ...o, ShowValueArea: false, ExtendVa: true }), old);
    await tpoAnswer(prev);
    await redraw();
    out.noVa = await axis();
    // ---- Extend VAH/VAL on, Extend POC off: the value area lines extended all the same ----
    prev = await answerNow();
    await page.evaluate((o) => tabSetSave('tpo', { ...o, ExtendPoc: false, ExtendVa: true }), old);
    await tpoAnswer(prev);
    await redraw();
    out.vaOnly = await axis();
    await page.screenshot({ path: `${shots}/tpo_va_extended_poc_off.png` });
  } catch (e) {
    out.error = e.stack || String(e);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
