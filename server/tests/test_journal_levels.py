"""Trades matched with the day's levels (journal_levels.py), on a stored day worked out by hand: Tue 2026-11-17, an average
range of 80 points before it (at the touch 2.4, a reaction 8, on a prior-day level 1.6), Monday's regular hours with a high
6950, low 6900, close 6905, POC 6920, VAH 6935 and VAL 6905.50, and the levels kept at 08:15."""
import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from chartsrv import journal_levels as jl, journal_notes, sessions, vp
from chartsrv.config import Instrument, load_holidays
from chartsrv.models import Bar, Tick
from chartsrv.store import Store, connect

CONFIG = Path(__file__).resolve().parents[2] / "config"
D, MON = date(2026, 11, 17), date(2026, 11, 16)
MIN = 60_000
INST = {"ES": Instrument("ES", "E-mini S&P 500", 0.25, 50.0, rth=("08:30", "15:00")),
        "MES": Instrument("MES", "Micro", 0.25, 5.0, rth=("08:30", "15:00"))}
LEVELS = (6920.5, (6950.5, 6970.0), (6900.0, 6880.0))   # P, R1 R2, S1 S2
CLOSES = [6912, 6910, 6908, 6906, 6904, 6903, 6902, 6901.5, 6901, 6900.5, 6899.5, 6898.75, 6898, 6896, 6894, 6893, 6895, 6897, 6898, 6898.5]


def ct(d: date, hms: str, ms: int = 0) -> int:
    h, m, s = (*map(int, hms.split(":")), 0)[:3]
    return int(datetime(d.year, d.month, d.day, h, m, s, tzinfo=sessions.CT).timestamp() * 1000) + ms


def bar(t, o, h=None, lo=None, c=None, v=10):
    return Bar(t=t, o=o, h=o if h is None else h, l=o if lo is None else lo, c=o if c is None else c, v=v)


def kept(st: Store, day: date, seen: int, levels=LEVELS, sym="ES"):
    p, up, down = levels if levels else (None, (), ())
    rows = ([["PIVOT", p, 0]] if p else []) + [[f"RES{i}", x, -1] for i, x in enumerate(up, 1)] + [[f"SUPP{i}", x, 1] for i, x in enumerate(down, 1)]
    st.db.execute("INSERT INTO levels_kept VALUES (?,?,?,?,?,?)", (sym, day.isoformat(), seen, "link", "x", json.dumps(rows)))
    st.db.commit()


def regular_hours(day: date):
    """390 one-price bars of 100 contracts."""
    prices = [6950, 6900] + [6920] * 200 + [6935] * 95 + [6905] * 93
    return [bar(ct(day, "08:30") + i * MIN, p, v=100) for i, p in enumerate(prices)]


def full_sessions(before: date, n: int, high=6960.0, low=6880.0):
    """n weekdays before a day, each with a bar in its first hour (its whole range) and one in its last."""
    out, d = [], before
    while n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
            out += [bar(sessions.day_open(d) + MIN, 6920, high, low, 6920), bar(ct(d, "15:30"), 6920, 6921, 6919, 6920)]
    return out


def the_day():
    return [bar(ct(D, "09:30") + i * MIN, c, c + .75, c - .75, c) for i, c in enumerate(CLOSES + [6930] * 20)]


@pytest.fixture
def st(tmp_path):
    s = Store(tmp_path / "c.db")
    s.insert_bars_if_missing("ES", full_sessions(D, 14) + regular_hours(MON) + the_day())
    kept(s, D, ct(D, "08:15"))
    yield s
    s.close()


def match(st, side, ts, px, sym="ES", rolls=None, settings=None, inst=INST, **kw):
    db = connect(st.path, readonly=True)
    db.row_factory = sqlite3.Row
    try:
        m = jl.Matcher(db, inst, rolls or {}, {**journal_notes.DEFAULTS, **(settings or {})})
        return m.match({"symbol": sym, "side": side, "entry_ts": ts, "first_price": px, "from_position": False, **kw})
    finally:
        db.close()


def short(r):
    return (r["state"], r["name"], r["dist"], r["pct"], r["from"], r["act"])


# ---- the worked example ------------------------------------------------------------------------------------------------------

EXAMPLE = [("long", "09:37:20", 6901.25, ("touch", "S1", 1.25, 1.5625, "above", "fade"), None),
           ("short", "09:42:05", 6898.50, ("touch", "S1", -1.5, 1.875, "above", "with"), None),
           ("short", "09:48:30", 6898.50, ("touch", "S1", -1.5, 1.875, "below", "fade"), None),          # the retest
           ("long", "09:36:30", 6902.25, ("touch", "S1", 2.25, 2.8125, "above", "fade"), None),          # the edge is 2.40
           ("long", "09:36:30", 6902.50, ("after", "S1", 2.5, 3.125, "above", "fade"), "09:35:00"),
           ("short", "09:36:30", 6902.50, ("away", "S1", 2.5, 3.125, None, None), None),                 # goes toward it
           ("short", "09:45:10", 6893.75, ("after", "S1", -6.25, 7.8125, "above", "with"), "09:42:00"),
           ("long", "09:45:10", 6893.75, ("away", "S1", -6.25, 7.8125, None, None), None),
           ("long", "09:50:30", 6928.50, ("away", "P", 8.0, 10.0, None, None), None),                    # jumped over P, no touch
           ("long", "10:00:00", 6930.00, ("away", "P", 9.5, 11.875, None, None), None)]


@pytest.mark.parametrize("side, at, px, want, touched", EXAMPLE)
def test_example_d(st, side, at, px, want, touched):
    r = match(st, side, ct(D, at), px)
    assert short(r) == want
    assert r["touched"] == (ct(D, touched) if touched else None) and r["band"] == 2.4
    if r["state"] in ("touch", "after"):
        assert r["on"] == [["low", 0.0]] and (r["src"], r["seen"], r["date"], r["bars"]) == ("link", ct(D, "08:15"), "2026-11-17", "ES")
    else:
        assert r["on"] is None


def test_the_levels_are_the_ones_known_at_the_millisecond(st):
    assert match(st, "long", ct(D, "08:14:59", 999), 6901)["why"] == "none"
    assert match(st, "long", ct(D, "08:15:00"), 6901)["why"] == "data"   # known, but no bars there


def test_a_tie_is_the_first_in_the_set_s_order():
    lines = [("P", 6920.5), ("R1", 6950.5), ("R2", 6970.0), ("S1", 6900.0), ("S2", 6880.0)]
    assert jl.nearest(6960.25, lines) == ("R1", 6950.5) and jl.nearest(6910.25, lines) == ("P", 6920.5)
    assert jl.nearest(2600.15, [("P", 2600.1), ("R1", 2600.2)]) == ("P", 2600.1)   # a tenth: the same to nine decimals


def test_the_prior_day_s_levels_that_match(st):
    db = connect(st.path, readonly=True)
    db.row_factory = sqlite3.Row
    m = jl.Matcher(db, INST, {}, journal_notes.DEFAULTS)
    start, prior = m.prior("ES", D)
    assert start == ct(MON, "08:30")
    assert prior == [("high", 6950), ("low", 6900), ("close", 6905), ("POC", 6920), ("VAH", 6935), ("VAL", 6905.5)]
    assert m.adr("ES", D) == 80
    on = {n: [k for k, p in prior if abs(x - p) <= 1.6] for n, x in m.known("ES", ct(D, "09:30"))[0]["lines"]}
    assert on == {"P": ["POC"], "R1": ["high"], "R2": [], "S1": ["low"], "S2": []}
    p = vp.MinuteProfile((MON, MON), 0, False, 0.25, False, 1, 70.0, True)   # the same bars, by hand
    for i, b in enumerate(regular_hours(MON)):
        p.upsert(i, b.l, b.h, b.v, b.c >= b.o, b.t)
    s = p.snapshot()
    assert [s["poc"], s["vah"], s["val"]] == [x for _, x in prior[3:]]
    db.close()


def test_the_entry_minute_s_own_trades_before_the_entry(st):
    """09:51 runs up to R1 and back. Its bar is not finished: only the stored trades before the entry tell."""
    st.db.execute("UPDATE bars_1m SET h=6950.5 WHERE symbol='ES' AND t=?", (ct(D, "09:51"),))
    st.db.commit()
    assert match(st, "short", ct(D, "09:51:40"), 6947.0)["state"] == "away"
    st.write([Tick("ES", ct(D, f"09:51:{s:02d}"), p, 1, 1) for s, p in ((5, 6946.0), (10, 6950.5), (50, 6946.0))], [])
    r = match(st, "short", ct(D, "09:51:40"), 6947.0)
    assert short(r) == ("after", "R1", -3.5, 4.375, "below", "fade") and r["touched"] == ct(D, "09:51") and r["on"] == [["high", 0.5]]
    assert match(st, "short", ct(D, "09:51:09"), 6947.0)["state"] == "away"


# ---- no look-ahead ---------------------------------------------------------------------------------------------------------------

def test_two_versions_in_a_day_and_nothing_later_changes_an_answer(st):
    kept(st, D, ct(MON, "16:45"), (6920.5, (6950.5,), (6898.0,)))
    assert match(st, "long", ct(D, "08:14:59", 999), 6901)["why"] == "data" and match(st, "long", ct(D, "08:14:59", 999), 6901)["seen"] == ct(MON, "16:45")
    assert match(st, "long", ct(D, "08:15"), 6901)["seen"] == ct(D, "08:15")
    asks = [(s, ct(D, at), px) for s, at, px, _, _ in EXAMPLE]
    before = [match(st, *a) for a in asks]
    for (s, ts, px), was in zip(asks, before):
        with st.db:   # every bar from the entry's minute + 2 on, trades from the entry on, later versions of the levels
            st.db.execute("CREATE TABLE IF NOT EXISTS was AS SELECT * FROM bars_1m")
            st.db.execute("UPDATE bars_1m SET o=o+300, h=h+500, l=l-500, c=c+300 WHERE t>=?", (ts - ts % MIN + 2 * MIN,))
            st.db.execute("INSERT INTO ticks VALUES ('ES',?,6950.5,1,1)", (ts,))
            st.db.execute("INSERT INTO levels_kept VALUES ('ES','2026-11-17',?,'link','x',?)", (ts + 1, json.dumps([["PIVOT", px, 0]])))
        assert match(st, s, ts, px) == was, (s, px)
        with st.db:
            st.db.execute("DELETE FROM bars_1m")
            st.db.execute("INSERT INTO bars_1m SELECT * FROM was")
            st.db.execute("DELETE FROM ticks")
            st.db.execute("DELETE FROM levels_kept WHERE seen=?", (ts + 1,))


def test_a_bar_still_forming_is_no_touch(st):
    """09:41's bar reaches S1; at 09:41:30, 3 points off, only 09:40's and older say so."""
    with st.db:
        st.db.execute("UPDATE bars_1m SET l=6950, h=6951 WHERE t<? AND t>=?", (ct(D, "09:41"), ct(D, "09:20")))
        st.db.execute("UPDATE bars_1m SET l=6899, h=6904 WHERE t=?", (ct(D, "09:41"),))
    assert match(st, "long", ct(D, "09:41:30"), 6903.0)["state"] == "away"
    assert match(st, "long", ct(D, "09:42:00"), 6903.0)["touched"] == ct(D, "09:41")


# ---- the reaction's window -----------------------------------------------------------------------------------------------------------

def _flat(st, at, touch):
    """Price 5 points over S1 all along but for one touch."""
    with st.db:
        st.db.execute("DELETE FROM bars_1m WHERE t>=?", (ct(D, "09:00"),))
    st.insert_bars_if_missing("ES", [bar(t, 6905, 6905.5, 6904.5) for t in range(ct(D, "09:00"), ct(D, "10:30"), MIN) if t not in touch])
    st.insert_bars_if_missing("ES", [bar(t, 6903, 6905, lo) for t, lo in touch.items()])
    return match(st, "long", at, 6905.0)


def test_the_window_s_edge(st):
    touch = {ct(D, "09:30"): 6900.0}
    assert _flat(st, ct(D, "09:45:00"), touch)["touched"] == ct(D, "09:30")
    assert _flat(st, ct(D, "09:45:00", 1), touch)["state"] == "away"
    assert match(st, "long", ct(D, "09:45:00", 1), 6905.0, settings={"within": 16})["touched"] == ct(D, "09:30")


def test_react_0_leaves_reactions_out(st):
    assert _flat(st, ct(D, "09:32:00"), {ct(D, "09:30"): 6900.0})["state"] == "after"
    assert match(st, "long", ct(D, "09:32:00"), 6905.0, settings={"react": 0})["state"] == "away"


def test_two_levels_the_nearer_of_one_bar_the_newer_of_two(st):
    kept(st, D, ct(D, "08:20"), (6950.0, (), (6901.0, 6899.0)))   # S1 6901, S2 6899
    assert _flat(st, ct(D, "09:40:00"), {ct(D, "09:35"): 6899.0})["name"] == "S1"            # one bar reached both
    r = _flat(st, ct(D, "09:40:00"), {ct(D, "09:33"): 6903.4, ct(D, "09:36"): 6901.3})     # S1 alone at 09:33, both at 09:36
    assert (r["name"], r["touched"]) == ("S1", ct(D, "09:36"))
    kept(st, D, ct(D, "08:21"), (6950.0, (6911.0,), (6899.0, 6904.0)))
    with st.db:   # the nearer level (6904) touched first, the farther (6899) after it: the newer touch counts
        st.db.execute("DELETE FROM bars_1m WHERE t>=?", (ct(D, "09:00"),))
    st.insert_bars_if_missing("ES", [bar(t, 6908, 6908.5, 6907.5) for t in range(ct(D, "09:00"), ct(D, "09:33"), MIN)]
                              + [bar(ct(D, "09:33"), 6907, 6907, 6904.5), bar(ct(D, "09:34"), 6890, 6897, 6888), bar(ct(D, "09:35"), 6907, 6908, 6907)])
    r = match(st, "long", ct(D, "09:35:30"), 6907.0)
    assert (r["name"], r["touched"]) == ("S1", ct(D, "09:34")) and r["price"] == 6899.0


# ---- why there is no answer -----------------------------------------------------------------------------------------------------------

def test_each_reason(st, tmp_path):
    at = ct(D, "09:37:20")
    assert match(st, "long", at, 6901.25, from_position=True)["why"] == "position"
    assert match(st, "long", at, 6961.25)["why"] == "contract"                       # 60 points off its minute's bars
    assert match(st, "long", ct(D, "11:00"), 6930)["why"] == "data"
    assert match(st, "long", at, 6901.25, sym="NQ")["why"] == "none"
    kept(st, D, ct(D, "09:00"), None)
    assert match(st, "long", at, 6901.25)["why"] == "none"                           # taken off the list at 09:00
    kept(st, D, ct(D, "09:10"), (None, (6950.5,), (6900.0,)))
    assert match(st, "long", at, 6901.25)["why"] == "none"                           # no pivot
    kept(st, D, ct(D, "09:20"))
    assert match(st, "long", at, 6901.25)["state"] == "touch"
    few = Store(tmp_path / "few.db")
    few.insert_bars_if_missing("ES", full_sessions(D, 4) + the_day())
    kept(few, D, ct(D, "08:15"))
    r = match(few, "long", at, 6901.25)
    assert (r["why"], r["bars"], r["src"]) == ("range", "ES", "link")
    few.close()


def test_an_older_day_s_levels_are_early(st):
    with st.db:
        st.db.execute("UPDATE levels_kept SET date='2026-11-16', seen=?", (ct(MON, "08:15"),))
    assert match(st, "long", ct(D, "09:37:20"), 6901.25)["why"] == "early"
    with st.db:
        st.db.execute("UPDATE levels_kept SET date='2026-11-12'")
    assert match(st, "long", ct(D, "09:37:20"), 6901.25)["why"] == "none"   # more than 4 days old


def test_a_micro_reads_its_parent_s_levels_and_bars_unless_it_has_its_own(st):
    want = match(st, "long", ct(D, "09:37:20"), 6901.25)
    assert match(st, "long", ct(D, "09:37:20"), 6901.25, sym="MES") == want
    assert match(st, "long", ct(D, "09:37:20"), 6901.25, sym="MES", inst={"ES": INST["ES"]}) == want   # not even a chart symbol
    st.insert_bars_if_missing("MES", full_sessions(D, 14, 6940, 6900) + the_day())
    kept(st, D, ct(D, "08:16"), (6920.5, (6950.5,), (6901.0,)), sym="MES")
    r = match(st, "long", ct(D, "09:37:20"), 6901.25, sym="MES")
    assert (r["bars"], r["price"], r["dist"], r["pct"], r["on"]) == ("MES", 6901.0, 0.25, 0.625, None)   # its own range of 40, no regular hours


# ---- the roll ----------------------------------------------------------------------------------------------------------------------------

def test_the_contract_roll(st):
    """The bars switch to the next month at 09:40, 60 points up. A trade entered before it is matched on its own month's
    bars; after it the approach stops at the roll, and the prior day (the other month's prices) is not known."""
    roll = ct(D, "09:40")
    with st.db:
        st.db.execute("UPDATE bars_1m SET o=o+60, h=h+60, l=l+60, c=c+60 WHERE t>=?", (roll,))
    r = match(st, "long", ct(D, "09:37:20"), 6901.25, rolls={"ES": [roll]})
    assert (r["state"], r["act"], r["on"]) == ("touch", "fade", [["low", 0.0]])
    kept(st, D, ct(D, "09:41"), (6980.5, (), (6960.0,)))
    r = match(st, "long", ct(D, "09:41:30"), 6960.0, rolls={"ES": [roll]})
    assert (r["state"], r["name"], r["from"], r["act"], r["on"]) == ("touch", "S1", None, "unclear", None)
    assert match(st, "long", ct(D, "09:41:30"), 6960.0)["from"] == "below"   # the roll unknown: the old month's closes, 60 under


def test_a_session_with_the_roll_inside_is_not_in_the_average(st):
    wild = date(2026, 11, 12)
    with st.db:
        st.db.execute("UPDATE bars_1m SET h=7040 WHERE t=?", (sessions.day_open(wild) + MIN,))
    st.insert_bars_if_missing("ES", full_sessions(date(2026, 10, 28), 1))   # one more, the 15th back
    db = connect(st.path, readonly=True)
    db.row_factory = sqlite3.Row
    adr = lambda rolls: jl.Matcher(db, INST, rolls, journal_notes.DEFAULTS).adr("ES", D)   # noqa: E731
    assert adr({}) == (13 * 80 + 160) / 14 and adr({"ES": [ct(wild, "09:00")]}) == 80
    assert adr({"ES": [sessions.day_open(wild)]}) == (13 * 80 + 160) / 14   # at its open: the whole session is one month's
    db.close()


# ---- holidays and the calendar --------------------------------------------------------------------------------------------------------------

def test_holidays(tmp_path):
    sessions.set_calendar(load_holidays(CONFIG))
    s = Store(tmp_path / "h.db")
    fri, mlk, tue = date(2026, 1, 16), date(2026, 1, 19), date(2026, 1, 20)
    thu, black, mon = date(2026, 11, 26), date(2026, 11, 27), date(2026, 11, 30)
    s.insert_bars_if_missing("ES", regular_hours(fri) + [bar(ct(mlk, "08:30") + i * MIN, 7000, v=1) for i in range(210)]
                             + [bar(sessions.day_open(mlk) + MIN, 7000, 7300, 6500), bar(sessions.day_open(black) + MIN, 7000, 7300, 6500)]
                             + [bar(ct(black, "08:30") + i * MIN, 6800 + i, v=5) for i in range(260)])
    db = connect(s.path, readonly=True)
    db.row_factory = sqlite3.Row
    m = jl.Matcher(db, INST, {}, journal_notes.DEFAULTS)
    assert m.prior("ES", mlk)[0] == m.prior("ES", tue)[0] == ct(fri, "08:30")   # a halt has no settlement: not a prior day
    start, lv = m.prior("ES", mon)
    assert start == ct(black, "08:30") and dict(lv)["close"] == 6800 + 224      # over 08:30 to 12:15 of the early close
    assert m._range("ES", mlk) is None and m._range("ES", black) is None        # neither in the average
    # a halt's session takes levels dated that day or the next trade date
    kept(s, tue, ct(mlk, "08:15"))
    assert m.known("ES", ct(mlk, "09:00"))[0]["date"] == "2026-01-20"
    assert m.known("ES", ct(date(2026, 1, 16), "09:00")) == (None, "none")
    db.close()
    s.close()


def test_the_fourteen_sessions_across_the_clock_change(tmp_path):
    """Summer time ended on Sunday 2026-11-01."""
    s, day = Store(tmp_path / "d.db"), date(2026, 11, 6)
    s.insert_bars_if_missing("ES", full_sessions(day, 14) + full_sessions(date(2026, 10, 17), 3, 7500, 6000))
    db = connect(s.path, readonly=True)
    db.row_factory = sqlite3.Row
    m = jl.Matcher(db, INST, {}, journal_notes.DEFAULTS)
    assert m.adr("ES", day) == 80
    assert [d for (_, d), r in m._ranges.items() if r is not None] == [date(2026, 11, 5) - timedelta(days=i) for i in range(21) if (date(2026, 11, 5) - timedelta(days=i)).weekday() < 5][:14]
    db.close()
    s.close()


def test_no_close_far_enough_in_two_sessions_is_unclear(st):
    with st.db:
        st.db.execute("DELETE FROM bars_1m WHERE t>=?", (sessions.day_open(MON),))
    st.insert_bars_if_missing("ES", [bar(t, 6902, 6903, 6901) for t in range(ct(D, "09:00"), ct(D, "10:00"), MIN)])
    r = match(st, "long", ct(D, "09:37:20"), 6901.25)
    assert (r["state"], r["from"], r["act"], r["on"]) == ("touch", None, "unclear", None)   # Monday not stored: no prior day either
