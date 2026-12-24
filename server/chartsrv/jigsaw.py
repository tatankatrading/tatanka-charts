"""Trades placed in Jigsaw daytradr, in the Journal and on the chart. Jigsaw writes one text file a day (Documents\\Jigsaw
Trading\\TradeLogs\\Ex YYYY_MM_DD.csv): every file is read once, then new lines as they are written, and jigsaw_log.py turns
them into fills and known positions. It only reads: it never talks to Jigsaw and can place, change or cancel no order.

They go in tables of their own, never in `fills`: they are made from the files, so a reader that turns out wrong reads
again. What is stored is always what one straight reading of the files gives, up to the last line read; a restart, a line
that comes late or a position not settled yet cannot make other trades. The Journal and the chart read them beside
NinjaTrader's through views on their own read-only connection (overlay(), Store.fills_db): the server's own connection
never sees them.

Nothing counts until the user has chosen the accounts. Rows are written on the server's own connection only, on the
event loop, with no wait inside a transaction: a commit by any other would restart the server (app.watch_db).

    python -m chartsrv.jigsaw check [folder]     # what the logs hold, with no account, price or order id in it; writes nothing"""
import argparse
import asyncio
import json
import logging
import os
import re
import sqlite3
import sys
import threading
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import daily_levels, jigsaw_log as jl, journal, sessions
from .config import futures_catalog
from .gapfill import ROLLED
from .indicators import SHARE
from .journal_stats import trade_date
from .roll_shift import other_month
from .store import accounts_in, connect
from .watchlists import contract_month

log = logging.getLogger(__name__)
SETTING = "jigsaw"
SCHEMA = """
CREATE TABLE IF NOT EXISTS jigsaw_fills (
    account TEXT NOT NULL, exec_id TEXT NOT NULL, symbol TEXT NOT NULL, contract TEXT NOT NULL, ts INTEGER NOT NULL,
    price REAL NOT NULL, qty INTEGER NOT NULL, side INTEGER NOT NULL, order_id TEXT NOT NULL, name TEXT NOT NULL,
    day TEXT NOT NULL, line INTEGER NOT NULL, cum INTEGER NOT NULL, PRIMARY KEY (account, exec_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_jigsaw_fills_ts ON jigsaw_fills(ts);
CREATE INDEX IF NOT EXISTS ix_jigsaw_fills_key ON jigsaw_fills(account, contract, ts);
CREATE INDEX IF NOT EXISTS ix_jigsaw_fills_day ON jigsaw_fills(day);
CREATE TABLE IF NOT EXISTS jigsaw_positions (
    account TEXT NOT NULL, contract TEXT NOT NULL, ts INTEGER NOT NULL, symbol TEXT NOT NULL, qty INTEGER NOT NULL,
    avg_price REAL NOT NULL, day TEXT NOT NULL, why TEXT NOT NULL, open INTEGER NOT NULL, PRIMARY KEY (account, contract, ts)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS ix_jigsaw_positions_day ON jigsaw_positions(day);
CREATE TABLE IF NOT EXISTS jigsaw_files (
    name TEXT PRIMARY KEY, day TEXT NOT NULL, size INTEGER NOT NULL, mtime INTEGER NOT NULL, how TEXT NOT NULL,
    lines INTEGER NOT NULL, last_ts INTEGER, notes TEXT NOT NULL
);
"""   # symbol: the root as the log has it; day: of the file it was read from; open: a point worked out only while nothing more
# has come, made new at every store; how: the rules, time zone and price column a file was read with; notes: _notes()
FILLS = "account, exec_id, symbol, contract, ts, price, qty, side, point_value, commission, order_id, name"
POSITIONS = "account, contract, ts, symbol, qty, avg_price, point_value"
MINE = ("account", "exec_id", "symbol", "contract", "ts", "price", "qty", "side", "order_id", "name", "day", "line", "cum")
POINTS = ("account", "contract", "ts", "symbol", "qty", "avg_price", "day", "why")
TEMP = f"""
CREATE TEMP TABLE jig_acct (account TEXT PRIMARY KEY);
CREATE TEMP TABLE jig_sym (root TEXT PRIMARY KEY, symbol TEXT, pv REAL, cost REAL);
CREATE TEMP TABLE jig_rest ({FILLS});
CREATE TEMP TABLE jig_known ({POSITIONS});
"""   # the accounts that count and are not NinjaTrader's too, the futures known (cost: a side, one contract), and of those that are
# NinjaTrader's too the fills and known positions left (_linked)
_JOIN = """JOIN temp.jig_sym s ON s.root = j.symbol WHERE j.account IN (SELECT account FROM temp.jig_acct)"""
_NAME = "s.symbol || substr(j.contract, instr(j.contract, ' '))"
VIEWS = f"""
CREATE TEMP VIEW fills AS SELECT {FILLS} FROM main.fills
  UNION ALL SELECT j.account, j.exec_id, s.symbol, {_NAME}, j.ts, j.price, j.qty, j.side, s.pv, s.cost * j.qty, j.order_id, j.name FROM main.jigsaw_fills j {_JOIN}
  UNION ALL SELECT {FILLS} FROM temp.jig_rest;
CREATE TEMP VIEW positions AS SELECT {POSITIONS} FROM main.positions
  UNION ALL SELECT j.account, {_NAME}, j.ts, s.symbol, j.qty, j.avg_price, s.pv FROM main.jigsaw_positions j {_JOIN}
  UNION ALL SELECT {POSITIONS} FROM temp.jig_known;
"""   # (SQLite looks a bare name up in temp before main: on that connection only)

NAME = re.compile(r"^Ex (\d{4})_(\d\d)_(\d\d)\.csv$", re.I)
FIRST_S, STEP_S, LOOK_S, FOLDER_S, RETRY_S = 3, 2, 30, 60, 30   # the start; new lines; the folder looked at; none there; after a failure
QUIET_S = 30             # a last line without a line end is read once it has not changed this long
UNREAD_S = 60            # nothing read this long: the Journal says so
JUDGE_S = 600            # the checks on what was read (inside, entries) and for one account under two names (twins), at most this often
KEEP_S = 60              # a file's own row (its lines, its last time) while nothing else changed
MARK = 256               # bytes before the offset held against the file: another file in its place is noticed
BAD_MAX, SHOWN, FILLS_TOLD = 20, 20, 20
MIN, HOUR = 60_000, 3_600_000
CHECKED, CHECKED_LEAST = 50, 10            # the last fills held against the chart's prices, and how many it takes to say anything
TWINS_LEAST, TWINS_SHARE = 5, .8           # an account's fills that are also in one of NinjaTrader's: then it asks

ZONES = ("America/Chicago", "America/New_York", "America/Denver", "America/Los_Angeles", "America/Phoenix", "Pacific/Honolulu", "America/Sao_Paulo", "UTC",
         "Europe/London", "Europe/Berlin", "Europe/Zurich", "Asia/Dubai", "Asia/Singapore", "Asia/Hong_Kong", "Asia/Tokyo", "Australia/Sydney")   # the card's, by whole hours

FOLDER = r"Jigsaw Trading\TradeLogs"
DEFAULTS = {"on": None, "folder": FOLDER, "zone": "America/Chicago", "accounts": {}, "costs": {}, "roots": {}, "names": "", "seen": 0}
ACCOUNTS_MAX, FOLDER_LEN, COST_MAX = 200, 300, 100
_ROOT = re.compile(r"^[A-Z0-9]{1,8}$")
# What one contract costs in and out, all fees: starting values, the same as practice trades'. Any other: COST
COST = 6.20
COSTS = {**dict.fromkeys(("ES", "NQ", "RTY", "YM", "EMD", "NKD"), 5.74), **dict.fromkeys(("MES", "MNQ", "M2K", "MYM"), 1.88),
         **dict.fromkeys(("MCL", "MGC", "SIL", "MHG"), 2.40), **dict.fromkeys(("M6E", "MBT", "MET"), 2.00)}


def now_ms() -> int:
    return int(time.time() * 1000)


# --- settings --------------------------------------------------------------------------------------------------------------
def clean(patch: dict, cfg: dict) -> dict:
    """The settings with a change (any part of them) in; ValueError with what is wrong. accounts, costs and roots take one
    of theirs at a time; a cost or a root of None goes back to its start."""
    if not isinstance(patch, dict) or (other := set(patch) - set(DEFAULTS)):
        raise ValueError(f"unknown setting {sorted(map(str, other))[0]}"[:80] if isinstance(patch, dict) else "settings: an object")
    out = {**cfg}
    if "on" in patch:
        if patch["on"] not in (None, True, False):
            raise ValueError("on: yes or no")
        out["on"] = patch["on"]
    if "folder" in patch:
        v = patch["folder"].strip().strip('"').rstrip("\\/") if isinstance(patch["folder"], str) else None
        if v is None or len(v) > FOLDER_LEN or re.search(r"[\x00-\x1f]", v):
            raise ValueError("Folder: a folder's name")
        out["folder"] = v or FOLDER
    if "zone" in patch:
        try:
            ZoneInfo(patch["zone"])
        except Exception:   # noqa: BLE001   (whatever it is, it is no zone: a path, a number, a name not known)
            raise ValueError("PC's clock: a time zone") from None
        out["zone"] = patch["zone"]
    if "accounts" in patch:
        out["accounts"] = _accounts(patch["accounts"], cfg["accounts"])
    if "costs" in patch:
        out["costs"] = dict(cfg["costs"])
        for k, v in _parts(patch["costs"], "Costs"):
            if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= COST_MAX):
                raise ValueError(f"{k}: $0 to ${COST_MAX} a contract, in and out")
            out["costs"].pop(k, None)
            if v is not None:
                out["costs"][k] = round(float(v), 4)
    if "roots" in patch:
        out["roots"] = dict(cfg["roots"])
        for k, v in _parts(patch["roots"], "Futures"):
            if v is not None and not (isinstance(v, str) and _ROOT.match(v)):
                raise ValueError(f"{k}: a future's symbol, like ES")
            out["roots"].pop(k, None)
            if v:
                out["roots"][k] = v
    if "names" in patch:
        if patch["names"] not in ("", "MMMYY", "MM-YY"):
            raise ValueError("names: MMMYY or MM-YY")
        out["names"] = patch["names"]
    if "seen" in patch:
        if isinstance(patch["seen"], bool) or not isinstance(patch["seen"], int) or patch["seen"] < 0:
            raise ValueError("seen: a number")
        out["seen"] = patch["seen"]
    return out


def _parts(v, what: str) -> list[tuple]:
    if not isinstance(v, dict) or len(v) > ACCOUNTS_MAX or not all(isinstance(k, str) and _ROOT.match(k) for k in v):
        raise ValueError(f"{what}: by symbol")
    return list(v.items())


def _accounts(v, have: dict) -> dict:
    name = lambda a, least=1: isinstance(a, str) and least <= len(a) <= jl.NAME_LEN
    if not isinstance(v, dict) or not all(name(k) and isinstance(x, dict) for k, x in v.items()):
        raise ValueError("Accounts: by name")
    out = dict(have)
    for k, x in v.items():
        a = {"take": None, "same": None, **have.get(k, {})}
        if "take" in x:
            if x["take"] not in (None, True, False):
                raise ValueError("Accounts: counted or not")
            a["take"] = x["take"]
        if "same" in x:
            if x["same"] is not None and not name(x["same"], 0):
                raise ValueError("Accounts: the same as which one of NinjaTrader's")
            a["same"] = x["same"]
        out[k] = a
    if len(out) > ACCOUNTS_MAX:
        raise ValueError(f"Accounts: {ACCOUNTS_MAX} at most")
    return out


def load_cfg(saved) -> dict:
    """The settings as stored, a part that is missing or not right as it starts."""
    out = {**DEFAULTS}
    for k in DEFAULTS if isinstance(saved, dict) else ():
        if k in saved:
            try:
                out = clean({k: saved[k]}, out)
            except (ValueError, TypeError):
                log.warning("Jigsaw: the stored setting %s is not right: its starting value instead", k)
    return out


def linked(account: str, cfg: dict, theirs: list[str]) -> str | None:
    """The account of NinjaTrader's that is this one too: the one chosen, else by the name; None: none, or said not to be."""
    same = cfg["accounts"].get(account, {}).get("same")
    if same is not None:
        return same or None
    return next((n for n in sorted(theirs, key=lambda n: n.lower() != account.lower()) if jl.same_name(account, n)), None)


# --- the folder ----------------------------------------------------------------------------------------------------------------
@dataclass
class File:
    name: str
    day: str
    path: Path | None
    size: int
    mtime: int
    how: str = ""
    lines: int = 0
    last_ts: int | None = None
    notes: dict = field(default_factory=dict)


@dataclass
class Look:
    """The folder as it was looked at: None where there is none (`where` says why), else its days' files."""
    folder: Path | None = None
    where: str = ""
    days: dict = field(default_factory=dict)
    other: int = 0


def folder_of(spec: str, docs: Path | None) -> Path:
    """The logs' folder as this server opens it: inside the Documents folder it sees, or, when it runs on Windows itself,
    wherever the setting says. ValueError with why not."""
    if docs is None and daily_levels.WINDOWS:
        docs = Path.home() / "Documents"
    if docs is None:
        raise ValueError("this server can't see your Documents")
    if re.match(r"^(?:[%~\\/]|[A-Za-z]:)", spec):   # a whole path
        p = daily_levels.local_path(spec, None if daily_levels.WINDOWS else docs)
    else:
        p = docs.joinpath(*(x for x in re.split(r"[\\/]+", spec) if x))
    if p is None or not daily_levels.WINDOWS and not p.resolve().is_relative_to(docs.resolve()):
        raise ValueError("outside your Documents")
    return p


def look_in(spec: str, docs: Path | None) -> Look:
    """Lists the folder. Blocking: in a thread."""
    try:
        p = folder_of(spec, docs)
    except ValueError as e:
        return Look(where=str(e))
    return listing(p)


def listing(p: Path) -> Look:
    if not p.is_dir():
        return Look(where="not found in your Documents")
    out = Look(folder=p, where="in your Documents")
    with os.scandir(p) as it:
        for e in sorted(it, key=lambda e: e.name):
            m = NAME.match(e.name)
            try:
                day = date(*map(int, m.groups())).isoformat() if m else None
            except ValueError:
                day = None
            if day is None or day in out.days or not e.is_file():
                out.other += e.is_file()
                continue
            st = os.stat(e.path)   # (e.stat() on Windows is the folder's own copy, late while a program has the file open)
            out.days[day] = File(e.name, day, Path(e.path), st.st_size, st.st_mtime_ns // 1_000_000)
    return out


class Before(jl.Before):
    """The stored rows of the days before `day`, as a Reader that starts there needs them."""

    def __init__(self, db: sqlite3.Connection, day: str):
        self.orders = {(a, i, c, s): [n, total, first] for a, i, c, s, n, total, first in db.execute(
            "SELECT account, order_id, contract, side, MAX(cum), SUM(qty * price), MIN(day) FROM jigsaw_fills WHERE day<? "
            "GROUP BY account, order_id, contract, side", (day,))}
        self.at = dict.fromkeys(db.execute("SELECT account, contract, ts FROM jigsaw_fills WHERE day<?", (day,)), False)
        self.at |= dict.fromkeys(db.execute("SELECT account, contract, ts FROM jigsaw_positions WHERE day<? AND open=0", (day,)), True)
        self.points = {k[:2] for k, known in self.at.items() if known}
        self.lasts: dict[tuple, int] = {}
        for a, c, ts in self.at:
            self.lasts[(a, c)] = max(ts, self.lasts.get((a, c), 0))

    def order(self, account, order_id, con, side):
        return self.orders.get((account, order_id, con, side))

    def last(self, account, con):
        return self.lasts.get((account, con), 0)

    def taken(self, account, con, ts, point=False):
        known = self.at.get((account, con, ts))
        return known is not None and (known or not point)

    def known(self, account, con):
        return (account, con) in self.points


# --- the logs, read and stored --------------------------------------------------------------------------------------------------
class Jigsaw:
    def __init__(self, market):
        self.m = market
        market.store.db.executescript(SCHEMA)
        self.cfg = load_cfg(market.store.get_setting(SETTING))   # replaced whole on a change, never edited: threads read it
        self.catalog, self.titles = {}, {}
        try:
            for r in futures_catalog(market.s.config_dir):
                self.catalog[r["symbol"]], self.titles[r["symbol"]] = (r["tick_size"], r["point_value"]), r["name"]
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.warning("config/futures.json not read for Jigsaw's futures: %s", e)
        self.files: dict[str, File] = {}      # by day, as stored
        for r in market.store.db.execute("SELECT name, day, size, mtime, how, lines, last_ts, notes FROM jigsaw_files ORDER BY day"):
            self.files[r[1]] = File(r[0], r[1], None, *tuple(r)[2:7], json.loads(r[7]))
        self.column = jl.finding([f.notes["votes"] for f in self.files.values()])
        self.look = Look()
        # following the newest file: its reader, the setting it reads with, the offset after its last whole line, how many
        # those were, the bytes before the offset, and a last line without a line end [its bytes, since when, whether read]
        self.rd: jl.Reader | None = None
        self.how = ""
        self.day, self.at, self.n, self.mark = "", 0, 0, b""
        self.tail: list | None = None
        self.put = (0, 0)                     # how many of the reader's fills and points are stored
        self.open: list[dict] = []            # the open points stored
        self.kept_at = 0.0
        self.again = False                    # every file is read again
        self.drop: list[str] = []             # and these days, which have no file, are taken out before it
        self.look_at = 0.0                    # when to look at the folder next (monotonic)
        self.poke = asyncio.Event()           # something was asked for: the loop's wait ends
        self.reading: tuple[int, int] | None = None
        self.error = ""                       # why the last step failed
        self.logged = ""
        self.went = now_ms()                  # the last step that went through
        self.told: tuple = ()
        self.unsaid = ""                      # why the state or the Journal's line could not be made last
        self.version, self.set_n = 0, 0       # go up when the rows, the settings change
        self.overlay_failed: tuple[int, str] | None = None   # when and why the views could not be made last
        self.checks: list[dict] = []          # what judge() found: [{ok, text}]
        self.asks: dict[str, dict] = {}       # and the accounts it asks about: {account: {name, n, of}}
        self.judged, self.judge_at = None, 0.0
        self.results: tuple = (None, {})      # _results' last answer
        self._lock, self._links = threading.Lock(), {}   # _linked's last answers, by the accounts and the contract
        self._recount()
        store = market.store
        store.fills_more, store.fills_names, store.fills_same = self.overlay, self.names, self.same

    # --- what is on -------------------------------------------------------------------------------------------------------
    def sim(self) -> bool:
        return self.m.connections.base.feed == "sim"   # real and invented trades never mix

    def on(self) -> bool:
        return self.cfg["on"] if self.cfg["on"] is not None else self.look.folder is not None or bool(self.files)

    def counted(self, cfg: dict | None = None) -> list[str]:
        """The accounts that count: chosen, while this is on."""
        if self.sim() or not self.on():
            return []
        return [a for a, x in (cfg or self.cfg)["accounts"].items() if x["take"]]

    def futures(self, cfg: dict | None = None) -> dict[str, tuple[str, float, float]]:
        """{the log's root: (the symbol here, tick, point value)}, with the ones the user named."""
        known = {**self.catalog, **{s: (i.tick_size, i.point_value) for s, i in self.m.instruments.items()}}
        return {**{s: (s, *x) for s, x in known.items()}, **{r: (s, *known[s]) for r, s in (cfg or self.cfg)["roots"].items() if s in known}}

    def cost(self, symbol: str, cfg: dict) -> float:
        """What one contract costs, in and out."""
        return cfg["costs"].get(symbol, COSTS.get(symbol, COST))

    # --- the views ----------------------------------------------------------------------------------------------------------
    def overlay(self, db: sqlite3.Connection, everyone: bool = False) -> dict[str, str]:
        """Adds the accounts that count to `fills` and `positions` as this connection sees them (Store.fills_db), in any
        thread. everyone: all accounts of the logs, whatever is chosen. Returns those that are NinjaTrader's too, by name."""
        if db is self.m.store.db:
            raise ValueError("not on the server's own connection: it would take these for NinjaTrader's fills")
        cfg = self.cfg
        accounts = [r[0] for r in db.execute("SELECT DISTINCT account FROM jigsaw_fills UNION SELECT DISTINCT account FROM jigsaw_positions")] \
            if everyone else self.counted(cfg)
        try:
            links = self._views(db, cfg, accounts) if accounts else {}
        except Exception as e:
            if not everyone:
                self.overlay_failed = (self.overlay_failed or (now_ms(),))[0], type(e).__name__
            raise
        if not everyone:
            self.overlay_failed = None
        return links

    def _views(self, db, cfg: dict, accounts: list[str]) -> dict[str, str]:
        theirs = accounts_in(db)
        links = {a: n for a in accounts if (n := linked(a, cfg, theirs))}
        db.execute("PRAGMA temp_store=MEMORY")
        db.executescript(TEMP)
        db.executemany("INSERT INTO temp.jig_acct VALUES (?)", [(a,) for a in accounts if a not in links])
        db.executemany("INSERT INTO temp.jig_sym VALUES (?,?,?,?)",
                       [(root, s, pv, self.cost(s, cfg) / 2) for root, (s, _, pv) in self.futures(cfg).items()])
        if links:
            rest, known, _ = self._linked(db, cfg, links)
            db.executemany(f"INSERT INTO temp.jig_rest VALUES ({','.join('?' * 12)})", rest)
            db.executemany(f"INSERT INTO temp.jig_known VALUES ({','.join('?' * 7)})", known)
        db.commit()
        db.executescript(VIEWS)
        return links

    def _linked(self, db, cfg: dict, links: dict[str, str]) -> tuple[list[tuple], list[tuple], dict]:
        """Of the accounts NinjaTrader reports too: the fills it does not have and the known positions that still count, as rows
        of its account; and the fills it has: {(account, their id, under either name): [(its account, its id)]}. Kept of each
        contract until its rows on either side or the settings change: with a new fill only that contract is matched again."""
        futures, rest, known, same = self.futures(cfg), [], [], {}
        with self._lock:
            for theirs in sorted(set(links.values())):
                ours = sorted(a for a, n in links.items() if n == theirs)
                for con, sums in _sums(db, futures, ours, [theirs]).items():
                    key, as_ = (theirs, *ours, con), (sums, json.dumps([cfg["costs"], cfg["roots"]]))
                    if self._links.get(key, (None,))[0] != as_:
                        self._links[key] = (as_, self._link(db, cfg, futures, ours, theirs, con))
                    r, k, s = self._links[key][1]
                    rest += r
                    known += k
                    same.update(s)
        return rest, known, same

    def _link(self, db, cfg: dict, futures: dict, ours: list[str], theirs: str, only: tuple) -> tuple[list[tuple], list[tuple], dict]:
        b, (sym, _) = _books(db, futures, ours, [theirs], only)[only], only
        _, tick, pv = futures[sym] if sym in futures else (sym, 0.01, 0.0)
        pairs, same = [], defaultdict(list)
        mine = [{**f, "qty": q} for side in (1, -1)
                for f, q in jl.left_over([f for f in b["ours"] if f["side"] == side], [f for f in b["fills"] if f["side"] == side], tick, pairs)]
        for f, x in pairs:
            for a in {f["account"], theirs}:
                same[a, f["exec_id"]].append((theirs, x["exec_id"]))
        con, cost = b["name"], self.cost(sym, cfg) / 2
        return ([(theirs, f["exec_id"], sym, con, f["ts"], f["price"], f["qty"], f["side"], pv, cost * f["qty"], f["order_id"], f["name"]) for f in mine],
                [(theirs, con, p["ts"], sym, p["qty"], p["avg_price"], pv) for p in jl.still_count(b["fills"] + mine, b["positions"], b["points"])], dict(same))

    def same(self, db) -> dict:
        """Store.fills_same, for the notes: ours: the accounts that count, links: those of them that are NinjaTrader's too
        {name: its name}, same: the fills in both (_linked), apart: the most their clocks may differ, ms."""
        cfg = self.cfg
        ours, theirs = self.counted(cfg), accounts_in(db)
        links = {a: n for a in ours if (n := linked(a, cfg, theirs))}
        return {"ours": ours, "links": links, "same": self._linked(db, cfg, links)[2] if links else {}, "apart": jl.LINK_MS}

    def names(self, theirs) -> set[str]:
        """Store.fills_names, from memory: the accounts that count and have fills or a position, but those that are NinjaTrader's too."""
        cfg = self.cfg
        return set() if self.overlay_failed else {a for a in self.counted(cfg) if (self.fills_n(a) or a in self.known) and not linked(a, cfg, theirs)}

    # --- the loop -------------------------------------------------------------------------------------------------------------
    async def run(self):
        await self._wait(FIRST_S)
        while True:
            await self._wait(await self.turn())

    async def _wait(self, seconds: float):
        try:
            await asyncio.wait_for(self.poke.wait(), seconds)
        except asyncio.TimeoutError:
            pass
        self.poke.clear()

    def wake(self) -> None:
        """Something changed that the loop acts on: it looks at the folder now."""
        self.look_at = 0.0
        self.poke.set()

    async def turn(self) -> float:
        """One step, whatever it raises contained: it is said on the card and tried again. Returns the wait before the next."""
        try:
            wait = await self.step()
            self._relinked()
            if self.error:
                log.info("Jigsaw's log is read again")
            self.error = self.logged = ""
        except Exception as e:   # noqa: BLE001
            self.rd, self.reading, wait = None, None, RETRY_S   # it may be ahead of what is stored: from the day's beginning again
            why = e.strerror or type(e).__name__ if isinstance(e, OSError) else type(e).__name__
            self.error = "Not saved: the database cannot be written now" if isinstance(e, sqlite3.Error) else f"The log can't be read: {why}"
            if self.logged != self.error:
                self.logged = self.error
                log.error("Jigsaw: %s", self.error, exc_info=not isinstance(e, OSError))
        self._tell()
        return wait

    def _how(self, cfg: dict) -> str:
        """What a file was read with: with another, it is read again."""
        return "|".join([str(jl.READER), cfg["zone"], self.column, *(f"{r}={s}" for r, s in sorted(cfg["roots"].items()))])

    async def step(self) -> float:
        cfg = self.cfg
        if self.sim() or cfg["on"] is False:
            self.rd, self.went = None, now_ms()
            return FOLDER_S
        if self.rd is not None and self.how != self._how(cfg):
            self.rd = None
        if self.rd is None or self.again or time.monotonic() >= self.look_at:
            await self.see()
            if self.look.folder is None:
                self.rd = None
                return FOLDER_S
            if not self.look.days:
                self.went = now_ms()
                return LOOK_S
            if self.drop:
                self._drop()
            first = self._first()
            if first is not None:
                await self._read(first, cfg)
        if self.rd is not None and not await self._follow():
            self.rd, self.look_at = None, 0.0   # gone, cut short or another in its place: the folder first, then from its beginning
            return STEP_S
        self.went = now_ms()
        if time.monotonic() >= self.judge_at:
            await self.judge()
        return STEP_S

    async def see(self) -> None:
        self.look = await asyncio.to_thread(look_in, self.cfg["folder"], self.m.daily.docs_dir())
        self.look_at = time.monotonic() + LOOK_S

    def gone(self) -> list[str]:
        """The days read once whose file is not in the folder that is read now: they keep their trades."""
        return sorted(set(self.files) - set(self.look.days)) if self.look.days else []

    def _drop(self) -> None:
        """Those days are taken out (asked for on the card): of this file's own tables only."""
        with self.m.store.db as db:
            for day in (gone := [d for d in self.gone() if d in self.drop]):
                for t in ("jigsaw_fills", "jigsaw_positions", "jigsaw_files"):
                    db.execute(f"DELETE FROM {t} WHERE day=?", (day,))
        for day in gone:
            del self.files[day]
        self.drop, self.rd = [], None
        self.version += 1

    def _first(self) -> str | None:
        """The first day to read from: its file is new, or not the one that was read; with no reader (a start) the newest
        file's too, always read from its beginning. None: nothing but the one being followed."""
        days, how = self.look.days, self._how(self.cfg)
        if self.again:
            return min(days)
        same = lambda f, r: r is not None and (r.name, r.size, r.mtime, r.how) == (f.name, f.size, f.mtime, how)
        want = [d for d, f in days.items() if not same(f, self.files.get(d)) and not (self.rd and d == self.day)]
        if self.rd is None:
            want += [max(days), *([max(d for d in self.files if d in days)] if any(d in days for d in self.files) else [])]
        else:
            want += [d for d in days if d > self.day]
        return min(want, default=None)

    async def _read(self, first: str, cfg: dict, once: bool = False) -> None:
        """Reads every file from the day `first` on, each stored as it is done: later days rest on the ones before."""
        look, how = self.look, self._how(cfg)
        if not cfg["names"]:   # how NinjaTrader names contracts here, decided once: notes hold the names
            style = "MMMYY" if any(re.search(r" [A-Z]{3}\d\d$", c or "") for c in self.m.contracts.values()) else "MM-YY"
            cfg = self._store_cfg({"names": style})
        days, gone = sorted(d for d in look.days if d >= first), sorted(set(self.files) - set(look.days))
        if self.rd is not None and first > self.day:   # a later day's file: the one before to its end, and the same reader goes on
            if not await self._follow(later=True):
                self.rd, self.look_at = None, 0.0
                return
        else:
            self.rd = None
        changed = False
        try:
            for i, day in enumerate(days):
                if self.rd is None or any(self.day < d < day for d in gone):   # (a file that is gone keeps its rows, and what it left)
                    self.rd = await asyncio.to_thread(self._reader, day, cfg)
                self.how, f = how, look.days[day]
                self.reading = (i, len(days)) if len(days) > 2 else None
                await asyncio.to_thread(self._whole, f, day < max(look.days))
                changed |= self._save(f, whole=True)
                self.went = now_ms()
                await asyncio.sleep(0)
                if self._how(self.cfg) != how or self.cfg["on"] is False:   # changed meanwhile: the next step begins with it
                    self.rd = None
                    return
            self.again = False
        finally:
            self.reading = None
            self._recount()
        if (bad := self.bad_n()) < self.cfg["seen"]:
            self._store_cfg({"seen": bad})
        if changed:
            self.judge_at = 0.0
            if self.counted():
                self.m.broadcast({"type": "fill"})
        if (found := self._finding()) != self.column:   # all files say another thing of the price column: all again, once
            self.column, self.rd = found, None
            log.info("Jigsaw: the price column holds an order's %s price; every log is read again", found)
            if not once:
                await self._read(min(look.days), cfg, once=True)

    def _finding(self) -> str:
        return jl.finding([f.notes["votes"] for f in self.files.values()])

    def _reader(self, day: str, cfg: dict) -> jl.Reader:
        """A reader that starts at a day, with what the days before left. In a thread, on a connection of its own."""
        left = next((f.notes["left"] for d, f in sorted(self.files.items(), reverse=True) if d < day), [])
        db = connect(self.m.store.path, readonly=True)
        try:
            before = Before(db, day)
        finally:
            db.close()
        real = any(f.notes.get("real") for d, f in self.files.items() if d < day)
        return jl.Reader(cfg["zone"], {r: tick for r, (_, tick, _) in self.futures(cfg).items()}, self.column, cfg["names"], before, left, real=real)

    def _whole(self, f: File, later: bool) -> None:
        """Reads a file from its beginning, in a thread. later: a file of a later day exists, nothing more comes."""
        self.rd.fresh(f.day)
        self.rd.clock, self.put = 0, (0, 0)
        self.day, self.at, self.n, self.mark, self.tail = f.day, 0, 0, b"", None
        with open(f.path, "rb") as fh:
            data = fh.read()
        self._feed(data, later)

    def _feed(self, data: bytes, later: bool) -> bool:
        """New bytes of the file being followed: its whole lines read, and its last one without a line end once nothing more
        comes of it. True if any was read."""
        end = data.rfind(b"\n") + 1
        for i, raw in enumerate(data[:end].split(b"\n")[:-1], 1):
            self.n += 1
            self.rd.line(raw.decode("utf-8", "replace"), self.day, self.n)
            if not i % 500:
                time.sleep(0.002)   # the event loop has its turn
        self.at, self.mark, tail = self.at + end, (self.mark + data[:end])[-MARK:], data[end:]
        if not tail.strip():
            self.tail = None
            return end > 0
        if self.tail is None or self.tail[0] != tail:
            self.tail = [tail, time.monotonic(), False]
        text = tail.decode("utf-8", "replace")
        if not self.tail[2] and (later or time.monotonic() - self.tail[1] >= QUIET_S and jl.Reader.whole(text)):
            self.rd.line(text, self.day, self.n + 1, early=True)
            self.tail[2] = True
            return True
        return end > 0

    async def _follow(self, later: bool = False) -> bool:
        """The new lines of the file being followed, read and stored. False when it is not the file it was. (Its size and time
        are not looked at: Windows updates them late while a program holds the file open.)"""
        f = self.look.days.get(self.day)
        if f is None:
            return False

        def read() -> bool | None:
            try:
                with open(f.path, "rb") as fh:
                    fh.seek(self.at - len(self.mark))
                    data = fh.read()
            except FileNotFoundError:
                return None
            if data[:len(self.mark)] != self.mark:
                return None
            self.rd.clock = now_ms()
            return self._feed(data[len(self.mark):], later)
        new = await asyncio.to_thread(read)
        if new is None:
            return False
        had, votes = self.put, self.files[self.day].notes["votes"]
        points = self._pending()
        rows = had != (len(self.rd.fills), len(self.rd.points)) or points != self.open or not self.rd.accounts <= self.have.keys() \
            or not self.rd.blank.keys() <= self.files[self.day].notes["blank"].keys()
        if not (rows or later or new and (time.monotonic() - self.kept_at >= KEEP_S or len(self.rd.bad) != self.files[self.day].notes["bad_n"]
                                          or self.rd.votes != votes)):
            self.files[self.day].last_ts = self.rd.ts or self.files[self.day].last_ts
            return True
        fills = [f for f in self.rd.fills[had[0]:] if f["account"] not in self.rd.blank]
        put_right = points != self.open or any(p["why"] not in jl.AGREES for p in self.rd.points[had[1]:])
        self._save(f)
        if rows:
            self._recount(None if self.rd.blank else fills)
            self._told_fills(fills, put_right)
        if self._finding() != self.column:   # a part that tells turned it: every file is read again (_how)
            self.column = self._finding()
            log.info("Jigsaw: the price column holds an order's %s price; every log is read again", self.column)
        return True

    def _pending(self) -> list[dict]:
        now = now_ms()
        return [p for p in self.rd.pending(now, now) if p["account"] not in self.rd.blank]

    def _told_fills(self, fills: list[dict], points: bool) -> None:
        """New fills of accounts that count, told to the open charts and the Journal as they see them."""
        cfg, count = self.cfg, set(self.counted())
        mine = [f for f in fills if f["account"] in count]
        futures = self.futures(cfg)
        if points and count or len(mine) > FILLS_TOLD or mine and any(linked(a, cfg, self.theirs()) for a in {f["account"] for f in mine}):
            self.m.broadcast({"type": "fill"})
            return
        for f in mine:
            if f["symbol"] in futures:
                sym, _, pv = futures[f["symbol"]]
                self.m.broadcast({"type": "fill", "fill": {k: f[k] for k in ("account", "exec_id", "ts", "price", "qty", "side", "order_id", "name")}
                                  | {"symbol": sym, "contract": sym + f["contract"][f["contract"].index(" "):], "point_value": pv,
                                     "commission": self.cost(sym, cfg) / 2 * f["qty"]}})

    def _notes(self) -> dict:
        """What is kept of a file beside its rows: the lines not understood [day, line, why, the line], the words of column 1
        that are neither, the accounts named, what it says of the price column (blank, worked: by account, how many fills have
        no price and how many prices were worked out), and `left`, for the day after."""
        rd = self.rd
        return {"bad": [[*x, a] for x, a in zip(rd.bad[-BAD_MAX:], rd.bad_of[-BAD_MAX:])], "bad_n": len(rd.bad), "bad_of": dict(Counter(rd.bad_of)),
                "real": rd.real, "blank": {a: len(x) for a, x in rd.blank.items()}, "worked": {a: n for a, n in rd.worked.items() if n},
                "other": dict(list(rd.other.items())[:50]), "repeats": rd.repeats,
                "accounts": sorted(rd.accounts), "checks": rd.checks, "votes": list(rd.votes), "left": rd.left()}

    def _save(self, f: File, whole: bool = False) -> bool:
        """What the reader has that is not stored yet, and the open points as they are now, in one transaction. whole: the
        file was read from its beginning: rows of its day that did not come again go. Of an account with fills that have no
        price (jl.Reader.blank) none are kept up to this day. True if any row changed."""
        rd, db, open_ = self.rd, self.m.store.db, self._pending()
        fills, points = ([x for x in xs if x["account"] not in rd.blank] for xs in (rd.fills[self.put[0]:], rd.points[self.put[1]:]))
        row = File(f.name, f.day, None, f.size, f.mtime, self.how, self.n, rd.ts, self._notes())
        fill = lambda x: tuple(x[k] for k in MINE)
        point = lambda p, is_open: (*(p[k] for k in POINTS), is_open)
        changed = bool(fills or points) or open_ != self.open
        with db:
            if whole:
                had = {tuple(r) for r in db.execute(f"SELECT {', '.join(MINE)} FROM jigsaw_fills WHERE day=?", (f.day,))}
                known = {tuple(r) for r in db.execute(f"SELECT {', '.join(POINTS)}, open FROM jigsaw_positions WHERE day=? AND open=0", (f.day,))}
                new, new_points = {fill(x) for x in fills}, {point(p, 0) for p in points}
                changed = had != new or known != new_points or open_ != self.open
                db.executemany("DELETE FROM jigsaw_fills WHERE account=? AND exec_id=?", [r[:2] for r in had - new])
                db.executemany("DELETE FROM jigsaw_positions WHERE account=? AND contract=? AND ts=?", [r[:3] for r in known - new_points])
            db.execute("DELETE FROM jigsaw_positions WHERE open=1")
            db.executemany(f"INSERT OR REPLACE INTO jigsaw_fills VALUES ({','.join('?' * 13)})", map(fill, fills))
            db.executemany(f"INSERT OR REPLACE INTO jigsaw_positions VALUES ({','.join('?' * 9)})", [point(p, 0) for p in points])
            db.executemany(f"INSERT OR IGNORE INTO jigsaw_positions VALUES ({','.join('?' * 9)})", [point(p, 1) for p in open_])
            for a in rd.blank:
                for t in ("jigsaw_fills", "jigsaw_positions"):
                    changed |= db.execute(f"DELETE FROM {t} WHERE account=? AND day<=?", (a, f.day)).rowcount > 0
            db.execute("DELETE FROM jigsaw_files WHERE day=?", (f.day,))
            db.execute("INSERT INTO jigsaw_files VALUES (?,?,?,?,?,?,?,?)",
                       (row.name, row.day, row.size, row.mtime, row.how, row.lines, row.last_ts, json.dumps(row.notes)))
        self.files[f.day] = row
        self.open = open_
        self.put, self.kept_at = (len(rd.fills), len(rd.points)), time.monotonic()
        self.version += changed
        return changed

    def _recount(self, new: list[dict] | None = None) -> None:
        """self.have: {account: {the log's root: [fills, first, last]}}, with the accounts that have none. self.blank: {account:
        [the first day, the last] with fills that have no price}: it counts from the day after. new: only these fills were added."""
        if new is None:
            self.blank: dict[str, list] = {}
            for d, f in sorted(self.files.items()):
                for a in f.notes.get("blank", ()):
                    self.blank[a] = [self.blank.get(a, [d])[0], d]
            self.have: dict[str, dict] = {a: {} for f in self.files.values() for a in f.notes["accounts"]}
            for a, root, n, first, last in self.m.store.db.execute(
                    "SELECT account, symbol, COUNT(*), MIN(ts), MAX(ts) FROM jigsaw_fills GROUP BY account, symbol"):
                self.have.setdefault(a, {})[root] = [n, first, last]
            self.known = {a for (a,) in self.m.store.db.execute("SELECT DISTINCT account FROM jigsaw_positions")}
            for a in self.known:
                self.have.setdefault(a, {})
        for f in new or ():
            x = self.have.setdefault(f["account"], {}).setdefault(f["symbol"], [0, f["ts"], f["ts"]])
            x[0], x[1], x[2] = x[0] + 1, min(x[1], f["ts"]), max(x[2], f["ts"])
        for a in self.rd.accounts if self.rd else ():
            self.have.setdefault(a, {})
        self.known |= {p["account"] for p in (*(self.rd.points if self.rd else ()), *self.open)}   # with a known position

    def _store_cfg(self, patch: dict) -> dict:
        cfg = clean(patch, self.cfg)
        self.m.store.set_setting(SETTING, cfg)
        self.cfg, self.set_n = cfg, self.set_n + 1
        return cfg

    def theirs(self) -> list[str]:
        return accounts_in(self.m.store.db)

    # --- what is said of it --------------------------------------------------------------------------------------------------
    def bad_n(self) -> int:
        """The lines not understood, but for an account's up to where it counts from (self.blank)."""
        return sum(n for d, f in self.files.items() for a, n in f.notes.get("bad_of", {"": f.notes["bad_n"]}).items() if self._from(a, d))

    def _from(self, account: str, day: str) -> bool:
        """Whether an account's rows of that day count: not up to its last fill that has no price."""
        return account not in self.blank or day > self.blank[account][1]

    def fills_n(self, account: str) -> int:
        return sum(x[0] for x in self.have.get(account, {}).values())

    def chosen(self) -> bool:
        """The accounts were chosen, once: until then nothing counts."""
        return any(x["take"] is not None for x in self.cfg["accounts"].values())

    def asked(self) -> list[str]:
        """The accounts with fills that no answer was given for; one whose name says simulated is not asked about."""
        return [a for a in sorted(self.have) if self.fills_n(a) and not jl.simulated(a) and self.cfg["accounts"].get(a, {}).get("take") is None]

    def likely(self) -> list[str]:
        """The accounts that count, and before the choice those ticked at the start."""
        return self.counted() if self.chosen() else self.asked()

    def unknown(self) -> list[str]:
        """The roots of theirs that are no future known here."""
        futures = self.futures()
        return sorted({r for a in self.likely() for r in self.have.get(a, {}) if r not in futures})

    def open_asks(self) -> list[str]:
        """Accounts that look like one of NinjaTrader's too, by their fills, and no answer yet."""
        return [a for a in self.likely() if a in self.asks and self.cfg["accounts"].get(a, {}).get("same") is None]

    def listed(self) -> bool:
        """Whether the card shows by itself: the folder is there, or fills were read, or it was switched on."""
        return self.look.folder is not None or bool(self.files) or self.cfg["on"] is True

    def _contained(self, what, instead):
        """What is said of it, for answers that hold other things too: an error in it is logged once and stays here."""
        try:
            got = what()
        except Exception as e:   # noqa: BLE001
            if self.unsaid != (why := type(e).__name__):
                self.unsaid = why
                log.exception("Jigsaw: its state can't be read")
            return instead
        return got

    def state(self) -> tuple[str, str]:
        return self._contained(self._state, ("error", "Its state can't be read"))

    def _state(self) -> tuple[str, str]:
        """The card's dot and its line, the first that holds."""
        fills, bad = sum(map(self.fills_n, self.have)), max(0, self.bad_n() - self.cfg["seen"])
        if self.sim():
            return "off", "Simulator running"
        if self.cfg["on"] is False:
            return "off", "Off"
        if self.error:
            return "error", self.error
        if not self.files and not self.look.days:
            return "off", "No Jigsaw logs in your Documents"
        if self.overlay_failed:
            return "error", f"Its trades are left out: {self.overlay_failed[1]}"
        if self.reading:
            return "warn", f"Reading {self.reading[0]:,} of {self.reading[1]:,} files"
        if self.look.folder is None and self.look.where:
            return "warn", f"Folder not found · {count(fills, 'fill')} read before {'is' if fills == 1 else 'are'} shown"
        if new := self.asked():
            return "warn", f"New account {new[0]}: count it?" if self.chosen() else f"Found: {count(len(self.have), 'account')}, {count(fills, 'fill')}. Choose below"
        if roots := self.unknown():
            return "warn", f"{roots[0]}: which future is it?"
        if bad:
            return "warn", f"{count(bad, 'line')} not understood"
        if self.open_asks():
            return "warn", "One account or two? See below"
        if failed := [c["short"] for c in self.checks if not c["ok"]]:
            return "warn", failed[0]
        return "ok", f"Reading · {self._lately()}"

    def _lately(self) -> str:
        """The fills of the trade date it is, of the accounts that count, and when the last one was."""
        counted, now = self.counted(), now_ms()
        if not counted:
            return "no account counts"
        n, last = self.m.store.db.execute(f"SELECT COUNT(*), MAX(ts) FROM jigsaw_fills WHERE ts>=? AND account IN ({marks(counted)})",
                                          (sessions.session_start(now), *counted)).fetchone()
        if n:
            return f"today {count(n, 'fill')}, last {sessions.to_ct(last):%H:%M} CT"
        last = max((x[2] for a in counted for x in self.have.get(a, {}).values()), default=None)
        return f"no fills today, last {day_text(sessions.to_ct(last).date())} {sessions.to_ct(last):%H:%M} CT" if last else "no fills yet"

    def line(self) -> dict | None:
        return self._contained(self._line, None)

    def _line(self) -> dict | None:
        """The one line on the Journal tab, the first that holds: {kind, text, ts, button}; {t} in the text is where the page
        writes ts. None when there is nothing to say."""
        if self.sim() or not self.on():
            return None
        say = lambda kind, text, button="Open", ts=None: {"kind": kind, "text": text, "ts": ts, "button": button}
        counted, chosen = self.counted(), self.chosen()
        if counted and (self.overlay_failed or not self.reading and now_ms() - self.went >= UNREAD_S * 1000):
            return say("unread", "Jigsaw's log can't be read since {t}: trades may be missing", ts=self.overlay_failed[0] if self.overlay_failed else self.went)
        if counted and (twice := self.open_asks()):
            x = self.asks[twice[0]]
            return say("double", f"{x['n']} of {x['of']} fills are in two accounts, {x['name']} and {twice[0]}: counted twice", "Settle")
        if self.reading:
            return None
        if new := self.asked():
            n = count(sum(map(self.fills_n, new)), "fill")
            return say("choose", f"Jigsaw trades found: {count(len(self.have), 'account')}, {count(sum(map(self.fills_n, self.have)), 'fill')}", "Choose accounts") if not chosen \
                else say("choose", f"Jigsaw: a new account, {new[0]}, {n}" if len(new) == 1 else f"Jigsaw: {len(new)} new accounts, {n}", "Choose")
        if counted and (roots := self.unknown()):
            return say("root", f"Jigsaw: {', '.join(roots[:3])} trades are left out until you say which future it is")
        if counted and (hours := [c for c in self.checks if c.get("hours")]):
            return say("clock", f"Jigsaw{hours[0]['short'][3:]}", "Fix")
        bad = max(0, self.bad_n() - self.cfg["seen"])
        if counted and bad:
            return say("lines", f"{count(bad, 'line')} of Jigsaw's log not understood: {'a trade' if bad == 1 else 'trades'} may be missing")
        return None

    def last_ts(self) -> int | None:
        """The time of the last line read; None while off."""
        if self.sim() or not self.on():
            return None
        return max((f.last_ts for f in self.files.values() if f.last_ts), default=None)

    def _tell(self) -> None:
        """The Journal's line changed: every open Journal asks again."""
        x = self.line()
        told = (x["kind"], x["text"]) if x else ()
        if told != self.told:
            self.told = told
            self.m.broadcast({"type": "fill"})

    # --- the checks on what was read --------------------------------------------------------------------------------------------
    async def judge(self) -> None:
        """Holds what was read against the chart's prices and NinjaTrader's fills, in a thread, when there are other rows or
        settings than last time. One that fails is logged; nothing else depends on it. Rows read with another time zone (or
        other rules) than now say nothing of this one: they are read again first."""
        cfg, how, accounts = self.cfg, self._how(self.cfg), self.likely()
        if any(self.files[d].how != how for d in self.look.days if d in self.files):
            return
        self.judge_at = time.monotonic() + JUDGE_S
        key = (self.version, self.set_n, self.m.store.db.execute("SELECT COUNT(*) FROM fills").fetchone()[0])
        if key == self.judged:
            return
        contracts, rolled = dict(self.m.contracts), self.m.store.get_setting(ROLLED, {})
        rolled, futures = rolled if isinstance(rolled, dict) else {}, self.futures(cfg)
        off = [f.notes["checks"].get(a, (0, 0)) for f in self.files.values() for a in accounts]

        def work():
            db = connect(self.m.store.path, readonly=True)
            try:
                return ([c for c in (inside(db, futures, accounts, contracts, rolled, cfg["zone"]), entries(*map(sum, zip(*off))) if off else None) if c],
                        twins(db, futures, cfg, accounts))
            finally:
                db.close()
        try:
            got = await asyncio.to_thread(work)
            if self._how(self.cfg) == how:   # (else changed meanwhile)
                (self.checks, self.asks), self.judged = got, key
        except Exception:   # noqa: BLE001
            log.exception("Jigsaw: what was read could not be checked")

    # --- the card -----------------------------------------------------------------------------------------------------------------
    async def answer(self) -> dict:
        """All of the card, read in a thread."""
        cfg, names = self.cfg, sorted(self.have, key=lambda a: (-self.fills_n(a), a.lower()))
        dot, text = self.state()
        futures, likely, chosen = self.futures(cfg), self.likely(), self.chosen()
        have = {a: dict(self.have[a]) for a in names}
        bad = self.bad_n()
        files = [self.files[d] for d in sorted(self.files)]
        out = {"on": self.on() and not self.sim(), "state": dot, "text": text, "line": self.line(), "chosen": chosen, "folder": cfg["folder"], "where": self.look.where,
               "found": self.look.folder is not None, "files": len(self.look.days), "first": min(self.look.days, default=None), "last": max(self.look.days, default=None),
               "last_ts": self.last_ts(), "other_files": self.look.other, "zone": cfg["zone"], "column": self.column, "checks": self.checks,
               "unknown": self.unknown(), "reading": self.reading, "listed": self.listed(), "gone": self.gone(),
               "bad": {"n": bad, "new": max(0, bad - cfg["seen"]),
                       "rows": [{"file": self.files[d].name if d in self.files else d, "line": n, "why": why, "raw": raw}
                                for f in reversed(files) for d, n, why, raw, *a in reversed(f.notes["bad"]) if self._from((*a, "")[0], f.day)][:SHOWN]}}
        other: dict[str, int] = defaultdict(int)
        for f in files:
            for k, n in f.notes["other"].items():
                other[k] += n
        out["other"] = dict(other)
        worked: dict[str, list] = {}   # {account: [prices worked out, the last day with one]}, of what counts
        for f in files:
            for a, n in f.notes.get("worked", {}).items():
                if self._from(a, f.day):
                    worked[a] = [worked.get(a, [0])[0] + n, f.day]
        symbols: dict[str, set] = defaultdict(set)
        for a in names:
            for root in have[a]:
                if root in futures:
                    symbols[futures[root][0]].add(a)
        if out["unknown"]:   # to choose from
            out["futures"] = [[s, self.titles.get(s, "")] for s in sorted({x[0] for x in futures.values()})]
        out["symbols"] = [{"symbol": s, "cost": self.cost(s, cfg), "start": s not in cfg["costs"], "accounts": sorted(who)}
                          for s, who in sorted(symbols.items())]
        shown = self._journal_accounts()

        def work():
            db = connect(self.m.store.path, readonly=True)
            db.row_factory = sqlite3.Row
            try:
                theirs = accounts_in(db)
                links = {a: n for a in names if (n := linked(a, cfg, theirs))}
                try:   # every account counts here, whatever is chosen: the card shows what each came to
                    self.overlay(db, everyone=True)
                    days = self._results(db, names, links)
                except sqlite3.Error:   # (state() says it)
                    log.exception("Jigsaw: what the accounts came to is left out")
                    days = {}
                rows = []
                for a in names:
                    spans = list(have[a].values())
                    x = cfg["accounts"].get(a, {"take": None, "same": None})
                    rows.append({"name": a, "sim": jl.simulated(a), "take": x["take"], "same": x["same"], "linked": links.get(a), "fills": sum(v[0] for v in spans),
                                 "first": min((v[1] for v in spans), default=None), "last": max((v[2] for v in spans), default=None), "day": days.get(a),
                                 "journal": shown is None or links.get(a, a) in shown, "blank": self.blank.get(a), "worked": worked.get(a), "ask": self.asks.get(a) if x["same"] is None and a not in links else None})
                return {"accounts": rows, "nt_accounts": theirs, "days": _by_day(db, likely, {f.day for f in files}), "fixed": _put_right(db, likely)}
            finally:
                db.close()
        return {**out, **await asyncio.to_thread(work)}

    def _results(self, db, names: list[str], links: dict[str, str]) -> dict[str, dict]:
        """{account: what its last day came to}, kept until a row or a cost changes."""
        key = (self.version, self.set_n, *tuple(db.execute("SELECT COUNT(*), MAX(ts) FROM main.fills").fetchone()))
        if self.results[0] != key:
            self.results = (key, {a: _last_day(self.m.store, db, links.get(a, a)) for a in names})
        return self.results[1]

    def _journal_accounts(self) -> list[str] | None:
        """The accounts chosen in the Journal; None: all of them (or there is no such choice here)."""
        try:
            from . import journal_notes
            return journal_notes.settings(self.m.store)["accounts"]["live"]
        except Exception:   # noqa: BLE001
            return None

    def _to_journal(self, accounts: list[str]) -> None:
        """Accounts that count now, added to the Journal's own choice when there is one."""
        theirs, shown = self.theirs(), self._journal_accounts()
        if shown is not None:
            self._choose(shown, [*shown, *(linked(a, self.cfg, theirs) or a for a in accounts)])

    def _relinked(self, was: dict | None = None) -> None:
        """The Journal's own choice goes with an account that is one of NinjaTrader's now, or is not any more: chosen under
        the name it had, it is chosen under the one it has. was: the settings before a change of them."""
        shown = self._journal_accounts()
        if shown is None:
            return
        theirs, want = self.theirs(), list(shown)
        for a in self.counted():
            old, new = linked(a, was or self.cfg, theirs) or a, linked(a, self.cfg, theirs) or a
            if new != a:
                want = [new if n == a else n for n in want]
            if old != new and old in want:   # (NinjaTrader's own stays chosen too)
                want.append(new)
        self._choose(shown, want)

    def _choose(self, shown: list[str], want: list[str]) -> None:
        if set(want) == set(shown):
            return
        from . import journal_notes
        journal_notes.save_settings(self.m.store, {"accounts": {"live": want}})
        self.m.broadcast({"type": "journal", "source": None, "page": None})

    async def change(self, body: dict) -> None:
        """A change made on the card. ValueError says what is wrong with it."""
        if "names" in body:   # (decided at the first import: the stored rows and what days left hold it)
            raise ValueError("unknown setting names")
        patch, was = {k: v for k, v in body.items() if k not in ("seen", "journal")}, self.cfg
        if "journal" in body and body["journal"] not in self.have:
            raise ValueError("Accounts: not in Jigsaw's logs")
        if "seen" in body:
            if body["seen"] is not True:
                raise ValueError("seen: true")
            patch["seen"] = self.bad_n()
        for r_, sym in (patch["roots"].items() if isinstance(patch.get("roots"), dict) else ()):
            if sym and sym not in self.futures():
                raise ValueError(f"{r_}: {sym} is no future known here"[:80])
        if "folder" in patch:
            folder_of(clean({"folder": patch["folder"]}, was)["folder"], self.m.daily.docs_dir())
        if patch:
            self._store_cfg(patch)
        reread = self._how(self.cfg) != self._how(was)
        if reread:   # what was found is of the rows as they are now: nothing is said until they are read again
            self.checks, self.asks, self.judged, self.judge_at = [], {}, None, 0.0
        self._relinked(was)
        took = [a for a, x in self.cfg["accounts"].items() if x["take"] and not was["accounts"].get(a, {}).get("take")]
        self._to_journal([*took, *([body["journal"]] if "journal" in body else [])])
        if self.cfg["on"] is not was["on"] or "folder" in patch:
            if self.cfg["on"] is not False and not self.sim():
                try:
                    await self.see()
                except OSError:   # (the loop says it)
                    pass
        if reread or self.cfg["on"] is not was["on"] or "folder" in patch:
            self.went = now_ms()
            self.wake()
        if not reread:
            await self.judge()
        self.told = ()   # one broadcast below, whatever the line says now
        self.m.broadcast({"type": "fill"})
        x = self.line()
        self.told = (x["kind"], x["text"]) if x else ()


def count(n: int, what: str) -> str:
    return f"{n:,} {what}{'' if n == 1 else 's'}"


def marks(xs) -> str:
    return ",".join("?" * len(xs))


def day_text(d: date) -> str:
    return f"{d:%b} {d.day}" + (f", {d.year}" if d.year != sessions.to_ct(now_ms()).year else "")


def _last_day(store, db, account: str) -> dict | None:
    """What an account's last trade date came to on which a trade closed, by the Journal's own code: contracts closed, gross,
    costs, net; unseen: trades of it with an exit that is not in the log."""
    before = 1 << 53
    for _ in range(10):
        last = db.execute("SELECT MAX(ts) FROM fills WHERE account=? AND ts<?", (account, before)).fetchone()[0]
        if last is None:
            return None
        day = trade_date(last)
        before, end = sessions.day_open(day), sessions.day_open(day + timedelta(days=1))
        shut = [t for t in journal.trades(*store.from_flat(before, end, account=account, db=db)) if not t["open"] and t["exit_ts"] >= before]
        if shut:
            done = [t for t in shut if t["net"] is not None]
            total = lambda k: round(sum(t[k] for t in done), 2)
            return {"date": day.isoformat(), "turns": sum(t["traded"] for t in done), "gross": total("gross"), "costs": total("commission"), "net": total("net"),
                    "unseen": len(shut) - len(done)}
    return None


def _by_day(db, accounts: list[str], logs: set[str]) -> list[list]:
    """[[weekday, its fills]] of the last 30 trade dates; None: no log of that day."""
    day, days = trade_date(now_ms()), []
    while len(days) < 30:
        if day.weekday() < 5 and not sessions.holidays().get(day, {}).get("closed"):
            days.append(day)
        day -= timedelta(days=1)
    n: dict[date, int] = defaultdict(int)
    if accounts:
        for (ts,) in db.execute(f"SELECT ts FROM main.jigsaw_fills WHERE ts>=? AND account IN ({marks(accounts)})", (sessions.day_open(days[-1]), *accounts)):
            n[trade_date(ts)] += 1
    return [[d.isoformat(), n[d] if n[d] or d.isoformat() in logs else None] for d in reversed(days)]


def _put_right(db, accounts: list[str]) -> dict:
    """The known points that put a missing fill right, newest first."""
    where = f"FROM main.jigsaw_positions WHERE account IN ({marks(accounts)}) AND (why IN ('held', 'expired') OR open=0 AND why IN ('before', 'position'))"
    return {"n": db.execute(f"SELECT COUNT(*) {where}", accounts).fetchone()[0],
            "rows": [dict(r) for r in db.execute(f"SELECT ts, account, contract, why, qty, avg_price {where} ORDER BY ts DESC LIMIT {SHOWN}", accounts)]}


# --- the checks ------------------------------------------------------------------------------------------------------------------------
def inside(db, futures: dict, accounts: list[str], contracts: dict, rolled: dict, zone: str) -> dict | None:
    """Whether the last fills lie inside the stored prices at their minute; if not, by how many hours they would, and the
    zones whose clock is that far from the one set (zone). One of another contract month than the bars says nothing; None:
    too few of them. short: the text in a few words, for the card's line and the Journal's."""
    if not accounts:
        return None

    def bar(sym, ts):   # of its minute and the one either side: the two clocks are not the same
        t = ts - ts % MIN
        return db.execute("SELECT MIN(l), MAX(h) FROM bars_1m WHERE symbol=? AND t BETWEEN ? AND ?", (sym, t - MIN, t + MIN)).fetchone()
    fits = lambda b, px, tick: b[0] is not None and b[0] - 4 * tick <= px <= b[1] + 4 * tick
    got = []
    for root, con, ts, px in db.execute(f"SELECT symbol, contract, ts, price FROM jigsaw_fills WHERE account IN ({marks(accounts)}) ORDER BY ts DESC LIMIT 2000", accounts):
        if root not in futures:
            continue
        sym, tick, _ = futures[root]
        for s in (sym, SHARE["lines"].get(sym)):
            if s and (b := bar(s, ts))[0] is not None:
                if not other_month(con, ts, contracts.get(s), int(rolled.get(s, 0))):
                    got.append((s, ts, px, tick, fits(b, px, tick)))
                break
        if len(got) == CHECKED:
            break
    if len(got) < CHECKED_LEAST:
        return None
    n = sum(x[4] for x in got)
    if n >= .8 * len(got):
        return {"ok": True, "text": f"{n} of the last {len(got)} fills lie inside the chart's prices at their minute"}
    text = f"Only {n} of the last {len(got)} fills lie inside the chart's prices at their minute."
    h, best = max(((h, sum(fits(bar(s, ts + h * HOUR), px, tick) for s, ts, px, tick, _ in got)) for h in range(-12, 13) if h), key=lambda x: (x[1], -abs(x[0])))
    if best >= .9 * len(got):
        clock = lambda z: datetime.fromtimestamp(got[0][1] / 1000, ZoneInfo(z)).utcoffset()
        return {"ok": False, "short": f"Its trades look {count(abs(h), 'hour')} off", "hours": h,
                "text": text + f" They fit {count(abs(h), 'hour')} {'later' if h > 0 else 'earlier'}: the PC's clock set below is not the right one.",
                "zones": [z for z in ZONES if clock(z) == clock(zone) - timedelta(hours=h)]}
    return {"ok": False, "short": "Its trades are not at the chart's prices", "text": text}


def entries(ok: int, off: int) -> dict | None:
    """The price of the fills that opened a position against the average price the log gives for it."""
    if off < 3 or off <= .2 * (ok + off):
        return None
    return {"ok": False, "short": f"{off} of {ok + off} entry prices differ", "text": f"{off} of {ok + off} entry prices differ from the position's average price in the log: the price column may be the order's, not the fill's."}


def twins(db, futures: dict, cfg: dict, accounts: list[str]) -> dict[str, dict]:
    """The accounts whose fills are nearly all in one of NinjaTrader's too, though the names do not say so: one account in
    two programs, or trades copied from one to the other. Only the user knows."""
    theirs, out = accounts_in(db), {}
    for a in accounts:
        if cfg["accounts"].get(a, {}).get("same") is not None or linked(a, cfg, theirs):
            continue
        for name in theirs:
            lo, hi = db.execute("SELECT MIN(ts), MAX(ts) FROM fills WHERE account=?", (name,)).fetchone()
            if lo is None:
                continue
            n = left = 0
            for (sym, _), b in _books(db, futures, [a], [name]).items():
                ours, tick = [f for f in b["ours"] if lo <= f["ts"] <= hi], futures[sym][1] if sym in futures else 0.01
                n += len(ours)
                left += sum(len(jl.left_over([f for f in ours if f["side"] == side], [f for f in b["fills"] if f["side"] == side], tick)) for side in (1, -1))
            if n >= TWINS_LEAST and n - left >= TWINS_SHARE * n and n - left > out.get(a, {"n": 0})["n"]:
                out[a] = {"name": name, "n": n - left, "of": n}
    return out


def _month(contract: str) -> str:
    month = contract_month(contract)
    return month[1] if month else contract


def _sums(db, futures: dict, ours: list[str], theirs: list[str]) -> dict[tuple, tuple]:
    """{(symbol, month): what the rows of _books come to, both sides'}: the same as before, they are the same rows."""
    out: dict[tuple, dict] = defaultdict(dict)
    for t, names, v, mine in (("fills", theirs, "price", 0), ("positions", theirs, "avg_price", 0), ("jigsaw_fills", ours, "price", 1), ("jigsaw_positions", ours, "avg_price", 1)):
        for sym, con, *x in db.execute(f"SELECT symbol, contract, COUNT(*), MAX(ts), TOTAL(ts), TOTAL(qty), TOTAL({v}), TOTAL({v} * qty) FROM main.{t} "
                                       f"WHERE account IN ({marks(names)}) GROUP BY symbol, contract", names):
            if not mine or sym in futures:
                out[futures[sym][0] if mine else sym, _month(con)][t, con] = tuple(x)
    return {k: tuple(sorted(v.items())) for k, v in out.items()}


def _books(db, futures: dict, ours: list[str], theirs: list[str], only: tuple | None = None) -> dict[tuple, dict]:
    """The rows of some of Jigsaw's accounts and some of NinjaTrader's, by future and contract month: {(symbol, month):
    {ours, points: Jigsaw's fills and known positions, fills, positions: NinjaTrader's, name: the contract's}}. only: one."""
    out: dict[tuple, dict] = {}
    for t, key, names, mine in (("fills", "fills", theirs, 0), ("positions", "positions", theirs, 0), ("jigsaw_fills", "ours", ours, 1), ("jigsaw_positions", "points", ours, 1)):
        known = {}   # {(symbol, contract) as stored: (its book's key, its name)}
        for sym, con in db.execute(f"SELECT DISTINCT symbol, contract FROM main.{t} WHERE account IN ({marks(names)})", names):
            if not mine or sym in futures:
                s = futures[sym][0] if mine else sym
                k = (s, _month(con))
                if only is None or k == only:
                    known[sym, con] = (k, s + con[con.index(" "):] if mine else con)
        for (sym, con), (k, name) in known.items():
            book = out.setdefault(k, {"ours": [], "points": [], "fills": [], "positions": [], "name": name})
            cur = db.execute(f"SELECT * FROM main.{t} WHERE account IN ({marks(names)}) AND symbol=? AND contract=?", (*names, sym, con))
            cols = [c[0] for c in cur.description]
            book[key] += [dict(zip(cols, r)) for r in cur]
    for book in out.values():
        for rows in (book[k] for k in ("ours", "points", "fills", "positions")):
            rows.sort(key=lambda r: r["ts"])
    return out


# --- the routes ----------------------------------------------------------------------------------------------------------------------
def install(app, M):
    from fastapi import Body, HTTPException

    def jig() -> Jigsaw:
        x = getattr(M(), "jigsaw", None)
        if x is None:
            raise HTTPException(404, "Jigsaw's logs are not read here")
        return x

    @app.get("/api/jigsaw")
    async def jigsaw():
        """The card of Jigsaw daytradr: its state, the accounts of its logs, what was not understood, the settings."""
        return await jig().answer()

    @app.put("/api/jigsaw")
    async def jigsaw_put(body: dict = Body(...)):
        """Any part of the settings; seen: true, the lines not understood were looked at; journal: an account to add to the
        ones chosen in the Journal."""
        x = jig()
        try:
            await x.change(body)
        except ValueError as e:
            raise HTTPException(400, f"{str(e)[:1].upper()}{str(e)[1:]}") from None
        except sqlite3.Error as e:
            log.warning("Jigsaw: not saved: %s", e)
            raise HTTPException(503, "Not saved: the database cannot be written now") from None
        return await x.answer()

    @app.post("/api/jigsaw/reread")
    async def jigsaw_reread(gone: bool = False):
        """Reads every log again. The rows of a day are replaced; those of a day whose file is gone stay, or go too (gone)."""
        x = jig()
        if x.reading:
            raise HTTPException(409, "Its files are being read already")
        if x.sim() or not x.on():
            raise HTTPException(409, "Switch it on first")
        x.again, x.drop = True, x.gone() if gone else []
        x.wake()
        return await x.answer()


# --- python -m chartsrv.jigsaw check -----------------------------------------------------------------------------------------------------
def _shape(word: str, accounts: dict) -> str:
    """A word of the log as it can be passed on: an account as A1, a word with a digit in it as its shape only."""
    if word in accounts:
        return accounts[word]
    return word if not re.search(r"\d", word) else re.sub(r"[^\W\d_]", "a", re.sub(r"\d", "9", word))


def _kind(x: str) -> str:
    return "empty" if not x else "time" if jl.TIME.match(x) else "number" if jl.NUMBER.match(x) else "words"


def check(look: Look, ticks: dict) -> str:
    """What the format rests on, out of the logs themselves: no account, price or order id is in it."""
    days = [look.days[d] for d in sorted(look.days)]
    if not days:
        return "No Jigsaw log (Ex YYYY_MM_DD.csv) in the folder." + (f" Other files there: {look.other}." if look.other else "")
    texts = {f.day: f.path.read_bytes() for f in days}
    lines = {d: [x.decode("utf-8", "replace") for x in t.split(b"\n")] for d, t in texts.items()}
    every = [p for xs in lines.values() for p in map(jl.parse, xs) if any(p)]
    names = Counter(jl.clean(p[3]) for p in every if len(p) > 3 and p[1].lower() in jl.WHOLE and p[3])
    accounts = {a: f"A{i}" for i, a in enumerate(names, 1)}
    say = [f"Files: {len(days)}, {days[0].day} to {days[-1].day}, {sum(map(len, texts.values())):,} bytes; other files in the folder: {look.other}",
           f"Files whose last line has a line end: {sum(t.endswith(b'\n') for t in texts.values())} of {len(days)}",
           "Accounts: " + (", ".join(f"{n}{' (its name says simulated)' if jl.simulated(a) else ''}" for a, n in accounts.items()) or "none")]
    kinds: dict[str, list] = defaultdict(list)
    for p in every:
        kinds[_shape(p[1], accounts) if len(p) > 1 else "(one column)"].append(p)
    for kind, ps in sorted(kinds.items(), key=lambda x: -len(x[1])):
        say.append(f"\n{kind or '(empty)'}: {len(ps):,} lines; columns: " + ", ".join(f"{n} in {k:,}" for n, k in Counter(map(len, ps)).most_common(6)))
        if kind.lower() not in jl.WHOLE:
            continue
        for i in range(max(map(len, ps))):
            xs = [p[i] for p in ps if len(p) > i]
            what = Counter(map(_kind, xs))
            text = ", ".join(f"{k} {n:,}" for k, n in what.most_common())
            words = Counter(x for x in xs if _kind(x) == "words")
            if i in (2, 3) or len(words) > 12:
                text += f" ({len(set(xs) - {''})} different)" if set(xs) - {""} else ""
            elif i != 1 and words:
                symbol = lambda w: w if i == 4 and (jl.CODE.match(w.upper()) or jl.NAMED.match(w.upper())) else _shape(w, accounts)
                shown = Counter()
                for w, n in words.items():
                    shown[symbol(w)] += n
                text += ": " + ", ".join(f"{w} {n:,}" for w, n in shown.most_common())
            if what["number"]:
                sign = Counter("comma" if "," in x else "point" for x in xs if _kind(x) == "number" and re.search("[.,]", x))
                text += f"; decimal {' and '.join(sign)}" if sign else ""
            if what["time"]:
                text += "; digits after the second: " + ", ".join(str(n) for n in sorted({len(jl.TIME.match(x)[2] or "") for x in xs if _kind(x) == "time"}))
            say.append(f"  {i + 1:>2}  {text}")
    votes = _read_all(lines, ticks, "last")["votes"]
    column = jl.finding(votes)
    got = _read_all(lines, ticks, column)
    average, last = map(sum, zip(*votes))
    ok, off = got["checks"]
    span = lambda s: "none" if s is None else f"{s / 86_400_000:.1f} days" if s >= 172_800_000 else f"{s / 1000:,.1f} s"
    say += ["", f"Fills: {got['fills']:,}; positions put right: {got['fixed']:,}",
            "Lines not understood: " + (", ".join(f"{w}: {n:,}" for w, n in got["bad"].most_common()) or "none"),
            "Market and stop orders: " + "; ".join([*(f"{accounts.get(a, 'an account')} {n:,} fills with no price, the last on {day}" for a, (n, day) in got["blank"].items()),
                                                    *(f"{accounts.get(a, 'an account')} {n:,} prices worked out, the last on {day}" for a, (n, day) in got["worked"].items()),
                                                    f"the price filled at from {got['real']} on" if got["real"] else "no price filled at seen"]),
            f"Order lines written again: {got['repeats']:,}, the longest after {span(got['longest'])}; of a filled order with another quantity, type or price: {got['differ']:,}",
            f"Order ids seen with another contract or side: {got['twice']:,}",
            f"The price of a later part: {average:,} say the order's average, {last:,} the part's own; taken as {'the average' if column == 'average' else 'its own'}",
            f"Entry prices the same as the position's average: {ok:,}; off: {off:,}",
            f"Position lines after their order line: {got['after']:,}; before it: {got['early']:,}; "
            f"usual time between two while one is held: {span(got['usual'])}"]
    return "\n".join(say)


def _read_all(lines: dict[str, list[str]], ticks: dict, column: str) -> dict:
    rd = jl.Reader(ticks=ticks, column=column)
    out = {"votes": [], "checks": [0, 0], "fills": 0, "fixed": 0, "bad": Counter(), "repeats": 0, "longest": None, "differ": 0, "after": 0, "early": 0,
           "blank": {}, "worked": {}, "real": None}
    seen, first, sides, held, gaps = {}, {}, defaultdict(set), {}, []
    alone: dict[str, dict] = {jl.ORDER: defaultdict(list), jl.POSITION: defaultdict(list)}   # a fill's or a position's times, the other line of it not seen

    def other(k: tuple, kind: str) -> bool:   # whether that other line was written just before this one
        xs = alone[kind][k] = [t for t in alone[kind][k] if abs(rd.ts - t) < jl.SETTLE_MS]
        return bool(xs and xs.pop(0))
    for day, xs in lines.items():
        rd.fresh(day)
        for n, x in enumerate(xs, 1):
            p, had, fills = jl.parse(x), rd.repeats, len(rd.fills)
            rd.line(x, day, n)
            kind = p[1].lower() if len(p) > 1 else ""
            if kind == jl.ORDER and len(p) >= jl.ORDER_COLS:
                if len(rd.fills) > fills:
                    if other((p[3], p[4]), jl.POSITION):
                        out["early"] += 1
                    else:
                        alone[jl.ORDER][p[3], p[4]].append(rd.ts)
                key = (p[3], p[2], p[4], p[9].lower())
                sides[key[:2]].add(key[2:])
                same = (*key, p[12])
                if rd.repeats > had:
                    if same in seen:
                        out["longest"] = max(out["longest"] or 0, abs(rd.ts - seen[same]))
                        out["differ"] += p[10].lower() == "filled" and first[same] != (p[11], p[13], p[16])
                else:
                    seen[same], first[same] = rd.ts, (p[11], p[13], p[16])
            elif kind == jl.POSITION and len(p) >= jl.POSITION_COLS and rd.ts:
                k, now = (p[3], p[4]), (p[5].lower(), p[8])
                if k in held and held[k][0] == now and p[5]:
                    gaps.append(rd.ts - held[k][1])
                elif k not in held or held[k][0] != now:
                    if other(k, jl.ORDER):
                        out["after"] += 1
                    else:
                        alone[jl.POSITION][k].append(rd.ts)
                held[k] = (now, rd.ts)
        out["votes"].append(tuple(rd.votes))
        out["real"] = out["real"] or (day if rd.real else None)
        for what, got in (("blank", {a: len(x) for a, x in rd.blank.items()}), ("worked", rd.worked)):
            for a, n in got.items():
                if n:
                    out[what][a] = (out[what].get(a, (0,))[0] + n, day)
        for ok, off in rd.checks.values():
            out["checks"] = [out["checks"][0] + ok, out["checks"][1] + off]
        out["fills"], out["repeats"] = out["fills"] + len(rd.fills), out["repeats"] + rd.repeats
        out["fixed"] += sum(p["why"] not in jl.AGREES for p in rd.points)   # (and below: what stands at the end)
        for _, _, why, _ in rd.bad:
            word, _, what = why.partition(": ")
            out["bad"][re.sub(r"\d", "9", word) + (f": {_shape(what, {a: 'an account' for a in rd.accounts})}" if what else "")] += 1
    out["fixed"] += sum(p["why"] not in jl.AGREES for p in rd.pending())
    out["twice"] = sum(len(v) > 1 for v in sides.values())
    out["usual"] = sorted(g for g in gaps if g >= 0)[len(gaps) // 2] if any(g >= 0 for g in gaps) else None
    return out


def main(argv=None) -> int:
    from .config import load_settings
    ap = argparse.ArgumentParser(prog="python -m chartsrv.jigsaw", description="Reads every Jigsaw log and prints what the format rests on. "
                                 "Nothing is written; no account, price or order id is printed.")
    ap.add_argument("what", choices=["check"])
    ap.add_argument("folder", nargs="?", help=rf"the logs' folder (else {FOLDER} in your Documents)")
    a = ap.parse_args(argv)
    docs = Path(os.environ.get("CHART_DOCUMENTS_DIR", "/import/documents"))   # as daily_levels has it
    look = listing(Path(a.folder)) if a.folder else look_in(FOLDER, docs if docs.is_dir() else None)
    if look.folder is None:
        print("No such folder." if a.folder else f"Jigsaw's logs: {look.where}")
        return 2
    try:
        ticks = {r["symbol"]: r["tick_size"] for r in futures_catalog(load_settings().config_dir)}
    except (OSError, ValueError, KeyError):
        ticks = {}
    print(check(look, ticks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
