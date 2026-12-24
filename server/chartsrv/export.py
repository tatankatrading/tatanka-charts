"""Save data (CSV): what the page's files need from the server (web/export.js writes every file, so there is one format).

- GET /api/export/bars: the bars before the chart's first one, for a range of dates further back than what is loaded.
  They are the bars one long chart would have there, as older history's are (older.py), but read for a file: long
  stretches, newest first, without the VWAPs, each in a worker process, streamed a line of JSON at a time.
- GET /api/export/info: how far back the stored history goes.
- GET /api/export/alert-events: the fired-alert log, whole or by date and symbol, or only how many those are.

The stream's last line is {"end": true, ...}, and a file without it is never saved (web/export.js): an answer that fails
half way ends as if it were complete (Starlette's http middleware closes it), so its length says nothing. Newest first,
because a file cut at its row limit then loses its oldest days and still joins the chart's own bars.

Only reads: nothing here writes to the database, and nothing is kept between requests."""
import asyncio
import json
import logging
import time
from datetime import timedelta

from fastapi import HTTPException, Query, Request
from starlette.responses import Response, StreamingResponse

from . import older, sessions, workers
from .bars import BarSpec, make_series, parse_spec
from .store import bar_1m_start, connect, iter_bars_1m, iter_ticks_range

log = logging.getLogger(__name__)
MAX_ROWS = 1_000_000          # rows in one file: a spreadsheet's sheet holds 1,048,576
MAX_EVENTS = 20_000           # fired alerts in one answer (upkeep.py keeps 10,000)
MAX_TS = 4_102_444_800_000    # 2100: as the other routes take times
LINE_BARS = 5_000             # bars in one line of the stream: 300 KB at most
STRETCH_MINUTES = 60_000      # stored minutes read at a time for minute and hour bars (well under a second)
CAL_STRETCH_MINUTES = 250_000 # ...and for D, W and M bars, each of many of them (under a second too)
FOLDS = 10                    # holiday halts in a row that count toward one trade date: never this many
FAILED = "The stored bars could not be read. The server's log says why."


# --- one stretch of a file's bars, in a worker process ----------------------------------------------------------------
def _first_session(cal, open_: int) -> int:
    """The open of the first session of the D, W or M bar that holds the session opening at `open_`: with the holiday
    halts before it that count toward its first trade date (MLK Day's session is in Tuesday's bar)."""
    first = sessions.session_start(cal.bucket(open_))
    for _ in range(FOLDS):
        prev = sessions.previous_session_start(first)
        if sessions.counts_toward(prev, cal.group) < first:
            break
        first = prev
    return first


def _bar_end(cal, open_: int) -> int:
    """The open of the first session after the D, W or M bar that holds the session opening at `open_`."""
    bar, t = cal.bucket(open_), open_
    for _ in range(400 * cal.spec.mult):   # (365 days, 52 weeks or 12 months are the longest bars)
        t = sessions.next_session_start(t)
        if cal.bucket(t) != bar:
            break
    return t


def _minutes(db_path, db, symbol: str, spec: BarSpec, make, group: str | None, start: int, before: int):
    """Minute and longer bars from the stored 1-minute bars: from the open of the session holding the n-th stored minute
    back, as bars restart at each session's open, so none is in two stretches; D, W and M bars from the first session of
    the bar holding it, and to the end of the bar that `before` falls in (a range ending on a Wednesday must not give a
    week of three days). Returns (bars, where the next stretch ends)."""
    upto, lo = before, sessions.session_start(start)
    cal = make_series(spec, 1, 0, 1, studies=False, group=group) if spec.cal else None   # which sessions share a bar (RTH too)
    if cal:
        upto, lo = max(before, _bar_end(cal, sessions.session_start(before - 1))), _first_session(cal, lo)
    latest = older._latest(db, symbol, upto, True, False)
    if latest is None or latest < lo:
        return [], None
    back = bar_1m_start(db_path, symbol, latest + 1, CAL_STRETCH_MINUTES if cal else STRETCH_MINUTES)
    if not back:   # fewer are stored: all of them
        back = db.execute("SELECT MIN(t) FROM bars_1m WHERE symbol=?", (symbol,)).fetchone()[0]
    since = sessions.session_start(back)
    since = max(lo, _first_session(cal, since) if cal else since)
    s = make()
    for b in iter_bars_1m(db_path, symbol, since, upto, db):
        s.on_bar(b)
    return list(s.bars), since


def _seconds(db_path, db, symbol: str, make, start: int, before: int, max_rowid: int):
    """Seconds bars: one session of the stored trades, as far back as those go."""
    latest = older._latest(db, symbol, before, False, True)
    if latest is None or latest < start:
        return [], None
    since = max(sessions.session_start(latest), sessions.session_start(start))
    s = make()
    for tk in iter_ticks_range(db_path, symbol, since, before, max_rowid):
        s.on_tick(tk)
    return list(s.bars), since


def _session(db_path, db, symbol: str, spec: BarSpec, make, start: int, before: int, have: int, max_rowid: int, built):
    """Tick, volume, range and Renko bars: one session, exactly as older history builds it (older._session), its 1-minute
    bars where its trades are not all stored. Returns (bars, where the next stretch ends, some are from minutes)."""
    fb = spec.kind in older.FALLBACK
    latest = older._latest(db, symbol, before, fb, True)
    if latest is None or latest < start:
        return [], None, False
    open_ = sessions.session_start(latest)
    # the chart's own sessions (the one before the current one on) are built from their trades (older._sessions)
    recent = sessions.previous_session_start(sessions.session_start(built or int(time.time() * 1000)))
    bars, approx = older._session(db_path, db, symbol, lambda n: make(), open_, before, fb, max_rowid, open_ >= recent, have)
    return bars, open_, approx


def block(db_path, symbol: str, spec: BarSpec, tick_size: float, decimals: int, rth, rth_only: bool, group: str | None,
          start: int, before: int, have: int, limit: int, max_rowid: int, built: int | None = None):
    """The newest stretch of the bars opening in [start, before), at most `limit` of them, the oldest left out. have: how
    many of the chart's bars open on `before`'s millisecond (tick, volume, range and Renko bars: the ones before those
    are sent too). Returns (lines: the stream's, as bytes, the newest bars' first; rows; the oldest one's open, or None;
    cut: some were left out; approx: some are built from 1-minute bars; the `before` of the next stretch, or None: that
    was all of them)."""
    def make():   # (no VWAPs: a file has the chart's own, or none)
        return make_series(spec, tick_size, decimals, 10 ** 7, rth, studies=False, rth_only=rth_only, group=group)

    db, approx, tied = connect(db_path, readonly=True), False, False
    try:
        if spec.from_minutes:
            bars, nxt = _minutes(db_path, db, symbol, spec, make, group, start, before)
        elif spec.kind == "time":
            bars, nxt = _seconds(db_path, db, symbol, make, start, before, max_rowid)
        else:
            bars, nxt, approx = _session(db_path, db, symbol, spec, make, start, before, have, max_rowid, built)
            tied = True   # (those opening on `before` are sorted out by older._session)
    finally:
        db.close()
    bars = [b for b in bars if start <= b.t and (b.t < before or tied)]
    cut = len(bars) > limit
    if cut:
        bars = bars[len(bars) - limit:]
    if nxt is not None and nxt <= start:
        nxt = None
    return _lines(bars, nxt), len(bars), bars[0].t if bars else None, cut, approx and bool(bars), nxt


def _lines(bars, nxt) -> list[bytes]:
    """The stream's lines for a stretch: LINE_BARS bars each, the newest first; one with only how far it got when there
    are none (a chart's hours with nothing stored in them), for the progress."""
    out = []
    for hi in range(len(bars), 0, -LINE_BARS):
        rows = [[b.t, b.o, b.h, b.l, b.c, b.v, None if b.v and not b.bv and not b.sv else b.bv - b.sv]   # (no side known: no delta)
                for b in bars[max(0, hi - LINE_BARS):hi]]
        out.append(_line({"bars": rows}))
    return out or ([_line({"at": nxt})] if nxt is not None else [])


def _line(d: dict) -> bytes:
    return json.dumps(d, separators=(",", ":")).encode() + b"\n"


def stored_before(db_path, symbol: str, spec: BarSpec, rth, rth_only: bool, t: int) -> bool:
    """Something a bar of this chart is built from is stored from before `t`. On an RTH chart only its hours count: the
    night before the first day stored is no older bar."""
    fb = spec.kind in older.FALLBACK
    s = make_series(spec, 1, 0, 1, rth, studies=False, rth_only=rth_only)
    db = connect(db_path, readonly=True)
    try:
        while (got := older._latest(db, symbol, t, spec.from_minutes or fb, not spec.from_minutes)) is not None and not s.in_hours(got):
            day = sessions.to_ct(got)   # outside them: on from that day's close, or before its open from the day before's
            close = s.rth_clock.window(day)[1]
            t = close if got >= close else s.rth_clock.window(day - timedelta(days=1))[1]
        return got is not None
    finally:
        db.close()


# --- the stream ----------------------------------------------------------------------------------------------------
async def _stream(request: Request, m, gate, job: tuple, start: int, before: int, have: int, limit: int, max_rowid: int, built):
    """The lines of one file's older bars. job: block's arguments from the database to the holiday group. One stretch at a
    time in the workers, whoever's (gate): a chart opened meanwhile waits for one at most, and two files at once take
    turns. The gate is never held while lines are sent: a page that stops reading (a phone put away) holds no one up."""
    rows, first, cut, approx, at = 0, before, False, False, before
    try:
        while at is not None and not cut:
            async with gate:
                if await request.is_disconnected():   # the page was closed, or Stop: no more is read for no one
                    return
                # with nothing left of the limit it goes on until it finds a bar to leave out: only then is it a cut file
                lines, n, oldest, cut, apx, at = await workers.run("chart", block, *job, start, at, have, limit - rows, max_rowid, built)
            rows, have, approx = rows + n, 0, approx or apx
            first = first if oldest is None else oldest
            for ln in lines:
                yield ln
        db_path, symbol, spec, _tick, _dec, rth, rth_only, _group = job
        more = cut or await asyncio.to_thread(stored_before, db_path, symbol, spec, rth, rth_only, first)
        yield _line({"end": True, "rows": rows, "cut": cut, "more": more, "approx": approx})
    except Exception:   # noqa: BLE001  (said in a line of its own: the status is long sent)
        log.exception("the bars for a file: %s %s", job[1], job[2].text)
        yield _line({"error": FAILED})


# --- how far back, and the fired alerts ------------------------------------------------------------------------------
def info(db_path, symbol: str) -> dict:
    db = connect(db_path, readonly=True)
    try:
        def one(sql):
            return db.execute(sql, (symbol,)).fetchone()[0]
        return {"minutes": one("SELECT MIN(t) FROM bars_1m WHERE symbol=?"), "trades": one("SELECT MIN(ts) FROM ticks WHERE symbol=?")}
    finally:
        db.close()


def alert_log(db_path, start: int | None, end: int | None, symbol: str | None, count: bool = False) -> bytes:
    """The fired alerts of [start, end), oldest first, as JSON: made here, in a thread (10,000 of them would hold the
    server's loop). Past MAX_EVENTS the newest. count: only how many those are, and the first and last one's time."""
    where = [(sql, v) for sql, v in (("ts>=?", start), ("ts<?", end), ("symbol=?", symbol)) if v is not None]
    taken = (f"SELECT * FROM alert_events {'WHERE ' + ' AND '.join(w for w, _ in where) if where else ''} "
             "ORDER BY ts DESC, id DESC LIMIT ?")
    args = (*(v for _, v in where), MAX_EVENTS)
    db = connect(db_path, readonly=True)
    try:
        if count:
            out = dict(zip(("count", "first", "last"), db.execute(f"SELECT COUNT(*), MIN(ts), MAX(ts) FROM ({taken})", args).fetchone()))
        else:
            cur = db.execute(taken, args)
            names = [c[0] for c in cur.description]
            out = {"events": [dict(zip(names, r)) for r in cur.fetchall()][::-1]}
    finally:
        db.close()
    return json.dumps(out, separators=(",", ":"), ensure_ascii=False).encode()


def install(app, M):
    """The routes, behind the login as all of /api. M: the running Market."""
    @app.get("/api/export/info")
    async def export_info(symbol: str = Query("", max_length=60)):
        """How far back a file can go: the symbol's first stored 1-minute bar and trade (epoch ms; null for none, and for a
        symbol with no live chart)."""
        return await asyncio.to_thread(info, M().store.path, symbol.upper())

    @app.get("/api/export/bars")
    async def export_bars(request: Request, symbol: str, spec: str, start: int = Query(ge=0, le=MAX_TS),
                          before: int = Query(ge=0, le=MAX_TS), rth: bool = False, have: int = Query(0, ge=0, le=older.MAX_COUNT),
                          limit: int = Query(MAX_ROWS, ge=1, le=MAX_ROWS)):
        """The bars opening in [start, before) of a live chart, for a file: newline-delimited JSON, the newest stretch
        first, each line's bars oldest first ({"bars": [[t, open, high, low, close, volume, delta or null], ...]}), then
        {"end": true, rows, cut (stopped at `limit`, the oldest left out), more (older ones are stored), approx (some are
        built from 1-minute bars)}, or {"error": "..."} and no end. have: as /api/older's."""
        m = M()
        sym = symbol.upper()
        if sym not in m.instruments:
            raise HTTPException(404, f"unknown symbol {symbol}")
        try:
            sp = parse_spec(spec)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        if start >= before:
            raise HTTPException(400, "start must be before before")
        inst = m.instruments[sym]
        rth = bool(rth and inst.rth)
        e = m.series.get((sym, sp.text + ("@rth" if rth else ""))) if hasattr(m, "series") else None   # the chart's own bars
        gate = getattr(m, "export_gate", None)
        if gate is None:
            gate = m.export_gate = asyncio.Semaphore(1)
        job = (m.store.path, sym, sp, inst.tick_size, inst.decimals, inst.rth, rth, inst.calendar)
        return StreamingResponse(_stream(request, m, gate, job, start, before, have, limit, m.store.max_tick_rowid(),
                                         getattr(e, "built", None)),
                                 media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})

    @app.get("/api/export/alert-events")
    async def export_alert_events(start: int | None = Query(None, ge=0, le=MAX_TS), end: int | None = Query(None, ge=0, le=MAX_TS),
                                  symbol: str | None = Query(None, max_length=60), count: bool = False):
        """The fired alerts with start <= ts < end, of one symbol or all, oldest first: the whole log kept, where
        /api/alert-events has the newest 500 at most. count: only {count, first, last} (epoch ms, null for none)."""
        body = await asyncio.to_thread(alert_log, M().store.path, start, end, symbol or None, count)
        return Response(body, media_type="application/json", headers={"Cache-Control": "no-store"})
