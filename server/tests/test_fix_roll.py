"""chartsrv.fix_roll: the trades and minutes a future was charted from the wrong contract (between a wrong roll and the
roll back) go, and the gap fill then finds that stretch as a hole to ask NinjaTrader for again; everything else stays."""
import sqlite3

import pytest

from chartsrv import fix_roll, sessions
from chartsrv.amt_runner import ct
from chartsrv.gapfill import ASKED, ROLLED
from chartsrv.models import Bar, Tick
from test_review_fixes import build_market

MIN = 60_000
DAY = 86_400_000


def minutes(sym, a, b, price):
    """A trade 10 s into each minute of [a, b) and its bar."""
    ts = list(range(a, b, MIN))
    return ([Tick(sym, t + 10_000, price, 1, 1) for t in ts],
            [(sym, Bar(t=t, o=price, h=price + 0.25, l=price - 0.25, c=price, v=1, n=1)) for t in ts])


def count(db, table, sym, a=None, b=None):
    col = "ts" if table == "ticks" else "t"
    if a is None:
        return db.execute(f"SELECT COUNT(*) FROM {table} WHERE symbol=?", (sym,)).fetchone()[0]
    return db.execute(f"SELECT COUNT(*) FROM {table} WHERE symbol=? AND {col}>=? AND {col}<?", (sym, a, b)).fetchone()[0]


@pytest.fixture
def stored(tmp_path, monkeypatch, in_session):
    """ES: five earlier session opens with the usual small jump; then last night's open on the next contract (+70) for
    55.5 minutes until the roll back (the ROLLED setting), the right contract after it. NQ: untouched."""
    now = in_session
    m, _ = build_market(tmp_path, monkeypatch)
    monkeypatch.setattr(m, "history_changed", lambda s: None)
    opened = sessions.session_start(now)
    back = opened + 55 * MIN + 30_000   # the roll back, half a minute into 17:55
    ticks, bars = [], []
    for k in range(5, 0, -1):   # earlier days: the last hour before the close, then 3 minutes after the open
        o = opened - k * DAY
        for got in (minutes("ES", o - 120 * MIN, o - 60 * MIN, 7400.0), minutes("ES", o, o + 3 * MIN, 7400.25)):
            ticks += got[0]
            bars += got[1]
    for a, b, p in ((opened - 120 * MIN, opened - 60 * MIN, 7400.0), (opened, opened + 56 * MIN, 7470.0),
                    (opened + 56 * MIN, now // MIN * MIN, 7405.0)):
        got = minutes("ES", a, b, p)
        ticks += got[0]
        bars += got[1]
    ticks += [Tick("ES", back - 1000, 7470.0, 2, 1), Tick("ES", back + 5000, 7405.0, 3, -1)]   # the roll back's minute
    nq = minutes("NQ", opened - 60 * MIN, now // MIN * MIN, 27000.0)
    m.store.write(ticks + nq[0], bars + nq[1])
    m.store.set_setting("contracts", {"ES": "ES 12-26", "NQ": "NQ 12-26"})
    m.store.set_setting(ROLLED, {"ES": back, "NQ": opened - 80 * DAY})
    m.store.set_setting(ASKED, {"ES": [[opened + 10 * MIN, opened + 20 * MIN], [opened - 3 * DAY, opened - 3 * DAY + 600_000]],
                                "NQ": [[opened + 10 * MIN, opened + 20 * MIN]]})
    db = m.store.db
    db.execute("CREATE TABLE IF NOT EXISTS vp_cache (key TEXT PRIMARY KEY, data TEXT NOT NULL) WITHOUT ROWID")
    with db:
        db.executemany("INSERT OR REPLACE INTO vp_cache VALUES (?, ?)",
                       [("svp2|ES|1", "{}"), ("amtpd|ES|2", "{}"), ("amtpdv|ES|3", "{}"), ("svp2|NQ|1", "{}")])
    return {"m": m, "path": tmp_path / "chart.db", "now": now, "opened": opened, "back": back}


def test_a_dry_run_says_what_would_go_and_changes_nothing(stored):
    m, path, now, opened = stored["m"], stored["path"], stored["now"], stored["opened"]
    before = (count(m.store.db, "ticks", "ES"), count(m.store.db, "bars_1m", "ES"))
    lines = []
    assert fix_roll.fix(path, ["ES"], opened, None, yes=False, out=lines.append, now=now) is None
    text = "\n".join(lines)
    assert "56 minutes, 58 trades" in text and "7,469.75 to 7,470.25" in text and "Nothing changed" in text
    assert "last close before: 7,400.00" in text and "first open after:  7,405.00" in text
    assert (count(m.store.db, "ticks", "ES"), count(m.store.db, "bars_1m", "ES")) == before
    assert m.store.get_setting(ROLLED)["ES"] == stored["back"]


def test_the_wrong_contracts_minutes_go_and_the_gap_fill_asks_for_them_again(stored):
    m, path, now, opened, back = stored["m"], stored["path"], stored["now"], stored["opened"], stored["back"]
    db = m.store.db
    es_ticks, es_bars, nq = count(db, "ticks", "ES"), count(db, "bars_1m", "ES"), count(db, "ticks", "NQ")
    assert m.gapfill.holes("ES", now) == []   # the roll back is the last roll: nothing before it is looked at
    lines = []
    backup = fix_roll.fix(path, ["ES"], opened, None, yes=True, out=lines.append, now=now)
    assert backup is not None and backup.exists()
    assert count(sqlite3.connect(backup), "ticks", "ES") == es_ticks   # the backup holds what was there
    # the stretch, the roll back's whole minute with it, is gone; nothing before or after
    assert count(db, "ticks", "ES", opened, opened + 56 * MIN) == 0
    assert count(db, "bars_1m", "ES", opened, opened + 56 * MIN) == 0
    assert count(db, "ticks", "ES") == es_ticks - 58 and count(db, "bars_1m", "ES") == es_bars - 56
    assert count(db, "bars_1m", "ES", opened - 120 * MIN, opened) == 60 + 0
    assert count(db, "ticks", "NQ") == nq
    assert f"ES: trades {es_ticks:,} -> {es_ticks - 58:,}, 1-minute bars {es_bars:,} -> {es_bars - 56:,}" in lines
    # the last roll is the last minute before it; the hole it asked for inside it is forgotten, an older one kept
    assert m.store.get_setting(ROLLED) == {"ES": opened - 61 * MIN, "NQ": opened - 80 * DAY}
    assert m.store.get_setting(ASKED) == {"ES": [[opened - 3 * DAY, opened - 3 * DAY + 600_000]],
                                          "NQ": [[opened + 10 * MIN, opened + 20 * MIN]]}
    keys = {k for (k,) in db.execute("SELECT key FROM vp_cache")}
    assert keys == {"svp2|NQ|1"}   # ES's session profiles and AMT prior days are built again
    # the gap fill finds it: from the last trade before it to the first minute after (the open market's part of it)
    assert m.gapfill.holes("ES", now) == [(opened - 61 * MIN + 10_000, opened + 56 * MIN)]


def test_a_stretch_with_no_roll_back_or_out_of_the_gap_fills_reach_is_refused(stored):
    path, now, opened, back = stored["path"], stored["now"], stored["opened"], stored["back"]
    with pytest.raises(SystemExit, match="no roll recorded after"):   # not set back yet
        fix_roll.fix(path, ["ES"], back + MIN, None, yes=True, out=lambda s: None, now=now)
    with pytest.raises(SystemExit, match="no roll recorded after"):   # NQ's last roll is long before
        fix_roll.fix(path, ["ES", "NQ"], opened, None, yes=True, out=lambda s: None, now=now)
    with pytest.raises(SystemExit, match="would not ask that time again"):
        fix_roll.fix(path, ["ES"], now - 6 * DAY - MIN, now - 5 * DAY, yes=True, out=lambda s: None, now=now)
    with pytest.raises(SystemExit, match="in the future"):
        fix_roll.fix(path, ["ES"], opened, now + MIN, yes=True, out=lambda s: None, now=now)
    assert not list(path.parent.glob("chart.db.bak-*"))   # refused before any backup or change
    assert count(stored["m"].store.db, "ticks", "ES", opened, opened + 56 * MIN) == 58


def test_to_ends_the_stretch_where_given(stored):
    m, path, now, opened = stored["m"], stored["path"], stored["now"], stored["opened"]
    fix_roll.fix(path, ["ES"], opened, opened + 30 * MIN, yes=True, out=lambda s: None, now=now)
    db = m.store.db
    assert count(db, "bars_1m", "ES", opened, opened + 30 * MIN) == 0
    assert count(db, "bars_1m", "ES", opened + 30 * MIN, opened + 56 * MIN) == 26


def test_the_listing_shows_the_jump_at_the_wrong_open(stored, capsys):
    path, opened = stored["path"], stored["opened"]
    assert fix_roll.main(["es", "--db", str(path)]) == 0
    out = capsys.readouterr().out
    assert "ES: on ES 12-26, last roll " + ct(stored["back"]).strftime("%a %Y-%m-%d %H:%M CT") in out
    flagged = [ln for ln in out.splitlines() if "far over the usual" in ln]
    assert len(flagged) == 1 and ct(opened).strftime("%Y-%m-%d %H:%M") in flagged[0] and "jump +70.00" in flagged[0]
    assert out.count("jump +0.25") == 5


def test_the_command_line(stored, capsys):
    path, opened = stored["path"], stored["opened"]
    start = ct(opened).strftime("%Y-%m-%d %H:%M")
    assert fix_roll.main(["ES", "--from", start, "--db", str(path)]) == 0
    assert "Nothing changed" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="--from is needed"):
        fix_roll.main(["ES", "--yes", "--db", str(path)])
    with pytest.raises(SystemExit, match="not a time"):
        fix_roll.main(["ES", "--from", "12/03 5pm", "--db", str(path)])
    assert fix_roll.main(["ES", "--from", start, "--yes", "--db", str(path)]) == 0
    assert "Now start the server" in capsys.readouterr().out
    assert count(stored["m"].store.db, "bars_1m", "ES", opened, opened + 56 * MIN) == 0
