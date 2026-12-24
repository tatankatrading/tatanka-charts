"""The TPO Profile's stats and 50% line (this app's own settings, in their own groups after Visuals: Stats and Halfback
(50% Line); the NinjaTrader TPO Profile has neither). Under each profile drawn with letters, at its bottom left in the
TPO's text font and Text Color: Σ Vol (total volume), Δ Vol (buy minus sell volume), Σ NT (trades), Δ NT (buy minus
sell trades) and Δ HL (high minus low, points and ticks), the Δ lines in the chart's up and down colors by their sign.
A dashed orange line at each profile's 50% retrace ((high + low) / 2), labelled HB 50%, optionally extended through the
next session with a tag on the price axis. All drawing settings: never sent to /api/tpo, a change redraws.

The stats come from the profile's own minutes (tpo_service.window_stats): volume, the buy/sell split and the trade
counts of the 1-minute bars, the buy and sell trades of the stored trades (their aggressor side). A minute with no such
data (filled from NinjaTrader's history or imported as 1-minute bars: no sides, no counts; Interactive Brokers' history:
no sides) makes the line approximate (≈, the rest scaled up) while the minutes that have it hold 95% of the volume, else
n/a. The developing profile's are through now, its forming bar too, asked again between answers (/api/tpo/live).

The server's stats on known minutes and trades, the n/a and ≈ rule, Interactive Brokers' rows, the service's answer and
its live answer (the trades' sides counted once), the schema, its generator and validation, saved settings, drawTpo and
TpoPrimitive (web/studies.js) in node, then the page in Chrome through Playwright (tpo_stats_page.js) on a sim server,
replaying a stored day. TPO_STATS_SHOTS: where the screenshots go (default: the test's temp dir)."""
import json
import math
import os
import random
import re
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_hours_tpo_svp_gap import HERE, SERVER, WEB, _module, _source, needs_indicators
from test_hunt_web_chart import needs_node, run_app
from test_tpo import client  # noqa: F401  (the app on the sim feed)
from test_tpo_poc_axis import SAVED_JS

from chartsrv import sessions, tpo
from chartsrv.amt_runner import ct, epoch_ms
from chartsrv.indicators import SCHEMA, by_name, clean
from chartsrv.models import Bar, Tick
from chartsrv.store import Store, connect, iter_bars_1m
from chartsrv.tpo_service import STATS_SHARE, TpoService, own_hours, window_stats

STATS = ["ShowStats", "StatsVolume", "StatsDeltaVolume", "StatsTrades", "StatsDeltaTrades", "StatsRange"]
HB = ["ShowHalfback", "HalfbackColor", "HalfbackWidth", "HalfbackStyle", "ExtendHalfback"]
NEW = STATS + HB
DEFAULTS = {x["name"]: x["default"] for x in SCHEMA["tpo"]["settings"]}
T = lambda *a: epoch_ms(datetime(*a))   # noqa: E731  a CT wall time, as epoch ms
ORANGE = "rgba(255, 165, 0, 1)"          # the default 50% Line Color as drawTpo strokes it
INST = SimpleNamespace(tick_size=0.25, rth=("08:30", "15:00"), calendar="equity")


# ---- known minutes and trades -----------------------------------------------------------------------------------------

def _trades(b: Bar, rng: random.Random, sided=True) -> list[Tick]:
    """Trades making up a minute bar: its open first, its close last, its high and low touched, its volume in all;
    the side by the tick (an uptick a buy, a downtick a sell, an unchanged one either), or none (sided False: a gap
    fill's history)."""
    n = max(1, min(b.v, b.v // 6 + 2, 60))
    cuts = sorted(rng.sample(range(1, b.v), n - 1))
    sizes = [y - x for x, y in zip([0, *cuts], [*cuts, b.v])]
    steps = round((b.h - b.l) / 0.25)
    prices = [b.l + 0.25 * rng.randint(0, steps) for _ in range(n)]
    prices[0], prices[-1] = b.o, b.c
    if n > 3:
        prices[1], prices[2] = b.h, b.l
    out, last = [], b.o
    for i, (p, s) in enumerate(zip(prices, sizes)):
        side = (1 if p > last else -1 if p < last else rng.choice((1, -1))) if sided else 0
        out.append(Tick("ES", b.t + i * (60_000 // n), p, s, side))
        last = p
    return out


def _bar_of(b: Bar, ticks: list[Tick], sided=True) -> Bar:
    """The minute as the store has it from its trades (Bar.add), or from a gap fill's history (no buy/sell split)."""
    out = Bar(t=b.t, o=ticks[0].price, h=ticks[0].price, l=ticks[0].price, c=ticks[0].price)
    for k in ticks:
        out.add(k.price, k.size, k.side)
    if not sided:
        out.bv = out.sv = 0
    return out


def _store(path: Path, bars: list[Bar], sided_days=(), gap=None, seed=3) -> Store:
    """A store of ES's minutes: those of the regular hours of sided_days (CT dates) with their trades stored, their sides
    known, except gap (a (start, end) epoch ms span: as a gap fill stores it, trades with no side and minutes with no
    buy/sell split); the other minutes as imported 1-minute bars (volume only)."""
    rng = random.Random(seed)
    st = Store(path)
    plain, rows, ticks = [], [], []
    for b in bars:
        d = ct(b.t)
        if d.date() in sided_days and 510 <= d.hour * 60 + d.minute < 900:
            sided = not (gap and gap[0] <= b.t < gap[1])
            tk = _trades(b, rng, sided)
            ticks += tk
            rows.append(("ES", _bar_of(b, tk, sided)))
        else:
            plain.append(Bar(t=b.t, o=b.o, h=b.h, l=b.l, c=b.c, v=b.v))
    st.insert_bars_if_missing("ES", plain)
    st.write(ticks, rows)
    return st


def _mins(st: Store, a: int, b: int) -> list[Bar]:
    return list(iter_bars_1m(st.path, "ES", a, b))


def _want(st: Store, a: int, b: int) -> dict:
    """The stats of [a, b) worked out here from the store's rows directly: its minutes and its trades."""
    m = _mins(st, a, b)
    db = connect(st.path, readonly=True)
    try:
        buys, sells = db.execute("SELECT SUM(side > 0), SUM(side < 0) FROM ticks WHERE symbol='ES' AND ts>=? AND ts<?", (a, b)).fetchone()
        unsided = db.execute("SELECT COUNT(*) FROM ticks WHERE symbol='ES' AND ts>=? AND ts<? AND side=0", (a, b)).fetchone()[0]
    finally:
        db.close()
    return {"v": sum(x.v for x in m), "dv": sum(x.bv - x.sv for x in m), "n": sum(x.n for x in m), "dn": (buys or 0) - (sells or 0),
            "hl": [max(x.h for x in m), min(x.l for x in m)], "unsided": unsided, "minutes": m}


# ---- the server's stats -----------------------------------------------------------------------------------------------

def _rows(bars):
    from chartsrv.tpo_service import minute_row
    return [minute_row(b) for b in bars]


def test_the_stats_of_a_known_session():
    """Σ Vol the minutes' volume; Δ Vol their buy volume minus their sell volume; Σ NT their trade counts; Δ NT the buy
    trades minus the sell trades of each minute's stored trades; the high and low the minutes'. Every minute has all of
    it: exact, none approximate."""
    t0 = T(2026, 12, 14, 8, 30)
    bars = [Bar(t=t0, o=10, h=12, l=9, c=11, v=100, bv=70, sv=30, n=40),
            Bar(t=t0 + 60_000, o=11, h=13.25, l=10, c=10.5, v=50, bv=10, sv=35, n=20),   # 5 traded with no side
            Bar(t=t0 + 120_000, o=10.5, h=11, l=8.75, c=9, v=250, bv=100, sv=150, n=90)]
    sides = {t0: (25, 15), t0 + 60_000: (5, 14), t0 + 120_000: (40, 50)}
    got = window_stats(_rows(bars), t0, t0 + 180_000, sides)
    assert got == {"hl": [13.25, 8.75], "stats": {"v": 400, "dv": (70 - 30) + (10 - 35) + (100 - 150), "n": 150,
                                                  "dn": 10 - 9 - 10, "approx": []}}
    # the window only: a minute before or at its end is not in it
    assert window_stats(_rows(bars), t0 + 60_000, t0 + 120_000, sides)["stats"] == {"v": 50, "dv": -25, "n": 20, "dn": -9, "approx": []}
    assert window_stats(_rows(bars), t0 + 180_000, t0 + 240_000, sides) == {"hl": None, "stats": None}


def test_minutes_with_no_sides_or_counts_make_a_line_approximate_or_na():
    """A minute with volume but no buy/sell split (a gap fill), no trade count (imported 1-minute bars) or no sided
    trades: under 5% of the session's volume, the line is the others' scaled up to the whole volume and approximate;
    5% or more, n/a. Σ Vol and the high and low stay exact."""
    t0 = T(2026, 12, 14, 8, 30)
    sided = [Bar(t=t0 + i * 60_000, o=10, h=11, l=9, c=10, v=100, bv=60, sv=40, n=50) for i in range(19)]
    sides = {b.t: (30, 20) for b in sided}
    for v, near in ((5, True), (round(1900 / STATS_SHARE - 1900) + 1, False)):   # under 5%, then over it
        filled = Bar(t=t0 + 19 * 60_000, o=10, h=14, l=9, c=10, v=v, bv=0, sv=0, n=0)   # no split, no count, no sided trades
        got = window_stats(_rows([*sided, filled]), t0, t0 + 20 * 60_000, sides)
        st, share = got["stats"], 1900 / (1900 + v)
        assert got["hl"] == [14, 9] and st["v"] == 1900 + v
        if near:
            assert st == {"v": 1905, "dv": round(19 * 20 / share), "n": round(19 * 50 / share), "dn": round(19 * 10 / share),
                          "approx": ["dv", "n", "dn"]}
        else:
            assert st["dv"] is None and st["n"] is None and st["dn"] is None and st["approx"] == []
    # each line on its own: a minute with a count and a split but no sided trades (pruned, a bars-only import) only Δ NT
    thirty = [Bar(t=t0 + i * 60_000, o=10, h=11, l=9, c=10, v=100, bv=60, sv=40, n=50) for i in range(30)]
    no_trades = window_stats(_rows(thirty), t0, t0 + 30 * 60_000, {b.t: (30, 20) for b in thirty[1:]})["stats"]
    assert no_trades == {"v": 3000, "dv": 30 * 20, "n": 30 * 50, "dn": round(29 * 10 / (29 / 30)), "approx": ["dn"]}
    assert window_stats(_rows(sided), t0, t0 + 19 * 60_000, {b.t: (30, 20) for b in sided[1:]})["stats"]["dn"] is None   # 1 in 19: n/a
    # nothing has them: n/a; a session with no volume at all: 0 and n/a
    bare = [Bar(t=b.t, o=b.o, h=b.h, l=b.l, c=b.c, v=b.v) for b in sided]
    assert window_stats(_rows(bare), t0, t0 + 19 * 60_000, {})["stats"] == {"v": 1900, "dv": None, "n": None, "dn": None, "approx": []}
    flat = [Bar(t=b.t, o=b.o, h=b.h, l=b.l, c=b.c) for b in sided]
    assert window_stats(_rows(flat), t0, t0 + 19 * 60_000, sides)["stats"] == {"v": 0, "dv": None, "n": None, "dn": None, "approx": []}
    # a minute with no volume (a gap fill's flat minute) counts for the high and low, not against the lines
    got = window_stats(_rows([*sided, Bar(t=t0 + 19 * 60_000, o=8, h=8, l=8, c=8)]), t0, t0 + 20 * 60_000, sides)
    assert got["hl"] == [11, 8] and got["stats"]["approx"] == []


def test_a_gap_filled_stretch_in_a_stored_session(tmp_path):
    """A session whose trades are stored with their sides but for a 10-minute gap fill (trades with no side, minutes
    with no buy/sell split): Δ Vol and Δ NT approximate (the gap under 5% of the volume), the trade count exact (a gap
    fill's minutes have their trades counted). The whole session sided: exact, as the store's own sums."""
    from amt_parity import synth
    bars = synth(4, 11, datetime(2026, 12, 15, 16, 0))
    day = datetime(2026, 12, 14)
    a, b = T(2026, 12, 14, 8, 30), T(2026, 12, 14, 15, 0)
    gap = (T(2026, 12, 14, 11, 0), T(2026, 12, 14, 11, 10))
    st = _store(tmp_path / "g.db", bars, {day.date()}, gap)
    want = _want(st, a, b)
    svc = TpoService(SimpleNamespace(store=st, instruments={"ES": INST}))
    db = connect(st.path, readonly=True)
    try:
        got = window_stats(_rows(want["minutes"]), a, b, svc._sides(db, "ES", a, b))
    finally:
        db.close()
    m = want["minutes"]
    v_gap = sum(x.v for x in m if gap[0] <= x.t < gap[1])
    share = 1 - v_gap / want["v"]
    assert want["unsided"] > 0 and STATS_SHARE <= share < 1
    s = got["stats"]
    assert s["v"] == want["v"] and s["n"] == want["n"] and got["hl"] == want["hl"]
    assert s["approx"] == ["dv", "dn"]
    assert s["dv"] == round(want["dv"] / share) and s["dn"] == round(want["dn"] / share)
    # the whole session with its sides: exact, the store's own sums
    st2 = _store(tmp_path / "s.db", bars, {day.date()})
    w2 = _want(st2, a, b)
    db = connect(st2.path, readonly=True)
    try:
        g2 = window_stats(_rows(w2["minutes"]), a, b, TpoService(SimpleNamespace(store=st2, instruments={"ES": INST}))._sides(db, "ES", a, b))
    finally:
        db.close()
    assert g2["stats"] == {"v": w2["v"], "dv": w2["dv"], "n": w2["n"], "dn": w2["dn"], "approx": []} and w2["unsided"] == 0


def test_interactive_brokers_minutes_have_no_aggressor_data(tmp_path):
    """A stock's 1-minute bars from Interactive Brokers (ib_history.py's rows: buy and sell volume NULL, IBKR's trade
    count) and no stored trades: Σ Vol and Σ NT from them, Δ Vol and Δ NT n/a."""
    from chartsrv.ib_history import UPSERT_1M
    st = Store(tmp_path / "ib.db")
    t0 = T(2026, 12, 14, 8, 30)
    with st.db:
        st.db.executemany(UPSERT_1M, [("AAPL", t0 + i * 60_000, 200.0, 200.5, 199.5, 200.25, 1000 + i, 40 + i) for i in range(30)])
    m = list(iter_bars_1m(st.path, "AAPL", t0, t0 + 30 * 60_000))
    assert len(m) == 30 and all(x.bv is None and x.sv is None for x in m)
    svc = TpoService(SimpleNamespace(store=st, instruments={}))
    db = connect(st.path, readonly=True)
    try:
        got = window_stats(_rows(m), t0, t0 + 30 * 60_000, svc._sides(db, "AAPL", t0, t0 + 30 * 60_000))
    finally:
        db.close()
    assert got["stats"] == {"v": sum(1000 + i for i in range(30)), "dv": None, "n": sum(40 + i for i in range(30)), "dn": None, "approx": []}
    assert got["hl"] == [200.5, 199.5]



# ---- the service's answer and its live answer ---------------------------------------------------------------------------

END = datetime(2026, 12, 18, 16, 0)   # the minutes stored: 12 days to Friday Dec 18 16:00 CT
SIDED = {datetime(2026, 12, d).date() for d in (16, 17, 18)}


@pytest.fixture(scope="module")
def stored(tmp_path_factory):
    """A TpoService over ES's synthetic minutes, the last three sessions' trades stored with their sides."""
    from amt_parity import synth
    st = _store(tmp_path_factory.mktemp("tpo_stats") / "es.db", synth(12, 5, END), SIDED)
    yield TpoService(SimpleNamespace(store=st, instruments={"ES": INST})), st
    st.close()


def _answer(svc, now, minutes=30, **s):
    """The service's answer at now (bar replay's way: the stored minutes before now's minute), as /api/tpo gives it."""
    cut = now // 60_000 * 60_000
    return svc._compute("ES", 0.25, minutes, own_hours(tpo.settings(s), INST.rth), cut, [], cut)


def test_the_answer_has_each_profiles_high_and_low_and_the_letter_profiles_stats(stored):
    """Each profile: win, its bars from the first one's open to the last one's close; hl, the stored minutes' high and low
    there. The profiles with letters: their stats, the store's own sums (the sessions with stored trades exact, the one
    before them with no trades or split: n/a); the outlines none."""
    svc, st = stored
    d = _answer(svc, T(2026, 12, 18, 11, 47), ShowLive=True)
    ps = d["profiles"]
    assert [p["mode"] for p in ps] == ["P"] * (len(ps) - 4) + ["L"] * 4 and len(ps) > 6 and ps[-1]["live"]
    assert d["at"] == T(2026, 12, 18, 11, 47)
    for p in ps[:-1]:
        a, b = p["win"]
        assert a == p["x0"] and (ct(a).hour, ct(a).minute, ct(b).hour, ct(b).minute) == (8, 30, 15, 0)
        assert p["hl"] == _want(st, a, b)["hl"]
        if p["mode"] == "P":
            assert p["stats"] is None
    for p in ps[-4:-1]:
        w = _want(st, *p["win"])
        sided = ct(p["x0"]).date() in SIDED
        assert p["stats"] == ({"v": w["v"], "dv": w["dv"], "n": w["n"], "dn": w["dn"], "approx": []} if sided else
                              {"v": w["v"], "dv": None, "n": None, "dn": None, "approx": []}), ct(p["x0"])
    assert [ct(p["x0"]).date() in SIDED for p in ps[-4:]] == [False, True, True, True]
    # the developing profile: to the forming bar's close (11:30-12:00, in the session), its stats and high and low now
    live = ps[-1]
    assert live["win"] == [T(2026, 12, 18, 8, 30), T(2026, 12, 18, 12, 0)] and ct(d["through"]) == datetime(2026, 12, 18, 11, 0)
    w = _want(st, T(2026, 12, 18, 8, 30), T(2026, 12, 18, 11, 47))
    assert live["hl"] == w["hl"] and live["stats"] == {"v": w["v"], "dv": w["dv"], "n": w["n"], "dn": w["dn"], "approx": []}
    rows = max(r[0] for r in live["rows"]), min(r[0] for r in live["rows"])   # the letters: the closed bars only
    closed = _want(st, T(2026, 12, 18, 8, 30), T(2026, 12, 18, 11, 30))["hl"]
    assert abs(rows[0] - closed[0]) <= live["step"] and abs(rows[1] - closed[1]) <= live["step"]


def test_the_live_answer_moves_with_the_forming_bar(stored):
    """/api/tpo/live (TpoService._live) for the developing profile's window: its stats and high and low through now, the
    forming bar's minutes as they come; the same as a new answer would have, without one."""
    svc, st = stored
    d = _answer(svc, T(2026, 12, 18, 11, 47), ShowLive=True)
    a, b = d["profiles"][-1]["win"]
    then = svc._live("ES", a, b, T(2026, 12, 18, 11, 47), [], T(2026, 12, 18, 11, 47))
    assert then == {"win": [a, b], "at": T(2026, 12, 18, 11, 47), "hl": d["profiles"][-1]["hl"], "stats": d["profiles"][-1]["stats"]}
    later = svc._live("ES", a, b, T(2026, 12, 18, 11, 58), [], T(2026, 12, 18, 11, 58))
    w = _want(st, a, T(2026, 12, 18, 11, 58))
    assert later["stats"] == {"v": w["v"], "dv": w["dv"], "n": w["n"], "dn": w["dn"], "approx": []} and later["hl"] == w["hl"]
    assert later["stats"]["v"] > then["stats"]["v"]
    assert later["stats"] == _answer(svc, T(2026, 12, 18, 11, 58), ShowLive=True)["profiles"][-1]["stats"]
    # the minutes still in memory (recent_minutes' live ones) count too; none past the window's end
    split = T(2026, 12, 18, 11, 50)
    mem = [m for m in _mins(st, split, b + 3_600_000)]
    assert svc._live("ES", a, b, split, mem, T(2026, 12, 18, 11, 58) + 5 * 60_000)["stats"]["v"] == _want(st, a, b)["v"]


def test_the_developing_window_takes_the_forming_bar_only_while_it_is_in_the_session(stored):
    """Filter by Time on: the forming 14:30-15:00 bar is the session's, the 15:00-15:30 one is not (the window ends at
    15:00, the last bar's close). Filter by Time off: the Globex day's forming bar is."""
    svc, _ = stored
    on = _answer(svc, T(2026, 12, 18, 14, 40), ShowLive=True)["profiles"][-1]
    assert on["live"] and on["win"] == [T(2026, 12, 18, 8, 30), T(2026, 12, 18, 15, 0)]
    after = _answer(svc, T(2026, 12, 18, 15, 10), ShowLive=True)["profiles"][-1]
    assert after["live"] and after["win"] == [T(2026, 12, 18, 8, 30), T(2026, 12, 18, 15, 0)]
    assert after["stats"] == _answer(svc, T(2026, 12, 18, 15, 0), ShowLive=True)["profiles"][-1]["stats"]
    day = _answer(svc, T(2026, 12, 18, 11, 47), ShowLive=True, FilterByTime=False)["profiles"][-1]
    assert day["live"] and day["win"] == [T(2026, 12, 17, 17, 0), T(2026, 12, 18, 12, 0)]
    # without Show Developing: no developing profile, the last completed one's window its own
    assert not any(p["live"] for p in _answer(svc, T(2026, 12, 18, 11, 47))["profiles"])


class _Counting:
    """A read connection that keeps the trades' sides queries it is asked (their from and to)."""

    def __init__(self, path):
        self.db, self.asked = connect(path, readonly=True), []

    def execute(self, sql, args=()):
        if "side != 0" in sql:
            self.asked.append(args[1:])
        return self.db.execute(sql, args)


def test_the_trades_sides_are_counted_once(stored, tmp_path):
    """_sides keeps what a window had counted: asked again it counts only from its last minute (which may have traded
    on) to now. A trade stored later in that minute counts. Asked for an earlier time (bar replay gone back): all again.
    A gap fill (forget) drops the symbol's."""
    svc, st = stored
    a = T(2026, 12, 18, 8, 30)
    c = _Counting(st.path)
    first = svc._sides(c, "ES", a, T(2026, 12, 18, 10, 0, 30))
    again = svc._sides(c, "ES", a, T(2026, 12, 18, 11, 0))
    assert c.asked == [(a, T(2026, 12, 18, 10, 0, 30)), (T(2026, 12, 18, 10, 0), T(2026, 12, 18, 11, 0))]
    assert {k: v for k, v in again.items() if k < T(2026, 12, 18, 10, 0)} == {k: v for k, v in first.items() if k < T(2026, 12, 18, 10, 0)}
    fresh = TpoService(SimpleNamespace(store=st, instruments={"ES": INST}))._sides(c, "ES", a, T(2026, 12, 18, 11, 0))
    assert again == fresh and len(fresh) == 150
    back = svc._sides(c, "ES", a, T(2026, 12, 18, 9, 0))   # replay gone back: counted again from the start
    assert c.asked[-1] == (a, T(2026, 12, 18, 9, 0)) and back == {k: v for k, v in fresh.items() if k < T(2026, 12, 18, 9, 0)}
    svc.forget("ES")
    assert not any(k[0] == "ES" for k in svc.sides)
    c.db.close()



def test_the_endpoints(client):
    """/api/tpo's answer on the sim feed's trades (stored with their sides): each profile's window, high and low, the
    letter profiles' stats, exact. /api/tpo/live for the developing profile's window: its stats now. A window that is
    empty, backwards or over 26 hours is refused (400), an unknown symbol 404."""
    import time
    for _ in range(100):                                    # the sim feed back-fills its history first
        d = client.get("/api/tpo", params={"symbol": "ES", "spec": "5m", "FilterByTime": "false", "ShowLive": "true"}).json()
        if d.get("profiles"):
            break
        time.sleep(0.1)
    live = d["profiles"][-1]
    assert live["live"] and live["hl"][0] >= live["hl"][1] and live["stats"]["approx"] == []
    assert all(live["stats"][k] is not None for k in ("v", "dv", "n", "dn")) and live["stats"]["n"] > 0
    assert all(p["hl"] and p["win"][0] < p["win"][1] for p in d["profiles"])
    a, b = live["win"]
    r = client.get("/api/tpo/live", params={"symbol": "es", "start": a, "end": b})
    assert r.status_code == 200
    got = r.json()
    assert got["win"] == [a, b] and got["at"] >= d["at"] and got["stats"]["v"] >= live["stats"]["v"]
    assert got["hl"][0] >= live["hl"][0] and got["hl"][1] <= live["hl"][1]
    for params, code in [({"start": b, "end": a}, 400), ({"start": a, "end": a}, 400), ({"start": a, "end": a + 27 * 3_600_000}, 400),
                         ({"start": a}, 422), ({"start": -1, "end": b}, 422), ({"symbol": "ZZ", "start": a, "end": b}, 404)]:
        assert client.get("/api/tpo/live", params={"symbol": "ES", **params}).status_code == code, params



# ---- the settings -----------------------------------------------------------------------------------------------------

def test_the_settings_are_their_own_groups_after_visuals():
    """Stats (Show Stats, then a box for each line) and Halfback (50% Line) (Show 50% Line, its color, width, style and
    Extend 50% Line), in that order after Visuals' Extend VAH/VAL, everything on but Extend 50% Line; this app's own."""
    names = [x["name"] for x in SCHEMA["tpo"]["settings"]]
    assert names[names.index("ExtendVa") + 1:] == NEW
    s = by_name("tpo")
    assert [(s[n]["group"], s[n]["order"], s[n]["label"], s[n]["type"], s[n]["default"]) for n in NEW] == [
        ("Stats", 1, "Show Stats", "bool", True),
        ("Stats", 2, "Σ Vol (Total Volume)", "bool", True),
        ("Stats", 3, "Δ Vol (Buy Minus Sell Volume)", "bool", True),
        ("Stats", 4, "Σ NT (Number of Trades)", "bool", True),
        ("Stats", 5, "Δ NT (Buy Minus Sell Trades)", "bool", True),
        ("Stats", 6, "Δ HL (High Minus Low)", "bool", True),
        ("Halfback (50% Line)", 1, "Show 50% Line", "bool", True),
        ("Halfback (50% Line)", 2, "50% Line Color", "color", "#ffa500"),
        ("Halfback (50% Line)", 3, "50% Line Width", "int", 1),
        ("Halfback (50% Line)", 4, "50% Line Style", "choice", "Dashed"),
        ("Halfback (50% Line)", 5, "Extend 50% Line Through Next RTH Session", "bool", False)]
    assert (s["HalfbackWidth"]["min"], s["HalfbackWidth"]["max"]) == (1, 4)
    assert s["HalfbackStyle"]["choices"] == ["Solid", "Dashed", "Dotted"]
    for n in ("ShowStats", "ShowHalfback"):
        d = s[n]["description"]
        assert "has none" in d and "drawing only" in d and "developing" in d, n
    assert "n/a" in s["ShowStats"]["description"] and "≈" in s["ShowStats"]["description"]
    assert "HB 50%" in s["ShowHalfback"]["description"] and "price axis" in s["ExtendHalfback"]["description"]
    assert not any("—" in x.get("description", "") + x["label"] or re.search(r"\bML\b", x.get("description", ""))
                   for x in SCHEMA["tpo"]["settings"])


CS = """public class TatankaTpoProfile : Indicator
{
    protected override void OnStateChange()
    {
        if (State == State.SetDefaults)
        {
            TextColor = Brushes.White;
            ExtendPoc = false;
        }
        else if (State == State.Configure)
        {
        }
    }

    [XmlIgnore]
    [Display(Name = "Text Color", GroupName = "Visuals", Order = 4)]
    public Brush TextColor { get; set; }

    [NinjaScriptProperty]
    [Display(Name = "Extend POC Through Next RTH Session", GroupName = "Visuals", Order = 11)]
    public bool ExtendPoc { get; set; }
}
"""


def test_the_generator_puts_them_after_visuals(tmp_path):
    """gen_nt_schema's EXTRA: after Extend VAH/VAL (itself after Extend POC), each in its own group and order, the TPO's
    only; the stored schema's are the generator's. The whole schema against the NinjaTrader sources is
    test_hours_tpo_svp_gap's (TATANKA_INDICATORS)."""
    nt = _module(SERVER / "tools" / "gen_nt_schema.py")
    (tmp_path / "x.cs").write_text(CS)
    got = nt.parse(tmp_path / "x.cs", "tpo")
    assert [x["name"] for x in got] == ["TextColor", "ExtendPoc", "ExtendVa", *NEW]
    assert [x["name"] for x in nt.parse(tmp_path / "x.cs", "gap")] == ["TextColor", "ExtendPoc"]
    stored = json.loads((SERVER / "chartsrv" / "nt_schema.json").read_text())["tpo"]["settings"]
    assert [x for x in stored if x["name"] in NEW] == got[3:]


@needs_indicators
def test_the_ninjatrader_tpo_profile_has_no_stats_or_50_percent_line():
    """No input of the NinjaTrader TPO Profile shows stats, a halfback or a 50% line, and it draws no such text: these are
    this app's own."""
    src = _source("TatankaTpoProfile.cs")
    names = re.findall(r'\[Display\(Name = "([^"]+)"', src)
    assert names and not [n for n in names if re.search(r"stat|half|50|retrace|volume|trade|range|delta", n, re.I)]
    assert not re.search(r"halfback|HB 50|\b50%|Σ|Δ|NumberOfTrades|BuyVolume|SellVolume", src, re.I)


def test_they_are_stored_as_other_settings_and_never_sent_to_the_engine():
    assert clean("tpo", {n: DEFAULTS[n] for n in NEW}) == {}   # the defaults: nothing stored
    mine = {"ShowStats": False, "StatsRange": False, "HalfbackColor": "#00ff00", "HalfbackWidth": 4, "HalfbackStyle": "Dotted",
            "ExtendHalfback": True}
    assert clean("tpo", mine) == mine
    for n, bad in [("ShowStats", 1), ("StatsDeltaTrades", "false"), ("ShowHalfback", None), ("HalfbackColor", "orange"),
                   ("HalfbackColor", "#ffa50"), ("HalfbackWidth", 0), ("HalfbackWidth", 5), ("HalfbackWidth", 1.5),
                   ("HalfbackStyle", "Dash"), ("HalfbackStyle", "dashed"), ("ExtendHalfback", "true")]:
        with pytest.raises(ValueError):
            clean("tpo", {n: bad})
    for n in NEW:   # /api/tpo refuses them: the page keeps them (TPO_DRAWING)
        assert n not in tpo.DEFAULTS
        with pytest.raises(ValueError, match="unknown"):
            tpo.settings({n: DEFAULTS[n]})


@needs_node
def test_they_are_drawing_settings_and_saved_charts_get_the_defaults():
    """All in TPO_DRAWING (a change redraws, the server not asked). A chart (or the shared settings) saved before them has
    none: the stats and the 50% line on, every line on, orange, 1 wide, dashed, not extended. Ones saved stay as saved."""
    assert set(NEW) <= set(run_app(["TPO_DRAWING"], "/*APP*/\nconsole.log(JSON.stringify(TPO_DRAWING));"))
    tabs = {"old": {"tpo": {"ShowLive": True, "ExtendVa": True}}, "none": {},
            "saved": {"tpo": {"ShowStats": False, "StatsTrades": False, "HalfbackColor": "#00ff00", "ExtendHalfback": True}}}
    out = run_app(["indDefaults", "indSym", "indValues"],
                  SAVED_JS % (json.dumps({"tpo": SCHEMA["tpo"]}), json.dumps({"tpo": {"HalfbackWidth": 2}}), json.dumps(tabs)))
    for k in ("old", "none"):
        assert {n: out[k][n] for n in NEW} == {**{n: DEFAULTS[n] for n in NEW}, "HalfbackWidth": 2}, k
    assert out["old"]["ShowLive"] is True and out["old"]["ExtendVa"] is True
    assert {n: out["saved"][n] for n in NEW} == {**{n: DEFAULTS[n] for n in NEW}, "HalfbackWidth": 2, "ShowStats": False,
                                                 "StatsTrades": False, "HalfbackColor": "#00ff00", "ExtendHalfback": True}
    assert DEFAULTS["ShowStats"] is True and DEFAULTS["ShowHalfback"] is True and DEFAULTS["ExtendHalfback"] is False



# ---- the drawing: drawTpo on the service's answers ----------------------------------------------------------------------

DRAW_JS = """
const vm = require('vm'), fs = require('fs');
const g = {};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), g);
const runs = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), out = [];
for (const run of runs) {
  // the chart: the answer's bars 8 px apart, 8 px a point; what drawTpo strokes (horizontal lines), writes and fills
  const ts = { logicalToCoordinate: (i) => i * 8, options: () => ({ barSpacing: 8 }) };
  const series = { priceToCoordinate: (p) => (7100 - p) * 8 };
  const log = { strokes: [], texts: [], rects: [] };
  let path = [];
  const c = { fillStyle: '', strokeStyle: '', lineWidth: 1, font: '', textAlign: '', textBaseline: '', lineCap: 'butt', dash: [],
    save() {}, restore() {}, setLineDash(a) { this.dash = a; }, beginPath() { path = []; }, moveTo(x, y) { path.push([x, y]); },
    lineTo(x, y) { path.push([x, y]); }, closePath() {}, fill() {}, strokeRect() {}, measureText: (t) => ({ width: 6 * t.length }),
    fillRect(x, y, w, h) { if (this.fillStyle === run.bg) log.rects.push([x, y, w, h]); },
    fillText(t, x, y) { if (t.length > 1) log.texts.push([t, x, y, this.fillStyle, this.font, this.textAlign, this.textBaseline]); },
    stroke() { if (path.length === 2 && path[0][1] === path[1][1]) log.strokes.push([path[0][0], path[1][0], path[0][1], this.strokeStyle, this.lineWidth, this.dash]); } };
  const s = { tpo: run.tpo, bars: run.bars, periodMs: run.tpo.col, set: run.set, live: run.live, tick: 0.25, up: '#00b4ff',
    down: '#ff5252', bg: run.bg || '', fmt: (p) => (Math.round(p / 0.25) * 0.25).toFixed(2) };
  g.drawTpo(c, { width: run.W || 1e7, height: 1e5 }, { timeScale: () => ts }, series, s);
  out.push({ log, hl: run.tpo.profiles.map((p) => g.tpoHl(s, p)), tags: g.tpoAxisHalfbacks(s), abbr: (run.abbr || []).map((n) => g.tpoAbbr(n)) });
}
console.log(JSON.stringify(out));
"""


def _drawn(tmp_path, *runs) -> list:
    f = tmp_path / "runs.json"
    f.write_text(json.dumps(list(runs)))
    r = subprocess.run(["node", "-e", DRAW_JS, str(WEB / "studies.js"), str(f)], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


NOW = T(2026, 12, 18, 11, 47)


def _chart(stored, now=NOW, **s) -> dict:
    """The service's answer at now on 30-minute bars with the chart's bars to then (the forming one's high and low so
    far), and the settings at their defaults over s's drawing ones."""
    from chartsrv.tpo_service import chart_bars
    svc, st = stored
    engine = {k: v for k, v in s.items() if k in tpo.DEFAULTS}
    d = _answer(svc, now, **{"ShowLive": True, **engine})
    bars = [{"t": b[0], "h": b[2], "l": b[3]} for b in chart_bars(_mins(st, T(2026, 12, 6, 17, 0), now // 60_000 * 60_000), 30)]
    return {"tpo": d, "bars": bars, "set": {**DEFAULTS, **{k: v for k, v in s.items() if k not in tpo.DEFAULTS}}}


def _X(run, ms) -> int:
    from bisect import bisect_right
    t, col = [b["t"] for b in run["bars"]], run["tpo"]["col"]
    if ms <= t[0]:
        k = (ms - t[0]) / col
    elif ms >= t[-1]:
        k = len(t) - 1 + (ms - t[-1]) / col
    else:
        i = bisect_right(t, ms) - 1
        k = i + min(1, (ms - t[i]) / col)
    return round(8 * k)


def _Y(p) -> int:
    return round((7100 - p) * 8)


def _hb(log, color=ORANGE) -> list:
    return [x for x in log["strokes"] if x[3] == color]


@needs_node
def test_the_50_percent_line_at_each_profiles_midpoint(stored, tmp_path):
    """Every profile, the outlines too: from where its lines start to where its POC's own line ends, at (high + low) / 2,
    orange, 1 wide, dashed, labelled HB 50% just after its end in the line's color and the TPO's font. Its color, width
    and style as set (a width out of range: 1); off: none. Extended: to where Extend POC would end it (ext_end)."""
    base = _chart(stored)
    ps = base["tpo"]["profiles"]
    runs = [base, {**base, "set": {**base["set"], "ShowHalfback": False}},
            {**base, "set": {**base["set"], "HalfbackColor": "#00ff00", "HalfbackWidth": 3, "HalfbackStyle": "Solid"}},
            {**base, "set": {**base["set"], "HalfbackStyle": "Dotted", "HalfbackWidth": 2}},
            {**base, "set": {**base["set"], "HalfbackWidth": 9, "HalfbackStyle": "Dash", "HalfbackColor": "orange"}},
            {**base, "set": {**base["set"], "ExtendHalfback": True}}]
    plain, off, styled, dotted, bad, ext = _drawn(tmp_path, *runs)
    want = []
    for p in ps:
        x1, x2 = _X(base, p["x0"]), _X(base, p["x0"] + p["cols"] * base["tpo"]["col"])
        want.append([x1, x2, _Y((p["hl"][0] + p["hl"][1]) / 2), ORANGE, 1, [2, 2]])
    assert _hb(plain["log"]) == want and len(want) == len(ps) > 6
    labels = [t for t in plain["log"]["texts"] if t[0] == "HB 50%"]
    assert labels == [["HB 50%", w[1] + 4, w[2], ORANGE, "10px Arial, sans-serif", "left", "middle"] for w in want]
    assert _hb(off["log"]) == [] and not any(t[0] == "HB 50%" for t in off["log"]["texts"])
    assert _hb(styled["log"], "rgba(0, 255, 0, 1)") == [[*w[:3], "rgba(0, 255, 0, 1)", 3, []] for w in want]
    assert _hb(dotted["log"]) == [[*w[:3], ORANGE, 2, [2, 4]] for w in want]
    assert _hb(bad["log"]) == want   # out of range or unknown: the defaults
    end = [max(p["x0"] + p["cols"] * base["tpo"]["col"], p["ext_end"]) if p["ext_end"] is not None else None for p in ps]
    assert _hb(ext["log"]) == [[w[0], _X(base, e) if e else w[1], *w[2:]] for w, e in zip(want, end)]
    last = [p for p in ps if not p["live"]][-1]
    assert last["ext_end"] == base["tpo"]["through"] + base["tpo"]["col"] and _hb(ext["log"])[-2][1] == _X(base, last["ext_end"])
    assert sum(1 for w, x in zip(want, _hb(ext["log"])) if x[1] > w[1]) >= 5   # the completed sessions' run on
    # an answer from before (no high and low): none
    old = {**base, "tpo": {**base["tpo"], "profiles": [{k: v for k, v in p.items() if k not in ("hl", "stats")} for p in ps]}}
    (gone,) = _drawn(tmp_path, old)
    assert _hb(gone["log"]) == [] and gone["log"]["texts"] == []


@needs_node
def test_the_stats_under_each_letter_profile(stored, tmp_path):
    """Under each profile with letters, at its bottom left (its lowest row's bottom, 4 px down, 12 px a line) in the TPO's
    font: Σ Vol, Δ Vol, Σ NT, Δ NT and Δ HL; the Δ lines in the chart's up and down colors by sign, the others in the Text
    Color; n/a where the data isn't there. None under the outlines. Each line its own box; Show Stats off: none. On the
    chart's background (bg): one see-through box behind them."""
    from chartsrv.tpo_service import TpoService as _  # noqa: F401
    base = _chart(stored)
    ps = base["tpo"]["profiles"]
    letters = [p for p in ps if p["mode"] == "L"]
    runs = [base, {**base, "set": {**base["set"], "ShowStats": False}},
            {**base, "set": {**base["set"], "StatsDeltaVolume": False, "StatsTrades": False}},
            {**base, "set": {**base["set"], **{k: False for k in STATS[1:]}}}, {**base, "bg": "rgba(34, 34, 34, 0.75)"},
            {**base, "set": {**base["set"], "TextColor": "#ffff00"}}]
    plain, off, some, none_on, backed, yellow = _drawn(tmp_path, *runs)
    white = "rgba(255, 255, 255, 0.9019607843137255)"

    def block(p, keys, text=white):
        st, hl = p["stats"], p["hl"]
        x, y0 = _X(base, p["x0"]), _Y(p["rows"][0][0] - p["step"] / 2)
        lines = {"StatsVolume": (f"Σ Vol: {_abbr(st['v'])}", text),
                 "StatsDeltaVolume": (f"Δ Vol: {'n/a' if st['dv'] is None else _abbr(st['dv'])}", _sign(st["dv"], text)),
                 "StatsTrades": (f"Σ NT: {'n/a' if st['n'] is None else _abbr(st['n'])}", text),
                 "StatsDeltaTrades": (f"Δ NT: {'n/a' if st['dn'] is None else _abbr(st['dn'])}", _sign(st["dn"], text)),
                 "StatsRange": (f"Δ HL: {hl[0] - hl[1]:.2f} ({round((hl[0] - hl[1]) / 0.25)})", text)}
        return [[lines[k][0], x, y0 + 4 + 12 * i, lines[k][1], "10px Arial, sans-serif", "left", "top"] for i, k in enumerate(keys)]

    stats = lambda log: [t for t in log["texts"] if t[0] != "HB 50%"]   # noqa: E731
    assert stats(plain["log"]) == [t for p in letters for t in block(p, STATS[1:])]
    assert len(letters) == 4 and any("n/a" in t[0] for t in stats(plain["log"]))
    assert any(t[3] == "#ff5252" for t in stats(plain["log"])) or any(t[3] == "#00b4ff" for t in stats(plain["log"]))
    assert stats(off["log"]) == [] and stats(none_on["log"]) == []
    assert stats(some["log"]) == [t for p in letters for t in block(p, ["StatsVolume", "StatsDeltaTrades", "StatsRange"])]
    assert stats(yellow["log"]) == [t for p in letters for t in block(p, STATS[1:], "rgba(255, 255, 0, 0.9019607843137255)")]
    assert plain["log"]["rects"] == [] and len(backed["log"]["rects"]) == 4 + len(ps)   # each block, each 50% label
    for p, r in zip(letters, [r for r in backed["log"]["rects"] if r[3] == 5 * 12 + 2]):
        lines = block(p, STATS[1:])
        assert r == [_X(base, p["x0"]) - 2, lines[0][2] - 2, 6 * max(len(t[0]) for t in lines) + 4, 62]


def _abbr(n: int) -> str:
    """tpoAbbr as the example has it: 438K, -3.7K, 1.23M."""
    import math
    a, sign = abs(n), "-" if n < 0 else ""
    if a < 1000:
        return f"{sign}{a}"

    def sig(x, most):
        d = max(0, min(most, 2 - math.floor(math.log10(x))))
        return f"{x:.{d}f}".rstrip("0").rstrip(".") if d else f"{x:.0f}"
    k = sig(a / 1e3, 1)
    return f"{sign}{k}K" if float(k) < 1000 else f"{sign}{sig(a / 1e6, 2)}M"


def _sign(v, text):
    return text if not v else "#00b4ff" if v > 0 else "#ff5252"


@needs_node
def test_numbers_are_abbreviated_as_the_example(tmp_path):
    base = {"tpo": {"profiles": [], "col": 1}, "bars": [], "set": DEFAULTS}
    ns = [0, 7, -244, 999, 1000, 1049, 3712, -3712, -5600, 9960, 45321, 99_950, 438_123, 410_000, 999_499, 999_500,
          1_234_567, -12_345_678, 123_456_789]
    (got,) = _drawn(tmp_path, {**base, "abbr": ns})
    assert got["abbr"] == ["0", "7", "-244", "999", "1K", "1K", "3.7K", "-3.7K", "-5.6K", "10K", "45.3K", "100K", "438K", "410K",
                           "999K", "1M", "1.23M", "-12.3M", "123M"]
    assert got["abbr"] == [_abbr(n) for n in ns]


@needs_node
def test_the_developing_profile_moves_as_it_trades(stored, tmp_path):
    """The developing profile's 50% line and Δ HL take the chart's own bars in its window as they trade: a new high on the
    forming bar moves the line there at once. A newer poll (/api/tpo/live, s.live) of its window gives its stats and high
    and low; an older one, or one of another window, is not used. The completed profiles stay as answered."""
    base = _chart(stored)
    ps = base["tpo"]["profiles"]
    live = ps[-1]
    hi, lo = live["hl"]
    up = json.loads(json.dumps(base))
    up["bars"][-1]["h"] = hi + 5        # the forming bar trades 5 points over the session's high
    after = {**up["bars"][-1], "t": live["win"][1]}
    beyond = {**up, "bars": [*up["bars"], {**after, "h": hi + 50}]}   # a bar past the window: not the session's
    poll = {"win": live["win"], "at": base["tpo"]["at"] + 60_000, "hl": [hi + 1, lo - 1],
            "stats": {"v": live["stats"]["v"] + 999, "dv": -12_345, "n": 5, "dn": 0, "approx": ["dv"]}}
    polled = {**base, "live": poll}
    older = {**base, "live": {**poll, "at": base["tpo"]["at"] - 1}}
    other = {**base, "live": {**poll, "win": [live["win"][0], live["win"][1] + 1_800_000]}}
    plain, moved, past, newer, old, elsewhere = _drawn(tmp_path, base, up, beyond, polled, older, other)
    assert plain["hl"][-1] == [hi, lo] and moved["hl"][-1] == [hi + 5, lo] and past["hl"][-1] == [hi + 5, lo]
    assert moved["hl"][:-1] == plain["hl"][:-1] == [p["hl"] for p in ps[:-1]]
    assert _hb(moved["log"])[-1][2] == _Y((hi + 5 + lo) / 2) == _hb(plain["log"])[-1][2] - 20
    rng = lambda r: [t[0] for t in r["log"]["texts"] if t[0].startswith("Δ HL")][-1]   # noqa: E731
    assert rng(moved) == f"Δ HL: {hi + 5 - lo:.2f} ({round((hi + 5 - lo) / 0.25)})"
    assert newer["hl"][-1] == [max(hi + 1, base["bars"][-1]["h"]), lo - 1]
    texts = [t for t in newer["log"]["texts"] if t[1] == _X(base, live["x0"])]
    assert [t[0] for t in texts][:4] == [f"Σ Vol: {_abbr(live['stats']['v'] + 999)}", "Δ Vol: ≈-12.3K", "Σ NT: 5", "Δ NT: 0"]
    assert texts[1][3] == "#ff5252" and texts[3][3] == "rgba(255, 255, 255, 0.9019607843137255)"
    assert old["hl"] == plain["hl"] and elsewhere["hl"] == plain["hl"] and old["log"]["texts"] == plain["log"]["texts"] == elsewhere["log"]["texts"]
    assert [t for t in newer["log"]["texts"] if t[1] != _X(base, live["x0"]) and t[0] != "HB 50%"] == \
        [t for t in plain["log"]["texts"] if t[1] != _X(base, live["x0"]) and t[0] != "HB 50%"]


@needs_node
def test_the_extended_50_percent_lines_get_tags(stored, tmp_path):
    """Extend 50% Line on: a tag at the price of each 50% line that runs on to the latest bar, the last completed
    session's and the developing one's (which moves as it trades), in the line's color with black or white text. Off
    (the default), or the line off: none."""
    base = _chart(stored)
    ps = base["tpo"]["profiles"]
    last, live = [p for p in ps if not p["live"]][-1], ps[-1]
    up = json.loads(json.dumps(base))
    up["bars"][-1]["h"] = live["hl"][0] + 5
    runs = [base, {**base, "set": {**base["set"], "ExtendHalfback": True}}, {**up, "set": {**base["set"], "ExtendHalfback": True}},
            {**base, "set": {**base["set"], "ExtendHalfback": True, "ShowHalfback": False}},
            {**base, "set": {**base["set"], "ExtendHalfback": True, "HalfbackColor": "#000080"}},
            {**base, "tpo": {**base["tpo"], "profiles": ps[:-1]}, "set": {**base["set"], "ExtendHalfback": True}}]
    off, on, moved, hidden, navy, done = _drawn(tmp_path, *runs)
    mid = lambda hl: (hl[0] + hl[1]) / 2   # noqa: E731
    assert off["tags"] == [] and hidden["tags"] == []
    assert on["tags"] == [{"price": mid(last["hl"]), "back": ORANGE, "text": "#000000"}, {"price": mid(live["hl"]), "back": ORANGE, "text": "#000000"}]
    assert [t["price"] for t in moved["tags"]] == [mid(last["hl"]), (live["hl"][0] + 5 + live["hl"][1]) / 2]
    assert {(t["back"], t["text"]) for t in navy["tags"]} == {("rgba(0, 0, 128, 1)", "#ffffff")}
    assert [t["price"] for t in done["tags"]] == [mid(last["hl"])]   # without Show Developing: the extended one alone



@needs_node
def test_the_tags_come_after_the_pocs_and_value_areas_and_stack_with_them(stored):
    """TpoPrimitive.priceAxisViews: the POCs' tags, the VAH and VAL's, then the 50% lines' (Extend 50% Line on), each at its
    price to the tick, in its line's color; stacked a whole tag apart from each other and an alert's a tick away."""
    from test_tpo_poc_axis import YELLOW, _tags
    c = _chart(stored, ShowValueArea=True, ExtendPoc=True, ExtendVa=True, ExtendHalfback=True)
    ps = c["tpo"]["profiles"]
    last, live = [p for p in ps if not p["live"]][-1], ps[-1]
    mids = [(p["hl"][0] + p["hl"][1]) / 2 for p in (last, live)]
    near = json.loads(json.dumps(c))
    near["tpo"]["profiles"][-1]["hl"] = [live["poc"] + 0.25, live["poc"] - 0.25]   # its 50% at its POC
    near["bars"] = [b for b in near["bars"] if b["t"] < live["win"][0]]           # (the chart's bars: none of its own yet)
    out = _tags(on=c, off={**c, "set": {**c["set"], "ExtendHalfback": False}}, near={**near, "near": live["poc"]})
    on = out["on"]
    assert [t["raw"] for t in on] == [(7100 - x) * 8 for x in (last["poc"], live["poc"], *last["va"], *live["va"], *mids)]
    assert [t["back"] for t in on] == [YELLOW] * 2 + ["rgba(0, 128, 128, 1)"] * 4 + [ORANGE] * 2
    js_round = lambda x: math.floor(x / 0.25 + 0.5) * 0.25   # noqa: E731  (Math.round: a half tick up, as every tag)
    assert [t["text"] for t in on[-2:]] == [f"{js_round(x):.2f}" for x in mids] and all(t["visible"] for t in on)
    assert [t["fg"] for t in on[-2:]] == ["#000000"] * 2 and len(out["off"]) == 6
    n, h = out["near_near"], out["near_near"]["height"]
    ys = sorted(n["mine"] + n["other"])
    assert len(n["mine"]) == 8 and all(b - a >= h - 1e-9 for a, b in zip(ys, ys[1:]))   # none over another


# ---- the page --------------------------------------------------------------------------------------------------------

def _weekdays(day, n):
    """day and the n - 1 weekdays before it, newest first."""
    out, d = [day], day
    while len(out) < n:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            out.append(d)
    return out


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    from amt_parity import synth
    from test_plus_price import _playwright, _sim_server
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("tpo_stats")
    shots = Path(os.environ.get("TPO_STATS_SHOTS") or tmp)
    shots.mkdir(parents=True, exist_ok=True)
    now = datetime.now(sessions.CT).replace(tzinfo=None, second=0, microsecond=0) - timedelta(minutes=3)
    bars = synth(12, 5, now)
    have = {b.t for b in bars}
    # the latest weekday before today with its whole session stored, and the three before it: replayed from its 11:30.
    # Its trades and the two days' before it stored with their sides (the oldest of them with a 10-minute gap fill at
    # 10:00), the fourth day's minutes as imported 1-minute bars
    whole = lambda d: all(epoch_ms(datetime(d.year, d.month, d.day, 8, 30) + timedelta(minutes=m)) in have for m in (0, 389))   # noqa: E731
    day = next(d for d in (now.date() - timedelta(days=k) for k in range(1, 9)) if d.weekday() < 5 and whole(d))
    days = _weekdays(day, 4)
    assert all(whole(d) for d in days)
    at = epoch_ms(datetime(day.year, day.month, day.day, 11, 30))
    gap = (epoch_ms(datetime(days[2].year, days[2].month, days[2].day, 10, 0)), epoch_ms(datetime(days[2].year, days[2].month, days[2].day, 10, 10)))
    with _sim_server(tmp / "data") as port:
        shift = 6900.0 - bars[-1].c   # ending where the simulator trades on
        moved = [Bar(t=b.t, o=b.o + shift, h=b.h + shift, l=b.l + shift, c=b.c + shift, v=b.v) for b in bars]
        st = _store(tmp / "data" / "chart.db", moved, set(days[:3]), gap)
        st.close()
        r = subprocess.run(["node", str(HERE / "tpo_stats_page.js"), str(port), str(shots), str(at)],
                           capture_output=True, text=True, timeout=600, check=False)
        st = Store(tmp / "data" / "chart.db")
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == [] and out["wrapped"]
    yield out, shots, st, days, gap
    st.close()


def _letters(a) -> list:
    return [p for p in a["profiles"] if p["mode"] == "L"]


def _texts(a, p) -> list:
    """The stats drawn under a profile: [text, color], top to bottom, as the page wrote them at its bottom left."""
    got = sorted((t for t in a["texts"] if t[1] == p["xL"] and t[0] != "HB 50%"), key=lambda t: t[2])
    assert all(t[2] == p["lowY"] + 4 + 12 * i and t[4] == "10px Arial, sans-serif" and t[5:] == ["left", "top"]
               for i, t in enumerate(got)), got
    return [[t[0], t[3]] for t in got]


def _session(st, days, gap, p):
    """What the page should show for a profile: the store's own sums over its window, as the rule has them: the replayed
    day and the one before exact, the one with the gap fill approximate (Δ Vol and Δ NT, scaled up), the oldest n/a."""
    w = _want(st, *p["win"])
    d = ct(p["win"][0]).date()
    if d in days[:2]:
        return {"v": w["v"], "dv": w["dv"], "n": w["n"], "dn": w["dn"], "approx": []}, w
    if d == days[2]:
        share = 1 - sum(x.v for x in w["minutes"] if gap[0] <= x.t < gap[1]) / w["v"]
        assert STATS_SHARE <= share < 1
        return {"v": w["v"], "dv": round(w["dv"] / share), "n": w["n"], "dn": round(w["dn"] / share), "approx": ["dv", "dn"]}, w
    return {"v": w["v"], "dv": None, "n": None, "dn": None, "approx": []}, w


def test_the_page_draws_the_stats_under_each_letter_profile(walk):
    out, shots, st, days, gap = walk
    assert out["saved"] == {"tab": {"ShowLive": True}, "ShowStats": True, "ShowHalfback": True, "ExtendHalfback": False,
                            "HalfbackColor": "#ffa500", "HalfbackWidth": 1, "HalfbackStyle": "Dashed", "lines": [True] * 5}
    a = out["polled"]
    ps = _letters(a)
    assert [ct(p["win"][0]).date() for p in ps] == days[::-1] and ps[-1]["live"]
    # the developing profile in replay: its bars to the replay clock (no forming bar), the poll's the same
    assert ps[-1]["win"][1] == a["at"] == a["through"] + a["col"] and a["live"]["win"] == ps[-1]["win"]
    assert a["live"]["stats"] == ps[-1]["stats"] and a["live"]["hl"] == ps[-1]["hl"] and a["live"]["at"] == a["at"]
    for p in ps:
        want, w = _session(st, days, gap, p)
        assert p["stats"] == want and p["hl"] == w["hl"], ct(p["win"][0])
        hl = p["hl"]
        lines = [f"Σ Vol: {_abbr(want['v'])}"] + [f"{lab}: {'n/a' if want[k] is None else ('≈' if k in want['approx'] else '') + _abbr(want[k])}"
                                                   for lab, k in (("Δ Vol", "dv"), ("Σ NT", "n"), ("Δ NT", "dn"))]
        lines.append(f"Δ HL: {hl[0] - hl[1]:.2f} ({round((hl[0] - hl[1]) / 0.25)})")
        assert [x[0] for x in p["lines"]] == lines
        if 0 <= p["xL"] <= 1400:
            got = _texts(a, p)
            assert [x[0] for x in got] == lines
            for (text, color), k in zip(got, ("v", "dv", "n", "dn", "hl")):
                v = want.get(k)
                assert color == ({1: "#00b4ff", -1: "#ff5252"}[(v > 0) - (v < 0)] if k in ("dv", "dn") and v else "rgba(255, 255, 255, 0.9)"), (text, color)
    assert sum(0 <= p["xL"] <= 1400 for p in ps) == 2   # the two sessions in the screenshot
    wide = out["wide"]
    assert all([x[0] for x in _texts(wide, p)] == [x[0] for x in p["lines"]] for p in _letters(wide))
    shown = [t[0] for t in wide["texts"]]
    assert any(t.startswith("Δ Vol: ≈") for t in shown) and "Δ Vol: n/a" in shown and "Σ NT: n/a" in shown
    for f in ("tpo_stats_two_sessions", "tpo_stats_four_sessions", "tpo_stats_closeup_1", "tpo_stats_closeup_2"):
        assert (shots / f"{f}.png").stat().st_size > 5_000, f


def test_the_page_draws_each_profiles_50_percent_line(walk):
    out, _, st, days, gap = walk
    a = out["polled"]
    drawn = [s for s in a["strokes"] if s[3] == "#ffa500"]
    shown = [p for p in a["profiles"] if p["hbY"] is not None and p["xL"] <= 1400 and p["pocEnd"] >= 0]
    assert drawn == [[p["xL"], p["pocEnd"], p["hbY"], "#ffa500", 1, [2, 2]] for p in shown] and len(drawn) >= 2
    for p in a["profiles"]:
        assert p["hl"] == _want(st, *p["win"])["hl"] and p["hlNow"] == p["hl"]
    # HB 50% just after each line's end in its color and the TPO's font, kept inside the pane (the developing one's ends
    # near the price axis)
    labels = [t for t in a["texts"] if t[0] == "HB 50%"]
    assert [(t[2], t[3], t[4], t[5], t[6]) for t in labels] == [(p["hbY"], "#ffa500", "10px Arial, sans-serif", "left", "middle") for p in shown]
    for t, p in zip(labels, shown):
        assert t[1] == min(p["pocEnd"] + 4, a["pane"] - a["hbWidth"] - 2) and t[1] + a["hbWidth"] <= a["pane"]


def test_its_settings_redraw_without_asking_the_server(walk):
    """Each a redraw of the same answer, no /api/tpo asked again: Show Stats off (no stats, the 50% lines stay), a line's
    box off (its line gone, the others moved up), Show 50% Line off (no line, no label), its color, width and style,
    and Extend 50% Line (the last completed session's to the latest bar, it and the developing one's tagged)."""
    out, shots, *_ = walk
    c = out["changes"]
    assert all(v["same"] for v in c.values()) and out["askedAgain"] == 0
    stats = lambda a: [t[0] for t in a["texts"] if t[0] != "HB 50%"]   # noqa: E731
    hb = lambda a, color="#ffa500": [s for s in a["strokes"] if s[3] == color]   # noqa: E731
    assert stats(c["statsOff"]) == [] and hb(c["statsOff"]) == hb(c["defaults"]) != []
    assert stats(c["noDeltaTrades"]) == [t for t in stats(c["defaults"]) if not t.startswith("Δ NT")]
    assert stats(c["onlyRange"]) == [t for t in stats(c["defaults"]) if t.startswith("Δ HL")] != []
    assert all(t[2] == p["lowY"] + 4 for p in _letters(c["onlyRange"]) for t in c["onlyRange"]["texts"] if t[1] == p["xL"] and t[0] != "HB 50%")
    assert hb(c["hbOff"]) == [] and not any(t[0] == "HB 50%" for t in c["hbOff"]["texts"]) and stats(c["hbOff"]) == stats(c["defaults"])
    base = hb(c["defaults"])
    assert hb(c["hbStyled"], "#00ff00") == [[*s[:3], "#00ff00", 3, []] for s in base]
    assert hb(c["hbDotted"]) == [[*s[:3], "#ffa500", 2, [2, 4]] for s in base]
    assert {t[3] for t in c["hbStyled"]["texts"] if t[0] == "HB 50%"} == {"#00ff00"}
    e = c["extended"]
    ps = e["profiles"]
    last, live = [p for p in ps if not p["live"]][-1], ps[-1]
    assert last["ext_end"] == e["through"] + e["col"] and last["extX"] == e["latest"]
    mine = [s for s in hb(e) if s[0] == last["xL"]]
    assert mine == [[last["xL"], max(last["pocEnd"], e["latest"]), last["hbY"], "#ffa500", 1, [2, 2]]]
    orange = [t for t in e["tags"] if t["back"] == "rgba(255, 165, 0, 1)"]
    mids = [(p["hl"][0] + p["hl"][1]) / 2 for p in (last, live)]
    assert [t["text"] for t in orange] == [f"{math.floor(x / 0.25 + 0.5) * 0.25:.2f}" for x in mids]
    assert all(t["visible"] and t["fg"] == "#000000" for t in orange)
    assert not any(t["back"] == "rgba(255, 165, 0, 1)" for t in c["extendedOff"]["tags"] + c["defaults"]["tags"])
    assert (shots / "tpo_stats_extended.png").stat().st_size > 20_000


def test_a_replay_step_moves_the_developing_stats_and_50_percent_line(walk):
    out, shots, st, days, gap = walk
    before, after = _letters(out["polled"])[-1], _letters(out["stepped"])[-1]
    assert after["live"] and after["win"][0] == before["win"][0] and after["win"][1] == before["win"][1] + 1_800_000
    w = _want(st, *after["win"])
    assert after["stats"] == {"v": w["v"], "dv": w["dv"], "n": w["n"], "dn": w["dn"], "approx": []} and after["hl"] == w["hl"]
    assert after["stats"]["v"] > before["stats"]["v"] and after["stats"]["n"] > before["stats"]["n"]
    s = out["stepped"]
    assert [x for x in s["strokes"] if x[3] == "#ffa500" and x[0] == after["xL"]] == [[after["xL"], after["pocEnd"], after["hbY"], "#ffa500", 1, [2, 2]]]
    assert [x[0] for x in _texts(s, after)] == [x[0] for x in after["lines"]]


def test_the_dialog_has_the_groups_after_visuals(walk):
    out, shots, *_ = walk
    groups = [g["group"] for g in out["dialog"]]
    assert groups == ["Session", "History", "Visuals", "Stats", "Halfback (50% Line)"]
    rows = {g["group"]: g["rows"] for g in out["dialog"]}
    assert [r["name"] for r in rows["Stats"]] == STATS and [r["name"] for r in rows["Halfback (50% Line)"]] == HB
    assert [r["value"] for r in rows["Stats"]] == [True] * 6
    assert [r["value"] for r in rows["Halfback (50% Line)"]] == [True, "#ffa500", "1", "Dashed", False]
    assert [r["label"] for r in rows["Stats"]][:2] == ["Show Stats", "Σ Vol (Total Volume)"]
    assert (shots / "tpo_stats_settings.png").stat().st_size > 20_000
