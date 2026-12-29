"""A chart future's watchlist quote never stays behind its own trades (Dec 28 2026: NinjaTrader's trades of NQ came, its Q
line for NQ did not, so Yahoo's quote filled in, 10 to 15 minutes old, beside a live NQ chart). The trades quote it then (Market.quote_from_trades); a quote that keeps up with them is left alone."""
import asyncio

import pytest

from chartsrv import market as market_mod
from chartsrv.feeds.ninjatrader import NinjaTraderFeed
from test_review_fixes import build_market

MIN = 60_000
NOON = 1794938400000   # Tue Nov 17 2026 12:00 CT: the market is open whenever the tests run


@pytest.fixture
def nt(tmp_path, monkeypatch):
    monkeypatch.setattr(market_mod, "now_ms", lambda: NOON)
    m, _ = build_market(tmp_path, monkeypatch)
    feed, now = NinjaTraderFeed("127.0.0.1", 0, ""), NOON
    monkeypatch.setattr(m, "_settled", lambda *a: None)   # no settlement known: the change is from the quote's previous close

    def send(*lines):
        async def go():
            for x in lines:
                feed._line(m, x.encode())
        asyncio.run(go())
        assert feed.stats["bad_lines"] == 0
    send("C|ES|ES 03-27")
    return m, send, now


def row(m, *keys):
    q = m.quotes.get("ES1!") or {}
    return tuple(q.get(k) for k in keys or ("last", "src", "rt"))


def yahoo(m, last, at):
    m.on_quote("ES1!", last, 6900.0, 1000.0, source="yahoo", at=at, contract="ES 03-27")


def test_a_late_quote_gives_way_to_the_trades_and_never_comes_back_over_them(nt):
    m, send, now = nt
    yahoo(m, 6910.0, now - 12 * MIN)
    assert row(m) == (6910.0, "yahoo", "delayed")
    send(f"T|ES|{now - 200}|6950|1|1")
    m.quotes_dirty.clear()
    m.quote_from_trades(now)
    assert row(m) == (6950.0, "ninjatrader", "live") and m.quotes_dirty == {"ES1!"}   # sent to the pages
    assert row(m, "ts", "prev", "chg", "vol", "contract", "chart") == (now - 200, 6900.0, 50.0, 1000.0, "ES 03-27", "ES 03-27")
    yahoo(m, 6911.0, now - 11 * MIN)   # its next round
    assert row(m) == (6950.0, "ninjatrader", "live")
    send(f"T|ES|{now - 100}|6951|1|1")   # and each later trade, without the 5 seconds
    m.quote_from_trades(now)
    assert row(m, "last", "ts") == (6951.0, now - 100)


def test_a_quote_that_keeps_up_is_left_alone(nt):
    m, send, now = nt
    send(f"T|ES|{now}|6950|1|1", "Q|ES|6949.75|6901|5000")
    m.quotes_dirty.clear()
    m.quote_from_trades(now + 900)
    assert row(m, "last", "prev", "vol") == (6949.75, 6901.0, 5000.0) and not m.quotes_dirty
    m.quotes["ES1!"]["ts"] = now - 4_000   # a few seconds without one: still its own
    m.quote_from_trades(now)
    assert row(m, "last") == (6949.75,)
    m.quotes["ES1!"]["ts"] = now - 6_000
    m.quote_from_trades(now)
    assert row(m, "last", "prev", "vol") == (6950.0, 6901.0, 5000.0)
    send("Q|ES|6952|6901|5001")   # its Q lines are back
    assert row(m, "last", "vol") == (6952.0, 5001.0) and not m.trade_quoted


def test_trades_that_stopped_are_no_quote(nt):
    m, send, now = nt
    send(f"T|ES|{now - 1000}|6950|1|1")
    yahoo(m, 6910.0, now - 12 * MIN)
    m.quote_from_trades(now + 2 * MIN)
    assert row(m) == (6910.0, "yahoo", "delayed")


def test_a_future_with_no_quote_at_all_gets_its_trades(nt):
    m, send, now = nt
    send(f"T|ES|{now}|6950|1|1")
    m.quote_from_trades(now)
    assert row(m, "last", "prev", "chg", "pct", "rt") == (6950.0, None, None, None, "live")
    yahoo(m, 6910.0, now - 12 * MIN)   # an old quote's previous close and volume still count, never its price
    assert row(m, "last", "ts", "src", "prev", "chg", "vol", "contract") == (6950.0, now, "ninjatrader", 6900.0, 50.0, 1000.0, "ES 03-27")
    m.on_quote("ES1!", 6911.0, None, None, source="yahoo", at=now - 11 * MIN, contract="ES 03-27")   # one without them takes nothing away
    assert row(m, "last", "prev", "vol") == (6950.0, 6900.0, 1000.0)


@pytest.mark.parametrize("quoted", [True, False])
def test_the_old_contracts_last_trade_is_no_quote_of_the_new_one(nt, quoted):
    m, send, now = nt
    if quoted:
        yahoo(m, 6910.0, now - 12 * MIN)
    send(f"T|ES|{now - 300}|6950|1|1", "C|ES|ES 06-27")
    m.quote_from_trades(now)
    assert row(m, "last") == (None,)
    send(f"T|ES|{now - 100}|7015|1|1")   # June trades
    m.quote_from_trades(now)
    assert row(m, "last", "prev", "chg", "contract") == (7015.0, None, None, "ES 06-27")


def test_the_change_stays_from_the_settlement(nt, monkeypatch):
    m, send, now = nt
    monkeypatch.setattr(m, "_settled", lambda *a: {"price": 6920.0, "t": now - 60 * MIN})
    yahoo(m, 6910.0, now - 12 * MIN)
    send(f"T|ES|{now}|6950|1|1")
    m.quote_from_trades(now)
    assert row(m, "prev", "chg", "settle_t") == (6920.0, 30.0, now - 60 * MIN)
    yahoo(m, 6911.0, now - 11 * MIN)
    assert row(m, "last", "prev", "chg", "settle_t") == (6950.0, 6920.0, 30.0, now - 60 * MIN)


def test_a_feed_quoting_its_own_future_late_does_not_take_turns_with_its_trades(nt):
    m, send, now = nt
    send(f"T|ES|{now}|6950|1|1")
    m.trade_owner["ES"] = "plug"
    m.quote_from_trades(now)
    m.on_quote("ES", 6910.0, 6900.0, None, source="plug", at=now - 12 * MIN)
    assert row(m, "last", "src", "chg") == (6950.0, "plug", 50.0)
