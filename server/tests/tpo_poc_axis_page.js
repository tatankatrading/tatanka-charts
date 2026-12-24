// The TPO Profile's POC label on the price axis in Chrome through Playwright, for test_tpo_poc_axis.py: the page of a
// sim server (port) with ES's stored minutes of 12 days, a 30m ES chart with the TPO Profile on, saved with Show
// Developing on (a setting saved before POC label on price axis existed: the label is on), replayed from 09:15 CT of a
// stored day (replayAt, epoch ms) so a developing profile is there at any time of day. At each replay step: its POC's
// tag, where and how the page draws it on the price axis (the dominant color in the tag's box). Then Extend POC on (the
// prior session's POC drawn on to the latest bar gets a tag too), a price alert a tick from the developing POC (the
// tags stack), the setting off and on (a redraw, the server not asked), Show Developing off, the study hidden, the
// settings dialog's Visuals rows, and a reload of the saved chart (live: the extended POC's tag). Screenshots in shots.
// Logs one JSON line ({ skip } when Playwright or its Chrome isn't there).
//     node tpo_poc_axis_page.js <port> <screenshot dir> <replayAt> [playwright module]
'use strict';
const [port, shots, replayAt, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const out = { errors: [], steps: [] };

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
    // The tags on the price axis now: the TPO's (each with the profile it is of) and every other one, where the stack puts
    // them (laid out again for the lists as they are: every owner hands over its list at each paint).
    const axis = () => page.evaluate(() => {
      axisStack.laid = false;
      axisStack.layout();
      const where = (t) => (axisStack.pos.has(t) ? axisStack.pos.get(t) : null);
      // the profiles whose POC line is the developing one or runs past the last closed bar's open, in the answer's order
      const d = S.tpo, mine = axisStack.owners.get(tpoPrim) || [];
      const want = S.st.tpo && d ? d.profiles.filter((p) => p.live || (p.poc_ext && p.poc_end > d.through)) : [];
      const tpo = mine.map((t, i) => {
        const p = want[i];
        return { text: t.text(), back: t.backColor(), fg: t.textColor(), raw: t.raw(), at: where(t), visible: t.visible(),
          poc: p?.poc ?? null, live: p?.live ?? null, ext: p ? !!(p.poc_ext && p.poc_end > d.through) : null,
          want: p ? { raw: candles.priceToCoordinate(p.poc), text: px(Math.round(p.poc / inst().tick_size) * inst().tick_size) } : null };
      });
      const all = [...axisStack.owners.entries()].flatMap(([o, tags]) => tags.filter((t) => where(t) != null)
        .map((t) => ({ tpo: o === tpoPrim, at: where(t), raw: t.raw(), text: t.text?.() })));
      return { tpo, wanted: want.length, all, height: axisStack.height };
    });
    // The colors in a tag's box on the price axis as drawn (a screenshot of it): [[r,g,b], pixels], most first.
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
    const zoom = () => page.evaluate(() => chart.timeScale().setVisibleLogicalRange({ from: S.bars.length - 110, to: S.bars.length + 6 }));

    await page.goto(`${BASE}/?symbol=ES`);
    await loaded();
    await page.evaluate(() => setSpec('30m'));
    await page.waitForFunction(() => S.spec === '30m' && S.loadedSym === S.symbol && S.bars?.length > 5, null, { timeout: 60000 });
    // the chart's TPO settings as saved before the setting existed: Show Developing on, nothing about the label
    await page.evaluate(() => tabSetSave('tpo', { ShowLive: true }));
    out.saved = await page.evaluate(() => ({ tab: tabSet().tpo, label: S.tpoSet.PocAxisLabel }));
    // the TPO Profile alone (the NinjaTrader chart set off: its tags and tables would crowd the screenshots)
    await page.evaluate(() => {
      for (const k of NT_CHART_SET) if (S.st[k]) { S.st[k] = false; studiesChanged(k); }
      if (!S.st.tpo) { S.st.tpo = true; studiesChanged('tpo'); }
    });
    // ---- replay from 09:15 CT: the developing profile's POC at each step ----
    await page.evaluate((at) => replayStart(at), Number(replayAt));
    await page.waitForFunction(() => S.replay && !S.replay.busy && S.replay.idx > 0 && S.tpo?.profiles?.some((p) => p.live) && !tpoBusy,
      null, { timeout: 60000 });
    let pocs = new Set();
    for (let i = 0; i < 12; i++) {
      await settle();
      const a = await axis(), live = a.tpo.find((t) => t.live);
      const step = { clock: await page.evaluate(() => S.replay.at), through: await page.evaluate(() => S.tpo.through), tags: a.tpo,
        colors: live ? await colors(live.at) : null };
      out.steps.push(step);
      if (live) pocs.add(live.poc);
      if (pocs.size >= 2 && i >= 5) break;
      const prev = await answerNow();
      await page.evaluate(() => replayStep());
      await tpoAnswer(prev);
    }
    await zoom();
    await settle();
    out.shot = await axis();
    await page.screenshot({ path: `${shots}/tpo_poc_tag.png` });
    // ---- Extend POC on: the prior session's POC, drawn on to the latest bar, its own tag ----
    let prev = await answerNow();
    await page.evaluate(() => tabSetSave('tpo', { ShowLive: true, ExtendPoc: true }));
    await tpoAnswer(prev);
    await settle();
    out.extended = await axis();
    out.extended.colors = [];
    for (const t of out.extended.tpo) out.extended.colors.push(await colors(t.at));
    out.extended.profiles = await page.evaluate(() => S.tpo.profiles.map((p) => ({ live: p.live, poc: p.poc, ext: p.poc_ext, end: p.poc_end, mode: p.mode })));
    out.extended.through = await page.evaluate(() => S.tpo.through);
    await page.screenshot({ path: `${shots}/tpo_poc_tag_extended.png` });
    // ---- a price alert a tick above the developing POC: its tag and the POC's stack, neither covers the other ----
    const poc = out.extended.tpo.find((t) => t.live).poc;
    const alert = await page.evaluate(async ([b, p]) => (await (await fetch(`${b}/api/alerts`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ symbol: 'ES', kind: 'price', price: p + 0.25, direction: 'cross' }) })).json()), [BASE, poc]);
    await page.waitForFunction(() => alertLevels().length > 0, null, { timeout: 10000 });
    await settle();
    out.stacked = await axis();
    out.stacked.alert = await page.evaluate(() => {
      axisStack.laid = false;
      axisStack.layout();
      const t = axisStack.owners.get(alertPrim)?.[0];
      return t ? { at: axisStack.pos.get(t), raw: t.raw(), text: t.text() } : null;
    });
    await page.screenshot({ path: `${shots}/tpo_poc_tag_stacked.png` });
    await page.evaluate(async ([b, id]) => fetch(`${b}/api/alerts/${id}`, { method: 'DELETE' }), [BASE, alert.id]);
    await page.waitForFunction(() => alertLevels().length === 0, null, { timeout: 10000 });
    // ---- the setting off: no tag, the server not asked again (the same answer); on again ----
    prev = await answerNow();
    await page.evaluate(() => tabSetSave('tpo', { ShowLive: true, ExtendPoc: true, PocAxisLabel: false }));
    await settle();
    out.off = { ...(await axis()), same: await page.evaluate((p) => S.tpo === p, prev), label: await page.evaluate(() => S.tpoSet.PocAxisLabel) };
    await page.screenshot({ path: `${shots}/tpo_poc_tag_off.png` });
    await page.evaluate(() => tabSetSave('tpo', { ShowLive: true, ExtendPoc: true }));
    await settle();
    out.on = { ...(await axis()), same: await page.evaluate((p) => S.tpo === p, prev) };
    // ---- the POC lines hidden: Show Developing off (no developing profile), then the study hidden ----
    prev = await answerNow();
    await page.evaluate(() => tabSetSave('tpo', { ExtendPoc: true }));
    await tpoAnswer(prev);
    await settle();
    out.noLive = { ...(await axis()), live: await page.evaluate(() => S.tpo.profiles.some((p) => p.live)) };
    await page.evaluate(() => tabSetSave('tpo', { ShowLive: true, ExtendPoc: true }));
    await page.waitForFunction(() => S.tpo?.profiles?.some((p) => p.live) && !tpoBusy, null, { timeout: 30000 });
    await page.evaluate(() => hideStudy('tpo', true));
    await settle();
    out.hidden = { ...(await axis()), st: await page.evaluate(() => S.st.tpo) };
    await page.evaluate(() => hideStudy('tpo', false));
    await page.waitForFunction(() => S.st.tpo && S.tpo?.profiles?.some((p) => p.live) && !tpoBusy, null, { timeout: 30000 });
    await settle();
    out.shown = await axis();
    // ---- the settings dialog: the label's box in Visuals, right after POC Color, ticked ----
    await page.evaluate(() => openInd('tpo'));
    await page.waitForSelector('.set[data-name="PocAxisLabel"]', { timeout: 10000 });
    out.dialog = await page.evaluate(() => {
      const row = document.querySelector('.set[data-name="PocAxisLabel"]');
      const names = [...row.closest('details').querySelectorAll('.set')].map((r) => r.dataset.name);
      return { group: row.closest('details').dataset.group, names, label: row.querySelector('label').textContent,
        checked: row.querySelector('input[type=checkbox]').checked, title: row.querySelector('label').title };
    });
    await page.evaluate(() => document.querySelector('.set[data-name="PocAxisLabel"]').scrollIntoView({ block: 'center' }));
    await settle();
    await page.screenshot({ path: `${shots}/tpo_poc_setting.png` });
    await page.keyboard.press('Escape');
    // ---- the saved chart again, live: its old settings, the label on; the prior session's extended POC has its tag ----
    await page.evaluate(() => replayExit());
    await page.reload();
    await loaded();
    if (await page.evaluate(() => S.spec !== '30m')) await page.evaluate(() => setSpec('30m'));
    await page.waitForFunction(() => S.spec === '30m' && S.st.tpo && S.tpo?.profiles?.length && !tpoBusy, null, { timeout: 60000 });
    await page.waitForFunction(() => $('#splash').classList.contains('gone'), null, { timeout: 30000 });
    await zoom();
    await page.waitForTimeout(600);   // the loading screen's fade
    await settle();
    out.reloaded = { ...(await axis()), tab: await page.evaluate(() => tabSet().tpo), label: await page.evaluate(() => S.tpoSet.PocAxisLabel),
      profiles: await page.evaluate(() => S.tpo.profiles.map((p) => ({ live: p.live, poc: p.poc, ext: !!(p.poc_ext && p.poc_end > S.tpo.through) }))) };
    await page.screenshot({ path: `${shots}/tpo_poc_tag_live.png` });
  } catch (e) {
    out.error = e.stack || String(e);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
