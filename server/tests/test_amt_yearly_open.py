"""The AMT Toolkit's yearly open (yrOpen): a Tatanka Charts addition beyond the NinjaTrader v1.2.4 source.

It is the open of the year's first trade date, its Globex open the evening before (New Year's Day closed: the session
opening Jan 1 17:00 CT), found by the engine's own TradeDate rules and rolled at the new year's first trade date. When the
history fed starts later in the year, the hub looks it up once per symbol and year: the store's first 1-minute bar of that
session, else the daily bar a 1D chart shows for that day (Market._older_days). With neither there is no line and the status
says why; a later bar is never taken for the open. Its settings sit beside the weekly open's, its cross alert off by
default. Every chart of a symbol draws the same lines at the same prices, whatever its timeframe."""
import asyncio
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from amt_parity import synth
from test_hunt13_amt import FakeClient
from test_review_fixes import build_market

from chartsrv import amt, amt_hub, sessions
from chartsrv.amt_runner import AmtRunner, ct, epoch_ms
from chartsrv.bars import make_series, parse_spec
from chartsrv.config import ROOT, load_holidays
from chartsrv.models import Bar as MB, Tick
from chartsrv.store import Store, iter_bars_1m

OPEN_2026 = datetime(2026, 1, 1, 17, 0)   # New Year's Day closed: the year's first session opens that evening


def holidays():
    sessions.set_calendar(load_holidays(ROOT / "config", today=date(2026, 12, 1)))


def walk(t: datetime) -> tuple:
    """A price for each minute, its open apart from the minute before's close, so each bar's open is its own."""
    k = int((t - datetime(2025, 1, 1)).total_seconds() // 60)
    o = 6000 + (k * 7919 % 4001) * 0.25
    return o, o + 1.0, o - 1.0, o + 0.25


def minutes(start, end, fn=walk, cal="equity"):
    out, t = [], start
    while t < end:
        ms = epoch_ms(t)
        if sessions.is_open(ms, cal):
            o, h, lo, c = fn(t)
            out.append(MB(t=ms, o=o, h=h, l=lo, c=c, v=100))
        t += timedelta(minutes=1)
    return out


def run(bars, n=30, cal="equity", settings=None, opens=None, notes=None):
    r = AmtRunner("ES", 0.25, n, amt.Settings(settings or {}), calendar=cal)
    r.year_opens, r.year_notes = dict(opens or {}), dict(notes or {})
    for m in bars:
        r.add_minute(m)
    r.commit_ready()
    f, _ = r.preview()
    return f, r


def yr(f):
    return next((li for li in f.Lines if li.Name == "yrOpen"), None)


# ---- the engine ---------------------------------------------------------------------------------------------------------

def test_the_yearly_open_is_the_first_bar_of_the_years_first_trade_date():
    """2026: New Year's Day closed, the first trade date is Friday Jan 2 and its session opened Jan 1 17:00 CT: that
    bar's open, on 1, 5, 15 and 30 minute bars, drawn from there as the weekly open is (its settings, the Opens labels)."""
    holidays()
    bars = minutes(datetime(2025, 12, 29, 17), datetime(2026, 1, 6, 10))
    for n in (1, 5, 15, 30):
        f, r = run(bars, n)
        li = yr(f)
        assert li is not None and (li.Price, li.Start) == (walk(OPEN_2026)[0], OPEN_2026), n
        assert r.engine.TradeDate(OPEN_2026) == datetime(2026, 1, 2)
        assert (li.Group, li.Color, li.TextColor, li.Width, li.Style, li.Offset, li.Size, li.Extend, li.Label) == \
            ("Opens", 0xFF00BCD4, 0xFF00BCD4, 2, "Solid", 2, "Normal", "None", True)
        w = next(x for x in f.Watches if x.Name == "Yearly Open")
        assert w.Price == li.Price and not w.Enabled and not w.Moving   # its alert is off by default
        assert "Yearly open" not in r.warning(f)


def test_the_years_first_trade_date_is_the_engines_own_not_the_calendar_day():
    """Without a holiday calendar Dec 31's 17:00 session trades for Jan 1, so it opens the year: its 17:00 bar's open,
    not the bar at midnight (the calendar's new year) nor Jan 1's 17:00 one."""
    bars = minutes(datetime(2025, 12, 29, 17), datetime(2026, 1, 2, 10), cal=None)
    for n in (1, 30):
        li = yr(run(bars, n, cal=None)[0])
        assert (li.Price, li.Start) == (walk(datetime(2025, 12, 31, 17))[0], datetime(2025, 12, 31, 17)), n
        assert li.Price not in (walk(datetime(2026, 1, 1))[0], walk(OPEN_2026)[0])


def test_it_rolls_at_the_new_years_first_trade_date():
    """Late December it is the year's open (here the stored 2026 one, the history starting in December); from the first
    bar of 2027's first trade date (Jan 1 a Friday, closed: Sunday Jan 3 17:00) that bar's open."""
    holidays()
    seeded = {2026: (epoch_ms(OPEN_2026), 6123.25)}
    december = minutes(datetime(2026, 12, 28, 17), datetime(2026, 12, 31, 15))
    li = yr(run(december, opens=seeded)[0])
    assert (li.Price, li.Start) == (6123.25, OPEN_2026)
    january = minutes(datetime(2026, 12, 31, 15), datetime(2027, 1, 5, 10))
    for n in (1, 5, 30):
        li = yr(run(december + january, n, opens=seeded)[0])
        assert (li.Price, li.Start) == (walk(datetime(2027, 1, 3, 17))[0], datetime(2027, 1, 3, 17)), n


@pytest.mark.parametrize("cal", ["equity", None])
def test_history_from_later_in_the_year_never_takes_a_later_bar_for_the_open(cal):
    """History from a mid-year Sunday's 17:00 open (a week's first bar, not the year's), nothing stored for the year: no
    line and no watch, and the status says why."""
    if cal:
        holidays()
    f, r = run(minutes(datetime(2026, 9, 13, 17), datetime(2026, 9, 16, 10), cal=cal), cal=cal)
    assert yr(f) is None and not [w for w in f.Watches if w.Name == "Yearly Open"]
    assert "Yearly open: no stored bar from the year's first session." in r.warning(f)
    note = "no stored 1-minute or daily bar from the year's first session (2026-01-01 17:00 CT)"
    f, r = run(minutes(datetime(2026, 9, 13, 17), datetime(2026, 9, 16, 10), cal=cal), cal=cal, notes={2026: note})
    assert yr(f) is None and f"Yearly open: {note}." in r.warning(f)


def test_history_from_later_in_the_year_takes_the_open_found_for_it():
    """The same history with the year's open found (the hub's lookup): drawn from that session's open at its price."""
    holidays()
    f, r = run(minutes(datetime(2026, 9, 13, 17), datetime(2026, 9, 16, 10)), opens={2026: (epoch_ms(OPEN_2026), 6123.25)})
    assert (yr(f).Price, yr(f).Start) == (6123.25, OPEN_2026) and "Yearly open" not in r.warning(f)


def test_show_yearly_open_off_draws_no_line_and_watches_nothing():
    holidays()
    f, r = run(minutes(datetime(2025, 12, 29, 17), datetime(2026, 1, 6, 10)), settings={"yr_showOpen": False})
    assert yr(f) is None and not [w for w in f.Watches if w.Name == "Yearly Open"] and "Yearly open" not in r.warning(f)
    assert next(li for li in f.Lines if li.Name == "wkOpen")   # the rest as before


# ---- the settings ---------------------------------------------------------------------------------------------------

def test_the_settings_sit_beside_the_weekly_opens_with_their_defaults():
    want = {"yr_showOpen": True, "yr_c_open": 0xFF00BCD4, "yr_open_width": 2, "yr_open_offset": 2, "yr_open_style": "Solid",
            "yr_open_lb_size": "Normal", "yr_alert_open": False}
    assert {k: amt.DEFAULTS[k] for k in want} == want and {k: amt_hub.DEFAULTS[k] for k in want} == want
    names = [x["name"] for x in amt_hub.SCHEMA if x["group"] == "8. Daily & Weekly Open"]
    for wk, yrs in (("wk_open_style", ["yr_showOpen", "yr_c_open", "yr_open_width", "yr_open_style"]),
                    ("wk_open_offset", ["yr_open_lb_size", "yr_open_offset"]), ("wk_alert_open", ["yr_alert_open"])):
        i = names.index(wk)
        assert names[i + 1:i + 1 + len(yrs)] == yrs, names
    spec = amt_hub.SCHEMA_BY_NAME
    assert (spec["yr_open_style"]["choices"], spec["yr_open_lb_size"]["choices"]) == \
        (spec["wk_open_style"]["choices"], spec["wk_open_lb_size"]["choices"])
    assert {spec[k]["type"] for k in ("yr_showOpen", "yr_alert_open")} == {"bool"} and spec["yr_c_open"]["type"] == "color"
    assert all(spec[k]["description"].startswith("Tatanka Charts addition") for k in ("yr_showOpen", "yr_alert_open"))
    # its alert switch is the symbol's, as every alert switch; on, the alert runner draws the line to watch it
    assert "yr_alert_open" in amt_hub.PER_SYMBOL and "yr_showOpen" not in amt_hub.SHARED
    assert amt_hub.alert_overrides({"yr_alert_open": True, "yr_showOpen": False}) == {"yr_alert_open": True}
    assert amt_hub.alert_overrides({"yr_showOpen": False}) == {"yr_showOpen": False}
    assert amt_hub.clean_settings({"yr_open_style": "Dashed", "yr_c_open": 0xFFFFFFFF}) == {"yr_open_style": "Dashed", "yr_c_open": 0xFFFFFFFF}
    with pytest.raises(ValueError, match="Yearly Open Style"):
        amt_hub.clean_settings({"yr_open_style": "Wavy"})


def test_settings_saved_before_the_yearly_open_load_with_its_defaults(tmp_path):
    """Every chart's and a symbol's settings stored before the yearly open (none of its keys) load as they were, with
    its defaults: shown, cyan, its alert off. A chart's own settings without its keys too."""
    st = Store(tmp_path / "c.db")
    st.set_setting("amt_settings", {"wk_showOpen": False, "ib_session": "0830-1000"})
    st.set_setting(amt_hub.SYMBOL_SETTING, {"ES": {"wk_alert_open": False}})
    m = SimpleNamespace(store=st, instruments={"ES": SimpleNamespace(tick_size=0.25, rth=("08:30", "15:00"), calendar="equity")})
    h = amt_hub.AmtHub(m)
    s = h.settings("ES")
    assert (s.wk_showOpen, s.ib_session, s.wk_alert_open) == (False, "0830-1000", False)
    assert (s.yr_showOpen, s.yr_c_open, s.yr_alert_open) == (True, 0xFF00BCD4, False)
    sig, mine = h.chart_settings({"cc_showOpen": True}, "ES")
    assert sig and not any(k.startswith("yr_") for k in mine) and amt_hub.engine_settings(mine).yr_showOpen is True


# ---- the hub's lookup -------------------------------------------------------------------------------------------------

NOW = datetime(2026, 11, 20, 10, 47)


def _fake_market(store):
    last = store.db.execute("SELECT MAX(t), c FROM bars_1m WHERE symbol='ES'").fetchone()
    inst = SimpleNamespace(tick_size=0.25, decimals=2, rth=("08:30", "15:00"), calendar="equity", round=lambda p: p)
    return SimpleNamespace(store=store, instruments={"ES": inst}, m1={"ES": SimpleNamespace(bars=[])},
                           last_tick={"ES": Tick("ES", last[0], last[1], 1)}, flush_for_read=lambda *a: [],
                           note_recent=lambda *a: None, daily=SimpleNamespace(current=lambda sym: ([], None, "")))


def _latest(sent):
    """A chart's Toolkit as its messages left it: the latest of each part (unchanged parts are not sent again)."""
    d = {}
    for x in sent:
        if x.get("type") == "amt":
            d.update(x["data"])
    return {li[0]: li for li in d["lines"] if li[0]}, d


async def _lines(h, n, wait=True):
    """A chart on `n`-minute bars subscribing: its Toolkit once a yearly open looked up in the background is in (wait),
    as the once-a-second step sends it."""
    c = FakeClient()
    c.subs[1], sent = True, []
    c.put = sent.append
    await h.subscribe(c, 1, "ES", n)
    while wait and h.year_tasks:
        await asyncio.sleep(0.01)
    if wait:
        h.step()
    return _latest(sent)


def _store(tmp_path, *spans):
    st = Store(tmp_path / f"s{len(list(tmp_path.iterdir()))}.db")
    for a, b in spans:
        st.write([], [("ES", m) for m in minutes(a, b)])
    return st


def test_history_from_november_draws_the_stored_january_open(tmp_path, monkeypatch):
    """A store with the year's first session and November: the Toolkit's history starts in November (the 90 days load
    holds nothing older), and every chart draws yrOpen at the stored first minute's open, from Jan 1 17:00 CT. The lookup
    is once per symbol and year, however many charts load."""
    holidays()
    monkeypatch.setenv("CHART_WORKERS", "0")
    monkeypatch.setattr(amt_hub.time, "time", lambda: epoch_ms(NOW) / 1000)
    st = _store(tmp_path, (OPEN_2026, datetime(2026, 1, 2, 16)), (datetime(2026, 11, 1, 17), NOW))
    asked = []
    real = amt_hub.stored_year_open
    monkeypatch.setattr(amt_hub, "stored_year_open", lambda *a: asked.append(a[1:]) or real(*a))

    async def go():
        h = amt_hub.AmtHub(_fake_market(st))
        h._want_pd = lambda *a, **k: None
        out = {n: await _lines(h, n) for n in (1, 5, 15, 30)}
        return h, out
    h, out = asyncio.run(go())
    for n, (lines, d) in out.items():
        li = lines["yrOpen"]
        assert (li[1], li[2]) == (walk(OPEN_2026)[0], epoch_ms(OPEN_2026)), n
        assert "Yearly open" not in d["warning"]
    (e,) = [x for x in h.entries.values() if x.runner.minutes == 15]
    assert e.runner.day_keys[0] == datetime(2026, 11, 2)   # its history: November's (the trade dates fed)
    assert asked == [("ES", epoch_ms(OPEN_2026))] and h.year_kept[("ES", 2026)][2] == "1m"


def test_a_later_first_stored_minute_is_not_the_open_and_with_nothing_else_the_status_says_why(tmp_path, monkeypatch):
    """The store holds the year's first trade date only from its 09:00 (the open's minutes missing), no daily bars: no
    line, never 09:00's open, and the status says why."""
    holidays()
    monkeypatch.setenv("CHART_WORKERS", "0")
    monkeypatch.setattr(amt_hub.time, "time", lambda: epoch_ms(NOW) / 1000)
    st = _store(tmp_path, (datetime(2026, 1, 2, 9), datetime(2026, 1, 2, 16)), (datetime(2026, 11, 1, 17), NOW))

    async def go():
        h = amt_hub.AmtHub(_fake_market(st))
        h._want_pd = lambda *a, **k: None
        return await _lines(h, 15)
    lines, d = asyncio.run(go())
    assert "yrOpen" not in lines
    assert "Yearly open: no stored 1-minute or daily bar from the year's first session (2026-01-01 17:00 CT)." in d["warning"]


def _yahoo_rows(store_minutes_of=None, base=6500.0):
    """Yahoo's daily rows as ext._yahoo gives them (stamped at their trade date's 17:00 open the evening before), Dec 15
    2025 to Dec 1 2026: from the stored minutes of each trade date given, else made up."""
    hol, rows, d = sessions.holidays(), [], date(2025, 12, 15)
    while d < date(2026, 12, 1):
        if d.weekday() < 5 and not (hol.get(d) or {}).get("closed"):
            got = (store_minutes_of or {}).get(d)
            if got:
                rows.append({"t": sessions.day_open(d), "o": got[0].o, "h": max(m.h for m in got), "l": min(m.l for m in got),
                             "c": got[-1].c, "v": 100})
            else:
                rows.append({"t": sessions.day_open(d), "o": base + d.toordinal() % 97, "h": base + 200, "l": base - 200,
                             "c": base, "v": 100})
        d += timedelta(days=1)
    return rows


def _market(tmp_path, monkeypatch, rows):
    m, _ = build_market(tmp_path, monkeypatch)

    async def yahoo(ticker, spec):
        assert (ticker, spec) == ("ES=F", "1D")
        return [dict(r) for r in rows], {}
    monkeypatch.setattr(m.ext, "_yahoo", yahoo)
    return m


def test_the_daily_bar_when_januarys_minutes_are_not_stored(tmp_path, monkeypatch):
    """No 1-minute bar of the year's first session stored: the open of the daily bar a 1D chart shows for Jan 2 (Yahoo's
    front month, Market._older_days), drawn from Jan 1 17:00 CT."""
    holidays()
    monkeypatch.setenv("CHART_WORKERS", "0")
    monkeypatch.setattr(amt_hub.time, "time", lambda: epoch_ms(NOW) / 1000)
    rows = _yahoo_rows()
    jan2 = next(r for r in rows if r["t"] == sessions.day_open(date(2026, 1, 2)))

    async def go():
        m = _market(tmp_path, monkeypatch, rows)
        m.store.write([], [("ES", b) for b in minutes(datetime(2026, 11, 1, 17), NOW)])
        m.amt._want_pd = lambda *a, **k: None
        return m, await _lines(m.amt, 15)
    m, (lines, d) = asyncio.run(go())
    assert (lines["yrOpen"][1], lines["yrOpen"][2]) == (jan2["o"], epoch_ms(OPEN_2026)) and "Yearly open" not in d["warning"]
    assert m.amt.year_kept[("ES", 2026)][2] == "1D"


def test_daily_bars_without_the_years_first_day_give_no_line_never_a_later_days_open(tmp_path, monkeypatch):
    """The daily data lacks Jan 2 (its first 2026 bar is Jan 5's): no line and the status says why, not Jan 5's open."""
    holidays()
    monkeypatch.setenv("CHART_WORKERS", "0")
    monkeypatch.setattr(amt_hub.time, "time", lambda: epoch_ms(NOW) / 1000)
    rows = [r for r in _yahoo_rows() if r["t"] != sessions.day_open(date(2026, 1, 2))]

    async def go():
        m = _market(tmp_path, monkeypatch, rows)
        m.store.write([], [("ES", b) for b in minutes(datetime(2026, 11, 1, 17), NOW)])
        m.amt._want_pd = lambda *a, **k: None
        return await _lines(m.amt, 15)
    lines, d = asyncio.run(go())
    assert "yrOpen" not in lines
    assert "Yearly open: no stored 1-minute or daily bar from the year's first session (2026-01-01 17:00 CT)." in d["warning"]


def test_both_sources_and_the_1d_chart_give_the_same_open(tmp_path, monkeypatch):
    """A fixture with both: the stored first minute, the daily bar (Yahoo's rows made from the same minutes) and the 1D
    chart's own Jan 2 bar built from the stored minutes all open at the same price."""
    holidays()
    monkeypatch.setenv("CHART_WORKERS", "0")
    first = minutes(OPEN_2026, datetime(2026, 1, 2, 16))
    rows = _yahoo_rows({date(2026, 1, 2): first})

    async def go():
        m = _market(tmp_path, monkeypatch, rows)
        m.store.write([], [("ES", b) for b in first])
        o = amt_hub.year_first_open(2026, "equity")
        stored = amt_hub.stored_year_open(m.store.db, "ES", o)
        daily, why = await m.amt._daily_open("ES", o)
        assert why == ""
        return o, stored, daily
    o, stored, daily = asyncio.run(go())
    assert o == epoch_ms(OPEN_2026)
    sr = make_series(parse_spec("1D"), 0.25, 2, 3000, ("08:30", "15:00"), studies=False, group="equity")
    for b in iter_bars_1m(tmp_path / "chart.db", "ES", 0, epoch_ms(NOW)):
        sr._bar(b)
    chart = next(b for b in sr.bars if b.t == epoch_ms(OPEN_2026))
    assert stored == daily == (epoch_ms(OPEN_2026), chart.o) and chart.o == walk(OPEN_2026)[0]


def test_year_first_open():
    holidays()
    assert ct(amt_hub.year_first_open(2026, "equity")) == OPEN_2026                       # Jan 1 closed (Thursday)
    assert ct(amt_hub.year_first_open(2027, "equity")) == datetime(2027, 1, 3, 17)        # Jan 1 a Friday, closed
    assert ct(amt_hub.year_first_open(2028, "equity")) == datetime(2028, 1, 2, 17)        # Jan 1 a Saturday
    assert ct(amt_hub.year_first_open(2026, None)) == datetime(2025, 12, 31, 17)          # no calendar: Dec 31's session


# ---- every chart the same lines, and alerts ----------------------------------------------------------------------------

def test_every_chart_of_a_symbol_draws_the_same_lines_at_the_same_prices(tmp_path, monkeypatch):
    """One store (the year's first session, then 100 days of minutes to a Thursday 10:47 CT): the Toolkit of a 1m, a 15m,
    a tick (2000t) and a 1D chart draws every line at the same price: the prior day, week and month, the opens (yrOpen
    included), IB, overnight, naked POCs and the developing profile's, whatever the chart's own bars."""
    holidays()
    monkeypatch.setenv("CHART_WORKERS", "0")
    now = datetime(2026, 12, 10, 10, 47)
    monkeypatch.setattr(amt_hub.time, "time", lambda: epoch_ms(now) / 1000)
    st = _store(tmp_path, (OPEN_2026, datetime(2026, 1, 2, 16)))
    st.write([], [("ES", b) for b in synth(100, 7, now)])
    charts = {"1m": amt_hub.chart_minutes("time", 60), "15m": amt_hub.chart_minutes("time", 900),
              "2000t": amt_hub.chart_minutes("tick", 2000), "1D": amt_hub.chart_minutes("time", 86400)}
    assert sorted(charts.values()) == [1, 5, 15, 30]

    async def go():
        h = amt_hub.AmtHub(_fake_market(st))
        h._want_pd = lambda *a, **k: None
        return {k: await _lines(h, n) for k, n in charts.items()}
    out = asyncio.run(go())
    priced = {k: sorted((li[0], li[1]) for li in lines.values()) for k, (lines, _) in out.items()}
    every = {k: sorted((n, p) for n, p in v) for k, v in priced.items()}
    names = {n for n, _ in every["15m"]}
    assert {"pdHigh", "pdLow", "pdPOC", "pdVAH", "pdVAL", "pwHigh", "pwLow", "pmHigh", "pmLow", "pmPOC", "pmVAH", "pmVAL",
            "wkOpen", "yrOpen", "IB High", "IB Low", "OVN High", "OVN Low", "Developing POC"} <= names, names
    for k in charts:
        assert every[k] == every["15m"], k
    # naked POCs: each kind, every one at the same prices (a line each)
    for k, (_, d) in out.items():
        npoc = sorted((li[0], li[1]) for li in d["lines"] if "nPOC" in li[0])
        assert npoc == sorted((li[0], li[1]) for li in out["15m"][1]["lines"] if "nPOC" in li[0]) and npoc, k


def _alert_run(tmp_path, monkeypatch, shared: dict, level: float, reload_at: str | None = None):
    """The real AmtHub over a synthetic ES day (amt_parity.synth) with the year's first session stored at `level`:
    history to 08:00 CT, then each minute live with its ticks and the once-a-second step, alerts on. Returns what was
    sent ((HH:MM, text)), the number sent while loading, and each live minute's ticks."""
    monkeypatch.setenv("CHART_WORKERS", "0")
    bars = synth(15, 7, datetime(2026, 10, 2, 15, 0))
    i0 = next(k for k, b in enumerate(bars) if ct(b.t) == datetime(2026, 10, 2, 8, 0))
    store = Store(tmp_path / f"a{len(list(tmp_path.iterdir()))}.db")
    store.write([], [("ES", b) for b in bars[:i0]]
                + [("ES", MB(t=epoch_ms(OPEN_2026) + k * 60_000, o=level, h=level + 1, l=level - 1, c=level, v=10)) for k in range(5)])
    store.set_setting("amt_alerts", {"ES": {"on": True}})
    now = [bars[i0 - 1].t + 30_000]
    monkeypatch.setattr(amt_hub.time, "time", lambda: now[0] / 1000)
    m = _fake_market(store)
    m.m1["ES"].bars.append(bars[i0 - 1])
    m.last_tick["ES"] = Tick("ES", now[0], bars[i0 - 1].c, 1)
    sent, ticks = [], []

    async def go():
        h = amt_hub.AmtHub(m)
        h.set_overrides({"alertcap_enable": False, **shared})
        h._emit = lambda sym, t, price, text: sent.append((ct(now[0]).strftime("%H:%M"), text))
        while not h.entries or not all(x.ready.is_set() for x in h.entries.values()):
            await asyncio.sleep(0.01)
        h.step()
        at_load = len(sent)
        for b in bars[i0:]:
            if reload_at and ct(b.t).strftime("%H:%M") == reload_at:   # its history changed: every runner loads again
                h.reload("ES")
                await asyncio.sleep(0)
                while not h.entries or not all(x.ready.is_set() for x in h.entries.values()):
                    await asyncio.sleep(0.01)
            now[0] = b.t + 30_000
            m.m1["ES"].bars.append(b)
            store.write([], [("ES", b)])   # stored as it closes, as the market's flush does (a reload reads it back)
            m.last_tick["ES"] = Tick("ES", now[0], b.c, 1)
            h.on_minute("ES", b)
            ticks.append((b.t, (b.o, b.h, b.l, b.c)))
            for px in (b.o, b.h, b.l, b.c):
                h.on_live_tick(Tick("ES", now[0], px, 1))
            h.step()
        return at_load
    return sent, asyncio.run(go()), ticks


def test_the_yearly_open_cross_alert_is_off_by_default_and_once_per_cross_when_on(tmp_path, monkeypatch):
    """At a yearly open the day crosses several times: by default (its alert off) no Yearly Open alert and every other
    alert exactly as with the line hidden; on, one alert per cross (each direction once per engine bar, as every level's)
    and none while loading."""
    holidays()
    bars = synth(15, 7, datetime(2026, 10, 2, 15, 0))
    level = next(b.c for b in bars if ct(b.t) == datetime(2026, 10, 2, 10, 0))
    off, at_load_off, _ = _alert_run(tmp_path, monkeypatch, {}, level)
    hidden, _, _ = _alert_run(tmp_path, monkeypatch, {"yr_showOpen": False}, level)
    assert not [t for _, t in off if "Yearly Open" in t] and off == hidden and at_load_off == 0
    on, at_load, ticks = _alert_run(tmp_path, monkeypatch, {"yr_alert_open": True}, level)
    got = [(hm, t) for hm, t in on if "Yearly Open" in t]
    # an independent count: the crosses of the ticks seen live, each direction once per 5-minute engine bar (the bar the
    # preview stood on when the tick came: the minute before's)
    want, prev = set(), None
    for t, pxs in ticks:
        bucket = (t - 60_000 - epoch_ms(datetime(2026, 10, 1, 17))) // 300_000
        for px in pxs:
            if prev is not None and prev <= level < px:
                want.add((bucket, "Up"))
            if prev is not None and prev >= level > px:
                want.add((bucket, "Down"))
            prev = px
    assert at_load == 0 and len(want) >= 2 and len(got) == len(want)
    assert all(f"Yearly Open Cross {'Up' if 'Up' in t else 'Down'} @ {amt.price_str(level, 'ES', 0.25)}" in t for _, t in got)
    assert [x for x in on if "Yearly Open" not in x[1]] == off   # the other alerts as before


def test_loading_again_with_more_history_sends_no_alert_again(tmp_path, monkeypatch):
    """The alert runner loaded again mid-session (a gap fill: its history changed, every runner reloads, the yearly open
    looked up again): nothing it had sent is sent again and nothing from history is sent; the alerts are those of the run
    without the reload (one at the very minute of the reload can be missed, never added)."""
    holidays()
    bars = synth(15, 7, datetime(2026, 10, 2, 15, 0))
    level = next(b.c for b in bars if ct(b.t) == datetime(2026, 10, 2, 10, 0))
    plain, _, _ = _alert_run(tmp_path, monkeypatch, {"yr_alert_open": True}, level)
    again, at_load, _ = _alert_run(tmp_path, monkeypatch, {"yr_alert_open": True}, level, reload_at="10:30")
    assert at_load == 0 and plain and again
    left = list(plain)
    for x in again:
        assert x in left, x   # never one the plain run didn't send (or sent fewer times)
        left.remove(x)
    assert all(hm == "10:30" for hm, _ in left), left


# ---- the load never waits for it --------------------------------------------------------------------------------------

def _daily_stub(release: asyncio.Event | None, calls: list, price=6543.25):
    """Market._older_days as a daily source that takes its time: it answers when `release` is set (at most 60 s on),
    with a daily bar for Jan 2 2026 opening at `price`; None: it never answers."""
    async def older(sym, sr, spec):
        calls.append(sym)
        if release is None:
            await asyncio.sleep(60)
        else:
            await asyncio.wait_for(release.wait(), 60)
        t = sessions.day_open(date(2026, 1, 2)) + 12 * 3_600_000
        sr._bar(MB(t=t, o=price, h=price + 10, l=price - 10, c=price, v=1))
    return older


def _november_hub(tmp_path, monkeypatch, older=None):
    holidays()
    monkeypatch.setenv("CHART_WORKERS", "0")
    monkeypatch.setattr(amt_hub.time, "time", lambda: epoch_ms(NOW) / 1000)
    m = _fake_market(_store(tmp_path, (datetime(2026, 11, 1, 17), NOW)))
    if older is not None:
        m._older_days = older
    h = amt_hub.AmtHub(m)
    h._want_pd = lambda *a, **k: None
    return h


def test_a_slow_daily_source_never_holds_up_the_toolkit_and_the_open_comes_when_it_answers(tmp_path, monkeypatch):
    """No stored minute of the year's first session and a daily source that takes its time: a chart's Toolkit arrives
    as fast as with the yearly open off, every other line the same, its status saying the open is being looked up; when
    the daily bar comes the line is drawn there at its open, without loading again. Two charts ask it once."""
    async def go():
        off = _november_hub(tmp_path, monkeypatch)
        off.set_overrides({"yr_showOpen": False})
        t0 = time.perf_counter()
        base, _ = await _lines(off, 15, wait=False)
        t_off = time.perf_counter() - t0
        release, calls = asyncio.Event(), []
        h = _november_hub(tmp_path, monkeypatch, _daily_stub(release, calls))
        c = FakeClient()
        c.subs[1], sent = True, []
        c.put = sent.append
        t0 = time.perf_counter()
        await asyncio.wait_for(h.subscribe(c, 1, "ES", 15), 5)   # never waits for the daily source
        t_on = time.perf_counter() - t0
        first = _latest(sent)
        other, _ = await _lines(h, 5, wait=False)   # a second chart while it is looked up: asked once
        assert len(calls) == 1 and len(h.year_tasks) == 1
        (e,) = [x for x in h.entries.values() if x.runner.minutes == 15]
        release.set()
        while h.year_tasks:
            await asyncio.sleep(0.01)
        h.step()
        return base, t_off, first, t_on, _latest(sent), e
    base, t_off, (lines, d), t_on, (later, d2), e = asyncio.run(go())
    assert t_on < t_off + 1.0, (t_on, t_off)
    assert "yrOpen" not in lines and {k: v[1] for k, v in lines.items()} == {k: v[1] for k, v in base.items()}
    assert "Yearly open: looking it up." in d["warning"]
    assert (later["yrOpen"][1], later["yrOpen"][2]) == (6543.25, epoch_ms(OPEN_2026)) and "Yearly open" not in d2["warning"]
    assert {k: v[1] for k, v in later.items() if k != "yrOpen"} == {k: v[1] for k, v in base.items()}
    assert e.runner.year_opens == {2026: (epoch_ms(OPEN_2026), 6543.25)}


def test_a_daily_source_that_never_answers_times_out_and_says_why(tmp_path, monkeypatch):
    """The daily source never answers: after YEAR_OPEN_DAILY_WAIT_S no line, the status says why, and it is not asked
    again before YEAR_OPEN_RETRY_S (a chart loading meanwhile gets the reason kept)."""
    monkeypatch.setattr(amt_hub, "YEAR_OPEN_DAILY_WAIT_S", 0.3)

    async def go():
        calls = []
        h = _november_hub(tmp_path, monkeypatch, _daily_stub(None, calls))
        lines, d = await _lines(h, 15)
        again, d2 = await _lines(h, 30, wait=False)
        return lines, d, again, d2, calls
    lines, d, again, d2, calls = asyncio.run(go())
    why = ("Yearly open: no stored 1-minute bar from the year's first session (2026-01-01 17:00 CT) and its daily bar "
           "didn't come in 0.3 s.")
    assert "yrOpen" not in lines and why in d["warning"]
    assert "yrOpen" not in again and why in d2["warning"] and calls == ["ES"]
