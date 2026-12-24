'use strict';
/* Trades placed in Jigsaw daytradr, read from its logs (server: chartsrv/jigsaw.py, /api/jigsaw), in four places:
   - its card in Connections (jigsawPart): which accounts count, what each came to, what was not understood, the settings;
   - the Journal's one line, only while something is wrong or to be answered, and its foot (jigsawJournal);
   - "Micros too" under Studies > Your fills, and what is not drawn there (jigsawFills);
   - jigsawOpen(): Connections at the card.
   Loaded after app.js. Account names and the log's lines are other programs' text: only ever set as text. */
const jg = {};
jg.s = (n, what) => `${n.toLocaleString('en-US')} ${what}${n === 1 ? '' : 's'}`;
jg.usd = (v) => `$${v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
jg.date = (iso) => new Intl.DateTimeFormat('en-US', { timeZone: 'UTC', month: 'short', day: 'numeric', ...(iso.slice(0, 4) === String(new Date().getFullYear()) ? {} : { year: 'numeric' }) }).format(Date.parse(iso));
jg.isoOf = (ms) => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Chicago', year: 'numeric', month: '2-digit', day: '2-digit' }).format(ms);
jg.span = (a, b) => (a === b ? jg.date(a) : `${jg.date(a)} to ${jg.date(b)}`);   // two dates, YYYY-MM-DD
jg.when = (ms) => (ax.day.format(ms) === ax.day.format(Date.now()) ? ax.hm.format(ms) : `${ax.day.format(ms)} ${ax.hm.format(ms)}`);
// The time zones of the app's clock; the PC's is Chicago at the start
jg.zones = () => [['America/Chicago', 'Chicago'], ...TZ_CHOICES.filter(([v]) => v !== 'local' && v !== 'exchange')];

// ---- the card --------------------------------------------------------------------------------------------------------------
function jigsawPart(c, card, draft) {
  const box = cnEl('div', { className: 'jg' }), msg = cnEl('span', { className: 'cn-msg', role: 'status' });
  const onBox = cnEl('input', { type: 'checkbox', checked: c.state !== 'off', onchange: () => save({ on: onBox.checked }) });
  if (!draft) card.querySelector('.cn-hd').append(cnEl('label', { className: 'cn-on', title: 'On or off; applies at once. Off: its trades leave the Journal and the chart, nothing is deleted' }, onBox, ' On'));
  let d = null, asked = 0, open = null, waiting = false, timer = 0;   // open: Settings, once opened or shut by hand
  const picks = new Map(), shown = new Set();   // the ticks before the first choice; the lists unfolded with Show
  const taken = (a) => (d.chosen ? a.take === true : picks.get(a.name) ?? (!a.sim && a.fills > 0));
  // a text field or a menu being used is never drawn again under the hand
  const using = () => { const a = document.activeElement; return a && box.contains(a) && a.matches('input:not([type=checkbox]), select') ? a : null; };
  const say = (text, kind = '', shut = text) => {   // shut: said as a toast when Connections was closed meanwhile (that saves the field left)
    clearTimeout(timer);
    if (kind && $('#cn-dlg').hidden) toast(`Jigsaw: ${shut}`);
    msg.className = `cn-msg ${kind}`;
    msg.textContent = text;
    if (kind === 'ok') timer = setTimeout(() => { if (msg.textContent === text) msg.textContent = ''; }, 2000);
  };
  const btn = (text, onclick, props = {}) => cnEl('button', { type: 'button', textContent: text, onclick, ...props });

  function take(next, saved = null) {   // an answer: shown, unless a field is being used (then when it is left)
    const same = d && !saved && JSON.stringify(next) === JSON.stringify(d);
    d = next;
    onBox.checked = d.on;
    onBox.disabled = d.text === 'Simulator running';
    const i = cn.list.findIndex((x) => x.id === 'jigsaw');
    if (i >= 0 && !draft) { cn.list[i] = { ...cn.list[i], state: d.state, status: d.text }; cnHead(cn.list[i]); cnDots(); }
    if (draft) { card.querySelector('.cn-status').textContent = d.found ? '' : d.text; return; }
    const busy = using();
    waiting = !!busy && busy !== saved;
    if (!same && !waiting) draw();
  }
  async function load() {
    const id = ++asked;
    try { const next = await api('GET', '/api/jigsaw'); if (id === asked) take(next); } catch (e) { if (id === asked && !d) say(e.message, 'bad'); }
  }
  async function save(body, field = null, done = 'Saved', shut = done) {
    const id = ++asked;
    if (body.on !== undefined) onBox.disabled = true;
    try {
      const next = await api('PUT', '/api/jigsaw', body);
      if (id === asked) take(next, field || box);
      say(done, 'ok', shut);
      return true;
    } catch (e) {
      say(e.message, 'bad');
      if (d) onBox.checked = d.on;
      if (d && !field) draw();   // a tick back to what holds; a field keeps what was typed
      return false;
    } finally { onBox.disabled = d?.text === 'Simulator running'; }
  }
  // Escape in a field that is typed in puts back what it was: closing Connections, it leaves the field, and that would save it
  const typed = (e) => (e.target.matches('input:not([type=checkbox])') ? e.target : null);
  box.addEventListener('focusin', (e) => { const f = typed(e); if (f) f.was = f.value; });
  box.addEventListener('keydown', (e) => { const f = e.key === 'Escape' && typed(e); if (f && f.was !== undefined) f.value = f.was; });
  box.addEventListener('change', (e) => { const f = typed(e); if (f) f.was = f.value; });
  box.addEventListener('focusout', () => setTimeout(() => { if (waiting && !using()) { waiting = false; draw(); } }, 200));

  // Every control has a name (k): the one with the focus has it again after the card is drawn anew
  function draw() {
    const had = document.activeElement, k = had && box.contains(had) ? had.dataset.k : '', lists = () => [...box.querySelectorAll('.jg-list')], at = Object.fromEntries(lists().map((e) => [e.dataset.l, e.scrollTop]));
    box.replaceChildren(...(d.text === 'Simulator running' ? [cnEl('p', { className: 'cn-about', textContent: 'Real and invented trades never mix: nothing of it is shown while the simulator runs.' }), msg]
      : [...problems(), ...accounts(), ...good(), choose(), setup(), msg]).filter(Boolean));
    for (const e of lists()) e.scrollTop = at[e.dataset.l] || 0;
    if (k) [...box.querySelectorAll('[data-k]')].find((x) => x.dataset.k === k)?.focus({ preventScroll: true });
    if (jg.show) { jg.show = false; card.scrollIntoView({ block: 'start' }); }   // (jigsawShow, before the card had its accounts)
  }

  function problem(id, text, calm, list) {   // a line with its list under it, once Show was pressed
    const on = shown.has(id), under = on && list ? list() : null;
    if (under) under.dataset.l = id;
    return [cnEl('div', { className: `jg-prob${calm ? ' calm' : ''}` }, cnEl('span', { textContent: `${calm ? '·' : '!'} ${text}` }), list ? btn(on ? 'Hide' : 'Show', () => {
      if (on) shown.delete(id); else shown.add(id);
      draw();
    }, { dataset: { k: `show:${id}` }, 'aria-expanded': String(on) }) : null), under];
  }
  const badList = () => cnEl('div', { className: 'jg-list' }, ...d.bad.rows.map((r) => cnEl('div', {}, cnEl('span', { textContent: `${r.file}, line ${r.line.toLocaleString('en-US')}: ${r.why}` }),
    r.raw ? cnEl('code', { textContent: r.raw }) : null)), d.bad.n > d.bad.rows.length ? cnEl('small', { textContent: `The newest ${d.bad.rows.length} of ${d.bad.n.toLocaleString('en-US')}` }) : null,
  d.bad.new ? btn('Seen', () => save({ seen: true }, null, 'Counted from 0 again; these lines stay unread'), { dataset: { k: 'seen' }, title: 'The count goes back to 0 until a new one comes' }) : null);
  const WHY = { before: () => "flat before this fill, by the log's position", position: (r) => `${r.qty ? `${r.qty > 0 ? 'long' : 'short'} ${Math.abs(r.qty)} at ${r.avg_price.toFixed(2)}` : 'flat'}, by the log's position`,
    held: (r) => `${r.qty > 0 ? 'long' : 'short'} ${Math.abs(r.qty)} at ${r.avg_price.toFixed(2)} before this fill, by the log's position`, expired: () => 'closed: the contract ended' };
  const fixedList = () => cnEl('div', { className: 'jg-list' }, ...d.fixed.rows.map((r) => cnEl('div', {}, cnEl('span', { textContent: `${ax.day.format(r.ts)} ${ax.hm.format(r.ts)}  ${r.account}  ${r.contract}: ${(WHY[r.why] || (() => r.why))(r)}` }))),
    d.fixed.n > d.fixed.rows.length ? cnEl('small', { textContent: `The newest ${d.fixed.rows.length} of ${d.fixed.n.toLocaleString('en-US')}` }) : null);
  function problems() {
    const out = [];
    if (d.bad.new) out.push(...problem('bad', `${jg.s(d.bad.new, 'line')} not understood`, false, badList));
    for (const root of d.unknown) {
      const pick = cnEl('select', { 'aria-label': `Which future ${root} is`, dataset: { k: `root:${root}` }, onchange: () => pick.value && save({ roots: { [root]: pick.value } }, pick) },
        cnEl('option', { value: '', textContent: 'choose' }), ...(d.futures || []).map(([s, name]) => cnEl('option', { value: s, textContent: name ? `${s} · ${name}` : s })));
      out.push(cnEl('div', { className: 'jg-prob' }, cnEl('span', { textContent: `! ${root} is` }), pick, cnEl('small', { textContent: 'its trades are left out until you choose' })));
    }
    for (const x of d.checks.filter((y) => !y.ok)) {
      const zones = (x.zones || []).slice(0, 2).map((z) => btn(`Use ${jg.zones().find(([v]) => v === z)?.[1] || z}`, () => save({ zone: z }, null, 'Saved: every log is read again'), { dataset: { k: `zone:${z}` } }));
      out.push(cnEl('div', { className: 'jg-prob' }, cnEl('span', { textContent: `! ${x.text}` }), zones.length ? cnEl('span', { className: 'jg-two' }, ...zones) : null));
    }
    if (d.fixed.n) out.push(...problem('fixed', `${jg.s(d.fixed.n, 'position')} put right: a fill was missing from the log`, true, fixedList));
    return out;
  }
  const good = () => d.checks.filter((x) => x.ok).map((x) => cnEl('p', { className: 'jg-good', textContent: `✓ ${x.text}` }));

  function accounts() {
    if (!d.accounts.length) return [cnEl('p', { className: 'cn-about', textContent: d.found && d.files ? 'No account in its logs yet.' : d.found ? 'No log in its folder yet: Jigsaw writes one a day.' : `Its folder: ${d.where || 'not found in your Documents'}. Set it below.` })];
    const out = d.chosen ? [] : [cnEl('b', { className: 'jg-ask', textContent: 'Which accounts go in the Journal and on the chart?' })];
    for (const a of d.accounts) {
      const on = taken(a), fresh = d.chosen && a.take == null && !a.sim && a.fills > 0;
      const none = !a.fills && a.blank;   // its logs have fills, none with a price that can be told
      const tick = cnEl('input', { type: 'checkbox', checked: on, disabled: !!none && !on, dataset: { k: `take:${a.name}` }, onchange: () => {
        if (d.chosen) save({ accounts: { [a.name]: { take: tick.checked } } }); else { picks.set(a.name, tick.checked); draw(); }
      } });
      const day = a.day && (on || !d.chosen) ? a.day : null;
      const parts = day ? [jg.s(day.turns, 'round turn'), `gross ${money(day.gross)}`, `costs ${jg.usd(day.costs)}`, `net ${money(day.net)}`, day.unseen ? `${jg.s(day.unseen, 'exit')} unseen` : ''].filter(Boolean) : [];
      const sub = (...kids) => cnEl('div', { className: 'jg-sub' }, ...kids), two = (...kids) => cnEl('span', { className: 'jg-two' }, ...kids);
      out.push(cnEl('div', { className: 'jg-acct', dataset: { a: a.name } },
        cnEl('label', {}, tick, cnEl('span', { className: 'jg-name' }, cnEl('b', { textContent: a.name }), a.sim ? cnEl('small', { className: 'jg-tag', textContent: 'simulated' }) : null, fresh ? cnEl('small', { className: 'jg-tag new', textContent: 'new' }) : null),
          cnEl('span', { className: 'jg-n', textContent: a.fills ? `${jg.s(a.fills, 'fill')} · ${jg.span(jg.isoOf(a.first), jg.isoOf(a.last))}` : none ? 'left out' : 'no fills' })),
        none ? sub(cnEl('span', { textContent: `Jigsaw wrote no price for its market orders (${jg.span(...a.blank)}), so its P&L can't be worked out.` })) : null,
        day ? sub(cnEl('span', { textContent: `${jg.date(day.date)}: ` }), ...parts.flatMap((x, i) => [i ? ' · ' : '', cnEl('span', { className: 'nb', textContent: x })])) : null,
        a.fills && a.blank ? sub(cnEl('span', { textContent: `Counts from after ${jg.date(a.blank[1])}: up to then Jigsaw wrote no price for its market orders.` })) : null,
        a.worked && (on || !d.chosen) ? sub(cnEl('span', { textContent: `${jg.s(a.worked[0], 'price')} up to ${jg.date(a.worked[1])} worked out: Jigsaw wrote the order's limit instead of the fill.` })) : null,
        fresh ? sub(cnEl('span', { textContent: 'Does it count in the Journal and on the chart?' }), two(btn('Count it', () => save({ accounts: { [a.name]: { take: true } } }), { dataset: { k: `yes:${a.name}` } }),
          btn('Leave out', () => save({ accounts: { [a.name]: { take: false } } }), { dataset: { k: `no:${a.name}` } }))) : null,
        a.ask && (on || fresh) ? cnEl('div', { className: 'jg-sub jg-q' }, cnEl('span', { textContent: `${a.ask.n.toLocaleString('en-US')} of ${jg.s(a.ask.of, 'fill')} are also in NinjaTrader's ${a.ask.name}. One account, or copied trades?` }),
          two(btn('One account', () => save({ accounts: { [a.name]: { same: a.ask.name } } }), { dataset: { k: `one:${a.name}` } }), btn('Two accounts', () => save({ accounts: { [a.name]: { same: '' } } }), { dataset: { k: `two:${a.name}` } }))) : null,
        a.linked && on ? sub(cnEl('span', { textContent: `The same account as NinjaTrader's ${a.linked}: a fill both have is counted once, NinjaTrader's kept.` })) : null,
        a.take && !a.journal ? sub(cnEl('span', { textContent: 'Not in the Journal: other accounts are chosen there' }), btn('Add', () => save({ journal: a.name }, null, 'Added to the Journal'), { dataset: { k: `add:${a.name}` } })) : null));
    }
    const only = fillAcct();
    if (d.on && only && d.accounts.some((a) => a.take && (a.linked || a.name) !== only)) {
      out.push(cnEl('div', { className: 'jg-sub jg-only' }, cnEl('span', { textContent: `This device's chart shows ${only}'s fills only` }), btn('All accounts', () => {
        local.set('fillAcct', '');
        $('#fills-acct').value = '';
        fillsSchedule(0);
        draw();
      }, { dataset: { k: 'only' } })));
    }
    return out;
  }
  function choose() {   // the first choice: every account listed is answered with it, ticked or not
    if (d.chosen || !d.accounts.length) return null;
    const on = d.accounts.filter(taken), why = d.reading ? 'Reading its files first' : !on.length ? 'Tick the accounts that count' : on.some((a) => a.ask) ? 'Answer the question above first' : '';
    return cnEl('div', { className: 'jg-use' }, cnEl('span', { textContent: why || 'None of them counts until you press this' }), btn('Use these', () => {
      // (one without a fill yet and not ticked is not answered: it asks once it has some)
      save({ accounts: Object.fromEntries(d.accounts.filter((a) => taken(a) || a.fills).map((a) => [a.name, { take: taken(a) }])) }, null, 'In the Journal and on the chart now');
    }, { className: 'primary', disabled: !!why, dataset: { k: 'use' } }));
  }

  function days() {
    const top = Math.max(1, ...d.days.map(([, n]) => n || 0)), read = cnEl('span', { className: 'jg-read' });
    const text = ([day, n]) => `${jg.date(day)} · ${n == null ? 'no log' : jg.s(n, 'fill')}`;
    return cnEl('div', { className: 'jg-row wide' }, cnEl('div', { className: 'jg-cap' }, cnEl('span', { textContent: 'Fills a day, the last 30 trading days' }), read),
      cnEl('div', { className: 'jg-days', role: 'img', 'aria-label': `Fills a day, the last 30 trading days: ${d.days.filter(([, n]) => n).map(text).join(', ') || 'none'}` }, ...d.days.map((x) => {
        const bar = cnEl('i', { className: x[1] == null ? 'none' : x[1] ? '' : 'zero' }), day = cnEl('span', { title: text(x), onpointerenter: () => { read.textContent = text(x); } }, bar);
        if (x[1]) bar.style.height = `${Math.max(8, Math.round((x[1] / top) * 100))}%`;
        return day;
      })));
  }
  function folder() {
    const f = cnEl('input', { value: d?.folder ?? '', maxLength: 300, spellcheck: false, autocomplete: 'off', 'aria-label': "The folder of Jigsaw's logs", dataset: { k: 'folder' }, onchange: () => { if (!draft) save({ folder: f.value }, f); } });
    return f;
  }
  function setup() {
    const row = (name, ...kids) => cnEl('div', { className: 'jg-row' }, cnEl('span', { textContent: name }), cnEl('div', { className: 'jg-in' }, ...kids));
    const zone = cnEl('select', { 'aria-label': "The time zone of the PC Jigsaw runs on", dataset: { k: 'zone' }, onchange: () => save({ zone: zone.value }, zone, 'Saved: every log is read again') },
      ...[...jg.zones(), ...(jg.zones().some(([v]) => v === d.zone) ? [] : [[d.zone, d.zone]])].map(([v, name]) => cnEl('option', { value: v, textContent: name, selected: v === d.zone })));
    const mine = new Set(d.accounts.filter(taken).map((a) => a.name)), costs = d.symbols.filter((x) => x.accounts.some((a) => mine.has(a)));
    const cost = (x) => {
      const f = cnEl('input', { value: x.cost.toFixed(2), inputMode: 'decimal', autocomplete: 'off', className: x.start ? 'dim' : '', title: x.start ? 'Starting value' : 'Empty: back to the starting value', 'aria-label': `Costs of one ${x.symbol}, in and out`,
        dataset: { k: `cost:${x.symbol}` }, onchange: () => {
          const t = f.value.trim().replace('$', '').replace(',', '.'), v = Number(t);
          if (t && !(v >= 0 && v <= 100)) { say(`${x.symbol}: $0 to $100 a contract, in and out`, 'bad'); return; }
          save({ costs: { [x.symbol]: t ? v : null } }, f, 'Saved', `${x.symbol} costs ${t ? jg.usd(v) : 'its starting value'} a contract now, in and out`);
        } });
      return cnEl('label', {}, cnEl('span', { textContent: x.symbol }), '$', f);
    };
    const links = d.nt_accounts.length ? d.accounts.filter((a) => taken(a)) : [];
    const link = (a) => {
      const names = a.linked && !d.nt_accounts.includes(a.linked) ? [...d.nt_accounts, a.linked] : d.nt_accounts;
      const pick = cnEl('select', { 'aria-label': `${a.name} in NinjaTrader`, dataset: { k: `same:${a.name}` }, onchange: () => save({ accounts: { [a.name]: { same: pick.value } } }, pick) },
        cnEl('option', { value: '', textContent: 'No' }), ...names.map((n) => cnEl('option', { value: n, textContent: n, selected: n === a.linked })));
      return cnEl('label', { className: 'jg-link' }, cnEl('span', { textContent: `${a.name} is` }), pick);
    };
    const gone = d.gone.length ? `${jg.s(d.gone.length, 'day')} (${jg.span(d.gone[0], d.gone.at(-1))}) ${d.gone.length === 1 ? 'has' : 'have'} no file in this folder` : '';
    const again = async (out) => {   // out: the days without a file go
      const q = out ? { title: `Take out ${jg.s(d.gone.length, 'day')} of Jigsaw's trades?`, ok: 'Take out', message: `${gone}. ${d.gone.length === 1 ? 'Its' : 'Their'} trades leave the Journal and the chart, and every other log is read again. A file put back is read again too.` }
        : { title: 'Read every Jigsaw log again?', ok: 'Read again', message: `The fills read before are replaced. Tags and notes stay.${gone ? ` ${gone}: ${d.gone.length === 1 ? 'it keeps its' : 'they keep their'} trades.` : ''}` };
      if (await ask({ input: false, ...q }) == null) return;
      try { asked += 1; take(await api('POST', `/api/jigsaw/reread${out ? '?gone=true' : ''}`)); say('Reading them again', 'ok'); } catch (e) { say(e.message, 'bad'); }
    };
    const other = Object.entries(d.other), where = [d.where, d.files ? `${jg.s(d.files, 'file')}, ${jg.span(d.first, d.last)}` : d.found ? 'no log in it yet' : ''].filter(Boolean).join(' · ');
    return cnEl('details', { className: 'jg-set', open: open ?? !d.chosen }, cnEl('summary', { textContent: 'Settings', dataset: { k: 'settings' }, onclick: (e) => { open = !e.currentTarget.parentElement.open; } }),
      days(),
      row('Folder', folder(), cnEl('small', { textContent: where })),
      row("PC's clock", zone, cnEl('small', { textContent: 'the time zone of the PC Jigsaw runs on' })),
      costs.length ? cnEl('div', { className: 'jg-row wide' }, cnEl('div', { className: 'jg-cap' }, cnEl('span', { textContent: 'Costs for one contract, in and out, all fees' })), cnEl('div', { className: 'jg-costs' }, ...costs.map(cost)),
        costs.some((x) => x.start) ? cnEl('small', { textContent: "Dim: starting values. Set your broker's." }) : null) : null,
      links.length ? cnEl('div', { className: 'jg-row wide' }, cnEl('div', { className: 'jg-cap' }, cnEl('span', { textContent: 'The same account in NinjaTrader' })), ...links.map(link)) : null,
      !d.bad.new && d.bad.n ? cnEl('div', { className: 'jg-row wide' }, ...problem('bad', `${jg.s(d.bad.n, 'line')} not understood, seen`, true, badList)) : null,
      other.length ? cnEl('small', { className: 'jg-other', textContent: `Other lines, not used: ${other.map(([k, n]) => `${k || '(empty)'} ${n.toLocaleString('en-US')}`).join(', ')}` }) : null,
      gone ? cnEl('div', { className: 'jg-prob calm' }, cnEl('span', { textContent: `· ${gone}: ${d.gone.length === 1 ? 'its' : 'their'} trades are kept` }),
        btn('Take out', () => again(true), { disabled: !!d.reading || !d.on, dataset: { k: 'gone' } })) : null,
      cnEl('div', { className: 'cn-ft' }, btn('Read all again', () => again(false), { disabled: !!d.reading || !d.on || !d.files, dataset: { k: 'reread' } })));
  }

  if (draft) {   // from Data's +: no logs were found where they are looked for
    const start = async () => {
      try { d = await api('GET', '/api/jigsaw'); } catch (e) { say(e.message, 'bad'); return; }
      const f = folder(), go = btn('Add', async () => {
        go.disabled = true;
        say('Looking…');
        try {
          const next = await api('PUT', '/api/jigsaw', { folder: f.value, on: null });   // on by itself where the folder is
          if (next.found) { await cnRefresh('jigsaw', 'Added'); jigsawShow(); return; }
          say(next.where ? `That folder: ${next.where}` : next.text, 'bad');
        } catch (e) { say(e.message, 'bad'); }
        go.disabled = false;
      }, { className: 'primary' });
      f.onkeydown = (e) => { if (e.key === 'Enter') go.click(); };
      box.append(cnEl('div', { className: 'jg-row' }, cnEl('span', { textContent: 'Folder' }), cnEl('div', { className: 'jg-in' }, f, cnEl('small', { textContent: `${d.where || 'in your Documents'}. Jigsaw writes one file a day there: Ex 2026_12_22.csv` }))),
        cnEl('div', { className: 'cn-ft' }, msg, btn('Cancel', () => { card.remove(); cnDots(); }), go));
      if (d.text === 'Simulator running') { go.disabled = true; say('Simulator running: Jigsaw is read with a real feed'); }
      f.focus();
    };
    start();
    return box;
  }
  box.append(msg);
  const poll = setInterval(() => {
    if (!card.isConnected) { clearInterval(poll); return; }
    if (!$('#cn-dlg').hidden && !document.hidden) load();
  }, 5000);
  load();
  return box;
}
function jigsawShow() {   // the card in view, Data unfolded (not kept so)
  const card = $('#cn-list .cn-card[data-id="jigsaw"]');
  if (!card || $('#cn-dlg').hidden) return;
  card.closest('details').open = true;
  jg.show = !card.querySelector('.jg-set');
  card.scrollIntoView({ block: 'start' });
  card.tabIndex = -1;
  card.focus({ preventScroll: true });
}

async function jigsawOpen() {   // (over the full Journal, when it was opened from there)
  $('#jr-full').after($('#cn-dlg'));
  await cnOpen();
  jigsawShow();
}

// ---- the Journal ---------------------------------------------------------------------------------------------------------------
function jigsawJournal(host, j) {   // host: the tab or its full view; j: {line, last} of the answer, null for practice trades
  let el = host.querySelector('.jg-line');
  const line = j?.line;
  if (!line) el?.remove();
  else {
    if (!el) {
      el = cnEl('div', { className: 'jg-line' }, cnEl('span'), cnEl('button', { type: 'button', onclick: jigsawOpen }));
      host.querySelector('.jr-line').after(el);
    }
    el.classList.toggle('calm', line.kind === 'choose');
    el.firstChild.textContent = line.text.replace('{t}', line.ts ? jg.when(line.ts) : '');
    el.lastChild.textContent = line.button;
  }
  const note = host.querySelector('.jr-note');
  if (note && j?.last) note.textContent = note.textContent.replace('sent by the add-on (read-only).', `sent by the add-on, and Jigsaw's log (last line ${jg.when(j.last)}); both read-only.`);
}

// ---- Your fills: the micros on their full-size contract's chart ------------------------------------------------------------------
(() => {
  const at = $('.stp[data-p="fills"]');
  if (!at) return;
  const tick = cnEl('input', { type: 'checkbox', id: 'fills-micros', checked: local.get('fillMicros', '1') === '1', onchange: () => { local.set('fillMicros', tick.checked ? '1' : '0'); fillsSchedule(0); } });
  at.querySelector('.row').after(cnEl('label', { className: 'chk jg-micros' }, tick, ' Micros too: MES on ES, MNQ on NQ'), cnEl('p', { className: 'hint jg-off', hidden: true }));
})();
function jigsawFills(off) {   // the fills of another contract month than the chart's bars: their price would be beside them
  const at = $('.jg-off');
  if (!at) return;
  const n = new Map();
  for (const f of off) n.set(f.contract, (n.get(f.contract) || 0) + 1);
  at.hidden = !n.size;
  at.textContent = n.size ? `Not drawn: ${[...n].map(([k, v]) => `${k} (${jg.s(v, 'fill')})`).join(', ')}, another month than this chart's.` : '';
}
