"""The VWAPs that restart each week, month, quarter and year (TradingView's Anchor period, NinjaTrader's Reset
interval), computed on the server as the session VWAP is: from every trade live, and rebuilt from the stored 1-minute
bars (each one's typical price) for history. Their math against a hand computation both ways, where each period starts
on CME's calendar (a holiday week, a month that starts on a weekend, the Thanksgiving half day), charts and older
history that start inside a period, and alerts on a weekly VWAP band."""
import json
import math
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

from chartsrv import sessions
from chartsrv.alerts import AlertEngine
from chartsrv.bars import make_series, parse_spec
from chartsrv.config import Instrument
from chartsrv.workers import build_series
from chartsrv.models import Bar, Tick
from chartsrv.older import build_older
from chartsrv.store import Store
from chartsrv.studies import PERIODS, period_key, period_start
from chartsrv.study_alerts import StudySources, _Watch, describe

ES = Instrument("ES", "E-mini", 0.25, 50, "ES", rth=("08:30", "15:15"))
SLOT = {"session": 0, "rth": 2, "week": 4, "month": 6, "quarter": 8, "year": 10}   # where each sits in a bar's st
HOLIDAYS = json.loads((Path(__file__).resolve().parents[2] / "config" / "holidays.json").read_text())


def ms(y, mo, d, h=0, mi=0, s=0):
    return int(datetime(y, mo, d, h, mi, s, tzinfo=sessions.CT).timestamp() * 1000)


@pytest.fixture
def cme():
    """CME's holidays as the app ships them (config/holidays.json)."""
    sessions.set_calendar(HOLIDAYS)


def series(spec="5m", maxlen=100_000, **kw):
    return make_series(parse_spec(spec), ES.tick_size, ES.decimals, maxlen, ES.rth, group="equity", **kw)


def by_hand(pts):
    """[(price, volume)] -> (VWAP, volume-weighted standard deviation about it), worked out exactly."""
    pts = [(Fraction(str(p)), Fraction(v)) for p, v in pts]
    vol = sum(v for _, v in pts)
    m = sum(p * v for p, v in pts) / vol
    return float(m), math.sqrt(sum(v * (p - m) ** 2 for p, v in pts) / vol)


def st(bar, kind):
    return bar.st[SLOT[kind]], bar.st[SLOT[kind] + 1]


def close(got, want, tol=1e-3):
    return got[0] is not None and abs(got[0] - want[0]) < tol and abs(got[1] - want[1]) < tol


# ---- where each period starts ---------------------------------------------------------------------------------------

def test_a_week_starts_at_the_sunday_open_and_a_month_quarter_or_year_at_its_first_session(cme):
    """A session belongs to its trade date's period: the 17:00 CT open trades the next day, so a month that starts on a
    weekend starts at the Sunday open before its first trading day, and a closed New Year's Day moves the year's start
    to the Sunday after. A holiday's short session that CME settles with the next trading day counts toward that day."""
    g = "equity"
    # weeks: Sunday 17:00 CT, through the Thanksgiving halt and the Friday half day (Nov 27, closed 12:15 CT)
    for s in (ms(2026, 11, 22, 17), ms(2026, 11, 25, 17), ms(2026, 11, 26, 17)):
        assert period_start(s, "week", g) == ms(2026, 11, 22, 17), s
    assert period_key(ms(2026, 11, 29, 17), "week", g) == period_key(ms(2026, 11, 22, 17), "week", g) + 1
    # a month that starts on a Saturday (August 2026) and one that starts on a Sunday (November 2026)
    assert period_start(ms(2026, 8, 4, 17), "month", g) == ms(2026, 8, 2, 17)
    assert period_key(ms(2026, 7, 30, 17), "month", g) == 2026 * 12 + 6          # Friday July 31's session: July
    assert period_start(ms(2026, 11, 3, 17), "month", g) == ms(2026, 11, 1, 17)
    assert period_key(ms(2026, 10, 29, 17), "month", g) == 2026 * 12 + 9         # Friday October 30's: October
    # December 2026 after the Thanksgiving half day: the session that trades Tuesday December 1 (opens Monday 17:00)
    assert period_start(ms(2026, 12, 2, 17), "month", g) == ms(2026, 11, 30, 17)
    assert period_key(ms(2026, 11, 26, 17), "month", g) == 2026 * 12 + 10        # the Nov 27 half day: November
    # the holiday weeks at the year's turn: Christmas and New Year's Day (both Fridays) closed
    assert period_start(ms(2026, 12, 30, 17), "week", g) == ms(2026, 12, 27, 17)
    assert period_key(ms(2026, 12, 30, 17), "year", g) == 2026                    # Thursday Dec 31: still 2026
    for kind in ("week", "month", "quarter", "year"):                             # all four start Sunday January 3
        assert period_start(ms(2027, 1, 5, 17), kind, g) == ms(2027, 1, 3, 17), kind
    assert period_start(ms(2026, 10, 7, 17), "quarter", g) == ms(2026, 9, 30, 17)   # Q4: Thursday October 1's session
    # holiday halts CME settles with the next trading day: Memorial Day 2027 (Monday May 31) belongs to June, the
    # Friday July 3, 2026 one (Independence Day observed) to the week of July 6, as the app's daily bars fold them
    assert period_key(ms(2027, 5, 30, 17), "month", g) == 2027 * 12 + 5
    assert period_start(ms(2027, 6, 2, 17), "month", g) == ms(2027, 5, 30, 17)
    assert period_start(ms(2026, 7, 7, 17), "week", g) == ms(2026, 7, 2, 17)
    assert period_start(ms(2026, 7, 7, 17), "week", None) == ms(2026, 7, 5, 17)   # (no calendar: by the clock)


# ---- the math: from every trade, and rebuilt from stored minutes ---------------------------------------------------

def test_from_every_trade_each_period_matches_a_hand_computation(cme):
    """Trades from Friday October 30 (October, Q4, the week of October 26) through Sunday November 1's open (a new week
    and month) to Monday's RTH: each bar carries each period's VWAP and standard deviation of every trade in it so far."""
    s = series()
    trades = [(ms(2026, 10, 30, 9), 6800.25, 10), (ms(2026, 10, 30, 12, 31), 6810.5, 4), (ms(2026, 10, 30, 15, 59), 6795.0, 7),
              (ms(2026, 11, 1, 17, 0, 1), 6790.0, 3), (ms(2026, 11, 1, 22), 6802.75, 12), (ms(2026, 11, 2, 9, 1), 6820.0, 5)]
    seen = []
    for ts, p, v in trades:
        s.on_tick(Tick("ES", ts, p, v, 1))
        seen.append((ts, p, v))
        b = s.last
        nov = [x for x in seen if x[0] >= ms(2026, 11, 1, 17)]
        week = month = nov or seen
        assert close(st(b, "week"), by_hand([(p, v) for _, p, v in week]))
        assert close(st(b, "month"), by_hand([(p, v) for _, p, v in month]))
        for kind in ("quarter", "year"):   # both run on from October
            assert close(st(b, kind), by_hand([(p, v) for _, p, v in seen])), kind
        assert close(st(b, "session"), by_hand([(p, v) for t, p, v in seen if t >= sessions.session_start(ts)]))
    # hand-checked for the record: Monday's monthly VWAP (6790 x 3 + 6802.75 x 12 + 6820 x 5) / 20
    assert abs(s.last.st[SLOT["month"]] - (6790 * 3 + 6802.75 * 12 + 6820 * 5) / 20) < 1e-9


def minutes(start, end, step=60_000):
    """A 1-minute bar each minute the market is open (a holiday's shut hours too), prices walking up and down."""
    out, t, k = [], start, 0
    while t < end:
        if sessions.is_open(t, "equity"):
            p = 6800 + (k * 7 % 23 - 11) * 0.25
            out.append(Bar(t=t, o=p, h=p + 0.5, l=p - 0.75, c=p + 0.25, v=5 + k % 9))
            k += 1
        t += step
    return out


def test_rebuilt_from_stored_minutes_a_chart_that_starts_inside_a_period_has_the_whole_period(tmp_path, cme):
    """A 5-minute chart of 60 bars starts on Wednesday: its weekly to yearly VWAPs still count every stored minute of
    their period before that (each minute's typical price times its volume, as the session VWAP's history), the same
    lines a chart built from the first stored minute has, and the hand computation's. Then live trades add on."""
    store = Store(tmp_path / "t.db")
    stored = minutes(ms(2026, 10, 25, 17), ms(2026, 11, 4, 11))   # Sunday Oct 25 to Wednesday Nov 4, 11:00 CT
    store.insert_bars_if_missing("ES", stored)
    split = ms(2026, 11, 4, 11)
    chart = series(maxlen=60)
    build_series(store.path, chart, "ES", parse_spec("5m"), 0, split, split)   # as a chart's history is built
    whole = series()
    build_series(store.path, whole, "ES", parse_spec("5m"), 0, split, split)
    assert chart.bars[0].t > ms(2026, 11, 4, 0) and whole.bars[0].t == ms(2026, 10, 25, 17)
    at = {b.t: b for b in whole.bars}
    for b in chart.bars:
        for kind in PERIODS:
            assert close(st(b, kind), st(at[b.t], kind), 2e-4), (b.t, kind)
        assert b.st[:4] == at[b.t].st[:4]
    tp = lambda m: (m.h + m.l + m.c) / 3   # noqa: E731
    nov = [(tp(m), m.v) for m in stored if m.t >= ms(2026, 11, 1, 17)]
    for kind in ("week", "month"):         # both from Sunday November 1, 17:00 CT
        assert close(st(chart.last, kind), by_hand(nov)), kind
    for kind in ("quarter", "year"):       # from the first stored minute (their own starts are before it)
        assert close(st(chart.last, kind), by_hand([(tp(m), m.v) for m in stored])), kind
    chart.end_bulk()
    chart.on_tick(Tick("ES", split + 5_000, 6850.0, 40, 1))   # a live trade adds on, by its price
    assert close(st(chart.last, "week"), by_hand(nov + [(6850.0, 40)]))


def test_a_holiday_week_runs_through_the_thanksgiving_halt_and_the_half_day(cme):
    """Thanksgiving week 2026 from its trades: the weekly VWAP runs from Sunday's open through Thursday's halt and
    Friday's half day (closed at 12:15 CT) and starts over Sunday November 29; the monthly runs on into Monday and
    starts over at Monday's 17:00 open (December 1's session); the session VWAP restarts at each 17:00 open."""
    s = series("15m")
    days = [(ms(2026, 11, 22, 17, 30), 6700.0), (ms(2026, 11, 24, 10), 6710.0), (ms(2026, 11, 26, 11), 6725.0),   # Thanksgiving halt session
            (ms(2026, 11, 27, 12, 10), 6740.0),          # the half day, RTH, five minutes before its close
            (ms(2026, 11, 29, 17, 5), 6750.0), (ms(2026, 11, 30, 10), 6760.0), (ms(2026, 11, 30, 17, 5), 6770.0)]
    got = {}
    for ts, p in days:
        s.on_tick(Tick("ES", ts, p, 10, 1))
        got[ts] = s.last
    wk = lambda *ps: by_hand([(p, 10) for p in ps])   # noqa: E731
    assert close(st(got[ms(2026, 11, 27, 12, 10)], "week"), wk(6700, 6710, 6725, 6740))
    assert close(st(got[ms(2026, 11, 27, 12, 10)], "rth"), wk(6740))                       # Friday's RTH VWAP
    assert close(st(got[ms(2026, 11, 29, 17, 5)], "week"), wk(6750))                        # a new week
    assert close(st(got[ms(2026, 11, 30, 10)], "month"), wk(6700, 6710, 6725, 6740, 6750, 6760))   # still November
    assert close(st(got[ms(2026, 11, 30, 17, 5)], "month"), wk(6770))                       # December's first session
    assert close(st(got[ms(2026, 11, 30, 17, 5)], "week"), wk(6750, 6760, 6770))
    assert close(st(got[ms(2026, 11, 30, 17, 5)], "session"), wk(6770))


def test_older_tick_bars_carry_their_periods_session_after_session(tmp_path, cme):
    """Older history of a 20-tick chart is built session by session, newest first: each session's weekly to yearly
    VWAPs start from its period's stored minutes before it. With a trade of each minute's typical price and volume, those
    are the lines one long chart of every trade has."""
    store = Store(tmp_path / "t.db")
    stored = minutes(ms(2026, 10, 27, 17), ms(2026, 11, 4, 11))   # across a week's and a month's start
    store.insert_bars_if_missing("ES", stored)
    trades = [Tick("ES", m.t + 30_000, round((m.h + m.l + m.c) / 3, 6), m.v, 1) for m in stored]
    store.write(trades, [])
    whole = series("20t")
    for tk in trades:
        whole.on_tick(tk)
    out = build_older(store.path, "ES", parse_spec("20t"), 0.25, 2, ES.rth, False, "equity", ms(2026, 11, 4, 11), 5000,
                      store.max_tick_rowid(), built=ms(2026, 11, 5, 10))
    at = {(b.t, b.o, b.v): b for b in whole.bars}
    assert len(out["bars"]) > 300 and out["bars"][0]["t"] < ms(2026, 10, 30, 17)
    for d in out["bars"]:
        ref = at[(d["t"], d["o"], d["v"])]
        for kind in PERIODS:
            k = SLOT[kind]
            assert d["st"][k] == pytest.approx(ref.st[k], abs=2e-4) and d["st"][k + 1] == pytest.approx(ref.st[k + 1], abs=2e-4), (d["t"], kind)


# ---- alerts on a weekly VWAP band ---------------------------------------------------------------------------------

def test_a_weekly_vwap_band_alert_fires_on_its_line_and_starts_over_with_the_week(tmp_path, cme):
    """A touch of the weekly VWAP's -1.5 standard deviation band (a multiplier the chart's copy has), and of its +0.5%
    band (Percentage bands): each fires on its line, and a new week's line appearing under price at Sunday's open is a
    first look, not a touch."""
    w = _Watch(make_series(parse_spec("1m"), ES.tick_size, ES.decimals, 3000, ES.rth, group="equity"))
    w.ready.set()
    src = StudySources(SimpleNamespace(books={}, instruments={"ES": ES}))
    src.watches["ES"] = w
    store = Store(tmp_path / "t.db")
    fired = []
    eng = AlertEngine(store, {"ES": ES}, None, fired.append)
    eng.studies = src.value
    store.add_alert("ES", "study", {"study": "vwap_week", "band": -1.5, "tolerance_ticks": 0, "rearm_ticks": 8}, True, "")
    store.add_alert("ES", "study", {"study": "vwap_week", "band": 0.5, "mode": "pct", "tolerance_ticks": 0, "rearm_ticks": 8},
                    True, "")
    eng.reload()

    def tick(ts, px, v=1):
        tk = Tick("ES", ts, px, v, 1)
        w.series.on_tick(tk)
        eng.on_tick(tk)
    for k in range(400):   # Monday to Thursday at 6795 and 6805 by turns: the VWAP at 6800, 5 points either way
        tick(ms(2026, 11, 16, 8, 30) + k * 600_000, 6795.0 if k % 2 else 6805.0, 20)
    m, sd = w.series.periods["week"].value()
    assert (m, sd) == (6800.0, 5.0)
    lo, hi = m - 1.5 * sd, m * 1.005
    assert src.value("ES", {"study": "vwap_week", "band": -1.5}, ms(2026, 11, 19, 12))[0] == pytest.approx(lo)
    assert src.value("ES", {"study": "vwap_week", "band": 0.5, "mode": "pct"}, ms(2026, 11, 19, 12))[0] == pytest.approx(hi)
    assert fired == []
    t = ms(2026, 11, 19, 12)
    tick(t, 6792.25)   # through the -1.5σ band (6792.50)
    assert [e["message"] for e in fired] == ["ES touched weekly VWAP -1.5σ 6792.50 (last 6792.25)"]
    tick(t + 60_000, 6834.25)   # up through VWAP + 0.5% (6834.00)
    assert len(fired) == 2 and fired[1]["message"] == "ES touched weekly VWAP +0.5% 6834.00 (last 6834.25)"
    # Sunday November 22's open: a new week, no line until its first trade (not last week's), then at that trade's
    # price, under price: no touch
    assert src.value("ES", {"study": "vwap_week", "band": -1.5}, ms(2026, 11, 22, 17, 0, 1)) is None
    tick(ms(2026, 11, 22, 17, 0, 1), 6750.0, 5)
    tick(ms(2026, 11, 22, 17, 1), 6750.0, 5)
    assert len(fired) == 2
    assert src.value("ES", {"study": "vwap_week"}, ms(2026, 11, 22, 17, 1))[0] == 6750.0
    assert describe({"study": "vwap_week", "band": -1.5}) == "weekly VWAP -1.5σ"
    assert describe({"study": "vwap_month", "band": 2}) == "monthly VWAP +2σ"
    assert describe({"study": "vwap_year", "band": 0.25, "mode": "pct"}) == "yearly VWAP +0.25%"
    assert describe({"study": "vwap", "band": 1}) == "session VWAP +1σ"   # as before


def test_alerts_api_takes_each_period_and_any_band(tmp_path, monkeypatch, in_session):
    """POST /api/alerts takes a weekly, monthly, quarterly or yearly VWAP, a band of any multiplier to 100 (stored as
    sent: 2, not 2.0, as the bands before were) and Percentage bands."""
    from fastapi.testclient import TestClient
    logs = tmp_path / "logs"
    logs.mkdir()
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(logs))
    monkeypatch.setenv("CHART_FEED", "sim")
    monkeypatch.setenv("CHART_SIM_WARMUP_MIN", "5")
    from chartsrv.app import app
    with TestClient(app) as c:
        for study in ("vwap_week", "vwap_month", "vwap_quarter", "vwap_year"):
            r = c.post("/api/alerts", json={"symbol": "ES", "kind": "study", "study": study, "band": -1.5})
            assert r.status_code == 201 and r.json()["params"]["band"] == -1.5, r.text
        r = c.post("/api/alerts", json={"symbol": "ES", "kind": "study", "study": "vwap_week", "band": 2, "mode": "pct"})
        assert r.json()["params"] == {"study": "vwap_week", "tolerance_ticks": 0, "rearm_ticks": 8, "band": 2, "mode": "pct"}
        r = c.post("/api/alerts", json={"symbol": "ES", "kind": "study", "study": "vwap", "band": 2.0})
        assert type(r.json()["params"]["band"]) is int and r.json()["params"]["band"] == 2 and "mode" not in r.json()["params"]
        assert c.post("/api/alerts", json={"symbol": "ES", "kind": "study", "study": "vwap_day"}).status_code == 422


def test_a_history_that_starts_inside_a_session_counts_that_sessions_minutes_before_it(tmp_path, cme):
    """A daily chart's history window starts at a minute, inside a session (400 days back): its weekly to yearly VWAPs
    start with every stored minute of their period before that minute, that session's earlier minutes too, then add
    the minutes it reads (PeriodSeeds as the series' seeder, called at its first minute)."""
    from chartsrv.studies import PeriodSeeds
    store = Store(tmp_path / "t.db")
    stored = minutes(ms(2026, 11, 1, 17), ms(2026, 11, 3, 11))   # Sunday November 1 17:00 to Tuesday 11:00 CT
    store.insert_bars_if_missing("ES", stored)
    s = series("1D")
    s.seeder = PeriodSeeds(store.path, "ES")
    cut = ms(2026, 11, 2, 10, 7)   # the window starts Monday 10:07 CT
    for m in stored:
        if m.t >= cut:
            s.on_bar(m)
    assert s.seeder is None   # used once
    tp = lambda m: (m.h + m.l + m.c) / 3   # noqa: E731
    want = by_hand([(tp(m), m.v) for m in stored])   # every stored minute of the week and the month
    for kind in ("week", "month"):
        assert close(st(s.last, kind), want), kind
