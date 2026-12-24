"""Opening range and session levels: the levels (web/studies.js orCompute, orPeriods; chartsrv/orng.py, the server's
twin for alerts) against a hand computation on fixed 1-minute bars: window high, low, mid and extensions; RTH, Globex
(a Sunday's 17:00 open) and clock-time windows; CL's and GC's own RTH opens; Thanksgiving's halt, the Nov 27 early close
and a closed day (Christmas); an RTH chart's minutes; the prior session's close; the prior week and month. The chart
and the server must give the same numbers on the same bars, and an alert fires at the chart's line. The page itself is
test_orng_page.py."""
import json
import random
import shutil
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from chartsrv import orng, sessions
from chartsrv.alerts import AlertEngine
from chartsrv.bars import make_series, parse_spec
from chartsrv.config import Instrument
from chartsrv.models import Bar, Tick
from chartsrv.store import Store
from chartsrv.study_alerts import StudySources, _OrSource, _Watch, describe
from test_avwap import LIBS
from test_hunt_web_chart import needs_node

CT = ZoneInfo("America/Chicago")
ROOT = Path(__file__).resolve().parents[2]
RTH = {"ES": ("08:30", "15:00"), "CL": ("08:00", "13:30"), "GC": ("07:20", "12:30")}
GROUP = {"ES": "equity", "CL": "energy", "GC": "metals"}
TICK = {"ES": 0.25, "CL": 0.01, "GC": 0.1}


@pytest.fixture(autouse=True)
def calendar():
    """config/holidays.json, as the app loads it (Thanksgiving's halt, Nov 27's early close, Christmas closed)."""
    sessions.set_calendar(json.loads((ROOT / "config/holidays.json").read_text()))
    yield


def ct(s: str) -> int:
    return int(datetime.fromisoformat(s).replace(tzinfo=CT).timestamp() * 1000)


def wall(t: int) -> datetime:
    return datetime.fromtimestamp(t / 1000, CT)


def minutes(sym: str, a: str, b: str, seed: int = 1, rth_only: bool = False) -> list[tuple]:
    """1-minute bars (t, o, h, l, c) for every minute the market trades from a to b (CT), a random walk on the tick."""
    rng, tick, group = random.Random(seed), TICK[sym], GROUP[sym]
    c, out = {"ES": 27000, "CL": 6500, "GC": 35000}[sym], []
    o_, c_ = RTH[sym]
    for t in range(ct(a), ct(b), 60_000):
        if not sessions.is_open(t, group) or sessions.weekend(t):
            continue
        if rth_only and not (wall(t).weekday() < 5 and o_ <= wall(t).strftime("%H:%M") < c_):
            continue
        o = c
        c = o + rng.choice((-1, 1)) * rng.randint(0, 5)
        h, lo = max(o, c) + rng.randint(0, 3), min(o, c) - rng.randint(0, 3)
        out.append(tuple([t] + [round(x * tick, 2) for x in (o, h, lo, c)]))
    return out


def holidays_js() -> dict:
    return {d.isoformat(): {k: v for k, v in h.items() if k != "name"} for d, h in sessions.holidays().items()}


def js_compute(mins, sym, windows, days=10, rth_only=False, as_of=None, daily=None, period_day=None):
    """web/studies.js orCompute (and orPeriods) on the same bars, in node."""
    src = LIBS + f"""
setSessionHolidays({json.dumps(holidays_js())}, {json.dumps(GROUP[sym])});
const M = {json.dumps([dict(t=t, o=o, h=h, l=lo, c=c) for t, o, h, lo, c in mins])};
const out = orCompute(M, {{ rth: {json.dumps(RTH[sym])}, rthOnly: {json.dumps(rth_only)}, windows: {json.dumps(windows)}, days: {days},
  asOf: {json.dumps(as_of) if as_of is not None else 'Infinity'} }});
const per = {json.dumps(daily)} ? orPeriods({json.dumps([dict(t=t, h=h, l=lo) for t, h, lo in daily or []])}, {json.dumps(period_day)}) : null;
console.log(JSON.stringify({{ days: out.map((d) => ({{ ...d, dh: Array.from(d.dh), dl: Array.from(d.dl) }})), per }}));
"""
    r = subprocess.run(["node", "-"], input=src, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().split("\n")[-1])


def same_as_server(js_days, py_days):
    """The chart's days are the server's, number for number."""
    assert len(js_days) == len(py_days)
    for j, p in zip(js_days, py_days):
        assert j["day"] == p["day"].isoformat()
        for k_js, k_py in (("i0", "i0"), ("i1", "i1"), ("start", "start"), ("end", "end"), ("glx", "glx"), ("rthEnd", "rth_end"), ("open", "open"),
                           ("hi", "hi"), ("lo", "lo"), ("rthAt", "rth_at"), ("rthOpen", "rth_open"), ("prior", "prior"), ("dh", "dh"), ("dl", "dl")):
            assert j[k_js] == p[k_py], (j["day"], k_js)
        for wj, wp in zip(j["wins"], p["wins"]):
            assert (wj is None) == (wp is None)
            if wj:
                assert (wj["start"], wj["end"], wj["lineEnd"], wj["hi"], wj["lo"], wj["done"]) == \
                    (wp["start"], wp["end"], wp["line_end"], wp["hi"], wp["lo"], wp["done"])


def hand_window(mins, day: str, start: str, length: int, eve: bool = False):
    """A window's high and low the long way: the minutes whose CT wall clock is from start for length minutes, on day
    (eve: the evening before)."""
    d = date.fromisoformat(day) - timedelta(days=1 if eve else 0)
    a = datetime.combine(d, datetime.strptime(start, "%H:%M").time(), CT)
    b = a + timedelta(minutes=length)
    sel = [m for m in mins if a <= wall(m[0]) < b]
    return (max(m[2] for m in sel), min(m[3] for m in sel)) if sel else None


def hand_session(mins, first: str, last: str):
    """The high, low and open of the minutes from first to last (CT, last not included)."""
    sel = [m for m in mins if ct(first) <= m[0] < ct(last)]
    return max(m[2] for m in sel), min(m[3] for m in sel), sel[0][1], sel


def last_before(mins, at: str) -> float:
    return [m for m in mins if m[0] < ct(at)][-1][4]


WINS = [{"start": "rth", "min": 15}, {"start": "rth", "min": 30}, {"start": "globex", "min": 60}, {"start": "02:00", "min": 30},
        {"start": "18:30", "min": 5}, {"start": "rth", "min": 7}]


@needs_node
def test_es_windows_mid_and_extensions_against_a_hand_computation():
    """A plain week on ES (Nov 16-20, 2026; the two sessions before it only start it): each window's high and low the long way; Monday's Globex window starts at
    Sunday's 17:00 open and a 18:30 window on Sunday evening; lines end at the RTH close (RTH windows) or the 16:00
    Globex close; the session's open, high and low; the prior session's close is its last trade before 15:00, not the
    16:00 close. The chart and the server agree to the number."""
    mins = minutes("ES", "2026-11-11T17:00", "2026-11-20T16:00")
    py = orng.compute(mins, RTH["ES"], False, WINS, 10, float("inf"), "equity")
    js = js_compute(mins, "ES", WINS)
    same_as_server(js["days"], py)
    assert [d["day"] for d in js["days"]] == ["2026-11-16", "2026-11-17", "2026-11-18", "2026-11-19", "2026-11-20"]   # 12th: cut, 13th: a prior
    mon = js["days"][0]
    assert wall(mon["start"]).isoformat() == "2026-11-15T17:00:00-06:00"   # Monday's session: Sunday's 17:00 open
    for w, (start, length, eve) in zip(mon["wins"], [("08:30", 15, False), ("08:30", 30, False), ("17:00", 60, True), ("02:00", 30, False),
                                                     ("18:30", 5, True), ("08:30", 7, False)]):
        assert (w["hi"], w["lo"]) == hand_window(mins, "2026-11-16", start, length, eve)
        assert wall(w["start"]).strftime("%a %H:%M") == ("Sun " if eve else "Mon ") + start
        assert w["end"] - w["start"] == length * 60_000 and w["done"]
    assert [wall(w["lineEnd"]).strftime("%H:%M") for w in mon["wins"]] == ["15:00", "15:00", "16:00", "16:00", "16:00", "15:00"]
    hi, lo, op, _ = hand_session(mins, "2026-11-15T17:00", "2026-11-16T16:00")
    assert (mon["hi"], mon["lo"], mon["open"]) == (hi, lo, op)
    assert mon["rthOpen"] == [m for m in mins if m[0] >= ct("2026-11-16T08:30")][0][1] and wall(mon["rthAt"]).strftime("%H:%M") == "08:30"
    tue = js["days"][1]
    assert tue["prior"] == {"hi": hi, "lo": lo, "close": last_before(mins, "2026-11-16T15:00")}
    assert tue["prior"]["close"] != [m for m in mins if m[0] < ct("2026-11-16T16:00")][-1][4]   # (this data: 15:00 and 16:00 differ)
    # the mid and the extensions as the chart draws them (orBuild): (high + low) / 2, high + m x range, low - m x range
    w = mon["wins"][0]
    r = w["hi"] - w["lo"]
    assert r > 0
    for m in (0.5, 1, 2):
        assert orng.level(mins_upto(mins, "2026-11-16T10:00"), [], {"or": WINS[0], "line": "ext", "m": m}, ct("2026-11-16T10:00"), RTH["ES"], "equity")[0] == w["hi"] + m * r
        assert orng.level(mins_upto(mins, "2026-11-16T10:00"), [], {"or": WINS[0], "line": "ext", "m": -m}, ct("2026-11-16T10:00"), RTH["ES"], "equity")[0] == w["lo"] - m * r
    assert orng.level(mins_upto(mins, "2026-11-16T10:00"), [], {"or": WINS[0], "line": "mid"}, ct("2026-11-16T10:00"), RTH["ES"], "equity")[0] == (w["hi"] + w["lo"]) / 2


def mins_upto(mins, at: str):
    """The minutes up to and with the one forming at `at`."""
    return [m for m in mins if m[0] <= ct(at)]


@needs_node
def test_thanksgiving_halt_the_nov_27_early_close_and_christmas():
    """Thanksgiving (Thu Nov 26, halt 12:00 CT, no settlement): its trading counts toward Friday's session, as the 1D
    chart's bars, so it draws nothing of its own. Friday Nov 27 (early close 12:15 CT in the app's calendar): its session
    runs from Wednesday's 17:00 open to 12:15, its opening range lines end at 12:15, and the Monday after takes it as the
    prior session, its close the last trade before 12:15. Christmas (closed): no session; Monday Dec 28's prior is Dec 24
    (early close 12:15)."""
    mins = minutes("ES", "2026-11-22T17:00", "2026-11-30T16:00", seed=2)
    py = orng.compute(mins, RTH["ES"], False, WINS[:3], 10, float("inf"), "equity")
    js = js_compute(mins, "ES", WINS[:3])
    same_as_server(js["days"], py)
    assert [d["day"] for d in js["days"]] == ["2026-11-25", "2026-11-27", "2026-11-30"]   # no Nov 26
    fri = js["days"][1]
    assert wall(fri["start"]).isoformat() == "2026-11-25T17:00:00-06:00"
    assert wall(fri["end"]).strftime("%a %H:%M") == wall(fri["rthEnd"]).strftime("%a %H:%M") == "Fri 12:15"
    hi, lo, op, _ = hand_session(mins, "2026-11-25T17:00", "2026-11-27T12:15")
    assert (fri["hi"], fri["lo"], fri["open"]) == (hi, lo, op)
    rth15, _, glx = fri["wins"]
    assert (rth15["hi"], rth15["lo"]) == hand_window(mins, "2026-11-27", "08:30", 15)
    assert wall(rth15["lineEnd"]).strftime("%a %H:%M") == wall(glx["lineEnd"]).strftime("%a %H:%M") == "Fri 12:15"
    assert wall(glx["start"]).strftime("%a %H:%M") == "Thu 17:00"   # Friday's Globex open: Thursday evening's
    assert fri["prior"]["close"] == last_before(mins, "2026-11-25T15:00")
    mon = js["days"][2]
    assert mon["prior"] == {"hi": hi, "lo": lo, "close": last_before(mins, "2026-11-27T12:15")}
    # Christmas: closed; Dec 24 closes at 12:15
    mins = minutes("ES", "2026-12-21T17:00", "2026-12-28T16:00", seed=3)
    js = js_compute(mins, "ES", WINS[:1])
    same_as_server(js["days"], orng.compute(mins, RTH["ES"], False, WINS[:1], 10, float("inf"), "equity"))
    assert [d["day"] for d in js["days"]] == ["2026-12-24", "2026-12-28"]
    dec24, dec28 = js["days"]
    assert wall(dec24["end"]).strftime("%H:%M") == "12:15" and wall(dec24["wins"][0]["lineEnd"]).strftime("%H:%M") == "12:15"
    assert dec28["prior"]["close"] == last_before(mins, "2026-12-24T12:15")
    assert wall(dec28["start"]).isoformat() == "2026-12-27T17:00:00-06:00"


@needs_node
@pytest.mark.parametrize("sym,open_,close", [("CL", "08:00", "13:30"), ("GC", "07:20", "12:30")])
def test_cl_and_gc_use_their_own_rth_open_and_close(sym, open_, close):
    """CL's regular hours are 08:00-13:30 CT and GC's 07:20-12:30 (config/instruments.json): the RTH window starts
    there, its lines end at that close, and the prior close is the last trade before it. On Thanksgiving week their
    group's halt and early close are 13:30 and 13:45."""
    mins = minutes(sym, "2026-11-12T17:00", "2026-11-20T16:00", seed=4)
    wins = [{"start": "rth", "min": 15}, {"start": "rth", "min": 60}]
    js = js_compute(mins, sym, wins)
    same_as_server(js["days"], orng.compute(mins, RTH[sym], False, wins, 10, float("inf"), GROUP[sym]))
    tue = next(d for d in js["days"] if d["day"] == "2026-11-17")
    for w, n in zip(tue["wins"], (15, 60)):
        assert wall(w["start"]).strftime("%H:%M") == open_ and (w["hi"], w["lo"]) == hand_window(mins, "2026-11-17", open_, n)
        assert wall(w["lineEnd"]).strftime("%H:%M") == close
    assert wall(tue["rthAt"]).strftime("%H:%M") == open_
    assert next(d for d in js["days"] if d["day"] == "2026-11-18")["prior"]["close"] == last_before(mins, f"2026-11-17T{close}")
    mins = minutes(sym, "2026-11-22T17:00", "2026-11-27T16:00", seed=5)
    js = js_compute(mins, sym, wins)
    same_as_server(js["days"], orng.compute(mins, RTH[sym], False, wins, 10, float("inf"), GROUP[sym]))
    fri = js["days"][-1]
    assert fri["day"] == "2026-11-27" and wall(fri["end"]).strftime("%H:%M") == "13:45"
    assert wall(fri["rthEnd"]).strftime("%H:%M") == min(close, "13:45")


def ready_sets() -> dict:
    """Presets' ready-made windows (web/app.js OR_SETS), and the name each window goes by where it has none of its own."""
    from ind_harness import node, part
    app = (ROOT / "web/app.js").read_text()
    return node("\n".join(part(app, n) for n in ("OR_ENDS", "OR_SETS", "orWinName"))
                + "\nconsole.log(JSON.stringify(Object.fromEntries(OR_SETS.map((x) => [x.name, x.settings.wins.map((w) => ({ ...w, own: orWinName({ ...w, name: '' }) }))]))));")


@needs_node
@pytest.mark.parametrize("sym", ["ES", "CL", "GC"])
def test_the_ready_made_sets_end_at_each_markets_own_open_and_close(sym):
    """Asia, London and New York meet and never overlap, and the overnight range has no trade of the regular hours in it, on
    ES, CL (open 08:00) and GC (07:20) alike; its lines are there from the first minute of the regular hours. New York's
    run on to the Globex close, as the others'. An alert's line is the chart's at every minute."""
    open_, close = RTH[sym]
    mins = minutes(sym, "2026-11-12T17:00", "2026-11-20T16:00", seed=11)
    sets = ready_sets()
    wins = [*sets["Asia, London, New York"], *sets["Overnight high and low"]]
    assert [w["name"] for w in wins] == ["Asia", "London", "New York", "Overnight"]
    js = js_compute(mins, sym, wins)
    same_as_server(js["days"], orng.compute(mins, RTH[sym], False, wins, 10, float("inf"), GROUP[sym]))
    tue = next(d for d in js["days"] if d["day"] == "2026-11-17")
    hm = [[wall(w[k]).strftime("%H:%M") for k in ("start", "end", "lineEnd")] for w in tue["wins"]]
    assert hm == [["17:00", "02:00", "16:00"], ["02:00", open_, "16:00"], [open_, close, "16:00"], ["17:00", open_, "16:00"]]
    span = lambda a, b: int((datetime.strptime(b, "%H:%M") - datetime.strptime(a, "%H:%M")).total_seconds() / 60)   # noqa: E731
    asia, london, ny, night = tue["wins"]
    assert (asia["hi"], asia["lo"]) == hand_window(mins, "2026-11-17", "17:00", 540, eve=True)
    assert (london["hi"], london["lo"]) == hand_window(mins, "2026-11-17", "02:00", span("02:00", open_))
    assert (ny["hi"], ny["lo"]) == hand_window(mins, "2026-11-17", open_, span(open_, close))
    assert (night["hi"], night["lo"]) == (max(asia["hi"], london["hi"]), min(asia["lo"], london["lo"]))
    # the alert's line against the chart's, around each edge on the 17th
    for edge in ("02:00", open_, close, "15:59"):
        at = ct(f"2026-11-17T{edge}")
        for t in (at - 60_000, at, at + 60_000):
            upto = [m for m in mins if m[0] <= t]
            for w, x in zip(wins, tue["wins"]):
                line = orng.clean({"or": w, "line": "high"}, False)
                got = orng.level(upto, [], line, t + 1000, RTH[sym], GROUP[sym])
                assert (got and got[0]) == (x["hi"] if x["end"] <= t < x["lineEnd"] else None), (w["name"], edge)
    # on a regular-hours chart the night's have nothing, New York no line left after it
    day = [m for m in mins if open_ <= wall(m[0]).strftime("%H:%M") < close]
    js = js_compute(day, sym, wins, rth_only=True)
    same_as_server(js["days"], orng.compute(day, RTH[sym], True, wins, 10, float("inf"), GROUP[sym]))
    a, b, c, d = js["days"][-1]["wins"]
    assert a is None and b is None and d is None and c["lineEnd"] == c["end"]


@needs_node
def test_londons_open_is_on_londons_clock_and_a_half_day_ends_new_york():
    """08:00 in London is 03:00 CT for the weeks when only the US has moved its clocks (March 8 to 28, 2026) or only the UK
    (October 25 to 31), 02:00 in the others: Asia ends and London starts there, on the chart and for the alerts."""
    wins = ready_sets()["Asia, London, New York"]
    for a, b, day, want in (("2026-03-02T17:00", "2026-03-06T16:00", "2026-03-06", "02:00"), ("2026-03-04T17:00", "2026-03-11T16:00", "2026-03-10", "03:00"),
                            ("2026-03-25T17:00", "2026-04-01T16:00", "2026-03-31", "02:00"), ("2026-10-22T17:00", "2026-10-28T16:00", "2026-10-27", "03:00"),
                            ("2026-10-29T17:00", "2026-11-04T16:00", "2026-11-03", "02:00")):
        mins = minutes("ES", a, b, seed=12)
        js = js_compute(mins, "ES", wins)
        same_as_server(js["days"], orng.compute(mins, RTH["ES"], False, wins, 10, float("inf"), "equity"))
        asia, london, ny = next(d for d in js["days"] if d["day"] == day)["wins"]
        assert [wall(asia["end"]).strftime("%H:%M"), wall(london["start"]).strftime("%H:%M"), wall(ny["start"]).strftime("%H:%M")] == [want, want, "08:30"], day
        assert (london["hi"], london["lo"]) == hand_window(mins, day, want, 390 if want == "02:00" else 330)
    mins = minutes("ES", "2026-11-22T17:00", "2026-11-27T16:00", seed=13)   # Thanksgiving's halt, the day after closes early
    js = js_compute(mins, "ES", wins)
    same_as_server(js["days"], orng.compute(mins, RTH["ES"], False, wins, 10, float("inf"), "equity"))
    fri = js["days"][-1]
    assert fri["day"] == "2026-11-27" and wall(fri["wins"][2]["end"]).strftime("%H:%M") == "12:15" and fri["wins"][2]["lineEnd"] == fri["wins"][2]["end"]
    # ends before it starts on this market: nothing, on both sides
    late = [{"start": "08:10", "min": 15, "to": "rth"}]
    for sym, there in (("ES", True), ("CL", False)):
        mins = minutes(sym, "2026-11-12T17:00", "2026-11-18T16:00", seed=14)
        js = js_compute(mins, sym, late)
        same_as_server(js["days"], orng.compute(mins, RTH[sym], False, late, 10, float("inf"), GROUP[sym]))
        assert (js["days"][-1]["wins"][0] is not None) == there


@needs_node
def test_an_rth_chart_has_no_night_window_and_its_session_is_the_regular_hours():
    """On an RTH chart (its minutes the regular hours only) a Globex or night window draws nothing, the session's open
    is the RTH open and its lines end at the RTH close."""
    mins = minutes("ES", "2026-11-12T17:00", "2026-11-18T16:00", seed=6, rth_only=True)
    js = js_compute(mins, "ES", WINS[:4], rth_only=True)
    same_as_server(js["days"], orng.compute(mins, RTH["ES"], True, WINS[:4], 10, float("inf"), "equity"))
    tue = next(d for d in js["days"] if d["day"] == "2026-11-17")
    assert tue["wins"][2] is None and tue["wins"][3] is None
    assert wall(tue["start"]).strftime("%H:%M") == "08:30" and tue["open"] == tue["rthOpen"]
    assert wall(tue["end"]).strftime("%H:%M") == "15:00" and wall(tue["wins"][0]["lineEnd"]).strftime("%H:%M") == "15:00"


@needs_node
def test_a_window_forming_is_not_done_and_days_shown():
    """Before its end a window has the high and low so far and is not done (no lines yet, no alert); `days` gives the
    latest trade dates only."""
    mins = [m for m in minutes("ES", "2026-11-12T17:00", "2026-11-17T16:00", seed=7) if m[0] < ct("2026-11-17T08:40")]
    js = js_compute(mins, "ES", WINS[:2], days=1, as_of=ct("2026-11-17T08:40:30"))
    same_as_server(js["days"], orng.compute(mins, RTH["ES"], False, WINS[:2], 1, ct("2026-11-17T08:40:30"), "equity"))
    (d,) = js["days"]
    assert d["day"] == "2026-11-17"
    w15, w30 = d["wins"]
    assert not w15["done"] and not w30["done"]
    assert (w15["hi"], w15["lo"]) == hand_window(mins, "2026-11-17", "08:30", 10)
    assert orng.level(mins, [], {"or": WINS[0], "line": "high"}, ct("2026-11-17T08:40:30"), RTH["ES"], "equity") is None


@needs_node
def test_prior_week_and_month_from_the_1d_bars():
    """The prior week's and month's high and low from the 1D bars, by trade date: a week Monday to Friday, a month by
    its trade dates (the Monday Nov 30 session is November's, Dec 1's opens Monday evening)."""
    days = [(ct(f"{d}T00:00") - 7 * 3_600_000, h, lo) for d, h, lo in (   # stamped at their 17:00 open the evening before
        ("2026-10-29", 100, 90), ("2026-10-30", 105, 80), ("2026-11-02", 110, 95), ("2026-11-06", 120, 99), ("2026-11-09", 130, 101),
        ("2026-11-13", 125, 85), ("2026-11-16", 140, 120), ("2026-11-17", 150, 110), ("2026-11-30", 160, 70), ("2026-12-01", 170, 150))]
    cases = {"2026-11-17": ({"hi": 130, "lo": 85}, {"hi": 105, "lo": 80}),     # week of Nov 9; October
             "2026-11-16": ({"hi": 130, "lo": 85}, {"hi": 105, "lo": 80}),
             "2026-12-01": ({"hi": 160, "lo": 70}, {"hi": 160, "lo": 70}),     # week of Nov 30 (with Dec 1? no: before it)
             "2026-11-09": ({"hi": 120, "lo": 95}, {"hi": 105, "lo": 80})}
    for day, (wk, mo) in cases.items():
        js = js_compute([], "ES", [], daily=days, period_day=day)
        py = orng.periods(days, date.fromisoformat(day), "equity")
        assert {k: {"hi": v["hi"], "lo": v["lo"]} for k, v in js["per"].items()} == py, day
        if day == "2026-12-01":   # the week of Nov 30 holds Dec 1 itself: the week before is Nov 16-20
            assert py["week"] == {"hi": 150, "lo": 110} and py["month"] == mo
        else:
            assert py == {"week": wk, "month": mo}, day


def test_the_server_line_at_each_minute_is_the_charts():
    """orng.level (an alert's line at a moment) against compute on the same minutes up to then, every 7th minute of two
    sessions: the session's high, low and mid as of the forming minute, the RTH open from its minute on, an opening range
    from its end to its lines' end, the prior session's close; none outside."""
    mins = minutes("ES", "2026-11-15T17:00", "2026-11-18T16:00", seed=8)
    for k in range(0, len(mins), 7):
        t = mins[k][0] + 30_000
        upto = mins[:k + 1]
        got = orng.compute(upto, RTH["ES"], False, WINS[:2], 1, t, "equity")
        cache = {}
        if not got:   # the first trade date in the minutes: none, as on the chart
            assert all(orng.level(upto, [], {"line": x}, t, RTH["ES"], "equity", cache) is None for x in ("hi", "prior_close"))
            continue
        d = got[-1]
        for line in ("hi", "lo", "mid", "open", "rth_open", "prior_close"):
            got = orng.level(upto, [], {"line": line}, t, RTH["ES"], "equity", cache)
            if line in ("hi", "lo", "mid"):
                want = {"hi": d["dh"][-1], "lo": d["dl"][-1], "mid": (d["dh"][-1] + d["dl"][-1]) / 2}[line]
            elif line == "rth_open":
                want = d["rth_open"] if d["rth_at"] is not None and d["rth_at"] <= t < d["rth_end"] else None
            else:
                want = {"open": d["open"], "prior_close": d["prior"]["close"]}[line]
            assert (got and got[0]) == want, (wall(t), line)
        for w, x in zip(WINS[:2], d["wins"]):
            got = orng.level(upto, [], {"or": w, "line": "low"}, t, RTH["ES"], "equity", cache)
            want = x["lo"] if x and x["done"] and x["end"] <= t < x["line_end"] else None
            assert (got and got[0]) == want, (wall(t), w)


def test_clean_and_describe():
    """The alert's line as the API takes it, checked, and named as the chart's alert list names it (orAlertName)."""
    assert orng.clean({"line": "prior_close"}, True) == {"rth": True, "line": "prior_close"}
    assert orng.clean({"or": {"start": "globex", "min": 60}, "line": "ext", "m": -1.0}, False) == {"or": {"start": "globex", "min": 60}, "line": "ext", "m": -1}
    for bad in ({"line": "x"}, {"or": {"start": "rth", "min": 0}, "line": "high"}, {"or": {"start": "16:30", "min": 5}, "line": "high"},
                {"or": {"start": "25:00", "min": 5}, "line": "high"}, {"or": {"start": "rth", "min": 15}, "line": "ext", "m": 0}, None):
        with pytest.raises(ValueError):
            orng.clean(bad, False)
    assert describe({"study": "orng", "or": {"start": "rth", "min": 15}, "line": "high"}) == "OR 15 high"
    assert describe({"study": "orng", "or": {"start": "globex", "min": 60}, "line": "ext", "m": 1.5, "rth": True}) == "OR 60 Globex +1.5x (RTH)"
    assert describe({"study": "orng", "or": {"start": "02:00", "min": 30}, "line": "ext", "m": -2}) == "OR 30 02:00 -2x"
    assert describe({"study": "orng", "line": "prior_close"}) == "prior close"
    asia = {"start": "globex", "min": 540, "to": "london"}
    assert orng.clean({"or": {**asia, "name": " Asia "}, "line": "low"}, False) == {"or": {**asia, "name": "Asia"}, "line": "low"}
    assert describe({"study": "orng", "or": {**asia, "name": "Asia"}, "line": "low"}) == "Asia low" and describe({"study": "orng", "or": asia, "line": "low"}) == "OR Globex to London low"
    for bad in ({"start": "rth", "min": 5, "to": "rth"}, {"start": "london", "min": 5, "to": "london"}, {"start": "globex", "min": 5, "to": "noon"}, {"start": "globex", "min": 5, "to": ["rth"]}):
        with pytest.raises(ValueError):
            orng.clean({"or": bad, "line": "high"}, False)
    if shutil.which("node"):   # a window with no name goes by the same one on the chart
        for w in [w for x in ready_sets().values() for w in x]:
            assert describe({"study": "orng", "or": {k: w[k] for k in ("start", "min", "to")}, "line": "high"}) == f"{w['own']} high"


ES = Instrument("ES", "E-mini", 0.25, 50, "ES", rth=("08:30", "15:00"))


def test_an_alert_fires_at_the_charts_opening_range_high_and_the_live_session_high(tmp_path):
    """A study alert on the 15-minute RTH opening range's high and one on the session's high, on the server's 1-minute
    bars built from the same trades as the chart's: no line until the window is done; price coming back to the high
    after re-arming fires at the chart's number; the session high moves with each new high (live), and a retest of it
    fires."""
    w = _Watch(make_series(parse_spec("1m"), ES.tick_size, ES.decimals, 3000, ES.rth))
    w.ready.set()
    src = _OrSource(make_series(parse_spec("1m"), ES.tick_size, ES.decimals, 6000, ES.rth, studies=False, group="equity"), False)
    src.ready.set()
    w.ors[False] = src
    m = SimpleNamespace(books={}, instruments={"ES": ES})
    studies = StudySources(m)
    studies.watches["ES"] = w
    hist = minutes("ES", "2026-11-12T17:00", "2026-11-17T08:30", seed=9)
    for t, o, h, lo, c in hist:
        src.series.on_bar(Bar(t=t, o=o, h=h, l=lo, c=c, v=10))
    src.seen()
    store = Store(tmp_path / "t.db")
    fired = []
    eng = AlertEngine(store, {"ES": ES}, None, fired.append)
    eng.studies = studies.value
    store.add_alert("ES", "study", {"study": "orng", "or": {"start": "rth", "min": 15}, "line": "high", "tolerance_ticks": 0, "rearm_ticks": 4}, True, "")
    store.add_alert("ES", "study", {"study": "orng", "line": "hi", "tolerance_ticks": 0, "rearm_ticks": 4}, True, "")
    eng.reload()
    last = hist[-1][4]
    ts = [ct("2026-11-17T08:30")]

    def feed(*prices, at=None):
        for p in prices:
            ts[0] = max(ts[0] + 1000, at or 0)
            tk = Tick("ES", ts[0], p, 1, 0)
            studies.on_tick(tk)
            eng.on_tick(tk)

    feed(last, last + 2, last + 3, last - 1)   # 08:30: the window forms, its high last + 3
    assert fired == [] and studies.value("ES", {"study": "orng", "or": {"start": "rth", "min": 15}, "line": "high"}, ts[0]) is None
    feed(last + 1, at=ct("2026-11-17T08:45"))  # done: a first look at it from below (1 tick away: armed? needs 1 + 4)
    hi = studies.value("ES", {"study": "orng", "or": {"start": "rth", "min": 15}, "line": "high"}, ts[0])[0]
    py = orng.compute(src.minutes(), ES.rth, False, [{"start": "rth", "min": 15}], 1, ts[0], "equity")[-1]["wins"][0]
    assert hi == py["hi"] == last + 3
    feed(last - 2, last + 3)                    # 5 ticks below re-arms; back to the high: fires
    names = [e["message"] for e in fired]
    assert any(f"ES touched OR 15 high {hi:.2f}" in n for n in names), names
    sess = studies.value("ES", {"study": "orng", "line": "hi"}, ts[0])[0]
    assert sess == max(max(x[2] for x in hist if x[0] >= ct("2026-11-16T17:00")), last + 3)
    n = len(fired)
    feed(sess + 5)                              # through the high (armed, far below it): crossing it fires, at the new high
    assert studies.value("ES", {"study": "orng", "line": "hi"}, ts[0])[0] == sess + 5
    assert len(fired) == n + 1 and f"touched session high {sess + 5:.2f}" in fired[-1]["message"]
    feed(sess + 5.5, sess + 6)                  # new highs on it: the line moves with them, no re-arm, nothing more
    assert studies.value("ES", {"study": "orng", "line": "hi"}, ts[0])[0] == sess + 6 and len(fired) == n + 1
    feed(sess + 4, sess + 6)                    # 8 ticks off and back: a retest of the session high fires
    assert len(fired) == n + 2 and "touched session high" in fired[-1]["message"]
