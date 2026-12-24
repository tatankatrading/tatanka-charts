// The TPO Profile's stats and 50% line in Chrome through Playwright, for test_tpo_stats.py: the page of a sim server
// (port) with ES's stored minutes of 12 days (the last sessions' trades stored with their sides), a 30m ES chart with
// the TPO Profile on, saved with Show Developing on before the stats and the 50% line existed (they get the defaults),
// replayed from replayAt (epoch ms) of a stored day, so a developing profile is there at any time of day. drawTpo's
// horizontal lines and its text are recorded as the page draws them, with the price axis tags: the defaults, the poll
// between answers (/api/tpo/live), each setting changed (a redraw, the server not asked), Extend 50% Line on (the
// extended line and its tag), a replay step (the developing stats and 50% line move), and the settings dialog's Stats
// and Halfback rows. Screenshots in shots. Logs one JSON line ({ skip } when Playwright or its Chrome isn't there).
//     node tpo_stats_page.js <port> <screenshot dir> <replayAt> [playwright module]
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
    const asked = [];   // the TPO requests the page made: /api/tpo and /api/tpo/live
    page.on('request', (r) => { const u = new URL(r.url()); if (u.pathname.startsWith('/api/tpo') && !u.pathname.includes('alerts')) asked.push(u.pathname + u.search); });
    const BASE = `http://127.0.0.1:${port}`;
    const settle = () => page.evaluate(() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r))));
    const loaded = () => page.waitForFunction(() => typeof S !== 'undefined' && S.bars?.length > 5 && S.loadedSym === S.symbol, null, { timeout: 60000 });
    // The page's last drawTpo: each horizontal line it stroked, [x1, x2, y, color, width, dash], and each text it wrote,
    // [text, x, y, color, font, align, baseline] (drawTpo is a global of studies.js, a classic script: the wrapper records
    // what the canvas is asked to do, and draws it all the same).
    await page.addInitScript(() => {
      window.tpoStrokes = [];
      window.tpoTexts = [];
      const wrap = () => {
        const draw = window.drawTpo;
        if (typeof draw !== 'function' || draw.wrapped) return;
        window.drawTpo = function (c, ...rest) {
          const log = [], texts = [];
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
              if (k === 'fillText') return (s, x, y) => { if (s.length > 1) texts.push([s, x, y, t.fillStyle, t.font, t.textAlign, t.textBaseline]); t.fillText(s, x, y); };
              const v = t[k];
              return typeof v === 'function' ? v.bind(t) : v;
            },
            set(t, k, v) { t[k] = v; return true; },
          });
          const r = draw.call(this, rec, ...rest);
          window.tpoStrokes = log;
          window.tpoTexts = texts;
          return r;
        };
        window.drawTpo.wrapped = true;
      };
      document.addEventListener('DOMContentLoaded', wrap);
    });
    // What the page draws now: the profiles (their window, high and low, stats, where their lines start and the y of
    // their lowest row's bottom and of their 50% line as drawTpo rounds it), the strokes and texts, the TPO's tags.
    const state = () => page.evaluate(() => {
      axisStack.laid = false;
      axisStack.layout();
      const d = S.tpo, st = tpoPrim.getState();
      const X = (ms) => { const x = amtTimeX(chart.timeScale(), S.bars, ms, specSeconds(S.spec) * 1000); return x == null ? null : Math.round(x); };
      const Y = (p) => { const y = candles.priceToCoordinate(p); return y == null ? null : Math.round(y); };
      const mine = axisStack.owners.get(tpoPrim) || [];
      return {
        at: d?.at ?? null, through: d?.through ?? null, col: d?.col ?? null, latest: d ? X(d.through + d.col) : null,
        live: S.tpoLive, tick: inst().tick_size, up: C.up, down: C.down,
        profiles: d ? d.profiles.map((p) => {
          const hl = tpoHl(st, p);
          return { mode: p.mode, live: p.live, win: p.win, hl: p.hl, hlNow: hl, stats: p.stats, xL: X(p.x0), x0: p.x0, cols: p.cols,
            ext_end: p.ext_end, pocEnd: X(p.x0 + p.cols * d.col), extX: p.ext_end != null ? X(p.ext_end) : null,
            lowY: p.rows.length ? Y(p.rows[0][0] - p.step / 2) : null, hbY: hl ? Y((hl[0] + hl[1]) / 2) : null,
            lines: p.mode === 'L' ? tpoStatLines(st, p, S.tpoSet, 'text') : [] };
        }) : [],
        strokes: window.tpoStrokes, texts: window.tpoTexts, pane: chart.paneSize().width,
        hbWidth: (() => { const g = document.createElement('canvas').getContext('2d'); g.font = '10px Arial, sans-serif'; return g.measureText('HB 50%').width; })(),
        tags: mine.map((t) => ({ text: t.text(), back: t.backColor(), fg: t.textColor(), raw: t.raw(), visible: t.visible() })),
        set: Object.fromEntries(['ShowStats', 'StatsVolume', 'StatsDeltaVolume', 'StatsTrades', 'StatsDeltaTrades', 'StatsRange',
          'ShowHalfback', 'HalfbackColor', 'HalfbackWidth', 'HalfbackStyle', 'ExtendHalfback', 'TextColor'].map((k) => [k, S.tpoSet[k]])),
      };
    });
    const answerNow = () => page.evaluateHandle(() => S.tpo);
    const same = (prev) => page.evaluate((p) => S.tpo === p, prev);
    const zoom = (n) => page.evaluate((k) => chart.timeScale().setVisibleLogicalRange({ from: S.bars.length - k, to: S.bars.length + 6 }), n);
    const redraw = async () => { await page.evaluate(() => tpoPrim.update()); await settle(); await settle(); };
    const saved = { ShowLive: true };   // the chart's TPO settings as saved before the stats and the 50% line existed
    const set = async (more) => { await page.evaluate((o) => tabSetSave('tpo', o), { ...saved, ...more }); await redraw(); };

    await page.goto(`${BASE}/?symbol=ES`);
    await loaded();
    out.wrapped = await page.evaluate(() => !!drawTpo.wrapped);
    await page.evaluate(() => setSpec('30m'));
    await page.waitForFunction(() => S.spec === '30m' && S.loadedSym === S.symbol && S.bars?.length > 5, null, { timeout: 60000 });
    await page.evaluate((o) => tabSetSave('tpo', o), saved);
    out.saved = await page.evaluate(() => ({ tab: tabSet().tpo, ShowStats: S.tpoSet.ShowStats, ShowHalfback: S.tpoSet.ShowHalfback,
      ExtendHalfback: S.tpoSet.ExtendHalfback, HalfbackColor: S.tpoSet.HalfbackColor, HalfbackWidth: S.tpoSet.HalfbackWidth,
      HalfbackStyle: S.tpoSet.HalfbackStyle, lines: ['StatsVolume', 'StatsDeltaVolume', 'StatsTrades', 'StatsDeltaTrades', 'StatsRange'].map((k) => S.tpoSet[k]) }));
    // the TPO Profile alone (the NinjaTrader chart set off: its tags and tables would crowd the screenshots)
    await page.evaluate(() => {
      for (const k of NT_CHART_SET) if (S.st[k]) { S.st[k] = false; studiesChanged(k); }
      if (!S.st.tpo) { S.st.tpo = true; studiesChanged('tpo'); }
    });
    // ---- the settings dialog: the Stats and Halfback (50% Line) groups after Visuals ----
    await page.evaluate(() => openInd('tpo'));
    await page.waitForSelector('.set[data-name="ShowStats"]', { timeout: 10000 });
    out.dialog = await page.evaluate(() => {
      const groups = [...document.querySelectorAll('details[data-group]')].filter((d) => d.querySelector('.set[data-name="ShowStats"]')
        || d.querySelector('.set[data-name="FilterByTime"]') || d.querySelector('.set[data-name="ShowHalfback"]') || d.querySelector('.set[data-name="ExtendVa"]')
        || d.querySelector('.set[data-name="LetterDays"]'));
      const rows = (g) => [...g.querySelectorAll('.set')].map((r) => {
        const box = r.querySelector('input[type=checkbox]'), sel = r.querySelector('select'), inp = r.querySelector('input:not([type=checkbox])');
        return { name: r.dataset.name, label: r.querySelector('label').textContent, value: box ? box.checked : sel ? sel.value : inp ? inp.value : null };
      });
      return groups.map((g) => ({ group: g.dataset.group, rows: rows(g) }));
    });
    await page.evaluate(() => document.querySelector('.set[data-name="ShowStats"]').scrollIntoView({ block: 'start' }));
    await settle();
    await page.screenshot({ path: `${shots}/tpo_stats_settings.png` });
    await page.keyboard.press('Escape');
    // ---- replay from replayAt: the developing profile, the sessions before it done ----
    await page.evaluate((at) => replayStart(at), Number(replayAt));
    await page.waitForFunction(() => S.replay && !S.replay.busy && S.replay.idx > 0 && S.tpo?.profiles?.some((p) => p.live && p.stats) && !tpoBusy,
      null, { timeout: 60000 });
    await zoom(70);
    await redraw();
    out.first = await state();
    // the poll between answers: the developing profile's stats from /api/tpo/live, of its window
    await page.waitForFunction(() => S.tpoLive != null, null, { timeout: 15000 });
    await redraw();
    out.polled = await state();
    await page.screenshot({ path: `${shots}/tpo_stats_two_sessions.png` });
    // close-ups of the two sessions' profiles: each from above its 50% line to under its stats
    const box = await page.evaluate(() => ({ ...$('#chart').getBoundingClientRect().toJSON(), left: chart.priceScale('left').width() }));
    for (const [i, p] of out.polled.profiles.filter((q) => q.mode === 'L').slice(-2).entries()) {
      const top = Math.max(0, p.hbY - 60), left = Math.max(0, p.xL - 20);
      await page.screenshot({ path: `${shots}/tpo_stats_closeup_${i + 1}.png`,
        clip: { x: box.x + box.left + left, y: box.y + top, width: 240, height: Math.min(Math.max(p.lowY + 90 - top, 120), box.height - top) } });
    }
    await zoom(150);
    await redraw();
    out.wide = await state();
    await page.screenshot({ path: `${shots}/tpo_stats_four_sessions.png` });
    await zoom(70);
    // ---- each setting: a redraw, the server not asked again ----
    const prev = await answerNow();
    const before = asked.filter((u) => u.startsWith('/api/tpo?')).length;
    out.changes = {};
    for (const [name, more] of [['statsOff', { ShowStats: false }], ['noDeltaTrades', { StatsDeltaTrades: false }],
      ['onlyRange', { StatsVolume: false, StatsDeltaVolume: false, StatsTrades: false, StatsDeltaTrades: false }],
      ['hbOff', { ShowHalfback: false }], ['hbStyled', { HalfbackColor: '#00ff00', HalfbackWidth: 3, HalfbackStyle: 'Solid' }],
      ['hbDotted', { HalfbackStyle: 'Dotted', HalfbackWidth: 2 }], ['extended', { ExtendHalfback: true }],
      ['extendedOff', { ExtendHalfback: true, ShowHalfback: false }], ['defaults', {}]]) {
      await set(more);
      out.changes[name] = { ...(await state()), same: await same(prev) };
      if (name === 'extended') await page.screenshot({ path: `${shots}/tpo_stats_extended.png` });
    }
    await settle();
    out.askedAgain = asked.filter((u) => u.startsWith('/api/tpo?')).length - before;
    out.liveAsked = asked.filter((u) => u.startsWith('/api/tpo/live?'));
    // ---- a replay step: the next bar closes, the developing profile's stats and 50% line move with it ----
    await page.evaluate(() => replayStep());
    await page.waitForFunction((p) => S.tpo && S.tpo !== p && !tpoBusy, prev, { timeout: 30000 });
    await redraw();
    out.stepped = await state();
    await page.screenshot({ path: `${shots}/tpo_stats_stepped.png` });
  } catch (e) {
    out.error = e.stack || String(e);
  } finally {
    await browser.close();
  }
  console.log(JSON.stringify(out));
})();
