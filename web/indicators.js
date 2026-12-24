/* The Indicators dialog, laid out like NinjaTrader's: the Tatanka indicators on the left (a box shows or hides
   each), every property of the selected one on the right in its NinjaTrader groups, each group collapsible, with
   NinjaTrader's defaults. Edits stay in a draft until Apply or OK; the server keeps only what differs.
   Each indicator is an adapter from app.js: { key, title, version, shown(), show(on), schema(), defaults() (what a
   chart starts from), ntDefaults() (NinjaTrader's), overrides() (the chart's changes from defaults()), perSymbol(),
   save(draft, symbolDraft), applyAll(draft), colorFormat ('argb' for the AMT Toolkit, else 'hex'), sharedNames (a Set:
   the settings that are not a chart's own, such as the alert switches and the levels file; optional), symbolShared (a
   Set: those of them that are the same on every chart of the symbol, such as the AMT Toolkit's alert settings and Gap
   Analysis' alert switches; optional), allNote() (what Apply to all charts' question adds; optional) }. The settings are each chart's; Apply to all charts puts the
   shown ones on every chart (env.allCharts). The standard indicators (EMA, RSI, ...) are one adapter per copy on the
   chart, with std: true (their defaults are this app's, not NinjaTrader's: defaultsName), allMessage() (Apply to all
   charts' question) and three more kinds of setting: plot (a line, histogram, dots or candles: shown, color, opacity,
   width, line style), fill (shown, color, opacity) and levels (a list of horizontal lines, each its value, color,
   opacity, width, line style, shown; added and removed here). The Opening range and session levels study adds two: a
   plot with nocolor (its color is another setting's) or text (a label typed beside it), and orwins (its windows: each
   shown, its minutes, where it starts, its color; added and removed here). */
'use strict';

const IND_DASHES = ['Solid', 'Dash', 'Dot', 'DashDot', 'DashDotDot'];
const IND_STYLES = [['solid', 'Solid'], ['dashed', 'Dashed'], ['dotted', 'Dotted']];   // a standard indicator's line style

function createIndicatorsDialog(env) {
  const dlg = env.root, $q = (s) => dlg.querySelector(s);
  const list = $q('.ind-list'), body = $q('.ind-body'), search = $q('.ind-q');
  const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);
  const D = { key: null, drafts: {}, symDrafts: {}, sym: null, shown: '', open: JSON.parse(env.local.get('indOpen', '{}') || '{}') };

  const ad = (k = D.key) => env.adapters().find((a) => a.key === k);
  const draft = (k = D.key) => (D.drafts[k] ??= { ...(ad(k).overrides() || {}) });
  // A symbol's own settings: the draft keeps only what was edited, and for the symbol the dialog shows (D.sym). The rest
  // shows as the symbol has it now, so a value that loads after the dialog opened is neither hidden nor saved over.
  const symDraft = (k = D.key) => {
    if (D.symDrafts[k]?.sym !== D.sym) D.symDrafts[k] = { sym: D.sym, v: {} };
    return D.symDrafts[k].v;
  };
  // What Apply saves of them: the symbol's values with the edits on top, or null if none were edited. Edits made while
  // the dialog showed another symbol (the chart switched since) are not saved onto this one.
  function symSave(a) {
    const s = D.symDrafts[a.key];
    return s && s.sym === env.symbol() && Object.keys(s.v).length ? { ...(a.perSymbol() || {}), ...s.v } : null;
  }
  const isSym = (a, name) => (a.symbolNames || []).includes(name);
  function value(a, x) {
    if (isSym(a, x.name)) {
      const s = symDraft(a.key), now = a.perSymbol() || {};
      return x.name in s ? s[x.name] : x.name in now ? now[x.name] : (a.symbolDefault?.(x.name) ?? a.defaults()[x.name]);
    }
    const d = draft(a.key);
    return x.name in d ? d[x.name] : a.defaults()[x.name];
  }
  function setValue(a, x, v) {
    if (isSym(a, x.name)) { symDraft(a.key)[x.name] = v; return; }
    const d = draft(a.key);
    if (JSON.stringify(v) === JSON.stringify(a.defaults()[x.name])) delete d[x.name]; else d[x.name] = v;
  }
  const ntDef = (a, name) => (a.ntDefaults ? a.ntDefaults() : a.defaults())[name];
  const defName = (a) => a.defaultsName || "NinjaTrader's defaults";   // what the marks and Reset go back to
  // changed from NinjaTrader's default (not from where the chart started): what the marks and counts show
  const changed = (a, x) => (isSym(a, x.name) ? false : JSON.stringify(value(a, x)) !== JSON.stringify(ntDef(a, x.name)));
  const nChanged = (a) => (a.schema() || []).filter((x) => changed(a, x)).length;
  // What the dialog shows (D.shown, as last drawn or edited): refresh() redraws only when that changed, since a box
  // keeps what is typed only on 'change' and a redraw for nothing (the same levels or block again) would drop it.
  // another of a study taken off (unticked here, or by another chart of the layout) has no adapter now: its drafts go,
  // and the dialog shows the first one instead
  const prune = () => {
    const keys = new Set(env.adapters().map((a) => a.key));
    for (const k of Object.keys(D.drafts)) if (!keys.has(k)) delete D.drafts[k];
    for (const k of Object.keys(D.symDrafts)) if (!keys.has(k)) delete D.symDrafts[k];
    if (D.key && !keys.has(D.key)) D.key = env.adapters()[0]?.key ?? null;
  };
  const shownNow = () => {
    prune();
    const a = ad();
    return JSON.stringify([env.adapters().map((b) => [b.key, b.title, b.version, b.shown(), nChanged(b)]), a.note,
      (a.schema() || []).map((x) => [x, value(a, x), ntDef(a, x.name), defaultText(a, x)])]);
  };

  // ---- colors: '#rrggbb' (NinjaTrader brush, alpha separate) or the Toolkit's ARGB integers ----------------------------
  const argbHex = (c) => `#${((c >>> 0) & 0xffffff).toString(16).padStart(6, '0')}`;
  const argbOpacity = (c) => Math.round((((c >>> 0) >>> 24) & 255) / 255 * 100);
  const toArgb = (hex, pct) => ((Math.round(Math.min(100, Math.max(0, pct)) / 100 * 255) << 24) >>> 0) + parseInt(hex.slice(1), 16);

  // a color with opacity: '#rrggbbaa' (CSS order, alpha last), or '#rrggbb' when fully opaque
  const hexOpacity = (h) => (h.length === 9 ? Math.round(parseInt(h.slice(7), 16) / 255 * 100) : 100);
  const withOpacity = (hex, pct) => (pct >= 100 ? hex : `${hex}${Math.round(pct / 100 * 255).toString(16).padStart(2, '0')}`);

  // What another setting's change does to rows beside it: x.moves gives the settings that go with it (a size with its unit),
  // x.redo the rows drawn again; x.greyed says why a row's colors do nothing now, or ''.
  const getter = (a) => (name) => value(a, { name });
  function others(a, x, now, was) {
    for (const [k, nv] of Object.entries(x.moves?.(now, was, getter(a)) || {})) setValue(a, { name: k }, nv);
    for (const name of x.redo || []) {
      const y = (a.schema() || []).find((s) => s.name === name), row = body.querySelector(`.set[data-name="${name}"]`);
      if (!y || !row) continue;
      row.children[1].replaceWith(control(a, y, row));
      row.classList.toggle('changed', changed(a, y));
      row.classList.remove('bad');
    }
  }
  function control(a, x, row) {
    const v = value(a, x), done = (nv) => { const was = value(a, x); setValue(a, x, nv); row.classList.toggle('changed', changed(a, x)); row.classList.remove('bad'); others(a, x, nv, was); info(); };
    let c;
    if (x.type === 'bool') {
      c = el('input', { type: 'checkbox', checked: !!v });
      c.onchange = () => done(c.checked);
    } else if (x.choices) {
      c = el('select');
      c.append(...x.choices.map((o) => new Option(o, o)));
      if (x.custom) {   // and one to type (x.custom.check: its value, or what is wrong with it), as TradingView's custom intervals
        if (!x.choices.includes(v)) c.append(new Option(v, v));
        c.append(new Option(x.custom.label, x.custom.label));
      }
      c.value = v;
      let was = v;
      c.onchange = async () => {
        if (!x.custom || c.value !== x.custom.label) { was = c.value; done(c.value); return; }
        c.value = was;
        const text = await env.ask({ title: x.custom.title || x.label, value: '', ok: 'OK', placeholder: x.custom.placeholder || '', message: x.custom.message || '' });
        if (text == null || !String(text).trim()) return;
        const r = x.custom.check(text);
        if (r.error) { row.classList.add('bad'); env.toast(r.error); return; }
        if (![...c.options].some((o) => o.value === r.value)) c.insertBefore(new Option(r.value, r.value), c.lastChild);
        c.value = was = r.value;
        done(r.value);
      };
    } else if (x.type === 'int' || x.type === 'float') {
      c = el('input', { type: 'number', value: v, step: x.type === 'int' ? 1 : 'any' });
      if (x.min != null) c.min = x.min;
      if (x.max != null) c.max = x.max;
      c.onchange = () => {
        const n = Number(c.value), whole = x.type !== 'int' || Number.isInteger(n);
        if (c.value === '' || !Number.isFinite(n) || !whole || (x.min != null && n < x.min) || (x.max != null && n > x.max)) {
          row.classList.add('bad');
          env.toast(`${x.label}: ${x.type === 'int' ? 'a whole number' : 'a number'}${x.min != null ? ` from ${x.min}` : ''}${x.max != null ? ` to ${x.max}` : ''}`);
          return;
        }
        done(n);
      };
    } else if (x.type === 'color' && a.colorFormat === 'argb') {
      c = el('span', { className: 'col' });
      const pick = el('input', { type: 'color', value: argbHex(v) }), op = el('input', { type: 'number', min: 0, max: 100, step: 1, value: argbOpacity(v), title: 'Opacity %' });
      pick.setAttribute('aria-label', `${x.label} color`);
      op.setAttribute('aria-label', `${x.label} opacity, percent`);
      const set = () => done(toArgb(pick.value, Number(op.value) || 0));
      pick.onchange = set;
      op.onchange = set;
      c.append(pick, op, '%');
    } else if (x.type === 'color' && (x.none || x.default === 'transparent')) {   // NinjaTrader's Transparent: "None"
      c = el('span', { className: 'col' });
      const off = v === 'transparent', pick = el('input', { type: 'color', value: off ? '#000000' : v, disabled: off });
      const none = el('input', { type: 'checkbox', checked: off });
      pick.setAttribute('aria-label', `${x.label} color`);
      none.setAttribute('aria-label', `${x.label}: none (transparent)`);
      pick.onchange = () => done(pick.value);
      none.onchange = () => { pick.disabled = none.checked; done(none.checked ? 'transparent' : pick.value); };
      const lab = el('label', { className: 'chk' });
      lab.append(none, ' None');
      c.append(pick, lab);
    } else if (x.type === 'color' && x.alpha) {   // a brush with its opacity: '#rrggbb' opaque, else '#rrggbbaa'
      c = el('span', { className: 'col' });
      const pick = el('input', { type: 'color', value: v.slice(0, 7) }), op = el('input', { type: 'number', min: 0, max: 100, step: 1, value: hexOpacity(v), title: 'Opacity %' });
      pick.setAttribute('aria-label', `${x.label} color`);
      op.setAttribute('aria-label', `${x.label} opacity, percent`);
      pick.onchange = op.onchange = () => {
        const o = Number(op.value);
        if (!(Number.isInteger(o) && o >= 0 && o <= 100)) { row.classList.add('bad'); env.toast('Opacity 0 to 100'); return; }
        done(withOpacity(pick.value, o));
      };
      c.append(pick, op, '%');
    } else if (x.type === 'color') {
      const why = x.greyed?.(getter(a)) || '';
      c = el('input', { type: 'color', value: v, disabled: !!why, title: why });
      c.setAttribute('aria-label', `${x.label} color`);
      c.onchange = () => done(c.value);
    } else if (x.type === 'stroke') {   // NinjaTrader's Stroke: color, dash style, width (nowidth: another setting's), opacity
      c = el('span', { className: 'col' });
      const pick = el('input', { type: 'color', value: v.color }), dash = el('select'), w = el('input', { type: 'number', min: 0.5, max: 10, step: 0.5, value: v.width, title: 'Width', hidden: !!x.nowidth });
      const op = x.opacity ? el('input', { type: 'number', min: 0, max: 100, step: 1, value: v.opacity ?? 100, title: 'Opacity %' }) : null;
      dash.append(...IND_DASHES.map((o) => new Option(o, o)));
      dash.value = v.dash;
      pick.setAttribute('aria-label', `${x.label} color`);
      dash.setAttribute('aria-label', `${x.label} dash style`);
      w.setAttribute('aria-label', `${x.label} width`);
      op?.setAttribute('aria-label', `${x.label} opacity, percent`);
      const set = () => {
        const n = Number(w.value), o = op ? Number(op.value) : 100;
        if (!(n >= 0.5 && n <= 10)) { row.classList.add('bad'); env.toast('Width 0.5 to 10'); return; }
        if (!(Number.isInteger(o) && o >= 0 && o <= 100)) { row.classList.add('bad'); env.toast('Opacity 0 to 100'); return; }
        done({ color: pick.value, dash: dash.value, width: n, ...(op ? { opacity: o } : {}) });
      };
      pick.onchange = dash.onchange = w.onchange = set;
      c.append(pick, dash, w);
      if (op) { op.onchange = set; c.append(op, '%'); c.classList.add('wide'); }
    } else if (x.type === 'plot') {   // a standard indicator's plot: shown, color(s), opacity, width (dots: size), line style
      c = el('span', { className: 'col wide plot' });
      const box = el('input', { type: 'checkbox', checked: v.show !== false }), lab = el('label', { className: 'chk' });
      const pick = x.nocolor ? null : el('input', { type: 'color', value: v.color }), two = v.color2 != null ? el('input', { type: 'color', value: v.color2 }) : null;
      const txt = x.text ? el('input', { type: 'text', value: v.text ?? '', maxLength: 40, className: 'plot-txt', spellcheck: false, autocomplete: 'off', title: 'Its label on the chart' }) : null;
      const op = el('input', { type: 'number', min: 0, max: 100, step: 1, value: v.opacity ?? 100, title: 'Opacity %' });
      const lined = x.kind !== 'hist' && x.kind !== 'candle' && !x.noline, why = x.greyed?.(getter(a)) || '';
      for (const e of [pick, two]) if (e && why) Object.assign(e, { disabled: true, title: why });
      const w = lined ? el('input', { type: 'number', min: 1, max: 4, step: 1, value: v.width, title: x.kind === 'dots' ? 'Size' : 'Width' }) : null;
      const dash = lined && x.kind !== 'dots' ? el('select') : null;
      box.setAttribute('aria-label', `${x.label}: shown`);
      pick?.setAttribute('aria-label', `${x.label} color`);
      txt?.setAttribute('aria-label', `${x.label} label`);
      two?.setAttribute('aria-label', `${x.label} ${x.kind === 'candle' ? 'falling' : 'below zero'} color`);
      op.setAttribute('aria-label', `${x.label} opacity, percent`);
      w?.setAttribute('aria-label', `${x.label} ${x.kind === 'dots' ? 'size' : 'width'}`);
      if (dash) {
        dash.append(...IND_STYLES.map(([k, t]) => new Option(t, k)));
        dash.value = v.dash;
        dash.setAttribute('aria-label', `${x.label} line style`);
      }
      const set = () => {
        const o = Number(op.value), n = w ? Number(w.value) : v.width;
        if (!(Number.isInteger(o) && o >= 0 && o <= 100)) { row.classList.add('bad'); env.toast('Opacity 0 to 100'); return; }
        if (!(Number.isInteger(n) && n >= 1 && n <= 4)) { row.classList.add('bad'); env.toast(`${x.kind === 'dots' ? 'Size' : 'Width'} 1 to 4`); return; }
        done({ ...v, show: box.checked, color: pick ? pick.value : v.color, ...(two ? { color2: two.value } : {}), opacity: o, width: n, ...(dash ? { dash: dash.value } : {}),
          ...(txt ? { text: txt.value.trim().slice(0, 40) } : {}) });
      };
      for (const e of [box, pick, two, op, w, dash, txt]) if (e) e.onchange = set;
      lab.append(box, el('span', { className: 'shw', textContent: ' Show' }));
      c.append(lab, ...(pick ? [pick] : []), ...(two ? [two] : []), op, '%', ...(w ? [w, x.kind === 'dots' ? 'size' : 'px'] : []), ...(dash ? [dash] : []), ...(txt ? [txt] : []));
    } else if (x.type === 'fill') {   // a fill: shown, color, opacity
      c = el('span', { className: 'col' });
      const box = el('input', { type: 'checkbox', checked: !!v.show }), lab = el('label', { className: 'chk' });
      const pick = el('input', { type: 'color', value: v.color }), op = el('input', { type: 'number', min: 0, max: 100, step: 1, value: v.opacity, title: 'Opacity %' });
      box.setAttribute('aria-label', `${x.label}: shown`);
      pick.setAttribute('aria-label', `${x.label} color`);
      op.setAttribute('aria-label', `${x.label} opacity, percent`);
      box.onchange = pick.onchange = op.onchange = () => {
        const o = Number(op.value);
        if (!(Number.isInteger(o) && o >= 0 && o <= 100)) { row.classList.add('bad'); env.toast('Opacity 0 to 100'); return; }
        done({ show: box.checked, color: pick.value, opacity: o });
      };
      lab.append(box, el('span', { className: 'shw', textContent: ' Show' }));
      c.append(lab, pick, op, '%');
    } else if (x.type === 'levels') {   // horizontal lines: each its shown, value, color, opacity, width, style; + Add, ✕
      c = el('div', { className: 'lvls' });
      const list = (v || []).map((lv) => ({ ...lv }));
      const draw = () => {
        const save = () => done(list.map((lv) => ({ ...lv })));
        c.replaceChildren(...list.map((lv, i) => {
          const r = el('div', { className: 'lvl' }), name = `Level ${i + 1}`;
          const box = el('input', { type: 'checkbox', checked: lv.show !== false }), val = el('input', { type: 'number', step: 'any', value: lv.value });
          const pick = el('input', { type: 'color', value: lv.color }), op = el('input', { type: 'number', min: 0, max: 100, step: 1, value: lv.opacity, title: 'Opacity %' });
          const w = el('input', { type: 'number', min: 1, max: 4, step: 1, value: lv.width, title: 'Width' }), dash = el('select');
          const del = el('button', { type: 'button', className: 'lvl-x', textContent: '✕', title: 'Remove this level' });
          dash.append(...IND_STYLES.map(([k, t]) => new Option(t, k)));
          dash.value = lv.dash;
          box.setAttribute('aria-label', `${name}: shown`);
          val.setAttribute('aria-label', `${name} value`);
          pick.setAttribute('aria-label', `${name} color`);
          op.setAttribute('aria-label', `${name} opacity, percent`);
          w.setAttribute('aria-label', `${name} width`);
          dash.setAttribute('aria-label', `${name} line style`);
          del.setAttribute('aria-label', `Remove level ${lv.value}`);
          const set = () => {
            const n = Number(val.value), o = Number(op.value), ww = Number(w.value);
            if (val.value === '' || !Number.isFinite(n)) { row.classList.add('bad'); env.toast(`${name}: a number`); return; }
            if (!(Number.isInteger(o) && o >= 0 && o <= 100)) { row.classList.add('bad'); env.toast('Opacity 0 to 100'); return; }
            if (!(Number.isInteger(ww) && ww >= 1 && ww <= 4)) { row.classList.add('bad'); env.toast('Width 1 to 4'); return; }
            list[i] = { ...lv, value: n, show: box.checked, color: pick.value, opacity: o, width: ww, dash: dash.value };
            save();
          };
          for (const e of [box, val, pick, op, w, dash]) e.onchange = set;
          del.onclick = () => { list.splice(i, 1); save(); draw(); };
          const lab = el('label', { className: 'chk' });
          lab.append(box);
          r.append(lab, val, pick, op, el('span', { className: 'unit', textContent: '%' }), w, el('span', { className: 'unit', textContent: 'px' }), dash, del);
          return r;
        }), (() => {
          const add = el('button', { type: 'button', className: 'link lvl-add', textContent: '+ Add level', disabled: list.length >= (x.max || 12) });
          add.onclick = () => {   // a new one at the middle of the others (or 0), as the last one looks
            const vals = list.map((lv) => lv.value), last = list[list.length - 1] || x.newLevel || {};
            list.push({ color: '#787b86', dash: 'dashed', width: 1, opacity: 100, ...last, show: true,
              value: vals.length ? Number(((Math.max(...vals) + Math.min(...vals)) / 2).toFixed(4)) : 0 });
            save();
            draw();
            c.querySelector('.lvl:last-of-type input[type=number]')?.focus();
          };
          return add;
        })());
      };
      draw();
    } else if (x.type === 'orwins') {   // opening range windows: each shown, its minutes, its start, its color; + Add, ✕
      c = el('div', { className: 'lvls orwins' });
      const list = (v || []).map((w) => ({ ...w })), presets = x.presets || [5, 15, 30, 60];
      const draw = () => {
        const save = () => done(list.map((w) => ({ ...w })));
        c.replaceChildren(...list.map((w, i) => {
          const r = el('div', { className: 'lvl' }), name = `Window ${i + 1}`, ends = x.ends || [], starts = x.starts || [['rth', 'RTH open'], ['globex', 'Globex open'], ['custom', 'Time (CT)']];
          const custom = !w.to && !presets.includes(w.min), fixed = starts.some(([k]) => k === w.start);
          const box = el('input', { type: 'checkbox', checked: w.on !== false }), len = el('select'), mins = el('input', { type: 'number', min: 1, max: x.max || 1380, step: 1, value: w.min, title: 'Minutes', hidden: !custom });
          const at = el('select'), time = el('input', { type: 'time', value: /^\d\d:\d\d$/.test(w.start) ? w.start : '09:30', step: 60, hidden: !/^\d\d:\d\d$/.test(w.start), title: 'Start, CT' });
          const pick = el('input', { type: 'color', value: w.color }), nm = el('input', { type: 'text', value: w.name || '', placeholder: 'Name', maxLength: 16, style: 'width:90px', title: 'Its name on the chart (empty: OR and its length)' });
          const del = el('button', { type: 'button', className: 'lvl-x', textContent: '✕', title: 'Remove this window' });
          len.append(...presets.map((m) => new Option(`${m} min`, String(m))), new Option('Other…', 'other'), ...ends.map(([k, t]) => new Option(t, k)));
          len.value = w.to || (custom ? 'other' : String(w.min));
          at.append(...starts.map(([k, t]) => new Option(t, k)));
          at.value = fixed ? w.start : 'custom';
          for (const [e, what] of [[box, 'shown'], [len, 'length'], [mins, 'minutes'], [at, 'start'], [time, 'start time, CT'], [pick, 'color'], [nm, 'name']]) e.setAttribute('aria-label', `${name} ${what}`);
          del.setAttribute('aria-label', `Remove window ${i + 1}`);
          const set = () => {
            const to = ends.some(([k]) => k === len.value) ? len.value : '', m = to ? w.min : len.value === 'other' ? Number(mins.value) : Number(len.value), hm = time.value.slice(0, 5);
            mins.hidden = len.value !== 'other';
            time.hidden = at.value !== 'custom';
            if (!(Number.isInteger(m) && m >= 1 && m <= (x.max || 1380))) { row.classList.add('bad'); env.toast(`${name}: minutes, a whole number from 1 to ${x.max || 1380}`); return; }
            if (at.value === 'custom' && !/^\d\d:\d\d$/.test(hm)) { row.classList.add('bad'); env.toast(`${name}: a start time, HH:MM in CT`); return; }
            if (at.value === 'custom' && hm >= '16:00' && hm < '17:00') { row.classList.add('bad'); env.toast(`${name}: 16:00 to 17:00 CT is the daily break, nothing trades then`); return; }
            if (len.value === 'other' && presets.includes(m)) len.value = String(m);
            mins.value = m;
            const { name: _, to: __, ...rest } = w, next = { ...rest, on: box.checked, min: m, start: at.value === 'custom' ? hm : at.value, color: pick.value, ...(to ? { to } : {}), ...(nm.value.trim() ? { name: nm.value.trim() } : {}) };
            const why = x.bad?.(next);
            if (why) { row.classList.add('bad'); env.toast(`${name}: ${why}`); return; }
            list[i] = next;
            row.classList.remove('bad');
            save();
          };
          for (const e of [box, len, mins, at, time, pick, nm]) e.onchange = set;
          del.onclick = () => { list.splice(i, 1); save(); draw(); };
          const lab = el('label', { className: 'chk' });
          lab.append(box);
          r.append(lab, len, mins, at, time, pick, nm, del);
          return r;
        }), (() => {
          const add = el('button', { type: 'button', className: 'link lvl-add', textContent: '+ Add window', disabled: list.length >= (x.most || 6) });
          add.onclick = () => {   // the next preset not there yet, in the next color
            const m = presets.find((k) => !list.some((w) => w.min === k && w.start === 'rth')) ?? 15;
            list.push({ on: true, start: 'rth', min: m, color: (x.colors || [])[list.length % (x.colors || ['#26a69a']).length] || '#26a69a' });
            save();
            draw();
          };
          return add;
        })());
      };
      draw();
    } else if (x.type === 'font') {   // NinjaTrader's SimpleFont: family, size, Bold, Italic
      c = el('span', { className: 'col' });
      const fam = el('select'), size = el('input', { type: 'number', min: 6, max: 48, step: 1, value: v.size, title: 'Size' });
      const flag = (name, on) => {
        const box = el('input', { type: 'checkbox', checked: !!on }), lab = el('label', { className: 'chk' });
        box.setAttribute('aria-label', `${x.label} ${name.toLowerCase()}`);
        lab.append(box, ` ${name}`);
        return [box, lab];
      };
      const [bold, boldLab] = flag('Bold', v.bold), [italic, italicLab] = flag('Italic', v.italic);
      fam.append(...['Arial', 'Segoe UI', 'Consolas', 'Verdana', 'Tahoma'].map((o) => new Option(o, o)));
      if (![...fam.options].some((o) => o.value === v.family)) fam.append(new Option(v.family, v.family));
      fam.value = v.family;
      const set = () => {
        const n = Number(size.value);
        if (!(n >= 6 && n <= 48)) { row.classList.add('bad'); env.toast('Size 6 to 48'); return; }
        done({ family: fam.value, size: n, bold: bold.checked, italic: italic.checked });
      };
      fam.onchange = size.onchange = bold.onchange = italic.onchange = set;
      c.append(fam, size, 'pt', boldLab, italicLab);
      c.classList.add('wide');
    } else if (x.type === 'text' || x.name === 'lvl_text') {
      c = el('textarea', { value: v, spellcheck: false, rows: x.name === 'RowsBlock' || x.name === 'CustomLevels' ? 8 : 3 });
      c.onchange = () => done(c.value);
    } else {
      c = el('input', { type: 'text', value: v, spellcheck: false, autocomplete: 'off' });
      c.onchange = () => done(c.value);
    }
    if (c.tagName !== 'SPAN') c.id = `ind-${a.key}-${x.name}`;
    return c;
  }
  function defaultText(a, x) {
    const v = isSym(a, x.name) ? (a.symbolDefault?.(x.name) ?? a.defaults()[x.name]) : ntDef(a, x.name);
    if (x.type === 'color') return a.colorFormat === 'argb' ? `${argbHex(v)}, ${argbOpacity(v)}% opaque` : v === 'transparent' ? 'none' : x.alpha ? `${v.slice(0, 7)}, ${hexOpacity(v)}% opaque` : v;
    if (x.type === 'stroke') return `${v.color} ${v.dash}${x.nowidth ? '' : ` ${v.width}`}${x.opacity ? `, ${v.opacity ?? 100}% opaque` : ''}`;
    if (x.type === 'font') return `${v.family} ${v.size}${v.bold ? ' bold' : ''}${v.italic ? ' italic' : ''}`;
    if (x.type === 'plot') return `${v.show === false ? 'hidden, ' : ''}${x.nocolor ? '' : `${v.color}${v.color2 ? ` and ${v.color2}` : ''}, `}${v.opacity}% opaque${x.kind === 'hist' || x.kind === 'candle' || x.noline ? '' : `, ${x.kind === 'dots' ? 'size' : 'width'} ${v.width}${x.kind === 'dots' ? '' : `, ${v.dash}`}`}${x.text ? `, "${v.text ?? ''}"` : ''}`;
    if (x.type === 'orwins') return v.length ? v.map((w) => `${w.name ? `${w.name} ` : ''}${w.to ? '' : `${w.min} min `}${{ rth: 'RTH', globex: 'Globex', london: 'London' }[w.start] || w.start}${w.to ? ` ${(x.ends || []).find(([k]) => k === w.to)?.[1].toLowerCase().replace('rth', 'RTH').replace('london', 'London') || ''}` : ''}`).join(', ') : 'none';
    if (x.type === 'fill') return `${v.show ? 'shown' : 'hidden'}, ${v.color}, ${v.opacity}% opaque`;
    if (x.type === 'levels') return v.length ? v.map((lv) => lv.value).join(', ') : 'none';
    if (x.type === 'bool') return v ? 'on' : 'off';
    return String(v).length > 40 ? `${String(v).slice(0, 40)}…` : String(v) || 'empty';
  }

  // ---- left: the indicators ------------------------------------------------------------------------------------------
  function renderList() {
    list.replaceChildren(...env.adapters().map((a) => {
      const li = el('div', { className: 'ind-item' });
      li.classList.toggle('on', a.key === D.key);
      const box = el('input', { type: 'checkbox', checked: a.shown(), title: 'Show on the chart' });
      box.setAttribute('aria-label', `Show ${a.title}`);
      box.onclick = (e) => e.stopPropagation();
      box.onchange = () => a.show(box.checked);
      const name = el('span', { className: 'nm', textContent: a.title });
      const n = nChanged(a);
      const tag = el('small', { textContent: n ? `${n} changed` : a.version ? `v${a.version}` : '' });
      li.append(box, name, tag);
      li.onclick = () => select(a.key);
      return li;
    }));
    const sel = $q('.ind-pick');
    sel.replaceChildren(...env.adapters().map((a) => new Option(a.title, a.key)));
    sel.value = D.key;
  }

  // ---- right: the selected indicator's properties ------------------------------------------------------------------
  function renderBody() {
    const a = ad(), schema = a.schema() || [], groups = new Map();
    $q('.ind-all').hidden = !a.applyAll;   // another of an indicator on one chart (PVP 2): its settings are this chart's
    $q('.ind-reset').textContent = `Reset to ${a.std ? 'defaults' : 'NinjaTrader defaults'}`;
    if (D.sym !== null && D.sym !== env.symbol()) {   // the chart's symbol changed: edits of the last one's settings that
      // every chart of a symbol shares are not this one's (it shows its own), as a symbol's own settings
      for (const [k, d] of Object.entries(D.drafts)) {
        const b = ad(k);
        if (b?.symbolShared) D.drafts[k] = Object.fromEntries(Object.entries(d).filter(([n]) => !b.symbolShared.has(n)));
      }
    }
    D.sym = env.symbol();   // the symbol whose own settings it shows
    for (const x of schema) { if (!groups.has(x.group)) groups.set(x.group, []); groups.get(x.group).push(x); }
    const open = D.open[a.key] || {};
    $q('.ind-title').textContent = `${a.title}${a.version ? ` v${a.version}` : ''}`;
    $q('.ind-note').textContent = a.note || '';
    body.replaceChildren(...[...groups].map(([g, items]) => {
      const det = el('details'), sum = el('summary', { textContent: g });
      det.dataset.group = g;
      det.open = open[g] !== false;   // NinjaTrader shows its groups expanded
      det.ontoggle = () => { (D.open[a.key] ??= {})[g] = det.open; env.local.set('indOpen', JSON.stringify(D.open)); };
      det.append(sum, ...items.map((x) => {
        const row = el('div', { className: 'set' });
        row.dataset.name = x.name;
        row.dataset.text = `${g} ${x.label} ${x.description || ''} ${x.name}`.toLowerCase();
        const lab = el('label', { textContent: x.label, title: x.description || '' });
        if (isSym(a, x.name) || a.symbolShared?.has(x.name)) lab.append(el('em', { className: 'sym', textContent: ` (${a.symbolLabel?.() ?? env.symbol()})` }));
        const ctl = control(a, x, row);
        lab.htmlFor = ctl.id || '';
        const undo = el('button', { type: 'button', className: 'undo', textContent: '↺', title: `Back to ${a.std ? 'the default' : "NinjaTrader's default"} (${defaultText(a, x)})` });
        undo.setAttribute('aria-label', `Reset ${x.label}`);
        undo.onclick = () => {
          const was = value(a, x);
          if (isSym(a, x.name)) symDraft(a.key)[x.name] = a.symbolDefault?.(x.name) ?? a.defaults()[x.name];
          else setValue(a, x, ntDef(a, x.name));
          row.children[1].replaceWith(control(a, x, row));
          row.classList.remove('changed', 'bad');
          others(a, x, value(a, x), was);
          info();
        };
        row.classList.toggle('changed', changed(a, x));
        row.append(lab, ctl, undo);
        if (x.description) row.append(el('small', { textContent: x.description }));
        return row;
      }));
      return det;
    }));
    filter();
    info();
    renderTpl();
  }
  function info() {
    const a = ad(), n = nChanged(a);
    $q('.ind-info').textContent = n ? `${n} changed from ${defName(a)}` : `All at ${defName(a)}`;
    body.querySelectorAll('details').forEach((d) => {
      const k = d.querySelectorAll('.set.changed').length, sum = d.querySelector('summary');
      sum.querySelector('.chg')?.remove();
      if (k) sum.append(el('span', { className: 'chg', textContent: `${k} changed` }));
    });
    const item = list.querySelector('.ind-item.on small');
    if (item) item.textContent = n ? `${n} changed` : a.version ? `v${a.version}` : '';
    D.shown = shownNow();
  }
  function filter() {
    const q = search.value.trim().toLowerCase();
    body.querySelectorAll('details').forEach((d) => {
      let any = false;
      d.querySelectorAll('.set').forEach((r) => { const on = !q || r.dataset.text.includes(q); r.hidden = !on; any ||= on; });
      d.hidden = !any;
      if (q && any) d.open = true;
    });
  }
  // Presets, NinjaTrader's "Save as template": this indicator's settings under a name, on every device. Loading one
  // fills the dialog; Apply or OK uses it. Only the chart's own: the settings charts share (the alert switches, every
  // chart of the symbol's; the levels file, every chart's) are not saved in one and stay as they are when one loads.
  // (Chart and indicator templates are the chart's, in its own menus.) A standard indicator's adapter can give some of its
  // own first (builtins(): [{name, settings}], TradingView's Keltner), loaded over what the dialog shows.
  // presets by the kind ('pvp' for PVP 2 too): every one of a study shares them
  const presetKind = () => `ind:${ad()?.presetKey || D.key}`;
  const presetPart = (a, d, shared = false) => Object.fromEntries(Object.entries(d || {}).filter(([k]) => !!a.sharedNames?.has(k) === shared));
  function renderTpl() {
    const sel = $q('.ind-tpl'), T = env.templates?.();
    if (!sel || !T || !D.key) return;
    const kind = presetKind(), names = T.names(kind), own = ad()?.builtins?.() || [];
    sel.replaceChildren(new Option('Presets ▾', ''), ...own.map((b, i) => new Option(`Load: ${b.name}`, `b:${i}`)), ...names.map((n) => new Option(`Load: ${n}`, `a:${n}`)),
      new Option('Save as preset…', 's'), ...names.map((n) => new Option(`Delete: ${n}`, `d:${n}`)));
    sel.value = '';
  }
  $q('.ind-tpl').onchange = async (e) => {
    const v = e.target.value, T = env.templates?.(), kind = presetKind();
    e.target.value = '';
    if (!v || !T) return;
    try {
      if (v === 's') {
        const name = (await env.ask({ title: `Save ${ad().title} settings as a preset`, value: '', ok: 'Save', placeholder: 'e.g. ES scalping', names: T.names(kind) }))?.trim().slice(0, 40);
        if (!name) return;
        await T.save(kind, name, { settings: presetPart(ad(), draft()) });
        env.toast(`Preset "${name}" saved on every device`);
      } else if (v.startsWith('b:')) {
        const b = ad().builtins?.()[Number(v.slice(2))];
        if (!b) return;
        D.drafts[D.key] = { ...draft(), ...b.settings };
        renderList();
        renderBody();
        env.toast(`${b.name}: Apply or OK uses them`);
      } else if (v.startsWith('a:')) {
        // not a symbol's own (a Level Lines 2 preset holds that one's range and levels, the first one's are the symbol's)
        const got = Object.entries(presetPart(ad(), T.data(kind, v.slice(2))?.settings)).filter(([k]) => !isSym(ad(), k));
        D.drafts[D.key] = { ...presetPart(ad(), draft(), true), ...Object.fromEntries(got) };
        renderList();
        renderBody();
        env.toast('Loaded: Apply or OK uses it');
      } else if (v.startsWith('d:')) await T.del(kind, v.slice(2));
    } catch (err) { env.fail(err); }
    renderTpl();
  };
  function select(key) {
    D.key = key;
    env.local.set('indKey', key);
    renderList();
    renderBody();
  }
  function setAll(open) {
    body.querySelectorAll('details').forEach((d) => { d.open = open; });
  }

  async function apply(close) {
    if (body.querySelector('.set.bad')) { env.toast('Fix the settings marked in red first'); return; }
    const keys = new Set([...Object.keys(D.drafts), ...Object.keys(D.symDrafts)]);
    const btns = dlg.querySelectorAll('.ind-apply, .ind-ok');
    btns.forEach((b) => { b.disabled = true; });
    try {
      for (const k of keys) {
        const a = ad(k);
        if (!a) continue;   // taken off since
        const same = (x, y) => JSON.stringify(x || {}) === JSON.stringify(y || {});
        const d = D.drafts[k], s = symSave(a);
        if ((d && !same(d, a.overrides())) || (s && !same(s, a.perSymbol()))) await a.save(d ?? a.overrides(), s);
      }
      D.drafts = {};
      D.symDrafts = {};
      if (close) open(false);
      else { renderList(); renderBody(); }
      env.toast('Settings applied');
    } catch (e) {
      env.fail(e);
      const x = (ad().schema() || []).find((s) => e.message.startsWith(s.label) || e.message.includes(`Invalid ${s.label}`));
      if (x) body.querySelector(`.set[data-name="${x.name}"]`)?.classList.add('bad');
    } finally { btns.forEach((b) => { b.disabled = false; }); }
  }
  function open(on, key) {
    dlg.hidden = !on;
    if (!on) { D.drafts = {}; D.symDrafts = {}; return; }
    const keys = env.adapters().map((a) => a.key);
    D.key = keys.includes(key) ? key : keys.includes(env.local.get('indKey', '')) ? env.local.get('indKey', '') : keys[0];
    search.value = '';
    renderList();
    renderBody();
    if (window.innerWidth >= 760) search.focus();
  }

  search.oninput = filter;
  $q('.ind-pick').onchange = (e) => select(e.target.value);
  $q('.ind-expand').onclick = () => setAll(true);
  $q('.ind-collapse').onclick = () => setAll(false);
  $q('.ind-reset').onclick = () => {   // NinjaTrader's defaults, whatever the chart started from
    const a = ad(), d = {};
    for (const x of a.schema() || []) {
      if (!isSym(a, x.name) && JSON.stringify(ntDef(a, x.name)) !== JSON.stringify(a.defaults()[x.name])) d[x.name] = ntDef(a, x.name);
    }
    D.drafts[D.key] = d;
    renderBody();
    renderList();
  };
  // These settings (as shown, applied or not) on every chart: each tab of every chart, layout and workspace.
  $q('.ind-all').onclick = async () => {
    if (body.querySelector('.set.bad')) { env.toast('Fix the settings marked in red first'); return; }
    const a = ad();
    if (!a.applyAll || !env.allCharts) return;
    const ok = await env.ask({ title: `${a.title} on every chart?`, input: false, ok: 'Apply to all charts',
      message: a.allMessage?.() ?? `Every tab of every chart, layout and workspace shows these settings; what each had of its own for this indicator goes.${a.allNote?.() || ''}` });
    if (ok === null) return;
    const btns = dlg.querySelectorAll('.ind-apply, .ind-ok, .ind-all');
    btns.forEach((b) => { b.disabled = true; });
    try {
      const s = symSave(a);
      if (s && JSON.stringify(s) !== JSON.stringify(a.perSymbol() || {})) await a.save(a.overrides(), s);   // the symbol's own, as Apply
      const freeze = await a.applyAll(draft(a.key));   // (what the other charts' HTF EMA 2 and the like need to keep theirs)
      const n = await env.allCharts(a.key, freeze);
      delete D.drafts[a.key];
      delete D.symDrafts[a.key];
      renderList();
      renderBody();
      env.toast(`${a.title}: applied to every chart${n ? ` and ${n} other workspace${n > 1 ? 's' : ''}` : ''}`);
    } catch (e) { env.fail(e); } finally { btns.forEach((b) => { b.disabled = false; }); }
  };
  $q('.ind-apply').onclick = () => apply(false);
  $q('.ind-ok').onclick = () => apply(true);
  $q('.ind-cancel').onclick = $q('.ind-close').onclick = () => open(false);
  dlg.addEventListener('pointerdown', (e) => { if (e.target === dlg) open(false); });
  dlg.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Escape') open(false); });
  return { open, refresh: () => { if (!dlg.hidden && (D.sym !== env.symbol() || shownNow() !== D.shown)) { renderList(); renderBody(); } },
    templatesChanged: renderTpl };
}
