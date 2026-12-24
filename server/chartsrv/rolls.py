"""Rolls by volume, checked before they happen (add-on 24's U line, this server's K line; docs/CONNECTIONS.md).

In the 16:00-17:00 CT break (or a weekend) the NinjaTrader add-on, finding that the next contract of a future rolling
by volume traded more in the session just ended, asks here with both counts (U). The roll goes (K) only if:
- the future still rolls by volume and is still on that contract, and it is still the break, about that session;
- the next contract's count is over the one on's, taken as the larger of NinjaTrader's and this server's own count of
  the session's stored volume (every trade of the contract on is stored here);
- TWS, when connected (the IBKR feed), says the same from its daily bars of both contracts.
When TWS is not connected (or can't say) it goes on the other checks, and is checked again once TWS is connected (the
last RECHECK_DAYS): if TWS then says the contract before traded more, the future goes back to it (K) and the alert
channels are told, with the command that replaces the prices stored meanwhile (chartsrv.fix_roll). TWS's numbers never
go into those messages, only whether it agreed.

Dec 3 2026: add-on 23 rolled ES, RTY and GC a week early on counts it read as the next session opened."""
import asyncio
import logging
import time
from datetime import date, datetime, timedelta

from . import sessions
from .gapfill import ROLLED

log = logging.getLogger(__name__)

CHECKS = "roll_checks"   # setting: {root: {"from", "to", "date", "tws", "at", "opened"}}: the last roll by volume asked
RECHECK_DAYS = 10        # a roll TWS could not check is checked once it can, this long...
RECHECK_TRIES = 5        # ...or until TWS, connected, could not say this many times (a holiday's date with no daily bar)
UNDO_MS = 23 * 3_600_000 # a roll found wrong this soon after the open it began at goes back; later it is only told
TWS_TIMEOUT_S = 40
LOOP_S = 60


def shut(ct: datetime) -> bool:
    """CME Globex shut: the 16:00-17:00 CT break, or the weekend (Friday 16:00 to Sunday 17:00), as the add-on has it."""
    h = ct.hour + ct.minute / 60 + ct.second / 3600
    wd = ct.weekday()
    if wd == 5:
        return True
    if wd == 6:
        return h < 17
    if wd == 4:
        return h >= 16
    return 16 <= h < 17


def ended(ct: datetime) -> date:
    """In the break or a weekend, the trade date of the session that ended before it."""
    if ct.weekday() == 5:
        return ct.date() - timedelta(days=1)
    if ct.weekday() == 6:
        return ct.date() - timedelta(days=2)
    return ct.date()


def next_open(ms: int) -> int:
    """The 17:00 CT open after a time in the break or a weekend (where a roll lands)."""
    t = sessions.to_ct(ms)
    day = t.date()
    if t.weekday() == 4 and t.hour >= 16 or t.weekday() == 5:
        day += timedelta(days=(6 - t.weekday()))
    return int(datetime(day.year, day.month, day.day, 17, tzinfo=sessions.CT).timestamp() * 1000)


def _ct_now() -> datetime:
    return sessions.to_ct(int(time.time() * 1000))


class Rolls:
    def __init__(self, market):
        self.m = market
        self.asked_for: set[tuple[str, str]] = set()   # (root, trade date) asked about since the server started
        self.running: set[asyncio.Task] = set()

    # --- the add-on's U line ------------------------------------------------------------------------------------------
    def asked(self, feed, root: str, cur: str, cur_vol: int, nxt: str, nxt_vol: int, day: date):
        """U|root|cur|count|next|count|date: checked in the background, answered with K if it holds."""
        if (root, day.isoformat()) in self.asked_for:
            return
        self.asked_for.add((root, day.isoformat()))
        task = asyncio.get_running_loop().create_task(self.check(feed, root, cur, cur_vol, nxt, nxt_vol, day))
        self.running.add(task)
        task.add_done_callback(self.running.discard)

    async def check(self, feed, root: str, cur: str, cur_vol: int, nxt: str, nxt_vol: int, day: date) -> str:
        """What came of a U line: "rolled", or why it stays."""
        why = self._stays(root, cur, day)
        if why is None and nxt_vol <= cur_vol:
            why = "the counts do not cross"
        if why is None and (own := self.own_volume(root, day)) is not None and nxt_vol <= own:
            why = f"this server counted {own:,} for {cur} that session, not less than {nxt}'s {nxt_vol:,}"
        tws = "none"
        if why is None:
            tws, got = await self.tws(root, cur, nxt, day)
            if tws == "disagreed":
                why = f"TWS says {cur} traded more on {day:%m-%d}"
            why = why or self._stays(root, cur, day)   # (still the break after asking TWS)
        if why is not None:
            log.info("%s stays on %s (U: %s %s, %s %s on %s): %s", root, cur, nxt, nxt_vol, cur, cur_vol, day, why)
            return why
        if not feed.send(f"K|{root}|{nxt}"):
            log.info("%s's roll to %s confirmed, but the add-on is gone: asked again at the next break", root, nxt)
            return "the add-on is gone"
        now = int(time.time() * 1000)   # done (rolled) once its C line comes: only such a roll is ever undone
        self._put(root, {"from": cur, "to": nxt, "date": day.isoformat(), "tws": tws, "at": now, "opened": next_open(now),
                         "done": False, "tries": 0})
        log.info("%s rolls to %s by volume (%s %s, %s %s on %s; TWS %s)", root, nxt, nxt, nxt_vol, cur, cur_vol, day, tws)
        return "rolled"

    def _stays(self, root: str, cur: str, day: date) -> str | None:
        inst = self.m.instruments.get(root)
        if inst is None or getattr(inst, "contract", "volume") != "volume":
            return "it does not roll by volume"
        if root in getattr(self.m, "trade_owner", {}):
            return "another feed supplies it"
        if self.m.contracts.get(root) != cur:
            return f"it is on {self.m.contracts.get(root)}"
        ct = _ct_now()
        if not shut(ct):   # (the add-on decides 16:05-16:55 on its clock; this one may be a few minutes off it)
            return "not in the break"
        if ended(ct) != day:
            return f"not about the session just ended ({ended(ct)})"
        return None

    def own_volume(self, root: str, day: date) -> int | None:
        """The contracts stored here for `root` in the session ending on `day` (all of them the contract on), or None
        when a roll came inside it (two contracts' trades)."""
        end = int(datetime(day.year, day.month, day.day, 16, tzinfo=sessions.CT).timestamp() * 1000)
        start = sessions.session_start(end - 1)
        rolled = self.m.store.get_setting(ROLLED, {}) or {}
        if isinstance(rolled, dict) and start < int(rolled.get(root, 0) or 0) <= end:
            return None
        self.m.flush_for_read()
        got = self.m.store.db.execute("SELECT COALESCE(SUM(v), 0) FROM bars_1m WHERE symbol=? AND t>=? AND t<?",
                                      (root, start, end)).fetchone()[0]
        return int(got or 0)

    # --- TWS ----------------------------------------------------------------------------------------------------------
    def _ibkr(self):
        return next((f for f in getattr(self.m, "feed_objs", []) if getattr(f, "name", "") == "ibkr"), None)

    async def tws(self, root: str, cur: str, nxt: str, day: date) -> tuple[str, tuple | None]:
        """("agreed" | "disagreed", (its count of cur, of next)), or ("unchecked", None) when TWS is not connected or
        can't say now, or ("none", None) when it never could (a future it is not set up for)."""
        ib = self._ibkr()
        if ib is None or not hasattr(ib, "day_volumes"):
            return "unchecked", None
        if not ib.supports(root):
            return "none", None
        if not ib.connected():
            return "unchecked", None
        try:
            got = await asyncio.wait_for(ib.day_volumes(root, [cur, nxt], day), TWS_TIMEOUT_S)
        except asyncio.TimeoutError:
            got = None
        if not got or cur not in got or nxt not in got:
            return "unchecked", None
        return ("agreed" if got[nxt] > got[cur] else "disagreed"), (got[cur], got[nxt])

    async def recheck(self):
        """Each roll TWS could not check, checked now that it can: one it says was wrong is undone (or told)."""
        todo = [r for r, e in self._checks().items() if e.get("tws") == "unchecked"]
        if not todo:
            return
        ib = self._ibkr()
        if ib is None or not ib.connected():
            return
        today = _ct_now().date()
        for root in todo:
            e = dict(self._checks().get(root) or {})
            if e.get("tws") != "unchecked":
                continue
            try:
                day = date.fromisoformat(e["date"])
            except (KeyError, TypeError, ValueError):
                day = None
            if day is None or (today - day).days > RECHECK_DAYS or not e.get("done"):
                e["tws"] = "never" if e.get("done") else "not rolled"
                self._put(root, e, e.get("at"))
                continue
            state, _ = await self.tws(root, e["from"], e["to"], day)
            if state == "unchecked":
                e["tries"] = int(e.get("tries") or 0) + 1   # connected, and it could not say
                if e["tries"] >= RECHECK_TRIES:
                    e["tws"] = "never"
                self._put(root, e, e.get("at"))
                continue
            e["tws"] = {"agreed": "agreed later", "disagreed": "wrong", "none": "none"}[state]
            if self._put(root, e, e.get("at")) and state == "disagreed":
                await self._undo(root, e)

    def rolled(self, root: str, contract: str):
        """The add-on's C line: a roll by volume confirmed here is done."""
        e = self._checks().get(root)
        if e and e.get("to") == contract and not e.get("done"):
            self._put(root, {**e, "done": True}, e.get("at"))

    def _put(self, root: str, e: dict, at=None) -> bool:
        """One root's record, read fresh (another's written meanwhile stays); with `at`, only over the same roll's."""
        checks = self._checks()
        if at is not None and (checks.get(root) or {}).get("at") != at:
            return False
        checks[root] = e
        self.m.store.set_setting(CHECKS, checks)
        return True

    async def _undo(self, root: str, e: dict):
        """A roll TWS says was wrong. Within its first session, back to the contract before if it is still on the one
        rolled to; later (the volumes may have crossed since) or set back already, only told. The channels are told."""
        nt = next((f for f in getattr(self.m, "feed_objs", []) if getattr(f, "name", "") == "ninjatrader"), None)
        on = self.m.contracts.get(root)
        opened = int(e.get("opened") or e.get("at") or 0)
        frm = sessions.to_ct(opened).strftime("%Y-%m-%d %H:%M")
        soon = int(time.time() * 1000) - opened < UNDO_MS
        fix = (f"The prices stored from {frm} CT until then are {e['to']}'s: to replace them, stop the server and run "
               f"fix_roll {root} --from \"{frm}\" --yes (docs/CONNECTIONS.md).")
        if on == e["to"] and soon and nt is not None and nt.send(f"K|{root}|{e['from']}"):
            back = f"It goes back to {e['from']} now. {fix}"
        elif on == e["to"] and soon:
            back = f"Set it back to {e['from']} (Connections > Instruments > {root} > Edit > Contract). {fix}"
        elif on == e["to"]:
            back = (f"It stays on {e['to']}: a day or more has gone by, and the volumes may have crossed since. If its "
                    f"prices from {frm} CT look wrong, see fix_roll in docs/CONNECTIONS.md.")
        else:
            back = f"It is on {on} now. {fix}"
        log.warning("%s's roll to %s on %s was wrong by TWS: %s", root, e["to"], e["date"], back)
        await self.m.notifier.send(
            "Contract roll undone" if on == e["to"] and soon else "Contract roll was early",
            f"{root} rolled to {e['to']} by volume after {e['date']}, without TWS's check. TWS now says {e['from']} "
            f"traded more that day, so the roll was early. {back}")

    def note(self, root: str, contract: str) -> str:
        """For the Contract roll message: how a roll by volume to `contract` was checked (asked in the last hour)."""
        e = self._checks().get(root)
        if not e or e.get("to") != contract or int(time.time() * 1000) - int(e.get("at") or 0) > 3_600_000:
            return ""
        return {"agreed": " Checked: NinjaTrader's volumes, this server's count and TWS.",
                "unchecked": " Checked: NinjaTrader's volumes and this server's count; TWS could not check it now (not "
                             "connected, or no answer), so it is checked with TWS once it can.",
                "none": " Checked: NinjaTrader's volumes and this server's count (TWS has no such future)."}.get(e.get("tws"), "")

    def _checks(self) -> dict:
        got = self.m.store.get_setting(CHECKS, {}) or {}
        return dict(got) if isinstance(got, dict) else {}

    async def run(self):
        while True:
            await asyncio.sleep(LOOP_S)
            try:
                await self.recheck()
            except Exception:   # noqa: BLE001  a TWS hiccup: the next minute tries again
                log.exception("roll recheck failed")
