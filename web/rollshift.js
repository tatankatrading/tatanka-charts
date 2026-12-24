'use strict';
/* Roll shift: at a contract roll the chart steps by the spread (stored bars are not adjusted), so a line drawn on the
   old contract's prices sits that far from where the same level trades now. A card on the future's chart offers to
   move them; the dialog lists each drawing with its prices before and after, by the spread or (an equity index
   future) by the spread less the old contract's premium the day it was drawn, and can keep the old lines dotted and
   locked. The last move can be undone from the same dialog (the drawings list's Roll button opens it again).
   Server: chartsrv/roll_shift.py, /api/roll-shift. Uses app.js's api() and toast() (loaded after this file). */

const rollShift = (() => {
  const seen = new Map();          // root -> the last answer (GET /api/roll-shift)
  const later = new Set();         // roots whose card was put off for this page (Not now)
  const asked = new Set();         // chart symbols asked about since the page opened
  let card = null, dlg = null, cur = null, timer = 0;
  const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
  const dec = (tick) => { const s = String(tick); return s.includes('.') ? s.length - s.indexOf('.') - 1 : 0; };
  const fmt = (p, tick) => (p == null ? '—' : Number(p).toFixed(dec(tick)));
  const sgn = (v, tick) => (v == null ? '' : `${v >= 0 ? '+' : '−'}${fmt(Math.abs(v), tick)}`);
  const day = (t) => new Date(t).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  const NAMES = { hline: 'Line', hray: 'Ray', rect: 'Rectangle', trend: 'Trend line', channel: 'Channel', fib: 'Fib', fibext: 'Fib extension',
    text: 'Text', arrow: 'Arrow', long: 'Long', short: 'Short', prange: 'Price range' };
  const nameOf = (type) => NAMES[type] || (typeof DrawTools === 'undefined' ? null : DrawTools.names[type]) || type;   // (the newer tools': drawtools.js)

  async function get(sym, q = {}) {
    const qs = new URLSearchParams(Object.entries(q).filter(([, v]) => v != null && v !== '')).toString();
    try {
      const got = await api('GET', `/api/roll-shift/${encodeURIComponent(sym)}${qs ? `?${qs}` : ''}`);
      if (got && got.roll) seen.set(got.symbol, got);
      return got;
    } catch (e) {
      if (e.status !== 404) console.warn('roll shift', e);
      return null;
    }
  }

  // ---- the card: a roll whose lines were neither moved nor left as they are --------------------------------------
  function hideCard() { if (card) card.hidden = true; }
  function showCard(got) {
    const n = got.rows.filter((r) => r.ticked).length;
    if (!n) { hideCard(); return; }
    if (!card) {
      card = el('div', { id: 'rs-card', role: 'status' });
      document.body.append(card);
    }
    const review = el('button', { type: 'button', className: 'primary', textContent: 'Review' });
    review.onclick = () => { hideCard(); open(got.symbol); };
    const notNow = el('button', { type: 'button', textContent: 'Not now', title: 'Ask again next time the page opens' });
    notNow.onclick = () => { later.add(got.symbol); hideCard(); };
    card.replaceChildren(
      el('b', { textContent: `${got.symbol} rolled to ${got.label.to}` }),
      el('p', { textContent: `${n} drawn ${n === 1 ? 'line is' : 'lines are'} on ${got.label.from}'s prices, ${got.spread == null ? 'the spread apart' : `${sgn(got.spread, got.tick)} from the new contract's`}.` }),
      el('div', { className: 'rs-bt' }, notNow, review));
    card.hidden = false;
  }

  async function check(sym, again = false) {
    if (!sym || (!again && asked.has(sym))) return;
    asked.add(sym);
    const got = await get(sym);
    if (!got || !got.roll || got.symbol !== rootOf(S.symbol)) return;
    if (got.roll.state === 'pending' && !later.has(got.symbol)) showCard(got);
    else hideCard();
  }
  const rootOf = (sym) => (seen.has(sym) ? sym : [...seen.keys()].find((k) => sym === `${k}1!`) || sym);

  function onMessage(m) {   // a roll, a spread found, or a move made on another device
    asked.delete(m.symbol);
    if (dlg && !dlg.hidden && cur && cur.symbol === m.symbol) refresh();
    if (rootOf(S.symbol) === m.symbol) check(S.symbol, true);
  }

  // ---- the dialog -------------------------------------------------------------------------------------------------
  function build() {
    dlg = el('div', { id: 'rs-dlg', className: 'modal', hidden: true, role: 'dialog' });
    dlg.setAttribute('aria-modal', 'true');
    dlg.setAttribute('aria-labelledby', 'rs-title');
    dlg.innerHTML = `<div class="sheet">
      <div class="sheet-hd"><b id="rs-title"></b><button type="button" class="ind-close" id="rs-x" aria-label="Close">✕</button></div>
      <div class="al-body">
        <p id="rs-done" hidden></p>
        <div id="rs-set">
          <label class="rs-fld"><span>Spread</span><input id="rs-spread" type="number" inputmode="decimal"><small id="rs-src"></small></label>
          <div class="rs-fld" id="rs-ways"><span>Move by</span><div>
            <label><input type="radio" name="rs-way" value="full" checked> the spread: every line the same</label>
            <label id="rs-index"><input type="radio" name="rs-way" value="index"> when each was drawn: the spread less the old contract's premium over the index that day</label></div></div>
          <label class="rs-keep"><input type="checkbox" id="rs-keep" checked> Keep the old lines, dotted and locked (to see which one price respects)</label>
          <small class="dim">The volume profiles and TPO move the old contract's days by this spread too, once it is kept here (Move or Don't move) or found from TWS: Shift At Roll in their settings, on by default.</small>
        </div>
        <div id="rs-rows" role="group" aria-label="Drawings"></div>
      </div>
      <div class="sheet-ft"><button type="button" id="rs-skip" title="Leave them where they are; the card stops asking">Don't move</button><span class="grow"></span>
        <button type="button" id="rs-cancel">Cancel</button><button type="button" class="primary" id="rs-go">Move</button></div></div>`;
    document.body.append(dlg);
    const close = () => { dlg.hidden = true; cur = null; };
    dlg.querySelector('#rs-x').onclick = close;
    dlg.querySelector('#rs-cancel').onclick = close;
    dlg.addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
    dlg.addEventListener('click', (e) => { if (e.target === dlg) close(); });
    dlg.querySelector('#rs-spread').oninput = () => { clearTimeout(timer); timer = setTimeout(refresh, 250); };
    dlg.querySelectorAll('input[name=rs-way]').forEach((r) => { r.onchange = refresh; });
    dlg.querySelector('#rs-skip').onclick = async () => {
      try {
        const sp = spreadIn();
        await api('POST', `/api/roll-shift/${cur.symbol}/skip`, sp == null ? undefined : { spread: sp });   // the profiles and TPO use the spread
        toast(`${cur.symbol}: drawn lines left where they are`); close(); hideCard();
      } catch (e) { toast(e.message); }
    };
    dlg.querySelector('#rs-go').onclick = go;
  }

  function way() { return dlg.querySelector('input[name=rs-way]:checked')?.value || 'full'; }
  function spreadIn() { const v = dlg.querySelector('#rs-spread').value.trim(); return v === '' || !Number.isFinite(Number(v)) ? null : Number(v); }

  async function open(sym) {
    if (!dlg) build();
    const got = await get(sym);
    if (!got || !got.roll) { toast(`${sym}: no contract roll recorded here yet`); return; }
    cur = got;
    const moved = got.roll.state === 'moved';
    dlg.querySelector('#rs-spread').value = got.spread == null ? '' : got.spread;
    dlg.querySelector('#rs-spread').step = got.tick;
    dlg.querySelector(`input[name=rs-way][value=${moved ? got.roll.moved.method : 'full'}]`).checked = true;
    render(got);
    dlg.hidden = false;
    (moved ? dlg.querySelector('#rs-go') : dlg.querySelector('#rs-spread')).focus();
  }

  async function refresh() {
    if (!cur) return;
    const moved = cur.roll.state === 'moved';
    const got = await get(cur.symbol, moved ? {} : { method: way(), spread: spreadIn() });
    if (!got || !got.roll || !cur || got.symbol !== cur.symbol) return;
    const ticks = new Map([...dlg.querySelectorAll('#rs-rows input[type=checkbox]')].map((c) => [c.dataset.id, c.checked]));
    cur = got;
    render(got, ticks);
  }

  function render(got, ticks = null) {
    const r = got.roll, moved = r.state === 'moved', tick = got.tick;
    dlg.querySelector('#rs-title').textContent = `${got.symbol}: the roll from ${got.label.from} to ${got.label.to}`;
    dlg.querySelector('#rs-src').textContent = r.source === 'tws' ? `from TWS's closes of ${new Date(`${r.day}T12:00`).toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })}`
      : r.spread != null ? 'typed before'
      : `not found yet${r.why ? ` (${r.why})` : ''}: it asks TWS again each minute, or type the new contract's close less the old one's`;
    dlg.querySelector('#rs-index').hidden = !got.methods.includes('index');
    dlg.querySelector('#rs-set').hidden = moved;
    dlg.querySelector('#rs-skip').hidden = moved || r.state === 'skipped';
    const done = dlg.querySelector('#rs-done');
    done.hidden = !moved && r.state !== 'skipped';
    if (moved) {
      const n = Object.keys(r.moved.lines).length;
      done.textContent = `Moved ${day(r.moved.at)}: ${n} drawn ${n === 1 ? 'line' : 'lines'} ${r.moved.method === 'index' ? 'by when each was drawn' : `by ${sgn(r.moved.spread, tick)}`}`
        + `${r.moved.copies.length ? `, the old ${r.moved.copies.length === 1 ? 'line' : 'lines'} kept dotted` : ''}. Undo puts them back.`;
    } else if (r.state === 'skipped') done.textContent = 'Left where they were. You can still move them.';
    const go = dlg.querySelector('#rs-go');
    const list = dlg.querySelector('#rs-rows');
    dlg.querySelector('#rs-cancel').textContent = moved ? 'Close' : 'Cancel';
    if (moved) {
      list.replaceChildren();
      go.textContent = 'Undo';
      go.disabled = false;
      return;
    }
    const rows = got.rows.map((x) => {
      const box = el('input', { type: 'checkbox', checked: ticks?.has(x.id) ? ticks.get(x.id) : x.ticked });
      box.dataset.id = x.id;
      box.onchange = count;
      const what = el('span', { className: 'rs-what', textContent: x.text ? `${nameOf(x.type)} · ${x.text}` : nameOf(x.type) });
      const when = el('small', { className: 'rs-when', textContent: `drawn ${day(x.formed)}${x.alert ? ' · alert' : ''}` });
      const px = el('span', { className: 'rs-px', textContent: x.after ? `${x.before.map((p) => fmt(p, tick)).join(' / ')} → ${x.after.map((p) => fmt(p, tick)).join(' / ')} (${sgn(x.shift, tick)})`
        : x.before.map((p) => fmt(p, tick)).join(' / ') });
      return el('label', { className: 'rs-row' }, box, el('span', { className: 'rs-txt' }, what, when), px);
    });
    list.replaceChildren(...(rows.length ? rows : [el('p', { className: 'dim', textContent: 'No drawings with a price on this future.' })]));
    count();
  }

  function count() {
    if (!cur || cur.roll.state === 'moved') return;
    const n = dlg.querySelectorAll('#rs-rows input[type=checkbox]:checked').length;
    const go = dlg.querySelector('#rs-go');
    go.textContent = n ? `Move ${n}` : 'Move';
    go.disabled = !n || spreadIn() == null;
  }

  async function go() {
    if (!cur) return;
    const sym = cur.symbol, go = dlg.querySelector('#rs-go');
    go.disabled = true;
    try {
      if (cur.roll.state === 'moved') {
        await api('POST', `/api/roll-shift/${sym}/undo`);
        toast(`${sym}: drawn lines back on the old prices`);
      } else {
        const ids = [...dlg.querySelectorAll('#rs-rows input[type=checkbox]:checked')].map((c) => c.dataset.id);
        const got = await api('POST', `/api/roll-shift/${sym}`, { ids, method: way(), spread: spreadIn(), keep: dlg.querySelector('#rs-keep').checked });
        toast(`${sym}: ${got.moved} drawn ${got.moved === 1 ? 'line' : 'lines'} moved${got.kept ? `, the old ${got.kept === 1 ? 'one' : 'ones'} kept dotted` : ''}`);
        hideCard();
      }
      dlg.hidden = true;
      cur = null;
    } catch (e) {
      toast(e.message);
      go.disabled = false;
    }
  }

  // The drawings list's button: the future's last roll, moved or not
  function treeButton(sym) {
    const got = seen.get(rootOf(sym));
    if (!got || !got.roll) return null;
    const b = el('button', { type: 'button', className: 'dt-all', textContent: 'Roll', title: `The roll to ${got.label.to}: move the lines drawn on ${got.label.from}'s prices, or undo a move` });
    b.onclick = () => open(got.symbol);
    return b;
  }

  // When the future's last roll came (epoch ms), or null: a range volume profile drawn on bars before it (drawtools.js)
  const at = (sym) => seen.get(rootOf(sym))?.roll?.at ?? null;

  return { check, onMessage, open, treeButton, at };
})();
