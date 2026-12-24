"""Practice trading in bar replay: the runs, their fills and their settings, and the routes under /api/practice.

The server decides every fill (practice.py has the rules): the page sends what you did and the replay's clock, the run is
moved to that clock on the stored trades and 1-minute bars, and only then the order is taken. So a timeframe change, an RTH
chart, a phone or a lost answer changes no fill. Nothing here can reach a real order, and nothing real is written: the fills
go to a table of their own (practice_fills, the columns of the real fills first), which the Journal reads as `practice`.

- A **run** is one replay you traded in: its clock, and a book per symbol (practice.new_book), kept as JSON in its row after
  every action, so a reload or a restart goes on where it was. Its fills' contract is "ES #12" (12: the run), so two replays of
  one day never mix in journal.trades.
- **Sessions** are names to keep runs apart. Account: "Practice", or "Practice: <name>".
- **Seen before**: practice_seen holds, per market, the spans of time bar replay has shown. A trade with an order placed where
  later bars of that day had been shown goes to the account ending in " (seen)": never in one number with the others.

Every write is one transaction on the server's own connection (store.db), on the event loop: a commit on another one would
look like another program's (app.watch_db) and restart the server. Reading bars and trades runs in a thread, on a read-only
connection of its own."""
import asyncio
import json
import logging
import random
import sqlite3
import statistics
import time
from collections import defaultdict
from datetime import datetime, timedelta

from . import amt_daily, journal, practice, replay, roll_shift, sessions
from .gapfill import ROLLED
from .indicators import MICRO_PAIRS
from .store import connect

try:
    from . import journal_notes   # the Journal's tags and notes: they move with a trade that changes account
except ImportError:
    journal_notes = None

log = logging.getLogger(__name__)

SETTING = "practice"
FIRST = "Practice"           # the first session: always there, never renamed
SEEN = " (seen)"             # the account of trades placed where the chart had already shown what came next
MIN = practice.MIN
DAY_MS = 86_400_000
YEARS_20 = 20 * 366 * DAY_MS
AHEAD = 10 * DAY_MS          # the last bar of hours that are over can end later than now: a 4h chart's at 17:00 (it is 16:30), a year's bar a week on
QTY_MAX, ORDERS_MAX, TICKS_MAX, SESSIONS_MAX, NAME_MAX = 100, 20, 10_000, 200, 40
ACTS_KEPT = 20               # the last action ids a run keeps: one of them sent again (its answer was lost) does nothing
RECENT_DAYS = 5              # Random day leaves the last sessions out: they are fresh in mind
WHOLE_DAY = 0.9              # and days with fewer of their regular minutes stored than this
CHOICES = {"random": ("levels", "any"), "limit": ("through", "touch"), "at_close": ("ask", "close", "hold")}
GONE = "That practice run was deleted."

TABLES = """
CREATE TABLE IF NOT EXISTS practice_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS practice_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id INTEGER NOT NULL, symbol TEXT NOT NULL, started INTEGER NOT NULL,
    clock INTEGER NOT NULL, made INTEGER NOT NULL, ended INTEGER, state TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS practice_fills (
    account TEXT NOT NULL, symbol TEXT NOT NULL, contract TEXT NOT NULL, ts INTEGER NOT NULL, price REAL NOT NULL,
    qty INTEGER NOT NULL, side INTEGER NOT NULL, point_value REAL NOT NULL, commission REAL NOT NULL,
    exec_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, name TEXT NOT NULL,
    session_id INTEGER NOT NULL, run_id INTEGER NOT NULL, trade INTEGER NOT NULL, basis TEXT NOT NULL,
    seen INTEGER NOT NULL DEFAULT 0, mark TEXT NOT NULL DEFAULT '', placed INTEGER NOT NULL, made INTEGER NOT NULL
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_practice_fills_ts ON practice_fills(ts);
CREATE INDEX IF NOT EXISTS ix_practice_fills_run ON practice_fills(run_id, symbol, ts);
CREATE TABLE IF NOT EXISTS practice_seen (
    market TEXT NOT NULL, lo INTEGER NOT NULL, hi INTEGER NOT NULL, PRIMARY KEY (market, lo)
) WITHOUT ROWID;
"""
# AUTOINCREMENT: a deleted run's number is never given again, or "ES #12" and its execution ids would come back while a page
# still holds the old one. practice_fills: journal.FIELDS, then practice's own. basis: what the fill was made from (trade: a
# stored trade; open, minute: a minute without them; last: the last price shown). mark: text the Journal shows. placed: the
# replay clock its order was placed at. made: the real time it was made, ms, never falling within a run.


class Refused(Exception):
    """An action that can't be done: the status and the sentence the page shows."""

    def __init__(self, text: str, status: int = 400):
        super().__init__(text)
        self.status = status


def now_ms() -> int:
    return int(time.time() * 1000)


def market_of(sym: str) -> str:
    """The market a symbol is of: a micro's is its full-size future's (who has seen ES has seen MES)."""
    return next((full for full, micro in MICRO_PAIRS if micro == sym), sym)


def account(name: str, seen=False) -> str:
    return (FIRST if name == FIRST else f"{FIRST}: {name}") + (SEEN if seen else "")


def clean_name(text) -> str:
    name = " ".join(journal.UNSAFE.sub("_", " ".join(str(text or "").split())).split())
    if not 1 <= len(name) <= NAME_MAX:
        raise Refused(f"A session's name is 1 to {NAME_MAX} characters.")
    if name.lower().endswith(SEEN.strip()):
        raise Refused(f'A session\'s name can\'t end in "{SEEN.strip()}": that is how trades on days seen before are kept apart.')
    return name


def trades_of(rows: list[dict]) -> list[dict]:
    """The trades of practice fills (journal.trades, the one place that says what a trade made), each with its run, `seen`, `mark`
    (its fills' marks together) and `made` (when its last fill was)."""
    own, first = defaultdict(list), {}
    for f in rows:
        k = f["contract"], f["trade"]
        own[k].append(f)
        first.setdefault((f["contract"], f["ts"]), k)
    out = journal.trades(rows)
    for t in out:
        fs = own[first[(t["contract"], t["entry_ts"])]]
        marks = {}
        for f in sorted(fs, key=lambda f: f["exec_id"]):
            marks.update(dict.fromkeys(x for x in f["mark"].split("; ") if x))
        t.update(run=fs[0]["run_id"], seen=max(f["seen"] for f in fs), mark="; ".join(marks), made=max(f["made"] for f in fs))
    return out


def last_price(db: sqlite3.Connection, sym: str, at: int) -> tuple[float, int] | None:
    """The last trade before `at`, (price, ms): from the last whole minute stored before it, or a later trade. Never from the
    bar of the minute `at` is in: that shows what comes after it."""
    bar = db.execute("SELECT t, c FROM bars_1m WHERE symbol=? AND t<=? ORDER BY t DESC LIMIT 1", (sym, at - MIN)).fetchone()
    tk = db.execute("SELECT price, ts FROM ticks WHERE symbol=? AND ts>=? AND ts<? ORDER BY ts DESC, rowid DESC LIMIT 1",
                    (sym, bar[0] + MIN if bar else 0, at)).fetchone()
    return (tk[0], tk[1]) if tk else (bar[1], bar[0] + MIN - 1) if bar else None


class Practice:
    """The market's practice trading, made on first use (`of`)."""

    def __init__(self, m):
        self.m, self.store = m, m.store
        self.locks: dict = defaultdict(asyncio.Lock)   # a run's actions one after the other (None: a run being made)
        with self.store.db as db:
            for sql in TABLES.split(";\n"):
                if sql.strip():
                    db.execute(sql)
            if db.execute("SELECT 1 FROM practice_sessions LIMIT 1").fetchone() is None:
                db.execute("INSERT INTO practice_sessions (name, created) VALUES (?,?)", (FIRST, now_ms()))

    @staticmethod
    def of(m) -> "Practice":
        p = getattr(m, "practice", None)
        if p is None:
            p = m.practice = Practice(m)
        return p

    # ---- settings --------------------------------------------------------------------------------------------------------------
    def saved(self) -> dict:
        got = self.store.get_setting(SETTING, {})
        return got if isinstance(got, dict) else {}

    def _own(self, sym: str) -> dict:
        return (self.saved().get("sym") or {}).get(sym) or {}

    def sym_settings(self, sym: str) -> dict:
        """A symbol's settings: yours over the starting ones, the commission from your own fills until you set one."""
        own = self._own(sym)
        out = {**practice.starts(sym), "commission_from": "start"}
        if "commission" not in own and (mine := self._own_commission(sym)) is not None:
            out.update(commission=mine, commission_from="fills")
        return {**out, **own, **({"commission_from": "set"} if "commission" in own else {})}

    def _own_commission(self, sym: str) -> float | None:
        rows = self.store.db.execute("SELECT commission, qty FROM fills WHERE symbol=? AND commission>0 ORDER BY ts DESC LIMIT 50", (sym,)).fetchall()
        return round(min(statistics.median(r[0] / r[1] for r in rows), 50.0), 4) if rows else None

    def put_settings(self, body: dict) -> None:
        got = self.saved()
        for k, v in body.items():
            if k in CHOICES:
                if v not in CHOICES[k]:
                    raise Refused(f"{k}: {' or '.join(CHOICES[k])}")
                got[k] = v
            elif k == "session":
                self.session(v)
                got[k] = v
            elif k not in ("symbol", "set"):
                raise Refused(f"unknown setting {k}")
        if "set" in body:
            sym = str(body.get("symbol") or "").upper()
            if sym not in self.m.instruments:
                raise Refused(f"unknown symbol {sym}", 404)
            syms = dict(got.get("sym") or {})
            if body["set"] is None:   # back to the starting values
                syms.pop(sym, None)
            else:
                syms[sym] = {**(syms.get(sym) or {}), **self._clean_sym(body["set"])}
            got["sym"] = syms
        self.store.set_setting(SETTING, got)

    @staticmethod
    def _clean_sym(new) -> dict:
        if not isinstance(new, dict):
            raise Refused("set: a list of settings")
        out = {}
        whole = {"slip": (0, 4), "stop_slip": (0, 4), "qty": (1, QTY_MAX), "stop": (1, TICKS_MAX), "target": (1, TICKS_MAX)}
        for k, v in new.items():
            number = isinstance(v, (int, float)) and not isinstance(v, bool)
            if k == "commission":
                if not number or not 0 <= v <= 50:
                    raise Refused("Commission: 0 to 50 a contract.")
                out[k] = round(float(v), 4)
            elif k in whole:
                lo, hi = whole[k]
                if not number or v != int(v) or not lo <= v <= hi:
                    raise Refused(f"{ {'slip': 'Slippage', 'stop_slip': 'Slippage', 'qty': 'Size', 'stop': 'Stop', 'target': 'Target'}[k]}: "
                                  f"{lo} to {hi:,}{'' if k == 'qty' else ' ticks'}.")
                out[k] = int(v)
            elif k in ("stop_on", "target_on") and isinstance(v, bool) or k == "unit" and v in ("pts", "ticks"):
                out[k] = v
            else:
                raise Refused(f"unknown setting {k}")
        return out

    # ---- sessions ----------------------------------------------------------------------------------------------------------------
    def session(self, sid) -> sqlite3.Row:
        r = self.store.db.execute("SELECT * FROM practice_sessions WHERE id=?", (sid,)).fetchone() if isinstance(sid, int) else None
        if r is None:
            raise Refused("That session was deleted.", 404)
        return r

    def _first(self) -> int:
        return self.store.db.execute("SELECT MIN(id) FROM practice_sessions").fetchone()[0]

    def active(self) -> int:
        sid = self.saved().get("session")
        return sid if isinstance(sid, int) and self.store.db.execute("SELECT 1 FROM practice_sessions WHERE id=?", (sid,)).fetchone() else self._first()

    def _free(self, name: str, but: int | None = None) -> str:
        if any(r["name"].lower() == name.lower() and r["id"] != but for r in self.store.db.execute("SELECT id, name FROM practice_sessions")):
            raise Refused("There is a session of that name already.")
        return name

    def add_session(self, name) -> int:
        name = self._free(clean_name(name))
        if self.store.db.execute("SELECT COUNT(*) FROM practice_sessions").fetchone()[0] >= SESSIONS_MAX:
            raise Refused(f"At most {SESSIONS_MAX} sessions: delete one you don't need.")
        with self.store.db as db:
            return db.execute("INSERT INTO practice_sessions (name, created) VALUES (?,?)", (name, now_ms())).lastrowid

    def rename_session(self, sid: int, name) -> None:
        old = self.session(sid)["name"]
        if sid == self._first():
            raise Refused("The first session keeps its name.")
        name = self._free(clean_name(name), sid)
        with self.store.db as db:   # its fills' account, and the Journal's notes on them, with it
            db.execute("UPDATE practice_sessions SET name=? WHERE id=?", (name, sid))
            for seen in (False, True):
                a, b = account(old, seen), account(name, seen)
                db.execute("UPDATE practice_fills SET account=? WHERE session_id=? AND account=?", (b, sid, a))
                if journal_notes is not None and a != b:
                    journal_notes.move(self.store, "practice", a, b)
        self._tell()

    def delete_session(self, sid: int) -> None:
        name = self.session(sid)["name"]
        if sid == self._first():
            raise Refused("The first session can't be deleted.")
        with self.store.db as db:
            for table, col in (("practice_fills", "session_id"), ("practice_runs", "session_id"), ("practice_sessions", "id")):
                db.execute(f"DELETE FROM {table} WHERE {col}=?", (sid,))
            if journal_notes is not None:
                for seen in (False, True):
                    journal_notes.drop(self.store, "practice", account(name, seen))
        self._tell()

    def _tell(self) -> None:
        self.m.broadcast({"type": "journal", "source": "practice"})   # an open Journal asks again

    # ---- what the replay has shown ---------------------------------------------------------------------------------------------------
    def spans(self, sym: str) -> list[tuple[int, int]]:
        return [tuple(r) for r in self.store.db.execute("SELECT lo, hi FROM practice_seen WHERE market=? ORDER BY lo", (market_of(sym),))]

    def _put_span(self, db, sym: str, lo: int, hi: int) -> None:
        """Inside the caller's transaction."""
        if lo >= hi:
            return
        old = self.spans(sym)
        new = practice.add_span(old, lo, hi)
        market = market_of(sym)
        db.executemany("DELETE FROM practice_seen WHERE market=? AND lo=?", [(market, a) for a, z in set(old) - set(new)])
        db.executemany("INSERT INTO practice_seen VALUES (?,?,?)", [(market, a, z) for a, z in set(new) - set(old)])

    def add_seen(self, sym: str, lo: int, hi: int) -> None:
        self._inst(sym)
        hi = min(hi, now_ms())
        if not 0 <= lo < hi or hi - lo > YEARS_20:
            raise Refused("lo to hi: a span of time in the past")
        with self.store.db as db:
            self._put_span(db, sym, lo, hi)

    def seen_now(self, sym: str, at: int) -> tuple[int, int | None]:
        """An order at `at`: 0 clean, 1 where later bars of that day were shown (until: how far, None: to its end), 2 in the
        session trading right now, which the watchlist shows. While the market is shut that day is the next that trades: the
        order can fill in no other."""
        inst, now = self._inst(sym), now_ms()
        at = replay.next_trade(at, inst, False)
        seen, until = practice.seen_at(self.spans(sym), at)
        if sessions.is_open(now, inst.calendar) and sessions.session_start(at) == sessions.session_start(now):
            return 2, None
        return int(seen), until

    async def shown(self, sym: str, at: int) -> dict:
        """For a chart with no run at this clock: whether an order at `at` would be marked, and the last price before it (its last
        bar can end earlier: at 09:55 a 1h chart's is 08:00's)."""
        now, until = self.seen_now(sym, at)
        if at >= now_ms() - 120_000:
            self.m.flush_for_read(sym)
        inst, last = self._inst(sym), await asyncio.to_thread(self._read, lambda db: last_price(db, sym, at))
        return {"now": now, "until": until, "last": None if last is None else round(round(last[0] / inst.tick_size) * inst.tick_size, inst.decimals)}

    # ---- runs --------------------------------------------------------------------------------------------------------------------------
    def _inst(self, sym: str):
        inst = self.m.instruments.get(sym)
        if inst is None:
            raise Refused(f"unknown symbol {sym}", 404)
        return inst

    def run(self, rid: int) -> dict:
        r = self.store.db.execute("SELECT * FROM practice_runs WHERE id=?", (rid,)).fetchone()
        if r is None:
            raise Refused(GONE, 404)
        return {**dict(r), "state": json.loads(r["state"])}

    def _new_run(self, sym: str, at: int) -> dict:
        """A run not in the database yet: its row comes with its first order."""
        return {"id": None, "session_id": self.active(), "symbol": sym, "started": at, "clock": at, "made": now_ms(), "ended": None,
                "state": {"books": {}, "acts": [], "fill": 0, "order": 0, "made": 0, "sum": {"net": 0.0, "ntrades": 0, "seen_net": 0.0, "nseen": 0}}}

    def _book(self, run: dict, sym: str) -> dict:
        """The run's book of a symbol, with what its prices are made of (its ticks stay right if the instrument is edited)."""
        b = run["state"]["books"].get(sym)
        if b is None:
            inst = self._inst(sym)
            b = run["state"]["books"][sym] = {**practice.new_book(), "tick": inst.tick_size, "dec": inst.decimals, "pv": inst.point_value}
        return b

    @staticmethod
    def _busy(b: dict) -> bool:
        return bool(b["qty"] or b["orders"])

    def open_runs(self) -> list[dict]:
        """The runs left with a position or orders, newest first (at most 50). A flat one whose page was just closed has no end
        either: those are passed over, however many."""
        out = []
        for row in self.store.db.execute("SELECT * FROM practice_runs WHERE ended IS NULL ORDER BY made DESC"):
            r = {**dict(row), "state": json.loads(row["state"])}
            if any(self._busy(b) for b in r["state"]["books"].values()):
                out.append(r)
                if len(out) == 50:
                    break
        return out

    def _rolls(self, sym: str) -> list[int]:
        """The contract rolls of a symbol the app knows of."""
        got = lambda k: v if isinstance(v := self.store.get_setting(k, {}), dict) else {}   # noqa: E731
        rec = roll_shift.record_of(self.store, sym) or {}
        older = got("journal_rolls").get(sym)
        return sorted({int(x) for x in (got(ROLLED).get(sym), rec.get("at"), rec.get("prev_at"), *(older if isinstance(older, list) else ())) if x})

    def _cfg(self, sym: str) -> dict:
        s = {**practice.starts(sym), **self._own(sym)}

        def roll_day(ts: int) -> bool:
            day = (sessions.to_ct(sessions.session_start(ts)) + timedelta(days=1)).date()
            try:
                return amt_daily.roll_window(sym, day, day) is not None
            except KeyError:   # no roll calendar for it
                return False
        return {"slip": s["slip"], "stop_slip": s["stop_slip"], "touch": self.saved().get("limit") == "touch", "rolls": self._rolls(sym),
                "roll_day": roll_day}

    def _move(self, books: dict, cfgs: dict, start: int, to: int, sym: str) -> tuple[dict, tuple | None]:
        """In a thread: every book with a position or orders from clock `start` to `to`, and the chart's symbol's last price then."""
        out = {}
        db = connect(self.store.path, readonly=True)
        try:
            for s, b in books.items():
                if to <= start or not self._busy(b):
                    continue
                q = b["tick"]

                def bars():
                    for m, *x in db.execute("SELECT t, o, h, l, c FROM bars_1m WHERE symbol=? AND t>=? AND t<? ORDER BY t", (s, start // MIN * MIN, to)):
                        yield (m, *(round(v / q) for v in x))

                def trades(a, z):
                    return [(t, round(p / q)) for t, p in db.execute("SELECT ts, price FROM ticks WHERE symbol=? AND ts>=? AND ts<? ORDER BY ts, rowid", (s, a, z))]
                out[s] = practice.Engine(b, cfgs[s])
                out[s].run(start, to, bars(), trades)
            return out, last_price(db, sym, to)
        finally:
            db.close()

    async def act(self, a) -> dict:
        """One action of the page (the route's ActIn). The run is moved to the page's clock first, so an advance that got lost
        costs nothing; the same action id again gives the present answer again."""
        sym = a.symbol.upper()
        self._inst(sym)
        if not 0 < a.at < now_ms() + AHEAD:
            raise Refused("at must be in the past")
        async with self.locks[a.run]:
            run = self.run(a.run) if a.run is not None else self._sent_before(a.id)
            if run is not None and a.id in run["state"]["acts"]:
                return self.answer(run, a)
            if run is None:
                if a.op != "order":
                    raise Refused("There is no practice run yet: place an order first.")
                run = self._new_run(sym, min(a.at, now_ms()))
            if run["ended"] is not None:
                raise Refused("This practice run has ended.", 409)
            if a.at < run["clock"]:
                raise Refused("This practice run has already gone past that time.", 409)
            a.at = max(min(a.at, now_ms()), run["clock"])   # a clock ahead of now (AHEAD): now, nothing trades until then
            if a.at >= now_ms() - 120_000:
                self.m.flush_for_read(sym)   # the last seconds' trades are in the database too
            run = {**run, "state": json.loads(json.dumps(run["state"]))}   # a copy: a failed write leaves the run as it is
            book, books = self._book(run, sym), run["state"]["books"]
            engines, last = await asyncio.to_thread(self._move, books, {s: self._cfg(s) for s, b in books.items() if self._busy(b)},
                                                    run["clock"], a.at, sym)
            if not self._busy(book) and last:   # nothing at stake: the engine kept no price
                book.update(last=round(last[0] / book["tick"]), last_ts=last[1], sess=sessions.session_start(last[1]))
            run["clock"] = a.at
            said = [self._said(why, n) for e in engines.values() for why, n in e.dropped]
            self._do(run, a, sym, engines)
            for b in books.values():
                if not self._busy(b):   # cancelled by hand: a close chosen for these orders is not the next one's business
                    b["flat_at"] = None
            fresh = self._commit(run, a, engines)
            return self.answer(run, a, said, fresh)

    def _sent_before(self, aid: str) -> dict | None:
        """The run an action with no run made, when its answer was lost and it is sent again."""
        for r in self.store.db.execute("SELECT id FROM practice_runs ORDER BY id DESC LIMIT 5").fetchall():
            run = self.run(r[0])
            if aid in run["state"]["acts"]:
                return run
        return None

    @staticmethod
    def _said(why: str, n: int) -> str:
        if why == "flip":
            return "Nothing to reverse: an older order had turned the position already."
        orders = f"{n} working order{'' if n == 1 else 's'} cancelled"
        return f"The contract rolled here: {orders}." if why == "roll" else f"The close: {orders}."

    # ---- the actions -------------------------------------------------------------------------------------------------------------------
    def _do(self, run: dict, a, sym: str, engines: dict) -> None:
        b, given = run["state"]["books"][sym], a.model_fields_set
        live = a.at + (1 if a.tied else 0)   # a tick, volume, range or Renko chart: part of the clock's own ms can be in the bar shown
        if a.op == "advance":
            return
        if a.op == "end":
            for s, x in run["state"]["books"].items():
                if self._busy(x):
                    e = engines.setdefault(s, practice.Engine(x, self._cfg(s)))
                    e.end(a.at, mark=practice.WENT_BACK if a.why == "back" else "")
            run["ended"] = now_ms()
            return
        if a.op == "flat":
            close = self.close_at(sym, a.at, a.rth, a.daily)
            for x in run["state"]["books"].values():
                x["flat_at"] = max(a.at, close - MIN) if a.on and close and self._busy(x) else None
            return
        if a.op == "cancel":
            keep = [o for o in b["orders"] if a.order is not None and o["id"] != a.order]
            if a.order is not None and len(keep) == len(b["orders"]):
                raise Refused("That order is no longer working.")
            b["orders"] = keep
            return
        seen = self.seen_now(sym, a.at)[0]
        if a.op == "order":
            self._order(run, b, a, live, seen)
        elif a.op == "change":
            self._change(b, a, live, seen)
        elif not b["qty"]:
            if a.op != "close" or a.qty is not None or not b["orders"]:
                raise Refused("There is no open position.")
            b["orders"] = []
        elif a.op == "protect":
            for k in ("stop", "target"):
                if k in given:
                    self._protect(b, k, getattr(a, k), live, seen)
        elif a.op == "breakeven":
            k, d = practice.breakeven(b), 1 if b["qty"] > 0 else -1
            if b["last"] is None or (b["last"] - k) * d <= 0:
                raise Refused("The last price is not past your entry: a stop there would fill at once.")
            self._protect(b, "stop", k * b["tick"], live, seen)
        elif a.op == "reverse":
            if any(o["type"] == "market" for o in b["orders"]):
                raise Refused("A market order is waiting for the next trade already.")
            n = abs(b["qty"])
            self._add(run, b, -1 if b["qty"] > 0 else 1, "market", 2 * n, live, seen, sl=self._ticks(a.stop, "stop"), tp=self._ticks(a.target, "target"), flip=n)
        elif a.op == "close":
            if a.qty is None:
                b["orders"] = []
            elif not 1 <= a.qty <= abs(b["qty"]):
                raise Refused("That is more than you hold.")
            self._add(run, b, -1 if b["qty"] > 0 else 1, "market", a.qty or abs(b["qty"]), live, seen, name="Close")

    def _add(self, run: dict, b: dict, side: int, kind: str, qty: int, live: int, seen: int, price=None, sl=None, tp=None, name=None,
             flip=None) -> None:
        if b["last"] is None:
            raise Refused("No stored price before this time.")
        if len(b["orders"]) >= ORDERS_MAX:
            raise Refused(f"At most {ORDERS_MAX} working orders.")
        run["state"]["order"] += 1
        out = bool(b["qty"]) and (b["qty"] > 0) != (side > 0) and qty <= abs(b["qty"])
        b["orders"].append(practice.order(run["state"]["order"], side, kind, qty, live, price, out, None if out else sl, None if out else tp,
                                          b["last"], seen, name, flip))

    @staticmethod
    def _qty(v) -> int:
        if v is None or v < 1:
            raise Refused("At least 1 contract.")
        if v > QTY_MAX:
            raise Refused(f"At most {QTY_MAX} contracts.")
        return v

    @staticmethod
    def _ticks(v, what: str) -> int | None:
        if v is None:
            return None
        if v != int(v) or not 1 <= v <= TICKS_MAX:
            raise Refused(f"The {what} is 1 to {TICKS_MAX:,} ticks from the entry.")
        return int(v)

    @staticmethod
    def _entry_price(b: dict, side: int, kind: str, price) -> int:
        if price is None:
            raise Refused(f"A {kind} order needs a price.")
        k = round(price / b["tick"])
        if kind == "stop" and b["last"] is not None and (k - b["last"]) * side <= 0:
            raise Refused("A buy stop goes above the last price." if side > 0 else "A sell stop goes below the last price.")
        return k

    def _order(self, run: dict, b: dict, a, live: int, seen: int) -> None:
        if a.side not in (1, -1) or a.type is None:
            raise Refused("An order needs a side and a type.")
        qty = self._qty(a.qty)
        if b["last"] is None:
            raise Refused("No stored price before this time.")
        price = None if a.type == "market" else self._entry_price(b, a.side, a.type, a.price)
        self._add(run, b, a.side, a.type, qty, live, seen, price, self._ticks(a.stop, "stop"), self._ticks(a.target, "target"))

    def _change(self, b: dict, a, live: int, seen: int) -> None:
        o, given = next((o for o in b["orders"] if o["id"] == a.order), None), a.model_fields_set
        if o is None or o["type"] == "market":
            raise Refused("That order is no longer working.")
        qty = self._qty(a.qty) if "qty" in given else o["qty"]
        price = self._entry_price(b, o["side"], o["type"], a.price) if "price" in given else o["price"]
        sl, tp = (self._ticks(getattr(a, k), k) if k in given else o[f] for k, f in (("stop", "sl"), ("target", "tp")))
        if (qty, price, sl, tp) == (o["qty"], o["price"], o["sl"], o["tp"]):
            return
        if (qty, price) != (o["qty"], o["price"]):   # a new one from this clock
            out = bool(b["qty"]) and (b["qty"] > 0) != (o["side"] > 0) and qty <= abs(b["qty"])
            o.update(practice.order(o["id"], o["side"], o["type"], qty, live, price, out, None, None, b["last"], o["seen"], o["name"]))
        o.update(sl=None if o["exit"] else sl, tp=None if o["exit"] else tp, seen=max(o["seen"], seen))

    @staticmethod
    def _protect(b: dict, what: str, price, live: int, seen: int) -> None:
        """The position's stop or target at a price (None: taken off), counting from this clock."""
        d, had = 1 if b["qty"] > 0 else -1, b[what]
        k = None if price is None else round(price / b["tick"])
        if k == (had and had["k"]):
            return
        if k is not None:
            below = (k - b["last"]) * d < 0
            if k == b["last"] or below != (what == "stop"):
                raise Refused(f"A {'long' if d > 0 else 'short'}'s {what} goes {'below' if (what == 'stop') == (d > 0) else 'above'} the last price.")
        b[what] = None if k is None else {"k": k, "live": live, **({"fresh": False} if what == "target" else {})}
        b["seen"] = max(b["seen"], seen)

    # ---- one transaction: the fills, the accounts they are in, what was shown, the run ----------------------------------------------------
    def _commit(self, run: dict, a, engines: dict) -> bool:
        """Writes what the action did, all or nothing. True: there are new fills, or some changed account."""
        st, name = run["state"], self.session(run["session_id"])["name"]
        st["acts"] = [*st["acts"], a.id][-ACTS_KEPT:]
        fills = sorted(((s, f) for s, e in engines.items() for f in e.fills), key=lambda x: x[1]["ts"])
        made = st["made"] = max(st["made"], now_ms()) if fills else st["made"]
        seen = {(s, f["trade"]): f["seen"] for s, f in fills if f["seen"]}
        seen.update({(s, b["trade"]): b["seen"] for s, b in st["books"].items() if b["qty"] and b["seen"]})
        try:
            with self.store.db as db:
                if run["id"] is None:
                    run["id"] = db.execute("INSERT INTO practice_runs (session_id, symbol, started, clock, made, state) VALUES (?,?,?,?,?,'{}')",
                                           (run["session_id"], run["symbol"], run["started"], run["clock"], run["made"])).lastrowid
                rates = {s: self.sym_settings(s)["commission"] for s in {s for s, _ in fills}}
                for s, f in fills:
                    st["fill"] += 1
                    b = st["books"][s]
                    db.execute(f"INSERT INTO practice_fills VALUES ({','.join('?' * 20)})",
                               (account(name, f["seen"]), s, f"{s} #{run['id']}", f["ts"], round(f["k"] * b["tick"], b["dec"]), f["qty"], f["side"], b["pv"],
                                round(rates[s] * f["qty"], 4), f"P{run['id']:06d}-{st['fill']:05d}", str(f["order"] or ""), f["name"],
                                run["session_id"], run["id"], f["trade"], f["basis"], f["seen"], f["mark"], f["placed"], made))
                moved = [self._mark_seen(db, run["id"], name, s, trade, code) for (s, trade), code in seen.items()]
                if fills or any(moved):
                    st["sum"] = self._sum(run["id"])
                if a.since is not None and run["clock"] - a.since <= YEARS_20:
                    # What the chart has shown since the replay was started or jumped, or went to this symbol; for those the run holds
                    # too, whose P&L stood in the bar. (The page's own spans reach further back, but can be lost with it.) Never from
                    # the run's own start: a jump ahead in it showed nothing of the days between.
                    for s in {a.symbol.upper(), *engines}:
                        self._put_span(db, s, a.since, run["clock"])
                if db.execute("UPDATE practice_runs SET clock=?, made=?, ended=?, state=? WHERE id=?",
                              (run["clock"], max(run["made"], now_ms()), run["ended"], json.dumps(st), run["id"])).rowcount != 1:
                    raise Refused(GONE, 404)   # its session was deleted while it moved: nothing of it comes back
        except Refused:
            raise
        except Exception as e:   # the disk full, the database locked by another program
            log.exception("practice run not written")
            raise Refused("Nothing was recorded: the database can't be written right now.", 503) from e
        if fills or any(moved):
            self._tell()
        return bool(fills) or any(moved)

    def _mark_seen(self, db, rid: int, name: str, sym: str, trade: int, code: int) -> bool:
        """A trade that turned out to be placed with hindsight: its fills stored as clean move to the seen account, its notes with it."""
        ids = [r[0] for r in db.execute("SELECT exec_id FROM practice_fills WHERE run_id=? AND symbol=? AND trade=? AND seen=0 ORDER BY exec_id", (rid, sym, trade))]
        if not ids:
            return False
        db.executemany("UPDATE practice_fills SET seen=?, account=? WHERE exec_id=?", [(code, account(name, True), i) for i in ids])
        db.execute("UPDATE practice_fills SET mark=CASE mark WHEN '' THEN ? ELSE ? || '; ' || mark END WHERE exec_id=?",
                   (practice.SEEN[code], practice.SEEN[code], ids[0]))   # (the first: the fill that opened it)
        if journal_notes is not None:
            journal_notes.move(self.store, "practice", account(name), account(name, True), keys=ids)
        return True

    # ---- what the page gets ------------------------------------------------------------------------------------------------------------------
    def fills(self, rid: int, after: int = 0) -> list[dict]:
        return [dict(r) for r in self.store.db.execute("SELECT * FROM practice_fills WHERE run_id=? ORDER BY exec_id LIMIT -1 OFFSET ?", (rid, after))]

    def _sum(self, rid: int) -> dict:
        """The run's finished trades: the clean ones' net and count, and the marked ones', never in one number."""
        done = [t for t in trades_of(self.fills(rid)) if not t["open"]]
        clean, seen = ([t["net"] for t in done if bool(t["seen"]) == x] for x in (False, True))
        return {"net": round(sum(clean), 4), "ntrades": len(clean), "seen_net": round(sum(seen), 4), "nseen": len(seen)}

    def close_at(self, sym: str, at: int, rth: bool, daily: bool) -> int | None:
        """When the hours the chart is in, or opens next, end (None: a chart of one day or more a bar)."""
        inst = self._inst(sym)
        if daily:
            return None
        only = bool(rth and inst.rth)
        return replay.hours_end(replay.next_trade(at, inst, only), inst, only)

    def view(self, run: dict, sym: str, rth: bool = False, daily: bool = False) -> dict:
        """The run as it stands at its clock: nothing in here is from after it."""
        st, at = run["state"], run["clock"]
        books = {}
        for s, b in st["books"].items():
            if s != sym and not self._busy(b):
                continue
            def price(k, b=b):
                return None if k is None else round(k * b["tick"], b["dec"])
            a, q = practice.avg(b), b["qty"]
            pts = None if a is None or b["last"] is None else (b["last"] - a) * b["tick"]
            books[s] = {"qty": q, "avg": None if a is None else round(a * b["tick"], 10), "stop": price(b["stop"] and b["stop"]["k"]),
                        "target": price(b["target"] and b["target"]["k"]), "last": price(b["last"]),
                        "open_pts": None if pts is None else round(pts if q > 0 else -pts, 10), "open_usd": None if pts is None else round(pts * q * b["pv"], 2),
                        "seen": b["seen"], "tick": b["tick"], "pv": b["pv"],
                        "orders": [{"id": o["id"], "side": o["side"], "type": o["type"], "qty": o["qty"], "price": price(o["price"]), "exit": o["exit"],
                                    "stop": o["sl"], "target": o["tp"], "name": o["name"]} for o in b["orders"]]}
        inst = self._inst(sym)
        opens = replay.next_trade(at, inst, False)
        now, until = self.seen_now(sym, at)
        name = self.session(run["session_id"])["name"]
        return {"id": run["id"], "session": run["session_id"], "account": account(name), "symbol": run["symbol"], "started": run["started"], "clock": at,
                "opens": opens if opens > at else None, "close_at": self.close_at(sym, at, rth, daily),
                "flat_at": max((b["flat_at"] for b in st["books"].values() if b["flat_at"]), default=None), "ended": run["ended"],
                "seen": {"now": now, "until": until}, "books": books, "nfills": st["fill"], **st["sum"]}

    def answer(self, run: dict, a, said=(), changed: bool = False) -> dict:
        """The run, the fills after those the page holds (have) and, when anything about them changed, its finished trades."""
        n = run["state"]["fill"]
        have = a.have if 0 <= a.have <= n else 0
        rows = self.fills(run["id"], have) if have < n else []
        return {"run": self.view(run, a.symbol.upper(), a.rth, a.daily), "fills": [self._fill_out(f) for f in rows],
                "trades": [t for t in trades_of(self.fills(run["id"])) if not t["open"]] if rows or changed else [], "said": list(said)}

    @staticmethod
    def _fill_out(f: dict) -> dict:
        return {k: f[k] for k in ("exec_id", "order_id", "symbol", "ts", "price", "qty", "side", "name", "basis", "seen", "mark", "trade")}

    def _rows(self, db, where: str = "", args: tuple = ()) -> list[dict]:
        cur = db.execute(f"SELECT * FROM practice_fills {where} ORDER BY exec_id", args)
        names = [c[0] for c in cur.description]
        return [dict(zip(names, r)) for r in cur]

    def _read(self, fn):
        """fn(db) on a read-only connection of its own: in a thread."""
        db = connect(self.store.path, readonly=True)
        try:
            return fn(db)
        finally:
            db.close()

    async def overview(self, sym: str) -> dict:
        by = defaultdict(list)
        for t in await asyncio.to_thread(self._read, lambda db: trades_of(self._rows(db))):
            if not t["open"]:
                by[t["account"]].append(t["net"])
        out = [{"id": r["id"], "name": r["name"], "account": account(r["name"]), "trades": len(by[account(r["name"])]), "net": round(sum(by[account(r["name"])]), 2),
                "seen_trades": len(by[account(r["name"], True)])} for r in self.store.db.execute("SELECT id, name FROM practice_sessions ORDER BY id").fetchall()]
        s = self.saved()
        return {"sessions": out, "session": self.active(), "random": s.get("random"), "limit": s.get("limit", "through"), "at_close": s.get("at_close", "ask"),
                "sym": self.sym_settings(sym), "open": [self.view(r, r["symbol"]) for r in self.open_runs() if r["symbol"] in self.m.instruments]}

    async def results(self, sid: int) -> dict:
        self.session(sid)
        trs = await asyncio.to_thread(self._read, lambda db: trades_of(self._rows(db, "WHERE session_id=?", (sid,))))
        clean, seen = [t for t in trs if not t["seen"]], [t for t in trs if t["seen"] and not t["open"]]
        st = journal.stats(clean)
        st.pop("days")
        newest = sorted(trs, key=lambda t: (t["made"], t["exit_ts"] or t["entry_ts"], t["entry_ts"]), reverse=True)
        return {"stats": st, "seen": {"trades": len(seen), "net": sum(t["net"] for t in seen)},
                "assumed": sum("assumed" in t["mark"] for t in clean if not t["open"]), "trades": newest[:300]}

    # ---- Random day ---------------------------------------------------------------------------------------------------------------------------
    def _days(self, db, sym: str, inst, spans: list, now: int) -> tuple[list, set, int]:
        """In a thread: the past days no replay has shown whose regular session is whole, as (date, its open, its close), those of
        them whose own daily levels were out by that open, and how many days are whole, replayed ones too."""
        first = db.execute("SELECT MIN(t) FROM bars_1m WHERE symbol=?", (sym,)).fetchone()[0]
        if first is None or not inst.rth:
            return [], set(), 0
        today = (sessions.to_ct(sessions.session_start(now)) + timedelta(days=1)).date()
        dates = [d for d in amt_daily.trade_dates(sessions.to_ct(first).date(), today + timedelta(days=1), inst.calendar)][:-RECENT_DAYS]
        out, levels, whole = [], set(), 0
        for d in dates:
            a, z = (int(datetime(d.year, d.month, d.day, int(t[:2]), int(t[3:5]), tzinfo=sessions.CT).timestamp() * 1000) for t in inst.rth)
            if sessions.holiday_halt(d, inst.calendar) or not sessions.is_open(a, inst.calendar) or sessions.first_closure(a, z, inst.calendar) != z:
                continue
            n = db.execute("SELECT COUNT(*) FROM bars_1m WHERE symbol=? AND t>=? AND t<?", (sym, a, z)).fetchone()[0]
            if n < WHOLE_DAY * (z - a) / MIN:
                continue
            whole += 1
            if practice.seen_at(spans, a)[0]:
                continue
            out.append((d, a, z))
            if self._had_levels(db, sym, d, a):
                levels.add(d)
        return out, levels, whole

    def _had_levels(self, db, sym: str, day, at: int) -> bool:
        """The daily levels the chart had at `at` (DailyLevels.kept's rule) were that day's own."""
        r = db.execute("SELECT date, levels FROM levels_kept WHERE symbol=? AND seen<=? AND date<=? AND date>=? ORDER BY seen DESC LIMIT 1",
                       (sym, at, day.isoformat(), (day - timedelta(days=4)).isoformat())).fetchone()
        if r and r[0] == day.isoformat() and r[1] != "[]":
            return True
        return False

    async def days_left(self, sym: str) -> dict:
        inst, spans = self._inst(sym), self.spans(sym)
        days, levels, whole = await asyncio.to_thread(self._read, lambda db: self._days(db, sym, inst, spans, now_ms()))
        return {"levels": len(levels), "any": len(days), "why": None if days else self._no_day(whole)}

    @staticmethod
    def _no_day(whole: int, of: str = "any") -> str:
        """Why Random day has none. whole: how many whole days are stored, replayed ones too."""
        if not whole:   # a new install, or only the last few days
            return f"No stored day to pick from yet: Random day needs a whole day older than the last {RECENT_DAYS} sessions."
        return "No day with levels left that you have not replayed: choose Any day." if of == "levels" else "No day left that you have not replayed: pick a date."

    async def random_day(self, sym: str, of: str) -> dict:
        """Evenly among them; days with stored trades first, those with minutes only when none of these is left."""
        inst, spans = self._inst(sym), self.spans(sym)

        def pick(db):
            days, levels, stored = self._days(db, sym, inst, spans, now_ms())   # (stored: how many whole ones, replayed too)
            days = [x for x in days if of == "any" or x[0] in levels]
            whole = [x for x in days if db.execute("SELECT 1 FROM ticks WHERE symbol=? AND ts>=? AND ts<? LIMIT 1", (sym, x[1], x[2])).fetchone()]
            got = random.choice(whole or days) if days else None
            return got and {"at": got[1], "date": got[0].isoformat(), "trades": bool(whole)}, stored
        got, stored = await asyncio.to_thread(self._read, pick)
        if got is None:
            raise Refused(self._no_day(stored, of), 404)
        return got


# ---- the routes (app.py installs them) ---------------------------------------------------------------------------------------------------------
def install(app, M):
    from typing import Literal

    from fastapi import Body, HTTPException, Query
    from fastapi.responses import JSONResponse
    from pydantic import BaseModel, Field

    TIME = 4_102_444_800_000

    class ActIn(BaseModel):
        run: int | None = Field(None, ge=1, le=2**53)
        id: str = Field(min_length=1, max_length=40)
        op: Literal["advance", "order", "change", "cancel", "protect", "breakeven", "reverse", "close", "flat", "end"]
        at: int = Field(ge=0, le=TIME)
        since: int | None = Field(None, ge=0, le=TIME)   # from when the chart has shown its symbol without a break, up to `at`
        tied: bool = False
        symbol: str = Field(min_length=1, max_length=12)
        rth: bool = False
        daily: bool = False
        have: int = 0
        side: int | None = None
        type: Literal["market", "limit", "stop"] | None = None
        qty: int | None = Field(None, ge=-10**6, le=10**6)
        price: float | None = Field(None, allow_inf_nan=False, ge=-10**9, le=10**9)
        stop: float | None = Field(None, allow_inf_nan=False, ge=-10**9, le=10**9)
        target: float | None = Field(None, allow_inf_nan=False, ge=-10**9, le=10**9)
        order: int | None = None
        on: bool = True
        why: Literal["back", "delete", "data"] = "back"

    class SeenIn(BaseModel):
        symbol: str = Field(min_length=1, max_length=12)
        lo: int = Field(ge=0, le=TIME)
        hi: int = Field(ge=0, le=TIME)

    class NameIn(BaseModel):
        name: str = Field(max_length=400)

    @app.exception_handler(Refused)
    async def refused(request, e: Refused):
        return JSONResponse(status_code=e.status, content={"detail": str(e)})

    def svc() -> Practice:
        try:
            return Practice.of(M())
        except sqlite3.Error as e:   # its tables can't be made: a full disk, a database another program holds
            log.warning("practice trading: %s", e)
            raise HTTPException(503, "Practice can't be used: the database can't be written right now.") from e

    def written(fn, *a):
        try:
            return fn(*a)
        except (Refused, HTTPException):
            raise
        except Exception as e:
            log.exception("practice: not written")
            raise Refused("Nothing was changed: the database can't be written right now.", 503) from e

    @app.get("/api/practice")
    async def practice_get(symbol: str = Query("", max_length=12)):
        """The sessions, the settings (`sym`: the symbol's) and the runs left open."""
        p = svc()
        return await p.overview(symbol.upper())

    @app.put("/api/practice/settings")
    async def practice_settings(body: dict = Body(...)):
        p = svc()
        written(p.put_settings, body)
        return {"ok": True, "sym": p.sym_settings(str(body.get("symbol") or "").upper())}

    @app.post("/api/practice/sessions")
    async def practice_session_add(body: NameIn):
        return {"id": written(svc().add_session, body.name)}

    @app.patch("/api/practice/sessions/{sid}")
    async def practice_session_rename(sid: int, body: NameIn):
        written(svc().rename_session, sid, body.name)
        return {"ok": True}

    @app.delete("/api/practice/sessions/{sid}")
    async def practice_session_delete(sid: int):
        written(svc().delete_session, sid)
        return {"ok": True}

    @app.post("/api/practice/act")
    async def practice_act(body: ActIn):
        return await svc().act(body)

    @app.get("/api/practice/runs/{rid}")
    async def practice_run(rid: int, symbol: str = Query("", max_length=12), rth: bool = False, daily: bool = False):
        p = svc()
        run = p.run(rid)
        return p.answer(run, ActIn(id="read", op="advance", at=run["clock"], symbol=symbol or run["symbol"], rth=rth, daily=daily), changed=True)

    @app.post("/api/practice/seen")
    async def practice_seen(body: SeenIn):
        written(svc().add_seen, body.symbol.upper(), body.lo, body.hi)
        return {"ok": True}

    @app.get("/api/practice/seen")
    async def practice_seen_at(symbol: str = Query(max_length=12), at: int = Query(ge=0, le=TIME)):
        return await svc().shown(symbol.upper(), at)

    @app.get("/api/practice/days")
    async def practice_days(symbol: str = Query(max_length=12)):
        return await svc().days_left(symbol.upper())

    @app.get("/api/practice/random")
    async def practice_random(symbol: str = Query(max_length=12), of: Literal["levels", "any"] = "any"):
        return await svc().random_day(symbol.upper(), of)

    @app.get("/api/practice/results")
    async def practice_results(session: int):
        return await svc().results(session)
