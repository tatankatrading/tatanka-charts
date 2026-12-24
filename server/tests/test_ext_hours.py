"""Pre-market and after-hours moves of US stocks (chartsrv/exthours.py): NYSE's day from the app's calendar, and each
source's regular close and extended-hours trade in the quote (IBKR, Alpaca, Yahoo), on a real Market with its clock
set. The week of Thanksgiving 2026: Tuesday the 24th DELL's earnings night, Thursday the 26th NYSE closed, Friday the
27th a half day (the close at 12:00 CT)."""
import asyncio
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import httpx
import pytest

from chartsrv import exthours as xh, market as market_mod, sessions
from chartsrv.config import load_holidays
from chartsrv.feeds import alpaca, yahoo
from test_hunt13_feeds import TWS, tws_ib
from test_review_fixes import build_market

ROOT = Path(__file__).resolve().parents[2]
CT = ZoneInfo("America/Chicago")
NY = ZoneInfo("America/New_York")
FRI20, MON, TUE, WED, THU, FRI = (date(2026, 11, 20), date(2026, 11, 23), date(2026, 11, 24), date(2026, 11, 25),
                                  date(2026, 11, 26), date(2026, 11, 27))
CLOSES = {FRI20: 278.02, MON: 334.91, TUE: 295.28, WED: 309.10, FRI: 311.40}   # DELL's regular closes


def ct(d: date, hh: int, mm: int = 0, ss: int = 0, ms: int = 0) -> int:
    return int(datetime(d.year, d.month, d.day, hh, mm, ss, tzinfo=CT).timestamp() * 1000) + ms


@pytest.fixture(autouse=True)
def calendar():
    """The app's calendar as it loads it (config/holidays.json and the usual pattern): Thanksgiving CME's 12:00 halt,
    the day after its 12:15 early close."""
    sessions.set_calendar(load_holidays(ROOT / "config"))


@pytest.fixture
def clock(monkeypatch):
    now = [ct(TUE, 14, 59)]
    monkeypatch.setattr(market_mod, "now_ms", lambda: now[0])
    return now


def fields(q, *names):
    return tuple(round(q[n], 2) if isinstance(q.get(n), float) else q.get(n) for n in names)


# ---- NYSE's day ------------------------------------------------------------------------------------------------------

def test_the_trading_day_from_the_apps_calendar():
    assert xh.close_time(TUE) == "15:00" and xh.close_time(THU) is None and xh.close_time(FRI) == "12:00"
    assert xh.close_time(date(2026, 11, 28)) is None   # a Saturday
    assert xh.close_time(date(2026, 12, 24)) == "12:00" and xh.close_time(date(2026, 12, 25)) is None
    assert xh.close_time(date(2026, 7, 3)) is None      # Independence Day observed (the 4th a Saturday)
    assert xh.close_time(date(2027, 1, 18)) is None and xh.close_time(date(2026, 11, 11)) == "15:00"   # MLK; Veterans Day trades
    assert xh.previous_day(FRI) == WED and xh.next_day(WED) == FRI and xh.previous_day(MON) == FRI20
    assert xh.where(ct(TUE, 8, 29, 59)) == ("pre", MON) and xh.where(ct(TUE, 8, 30)) == ("regular", TUE)
    assert xh.where(ct(TUE, 14, 59, 59, 999)) == ("regular", TUE) and xh.where(ct(TUE, 15)) == ("post", TUE)
    assert xh.where(ct(TUE, 23, 30)) == ("post", TUE) and xh.where(ct(WED, 2, 59)) == ("post", TUE)
    assert xh.where(ct(WED, 3)) == ("pre", TUE)
    assert xh.where(ct(THU, 10)) == ("post", WED) and xh.where(ct(FRI, 2)) == ("post", WED)   # a holiday: Wednesday's
    assert xh.where(ct(FRI, 11, 59)) == ("regular", FRI) and xh.where(ct(FRI, 12)) == ("post", FRI)   # a half day
    assert xh.where(ct(date(2026, 11, 29), 12)) == ("post", FRI)   # Sunday: Friday's after hours
    assert xh.ext_kind(ct(TUE, 15), TUE) is None and xh.ext_kind(ct(TUE, 15, 0, 0, 1), TUE) == "post"
    assert xh.ext_kind(ct(WED, 2, 59), TUE) == "post" and xh.ext_kind(ct(WED, 3), TUE) == "pre"
    assert xh.ext_kind(ct(FRI, 6), WED) == "pre" and xh.ext_kind(ct(THU, 9), WED) == "post"


def test_which_keys_are_us_stocks():
    assert [k for k in ("AAPL", "BRK.B", "DELL", "XLRE", "SPX", "VIX", "DXY", "US10Y", "ES1!", "ZS1!", "ZS", "EURUSD",
                        "BTCUSD", "FRED:DGS10", "AAPL+MSFT", "RY.TO") if xh.is_us_stock(k)] == ["AAPL", "BRK.B", "DELL", "XLRE", "ZS"]
    assert not xh.is_us_stock("AAPL", NS(symbols=NS(type_of=lambda k: "index")))


# ---- the quote: maths shared by the sources --------------------------------------------------------------------------

def test_during_the_session_the_quote_is_as_before_and_outside_it_the_regular_change_is_the_closes(tmp_path, monkeypatch, clock):
    m, _ = build_market(tmp_path, monkeypatch)
    x = xh.of(m)
    m.on_quote("DELL", 294.6, 334.91, 1e6, source="yahoo", at=clock[0])
    xh.after(m, "DELL", "yahoo")
    q = m.quotes["DELL"]
    assert fields(q, "last", "chg", "pct") == (294.6, -40.31, -12.04) and not set(xh.FIELDS) & set(q)
    clock[0] = ct(TUE, 17, 42)
    x.note_close("DELL", TUE, 295.28, xh.RANK_SOURCE)
    m.on_quote("DELL", 304.45, 334.91, 1e6, source="yahoo", at=ct(TUE, 17, 41, 30))
    xh.after(m, "DELL", "yahoo")
    q = m.quotes["DELL"]
    assert fields(q, "last", "prev", "reg_close", "reg_prev", "chg", "pct") == (304.45, 334.91, 295.28, 334.91, -39.63, -11.83)
    assert fields(q, "ext", "ext_chg", "ext_pct", "ext_t", "ext_k") == (304.45, 9.17, 3.11, ct(TUE, 17, 41, 30), "post")
    # SPX and ES1! (an index, a future) as they come
    m.on_quote("SPX", 7201.0, 7237.0, None, source="yahoo", at=clock[0])
    xh.after(m, "SPX", "yahoo")
    assert not set(xh.FIELDS) & set(m.quotes["SPX"]) and round(m.quotes["SPX"]["chg"], 2) == -36.0


def test_a_close_not_known_yet_leaves_the_quote_as_it_came(tmp_path, monkeypatch, clock):
    m, _ = build_market(tmp_path, monkeypatch)
    clock[0] = ct(TUE, 15, 0, 5)
    m.on_quote("DELL", 296.0, 334.91, None, source="ibkr")
    xh.after(m, "DELL", "ibkr", ct(TUE, 15, 0, 4), epoch=xh.new_epoch())   # an IBKR connection made after the close
    q = m.quotes["DELL"]
    assert round(q["chg"], 2) == -38.91 and not set(xh.FIELDS) & set(q)


def test_a_higher_ranked_close_stands_and_one_alike_is_replaced_by_the_newer():
    x = xh.ExtHours(NS())
    assert x.note_close("A", TUE, 294.58, xh.RANK_STREAM, 1) and x.note_close("A", TUE, 295.28, xh.RANK_SOURCE, 2)
    assert not x.note_close("A", TUE, 294.0, xh.RANK_STREAM, 3) and x.close("A", TUE) == 295.28
    assert x.note_close("A", TUE, 295.3, xh.RANK_SOURCE, 4) and x.close("A", TUE) == 295.3
    assert not x.note_close("A", THU, 300.0, xh.RANK_SOURCE, 5) and not x.note_close("A", TUE, float("nan"), 3, 6)
    assert x.source_closes("A", {WED: 309.1, FRI: 311.0}, ct(WED, 15, 1)) == 1 and x.close("A", FRI) is None   # Friday's not over


# ---- Yahoo -----------------------------------------------------------------------------------------------------------

def y_daily(sym, closes: dict, price, at_ms):
    """Yahoo's 5-day daily answer: bars stamped at 09:30 ET, the meta's regular price and time."""
    days = sorted(closes)
    return {"meta": {"symbol": sym, "regularMarketPrice": price, "regularMarketTime": at_ms // 1000, "gmtoffset": -18000,
                     "regularMarketVolume": 19758390, "hasPrePostMarketData": True,
                     "currentTradingPeriod": {"regular": {"start": 0, "end": 0}}},
            "timestamp": [int(datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY).timestamp()) for d in days],
            "indicators": {"quote": [{"close": [closes[d] for d in days]}]}}


def y_ext(sym, points):
    """Yahoo's 2-day 5-minute answer with the pre- and post-market: (ms, close), the last the latest trade."""
    return {"meta": {"symbol": sym}, "timestamp": [t // 1000 for t, _ in points],
            "indicators": {"quote": [{"close": [c for _, c in points]}]}}


class FakeYahoo:
    """Yahoo's spark answers from `state`: daily (sym -> (closes, price, at)) and ext (sym -> points); asked: each
    request's (prepost?, symbols)."""

    def __init__(self):
        self.daily, self.ext, self.asked = {}, {}, []

    def __call__(self, req):
        syms, pp = req.url.params["symbols"].split(","), "includePrePost" in req.url.params
        self.asked.append((pp, syms))
        res = [{"symbol": s, "response": [y_ext(s, self.ext[s]) if pp else y_daily(s, *self.daily[s])]}
               for s in syms if s in (self.ext if pp else self.daily)]
        return httpx.Response(200, json={"spark": {"result": res, "error": None}})


def y_poll(m, feed, fake):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
            return await feed.poll(http, m)
    return asyncio.run(go())


def test_yahoo_across_the_close_on_an_earnings_night(tmp_path, monkeypatch, clock):
    """DELL: in the session the quote is as before and nothing more is asked; at 15:00:20 Yahoo's regular price is
    still the last trade before the closing auction (its time 15:00:00) and an after-hours trade has come: that is the
    close for now; at 15:05 the auction's print (295.28, at 15:04:51) replaces it; at 17:42 the move is from it."""
    m, _ = build_market(tmp_path, monkeypatch)
    m.watch_keys = {"DELL", "SPX"}
    fake, feed = FakeYahoo(), yahoo.YahooQuotes(NS(yahoo_poll_s=15, config_dir=None))
    week = {d: c for d, c in CLOSES.items() if d < TUE}
    fake.daily = {"DELL": ({**week, TUE: 294.6}, 294.6, ct(TUE, 14, 59)), "^GSPC": ({MON: 7237.0, TUE: 7200.0}, 7200.0, ct(TUE, 14, 59))}
    fake.ext = {"DELL": [(ct(TUE, 14, 55), 294.6)]}
    y_poll(m, feed, fake)
    assert fake.asked == [(False, ["DELL", "^GSPC"])]   # in the session: no extended-hours request
    assert fields(m.quotes["DELL"], "last", "chg", "reg_close", "ext") == (294.6, -40.31, None, None)

    clock[0] = ct(TUE, 15, 0, 20)
    fake.daily["DELL"] = ({**week, TUE: 294.58}, 294.58, ct(TUE, 15))
    fake.ext["DELL"] = [(ct(TUE, 14, 55), 294.58), (ct(TUE, 15, 0, 15), 296.65)]
    fake.asked.clear()
    y_poll(m, feed, fake)
    assert fake.asked == [(False, ["DELL", "^GSPC"]), (True, ["DELL"])]   # only the stock's trades, not the index's
    q = m.quotes["DELL"]
    assert fields(q, "last", "reg_close", "chg", "ext", "ext_chg", "ext_k", "ext_t") == (
        296.65, 294.58, -40.33, 296.65, 2.07, "post", ct(TUE, 15, 0, 15))

    clock[0] = ct(TUE, 15, 5)   # the meta has the auction's print; the daily bar not yet
    fake.daily["DELL"] = ({**week, TUE: 294.58}, 295.28, ct(TUE, 15, 4, 51))
    fake.ext["DELL"] = [(ct(TUE, 15), 296.65), (ct(TUE, 15, 4, 58), 306.5)]
    y_poll(m, feed, fake)
    q = m.quotes["DELL"]
    assert fields(q, "reg_close", "reg_prev", "chg", "pct", "ext", "ext_chg", "ext_pct") == (295.28, 334.91, -39.63, -11.83, 306.5, 11.22, 3.8)

    clock[0] = ct(TUE, 17, 42)
    fake.ext["DELL"] = [(ct(TUE, 17, 40), 305.0), (ct(TUE, 17, 41, 39), 304.45)]
    y_poll(m, feed, fake)
    q = m.quotes["DELL"]
    assert fields(q, "last", "prev", "chg", "pct", "ext", "ext_chg", "ext_pct", "ext_k") == (
        304.45, 334.91, -39.63, -11.83, 304.45, 9.17, 3.11, "post")
    assert not set(xh.FIELDS) & set(m.quotes["SPX"])

    # a server started after the close: its first round has it all
    (tmp_path / "late").mkdir()
    m2, _ = build_market(tmp_path / "late", monkeypatch)
    m2.watch_keys = {"DELL"}
    y_poll(m2, yahoo.YahooQuotes(NS(yahoo_poll_s=15, config_dir=None)), fake)
    assert fields(m2.quotes["DELL"], "reg_close", "chg", "ext", "ext_chg", "ext_k") == (295.28, -39.63, 304.45, 9.17, "post")


def test_a_close_stamped_after_the_close_is_no_extended_trade(tmp_path, monkeypatch, clock):
    """Yahoo stamps a close with its auction print's time (DELL's at 15:04:51 CT): with no after-hours trade since,
    the quote has the close and no extended move; a trade at another price is one."""
    m, _ = build_market(tmp_path, monkeypatch)
    m.watch_keys = {"XLRE"}
    fake, feed = FakeYahoo(), yahoo.YahooQuotes(NS(yahoo_poll_s=15, config_dir=None))
    fake.daily = {"XLRE": ({MON: 41.0, TUE: 41.37}, 41.37, ct(TUE, 15, 4, 51))}
    fake.ext = {"XLRE": [(ct(TUE, 14, 55), 41.35), (ct(TUE, 15), 41.37)]}
    clock[0] = ct(TUE, 16)
    y_poll(m, feed, fake)
    q = m.quotes["XLRE"]
    assert fields(q, "reg_close", "chg", "ext", "ext_k") == (41.37, 0.37, None, None)
    fake.ext["XLRE"].append((ct(TUE, 16, 0, 5), 41.4))
    y_poll(m, feed, fake)
    assert fields(m.quotes["XLRE"], "ext", "ext_chg", "ext_k") == (41.4, 0.03, "post")


def test_yahoo_overnight_the_pre_market_and_a_holiday(tmp_path, monkeypatch, clock):
    """Wednesday 02:30 CT: still Tuesday's after hours. 03:05, before a pre-market trade: Tuesday's last after-hours
    trade, post. 07:00 with one: pre, from Tuesday's close; the change is Tuesday's (TradingView's "At close").
    Thanksgiving: Wednesday's close and after hours. Friday, a half day: at 12:00:30 the close is 12:00's."""
    m, _ = build_market(tmp_path, monkeypatch)
    m.watch_keys = {"DELL"}
    fake, feed = FakeYahoo(), yahoo.YahooQuotes(NS(yahoo_poll_s=15, config_dir=None))
    tue = {d: c for d, c in CLOSES.items() if d <= TUE}
    fake.daily = {"DELL": (tue, 295.28, ct(TUE, 15, 4, 51))}
    fake.ext = {"DELL": [(ct(TUE, 18, 55), 304.0), (ct(TUE, 18, 59, 40), 304.2)]}
    clock[0] = ct(WED, 2, 30)
    y_poll(m, feed, fake)
    assert fields(m.quotes["DELL"], "reg_close", "chg", "ext", "ext_k") == (295.28, -39.63, 304.2, "post")
    clock[0] = ct(WED, 3, 5)
    y_poll(m, feed, fake)
    assert fields(m.quotes["DELL"], "ext", "ext_k", "ext_t") == (304.2, "post", ct(TUE, 18, 59, 40))
    clock[0] = ct(WED, 7)
    fake.ext["DELL"].append((ct(WED, 6, 59), 310.0))
    y_poll(m, feed, fake)
    q = m.quotes["DELL"]
    assert fields(q, "last", "prev", "reg_close", "reg_prev", "chg", "pct") == (310.0, 295.28, 295.28, 334.91, -39.63, -11.83)
    assert fields(q, "ext", "ext_chg", "ext_pct", "ext_k") == (310.0, 14.72, 4.99, "pre")

    clock[0] = ct(THU, 10)   # Thanksgiving
    fake.daily["DELL"] = ({**tue, WED: 309.1}, 309.1, ct(WED, 15, 0, 2))
    fake.ext["DELL"] = [(ct(WED, 18, 30), 309.9)]
    y_poll(m, feed, fake)
    assert fields(m.quotes["DELL"], "reg_close", "reg_prev", "chg", "ext", "ext_chg", "ext_k") == (309.1, 295.28, 13.82, 309.9, 0.8, "post")

    clock[0] = ct(FRI, 11, 59)   # the half day: still in its session
    fake.daily["DELL"] = ({**tue, WED: 309.1, FRI: 311.0}, 311.0, ct(FRI, 11, 58, 50))
    y_poll(m, feed, fake)
    assert fields(m.quotes["DELL"], "last", "chg", "reg_close") == (311.0, 1.9, None)
    clock[0] = ct(FRI, 12, 0, 30)
    fake.daily["DELL"] = ({**tue, WED: 309.1, FRI: 311.4}, 311.4, ct(FRI, 12, 0, 1))
    fake.ext["DELL"] = [(ct(FRI, 12, 0, 25), 311.9)]
    y_poll(m, feed, fake)
    assert fields(m.quotes["DELL"], "reg_close", "reg_prev", "chg", "ext", "ext_chg", "ext_k") == (311.4, 309.1, 2.3, 311.9, 0.5, "post")


def test_yahoo_asks_the_extended_trades_once_in_a_while_overnight(tmp_path, monkeypatch, clock):
    m, _ = build_market(tmp_path, monkeypatch)
    m.watch_keys = {"DELL"}
    fake, feed = FakeYahoo(), yahoo.YahooQuotes(NS(yahoo_poll_s=15, config_dir=None))
    fake.daily = {"DELL": ({d: c for d, c in CLOSES.items() if d <= TUE}, 295.28, ct(TUE, 15, 4, 51))}
    fake.ext = {"DELL": [(ct(TUE, 18, 59), 304.2)]}
    clock[0] = ct(TUE, 22)   # after 19:00 CT: nothing trades
    for _ in range(3):
        y_poll(m, feed, fake)
    assert [pp for pp, _ in fake.asked] == [False, True, False, False]
    assert fields(m.quotes["DELL"], "ext", "ext_k") == (304.2, "post")   # the last answer stands between


# ---- Alpaca ----------------------------------------------------------------------------------------------------------

def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"


def snap(price, t_ms, daily, prev_daily):
    """An Alpaca snapshot: the latest trade, and the daily bars (day, close) stamped at midnight ET as Alpaca's."""
    bar = lambda d, c: {"t": iso(int(datetime(d.year, d.month, d.day, tzinfo=NY).timestamp() * 1000)), "c": c}   # noqa: E731
    return {"latestTrade": {"p": price, "t": iso(t_ms)}, "dailyBar": bar(*daily), "prevDailyBar": bar(*prev_daily)}


def a_poll(m, feed, doc):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200, json=doc))) as http:
            return await feed.poll(http, m)
    return asyncio.run(go())


def test_alpaca_across_the_close_and_after_a_late_start(tmp_path, monkeypatch, clock):
    m, _ = build_market(tmp_path, monkeypatch)
    m.watch_keys = {"AAPL"}
    feed = alpaca.AlpacaQuotes(NS(alpaca_key_id="k", alpaca_secret="s"))
    clock[0] = ct(TUE, 14, 59, 55)
    a_poll(m, feed, {"AAPL": snap(353.9, ct(TUE, 14, 59, 54), (TUE, 353.9), (MON, 349.08))})
    assert fields(m.quotes["AAPL"], "last", "chg", "reg_close") == (353.9, 4.82, None)
    clock[0] = ct(TUE, 15, 0, 3)   # an after-hours trade; the daily bar has the closing auction's print
    a_poll(m, feed, {"AAPL": snap(354.2, ct(TUE, 15, 0, 2), (TUE, 354.07), (MON, 349.08))})
    q = m.quotes["AAPL"]
    assert fields(q, "reg_close", "reg_prev", "chg", "ext", "ext_chg", "ext_k") == (354.07, 349.08, 4.99, 354.2, 0.13, "post")
    assert xh.of(m).closes["AAPL"][TUE][1] == xh.RANK_SOURCE   # the daily bar's, over the polls' last trade (353.90)

    (tmp_path / "late").mkdir()
    m2, _ = build_market(tmp_path / "late", monkeypatch)
    m2.watch_keys = {"AAPL"}
    clock[0] = ct(TUE, 17, 42)
    a_poll(m2, alpaca.AlpacaQuotes(NS(alpaca_key_id="k", alpaca_secret="s")),
           {"AAPL": snap(353.84, ct(TUE, 17, 41, 50), (TUE, 354.07), (MON, 349.08))})
    assert fields(m2.quotes["AAPL"], "reg_close", "chg", "ext", "ext_chg", "ext_pct") == (354.07, 4.99, 353.84, -0.23, -0.06)

    clock[0] = ct(WED, 7)   # the pre-market: the daily bar still Tuesday's
    a_poll(m2, alpaca.AlpacaQuotes(NS(alpaca_key_id="k", alpaca_secret="s")),
           {"AAPL": snap(356.0, ct(WED, 6, 58), (TUE, 354.07), (MON, 349.08))})
    assert fields(m2.quotes["AAPL"], "prev", "reg_close", "chg", "ext", "ext_chg", "ext_k") == (354.07, 354.07, 4.99, 356.0, 1.93, "pre")


def test_alpaca_daily_bars_that_follow_the_after_hours_trades_are_not_taken(tmp_path, monkeypatch, clock):
    """Should Alpaca's daily bar ever carry the after-hours trades (its close moving to the latest one's price well
    after the close), its closes are no longer taken: the polls' own last regular-hours trade is the close."""
    m, _ = build_market(tmp_path, monkeypatch)
    m.watch_keys = {"AAPL"}
    feed = alpaca.AlpacaQuotes(NS(alpaca_key_id="k", alpaca_secret="s"))
    clock[0] = ct(TUE, 14, 59, 58)
    a_poll(m, feed, {"AAPL": snap(353.9, ct(TUE, 14, 59, 57), (TUE, 353.9), (MON, 349.08))})
    clock[0] = ct(TUE, 15, 20)
    a_poll(m, feed, {"AAPL": snap(354.5, ct(TUE, 15, 19), (TUE, 354.07), (MON, 349.08))})
    assert not feed.daily_ext
    clock[0] = ct(TUE, 15, 25)
    a_poll(m, feed, {"AAPL": snap(355.1, ct(TUE, 15, 24), (TUE, 355.1), (MON, 349.08))})
    assert feed.daily_ext and m.quotes["AAPL"]["reg_close"] == 354.07   # the one taken before stands
    (tmp_path / "b").mkdir()
    m2, _ = build_market(tmp_path / "b", monkeypatch)
    m2.watch_keys = {"AAPL"}
    clock[0] = ct(TUE, 14, 59, 58)
    a_poll(m2, feed, {"AAPL": snap(353.9, ct(TUE, 14, 59, 57), (TUE, 353.9), (MON, 349.08))})
    clock[0] = ct(TUE, 15, 30)
    a_poll(m2, feed, {"AAPL": snap(355.3, ct(TUE, 15, 29), (TUE, 355.3), (MON, 349.08))})
    assert fields(m2.quotes["AAPL"], "reg_close", "ext_chg") == (353.9, 1.4)   # the polls' last trade before 15:00


# ---- IBKR ------------------------------------------------------------------------------------------------------------

def ibkr_session(m, monkeypatch, daily_rows):
    """IBKRQuotes on ib_async's own IB with TWS's side stood in (test_hunt13_feeds.tws_ib); its history answers with
    `daily_rows` [(date, close)] (a list, changed by the test), and the requests go to `asked`. Returns (feed, made,
    asked)."""
    import ib_async
    from chartsrv.feeds import ibkr
    made, make, asked = [], tws_ib(lambda c: 1234), []
    monkeypatch.setattr(ib_async, "IB", lambda: made.append(make()) or made[-1])
    feed = ibkr.IBKRQuotes(NS(**TWS))

    async def details(ib, key):
        return NS(contract=NS(secType="STK", key=key), longName="", minTick=0.01)

    async def hist(c, end, span, size, what, rth, **k):
        asked.append((c.key, span, size, rth))
        return [NS(date=d, open=c_, high=c_, low=c_, close=c_, volume=0) for d, c_ in daily_rows]
    feed._details = details
    monkeypatch.setattr(ibkr, "CLOSES_GAP_S", 0)
    return feed, made, asked, hist


def ticks(ib, *its):
    """TWS's ticks for DELL's one line: ("last", price, trade time ms) or ("close", price): one pending-tickers event."""
    req = next(r[1] for r in ib.sent if r[0] == "req")
    ib.wrapper.tcpDataArrived()
    for kind, price, *t in its:
        if kind == "close":
            ib.wrapper.priceSizeTick(req, 9, price, 0)
        else:
            ib.wrapper.priceSizeTick(req, 4, price, 100)
            ib.wrapper.tickString(req, 45, str(t[0] // 1000))
    ib.wrapper.tcpDataProcessed()


async def settle():
    for _ in range(30):
        await asyncio.sleep(0)


def test_ibkr_across_the_close_and_its_daily_bars(tmp_path, monkeypatch, clock):
    """Connected through the close: the last trade at or before 15:00:00 (the auction's print, stamped 15:00:00 by TWS)
    is the close at once; the after-hours trade's move is from it. Its daily bars with regular hours only are asked
    then (and once more 10 minutes after the close): their close outranks the stream's."""
    m, _ = build_market(tmp_path, monkeypatch)
    m.watch_keys = {"DELL"}
    rows = []
    feed, made, asked, hist = ibkr_session(m, monkeypatch, rows)

    async def go():
        task = asyncio.create_task(feed.run(m))
        await settle()
        ib = made[0]
        ib.reqHistoricalDataAsync = hist
        clock[0] = ct(TUE, 14, 59, 30)
        ticks(ib, ("close", 334.91), ("last", 294.6, ct(TUE, 14, 59, 29)))
        assert fields(m.quotes["DELL"], "chg", "reg_close") == (-40.31, None)
        clock[0] = ct(TUE, 15, 0, 1)
        ticks(ib, ("last", 295.28, ct(TUE, 15, 0, 0, 400)))
        q = m.quotes["DELL"]
        assert fields(q, "reg_close", "chg", "ext") == (295.28, -39.63, None)   # the close; no extended trade yet
        rows[:] = [(MON, 334.91), (TUE, 295.3)]
        clock[0] = ct(TUE, 15, 0, 40)
        ticks(ib, ("last", 297.0, ct(TUE, 15, 0, 39)))
        await settle()
        assert asked == [("DELL", "5 D", "1 day", True)]
        q = m.quotes["DELL"]
        assert fields(q, "reg_close", "chg", "ext", "ext_chg", "ext_k") == (295.3, -39.61, 297.0, 1.7, "post")
        clock[0] = ct(TUE, 15, 5)
        ticks(ib, ("last", 298.0, ct(TUE, 15, 4, 59)))
        await settle()
        assert len(asked) == 1   # not again before 15:10
        clock[0] = ct(TUE, 15, 11)
        rows[:] = [(MON, 334.91), (TUE, 295.28)]
        ticks(ib, ("last", 299.0, ct(TUE, 15, 10, 59)))
        await settle()
        assert len(asked) == 2 and fields(m.quotes["DELL"], "reg_close", "ext_chg", "ext_t") == (295.28, 3.72, ct(TUE, 15, 10, 59))
        clock[0] = ct(TUE, 17, 42)
        ticks(ib, ("last", 304.45, ct(TUE, 17, 41, 58)))
        await settle()
        assert len(asked) == 2
        task.cancel()
    asyncio.run(go())
    assert fields(m.quotes["DELL"], "last", "chg", "pct", "ext", "ext_chg", "ext_pct", "ext_k") == (
        304.45, -39.63, -11.83, 304.45, 9.17, 3.11, "post")


def test_ibkr_connected_after_the_close_and_in_the_pre_market(tmp_path, monkeypatch, clock):
    """A connection made at 17:42 whose latest trade is an after-hours one has no close of its own stream: the daily
    bars give it; one that failed is asked again 5 minutes later. The pre-market: Tuesday's close and the one before
    from the daily bars, the change Tuesday's."""
    m, _ = build_market(tmp_path, monkeypatch)
    m.watch_keys = {"DELL"}
    rows = []
    feed, made, asked, hist = ibkr_session(m, monkeypatch, rows)

    async def go():
        task = asyncio.create_task(feed.run(m))
        await settle()
        ib = made[0]
        ib.reqHistoricalDataAsync = hist
        clock[0] = ct(TUE, 17, 42)
        ticks(ib, ("close", 334.91), ("last", 304.45, ct(TUE, 17, 41, 58)))
        await settle()
        assert asked and round(m.quotes["DELL"]["chg"], 2) == -30.46 and "reg_close" not in m.quotes["DELL"]   # no bars came
        clock[0] = ct(TUE, 17, 45)
        ticks(ib, ("last", 304.5, ct(TUE, 17, 44, 58)))
        await settle()
        assert len(asked) == 1
        clock[0] = ct(TUE, 17, 47, 1)
        rows[:] = [(MON, 334.91), (TUE, 295.28)]
        ticks(ib, ("last", 304.6, ct(TUE, 17, 47)))
        await settle()
        assert len(asked) == 2 and fields(m.quotes["DELL"], "reg_close", "chg", "ext_chg", "ext_k") == (295.28, -39.63, 9.32, "post")
        clock[0] = ct(WED, 7)
        ticks(ib, ("close", 295.28), ("last", 310.0, ct(WED, 6, 59, 30)))
        await settle()
        assert len(asked) == 2   # the same session (Tuesday): its closes known
        task.cancel()
    asyncio.run(go())
    assert fields(m.quotes["DELL"], "prev", "reg_close", "reg_prev", "chg", "ext", "ext_chg", "ext_k") == (
        295.28, 295.28, 334.91, -39.63, 310.0, 14.72, "pre")


def test_ibkr_a_half_day_closes_at_noon(tmp_path, monkeypatch, clock):
    m, _ = build_market(tmp_path, monkeypatch)
    m.watch_keys = {"DELL"}
    rows = [(WED, 309.1), (FRI, 311.4)]
    feed, made, asked, hist = ibkr_session(m, monkeypatch, rows)

    async def go():
        task = asyncio.create_task(feed.run(m))
        await settle()
        ib = made[0]
        ib.reqHistoricalDataAsync = hist
        clock[0] = ct(FRI, 11, 59, 59)
        ticks(ib, ("close", 309.1), ("last", 311.4, ct(FRI, 11, 59, 59)))
        assert "reg_close" not in m.quotes["DELL"] and not asked
        clock[0] = ct(FRI, 12, 1)
        ticks(ib, ("last", 312.0, ct(FRI, 12, 0, 59)))
        await settle()
        task.cancel()
    asyncio.run(go())
    assert fields(m.quotes["DELL"], "reg_close", "reg_prev", "chg", "ext", "ext_chg", "ext_k") == (311.4, 309.1, 2.3, 312.0, 0.6, "post")


def test_the_stream_close_needs_the_connection_that_saw_it():
    """A regular-hours trade seen on a connection that dropped before the close is no close: the next connection's
    first trade, an after-hours one, leaves it unknown."""
    x = xh.ExtHours(NS())
    a, b = xh.new_epoch(), xh.new_epoch()
    x.note_trade("DELL", "ibkr", 294.0, ct(TUE, 14, 30), a, ct(TUE, 14, 30))
    x.note_trade("DELL", "ibkr", 300.0, ct(TUE, 15, 30), b, ct(TUE, 15, 30))
    assert x.close("DELL", TUE) is None
    x.note_trade("DELL", "ibkr", 294.5, ct(TUE, 14, 59), b, ct(TUE, 15, 31))   # a new connection's first: a 14:59 trade
    assert x.close("DELL", TUE) == 294.5
    x.note_trade("DELL", "ibkr", 294.6, ct(TUE, 15, 0, 1), b, ct(TUE, 15, 32))   # after the close: not the close
    assert x.close("DELL", TUE) == 294.5
