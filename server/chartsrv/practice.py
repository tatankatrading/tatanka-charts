"""Practice trading in bar replay: the rules a practice order fills by. Only the rules: no database, no clock of its own
(practice_service.py reads the bars and trades, keeps the runs and answers the page).

Every price in here is a whole number of ticks. An order sees only data from after it was placed (`live`). Where trades
are stored they decide, one by one, in the order they came (Engine.trade); a minute without them is walked price by price
along four ways through its open, high, low and close, and the one worth least counts (Engine.minute), marked on the fill
where another way would have filled otherwise. So a result can be worse than the market would have given, not better.

A book is one symbol of a run, plain data (kept as JSON): the position (`qty` signed, `cost` in ticks), its one stop and
one target, the working orders as placed, and what the engine needs to go on from: the last price and its time, its
session, the last fill's time, the trade's number and whether it was placed where the chart had already shown what came
next (`seen`: 1 seen before, 2 today's session)."""
import copy
import math

from . import sessions

MIN = 60_000
INSIDE = 30_000          # a fill inside a minute with no usable trades: stamped at its middle
ROLL_STEP = 0.002        # a step this big over a break, in the days a contract can roll: maybe a roll

SEEN = {1: "seen before", 2: "today's session"}
STOP_ASSUMED, ORDER_ASSUMED, ROLLED, MAYBE_ROLL, WENT_BACK = ("stop assumed", "order assumed", "closed at the roll", "maybe a roll",
                                                              "closed by going back")

# What each future starts with, until set in the Practice settings: commission a contract and side, all in (NinjaTrader's
# Free plan, August 2026), slippage in ticks (market orders, stop orders), and the stop's and target's distance in ticks.
COMMISSION = {**dict.fromkeys(("ES", "NQ", "RTY", "YM", "EMD", "NKD"), 2.87), **dict.fromkeys(("MES", "MNQ", "M2K", "MYM"), 0.94),
              **dict.fromkeys(("MCL", "MGC", "SIL", "MHG"), 1.20), **dict.fromkeys(("M6E", "MBT", "MET"), 1.00)}
COMMISSION_ELSE = 3.10
SLIP = {**dict.fromkeys(("NQ", "MNQ", "RTY", "M2K", "GC", "MGC", "SI", "SIL"), (2, 2)), **dict.fromkeys(("CL", "MCL", "NG"), (1, 2))}
EXITS = {**dict.fromkeys(("NQ", "MNQ"), (100, 200)), **dict.fromkeys(("GC", "MGC"), (50, 100)),
         **dict.fromkeys(("RTY", "M2K", "YM", "MYM"), (40, 80))}


def starts(symbol: str) -> dict:
    """The starting values of a symbol's Practice settings."""
    sym = symbol.upper()
    slip, stop_slip = SLIP.get(sym, (1, 1))
    stop, target = EXITS.get(sym, (20, 40))
    return {"commission": COMMISSION.get(sym, COMMISSION_ELSE), "slip": slip, "stop_slip": stop_slip, "qty": 1, "stop": stop,
            "target": target, "stop_on": True, "target_on": False, "unit": "pts"}


# ---- what the replay has shown (hindsight) ---------------------------------------------------------------------------------
def add_span(spans: list, lo: int, hi: int) -> list:
    """The spans of time shown, with lo to hi put in: in time order, those that touch joined."""
    out = []
    for a, z in sorted([*((int(a), int(z)) for a, z in spans), (int(lo), int(hi))]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], z))
        else:
            out.append((a, z))
    return out


def seen_at(spans: list, at: int) -> tuple[bool, int | None]:
    """An order at `at` was placed where later bars of that session had been shown already, and until when they reach (None:
    to the session's end, or not seen)."""
    end = sessions.next_session_start(sessions.session_start(at))
    his = [hi for lo, hi in spans if hi > at and lo < end]
    if not his:
        return False, None
    return True, (max(his) if max(his) < end else None)


# ---- the book and its orders ------------------------------------------------------------------------------------------------
def new_book() -> dict:
    return {"qty": 0, "cost": 0.0, "stop": None, "target": None, "orders": [], "last": None, "last_ts": None, "sess": None,
            "ts": 0, "trade": 0, "seen": 0, "flat_at": None, "maybe_roll": False}


def avg(b: dict) -> float | None:
    """The average cost of what is held, in ticks: adds average in, partial exits leave it."""
    return b["cost"] / abs(b["qty"]) if b["qty"] else None


def order(oid: int, side: int, kind: str, qty: int, live: int, price: int | None = None, exit_: bool = False, sl: int | None = None,
          tp: int | None = None, last: int | None = None, seen: int = 0, name: str | None = None, flip: int | None = None) -> dict:
    """live: the first ms whose trades it may use. sl, tp: the stop and target it brings, in ticks from its fill. exit_: it
    only takes out what is held, and goes when flat. fresh: a limit already through the market when placed (or at a
    session's first trade): it fills at the market's price, not its own. flip: Reverse, to so many on its own side: what it
    trades is worked out when it fills (a stop, a target or an older order can take the same trade before it)."""
    fresh = kind == "limit" and (last is None or (price - last) * side > 0)
    return {"id": oid, "side": side, "type": kind, "qty": qty, "price": price, "exit": exit_, "sl": sl, "tp": tp, "live": live,
            "fresh": fresh, "seen": seen, "flip": flip, "name": name or f"{'Buy' if side > 0 else 'Sell'} {kind}"}


def breakeven(b: dict) -> int:
    """The tick at which the position is out for nothing lost, before costs."""
    a = avg(b)
    return math.ceil(a - 1e-9) if b["qty"] > 0 else math.floor(a + 1e-9)


def _way_of(b: dict) -> int:
    return 1 if b["qty"] > 0 else -1


def add_mark(f: dict, text: str) -> None:
    if text not in f["mark"].split("; "):
        f["mark"] = "; ".join(x for x in (f["mark"], text) if x)


class Engine:
    """Moves a book through trades and minutes and keeps the fills it makes. cfg: slip and stop_slip (ticks), touch (a limit
    fills when its price trades; else price must trade through it), rolls (the known contract rolls, ms) and roll_day(ts):
    the contract can have rolled in the session of ts."""

    def __init__(self, book: dict, cfg: dict):
        self.b, self.cfg, self.fills = book, cfg, []
        self.dropped = []   # (why: "roll", "flat" or "flip", how many): orders cancelled on the way, not by you
        self.range = None   # (low, high) of a minute being walked

    # ---- one fill ------------------------------------------------------------------------------------------------------------
    def _fill(self, side: int, qty: int, k: int, ts: int, kind: str, basis: str, o: dict | None = None, name: str = "",
              mark: str = "", placed: int | None = None) -> None:
        """Closing first, then opening: a reversal is two fills, so each belongs to one trade."""
        b, left, at = self.b, qty, ts
        while left:
            closing = bool(b["qty"]) and (b["qty"] > 0) != (side > 0)
            take = min(left, abs(b["qty"])) if closing else left
            assumed = closing and kind == "stop" and self._held() and self._also()
            ts = b["ts"] = max(ts, b["ts"] + 1)   # each fill its own ms, in the order made: a journal can't reorder them
            opened = not b["qty"]
            if opened:
                b.update(trade=b["trade"] + 1, seen=0, maybe_roll=False)
            if o:   # any order of a trade placed where the chart had shown what came next marks the trade
                b["seen"] = max(b["seen"], o["seen"])
            f = {"ts": ts, "side": side, "qty": take, "k": k, "kind": kind, "name": name or (o["name"] if o else kind),
                 "basis": basis, "mark": "", "trade": b["trade"], "seen": b["seen"], "order": o["id"] if o else None, "opened": opened,
                 "placed": o["live"] if o else at if placed is None else placed}
            for m in (SEEN.get(b["seen"]) if opened else None, STOP_ASSUMED if assumed else None, mark,
                      MAYBE_ROLL if b["maybe_roll"] else None):
                if m:
                    add_mark(f, m)
            b["maybe_roll"] = False
            self.fills.append(f)
            if closing:
                b["cost"] -= avg(b) * take
                b["qty"] += side * take
                if not b["qty"]:
                    b.update(cost=0.0, stop=None, target=None, seen=0, maybe_roll=False)
                    b["orders"] = [x for x in b["orders"] if not x["exit"] or x is o]
            else:
                b["qty"] += side * take
                b["cost"] += k * take
                if o and b["stop"] is None and o["sl"]:
                    b["stop"] = {"k": k - side * o["sl"], "live": at}   # tried from the next trade on: trade() is past it
                if o and b["target"] is None and o["tp"]:
                    b["target"] = {"k": k + side * o["tp"], "live": at, "fresh": False}
            left -= take
        b["orders"] = [x for x in b["orders"] if x is not o]

    def _through(self, side: int, k: int, limit: int) -> bool:
        return (limit - k) * side >= (0 if self.cfg.get("touch") else 1)

    def _out(self, k: int, ts: int, kind: str, basis: str, name: str, mark: str = "") -> None:
        """All orders gone and the position out at the market: k less the slippage."""
        b = self.b
        if b["orders"] and kind in ("roll", "flat"):
            self.dropped.append((kind, len(b["orders"])))
        b["orders"], b["flat_at"] = [], None
        if b["qty"]:
            d = _way_of(b)
            self._fill(-d, abs(b["qty"]), k - d * self.cfg["slip"], ts, kind, basis, name=name, mark=mark)

    # ---- between two trades: a contract roll, a close that no trade came for ---------------------------------------------------
    def _before(self, ts: int, k: int | None = None) -> None:
        """What happened between the last trade and the one at ts (its price k: None for a minute, or no trade yet)."""
        b = self.b
        last, was = b["last_ts"], b["last"]
        if last is None or was is None:
            return
        if any(last < r <= ts for r in self.cfg.get("rolls") or ()):   # the stored prices step there: another contract
            self._out(was, last + 1, "roll", "last", "Roll", ROLLED)
            return
        if b["flat_at"] is not None and self._gone_by(ts):
            self._out(was, last + 1, "flat", "last", "Close at the close")
        if k is not None and b["qty"] and b["sess"] is not None and abs(k - was) >= abs(was) * ROLL_STEP \
                and sessions.session_start(ts) != b["sess"] and self.cfg.get("roll_day") and self.cfg["roll_day"](ts):
            b["maybe_roll"] = True

    def _gone_by(self, at: int) -> bool:
        """The session a close was due in is over at `at`, with no trade left in it to close on."""
        return at >= sessions.next_session_start(sessions.session_start(self.b["flat_at"]))

    # ---- one print: a trade, or a minute's open ----------------------------------------------------------------------------------
    def trade(self, ts: int, k: int, basis: str = "trade") -> None:
        """In this order: the position's stop, its target, a close due, then the other orders as placed."""
        b, slip = self.b, self.cfg["slip"]
        self._before(ts, k)
        s = sessions.session_start(ts)
        if b["sess"] is not None and s != b["sess"]:   # the market opened past a resting limit: its price is the market's
            for o in b["orders"]:
                o["fresh"] = o["type"] == "limit"
            if b["target"]:
                b["target"]["fresh"] = True
        b["sess"] = s
        if b["qty"]:
            d, st, tg = _way_of(b), b["stop"], b["target"]
            if st and ts >= st["live"] and (st["k"] - k) * d >= 0:
                self._fill(-d, abs(b["qty"]), k - d * self.cfg["stop_slip"], ts, "stop", basis, name="Stop", placed=st["live"])
            elif tg and ts >= tg["live"]:
                if not self._held() and self._through(-d, k, tg["k"]):
                    at = d * max(d * tg["k"], d * (k - d * slip)) if tg["fresh"] else tg["k"]
                    self._fill(-d, abs(b["qty"]), at, ts, "target", basis, name="Target", placed=tg["live"])
                tg["fresh"] = False
        if b["flat_at"] is not None and ts >= b["flat_at"]:
            self._out(k, ts, "flat", basis, "Close at the close")
        for o in list(b["orders"]):
            if ts < o["live"] or not any(o is x for x in b["orders"]) or (o["exit"] and o["type"] == "limit" and self._held()):
                continue
            self._try(o, ts, k, basis)
            o["fresh"] = False
        b["last"], b["last_ts"] = k, max(ts, b["last_ts"] or 0)

    def _try(self, o: dict, ts: int, k: int, basis: str) -> None:
        side = o["side"]
        if o["type"] == "market":
            at = k + side * self.cfg["slip"]
        elif o["type"] == "stop":
            if (k - o["price"]) * side < 0:
                return
            at = k + side * self.cfg["stop_slip"]
        else:
            if not self._through(side, k, o["price"]):
                return
            at = side * min(side * o["price"], side * (k + side * self.cfg["slip"])) if o["fresh"] else o["price"]
        qty = min(o["qty"], abs(self.b["qty"])) if o["exit"] else o["qty"]
        if o.get("flip"):
            qty = o["flip"] - side * self.b["qty"]   # out of what is held now, or in from flat, to its size
            if qty <= 0:   # an older order has turned the position already
                self.b["orders"] = [x for x in self.b["orders"] if x is not o]
                self.dropped.append(("flip", 1))
                return
        self._fill(side, qty, at, ts, o["type"], basis, o)

    # ---- a minute with no usable trades: its open as a trade, then the worst of four ways through its high and low ------------------
    def minute(self, m: int, o_: int, h: int, lo: int, c_: int) -> None:
        """To the low first, or to the high first; each also with a dip: after every entry, first to the position's stop when
        that lies in the minute's range. The way worth least at the minute's close counts; of two worth the same, the one
        that holds more (it can still turn). Marked where another way fills otherwise."""
        self.trade(m, o_, "open")
        ways = [self._way(m, o_, legs, h, lo, dip) for dip in (False, True) for legs in ((lo, h, c_), (h, lo, c_))]
        ways.sort(key=lambda e: (sum(-f["side"] * f["qty"] * f["k"] for f in e.fills) + e.b["qty"] * c_, -abs(e.b["qty"])))
        got = ways[0]

        def key(f):
            return f["side"], f["qty"], f["k"], f["kind"], f["order"]
        a = [key(f) for f in got.fills]
        b = next((x for x in ([key(f) for f in e.fills] for e in ways[1:]) if x != a), None)
        if b is not None and a:   # the order of things inside the minute decides: say so on the fill it changes
            first = next((i for i, x in enumerate(a) if x not in b), next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), len(a) - 1))
            stop = next((f for f in got.fills if f["kind"] == "stop" and f["order"] is None and key(f) not in b), None)
            if stop:
                add_mark(stop, STOP_ASSUMED)
            elif not any(x in f["mark"] for f in got.fills for x in (STOP_ASSUMED, ORDER_ASSUMED)):
                add_mark(got.fills[first], ORDER_ASSUMED)
        self.b.clear()
        self.b.update(got.b)
        self.fills += got.fills
        self.dropped += got.dropped
        self.b["last"], self.b["last_ts"] = c_, m + MIN - 1

    def _way(self, m: int, o_: int, legs: tuple, h: int, lo: int, dip: bool) -> "Engine":
        """The minute walked from its open to each price of legs in turn, stopping only where something fills."""
        e = Engine(copy.deepcopy(self.b), self.cfg)
        e.range, p, way = (lo, h), o_, list(legs)
        e.trade(m + INSIDE, p, "minute")   # what the open was too early for (an order placed in its own millisecond)
        while way:
            to = way[0]
            k = e._next(p, to, 1 if to > p else -1) if to != p else None
            if k is None:
                p = way.pop(0)
                continue
            qty, trade = abs(e.b["qty"]), e.b["trade"]
            e.trade(m + INSIDE, k, "minute")
            p = k
            if dip and e._held() and (e.b["trade"] != trade or abs(e.b["qty"]) > qty) and way[0] != e.b["stop"]["k"]:
                way.insert(0, e.b["stop"]["k"])
        return e

    def _next(self, p: int, to: int, d: int) -> int | None:
        """The next price from p (left out) to `to` (included), going d, at which an order, the stop or the target fills."""
        best = None
        for up, k in self._marks():   # up: fills at k or above; else at k or below
            at = (max(p + 1, k) if up else p + 1) if d > 0 else (min(p - 1, k) if not up else p - 1)
            if (to - at) * d < 0 or not (at >= k if up else at <= k):
                continue
            if best is None or (best - at) * d > 0:
                best = at
        return best

    def _marks(self):
        b, thru, held = self.b, 0 if self.cfg.get("touch") else 1, self._held()
        if b["qty"]:
            d = _way_of(b)
            if b["stop"]:
                yield d < 0, b["stop"]["k"]
            if b["target"] and not held:
                yield d > 0, b["target"]["k"] + d * thru
        for o in b["orders"]:
            if o["type"] == "market" or (held and o["exit"] and o["type"] == "limit"):
                continue
            side = o["side"]
            yield (side > 0, o["price"]) if o["type"] == "stop" else (side < 0, o["price"] - side * thru)

    def _held(self) -> bool:
        """In a minute without trades, with the position's stop in its range: its target and exit limits do not fill."""
        b, r = self.b, self.range
        return bool(r and b["qty"] and b["stop"] and (r[0] <= b["stop"]["k"] if b["qty"] > 0 else r[1] >= b["stop"]["k"]))

    def _also(self) -> bool:
        """A target or an exit limit of the position was in this minute's range as well."""
        b, r = self.b, self.range
        d, t = _way_of(b), 0 if self.cfg.get("touch") else 1
        ks = [b["target"]["k"]] if b["target"] else []
        ks += [o["price"] for o in b["orders"] if o["exit"] and o["type"] == "limit"]
        return any(r[1] >= k + t if d > 0 else r[0] <= k - t for k in ks)

    # ---- from one replay clock to the next ---------------------------------------------------------------------------------------
    def busy(self) -> bool:
        return bool(self.b["qty"] or self.b["orders"])

    def _roll_in(self, z: int) -> bool:
        return self.b["last_ts"] is not None and any(self.b["last_ts"] < r < z for r in self.cfg.get("rolls") or ())

    def touched(self, m: int, h: int, lo: int) -> bool:
        """Something can happen in this minute: its trades are looked at, not its bar alone."""
        b = self.b
        if b["sess"] is None or sessions.session_start(m) != b["sess"]:
            return True   # a session's first minute: gaps
        if (b["flat_at"] is not None and b["flat_at"] < m + MIN) or self._roll_in(m + MIN):
            return True
        if b["qty"]:
            d = _way_of(b)
            for p, side in ((b["stop"], -d), (b["target"], d)):
                if p and (lo <= p["k"] if side < 0 else h >= p["k"]):
                    return True
        for x in b["orders"]:
            if x["type"] == "market":
                return True
            falling = (x["type"] == "limit") == (x["side"] > 0)   # fills as price falls: buy limit, sell stop
            if lo <= x["price"] if falling else h >= x["price"]:
                return True
        return False

    def run(self, start: int, to: int, bars, trades) -> list[dict]:
        """From clock `start` to clock `to`. bars: (m, open, high, low, close) of the stored minutes that touch it, oldest first;
        trades(a, z): the stored trades in [a, z), oldest first, as (ts, price). A part of a minute (the clock inside it)
        uses trades only: its bar would show what comes after the clock."""
        b = self.b
        for m, o_, h, lo, c_ in bars:
            if not self.busy():
                break
            a, z = max(m, start), min(m + MIN, to)
            if a >= z:
                continue
            whole = a == m and z == m + MIN
            if whole and not self.touched(m, h, lo):
                for x in b["orders"]:
                    x["fresh"] = False
                if b["target"]:
                    b["target"]["fresh"] = False
                b["last"], b["last_ts"] = c_, m + MIN - 1
                continue
            ts = trades(a, z)
            if whole and not (ts and min(k for _, k in ts) <= lo and max(k for _, k in ts) >= h):
                if self._roll_in(z):   # the roll is somewhere in this bar: out at the price before it
                    self._before(z - 1)
                    continue
                self.minute(m, o_, h, lo, c_)
                continue
            for t, k in ts:
                self.trade(t, k)
        if b["flat_at"] is not None and self.busy() and b["last"] is not None and self._gone_by(to):
            self._out(b["last"], b["last_ts"] + 1, "flat", "last", "Close at the close")
        if not self.busy():
            b["flat_at"] = None   # nothing left to close: an order of the next session is not its business
        return self.fills

    def end(self, clock: int, name: str = "Run ended", mark: str = "") -> list[dict]:
        """The run ends (going back, the data's end): out at the last price shown, with slippage; its orders gone."""
        if self.b["qty"] and self.b["last"] is not None:
            self._out(self.b["last"], clock - 1, "end", "last", name, mark)
        self.b["orders"] = []
        return self.fills
