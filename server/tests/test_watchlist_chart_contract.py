"""The watchlist's chart futures follow the chart's contract (Dec 14 2026: ES charted on ES DEC26, its roll by volume
still to come, while IBKR's front month was already March, about 70 points higher; the details panel said "Contract
NQ DEC26" beside a March price). A chart future's row and details quote the contract the server charts it on
(market.contracts) from every source: IBKR asks for that month, NinjaTrader's Q lines are of the contract it forwards,
Yahoo is asked for that contract (ESZ26.CME), and a quote of any other month (or of one its source does not name) is
left out. A roll moves the row at once, and no change is worked out across two contracts. A future that is no chart
instrument is quoted on each source's front month, as before, its details naming the month quoted."""
import asyncio
import json
import time
from types import SimpleNamespace

import httpx
import pytest

from chartsrv import details as det
from chartsrv import watchlists as wl
from chartsrv.feeds import ibkr
from chartsrv.feeds.ninjatrader import NinjaTraderFeed
from chartsrv.feeds.yahoo import YahooQuotes, contract_ticker
from test_hunt_web_ui import node
from test_review_fixes import build_market
from test_yahoo import spark

TWS = {"ibkr_host": "127.0.0.1", "ibkr_port": 7497, "ibkr_client_id": 1, "ibkr_market_data_type": 1}
FRONT = "202703"   # IBKR's front month of every future on Dec 14 2026 (its CONTFUT): March


def tws(front=FRONT):
    """ib_async's own IB (its tickers and request ids as they are) with TWS stood in: connected; a CONTFUT qualifies to
    `front`, a month asked for to itself (each contract its own conId); contract details give the contract month; the
    market data lines it would send are kept in `sent` as ("req", id, symbol, month) and ("cancel", id)."""
    from ib_async import IB

    class TwsIB(IB):
        async def connectAsync(self, *a, **k):
            return self

        def reqMarketDataType(self, t):
            pass

        def isConnected(self):
            return True

        def disconnect(self):
            pass

        async def qualifyContractsAsync(self, *cs):
            for c in cs:
                if c.secType == "CONTFUT":
                    month = front
                elif c.conId:   # the front month's Future(conId=...)
                    c.symbol, month = self.months[c.conId]
                else:
                    month = c.lastTradeDateOrContractMonth
                c.conId = c.conId or 1000 + len(self.months)
                self.months[c.conId] = (c.symbol, month)
            return list(cs)

        async def reqContractDetailsAsync(self, c):
            return [SimpleNamespace(contractMonth=self.months[c.conId][1], contract=c)]

    def make():
        ib = TwsIB()
        ib.months, ib.sent, ids = {}, [], iter(range(1, 1000))
        ib.client.getReqId = lambda: next(ids)
        ib.client.reqMktData = lambda req_id, c, *a: ib.sent.append(("req", req_id, c.symbol, ib.months[c.conId][1]))
        ib.client.cancelMktData = lambda req_id: ib.sent.append(("cancel", req_id))
        return ib
    return make


def lines(ib) -> dict:
    """The market data lines TWS has open: (symbol, month) -> request id."""
    gone = {r[1] for r in ib.sent if r[0] == "cancel"}
    return {(r[2], r[3]): r[1] for r in ib.sent if r[0] == "req" and r[1] not in gone}


def tick(ib, prices: dict):
    """TWS's close and last price for the open lines of (symbol, month) in `prices`, as ib_async reads them."""
    live = lines(ib)
    ib.wrapper.tcpDataArrived()
    for k, (last, close) in prices.items():
        if k in live:
            ib.wrapper.priceSizeTick(live[k], 9, close, 0)
            ib.wrapper.priceSizeTick(live[k], 4, last, 1)
    ib.wrapper.tcpDataProcessed()


async def spin(n=40):
    for _ in range(n):
        await asyncio.sleep(0)


def ibkr_market(tmp_path, monkeypatch, made):
    import ib_async
    make = tws()
    monkeypatch.setattr(ib_async, "IB", lambda: made.append(make()) or made[-1])
    m, _ = build_market(tmp_path, monkeypatch)
    m.on_contract("ES", "ES 12-26")   # the chart's contracts, as the feed named them (no roll: the first naming)
    m.on_contract("NQ", "NQ 12-26")
    m.set_watchlists({"lists": [{"name": "a", "items": ["ES1!", "NQ1!", "ZN1!"]}]})
    feed = ibkr.IBKRQuotes(SimpleNamespace(**TWS))
    m.feed_objs.append(feed)
    return m, feed


# ---- the contract names ----------------------------------------------------------------------------------------------

def test_contract_names_and_their_months():
    assert wl.contract_month("ES 12-26") == wl.contract_month("ES DEC26") == ("ES", "202612")
    assert wl.same_contract("ES 12-26", "ES DEC26") and not wl.same_contract("ES 12-26", "ES 03-27")
    assert not wl.same_contract(None, "ES 12-26") and not wl.same_contract("ES 12-26", None)
    assert wl.same_contract("ESZ6", "ESZ6") and not wl.same_contract("ESZ6", "ESH7")   # another plugin's naming
    assert ibkr.month_name("ZN", "202703") == "ZN 03-27" and ibkr.month_name("ZN", "") is None
    assert ibkr.month_spec("ES", "202612") == {"symbol": "ES", "lastTradeDateOrContractMonth": "202612",
                                               "exchange": "CME", "currency": "USD"}
    assert ibkr.month_spec("6E", "202703")["tradingClass"] == "6E" and ibkr.month_spec("6E", "202703")["symbol"] == "EUR"
    assert [contract_ticker(c) for c in ("ES 12-26", "NQ DEC26", "CL 01-27", "GC 02-27", "ZN 03-27", "YM 03-27")] == [
        "ESZ26.CME", "NQZ26.CME", "CLF27.NYM", "GCG27.CMX", "ZNH27.CBT", "YMH27.CBT"]
    assert contract_ticker("BTC 12-26") is None and contract_ticker("ESZ6") is None   # no Yahoo twin; not a month


# ---- IBKR -------------------------------------------------------------------------------------------------------------

def test_a_chart_future_on_dec_while_ibkrs_front_month_is_march_quotes_december(tmp_path, monkeypatch):
    """ES and NQ charted on DEC26, IBKR's front month March: IBKR asks for ES 12-26 and NQ 12-26, never its front
    month, so the row's last, change and previous close are December's; ZN (no chart instrument) is IBKR's front
    month, as before, named ZN 03-27. The details panel names the chart's contract beside that price."""
    made = []
    m, feed = ibkr_market(tmp_path, monkeypatch, made)

    async def go():
        task = asyncio.create_task(feed.run(m))
        await spin()
        ib = made[0]
        tick(ib, {("ES", "202612"): (6880.25, 6870.0), ("ES", FRONT): (6950.0, 6941.0),
                  ("NQ", "202612"): (25000.0, 24900.0), ("ZN", FRONT): (110.5, 110.25)})
        task.cancel()
        return lines(ib), feed.named.copy()
    open_lines, named = asyncio.run(go())
    assert ("ES", "202612") in open_lines and ("NQ", "202612") in open_lines
    assert ("ES", FRONT) not in open_lines and ("NQ", FRONT) not in open_lines   # never the other month
    assert ("ZN", FRONT) in open_lines and named["ZN1!"] == "ZN 03-27" and named["ES1!"] == "ES 12-26"
    es = m.quotes["ES1!"]
    assert (es["last"], es["prev"], es["chg"], es["contract"], es["chart"], es["src"]) == (
        6880.25, 6870.0, 6880.25 - 6870.0, "ES 12-26", "ES 12-26", "ibkr")
    assert m.quotes["NQ1!"]["contract"] == "NQ 12-26" and m.quotes["NQ1!"]["last"] == 25000.0
    zn = m.quotes["ZN1!"]
    assert (zn["last"], zn["prev"], zn["contract"]) == (110.5, 110.25, "ZN 03-27") and "chart" not in zn
    out = asyncio.run(det.details(m, "ES1!", int(time.time() * 1000)))
    assert out["contract"] == "ES 12-26" and out["skipped"] == []


def test_a_quote_of_another_month_never_shows_for_a_chart_future(tmp_path, monkeypatch):
    """IBKR's March (its front month), a plugin's quote naming no month, Yahoo's ES=F: none of them is ES's price
    while ES is charted on December. Each is left out and named in the details; ES's own contract's quote shows."""
    m, _ = build_market(tmp_path, monkeypatch)
    m.on_contract("ES", "ES 12-26")
    m.on_quote("ES1!", 6950.0, 6941.0, None, source="ibkr", contract="ES 03-27")
    m.on_quote("ES1!", 6951.0, 6941.0, None, source="my_quotes")   # a quotes plugin's, its month not named
    assert "ES1!" not in m.quotes
    assert m.skipped_quotes("ES1!") == [{"src": "ibkr", "contract": "ES 03-27"}, {"src": "my_quotes", "contract": None}]
    m.on_quote("ES1!", 6880.0, 6870.0, None, source="ibkr", contract="ES DEC26")   # December, however it is spelled
    assert (m.quotes["ES1!"]["last"], m.quotes["ES1!"]["chg"], m.quotes["ES1!"]["contract"]) == (6880.0, 10.0, "ES DEC26")
    assert m.skipped_quotes("ES1!") == [{"src": "my_quotes", "contract": None}]   # IBKR's December is shown now
    m.on_quote("ES1!", 6950.0, 6941.0, None, source="ninjatrader")   # NinjaTrader supplies ES: its quote is the chart's
    assert m.quotes["ES1!"]["contract"] == "ES 12-26" and m.quotes["ES1!"]["src"] == "ninjatrader"


def test_a_roll_switches_the_row_at_once_and_no_change_spans_two_contracts(tmp_path, monkeypatch):
    """ES rolls to March (Market.on_contract): at once the row has no December price (a quote of no price naming ES
    03-27), a December tick still on its way is left out, IBKR drops December's line and asks for March's on the same
    connection, and March's first quote is set against March's own close: +9, never the 70-point spread."""
    made = []
    m, feed = ibkr_market(tmp_path, monkeypatch, made)

    async def go():
        task = asyncio.create_task(feed.run(m))
        await spin()
        ib = made[0]
        tick(ib, {("ES", "202612"): (6880.25, 6870.0)})
        before = dict(m.quotes["ES1!"])
        m.on_contract("ES", "ES 03-27")
        rolled = dict(m.quotes["ES1!"])
        tick(ib, {("ES", "202612"): (6881.0, 6870.0)})   # December's line, not yet cancelled
        late = dict(m.quotes["ES1!"])
        await spin()
        tick(ib, {("ES", "202703"): (6950.0, 6941.0)})
        task.cancel()
        return before, rolled, late, lines(ib), m.quotes["ES1!"]
    before, rolled, late, open_lines, after = asyncio.run(go())
    assert before["contract"] == "ES 12-26" and before["last"] == 6880.25
    assert rolled == {"s": "ES1!", "last": None, "prev": None, "chg": None, "pct": None, "vol": None, "ts": 0,
                      "src": None, "rt": None, "contract": "ES 03-27", "chart": "ES 03-27"}
    assert late == rolled   # December's tick after the roll: left out
    assert ("ES", "202612") not in open_lines and ("ES", "202703") in open_lines
    assert (after["last"], after["prev"], after["chg"], after["contract"]) == (6950.0, 6941.0, 9.0, "ES 03-27")
    assert m.skipped_quotes("ES1!") == []   # (December's late tick: left out, then March's came)


def test_ibkr_disconnected_while_the_chart_rolls_comes_back_on_the_new_contract(tmp_path, monkeypatch):
    """IBKR drops while ES is on December; ES rolls to March meanwhile: the row waits for March (Yahoo, asked for
    ESH27.CME, fills it in), and the reconnect asks for March, not the December it had."""
    made = []
    m, feed = ibkr_market(tmp_path, monkeypatch, made)
    now_s = int(time.time())
    asked = []

    def answer(req):
        syms = req.url.params["symbols"].split(",")
        asked.extend(syms)
        prices = {"ESH27.CME": (6950.0, 6941.0, 1000, now_s), "ES=F": (6951.0, 6942.0, 1000, now_s)}
        return httpx.Response(200, json=spark({s: prices[s] for s in syms if s in prices}))
    y = YahooQuotes(SimpleNamespace(yahoo_poll_s=15, config_dir=tmp_path), transport=httpx.MockTransport(answer))

    async def go():
        task = asyncio.create_task(feed.run(m))
        await spin()
        tick(made[0], {("ES", "202612"): (6880.25, 6870.0)})
        made[0].disconnectedEvent.emit()   # IBKR gone: its loop waits 15 s to connect again
        await spin()
        assert not feed.connected()
        m.on_contract("ES", "ES 03-27")
        async with httpx.AsyncClient(transport=y.transport) as http:
            await y.poll(http, m)
        yahoo = dict(m.quotes["ES1!"])
        task.cancel()
        again = asyncio.create_task(feed.run(m))   # the reconnect
        await spin()
        again.cancel()
        return yahoo, lines(made[1])
    yahoo, reconnected = asyncio.run(go())
    assert "ESH27.CME" in asked and "ES=F" not in asked and "ESZ26.CME" not in asked
    assert (yahoo["last"], yahoo["prev"], yahoo["contract"], yahoo["src"]) == (6950.0, 6941.0, "ES 03-27", "yahoo")
    assert ("ES", "202703") in reconnected and ("ES", "202612") not in reconnected


# ---- Yahoo ------------------------------------------------------------------------------------------------------------

def test_yahoo_is_asked_for_the_charts_contract_and_names_it(tmp_path, monkeypatch):
    """ES charted on DEC26: Yahoo is asked for ESZ26.CME, not ES=F (which on Dec 14 2026 was March's price); ZN (no
    chart instrument) is ZN=F as before, its quote naming no month. A December answer still on its way after the roll
    is left out."""
    m, _ = build_market(tmp_path, monkeypatch)
    m.on_contract("ES", "ES 12-26")
    m.set_watchlists({"lists": [{"name": "a", "items": ["ES1!", "ZN1!"]}]})
    now_s = int(time.time())
    y = YahooQuotes(SimpleNamespace(yahoo_poll_s=15, config_dir=tmp_path), transport=httpx.MockTransport(
        lambda req: httpx.Response(200, json=spark({s: {"ESZ26.CME": (6880.0, 6870.0, 10, now_s), "ES=F": (6950.0, 6941.0, 10, now_s),
                                                        "ZN=F": (110.5, 110.25, 10, now_s)}[s]
                                                    for s in req.url.params["symbols"].split(",")
                                                    if s in ("ESZ26.CME", "ES=F", "ZN=F")}))))
    want = y.wanted(m)
    assert want["ESZ26.CME"] == ["ES1!"] and "ES=F" not in want and want["ZN=F"] == ["ZN1!"]
    asyncio.run(_poll(y, m))
    assert (m.quotes["ES1!"]["last"], m.quotes["ES1!"]["chg"], m.quotes["ES1!"]["contract"]) == (6880.0, 10.0, "ES 12-26")
    assert m.quotes["ZN1!"]["last"] == 110.5 and "contract" not in m.quotes["ZN1!"]

    async def roll():
        m.on_contract("ES", "ES 03-27")
        m.on_quote("ES1!", 6881.0, 6870.0, 10, source="yahoo", contract="ES 12-26")   # December's answer, after the roll
        await asyncio.sleep(0)
    asyncio.run(roll())
    assert m.quotes["ES1!"]["last"] is None and m.quotes["ES1!"]["contract"] == "ES 03-27"
    assert y.wanted(m).get("ESH27.CME") == ["ES1!"]   # the next round asks for March


async def _poll(y, m):
    async with httpx.AsyncClient(transport=y.transport) as http:
        await y.poll(http, m)


# ---- feed plugins -----------------------------------------------------------------------------------------------------

def test_a_quotes_plugin_names_its_month_to_quote_a_chart_future(tmp_path, monkeypatch):
    """A quotes plugin's ES1! naming no month is left out while ES is charted on December; one naming December
    (quote(..., contract=)) shows, as does every quote of the futures plugin supplying ES (of the contract it sends)."""
    from chartsrv.feeds.sdk import FeedPlugin

    class Quotes(FeedPlugin):
        KIND = "quotes"

    class Futures(FeedPlugin):
        KIND = "futures"
    m, _ = build_market(tmp_path, monkeypatch)
    m.on_contract("ES", "ES 12-26")
    q = Quotes("my_quotes", {}, [])
    assert q.quote(m, "ES1!", 6950.0, 6941.0) and "ES1!" not in m.quotes   # taken by the plugin, left out here
    assert q.quote(m, "ES1!", 6880.0, 6870.0, contract="ES 12-26")
    assert (m.quotes["ES1!"]["last"], m.quotes["ES1!"]["contract"], m.quotes["ES1!"]["src"]) == (6880.0, "ES 12-26", "my_quotes")
    m.trade_owner["NQ"] = "my_futures"
    m.on_contract("NQ", "NQ 12-26")
    assert Futures("my_futures", {}, ["NQ"]).quote(m, "NQ", 25000.0, 24900.0)
    assert (m.quotes["NQ1!"]["last"], m.quotes["NQ1!"]["contract"]) == (25000.0, "NQ 12-26")


# ---- NinjaTrader ------------------------------------------------------------------------------------------------------

def test_ninjatraders_quote_lines_follow_the_chart_through_its_roll(tmp_path, monkeypatch):
    """NinjaTrader supplies ES: its Q lines are of the contract it forwards, the chart's. After its C line for March
    the add-on still sends December's last price (until March trades) and December's prior close (until it has
    March's): the first is left out, the second is no reference, so the row never shows the spread as a change."""
    m, _ = build_market(tmp_path, monkeypatch)
    feed = NinjaTraderFeed("127.0.0.1", 0, "")
    now = int(time.time() * 1000)

    async def go():
        seen = []
        for line in ("C|ES|ES 12-26", f"T|ES|{now}|6880|1|1", "Q|ES|6880.25|6870", "C|ES|ES 03-27",
                     "Q|ES|6880.25|6870",             # December's numbers still
                     f"T|ES|{now + 1}|6950|1|1", "Q|ES|6950.25|6870",   # March traded: December's prior close still
                     "Q|ES|6951|6942"):              # NinjaTrader has March's
            feed._line(m, line.encode())
            q = m.quotes.get("ES1!") or {}
            seen.append((q.get("last"), q.get("prev"), q.get("chg"), q.get("contract")))
        return seen
    seen = asyncio.run(go())
    assert seen[2] == (6880.25, 6870.0, 6880.25 - 6870.0, "ES 12-26")
    assert seen[3] == seen[4] == (None, None, None, "ES 03-27")   # rolled: no price until March's
    assert seen[6] == (6950.25, None, None, "ES 03-27")             # not 6950.25 - 6870 (December's close)
    assert seen[7] == (6951.0, 6942.0, 9.0, "ES 03-27") and feed.stats["bad_lines"] == 0


def test_ninjatrader_quoting_a_chart_future_another_feed_supplies_shows_only_its_charted_month(tmp_path, monkeypatch):
    """ES supplied by a plugin (the IBKR futures feed) on December; NinjaTrader quotes it only, on its own roll dates
    (March, its C|ES|ES 03-27|quote): those Q lines and that S line are left out (no March settlement as December's
    reference), named in the details. Once the add-on quotes December, its Q lines show."""
    m, _ = build_market(tmp_path, monkeypatch)
    m.trade_owner["ES"] = "ibkr_trades"
    m.on_contract("ES", "ES 12-26")
    feed = NinjaTraderFeed("127.0.0.1", 0, "")
    for line in ("C|ES|ES 03-27|quote", "Q|ES|6950|6941", "S|ES|6941.5|held"):
        feed._line(m, line.encode())
    assert "ES1!" not in m.quotes and "ES" not in m.settlements.saved
    assert m.skipped_quotes("ES1!") == [{"src": "ninjatrader", "contract": "ES 03-27"}]
    assert asyncio.run(det.details(m, "ES1!", int(time.time() * 1000)))["skipped"] == [
        {"src": "ninjatrader", "contract": "ES 03-27"}]
    for line in ("C|ES|ES 12-26|quote", "Q|ES|6880|6870"):
        feed._line(m, line.encode())
    assert (m.quotes["ES1!"]["last"], m.quotes["ES1!"]["contract"]) == (6880.0, "ES 12-26")
    assert m.contracts["ES"] == "ES 12-26" and feed.stats["bad_lines"] == 0   # the chart's own contract: untouched


def test_a_future_that_is_no_chart_instrument_is_its_sources_front_month_as_before(tmp_path, monkeypatch):
    """ZN in a list, not charted: NinjaTrader's quote is of the contract the add-on names (its roll dates), IBKR's of
    its front month, Yahoo's of ZN=F (no month named); each shows as before and its change is its own. A chart
    future's roll leaves it alone."""
    m, _ = build_market(tmp_path, monkeypatch)
    m.set_watchlists({"lists": [{"name": "a", "items": ["ZN1!", "ES1!"]}]})
    feed = NinjaTraderFeed("127.0.0.1", 0, "")
    for line in ("C|ZN|ZN 03-27|quote", "Q|ZN|110.5|110.25"):
        feed._line(m, line.encode())
    zn = m.quotes["ZN1!"]
    assert (zn["last"], zn["prev"], zn["chg"], zn["contract"], zn["src"]) == (110.5, 110.25, 0.25, "ZN 03-27", "ninjatrader")
    assert "chart" not in zn and m.skipped_quotes("ZN1!") == []
    m.quote_from.clear()
    m.on_quote("ZN1!", 110.75, 110.25, None, source="ibkr", contract="ZN 06-27")   # IBKR's front month: shown, named
    assert (m.quotes["ZN1!"]["last"], m.quotes["ZN1!"]["contract"]) == (110.75, "ZN 06-27")
    m.quote_from.clear()
    m.on_quote("ZN1!", 110.6, 110.2, None, source="yahoo")
    assert m.quotes["ZN1!"]["last"] == 110.6 and "contract" not in m.quotes["ZN1!"]

    async def roll():
        m.on_contract("ES", "ES 12-26")
        m.on_contract("ES", "ES 03-27")
        await asyncio.sleep(0)
    asyncio.run(roll())
    assert m.quotes["ZN1!"]["last"] == 110.6


# ---- the details panel ------------------------------------------------------------------------------------------------

def test_the_details_contract_line_names_the_contract_the_price_is_of(tmp_path, monkeypatch):
    """The quotes and details the server gives, in the page's details panel (watchlist.js in node): ES's December
    price says ES 12-26, the chart's; after the roll, with only NinjaTrader's December left out, it says March has
    no quote yet and why; ZN says the month NinjaTrader quotes; a Yahoo quote naming no month says so."""
    m, _ = build_market(tmp_path, monkeypatch)
    m.on_contract("ES", "ES 12-26")
    m.on_quote("ES1!", 6880.25, 6870.0, None, source="ibkr", contract="ES 12-26")
    m.quote_contract("ZN", "ZN 03-27")
    m.on_quote("ZN1!", 110.5, 110.25)
    m.on_quote("ZB1!", 116.5, 116.25, None, source="yahoo")
    now = int(time.time() * 1000)
    before = {"quotes": {k: m.quotes[k] for k in ("ES1!", "ZN1!", "ZB1!")},
              "details": {"ES1!": asyncio.run(det.details(m, "ES1!", now))}}

    async def roll():
        m.on_contract("ES", "ES 03-27")
        m.on_quote("ES1!", 6880.5, 6870.0)   # NinjaTrader: ES is supplied by a plugin here, quoted on December
        await asyncio.sleep(0)
    m.trade_owner["ES"] = "ibkr_trades"
    m.quote_contract("ES", "ES 12-26")
    asyncio.run(roll())
    after = {"quotes": {"ES1!": m.quotes["ES1!"]}, "details": {"ES1!": asyncio.run(det.details(m, "ES1!", now))}}
    js = """
const walk = (e, f) => { f(e); for (const k of e.children || []) walk(k, f); };
const panel = async (state, sym, items) => {
  const w = makeWatchlist(WEB, { quotes: state.quotes, env: { api: async (m, p) => state.details[decodeURIComponent(p.split('=')[1])] || {} } });
  w.list.setDoc({ lists: [{ id: 'm', name: 'M', items }], flags: {}, names: {}, version: 1 });
  w.click(items.indexOf(sym));
  await settle();
  const t = [];
  walk(w.detail, (e) => { if (!e.children.length && e.textContent) t.push(e.textContent); });
  const row = w.root.querySelector('.wl-body').children.find((e) => e.querySelector('.tk')?.textContent === sym);
  return { texts: t, contract: t[t.indexOf('Contract') + 1] ?? null, last: row?.querySelector('.last')?.textContent };
};
const B = BEFORE, A = AFTER;
out({ es: await panel(B, 'ES1!', ['ES1!', 'ZN1!', 'ZB1!']), zn: await panel(B, 'ZN1!', ['ES1!', 'ZN1!', 'ZB1!']),
      zb: await panel(B, 'ZB1!', ['ES1!', 'ZN1!', 'ZB1!']), rolled: await panel(A, 'ES1!', ['ES1!']) });
""".replace("BEFORE", json.dumps(before)).replace("AFTER", json.dumps(after))
    out = node(js)
    assert out["es"]["contract"] == "ES 12-26 · the chart's contract, rolls by volume" and out["es"]["last"] == "6,880.25"
    assert out["zn"]["contract"] == "ZN 03-27 · NinjaTrader's front month (its roll dates)"
    assert out["zb"]["contract"] == "Yahoo's front month (it does not say which month)"
    rolled = out["rolled"]
    assert rolled["contract"] == ("ES 03-27 · the chart's contract, rolls by volume · no quote of it now "
                                  "(left out, another month: NinjaTrader's ES 12-26)")
    assert rolled["last"] == "—" and "6,880.50" not in rolled["texts"] and "6,880.25" not in rolled["texts"]
    assert any(t.startswith("No quote of ES 03-27 yet") for t in rolled["texts"])


@pytest.mark.parametrize("contract", [None, "ES 12-26"])
def test_the_charts_header_change_is_the_quotes_contract(tmp_path, monkeypatch, contract):
    """Before the chart names its contract any source's quote is taken (nothing to tell it by), as before; once it
    has, IBKR's front month never sets the change the chart's header shows (its prev is the quote's)."""
    m, _ = build_market(tmp_path, monkeypatch)
    if contract:
        m.on_contract("ES", contract)
    m.on_quote("ES1!", 6950.0, 6941.0, None, source="ibkr", contract="ES 03-27")
    q = m.quotes.get("ES1!")
    assert (q is not None) == (contract is None)
    if q:
        assert q["contract"] == "ES 03-27" and q["chart"] is None
