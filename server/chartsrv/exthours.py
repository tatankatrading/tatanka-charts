"""Pre-market and after-hours moves of US stocks and ETFs, as TradingView shows them: a stock's main change is its
regular session's, and a trade outside regular hours is a move of its own, from the regular close.

The quote feeds that know a stock's extended-hours trades and its regular close (IBKR, Alpaca, Yahoo: SOURCES) call
after() once Market.on_quote has taken their quote; it sets that quote's fields again, in market.quotes, before the
quote goes out:

- During the regular session (08:30 to the close, Central Time) the quote is as before: `chg` and `pct` from the
  previous close to the last price, and no extended fields.
- Outside it, with the regular close known: `reg_close` the last regular session's close ("At close"), `reg_prev` the
  close before it, `chg` and `pct` the regular session's change between those two (TradingView's: in the pre-market,
  the day before's change); and when the last trade came after that close, `ext` its price, `ext_chg` and `ext_pct` its
  move from the close, `ext_t` its time and `ext_k` "post" (after the close, overnight, a weekend or a holiday) or "pre"
  (from 03:00 CT of the next trading day). `last` stays the latest trade, extended ones too: price alerts, the chart's
  last bar and formulas follow it as before.
- Outside it, with the close not known yet (seconds, normally): the quote as before.

The day is NYSE's, from the app's calendar (config/holidays.json, CME Globex's US holidays, sessions.holidays()): a day
CME halts or closes for a US holiday NYSE is closed; a CME early close (the day before Independence Day, the day after
Thanksgiving, Christmas Eve) is an NYSE half day, its close 12:00 CT. Regular hours 08:30-15:00 CT; the pre-market
from 03:00 CT; after hours to 19:00 CT, and overnight counts as after hours until the next pre-market.

Each source tells the regular close its own way (docs/FEEDS.md): Yahoo's chart meta (regularMarketPrice once the day's
session is over) and daily bars, Alpaca's snapshot daily bars, IBKR's daily bars with regular hours only; IBKR and
Alpaca also from their live stream, the last trade at or before the close (note_trade). A source's own close outranks
the stream's, which outranks a quote's previous close (the close of the session before its trading day)."""
import itertools
import logging
import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import sessions, watchlists as wl

log = logging.getLogger(__name__)
CT = ZoneInfo("America/Chicago")
NY = ZoneInfo("America/New_York")
PRE, OPEN, CLOSE, HALF, POST_END = "03:00", "08:30", "15:00", "12:00", "19:00"   # Central Time
SOURCES = ("ibkr", "alpaca", "yahoo")   # the feeds that call after(); any other source's quote is left as it comes
RANK_PREV, RANK_STREAM, RANK_SOURCE = 1, 2, 3
KEEP_DAYS = 12        # closes older than this are dropped
ASK_AGAIN_S = 600     # a source's daily closes asked once a session; again this long after the close, so that a close
                      # asked for right at it (before the closing auction's print is in) is asked for once more
RETRY_S = 300         # ...and this long after a request that failed
AUCTION_S = 600       # a trade at the close's price this soon after it is the closing auction's print, not an
                      # extended-hours trade (Yahoo's time of a close can be minutes after it: DELL's 15:04:51 CT)
FIELDS = ("reg_close", "reg_prev", "ext", "ext_chg", "ext_pct", "ext_t", "ext_k")
STOCK_RE = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")
STOCK_TYPES = (None, "stock", "etf", "fund")


_epochs = itertools.count(1)


def new_epoch() -> int:
    """A stream's id (one connection, one run of polls), for note_trade."""
    return next(_epochs)


def now_ms() -> int:
    from . import market   # its clock (tests set it); imported here: market imports the feeds, which import this
    return market.now_ms()


# ---- NYSE's day, from the app's calendar -----------------------------------------------------------------------------

def _ct_ms(d: date, hhmm: str) -> int:
    h, m = map(int, hhmm.split(":"))
    return int(datetime(d.year, d.month, d.day, h, m, tzinfo=CT).timestamp() * 1000)


def trading_day(d: date) -> bool:
    """Monday to Friday, not a US holiday: one the app's calendar has CME halt or close for."""
    if d.weekday() >= 5:
        return False
    h = sessions.holidays().get(d)
    return not (h and ("halt" in h or "closed" in h))


def close_time(d: date) -> str | None:
    """NYSE's close that day, CT: "15:00", "12:00" on a half day (a CME early close), None when it is closed."""
    if not trading_day(d):
        return None
    return HALF if "close" in (sessions.holidays().get(d) or {}) else CLOSE


def hours(d: date) -> tuple[int, int] | None:
    """(open, close) of that day's regular session in epoch ms, or None when NYSE is closed."""
    c = close_time(d)
    return (_ct_ms(d, OPEN), _ct_ms(d, c)) if c else None


def previous_day(d: date) -> date:
    d -= timedelta(days=1)
    while not trading_day(d):
        d -= timedelta(days=1)
    return d


def next_day(d: date) -> date:
    d += timedelta(days=1)
    while not trading_day(d):
        d += timedelta(days=1)
    return d


def ny_day(ms: int) -> date:
    return datetime.fromtimestamp(ms / 1000, NY).date()


def where(ms: int) -> tuple[str, date]:
    """("regular" | "pre" | "post", S) at ms: S is the last regular session that has opened. "pre": ms is in the next
    trading day's pre-market (from 03:00 CT); "post": after S's close (after hours, overnight, a weekend, a holiday)."""
    d = datetime.fromtimestamp(ms / 1000, CT).date()
    h = hours(d)
    if h is None:
        return "post", previous_day(d)
    if ms >= h[1]:
        return "post", d
    if ms >= h[0]:
        return "regular", d
    return ("pre" if ms >= _ct_ms(d, PRE) else "post"), previous_day(d)


def ext_kind(t: int | None, s: date) -> str | None:
    """A trade at t after session s's close: "post", or "pre" from 03:00 CT of the next trading day; None at or before
    the close (a regular-hours trade)."""
    h = hours(s)
    if t is None or h is None or t <= h[1]:
        return None
    return "pre" if t >= _ct_ms(next_day(s), PRE) else "post"


def is_us_stock(key: str, market=None) -> bool:
    """A US stock or ETF quote key (AAPL, BRK.B): not a future (ZS1!), an index or a name Yahoo spells otherwise (SPX,
    VIX, DXY), a currency pair or crypto; nor one the symbol database knows as something else."""
    from .feeds.yahoo import yahoo_symbol   # (feeds.yahoo imports this module)
    if not STOCK_RE.match(key or "") or wl.future_root(key) or yahoo_symbol(key) != key.replace(".", "-"):
        return False
    type_of = getattr(getattr(market, "symbols", None), "type_of", None)
    return (type_of(key) if type_of else None) in STOCK_TYPES


# ---- the closes known and the quote's fields -------------------------------------------------------------------------

class ExtHours:
    def __init__(self, market):
        self.m = market
        self.closes: dict[str, dict[date, tuple[float, int, int]]] = {}   # key -> session day -> (close, rank, when)
        self.trade: dict[str, int] = {}          # key -> the time of its shown price's trade
        self.stream: dict[tuple, tuple] = {}     # (source, key) -> (day, price, trade ms, epoch): last regular trade
        self.asked: dict[tuple, tuple] = {}      # (source, key) -> (session, when asked, failed): source closes asked
        self.stats = {"closes": 0, "stream": 0}

    def note_close(self, key: str, day: date, price, rank: int, now: int | None = None) -> bool:
        """`price` as `key`'s regular close on `day`: kept unless a higher-ranked one is known (one alike: the newer
        stands, so a close read again after the closing auction's print replaces the one read before it)."""
        if not isinstance(price, (int, float)) or isinstance(price, bool) or price != price or price <= 0 \
                or not trading_day(day):
            return False
        now = now_ms() if now is None else now
        got = self.closes.setdefault(key, {})
        old = got.get(day)
        if old and old[1] > rank:
            return False
        got[day] = (float(price), rank, now)
        if len(got) > KEEP_DAYS:
            for d in sorted(got)[:-KEEP_DAYS]:
                del got[d]
        if rank == RANK_SOURCE and (not old or old[0] != float(price)):
            self.stats["closes"] += 1
        return True

    def source_closes(self, key: str, closes: dict, now: int | None = None) -> int:
        """A source's own closes {session day: close}: only of sessions over by now (a session in progress has a last
        price, not a close)."""
        now = now_ms() if now is None else now
        n = 0
        for day, price in (closes or {}).items():
            h = hours(day) if isinstance(day, date) else None
            if h and now >= h[1] and self.note_close(key, day, price, RANK_SOURCE, now):
                n += 1
        return n

    def close(self, key: str, day: date) -> float | None:
        got = self.closes.get(key, {}).get(day)
        return got[0] if got else None

    def note_trade(self, key: str, source: str, price, t: int | None, epoch, now: int | None = None):
        """A live stream's latest trade (IBKR's ticks, Alpaca's polled snapshots), `epoch` one connection's: the last
        regular-hours trade it saw is the session's close once the session is over, if the same connection was up
        then (a reconnect after the close whose latest trade is an extended one has none: the source's daily bars
        give it instead)."""
        if t is None or not isinstance(price, (int, float)) or price != price:
            return
        now = now_ms() if now is None else now
        day = datetime.fromtimestamp(t / 1000, CT).date()
        h = hours(day)
        s = self.stream.get((source, key))
        if h and h[0] <= t <= h[1] and (not s or s[3] != epoch or (s[0], s[2]) <= (day, t)):
            s = self.stream[(source, key)] = (day, float(price), t, epoch)
        if s and s[3] == epoch and now >= hours(s[0])[1]:
            if self.note_close(key, s[0], s[1], RANK_STREAM, now) and self.closes[key][s[0]][1] == RANK_STREAM:
                self.stats["stream"] += 1

    def due(self, key: str, source: str, now: int | None = None) -> bool:
        """Whether `source` should be asked for `key`'s daily closes now (IBKR's daily bars): outside regular hours,
        once per session unless its close and the one before are known from a source already, and once more
        ASK_AGAIN_S after the close when asked (or known) before then: an answer right at the close may predate the
        closing auction's print. After a failed request, again RETRY_S later. Marks it asked."""
        now = now_ms() if now is None else now
        kind, s = where(now)
        if kind == "regular":
            return False
        got = self.closes.get(key, {})
        have = all(got.get(d, (0, 0))[1] == RANK_SOURCE for d in (s, previous_day(s)))
        late = hours(s)[1] + ASK_AGAIN_S * 1000
        a = self.asked.get((source, key))
        self.asked[(source, key)] = (s, now, False)
        if not a or a[0] != s:
            return not have
        if a[2]:
            if now - a[1] < RETRY_S * 1000:
                self.asked[(source, key)] = a
                return False
            return True
        if a[1] < late <= now:
            return True
        self.asked[(source, key)] = a
        return False

    def failed(self, key: str, source: str, now: int | None = None):
        a = self.asked.get((source, key))
        if a:
            self.asked[(source, key)] = (a[0], now_ms() if now is None else now, True)

    def after(self, key: str, source: str, trade_ms: int | None = None, epoch=None):
        """Market.on_quote has had `source`'s quote of `key`: if it is the one shown, its fields are set (apply).
        trade_ms: when its price traded (default: the quote's time); epoch: the stream's connection, for note_trade."""
        quotes = getattr(self.m, "quotes", None)
        q = quotes.get(key) if isinstance(quotes, dict) else None
        if not q or q.get("src") != source or source not in SOURCES or not is_us_stock(key, self.m):
            return
        now = now_ms()
        t = trade_ms or q.get("ts") or now
        self.trade[key] = t
        if q.get("prev") is not None and q.get("ts"):   # the close of the session before the quote's trading day
            self.note_close(key, previous_day(ny_day(q["ts"])), q["prev"], RANK_PREV, now)
        if epoch is not None:
            self.note_trade(key, source, q.get("last"), t, epoch, now)
        self.apply(key, now)

    def apply(self, key: str, now: int | None = None):
        """market.quotes[key] with its regular-session change and its extended fields as of now (module doc)."""
        q = self.m.quotes.get(key)
        if not q or q.get("src") not in SOURCES:
            return
        now = now_ms() if now is None else now
        kind, s = where(now)
        new = {k: v for k, v in q.items() if k not in FIELDS}
        last, prev = q.get("last"), q.get("prev")
        raw = last - prev if last is not None and prev is not None else None
        new.update(chg=raw, pct=raw / abs(prev) * 100 if raw is not None and prev else None)   # on_quote's
        c = self.close(key, s) if kind != "regular" else None
        if c is not None:
            p = self.close(key, previous_day(s))
            new["reg_close"] = c
            if p is not None:   # else (the close before it not known yet, seconds normally) on_quote's change
                new.update(reg_prev=p, chg=c - p, pct=(c - p) / abs(p) * 100)
            t = self.trade.get(key)
            k = ext_kind(t, s)
            if k and last == c and t - hours(s)[1] <= AUCTION_S * 1000:
                k = None   # the close itself
            if k and last is not None:
                new.update(ext=last, ext_chg=last - c, ext_pct=(last - c) / abs(c) * 100, ext_t=self.trade[key], ext_k=k)
        if new != q:
            self.m.quotes[key] = new
            self.m.quotes_dirty.add(key)

    def refresh(self, key: str):
        """The quote shown again with closes that came since (a source's daily bars, asked in the background)."""
        if isinstance(getattr(self.m, "quotes", None), dict) and is_us_stock(key, self.m):
            self.apply(key)


def wants_closes(market, key: str, source: str) -> bool:
    """Whether a feed should ask its daily closes of `key` now (ExtHours.due), the quote shown being its own."""
    quotes = getattr(market, "quotes", None)
    q = quotes.get(key) if isinstance(quotes, dict) else None
    if not q or q.get("src") != source or not is_us_stock(key, market):
        return False
    return of(market).due(key, source)


def of(market) -> ExtHours:
    """The market's ExtHours, made at its first use."""
    x = getattr(market, "ext_hours", None)
    if x is None:
        x = ExtHours(market)
        try:
            market.ext_hours = x
        except AttributeError:   # a stand-in market that takes no attributes: one for this call
            pass
    return x


def after(market, key: str, source: str, trade_ms: int | None = None, epoch=None):
    """For a feed, right after its market.on_quote(key, ...): ExtHours.after."""
    try:
        of(market).after(key, source, trade_ms, epoch)
    except Exception:   # noqa: BLE001  never a feed's trouble: its quote is out as it came
        log.exception("extended hours not worked out for %s", key)
