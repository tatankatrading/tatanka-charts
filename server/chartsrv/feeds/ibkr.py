"""Watchlist quotes and chart history from TWS or IB Gateway via ib_async. Market data only: no orders, no account calls.

Subscribes whatever the watchlists and open free-data charts hold (market.watch_keys), turned into IBKR contracts by
contract_for(); symbols it cannot place (TradingView-only tickers like DXY or US02Y) are skipped. When that set changes
it subscribes the new symbols and drops the gone ones on the same connection. A future charted here (ES1! of ES) is
quoted on the contract the chart is on (market.contracts), and moves with the chart's roll; any other future on IBKR's
front month (its CONTFUT). Each future's quote names the month it is of. history() gives a chart's bars
(ext.py), which needs the symbol's market data subscription at IBKR; paced_bars() a stock's 1-minute, 30-minute and
daily bars for the volume profiles (ib_history.py), paced under IBKR's historical data limits (HistPace). Not yet run against a live Gateway;
first connection needs checking (docs/WATCHLIST.md, "IBKR")."""
import asyncio
import logging
import math
import re
import time
from collections import deque
from datetime import date, datetime

from .. import exthours, watchlists as wl

log = logging.getLogger(__name__)

# Futures roots by exchange (TradingView's "ES1!" arrives here as that, its quote key).
FUT_EXCHANGE = {
    **dict.fromkeys(["ES", "NQ", "RTY", "MES", "MNQ", "M2K", "LE", "HE", "GF", "SR3", "6E", "6J", "6B", "6A", "6C"], "CME"),
    **dict.fromkeys(["YM", "MYM", "ZB", "ZN", "ZF", "ZT", "UB", "TN", "ZC", "ZS", "ZW", "ZL", "ZM"], "CBOT"),
    **dict.fromkeys(["CL", "MCL", "NG", "RB", "HO", "PL", "PA"], "NYMEX"),
    **dict.fromkeys(["GC", "MGC", "SI", "SIL", "HG"], "COMEX"),
}
INDEX = {"SPX": "CBOE", "VIX": "CBOE", "TNX": "CBOE", "SKEW": "CBOE", "VVIX": "CBOE", "RUT": "RUSSELL", "NDX": "NASDAQ",
         "FVX": "CBOE", "TYX": "CBOE", "IRX": "CBOE"}
# Treasury yields by TradingView's names, from Cboe's yield indexes (Cboe Streaming Market Indexes at IBKR); US02Y has none
YIELDS = {"US05Y": "FVX", "US10Y": "TNX", "US30Y": "TYX"}
# Cboe's yield indexes are ten times the yield (its rules for the options on them: the yield "multiplied by ten"; TNX
# 42.5 for a 4.25% 10-year yield), and IBKR sends them as Cboe does ("TNX-IND-CBOE ... x10"); Yahoo's ^TNX and
# TradingView's US10Y are in percent.
YIELD_INDEXES = {"IRX", "FVX", "TNX", "TYX"}
YIELD_SCALE = 10
CURRENCIES = {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "CNH", "HKD", "SEK", "NOK", "MXN", "SGD"}
CRYPTO = {"BTC", "ETH", "LTC", "BCH"}
NOT_STOCKS = {"DXY", "HSI", "KOSPI", "NIFTY", "MOVE", "BRENT", "DJI", "SX5E", "NI225", "PALLADIUM"}
STOCK_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


# CME currency futures: IBKR names them by the currency, with the CME code as the trading class.
FX_FUT = {"6E": "EUR", "6J": "JPY", "6B": "GBP", "6A": "AUD", "6C": "CAD"}


def contract_for(key: str) -> dict | None:
    """IBKR contract fields for a watchlist quote key, or None. A future only as XX1! (ZS1!, soybeans); a bare key
    never is one (ZS is Zscaler's stock)."""
    if root := wl.future_root(key):
        if root in FX_FUT:
            return {"secType": "CONTFUT", "symbol": FX_FUT[root], "tradingClass": root, "exchange": FUT_EXCHANGE[root]}
        if root in FUT_EXCHANGE:
            return {"secType": "CONTFUT", "symbol": root, "exchange": FUT_EXCHANGE[root]}
        return None   # a future IBKR is not set up for here: never the stock with its root's ticker (BZ1!'s BZ)
    key = YIELDS.get(key, key)
    if key in INDEX:
        return {"secType": "IND", "symbol": key, "exchange": INDEX[key]}
    if len(key) == 6 and key[:3] in CURRENCIES and key[3:] in CURRENCIES:
        return {"secType": "CASH", "symbol": key[:3], "currency": key[3:], "exchange": "IDEALPRO"}
    if len(key) == 6 and key[:3] in CRYPTO and key[3:] == "USD":
        return {"secType": "CRYPTO", "symbol": key[:3], "currency": "USD", "exchange": "PAXOS"}
    if STOCK_RE.match(key) and key not in NOT_STOCKS:
        return {"secType": "STK", "symbol": key.replace(".", " "), "exchange": "SMART", "currency": "USD"}
    return None


# Chart history (ext.py): the bar sizes IBKR has, by minutes; what the bars are of (TRADES unless here).
BAR_SIZES = {1: "1 min", 2: "2 mins", 3: "3 mins", 5: "5 mins", 10: "10 mins", 15: "15 mins", 20: "20 mins",
             30: "30 mins", 60: "1 hour"}
CAL_SIZES = {"D": "1 day", "W": "1 week", "M": "1 month"}
SHOW = {"CASH": "MIDPOINT", "CRYPTO": "AGGTRADES"}
HISTORY_TIMEOUT_S = 25
# How many of IBKR's own bars one chart's history asks for at most. IBKR's step sizes are a few thousand bars a request
# (its table: 30-minute and hourly bars over at most 1 M, a 1 Y duration for daily bars and longer); past that TWS
# fetches in pieces and is slow: a stock's 4h chart with ETH, from hourly bars over 1 Y (about 4000 of 16 hours a
# day), took over 25 s and timed out. About 2000 answers in seconds.
HISTORY_BARS = 2000
# TWS's answers to a market data request that ends it: the account's lines all taken (101), no such contract (200),
# no market data subscription for it (354, 10089, 10168)
REFUSED = {101, 200, 354, 10089, 10168}


contract_month = wl.contract_month   # "ES 03-27" or "ES MAR27" -> ("ES", IBKR's contract month "202703")


def month_spec(root: str, month: str) -> dict:
    """IBKR's fields for one contract month of a future it is set up for (FUT_EXCHANGE): ES "202703" is ESH7."""
    spec = {"symbol": FX_FUT.get(root, root), "lastTradeDateOrContractMonth": month, "exchange": FUT_EXCHANGE[root],
            "currency": "USD"}
    if root in FX_FUT:
        spec["tradingClass"] = root
    return spec


def month_name(root: str, month: str) -> str | None:
    """A contract month as NinjaTrader names the contract: "ZN", "202703" -> "ZN 03-27"."""
    m = re.match(r"^20(\d\d)(\d\d)", str(month or ""))
    return f"{root} {m[2]}-{m[1]}" if m and 1 <= int(m[2]) <= 12 else None


def base_minutes(minutes: int, anchor: int) -> int:
    """The IBKR bar size a chart's bars are built from: the largest that divides both the chart's minutes and the
    minute of the day they count from (a stock's 9:30 open: 30-minute bars, as IBKR's hourly ones start on the hour)."""
    return max(b for b in BAR_SIZES if minutes % b == 0 and anchor % b == 0)


def duration(minutes: int, base: int, day_minutes: int, weekdays: bool = True) -> str:
    """How far back to ask: about 3000 of the chart's bars, at most about HISTORY_BARS of IBKR's (a stock's 4h chart
    with ETH: 1-hour bars over 25 W, not 1 Y)."""
    days = math.ceil(min(3000 * minutes, HISTORY_BARS * base) / day_minutes * (7 / 5 if weekdays else 1))
    if days <= 30:
        return f"{max(1, days)} D"
    if days <= 364:
        return f"{math.ceil(days / 7)} W"
    return f"{min(20, days // 365)} Y"


def per_cent(key: str, v):
    """A Cboe yield index's value from IBKR (a quote, its previous close, a bar's price, its tick) in percent, as Yahoo
    and TradingView show it: always a tenth (YIELD_SCALE), whatever the yield, so a 0.55% of 2020 (5.5) and a bar
    across 2% are in the same scale as today's 4.25% (42.5)."""
    if v is not None and (contract_for(key) or {}).get("symbol") in YIELD_INDEXES:
        return v / YIELD_SCALE
    return v


def _num(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else x


CLOSES_SPAN = "5 D"   # a stock's regular closes (exthours): its daily bars with regular hours only, over this
CLOSES_GAP_S = 1      # one request at a time, this far apart

# IBKR's pacing of historical data (its "Historical Data Limitations"): a request is a pacing violation when one
# identical to it went in the last 15 seconds, when it makes 6 or more for the same contract and type within 2
# seconds, or when it is past 60 in any 10 minutes; TWS answers error 162 and may drop the connection. HistPace counts
# every historical request sent on this connection (the charts', the regular closes', the roll checks' and the volume
# profiles' history). Only the profiles' history, in the background, waits on it, and leaves the charts' own requests
# (never held) their room: it keeps its own in any 10 minutes under PACE_SHARE less the charts' rate (their requests
# of the last 10 minutes, per 10 minutes: an IBKR 1-minute chart polls about 40), and spaces them PACE_GAP_S apart, so
# that a chart opened after a burst of its own (40 in 10 minutes more) still finds the 10 minutes under 60.
PACE_WINDOW_S = 600
PACE_SHARE = 50          # the profiles' history and the charts' rate together under this in any 10 minutes (IBKR: 60)
PACE_GAP_S = 9           # ...its own this long apart (50 at most in 450 s: a chart's 40 later fit, 50 + 150/15 = 60)
PACE_SAME_S = 15         # never one identical to a request of the last 15 seconds
PACE_CONTRACT_2S = 4     # nor while this many of the same contract and type went in the last 2 seconds (IBKR: under 6)
PACE_HOLD_S = 600        # after IBKR answers "pacing violation": none for this long
PACE_MARGIN_S = 0.5      # a wait runs this much past its edge (TWS's clock is not this one's)
PACE_RATE_MIN_S = 60     # the charts' rate is measured over 60 seconds at least (one request just now: 10 in 10 minutes)
PACED_TIMEOUT_S = 120    # a week of a stock's 1-minute bars with the pre- and post-market is about 4,800 of them
INFO_CODES = {165, 2104, 2106, 2107, 2108, 2119, 2158, 10167}   # TWS's notices, not a request's refusal


class HistPace:
    """The historical data requests sent on this connection in the last 10 minutes: (when, request, (contract, what
    to show), the profiles' history's own). wait(): how long one more of the profiles' history must wait to keep
    under IBKR's limits (PACE_*)."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.sent: deque = deque()
        self.held_until = 0.0
        self.last_own = -math.inf   # when the profiles' history last sent one

    def _trim(self, now: float):
        while self.sent and now - self.sent[0][0] >= PACE_WINDOW_S:
            self.sent.popleft()

    def note(self, request: tuple, kind: tuple, own: bool = False):
        """One sent (any caller's; own: the profiles' history's): counted from now."""
        now = self.clock()
        self._trim(now)
        self.sent.append((now, request, kind, own))
        if own:
            self.last_own = now

    def charts_rate(self, now: float) -> float:
        """The charts' own requests per 10 minutes, from those of the last 10 minutes (over 60 seconds at least)."""
        others = [t for t, _, _, own in self.sent if not own]
        if not others:
            return 0.0
        return len(others) * PACE_WINDOW_S / min(PACE_WINDOW_S, max(PACE_RATE_MIN_S, now - others[0]))

    def wait(self, request: tuple, kind: tuple) -> float:
        """Seconds until `request` (of `kind`, its contract and what to show) may go; 0 now."""
        now = self.clock()
        self._trim(now)
        waits = [self.held_until - now, self.last_own + PACE_GAP_S - now]
        mine = [t for t, _, _, own in self.sent if own]
        room = PACE_SHARE - math.ceil(self.charts_rate(now))
        if room <= 0:   # the charts take it all: looked at again in a while (their rate falls as they stop)
            waits.append(PACE_RATE_MIN_S)
        elif len(mine) >= room:   # until enough of its own of the last 10 minutes have left them
            waits.append(mine[len(mine) - room] + PACE_WINDOW_S - now)
        same = [t for t, r, _, _ in self.sent if r == request]
        if same:
            waits.append(same[-1] + PACE_SAME_S - now)
        recent = [t for t, _, k, _ in self.sent if k == kind and now - t < 2]
        if len(recent) >= PACE_CONTRACT_2S:
            waits.append(recent[len(recent) - PACE_CONTRACT_2S] + 2 - now)
        w = max(waits)
        return w + PACE_MARGIN_S if w > 0 else 0.0

    def hold(self, seconds: float = PACE_HOLD_S):
        """IBKR said "pacing violation": the profiles' history waits this long."""
        self.held_until = max(self.held_until, self.clock() + seconds)


class IBKRQuotes:
    name = "ibkr"

    def __init__(self, settings):
        self.s = settings
        self.changed = asyncio.Event()
        self.stats = {"connected": False, "symbols": 0, "last_msg_ms": None, "last_error": ""}
        self.ib = None   # the connection while it is up; chart history asks on it too
        self.contracts: dict[str, object] = {}   # quote key -> the contract its quotes come from (None: IBKR has none)
        self.months: dict[str, str | None] = {}   # quote key -> the chart's contract it was subscribed for (None: none)
        self.named: dict[str, str | None] = {}    # quote key -> the contract its quotes are of ("ES 12-26"), if known
        self.details: dict[str, object] = {}     # quote key -> its contract details, for history (None: none)
        self.price_at: dict[int, tuple] = {}     # a ticker -> (its last price, when it came), with no trade time from TWS

    @property
    def pace(self) -> HistPace:
        """The historical data requests sent on this connection, for IBKR's pacing (made when first needed)."""
        if "_pace" not in self.__dict__:
            self.__dict__["_pace"] = HistPace()
        return self.__dict__["_pace"]

    @pace.setter
    def pace(self, value: HistPace):
        self.__dict__["_pace"] = value

    def watch_changed(self, market):
        self.changed.set()

    def chart_contract(self, market, root: str):
        """A chart future moved to another contract (Market.on_contract): its quotes move with it, on this connection."""
        self.changed.set()

    def connected(self) -> bool:
        return self.ib is not None and self.ib.isConnected()

    async def run(self, market):
        from ib_async import IB, StartupFetch  # optional dependency, only for this feed

        while True:
            ib = IB()
            gone = asyncio.Event()
            ib.disconnectedEvent += lambda: gone.set()
            self.changed.clear()
            closes = None   # this connection's task asking stocks' regular closes (_closes)
            try:
                await ib.connectAsync(self.s.ibkr_host, self.s.ibkr_port, clientId=self.s.ibkr_client_id,
                                      timeout=15, readonly=True, fetchFields=StartupFetch(0))
                ib.reqMarketDataType(self.s.ibkr_market_data_type)
                self.ib, self.contracts, self.details, self.price_at, self.months, self.named = ib, {}, {}, {}, {}, {}
                subs: dict[str, object] = {}   # quote key -> its ticker
                by_ticker: dict[int, set[str]] = {}   # a ticker -> its quote keys (US10Y and TNX: Cboe's TNX)
                epoch, wanted = exthours.new_epoch(), asyncio.Queue()   # this connection's stream; closes to ask for
                closes = asyncio.create_task(self._closes(market, wanted))

                def on_pending(tickers):
                    for t in tickers:
                        for sym in by_ticker.get(id(t), ()):
                            last = _num(t.last) or _num(t.marketPrice())
                            named = {"contract": self.named[sym]} if self.named.get(sym) else {}   # a future's month
                            market.on_quote(sym, per_cent(sym, last), per_cent(sym, _num(t.close)), _num(t.volume),
                                            source="ibkr", **named)
                            exthours.after(market, sym, "ibkr", self._trade_ms(t, last), epoch)
                            if exthours.wants_closes(market, sym, "ibkr"):
                                wanted.put_nowait(sym)
                    self.stats["last_msg_ms"] = int(time.time() * 1000)

                def on_error(req_id, code, msg, contract):
                    """A quote TWS refused is not counted, and is asked again at the next sync (lines freed when
                    the lists or charts change)."""
                    t = ib.wrapper.reqId2Ticker.get(req_id) if code in REFUSED else None
                    keys = by_ticker.pop(id(t), set()) if t is not None else set()
                    for key in keys:
                        subs.pop(key, None)
                    if keys:
                        log.info("IBKR refused quotes for %s (%s: %s)", ", ".join(sorted(keys)), code, msg)
                        self.stats["symbols"] = len(subs)

                ib.pendingTickersEvent += on_pending
                ib.errorEvent += on_error
                await self._sync(ib, market, subs, by_ticker)
                log.info("IBKR connected, %d quotes subscribed", len(subs))
                self.stats.update(connected=True, symbols=len(subs), last_error="")
                while not gone.is_set():
                    waiters = [asyncio.create_task(gone.wait()), asyncio.create_task(self.changed.wait())]
                    await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
                    for w in waiters:
                        w.cancel()
                    if self.changed.is_set() and not gone.is_set():   # the lists or charts changed: same connection
                        self.changed.clear()
                        await self._sync(ib, market, subs, by_ticker)
                        self.stats["symbols"] = len(subs)
                log.warning("IBKR disconnected")
                self.stats["last_error"] = "disconnected"
            except (OSError, asyncio.TimeoutError, ConnectionError) as e:
                log.warning("IBKR connect failed: %s", e)
                self.stats["last_error"] = f"connect failed: {type(e).__name__}"
            finally:
                if closes is not None:
                    closes.cancel()
                self.ib = None
                self.stats["connected"] = False
                ib.disconnect()
            await asyncio.sleep(15)

    def _trade_ms(self, t, last) -> int:
        """When a ticker's last price traded: TWS's last-trade time (tick 45, to the second; its delayed one, 88), else
        when that price first came on this connection."""
        stamp = getattr(t, "lastTimestamp", None) or getattr(t, "delayedLastTimestamp", None)
        if stamp is not None:
            try:
                return int(stamp.timestamp() * 1000)
            except (AttributeError, OverflowError, OSError, ValueError):
                pass
        now = exthours.now_ms()
        seen = self.price_at.get(id(t))
        if not seen or seen[0] != last:
            self.price_at[id(t)] = seen = (last, now)
        return seen[1]

    async def _closes(self, market, wanted: asyncio.Queue):
        """A US stock's regular closes, for its pre- and post-market moves (exthours), asked in the background one at
        a time: its daily bars with regular hours only, whose close is the closing auction's (IBKR's history: needs the
        stock's market data subscription, as its quotes do). Unanswered: asked again later (ExtHours.due)."""
        while True:
            key = await wanted.get()
            res = await self.history(key, "1 day", CLOSES_SPAN, rth=True, timeout=15)
            got = {r[0]: r[4] for r in (res or {}).get("rows") or [] if isinstance(r[0], date)}
            x = exthours.of(market)
            if got:
                x.source_closes(key, got)
                x.refresh(key)
            else:
                x.failed(key, "ibkr")
            await asyncio.sleep(CLOSES_GAP_S)

    async def _sync(self, ib, market, subs: dict, by_ticker: dict):
        """Subscribes the watched symbols not yet subscribed and drops the ones no longer watched. The future and the
        stock with its root for a ticker (ZS1!, ZS) are two keys, each its own contract. Two keys of one contract (US10Y
        and TNX) share its ticker, asked for once: ib_async keeps one ticker per contract, and cancels only its latest
        request. Its market data is cancelled when the last of them goes. A chart future's key is on the chart's
        contract (chart_month): when the chart rolls, its old contract's line goes and the new one's is asked for."""
        want = {k for k in market.watch_keys if contract_for(k)}
        for key in [k for k in subs if k not in want or self.chart_month(market, k) != self.months.get(k)]:
            t = subs.pop(key)
            keys = by_ticker.get(id(t), set())
            keys.discard(key)
            if not keys:
                by_ticker.pop(id(t), None)
                ib.cancelMktData(t.contract)
            if key in want:   # the chart rolled: its new contract qualified afresh
                self.contracts.pop(key, None)
                self.named.pop(key, None)
        for key in sorted(want - subs.keys()):
            month = self.chart_month(market, key)
            if key in self.months and self.months[key] != month:   # the chart rolled while it was not subscribed
                self.contracts.pop(key, None)
                self.named.pop(key, None)
            self.months[key] = month
            c = await self._contract(ib, key, month)
            if c is not None and key not in subs and ib.isConnected():
                t = next((s for s in subs.values() if s.contract == c), None) or ib.reqMktData(c, "", False, False)
                subs[key] = t
                by_ticker.setdefault(id(t), set()).add(key)

    @staticmethod
    def chart_month(market, key: str) -> str | None:
        """The contract the server charts a chart future's key on (ES1! of ES: market.contracts, "ES 12-26"), the one its
        quotes must be of; None for any other key, or while the chart has not named its contract."""
        root = wl.future_root(key)
        if root is None or root not in (getattr(market, "instruments", None) or {}) or root not in FUT_EXCHANGE:
            return None
        name = (getattr(market, "contracts", None) or {}).get(root)
        cm = contract_month(name)
        return name if cm is not None and cm[0] == root else None

    async def _contract(self, ib, key: str, month: str | None = None):
        """The contract a quote key's quotes come from, qualified once per connection: `month`, the chart's contract,
        for a chart future (never another month: none if IBKR has no such one); else a future's front month (IBKR's
        CONTFUT), whose month is named from its contract details (self.named)."""
        if key in self.contracts:
            return self.contracts[key]
        from ib_async import Contract, Future

        if month is not None:
            root, ym = contract_month(month)
            q = await ib.qualifyContractsAsync(Future(**month_spec(root, ym)))
            c = q[0] if q and q[0] is not None else None
            if c is None:
                log.warning("IBKR could not qualify %s (%s, the chart's contract): no IBKR quotes for it", month, key)
            self.contracts[key], self.named[key] = c, month if c is not None else None
            return c
        c = Contract(**contract_for(key))
        q = await ib.qualifyContractsAsync(c)
        if not q or q[0] is None:
            log.warning("IBKR could not qualify %s", key)
            c = None
        else:
            c = q[0]
            if c.secType == "CONTFUT":  # market data needs the actual front-month contract
                c = Future(conId=c.conId, exchange=c.exchange)
                await ib.qualifyContractsAsync(c)
                self.named[key] = await self._month_of(ib, key, c)
        self.contracts[key] = c
        return c

    async def _month_of(self, ib, key: str, c) -> str | None:
        """The front month IBKR quotes a future's key on, named as NinjaTrader names contracts ("ZN 03-27"): from its
        contract details' contract month (its last trading day can be in the month before: CL). None if not read."""
        try:
            got = await asyncio.wait_for(ib.reqContractDetailsAsync(c), 15)
            return month_name(wl.future_root(key), got[0].contractMonth) if got else None
        except Exception as e:   # noqa: BLE001  its quotes come all the same, their month not named
            log.info("IBKR contract month of %s not read (%s)", key, type(e).__name__)
            return None

    async def history(self, key: str, size: str, span: str, rth: bool = True,
                      timeout: float = HISTORY_TIMEOUT_S) -> dict | None:
        """A chart's bars from IBKR's historical data: {"kind" (secType), "name", "tick" (its minimum tick), "rows":
        [(date for daily and longer, else a UTC datetime, o, h, l, c, v)]}, `size` bars (BAR_SIZES, CAL_SIZES) over
        `span` back from now; rth: a stock's or index's regular hours only. None when IBKR is not connected or has no
        such contract; no rows without its market data subscription (IBKR answers with an error, logged). Not answered
        in `timeout` seconds: no rows and "timeout" True (ib_async cancels the request, and TWS may log Error 366 for
        the cancel of a query it no longer holds: harmless)."""
        ib = self.ib
        if ib is None or not ib.isConnected():
            return None
        d = await self._details(ib, key)
        if d is None:
            return None
        c = d.contract
        t0 = time.monotonic()
        show, only_rth = SHOW.get(c.secType, "TRADES"), bool(rth) and c.secType in ("STK", "IND")
        self.pace.note((getattr(c, "conId", key), "", span, size, show, only_rth), (getattr(c, "conId", key), show))
        try:
            got = await ib.reqHistoricalDataAsync(c, "", span, size, show, only_rth, formatDate=2, timeout=timeout)
        except Exception as e:   # noqa: BLE001  a request error or a dropped connection: the next source
            log.info("IBKR history for %s not read (%s)", key, type(e).__name__)
            return None
        rows = [(b.date, *(per_cent(key, x) for x in (b.open, b.high, b.low, b.close)), b.volume) for b in got or []]
        out = {"kind": c.secType, "name": d.longName or "", "tick": per_cent(key, d.minTick or 0), "rows": rows}
        if not rows and time.monotonic() - t0 >= timeout * 0.95:   # ib_async's timeout: it answers with no bars
            out["timeout"] = True
        return out

    async def paced_bars(self, key: str, end: datetime, span: str, size: str, rth: bool = False,
                         timeout: float = PACED_TIMEOUT_S) -> dict | None:
        """A stock's bars of `size` (IBKR's: "1 min", "30 mins", "1 day"; TRADES) over `span` back from `end` (an aware
        time), for the volume profiles' history (ib_history.py); rth: regular hours only. {"rows": [(start: an aware
        UTC datetime, a date for daily bars, o, h, l, c, volume, trades)], "error": (code, TWS's text) of a refusal or
        None}; "timeout" True when not answered in `timeout` seconds. {"wait": seconds} when sending it now would pass
        IBKR's pacing (HistPace): nothing sent. {"rows": [], "error": (200, ...)} when IBKR has no single such contract;
        None when not connected."""
        ib = self.ib
        if ib is None or not ib.isConnected():
            return None
        d = await self._details(ib, key)
        if d is None:
            known = key in self.details   # IBKR answered with none (or several): asking again changes nothing
            return {"rows": [], "error": (200, "no single contract for it") if known else (0, "contract details not read")}
        c = d.contract
        con, show = getattr(c, "conId", key), SHOW.get(c.secType, "TRADES")
        request, kind = (con, end.isoformat(), span, size, show, bool(rth)), (con, show)
        wait = self.pace.wait(request, kind)
        if wait > 0:
            return {"wait": wait}
        errors = []

        def on_error(req_id, code, msg, contract):
            if getattr(contract, "conId", None) == con and code not in INFO_CODES:
                errors.append((code, str(msg)))
        ib.errorEvent += on_error
        self.pace.note(request, kind, own=True)
        t0 = time.monotonic()
        try:
            got = await ib.reqHistoricalDataAsync(c, end, span, size, show, bool(rth), formatDate=2, timeout=timeout)
        except Exception as e:   # noqa: BLE001  a request error or a dropped connection: asked again later
            return {"rows": [], "error": (0, type(e).__name__)}
        finally:
            ib.errorEvent -= on_error
        rows = [(b.date, b.open, b.high, b.low, b.close, b.volume, getattr(b, "barCount", 0))
                for b in got or [] if isinstance(b.date, date)]
        out = {"rows": rows, "error": errors[-1] if errors else None}
        if not rows and not errors and time.monotonic() - t0 >= timeout * 0.95:
            out["timeout"] = True
        return out

    @staticmethod
    def supports(root: str) -> bool:
        """Whether a future's contracts can be asked for here (its exchange is known)."""
        return root in FUT_EXCHANGE

    async def day_volumes(self, root: str, contracts: list[str], day) -> dict[str, int] | None:
        """Each of a future's contracts' volume on trade date `day` ({"ES 12-26": n, ...}), from TWS's daily bars, for
        checking a roll by volume (rolls.py); None when TWS is not connected or can't say for one of them."""
        bars = await self._day_bars(root, contracts, day, "a roll check")
        if bars is None:
            return None
        out = {}
        for name, b in bars.items():
            v = getattr(b, "volume", None)
            if v is None or not math.isfinite(float(v)) or float(v) < 0:
                log.info("IBKR has no daily bar of %s for %s", name, day)
                return None
            out[name] = int(float(v))
        return out

    async def day_closes(self, root: str, contracts: list[str], day) -> dict[str, float] | None:
        """Each of a future's contracts' close on trade date `day`, from TWS's daily bars: the spread at a roll, for
        moving drawn lines (roll_shift.py); None when TWS is not connected or can't say for one of them."""
        bars = await self._day_bars(root, contracts, day, "a roll's spread")
        if bars is None:
            return None
        out = {}
        for name, b in bars.items():
            c = getattr(b, "close", None)
            if c is None or not math.isfinite(float(c)) or float(c) <= 0:
                log.info("IBKR has no daily close of %s for %s", name, day)
                return None
            out[name] = float(c)
        return out

    async def _day_bars(self, root: str, contracts: list[str], day, why: str) -> dict | None:
        """Each contract's daily bar of trade date `day` from TWS, or None when it can't say for one of them."""
        ib = self.ib
        if ib is None or not ib.isConnected() or root not in FUT_EXCHANGE:
            return None
        from ib_async import Future

        out = {}
        for name in contracts:
            cm = contract_month(name)
            if cm is None or cm[0] != root:
                return None
            try:
                q = await asyncio.wait_for(ib.qualifyContractsAsync(Future(**month_spec(root, cm[1]))), 15)
                if not q or q[0] is None:
                    log.info("IBKR has no %s for %s", name, why)
                    return None
                con = getattr(q[0], "conId", name)
                self.pace.note((con, "", "30 D", "1 day", "TRADES", False), (con, "TRADES"))
                bars = await ib.reqHistoricalDataAsync(q[0], "", "30 D", "1 day", "TRADES", False, formatDate=1, timeout=20)
            except Exception as e:   # noqa: BLE001  can't say now: checked again later
                log.info("IBKR daily bars of %s not read for %s (%s)", name, why, type(e).__name__)
                return None
            b = next((b for b in bars or [] if getattr(b, "date", None) == day), None)
            if b is None:
                log.info("IBKR has no daily bar of %s for %s", name, day)
                return None
            out[name] = b
        return out

    async def _details(self, ib, key: str):
        """The contract details a quote key's history comes from (a future's continuous contract), once per connection."""
        if key in self.details:
            return self.details[key]
        spec = contract_for(key)
        if spec is None:
            return None
        from ib_async import Contract

        try:
            got = await asyncio.wait_for(ib.reqContractDetailsAsync(Contract(**spec)), 15)
        except Exception as e:   # noqa: BLE001  asked again next time
            log.info("IBKR contract for %s not read (%s)", key, type(e).__name__)
            return None
        self.details[key] = got[0] if len(got) == 1 else None
        if self.details[key] is None:
            log.info("IBKR has %s contracts for %s; no history from IBKR", len(got) or "no", key)
        return self.details[key]
