"""The AMT Toolkit's Fill From Daily Bars When Minutes Are Short (daily_fill): a Tatanka Charts addition beyond the
NinjaTrader v1.2.4 source (amt_daily.py).

Where the stored 1-minute bars don't cover the prior week or month, pwHigh/pwLow and pmHigh/pmLow come from the daily
bars a 1D chart shows (the stored days, Yahoo's front month before them, Market._older_days), and with fewer days of
minutes than the Daily ATR Period the ATR is seeded with the daily bars before them. Minutes win: a period the minutes
cover is the engine's own, byte for byte, and a whole day of minutes is never a daily bar's; no day from the trade date
the Toolkit stands on (a replay's clock's, or today's) is used. One line never takes two
contracts' days: a roll the chart recorded, the exchange's roll window, or Yahoo on another contract than the stored
minutes leaves it off, and the status says why. The hub looks the daily bars up in the background (no load waits for
Yahoo) and loads the Toolkit again when they come; a line that appears then never alerts on arrival. Yahoo is faked."""
import asyncio
import functools
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from amt_parity import dump, synth
from test_amt_yearly_open import FakeClient, _latest, holidays, minutes, walk

from chartsrv import amt, amt_daily, amt_hub, market as market_mod, sessions
from chartsrv.amt_daily import DailyBars, roll_window, trade_dates
from chartsrv.amt_runner import AmtRunner, ct, epoch_ms
from chartsrv.market import Market
from chartsrv.models import Bar as MB, Tick
from chartsrv.store import Store

NOW = datetime(2026, 11, 20, 10, 47)    # a Friday in regular hours, no roll window of ES's near (Sep and Dec's)
START = datetime(2026, 11, 11, 17, 0)   # the stored minutes start at Wednesday's 17:00 open: trade date Thursday Nov 12
FIRST = date(2026, 11, 12)
PW = ("pwHigh", "pwLow", "pmHigh", "pmLow")


def made_up(d: date) -> tuple:
    """A day's daily bar where nothing is stored: its high above and its low below any stored minute's (walk's 6000 to
    7000.75), so a line from it is told apart."""
    k = d.toordinal()
    return 6500.0 + k % 97, 7100.0 + k % 41, 5900.0 - k % 37, 6500.0 + k % 13


def by_day(bars) -> dict:
    out = {}
    for m in bars:
        out.setdefault(amt.trading_date(ct(m.t)).date(), []).append(m)
    return out


def yahoo_rows(stored: dict, upto: date = NOW.date(), override: dict | None = None, since: date = date(2026, 6, 1)) -> list[dict]:
    """Yahoo's daily rows as ext._yahoo gives them (stamped at their trade date's 17:00 open the evening before), `since`
    to the day before `upto`: a stored day's from its minutes (the same contract), others made up; override: date ->
    (o, h, l, c)."""
    rows, d = [], since
    while d < upto:
        if d in trade_dates(d, d + timedelta(days=1), "equity"):
            got = (override or {}).get(d)
            if got is None and stored.get(d):
                ms = stored[d]
                got = (ms[0].o, max(m.h for m in ms), min(m.l for m in ms), ms[-1].c)
            o, h, lo, c = got or made_up(d)
            rows.append({"t": sessions.day_open(d), "o": o, "h": h, "l": lo, "c": c, "v": 100})
        d += timedelta(days=1)
    return rows


def data_for(bars, rows, rolled=0, contract="ES 12-26") -> dict:
    """What AmtHub._daily_bars gives for stored minutes `bars` and Yahoo rows `rows` (amt_daily.DailyBars' data), made
    here as a 1D chart merges them: Yahoo's days before the first stored day, that day merged with Yahoo's."""
    stored = by_day(bars)
    first = min(stored)
    ys = {(sessions.to_ct(r["t"]) + timedelta(hours=7)).date(): r for r in rows}
    days = [[d.isoformat(), r["o"], r["h"], r["l"], r["c"], "1D"] for d, r in sorted(ys.items()) if d < first]
    ms, y = stored[first], ys.get(first)
    h, lo = max(m.h for m in ms), min(m.l for m in ms)
    days.append([first.isoformat(), y["o"] if y else ms[0].o, max(h, y["h"]) if y else h, min(lo, y["l"]) if y else lo,
                 ms[-1].c, "1m+1D" if y else "1m"])
    return {"days": days, "yahoo": {d.isoformat(): [r["h"], r["l"]] for d, r in ys.items() if d >= first},
            "first_ms": bars[0].t, "rolled": rolled, "contract": contract, "note": "", "token": "t"}


def run(bars, n=15, data=None, settings=None, upto=None):
    r = AmtRunner("ES", 0.25, n, amt.Settings(settings or {}), calendar="equity")
    if data is not None:
        r.set_daily(data)
    for m in bars:
        r.add_minute(m)
    r.commit_ready()
    f, _ = r.preview()
    return f, r


def lines(f) -> dict:
    return {li.Name: li for li in f.Lines if li.Name}


def short():
    holidays()
    bars = minutes(START, NOW)
    return bars, yahoo_rows(by_day(bars))


# ---- the roll rule -------------------------------------------------------------------------------------------------------

def test_the_roll_windows_hold_each_contracts_roll_and_last_trading_day():
    """ES's December 2026 contract: its last trading day the third Friday (Dec 18), the chart's roll by volume Thursday
    Dec 10 (8 days before), and Yahoo's ES=F still on December on Sunday Dec 13 (read then): the window Dec 6 to Dec 22
    holds them all; November has none. CL changes every month; GC's December from Nov 10 into January; a future with no
    calendar here can't be ruled out."""
    assert roll_window("ES", date(2026, 12, 7), date(2026, 12, 11)) == (date(2026, 12, 6), date(2026, 12, 22),
                                                                       "its December 2026 contract")
    for d in (date(2026, 12, 10), date(2026, 12, 13), date(2026, 12, 21)):
        assert roll_window("ES", d, d) is not None, d
    assert roll_window("ES", date(2026, 10, 26), date(2026, 12, 5)) is None
    assert roll_window("MNQ", date(2026, 9, 8), date(2026, 9, 8))[:2] == (date(2026, 9, 6), date(2026, 9, 22))
    assert roll_window("CL", date(2026, 11, 3), date(2026, 11, 6))[2] == "its monthly roll"
    assert roll_window("CL", date(2026, 11, 28), date(2026, 12, 2)) is None
    assert roll_window("GC", date(2026, 12, 7), date(2026, 12, 11))[:2] == (date(2026, 11, 10), date(2027, 1, 3))
    with pytest.raises(KeyError):
        roll_window("SR3", date(2026, 11, 3), date(2026, 11, 6))


def test_trade_dates_are_the_engines():
    """A week's and a month's trade dates as Engine.TradeDate counts them: Thanksgiving's halt folded into Friday,
    Christmas closed, MLK Day's halt folded into Tuesday (the next week's Monday session is no trade date of its own)."""
    holidays()
    e = amt.Engine(amt.Settings(), "ES", 0.25, 6000.0, 5)
    e.Calendar = "equity"
    for a, b in ((date(2026, 11, 23), date(2026, 11, 30)), (date(2026, 12, 21), date(2026, 12, 28)),
                 (date(2026, 11, 1), date(2026, 12, 1))):
        want, t = set(), datetime(a.year, a.month, a.day) - timedelta(days=8)
        while t < datetime(b.year, b.month, b.day):
            if sessions.is_open(epoch_ms(t), "equity") and a <= e.TradeDate(t).date() < b:
                want.add(e.TradeDate(t).date())
            t += timedelta(minutes=30)
        assert trade_dates(a, b, "equity") == sorted(want), (a, b)
    assert trade_dates(date(2026, 11, 23), date(2026, 11, 30), "equity") == \
        [date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25), date(2026, 11, 27)]


def test_a_line_from_daily_bars_never_spans_a_contract_change():
    """DailyBars.period over the prior week of a store starting at Wednesday Nov 11's 17:00 open: drawn from Yahoo's
    Monday to Wednesday and the stored Thursday (whole: the minutes' own) and Friday when Yahoo agrees with the stored
    minutes on Thursday, the first whole stored day; off, with why, when the chart
    recorded a roll inside it, the exchange's window touches it, Yahoo is another contract than the stored minutes, a day
    is missing, or the future has no calendar here."""
    bars, rows = short()
    own = {d: (max(m.h for m in ms), min(m.l for m in ms)) for d, ms in by_day(bars).items()}
    wk = date(2026, 11, 9)

    def period(data, start=wk, root="ES", kind="week"):
        return DailyBars(data).period(kind, start, own, root, "equity", 0.25)
    h, lo, why = period(data_for(bars, rows))
    ys = [made_up(d) for d in (date(2026, 11, 9), date(2026, 11, 10), date(2026, 11, 11))]
    assert why == "" and (h, lo) == (max(x[1] for x in ys), min(x[2] for x in ys))
    # the month before the stored minutes: Yahoo's days only
    oct_ = [made_up(d) for d in trade_dates(date(2026, 10, 1), date(2026, 11, 1), "equity")]
    assert period(data_for(bars, rows), date(2026, 10, 1), kind="month") == (max(x[1] for x in oct_), min(x[2] for x in oct_), "")
    # the chart rolled at Wednesday Nov 11's 16:00-17:00 break: Thursday is the new contract's first trade date
    rolled = epoch_ms(datetime(2026, 11, 11, 16, 30))
    assert period(data_for(bars, rows, rolled=rolled, contract="ES 03-27")) == \
        (pytest.approx(float("nan"), nan_ok=True), pytest.approx(float("nan"), nan_ok=True),
         "the chart rolled to ES 03-27 for Nov 12, inside that week")
    # rolled before the week began (the break before Sunday's open): the whole week is the new contract
    assert period(data_for(bars, rows, rolled=epoch_ms(datetime(2026, 11, 6, 16, 30))))[2] == ""
    # rolled during a session (a contract set by hand while open): that day is both contracts
    assert "inside that week" in period(data_for(bars, rows, rolled=epoch_ms(datetime(2026, 11, 9, 10, 0))))[2]
    # Yahoo on another contract than the stored minutes (50 points above on Thursday Nov 12, the day checked)
    stored = by_day(bars)
    f13 = stored[FIRST]
    other = yahoo_rows(stored, override={FIRST: (f13[0].o + 50, max(m.h for m in f13) + 50,
                                                 min(m.l for m in f13) + 50, f13[-1].c + 50)})
    assert period(data_for(bars, other))[2] == ("Yahoo's daily bars are another contract than the stored minutes (Nov 12: "
                                                f"high {max(m.h for m in f13) + 50:.2f} against {max(m.h for m in f13):.2f}, "
                                                f"low {min(m.l for m in f13) + 50:.2f} against {min(m.l for m in f13):.2f})")
    # within the agreement's ticks: the same contract
    near = yahoo_rows(stored, override={FIRST: (f13[0].o, max(m.h for m in f13) + 1.0, min(m.l for m in f13) - 1.0,
                                                f13[-1].c)})
    assert period(data_for(bars, near))[2] == ""
    # a day Yahoo lacks
    gone = [r for r in rows if r["t"] != sessions.day_open(date(2026, 11, 10))]
    assert period(data_for(bars, gone))[2] == "no daily bar for Nov 10"
    # the exchange's window: ES's week of Dec 7 2026, and a future with none here
    dec = DailyBars({"days": [[d.isoformat(), *made_up(d), "1D"] for d in trade_dates(date(2026, 12, 7), date(2026, 12, 12), "equity")],
                     "yahoo": {}, "first_ms": None})
    assert dec.period("week", date(2026, 12, 7), {}, "ES", "equity", 0.25)[2] == \
        "ES can change contract from Dec 6 to Dec 22 (its December 2026 contract), inside that week"
    assert dec.period("week", date(2026, 12, 7), {}, "SR3", "equity", 0.25)[2] == \
        "no roll calendar for SR3 here, so a contract change inside that week can't be ruled out"


def test_a_first_stored_day_without_its_open_is_no_whole_day():
    """The stored minutes start Thursday 10:00, after its session's open, and Yahoo has no bar for Thursday: the week
    can't be had whole, so no line. From the session's 17:00 open, Thursday's minutes are the whole day."""
    holidays()
    late = minutes(datetime(2026, 11, 12, 10, 0), NOW)
    rows = [r for r in yahoo_rows(by_day(late)) if r["t"] != sessions.day_open(FIRST)]
    own = {d: (max(m.h for m in ms), min(m.l for m in ms)) for d, ms in by_day(late).items()}
    got = DailyBars(data_for(late, rows)).period("week", date(2026, 11, 9), own, "ES", "equity", 0.25)
    assert got[2] == "the stored minutes start Nov 12 10:00 CT, after that trade date's open, and no daily bar has the whole day"
    bars = minutes(START, NOW)
    rows = [r for r in yahoo_rows(by_day(bars)) if r["t"] != sessions.day_open(FIRST)]
    own = {d: (max(m.h for m in ms), min(m.l for m in ms)) for d, ms in by_day(bars).items()}
    assert DailyBars(data_for(bars, rows)).period("week", date(2026, 11, 9), own, "ES", "equity", 0.25)[2] == ""


# ---- the engine and runner ---------------------------------------------------------------------------------------------

def test_a_week_and_month_the_minutes_dont_cover_come_from_the_daily_bars():
    """Stored minutes from Wednesday Nov 11's 17:00 open: the prior week (Nov 9-13) from Yahoo's Monday to Wednesday and
    the stored Thursday and Friday, the prior month (October) from Yahoo's days, the same on 1, 5, 15 and 30-minute bars,
    drawn from the week's and month's start as the minutes' lines are, armed for alerts, and the status says so."""
    bars, rows = short()
    data = data_for(bars, rows)
    stored = by_day(bars)
    wk = [made_up(d) for d in (date(2026, 11, 9), date(2026, 11, 10), date(2026, 11, 11))]
    hi = max([x[1] for x in wk] + [max(m.h for d in (FIRST, date(2026, 11, 13)) for m in stored[d])])
    lo = min([x[2] for x in wk] + [min(m.l for d in (FIRST, date(2026, 11, 13)) for m in stored[d])])
    oct_ = [made_up(d) for d in trade_dates(date(2026, 10, 1), date(2026, 11, 1), "equity")]
    for n in (1, 5, 15, 30):
        f, r = run(bars, n, data)
        got = lines(f)
        assert (got["pwHigh"].Price, got["pwLow"].Price) == (hi, lo), n
        assert (got["pmHigh"].Price, got["pmLow"].Price) == (max(x[1] for x in oct_), min(x[2] for x in oct_)), n
        assert got["pwHigh"].Start == datetime(2026, 11, 15, 17) and got["pmHigh"].Start == START
        assert {w.Name: (w.Price, w.Enabled) for w in f.Watches if w.Name in ("pwHigh", "pwLow")} == \
            {"pwHigh": (hi, True), "pwLow": (lo, True)}
        w = r.warning(f)
        assert "Prior week high/low from daily bars: stored minutes start Nov 11 17:00 CT." in w
        assert "Prior month high/low from daily bars: stored minutes start Nov 11 17:00 CT." in w


def test_without_the_setting_it_is_ninjatraders():
    """Fill From Daily Bars off: no line from them, no ATR, no word of them in the status: NinjaTrader v1.2.4's."""
    bars, rows = short()
    f, r = run(bars, 15, data_for(bars, rows), {"daily_fill": False})
    g, _ = run(bars, 15)
    assert not set(PW) & set(lines(f)) and not amt.valid(f.DailyAtr)
    assert "daily bars" not in r.warning(f) and "Loading daily ATR" in r.warning(f)
    assert dump_lines(f) == dump_lines(g)   # the same frame as with none found


def dump_lines(f) -> list[str]:
    out = []
    dump(out, f)
    return out


def test_minutes_win_where_they_cover_the_period():
    """100 days of minutes: with the daily bars given (Yahoo's for every day, a high above every stored one), every frame
    from the first whole week's and month's roll on is the same as without them and as with the setting off, byte for
    byte; before, only lines NinjaTrader leaves off are added (the first weeks' prior week and month), and the Daily ATR
    (14 days of minutes and more) is never seeded."""
    end = datetime(2026, 10, 16, 15, 30)
    bars = synth(100, 7, end)
    stored = by_day(bars)
    rows = yahoo_rows(stored, end.date(), override={d: made_up(d) for d in stored})   # nothing agrees: none mixed in
    out = {}
    for name, settings, data in (("off", {"daily_fill": False}, None), ("none", {}, None),
                                 ("given", {}, data_for(bars, [r for r in rows if r["t"] < bars[0].t]))):
        r = AmtRunner("ES", 0.25, 30, amt.Settings(settings))
        r.commit_visuals = True
        if data is not None:
            r.set_daily(data)
        frames, process = [], r._process

        def keep(engine, *a, process=process, frames=frames):
            f = process(engine, *a)
            if engine is r.engine:
                frames.append((f.Bar.Start, engine.weekFull, engine.monthFull, dump_lines(f)))
            return f
        r._process = keep
        for m in bars:
            r.add_minute(m)
        r.commit_ready()
        f, _ = r.preview()
        out[name] = (frames, dump_lines(f), r.payload(True, True, True))
        assert r.seeded is None and not r.seed_wanted
    assert out["none"][1] == out["off"][1] and out["given"][1] == out["off"][1]
    p_off, p_given = out["off"][2], out["given"][2]
    assert p_given["lines"] == p_off["lines"] and p_given["dash"] == p_off["dash"]
    added = 0
    for (t, wf, mf, a), (_, _, _, b) in zip(out["off"][0], out["given"][0]):
        if a == b:
            continue
        assert t < datetime(2026, 8, 1), t   # the history's first weeks and months only
        extra = [x for x in b if x not in a]
        assert extra and all(x.startswith(tuple(f"{k}|{n}|" for k in ("LN", "W") for n in PW)) for x in extra), extra
        assert all(x in b for x in a)
        added += 1
    assert added and out["none"][0] == out["off"][0]


def test_the_daily_atr_is_seeded_only_before_the_minutes_first_day():
    """6 days of minutes before Friday Nov 20: the Daily ATR(14) from Yahoo's days before the first stored day, then the
    stored days themselves (a Yahoo bar for a stored day, however wild, changes nothing), the dashboard and the level
    zones have it, and the status says where it came from. With 14 days of minutes and more it is never seeded."""
    bars, rows = short()
    stored = by_day(bars)
    wild = yahoo_rows(stored, override={d: (6000.0, 9000.0, 3000.0, 6000.0) for d in stored})
    want = amt.DailyHistory(14)
    for r in rows:
        d = (sessions.to_ct(r["t"]) + timedelta(hours=7)).date()
        if d < FIRST:
            want.Add(datetime(d.year, d.month, d.day), r["h"], r["l"], r["c"])
    for d in sorted(stored):
        if d < NOW.date():
            ms = stored[d]
            want.Add(datetime(d.year, d.month, d.day), max(m.h for m in ms), min(m.l for m in ms), ms[-1].c)
    day = want.Before(datetime(2026, 11, 20))
    today = stored[NOW.date()]
    th, tl = max(m.h for m in today), min(m.l for m in today)
    atr = (day.Atr * 13 + max(th - tl, abs(th - day.Close), abs(tl - day.Close))) / 14
    for given in (rows, wild):
        f, r = run(bars, 15, data_for(bars, given))
        assert r.seed_wanted and f.DailyAtr == pytest.approx(atr, rel=1e-12)
        assert f.Values[5] == amt._fmt(f.DailyAtr, 2) and "Loading daily ATR" not in f.Warning
        assert "Daily ATR from daily bars: stored minutes start Nov 11 17:00 CT." in r.warning(f)
    f, r = run(bars, 15)
    assert not amt.valid(f.DailyAtr) and "Daily ATR: looking up the daily bars." in r.warning(f)
    # 14 days of minutes: the minutes' own ATR, seeded or not
    long = minutes(datetime(2026, 10, 25, 17), NOW)
    f1, r1 = run(long, 15, data_for(long, yahoo_rows(by_day(long))))
    f2, _ = run(long, 15, settings={"daily_fill": False})
    assert not r1.seed_wanted and r1.seeded is None and f1.DailyAtr == f2.DailyAtr and amt.valid(f1.DailyAtr)


# ---- the hub: looked up in the background, loaded again with them ------------------------------------------------------

def _fake_market(store, rows, release: asyncio.Event | None = None, calls: list | None = None, rolled: int = 0):
    """AmtHub's market with Market._older_days itself over a fake Yahoo (its answer held until `release` is set)."""
    last = store.db.execute("SELECT MAX(t), c FROM bars_1m WHERE symbol='ES'").fetchone()
    inst = SimpleNamespace(tick_size=0.25, decimals=2, rth=("08:30", "15:00"), calendar="equity",
                           round=lambda p: round(round(p / 0.25) * 0.25, 2))

    async def yahoo(ticker, spec):
        assert (ticker, spec) == ("ES=F", "1D")
        if calls is not None:
            calls.append(ticker)
        if release is not None:
            await release.wait()
        return [dict(r) for r in rows], {}
    m = SimpleNamespace(store=store, instruments={"ES": inst}, m1={"ES": SimpleNamespace(bars=[])},
                        last_tick={"ES": Tick("ES", last[0], last[1], 1)}, flush_for_read=lambda *a: [],
                        note_recent=lambda *a: None,
                        daily=SimpleNamespace(current=lambda sym: ([], None, ""), as_of=lambda sym, at: ([], None, "")),
                        s=SimpleNamespace(feed="none"), http=object(), ext=SimpleNamespace(_yahoo=yahoo),
                        contracts={"ES": "ES 12-26"}, _rolled_at=lambda sym: rolled)
    m._older_days = functools.partial(Market._older_days, m)
    m._older_rows = functools.partial(Market._older_rows, m)
    return m


def _clock(monkeypatch, at: datetime):
    monkeypatch.setenv("CHART_WORKERS", "0")
    monkeypatch.setattr(amt_hub.time, "time", lambda: epoch_ms(at) / 1000)
    monkeypatch.setattr(market_mod, "now_ms", lambda: epoch_ms(at))


def _store(tmp_path, bars):
    st = Store(tmp_path / f"s{len(list(tmp_path.iterdir()))}.db")
    st.write([], [("ES", m) for m in bars])
    return st


async def _chart(h, n, until=None):
    """A chart on `n`-minute bars: its Toolkit as its messages leave it, asking again after an amt_reset (the hub loaded
    it again), once the background lookups are done."""
    c = FakeClient()
    c.subs[1], sent = True, []
    c.put = sent.append
    await h.subscribe(c, 1, "ES", n, until=until)
    for _ in range(3):
        while h.daily_tasks or h.year_tasks:
            await asyncio.sleep(0.01)
        await asyncio.sleep(0)
        if not any(x.get("type") == "amt_reset" for x in sent):
            break
        sent.clear()
        c.amt_entries.clear()
        await h.subscribe(c, 1, "ES", n, until=until)
    h.step()
    return _latest(sent), c, sent


def _hub(m, **over):
    h = amt_hub.AmtHub(m)
    h._want_pd = lambda *a, **k: None
    h.set_overrides({"yr_showOpen": False, **over})
    return h


def test_the_load_never_waits_and_the_lines_come_once_the_daily_bars_do(tmp_path, monkeypatch):
    """A slow Yahoo: a chart's Toolkit arrives as fast as with the setting off, its status saying the daily bars are
    being looked up; when they come every runner of the symbol loads again with them and draws the prior week and month
    and the ATR. Two charts loading meanwhile look them up once; a third loads with them at once."""
    bars, rows = short()
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def go():
        off = _hub(_fake_market(st, rows), daily_fill=False)
        t0 = time.perf_counter()
        (base, _), _, _ = await _chart(off, 15)
        t_off = time.perf_counter() - t0
        release, calls = asyncio.Event(), []
        h = _hub(_fake_market(st, rows, release, calls))
        c = FakeClient()
        c.subs[1], sent = True, []
        c.put = sent.append
        t0 = time.perf_counter()
        await asyncio.wait_for(h.subscribe(c, 1, "ES", 15), 5)   # never waits for Yahoo
        t_on = time.perf_counter() - t0
        first = _latest(sent)
        c2 = FakeClient()
        c2.subs[1], sent2 = True, []
        c2.put = sent2.append
        await h.subscribe(c2, 1, "ES", 5)
        await asyncio.sleep(0.05)
        asked = (len(calls), len(h.daily_tasks))
        release.set()
        while h.daily_tasks:
            await asyncio.sleep(0.01)
        reset = [x for x in sent if x.get("type") == "amt_reset"]
        (later, d), _, _ = await _chart(h, 15)
        (third, d3), _, _ = await _chart(h, 30)
        return base, t_off, first, t_on, asked, reset, later, d, third, d3, calls
    base, t_off, (lines0, d0), t_on, asked, reset, later, d, third, d3, calls = asyncio.run(go())
    assert t_on < t_off + 1.0, (t_on, t_off)
    assert asked == (1, 1) and calls == ["ES=F"]
    assert not set(PW) & set(lines0) and {k: v[1] for k, v in lines0.items()} == {k: v[1] for k, v in base.items()}
    assert "Prior week high/low: looking up the daily bars." in d0["warning"] and d0["dash"]["values"][5] == "---"
    assert reset   # loaded again once they came
    assert set(PW) <= set(later) and {k: v[1] for k, v in later.items() if k not in PW} == {k: v[1] for k, v in base.items()}
    assert "Prior week high/low from daily bars" in d["warning"] and d["dash"]["values"][5] != "---"
    assert {k: third[k][1] for k in PW} == {k: later[k][1] for k in PW} and d3["dash"]["values"][5] == d["dash"]["values"][5]


def test_yahoo_not_answering_says_why_and_is_asked_again_later(tmp_path, monkeypatch):
    """Yahoo never answers: after DAILY_WAIT_S no line and the status says why; the daily bars are not looked up again
    before DAILY_RETRY_S, and then they are."""
    monkeypatch.setattr(amt_hub, "DAILY_WAIT_S", 0.2)
    bars, rows = short()
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def go():
        h = _hub(_fake_market(st, rows, asyncio.Event()))
        looked, real = [], h._daily_bars
        h._daily_bars = lambda sym: looked.append(sym) or real(sym)
        (got, d), c, sent = await _chart(h, 15)
        for e in h.entries.values():
            e.sig = None
        h.step()
        await asyncio.sleep(0.05)
        n = len(looked)
        h.daily_kept["ES"] = (*h.daily_kept["ES"][:3], time.monotonic() - 1)   # DAILY_RETRY_S on
        for e in h.entries.values():
            e.sig = None
        h.step()
        await asyncio.sleep(0.05)
        return got, d, n, len(looked)
    got, d, n, again = asyncio.run(go())
    assert not set(PW) & set(got) and n == 1 and again == 2
    assert "Prior week high/low: no daily bar for Nov 9 (Yahoo's daily bars didn't come in 0.2 s)." in d["warning"]
    assert "Daily ATR: no daily bars before the stored minutes (Yahoo's daily bars didn't come in 0.2 s)." in d["warning"]


def test_every_chart_draws_the_same_lines_and_atr_from_the_daily_bars(tmp_path, monkeypatch):
    """Short stored minutes: a 1m, a 15m, a tick or range chart (5-minute engine bars) and a 1D chart (30) draw the
    prior week and month at the same prices and show the same Daily ATR, every other line as well."""
    bars, rows = short()
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)
    charts = {"1m": amt_hub.chart_minutes("time", 60), "15m": amt_hub.chart_minutes("time", 900),
              "2000t": amt_hub.chart_minutes("tick", 2000), "16r": amt_hub.chart_minutes("range", 16),
              "1D": amt_hub.chart_minutes("time", 86400)}

    async def go():
        h = _hub(_fake_market(st, rows))
        return {k: await _chart(h, n) for k, n in charts.items()}
    out = asyncio.run(go())
    base = {k: v[1] for k, v in out["15m"][0][0].items()}
    assert set(PW) <= set(base) and "wkOpen" in base and "pdHigh" in base
    for k, ((got, d), _, _) in out.items():
        assert {n: v[1] for n, v in got.items() if not n.startswith(("Developing", "OVN", "IB", "Poor", "Spike"))} == \
            {n: v for n, v in base.items() if not n.startswith(("Developing", "OVN", "IB", "Poor", "Spike"))}, k
        assert d["dash"]["values"][5] == out["15m"][0][1]["dash"]["values"][5] != "---", k
        assert "Prior week high/low from daily bars" in d["warning"], k


def _alert_run(tmp_path, monkeypatch, at_level: str, arrive: str | None):
    """The real AmtHub over a synthetic ES day with 4 days of minutes before it and Yahoo's days before those, so the
    prior week comes from daily bars; pwHigh is put where the day's 10:00 close is. History to 08:00 CT, then each minute
    live with its ticks, alerts on; Yahoo answers at once (arrive None) or at `arrive` (HH:MM). Returns the alerts sent
    ((HH:MM, text)), those sent at the load, the line's price, each live minute's ticks, and the chart's and alert
    runner's pw lines at the end."""
    monkeypatch.setenv("CHART_WORKERS", "0")
    day = synth(5, 7, datetime(2026, 11, 20, 15, 0))
    level = next(b.c for b in day if ct(b.t) == datetime(2026, 11, 20, int(at_level[:2]), int(at_level[3:])))
    i0 = next(k for k, b in enumerate(day) if ct(b.t) == datetime(2026, 11, 20, 8, 0))
    stored = by_day(day)
    first = min(stored)
    rows = yahoo_rows(stored, date(2026, 11, 20), override={d: (level - 5, level, level - 40, level - 5)
                                                            for d in trade_dates(date(2026, 11, 9), first, "equity")})
    store = _store(tmp_path, day[:i0])
    store.set_setting("amt_alerts", {"ES": {"on": True}})
    now = [day[i0 - 1].t + 30_000]
    monkeypatch.setattr(amt_hub.time, "time", lambda: now[0] / 1000)
    monkeypatch.setattr(market_mod, "now_ms", lambda: now[0])
    release = asyncio.Event()
    m = _fake_market(store, rows, release)
    m.m1["ES"].bars.append(day[i0 - 1])
    m.last_tick["ES"] = Tick("ES", now[0], day[i0 - 1].c, 1)
    sent, ticks = [], []

    async def go():
        h = amt_hub.AmtHub(m)
        h._want_pd = lambda *a, **k: None
        h.set_overrides({"alertcap_enable": False, "yr_showOpen": False})
        h._emit = lambda sym, t, price, text: sent.append((ct(now[0]).strftime("%H:%M"), text))
        if arrive is None:
            release.set()
        c = FakeClient()
        c.subs[1], msgs = True, []
        c.put = msgs.append
        await h.subscribe(c, 1, "ES", 5)
        while not h.entries or not all(x.ready.is_set() for x in h.entries.values()) or (arrive is None and h.daily_tasks):
            await asyncio.sleep(0.01)
        if arrive is None:   # loaded again with the daily bars: the chart asks again
            await asyncio.sleep(0)
            while not all(x.ready.is_set() for x in h.entries.values()):
                await asyncio.sleep(0.01)
            msgs.clear()
            await h.subscribe(c, 1, "ES", 5)
        h.step()
        at_load = len(sent)
        for b in day[i0:]:
            hm = ct(b.t).strftime("%H:%M")
            if arrive and hm == arrive:
                release.set()
                while h.daily_tasks:
                    await asyncio.sleep(0.01)
                await asyncio.sleep(0)
                while not h.entries or not all(x.ready.is_set() for x in h.entries.values()):
                    await asyncio.sleep(0.01)
                msgs.clear()
                await h.subscribe(c, 1, "ES", 5)
            now[0] = b.t + 30_000
            m.m1["ES"].bars.append(b)
            store.write([], [("ES", b)])
            m.last_tick["ES"] = Tick("ES", now[0], b.c, 1)
            h.on_minute("ES", b)
            ticks.append((b.t, (b.o, b.h, b.l, b.c)))
            for px in (b.o, b.h, b.l, b.c):
                h.on_live_tick(Tick("ES", now[0], px, 1))
            h.step()
        chart = {li[0]: li[1] for li in _latest(msgs)[1]["lines"] if li[0] in ("pwHigh", "pwLow")}
        e = h.entries[h.alert_key("ES")]
        mine = {li.Name: li.Price for li in e.runner.frame.Lines if li.Name in ("pwHigh", "pwLow")}
        return at_load, chart, mine
    at_load, chart, mine = asyncio.run(go())
    return sent, at_load, level, ticks, chart, mine


def _crosses(ticks, level, since=0):
    """An independent count of the live crosses of `level` seen from the minute starting at `since` on (its first tick
    the first price seen against it): each direction once per 5-minute engine bar (the bar the preview stood on when the
    tick came: the minute before's)."""
    want, prev = set(), None
    for t, pxs in ticks:
        if t < since:
            continue
        bucket = (t - 60_000 - epoch_ms(datetime(2026, 11, 19, 17))) // 300_000
        for px in pxs:
            if prev is not None and prev <= level < px:
                want.add((bucket, "Up"))
            if prev is not None and prev >= level > px:
                want.add((bucket, "Down"))
            prev = px
    return want


def test_a_line_from_daily_bars_alerts_only_on_live_crosses(tmp_path, monkeypatch):
    """pwHigh from daily bars (on by default with its alert) at a price the day crosses several times: never an alert
    while loading, one per live cross (each direction once per engine bar); the alert runner and the chart draw it at
    the same price."""
    holidays()
    sent, at_load, level, ticks, chart, mine = _alert_run(tmp_path, monkeypatch, "10:00", None)
    got = [x for x in sent if "pwHigh" in x[1]]
    want = _crosses(ticks, level)
    assert at_load == 0 and len(want) >= 2 and len(got) == len(want), (got, want)
    assert all(f"pwHigh Cross {'Up' if 'Up' in t else 'Down'} @ {amt.price_str(level, 'ES', 0.25)}" in t for _, t in got)
    assert chart["pwHigh"] == mine["pwHigh"] == level


def test_a_line_that_arrives_later_never_alerts_on_arrival(tmp_path, monkeypatch):
    """The daily bars come at 10:00, with the price already past the line: the Toolkit loads again with pwHigh and
    sends nothing for it then (nor anything from history); only crosses after it exists alert."""
    holidays()
    sent, at_load, level, ticks, chart, mine = _alert_run(tmp_path, monkeypatch, "09:30", "10:00")
    got = [x for x in sent if "pwHigh" in x[1]]
    arrive = epoch_ms(datetime(2026, 11, 20, 10, 0))
    assert at_load == 0 and all(hm >= "10:00" for hm, _ in got), got
    want = _crosses(ticks, level, since=arrive)   # from the first price seen with the line there
    assert _crosses(ticks, level) - want, "the price crossed the line before it came"
    assert len(got) == len(want) and want, (got, want)
    assert chart["pwHigh"] == mine["pwHigh"] == level


def test_a_replay_takes_only_the_days_before_its_clock(tmp_path, monkeypatch):
    """A replay on Thursday Nov 19 10:00 draws the prior week and month a live load then would, from the same daily
    bars (none of its days after its clock: Yahoo's later days set wild change nothing), and says so."""
    bars, rows = short()
    stored = by_day(bars)
    later = yahoo_rows(stored, override={d: (6000.0, 9000.0, 3000.0, 6000.0) for d in stored if d >= date(2026, 11, 19)})
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)
    clock = datetime(2026, 11, 19, 10, 0)

    async def go():
        h = _hub(_fake_market(st, later))
        (rp, d), _, _ = await _chart(h, 15, until=epoch_ms(clock))
        return rp, d
    rp, d = asyncio.run(go())
    cut = [m for m in bars if m.t < epoch_ms(clock)]
    _clock(monkeypatch, clock)
    st2 = _store(tmp_path, cut)

    async def live():
        h = _hub(_fake_market(st2, yahoo_rows(by_day(cut), date(2026, 11, 19))))
        return await _chart(h, 15)
    (lv, d2), _, _ = asyncio.run(live())
    assert {k: rp[k][1] for k in PW} == {k: lv[k][1] for k in PW}
    assert d["dash"]["values"][5] == d2["dash"]["values"][5] != "---"
    assert "Prior week high/low from daily bars" in d["warning"]


def test_a_roll_the_chart_recorded_inside_the_week_leaves_its_line_off(tmp_path, monkeypatch):
    """The chart rolled in the break before Thursday Nov 12 (its stored minutes all the new contract, Yahoo's Monday to
    Wednesday the old one): no prior week line, and the status says why; the prior month (October) is drawn."""
    bars, rows = short()
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def go():
        h = _hub(_fake_market(st, rows, rolled=epoch_ms(datetime(2026, 11, 11, 16, 30))))
        return await _chart(h, 15)
    (got, d), _, _ = asyncio.run(go())
    assert "pwHigh" not in got and "pwLow" not in got and "pmHigh" in got
    assert "Prior week high/low: the chart rolled to ES 12-26 for Nov 12, inside that week." in d["warning"]


def test_the_setting_sits_in_global_settings_on_by_default():
    spec = amt_hub.SCHEMA_BY_NAME["daily_fill"]
    assert (spec["group"], spec["label"], spec["type"]) == ("1. Global Settings", "Fill From Daily Bars When Minutes Are Short", "bool")
    assert spec["description"].startswith("Tatanka Charts addition") and "NinjaTrader v1.2.4" in spec["description"]
    assert amt.DEFAULTS["daily_fill"] is True and amt_hub.DEFAULTS["daily_fill"] is True
    assert "daily_fill" not in amt_hub.SHARED   # each chart's own, as the other drawing settings
    assert amt_hub.clean_settings({"daily_fill": False}) == {"daily_fill": False} and amt_hub.clean_settings({"daily_fill": True}) == {}
    names = [x["name"] for x in amt_hub.SCHEMA if x["group"].startswith("1.")]
    assert names[-3:] == ["daily_fill", "tzguard_enable", "inst_hours"]
    assert amt_daily.YAHOO_AGREE_TICKS == 4


# ---- every root's roll window, pinned to its contract's own dates --------------------------------------------------------

# root, a day inside, the window, and the dates it must hold by CME's rules (worked out by hand): the chart's roll (by
# volume about a week before the last trading day, or CME's roll date), the last trading day, and the next session's trade
# date (Yahoo's front month moves on at the latest then).
WINDOWS = [
    # equity index: last trading day the third Friday (Mar 19 2027), CME's roll date the Thursday 8 days before
    ("ES", date(2027, 3, 15), (date(2027, 3, 7), date(2027, 3, 23)), (date(2027, 3, 11), date(2027, 3, 19), date(2027, 3, 22))),
    ("MES", date(2026, 12, 15), (date(2026, 12, 6), date(2026, 12, 22)), (date(2026, 12, 10), date(2026, 12, 18), date(2026, 12, 21))),
    ("NQ", date(2027, 6, 10), (date(2027, 6, 6), date(2027, 6, 22)), (date(2027, 6, 10), date(2027, 6, 18), date(2027, 6, 21))),
    ("RTY", date(2027, 9, 10), (date(2027, 9, 5), date(2027, 9, 21)), (date(2027, 9, 9), date(2027, 9, 17), date(2027, 9, 20))),
    ("YM", date(2027, 3, 15), (date(2027, 3, 7), date(2027, 3, 23)), (date(2027, 3, 11), date(2027, 3, 19), date(2027, 3, 22))),
    ("EMD", date(2027, 3, 15), (date(2027, 3, 7), date(2027, 3, 23)), (date(2027, 3, 11), date(2027, 3, 19), date(2027, 3, 22))),
    # Nikkei 225 (USD): last trading day the business day before the SECOND Friday (Dec 11 2026: Thursday Dec 10)
    ("NKD", date(2026, 12, 8), (date(2026, 11, 27), date(2026, 12, 15)), (date(2026, 12, 3), date(2026, 12, 10), date(2026, 12, 11))),
    ("NKD", date(2027, 3, 8), (date(2027, 2, 26), date(2027, 3, 16)), (date(2027, 3, 4), date(2027, 3, 11), date(2027, 3, 12))),
    # currencies: last trading day 2 business days before the third Wednesday (Mar 17 2027: Monday Mar 15; the
    # Canadian dollar 1 day before: Tuesday Mar 16)
    ("6E", date(2027, 3, 15), (date(2027, 3, 3), date(2027, 3, 20)), (date(2027, 3, 8), date(2027, 3, 15), date(2027, 3, 16))),
    ("6C", date(2027, 3, 15), (date(2027, 3, 3), date(2027, 3, 20)), (date(2027, 3, 9), date(2027, 3, 16), date(2027, 3, 17))),
    ("6J", date(2026, 12, 14), (date(2026, 12, 2), date(2026, 12, 19)), (date(2026, 12, 7), date(2026, 12, 14), date(2026, 12, 15))),
    # Treasuries: first notice the last business day of the month before (Feb 26 2027), the roll before it; last trading
    # day 7 business days before the month's last (10-year and bond: Mar 19, Good Friday closed) or, for the 2- and
    # 5-year notes, its last business day (Dec 31 2026: the next session Monday Jan 4, New Year's Day closed)
    ("ZN", date(2027, 3, 1), (date(2027, 2, 10), date(2027, 4, 3)), (date(2027, 2, 19), date(2027, 3, 19), date(2027, 3, 22))),
    ("ZB", date(2026, 12, 1), (date(2026, 11, 10), date(2027, 1, 3)), (date(2026, 11, 23), date(2026, 12, 21), date(2026, 12, 22))),
    ("ZT", date(2026, 12, 15), (date(2026, 11, 10), date(2027, 1, 7)), (date(2026, 11, 23), date(2026, 12, 31), date(2027, 1, 4))),
    ("ZF", date(2027, 3, 15), (date(2027, 2, 10), date(2027, 4, 7)), (date(2027, 2, 19), date(2027, 3, 31), date(2027, 4, 1))),
    # metals: first notice the last business day of the month before, last trading day the contract month's third-last
    # business day (gold Feb 2027: Jan 29 and Feb 24; silver Mar 2027: Feb 26 and Mar 29; platinum Apr 2027: Mar 31 and
    # Apr 28)
    ("GC", date(2027, 2, 1), (date(2027, 1, 10), date(2027, 3, 3)), (date(2027, 1, 22), date(2027, 2, 24), date(2027, 2, 25))),
    ("MGC", date(2027, 2, 1), (date(2027, 1, 10), date(2027, 3, 3)), (date(2027, 1, 22), date(2027, 2, 24), date(2027, 2, 25))),
    ("SI", date(2027, 3, 1), (date(2027, 2, 10), date(2027, 4, 3)), (date(2027, 2, 19), date(2027, 3, 29), date(2027, 3, 30))),
    ("HG", date(2027, 3, 1), (date(2027, 2, 10), date(2027, 4, 3)), (date(2027, 2, 19), date(2027, 3, 29), date(2027, 3, 30))),
    ("PL", date(2027, 4, 1), (date(2027, 3, 10), date(2027, 5, 3)), (date(2027, 3, 24), date(2027, 4, 28), date(2027, 4, 29))),
    ("PA", date(2027, 3, 1), (date(2027, 2, 10), date(2027, 4, 3)), (date(2027, 2, 19), date(2027, 3, 29), date(2027, 3, 30))),
    # crude: 3 business days before the 25th of the month before delivery (Feb 2027: Jan 20), the roll a week or more
    # before
    ("CL", date(2027, 1, 15), (date(2027, 1, 3), date(2027, 1, 27)), (date(2027, 1, 11), date(2027, 1, 20), date(2027, 1, 21))),
    ("MCL", date(2027, 1, 15), (date(2027, 1, 3), date(2027, 1, 27)), (date(2027, 1, 11), date(2027, 1, 19), date(2027, 1, 20))),
    # natural gas: 3 business days before the delivery month (Feb 2027: Jan 27); gasoline and heating oil: the month
    # before's last business day (Jan 29, next session Feb 1); crypto: the month's last Friday (Jan 29)
    ("NG", date(2027, 1, 20), (date(2027, 1, 12), date(2027, 2, 6)), (date(2027, 1, 20), date(2027, 1, 27), date(2027, 1, 28))),
    ("RB", date(2027, 1, 20), (date(2027, 1, 12), date(2027, 2, 6)), (date(2027, 1, 22), date(2027, 1, 29), date(2027, 2, 1))),
    ("HO", date(2026, 12, 20), (date(2026, 12, 12), date(2027, 1, 6)), (date(2026, 12, 23), date(2026, 12, 31), date(2027, 1, 4))),
    ("BTC", date(2027, 1, 20), (date(2027, 1, 12), date(2027, 2, 6)), (date(2027, 1, 22), date(2027, 1, 29), date(2027, 2, 1))),
    ("MET", date(2027, 1, 20), (date(2027, 1, 12), date(2027, 2, 6)), (date(2027, 1, 22), date(2027, 1, 29), date(2027, 2, 1))),
]


@pytest.mark.parametrize("root,inside,window,dates", WINDOWS, ids=[f"{w[0]}-{w[1]}" for w in WINDOWS])
def test_each_roots_window_holds_its_roll_last_trading_day_and_the_session_after(root, inside, window, dates):
    assert roll_window(root, inside, inside)[:2] == window
    for d in dates:
        assert window[0] <= d <= window[1], (root, d)


def test_every_listed_root_has_its_window_pinned():
    assert set(amt_daily.ROLL_WINDOWS) - {w[0] for w in WINDOWS} <= {"M2K", "MYM", "MNQ", "M6E", "6B", "6A", "6S", "6N",
                                                                       "6M", "TN", "UB", "SIL", "MHG", "QM", "MBT", "ETH"}
    for root, months, same in (("M2K", (3, 6, 9, 12), "RTY"), ("MYM", (3, 6, 9, 12), "YM"), ("MNQ", (3, 6, 9, 12), "NQ"),
                               ("M6E", (3, 6, 9, 12), "6E"), ("6B", (3, 6, 9, 12), "6E"), ("6A", (3, 6, 9, 12), "6E"),
                               ("6S", (3, 6, 9, 12), "6E"), ("6N", (3, 6, 9, 12), "6E"), ("6M", (3, 6, 9, 12), "6E"),
                               ("TN", (3, 6, 9, 12), "ZN"), ("UB", (3, 6, 9, 12), "ZN"), ("SIL", (3, 5, 7, 9, 12), "SI"), ("MHG", (3, 5, 7, 9, 12), "HG"),
                               ("QM", tuple(range(1, 13)), "CL"), ("MBT", tuple(range(1, 13)), "BTC"),
                               ("ETH", tuple(range(1, 13)), "BTC")):
        assert amt_daily.ROLL_WINDOWS[root] == amt_daily.ROLL_WINDOWS[same] and amt_daily.ROLL_WINDOWS[root][0] == months, root


# ---- the review's cases ----------------------------------------------------------------------------------------------------

def test_a_window_reaching_the_day_yahoo_is_checked_on_counts():
    """A store starting Friday Dec 4 2026 at 10:00 (that day merged with Yahoo's, as the 1D chart shows it): the week of
    Nov 30 takes Yahoo's Monday to Thursday, so Yahoo is checked on the first whole stored day, Monday Dec 7, inside ES's
    December window (Dec 6 to Dec 22): Yahoo may have changed contract between the week and that day, so no line."""
    holidays()
    bars = minutes(datetime(2026, 12, 4, 10, 0), datetime(2026, 12, 9, 10, 0))
    rows = yahoo_rows(by_day(bars), date(2026, 12, 9))
    own = {d: (max(m.h for m in ms), min(m.l for m in ms)) for d, ms in by_day(bars).items()}
    got = DailyBars(data_for(bars, rows)).period("week", date(2026, 11, 30), own, "ES", "equity", 0.25, date(2026, 12, 9))
    assert got[2] == "ES can change contract from Dec 6 to Dec 22 (its December 2026 contract), inside that week"
    assert roll_window("ES", date(2026, 12, 1), date(2026, 12, 4)) is None   # the week itself is clear


def test_no_day_from_the_trade_date_it_stands_on_is_used():
    """The store from Friday Nov 13's 10:00 (that day merged with Yahoo's whole Friday) and the Toolkit on Monday Nov 16
    (a replay's clock then, or a live Monday): the week of Nov 9 takes Yahoo's days, so Yahoo is checked on the first
    whole stored day, Monday, whose minutes and Yahoo bar aren't done: it can't be checked yet. On Tuesday it is."""
    holidays()
    bars = minutes(datetime(2026, 11, 13, 10, 0), NOW)
    rows = yahoo_rows(by_day(bars))
    own = {d: (max(m.h for m in ms), min(m.l for m in ms)) for d, ms in by_day(bars).items()}
    db = DailyBars(data_for(bars, rows))
    assert db.period("week", date(2026, 11, 9), own, "ES", "equity", 0.25, date(2026, 11, 16))[2] == \
        "Yahoo's daily bars can't be checked yet: no whole day of stored minutes before Nov 16 (asked again at each new trade date)"
    assert db.period("week", date(2026, 11, 9), own, "ES", "equity", 0.25, date(2026, 11, 17))[2] == ""


def _quiet_after_10(t: datetime) -> tuple:
    """walk's prices, but Monday Nov 16's range all set by 10:00 (after it, prices stay inside it)."""
    if t.date() == date(2026, 11, 16) and 10 <= t.hour < 17:
        return 6500.0, 6500.25, 6499.75, 6500.0
    return walk(t)


def _wide_after_10(t: datetime) -> tuple:
    """walk's prices, but Monday Nov 16 a thousand points up after 10:00."""
    o, h, lo, c = walk(t)
    if t.date() == date(2026, 11, 16) and 10 <= t.hour < 17:
        return o + 1000, h + 1000, lo + 1000, c + 1000
    return o, h, lo, c


@pytest.mark.parametrize("fn", [_quiet_after_10, _wide_after_10], ids=["quiet", "wide"])
def test_a_replay_on_the_day_after_the_first_stored_day_draws_what_a_live_load_then_did(tmp_path, monkeypatch, fn):
    """The store from Thursday Nov 12's 17:00 open (Friday Nov 13 its first, whole, day) and a replay at Monday Nov 16
    10:00, with Monday's prices after 10:00 quiet or far away: the replay draws the prior week and month, and says why,
    exactly as a live load at that clock on the store as it stood then (never Yahoo's Monday bar, a day after its clock)."""
    holidays()
    clock = datetime(2026, 11, 16, 10, 0)
    bars = minutes(datetime(2026, 11, 12, 17, 0), NOW, fn)
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def replay():
        return await _chart(_hub(_fake_market(st, yahoo_rows(by_day(bars)))), 15, until=epoch_ms(clock))
    (rp, d), _, _ = asyncio.run(replay())
    cut = [m for m in bars if m.t < epoch_ms(clock)]
    _clock(monkeypatch, clock)
    st2 = _store(tmp_path, cut)

    async def live():
        return await _chart(_hub(_fake_market(st2, yahoo_rows(by_day(cut), clock.date()))), 15)
    (lv, d2), _, _ = asyncio.run(live())
    words = lambda w: [x for x in w.split(". ") if x.startswith(("Prior week", "Prior month", "Daily ATR"))]   # noqa: E731
    assert {k: rp[k][1] for k in PW if k in rp} == {k: lv[k][1] for k in PW if k in lv} and "pwHigh" in rp
    assert words(d["warning"]) == words(d2["warning"]) and d["dash"]["values"][5] == d2["dash"]["values"][5]


def test_a_whole_first_stored_day_is_the_minutes_own(tmp_path, monkeypatch):
    """The store from Sunday Nov 1's 17:00 open: November whole in minutes, though the engine counts its history's
    first month as not whole, so December's pmHigh and pmLow come through the daily bars; Yahoo's Nov 2 bar is 3 ticks
    wider than the stored minutes' (one contract all the same): the lines are the minutes' November high and low, never
    Yahoo's for the whole first stored day."""
    holidays()
    now = datetime(2026, 12, 2, 10, 47)
    bars = minutes(datetime(2026, 11, 1, 17, 0), now)
    stored = by_day(bars)
    nov = [m for d, ms in stored.items() if d.month == 11 for m in ms]
    n2 = stored[date(2026, 11, 2)]
    rows = yahoo_rows(stored, now.date(), override={date(2026, 11, 2): (n2[0].o, max(m.h for m in n2) + 0.75,
                                                                         min(m.l for m in n2) - 0.75, n2[-1].c)})
    _clock(monkeypatch, now)
    st = _store(tmp_path, bars)

    async def go():
        return await _chart(_hub(_fake_market(st, rows)), 15)
    (got, d), _, _ = asyncio.run(go())
    assert (got["pmHigh"][1], got["pmLow"][1]) == (max(m.h for m in nov), min(m.l for m in nov))
    # and as DailyBars takes it: the whole first day the minutes', the merged bar only for a part of a day
    db = DailyBars(data_for(bars, rows))
    own = {d: (max(m.h for m in ms), min(m.l for m in ms)) for d, ms in stored.items()}
    assert db.whole_first("equity") and db.days[date(2026, 11, 2)][4] == "1m+1D"
    assert db.period("month", date(2026, 11, 1), own, "ES", "equity", 0.25, date(2026, 12, 2))[:2] == \
        (max(m.h for m in nov), min(m.l for m in nov))


def test_a_first_minute_at_a_halts_reopen_is_no_whole_day():
    """The store's first minute at MLK Day's 17:00 reopen (Monday Jan 18 2027): Tuesday's trade date also holds the
    halt's session from Sunday 17:00 to Monday 12:00, not stored, so the day isn't whole. Tuesday's own 17:00 open on a
    week with no halt is."""
    holidays()
    reopen = DailyBars({"days": [["2027-01-19", 1, 2, 0, 1, "1m"]], "yahoo": {}, "first_ms": epoch_ms(datetime(2027, 1, 18, 17))})
    assert not reopen.whole_first("equity") and not reopen.whole_first()   # (no group known: any group's halt counts)
    plain = DailyBars({"days": [["2027-01-27", 1, 2, 0, 1, "1m"]], "yahoo": {}, "first_ms": epoch_ms(datetime(2027, 1, 26, 17))})
    assert plain.whole_first("equity") and plain.whole_first()


def test_a_seeded_atr_gives_way_to_the_minutes_own_once_they_have_the_days():
    """A runner loaded with 13 days of minutes (its Daily ATR seeded with daily bars) that runs on live until the minutes
    have their own: then its ATR, lines and dashboard are a fresh load's (minutes only, never seeded)."""
    holidays()
    start, load, end = datetime(2026, 10, 27, 17, 0), datetime(2026, 11, 13, 10, 0), datetime(2026, 11, 17, 11, 0)
    bars = minutes(start, end)
    data = data_for(bars, yahoo_rows(by_day(bars), end.date()))
    a = AmtRunner("ES", 0.25, 15, amt.Settings({}), calendar="equity")
    a.set_daily(data)
    a.loaded_at = epoch_ms(load)
    for m in bars:
        if m.t < epoch_ms(load):
            a.add_minute(m)
    a.commit_ready()
    f0, _ = a.preview()
    assert a.seed_wanted and a.seeded is not None and amt.valid(f0.DailyAtr) and a.daily_seen[3]
    for m in bars:
        if m.t >= epoch_ms(load):
            a.add_minute(m)
            a.commit_ready()
            a.preview()
    fa = a.frame
    b = AmtRunner("ES", 0.25, 15, amt.Settings({}), calendar="equity")
    b.set_daily(data)
    b.loaded_at = epoch_ms(end)
    for m in bars:
        b.add_minute(m)
    b.commit_ready()
    fb, _ = b.preview()
    assert b.seeded is None and not a.daily_seen[3] and fa.DailyAtr == fb.DailyAtr and amt.valid(fb.DailyAtr)
    assert {k: v.Price for k, v in lines(fa).items()} == {k: v.Price for k, v in lines(fb).items()}
    assert fa.Values == fb.Values


def test_new_daily_bars_replace_the_reasons_worked_out_before():
    """A runner given other daily bars (the hub's newer ones, taken as it runs) words its status from them, not from those
    it had."""
    bars, rows = short()
    f, r = run(bars, 15, data_for(bars, rows))
    assert "Prior week high/low from daily bars" in r.warning(f)
    r.set_daily(data_for(bars, [x for x in rows if x["t"] != sessions.day_open(date(2026, 11, 10))]))
    assert "Prior week high/low: no daily bar for Nov 10." in r.warning(f)


def _counted(h):
    looked, real = [], h._daily_bars
    h._daily_bars = lambda sym: looked.append(sym) or real(sym)
    return looked


def test_yahoo_down_says_it_couldnt_be_read_and_tries_again(tmp_path, monkeypatch):
    """Yahoo answering with an error (not none to give): the status says its daily bars couldn't be read, never that there
    are none, and they are looked up again after DAILY_RETRY_S."""
    from chartsrv.ext import SourceDown
    bars, rows = short()
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def down(ticker, spec):
        raise SourceDown("Yahoo did not answer (ConnectError)")

    async def go():
        m = _fake_market(st, rows)
        m.ext = SimpleNamespace(_yahoo=down)
        h = _hub(m)
        (got, d), _, _ = await _chart(h, 15)
        return got, d, h.daily_kept["ES"]
    got, d, kept = asyncio.run(go())
    assert not set(PW) & set(got) and kept[1] == "Yahoo's daily bars couldn't be read"
    assert 0 < kept[3] - time.monotonic() <= amt_hub.DAILY_RETRY_S
    assert "Prior week high/low: no daily bar for Nov 9 (Yahoo's daily bars couldn't be read)." in d["warning"]
    assert "Daily ATR: no daily bars before the stored minutes (Yahoo's daily bars couldn't be read)." in d["warning"]
    assert "no daily bars before its stored minutes" not in d["warning"]


def test_a_gap_fill_looks_the_daily_bars_up_again(tmp_path, monkeypatch):
    """Older minutes filled in (a gap fill: the symbol's history changed) after the daily bars were found: they are looked
    up again, so the days now stored are the minutes' own, no longer Yahoo's."""
    holidays()
    bars = minutes(datetime(2026, 11, 12, 17, 0), NOW)
    older = minutes(datetime(2026, 11, 10, 17, 0), datetime(2026, 11, 12, 17, 0))
    own = by_day(older + bars)
    rows = yahoo_rows(own)   # one contract: Yahoo's stored days are the minutes'
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)
    wk = trade_dates(date(2026, 11, 9), date(2026, 11, 16), "equity")
    fresh = (max([made_up(d)[1] for d in wk if d < date(2026, 11, 11)] + [m.h for d in wk if d >= date(2026, 11, 11) for m in own[d]]),
             min([made_up(d)[2] for d in wk if d < date(2026, 11, 11)] + [m.l for d in wk if d >= date(2026, 11, 11) for m in own[d]]))

    async def go():
        h = _hub(_fake_market(st, rows))
        looked = _counted(h)
        await _chart(h, 15)
        first = h.daily_kept["ES"][0]["days"][-1][0]
        st.write([], [("ES", m) for m in older])
        h.reload("ES")
        await asyncio.sleep(0)
        (b, d), _, _ = await _chart(h, 15)
        (e,) = [x for x in h.entries.values() if x.runner.minutes == 15]
        return first, b, d, looked, h.daily_kept["ES"][0], e.runner.daily_token
    first, b, d, looked, kept, token = asyncio.run(go())
    assert first == "2026-11-13" and kept["days"][-1][0] == "2026-11-11" and token == kept["token"] and looked == ["ES", "ES"]
    assert (b["pwHigh"][1], b["pwLow"][1]) == fresh and "stored minutes start Nov 10 17:00 CT" in d["warning"]


def test_yahoo_failing_on_a_later_lookup_keeps_the_days_it_gave(tmp_path, monkeypatch):
    """Found once, then Yahoo failing when they are looked up again (after a gap fill): the Toolkit keeps the days Yahoo
    gave before, its lines as they were, until a later lookup finds them again."""
    from chartsrv.ext import SourceDown
    bars, rows = short()
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def down(ticker, spec):
        raise SourceDown("Yahoo did not answer (ConnectError)")

    async def go():
        m = _fake_market(st, rows)
        h = _hub(m)
        looked = _counted(h)
        (a, _), _, _ = await _chart(h, 15)
        token = h.daily_kept["ES"][0]["token"]
        m.ext = SimpleNamespace(_yahoo=down)
        h.yahoo_at["ES"] = -1e9   # the shared read is old: read again
        h.reload("ES")
        await asyncio.sleep(0)
        (b, d), _, _ = await _chart(h, 15)
        return a, b, d, looked, token, h.daily_kept["ES"]
    a, b, d, looked, token, kept = asyncio.run(go())
    assert looked == ["ES", "ES"] and kept[0]["token"] == token and kept[1] == "Yahoo's daily bars couldn't be read"
    assert {k: b[k][1] for k in PW} == {k: a[k][1] for k in PW} and "Prior week high/low from daily bars" in d["warning"]


def test_the_yearly_open_and_the_fill_read_yahoo_once(tmp_path, monkeypatch):
    """No January minutes and short stored minutes: the yearly open and the prior week, month and ATR all come from one
    read of Yahoo's daily bars."""
    bars, rows = short()
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)
    calls = []

    async def go():
        h = amt_hub.AmtHub(_fake_market(st, yahoo_rows(by_day(bars), since=date(2025, 12, 15)), calls=calls))
        h._want_pd = lambda *a, **k: None
        return await _chart(h, 15)
    (got, d), _, _ = asyncio.run(go())
    assert {"yrOpen", *PW} <= set(got) and calls == ["ES=F"]


def test_a_runner_that_loaded_before_they_came_takes_them(tmp_path, monkeypatch):
    """A runner holding older daily bars than those kept (one that finished loading while they were looked up): its next
    step gives it those kept, and it loads again with them, as they draw a line it hasn't."""
    bars, rows = short()
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def go():
        h = _hub(_fake_market(st, rows))
        (a, _), c, sent = await _chart(h, 15)
        (e,) = [x for x in h.entries.values() if x.runner.minutes == 15]
        e.runner.set_daily(None, "")   # as loaded before the lookup came
        e.sig = None
        sent.clear()
        h.step()
        await asyncio.sleep(0.01)
        return sent
    sent = asyncio.run(go())
    assert any(x.get("type") == "amt_reset" for x in sent)


def test_todays_unfinished_yahoo_bar_is_never_kept(tmp_path, monkeypatch):
    """Yahoo's bar of the session under way (its trade date today) is not kept to check Yahoo's contract on, nor any day
    after the first stored day's that isn't done."""
    bars, rows = short()
    today = yahoo_rows(by_day(bars), date(2026, 11, 21))
    assert any(r["t"] == sessions.day_open(NOW.date()) for r in today)
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def go():
        h = _hub(_fake_market(st, today))
        return await h._daily_bars("ES")
    data, why, failed = asyncio.run(go())
    assert not failed and why == "" and max(data["yahoo"]) == "2026-11-19" and "2026-11-20" not in data["yahoo"]
    assert max(x[0] for x in data["days"]) == FIRST.isoformat()


def test_a_contract_roll_looks_the_daily_bars_up_again(tmp_path, monkeypatch):
    """The symbol rolled to another contract (AmtHub.rolled): the daily bars kept hold the roll before it, so a Toolkit
    wanting them has them looked up again at its next step."""
    bars, rows = short()
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def go():
        h = _hub(_fake_market(st, rows))
        looked = _counted(h)
        await _chart(h, 15)
        n = len(looked)
        h.rolled("ES")
        for e in h.entries.values():
            e.sig = None
        h.step()
        await asyncio.sleep(0.05)
        return n, len(looked), h.daily_gen["ES"]
    n, after, gen = asyncio.run(go())
    assert (n, after, gen) == (1, 2, 1)


def test_a_line_that_couldnt_be_checked_comes_at_the_next_trade_date():
    """Loaded on Monday Nov 16 with the store from Friday Nov 13's 10:00: the prior week couldn't be checked against a
    whole stored day before Monday, so no line, and the status says why. Running on live into Tuesday (Monday whole now)
    it is asked again at Tuesday's open and drawn, from the week's start, as a load on Tuesday draws it, with the same
    status."""
    holidays()
    bars = minutes(datetime(2026, 11, 13, 10, 0), datetime(2026, 11, 17, 10, 0))
    data = data_for(bars, yahoo_rows(by_day(bars), date(2026, 11, 17)))
    load = epoch_ms(datetime(2026, 11, 16, 10, 0))
    r = AmtRunner("ES", 0.25, 15, amt.Settings({}), calendar="equity")
    r.set_daily(data)
    r.loaded_at = load
    for m in bars:
        if m.t < load:
            r.add_minute(m)
    r.commit_ready()
    r.preview()
    f0 = r.frame
    why = ("Prior week high/low: Yahoo's daily bars can't be checked yet: no whole day of stored minutes before Nov 16 "
           "(asked again at each new trade date).")
    assert "pwHigh" not in lines(f0) and why in r.warning(f0)
    for m in bars:
        if m.t >= load:
            r.add_minute(m)
            r.commit_ready()
            r.preview()
    f = r.frame
    g, s = run(bars, 15, data)   # loaded on Tuesday: the same
    for x, y in ((f, r), (g, s)):
        assert "pwHigh" in lines(x) and lines(x)["pwHigh"].Start == datetime(2026, 11, 15, 17)
        assert "Prior week high/low from daily bars: stored minutes start Nov 13 10:00 CT." in y.warning(x)
    assert (lines(f)["pwHigh"].Price, lines(f)["pwLow"].Price) == (lines(g)["pwHigh"].Price, lines(g)["pwLow"].Price)


def test_the_engine_takes_the_seeded_atr_only_while_the_minutes_have_none():
    """Engine.Process with a day before from the minutes and one from the seeded Daily ATR: the minutes' when it has an
    ATR, the seed's when it hasn't one or there is no such day; never the seed's over the minutes'."""
    def day(atr):
        d = amt.DailyValue()
        d.Date, d.Close, d.High, d.Low, d.Atr14, d.Atr = datetime(2026, 11, 19), 6000.0, 6050.0, 5950.0, atr, atr
        return d
    e = amt.Engine(amt.Settings(), "ES", 0.25, 6000.0, 5)
    b = amt.Bar(datetime(2026, 11, 20, 9, 0), datetime(2026, 11, 20, 9, 5), 6000.0, 6010.0, 5990.0, 6005.0, 100.0)
    tr = 20.0   # the day so far: 6010 to 5990, its close before 6000
    assert e.Clone().Process(b, None, day(40.0), True, seeded=day(80.0)).DailyAtr == pytest.approx((40 * 13 + tr) / 14)
    assert e.Clone().Process(b, None, day(float("nan")), True, seeded=day(80.0)).DailyAtr == pytest.approx((80 * 13 + tr) / 14)
    assert e.Clone().Process(b, None, None, True, seeded=day(80.0)).DailyAtr == pytest.approx((80 * 13 + tr) / 14)
    assert not amt.valid(e.Clone().Process(b, None, None, True).DailyAtr)



# ---- the re-review's cases -------------------------------------------------------------------------------------------------

def _live_at(tmp_path, monkeypatch, start: datetime, clock: datetime):
    """A live load at `clock` on the store as it stood then (minutes from `start`), Yahoo's days before the clock's."""
    td = sessions.fold_trade_date(amt.trading_date(clock).date(), "equity")
    cut = minutes(start, clock)
    _clock(monkeypatch, clock)
    st = _store(tmp_path, cut)
    return asyncio.run(_chart(_hub(_fake_market(st, yahoo_rows(by_day(cut), td))), 15))


@pytest.mark.parametrize("start,clock,names", [
    (datetime(2026, 11, 13, 10), datetime(2026, 11, 17, 10), ("pwHigh", "pwLow")),   # Friday's part, Tuesday
    (datetime(2026, 11, 13, 10), datetime(2026, 11, 19, 10), ("pwHigh", "pwLow")),   # ... Thursday
    (datetime(2026, 10, 30, 10), datetime(2026, 11, 3, 10), ("pmHigh", "pmLow")),    # Oct 30's part, Tuesday Nov 3
    (datetime(2026, 10, 30, 10), datetime(2026, 11, 20, 10), ("pmHigh", "pmLow")),   # ... Friday Nov 20
], ids=["week-tue", "week-thu", "month-tue", "month-fri20"])
def test_a_store_starting_on_a_periods_last_day_draws_it_from_the_next_day(tmp_path, monkeypatch, start, clock, names):
    """The store starting partway through a week's or month's last trade date (Friday Nov 13, Friday Oct 30, both from
    10:00): Yahoo can't be checked against a whole stored day until the next one is done, so the line comes from the
    trade date after that on (the Toolkit asks again at each new trade date), never for the whole period left off."""
    holidays()
    (got, d), _, _ = _live_at(tmp_path, monkeypatch, start, clock)
    span = "week" if names[0].startswith("pw") else "month"
    assert set(names) <= set(got), (got.keys(), d["warning"])
    assert f"Prior {span} high/low from daily bars: stored minutes start {start:%b} {start.day} 10:00 CT." in d["warning"]


def test_a_replay_at_that_clock_draws_what_the_live_load_did(tmp_path, monkeypatch):
    """The store from Friday Nov 13's 10:00, and Tuesday Nov 17 10:00: a replay there (the store now running to Friday
    Nov 20, Yahoo's days after the clock set to another contract) draws and words what the live load at that clock did."""
    holidays()
    start, clock = datetime(2026, 11, 13, 10), datetime(2026, 11, 17, 10)
    (lv, d2), _, _ = _live_at(tmp_path, monkeypatch, start, clock)
    bars = minutes(start, NOW)
    stored = by_day(bars)
    wild = {d: (9500.0, 9600.0, 9400.0, 9500.0) for d in stored if d >= clock.date()}
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)
    (rp, d), _, _ = asyncio.run(_chart(_hub(_fake_market(st, yahoo_rows(stored, override=wild))), 15, until=epoch_ms(clock)))
    words = lambda w: [x for x in w.split(". ") if x.startswith(("Prior week", "Prior month", "Daily ATR"))]   # noqa: E731
    assert {k: rp[k][1] for k in PW if k in rp} == {k: lv[k][1] for k in PW if k in lv} and "pwHigh" in rp
    assert words(d["warning"]) == words(d2["warning"]) and d["dash"]["values"][5] == d2["dash"]["values"][5]


def test_a_holiday_halts_session_looks_the_daily_bars_up_once(tmp_path, monkeypatch):
    """Thanksgiving's session (a holiday halt: its trade date is Friday's, the Toolkit's too): the daily bars looked up
    then count as of Friday, so the Toolkit loaded with them doesn't look them up again at each step."""
    holidays()
    clock = datetime(2026, 11, 26, 10, 0)
    td = sessions.fold_trade_date(amt.trading_date(clock).date(), "equity")
    bars = minutes(START, clock)
    _clock(monkeypatch, clock)
    st = _store(tmp_path, bars)

    async def go():
        h = _hub(_fake_market(st, yahoo_rows(by_day(bars), td)))
        looked = _counted(h)
        await _chart(h, 15)
        n = len(looked)
        for e in h.entries.values():
            e.sig = None   # step() takes each runner's frame again, as at a new bar (and asks for its daily bars then)
        h.step()
        await asyncio.sleep(0.05)
        return n, looked, h.daily_kept["ES"][0]["asof"]
    n, looked, asof = asyncio.run(go())
    assert td == date(2026, 11, 27) and asof == "2026-11-27" and n == 1 and looked == ["ES"], (asof, looked)


def test_a_line_that_comes_at_a_new_trade_date_never_alerts_as_it_comes(tmp_path, monkeypatch):
    """The store from Friday Nov 13's 10:00 and the Toolkit alerting live from Monday 16:00: the prior week can't be
    checked till Monday is whole, so pwHigh comes at Tuesday's 17:00 open (Monday Nov 16), at a price Tuesday crosses
    (Yahoo's Monday to Thursday high set there, the stored Friday below it). Nothing is sent for it as it comes, only
    each live cross after it is drawn; the alert runner and the chart draw it at the same price."""
    holidays()
    monkeypatch.setenv("CHART_WORKERS", "0")
    day = synth(5, 7, datetime(2026, 11, 17, 15, 0))
    day = [b for b in day if b.t >= epoch_ms(datetime(2026, 11, 13, 10))]
    tue = [b for b in day if ct(b.t) >= datetime(2026, 11, 16, 17)]
    level = next(b.c for b in tue if ct(b.t) == datetime(2026, 11, 17, 10, 0))
    shift = (max(b.h for b in day if ct(b.t) < datetime(2026, 11, 13, 17)) - level) + 25   # Friday below the level
    day = [MB(t=b.t, o=b.o - shift, h=b.h - shift, l=b.l - shift, c=b.c - shift, v=b.v)
           if ct(b.t) < datetime(2026, 11, 13, 17) else b for b in day]
    stored = by_day(day)
    rows = yahoo_rows(stored, date(2026, 11, 17), override={d: (level - 5, level, level - 40, level - 5)
                                                            for d in trade_dates(date(2026, 11, 9), date(2026, 11, 13), "equity")})
    i0 = next(k for k, b in enumerate(day) if ct(b.t) == datetime(2026, 11, 16, 16, 0) or ct(b.t) > datetime(2026, 11, 16, 16, 0))
    store = _store(tmp_path, day[:i0])
    store.set_setting("amt_alerts", {"ES": {"on": True}})
    now = [day[i0 - 1].t + 30_000]
    monkeypatch.setattr(amt_hub.time, "time", lambda: now[0] / 1000)
    monkeypatch.setattr(market_mod, "now_ms", lambda: now[0])
    m = _fake_market(store, rows)
    m.m1["ES"].bars.append(day[i0 - 1])
    m.last_tick["ES"] = Tick("ES", now[0], day[i0 - 1].c, 1)
    sent, ticks, came = [], [], []

    async def go():
        h = amt_hub.AmtHub(m)
        h._want_pd = lambda *a, **k: None
        h.set_overrides({"alertcap_enable": False, "yr_showOpen": False})
        h._emit = lambda sym, t, price, text: sent.append((ct(now[0]), text))
        c = FakeClient()
        c.subs[1], msgs = True, []
        c.put = msgs.append
        await h.subscribe(c, 1, "ES", 5)
        for _ in range(3):
            while not h.entries or not all(x.ready.is_set() for x in h.entries.values()) or h.daily_tasks:
                await asyncio.sleep(0.01)
            await asyncio.sleep(0)
            if not any(x.get("type") == "amt_reset" for x in msgs):
                break
            msgs.clear()
            await h.subscribe(c, 1, "ES", 5)
        h.step()
        at_load = len(sent)
        for b in day[i0:]:
            now[0] = b.t + 30_000
            m.m1["ES"].bars.append(b)
            store.write([], [("ES", b)])
            m.last_tick["ES"] = Tick("ES", now[0], b.c, 1)
            h.on_minute("ES", b)
            ticks.append((b.t, (b.o, b.h, b.l, b.c)))
            for px in (b.o, b.h, b.l, b.c):
                h.on_live_tick(Tick("ES", now[0], px, 1))
            h.step()
            await asyncio.sleep(0)
            # the trade date moved on: Yahoo's bars looked up again, the Toolkit loaded again with them. The lookup can
            # be over already (a worker thread done before its future is chained hands the result back in the same pass
            # of the loop), its new alert runner not yet made: the reset tells
            if h.daily_tasks or h.alert_key("ES") not in h.entries or any(x.get("type") == "amt_reset" for x in msgs):
                while h.daily_tasks:
                    await asyncio.sleep(0.01)
                await asyncio.sleep(0)
                while h.alert_key("ES") not in h.entries or not all(x.ready.is_set() for x in h.entries.values()):
                    await asyncio.sleep(0.01)
                if any(x.get("type") == "amt_reset" for x in msgs):
                    msgs.clear()
                    await h.subscribe(c, 1, "ES", 5)
                h.step()
            f = h.entries[h.alert_key("ES")].runner.frame
            if not came and f is not None and "pwHigh" in lines(f):
                came.append(b.t)
        e = h.entries[h.alert_key("ES")]
        chart = {li[0]: li[1] for li in _latest(msgs)[1]["lines"] if li[0] in ("pwHigh", "pwLow")}
        return at_load, chart, {li.Name: li.Price for li in e.runner.frame.Lines if li.Name in ("pwHigh", "pwLow")}
    at_load, chart, mine = asyncio.run(go())
    assert came and ct(came[0]) == datetime(2026, 11, 16, 17, 0), came   # at Tuesday's open
    got = [x for x in sent if "pwHigh" in x[1]]
    want = _crosses(ticks, level, since=came[0])
    assert at_load == 0 and all(t >= ct(came[0]) for t, _ in got) and want and len(got) == len(want), (got, want)
    assert chart["pwHigh"] == mine["pwHigh"] == level


def test_a_gap_fill_while_yahoo_is_down_takes_the_minutes_for_the_days_they_now_hold(tmp_path, monkeypatch):
    """Older minutes filled in (Nov 10 17:00 on) while Yahoo fails the lookup the gap fill brings: the daily bars are made
    again with Yahoo's days read before and the store as it is now, so the days the minutes hold since are theirs (a
    whole stored day is never Yahoo's: Yahoo's Nov 12 is set 10 points above the week's, and is not taken), and the
    lookup is tried again later."""
    from chartsrv.ext import SourceDown
    holidays()
    bars = minutes(datetime(2026, 11, 12, 17, 0), NOW)
    older = minutes(datetime(2026, 11, 10, 17, 0), datetime(2026, 11, 12, 17, 0))
    own = by_day(older + bars)
    wk = trade_dates(date(2026, 11, 9), date(2026, 11, 16), "equity")
    hi = max(m.h for d in wk if d >= date(2026, 11, 11) for m in own[d])
    lo = min(m.l for d in wk if d >= date(2026, 11, 11) for m in own[d])
    n11 = own[date(2026, 11, 11)]
    rows = yahoo_rows(by_day(bars), override={date(2026, 11, 9): (6500.0, 6800.0, 6200.0, 6500.0),
                                              date(2026, 11, 10): (6500.0, 6800.0, 6200.0, 6500.0),
                                              date(2026, 11, 11): (n11[0].o, max(m.h for m in n11), min(m.l for m in n11), n11[-1].c),
                                              date(2026, 11, 12): (6500.0, hi + 10, lo - 10, 6500.0)})
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def down(ticker, spec):
        raise SourceDown("Yahoo did not answer (ConnectError)")

    async def go():
        m = _fake_market(st, rows)
        h = _hub(m)
        (a, _), _, _ = await _chart(h, 15)
        st.write([], [("ES", x) for x in older])
        m.ext = SimpleNamespace(_yahoo=down)
        h.yahoo_at["ES"] = -1e9   # the shared read is old: read again (and fail)
        h.reload("ES")
        await asyncio.sleep(0)
        (b, d), _, _ = await _chart(h, 15)
        return a, b, d, h.daily_kept["ES"]
    a, b, d, kept = asyncio.run(go())
    assert (a["pwHigh"][1], a["pwLow"][1]) == (hi + 10, lo - 10)   # before: Yahoo's Nov 12 (nothing stored then)
    assert kept[0]["days"][-1][0] == "2026-11-11" and kept[1] == "Yahoo's daily bars couldn't be read"
    assert 0 < kept[3] - time.monotonic() <= amt_hub.DAILY_RETRY_S
    assert (b["pwHigh"][1], b["pwLow"][1]) == (hi, lo) and "Prior week high/low from daily bars" in d["warning"]


def test_a_replay_stepping_is_left_alone_by_new_daily_bars_till_its_step_ends(tmp_path, monkeypatch):
    """New daily bars kept while a replay steps (its lock held: feed_minutes adds its minutes in a thread): its runner is
    not touched then (no daily_changes or set_daily over days that change under them); once its step is done it takes
    them."""
    bars, rows = short()
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def go():
        h = _hub(_fake_market(st, rows))
        (_, _), c, sent = await _chart(h, 15, until=epoch_ms(datetime(2026, 11, 19, 10)))
        (key, rp), = h.replays.items()
        old = rp.runner.daily_token
        data = dict(h.daily_kept["ES"][0], note="", token="other")   # the same days under a new token: no line changes
        h.daily_kept["ES"] = (data, "", h.daily_gen.get("ES", 0), time.monotonic() + 1000)
        touched = []
        real = rp.runner.daily_changes
        rp.runner.daily_changes = lambda d: touched.append(d) or real(d)
        lock = h.replay_locks[key]
        await lock.acquire()
        h._daily_refresh("ES")
        during = (rp.runner.daily_token, len(touched))
        lock.release()
        h._daily_refresh("ES")
        return old, during, rp.runner.daily_token, len(touched)
    old, during, after, n = asyncio.run(go())
    assert during == (old, 0) and old != "other" and (after, n) == ("other", 1)


def test_yahoo_down_logs_a_line_and_a_fault_a_traceback(tmp_path, monkeypatch, caplog):
    """The yearly open's daily bar (Fill From Daily Bars off) and the fill's lookup with Yahoo not answering: a line in
    the log each try, never a traceback, and the yearly open's status says its daily bar couldn't be read. Any other
    error is logged with its traceback, by both."""
    import logging
    from chartsrv.ext import SourceDown
    bars, rows = short()
    _clock(monkeypatch, NOW)
    st = _store(tmp_path, bars)

    async def down(ticker, spec):
        raise SourceDown("Yahoo did not answer (ConnectError)")

    async def broken(ticker, spec):
        raise KeyError("o")

    async def go(fn, over):
        m = _fake_market(st, rows)
        m.ext = SimpleNamespace(_yahoo=fn)
        h = amt_hub.AmtHub(m)
        h._want_pd = lambda *a, **k: None
        h.set_overrides(over)
        return await _chart(h, 15)
    with caplog.at_level(logging.INFO, logger="chartsrv.amt_hub"):
        (got, d), _, _ = asyncio.run(go(down, {"daily_fill": False}))
        asyncio.run(go(down, {"yr_showOpen": False}))
    mine = [r for r in caplog.records if "daily bars" in r.getMessage()]
    assert not [r for r in mine if r.exc_info] and [r for r in mine if "not read: SourceDown" in r.getMessage()]
    assert "Yearly open: no stored 1-minute bar from the year's first session (2026-01-01 17:00 CT) and its daily bar " \
           "couldn't be read." in d["warning"]
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="chartsrv.amt_hub"):
        asyncio.run(go(broken, {"yr_showOpen": False}))   # the fill's lookup
        asyncio.run(go(broken, {"daily_fill": False}))    # the yearly open's
    faults = [r.getMessage() for r in caplog.records if r.exc_info and "daily bars" in r.getMessage()]
    assert "AMT ES: Yahoo's daily bars not read" in faults and "AMT ES: daily bars not read" in faults, faults
