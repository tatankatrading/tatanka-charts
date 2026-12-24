"""The TPO Profile's prior POC alert (tpo_alerts.py, a Tatanka Charts addition): which POC it watches and when that
switches (the last completed session's, as the chart's own profile code computes it: at the end of Session Time, of the
Globex day with Filter by Time off, of the RTH session on an RTH chart; CL's and GC's own hours; holidays' halts and early
closes; daylight saving), that the few sessions it loads give the chart's POC, the cross (strict, once per bar and
direction), that nothing comes from history (switched on, a restart, new settings, a gap fill, a target switch with
price beyond), a roll's pause, that it is off by default and kept through a restart, where it goes, its API and its
cost. The page's checkbox: test_tpo_alert_page.py; the panel's line and the box's checks: test_tpo_alert_web.py."""
import asyncio
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from amt_parity import synth
from chartsrv import gapfill, sessions, tpo, tpo_alerts
from chartsrv.amt_runner import ct, epoch_ms
from chartsrv.config import load_holidays
from chartsrv.models import Bar, Tick
from chartsrv.store import Store
from chartsrv.tpo_alerts import NAME, SESSIONS, next_close, pick
from chartsrv.tpo_service import TpoService, own_hours
from test_review_fixes import build_market

ROOT = Path(__file__).resolve().parents[2]
INST = {"ES": SimpleNamespace(tick_size=0.25, rth=("08:30", "15:00"), calendar="equity", price=6800.0),
        "CL": SimpleNamespace(tick_size=0.01, rth=("08:00", "13:30"), calendar="energy", price=65.0),
        "GC": SimpleNamespace(tick_size=0.1, rth=("07:20", "12:30"), calendar="metals", price=3500.0)}
T = lambda *a: epoch_ms(datetime(*a))   # noqa: E731  a CT wall time, as epoch ms


def _service(tmp_path, sym, end=datetime(2026, 12, 14, 12, 0), days=30, seed=7, holidays=False):
    """A TpoService over a store of `sym`'s synthetic minutes (Globex hours; with holidays, none in their closures)."""
    inst = INST[sym]
    bars = synth(days, seed, end, tick=inst.tick_size, start_price=inst.price)
    if holidays:
        bars = [b for b in bars if sessions.is_open(b.t, inst.calendar)]
    st = Store(tmp_path / f"{sym}_{seed}_{days}.db")
    st.insert_bars_if_missing(sym, [Bar(t=b.t, o=b.o, h=b.h, l=b.l, c=b.c, v=b.v) for b in bars])
    return TpoService(SimpleNamespace(store=st, instruments={sym: inst}))


def _target(svc, sym, typed, minutes, now, rth=False, back=SESSIONS):
    """What the alert works out at `now` (its few sessions; back None: the chart's own window)."""
    inst = svc.m.instruments[sym]
    s = own_hours(tpo.settings(typed), inst.rth)
    hours = inst.rth if rth else None
    eng, _ = svc._engine(sym, inst.tick_size, minutes, s, now // 60_000 * 60_000, [], now, hours, False, back)
    return pick(eng, now, s, tuple(hours) if hours else None, inst.calendar)


def _ends(got):
    prof, switch, pending = got
    return (ct(epoch_ms(prof.TimeEnd)) if prof else None), (ct(switch) if switch else None), pending


# ---- which POC, and when it switches ---------------------------------------------------------------------------------

def test_the_target_switches_when_the_session_completes(tmp_path):
    """ES, 30-minute chart, NinjaTrader's settings (0830-1500): Wednesday's POC until Thursday's session completes at
    15:00 CT, then Thursday's, through the overnight and Friday morning, until Friday's completes; Friday's over the
    weekend and Monday morning (the next switch Monday's: a weekend's windows have no trading)."""
    svc = _service(tmp_path, "ES")
    at = lambda *a: _ends(_target(svc, "ES", {}, 30, T(*a)))   # noqa: E731
    D = datetime
    assert at(2026, 12, 10, 14, 59, 59) == (D(2026, 12, 9, 15, 0), D(2026, 12, 10, 15, 0), True)
    assert at(2026, 12, 10, 15, 0, 0) == (D(2026, 12, 10, 15, 0), D(2026, 12, 11, 15, 0), False)
    assert at(2026, 12, 10, 15, 0, 3) == at(2026, 12, 10, 15, 31) == at(2026, 12, 10, 20, 0)
    assert at(2026, 12, 11, 3, 0) == (D(2026, 12, 10, 15, 0), D(2026, 12, 11, 15, 0), False)   # the overnight
    assert at(2026, 12, 11, 10, 0) == (D(2026, 12, 10, 15, 0), D(2026, 12, 11, 15, 0), True)   # Friday's in progress
    assert at(2026, 12, 12, 10, 0) == (D(2026, 12, 11, 15, 0), D(2026, 12, 14, 15, 0), False)  # Saturday: Monday's next
    assert at(2026, 12, 14, 9, 0) == (D(2026, 12, 11, 15, 0), D(2026, 12, 14, 15, 0), True)    # Monday morning
    prof = _target(svc, "ES", {}, 30, T(2026, 12, 10, 15, 0))[0]
    assert prof.TimeStart == datetime(2026, 12, 10, 9, 0)   # its first bar: 08:30-09:00, stamped at its close


def test_filter_by_time_off_watches_the_globex_days(tmp_path):
    """With Filter by Time off a session is the 17:00-16:00 CT Globex day: Wednesday's until 16:00 Thursday, then
    Thursday's (from Wednesday 17:00), through the evening."""
    svc = _service(tmp_path, "ES")
    off = {"FilterByTime": False}
    at = lambda *a: _target(svc, "ES", off, 30, T(*a))   # noqa: E731
    prof, switch, pending = at(2026, 12, 10, 15, 59, 59)
    assert (prof.TimeStart, prof.TimeEnd, ct(switch), pending) == (
        datetime(2026, 12, 8, 17, 30), datetime(2026, 12, 9, 16, 0), datetime(2026, 12, 10, 16, 0), True)
    prof, switch, pending = at(2026, 12, 10, 16, 0)
    assert (prof.TimeStart, prof.TimeEnd, ct(switch), pending) == (
        datetime(2026, 12, 9, 17, 30), datetime(2026, 12, 10, 16, 0), datetime(2026, 12, 11, 16, 0), False)
    assert _ends(at(2026, 12, 10, 18, 0)) == (datetime(2026, 12, 10, 16, 0), datetime(2026, 12, 11, 16, 0), True)


@pytest.mark.parametrize("filt", [True, False])
def test_an_rth_chart_switches_at_its_close(tmp_path, filt):
    """An RTH chart's profile (the regular hours' bars only, saved at the next morning's first bar): its POC is the
    target from the RTH close, Filter by Time on or off, through the night."""
    svc = _service(tmp_path, "ES")
    at = lambda *a: _ends(_target(svc, "ES", {"FilterByTime": filt}, 30, T(*a), rth=True))   # noqa: E731
    D = datetime
    assert at(2026, 12, 10, 14, 59, 59) == (D(2026, 12, 9, 15, 0), D(2026, 12, 10, 15, 0), True)
    assert at(2026, 12, 10, 15, 0) == (D(2026, 12, 10, 15, 0), D(2026, 12, 11, 15, 0), False)
    assert at(2026, 12, 11, 3, 0) == (D(2026, 12, 10, 15, 0), D(2026, 12, 11, 15, 0), False)


@pytest.mark.parametrize("sym, close", [("CL", (13, 30)), ("GC", (12, 30))])
def test_instrument_hours_move_the_switch(tmp_path, sym, close):
    """With Use Instrument Hours on (the default), 0830-1500 runs at CL's 0800-1330 and GC's 0720-1230: the switch is at
    their close. Off, it runs as typed: 15:00."""
    svc = _service(tmp_path, sym)
    h, m = close
    at = lambda typed, *a: _ends(_target(svc, sym, typed, 30, T(*a)))   # noqa: E731
    D = datetime
    before = at({}, 2026, 12, 10, h, m - 1, 59)
    assert before == (D(2026, 12, 9, h, m), D(2026, 12, 10, h, m), True)
    assert at({}, 2026, 12, 10, h, m) == (D(2026, 12, 10, h, m), D(2026, 12, 11, h, m), False)
    off = {"UseInstrumentHours": False}
    assert at(off, 2026, 12, 10, 14, 59) == (D(2026, 12, 9, 15, 0), D(2026, 12, 10, 15, 0), True)
    assert at(off, 2026, 12, 10, 15, 0) == (D(2026, 12, 10, 15, 0), D(2026, 12, 11, 15, 0), False)


def test_holidays_halts_and_early_closes(tmp_path):
    """Thanksgiving (ES halts at 12:00, CL at 13:30) and the day after (ES closes at 12:15): with Filter by Time off the
    Globex day ends at the halt or early close, and so the switch; an RTH chart's at its early close. With Filter by
    Time on, at the end of Session Time (the market is shut from the halt on, so nothing is watched meanwhile)."""
    sessions.set_calendar(load_holidays(ROOT / "config"))
    try:
        es = _service(tmp_path, "ES", end=datetime(2026, 12, 1, 12, 0), holidays=True)
        off = {"FilterByTime": False}
        at = lambda typed, *a, **k: _ends(_target(es, "ES", typed, 30, T(*a), **k))   # noqa: E731
        D = datetime
        assert at(off, 2026, 11, 26, 11, 59) == (D(2026, 11, 25, 16, 0), D(2026, 11, 26, 12, 0), True)
        assert at(off, 2026, 11, 26, 12, 0) == (D(2026, 11, 26, 12, 0), D(2026, 11, 27, 12, 15), False)
        assert at(off, 2026, 11, 27, 12, 15) == (D(2026, 11, 27, 12, 15), D(2026, 11, 30, 16, 0), False)
        assert at(off, 2026, 11, 27, 12, 14) == (D(2026, 11, 26, 12, 0), D(2026, 11, 27, 12, 15), True)
        assert at(off, 2026, 11, 27, 12, 15, rth=True) == (D(2026, 11, 27, 12, 15), D(2026, 11, 30, 15, 0), False)
        assert at({}, 2026, 11, 26, 14, 0) == (D(2026, 11, 25, 15, 0), D(2026, 11, 26, 15, 0), True)
        assert at({}, 2026, 11, 26, 15, 0) == (D(2026, 11, 26, 12, 0), D(2026, 11, 27, 15, 0), False)
        cl = _service(tmp_path, "CL", end=datetime(2026, 12, 1, 12, 0), holidays=True)
        assert _ends(_target(cl, "CL", off, 60, T(2026, 11, 26, 13, 30))) == (
            D(2026, 11, 26, 13, 30), D(2026, 11, 27, 13, 45), False)
        assert _ends(_target(cl, "CL", {}, 60, T(2026, 11, 26, 13, 30))) == (
            D(2026, 11, 26, 13, 30), D(2026, 11, 27, 13, 30), False)
    finally:
        sessions.set_calendar({"days": []})


def test_daylight_saving_changes(tmp_path):
    """The switch is at the CT wall time on either side of a change: 15:00 CDT is 20:00 UTC, 15:00 CST 21:00 UTC (DST
    ended Sunday Nov 1 2026 and began Sunday Mar 8 2026); the Globex day that opened Sunday Nov 1 ends Monday 16:00 CST."""
    utc = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc).replace(tzinfo=None)   # noqa: E731
    fall = _service(tmp_path, "ES", end=datetime(2026, 11, 3, 12, 0), days=20)
    prof, switch, _ = _target(fall, "ES", {}, 30, T(2026, 11, 2, 10, 0))
    assert (utc(epoch_ms(prof.TimeEnd)), utc(switch)) == (datetime(2026, 10, 30, 20, 0), datetime(2026, 11, 2, 21, 0))
    prof, switch, _ = _target(fall, "ES", {"FilterByTime": False}, 30, T(2026, 11, 2, 15, 59))
    assert (utc(epoch_ms(prof.TimeEnd)), utc(switch)) == (datetime(2026, 10, 30, 21, 0), datetime(2026, 11, 2, 22, 0))
    prof = _target(fall, "ES", {"FilterByTime": False}, 30, T(2026, 11, 2, 16, 0))[0]
    assert (prof.TimeStart, prof.TimeEnd) == (datetime(2026, 11, 1, 17, 30), datetime(2026, 11, 2, 16, 0))
    spring = _service(tmp_path, "ES", end=datetime(2026, 3, 10, 12, 0), days=20)
    prof, switch, _ = _target(spring, "ES", {}, 30, T(2026, 3, 9, 10, 0))
    assert (utc(epoch_ms(prof.TimeEnd)), utc(switch)) == (datetime(2026, 3, 6, 21, 0), datetime(2026, 3, 9, 20, 0))


def test_session_times_it_cannot_read_or_that_hold_no_time():
    """A Session Time the profile can't read filters nothing: one profile per day of the bars' close, complete at
    midnight. One whose start is its end holds no bar: no target, ever."""
    junk = own_hours(tpo.settings({"SessionTime": "junk"}), None)
    assert ct(next_close(T(2026, 12, 10, 10, 0), junk, None, None)) == datetime(2026, 12, 11, 0, 0)
    none = tpo.settings({"SessionTime": "0900-0900"})
    assert next_close(T(2026, 12, 10, 10, 0), none, None, None) is None
    overnight = tpo.settings({"SessionTime": "1700-0830"})
    assert ct(next_close(T(2026, 12, 10, 7, 0), overnight, None, None)) == datetime(2026, 12, 10, 8, 30)
    assert ct(next_close(T(2026, 12, 10, 8, 30), overnight, None, None)) == datetime(2026, 12, 11, 8, 30)


@pytest.mark.parametrize("typed", [{}, {"FilterByTime": False}, {"BlockMinutes": 15, "TargetRows": 40},
                                   {"AutoRowHeight": False, "RowHeightTicks": 3}, {"SessionTime": "1700-0830"},
                                   {"SessionTime": "junk"}])
def test_its_few_sessions_give_the_charts_poc(tmp_path, typed):
    """The alert loads the fewest sessions a chart does (SESSIONS); the chart's 3 + 15 + 3 give the same profile and POC
    for the session it watches, at any time, on 5-, 30- and 60-minute bars, all hours and RTH. And a session it takes as
    complete before the chart saves it (the chart saves at its next bar) is the profile the chart draws once saved."""
    svc = _service(tmp_path, "ES", days=26, seed=3)
    rows = lambda p: [(r.Price, list(r.Letters)) for r in p.Rows]   # noqa: E731
    checked, seen = 0, set()
    for minutes in (5, 30, 60):
        for rth in (False, True):
            for k in range(0, 6 * 24, 13):
                now = T(2026, 12, 7, 0, 0) + k * 3_600_000 + 13 * 60_000
                mine = _target(svc, "ES", typed, minutes, now, rth)
                chart = _target(svc, "ES", typed, minutes, now, rth, back=None)
                assert mine[1:] == chart[1:], (minutes, rth, ct(now))
                if mine[0] is None:
                    continue
                checked += 1
                a, b = mine[0], chart[0]
                assert (a.TimeStart, a.TimeEnd, a.PocPrice, a.TickStep, rows(a)) == \
                       (b.TimeStart, b.TimeEnd, b.PocPrice, b.TickStep, rows(b)), (minutes, rth, ct(now))
                if (minutes, rth, a.TimeStart) in seen:
                    continue
                seen.add((minutes, rth, a.TimeStart))
                # the chart a day later, with every bar since: this session's profile, the same POC (saved by then, or
                # on an RTH chart over a weekend still the engine's live one, saved at Monday's first bar)
                inst = INST["ES"]
                s = own_hours(tpo.settings(typed), inst.rth)
                later = now + 86_400_000
                eng, _ = svc._engine("ES", 0.25, minutes, s, later // 60_000 * 60_000, [], later,
                                     inst.rth if rth else None, False, None)
                live = [eng.BuildProfileFromMap(eng.liveRows, eng.drawStartTime, eng.lastSessBarTime, eng.liveStep)] \
                    if eng.hasLive and eng.liveRows else []
                saved = next(p for p in [*eng.saved, *live] if p.TimeStart == a.TimeStart)
                assert (saved.TimeEnd, saved.PocPrice, rows(saved)) == (a.TimeEnd, a.PocPrice, rows(a))
    assert checked >= 30 and len(seen) >= 12, (checked, len(seen))   # (an overnight Session Time: none on an RTH chart)


# ---- the alert on a market: the cross, never from history, off by default, kept ----------------------------------------

NOW = T(2026, 12, 10, 10, 0)   # Thursday 10:00 CT: the target is Wednesday's session


def _market(tmp_path, monkeypatch, now=NOW, seed=7):
    """A market whose store holds ES's synthetic minutes to Friday Dec 11 16:00, its clock at `now` (moved with
    clock()); alerts and every broadcast recorded."""
    clock = {"t": now / 1000}
    monkeypatch.setattr(time, "time", lambda: clock["t"])
    m, notifier = build_market(tmp_path, monkeypatch)
    bars = synth(30, seed, datetime(2026, 12, 11, 16, 0))
    m.store.insert_bars_if_missing("ES", [Bar(t=b.t, o=b.o, h=b.h, l=b.l, c=b.c, v=b.v) for b in bars])
    heard = []
    m.broadcast = lambda msg: heard.append(msg)
    m.heard = heard
    m.clock = lambda ms: clock.__setitem__("t", ms / 1000)
    return m, notifier


async def _built(m, sym="ES", builds=1):
    """Waits for the symbol's watch to have run its engine `builds` times."""
    for _ in range(2000):
        w = m.tpo_alerts.watches.get(sym)
        if w is not None and w.builds >= builds and w.task is None:
            return w
        await asyncio.sleep(0.005)
    raise AssertionError("the TPO alert's engine never ran")


def _chart_poc(m, now, typed=None, minutes=30, rth=False):
    """The POC of the chart's profile of the session the alert should watch: /api/tpo's own engine and window."""
    inst = m.instruments["ES"]
    s = own_hours(tpo.settings(typed or {}), inst.rth)
    eng, _ = m.tpo._engine("ES", 0.25, minutes, s, now // 60_000 * 60_000, [], now, inst.rth if rth else None)
    return pick(eng, now, s, tuple(inst.rth) if rth else None, inst.calendar)[0]


def _tick(ts, price):
    return Tick("ES", ts, price, 1, 1)


async def _settle():
    for _ in range(5):
        await asyncio.sleep(0)


def test_off_by_default_and_kept_through_a_restart(tmp_path, monkeypatch):
    """A new install: no TPO alert anywhere, nothing runs. Switched on from a chart: its bars, hours and TPO settings are
    stored and a restart runs it on them (afresh); switched off it stays off after a restart."""
    async def go():
        m, _ = _market(tmp_path, monkeypatch)
        assert m.tpo_alerts.cfg == {} and m.store.get_setting(tpo_alerts.STORE_KEY, None) is None
        await m.start([])
        await _settle()
        assert m.tpo_alerts.watches == {} and m.tpo_alerts.shown() == {}
        m.tpo_alerts.set_alerts("ES", True, 60, True, {"SessionTime": "0900-1400", "BlockMinutes": 15, "ShowLive": True})
        want = {"on": True, "minutes": 60, "rth": True,
                "set": {**{k: tpo.DEFAULTS[k] for k in tpo_alerts.KEYS}, "SessionTime": "0900-1400", "BlockMinutes": 15}}
        assert m.store.get_setting(tpo_alerts.STORE_KEY) == {"ES": want}
        w = await _built(m)
        assert (w.minutes, w.rth, w.s["SessionTime"], w.s["BlockMinutes"]) == (60, ("08:30", "15:00"), "0900-1400", 15)
        await m.stop()
        m2, _ = _market(tmp_path, monkeypatch)
        assert m2.tpo_alerts.cfg == {"ES": want}
        await m2.start([])
        w2 = await _built(m2)
        assert w2 is not w and w2.target == w.target and (w2.minutes, w2.rth) == (60, ("08:30", "15:00"))
        assert w2.tracker.points == {}
        m2.tpo_alerts.set_alerts("ES", False)
        assert m2.tpo_alerts.watches == {}
        await m2.stop()
        m3, _ = _market(tmp_path, monkeypatch)
        await m3.start([])
        await _settle()
        assert m3.tpo_alerts.watches == {} and m3.tpo_alerts.shown()["ES"]["on"] is False
        await m3.stop()
    asyncio.run(go())


def test_a_stored_config_that_does_not_check_is_off():
    """A stored config is checked as a switch from a chart is: bad bars or settings (stored by hand, or by a version with
    other checks) leave it off until switched on again; one that checks runs on as stored."""
    got = tpo_alerts.TpoAlerts._load({"ES": {"on": True, "minutes": 0}, "NQ": {"on": True, "minutes": 30, "set": {"BlockMinutes": 3}},
                                      "CL": "x", "GC": {"on": True, "minutes": 60, "rth": 1, "set": {"SessionTime": "0800-1200"}},
                                      "SI": {"on": False}})
    assert got == {"ES": {"on": False}, "NQ": {"on": False}, "SI": {"on": False},
                   "GC": {"on": True, "minutes": 60, "rth": False, "set": tpo_alerts.clean_set({"SessionTime": "0800-1200"})}}
    assert tpo_alerts.TpoAlerts._load(None) == {}


def test_it_watches_the_charts_poc_and_sends_each_cross_once_per_bar(tmp_path, monkeypatch):
    """Switched on from a 30-minute chart: Wednesday's POC, as the chart's own engine has it. Price crossing it sends
    the AMT line alerts' text with the time in CT to the app's alert path (stored, every page, the alert channels): the
    first trade only records where price is; up and down once each per 30-minute bar; a touch sends nothing and going on
    through it sends (a touch and back: test_a_touch_and_back_is_no_cross)."""
    async def go():
        m, notifier = _market(tmp_path, monkeypatch)
        m.tpo_alerts.set_alerts("ES", True, 30, False, {})
        w = await _built(m)
        prof = _chart_poc(m, NOW)
        assert w.target == (epoch_ms(prof.TimeStart), epoch_ms(prof.TimeEnd), prof.PocPrice)
        assert ct(w.target[1]) == datetime(2026, 12, 9, 15, 0) and ct(w.switch_at) == datetime(2026, 12, 10, 15, 0)
        p, t = prof.PocPrice, NOW
        said = [x for x in m.heard if x["type"] == "tpo_alerts"][-1]["alerts"]["ES"]
        assert (said["on"], said["poc"], said["next"], said["why"], said["session"]) == (True, p, w.switch_at, "", "0830-1500")
        on = m.tpo_alerts.on_live_tick
        for dt, price in [(1, p - 0.5), (2, p + 0.5), (3, p - 0.5), (4, p + 0.5), (5, p - 0.5),   # one bar
                          (1801, p + 0.5),                                                         # the next
                          (3601, p), (3602, p - 0.25),                                             # touch, then below
                          (5401, p), (5402, p + 0.25)]:                                            # touch, then above
            on(_tick(t + dt * 1000, price))
        await _settle()
        px = lambda v: f"{v:.2f}"   # noqa: E731
        want = [("Up", p + 0.5, "10:00:02"), ("Down", p - 0.5, "10:00:03"), ("Up", p + 0.5, "10:30:01"),
                ("Down", p - 0.25, "11:00:02"), ("Up", p + 0.25, "11:30:02")]
        texts = [f"[ES] TPO prior POC Cross {d} @ {px(p)} | close {px(c)} | {hms} CT" for d, c, hms in want]
        assert notifier.sent == [("ES alert", x) for x in texts]
        assert [x["event"]["message"] for x in m.heard if x["type"] == "alert"] == texts
        assert [e["message"] for e in reversed(m.store.list_events(10))] == texts
    asyncio.run(go())


def test_nothing_from_history(tmp_path, monkeypatch):
    """Price beyond the POC already when the alert starts, after a restart, after new settings and when the target
    switches to Thursday's POC at 15:00: the first trade only records; a cross after it sends. A trade after the session
    completed and before the new POC is worked out (GRACE_MS) watches nothing. A gap fill moving the POC: watched
    afresh."""
    async def go():
        m, notifier = _market(tmp_path, monkeypatch, now=T(2026, 12, 10, 14, 59, 30))
        m.tpo_alerts.set_alerts("ES", True, 30, False, {})
        w = await _built(m)
        p = w.target[2]
        t = T(2026, 12, 10, 14, 59, 31)
        on = m.tpo_alerts.on_live_tick
        on(_tick(t, p + 3))          # switched on with price above: nothing
        on(_tick(t + 1000, p - 3))   # a cross: sent
        await _settle()
        assert len(notifier.sent) == 1 and "Cross Down" in notifier.sent[0][1]
        # new settings: afresh, price beyond it
        m.tpo_alerts.set_alerts("ES", True, 30, False, {"BlockMinutes": 15})
        w = await _built(m)
        on(_tick(t + 5000, w.target[2] + 3))
        await _settle()
        assert len(notifier.sent) == 1
        # Thursday's session completes at 15:00: Wednesday's POC is watched no more, crossed or not
        on(_tick(T(2026, 12, 10, 15, 0, 1), p - 3))
        on(_tick(T(2026, 12, 10, 15, 0, 2), p + 3))
        assert w.tracker.points[NAME][0] == w.target[2] + 3   # its last trade before 15:00: the ones after not watched
        m.clock(T(2026, 12, 10, 15, 0, 4))
        m.tpo_alerts.step()
        w = await _built(m, builds=2)
        q = w.target[2]
        assert ct(w.target[1]) == datetime(2026, 12, 10, 15, 0) and q == _chart_poc(m, T(2026, 12, 11, 10, 0), {"BlockMinutes": 15}).PocPrice
        assert w.tracker.points == {}
        on(_tick(T(2026, 12, 10, 15, 0, 5), q + 7))    # price beyond the new POC as it switches: nothing
        on(_tick(T(2026, 12, 10, 15, 0, 6), q + 6))
        await _settle()
        assert len(notifier.sent) == 1
        on(_tick(T(2026, 12, 10, 15, 0, 7), q - 1))    # a live cross of it: sent
        await _settle()
        assert len(notifier.sent) == 2 and f"Cross Down @ {q:.2f}" in notifier.sent[1][1]
        # a gap fill that moves the POC: watched afresh, price beyond it
        m.store.db.execute("UPDATE bars_1m SET h=h+40 WHERE symbol='ES' AND t>=? AND t<?",
                           (T(2026, 12, 10, 9, 0), T(2026, 12, 10, 14, 0)))
        m.store.db.commit()
        m.tpo.forget("ES")
        m.tpo_alerts.history_changed("ES")
        w = await _built(m, builds=3)
        r = w.target[2]
        assert r != q and w.tracker.points == {}
        on(_tick(T(2026, 12, 10, 15, 1, 0), r - 9))
        await _settle()
        assert len(notifier.sent) == 2
        # a restart with price beyond it: nothing; then a cross
        await m.stop()
        m2, notifier2 = _market(tmp_path, monkeypatch, now=T(2026, 12, 10, 15, 2))
        await m2.start([])
        w2 = await _built(m2)
        m2.tpo_alerts.on_live_tick(_tick(T(2026, 12, 10, 15, 2, 1), w2.target[2] + 9))
        m2.tpo_alerts.on_live_tick(_tick(T(2026, 12, 10, 15, 2, 2), w2.target[2] + 8))
        await _settle()
        assert notifier2.sent == []
        m2.tpo_alerts.on_live_tick(_tick(T(2026, 12, 10, 15, 2, 3), w2.target[2] - 8))
        await _settle()
        assert len(notifier2.sent) == 1
        await m2.stop()
    asyncio.run(go())


def test_held_while_history_is_filled_and_after_a_roll(tmp_path, monkeypatch):
    """While the stretch before the live trades is filled (gapfill.filling), a cross counts as sent and is not sent (the
    AMT Toolkit's hold). A roll pauses it: the prior session's POC is the old contract's, so nothing is watched, also
    after the 15 minutes from the new contract's first trade (test_a_roll_pauses_it_until_a_session_from_after_it)."""
    async def go():
        m, notifier = _market(tmp_path, monkeypatch)
        m.tpo_alerts.set_alerts("ES", True, 30, False, {})
        w = await _built(m)
        p, t, on = w.target[2], NOW, m.tpo_alerts.on_live_tick
        m.gapfill.windows["ES"] = SimpleNamespace(stale=True)
        assert gapfill.filling(m, "ES")
        on(_tick(t + 1000, p - 1))
        on(_tick(t + 2000, p + 1))
        del m.gapfill.windows["ES"]
        on(_tick(t + 3000, p - 1))
        on(_tick(t + 4000, p + 1))   # Up was counted as sent in this bar
        await _settle()
        assert [x[1].split(" @")[0] for x in notifier.sent] == ["[ES] TPO prior POC Cross Down"]
        m.tpo_alerts.rolled("ES")
        assert w.tracker.points == {}
        on(_tick(t + 1_801_000, p - 1))   # the new contract's first trade: the hold starts
        on(_tick(t + 1_802_000, p + 1))
        m.clock(t + 16 * 60_000)
        on(_tick(t + 1_803_000, p - 1))
        await _settle()
        assert [x[1].split(" @")[0] for x in notifier.sent] == ["[ES] TPO prior POC Cross Down"]   # paused
    asyncio.run(go())


def test_an_rth_charts_alert_watches_the_regular_hours(tmp_path, monkeypatch):
    """Switched on from an RTH chart: the RTH profile's POC, and only trades in the regular hours watched, each day
    afresh from the open (the night's moves are none of the RTH chart's)."""
    async def go():
        m, notifier = _market(tmp_path, monkeypatch, now=T(2026, 12, 10, 7, 0))
        m.tpo_alerts.set_alerts("ES", True, 30, True, {})
        w = await _built(m)
        prof = _chart_poc(m, T(2026, 12, 10, 7, 0), rth=True)
        assert w.target[2] == prof.PocPrice and w.rth == ("08:30", "15:00")
        p, on = w.target[2], m.tpo_alerts.on_live_tick
        on(_tick(T(2026, 12, 10, 7, 0, 1), p - 1))
        on(_tick(T(2026, 12, 10, 7, 0, 2), p + 1))    # before the open: not watched
        on(_tick(T(2026, 12, 10, 8, 30, 1), p - 1))   # the open: where price is
        await _settle()
        assert notifier.sent == []
        on(_tick(T(2026, 12, 10, 8, 30, 2), p + 1))
        await _settle()
        assert len(notifier.sent) == 1 and "Cross Up" in notifier.sent[0][1]
    asyncio.run(go())


def test_live_trades_only_reach_it_and_its_errors_never_stop_the_feed(tmp_path, monkeypatch):
    """Market.on_tick hands it live trades only (a gap fill's and buffered trades are history). A check that fails is
    logged; the trade goes on (the feed never stops over the alert)."""
    async def go():
        m, _ = _market(tmp_path, monkeypatch)
        m.tpo_alerts.set_alerts("ES", True, 30, False, {})
        w = await _built(m)
        seen, observe = [], w.tracker.Observe
        w.tracker.Observe = lambda *a: (seen.append(a[1]), observe(*a))[1]
        m.on_tick(_tick(NOW + 1000, 6800.0), live=False)
        m.on_tick(_tick(NOW + 2000, 6800.25), live=True)
        assert seen == [6800.25]

        def broken(*a):
            raise RuntimeError("a bug")
        w.tracker.Observe = broken
        m.on_tick(_tick(NOW + 3000, 6800.5), live=True)
        assert m.last_tick["ES"].price == 6800.5
    asyncio.run(go())


def test_the_api_and_what_every_page_hears(tmp_path, monkeypatch):
    """PUT /api/tpo/alerts/ES switches it with the chart's bars, hours and settings (a chart that is not a minute or
    hour chart, or bad settings, refused; an unknown symbol 404); GET gives each symbol's with the POC watched, and so
    does each page's hello; every page hears each change ("tpo_alerts")."""
    from fastapi.testclient import TestClient
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "none")
    from chartsrv.app import app
    with TestClient(app) as c:
        m = app.state.market
        heard, orig = [], m.broadcast
        m.broadcast = lambda msg: (heard.append(msg), orig(msg))[1]
        assert c.get("/api/tpo/alerts").json() == {"alerts": {}}
        assert c.put("/api/tpo/alerts/ES", json={"on": True}).status_code == 400            # no minute or hour chart
        assert c.put("/api/tpo/alerts/ES", json={"on": True, "minutes": 30, "set": {"BlockMinutes": 3}}).status_code == 400
        assert c.put("/api/tpo/alerts/ZZZ", json={"on": False}).status_code == 404
        r = c.put("/api/tpo/alerts/ES", json={"on": True, "minutes": 30, "rth": False, "set": {"SessionTime": "0900-1500"}})
        assert r.status_code == 200 and r.json()["on"] is True and r.json()["set"]["SessionTime"] == "0900-1500"
        assert [x["alerts"]["ES"]["on"] for x in heard if x["type"] == "tpo_alerts"][:1] == [True]
        for _ in range(400):
            got = c.get("/api/tpo/alerts?symbol=ES").json()["alerts"]["ES"]
            if got.get("why") != tpo_alerts.STARTING:
                break
            time.sleep(0.01)
        assert got["why"] == tpo_alerts.NONE_YET and got["poc"] is None   # a fresh store: no completed session
        with c.websocket_connect("/ws") as ws:   # a page that connects has them with its hello
            assert ws.receive_json()["tpo_alerts"]["ES"] == got
        assert c.get("/api/health").json()["tpo_alerts"]["ES"]["why"] == tpo_alerts.NONE_YET
        assert c.put("/api/tpo/alerts/ES", json={"on": False}).json()["on"] is False
        assert c.get("/api/tpo/alerts").json()["alerts"]["ES"]["on"] is False
        assert heard[-1]["type"] == "tpo_alerts" and heard[-1]["alerts"]["ES"]["on"] is False


def test_one_trade_costs_a_comparison_and_the_engine_runs_only_at_the_switch(tmp_path, monkeypatch):
    """The engine runs when the alert starts and once after each session completes, never per trade: 20,000 trades run it
    no more; a trade costs microseconds. Each switch runs it, also with nothing traded since."""
    async def go():
        m, _ = _market(tmp_path, monkeypatch, now=T(2026, 12, 11, 14, 0))
        runs, engine = [], m.tpo.engine

        async def counted(*a, **k):
            runs.append(a)
            return await engine(*a, **k)
        m.tpo.engine = counted
        m.tpo_alerts.set_alerts("ES", True, 30, False, {})
        w = await _built(m)
        p, on = w.target[2], m.tpo_alerts.on_live_tick
        ticks = [_tick(T(2026, 12, 11, 14, 0) + i * 50, p + (0.25 if i % 7 < 3 else -0.25)) for i in range(20_000)]
        t0 = time.perf_counter()
        for tk in ticks:
            on(tk)
        per = (time.perf_counter() - t0) / len(ticks)
        assert per < 100e-6, per
        m.tpo_alerts.step()
        await _settle()
        assert len(runs) == 1
        m.last_tick["ES"] = ticks[-1]
        m.clock(T(2026, 12, 11, 15, 0, 4))   # Friday's session completes
        m.tpo_alerts.step()
        w = await _built(m, builds=2)
        assert len(runs) == 2 and ct(w.switch_at) == datetime(2026, 12, 14, 15, 0) and not w.pending   # Monday's
        m.clock(T(2026, 12, 14, 15, 0, 4))   # nothing traded since Friday (the feed off): it runs all the same
        m.tpo_alerts.step()
        w = await _built(m, builds=3)
        assert len(runs) == 3 and ct(w.switch_at) == datetime(2026, 12, 15, 15, 0)
    asyncio.run(go())



# ---- the review's fixes: a gap fill, a strict cross, a roll's pause, the grace, the night on an RTH chart, the API ----

def test_a_gap_fill_watches_nothing_until_its_new_poc(tmp_path, monkeypatch):
    """Switched on at 15:05 with Thursday's 11:00-14:59 missing from the store: its POC is from part of the session. The
    gap fill stores them and Market.history_changed works the POC out again; until that is done nothing is watched (a
    cross of the old POC sends nothing), and the new POC's first trade only records where price is."""
    async def go():
        now = T(2026, 12, 10, 15, 5)
        m, notifier = _market(tmp_path, monkeypatch, now=now)
        span = (T(2026, 12, 10, 11, 0), T(2026, 12, 10, 15, 0))
        held = m.store.db.execute("SELECT t, o, h, l, c, v FROM bars_1m WHERE symbol='ES' AND t>=? AND t<?", span).fetchall()
        m.store.db.execute("DELETE FROM bars_1m WHERE symbol='ES' AND t>=? AND t<?", span)
        m.store.db.commit()
        m.tpo_alerts.set_alerts("ES", True, 30, False, {})
        w = await _built(m)
        stale, on = w.target[2], m.tpo_alerts.on_live_tick
        assert ct(w.target[1]) == datetime(2026, 12, 10, 11, 0)   # the session's last bar before the hole
        on(_tick(now + 1000, stale + 0.25))
        m.store.insert_bars_if_missing("ES", [Bar(t=r[0], o=r[1], h=r[2], l=r[3], c=r[4], v=r[5]) for r in held])
        m.history_changed("ES")   # the fill done: Market tells the alert
        assert w.tracker.points == {}
        on(_tick(now + 1500, stale + 0.25))
        on(_tick(now + 2000, stale - 0.25))   # the old POC crossed before the new one is worked out: not watched
        await _settle()
        assert notifier.sent == []
        w = await _built(m, builds=2)
        fresh = w.target[2]
        assert fresh != stale and fresh == _chart_poc(m, now).PocPrice and ct(w.target[1]) == datetime(2026, 12, 10, 15, 0)
        side = 1 if stale - 0.25 > fresh else -1
        on(_tick(now + 3000, fresh + side))         # where price is now: recorded only
        on(_tick(now + 4000, fresh - side))         # a live cross of the new POC
        await _settle()
        assert [x[1].split(" | ")[0] for x in notifier.sent] == [
            f"[ES] TPO prior POC Cross {'Down' if side > 0 else 'Up'} @ {fresh:.2f}"]
        # a gap fill that leaves the POC where it was: watched afresh all the same (its first trade only records)
        on(_tick(now + 5000, fresh - side - 1))   # price on the same side as before the fill...
        m.history_changed("ES")
        w = await _built(m, builds=3)
        assert w.target[2] == fresh
        on(_tick(now + 6000, fresh + side))       # ...and on the other side after it: recorded only
        await _settle()
        assert len(notifier.sent) == 1
    asyncio.run(go())


def test_a_touch_and_back_is_no_cross(tmp_path, monkeypatch):
    """Only a real cross counts: price down to the POC and back up (or up to it and back down) sends nothing, however
    long it sits there; through it sends, once per direction per bar. A first trade at the POC takes no side. The AMT
    Toolkit's own tracker is left as it is (it sends the bounce as a cross)."""
    async def go():
        m, notifier = _market(tmp_path, monkeypatch)
        m.tpo_alerts.set_alerts("ES", True, 30, False, {})
        w = await _built(m)
        p, t, on = w.target[2], NOW, m.tpo_alerts.on_live_tick
        steps = [(1, p), (2, p + 0.5),                          # first at the POC: no side; then above: recorded
                 (3, p), (4, p), (5, p + 0.25),                 # down to it and back up: nothing
                 (1801, p + 0.5), (1802, p), (1803, p - 0.25),  # the next bar: down through it: Cross Down
                 (3601, p), (3602, p - 0.5),                    # up to it and back down: nothing
                 (5401, p), (5402, p + 0.25)]                   # up through it: Cross Up
        for dt, price in steps:
            on(_tick(t + dt * 1000, price))
        await _settle()
        assert [x[1].split(" | ")[0] for x in notifier.sent] == [f"[ES] TPO prior POC Cross Down @ {p:.2f}",
                                                               f"[ES] TPO prior POC Cross Up @ {p:.2f}"]
    asyncio.run(go())
    from chartsrv.amt import LevelAlertTracker, LevelWatch
    amt_tracker, line = LevelAlertTracker(), [LevelWatch("pdPOC", 100.0, 0.0, True, False)]
    got = [n.Key for price in (100.5, 100.0, 100.25) for n in amt_tracker.Observe(line, price, "Cross", "ES", 0.25)]
    assert got == ["pdPOCUp"]   # the AMT line alerts' Cross: unchanged


def test_the_strict_cross_takes_a_moved_line_afresh():
    """StrictCross on its own: a line whose price moved (not Moving) starts with no side, as the AMT tracker starts it
    with no point: price below the old price and above the new one is no cross of the new one."""
    from chartsrv.amt import LevelWatch
    x = tpo_alerts.StrictCross()
    old, new = [LevelWatch(NAME, 100.0, 0.0, True, False)], [LevelWatch(NAME, 200.0, 0.0, True, False)]
    assert x.Observe(old, 99.0, "Cross", "ES", 0.25) == [] and x.side == {NAME: -1}
    assert x.Observe(new, 250.0, "Cross", "ES", 0.25) == [] and x.side == {NAME: 1}
    assert [n.Key for n in x.Observe(new, 199.0, "Cross", "ES", 0.25)] == [NAME + "Down"]
    assert x.Observe([], 199.0, "Cross", "ES", 0.25) == [] and x.side == {} and x.points == {}   # a line gone: forgotten


def test_a_roll_pauses_it_until_a_session_from_after_it(tmp_path, monkeypatch):
    """A roll (Market.on_contract) mid-session Thursday: the prior session's POC is the old contract's price, so nothing
    is watched, the panel says paused and when the next session comes. Thursday's session began before the roll: still
    paused after it completes (and after a restart). Friday's, all of it after the roll: its POC watched."""
    async def go():
        m, notifier = _market(tmp_path, monkeypatch)
        m.on_contract("ES", "ESZ6")   # the contract, as the feed first names it: no roll
        m.tpo_alerts.set_alerts("ES", True, 30, False, {})
        w = await _built(m)
        p, on = w.target[2], m.tpo_alerts.on_live_tick
        m.clock(NOW + 30_000)
        m.on_contract("ES", "ESH7")   # the roll
        st = m.tpo_alerts.shown()["ES"]
        assert w.target is None and (st["poc"], st["paused"], st["why"]) == (None, True, tpo_alerts.PAUSED)
        assert ct(st["next"]) == datetime(2026, 12, 10, 15, 0)
        on(_tick(NOW + 31_000, p - 1))   # the new contract's first trade
        m.clock(NOW + 20 * 60_000)       # the hold is over: still nothing watched
        on(_tick(NOW + 20 * 60_000, p + 1))
        on(_tick(NOW + 20 * 60_000 + 1000, p - 1))
        m.clock(T(2026, 12, 10, 15, 0, 4))
        m.tpo_alerts.step()
        w = await _built(m, builds=2)
        assert w.target is None and w.paused and ct(w.switch_at) == datetime(2026, 12, 11, 15, 0)   # Thursday: mixed
        await m.stop()
        m2, notifier2 = _market(tmp_path, monkeypatch, now=T(2026, 12, 10, 16, 0))
        await m2.start([])
        w2 = await _built(m2)
        assert w2.target is None and m2.tpo_alerts.shown()["ES"]["paused"] is True   # a restart: still paused
        m2.clock(T(2026, 12, 11, 15, 0, 4))
        m2.tpo_alerts.step()
        w2 = await _built(m2, builds=2)
        q = w2.target[2]
        assert not w2.paused and ct(w2.target[1]) == datetime(2026, 12, 11, 15, 0) and m2.tpo_alerts.shown()["ES"]["paused"] is False
        m2.tpo_alerts.on_live_tick(_tick(T(2026, 12, 11, 15, 0, 5), q - 1))
        m2.tpo_alerts.on_live_tick(_tick(T(2026, 12, 11, 15, 0, 6), q + 1))
        await _settle()
        await m2.stop()
        return [x for x in notifier.sent if "TPO" in x[1]], [x[1].split(" | ")[0] for x in notifier2.sent if "TPO" in x[1]], q
    first, second, q = asyncio.run(go())
    assert first == [] and second == [f"[ES] TPO prior POC Cross Up @ {q:.2f}"]


def test_the_roll_hold_starts_at_the_new_contracts_first_trade(tmp_path, monkeypatch):
    """A roll at 08:00, the new contract's first trade at 08:30, a session of 08:30-08:40 (all of it the new contract's,
    so watched once it completes): crosses until 08:45, 15 minutes from that first trade, count as sent and are not
    sent (not 15 minutes from the roll); after it, they are."""
    async def go():
        m, notifier = _market(tmp_path, monkeypatch, now=T(2026, 12, 10, 7, 59))
        m.on_contract("ES", "ESZ6")
        m.tpo_alerts.set_alerts("ES", True, 5, False, {"SessionTime": "0830-0840"})
        await _built(m)
        m.clock(T(2026, 12, 10, 8, 0))
        m.on_contract("ES", "ESH7")
        on = m.tpo_alerts.on_live_tick
        m.clock(T(2026, 12, 10, 8, 30, 1))
        on(_tick(T(2026, 12, 10, 8, 30, 1), 6000.0))   # the new contract's first trade: the hold until 08:45:01
        m.clock(T(2026, 12, 10, 8, 40, 4))
        m.tpo_alerts.step()
        w = await _built(m, builds=2)
        q = w.target[2]
        assert not w.paused and ct(w.target[1]) == datetime(2026, 12, 10, 8, 40)
        m.clock(T(2026, 12, 10, 8, 41))
        on(_tick(T(2026, 12, 10, 8, 41, 0), q - 1))
        on(_tick(T(2026, 12, 10, 8, 41, 1), q + 1))   # held
        m.clock(T(2026, 12, 10, 8, 46))
        on(_tick(T(2026, 12, 10, 8, 46, 0), q - 1))   # sent
        await _settle()
        return [x[1].split(" | ")[0] for x in notifier.sent if "TPO" in x[1]], q
    sent, q = asyncio.run(go())
    assert sent == [f"[ES] TPO prior POC Cross Down @ {q:.2f}"]


def test_the_new_poc_is_worked_out_a_grace_after_the_session_ends(tmp_path, monkeypatch):
    """Thursday's session ends at 15:00: its POC is worked out GRACE_MS (3 s) later, with the last minute's late trades
    in; before then the engine doesn't run and nothing is watched."""
    async def go():
        m, notifier = _market(tmp_path, monkeypatch, now=T(2026, 12, 10, 14, 59, 30))
        m.tpo_alerts.set_alerts("ES", True, 30, False, {})
        w = await _built(m)
        p = w.target[2]
        assert tpo_alerts.GRACE_MS >= 1000 and w.build_at == w.switch_at + tpo_alerts.GRACE_MS
        m.tpo_alerts.on_live_tick(_tick(T(2026, 12, 10, 14, 59, 31), p - 1))
        m.clock(T(2026, 12, 10, 15, 0, 1))
        m.tpo_alerts.step()
        await _settle()
        m.tpo_alerts.on_live_tick(_tick(T(2026, 12, 10, 15, 0, 1), p + 1))
        await _settle()
        assert w.builds == 1 and w.task is None and notifier.sent == []
        m.clock(T(2026, 12, 10, 15, 0, 3))
        m.tpo_alerts.step()
        w = await _built(m, builds=2)
        assert ct(w.target[1]) == datetime(2026, 12, 10, 15, 0)
    asyncio.run(go())


def test_an_rth_chart_does_not_carry_the_night_into_the_open(tmp_path, monkeypatch):
    """An RTH chart's alert on a 0830-1200 profile (the target from 12:00 to the next day's 12:00): price below the POC
    at Thursday's close and above it overnight, above at Friday's open: nothing (the night is no RTH chart's, the open's
    first trade only records); then a cross in the regular hours sends."""
    async def go():
        m, notifier = _market(tmp_path, monkeypatch, now=T(2026, 12, 10, 12, 30))
        m.tpo_alerts.set_alerts("ES", True, 30, True, {"SessionTime": "0830-1200"})
        w = await _built(m)
        p, on = w.target[2], m.tpo_alerts.on_live_tick
        assert ct(w.switch_at) == datetime(2026, 12, 11, 12, 0)
        on(_tick(T(2026, 12, 10, 14, 59), p - 1))      # Thursday's last RTH trades, below
        on(_tick(T(2026, 12, 10, 20, 0), p + 1))       # the night: above
        on(_tick(T(2026, 12, 11, 8, 30, 1), p + 1))    # Friday's open, above: recorded only
        await _settle()
        assert notifier.sent == []
        on(_tick(T(2026, 12, 11, 8, 30, 2), p - 1))    # a cross in the regular hours
        await _settle()
        assert [x[1].split(" | ")[0] for x in notifier.sent] == [f"[ES] TPO prior POC Cross Down @ {p:.2f}"]
    asyncio.run(go())


def test_the_api_takes_strict_types_and_refuses_what_it_cannot_run(tmp_path, monkeypatch):
    """on and rth true or false, minutes a whole number (422 for 1, "30", 30.0, true); minutes over 24 hours, a name in
    set that is no TPO setting, a bad value, a Session Time starting where it ends: 400, nothing stored. A TPO setting
    that only draws is taken and left out."""
    from fastapi.testclient import TestClient
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "none")
    from chartsrv.app import app
    with TestClient(app) as c:
        put = lambda body: c.put("/api/tpo/alerts/ES", json=body)   # noqa: E731
        for body in ({"on": 1, "minutes": 30}, {"on": "yes", "minutes": 30}, {"on": True, "minutes": True},
                     {"on": True, "minutes": "30"}, {"on": True, "minutes": 30.0}, {"on": True, "minutes": 30, "rth": "x"},
                     {"minutes": 30}, {"on": True, "minutes": 30, "set": []}):
            assert put(body).status_code == 422, body
        for body, says in (({"on": True, "minutes": 2880}, "up to 24 hours"), ({"on": True, "minutes": 0}, "up to 24 hours"),
                           ({"on": True, "minutes": 30, "set": {"Bogus": 1}}, "unknown TPO setting Bogus"),
                           ({"on": True, "minutes": 30, "set": {"FilterByTime": "yes"}}, "true or false"),
                           ({"on": True, "minutes": 30, "set": {"SessionTime": "0900-0900"}}, "holds no session")):
            r = put(body)
            assert r.status_code == 400 and says in r.json()["detail"], (body, r.text)
        assert c.get("/api/tpo/alerts").json() == {"alerts": {}}
        r = put({"on": True, "minutes": 1440, "set": {"ShowLive": True, "SessionTime": "0900-1400"}})
        assert r.status_code == 200 and r.json()["set"]["SessionTime"] == "0900-1400" and "ShowLive" not in r.json()["set"]
        assert put({"on": False}).json()["on"] is False
