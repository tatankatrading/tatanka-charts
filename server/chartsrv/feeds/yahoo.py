"""Watchlist quotes from Yahoo Finance, the backup source: stocks, ETFs, indices, FX, crypto, and futures when neither
NinjaTrader nor IBKR is quoting them. Yahoo's quotes can lag (futures about 10 minutes, some exchanges 15-20), so a
symbol that NinjaTrader or IBKR quoted in the last two minutes keeps their quote (Market.on_quote).

It asks Yahoo's public chart endpoints, no account or key: the spark endpoint for 20 symbols a request, and, if that
is refused, the chart endpoint one symbol at a time, more slowly. TradingView symbols become Yahoo's by yahoo_symbol()
(ES1! -> ES=F, SPX -> ^GSPC, EURUSD -> EURUSD=X, BTCUSD -> BTC-USD, ZS -> ZS: the stock, never ZS1!'s ZS=F);
config/yahoo.json adds or replaces any. A future charted here is asked for as the contract the chart is on
(chart_ticker: ES1! -> ESZ26.CME while ES is charted on ES 12-26), and its quote names that contract.

CloseFill asks the same daily bars for the previous close of a stock, ETF or index another source quotes without one
(IBKR sends no close for some tickers), whether or not these quotes are on."""
import asyncio
import json
import logging
import re
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx

from .. import exthours, sessions, stopping, watchlists as wl

log = logging.getLogger(__name__)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36")
HOSTS = ("https://query1.finance.yahoo.com", "https://query2.finance.yahoo.com")
BATCH = 20
UNKNOWN_RETRY_S = 1800   # a ticker Yahoo has no price for is asked again after this, or when the lists change
# A US stock's trades outside regular hours: its 5-minute closes with the pre- and post-market over two days (the
# latest point is the last trade, stamped with its time when its 5 minutes are still running), asked with each round
# from 03:00 CT to the open and from the close to 19:00 CT, else (overnight, a weekend) every EXT_IDLE_S.
EXT_PARAMS = {"range": "2d", "interval": "5m", "includePrePost": "true"}
EXT_IDLE_S = 1800

FUTURES = {"ES", "NQ", "RTY", "YM", "MES", "MNQ", "M2K", "MYM", "CL", "MCL", "NG", "RB", "HO", "BZ", "GC", "MGC", "SI",
           "SIL", "HG", "PL", "PA", "ZB", "ZN", "ZF", "ZT", "UB", "TN", "ZC", "ZS", "ZW", "ZL", "ZM", "LE", "HE", "GF",
           "SR3", "6E", "6J", "6B", "6A", "6C", "6S", "6M", "NKD", "NIY"}
# One contract of a future, as Yahoo names it: root, month code, year and its exchange ("ESZ26.CME", "CLF27.NYM",
# "GCG27.CMX", "ZNH27.CBT"): a chart future's quote is of the contract the chart is on (contract_ticker), where "ES=F"
# is Yahoo's own front month, which does not say which month it is (in a roll week it can be the next contract's price
# under the old one's name).
MONTH_CODES = "FGHJKMNQUVXZ"
YAHOO_EXCHANGE = {**dict.fromkeys(["YM", "MYM", "ZB", "ZN", "ZF", "ZT", "UB", "TN", "ZC", "ZS", "ZW", "ZL", "ZM"], "CBT"),
                  **dict.fromkeys(["CL", "MCL", "NG", "RB", "HO", "BZ", "PL", "PA"], "NYM"),
                  **dict.fromkeys(["GC", "MGC", "SI", "SIL", "HG"], "CMX")}   # the rest of FUTURES: CME
# TradingView names Yahoo spells differently. Futures without a Yahoo twin (FDAX, NCF) are left unquoted rather than
# shown at another instrument's price, but FTUK1! (no free FTSE 100 futures quote) shows the FTSE 100 index;
# config/yahoo.json can map others (e.g. "FDAX": "^GDAXI" for the index).
NAMES = {
    "SPX": "^GSPC", "NDX": "^NDX", "VIX": "^VIX", "VVIX": "^VVIX", "SKEW": "^SKEW", "MOVE": "^MOVE", "DJI": "^DJI",
    "RUT": "^RUT", "DXY": "DX-Y.NYB", "HSI": "^HSI", "KOSPI": "^KS11", "NI225": "^N225", "NIFTY": "^NSEI",
    "SX5E": "^STOXX50E", "TNX": "^TNX", "US10Y": "^TNX", "US30Y": "^TYX", "US05Y": "^FVX", "US02Y": "2YY=F",
    "BRENT": "BZ=F", "PALLADIUM": "PA=F", "PLATINUM": "PL=F", "XAUUSD": "GC=F", "XAGUSD": "SI=F", "XCUUSD": "HG=F",
    "NK225": "NIY=F", "USOIL": "CL=F", "UKOIL": "BZ=F", "FTUK": "^FTSE",
}
CURRENCIES = {"USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "CNH", "CNY", "HKD", "SEK", "NOK", "MXN", "SGD",
              "ZAR", "TRY", "INR", "KRW", "BRL", "DKK", "PLN"}
CRYPTO = {"BTC", "ETH", "SOL", "XRP", "LTC", "BCH", "DOGE", "ADA", "AVAX", "LINK", "DOT"}
STOCK_RE = re.compile(r"^[A-Z]{1,5}([.\-][A-Z]{1,2})?$")
CRYPTO_RE = re.compile(r"^([A-Z]{2,5})(USDT?|USDC|EUR)$")
NY = ZoneInfo("America/New_York")
CT, OPEN_HOUR = sessions.CT, sessions.OPEN_HOUR   # CME Globex's daily open: 17:00 CT


def yahoo_symbol(key: str, extra: dict | None = None, future: bool = False) -> str | None:
    """Yahoo's ticker for a watchlist quote key (a future as "ES1!", or a TradingView ticker), or None. A bare key
    is never read as a future (ZS is Zscaler), unless future: it is a futures root ("FDAX" from FDAX1!), never to be
    read as a stock ticker."""
    if root := wl.future_root(key):
        if extra and key in extra:
            return extra[key] or None
        key, future = root, True
    if extra and key in extra:
        return extra[key] or None
    if key in NAMES:
        return NAMES[key]
    if future:
        return f"{key}=F" if key in FUTURES else None
    if len(key) == 6 and key[:3] in CURRENCIES and key[3:] in CURRENCIES:
        return f"{key[3:]}=X" if key[:3] == "USD" else f"{key}=X"
    m = CRYPTO_RE.match(key)
    if m and m.group(1) in CRYPTO:
        return f"{m.group(1)}-{'USD' if m.group(2).startswith('USD') else m.group(2)}"
    if STOCK_RE.match(key):
        return key.replace(".", "-")   # BRK.B -> BRK-B
    return None


def contract_ticker(contract) -> str | None:
    """Yahoo's ticker for one contract ("ES 12-26" or "ES DEC26" -> "ESZ26.CME"), for a future Yahoo quotes (FUTURES);
    None for any other."""
    cm = wl.contract_month(contract)
    if cm is None or cm[0] not in FUTURES:
        return None
    root, month = cm
    return f"{root}{MONTH_CODES[int(month[4:]) - 1]}{month[2:4]}.{YAHOO_EXCHANGE.get(root, 'CME')}"


def chart_ticker(market, key: str) -> tuple[str, str] | None:
    """A chart future's key (ES1! of ES, charted here on "ES 12-26"): (Yahoo's ticker of that contract, the contract);
    None for any other key, or while the chart has not named its contract."""
    root = wl.future_root(key)
    if root is None or root not in (getattr(market, "instruments", None) or {}):
        return None
    name = (getattr(market, "contracts", None) or {}).get(root)
    t = contract_ticker(name) if (wl.contract_month(name) or ("",))[0] == root else None
    return (t, name) if t else None


def clock_of(key: str) -> str:
    """Whose clock a quote key's trading day runs on (ext.py's, for its chart): "fx" a currency pair (the 17:00 New
    York roll), "crypto" (00:00 UTC), else "stock": a stock's, ETF's or index's, from midnight New York. A future's
    day is CME's, its settlement's (settlement.py), not this."""
    if len(key) == 6 and key[:3] in CURRENCIES and key[3:] in CURRENCIES:
        return "fx"
    m = CRYPTO_RE.match(key)
    return "crypto" if m and m.group(1) in CRYPTO else "stock"


def market_day(key: str, ms: int) -> date:
    """The trading day a quote of `key` at `ms` counts in, on its clock (clock_of): a stock's pre-market, session and
    after-hours are one day, from midnight New York, as Yahoo's and Alpaca's quotes count it."""
    clock = clock_of(key)
    if clock == "crypto":
        return datetime.fromtimestamp(ms / 1000, timezone.utc).date()
    local = datetime.fromtimestamp(ms / 1000, NY)
    return (local + timedelta(hours=7)).date() if clock == "fx" else local.date()


def ticker_for(key: str, extra: dict | None = None, known=None) -> str | None:
    """Yahoo's ticker for a quote key: config/yahoo.json's (a future's as "FDAX1!", or by its root, as it was named
    before), else the symbol database's (known: its yahoo_for), else yahoo_symbol()'s."""
    root = wl.future_root(key)
    for k in (key, root) if root else (key,):
        if extra and k in extra:
            return extra[k] or None
    return (known(key) if known else None) or yahoo_symbol(key)


def is_future(meta: dict) -> bool:
    """Whether a Yahoo answer is a future's (its meta's instrumentType): its days are CME's trade dates."""
    return str((meta or {}).get("instrumentType") or "").upper() == "FUTURE"


def zone_of(meta: dict):
    """The exchange's time zone of a Yahoo answer (meta.exchangeTimezoneName; else its UTC offset today)."""
    try:
        return ZoneInfo((meta or {}).get("exchangeTimezoneName") or "America/New_York")
    except (KeyError, ValueError):
        return timezone(timedelta(seconds=int((meta or {}).get("gmtoffset") or 0)))


def trade_date(ts: float) -> date:
    """CME's trade date of a moment (s): the session that opened at 17:00 CT the evening before (Sunday's for
    Monday)."""
    return (datetime.fromtimestamp(ts, CT) + timedelta(hours=24 - OPEN_HOUR)).date()


def daily_date(ts: float, tz, future: bool) -> date:
    """The day a row of Yahoo's daily bars is: its date in the exchange's zone (Yahoo stamps a final daily bar at that
    day's midnight there, a stock's at its open). A future's session under way is a row of its own, stamped with the
    time of its last trade: from CME's 17:00 CT open that time still has the day before's date in New York (read at
    21:02 CT on Nov 24, 2026, CL=F's answer ended with a row "2026-11-24 22:02" after Nov 24's own), so a future's row
    stamped from 17:00 CT on is the next trade date's (its midnight rows, 23:00 CT the evening before, are their own
    day's that way too). The evening's prices are never the day's close, high or low."""
    if future and datetime.fromtimestamp(ts, CT).hour >= OPEN_HOUR:
        return trade_date(ts)
    return datetime.fromtimestamp(ts, tz).date()


def _closes(resp: dict) -> tuple[list, list]:
    """A response's daily bar times (s) and closes."""
    ts = resp.get("timestamp") or []
    q = ((resp.get("indicators") or {}).get("quote") or [{}])[0] or {}
    return (ts if isinstance(ts, list) else []), (q.get("close") or [] if isinstance(q, dict) else [])


def _last_before(ts: list, closes: list, off, at, meta: dict | None = None) -> float | None:
    """The last daily close before the exchange's calendar day of `at` (s), its days by its UTC offset `off` (s). A
    future's (meta): before the CME trade date of `at`, each row dated as daily_date dates it, so after the 17:00 CT
    open the day just closed is the previous close, and the evening's own row is not."""
    if not isinstance(at, (int, float)) or not ts or not closes:
        return None
    if is_future(meta):
        tz, today = zone_of(meta), trade_date(at)
        day = lambda t: daily_date(t, tz, True)   # noqa: E731
        before = lambda t: day(t) < today   # noqa: E731
    else:
        day = lambda t: (int(t) + int(off or 0)) // 86_400   # noqa: E731  (the exchange's calendar day)
        before = lambda t: day(t) < day(at)   # noqa: E731
    got = [c for t, c in zip(ts, closes) if isinstance(t, (int, float)) and isinstance(c, (int, float))
           and not isinstance(c, bool) and c == c and before(t)]
    return float(got[-1]) if got else None


def close_before(resp: dict, ms: int) -> float | None:
    """A spark or chart response's previous close for a quote at `ms`: its last daily close before that quote's
    trading day (the exchange's calendar day; a future's CME trade date), whatever the day of Yahoo's own latest
    price. None without one."""
    meta = (resp or {}).get("meta") or {}
    return _last_before(*_closes(resp or {}), meta.get("gmtoffset"), ms / 1000, meta)


def quote_of(meta: dict, ts: list | None = None, closes: list | None = None) -> tuple[float, float | None, float | None, int | None] | None:
    """(last, previous close, day volume, quote time ms) from a chart response's meta, or None. The previous close is
    the last daily close before the trading day of the latest price (the meta's own previous close can be two days
    old: Yahoo counts it from the start of the range asked for); the meta's, when there are no daily bars."""
    last = meta.get("regularMarketPrice")
    if not isinstance(last, (int, float)) or last != last:
        return None
    prev = _last_before(ts, closes, meta.get("gmtoffset"), meta.get("regularMarketTime"), meta)
    if not isinstance(prev, (int, float)):
        prev = meta.get("previousClose")
    if not isinstance(prev, (int, float)):
        prev = meta.get("chartPreviousClose")
    vol = meta.get("regularMarketVolume")
    at = meta.get("regularMarketTime")
    return (float(last), float(prev) if isinstance(prev, (int, float)) else None,
            float(vol) if isinstance(vol, (int, float)) else None, int(at * 1000) if isinstance(at, (int, float)) else None)


def parse_spark(doc: dict) -> dict[str, tuple]:
    out = {}
    for r in ((doc or {}).get("spark") or {}).get("result") or []:
        for resp in r.get("response") or []:
            q = quote_of(resp.get("meta") or {}, *_closes(resp))
            if q:
                out[r.get("symbol") or (resp.get("meta") or {}).get("symbol")] = q
    return out


def parse_chart(doc: dict) -> tuple | None:
    res = ((doc or {}).get("chart") or {}).get("result") or []
    return quote_of(res[0].get("meta") or {}, *_closes(res[0])) if res else None


def responses(doc: dict) -> dict[str, dict]:
    """Yahoo ticker -> its response (meta, bar times, closes), from a spark or a chart answer."""
    if isinstance((doc or {}).get("spark"), dict):
        return {r.get("symbol") or ((r.get("response") or [{}])[0] or {}).get("meta", {}).get("symbol"):
                (r.get("response") or [{}])[0] or {} for r in doc["spark"].get("result") or [] if isinstance(r, dict)}
    res = ((doc or {}).get("chart") or {}).get("result") or []
    return {(res[0].get("meta") or {}).get("symbol"): res[0]} if res and isinstance(res[0], dict) else {}


def regular_closes(resp: dict) -> dict[date, float]:
    """A US stock's regular closes by New York date from a response of daily bars: each bar's close (stamped at its
    09:30 ET open), and the meta's regularMarketPrice for its regularMarketTime's day: once that session is over, its
    close (exthours.source_closes keeps only those), the closing auction's print once Yahoo has it."""
    out: dict[date, float] = {}
    for t, c in zip(*_closes(resp or {})):
        if isinstance(t, (int, float)) and isinstance(c, (int, float)) and not isinstance(c, bool) and c == c:
            out[datetime.fromtimestamp(t, NY).date()] = float(c)
    m = (resp or {}).get("meta") or {}
    p, at = m.get("regularMarketPrice"), m.get("regularMarketTime")
    if isinstance(p, (int, float)) and isinstance(at, (int, float)) and p == p:
        out[datetime.fromtimestamp(at, NY).date()] = float(p)
    return out


def last_trade(resp: dict) -> tuple[float, int] | None:
    """(price, time ms) of the latest point of an intraday response with the pre- and post-market: the last trade."""
    for t, c in reversed(list(zip(*_closes(resp or {})))):
        if isinstance(t, (int, float)) and isinstance(c, (int, float)) and not isinstance(c, bool) and c == c and c > 0:
            return float(c), int(t * 1000)
    return None


def extended_hours(resp: dict) -> bool:
    """Whether Yahoo has pre- and post-market trades for the ticker (its meta says so)."""
    m = (resp or {}).get("meta") or {}
    return bool(m.get("hasPrePostMarketData")) and isinstance(m.get("currentTradingPeriod"), dict)


class YahooQuotes:
    name = "yahoo"

    def __init__(self, settings, transport=None):
        self.poll_s = max(5, int(getattr(settings, "yahoo_poll_s", 15)))
        self.extra = self._load_extra(getattr(settings, "config_dir", None))
        self.transport = transport   # tests
        self.stats = {"ok": 0, "errors": 0, "symbols": 0, "mode": "spark", "last_msg_ms": None, "last_error": ""}
        self.unknown: dict[str, float] = {}   # Yahoo ticker -> when to ask again (it had no price for it)
        self.named: dict[str, str] = {}       # Yahoo ticker of one contract (chart_ticker) -> that contract
        self.host = 0
        self.missed = ""   # the last round's spark batches that failed while others came, for Connections
        self.throttled = False   # the last round met a 429 after a batch came: the next waits longer, as after a failure
        self.resume = 0          # where the next round's spark batches start: the batch the last 429 stopped at
        self.ext_at: dict[str, int] = {}     # Yahoo ticker -> when its extended-hours trades were last read (ms)
        self.ext_last: dict[str, tuple[float, int]] = {}   # ...and its last trade then (price, ms)
        self.stats["ext_errors"] = 0

    @staticmethod
    def _load_extra(config_dir) -> dict:
        if not config_dir:
            return {}
        path = config_dir / "yahoo.json"
        try:
            raw = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except ValueError:
            log.warning("config/yahoo.json is not valid JSON; ignored")
            return {}
        return {k.upper(): v for k, v in (raw.get("symbols") or {}).items() if isinstance(v, (str, type(None)))}

    def watch_changed(self, market):
        self.unknown.clear()

    def wanted(self, market) -> dict[str, list[str]]:
        """Yahoo ticker -> the quote keys it serves, for keys no better source is quoting now. A chart future's is the
        contract it is charted on (chart_ticker: ESZ26.CME, not ES=F), unless config/yahoo.json names one for it."""
        out: dict[str, list[str]] = {}
        self.named = {}
        known = getattr(getattr(market, "symbols", None), "yahoo_for", lambda k: None)   # the symbol database's tickers
        for key in sorted(market.watch_keys):
            root = wl.future_root(key)
            mine = root and any(k in self.extra for k in (key, root))
            one = None if mine else chart_ticker(market, key)
            y = one[0] if one else ticker_for(key, self.extra, known)
            if y and self.unknown.get(y, 0) <= time.monotonic() and market.quote_wanted(key, "yahoo"):
                out.setdefault(y, []).append(key)
                if one:
                    self.named[y] = one[1]
        return out

    async def _get(self, http, path: str, params: dict) -> dict:
        for attempt in range(2):
            host = HOSTS[self.host]
            r = await http.get(host + path, params=params)
            if r.status_code == 429 or r.status_code >= 500:
                self.host = 1 - self.host
                if attempt:
                    r.raise_for_status()
                continue
            r.raise_for_status()
            return r.json()
        return {}

    async def poll(self, http, market) -> int:
        """One round; returns how many quotes it delivered."""
        want = self.wanted(market)
        self.stats["symbols"] = sum(len(v) for v in want.values())
        tickers, got, answered, failed, raw = list(want), {}, set(), None, {}
        self.throttled = False
        if self.stats["mode"] == "spark":
            at = self.resume % len(tickers) if tickers else 0   # so a throttled round's tail is asked first next
            tickers = tickers[at:] + tickers[:at]
            for i in range(0, len(tickers), BATCH):
                part = tickers[i:i + BATCH]
                try:
                    doc = await self._get(http, "/v7/finance/spark", {"symbols": ",".join(part), "range": "5d", "interval": "1d"})
                    got.update(parse_spark(doc))
                    raw.update(responses(doc))
                    answered.update(part)
                except (httpx.HTTPError, ValueError) as e:
                    status = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None
                    if status in (401, 403, 404):
                        log.info("Yahoo spark refused (%s): asking one symbol at a time", status)
                        self.stats["mode"] = "chart"
                        break
                    failed = failed or e   # one slow, failing or garbled batch: the others still count
                    if status == 429:      # throttled: the rest waits for the next round, which starts with it
                        self.throttled, self.resume = True, at + i
                        break
        if self.stats["mode"] == "chart":
            sem = asyncio.Semaphore(4)

            async def one(t):
                async with sem:
                    try:
                        doc = await self._get(http, f"/v8/finance/chart/{t}", {"range": "5d", "interval": "1d"})
                        q = parse_chart(doc)
                        raw.update({t: r for r in responses(doc).values()})
                    except httpx.HTTPStatusError as e:
                        if e.response.status_code == 404:
                            self.unknown[t] = time.monotonic() + UNKNOWN_RETRY_S
                        return
                    except (httpx.HTTPError, ValueError):   # one slow or garbled answer: the others still count
                        return
                    if q:
                        got[t] = q
            await asyncio.gather(*(one(t) for t in tickers))
        ext = await self._extended(http, market, want, raw)
        n = 0
        for t, keys in want.items():
            q = got.get(t)
            if q is None:
                if self.stats["mode"] == "spark" and t in answered:
                    self.unknown[t] = time.monotonic() + UNKNOWN_RETRY_S   # spark answers every symbol it knows
                continue
            x = ext.get(t)
            for key in keys:
                stock = t in raw and exthours.is_us_stock(key, market)
                if stock:
                    exthours.of(market).source_closes(key, regular_closes(raw[t]))
                if stock and x and x[1] > (q[3] or 0):   # an extended-hours trade after the regular price: the last
                    prev = close_before(raw[t], x[1])
                    if prev is None and q[3] and market_day(key, q[3]) == market_day(key, x[1]):
                        prev = q[1]
                    market.on_quote(key, x[0], prev, q[2], source="yahoo", at=x[1])
                else:   # one contract's (a chart future's) names it
                    market.on_quote(key, q[0], q[1], q[2], source="yahoo", at=q[3],
                                    **({"contract": self.named[t]} if t in self.named else {}))
                if stock:
                    exthours.after(market, key, "yahoo")
                n += 1
        if failed is not None and self.stats["mode"] == "spark":
            if not answered:
                raise failed   # nothing came: the round failed, and the next waits longer
            self.missed = f"{len(tickers) - len(answered)} of {len(tickers)} not read: {type(failed).__name__}: {failed}"[:200]
            log.warning("Yahoo quotes: %s", self.missed)
        else:
            self.missed = ""
        return n

    async def _extended(self, http, market, want: dict, raw: dict) -> dict[str, tuple[float, int]]:
        """Outside regular hours, each US stock's last trade, the pre- and post-market's too (Yahoo's quote has the
        regular session's price only): Yahoo ticker -> (price, time ms). From 03:00 CT to the open and from the close
        to 19:00 CT every round, else every EXT_IDLE_S (nothing trades then: the last answer stands). Optional: a
        failed request leaves the quotes regular-hours only, as before."""
        now = exthours.now_ms()
        kind, s = exthours.where(now)
        if kind == "regular":
            return {}
        busy = kind == "pre" or now < exthours._ct_ms(s, exthours.POST_END)
        tickers = [t for t, keys in want.items() if extended_hours(raw.get(t)) and any(exthours.is_us_stock(k, market) for k in keys)
                   and (busy or not now - EXT_IDLE_S * 1000 < self.ext_at.get(t, 0) <= now)]
        out: dict[str, tuple[float, int]] = {}
        try:
            if self.stats["mode"] == "spark":
                for i in range(0, len(tickers), BATCH):
                    part = tickers[i:i + BATCH]
                    got = responses(await self._get(http, "/v7/finance/spark", {"symbols": ",".join(part), **EXT_PARAMS}))
                    out.update({t: x for t in part if (x := last_trade(got.get(t)))})
            else:
                for t in tickers:
                    if x := last_trade(next(iter(responses(await self._get(http, f"/v8/finance/chart/{t}", EXT_PARAMS)).values()), None)):
                        out[t] = x
        except (httpx.HTTPError, ValueError) as e:   # what came stands; the rest is asked again next round
            self.stats["ext_errors"] += 1
            log.info("Yahoo extended-hours trades not read (%s)", type(e).__name__)
        for t, x in out.items():
            self.ext_at[t], self.ext_last[t] = now, x
        for t in [t for t in self.ext_last if t not in want]:
            del self.ext_last[t], self.ext_at[t]
        return {t: self.ext_last[t] for t in want if t in self.ext_last}

    async def run(self, market):
        delay = self.poll_s
        async with httpx.AsyncClient(headers={"User-Agent": UA, "Accept": "application/json"}, timeout=15,
                                     follow_redirects=True, transport=self.transport) as http:
            while True:
                try:
                    n = await self.poll(http, market)
                    self.stats["ok"] += 1
                    self.stats["last_msg_ms"] = int(time.time() * 1000)
                    self.stats["last_error"] = self.missed
                    if self.throttled:   # what came is delivered; the rest waits longer, so Yahoo's limit can reset
                        delay = min(300, delay * 2)
                        log.warning("Yahoo throttled the quotes; next try in %ds", delay)
                    else:
                        delay = self.poll_s if self.stats["mode"] == "spark" else max(60, self.poll_s)
                    log.debug("Yahoo: %d quotes", n)
                except Exception as e:   # network, HTTP, JSON: keep the last quotes, back off
                    self.stats["errors"] += 1
                    self.stats["last_error"] = f"{type(e).__name__}: {e}"[:200]
                    delay = min(300, delay * 2)
                    log.warning("Yahoo quotes failed (%s); next try in %ds", type(e).__name__, delay)
                await stopping.pause(delay)   # not after a stop the request swallowed (stopping.py)


# ---- the previous close a quote came without -------------------------------------------------------------------------
FILL_BATCH = BATCH      # symbols a request
FILL_GATHER_S = 1       # the quotes that come together (a feed's first ones) are asked together
FILL_EVERY_S = 5        # a request this often at most
FILL_RETRY_S = (30, 300)   # after a failed request its symbols are asked again this long after, doubling to the most


class CloseFill:
    """The previous close of a stock, ETF or index quoted without one: IBKR sends no close tick for some tickers (their
    ticker's close stays NaN), and while it quotes them no other source does (Market.quote_wanted). Market.on_quote
    sets such a quote against the close known for its trading day (an earlier quote's, any source's); when none is,
    it notes the symbol here (want) and goes on. This asks Yahoo's daily bars for those (the close before the quote's
    trading day, as Yahoo's own quotes have it: close_before), up to FILL_BATCH symbols a request and a request every
    FILL_EVERY_S at most, in the background; once per symbol per trading day, again only after a failed request. The
    answer is a reference only (Market.close_hint): the price, its source and its time stay the quote's."""

    def __init__(self, market):
        self.m = market
        self.queue: dict[str, tuple[date, int]] = {}   # quote key -> (the trading day its close is wanted for, a quote's time then)
        self.asked: dict[str, date] = {}               # quote key -> the trading day it was last asked for
        self.wake = asyncio.Event()
        self.host = 0
        self.mode = "spark"   # "chart" once spark is refused: one symbol a request, as YahooQuotes does then
        self.stats = {"asked": 0, "filled": 0, "errors": 0, "last_error": ""}

    def want(self, key: str, day: date, ms: int):
        """A quote of `key` at `ms` has no previous close for its trading day `day`: asked for, once that day."""
        if self.asked.get(key) == day or clock_of(key) != "stock":
            return
        self.queue[key] = (day, ms)
        self.wake.set()

    async def run(self):
        retry = FILL_RETRY_S[0]
        while True:
            await self.wake.wait()
            await stopping.pause(FILL_GATHER_S)
            self.wake.clear()
            try:
                await self.ask()
                wait, retry = FILL_EVERY_S, FILL_RETRY_S[0]
            except Exception as e:   # network, HTTP, JSON: its symbols wait for the next request, which waits longer
                self.stats["errors"] += 1
                self.stats["last_error"] = f"{type(e).__name__}: {e}"[:200]
                log.warning("Previous closes not read from Yahoo (%s); asked again in %ds", type(e).__name__, retry)
                wait, retry = retry, min(FILL_RETRY_S[1], retry * 2)
            if self.queue:
                self.wake.set()
            await stopping.pause(wait)

    async def ask(self) -> int:
        """One request, for up to FILL_BATCH of the symbols waiting; returns how many got their close. A symbol whose
        close a quote brought meanwhile, or no longer quoted (off the lists), is not asked; one Yahoo has none for is
        not asked again that day. A failed request puts its symbols back and raises."""
        part = dict(list(self.queue.items())[:FILL_BATCH])
        tickers: dict[str, list[str]] = {}
        for key, (day, _) in part.items():
            del self.queue[key]
            self.asked[key] = day   # done for the day, whatever the answer (one with no Yahoo ticker too)
            known = self.m.closes.get(key)
            if not (known and known[0] >= day) and key in self.m.quotes and (t := self.m.ext.yahoo_ticker(key)):
                tickers.setdefault(t, []).append(key)
        if not tickers:
            return 0
        self.stats["asked"] += sum(len(k) for k in tickers.values())
        try:
            got = await self._fetch(sorted(tickers))
        except Exception:
            for keys in tickers.values():
                for key in keys:
                    self.asked.pop(key, None)
                    self.queue.setdefault(key, part[key])
            raise
        n = 0
        for t, keys in tickers.items():
            for key in keys:
                day, ms = part[key]
                prev = close_before(got.get(t), ms)
                if prev is not None and self.m.close_hint(key, day, prev):
                    n += 1
        self.stats["filled"] += n
        return n

    async def _fetch(self, tickers: list[str]) -> dict[str, dict]:
        """Yahoo ticker -> its response (meta, daily bar times and closes) over the last five days."""
        http = self.m.http
        if http is None:
            raise ValueError("no network")
        params = {"range": "5d", "interval": "1d"}
        if self.mode == "spark":
            try:
                doc = await self._get(http, "/v7/finance/spark", {"symbols": ",".join(tickers), **params})
            except httpx.HTTPStatusError as e:
                if e.response.status_code not in (401, 403, 404):
                    raise
                log.info("Yahoo spark refused (%s): previous closes one symbol at a time", e.response.status_code)
                self.mode = "chart"
            else:
                return {r.get("symbol"): (r.get("response") or [{}])[0] or {}
                        for r in ((doc or {}).get("spark") or {}).get("result") or [] if isinstance(r, dict)}
        out = {}
        for t in tickers:
            try:
                doc = await self._get(http, f"/v8/finance/chart/{t}", params)
            except httpx.HTTPStatusError as e:
                if e.response.status_code == 404:   # Yahoo has no such ticker: the others still count
                    continue
                raise
            if res := ((doc or {}).get("chart") or {}).get("result") or []:
                out[t] = res[0] or {}
        return out

    async def _get(self, http, path: str, params: dict) -> dict:
        """As YahooQuotes._get: the other host after a 429 or a server error."""
        for attempt in range(2):
            r = await http.get(HOSTS[self.host] + path, params=params, timeout=15, follow_redirects=True,
                               headers={"User-Agent": UA, "Accept": "application/json"})
            if r.status_code == 429 or r.status_code >= 500:
                self.host = 1 - self.host
                if attempt:
                    r.raise_for_status()
                continue
            r.raise_for_status()
            return r.json()
        return {}
