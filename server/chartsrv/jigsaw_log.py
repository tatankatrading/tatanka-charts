"""The rules for Jigsaw daytradr's trade log (jigsaw.py finds the files, stores what comes out and serves it): the lines of
its daily files in, fills and known positions out. Nothing here opens a file or the database.

An order line says how many contracts are filled so far, so a fill is the difference to what was known of that order, and
a line written again changes nothing, however old the order is. A position line settles what the fills cannot: a fill
made while Jigsaw was closed is not in the log. A line that is not understood is counted and kept with its reason, never
guessed at.

One Reader reads the days in their order. What it needs of earlier days when it starts later is asked for (`before`) or
handed over (`left()`), so that it ends up with the same rows as one that read all of them."""
import re
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from . import roll_shift, sessions
from .journal import UNSAFE
from .watchlists import MONTHS

READER = 4   # raised when a rule here changes: every file is read again
ORDER, POSITION = "order status", "position status"   # column 1, in small letters
ORDER_COLS, POSITION_COLS = 18, 9
WHOLE = {ORDER: 18, POSITION: 15}   # a last line without a line end: the column after the last one read has begun
SAME_MS = 2_000      # a time this much before the last one of its contract is the same moment, written with less precision
SETTLE_MS = 5_000    # a position that still disagrees with the fills this much later: a fill is missing from the log
OWN_MS = 1_000       # lines this close together are of one moment: a fill and its position line, the part fills of an order
FAR_DAYS = 7         # a line dated further than this from its file's day is not understood
READ_MS = 10_000     # the same while following a file and nothing more comes (this PC's clock)
LINK_MS = 5_000      # one fill in Jigsaw's and in NinjaTrader's log: their clocks may differ by this
AGREES = ("flat", "start")   # the known points that only say what the fills say: a position closed, and before a contract's first
SINCE_MAX = 200      # fills no position line has confirmed: more are let go at the next moment they come to flat
NAME_LEN, RAW_LEN = 80, 200
CODES = "FGHJKMNQUVXZ"
TIME = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(?:[.,](\d{1,9}))?$")
NUMBER = re.compile(r"^[+-]?\d+(?:\.\d+|,\d{1,2}|,\d{4,})?$")   # (6,900 could be either: not taken)
CODE = re.compile(rf"^([A-Z0-9]{{1,8}}?)([{CODES}])(\d{{1,2}})$")
NAMED = re.compile(rf"^([A-Z0-9]{{1,8}}) ({'|'.join(MONTHS)})(\d\d)$")
SIDES = {"buy": 1, "sell": -1, "sell short": -1, "sellshort": -1}
HELD = {"long": 1, "buy": 1, "short": -1, "sell": -1}
MARKET, STOP = "market", "stop"
# Until Nov 16, 2026 Jigsaw's log had no fill price for a market or a stop order: in 2024 and 2025 none at all, then the
# limit such an order goes to the exchange with. How far that limit lies from the price it was filled at, points:
LIMITS = {"ES": 5.0, "MES": 5.0, "NQ": 15.0, "MNQ": 15.0}
SIMULATED = re.compile(r"(?i)(sim|demo|paper|replay|playback|practice)")


class Bad(ValueError):
    """A line that is not understood; the text is the reason shown."""


def parse(text: str) -> list[str]:
    return [x.strip() for x in text.lstrip("\ufeff").rstrip("\r\n").split(";")]


def number(s: str, what: str) -> float:
    if not s:
        return 0.0
    if not NUMBER.match(s) or abs(float(s.replace(",", "."))) >= 1e9:
        raise Bad(f"{what} not a number: {s[:20]}")
    return float(s.replace(",", "."))


def contract(sym: str, day: str, names: str = "MM-YY") -> tuple[str, str]:
    """'MESZ26', 'MESZ6' (the year ending in 6 nearest the file's) or 'NQ MAR24' -> its root and the contract as
    NinjaTrader names it here: ('MES', 'MES 12-26'), or 'MES DEC26' with names "MMMYY"."""
    s = sym.upper()
    if m := NAMED.match(s):
        root, month, year = m[1], MONTHS.index(m[2]) + 1, int(m[3])
    elif m := CODE.match(s):
        root, month, year = m[1], CODES.index(m[2]) + 1, int(m[3])
        if len(m[3]) == 1:
            now = int(day[:4])
            year = min((y for y in range(now - 5, now + 6) if y % 10 == year), key=lambda y: abs(y - now)) % 100
    else:
        raise Bad(f"symbol not known: {sym[:20] or '(empty)'}")
    return root, f"{root} {MONTHS[month - 1]}{year:02d}" if names == "MMMYY" else f"{root} {month:02d}-{year:02d}"


def ends(con: str) -> tuple[int, int] | None:
    """(when a contract ends, from when on a position in it is said to have ended), ms. An equity index future: 08:30 CT on
    its third Friday, said from the next day; any other: when its month is over."""
    ct = lambda y, m, d, hh=0, mm=0: int(datetime(y, m, d, hh, mm, tzinfo=sessions.CT).timestamp() * 1000)
    if d := roll_shift.expiry(con):
        after = d + timedelta(days=1)
        return ct(d.year, d.month, d.day, 8, 30), ct(after.year, after.month, after.day)
    got = roll_shift.month_of(con)
    if got is None:
        return None
    t = ct(got[1] + got[2] // 12, got[2] % 12 + 1, 1)
    return t, t


def simulated(account: str) -> bool:
    return SIMULATED.search(account) is not None


def same_name(account: str, theirs: str) -> bool:
    """Whether an account of NinjaTrader's is this one by its name: equal, or whole inside it (1234567 in 1234567@Broker)."""
    a, b = account.lower(), theirs.lower()
    if a == b:
        return True
    return len(b) >= 5 and any(c.isdigit() for c in b) and re.search(rf"(?<![^\W_]){re.escape(b)}(?![^\W_])", a) is not None


class Before:
    """What the days before a Reader's first left: nothing. jigsaw.py answers from the stored rows."""

    def order(self, account: str, order_id: str, con: str, side: int):
        """[contracts filled so far, sum of quantity x price, the day it began], or None."""

    def last(self, account: str, con: str) -> int:
        """The last time of that account and contract (0: none)."""
        return 0

    def taken(self, account: str, con: str, ts: int, point: bool = False) -> bool:
        """Whether a fill or a known point (point: a known point) has that time."""
        return False

    def known(self, account: str, con: str) -> bool:
        """Whether that account and contract has a known point."""
        return False


class Reader:
    """Reads lines in their order: line(). fills and points (the known positions) hold what came out, bad the lines not
    understood, other the words of column 1 that are neither, votes and checks what was learned of the price column.

    column: what the price of an order's later parts is, "last" (the last part's price) or "average" (the order's so far).
    It is a property of the format, so there is one answer for the whole log, from the votes of all files (finding()).
    left: what left() said at the end of the day before the first one read. real: whether the log had come to the prices
    market orders were filled at by then (LIMITS); worked: how many of an account's prices were worked out before that.
    blank: the accounts with fills on this day whose price is not in the log and can't be worked out, and how many. No P&L
    can be made of such a day, so nothing of the account counts up to its end: the next day is read as its log's first."""

    def __init__(self, zone: str = "America/Chicago", ticks: dict | None = None, column: str = "last", names: str = "MM-YY",
                 before: Before | None = None, left=(), ends=ends, real: bool = False):
        self.zone, self.ticks, self.column, self.names = ZoneInfo(zone), ticks or {}, column, names
        self.before, self.ends = before or Before(), ends
        self.orders: dict[tuple, list] = {}   # (account, id, contract, side) -> [filled so far, sum of quantity x price, first day]
        self.pos: dict[tuple, int] = {}       # by (account, contract), as the next four: the sum of its fills
        self.last: dict[tuple, int] = {}      # its last time
        self.since: dict[tuple, list] = {}    # its fills since they last agreed with a position line: [ts, signed quantity, price]
        # the last position line while the fills say otherwise: (ts, quantity, average, day, line, clock, side, how many of `since` it came after)
        self.said: dict[tuple, tuple] = {}
        self.flat: dict[tuple, tuple] = {}    # a line that said flat when the fills did too: as in said, but last whether the fill it is of may still come
        self.cost: dict[tuple, tuple] = {}    # what the position held cost: (its average as the log last said it, 0: not said, the lowest and the highest of its entries or None)
        self.known: dict[tuple, bool] = {}    # whether it has a known point, once asked
        self.at: dict[tuple, bool] = {}       # the times in use, (account, contract, ts) -> whether a known point has it
        self.ids: set[tuple] = set()
        self.fills: list[dict] = []
        self.points: list[dict] = []
        self.bad: list[tuple] = []            # (day, line, why, the line)
        self.bad_of: list[str] = []           # and the account each is of ("": not known)
        self.other: dict[str, int] = {}
        self.accounts: set[str] = set()       # every one named, with a fill or not
        self.checks: dict[str, list] = {}     # account -> its entry prices [as the position's average, off]
        self.votes, self.repeats = [0, 0], 0  # [average, last price]
        self.real = real
        self.work: dict[tuple, tuple] = {}    # (account, id) -> a market or stop order's kind and the prices its lines had before it was filled
        self.blank: dict[str, set] = {}       # account -> its fills without a price: (id, filled so far)
        self.worked: dict[str, int] = {}
        self.clock = 0         # this PC's ms when a line is read as it is written; 0: read again, there for long
        self.day, self.n, self.ts = "", 0, None   # the line being read; the time of the last one that has one
        self.early = None      # (day, line) of a last line read before its line end came
        self._t = ("", 0)
        for account, con, pos, last, since, said, *more in left:
            k, (flat, cost) = (account, con), (*more, None, None)[:2]
            self.pos[k], self.last[k], self.since[k] = pos, last, [tuple(x) for x in since]
            if cost:
                self.cost[k] = tuple(cost)
            for kept, x in ((self.said, said), (self.flat, flat)):
                if x:
                    kept[k] = (*x[:5], 0, *(x[5:] or (None, 0)))   # (0: read before this started)

    def fresh(self, day: str) -> None:
        """The file of `day` begins: what is learned from now on is its own (the rows, the lines not understood, the votes)."""
        for k in [k for k in self.pos if k[0] in self.blank]:
            for kept in (self.pos, self.since, self.said, self.flat, self.cost):
                kept.pop(k, None)
            self.known[k] = False
        self.day, self.n, self.blank, self.worked = day, 0, {}, {}
        self.fills, self.points, self.bad, self.bad_of, self.other = [], [], [], [], {}
        self.accounts, self.checks, self.votes, self.repeats, self.ids = set(), {}, [0, 0], 0, set()

    # --- lines ------------------------------------------------------------------------------------------------------------
    @staticmethod
    def whole(text: str) -> bool:
        """Whether a last line without a line end can be read: all that is needed of it is there."""
        p = parse(text)
        return len(p) > 1 and len(p) >= WHOLE.get(p[1].lower(), 1 << 30)

    def line(self, text: str, day: str, n: int, early: bool = False) -> None:
        """One line, the n-th of the file of `day`. early: the last one, its line end not there yet: it is read again once it
        is (a repeat), and what it can't be read for is not counted before."""
        p = parse(text)
        if not any(p) or n == 1 and not re.match(r"^\d{4}-", p[0]):   # (the column names)
            return
        self.day, self.n, again = day, n, self.early == (day, n)
        self.early = (day, n) if early else None
        had, kind = self.repeats, p[1] if len(p) > 1 else ""
        try:
            ts = self.ts = self._ms(p[0])
            if kind.lower() in WHOLE and len(p) > 3 and p[3]:
                self.accounts.add(clean(p[3]))
            if kind.lower() == ORDER:
                self._order(p, ts)
            elif kind.lower() == POSITION:
                self._position(p, ts)
            elif not early:
                self.other[kind[:40]] = self.other.get(kind[:40], 0) + 1
        except Bad as e:
            if not early:
                self._not_understood(clean(p[3]) if kind.lower() in WHOLE and len(p) > 3 else "", (day, n, str(e), text.strip()[:RAW_LEN]))
        if early or again:
            self.repeats = had

    def _not_understood(self, account: str, what: tuple) -> None:
        self.bad.append(what)
        self.bad_of.append(account)

    def _ms(self, s: str) -> int:
        m = TIME.match(s)
        if not m:
            raise Bad(f"time not known: {s[:30] or '(empty)'}")
        if self._t[0] != m[1]:
            try:
                at = datetime.fromisoformat(m[1])
                t = int(at.replace(tzinfo=self.zone).timestamp()) * 1000
            except (ValueError, OverflowError):
                raise Bad(f"time not known: {s[:30]}") from None
            if abs((at.date() - date.fromisoformat(self.day)).days) > FAR_DAYS:
                raise Bad(f"a time far from its file's day: {s[:30]}")
            self._t = (m[1], t)
        return self._t[1] + int((m[2] or "0").ljust(3, "0")[:3])

    def _key(self, account: str, con: str) -> tuple:
        k = (account, con)
        if k not in self.pos:
            self.pos[k], self.last[k], self.since[k] = 0, self.before.last(*k), []
        return k

    def _order(self, p: list[str], ts: int) -> None:
        if len(p) < ORDER_COLS:
            raise Bad(f"an order line of {len(p)} columns ({ORDER_COLS} expected)")
        filled = number(p[12], "filled quantity")
        if filled <= 0:
            if not self.real and (kind := p[13].lower()) in (MARKET, STOP):
                k = (clean(p[3]), clean(p[2]))
                self.work[k] = (kind, self.work.get(k, (kind, set()))[1] | {_plain(p[16])})
                if p[10].lower() in ("cancelled", "canceled", "rejected"):
                    del self.work[k]
            return
        if filled != int(filled):
            raise Bad(f"filled quantity not whole: {p[12][:20]}")
        filled, oid, account = int(filled), clean(p[2]), clean(p[3])
        if not oid or not account:
            raise Bad("no order id or account")
        root, con = contract(p[4], self.day, self.names)
        side = SIDES.get(p[9].lower())
        if side is None:
            raise Bad(f"side not known: {p[9][:20] or '(empty)'}")
        # an order keeps its contract and its side for life: the same id with another is another order
        key = (account, oid, con, side)
        o = self.orders.get(key) or self.before.order(*key)
        if o and filled <= o[0]:
            self.orders[key] = o
            self.repeats += 1
            return
        price, worked = self._price(p, root, side, (account, oid))
        if price is None:
            self.blank.setdefault(account, set()).add((oid, filled))
            return
        self.worked[account] = self.worked.get(account, 0) + worked
        price, sofar = self._part(root, price, filled, o or [0, 0.0, self.day])
        k = self._key(account, con)
        self._settle(k, ts)
        ts = self._stamp(k, ts)
        exec_id, i = f"jig:{self.day}:{oid}:{filled}", 1
        while (account, exec_id) in self.ids:   # a second order under that id
            i += 1
            exec_id = f"jig:{self.day}:{oid}:{filled}~{i}"
        self.ids.add((account, exec_id))
        qty = filled - (o[0] if o else 0)
        z = self.flat.pop(k, None)
        if z and z[7] and z[6] == -side and not self.pos[k] and k not in self.said and ts - z[0] < SETTLE_MS:
            self.said[k] = (*z[:7], len(self.since[k]))   # it was this fill's: what it closed was opened before the log, or while Jigsaw was closed
        self.fills.append({"account": account, "exec_id": exec_id, "symbol": root, "contract": con, "ts": ts, "price": price, "qty": qty, "side": side,
                           "order_id": oid, "name": clean(p[13]) or "Jigsaw", "day": self.day, "line": self.n, "cum": filled})
        self.at[(*k, ts)] = False
        self.last[k] = max(self.last[k], ts)
        self.orders[key] = sofar
        self.pos[k] += side * qty
        self.since[k].append((ts, side * qty, price))
        self._agree(k)
        if len(self.since[k]) > SINCE_MAX and not self.pos[k] and k not in self.said:
            self.since[k] = []
            self.cost.pop(k, None)

    def _price(self, p: list[str], root: str, side: int, order: tuple) -> tuple[float | None, bool]:
        """The price an order line says it was filled at, and whether it is worked out. None: it is not in the log. Until a
        market order is filled at another price than its lines had before, that price is its limit (LIMITS)."""
        price, stop = number(p[16], "price"), _plain(p[15])
        kind, limits = self.work.get(order) or (STOP if stop > 0 else p[13].lower(), {price})
        if self.real or kind not in (MARKET, STOP):
            if not price > 0:
                raise Bad("a fill with no price")
            return price, False
        if price > 0 and price not in limits and max(limits) > 0:
            if kind == MARKET:
                self.real, self.work = True, {}
            return price, False
        if kind == STOP:   # filled at its stop or a little past it: the log does not say
            return (stop, True) if stop > 0 else (None, False)
        if not price > 0:
            return None, False
        if order not in self.work or not max(limits) > 0:   # nothing says that it is the limit
            return price, False
        return (round(price - side * LIMITS[root], 10), True) if root in LIMITS else (None, False)

    def _part(self, root: str, price: float, filled: int, o: list) -> tuple[float, list]:
        """The price of the contracts an order line adds, and the order with them. o: the order before it. Worked out as if the
        column were the order's average, a later part has a price of its own: whether that one or the line's is on the tick
        is a vote for what the column holds."""
        qty, part, tick = filled - o[0], price, self.ticks.get(root)
        if o[0] and tick:
            part = (price * filled - o[1]) / qty
            near = round(part / tick) * tick
            fits = abs(part - near) <= 0.0051 * filled / qty   # (an average written with two decimals)
            on = abs(price / tick - round(price / tick)) < 1e-6
            part = near if fits else part
            if o[2] == self.day and on != fits:
                self.votes[on] += 1
        return round(part if self.column == "average" else price, 10), [filled, o[1] + qty * part, o[2]]

    def _position(self, p: list[str], ts: int) -> None:
        if len(p) < POSITION_COLS:
            raise Bad(f"a position line of {len(p)} columns ({POSITION_COLS} expected)")
        account, held = clean(p[3]), number(p[8], "position")
        if held != int(held):
            raise Bad(f"position not whole: {p[8][:20]}")
        if not account:
            raise Bad("no account")
        con, side = contract(p[4], self.day, self.names)[1], HELD.get(p[5].lower())
        if held > 0 and side is None:
            raise Bad(f"position side not known: {p[5][:20] or '(empty)'}")
        qty = int(held) if held <= 0 else side * int(held)
        average = number(p[13], "average price") if len(p) > 13 and (qty or side and NUMBER.match(p[13])) else 0.0   # (flat: of what was closed)
        side = (1 if qty > 0 else -1) if qty else side
        k = self._key(account, con)
        self._settle(k, ts)
        since, s = self.since[k], self.said.get(k)
        if s and s[1] != qty and since and ts - s[0] >= OWN_MS and not (qty == self.pos[k] and ts - since[-1][0] <= OWN_MS):
            if not s[7]:   # the last line was of the fills since and this one is of the next: those are settled now
                self._settle(k, ts, OWN_MS)
            elif qty == s[1] + _total(since[s[7]:]) and (held := self._held(k, since[:s[7]], qty)):   # (written after their fills)
                self._put(k, held, qty)
            since, s = self.since[k], self.said.get(k)
        z, waits = self.flat.pop(k, None), False
        if s and s[1] == qty:   # said again: its time is the first one's, or a line a second would put it off for good
            self.said[k] = (s[0], qty, average or s[2], *s[3:6], side or s[6], s[7])
        else:
            waits = s is not None and not s[7] and len(since) > 0   # the last line's fill came and it is still not so: this one's is still to come
            self.said[k] = (ts, qty, average, self.day, self.n, self.clock, side, 0 if waits else len(since))
        if not qty and side and average > 0 and not self.pos[k]:
            own = since and since[-1][1] * side < 0 and ts - since[-1][0] < SETTLE_MS   # of the fill just before it
            again = z and (z[2], z[6]) == (average, side) and ts - z[0] < SETTLE_MS
            self.flat[k] = (*self.said[k][:7], z[7] if again else not own)
        if not waits:
            self._agree(k)

    # --- time, positions ----------------------------------------------------------------------------------------------------
    def _stamp(self, k: tuple, ts: int) -> int:
        """A time of its own for each fill and position of an account and contract, in the order of the lines: the log may
        have whole seconds only, and the journal goes by time."""
        if ts <= self.last[k] <= ts + SAME_MS:
            ts = self.last[k] + 1
        while (*k, ts) in self.at or self.before.taken(*k, ts):
            ts += 1
        return ts

    def _agree(self, k: tuple) -> None:
        s = self.said.get(k)
        if s is None or s[1] != self.pos[k]:
            return
        del self.said[k]
        if not s[1] and s[6]:
            self.flat.setdefault(k, (*s[:7], False))
        since, self.since[k] = self.since[k], []
        self._entered(k, s, since)
        if since and _total(since) == s[1] and not self._known(k):
            # the contract's first, from flat: said here, as the journal looks for the last flat before a period, and with none only a week back
            self._point(self._made(k, min(t for t, _, _ in since) - 1, 0, 0.0, "start"))
        if s[1] and s[2] and since and _total(since) == s[1] and _one_way(since):   # opened from flat
            self.checks.setdefault(k[0], [0, 0])[abs(_entry(since) - s[2]) > self._tick(k) / 2 + 1e-9] += 1
        if not s[1] and since:
            self._point(self._made(k, max(s[0], self.last[k]), 0, 0.0, "flat"))

    def _entered(self, k: tuple, s: tuple, since: list) -> None:
        """What the position now held cost, kept for its next line. The line `s` agrees with the fills on the contracts, but when
        its average entry can't be that of the ones held before `since`, they are others: those were closed and as many entered
        again outside the log. Nothing else shows it, so it is said, as a line not understood."""
        cost, pos, average = self.cost.pop(k, None), s[1] - _total(since), s[2]
        said, lo, hi = cost or (0.0, None, None)
        for _, q, px in since:
            if not pos or pos * (pos + q) < 0:   # opened here: nothing to hold the line against
                cost, lo, hi = None, px, px
            elif pos * q > 0 and lo is not None:   # added to
                lo, hi = min(lo, px), max(hi, px)
            pos += q
        if cost and average:
            if said and len(since) == (not s[1]):   # all closed by one fill, or no fill at all: the very average said last
                lo = hi = said
            # (after a part was closed it may be the average of those left or of all: any between the entries' prices)
            if lo is not None and not lo - self._tick(k) - 1e-9 <= average <= hi + self._tick(k) + 1e-9:
                text = lambda x: f"{round(x, 4):.10g}"
                self._not_understood(k[0], (s[3], s[4], f"it says this position was {'sold' if s[6] == -1 else 'bought'} at {text(average)}, the lines before it say {text(said or lo)}", ""))
                lo = hi = None
        if s[1]:
            self.cost[k] = (average, *((min(lo, average), max(hi, average)) if average and lo is not None else (lo, hi)))

    def _settle(self, k: tuple, now: int, wait: int = SETTLE_MS) -> None:
        """The position the log said and the fills never came to: the log is missing a fill. From here on it is what was said."""
        s = self.said.get(k)
        if s is None or now - s[0] < wait:
            return
        if s[1] == self.pos[k]:   # (it waited for a fill)
            self._agree(k)
        else:
            self._put(k, self._missing(k), s[1])

    def _put(self, k: tuple, points: list[dict], pos: int) -> None:
        s = self.said.pop(k)
        if not points:
            self._not_understood(k[0], (s[3], s[4], f"position {s[1]:+d} with no average price", ""))
        for p in points:
            self._point(p)
        self.since[k], self.pos[k] = [], pos
        self.cost.pop(k, None)
        if pos == s[1] != 0:
            self.cost[k] = (s[2], None, None)

    def _missing(self, k: tuple) -> list[dict]:
        """The known points that put the fills right with what was said; none when it can't be (held, at no known price)."""
        ts, qty, average = self.said[k][:3]
        since = self.since[k]
        if since and _total(since) == qty and (not average or not _one_way(since) or abs(_entry(since) - average) <= self._tick(k)):
            return [self._made(k, since[0][0] - 1, 0, 0.0, "before")]   # these fills alone make it: the missing one came before them
        if held := self._held(k, since, qty):
            return held
        if qty and not average > 0:
            return []
        ts = max(ts, self.last[k])
        while self.at.get((*k, ts)) or self.before.taken(*k, ts, point=True):   # two of one second: each its own
            ts += 1
        return [self._made(k, ts, qty, average if qty else 0.0, "position")]

    def _held(self, k: tuple, fills: list, pos: int) -> list[dict]:
        """The known points when a position was held before `fills`, all one way, that is not in the log: the last position line
        says how much there is after them and its average entry. pos: the position now. None: they do not say so."""
        ts, qty, average, *_, side, _ = self.said[k]
        fills = [x for x in fills if x[0] >= ts - SETTLE_MS]
        if not side or not average > 0 or not fills or not _one_way(fills):
            return []
        held = qty - _total(fills)
        if fills[0][1] * side > 0 and held:   # added to: what it cost before them
            average = round((qty * average - sum(q * px for _, q, px in fills)) / held, 6)
        if held * side <= 0 or not average > 0:
            return []
        return [self._made(k, fills[0][0] - 1, held, average, "held"), *([] if pos else [self._made(k, max(ts, self.last[k]), 0, 0.0, "flat")])]

    def _tick(self, k: tuple) -> float:
        return self.ticks.get(k[1].split()[0]) or 0.01

    def _made(self, k: tuple, ts: int, qty: int, average: float, why: str) -> dict:
        return {"account": k[0], "contract": k[1], "ts": ts, "symbol": k[1].split()[0], "qty": qty, "avg_price": average, "day": self.day, "why": why}

    def _point(self, p: dict) -> None:
        k = (p["account"], p["contract"])
        self.points.append(p)
        self.at[(*k, p["ts"])] = self.known[k] = True
        self.last[k] = max(self.last[k], p["ts"])

    def _known(self, k: tuple) -> bool:
        if k not in self.known:
            self.known[k] = self.before.known(*k)
        return self.known[k]

    # --- what is not settled yet ----------------------------------------------------------------------------------------------
    def pending(self, clock: int = 1 << 60, now: int = 0) -> list[dict]:
        """The points that would stand if nothing more came: the positions still unsettled, their line read READ_MS ago or
        more (clock: this PC's ms; a position closed that was opened before the log: at once), and those held past the
        contract's end (now). Nothing changes here: a line that comes later is read as if this had never been asked."""
        late = {k: ps for k, s in self.said.items() if s[1] != self.pos[k] and (ps := self._missing(k)) and (clock - s[5] >= READ_MS or ps[0]["why"] == "held")}
        out = [p for ps in late.values() for p in ps]
        for k, pos in self.pos.items():
            last = self.last[k]
            if k in late:
                pos, last = self.said[k][1], late[k][-1]["ts"]
            end = self.ends(k[1]) if pos else None
            if end and last < end[0] and now >= end[1]:
                out.append(self._made(k, end[0], 0, 0.0, "expired"))
        return out

    def left(self) -> list[list]:
        """What the next day needs and no row says: each contract held, unsettled, or with fills no position line has
        confirmed yet: [account, contract, position, last time, since, said, a line that said flat just before midnight, what
        the position cost (cost)]."""
        plain = lambda x: [*x[:5], *x[6:]] if x else None
        over = {k: x for k, x in self.flat.items() if x[3] == self.day and datetime.fromtimestamp((x[0] + SETTLE_MS) / 1000, self.zone).date().isoformat() > x[3]}
        return [[*k, pos, self.last[k], [list(x) for x in self.since[k]], plain(self.said.get(k)), plain(over.get(k)), [*self.cost[k]] if k in self.cost else None]
                for k, pos in self.pos.items() if k[0] not in self.blank and (pos or self.since[k] or k in self.said or k in over)]


def _plain(s: str) -> float:
    """A number that may be missing or not one: 0."""
    return float(s.replace(",", ".")) if NUMBER.match(s) else 0.0


def clean(s: str) -> str:
    return UNSAFE.sub("_", s)[:NAME_LEN]


def _one_way(since: list) -> bool:
    return len({q > 0 for _, q, _ in since}) == 1


def _total(since: list) -> int:
    return sum(q for _, q, _ in since)


def _entry(since: list) -> float:
    return sum(abs(q) * px for _, q, px in since) / sum(abs(q) for _, q, _ in since)


def finding(votes) -> str:
    """What the price column holds on an order's later parts, from all files' votes [average, last price]."""
    average, last = (sum(v) for v in zip(*votes)) if votes else (0, 0)
    return "average" if average > last else "last"


# --- an account NinjaTrader reports too -------------------------------------------------------------------------------------
def left_over(ours: list[dict], theirs: list[dict], tick: float, same: list | None = None) -> list[tuple[dict, int]]:
    """What is left of Jigsaw's fills once NinjaTrader's are taken off: [(fill, contracts left)]. Both of one account,
    contract and side. same: gets the pairs [(ours, theirs)]. A pair is within LINK_MS and half a tick; or one of ours of several contracts is a whole order that
    NinjaTrader has in parts at more than one price, ours at their average or at the last one's. The clocks may differ by
    seconds, so each moment is paired from its start, from its end and nearest first: the one that leaves the fewest contracts
    counts, then the one with the least time between its pairs."""
    ours, theirs = sorted(ours, key=lambda f: f["ts"]), sorted(theirs, key=lambda f: f["ts"])
    at, half, out, i = [f["ts"] for f in theirs], tick / 2 + 1e-9, [], 0
    while i < len(ours):   # one moment: from a gap of more than LINK_MS between the fills of both to the next
        k = lo = bisect_left(at, ours[i]["ts"] - LINK_MS)
        end, n = ours[i]["ts"], i
        while True:
            if n < len(ours) and ours[n]["ts"] <= end + LINK_MS:
                end, n = max(end, ours[n]["ts"]), n + 1
            elif k < len(at) and at[k] <= end + LINK_MS:
                end, k = max(end, at[k]), k + 1
            else:
                break
        mine, best = ours[i:n], None
        for whole in (False, True) if any(f["qty"] > 1 for f in mine) else (False,):
            for way in (1, -1, 0):
                if best is None or best[0]:
                    left, apart, pairs = _pair(mine, theirs[lo:k], half, way, whole)
                    if best is None or (sum(left), whole, apart) < best[:3]:
                        best = (sum(left), whole, apart, left, pairs)
        out += [(f, q) for f, q in zip(mine, best[3]) if q]
        if same is not None:
            same += [(mine[a], theirs[lo + b]) for a, b in best[4]]
        i = n
    return out


def _pair(ours: list[dict], theirs: list[dict], half: float, way: int, whole: bool) -> tuple[list[int], int, list[tuple[int, int]]]:
    """(contracts of each of ours that are left, the time between the pairs, the pairs). way: 1 each takes the first that fits, in time
    order; -1 the last, from the end; 0 the nearest pairs first. whole: orders in parts before single fills."""
    want, free, apart, got = [f["qty"] for f in ours], [f["qty"] for f in theirs], 0, []
    gap = lambda i, k: abs(theirs[k]["ts"] - ours[i]["ts"])
    mine = range(len(ours))[::way or 1]
    for i in mine if whole else ():
        f, runs = ours[i], []
        near = [k for k in range(len(theirs)) if free[k] == theirs[k]["qty"] and gap(i, k) <= LINK_MS] if f["qty"] > 1 else []
        orders = {theirs[k].get("order_id") for k in near}
        for ks in (near, *([k for k in near if theirs[k].get("order_id") == o] for o in orders if len(orders) > 1)):
            for a in range(len(ks)):
                n = b = 0
                while n < f["qty"] and a + b < len(ks):
                    n, b = n + theirs[ks[a + b]]["qty"], b + 1
                run = ks[a:a + b]
                if n == f["qty"] and (fit := _fit(f["price"], [theirs[k] for k in run], half)) is not None:
                    runs.append((len({theirs[k].get("order_id") for k in run}), fit, way * run[0] if way else sum(gap(i, k) for k in run), run))
        if runs:
            for k in min(runs)[3]:
                want[i], free[k], apart = want[i] - free[k], 0, apart + gap(i, k) * free[k]
                got.append((i, k))
    pairs = [(i, k) for i in mine for k in range(len(theirs))[::way or 1] if gap(i, k) <= LINK_MS and abs(theirs[k]["price"] - ours[i]["price"]) <= half]
    for i, k in pairs if way else sorted(pairs, key=lambda p: gap(*p)):
        if n := min(want[i], free[k]):
            want[i], free[k], apart = want[i] - n, free[k] - n, apart + gap(i, k) * n
            got.append((i, k))
    return want, apart, got


def _fit(price: float, parts: list[dict], half: float) -> int | None:
    """Whether an order's one price is that of its parts (0), their average (1) or the last one's (2)."""
    average = sum(f["qty"] * f["price"] for f in parts) / sum(f["qty"] for f in parts)
    return 0 if all(abs(f["price"] - price) <= half for f in parts) else 1 if abs(average - price) <= half else 2 if abs(parts[-1]["price"] - price) <= half else None


def still_count(fills: list[dict], theirs: list[dict], ours: list[dict]) -> list[dict]:
    """Which of Jigsaw's known points (ours) still count beside NinjaTrader's (theirs), given the fills that count. All of
    one account and contract. One is left out when the position these give is the point's at any moment within LINK_MS of
    it: they agree, only the clocks differ. Else a fill is missing from both, and it counts from its time on. A flat one that
    agrees at its very time is kept: it changes no trade, and says from where on the fills of one held for long are needed
    (Store.from_flat; NinjaTrader's own does while it is on)."""
    events = sorted([(f["ts"], 0, f["side"] * f["qty"]) for f in fills] + [(p["ts"], 1, p["qty"]) for p in theirs]
                    + [(p["ts"], 2, i) for i, p in enumerate(ours)])
    move = lambda pos, e: pos + e[2] if e[1] == 0 else e[2]
    pos, keep, steps = 0, [], []   # steps: (ts, the position from there on)
    for n, e in enumerate(events):
        if e[1] < 2:
            pos = move(pos, e)
            steps.append((e[0], pos))
            continue
        p, near, i = ours[e[2]], {pos}, len(steps)
        if pos == p["qty"] == 0:
            keep.append(p)
            continue
        while i and steps[i - 1][0] >= p["ts"] - LINK_MS:
            i -= 1
            near.add(steps[i - 1][1] if i else 0)
        ahead = pos
        for j in range(n + 1, len(events)):
            if events[j][0] > p["ts"] + LINK_MS:
                break
            if events[j][1] < 2:
                ahead = move(ahead, events[j])
                near.add(ahead)
        if p["qty"] not in near:
            keep.append(p)
            pos = p["qty"]
            steps.append((p["ts"], pos))
    return keep
