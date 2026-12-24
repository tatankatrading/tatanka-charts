// The TPO Profile's prior POC alert (a Tatanka Charts addition) in Chrome through Playwright, for test_tpo_alert_page.py:
// the page of a sim server (port) with ES's stored minutes of 12 days. A 30m ES chart with the TPO Profile on, its Studies
// row opened: the box off by default; ticked, the server's alert on this chart's bars and settings and the panel saying
// the POC it watches (the chart's own profile's); a screenshot of the panel. A reload keeps it; another TPO setting on this
// chart says it runs on another chart's; a 1D chart can't switch it on; unticked, it is off on the server. Logs one JSON
// line ({ skip } when Playwright or its Chrome isn't there).
//     node tpo_alert_page.js <port> <screenshot dir> [playwright module]
'use strict';
const [port, shots, PW] = process.argv.slice(2);
let chromium;
try { ({ chromium } = require(PW || 'playwright')); } catch (e) { console.log(JSON.stringify({ skip: `no Playwright (${e.message.split('\n')[0]})` })); process.exit(0); }
const out = { errors: [], toasts: [] };

(async () => {
  let browser;
  try { browser = await chromium.launch(); } catch (e) { console.log(JSON.stringify({ skip: `no Chrome for Playwright (${e.message.split('\n')[0]})` })); return; }
  try {
    const ctx = await browser.newContext({ viewport: { width: 1400, height: 900 }, serviceWorkers: 'block', timezoneId: 'America/Chicago' });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => out.errors.push(e.message));
    const BASE = `http://127.0.0.1:${port}`;
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    const server = () => page.evaluate(async (b) => (await (await fetch(`${b}/api/tpo/alerts?symbol=ES`)).json()).alerts.ES || null, BASE);
    const load = async (spec) => {
      await page.waitForFunction((s) => typeof S !== 'undefined' && S.spec === s && S.loadedSym === S.symbol && S.bars?.length > 5, spec, { timeout: 60000 });
    };
    const panel = () => page.evaluate(() => ({ box: $('#tpo-alert').checked, shown: !!$('#tpo-alert')?.offsetParent,
      label: $('#tpo-alert').closest('label').textContent.trim(), info: $('#tpo-info').textContent, alert: $('#tpo-alert-info').textContent }));
    const openPanel = async () => {
      await page.evaluate(() => openSt(true));
      if (!(await page.evaluate(() => !!$('#tpo-alert')?.offsetParent))) await page.click('#st-list .st-row[data-id="tpo"] .st-name');
      await page.waitForFunction(() => !!$('#tpo-alert')?.offsetParent, null, { timeout: 10000 });
    };
    page.on('console', (m) => { if (m.type() === 'error') out.errors.push(`console: ${m.text()}`); });

    // every toast the page shows (the chart's own come and go beside the alert's)
    const toasts = () => page.evaluate(() => {
      if (!window.toastsSeen) {
        window.toastsSeen = [];
        new MutationObserver(() => window.toastsSeen.push($('#toast').textContent)).observe($('#toast'), { childList: true, characterData: true, subtree: true });
      }
      return window.toastsSeen.splice(0);
    });
    await page.goto(`${BASE}/?symbol=ES`);
    await page.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 5 && S.loadedSym === S.symbol, null, { timeout: 60000 });
    await toasts();
    await page.evaluate(() => setSpec('30m'));
    await load('30m');
    await page.evaluate(() => { if (!S.st.tpo) { S.st.tpo = true; studiesChanged('tpo'); } });
    await page.waitForFunction(() => S.tpo?.profiles?.length >= 3, null, { timeout: 60000 });
    await openPanel();
    out.before = { panel: await panel(), server: await server() };
    // ---- ticked: on the server with this chart's bars, hours and TPO settings, the panel says the POC it watches ----
    await page.click('#tpo-alert');
    await page.waitForFunction(() => S.tpoAlerts.ES?.on && (S.tpoAlerts.ES.poc != null || (S.tpoAlerts.ES.why && S.tpoAlerts.ES.why !== 'working it out')),
      null, { timeout: 30000 });
    await settle();
    out.on = { panel: await panel(), server: await server(), toasts: await toasts() };
    // the chart's own profile of the session watched (its first bar's open is x0: a bar before its first close)
    out.chart = await page.evaluate(() => {
      const a = S.tpoAlerts.ES, p = S.tpo.profiles.find((x) => x.x0 === a.from - 30 * 60_000);
      return { poc: p ? p.poc : null, live: p ? p.live : null, saved: S.tpo.profiles.filter((x) => !x.live).map((x) => [x.x0, x.poc]), now: Date.now() };
    });
    await page.evaluate(() => $('#st-list .st-row[data-id="tpo"]').scrollIntoView({ block: 'center' }));
    await settle();
    await page.locator('#st-menu').screenshot({ path: `${shots}/tpo_alert_panel.png` });
    await page.screenshot({ path: `${shots}/tpo_alert_chart.png` });
    // ---- a reload: still on (the server's) ----
    await page.reload();
    await page.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 5 && S.loadedSym === S.symbol, null, { timeout: 60000 });
    await toasts();
    await page.waitForFunction(() => S.tpoAlerts.ES?.on && S.tpo?.profiles?.length >= 3, null, { timeout: 60000 });
    await openPanel();
    await settle();
    out.reloaded = await panel();
    // ---- this chart's Block Size changed: the panel says it runs on another chart's settings ----
    await page.evaluate(() => tabSetSave('tpo', { BlockMinutes: 15 }));
    await page.waitForFunction(() => /another chart/.test($('#tpo-alert-info').textContent), null, { timeout: 10000 });
    out.other = await panel();
    await page.evaluate(() => tabSetSave('tpo', {}));
    await page.waitForFunction(() => !/another chart/.test($('#tpo-alert-info').textContent), null, { timeout: 10000 });
    // ---- a 1D chart: off works, on is refused (the box back off) ----
    await page.evaluate(() => setSpec('1D'));
    await load('1D');
    await openPanel();
    await page.click('#tpo-alert');   // off
    await page.waitForFunction(() => S.tpoAlerts.ES && !S.tpoAlerts.ES.on, null, { timeout: 10000 });
    out.daily_off = { panel: await panel(), server: await server() };
    await toasts();
    await page.click('#tpo-alert');   // on: refused
    await page.waitForTimeout(400);
    out.daily_on = { panel: await panel(), server: await server(), toasts: await toasts() };
    // ---- back on the 30m chart: on, then off ----
    await page.evaluate(() => setSpec('30m'));
    await load('30m');
    await openPanel();
    await page.click('#tpo-alert');
    await page.waitForFunction(() => S.tpoAlerts.ES?.on && S.tpoAlerts.ES.poc != null, null, { timeout: 30000 });
    out.again = await server();
    await page.click('#tpo-alert');
    await page.waitForFunction(() => S.tpoAlerts.ES && !S.tpoAlerts.ES.on, null, { timeout: 10000 });
    out.off = { panel: await panel(), server: await server() };
  } catch (e) {
    out.error = e.stack || String(e);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
