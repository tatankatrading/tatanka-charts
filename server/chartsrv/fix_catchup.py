"""Finds the trades a NinjaTrader started mid-session stored twice (add-on 22 and older, a server before 23, or the
copies the live check left of a marked catch-up, tagged) and keeps one of each, then rebuilds the 1-minute bars of
every minute either copy was in.

NinjaTrader started mid-session sends its last trades again as a one-time catch-up of live ones, stamped by the add-on
as it sent them (all within a second or two of its start); the gap fill's history then brought the same trades at the
exchange's time (Nov 16 2026: ES sent 13,527 contracts where NinjaTrader counted 5,010). Add-on 23 with a server of 23
keeps those once as they come (and add-on 25 a catch-up it queued while the server was away); this mends the ones
stored before.

Stop the server first, so nothing writes while it runs. Docker, from the charting folder:
    docker compose stop chart
    docker compose run --rm chart python -m chartsrv.fix_catchup          # shows what it finds, changes nothing
    docker compose run --rm chart python -m chartsrv.fix_catchup --yes    # backs up, then fixes
    docker compose up -d
Without Docker, from charting/server: python -m chartsrv.fix_catchup [--yes] [--days N]

update.cmd (and update.sh) look by themselves on each update (--update): the days since the last look (kept
in chart.db.looked next to it; the first time, the last UPDATE_DAYS). What it finds is listed and the update asks before fixing it (--update
--yes, the same days) or not (--decline). Either answer, or nothing found, moves the last look to now.

Catch-up rows first (server 26 stores each trade of a catch-up's marked line as one: store.py's catchup_rows): a
tagged row goes where an untagged row of its price and size is stored at its mark's very millisecond (a gap fill's
history, at NinjaTrader's own time as the mark: as written, with no side, after the catch-up's connection began and
before that connection's first live trade, catchup_spans' cut; or kept for another catch-up's copy at its mark), one
for one per catch-up, a row kept for one of its copies standing for no other on any later look (tag_pairs): no run, no
TRIM, never an untagged row. A tagged row with no such row stays (a history that missed it, failed, came as 1-minute
bars or stopped before it at the first live trade; a copy of a row stored live before the gap, at the PC's time: kept
once only by the live check's runs, here left twice even where those rows have no side and the rule before would take
some); one whose history missed its trade but holds another of that print and millisecond, which the catch-up did not
send, goes. A burst that has or had tagged rows (catchup_spans: kept once they are gone) is settled by its tags
alone, on every look (its untagged lines, add-on 25's sent before the V line came, stay twice, where the rule before
might take some: nothing tells them from its real trades); a burst with none, by the rule before, below, exactly, but never with a tagged earlier row or a row the tags
pair in the same look.

How it tells (untagged data): a gap fill's history is written after the live trades that follow it, so where it ends
the stored trades (in time order) step back to a row stored earlier: that row is the first live trade after the add-on
connected.
The catch-up is the live trades sent right after it, in one burst (none more than BURST_GAP_MS after the one before,
within EARLY_MS): those are compared with the history's trades before it (its rows with no aggressor side), print by
print (price and size), by the server's rule without marks (gapfill.later_copies): only runs of COPY_RUN or more alike
one for one, in either order, with COPY_KINDS or more different prints, pair up, as they always did, and fewer since
server 25, never more: never a run's outermost TRIM pairs at either end, nor across a pause of over TIGHT_MS between
the burst's lines, nor near where two runs line up the trades differently (there a run can have reached real trades
whose prints happen to match: a busy market's next trades, milliseconds after the catch-up's; a real trade among
them; a copy missing). Every pair the rule before found is kept out of the next catch-ups' looks, fixed or not, as
before, so over any number of NinjaTrader starts each pair fixed is one the rule before fixed too. A run that reaches
more than TRIM real trades whose prints match (one order sweeping one-lots right after the catch-up, in a thin market)
still takes those past the TRIM, as before. Of each pair the history's copy stays (at the exchange's time, with the
live one's aggressor side) and the live one goes. The first live trade itself is never one: the history stops before
its second. Where it can't tell, it leaves a trade twice rather than take one out that was stored once (but for the
rare cases below).

Left as they are: a catch-up whose history came as 1-minute bars (no trades to compare with); one whose history was
written before the live trades and that came with no aggressor side (NinjaTrader had no bid or ask yet), where the
two can't be told apart; a catch-up of trades stored live before the gap (the server restarted while NinjaTrader ran
on: no history holds them; compared only where those rows came with no side); and the outermost TRIM copies of each
run. And, rarely, as before (fewer now), a real trade inside such a run whose print equals the copy it lines up with
goes: one sent among the catch-up's lines, or where the history misses a copy, in a market printing the same thing
again and again (no mark in the database tells those apart)."""
import argparse
import json
import shutil
import sqlite3
import time
from pathlib import Path

from .amt_runner import ct
from .config import load_settings
from .gapfill import COPY_KINDS, COPY_RUN, EARLY_MAX, EARLY_MS, copies, keep_once, later_copies
from .store import UPSERT_BAR, connect, has_catchup

MIN = 60_000
BACK_MS = 4 * 86_400_000   # the history's trades compared: from this far before the first live trade (a weekend)...
HIST_MAX = 50_000          # ...the last this many of them
BURST_GAP_MS = 250         # the catch-up: live trades sent one right after another, none more than this apart
NOTE = ".looked"           # the last look, a file next to the database: {"at": ms, "result": "none" | "fixed" | "declined", "file"}
CHECKED = "fix_catchup_checked"   # the setting it was kept in before
UPDATE_DAYS = 90
FOUND = 3                  # --update's exit code when it found some (update.cmd asks then)
OVERLAP_MS = 3_600_000     # a look is remembered this much earlier than it ran: a NinjaTrader started just before or
                           # during it (its gap fill's history written after) is looked at again by the next one


class NoRoom(Exception):
    """Not enough free disk for the backup: nothing changed."""


def starts(db: sqlite3.Connection, symbol: str, since: int) -> list[tuple[int, int]]:
    """(ts, rowid) of each stored trade where, in time order, a gap fill's history (trades with no aggressor side) ends
    and live ones start: the trade before it was stored after it, or it has a side after COPY_RUN or more without
    (a history written whole before the live trades were, in chunks as it came)."""
    out, prev_id, flat = [], None, 0   # flat: trades in a row with no side, up to this one
    for rowid, ts, side in db.execute("SELECT rowid, ts, side FROM ticks WHERE symbol=? AND ts>=? ORDER BY ts, rowid",
                                      (symbol, since)):
        if flat and (rowid < prev_id or side != 0 and flat >= COPY_RUN):
            out.append((ts, rowid))
        flat = flat + 1 if side == 0 else 0
        prev_id = rowid
    return out


def pairs_at(db: sqlite3.Connection, symbol: str, start: int, start_id: int,
             taken: set[int], tags=(), spans=None) -> tuple[list[tuple], list[tuple]]:
    """The history's copies of the catch-up sent after the live trade at `start` (its burst, within EARLY_MS; that
    trade itself never: the history stops before its second): (history row, live row) each, rows as (rowid, ts,
    price, size, side). The history's rows are the unsided ones before it. Two lists: the pairs to fix
    (gapfill.later_copies, its rule without marks: copies(), as fix_catchup always took them, cut and trimmed; where
    there are catch-up rows, `tags`, or were, `spans` (spans()'s), only untagged()'s), and every pair copies() finds
    (the rule before server 25), each of those taken for the next catch-ups' look, whatever the tags."""
    live, prev, burst = [], start, []
    for r in db.execute("SELECT rowid, ts, price, size, side FROM ticks WHERE symbol=? AND ts>=? AND ts<? AND rowid>? "
                        "ORDER BY rowid LIMIT ?", (symbol, start, start + EARLY_MS, start_id, EARLY_MAX)):
        if r[1] - prev > BURST_GAP_MS:   # the burst is over: what comes after is NinjaTrader's new trades
            break
        prev = max(prev, r[1])
        burst.append(r[0])
        if r[0] not in taken:
            live.append(tuple(r))
    if len(live) < COPY_RUN:
        return [], []
    hist = list(db.execute("SELECT rowid, ts, price, size, side FROM ticks WHERE symbol=? AND ts>=? AND ts<? AND side=0 "
                           "ORDER BY ts DESC, rowid DESC LIMIT ?", (symbol, start - BACK_MS, start, HIST_MAX)))[::-1]
    hist = [tuple(r) for r in hist if r[0] not in taken]
    every = copies([r[2:4] for r in hist], [r[2:4] for r in live], COPY_RUN, COPY_KINDS)
    got = [(hist[i], live[j]) for i, j in later_copies(hist, live)]
    # a catch-up's tags were stored in this burst: its span reaches into it, or starts within its EARLY_MS (the burst
    # cut short where its tagged rows were taken out: its unmarked lines, newest first, came before them)
    had = any(lo <= prev and hi >= start or start <= lo < start + EARLY_MS for lo, hi, _ in (spans or {}).values())
    return untagged(got, burst, tags, had), [(hist[i], live[j]) for i, j in every]


def untagged(pairs: list, burst: list[int], tags, had: bool = False) -> list:
    """Of the rule without marks' pairs, those it may still take where catch-up rows (`tags`, rowids; server 26) are:
    none of a burst that holds any or held some (`had`: a catch-up's span, spans(), reaches into it; its tagged rows
    taken out since, by the live check or an earlier look), as its tagged rows are settled by their tags alone
    (tag_pairs) and its untagged ones are real trades, or add-on 25's lines that went before the server's V line, which
    nothing tells from real ones: those stay twice, on every look. And none whose earlier row is tagged (a copy
    itself). A burst with none, and no tagged row before it: its pairs, as before."""
    if had or any(k in tags for k in burst):
        return []
    return [(h, lt) for h, lt in pairs if h[0] not in tags] if tags else pairs


def spans(db: sqlite3.Connection, symbol: str) -> dict[int, tuple]:
    """Each catch-up of `symbol` that had tags (store.py's catchup_spans, kept when its trades go): its `since` ->
    (first and last time its tagged trades were stored at, its connection's first live stamp or None)."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='catchup_spans'").fetchone():
        return {}
    return {r[0]: tuple(r[1:]) for r in db.execute("SELECT since, lo, hi, cut FROM catchup_spans WHERE symbol=?",
                                                    (symbol,))}


def tagged(db: sqlite3.Connection, symbol: str, since: int) -> dict[int, tuple]:
    """The catch-up rows of `symbol` (store.py's catchup_rows) stored from `since`, each only while its row is the one it
    tagged (the same symbol, time, price and size: else no tag at all): rowid -> (rowid, ts, price, size, side, its
    mark, its catch-up)."""
    if not has_catchup(db):
        return {}
    return {r[0]: tuple(r) for r in db.execute(
        "SELECT t.rowid, t.ts, t.price, t.size, t.side, c.at, c.since FROM catchup_rows c JOIN ticks t ON t.rowid=c.tick "
        "WHERE c.symbol=? AND c.ts>=? AND t.symbol=c.symbol AND t.ts=c.ts AND t.price=c.price AND t.size=c.size",
        (symbol, since))}


def tag_pairs(db: sqlite3.Connection, symbol: str, tags: dict[int, tuple], kept: dict | None = None,
              spans: dict | None = None, every=None) -> list[dict]:
    """Each catch-up's tagged rows (`tags`: tagged()'s) with the trades they copy, as find()'s events: a tagged row and
    an untagged row of its price and size at its mark's very millisecond (a gap fill's history: NinjaTrader's own time,
    which the mark is), one for one. Per catch-up each untagged row stands for one copy at most, none if one of that
    catch-up's was kept for it before (catchup_kept; `kept` adds this look's, by rowid: {catch-up: mark}). The untagged
    row is a history's as written: no side, stored after the catch-up's connection began, and stamped before that
    connection's first live trade (`spans`' cut; else its first tagged row's time), where the gap's history stops (a
    live trade of that connection, at the PC's clock, can sit at a mark's millisecond when that clock is behind
    NinjaTrader's); or one kept for another catch-up's copy at its mark (a history's, given that copy's side), before
    then too. An untagged row is never taken out here; a tagged row with no such row stays (a history that missed it,
    failed, or came as 1-minute bars; its trade after the stored history's end; the rows stored live before the gap, at
    the PC's time: the live check's runs keep those once). `every`: the rowids of all catch-up rows that may sit at
    those marks (tagged()'s, from further back), none of them an earlier copy; `tags`' own if not given."""
    kept = {} if kept is None else kept
    spans = {} if spans is None else spans
    every = tags if every is None else every
    groups: dict[int, list] = {}
    for r in tags.values():
        groups.setdefault(r[6], []).append(r)
    events = []
    for g in sorted(groups):
        rows = sorted(groups[g], key=lambda r: (r[5], r[0]))
        lo, hi = rows[0][5], rows[-1][5]
        marks = {r[5] for r in rows}
        sp = spans.get(g)   # the history stops at the connection's first live stamp (its tagged rows came after it)
        limit = min([r[1] for r in rows] + ([sp[0]] if sp else []) + ([sp[2]] if sp and sp[2] is not None else []))
        pool: dict[tuple, list] = {}
        for c in db.execute("SELECT rowid, ts, price, size, side FROM ticks WHERE symbol=? AND ts>=? AND ts<=?",
                            (symbol, lo, hi)):
            if c[1] not in marks or c[1] >= limit or c[0] in every:
                continue
            was = {s_: at for s_, at in db.execute("SELECT since, at FROM catchup_kept WHERE tick=?", (c[0],))}
            was.update(kept.get(c[0], {}))
            if g in was or not (c[4] == 0 and c[0] > g or c[1] in was.values()):
                continue
            pool.setdefault((c[1], c[2], c[3]), []).append(tuple(c))
        for cands in pool.values():   # the history's as written first, then one kept for another catch-up
            cands.sort(key=lambda c: (c[4] != 0, c[0]))
        pairs = []
        for r in rows:
            cands = pool.get((r[5], r[2], r[3]))
            if cands:
                e = cands.pop(0)
                pairs.append((e, r[:5]))
                kept.setdefault(e[0], {})[g] = r[5]
        if pairs:
            events.append({"at": rows[0][1], "pairs": pairs})
    return events


def rebuild_minutes(db: sqlite3.Connection, symbol: str, minutes: set[int]) -> tuple[int, int]:
    """These minutes' 1-minute bars again from their stored trades; one left with no trade goes. (rebuilt, removed)"""
    rows, gone = [], []
    for k in sorted(minutes):
        b = None
        for price, size, side in db.execute("SELECT price, size, side FROM ticks WHERE symbol=? AND ts>=? AND ts<? "
                                            "ORDER BY ts, rowid", (symbol, k, k + MIN)):
            if b is None:
                b = [price, price, price, price, 0, 0, 0, 0]
            b[1], b[2], b[3] = max(b[1], price), min(b[2], price), price
            b[4] += size
            b[5] += size if side > 0 else 0
            b[6] += size if side < 0 else 0
            b[7] += 1
        if b is None:
            gone.append((symbol, k))
        else:
            rows.append((symbol, k, *b))
    db.executemany(UPSERT_BAR, rows)
    db.executemany("DELETE FROM bars_1m WHERE symbol=? AND t=?", gone)
    return len(rows), len(gone)


def find(db: sqlite3.Connection, symbol: str, since: int) -> list[dict]:
    """Each catch-up stored twice: its first live trade's (or tagged row's) time and the pairs found. Catch-up rows
    (server 26) by their tags (tag_pairs); the rest by the rule before (pairs_at), never with a row the tags pair."""
    tags = tagged(db, symbol, since - BACK_MS)   # (those a burst's history reaches back to too)
    had = spans(db, symbol)
    events = tag_pairs(db, symbol, {k: r for k, r in tags.items() if r[1] >= since}, spans=had, every=tags)
    used = {r[0] for e in events for p in e["pairs"] for r in p}
    taken: set[int] = set()
    for ts, rowid in starts(db, symbol, since):
        got, every = pairs_at(db, symbol, ts, rowid, taken, tags, had)
        # taken: every pair the rule before found, fixed or not, as it was: each catch-up after is then compared with
        # the same rows as before, so each pair fixed is one that rule fixed too, over any number of NinjaTrader starts
        taken.update(r[0] for p in every for r in p)
        got = [(h, lt) for h, lt in got if h[0] not in used and lt[0] not in used]
        if got:
            events.append({"at": ts, "pairs": got})
    return sorted(events, key=lambda e: e["at"])


def scan(db: sqlite3.Connection, since: int, out=print) -> tuple[dict, bool]:
    """Each symbol's catch-ups stored twice from `since`, each said; and whether there were trades at all."""
    symbols = [r[0] for r in db.execute("SELECT DISTINCT symbol FROM ticks WHERE ts>=? ORDER BY symbol", (since,))]
    plan = {}
    for sym in symbols:
        events = find(db, sym, since)
        if not events:
            continue
        plan[sym] = events
        for e in events:
            n, vol = len(e["pairs"]), sum(lt[3] for _, lt in e["pairs"])
            out(f"{sym} {ct(e['at']):%a %m-%d %H:%M:%S} CT: trades stored twice (a NinjaTrader catch-up), "
                f"{n:,} trades, {vol:,} contracts")
    return plan, bool(symbols)


def db_size(path: Path) -> int:
    return path.stat().st_size + sum(p.stat().st_size for p in path.parent.glob(path.name + "-wal"))


def _size(n: int) -> str:
    return f"{n / 1e9:,.1f} GB" if n >= 1e9 else f"{n / 1e6:,.0f} MB"


def note_path(path: Path) -> Path:
    return Path(path).with_name(Path(path).name + NOTE)


def remember(path: Path, result: str, now: int | None = None):
    """That this database was looked at (none found, fixed, or the fix declined), as of OVERLAP_MS before now: the next
    update looks from there. In a file next to the database, not in it: the running server takes any write of another
    program for an import, and restarts (app.watch_db). With the database file's number, so one put in its place since
    (another PC's, a backup) is not taken for looked at."""
    note = note_path(path)
    tmp = note.with_name(note.name + ".tmp")
    tmp.write_text(json.dumps({"at": (int(time.time() * 1000) if now is None else now) - OVERLAP_MS, "result": result,
                               "file": Path(path).stat().st_ino}), encoding="utf-8")
    tmp.replace(note)


def checked(path: Path) -> dict | None:
    """The last look: the file's, else the setting's (where it was kept before the file)."""
    try:
        got = json.loads(note_path(path).read_text(encoding="utf-8"))
        if isinstance(got, dict) and got.get("file") == Path(path).stat().st_ino:
            return got
    except (OSError, ValueError):   # none yet, or not readable: the setting's, or the first look again
        pass
    db = connect(path)
    try:
        r = db.execute("SELECT value FROM settings WHERE key=?", (CHECKED,)).fetchone()
        return json.loads(r[0]) if r else None
    except sqlite3.OperationalError:   # no settings table: a database the server never opened
        return None
    finally:
        db.close()


def update_since(path: Path, now: int | None = None) -> tuple[int, bool]:
    """Where update.cmd's look starts: the last look (and True), or the last UPDATE_DAYS the first time."""
    prev = checked(path)
    if prev and isinstance(prev.get("at"), int):
        return prev["at"], True
    return (int(time.time() * 1000) if now is None else now) - UPDATE_DAYS * 86_400_000, False


def update(path: Path, out=print, now: int | None = None) -> int:
    """update.cmd's look, the days since its last one: 0 nothing to ask (none found: the last look moves to now; said
    only the first time), FOUND when some are found (listed, with the backup's size; nothing changed or remembered)."""
    since, before = update_since(path, now)
    if not before:
        out(f"     Looking for trades a NinjaTrader started mid-session stored twice (the last {UPDATE_DAYS} days; "
            "this can take a minute)...")
    db = connect(path)
    try:
        plan, _ = scan(db, since, out=lambda s: out("     " + s))
    finally:
        db.close()
    if not plan:
        remember(path, "none", now)
        if not before:
            out("     None found.")
        return 0
    out(f"     Fixing keeps one of each and backs up your database first ({_size(db_size(path))}, so that much free "
        "disk is needed).")
    return FOUND


def fix(path: Path, yes: bool, days: int, out=print, now: int | None = None, since: int | None = None) -> Path | None:
    db = connect(path)
    try:
        if since is None:
            since = (int(time.time() * 1000) if now is None else now) - days * 86_400_000
        plan, any_trades = scan(db, since, out)
        if not plan:
            out("No catch-up stored twice found." if any_trades else "No trades in that stretch.")
            return None
        if not yes:
            out("Nothing changed. Run again with --yes to back up the database and remove the second copies.")
            return None
        size = db_size(path)
        free = shutil.disk_usage(path.parent).free
        if free < size * 1.1 + 100_000_000:
            raise NoRoom(f"Not enough free disk for the backup: {_size(free)} free, the database is {_size(size)}. "
                         "Nothing changed.")
        backup = path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
        dst = sqlite3.connect(backup)
        try:
            with dst:
                db.backup(dst)
        except sqlite3.Error:   # (the disk filled meanwhile): no half a backup left behind, nothing changed
            dst.close()
            for f in (backup, backup.with_name(backup.name + "-journal")):
                f.unlink(missing_ok=True)
            raise
        dst.close()
        out(f"backup: {backup} ({backup.stat().st_size:,} bytes)")
        for sym, events in plan.items():
            before = db.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM ticks WHERE symbol=?", (sym,)).fetchone()
            pairs = [p for e in events for p in e["pairs"]]
            with db:   # the live copy goes; the earlier stays, given its side if it had none
                done, minutes = keep_once(db, pairs, commit=False)
                minutes |= {e[1] // MIN * MIN for e, _ in done}
                built, gone = rebuild_minutes(db, sym, minutes)
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vp_cache'").fetchone():
                    db.execute("DELETE FROM vp_cache WHERE key LIKE ? OR key LIKE ?", (f"svp2|{sym}|%", f"amtpd%|{sym}|%"))   # session profiles, AMT prior days: built again
            after = db.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM ticks WHERE symbol=?", (sym,)).fetchone()
            out(f"{sym}: trades {before[0]:,} -> {after[0]:,}, contracts {before[1]:,} -> {after[1]:,}; "
                f"{built:,} minutes rebuilt, {gone:,} left empty and removed")
        return backup
    finally:
        db.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--yes", action="store_true", help="back up the database, then remove the second copies")
    ap.add_argument("--days", type=int, default=30, help="how far back to look (default 30)")
    ap.add_argument("--db", type=Path, default=None)
    ap.add_argument("--update", action="store_true", help=f"update.cmd's look since its last one (exit {FOUND}: some "
                                                         "found); with --yes, fixes those days")
    ap.add_argument("--decline", action="store_true", help="remember that the fix was declined (update.cmd)")
    a = ap.parse_args(argv)
    path = a.db or load_settings().db_path
    if not path.exists():
        if a.update:   # a new install: nothing stored yet
            return 0
        raise SystemExit(f"no database at {path}")
    if a.update and not a.yes:
        return update(path)
    if a.decline:
        since, _ = update_since(path)
        remember(path, "declined")
        days = max(1, -(-(int(time.time() * 1000) - since) // 86_400_000))
        print("     Not fixed. To fix them later, from the Tatanka Charts folder:")
        print(f"     docker compose stop chart, then docker compose run --rm chart python -m chartsrv.fix_catchup --yes "
              f"--days {days}, then docker compose up -d")
        print("     (docs/CONNECTIONS.md, \"Each trade once\")")
        return 0
    try:
        done = fix(path, a.yes, max(1, a.days), since=update_since(path)[0] if a.update else None)
    except NoRoom as e:
        print(e)
        return 1
    except sqlite3.Error as e:   # (each symbol is fixed in a transaction of its own: those done stay done)
        print(f"Not finished: {e}. What was fixed stays fixed; the next update looks again.")
        return 1
    if a.yes:
        remember(path, "fixed" if done else "none")
        if done:
            print(f"The backup is {done}. When the charts look right it can go (Docker: docker compose run --rm "
                  f"chart rm {done}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
