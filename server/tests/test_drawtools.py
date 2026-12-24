"""The newer drawing tools on the server: what is stored of each (drawings.py), how a contract roll moves them
(roll_shift.py), and the range volume profile (range_vp.py, /api/range-profile): its rows, POC and value area against
the app's own Periodic and Session profiles, trades and 1-minute bars, sessions, rolls, replay, live trades and a
range that runs until a close."""
import asyncio
import importlib.util
import json
import logging
import random
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chartsrv import bars as bars_mod
from chartsrv import drawings, ib_history, range_vp, sessions, vp
from chartsrv import roll_shift as rs
from chartsrv.config import Instrument
from chartsrv.models import Bar, Tick
from chartsrv.store import Store, iter_bars_1m
from chartsrv.vp_service import SvpState, svp_job
from test_review_fixes import build_market

ROOT = Path(__file__).resolve().parents[2]
CT = sessions.CT
ES = Instrument("ES", "E-mini", 0.25, 50, "ES")
MINUTE = 60_000


def ms(text: str) -> int:
    """"2026-12-16T08:30" (or with seconds) on Chicago's clock, epoch ms."""
    return int(datetime.fromisoformat(text).replace(tzinfo=CT).timestamp() * 1000)


T0, T1 = ms("2026-12-16T08:30"), ms("2026-12-16T15:00")


def pts(n: int, p: float = 6850.0) -> list:
    return [{"t": T0 + i * MINUTE, "p": p + i * 0.25} for i in range(n)]


# ---- 1: what is stored ------------------------------------------------------------------------------------------------
FRVP = {"volMode": "total", "rowsLayout": "rows", "rowSize": 200, "vaPercent": 68, "vaMethod": "tv", "data": "auto",
        "rollShift": True, "follow": False, "color": "#2962ff", "outColor": "#505561", "downColor": "#9c27b0",
        "outDownColor": "#404551", "fillOpacity": 60, "profWidth": 40, "side": "left", "behind": True, "showPoc": True,
        "pocColor": "#ff9800", "showVa": True, "vaColor": "#5b9cf6", "width": 1, "dash": "solid", "extendPoc": True,
        "extendVa": True, "extendTo": "touch", "labels": True, "showPrice": True, "text": ""}
STYLES = {"frvp": (2, FRVP),
          "brush": (3, {"color": "#2962ff", "width": 2, "dash": "solid"}),
          "highlight": (3, {"color": "#f5d04a", "thick": 14, "fillOpacity": 35}),
          "ellipse": (2, {"color": "#9c27b0", "width": 1, "dash": "solid", "fill": "#9c27b0", "fillOpacity": 15, "text": ""}),
          "callout": (2, {"color": "#ffffff", "fill": "#2962ff", "fillOpacity": 90, "fontSize": 14, "text": "Failed auction\nbelow 6840"}),
          "pitchfork": (3, {"color": "#2962ff", "midColor": "#f23645", "width": 1, "dash": "solid", "levels": [0.5, 1],
                            "fillOpacity": 8, "fork": "mschiff"}),
          "path": (4, {"color": "#2962ff", "width": 2, "dash": "solid", "arrowEnd": True, "text": ""})}


@pytest.mark.parametrize("kind", STYLES)
def test_each_new_type_is_stored_with_its_points_and_style(kind):
    n, style = STYLES[kind]
    d = drawings.clean({"type": kind, "pts": pts(n), "style": {**style, "locked": True, "tab": "tab1"}}, "a")
    assert d["type"] == kind and d["pts"] == pts(n) and d["style"] == {**style, "locked": True, "tab": "tab1"}
    assert d["alert"] == {"on": False, "direction": "cross", "repeat": False}
    with pytest.raises(ValueError, match="alerts go on"):
        drawings.clean({"type": kind, "pts": pts(n), "style": style, "alert": {"on": True, "direction": "cross"}}, "a")


def test_how_many_points_each_takes():
    for kind, lo, hi in (("brush", 2, 400), ("highlight", 2, 400), ("path", 2, 100)):
        for n in (lo, hi):
            assert len(drawings.clean({"type": kind, "pts": pts(n)}, "a")["pts"]) == n
        for n in (lo - 1, hi + 1):
            with pytest.raises(ValueError, match=f"{kind} needs {lo} to {hi} points"):
                drawings.clean({"type": kind, "pts": pts(n)}, "a")
    for kind, n in (("frvp", 2), ("ellipse", 2), ("callout", 2), ("pitchfork", 3), ("trend", 2), ("channel", 3)):
        for bad in (n - 1, n + 1):
            with pytest.raises(ValueError, match=rf"{kind} needs {n} point\(s\)"):   # the old types' words too
                drawings.clean({"type": kind, "pts": pts(bad)}, "a")


def test_a_range_starts_before_it_ends_and_may_end_later_than_now():
    far = ms("2030-01-04T15:00")
    d = drawings.clean({"type": "frvp", "pts": [{"t": T0, "p": 1.0}, {"t": far, "p": 1.0}], "style": {"follow": True}}, "a")
    assert d["pts"][1]["t"] == far
    for a, b in ((T1, T0), (T0, T0)):
        with pytest.raises(ValueError, match="a range starts before it ends"):
            drawings.clean({"type": "frvp", "pts": [{"t": a, "p": 1.0}, {"t": b, "p": 1.0}]}, "a")
    drawings.clean({"type": "ellipse", "pts": [{"t": T1, "p": 1.0}, {"t": T0, "p": 1.0}]}, "a")   # the others: any order


@pytest.mark.parametrize("key,bad", [
    ("thick", [3, 61, 14.5, "14"]), ("fork", ["inside", None]), ("midColor", ["red"]), ("outColor", ["#12345"]),
    ("downColor", [1]), ("outDownColor", ["blue"]), ("pocColor", [""]), ("vaColor", ["#gggggg"]),
    ("arrowEnd", [1]), ("follow", ["yes"]), ("rollShift", [0]), ("behind", [None]), ("showPoc", [1]), ("showVa", ["x"]),
    ("extendPoc", [1]), ("extendVa", [1]), ("labels", [1]), ("volMode", ["bidask"]), ("rowsLayout", ["NumberOfRows"]),
    ("vaMethod", ["classic"]), ("data", ["trades"]), ("extendTo", ["never"]), ("side", ["middle", ["left"]]),
    ("rowSize", [0, 5001, 24.5]), ("vaPercent", [0, 101, 68.5]), ("profWidth", [0, 101])])
def test_a_bad_style_value_is_refused(key, bad):
    for v in bad:
        with pytest.raises(ValueError, match=f"bad style {key}$"):
            drawings.clean({"type": "frvp", "pts": [{"t": T0, "p": 1.0}, {"t": T1, "p": 1.0}], "style": {key: v}}, "a")


def test_the_code_before_reads_a_database_with_the_new_drawings_in_it(tmp_path):
    """Going back to the old code: it lists what is stored as it is, and takes the old types' rows back unchanged."""
    r = subprocess.run(["git", "show", "e2fe305:server/chartsrv/drawings.py"], cwd=ROOT, capture_output=True, text=True, check=False)
    if r.returncode:
        pytest.skip("not the repository this was written in")
    f = tmp_path / "drawings_before.py"
    f.write_text(r.stdout)
    spec = importlib.util.spec_from_file_location("chartsrv.drawings_before", f)
    before = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(before)
    st = Store(tmp_path / "chart.db")
    line = drawings.clean({"type": "trend", "pts": pts(2), "style": {"color": "#2962ff", "extendRight": True},
                           "alert": {"on": True, "direction": "above"}}, "line")
    st.put_drawing("ES", line)
    st.put_drawing("ES", drawings.clean({"type": "frvp", "pts": [{"t": T0, "p": 1.0}, {"t": T1, "p": 1.0}], "style": FRVP}, "vp"))
    got = {d["id"]: d for d in st.list_drawings("ES")}
    again = before.clean({k: got["line"][k] for k in ("type", "pts", "style", "alert")}, "line")
    assert {**again, "updated": 0} == {**line, "updated": 0}
    with pytest.raises(ValueError, match="type must be one of"):   # an edit of a new one is refused, and it stays stored
        before.clean({k: got["vp"][k] for k in ("type", "pts", "style", "alert")}, "vp")
    assert got["vp"]["style"] == FRVP
    st.close()


# ---- 10 (the dialog's part): the Roll dialog lists and moves them -------------------------------------------------------
ROLL_AT = ms("2026-12-14T17:00:01")


def _all_types() -> list:
    out = []
    for kind, (n, style) in STYLES.items():
        d = drawings.clean({"type": kind, "pts": [{"t": ms("2026-12-10T10:00") + i * MINUTE, "p": 6850.0 + i} for i in range(n)], "style": style}, kind)
        out.append({**d, "updated": ms("2026-12-10T10:00")})
    return out


def test_the_roll_dialog_lists_each_new_type():
    r = rs.new_record("ES 12-26", "ES 03-27", ROLL_AT)
    got = {x["id"]: x for x in rs.rows(_all_types(), r, "full", 60.25, ES.round)}
    assert "frvp" not in got                                   # its prices come from the data
    assert {k: x["ticked"] for k, x in got.items()} == {"pitchfork": True, "ellipse": False, "callout": False, "path": False,
                                                       "brush": False, "highlight": False}
    assert got["path"]["before"] == [6850.0, 6851.0, 6852.0, 6853.0] and got["path"]["after"][0] == 6910.25


def test_a_strokes_points_move_as_they_were_drawn_and_come_back(tmp_path):
    """400 points between ticks: the dialog has its highest and lowest price only, the move keeps its shape, the undo
    puts back every point."""
    st = Store(tmp_path / "chart.db")
    rs.put_record(st, "ES", rs.new_record("ES 12-26", "ES 03-27", ROLL_AT))
    stroke = [{"t": T0 - 5 * 86_400_000 + i * 1000, "p": round(6850 + (i % 40) * 0.13, 4)} for i in range(400)]
    d = {**drawings.clean({"type": "brush", "pts": stroke, "style": STYLES["brush"][1]}, "s"), "updated": ms("2026-12-10T10:00")}
    fork = _all_types()[5]
    have = {x["id"]: x for x in (d, fork)}
    row = next(x for x in rs.rows(list(have.values()), rs.record_of(st, "ES"), "full", 60.25, ES.round) if x["id"] == "s")
    assert row["before"] == [6855.0, 6850.0] and row["after"] == [6915.25, 6910.25]
    put, gone = (lambda x: have.__setitem__(x["id"], x)), []
    rs.apply(st, "ES", list(have.values()), ["s", "pitchfork"], "full", 60.25, True, ES.round, put, gone.append)
    assert [p["p"] for p in have["s"]["pts"]] == [pytest.approx(p["p"] + 60.25, abs=1e-9) for p in stroke]
    assert [p["p"] for p in have["pitchfork"]["pts"]] == [6910.25, 6911.25, 6912.25]
    assert have["s-r2612"]["style"]["locked"] and have["s-r2612"]["pts"] == stroke        # the old one kept
    drawings.clean({k: have["s-r2612"][k] for k in ("type", "pts", "style", "alert")}, "s-r2612")
    rs.undo(st, "ES", list(have.values()), put, gone.append)
    assert have["s"]["pts"] == stroke and have["pitchfork"]["pts"] == fork["pts"] and sorted(gone) == ["pitchfork-r2612", "s-r2612"]
    st.close()


# ---- E1 to E4: the profile's rows, POC and value area --------------------------------------------------------------------
E1 = [(0, 100.00, 100.50, 30, True), (1, 100.25, 100.75, 60, False), (2, 100.50, 100.50, 40, True)]   # minute, low, high, volume, up
E2 = [(100.00, 5), (100.25, 3), (100.25, 2), (100.00, 4), (100.00, 1), (100.50, 6)]


def bar(t, low, high, v, up):
    return Bar(t=t, o=low if up else high, h=high, l=low, c=high if up else low, v=v)


def e1_state(at_least):
    st = range_vp.RangeState(T0, 0.25, (True, 200, 70.0, at_least))
    st.feed([bar(T0 + i * MINUTE, low, high, v, up) for i, low, high, v, up in E1])
    return st.series.current.snapshot()


def test_e1_from_bars():
    s = e1_state(False)
    assert [[r[0], r[1], round(r[2], 9), round(r[3], 9)] for r in s["rows"]] == [[400, 400, 10, 0], [401, 401, 10, 20], [402, 402, 50, 20], [403, 403, 0, 20]]
    assert (s["total"], s["poc"], s["vah"], s["val"]) == (130, 100.50, 100.50, 100.50) and s["va_volume"] == pytest.approx(70)
    least = e1_state(True)
    assert (least["val"], least["vah"]) == (100.25, 100.50) and least["va_volume"] == pytest.approx(100)
    assert [round(r[2] - r[3], 9) for r in s["rows"]] == [10, -10, 30, -20]


def test_e2_from_trades_and_a_minute_with_a_bar_only():
    st = SvpState(T0, T1, False)
    for i, (p, v) in enumerate(E2):
        st.add(p, v, T0 + i, 0.25)
    assert st.ticks == {400: [5, 5], 401: [5, 0], 402: [6, 0]}
    get = lambda at_least: range_vp.rows_of(st.ticks, 0.25, True, 200, 68.0, at_least)   # noqa: E731
    s = get(False)
    assert (s["total"], s["poc"], s["vah"], s["val"]) == (21, 100.00, 100.00, 100.00)
    assert get(True)["vah"] == 100.25
    st.add_bar(T0 + MINUTE, 100.25, 100.50, 100.25, 100.50, 8, 0.25)
    assert st.ticks == {400: [5, 5], 401: [9, 0], 402: [10, 0]} and st.approx == 1
    s = get(False)
    assert (s["total"], s["poc"], s["vah"], s["va_volume"]) == (29, 100.00, 100.25, 19)   # a tie of 10: the lower
    s = get(True)
    assert (s["vah"], s["va_volume"]) == (100.50, 29)


def test_e3_a_roll_joined_and_not():
    joined, apart = {}, {}
    old, new = {27360: [10.0, 0.0]}, {27601: [10.0, 0.0]}   # 6840.00 just before, 6900.25 just after: +60.25 is 241 ticks
    for into, n in ((joined, 241), (apart, 0)):
        range_vp.add_ticks(into, old, n)
        range_vp.add_ticks(into, new)
    s = range_vp.rows_of(joined, 0.25, True, 200, 68.0, False)
    assert [r[:2] for r in s["rows"]] == [[27601, 27601]] and (s["total"], s["poc"]) == (20, 6900.25)
    s = range_vp.rows_of(apart, 0.25, False, 1, 68.0, False)
    assert (len(s["rows"]), s["poc"], s["vah"], s["val"]) == (242, 6840.00, 6900.00, 6840.00)   # the empty rows inside
    assert old == {27360: [10.0, 0.0]}


@pytest.mark.parametrize("span,size,tpr,rows", [(120, 24, 5, 24), (130, 24, 5, 26), (121, 200, 1, 121), (500, 200, 3, 167), (301, 200, 2, 151)])
def test_e4_ticks_per_row(span, size, tpr, rows):
    s = range_vp.rows_of({1000: [1.0, 0.0], 1000 + span - 1: [1.0, 0.0]}, 0.25, True, size, 68.0, False)
    assert (s["ticks_per_row"], len(s["rows"]), s["capped"]) == (tpr, rows, False)


def test_rows_past_the_cap_get_taller():
    s = range_vp.rows_of({0: [1.0, 0.0], 50_000: [1.0, 2.0]}, 0.25, False, 1, 68.0, False)
    assert s["capped"] and s["ticks_per_row"] == 3 and len(s["rows"]) <= vp.MAX_ROWS and s["total"] == 4
    assert range_vp.rows_of({}, 0.25, True, 200, 68.0, False) == {"rows": []}


# ---- the service: a market with stored trades and minutes, its clock the test's ---------------------------------------------
class Clock:
    def __init__(self, monkeypatch):
        self.ms = ms("2026-12-19T11:00")   # a Saturday
        monkeypatch.setattr(time, "time", lambda: self.ms / 1000)

    def to(self, text: str) -> int:
        self.ms = ms(text)
        return self.ms


@pytest.fixture
def clock(monkeypatch):
    return Clock(monkeypatch)


@pytest.fixture
def m(tmp_path, monkeypatch, clock):
    monkeypatch.setenv("CHART_WORKERS", "0")
    market, _ = build_market(tmp_path, monkeypatch)
    sessions.set_calendar(json.loads((ROOT / "config/holidays.json").read_text()))
    return market


def walk(start: str, end: str, seed: int = 1, price: float = 6850.0, bars_only=lambda i: False, group="equity"):
    """Trades and 1-minute bars of a random walk while CME is open, [start, end): one to five trades a minute, the bar
    theirs; bars_only(i): minute i stored as a bar without its trades."""
    rng, p, trades, minutes = random.Random(seed), round(price / 0.25), [], []
    t, i = ms(start), 0
    while t < ms(end):
        if sessions.is_open(t, group):
            mine = []
            for k in range(rng.randint(1, 5)):
                p += rng.choice((-3, -2, -1, 0, 0, 1, 2, 3))
                mine.append(Tick("ES", t + k * 10_000 + rng.randint(0, 9_999), p * 0.25, rng.randint(1, 40), rng.choice((1, -1))))
            px = [x.price for x in mine]
            minutes.append(Bar(t=t, o=px[0], h=max(px), l=min(px), c=px[-1], v=sum(x.size for x in mine)))
            if not bars_only(i):
                trades += mine
            i += 1
        t += MINUTE
    return trades, minutes


def put(m, trades, minutes, symbol="ES"):
    m.store.write([Tick(symbol, x.ts, x.price, x.size, x.side) for x in trades], [(symbol, b) for b in minutes])


def ask(m, start, end, **kw):
    a, b = (ms(x) if isinstance(x, str) else x for x in (start, end))
    return asyncio.run(m.range_vp.get(kw.pop("symbol", "ES"), a, b, **kw))


def numbers(r):
    return {k: r[k] for k in ("rows", "poc", "vah", "val", "total")}


# ---- 2: the worked examples through the service -------------------------------------------------------------------------------
def test_the_worked_examples_through_the_service(m):
    put(m, [], [bar(T0 + i * MINUTE, low, high, v, up) for i, low, high, v, up in E1])
    r = ask(m, T0, T1, data="bars", percent=70)
    assert r["rows"] == [[400, 400, 10, 0], [401, 401, 10, 20], [402, 402, 50, 20], [403, 403, 0, 20]]
    assert (r["total"], r["poc"], r["vah"], r["val"], r["va_volume"], r["source"], r["max"], r["max_delta"]) == (130, 100.5, 100.5, 100.5, 70, "bars", 70, 30)
    r = ask(m, T0, T1, data="bars", percent=70, at_least=True)
    assert (r["vah"], r["val"], r["va_volume"]) == (100.5, 100.25, 100)
    # E2, a day later: trades; then a second minute with its bar only
    d = 86_400_000
    put(m, [Tick("ES", T0 + d + i, p, v, 1) for i, (p, v) in enumerate(E2)], [bar(T0 + d, 100.0, 100.5, 21, True)])
    r = ask(m, T0 + d, T0 + d + MINUTE)
    assert (r["total"], r["poc"], r["vah"], r["val"], r["source"], r["minutes"]) == (21, 100, 100, 100, "trades", 0)
    assert [x[2:] for x in r["rows"]] == [[5, 5], [5, 0], [6, 0]]
    assert ask(m, T0 + d, T0 + d + MINUTE, at_least=True)["vah"] == 100.25
    put(m, [], [Bar(t=T0 + d + MINUTE, o=100.25, h=100.5, l=100.25, c=100.5, v=8)])
    r = ask(m, T0 + d, T1 + d)
    assert (r["total"], r["poc"], r["vah"], r["va_volume"], r["source"], r["minutes"]) == (29, 100, 100.25, 19, "mixed", 1)
    r = ask(m, T0 + d, T1 + d, at_least=True)
    assert (r["vah"], r["va_volume"]) == (100.5, 29)
    # a minute of bars only is no trade counted: said as such
    r = ask(m, T0 + d + MINUTE, T1 + d)
    assert (r["source"], r["minutes"], r["total"]) == ("bars", 1, 8)


# ---- 3 and 4: the same numbers as the profiles beside it ----------------------------------------------------------------------
@pytest.mark.parametrize("rth", [False, True])
def test_a_day_from_bars_is_the_periodic_profiles_day(m, rth):
    put(m, *walk("2026-12-13T17:00", "2026-12-18T16:00", 3))
    day = ms("2026-12-15T17:00")   # Wednesday's session
    for by_rows, size in ((True, 200), (True, 24), (False, 1), (False, 4)):
        for at_least in (False, True):
            for pct in (68.0, 70.0):
                s = {"Period": "Daily", "PeriodMultiplier": 1, "ProfilesToKeep": 5, "RowsLayout": "NumberOfRows" if by_rows else "TicksPerRow",
                     "RowSize": size, "ValueAreaPercent": pct, "ValueAreaMethod": "AtLeastTarget" if at_least else "TradingViewStyle"}
                p = next(x for x in asyncio.run(m.vp.get("pvp", "ES", given=s, rth=rth))["profiles"] if x["start"] == day)
                r = ask(m, day, "2026-12-16T16:00", data="bars", by_rows=by_rows, size=size, percent=pct, at_least=at_least, rth=rth)
                keys = ("rows", "poc", "vah", "val", "poc_i", "vah_i", "val_i", "low_edge", "high_edge", "max", "max_delta", "tpr", "capped")
                assert {k: r[k] for k in keys} == {k: p[k] for k in keys} and len(p["rows"]) > 10


@pytest.mark.parametrize("rth", [False, True])
def test_a_window_from_trades_is_the_session_profiles(m, rth):
    """08:30 to 15:00 with every 7th minute stored as a bar only: per tick, up and down, and the levels."""
    put(m, *walk("2026-12-15T17:00", "2026-12-16T16:00", 4, bars_only=lambda i: i % 7 == 0))
    for at_least in (False, True):
        s = {"SessionStart": "08:30", "SessionEnd": "15:00", "SessionsToKeep": 1, "TicksPerRow": 1, "ValueAreaPercent": 68.0,
             "ValueAreaMethod": "AtLeastTarget" if at_least else "TradingViewStyle"}
        p, = asyncio.run(m.vp.get("prof", "ES", given=s, rth=rth))["sessions"]
        r = ask(m, T0, T1, by_rows=False, size=1, at_least=at_least, rth=rth)
        assert [[a, up, down] for a, _, up, down in r["rows"] if up or down] == p["rows"]
        assert [r[k] for k in ("poc", "vah", "val", "max")] == [p[k] for k in ("poc", "vah", "val", "max")]
        assert r["source"] == "mixed" and r["minutes"] == p["approx"] == 56 and r["exact"]


# ---- 5: whole bars hold exactly their volume, on every timeframe -----------------------------------------------------------------
@pytest.mark.parametrize("spec", ["1m", "5m", "1h", "2h", "1D", "1W"])
@pytest.mark.parametrize("rth", [False, True])
def test_the_total_is_the_bars_volume(m, spec, rth, clock):
    """Across weekends, Thanksgiving's halt and the early close after it, MLK Day (its 12:00 halt counts toward
    Tuesday's daily bar), and the change to winter time. A daily or longer bar's range starts at the close of the bar
    before (drawtools.js startOf): its stamp is the open of the day it counts toward."""
    clock.to("2027-02-06T11:00")
    inst, rng = m.instruments["ES"], random.Random(7)
    for a, b, seed in (("2026-10-30T08:00", "2026-11-03T16:00", 1), ("2026-11-24T17:00", "2026-12-01T16:00", 2), ("2027-01-14T17:00", "2027-01-21T16:00", 3)):
        trades, minutes = walk(a, b, seed)
        put(m, trades, minutes)
        ser = bars_mod.make_series(bars_mod.parse_spec(spec), 0.25, 2, 10_000, inst.rth, False, rth, "equity")
        ends = []   # when each bar's last minute ended
        for x in minutes:
            ser.on_bar(x)
            ends = [*ends[:len(ser.bars) - 1], x.t + MINUTE] if not rth or range_vp.RthClock(inst.rth).day(x.t) is not None else ends
        bars = list(ser.bars)
        assert len(bars) == len(ends) and len(bars) >= 2
        cal = spec in ("1D", "1W")
        picks = {(0, len(bars) - 1), (len(bars) // 2, len(bars) // 2)} | {tuple(sorted(rng.sample(range(len(bars)), 2))) for _ in range(6)}
        for i, k in picks:
            start = ends[i - 1] if cal and i else bars[i].t if not cal else ms(a)
            end = min(ends[k], bars[k + 1].t) if k + 1 < len(bars) else ends[k]
            want = sum(x.v for x in bars[i:k + 1])
            for data in ("auto", "bars"):
                r = ask(m, start, end, data=data, rth=rth)
                assert r["total"] == want, (spec, rth, i, k, data)
                assert sum(x[2] + x[3] for x in r["rows"]) == pytest.approx(want, abs=1)


def test_e5_a_holidays_daily_bar(m, clock):
    """Tuesday Jan 19 2027's ES bar holds Sunday 17:00 to Monday's 12:00 halt too: from Friday's close it is all there,
    from the bar's own stamp only Tuesday's."""
    clock.to("2027-01-20T11:00")
    trades, minutes = walk("2027-01-14T17:00", "2027-01-19T16:00", 5)
    put(m, trades, minutes)
    ser = bars_mod.make_series(bars_mod.parse_spec("1D"), 0.25, 2, 10, ("08:30", "15:00"), False, False, "equity")
    for x in minutes:
        ser.on_bar(x)
    fri, tue = ser.bars
    assert tue.t == ms("2027-01-18T17:00")
    assert ask(m, "2027-01-15T16:00", "2027-01-19T16:00")["total"] == tue.v > ask(m, tue.t, "2027-01-19T16:00")["total"] > 0


# ---- 6: parts, and what is kept -----------------------------------------------------------------------------------------------------
def jobs_of(monkeypatch):
    done, run = [], range_vp.workers.run

    async def counted(kind, fn, *args):
        done.append(fn.__name__)
        return await run(kind, fn, *args)
    monkeypatch.setattr(range_vp.workers, "run", counted)
    return done


def test_a_range_over_three_sessions_is_their_sum_and_is_counted_once(m, monkeypatch):
    put(m, *walk("2026-12-13T17:00", "2026-12-17T16:00", 6, bars_only=lambda i: i % 50 == 0))
    days = [("2026-12-13T17:00", "2026-12-14T16:00"), ("2026-12-14T17:00", "2026-12-15T16:00"), ("2026-12-15T17:00", "2026-12-16T16:00")]
    done = jobs_of(monkeypatch)
    r = ask(m, days[0][0], days[2][1], by_rows=False, size=1)
    assert done == ["part_job"] * 3 and r["sessions"] == 3 and r["exact"] and r["settled"]
    want = {}
    for a, b in days:
        st, = svp_job(m.store.path, "ES", [(ms(a), ms(b))], m.store.max_tick_rowid(), 0.25)
        range_vp.add_ticks(want, st.ticks)
    assert {x[0]: x[2:] for x in r["rows"] if x[2] or x[3]} == {k: [round(up, 4), round(down, 4)] for k, (up, down) in want.items()}
    done.clear()
    assert ask(m, days[0][0], days[2][1], by_rows=False, size=1) == r and done == []
    # what it kept is what the Session profile keeps of the same windows
    mine = dict(m.store.db.execute("SELECT key, data FROM vp_cache"))
    assert sorted(mine) == [f"svp2|ES|{ms(a)}|{ms(b)}|0.25" for a, b in days]
    with m.store.db:
        m.store.db.execute("DELETE FROM vp_cache")
    asyncio.run(m.vp.get("prof", "ES", given={"SessionStart": "17:00", "SessionEnd": "16:00", "SessionsToKeep": 4}))
    svp = dict(m.store.db.execute("SELECT key, data FROM vp_cache WHERE key NOT LIKE '%|1|68.0|%' AND data LIKE '%ticks%'"))
    assert {k: svp[k] for k in mine} == mine
    # its edges inside sessions: the parts in memory, whole sessions from what is kept
    done.clear()
    r = ask(m, "2026-12-14T08:30", "2026-12-16T12:00")
    assert done == ["part_job"] * 2 and len(m.range_vp.parts) == 2
    done.clear()
    assert ask(m, "2026-12-14T08:30", "2026-12-16T12:00") == r and done == []


def test_real_worker_processes_give_the_same(m, monkeypatch):
    """The jobs' answers cross to another process and back (pickled), trades and more minutes than the loop reads."""
    put(m, *walk("2026-12-13T17:00", "2026-12-17T16:00", 6, bars_only=lambda i: i % 50 == 0))
    here = [ask(m, "2026-12-14T09:00", "2026-12-17T12:00", data=d, rth=rth) for d in ("auto", "bars") for rth in (False, True)]
    monkeypatch.setenv("CHART_WORKERS", "1")
    m.range_vp = range_vp.RangeProfiles(m)
    with m.store.db:
        m.store.db.execute("DELETE FROM vp_cache")
    done = jobs_of(monkeypatch)
    try:
        assert [ask(m, "2026-12-14T09:00", "2026-12-17T12:00", data=d, rth=rth) for d in ("auto", "bars") for rth in (False, True)] == here
        assert done == ["part_job"] * 8 + ["build_minutes"] * 2
    finally:
        range_vp.workers.shutdown(wait=True)


def test_pages_that_ask_for_the_same_range_at_once_count_it_once(m, monkeypatch):
    """A new drawing goes to every open chart of its symbol, and each asks for it."""
    put(m, *walk("2026-12-13T17:00", "2026-12-17T16:00", 6))
    done = jobs_of(monkeypatch)

    async def four():
        return await asyncio.gather(*(m.range_vp.get("ES", ms("2026-12-14T09:00"), ms("2026-12-17T12:00")) for _ in range(4)))
    a, *others = asyncio.run(four())
    assert done == ["part_job"] * 4 and a["sessions"] == 4 and all(b == a for b in others)   # four sessions, each read once


def test_nothing_is_kept_of_a_count_the_history_changed_under(m, monkeypatch):
    """A gap fill lands while a session is counted: answered, not kept, and the next ask has the new history."""
    trades, minutes = walk("2026-12-15T17:00", "2026-12-16T16:00", 8)
    put(m, trades, minutes)
    run = range_vp.workers.run

    async def filled(kind, fn, *args):
        got = await run(kind, fn, *args)
        monkeypatch.setattr(range_vp.workers, "run", run)
        put(m, [Tick("ES", T0 + 5, 6000.0, 7, 1)], [])
        m.vp.forget("ES")
        return got
    monkeypatch.setattr(range_vp.workers, "run", filled)
    was = ask(m, "2026-12-15T17:00", "2026-12-16T16:00")
    assert m.store.db.execute("SELECT COUNT(*) FROM vp_cache").fetchone()[0] == 0
    now = ask(m, "2026-12-15T17:00", "2026-12-16T16:00")
    assert now["total"] == was["total"] + 7 and now["rows"][0][0] == 24_000


def test_a_weekend_and_an_empty_range(m):
    put(m, *walk("2026-12-11T08:00", "2026-12-14T12:00", 9))
    r = ask(m, "2026-12-11T17:00", "2026-12-13T17:00")
    assert r["rows"] == [] and r["poc"] is None and r["total"] == 0 and r["sessions"] == 0 and r["settled"]
    assert ask(m, "2026-12-11T10:00", "2026-12-14T10:00")["sessions"] == 2
    old = ask(m, "2020-01-02T10:00", "2026-12-11T09:00")   # begins before what is stored
    assert old["from"] == ms("2026-12-11T08:00") and old["total"] > 0 and r["from"] is None


def test_an_end_inside_the_minute_its_session_opens_in(m):
    """A tick chart's range that ends where the evening's first bar begins: half a second into 17:00, before any trade
    of it. That minute's stored bar is the trades' after the end, so none of it counts; a trade later, only that trade."""
    a, o = ms("2026-12-15T15:55"), ms("2026-12-15T17:00")
    put(m, [Tick("ES", a + i * 1000, 6850.0, 10, 1) for i in range(10)] + [Tick("ES", o + 500 + i * 100, 6860.0 + i % 3, 50, 1) for i in range(10)],
        [bar(a, 6850, 6850, 100, True), bar(o, 6860, 6862, 500, True)])
    day = ask(m, a, "2026-12-15T16:00")
    r = ask(m, a, o + 500)
    assert (day["total"], day["vah"]) == (100, 6850.0) and numbers(r) == numbers(day) and (r["source"], r["minutes"]) == ("trades", 0)
    assert ask(m, a, o + 501)["total"] == 150 and ask(m, a, o + MINUTE)["total"] == 600
    with m.store.db:
        m.store.db.execute("DELETE FROM ticks WHERE ts >= ?", (o,))   # no trade stored of that minute: its bar is all there is of it
    m.vp.forget("ES")
    assert ask(m, a, o + 500)["minutes"] == 1


# ---- 7 and 8: live, and until a close -------------------------------------------------------------------------------------------------
def fresh(m, *a, **kw):
    """The same ask of a service that has built nothing."""
    was, m.range_vp = m.range_vp, range_vp.RangeProfiles(m)
    try:
        return ask(m, *a, **kw)
    finally:
        m.range_vp = was


def test_an_open_range_grows_with_the_trades_stored_since(m, clock, monkeypatch):
    trades, minutes = walk("2026-12-16T08:00", "2026-12-16T16:00", 10)
    now = clock.to("2026-12-16T10:32")
    at = lambda t: ([x for x in trades if x.ts < t], [b for b in minutes if b.t + MINUTE <= t])   # noqa: E731
    put(m, *at(now))
    done = jobs_of(monkeypatch)
    first = ask(m, T0, None)
    assert first["end"] is None and not first["settled"] and first["source"] == "trades" and done == ["part_job"]
    total = sum(x.size for x in trades if T0 <= x.ts < now)
    assert first["total"] == total
    for step in ("2026-12-16T10:32:30", "2026-12-16T10:35", "2026-12-16T11:05:10"):
        was, now = now, clock.to(step)
        more = [x for x in trades if was <= x.ts < now]
        put(m, more, [b for b in minutes if was < b.t + MINUTE <= now])
        r = ask(m, T0, None)
        assert r["total"] == sum(x.size for x in trades if T0 <= x.ts < now) and numbers(r) == numbers(fresh(m, T0, None))
    late = Tick("ES", now - 40_000, trades[0].price + 500, 9, 1)   # stored after others that came later
    put(m, [late], [])
    r = ask(m, T0, None)
    assert r["rows"][-1][1] == round(late.price / 0.25) and r["total"] == fresh(m, T0, None)["total"]
    assert done.count("part_job") == 5   # the first ask and the four fresh ones: the open range itself was read once


def test_a_following_range_goes_on_into_the_next_session(m, clock):
    trades, minutes = walk("2026-12-16T08:00", "2026-12-17T10:00", 11)
    for step in ("2026-12-16T15:59", "2026-12-16T16:30", "2026-12-16T17:00", "2026-12-16T17:03", "2026-12-17T09:00"):
        now = clock.to(step)
        with m.store.db:
            m.store.db.execute("DELETE FROM ticks")
            m.store.db.execute("DELETE FROM bars_1m")
        m.vp.forget("ES")
        put(m, [x for x in trades if x.ts < now], [b for b in minutes if b.t < now])
        r = ask(m, T0, None)
        assert r["total"] == sum(x.size for x in trades if T0 <= x.ts < now) and r["sessions"] == (1 if now <= ms("2026-12-16T17:00") else 2)


def test_a_range_until_the_close(m, clock):
    """08:30 until 15:00, drawn at 10:30: it grows until then and stops: a trade at 15:00:00.000 and all after it never
    count, one stamped 14:59:59.900 and stored half a minute later does. Settled two minutes after its end, with its
    touches. Then it is the range 08:30 to 15:00 drawn afterwards."""
    trades, minutes = walk("2026-12-16T08:00", "2026-12-16T16:00", 12)
    trades = [x for x in trades if not T1 - 1000 < x.ts < T1 + 1000]
    seen = 0

    def go(step, extra=()):
        nonlocal seen
        now = clock.to(step)
        put(m, sorted([x for x in trades if seen <= x.ts < now] + list(extra), key=lambda x: x.ts), [b for b in minutes if seen < b.t + MINUTE <= now])
        seen = now
        return ask(m, T0, T1)
    a = go("2026-12-16T10:30:00")
    b = go("2026-12-16T14:59:59")
    c = go("2026-12-16T15:00:05", [Tick("ES", T1, 9000.0, 1000, 1)])
    assert [x["settled"] for x in (a, b, c)] == [False] * 3 and a["total"] < b["total"] and set(c["touch"].values()) == {None}
    put(m, [Tick("ES", T1 - 100, 5000.0, 3, 1)], [])   # in the trades' queue when 15:00 struck
    seen = clock.to("2026-12-16T15:00:30")
    d = ask(m, T0, T1)
    assert d["total"] == c["total"] + 3 and d["rows"][0][0] == 20_000
    e = go("2026-12-16T15:02:10")
    assert e["settled"] and e["total"] == d["total"] == sum(x.size for x in trades if T0 <= x.ts < T1) + 3 and e["exact"]
    assert e["rows"][-1][1] < 36_000                       # not the 9000.00 of 15:00:00
    held = {k: next((b.t + MINUTE for b in minutes if T1 <= b.t < clock.ms - MINUTE and b.l <= e[k] <= b.h), None) for k in ("poc", "vah", "val")}
    assert e["touch"] == held
    assert numbers(e) == numbers(fresh(m, T0, T1)) and ask(m, T0, T1, have=e["sig"]) == {"same": True, "sig": e["sig"]}


# ---- 9: how many sessions' trades --------------------------------------------------------------------------------------------------------
def test_auto_counts_trades_up_to_ten_sessions(m, monkeypatch):
    put(m, *walk("2026-12-01T17:00", "2026-12-18T16:00", 13, bars_only=lambda i: i % 3 == 0))
    ten = ask(m, "2026-12-03T17:00", "2026-12-17T16:00")
    assert (ten["sessions"], ten["over"], ten["source"]) == (10, False, "mixed")
    eleven = ask(m, "2026-12-03T17:00", "2026-12-18T16:00")
    assert (eleven["sessions"], eleven["over"], eleven["source"], eleven["minutes"]) == (11, True, "bars", 0)
    assert numbers(eleven) == numbers(ask(m, "2026-12-03T17:00", "2026-12-18T16:00", data="bars"))
    assert not ask(m, "2026-12-03T17:00", "2026-12-17T16:00", data="bars")["over"]
    day = sum(b.v for b in iter_bars_1m(m.store.path, "ES", ms("2026-12-03T17:00"), ms("2026-12-17T16:00")))
    assert ten["total"] == day


def test_sessions_are_counted_where_they_trade(m, clock):
    """Ten daily bars of an RTH chart: their range starts at the close of the bar before, on an evening that chart does not
    count. Ten sessions, from trades, as the same days dragged over on its 5m chart; one bar is one session. The hours
    after its last close are no session of it either; a holiday's regular hours, cut short, are one, Christmas Day is none."""
    put(m, *walk("2026-12-01T17:00", "2026-12-18T16:00", 13))
    ten = ask(m, "2026-12-03T15:00", "2026-12-17T15:00", rth=True)
    assert (ten["sessions"], ten["over"], ten["source"], ten["begun"]) == (10, False, "trades", ms("2026-12-04T08:30"))
    assert numbers(ten) == numbers(ask(m, "2026-12-04T08:30", "2026-12-17T15:00", rth=True)) == numbers(ask(m, "2026-12-04T08:30", "2026-12-17T20:00", rth=True))
    sessions_of = lambda a, b, **kw: ask(m, a, b, rth=True, **kw)["sessions"]   # noqa: E731
    assert sessions_of("2026-12-16T15:00", "2026-12-17T15:00") == 1 and sessions_of("2026-12-04T08:30", "2026-12-17T20:00") == 10
    assert ask(m, "2026-12-03T15:00", "2026-12-18T15:00", rth=True)["over"]                       # eleven
    assert sessions_of("2026-12-17T15:00", "2026-12-18T15:00", until=ms("2026-12-18T07:00")) == 0   # its bar not open yet
    put(m, *walk("2026-11-24T17:00", "2026-11-30T16:00", 14))
    assert sessions_of("2026-11-25T15:00", "2026-11-27T12:15") == 2                               # Thanksgiving's and the day after's
    clock.to("2026-12-29T11:00")
    put(m, *walk("2026-12-18T17:00", "2026-12-28T16:00", 15))
    for rth, a, b in ((True, "2026-12-11T15:00", "2026-12-28T15:00"), (False, "2026-12-11T16:00", "2026-12-28T16:00")):
        r = ask(m, a, b, rth=rth)
        assert (r["sessions"], r["source"]) == (10, "trades"), rth


# ---- 10: contract rolls ----------------------------------------------------------------------------------------------------------------------
def roll(m, spread=60.25, at=ROLL_AT, prev=ms("2026-09-14T17:00:02")):
    rs.put_record(m.store, "ES", {**rs.new_record("ES 12-26", "ES 03-27", at, prev), "spread": spread})
    m.vp.forget("ES")


@pytest.mark.parametrize("data", ["auto", "bars"])
def test_a_roll_joins_the_old_contracts_part_to_the_new_ones(m, data):
    """E3 around Monday's 17:00 roll: 10 at 6840.00 in the last minute before it, 10 at 6900.25 in the first after."""
    a, b = ms("2026-12-14T15:59"), ms("2026-12-14T17:00")
    put(m, [Tick("ES", a + 5, 6840.0, 10, 1), Tick("ES", b + 900, 6900.25, 10, 1)], [bar(a, 6840, 6840, 10, True), bar(b, 6900.25, 6900.25, 10, True)])
    whole = (a - MINUTE, b + 5 * MINUTE)
    r = ask(m, *whole, data=data)
    assert r["roll"] is None and not r["two_contracts"] and len(r["rows"]) == 242     # no roll recorded
    roll(m, None)
    r = ask(m, *whole, data=data)
    assert r["roll"] is None and r["two_contracts"] and (r["poc"], r["vah"], r["val"]) == (6840.0, 6900.0, 6840.0)   # no spread yet
    roll(m)
    r = ask(m, *whole, data=data)
    assert [x[:2] for x in r["rows"]] == [[27601, 27601]] and r["total"] == 20 and not r["two_contracts"]
    assert r["roll"] == {"spread": 60.25, "since": ms("2026-09-14T17:00"), "at": b, "part": True, "label": "12-26"}
    r = ask(m, *whole, data=data, roll=False)
    assert r["roll"] is None and r["two_contracts"] and len(r["rows"]) == 242
    # all on the old contract: all of it up by the spread, or as charted; all on the new one: nothing to move
    r = ask(m, a - MINUTE, a + MINUTE, data=data)
    assert r["poc"] == 6900.25 and r["roll"]["part"] is False and not r["two_contracts"]
    r = ask(m, a - MINUTE, a + MINUTE, data=data, roll=False)
    assert r["poc"] == 6840.0 and r["roll"] is None and not r["two_contracts"]
    r = ask(m, b, b + MINUTE, data=data)
    assert r["poc"] == 6900.25 and r["roll"] is None and r["total"] == 10
    # begun before the old contract was charted: an older one is in it, so as charted
    roll(m, prev=a - 2 * MINUTE)
    assert ask(m, a - 5 * MINUTE, b + MINUTE, data=data)["two_contracts"]
    assert ask(m, a - 2 * MINUTE, b + MINUTE, data=data)["roll"]["part"]


def test_a_roll_in_the_middle_of_a_minute_counts_nothing_twice(m):
    """The contract changes at 10:00:20: the trades before it move, those after don't, and a minute with a bar only is
    counted once, as the new contract's."""
    at = ms("2026-12-14T10:00:20")
    t = ms("2026-12-14T10:00")
    put(m, [Tick("ES", t + 5_000, 6840.0, 3, 1), Tick("ES", t + 30_000, 6900.25, 4, 1)], [bar(t, 6840, 6900.25, 7, True), bar(t + MINUTE, 6900.25, 6900.25, 5, True)])
    roll(m, at=at)
    r = ask(m, t - 10 * MINUTE, t + 10 * MINUTE)
    assert r["total"] == 12 and [x[:2] for x in r["rows"]] == [[27601, 27601]] and r["minutes"] == 1
    with m.store.db:
        m.store.db.execute("DELETE FROM ticks")
    m.vp.forget("ES")
    r = ask(m, t - 10 * MINUTE, t + 10 * MINUTE)
    assert r["total"] == 12 and r["minutes"] == 2 and r["source"] == "bars"


def hourly(m):
    """One trade an hour, 10 each: the old contract at 6840.00 from Sep 14 17:00, the new one at 6900.25 from Dec 14 17:00."""
    t, trades, minutes = ms("2026-09-14T17:00"), [], []
    while t < ms("2026-12-18T16:00"):
        if sessions.is_open(t, "equity"):
            p = 6900.25 if t >= ms("2026-12-14T17:00") else 6840.0
            trades.append(Tick("ES", t + 900, p, 10, 1))
            minutes.append(bar(t, p, p, 10, True))
        t += 60 * MINUTE
    put(m, trades, minutes)


@pytest.mark.parametrize("close,rth", [("16:00", False), ("15:00", True)])
def test_a_daily_chart_s_range_from_a_contracts_first_bar(m, close, rth):
    """A daily bar starts at the close of the one before (drawtools.js startOf), an hour before its contract's first
    trade (on an RTH chart, that evening and night): nothing trades in between, so it is that contract's from its start."""
    hourly(m)
    roll(m)
    day = lambda d: f"{d}T{close}"   # noqa: E731
    whole = ask(m, day("2026-09-14"), day("2026-12-18"), rth=rth)                        # from the old one's first bar to now
    assert whole["over"] and [r[:2] for r in whole["rows"]] == [[27601, 27601]] and whole["poc"] == 6900.25
    assert whole["roll"]["part"] and not whole["two_contracts"]
    if not rth:
        assert numbers(whole) == numbers(ask(m, "2026-09-14T17:00", day("2026-12-18")))      # the same bars picked on a 1h chart
    for data in ("auto", "bars"):
        first = ask(m, day("2026-09-14"), day("2026-09-15"), rth=rth, data=data)
        assert first["poc"] == 6900.25 and first["roll"]["part"] is False                     # as the next daily bar
        for shift in (True, False):                                                            # the new one's first bar: all its own
            new = ask(m, day("2026-12-14"), day("2026-12-15"), rth=rth, data=data, roll=shift)
            assert (new["poc"], len(new["rows"]), new["roll"], new["two_contracts"]) == (6900.25, 1, None, False)
        both = ask(m, day("2026-12-11"), day("2026-12-15"), rth=rth, data=data)              # over the roll: joined, or said
        assert both["roll"]["part"] and len(both["rows"]) == 1
        assert ask(m, day("2026-12-11"), day("2026-12-15"), rth=rth, data=data, roll=False)["two_contracts"]
        before = ask(m, day("2026-09-11"), day("2026-09-15"), rth=rth, data=data)            # a bar before it: an older contract's
        assert before["roll"] is None and before["poc"] == 6840.0


def test_a_roll_over_a_weekend_and_a_daily_bar_that_starts_on_friday(m):
    sunday = ms("2026-12-13T17:00")
    put(m, [], [bar(ms("2026-12-11T15:59"), 6840, 6840, 10, True), bar(sunday, 6900.25, 6900.25, 10, True)])
    roll(m, at=sunday + 700)
    for data in ("auto", "bars"):
        r = ask(m, "2026-12-11T16:00", "2026-12-14T16:00", data=data)
        assert r["total"] == 10 and r["roll"] is None and not r["two_contracts"] and r["begun"] == sunday
        r = ask(m, "2026-12-10T16:00", "2026-12-14T16:00", data=data)
        assert r["total"] == 20 and r["roll"]["part"] and len(r["rows"]) == 1


# ---- 11: bar replay -------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("data", ["auto", "bars"])
def test_a_replay_counts_to_its_clocks_minute(m, data):
    trades, minutes = walk("2026-12-16T08:00", "2026-12-16T16:00", 14)
    at = ms("2026-12-16T10:35")
    trades.append(Tick("ES", at, 9000.0, 5000, 1))   # in the clock's minute: not yet
    trades.sort(key=lambda x: x.ts)
    k = next(i for i, b in enumerate(minutes) if b.t == at)
    minutes[k] = Bar(t=at, o=minutes[k].o, h=9000.0, l=minutes[k].l, c=minutes[k].c, v=minutes[k].v + 5000)
    put(m, trades, minutes)
    vol = lambda a, b: sum(x.size for x in trades if a <= x.ts < b)   # noqa: E731
    for end in (None, T1):   # it goes on, or until the close
        r = ask(m, T0, end, data=data, until=at + 20_000, rid="c1")
        assert r["total"] == vol(T0, at) and not r["settled"] and r["rows"][-1][1] < 36_000 and r["touch"]["poc"] is None
        on = ask(m, T0, end, data=data, until=at + 2 * MINUTE, rid="c1")      # played on
        assert on["total"] == vol(T0, at + 2 * MINUTE) and on["rows"][-1][1] >= 35_999
        back = ask(m, T0, end, data=data, until=at, rid="c1")                 # gone back
        assert back["total"] == vol(T0, at) and numbers(back) == numbers(r)
    closed = ask(m, T0, "2026-12-16T10:00", data=data, until=at, rid="c1")   # ended by the clock: whole, and settled
    assert closed["settled"] and closed["total"] == vol(T0, ms("2026-12-16T10:00"))
    assert ask(m, "2026-12-16T11:00", T1, data=data, until=at, rid="c1")["rows"] == []   # not begun
    after = ask(m, T0, T1, data=data, until=T1, rid="c1")
    assert after["settled"] and after["total"] == vol(T0, T1)


def test_a_replays_range_that_ended_inside_its_clocks_minute(m):
    """A tick or seconds chart's: over at 10:33:30 with the clock at 10:33:45. Its trades count to its very end, at once,
    and none from after the clock; settled, as that end is over. A 1-minute bar holds more of that minute than the clock has
    seen, so from bars, or of a minute with a bar only, it is what the minutes before gave until that one is over."""
    trades = [Tick("ES", T0 + i * 700, 6850 + (i * 7 % 23) * 0.25, 1 + i % 5, 1) for i in range(2000)]
    minutes = [bar(T0 + k * MINUTE, 6850, 6855.5, sum(x.size for x in trades if x.ts // MINUTE == T0 // MINUTE + k), True) for k in range(24)]
    put(m, trades, minutes)
    vol = lambda a, b: sum(x.size for x in trades if a <= x.ts < b)   # noqa: E731
    a, rng = T0 + 40_000, random.Random(2)
    ends = [(T0 + 3 * MINUTE + 30_000, T0 + 3 * MINUTE + 45_000)] + [(e, e + rng.choice((0, 1, 9_000))) for e in (T0 + 2 * MINUTE + rng.randrange(1, 15 * MINUTE) for _ in range(12))]
    for k, (end, clock_) in enumerate(ends):
        r = ask(m, a, end, until=clock_, rid=f"c{k}")
        assert r["total"] == vol(a, end) and r["settled"] and r["exact"] and r["source"] == "trades" and set(r["touch"].values()) == {None}, k
        assert numbers(r) == numbers(ask(m, a, end)) == numbers(ask(m, a, end, until=end + 9 * MINUTE, rid="later"))
    end, clock_ = ends[0]
    before = ask(m, a, end, until=end - 5_000, rid="c0")                     # the clock before its end: to that clock's minute
    assert before["total"] == vol(a, T0 + 3 * MINUTE) and not before["settled"]
    assert ask(m, a, end, until=clock_, rid="c0")["total"] == vol(a, end)    # played on past it
    for kw in ({"data": "bars"}, {}):                                        # from bars; then with no trade stored of its last minute
        r = ask(m, a, end, until=clock_, rid="b", **kw)
        assert r["total"] == vol(T0 + MINUTE, T0 + 3 * MINUTE) + (0 if kw else vol(a, T0 + MINUTE)) and not r["settled"], kw
        r = ask(m, a, end, until=T0 + 4 * MINUTE, rid="b", **kw)
        assert r["total"] == vol(T0 + MINUTE, T0 + 4 * MINUTE) + (0 if kw else vol(a, T0 + MINUTE)) and r["settled"], kw
        with m.store.db:
            m.store.db.execute("DELETE FROM ticks WHERE ts >= ? AND ts < ?", (T0 + 3 * MINUTE, T0 + 4 * MINUTE))
        m.vp.forget("ES")


def test_a_replays_touch_is_not_from_after_its_clock(m):
    put(m, [], [bar(T0, 100, 100, 10, True), bar(T0 + 5 * MINUTE, 101, 102, 1, True), bar(T0 + 9 * MINUTE, 99, 101, 1, True)])
    ask_at = lambda k: ask(m, T0, T0 + MINUTE, until=T0 + k * MINUTE, rid="x")["touch"]["poc"]   # noqa: E731
    assert [ask_at(k) for k in (1, 8, 9, 10)] == [None, None, None, T0 + 10 * MINUTE]


# ---- 12: a gap fill, quick, have ----------------------------------------------------------------------------------------------------------------------
def test_quick_have_and_a_gap_fill(m, monkeypatch):
    trades, minutes = walk("2026-12-15T17:00", "2026-12-16T16:00", 15)
    put(m, trades, minutes)
    done = jobs_of(monkeypatch)
    est = ask(m, T0, T1, quick=True)
    assert est["exact"] is False and est["source"] == "bars" and done == []
    assert numbers(est) == numbers(ask(m, T0, T1, data="bars"))
    exact = ask(m, T0, T1)
    assert exact["exact"] and exact["source"] == "trades" and exact["total"] == est["total"] and done == ["part_job"]
    assert ask(m, T0, T1, quick=True) == exact and len(done) == 1             # counted: at once
    assert ask(m, T0, T1, have=exact["sig"]) == {"same": True, "sig": exact["sig"]}
    assert ask(m, T0, T1, have="0" * 12) == exact and ask(m, T0, T1, data="bars", quick=True)["exact"]
    put(m, [Tick("ES", T0 + 3, 6000.0, 11, 1)], [])
    assert ask(m, T0, T1) == exact                                             # nothing said its history changed
    m.history_changed("ES")
    assert ask(m, T0, T1, quick=True)["exact"] is False
    assert ask(m, T0, T1)["total"] == exact["total"] + 11


# ---- 13: where price came back ------------------------------------------------------------------------------------------------------------------------------
def test_the_first_minute_after_it_that_holds_each_level(m):
    day = 86_400_000
    put(m, [], [bar(T0 + i * MINUTE, low, high, v, up) for i, low, high, v, up in E1]
        + [bar(T1 + 60 * MINUTE + 5 * MINUTE, 100.5, 101, 1, True), bar(T1 + 4 * 60 * MINUTE, 100, 100.25, 1, True), bar(T0 + day, 99, 100.5, 1, True)])
    r = ask(m, T0, T1, data="bars", percent=70, at_least=True)
    assert (r["poc"], r["vah"], r["val"]) == (100.5, 100.5, 100.25)
    evening = T1 + 4 * 60 * MINUTE + MINUTE
    assert r["touch"] == {"poc": T1 + 66 * MINUTE, "vah": T1 + 66 * MINUTE, "val": evening}
    r = ask(m, T0, T1, data="bars", percent=70, at_least=True, rth=True)       # an RTH chart: the next day's regular hours
    assert r["touch"] == dict.fromkeys(("poc", "vah", "val"), T0 + day + MINUTE)
    assert set(ask(m, T0, T1, data="bars", percent=70, until=T1 + MINUTE)["touch"].values()) == {None}


def test_a_touch_across_a_roll_is_read_on_the_new_contracts_prices(m, clock):
    a, b = ms("2026-12-14T09:00"), ms("2026-12-14T17:00")
    put(m, [], [bar(a, 6840, 6840, 10, True), bar(a + 60 * MINUTE, 6850, 6851, 1, True), bar(b + MINUTE, 6840, 6841, 1, True),
                bar(b + 9 * MINUTE, 6900, 6901, 1, True)])
    roll(m)
    assert ask(m, a, a + MINUTE)["touch"]["poc"] == b + 10 * MINUTE            # 6900.25 on the new one: not 17:01's 6840
    put(m, [], [bar(a + 120 * MINUTE, 6839, 6841, 1, True)])
    assert ask(m, a, a + MINUTE)["touch"]["poc"] == a + 121 * MINUTE           # the old one's own prices, moved alike
    assert ask(m, a, a + MINUTE, roll=False)["touch"]["poc"] == a + 121 * MINUTE


# ---- 14: free-data charts ----------------------------------------------------------------------------------------------------------------------------------------
def test_a_free_data_chart_is_profiled_from_its_own_bars(m, monkeypatch):
    t = [ms(f"2026-12-{d}T08:30") for d in (14, 15, 16)]
    bars = [{"t": x, "o": 500.0, "h": 500.02, "l": 500.0, "c": 500.02 if i else 499.0, "v": 300 * (i + 1)} for i, x in enumerate(t)]
    asked = []

    async def fake(sym, spec, rth=True):
        asked.append((sym, spec, rth))
        return {"bars": bars, "tick": 0.01}
    monkeypatch.setattr(m.ext, "bars", fake)
    r = ask(m, t[0], t[2], symbol="SPY", spec="1D", rth=True)
    assert asked == [("SPY", "1D", True)] and r["source"] == "chart" and r["tick"] == 0.01 and r["exact"]
    assert r["rows"] == [[50000, 50000, 200, 100], [50001, 50001, 200, 100], [50002, 50002, 200, 100]] and r["total"] == 900
    assert r["touch"]["poc"] == t[2] and ask(m, t[0], None, symbol="SPY", spec="1D")["total"] == 1800
    assert r["ibkr"] is False

    async def from_ibkr(sym, spec, rth=True):
        return {"bars": bars, "tick": 0.01, "ibkr": True}
    monkeypatch.setattr(m.ext, "bars", from_ibkr)                    # the chart's bars from Interactive Brokers: it says so
    assert ask(m, t[0], t[2], symbol="SPY", spec="1D", rth=True)["ibkr"] is True


def test_a_stock_with_ibkr_history_from_its_tiers(m, monkeypatch):
    """SPY's minutes of one day, a 30-minute bar and a daily bar of the days before, as ib_history stored them."""
    day = {d: ib_history.ny_open(datetime(2026, 12, d).date()) for d in (14, 15, 16, 17)}
    db = m.store.db
    with db:
        db.execute("INSERT INTO bars_coarse VALUES ('SPY','1d',?,500,502,500,502,3000,1,'ibkr')", (day[14],))
        db.execute("INSERT INTO bars_coarse VALUES ('SPY','30m',?,502,503,502,502,400,1,'ibkr')", (ms("2026-12-15T09:00"),))
        db.execute("INSERT INTO bars_1m VALUES ('SPY',?,503,503,503,503,50,NULL,NULL,1)", (ms("2026-12-16T09:00"),))
        db.execute("INSERT INTO bars_1m VALUES ('SPY',?,503,503,503,503,7,NULL,NULL,1)", (ms("2026-12-16T05:00"),))   # pre-market
        for size, a, b in (("1d", 14, 15), ("30m", 15, 16), ("1m", 16, 17)):
            db.execute("INSERT INTO bars_source VALUES ('SPY',?,'ibkr',?,NULL,1.0,0)", (size, json.dumps([[day[a], day[b]]])))
    monkeypatch.setattr(m.ibhist, "can", lambda sym: sym == "SPY")
    monkeypatch.setattr(m.ibhist, "status", lambda sym: {"state": "ready"})
    wanted = []
    monkeypatch.setattr(m.ibhist, "asked", lambda sym, kind, s: wanted.append((sym, kind, s["SessionsToKeep"])))
    r = ask(m, day[14], day[17], symbol="SPY", spec="5m")
    assert r["source"] == "tiers" and r["ibkr"] is True and r["total"] == 3457 and r["ib"] == {"state": "ready"} and r["tick"] == 1.0
    assert ask(m, day[14], day[17], symbol="SPY", spec="5m", rth=True)["total"] == 3450
    ask(m, day[16], day[17], symbol="SPY")
    assert wanted[0] == ("SPY", "range", wanted[-1][2]) and wanted[-1][2] >= 4       # the farthest asked, never less


# ---- the route, and 16: the module broken --------------------------------------------------------------------------------------------------------------------------------
@pytest.fixture
def client(tmp_path, monkeypatch, clock):
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_FEED", "none")
    monkeypatch.setenv("CHART_WORKERS", "0")
    from chartsrv.app import app
    return app


def test_the_route(client):
    q = lambda c, **kw: c.get("/api/range-profile", params={"symbol": "ES", "start": T0, "end": T1, **kw})   # noqa: E731
    with TestClient(client) as c:
        m = client.state.market
        c.portal.call(put, m, *walk("2026-12-15T17:00", "2026-12-16T16:00", 16))
        r = q(c)
        assert r.status_code == 200 and r.json()["source"] == "trades" and len(r.json()["sig"]) == 12
        assert q(c, layout="ticks", size=4, va=70, method="least", data="bars", rth=True, roll=False).json()["tpr"] == 4
        assert q(c, have=r.json()["sig"]).json() == {"same": True, "sig": r.json()["sig"]}
        assert q(c, start=T0 + 0.02).json()["total"] == r.json()["total"]
        for kw, code, says in (({"end": T0}, 400, "starts before it ends"), ({"start": T0 - 11 * 366 * 86_400_000}, 400, "at most 10 years"),
                               ({"start": "nan"}, 400, "epoch ms"), ({"end": "inf"}, 400, "epoch ms"), ({"size": 0}, 422, ""), ({"va": 101}, 422, ""),
                               ({"layout": "NumberOfRows"}, 422, ""), ({"symbol": "VIXM/VIXY"}, 400, "no volume on this chart"),
                               ({"symbol": "FRED:DGS10"}, 400, "no volume on this chart"), ({"symbol": "A B C"}, 404, "unknown symbol")):
            got = q(c, **kw)
            assert got.status_code == code and says in str(got.json()["detail"]), (kw, got.text)
        assert c.get("/api/vp/pvp", params={"symbol": "ES"}).status_code == 200


def test_a_source_that_is_down_is_a_503(client, monkeypatch):
    from chartsrv.feeds.fred import SourceDown

    async def down(sym, spec, rth=True):
        raise SourceDown("Yahoo did not answer (ConnectError)")

    async def none(sym, spec, rth=True):
        raise ValueError("Yahoo has no QQQX")
    with TestClient(client) as c:
        for f, code in ((down, 503), (none, 400)):
            monkeypatch.setattr(client.state.market.ext, "bars", f)
            r = c.get("/api/range-profile", params={"symbol": "QQQX", "start": T0, "end": T1, "spec": "1D"})
            assert r.status_code == code and "Yahoo" in r.json()["detail"]


@pytest.mark.parametrize("broken", ["import", "construct"])
def test_the_server_runs_without_the_module(client, monkeypatch, caplog, broken):
    if broken == "import":
        monkeypatch.setitem(sys.modules, "chartsrv.range_vp", None)
    else:
        def bad(self, market):
            raise RuntimeError("no room")
        monkeypatch.setattr(range_vp.RangeProfiles, "__init__", bad)
    with caplog.at_level(logging.ERROR), TestClient(client) as c:
        assert client.state.market.range_vp is None
        assert sum("range volume profiles not loaded" in x.getMessage() for x in caplog.records) == 1
        r = c.get("/api/range-profile", params={"symbol": "ES", "start": T0})
        assert r.status_code == 503 and "the server's log says why" in r.json()["detail"]
        assert c.get("/api/vp/pvp", params={"symbol": "ES"}).status_code == 200
        d = {"type": "frvp", "pts": [{"t": T0, "p": 1.0}, {"t": T1, "p": 1.0}], "style": FRVP}
        assert c.put("/api/drawings/ES/vp1", json=d).status_code == 200                  # it is still stored and shown
