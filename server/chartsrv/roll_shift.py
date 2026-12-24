"""Drawn lines across a contract roll ("Roll shift" on the chart; docs/CHARTS.md, Contract rolls and drawn lines).

Stored bars are not adjusted: a future's history is each contract's own, so at a roll its chart steps by the spread
between the contracts, and a line drawn on the old contract's prices sits that far from where the same level trades
on the new one. At each roll (Market.on_contract) the future gets a record here, and its charts offer to move the lines
drawn before it. Nothing moves until it is asked for, and the last move of each future can be undone.

The spread is the new contract's close minus the old one's, the session that ended before the roll, from TWS's daily
bars when it is connected (as the roll's own volume check reads them); otherwise it is typed in the dialog.

Two ways to move a line:
- full: by the spread. Where a back-adjusted chart puts it, and where a position held over the roll now breaks even.
- index (equity index futures, CARRY): by the spread less the old contract's premium over its index on the day the
  line was drawn. A future trades over its index by its carry to expiry, which shrinks to nothing at expiry, so a line
  drawn just after the roll before was about as far over the index as the new contract is now and moves little, and
  one drawn in the roll's week moves about the whole spread. The premium is taken as falling evenly, from the spread
  one quarter before the old contract's expiry to nothing at it; the day a line was drawn is its earliest point.

The old lines can be kept, faded (dotted) and locked, in a group of their own ("roll 12-26"), to see which of the two
price respects. Lines, rays, rectangles, trend lines, channels, pitchforks and fibs are ticked by default; text, callouts,
arrows, paths, ellipses, brush and highlighter strokes, positions and price ranges are listed unticked (they mark
something on the old bars); vertical lines and date ranges have no price and are left out, and so are range volume
profiles: their prices come from the data (range_vp.py: Shift at roll). A drawing changed after the roll is listed unticked: it may have been drawn on the new prices."""
import logging
import time
from dataclasses import dataclass, replace
from datetime import date, timedelta

from . import sessions
from .watchlists import contract_month

log = logging.getLogger(__name__)

SETTING = "roll_shift"   # {root: record}: each future's last roll and what was done about its drawn lines
# Equity index futures: a quarterly cycle and a carry over the index that falls to nothing at expiry (the index way)
CARRY = {"ES", "MES", "NQ", "MNQ", "RTY", "M2K", "YM", "MYM", "EMD", "NKD"}
TICKED = {"hline", "hray", "rect", "trend", "channel", "fib", "fibext", "pitchfork"}
UNTICKED = {"text", "arrow", "long", "short", "prange",   # listed, not ticked: they mark the old bars
            "ellipse", "callout", "path", "brush", "highlight"}
NO_PRICE = {"vline", "drange", "frvp"}
FREEHAND = {"brush", "highlight"}   # strokes: their points between ticks stay between them
LISTED = 4                          # a drawing of more points than this is listed by its highest and lowest price
GROUP_PREFIX = "roll "
METHODS = ("full", "index")
DAY_MS = 86_400_000
SINCE_DAYS = 30          # a future that isn't an equity index, and no roll before recorded: its old contract's bars
                         # are taken as the last 30 days before the roll (profiles and TPO, BarShift)
RETRY_DAYS = 14          # a roll's spread is asked of TWS again (each minute while it isn't connected) this long
RETRY_S = 60             # how often the loop looks
NO_ANSWER_S = 900        # after TWS answered without both closes, or not in time: asked again this much later


def now_ms() -> int:
    return int(time.time() * 1000)


def third_friday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(4 - first.weekday()) % 7 + 14)


def month_of(contract: str | None) -> tuple[str, int, int] | None:
    """(root, year, month) of a contract as NinjaTrader names it ("ES 03-27", "ES MAR27"), or None."""
    cm = contract_month(contract) if contract else None
    return (cm[0], int(cm[1][:4]), int(cm[1][4:])) if cm else None


def other_month(contract: str, ts: int, chart: str | None, rolled: int) -> bool:
    """Whether a fill is of another contract month than the bars its chart has at its time (they are not adjusted at a roll).
    chart: the contract charted now, since `rolled` (ms; 0: no roll noted). Before that only the month charted now, or a
    later one, is known to be wrong: what was charted then is not kept."""
    a, b = contract_month(contract), contract_month(chart)
    if a is None or b is None:
        return False
    return a[1] > b[1] if not rolled else a[1] != b[1] if ts >= rolled else a[1] >= b[1]


def label(contract: str | None) -> str:
    """The contract's month as the chart says it: "ES 03-27" -> "03-27"."""
    got = month_of(contract)
    return f"{got[2]:02d}-{got[1] % 100:02d}" if got else (contract or "")


def expiry(contract: str | None) -> date | None:
    """An equity index future's expiry, the third Friday of its month; None for any other."""
    got = month_of(contract)
    return third_friday(got[1], got[2]) if got and got[0] in CARRY else None


def previous(contract: str | None) -> str | None:
    """The quarterly contract before an equity index future's ("ES 03-27" -> "ES 12-26"), in the same naming."""
    got = month_of(contract)
    if not got or got[0] not in CARRY or got[2] % 3:
        return None
    y, mo = (got[1], got[2] - 3) if got[2] > 3 else (got[1] - 1, 12)
    return f"{got[0]} {mo:02d}-{y % 100:02d}"


def index_way(old: str | None, new: str | None) -> bool:
    """The index way applies: both are equity index contracts of one root, the new one after the old."""
    a, b = expiry(old), expiry(new)
    return a is not None and b is not None and b > a and month_of(old)[0] == month_of(new)[0]


def premium_share(t_ms: float, old: str, new: str) -> float:
    """The share of the spread the old contract was carrying over its index at t_ms: 1 a quarter (the span between
    the two expiries) before its expiry, 0 at it and after; evenly between."""
    a, b = expiry(old), expiry(new)
    span = (b - a).days
    left = (a - sessions.to_ct(int(t_ms)).date()).days
    return min(1.0, max(0.0, left / span))


def ended_day(at: int) -> date:
    """The trade date of the session that ended before a roll at `at` (in the break, a weekend, or the first moments
    of the next session)."""
    t = at if not sessions.is_open(at) else sessions.session_start(at) - 1
    return sessions.to_ct(sessions.last_close(t)).date()


def formed(d: dict) -> float:
    """When a drawing was drawn, as near as it says: its earliest point."""
    return min(p["t"] for p in d["pts"])


def record_of(store, root: str) -> dict | None:
    got = store.get_setting(SETTING, {}) or {}
    r = got.get(root) if isinstance(got, dict) else None
    return r if isinstance(r, dict) else None


def put_record(store, root: str, r: dict | None):
    got = store.get_setting(SETTING, {}) or {}
    got = dict(got) if isinstance(got, dict) else {}
    if r is None:
        got.pop(root, None)
    else:
        got[root] = r
    store.set_setting(SETTING, got)


def new_record(old: str, new: str, at: int, prev_at: int | None = None) -> dict:
    r = {"from": old, "to": new, "at": int(at), "day": ended_day(at).isoformat(), "spread": None, "source": None,
         "state": "pending"}
    if prev_at:
        r["prev_at"] = int(prev_at)   # the roll before: when the old contract began to be charted
    return r


def since_of(r: dict) -> int:
    """When the old contract began to be charted: the roll before (recorded), else, for an equity index future, the
    17:00 open a week before the expiry of the contract before it (CME's roll, the Thursday 8 days before), else
    SINCE_DAYS before the roll."""
    if r.get("prev_at"):
        return int(r["prev_at"])
    before = expiry(previous(r["from"]))
    if before is not None:
        return sessions.day_open(before - timedelta(days=7))
    return int(r["at"]) - SINCE_DAYS * DAY_MS


@dataclass(frozen=True)
class BarShift:
    """The old contract's bars moved onto the new one's prices, for the profiles and TPO that ask for it (Shift At
    Roll, on by default): every 1-minute bar from `since` (the old contract's first) to `at` (the roll), up by the
    roll's spread. A profile period that began before `since` holds an older contract's bars too and is left as it
    is (vp_service), so no period gets a step inside it that it didn't have."""
    since: int
    at: int
    spread: float

    def key(self) -> tuple:
        return ("roll", self.since, self.at, self.spread)

    def covers(self, t: int) -> bool:
        return self.since <= t < self.at

    def seen(self, until: int | None) -> bool:
        """Whether a moment is on the new contract (None: now). Bar replay's clock before the roll replays the old
        contract's own prices: nothing to move."""
        return until is None or until >= self.at

    def bars(self, bars, eligible=None):
        """The bars with the old contract's moved up by the spread; eligible(t) narrows which (a period's start)."""
        s = self.spread
        for b in bars:
            if self.since <= b.t < self.at and (eligible is None or eligible(b.t)):
                yield replace(b, o=b.o + s, h=b.h + s, l=b.l + s, c=b.c + s)
            else:
                yield b


def bar_shift(store, root: str) -> BarShift | None:
    """The future's last roll as a BarShift, once its spread is known (TWS's closes, typed, or used to move lines)."""
    r = record_of(store, root)
    if r is None or not isinstance(r.get("spread"), (int, float)) or isinstance(r.get("spread"), bool) or not r["spread"]:
        return None
    since, at = since_of(r), int(r["at"])
    return BarShift(since, at, float(r["spread"])) if since < at else None


def shift_of(d: dict, r: dict, method: str, spread: float, rnd) -> float:
    """How far one drawing moves: the spread, or (the index way) the spread less the old contract's premium the day
    it was drawn. rnd: the future's tick rounding."""
    if method == "index" and index_way(r["from"], r["to"]):
        return rnd(spread * (1 - premium_share(formed(d), r["from"], r["to"])))
    return rnd(spread)


def is_copy(d: dict) -> bool:
    """An old line kept at a roll (a copy in a "roll ..." group), never moved again."""
    return str(d.get("style", {}).get("group") or "").startswith(GROUP_PREFIX)


def rows(drawings: list[dict], r: dict, method: str, spread: float | None, rnd) -> list[dict]:
    """The drawings a roll can move, each with whether it is ticked by default, when it was drawn, and its prices
    before and after (after: None without a spread)."""
    out = []
    for d in drawings:
        if d["type"] in NO_PRICE or is_copy(d):
            continue
        before = [p["p"] for p in d["pts"]]
        if len(before) > LISTED:
            before = [max(before), min(before)]
        if d["type"] in FREEHAND:
            before = [rnd(p) for p in before]
        shift = shift_of(d, r, method, spread, rnd) if spread is not None else None
        out.append({"id": d["id"], "type": d["type"], "text": str(d.get("style", {}).get("text") or "")[:80],
                    "formed": formed(d), "updated": d.get("updated"),
                    "ticked": d["type"] in TICKED and int(d.get("updated") or 0) < r["at"],
                    "alert": bool(d.get("alert", {}).get("on")), "shift": shift,
                    "before": before, "after": None if shift is None else [rnd(p + shift) for p in before]})
    out.sort(key=lambda x: -max(x["before"]))
    return out


def moved(d: dict, shift: float, rnd) -> dict:
    """The drawing with every point shift higher (rnd: on the future's ticks; a stroke's points where they were drawn,
    or it would come out stepped)."""
    on = (lambda p: round(p, 10)) if d["type"] in FREEHAND else rnd
    return {**d, "pts": [{**p, "p": on(p["p"] + shift)} for p in d["pts"]], "updated": now_ms()}


def copy_id(drawing_id: str, old: str) -> str:
    got = month_of(old)
    tag = f"{got[1] % 100:02d}{got[2]:02d}" if got else "old"
    return f"{drawing_id[:33]}-r{tag}"


def kept_copy(d: dict, old: str) -> dict:
    """The old line kept: dotted, thin, locked, no alert, in the roll's group, its label naming the old contract."""
    style = {**d.get("style", {}), "dash": "dotted", "locked": True, "group": (GROUP_PREFIX + label(old))[:20]}
    if "width" in style:
        style["width"] = 1
    if "fillOpacity" in style:
        style["fillOpacity"] = min(int(style["fillOpacity"]), 5)
    text = str(style.get("text") or "")
    style["text"] = (f"{text} ({label(old)})" if text else label(old))[:500]
    return {**d, "id": copy_id(d["id"], old), "style": style, "alert": {"on": False, "direction": "cross", "repeat": False},
            "updated": now_ms()}


def apply(store, root: str, drawings: list[dict], ids: list[str], method: str, spread: float, keep: bool, rnd,
          put, delete) -> dict:
    """Moves the drawings asked for (ids) and records it. put(d) / delete(id): write a drawing as the API does (its
    alert kept in step, every chart told). Returns the record."""
    r = record_of(store, root)
    if r is None:
        raise ValueError(f"no roll recorded for {root}")
    if r.get("state") == "moved":
        raise ValueError("this roll's lines were moved already: undo it first")
    if method not in METHODS:
        raise ValueError(f"method is one of {', '.join(METHODS)}")
    if method == "index" and not index_way(r["from"], r["to"]):
        raise ValueError(f"the index way is for equity index futures; {root} moves by the spread")
    if not isinstance(spread, (int, float)) or isinstance(spread, bool) or abs(spread) > 1e6 or spread != spread:
        raise ValueError("the spread is a number")
    by_id = {d["id"]: d for d in drawings}
    want = [by_id[i] for i in dict.fromkeys(ids) if i in by_id and by_id[i]["type"] not in NO_PRICE and not is_copy(by_id[i])]
    lines, copies = {}, []
    existing = set(by_id)
    for d in want:
        shift = shift_of(d, r, method, spread, rnd)
        if keep:
            c = kept_copy(d, r["from"])
            if c["id"] not in existing:
                put(c)
                copies.append(c["id"])
                existing.add(c["id"])
        put(moved(d, shift, rnd))
        lines[d["id"]] = {"before": [p["p"] for p in d["pts"]], "shift": shift}
    r = {**r, "state": "moved", "spread": float(spread),
         "moved": {"at": now_ms(), "method": method, "spread": float(spread), "keep": bool(keep), "lines": lines,
                   "copies": copies}}
    put_record(store, root, r)
    log.info("%s: %d drawn lines moved for the roll from %s to %s (%s, spread %s)", root, len(lines), r["from"], r["to"],
             method, spread)
    return r


def undo(store, root: str, drawings: list[dict], put, delete) -> dict:
    """Puts the lines of the last move back where they were (their points only: a colour changed since stays) and
    deletes the old lines it kept. The roll is offered again."""
    r = record_of(store, root)
    if r is None or r.get("state") != "moved" or not isinstance(r.get("moved"), dict):
        raise ValueError(f"no move to undo for {root}")
    by_id = {d["id"]: d for d in drawings}
    for i, info in r["moved"].get("lines", {}).items():
        d = by_id.get(i)
        before = info.get("before") if isinstance(info, dict) else None
        if d is None or not isinstance(before, list) or len(before) != len(d["pts"]):
            continue   # deleted since, or redrawn as another shape
        put({**d, "pts": [{**p, "p": float(b)} for p, b in zip(d["pts"], before)], "updated": now_ms()})
    for i in r["moved"].get("copies", []):
        if i in by_id:
            delete(i)
    r = {k: v for k, v in r.items() if k != "moved"}
    r["state"] = "pending"
    put_record(store, root, r)
    log.info("%s: the roll's move undone", root)
    return r


def skip(store, root: str, spread: float | None = None) -> dict:
    """Not moving this roll's lines: the charts stop offering it (Roll shift on the drawings list still opens it). A
    spread typed is kept: the profiles and TPO use it."""
    r = record_of(store, root)
    if r is None:
        raise ValueError(f"no roll recorded for {root}")
    if r.get("state") == "moved":
        raise ValueError("this roll's lines were moved already: undo it first")
    r = {**r, "state": "skipped", **({"spread": float(spread), "source": "typed"} if spread is not None else {})}
    put_record(store, root, r)
    return r


def set_spread(store, root: str, spread: float, source: str) -> dict | None:
    """The spread found for the roll (TWS) or typed; kept so the dialog opens with it. A moved roll keeps its own, and
    one found by TWS never replaces one typed while it was asking."""
    r = record_of(store, root)
    if r is None or r.get("state") == "moved" or (source == "tws" and r.get("spread") is not None):
        return r
    r = {**r, "spread": float(spread), "source": source}
    r.pop("why", None)
    put_record(store, root, r)
    return r


def wants_spread(r: dict | None) -> bool:
    """A roll whose spread TWS is still asked for: none found or typed, and its lines not moved."""
    return r is not None and r.get("spread") is None and r.get("state") != "moved"


class RollShift:
    """The market hub's part: a record at each roll, and the spread from TWS when it can say (asked again each minute
    until it does: TWS often connects after the server starts, or after the roll)."""

    def __init__(self, market):
        self.m = market
        self.running: set = set()
        self.asking: dict = {}       # root -> its task asking TWS now
        self.next_try: dict = {}     # root -> when (ms) to ask again after TWS answered without the spread

    def rolled(self, root: str, old: str, new: str, at: int | None = None):
        at = now_ms() if at is None else at
        before = record_of(self.m.store, root)
        prev_at = before["at"] if before and before.get("to") == old and before.get("at", at) < at else None
        put_record(self.m.store, root, new_record(old, new, at, prev_at))
        self.next_try.pop(root, None)
        self.m.broadcast({"type": "roll_shift", "symbol": root})
        self.ask(root)

    def ask(self, root: str):
        """Asks TWS for the spread in the background, unless it is asking already or answered without it lately."""
        import asyncio
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        if root in self.asking or now_ms() < self.next_try.get(root, 0):
            return
        task = loop.create_task(self.find_spread(root))
        self.asking[root] = task
        self.running.add(task)
        task.add_done_callback(self.running.discard)
        task.add_done_callback(lambda _t, k=root: self.asking.pop(k, None))

    def retry(self):
        """Each roll still without a spread, asked of TWS again."""
        got = self.m.store.get_setting(SETTING, {}) or {}
        now = now_ms()
        for root, r in (list(got.items()) if isinstance(got, dict) else ()):
            if isinstance(r, dict) and wants_spread(r) and now - int(r.get("at") or 0) <= RETRY_DAYS * DAY_MS:
                self.ask(root)

    async def run(self):
        import asyncio
        while True:
            await asyncio.sleep(RETRY_S)
            try:
                self.retry()
            except Exception:   # noqa: BLE001  the next minute tries again
                log.exception("roll spread retry failed")

    def spread_changed(self, root: str):
        """A spread found or typed: the profiles and TPO that move the old contract's bars are built again, and the
        charts load them (as after a gap fill)."""
        hc = getattr(self.m, "history_changed", None)
        if hc is not None:
            hc(root)

    def last(self, root: str) -> dict | None:
        """The future's last roll: its record, or one made from what the server knew before this (the roll time the
        gap fill keeps, the contract now and, for an equity index future, the quarter before it)."""
        r = record_of(self.m.store, root)
        if r is not None:
            return r
        from .gapfill import ROLLED
        from .rolls import CHECKS
        at = (self.m.store.get_setting(ROLLED, {}) or {}).get(root)
        now = getattr(self.m, "contracts", {}).get(root)
        if not at or not now:
            return None
        chk = (self.m.store.get_setting(CHECKS, {}) or {}).get(root) or {}
        old = chk.get("from") if isinstance(chk, dict) and chk.get("to") == now else previous(now)
        if not old:
            return None
        r = new_record(old, now, int(at))
        put_record(self.m.store, root, r)
        self.ask(root)
        return r

    def note(self, root: str) -> str:
        """For the roll's message to the alert channels: the drawn lines that can move, if any."""
        n = sum(1 for k in (root, f"{root}1!") for d in self.m.store.list_drawings(k)
                if d.get("type") not in NO_PRICE and not is_copy(d))
        if not n:
            return ""
        return f" {n} drawn {'line' if n == 1 else 'lines'} on the old prices: Roll shift on its chart moves them."

    def _ibkr(self):
        return next((f for f in getattr(self.m, "feed_objs", []) if getattr(f, "name", "") == "ibkr"), None)

    def _why(self, root: str, why: str):
        """Why the spread isn't there yet, for the dialog; logged when it changes."""
        r = record_of(self.m.store, root)
        if r is None or r.get("spread") is not None or r.get("why") == why:
            return
        put_record(self.m.store, root, {**r, "why": why})
        log.info("%s: the roll's spread not found yet: %s", root, why)
        self.m.broadcast({"type": "roll_shift", "symbol": root})

    async def find_spread(self, root: str, wait_s: float = 90) -> float | None:
        """The closing spread from TWS's daily bars of both contracts, kept on the record; None when it can't say yet
        (the loop asks again). Two contracts, each up to 15 s to find and 20 s for its bars: hence the 90 s."""
        import asyncio
        r = record_of(self.m.store, root)
        if not wants_spread(r):
            return None
        ib = self._ibkr()
        if ib is None or not hasattr(ib, "day_closes"):
            self._why(root, "no TWS connection is set up")
            return None
        if hasattr(ib, "connected") and not ib.connected():
            self._why(root, "TWS is not connected")
            return None
        try:
            got = await asyncio.wait_for(ib.day_closes(root, [r["from"], r["to"]], date.fromisoformat(r["day"])), wait_s)
            why = f"TWS has no close of both contracts for {r['day']}"
        except (asyncio.TimeoutError, ValueError):
            got, why = None, "TWS did not answer in time"
        if not got or r["from"] not in got or r["to"] not in got:
            self.next_try[root] = now_ms() + NO_ANSWER_S * 1000
            self._why(root, why)
            return None
        self.next_try.pop(root, None)
        inst = self.m.instruments.get(root)
        spread = got[r["to"]] - got[r["from"]]
        spread = inst.round(spread) if inst else round(spread, 6)
        kept = set_spread(self.m.store, root, spread, "tws")
        if not kept or kept.get("source") != "tws" or kept.get("spread") != spread:
            return None   # typed while TWS was asked, or moved: that one stays
        self.m.broadcast({"type": "roll_shift", "symbol": root})
        self.spread_changed(root)
        log.info("%s: the roll's spread %s (TWS's closes of %s)", root, spread, r["day"])
        return spread
