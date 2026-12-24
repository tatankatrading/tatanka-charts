"""The feed light: whether trades are arriving, for the dot at the top right and the strip on the chart (web/feedlight.js).

Once a second each chart future is judged from what the server already holds: its last trade (Market.last_tick: a new one
since the look before was heard just now, so nothing is done per trade), the feed that supplies it (connected, its last
line, NinjaTrader's Q lines) and CME's hours. The pages that asked get the answer when it changes and every BEAT_S anyway:
that is the page's sign that its own connection is alive. Red is a feed known to be gone; amber is silence longer than the
market's own at this hour, learned from the stored trades (limits); a quiet market is said to be one, not a fault."""
import asyncio
import json
import logging
import math
import sqlite3
import time
from dataclasses import dataclass, field

from . import connections as conns
from . import sessions
from .store import connect

log = logging.getLogger(__name__)

LOOK_S = 1.0             # between looks
BEAT_S = 3.0             # the pages hear at least this often
SLOT_MS = 1_800_000      # the usual silences are kept by the half hour from the 17:00 CT open
SLOTS = 46               # 17:00 to 16:00
KEEP, NEED = 20, 5       # sessions they are learned from; a half hour known of fewer than NEED: the starting limits
LONG_MS = 120_000        # a stored silence longer than this is asked about: the market's, or ours (nothing stored here)
SHARE, TIMES = 0.9, 2.0  # a limit: TIMES the silence that this share of the sessions' longest stayed within...
FLOOR_S = {"rth": 15, "other": 70}   # ...never under these (regular hours; the rest: over QUOTED_AFTER_S, so a quiet
                         # market NinjaTrader still quotes is known for one by the time it is said)...
CAP_S = 900              # ...or over this
START_S = {"rth": 30, "other": 180, "quiet": None}   # nothing learned yet: regular hours, the rest, a market marked quiet
USUAL_S = 70             # a market with no limit: no trade for longer than this is said (grey: never a fault)
HOLIDAY_TIMES = 4        # on a holiday's short session every limit is this many times longer
USUAL_SHARE = 0.2        # a half hour with a trade in fewer of the sessions than this: usually nothing trades then
DOWN_S = 5               # a feed's connection gone this long is gone (the add-on compiled again is back sooner)
DEAF_S = 12              # NinjaTrader's add-on beats every 5 s: no line for this long is a dead connection
DRY_S, DRY_NEW_S = 10, 60   # NinjaTrader connected, no trade and no quote of anything for this long: it sends no prices
                         # (the second while no quote has come on this connection yet: it may send none)
CUT_S = 55               # quotes that ended sooner than this after the last trade were cut off: silence alone ends them
                         # only 60 s after the last market data
CONNECT_S = 20           # ...counted from this long after the add-on connected (it asks for history first)
QUOTE_S = 5              # NinjaTrader sends a symbol's Q line every second while its market data comes
QUOTED_AFTER_S = 65      # ...and for 60 s more, so only a silence longer than that proves anything
PEER_S = 10              # another market of the feed heard this lately: the feed works
BEHIND_MS = 10_000       # trades stamped this much before they came (ninjatrader.LIVE_WINDOW_MS)
WAKE_S = 5               # looks further apart than this: the PC slept, or the server was busy
GRACE_S = 20             # nothing is said this long after a start, a wake or the add-on's return
LEARN_AFTER_S = 2100     # the stored trades are read from 35 minutes after the close: the first half hour after it is the
LEARN_BUDGET_S = 600     # day's review, when the charts work hardest; at most this long a break, and
LEARN_SHARE = 1 / 3      # reading this share of the time
BAD_S, POLLED_S = 10, 360   # a quote feed is said to fail after this long without its connection (it opens a new one for every
                         # change of its symbols), and one that polls this long after its last answer (every 300 s at the most)
PIECE = 16_000           # a message longer than this goes to the pages in pieces of so many characters (pieces)
SETTING, KNOWN = "feedlight", "feedlight_usual"
CHOICES = (1, 2, 4)      # "Amber after": the usual silence's limit, twice, four times as long
CODES = ("off", "closed", "start", "gone", "nodata", "back", "ok", "behind", "usual", "quiet", "silent", "stopped")


def now_ms() -> int:
    return int(time.time() * 1000)


# ---- the usual silences ---------------------------------------------------------------------------------------------

SQL = """SELECT ts/1800000, MIN(ts), MAX(ts), MAX(gap) FROM
         (SELECT ts, ts - LAG(ts) OVER (ORDER BY ts) AS gap FROM ticks WHERE symbol=? AND ts>=? AND ts<?)
         GROUP BY 1, CASE WHEN gap > 120000 THEN ts END ORDER BY 2"""   # (a silence over LONG_MS is a row of its own)


def ours(db: sqlite3.Connection, sym: str, others: list[str], a: int, b: int) -> bool:
    """Is this silence (over LONG_MS) ours and not the market's: the 1-minute bars have volume in a whole minute of it (a
    gap filled as bars), or two minutes of it have no trade of any other future either (the PC off, the feed gone)."""
    if db.execute("SELECT 1 FROM bars_1m WHERE symbol=? AND t>=? AND t<=? AND v>0 LIMIT 1", (sym, a, b - 60_000)).fetchone():
        return True
    return bool(others) and any(not any(traded(db, o, t, t + LONG_MS) for o in others) for t in range(a, b - LONG_MS + 1, LONG_MS // 2))


def traded(db: sqlite3.Connection, sym: str, a: int, b: int) -> bool:
    return db.execute("SELECT 1 FROM ticks WHERE symbol=? AND ts>=? AND ts<? LIMIT 1", (sym, a, b)).fetchone() is not None


def silences(db: sqlite3.Connection, sym: str, open_ms: int, others=()) -> list[int | None] | None:
    """The longest silence (ms) touching each half hour of the session that opened at open_ms; -1: no trade at all in it;
    None: not known, part of it is not stored here (ours). None for all of it with no trade in the session. From the
    index alone (symbol, ts). others: the other chart futures."""
    end = open_ms + SLOTS * SLOT_MS
    rows = db.execute(SQL, (sym, open_ms, end)).fetchall()
    if not rows:
        return None
    slot = lambda t: min(SLOTS - 1, (t - open_ms) // SLOT_MS)
    out, quiet = [-1] * SLOTS, [(open_ms, rows[0][1])]   # quiet: the silences to look at one by one, from and to
    last = {}                                            # half hour -> its last trade
    for _, first, final, gap in rows:
        i = slot(first)
        if gap is not None and gap > LONG_MS:
            quiet.append((first - gap, first))
        out[i] = max(out[i], gap if gap is not None and gap <= LONG_MS else 0)
        last[i] = max(last.get(i, 0), final)
    firsts = {}
    for _, first, *_ in rows:
        firsts.setdefault(slot(first), first)
    used = sorted(last)
    quiet += [(last[i], firsts[k]) for i, k in zip(used, used[1:]) if firsts[k] - last[i] <= LONG_MS]   # over a boundary
    quiet.append((last[used[-1]], end))
    others = [o for o in others if traded(db, o, open_ms, end)]
    holes = []
    for a, b in quiet:
        if b - a > LONG_MS and ours(db, sym, others, a, b):
            holes.append((a, b))
            continue
        for i in {slot(a), slot(b)}:
            if out[i] >= 0:
                out[i] = max(out[i], b - a)
    for a, b in holes:
        for i in range(slot(a), slot(b) + 1):
            out[i] = None
    return out


def usual_ms(days: list[list], slot: int, rth: bool, start: int | None = None) -> int | None:
    """The learned limit (ms) of a half hour, before the user's choice: TIMES the SHARE-th of the sessions' longest
    silences in it, the longest always left out (a bad moment of our own), FLOOR_S to CAP_S. None: usually no trade then.
    A half hour without one counts as 30 minutes, one not known (None) not at all; known of fewer than NEED: start."""
    known = [d[slot] for d in days if d[slot] is not None]
    n = len(known)
    if n < NEED:
        return start
    if sum(x >= 0 for x in known) < USUAL_SHARE * n:
        return None
    v = sorted(x if x >= 0 else SLOT_MS for x in known)
    q = v[max(0, min(math.ceil(SHARE * n) - 1, n - 2))]
    return int(min(max(TIMES * q, FLOOR_S["rth" if rth else "other"] * 1000), CAP_S * 1000))


def slot_of(now: int) -> int:
    return min(SLOTS - 1, (now - sessions.session_start(now)) // SLOT_MS)


def in_rth(now: int, rth) -> bool:
    if not rth:
        return False
    hm = sessions.to_ct(now).strftime("%H:%M")
    return rth[0] <= hm < rth[1]


# ---- one symbol's state -----------------------------------------------------------------------------------------------

@dataclass
class Facts:
    """What is known of one symbol at a look (ms, the server's clock; None: not known)."""
    now: int
    feed: str | None = "ninjatrader"   # who supplies it; None: nobody
    open: bool = True
    opened: int = 0                    # this session's open
    fresh: bool = False                # within GRACE_S of a start, a wake or its feed's return
    up: int = 0                        # when its feed's connection came up, this time
    fault: bool = False                # it was said to have stopped (gone, nodata, stopped), and no trade came in time since
    down: int | None = None            # since when its feed's connection is gone; None: it is up
    flow: int | None = None            # NinjaTrader only: the last trade or quote of anything; none on this connection yet: CONNECT_S after it came
    quotes: bool = True                # ...a quote has come on this connection
    cut: bool = False                  # ...and they ended within CUT_S of its last trade of anything
    last: int | None = None            # its last trade's own time
    heard: int | None = None           # when that trade came; None: not since this server started
    limit: int | None = 15_000         # None: usually nothing trades at this hour
    since: int = 0                     # this server listens for it since then (one added while it runs, or of another feed now); 0: from its start
    late: int = 0                      # looks in a row that found its new trades stamped BEHIND_MS before they came
    peers: list = field(default_factory=list)   # the feed's other open symbols: (when last heard, its limit)
    quoted: bool = False               # NinjaTrader still quotes it (QUOTE_S)


def silent_from(f: Facts) -> tuple[int, int]:
    """Its last sign of life, and since when it is silent: never from before the session's open, from before this server
    listened for it or, after a stop, from before the feed's return."""
    sign = f.heard if f.heard is not None else f.last or 0
    return sign, max(sign, f.opened, f.since, f.up if f.fault else 0)


def judge(f: Facts) -> str:
    """The one answer for every combination: the first line that fits (docs/CONNECTIONS.md, "The dot")."""
    if f.feed is None:
        return "off"
    if not f.open:
        return "closed"
    behind = f.late >= (1 if f.fresh or f.fault else 2)   # (after a return at once: what the add-on queued, on its way)
    if f.fresh and not f.fault and (f.heard is None or f.heard < max(f.up, f.since) or behind):
        return "start"
    if f.down is not None and (f.fault or f.now - f.down >= DOWN_S * 1000):   # (with a stop standing at once: never "back" of a feed that went)
        return "gone"
    sign, at = silent_from(f)
    silent = f.now - at
    limit = f.limit if f.limit is not None else USUAL_S * 1000
    if f.flow is not None and (f.cut or silent > limit) \
            and f.now - max(f.flow, f.opened) > (DRY_S if f.quotes else DRY_NEW_S) * 1000:
        return "nodata"
    if silent <= limit or f.fault and f.fresh:
        return "behind" if behind else "back" if f.fault else "ok" if sign >= f.opened else "start"
    if f.limit is None:
        return "usual"
    after = [(f.now - p, lim) for p, lim in f.peers if p is not None and p > at + 2000]   # heard since
    if any(ago <= PEER_S * 1000 for ago, _ in after):
        code = "quiet"
    elif f.quoted and silent > QUOTED_AFTER_S * 1000 or not f.peers or any(lim is not None and ago <= lim for ago, lim in after):
        code = "silent"
    else:
        return "stopped"
    return "back" if f.fault else code   # what happened while it was away is not known: not "no trades"


# ---- the server's part --------------------------------------------------------------------------------------------------

class FeedLight:
    def __init__(self, market):
        self.m = market
        self.asked: set = set()             # the pages' connections (Client) that asked
        self.seen: dict = {}                # symbol -> the last trade at the look before (the object itself)
        self.heard: dict[str, int] = {}     # symbol -> when it came
        self.lag: dict[str, int] = {}       # symbol -> looks in a row its trades came late
        self.fault: set[str] = set()        # the symbols said to have stopped, until a trade comes in time
        self.since: dict[str, tuple] = {}   # feed -> (connected, since when)
        self.known: dict[str, tuple] = {}   # symbol -> (its feed, listened for since when; 0: from the first look)
        self.failing: dict[str, int] = {}   # quote feed -> since when it fails
        self.awake = getattr(market, "started", now_ms())   # since when this server listens: its start, or the end of a sleep
        self.looked = 0
        self.sent, self.sent_at = None, 0.0
        self.now: dict[str, list] = {}      # symbol -> [code, feed, last trade, limit s, when]; when: closed, the next open;
                                            # usual, quiet, silent: since when no trade came, if that is not its last trade
        self.cfg = self._settings()         # kept here: a look never reads the database
        self.usual: dict[str, dict] = self._load()
        self.limits: dict[tuple, int | None] = {}
        self.learned_for = None             # the open of the session that had ended when it last learned: once a break
        self.errors = 0
        self.task = self.learning = None    # the looks; the reading, a task of its own (the looks go on meanwhile)
        self._opens: dict[str, tuple] = {}  # holiday group -> (asked at, its next open)

    # -- settings and what was learned
    def _stored(self, key: str):
        """A settings row; one that is no JSON reads as none. A database that cannot be read raises: the light then does not
        start (ask), and what was learned is not taken for forgotten and written over."""
        try:
            return self.m.store.get_setting(key, {})
        except ValueError:
            log.warning("feed light: the setting %s is malformed: starting values", key)
            return {}

    def _load(self) -> dict:
        got = self._stored(KNOWN)
        return {s: {d: v for d, v in days.items() if isinstance(v, list) and len(v) == SLOTS and all(x is None or type(x) is int for x in v)}
                for s, days in got.items() if isinstance(days, dict)} if isinstance(got, dict) else {}

    def _settings(self) -> dict:
        v = self._stored(SETTING)
        v = v if isinstance(v, dict) else {}
        return {"strip": v.get("strip", True) is not False, "times": v.get("times") if v.get("times") in CHOICES else 1}

    def put(self, strip: bool | None = None, times: int | None = None) -> dict:
        if times is not None and times not in CHOICES:
            raise ValueError("amber after: 1, 2 or 4 times the usual")
        v = {**self.cfg, **({} if strip is None else {"strip": bool(strip)}), **({} if times is None else {"times": times})}
        self.m.store.set_setting(SETTING, v)
        self.cfg = v
        self.limits.clear()
        self.sent = None   # the next look tells every page
        return v

    def limit(self, sym: str, now: int) -> int | None:
        """This half hour's limit in ms (None: usually nothing trades now), the user's choice and a holiday counted in."""
        slot = slot_of(now)
        inst = self.m.instruments[sym]
        rth = in_rth(now, inst.rth)
        key = (sym, sessions.session_start(now), slot, rth)
        if key not in self.limits:
            if len(self.limits) > 500:
                self.limits.clear()
            s = START_S["quiet" if inst.quiet else "rth" if rth else "other"]
            ms = usual_ms(list(self.usual.get(sym, {}).values()), slot, rth, s and s * 1000)
            if ms is not None:
                day = sessions.to_ct(sessions.session_start(now) + 12 * sessions.HOUR_MS).date()
                ms *= self.cfg["times"] * (HOLIDAY_TIMES if day in sessions.holidays() else 1)
            self.limits[key] = ms
        return self.limits[key]

    # -- a look
    def supplier(self, sym: str) -> str | None:
        own = self.m.trade_owner.get(sym)
        if own:
            return own
        return next((n for n in ("ninjatrader", "sim") if n in self.m.feed_names), None)

    def _feeds(self, now: int) -> tuple[dict, int | None]:
        """Each trade feed's connection: name -> since when it is down (None: up); and NinjaTrader's last quote line."""
        down, objs = {}, {f.name: f for f in self.m.feed_objs}
        for name in {self.supplier(s) for s in self.m.instruments} - {None}:
            st = getattr(objs.get(name), "stats", None)
            up = name in objs and (st is None or st.get("connected") is not False)   # the simulator has no stats
            if up and name == "ninjatrader" and st.get("last_msg_ms") and now - st["last_msg_ms"] > DEAF_S * 1000:
                up = False
            was = self.since.get(name)
            if was is None or was[0] != up:
                self.since[name] = was = (up, now)
            down[name] = None if up else was[1]
        quotes = [h[1] for h in self.m.quote_from.values() if h[0] == "ninjatrader"]
        return down, max(quotes, default=None)

    def look(self, now: int) -> dict[str, list]:
        m = self.m
        if self.looked and not -1000 <= now - self.looked <= WAKE_S * 1000:   # a sleep, or this server's clock was set
            self.awake = now
            self.heard.clear()   # what was heard before says nothing of now
            self.since = {k: (up, min(at, now)) for k, (up, at) in self.since.items()}
            self.known = {k: (feed, min(at, now)) for k, (feed, at) in self.known.items()}
            self.failing = dict.fromkeys(self.failing, now)   # counted awake
        first, self.looked = not self.looked, now
        clock = self._clock()
        for sym, tk in m.last_tick.items():
            if self.seen.get(sym) is not tk:
                self.seen[sym] = tk
                if not first:
                    self.heard[sym] = now
                    late = now - tk.ts - clock.get(self.supplier(sym), 0) > BEHIND_MS
                    self.lag[sym] = self.lag.get(sym, 0) + 1 if late else 0
                    if not late:
                        self.fault.discard(sym)
        for sym in m.instruments:
            feed = self.supplier(sym)
            if self.known.get(sym, ("",))[0] != feed:   # one added, or another feed's now: listened for from here on, and no stop of before
                self.known[sym] = (feed, 0 if first else now)
                self.fault.discard(sym)
        self.known = {s: x for s, x in self.known.items() if s in m.instruments}   # (taken out and put back: from then)
        down, quote_at = self._feeds(now)
        by: dict[str, list] = {}
        for sym in m.instruments:
            by.setdefault(self.supplier(sym), []).append(sym)
        opened = sessions.session_start(now)
        is_open = {s: self.supplier(s) == "sim" or sessions.is_open(now, i.calendar) for s, i in m.instruments.items()}   # (the simulator trades on weekends too)
        limits = {s: self.limit(s, now) if is_open[s] else None for s in m.instruments}
        out = {}
        for sym, inst in m.instruments.items():
            feed, tk, limit = self.supplier(sym), m.last_tick.get(sym), limits[sym]
            flow, quotes, cut = None, True, False
            up = self.since[feed][1] if feed is not None and down.get(feed) is None else 0
            if feed == "ninjatrader" and up:
                traded = max((self.heard.get(s, 0) for s in by[feed]), default=0)
                flow = max(quote_at or 0, traded)
                if flow < up:   # nothing on this connection yet
                    flow = up + CONNECT_S * 1000
                quotes = (quote_at or 0) >= up
                cut = quotes and quote_at < traded + CUT_S * 1000
            q = m.quote_from.get(f"{sym}1!")
            last = tk.ts + clock.get(feed, 0) if tk else None   # on this server's clock
            since = self.known[sym][1]
            facts = Facts(now=now, feed=feed, open=is_open[sym], opened=opened, fresh=now < max(self.awake, up, since) + GRACE_S * 1000,
                          up=up, since=since, fault=sym in self.fault, down=down.get(feed), flow=flow, quotes=quotes, cut=cut,
                          last=None if last is None or last > now + BEHIND_MS else last,   # (stamped ahead of now: a clock was set back)
                          heard=self.heard.get(sym), limit=limit, late=self.lag.get(sym, 0),
                          peers=[(self.heard.get(s), limits[s]) for s in by.get(feed, ()) if s != sym and is_open[s]],
                          quoted=bool(q and q[0] == "ninjatrader" and now - q[1] <= QUOTE_S * 1000))
            code = judge(facts)
            if code in ("gone", "nodata", "stopped"):
                self.fault.add(sym)
            elif code in ("closed", "off"):
                self.fault.discard(sym)   # (the next open: checking until its first trade)
            when = None
            if code == "closed":
                when = self.next_open(now, inst.calendar)
            elif code in ("usual", "quiet", "silent"):
                sign, when = silent_from(facts)
                if facts.heard is None:   # what traded before this server listened is not known: nothing is said of it
                    when = max(when, self.awake)
                when = when if when > sign else None
            out[sym] = [code, feed, last, None if limit is None else round(limit / 1000), when]
        return out

    def _clock(self) -> dict[str, int]:
        """NinjaTrader's PC's clock against this server's (ms to add to its times), from the add-on's beat; under 2 s it is
        the wire's. Docker's clock can stand off the PC's after the PC slept."""
        off = next((f.stats.get("clock_ms") or 0 for f in self.m.feed_objs if f.name == "ninjatrader"), 0)
        return {"ninjatrader": off} if abs(off) >= 2000 else {}

    def next_open(self, now: int, group: str) -> int | None:
        """When the market opens next, at a moment it is shut (a weekend, the break, a holiday)."""
        at, t = self._opens.get(group, (0, 0))
        if not (at <= now < t):
            t = sessions.next_session_start(sessions.session_start(now))
            for _ in range(10):
                if sessions.is_open(t + 60_000, group):
                    break
                t = sessions.next_session_start(t)
            else:
                return None
            self._opens[group] = (now, t)
        return t

    def bad_quotes(self, now: int) -> list[str]:
        """The quote feeds that fail, by their own word: not connected for BAD_S, or (a polled one) no answer for POLLED_S."""
        out = set()
        for f in self.m.feed_objs:
            st = getattr(f, "stats", None)
            if not isinstance(st, dict) or f.name in ("ninjatrader", "sim", "fred", "eia") or f.name in self.m.trade_owner.values():
                continue
            if "connected" in st:
                if st["connected"] is False and not (f.name == "coinbase" and not st.get("symbols")):   # (Coinbase connects only when it has any)
                    out.add(f.name)
            elif st.get("symbols") and st.get("last_msg_ms") and now - max(st["last_msg_ms"], self.awake) > POLLED_S * 1000:
                out.add(f.name)
                self.failing[f.name] = 0   # its limit was the wait
        self.failing = {k: self.failing.get(k, now) for k in out}
        return sorted(k for k, at in self.failing.items() if now - at >= BAD_S * 1000)

    def mute(self) -> bool:
        """NinjaTrader's add-on is connected and sends no prices (its card in Connections says so too)."""
        return now_ms() - self.looked < WAKE_S * 1000 and any(x[:2] == ["nodata", "ninjatrader"] for x in self.now.values())

    def message(self, now: int, n: int | None = None) -> dict:
        """n: the number of the page's question this answers."""
        bad = self.bad_quotes(now)
        feeds = {x[1] for x in self.now.values() if x[1]} | set(bad)
        return {"type": "feed", "now": now, "s": self.now, "bad": bad, "strip": self.cfg["strip"], "clock": self._clock().get("ninjatrader", 0),
                "names": {k: self.title(k) for k in sorted(feeds)}, **({} if n is None else {"n": n})}

    def _bare(self, now: int, n: int | None = None) -> dict:
        """The beat when something in here raised: no symbol's state is in it, so the page says it does not know."""
        self.now = {}
        self._failed("a look")
        return {"type": "feed", "now": now, "s": {}, "bad": [], "strip": self.cfg["strip"], "clock": 0, "names": {}, **({} if n is None else {"n": n})}

    @staticmethod
    def title(name: str) -> str:
        return "Simulator" if name == "sim" else (conns.BY_ID.get(conns.type_of(name)) or {}).get("title") or name

    def _failed(self, what: str):
        """Its own trouble, never the charts'. Once a second at the most: logged at the first and then once an hour."""
        self.errors += 1
        if self.errors % 3600 == 1:
            log.exception("feed light: %s failed (%d so far)", what, self.errors)

    def ask(self, client, n: int | None = None):
        """A page's {"op": "feed", "n": 7}: the answer now, with its number (the page's proof that the connection lives and
        that this is no beat held back while the device slept), and from now on."""
        self.asked.add(client)
        client.put(self._answer(n))

    def _answer(self, n: int | None = None) -> dict:
        """The state now; the looks go on from here (a second apart: self.now is never older), also when they had ended."""
        if self.task is None or self.task.done():
            self.now = {}
            self.task = asyncio.create_task(self.run())
            self.m.tasks.append(self.task)   # stop() cancels it with the rest
        now = now_ms()
        try:
            self.now = self.now or self.look(now)
            return self.message(now, n)
        except Exception:   # noqa: BLE001
            return self._bare(now, n)

    async def run(self):
        while True:
            self.tick()
            try:
                if self._due() and (self.learning is None or self.learning.done()):
                    self.learning = asyncio.create_task(self.learn())
                    self.m.tasks.append(self.learning)   # (stop() cancels it)
                    self.learning.add_done_callback(lambda t: t in self.m.tasks and self.m.tasks.remove(t))
            except Exception:   # noqa: BLE001
                self._failed("the learning's start")
            await asyncio.sleep(LOOK_S)

    def tick(self):
        now = now_ms()
        self.asked &= self.m.clients   # pages gone
        try:
            self.now = self.look(now)
            msg = self.message(now)
            says = ({s: (x[0], x[1], x[3]) for s, x in self.now.items()}, msg["bad"], self.cfg["strip"])
        except Exception:   # noqa: BLE001
            says, msg = "trouble", self._bare(now)
        if says == self.sent and time.monotonic() - self.sent_at < BEAT_S - 0.2:
            return
        self.sent, self.sent_at = says, time.monotonic()
        for c in self.asked:
            c.put(msg)

    # -- learning, while CME is shut
    def _open(self, now: int) -> bool:
        """Is any of the chart futures' markets open (a holiday's halt counts when all of them have it)."""
        return any(sessions.is_open(now, g) for g in {i.calendar for i in self.m.instruments.values()})

    def _due(self) -> int | None:
        """The open of the session that ended last, when CME has been shut LEARN_AFTER_S and it is not learned from yet."""
        now = now_ms()
        if not self.m.instruments or self._open(now):
            return None
        shut = max(sessions.last_close(now, g) for g in {i.calendar for i in self.m.instruments.values()})
        if now - shut < LEARN_AFTER_S * 1000:
            return None
        newest = sessions.session_start(shut - 60_000)
        return None if self.learned_for == newest else newest

    async def learn(self):
        newest = self._due()
        if newest is None:
            return
        t0, days, at = time.monotonic(), [], newest
        for _ in range(4 * KEEP):   # the last KEEP whole sessions: no holiday's
            day = sessions.to_ct(at + 12 * sessions.HOUR_MS).date()
            if day not in sessions.holidays():
                days.append((day.isoformat(), at))
            if len(days) == KEEP:
                break
            at = sessions.previous_session_start(at)
        for sym in list(self.m.instruments):
            have = self.usual.get(sym, {})
            new = {day: have[day] for day, _ in days if day in have}   # older ones go
            for day, start in days:   # newest first
                if day in new:
                    continue
                if time.monotonic() - t0 > LEARN_BUDGET_S or self._open(now_ms()):
                    break
                t1 = time.monotonic()
                try:
                    got = await asyncio.to_thread(self._read, sym, start)
                except sqlite3.Error as e:   # read again at the next break
                    log.warning("feed light: %s's session of %s not read: %s", sym, day, e)
                    got = None
                if got is not None:
                    new[day] = got
                await asyncio.sleep(0.05 + (time.monotonic() - t1) * (1 / LEARN_SHARE - 1))
            if new != have:
                self.usual[sym] = new
                self.limits.clear()
                try:
                    self.m.store.set_setting(KNOWN, self.usual)
                except sqlite3.Error as e:   # a full disk: kept in memory, saved with the next day learned
                    log.warning("feed light: the usual silences not saved: %s", e)
        self.learned_for = newest   # (what the time was too short for: at the next break)
        log.info("feed light: the usual silences of %d symbols from up to %d sessions", len(self.usual), KEEP)

    def _read(self, sym: str, start: int) -> list[int | None] | None:
        db = connect(self.m.store.path, readonly=True)
        try:
            return silences(db, sym, start, [s for s in self.m.instruments if s != sym])
        finally:
            db.close()

    def state(self) -> dict:
        """GET /api/feedlight: each symbol now, its limit and what it was learned from; the choices."""
        msg = self._answer()
        slot = slot_of(msg["now"])   # learned: the sessions this half hour is known of
        return {**msg, "settings": self.cfg, "choices": list(CHOICES), "need": NEED, "keep": KEEP, "start": [START_S["rth"], START_S["other"]], "errors": self.errors,
                "learned": {s: sum(v[slot] is not None for v in self.usual.get(s, {}).values()) for s in self.m.instruments}}


def light(m) -> FeedLight:
    if getattr(m, "feedlight", None) is None:
        m.feedlight = FeedLight(m)
    return m.feedlight


def ask(m, client, n=None):
    """A page's {"op": "feed"} (app.py). Its own trouble is logged: the page then says it does not know, never an error box."""
    try:
        light(m).ask(client, n if type(n) is int else None)
    except Exception:   # noqa: BLE001
        log.exception("feed light: not answered")


def pieces(m, client, msg: dict) -> list[str]:
    """A message for a connection as text (as Starlette's send_json). A long one (a chart's history: 600,000 characters) goes to
    a page that asked in pieces, each a message of its own that web/feedlight.js puts together again: whole, a weak line is
    silent until its last byte is here, and the page takes the connection for dead."""
    text = json.dumps(msg, separators=(",", ":"), ensure_ascii=False)
    if len(text) <= PIECE or client not in getattr(getattr(m, "feedlight", None), "asked", ()):
        return [text]
    n = -(-len(text) // PIECE)
    return [json.dumps({"type": "piece", "i": i, "of": n, "s": text[i * PIECE:(i + 1) * PIECE]}, separators=(",", ":"), ensure_ascii=False) for i in range(n)]


def install(app, M):
    from fastapi import HTTPException
    from pydantic import BaseModel

    class LightIn(BaseModel):
        strip: bool | None = None
        times: int | None = None

    @app.get("/api/feedlight")
    async def feedlight_state():
        return light(M()).state()

    @app.put("/api/feedlight")
    async def feedlight_put(body: LightIn):
        try:
            return light(M()).put(body.strip, body.times)
        except ValueError as e:
            raise HTTPException(400, str(e))
