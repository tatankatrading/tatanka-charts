"""The Journal's answers: GET /api/journal/report (the tab and the full view), the bars of a trade's picture, and the tags,
notes and settings. The report is made in a worker thread on one read-only connection, one at a time a server (m.journal_lock),
from the stored fills each time: trades (journal.py), the levels they were taken at (journal_levels.py), tags and notes
(journal_notes.py), then every number (journal_stats.py). The page only draws them.

Practice trades (bar replay; the practice_fills table, when there is one) are a source of their own and never in a number
with live ones. They are counted by when they were practiced (`made`), not by the date of the market replayed, and those of
days the chart had already shown (accounts ending in SEEN) only when asked for by name."""
import asyncio
import json
import logging
import sqlite3
from bisect import bisect_right
from datetime import date, datetime, timedelta
from typing import Literal

from . import journal, journal_levels, journal_notes, journal_stats as js, sessions
from .gapfill import ROLLED
from .store import connect

log = logging.getLogger(__name__)
SEEN = " (seen)"             # an account's practice trades on days the chart had already shown
ROLLS = "journal_rolls"      # every contract roll seen, {symbol: [ms, ...]} (ROLLED keeps a symbol's last one only)
ROLLS_MAX = 200
RANGES = {"7": 7, "30": 30, "90": 90, "365": 365}
DAY_MS, MIN = 86_400_000, 60_000
ONLY_MAX = 300               # filters in one ask: the accounts chosen (up to 200) are among them
STEPS, PIC_BARS, BARS_DAYS = (1, 2, 5, 15, 30, 60, 240), 240, 366   # a trade's picture
PIC_BEFORE, PIC_AFTER = 30 * MIN, 16 * MIN
PIECE = 100                  # trades encoded at a time
GONE = "That trade is not here any more: reload the journal"


# --- the period -------------------------------------------------------------------------------------------------------
def midnight(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, tzinfo=sessions.CT).timestamp() * 1000)


def period(range_: str, first: str | None, last: str | None, now: int, source: str = "live") -> tuple[date | None, date, int, int]:
    """(first day, last day, start ms, end ms) of a period; the first day of "all" is None. Live: trade dates, from the
    17:00 CT open the evening before, today being the last one that trades. Practice: calendar days, from midnight CT."""
    practice = source == "practice"
    opens = midnight if practice else sessions.day_open
    today = sessions.to_ct(now).date() if practice else js.trade_date(now)
    while not practice and (today.weekday() > 4 or sessions.holidays().get(today, {}).get("closed")):
        today -= timedelta(days=1)
    end = now + MIN
    if range_ == "custom":
        try:
            a, b = date.fromisoformat(first or ""), date.fromisoformat(last or "")
        except ValueError:
            a, b = today, None
        if b is None or a > b or not 1970 < a.year <= b.year < 2100:
            raise ValueError("from and to: dates, YYYY-MM-DD, from not after to")
        return a, b, opens(a), min(opens(b + timedelta(days=1)), end)
    if range_ == "all":
        return None, today, 0, end
    a = today if range_ == "today" else today - timedelta(days=today.weekday()) if range_ == "week" else today.replace(day=1) if range_ == "month" \
        else today - timedelta(days=RANGES[range_] - 1)
    return a, today, opens(a), end


# --- the trades ---------------------------------------------------------------------------------------------------------
def practice_rows(db: sqlite3.Connection, before: int | None = None, made_before: int | None = None, symbol: str | None = None,
                  account: str | None = None) -> list[dict]:
    """The practice fills, as the fills table's rows with `made` (when, in real time, each was made) and `mark`. before:
    market time (ms), made_before: real time. None without the table, or with one of another shape."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(practice_fills)")}
    if not cols >= set(journal.FIELDS):
        return []
    made = "made" if "made" in cols else "ts"
    q = f"SELECT {', '.join(journal.FIELDS)}, {made} AS made, {'mark' if 'mark' in cols else repr('')} AS mark FROM practice_fills WHERE 1=1"
    args = []
    for cond, v in ((" AND ts<?", before), (f" AND {made}<?", made_before), (" AND symbol=?", symbol), (" AND account=?", account)):
        if v is not None:
            q, args = q + cond, args + [v]
    names = (*journal.FIELDS, "made", "mark")
    return [dict(zip(names, r)) for r in db.execute(q + " ORDER BY ts", args)]


def practice_accounts(db: sqlite3.Connection) -> list[str]:
    try:
        return [r[0] for r in db.execute("SELECT DISTINCT account FROM practice_fills ORDER BY account")]
    except sqlite3.OperationalError:   # no such table (or column): no practice yet
        return []


def practice_trades(rows: list[dict], seen: bool = True) -> list[dict]:
    """journal.trades() of practice fills, each with when it was practiced (its last fill's `made`), its last fill's market
    time and its fills' marks. seen=False: without the ones on days already seen."""
    rows = [f for f in rows if seen or not f["account"].endswith(SEEN)]
    by_id, trs = {f["exec_id"]: f for f in rows}, journal.trades(rows)
    for t in trs:
        fills = [by_id[i] for i in t["every"]]
        t["made"] = max((f["made"] for f in fills), default=t["entry_ts"])
        t["last_ts"] = fills[-1]["ts"] if fills else t["entry_ts"]
        t["mark"] = "; ".join(dict.fromkeys(m for f in fills for m in (f["mark"] or "").split("; ") if m))
    return trs


def excursions(path, t: dict, tick: float, db, end: int, rolls: list[int]) -> None:
    """A trade's MAE and MFE. An open practice trade has none: up to now they would take in the market after the replay's
    clock."""
    if t["open"] and "made" in t:
        t["mae"] = t["mfe"] = None
        return
    k = bisect_right(rolls, t["entry_ts"])   # the first contract roll after its entry, if one is known
    journal.excursions(path, t, tick, db, end, rolls[k] if k < len(rolls) else 0)


def _picture(t: dict, now: int) -> list[int]:
    """[from, to) of a trade's picture: from half an hour before its entry's minute to 15 minutes after its exit's; a
    practice trade's ends with its last fill's minute: nothing a replay still running has not shown."""
    minute = lambda ts: ts - ts % MIN   # noqa: E731
    a = minute(t["entry_ts"]) - PIC_BEFORE
    if "made" in t:
        return [a, minute(t["last_ts"]) + MIN]
    return [a, now if t["open"] or t["exit_ts"] is None else minute(t["exit_ts"]) + PIC_AFTER]


def _row(t: dict) -> dict:
    """A trade as sent: money to the cent, prices without the last bits of an average, none of the sums' own fields."""
    out = {k: v for k, v in t.items() if k not in ("_in", "entry_no", "every", "last_ts")}
    for k in ("gross", "net"):
        out[k] = js.r2(t[k])
    for k in ("entry", "exit", "points"):
        out[k] = None if t[k] is None else round(t[k], 10)
    return out


def build(path, store, snap: dict) -> dict:
    """The report, in a worker thread. snap: what the event loop's objects held when it was asked (install())."""
    db = store.fills_db()   # NinjaTrader's fills and Jigsaw's
    try:
        return _build(db, path, store, snap)
    finally:
        db.close()


def _build(db, path, store, snap: dict) -> dict:
    source, start, end, now, only, unit = (snap[k] for k in ("source", "start", "end", "now", "only", "unit"))
    practice = source == "practice"
    if practice:
        every = practice_trades(practice_rows(db, made_before=end))
        trs = [t for t in every if t["open"] or t["made"] >= start]
        accounts = practice_accounts(db)
    else:
        every = journal.trades(*store.from_flat(start, end, db=db))
        trs = [t for t in every if t["open"] or (t["exit_ts"] or t["entry_ts"]) >= start]
        accounts = snap["accounts"]
    matcher = _levels(db, trs, snap)
    orphans, names = _notes(db, store, every, snap)
    if "tag" in only:   # picked in capitals it has no more (the quick list has it now, or not any more): the same tag
        only = {**only, "tag": {names.get(g.lower(), g) for g in only["tag"]}}
    for t in trs:
        shut = not t["open"] and t["exit_ts"] is not None
        t["date"] = js.trade_date(t["exit_ts"]).isoformat() if shut else None
        t["day"] = sessions.to_ct(t["made"]).date().isoformat() if practice else t["date"]
        t["held"] = t["exit_ts"] - t["entry_ts"] if shut and not t["unseen_exit"] and not t["from_position"] else None
    js.entries(trs, practice)

    named = only.get("account")
    counted = lambda a: a in named if named else not (practice and a.endswith(SEEN))   # noqa: E731
    base = trs if named else [t for t in trs if counted(t["account"])]
    kept = js.keep(base, only)
    pts, dd = js.curve(kept, days=practice)
    at = js.keep(base, only, but="at")
    of = lambda group: [t for t in at if group in js.classify(t, "at")]   # noqa: E731
    act = js.keep(base, only, but="act")
    reasons: dict[str, int] = {}
    for t in of("none"):
        if js.counted(t):
            reasons[t["lv"]["why"]] = reasons.get(t["lv"]["why"], 0) + 1
    ordered = sorted(kept, key=(lambda t: (t["made"], *js.order(t))) if practice else lambda t: (t["entry_ts"], t["account"], t["key"]), reverse=True)
    page = ordered[snap["offset"]:snap["offset"] + snap["limit"]]
    ticks = {s: i.tick_size for s, i in snap["instruments"].items()}
    for t in page:   # only what is listed: no statistic uses them
        t["mae"] = t["mfe"] = None
        for s in dict.fromkeys((t["symbol"], journal_levels.levels_root(t["symbol"]))):
            if s in ticks and t["mae"] is None:   # (a micro with no bars of its own: its full-size contract's, the same prices)
                x = {**t, "symbol": s}
                excursions(path, x, ticks[s], db, end, snap["rolls"].get(s, []))
                t["mae"], t["mfe"] = x["mae"], x["mfe"]
        t["pic"] = _picture(t, now)
    first = snap["first"] or min((t["day"] for t in trs if t["day"]), default=None)
    out = {"source": source, "from": first and str(first), "to": str(snap["last"]), "start": start, "end": end, "past": end < now, "unit": unit,
           "summary": js.summary(kept, unit), "curve": js.thin(pts, dd["at"]), "day_curve": js.by_day(kept)[0],
           "days": js.day_bars(js.keep(base, only, but="day"), only.get("day", ())),
           "levels": {**{g["id"]: g for g in js.breakdown(at, "at", unit, only.get("at", ()))}, "reasons": reasons,
                      "diff": js.compare(of("yes"), of("no"), unit),
                      "act_diff": js.compare(*([t for t in act if js.classify(t, "act") == [g]] for g in ("fade", "with")), unit)},
           "accounts": _accounts(trs, accounts, counted), "symbols": sorted({t["symbol"] for t in trs}),
           "tags": sorted({x for t in trs for x in t["tags"]}, key=str.lower),
           "trades": [_row(t) for t in page], "total": len(kept), "orphans": orphans, "settings": snap["settings"], "adr": _adr(matcher, trs, snap),
           "jigsaw": None if practice else snap.get("jigsaw")}
    if snap["view"] == "full":
        out["groups"] = _cards(base, kept, only, unit)
    return out


def encoded(out: dict) -> bytes:
    """The report as JSON, in the worker thread too: a year's CSV (some 5,000 trades) encoded on the event loop held the live
    chart up for half a second. In pieces, as one long one would hold it up from here as well."""
    dump = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode
    rows = lambda v: "[" + ",".join(dump(v[i:i + PIECE])[1:-1] for i in range(0, len(v), PIECE)) + "]"   # noqa: E731
    return ("{" + ",".join(f"{dump(k)}:{rows(v) if isinstance(v, list) else dump(v)}" for k, v in out.items()) + "}").encode()


def _levels(db, trs: list[dict], snap: dict):
    """Each trade's `lv`. One that fails says so and is not matched; the rest of the report stands."""
    failed, matcher = None, None
    try:
        matcher = journal_levels.Matcher(db, snap["instruments"], snap["rolls"], snap["settings"], snap["daily"])
    except Exception as e:   # noqa: BLE001
        failed = e
    for t in trs:
        try:
            t["lv"] = matcher.match(t) if matcher else {**journal_levels.NONE, "why": "error"}
        except Exception as e:   # noqa: BLE001
            failed, t["lv"] = e, {**journal_levels.NONE, "why": "error"}
    if failed is not None:
        log.error("journal: trades not matched with the day's levels", exc_info=failed)
    return matcher


def _adr(matcher, trs: list[dict], snap: dict) -> dict[str, float]:
    """Today's average day's range of each market in the period (the settings sheet shows the distances in points)."""
    out = {}
    for s in {t["symbol"] for t in trs}:
        s = s if s in snap["instruments"] else journal_levels.levels_root(s)
        try:
            x = matcher.adr(s, js.trade_date(snap["now"])) if matcher and s in snap["instruments"] else None
        except Exception:   # noqa: BLE001   (said by _levels)
            x = None
        if x is not None:
            out[s] = round(x, 6)
    return out


def _notes(db, store, every: list[dict], snap: dict) -> tuple[list[dict], dict[str, str]]:
    """Tags and notes on the trades, a tag in one spelling. Returns the ones of the period with no trade, newest first, and
    the spellings. If they can't be read, the trades show without them."""
    source, start, end, now, only = (snap[k] for k in ("source", "start", "end", "now", "only"))
    try:
        notes = journal_notes.load(db, source)
        names = journal_notes.spellings(notes, snap["settings"]["tags"])
        for n in notes:
            n["tags"] = [names[t.lower()] for t in n["tags"]]
        both = store.fills_same if source == "live" else None
        lost = journal_notes.attach(every, notes, min(now, end - 1), both and (lambda: both(db)))
        if source == "practice":   # a trade practiced after the period's end was not read: its note is no orphan
            lost = [n for n in lost if not _stored(db, [n["key"], *n["ids"]])]
        else:
            lost = [n for n in lost if start <= n["entry_ts"] < end]
    except Exception:   # noqa: BLE001
        log.exception("journal: tags and notes not read")
        for t in every:
            t["tags"], t["note"] = [], ""
        return [], {}
    want = only.get("account")
    return [{**{k: n[k] for k in ("account", "key", "contract", "entry_ts", "tags", "note")}, "side": "long" if n["side"] > 0 else "short"}
            for n in sorted(lost, key=lambda n: -n["entry_ts"]) if not want or n["account"] in want], names


def _stored(db, ids: list[str]) -> bool:
    try:
        return any(db.execute("SELECT 1 FROM practice_fills WHERE exec_id=? LIMIT 1", (i,)).fetchone() for i in ids)
    except sqlite3.OperationalError:
        return False


def _accounts(trs: list[dict], names: list[str], counted) -> list[dict]:
    n, net = {}, {}
    for t in trs:
        if js.counted(t):
            n[t["account"]] = n.get(t["account"], 0) + 1
            net[t["account"]] = net.get(t["account"], 0.0) + t["net"]
    return [{"name": a, "trades": n.get(a, 0), "net": js.r2(net.get(a, 0.0)), "on": counted(a), "seen": a.endswith(SEEN)}
            for a in sorted({*names, *(t["account"] for t in trs)}, key=lambda a: (a.lower(), a))]


def _cards(base: list[dict], kept: list[dict], only: dict, unit: str) -> list[dict]:
    """The full view's cards, each over every filter but its own dim's, so another of its groups can still be picked. The
    accounts' over all of them: accounts are chosen in the menu. One with a single group of names says nothing: left out."""
    out = []
    for dim in js.CARDS:
        title, note, fixed = js.DIMS[dim]
        on = only.get(dim, set()) if dim != "account" else set()
        rows = js.breakdown(kept if dim == "account" else js.keep(base, only, but=dim), dim, unit, on)
        if fixed is None and len(rows) < 2 and dim not in only:
            continue
        out.append({"id": dim, "title": title, "note": note, "groups": rows})
    return out


# --- the picture's bars -----------------------------------------------------------------------------------------------------
def bars(path, symbol: str, start: int, end: int) -> dict:
    """The stored 1-minute bars of [start, end) in the smallest step that gives PIC_BARS bars or fewer."""
    db = connect(path, readonly=True)
    try:
        rows = db.execute("SELECT t, o, h, l, c FROM bars_1m WHERE symbol=? AND t>=? AND t<? ORDER BY t", (symbol, start, end)).fetchall()
    finally:
        db.close()
    step = next((s for s in STEPS if len({r[0] // (s * MIN) for r in rows}) <= PIC_BARS), STEPS[-1])
    out: list[list] = []
    for t, o, h, lo, c in rows:
        t -= t % (step * MIN)
        if out and out[-1][0] == t:
            b = out[-1]
            b[2], b[3], b[4] = max(b[2], h), min(b[3], lo), c
        else:
            out.append([t, o, h, lo, c])
    return {"step": step, "bars": out}


# --- the routes ----------------------------------------------------------------------------------------------------------------
async def _left(request) -> bool:
    """Nobody waits for the answer any more. (Not request.is_disconnected(): it looks for one step only, and through the
    app's login step the news takes about ten, so it always said no.)"""
    async def gone():
        while (await request.receive())["type"] != "http.disconnect":
            pass
    asked = asyncio.ensure_future(gone())
    for _ in range(100):   # steps, not a time: nothing is waited for, and a busy loop takes as many
        await asyncio.sleep(0)
        if asked.done():
            return asked.exception() is None
    asked.cancel()
    await asyncio.wait([asked])
    return False


def rolls(store) -> dict[str, list[int]]:
    """Every contract roll known in the stored bars, {symbol: [ms, ...]}: the last ones the app noted (ROLLED) are added to
    the list as they are seen, so an older one stays known. A failed write is logged: asked again at the next report."""
    whole = lambda x: isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0   # noqa: E731
    have, last = store.get_setting(ROLLS, {}), store.get_setting(ROLLED, {})
    out = {s: sorted({int(x) for x in v if whole(x)}) for s, v in have.items() if isinstance(v, list)} if isinstance(have, dict) else {}
    new = {s: int(x) for s, x in last.items() if whole(x) and int(x) not in out.get(s, ())} if isinstance(last, dict) else {}
    if new:
        for s, x in new.items():
            out[s] = sorted({*out.get(s, ()), x})[-ROLLS_MAX:]
        try:
            store.set_setting(ROLLS, out)
        except sqlite3.Error as e:
            log.warning("journal: contract rolls not kept: %s", e)
    return out


def _jigsaw(m) -> dict | None:
    """What the page says of Jigsaw's logs (jigsaw.py): {line, last: the last line's time}; None without it, or while it is off."""
    jig = getattr(m, "jigsaw", None)
    if jig is None:
        return None
    try:
        line, last = jig.line(), jig.last_ts()
    except Exception:   # noqa: BLE001   the journal goes on without it
        log.exception("Jigsaw's line left out")
        return None
    return {"line": line, "last": last} if line or last else None


def _opened(db, source: str, account: str, key: str) -> dict | None:
    """What opened a trade, as stored: its account, contract, side and time; None when it is not there. A practice trade by
    its key alone: its account may have changed since the page asked."""
    if source == "practice":
        try:
            r = db.execute("SELECT account, contract, side, ts FROM practice_fills WHERE exec_id=?", (key,)).fetchone()
        except sqlite3.OperationalError:
            return None
    elif key.startswith("pos:"):
        contract, _, ts = key[4:].rpartition(":")
        r = db.execute("SELECT account, contract, qty, ts FROM positions WHERE account=? AND contract=? AND ts=?",
                       (account, contract, int(ts) if ts.isdecimal() else -1)).fetchone()
    else:
        r = db.execute("SELECT account, contract, side, ts FROM fills WHERE account=? AND exec_id=?", (account, key)).fetchone()
    return r and {"account": r[0], "contract": r[1], "side": 1 if r[2] > 0 else -1, "entry_ts": r[3]}


def install(app, M):
    from fastapi import Body, HTTPException, Query, Request, Response
    from pydantic import BaseModel, Field

    from .market import now_ms

    Source = Literal["live", "practice"]
    Name = Query(min_length=1, max_length=journal_notes.NAME_LEN)

    def told(source: str | None, page: str | None):
        M().broadcast({"type": "journal", "source": source, "page": page})

    def written(what):
        """A write on the server's own connection: a refused value is a 400, a database that can't be written a 503."""
        try:
            return what()
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        except sqlite3.Error as e:
            log.warning("journal: not saved: %s", e)
            raise HTTPException(503, "Not saved: the database cannot be written now") from None

    def answer(store) -> dict:
        return {**journal_notes.settings(store), "chosen": journal_notes.chosen(store)}

    @app.get("/api/journal/report")
    async def journal_report(request: Request, source: Source = "live", range: Literal["today", "week", "month", "7", "30", "90", "365", "all", "custom"] | None = None,
                             from_: str | None = Query(None, alias="from", max_length=10), to: str | None = Query(None, max_length=10),
                             only: list[str] = Query([]), unit: Literal["trade", "contract"] = "trade", view: Literal["tab", "full"] = "tab",
                             limit: int = Query(300, ge=1, le=20_000), offset: int = Query(0, ge=0)):
        """Your trades of a period with every number of the Journal: summary, curve, days, trades at levels, groups (view=full)
        and the trades themselves, newest first. only: dim:id, any of those of one dim, all of the dims (journal_stats)."""
        m, now = M(), now_ms()
        try:
            first, last, start, end = period(range or ("all" if source == "practice" else "30"), from_, to, now, source)
            if len(only) > ONLY_MAX:
                raise ValueError(f"up to {ONLY_MAX} filters")
            wanted = js.parse_only(only)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        lock = getattr(m, "journal_lock", None)
        if lock is None:
            lock = m.journal_lock = asyncio.Lock()
        async with lock:   # one at a time, however many pages are open: the thread pool stays free
            if await _left(request):   # it waited here, and the page asked something else meanwhile
                return Response(status_code=499)
            m.flush_for_read()
            snap = {"source": source, "first": first, "last": last, "start": start, "end": end, "now": now, "only": wanted, "unit": unit,
                    "view": view, "limit": limit, "offset": offset, "instruments": dict(m.instruments), "settings": answer(m.store),
                    "rolls": rolls(m.store), "daily": m.daily, "accounts": m.store.fill_accounts(), "jigsaw": _jigsaw(m)}
            made = await asyncio.to_thread(lambda: encoded(build(m.store.path, m.store, snap)))
        return Response(made, media_type="application/json")

    @app.get("/api/journal/bars")
    async def journal_bars(symbol: str = Query(max_length=20), start: int = Query(ge=0, le=4_102_444_800_000), end: int = Query(ge=0, le=4_102_444_800_000)):
        """Bars for a trade's picture: [t, o, h, l, c] in the smallest step of minutes that gives 240 or fewer."""
        m, sym = M(), symbol.upper()
        if sym not in m.instruments:
            raise HTTPException(404, f"unknown symbol {symbol}")
        if not 0 <= end - start <= BARS_DAYS * DAY_MS:
            raise HTTPException(400, f"start..end must be 0 to {BARS_DAYS} days")
        m.flush_for_read()
        return await asyncio.to_thread(bars, m.store.path, sym, start, end)

    class NoteIn(BaseModel):
        source: Source = "live"
        account: str = Field(min_length=1, max_length=journal_notes.NAME_LEN)
        key: str = Field(min_length=1, max_length=200)
        ids: list[str] = Field([], max_length=journal_notes.IDS_MAX)
        was: list[str] = Field([], max_length=journal_notes.IDS_MAX)
        tags: list[str] = Field([], max_length=100)
        note: str = Field("", max_length=20_000)
        page: str | None = Field(None, max_length=40)

    @app.put("/api/journal/note")
    async def journal_note(body: NoteIn):
        """A trade's tags and note, whole; none of either takes them off."""
        store = M().store

        def look():
            db = store.fills_db()   # (one of Jigsaw's trades too)
            try:
                return _opened(db, body.source, body.account, body.key)
            finally:
                db.close()
        at = await asyncio.to_thread(written, look)
        if at is None:
            raise HTTPException(404, GONE)

        def put():
            mine = journal_notes.rows_of(at["account"], (body.key, *body.was))   # (this trade's own spelling is no other trade's)
            others = [n for n in journal_notes.load(store.db, body.source) if (n["account"], n["key"]) not in mine]
            tags, note = journal_notes.clean_note(body.tags, body.note, journal_notes.spellings(others, journal_notes.settings(store)["tags"]))
            when = journal_notes.save(store, body.source, {**at, "key": body.key, "ids": body.ids, "tags": tags, "note": note}, body.was)
            return {"key": body.key, "account": at["account"], "tags": tags, "note": note, "updated": when}
        out = written(put)
        told(body.source, body.page)
        return out

    @app.delete("/api/journal/note")
    async def journal_note_delete(source: Source, account: str = Name, key: str = Query(min_length=1, max_length=200),
                                  page: str | None = Query(None, max_length=40)):
        if not written(lambda: journal_notes.delete(M().store, source, account, key)):
            raise HTTPException(404, "That note is not here any more: reload the journal")
        told(source, page)
        return {"ok": True}

    @app.get("/api/journal/settings")
    async def journal_settings():
        return answer(M().store)

    @app.put("/api/journal/settings")
    async def journal_settings_put(body: dict = Body(...)):
        """Any part of them; checked with what is stored."""
        store, page = M().store, str(body.pop("page", None) or "")[:40] or None
        written(lambda: journal_notes.save_settings(store, body))
        told(None, page)
        return answer(store)

    class RenameIn(BaseModel):
        from_: str = Field(alias="from", max_length=100)
        to: str = Field(max_length=100)
        page: str | None = Field(None, max_length=40)

    @app.post("/api/journal/tags/rename")
    async def journal_tag_rename(body: RenameIn):
        """A tag's new name in the list and on every trade that has it, live and practice."""
        n = written(lambda: journal_notes.rename(M().store, body.from_, body.to))
        told(None, body.page)
        return {"changed": n}
