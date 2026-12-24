"""Undoes what a wrong contract roll stored: the trades and 1-minute bars of a future charted from the wrong contract
between a roll that should not have happened and the roll back. They are deleted, and the gap fill asks NinjaTrader for
that time again (from the contract its roll dates give for it), as for any hole.

Dec 3 2026: add-on 23's roll by volume moved ES, RTY, GC and BTC a contract on at the 17:00 open, a week before their
volumes crossed; ES's chart stepped up by the spread for the hour until it was set back, and its overnight high was the
March contract's.

First set each future back to the right contract (Connections > Instruments > Edit > Contract), so the roll back is
recorded: the stretch ends there. Then stop the server, so nothing writes while it runs. Docker, from the Tatanka
Charts folder:
    docker compose stop chart
    docker compose run --rm chart python -m chartsrv.fix_roll ES RTY GC                          # finds the jumps
    docker compose run --rm chart python -m chartsrv.fix_roll ES RTY GC --from "2026-12-03 17:00"  # what would go
    docker compose run --rm chart python -m chartsrv.fix_roll ES RTY GC --from "2026-12-03 17:00" --yes
    docker compose up -d
Without Docker, from its server folder: python -m chartsrv.fix_roll ...

Without --from it changes nothing: it lists each future's contract now, its last roll (the roll back) and the jumps
at its session opens of the last days, where a wrong roll shows as one the size of the spread. --from is when the
wrong roll came, in CT (a roll lands in the 16:00-17:00 break: the session open after it). The stretch ends at the
last roll recorded for each future (the roll back), or at --to. --yes backs the database up next to it first.

The time asked again must be within the gap fill's reach (HOLE_DAYS): a stretch that starts earlier is refused."""
import argparse
import json
import shutil
import sqlite3
import time
from datetime import datetime
from pathlib import Path

from .amt_runner import ct, epoch_ms
from .config import load_settings
from .fix_catchup import NoRoom, _size, db_size
from .gapfill import ASKED, HOLE_DAYS, ROLLED
from .store import connect

MIN = 60_000
DAY_MS = 86_400_000
BREAK_MS = 30 * MIN   # bars further apart than this: a session open (the daily break, a weekend, a holiday)
REACH_MS = (HOLE_DAYS - 1) * DAY_MS   # a stretch starting before this is refused: the gap fill would not ask it again
SHOW_DAYS = 10


def _setting(db: sqlite3.Connection, key: str, default):
    r = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    try:
        v = json.loads(r[0]) if r else default
    except ValueError:
        return default
    return v if isinstance(v, type(default)) else default


def _set_setting(db: sqlite3.Connection, key: str, value):
    db.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, json.dumps(value)))


def when(text: str) -> int:
    """'2026-12-03 17:00' (CT) as epoch ms."""
    try:
        return epoch_ms(datetime.strptime(text.strip(), "%Y-%m-%d %H:%M"))
    except ValueError:
        raise SystemExit(f'not a time: {text!r} (write it as "2026-12-03 17:00", CT)') from None


def _ct(ms) -> str:
    return ct(int(ms)).strftime("%a %Y-%m-%d %H:%M CT") if ms else "-"


def opens(db: sqlite3.Connection, symbol: str, since: int) -> list[tuple[int, float, float]]:
    """(time, the close before, the open) at each session open since `since`: a bar more than BREAK_MS after the one
    before."""
    out, prev = [], None
    for t, o, c in db.execute("SELECT t, o, c FROM bars_1m WHERE symbol=? AND t>=? ORDER BY t", (symbol, since)):
        if prev is not None and t - prev[0] > BREAK_MS:
            out.append((t, prev[1], o))
        prev = (t, c)
    return out


def show(db: sqlite3.Connection, symbols: list[str], now: int, out=print):
    """Each future's contract now, its last roll and the jumps at its session opens of the last SHOW_DAYS."""
    contracts, rolled = _setting(db, "contracts", {}), _setting(db, ROLLED, {})
    for sym in symbols:
        out(f"{sym}: on {contracts.get(sym, '?')}, last roll {_ct(rolled.get(sym))}")
        got = opens(db, sym, now - SHOW_DAYS * DAY_MS)
        if not got:
            out("    no session open stored in the last days")
            continue
        typical = sorted(abs(o - c) for _, c, o in got)[len(got) // 2] or 0
        for t, c, o in got:
            jump = o - c
            mark = "   <- far over the usual" if typical and abs(jump) > 8 * typical and abs(jump) > 0 else ""
            out(f"    {_ct(t)}  close before {c:,.2f}  open {o:,.2f}  jump {jump:+,.2f}{mark}")


def stretch(db: sqlite3.Connection, symbol: str, start: int, end: int | None, now: int) -> dict:
    """What would go for `symbol` from `start`: to `end`, else its last roll recorded. Raises SystemExit when it can't."""
    rolled = _setting(db, ROLLED, {})
    stop = end if end is not None else rolled.get(symbol)
    if not stop or int(stop) <= start:
        raise SystemExit(f"{symbol}: no roll recorded after {_ct(start)}. Set it back to the right contract first "
                         "(Connections > Instruments > Edit > Contract), or give --to.")
    stop = int(stop)
    if stop > now:
        raise SystemExit(f"{symbol}: --to {_ct(stop)} is in the future.")
    if start < now - REACH_MS:
        raise SystemExit(f"{symbol}: {_ct(start)} is over {HOLE_DAYS - 1} days ago: the gap fill would not ask that "
                         "time again, so nothing is deleted.")
    first, last = start // MIN * MIN, (stop - 1) // MIN * MIN
    ticks = db.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM ticks WHERE symbol=? AND ts>=? AND ts<?",
                       (symbol, first, last + MIN)).fetchone()
    bars = db.execute("SELECT COUNT(*), MIN(l), MAX(h) FROM bars_1m WHERE symbol=? AND t>=? AND t<=?",
                      (symbol, first, last)).fetchone()
    before = db.execute("SELECT t, c FROM bars_1m WHERE symbol=? AND t<? ORDER BY t DESC LIMIT 1",
                        (symbol, first)).fetchone()
    after = db.execute("SELECT t, o FROM bars_1m WHERE symbol=? AND t>? ORDER BY t LIMIT 1", (symbol, last)).fetchone()
    return {"symbol": symbol, "start": start, "stop": stop, "first": first, "last": last, "ticks": ticks[0],
            "contracts": ticks[1], "low": bars[1], "high": bars[2], "bars": bars[0], "before": before, "after": after}


def describe(p: dict, out=print):
    out(f"{p['symbol']}: {_ct(p['start'])} to {_ct(p['stop'])}: {p['bars']:,} minutes, {p['ticks']:,} trades "
        f"({p['contracts']:,} contracts)" + (f", {p['low']:,.2f} to {p['high']:,.2f}" if p["bars"] else ""))
    if p["before"]:
        out(f"    last close before: {p['before'][1]:,.2f} at {_ct(p['before'][0])}")
    if p["after"]:
        out(f"    first open after:  {p['after'][1]:,.2f} at {_ct(p['after'][0])}")


def fix(path: Path, symbols: list[str], start: int, end: int | None, yes: bool, out=print,
        now: int | None = None) -> Path | None:
    now = int(time.time() * 1000) if now is None else now
    db = connect(path)
    try:
        plan = [stretch(db, sym, start, end, now) for sym in symbols]
        for p in plan:
            describe(p, out)
        if not any(p["bars"] or p["ticks"] for p in plan):
            out("Nothing stored there.")
            return None
        if not yes:
            out("Nothing changed. Run again with --yes to back up the database and delete these, then start the server: "
                "it asks NinjaTrader for that time again.")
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
        for p in plan:
            sym = p["symbol"]
            n_ticks = db.execute("SELECT COUNT(*) FROM ticks WHERE symbol=?", (sym,)).fetchone()[0]
            n_bars = db.execute("SELECT COUNT(*) FROM bars_1m WHERE symbol=?", (sym,)).fetchone()[0]
            with db:
                # whole minutes, the one the roll back came in too: the hole is asked again from NinjaTrader's history
                # in full, never a minute of both contracts
                db.execute("DELETE FROM ticks WHERE symbol=? AND ts>=? AND ts<?", (sym, p["first"], p["last"] + MIN))
                db.execute("DELETE FROM bars_1m WHERE symbol=? AND t>=? AND t<=?", (sym, p["first"], p["last"]))
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='vp_cache'").fetchone():
                    db.execute("DELETE FROM vp_cache WHERE key LIKE ? OR key LIKE ?", (f"svp2|{sym}|%", f"amtpd%|{sym}|%"))   # session profiles, AMT prior days: built again
                # the gap fill looks for holes since the last roll: from the last bar before the stretch, so this one is
                # found (its first bar after has one before it), and not one it already asked for
                rolled = _setting(db, ROLLED, {})
                rolled[sym] = p["before"][0] if p["before"] else p["start"] - 1
                _set_setting(db, ROLLED, rolled)
                asked = _setting(db, ASKED, {})
                if sym in asked:
                    asked[sym] = [x for x in asked[sym] if not (x[0] < p["stop"] and x[1] > p["start"])]
                    _set_setting(db, ASKED, {s: v for s, v in asked.items() if v})
            after_ticks = db.execute("SELECT COUNT(*) FROM ticks WHERE symbol=?", (sym,)).fetchone()[0]
            after_bars = db.execute("SELECT COUNT(*) FROM bars_1m WHERE symbol=?", (sym,)).fetchone()[0]
            out(f"{sym}: trades {n_ticks:,} -> {after_ticks:,}, 1-minute bars {n_bars:,} -> {after_bars:,}")
        return backup
    finally:
        db.close()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("symbols", nargs="+", help="the futures (ES RTY GC)")
    ap.add_argument("--from", dest="start", help='when the wrong roll came, CT: "2026-12-03 17:00"')
    ap.add_argument("--to", dest="end", help="where the stretch ends, CT (default: each one's last roll, the roll back)")
    ap.add_argument("--yes", action="store_true", help="back up the database, then delete the stretch")
    ap.add_argument("--db", type=Path, default=None)
    a = ap.parse_args(argv)
    path = a.db or load_settings().db_path
    if not path.exists():
        raise SystemExit(f"no database at {path}")
    symbols = [s.upper() for s in a.symbols]
    if not a.start:
        if a.end or a.yes:
            raise SystemExit("--from is needed: when the wrong roll came (run without it to see the jumps).")
        db = connect(path, readonly=True)
        try:
            show(db, symbols, int(time.time() * 1000))
        finally:
            db.close()
        print('Then: --from "YYYY-MM-DD HH:MM" (CT), the open where the wrong contract began.')
        return 0
    try:
        done = fix(path, symbols, when(a.start), when(a.end) if a.end else None, a.yes)
    except NoRoom as e:
        print(e)
        return 1
    if done:
        print(f"Now start the server (docker compose up -d): once NinjaTrader's add-on connects it asks for that time "
              f"again. The backup is {done}; when the charts look right it can go (docker compose run --rm chart rm {done}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
