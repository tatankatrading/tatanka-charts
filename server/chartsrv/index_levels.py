"""ES levels on SPX (and NQ levels on NDX): a future's daily levels, the ones the Daily levels study draws on its chart,
converted to its cash index for a free-data chart of the index. Each trading day has its own levels and its own basis
(the future minus the index), fixed once at the open, so the index's lines are flat for the day: each level minus that
day's basis, to the cent.

The basis is ES's price minus SPX's at the same moment, 08:31:00 CT: the close of each one's 08:30 one-minute bar. Not
SPX's first 08:30 print, which is often stale (many stocks have not opened yet). On Yahoo's minutes of Oct 29 to Nov 25,
2026 (20 days) SPX's first 08:30 print put the basis 8.79 points from the day's settled basis (its median from 09:00 to
15:00) on average, 32.94 at worst; 08:31 2.08 (4.42 at worst); 08:35 1.23 (4.72). 08:31 stays: later is a little
closer on average, no better at worst, and four minutes later at the open. When either has no price at 08:31, the first
later minute both have, up to 08:35, and the answer says which; else no conversion that day, and why.

- ES: your own feed (the stored 1-minute bars of the chart's front contract), else Yahoo's ES=F. On a contract roll
  the feed and ES=F can be on two contracts (their prices at one minute ROLL_GAP or more apart): the basis then takes
  the contract the levels are for, the one whose price when they were made is nearer the price they carry (levels
  without a price: the feed's, the contract the chart draws them on).
- SPX: the index chart's own source (ext.py: IBKR, else Yahoo's ^GSPC). A day older than its 1-minute bars (Yahoo keeps
  7 days) takes its 5-minute bars, whose 08:30 bar closes at 08:35 (with ES at 08:35).
- Before 08:31 on a trading day (when the day's levels are there by then, or since the evening before): a provisional basis
  from the session before, ES at SPX's close (15:00 CT, 12:00 on a half day) minus SPX's close, the same minute (or the
  last of the 4 before it both have), until the open's basis is there (WAIT_UNTIL: Yahoo's ES=F comes about 10 minutes
  late).
- Days: NYSE's, from the app's calendar (exthours.trading_day: a day CME halts or closes for a US holiday is shut; a CME
  early close is a half day, its close 12:00 CT). A day's levels are those for its trade date as they stood at its
  close (the version shown last by then; live, the ones shown now), none when the newest by then are an earlier day's.
- until: bar replay's clock. Nothing after it counts: no level version, no minute that ended after it (a replayed 08:20
  has the provisional basis).

Alerts on these lines (kind "lvidx", on the index's quotes as its price alerts are: free_alerts.py, AlertEngine): the
lines the chart draws for the latest day, from this same answer (AlertLines), asked again as the chart asks (its
poll_ms: every minute, every 10 s around the open, at once when the levels change). So an alert set before 08:31 watches
the provisional lines (if it takes them, as a chart with Provisional lines on draws them) and the open's from the moment
they are there, as the chart switches."""
import asyncio
import logging
from datetime import date, datetime

from . import exthours, sessions, stopping
from .daily_levels import levels_root
from .store import connect

log = logging.getLogger(__name__)
# the future -> its index (the chart symbols that are it) and Yahoo's ticker for the future
PAIRS = {"ES": {"index": "SPX", "charts": ("SPX", "^GSPC"), "yahoo": "ES=F"},
         "NQ": {"index": "NDX", "charts": ("NDX", "^NDX"), "yahoo": "NQ=F"}}
OPEN = "08:31"          # the basis' moment, CT: the close of each one's 08:30 one-minute bar
OPEN_TRIES = 5          # ...or the first later minute both have: up to 08:35
WAIT_UNTIL = "08:50"    # the provisional basis stands until the open's is there, at most until then
CLOSE_TRIES = 5         # the provisional basis: at the close's minute, or the last of the 4 before it both have
MIN = 60_000
ROLL_GAP = 0.001        # the feed and ES=F this far apart (a share of the price) at one minute: two contracts
SETTLE = 15 * MIN       # another source's last bar counts as complete this long after its end (Yahoo's futures lag)
MAX_DAYS = 60
SOURCES = {"yahoo": "Yahoo", "ibkr": "IBKR", "alpaca": "Alpaca"}


def pair_of(index_symbol: str) -> str | None:
    """The future whose levels an index chart takes ("SPX": "ES"), or None."""
    s = (index_symbol or "").upper()
    return next((f for f, p in PAIRS.items() if s in p["charts"]), None)


def ct_ms(d: date, hhmm: str) -> int:
    return exthours._ct_ms(d, hhmm)


def day_list(clock: int, n: int) -> list[date]:
    """The n trading days up to the clock's (oldest first): the one in session or still to open today, else the next
    one (after the close, a weekend, a holiday: its levels can be out already)."""
    d = datetime.fromtimestamp(clock / 1000, sessions.CT).date()
    h = exthours.hours(d)
    cur = d if h and clock < h[1] else exthours.next_day(d)
    out = [cur]
    while len(out) < n:
        out.append(exthours.previous_day(out[-1]))
    return out[::-1]


def closes(bars, period_ms: int, clock: int, settled: bool) -> dict[int, float]:
    """Each complete bar's close at its end (the price at that moment), from bars [(open ms, close)] oldest first. A bar
    is complete once its end is at or before the clock; one from another source (settled False) also once a later bar
    has come or SETTLE has passed (its last bar may still form: Yahoo's is stamped with its last trade's time rather
    than its minute, and its futures come about 10 minutes late)."""
    out = {}
    n = len(bars)
    for i, (t, c) in enumerate(bars):
        if t % MIN or c is None:
            continue
        end = t + period_ms
        if end <= clock and (settled or i < n - 1 or end + SETTLE <= clock):
            out[end] = float(c)
    return out


def first_both(es: dict, idx: dict, ends: list[int]):
    """(end, ES, index) at the first of `ends` (in the order to try) where both have a price, else None."""
    for e in ends:
        if e in es and e in idx:
            return e, es[e], idx[e]
    return None


def es_order(feed: dict, yahoo: dict, ends: list[int], made_at: int | None, made_px: float | None):
    """The ES prices to try, in order, [(source, prices)], and a note: the feed, then Yahoo's ES=F. When the two are on
    different contracts (a roll: ROLL_GAP or more apart at the first of `ends` both have), only the levels' contract's:
    the one nearer the price the levels were made at (at the minute they were made, when both have it), else the
    feed's."""
    both = [e for e in ends if e in feed and e in yahoo]
    if not both or abs(feed[both[0]] - yahoo[both[0]]) < ROLL_GAP * abs(yahoo[both[0]]):
        return [("feed", feed), ("yahoo", yahoo)], ""
    at = made_at if made_at is not None and made_at in feed and made_at in yahoo else both[0]
    if made_px is not None and abs(made_px - yahoo[at]) < abs(made_px - feed[at]):
        return [("yahoo", yahoo)], "the levels' contract: your feed is on the next one"
    return [("feed", feed)], ""


def basis_from(feed: dict, yahoo: dict, idx: dict, ends: list[int], made_at=None, made_px=None):
    """(end, ES, index, ES source, note) at the first minute of `ends` the index and ES have both, the feed's ES first;
    or (None, why)."""
    order, note = es_order(feed, yahoo, ends, made_at, made_px)
    for src, es in order:
        got = first_both(es, idx, ends)
        if got:
            return (*got, src, note)
    if not any(e in idx for e in ends):
        return None, "no {index} price"
    if not any(e in es for _, es in order for e in ends):
        return None, "no {future} price" + (" from the levels' contract" if len(order) == 1 else "")
    return None, "{future} and {index} have no minute in common"


def convert(lines, basis: float) -> list:
    """[(name, future level, index level)]: each level minus the basis, to the cent."""
    return [[name, p, round(p - basis, 2)] for name, p in lines]


def level_date(ls) -> str | None:
    """The trade date a set of levels is for, YYYY-MM-DD."""
    if ls.date:
        return ls.date
    return None


def _made_at(ls) -> int | None:
    """The minute end at or before the levels were made (ms), if they say when."""
    try:
        t = datetime.fromisoformat(ls.created)
    except (TypeError, ValueError):
        return None
    ms = int((t if t.tzinfo else t.replace(tzinfo=sessions.CT)).timestamp() * 1000)
    return ms // MIN * MIN


def instrument(m, fut: str) -> str | None:
    """The chart symbol whose levels and minutes are the future's: itself, else a micro of it (MES: ES's levels)."""
    if fut in m.instruments:
        return fut
    return next((s for s in m.instruments if levels_root(s) == fut), None)


def _feed_rows(db_path, sym: str, starts: list[int]) -> list[tuple[int, float]]:
    db = connect(db_path, readonly=True)
    try:
        out = []
        for k in range(0, len(starts), 400):
            part = starts[k:k + 400]
            out += db.execute(f"SELECT t, c FROM bars_1m WHERE symbol=? AND t IN ({','.join('?' * len(part))}) ORDER BY t",
                              (sym, *part)).fetchall()
        return out
    finally:
        db.close()


async def _index_bars(m, index: str, spec: str):
    """The index chart's bars [(t, c)] of a timeframe and its source's name, or ([], why)."""
    try:
        d = await m.ext.bars(index, spec, True)
    except Exception as e:   # noqa: BLE001 (a source down, no ticker: no conversion, and why)
        return [], str(e) or type(e).__name__
    return [(b["t"], b["c"]) for b in d["bars"]], SOURCES.get(d.get("source"), d.get("source") or "")


async def _yahoo_bars(m, ticker: str, spec: str):
    try:
        bars, _ = await m.ext._yahoo(ticker, spec)
    except Exception as e:   # noqa: BLE001 (none from ES=F: the feed alone)
        return [], str(e) or type(e).__name__
    return [(b["t"], b["c"]) for b in bars], ""


def _hm(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, sessions.CT).strftime("%H:%M")


async def answer(m, fut: str, days: int, until: int | None, now: int) -> dict:
    """Each of the last `days` trading days of the future's index: its levels, its basis and the converted lines (see
    the module's doc). until: bar replay's clock (None: live at `now`)."""
    pair, clock = PAIRS[fut], now if until is None else until
    index, sym = pair["index"], instrument(m, fut)
    want = day_list(clock, max(1, min(MAX_DAYS, days)))
    cur = want[-1]
    # the minutes each day needs: its open's (08:30 to 08:34 bars), and the day's provisional one's (the close's last
    # five bars of the session before) and the minute its levels were made, for the feed
    levels = {}
    for d in want:
        h = exthours.hours(d)
        live = until is None and d == cur
        try:
            ls = (m.levels.get(sym) if live else m.levels.as_of(sym, min(clock, h[1]))) if sym else None
        except ValueError:
            ls = None
        levels[d] = ls
    first = min(ct_ms(want[0], "08:30"), exthours.hours(exthours.previous_day(cur))[1] - CLOSE_TRIES * MIN)
    starts = set()
    for d in want:
        o = ct_ms(d, OPEN) - MIN
        starts.update(o + k * MIN for k in range(OPEN_TRIES))
        if (ls := levels[d]) is not None and (at := _made_at(ls)) is not None:
            starts.add(at - MIN)
    p_close = exthours.hours(exthours.previous_day(cur))[1]
    starts.update(p_close - k * MIN for k in range(1, CLOSE_TRIES + 1))
    feed_rows = []
    if sym and getattr(m, "store", None) is not None:
        try:
            m.flush_for_read(sym)
            feed_rows = await asyncio.to_thread(_feed_rows, m.store.path, sym, sorted(starts))
        except Exception:   # a database that can't be read now: Yahoo's ES=F
            log.exception("index levels: %s minutes not read", sym)
    feed = closes(feed_rows, MIN, clock, True)
    (i1, src), (y1, _) = await asyncio.gather(_index_bars(m, index, "1m"), _yahoo_bars(m, pair["yahoo"], "1m"))
    idx, yahoo, why_idx = closes(i1, MIN, clock, False), closes(y1, MIN, clock, False), "" if i1 else src
    fine = set(idx)
    if not i1 or i1[0][0] > first:   # days older than its 1-minute bars: its 5-minute bars (08:35)
        (i5, src5), (y5, _) = await asyncio.gather(_index_bars(m, index, "5m"), _yahoo_bars(m, pair["yahoo"], "5m"))
        idx = {**closes(i5, 5 * MIN, clock, False), **idx}
        yahoo = {**closes(y5, 5 * MIN, clock, False), **yahoo}
        if i5:
            src, why_idx = src5 if not i1 else src, ""
    names = {"feed": f"your {fut} feed", "yahoo": f"Yahoo {pair['yahoo']}"}
    words = {"future": fut, "index": index}
    out = []
    for d in want:
        h = exthours.hours(d)
        ls = levels[d]
        row = {"date": d.isoformat(), "open": ct_ms(d, "08:30"), "close": h[1], "half": exthours.close_time(d) != exthours.CLOSE,
               "levels": None, "basis": None, "lines": [], "why": ""}
        out.append(row)
        ld = level_date(ls) if ls is not None else None
        if ld != d.isoformat():
            yet = until is None and d == cur and (ld is None or ld < d.isoformat())
            row["why"] = (f"no {fut} levels for {d.strftime('%a %b')} {d.day} yet" if yet
                          else f"no {fut} levels kept for that day" if ls is None
                          else f"no {fut} levels for that day (the newest then were for {ld})" if ld else f"the {fut} levels have no date")
            continue
        row["levels"] = ls.to_dict()
        made_at, made_px = _made_at(ls), ls.price
        if why_idx:
            row["why"] = f"basis not available: no {index} minutes ({why_idx})"
            continue
        ends = [ct_ms(d, OPEN) + k * MIN for k in range(OPEN_TRIES)]   # (none counts before it ends: closes)
        got = basis_from(feed, yahoo, idx, ends, made_at, made_px)
        kind = "open"
        if got[0] is None and clock < ct_ms(d, WAIT_UNTIL):   # before 08:31 (or its prices still to come)
            p = exthours.previous_day(d)
            close = exthours.hours(p)[1]
            back = [close - k * MIN for k in range(CLOSE_TRIES)]
            prov = basis_from(feed, yahoo, idx, back, made_at, made_px)
            if prov[0] is None:
                row["why"] = f"no provisional basis: {prov[1].format(**words)} at {p.strftime('%a')}'s close"
                continue
            got, kind = prov, "provisional"
        elif got[0] is None:
            row["why"] = f"basis not available: {got[1].format(**words)} from {OPEN} to {_hm(ct_ms(d, OPEN) + (OPEN_TRIES - 1) * MIN)} CT"
            continue
        end, es, ix, es_src, note = got
        basis = round(es - ix, 2)
        b = {"value": basis, "kind": kind, "at": end, "minute": _hm(end), "es": round(es, 2), "index": round(ix, 2), "es_from": es_src,
             "es_name": names[es_src], "index_name": src, "note": note, "coarse": end not in fine}
        if kind == "provisional":
            b["from"] = exthours.previous_day(d).isoformat()
        row["basis"] = b
        row["lines"] = convert(ls.lines(), basis)
    poll = 0
    if until is None:   # live: when to ask again (about the open: soon; else a minute)
        poll = 60_000
        r = out[-1]
        if r["levels"] and (r["basis"] is None or r["basis"]["kind"] == "provisional") and clock < ct_ms(cur, WAIT_UNTIL):
            opens = ct_ms(cur, OPEN)
            poll = 10_000 if clock >= opens else max(5_000, min(60_000, opens + 3_000 - clock))
    return {"future": fut, "index": index, "symbol": sym, "clock": clock, "replay": until is not None, "poll_ms": poll,
            "days": out}


# ---- alerts on the converted lines ------------------------------------------------------------------------------------

ALERT_TICK = {"ES": 0.25, "NQ": 0.25}   # an alert's Touch within and Re-arm after count the future's ticks (points)
POLL_MIN_MS = 5_000                     # asked again no sooner than this, as the chart (ixRequest)


def alert_tick(m, fut: str) -> float:
    """The tick an alert on the future's converted lines counts in: the future's (its instrument's, else ES's 0.25)."""
    sym = instrument(m, fut)
    inst = m.instruments.get(sym) if sym else None
    return getattr(inst, "tick_size", None) or ALERT_TICK.get(fut, 0.25)


class AlertLines:
    """The lines the "ES levels on SPX" alerts watch: for each future one of them is on, the latest day of answer() (the
    day in session or still to open, its levels and basis), as the chart draws it: asked again when that answer says
    (poll_ms) and at once when the levels change (levels_changed). lines() gives AlertEngine what it compares the index's
    quotes with."""

    def __init__(self, market):
        self.m = market
        self.got: dict[str, dict] = {}   # future -> {"day", "kind", "basis", "lines": [[name, future level, index level]],
                                         # "index_from", "es_from" (the basis' sources)}
        self.due: dict[str, int] = {}    # future -> when to ask again (ms)
        self.stats = {"asked": 0, "errors": 0, "last_error": ""}

    def wanted(self) -> set[str]:
        return {a.params.get("future") for a in self.m.alerts.alerts.values() if a.kind == "lvidx" and a.enabled} & set(PAIRS)

    def lines(self, fut: str, prov: bool = True) -> dict | None:
        """The latest day's lines of `fut` and its basis, or None (no levels for the day, no basis yet, a provisional one
        when the alert leaves those out, never asked)."""
        got = self.got.get(fut)
        if not got or not got["lines"] or (got["kind"] == "provisional" and not prov):
            return None
        return got

    def levels_changed(self):
        """New levels (a paste, the levels file or link): every future's answer asked for again at once."""
        self.due = {f: 0 for f in self.due}

    async def refresh(self, fut: str, now: int):
        """The future's answer as of now: its latest day kept, and when to ask again."""
        self.stats["asked"] += 1
        ans = await answer(self.m, fut, 1, None, now)
        d = ans["days"][-1]
        b = d.get("basis")
        self.got[fut] = {"day": d["date"], "kind": b["kind"] if b else None, "basis": b["value"] if b else None,
                         "lines": d["lines"] if b else [],
                         # where the basis' prices came from: an IBKR one makes its alerts IBKR's (ibkr_rule.lvidx_why)
                         "index_from": b["index_name"] if b else None, "es_from": b["es_from"] if b else None}
        self.due[fut] = now + max(POLL_MIN_MS, ans.get("poll_ms") or 60_000)

    async def step(self, now: int):
        """Each future an alert watches whose answer is due (or never asked) asked for; the others' dropped."""
        want = self.wanted()
        for fut in list(self.got):
            if fut not in want:
                self.got.pop(fut, None)
                self.due.pop(fut, None)
        for fut in sorted(want):
            if now >= self.due.get(fut, 0):
                try:
                    await self.refresh(fut, now)
                except Exception as e:   # noqa: BLE001  the last lines stand; asked again in a minute
                    self.stats["errors"] += 1
                    self.stats["last_error"] = f"{type(e).__name__}: {e}"[:200]
                    log.warning("ES levels on SPX alert lines for %s not worked out: %s", fut, type(e).__name__)
                    self.due[fut] = now + 60_000

    async def run(self, clock):
        """The loop (Market.start): a look every second, the answers asked only when due."""
        while True:
            await self.step(clock())
            await stopping.pause(1)
