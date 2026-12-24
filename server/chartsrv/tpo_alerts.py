"""Tatanka TPO Profile: the prior POC alert. A Tatanka Charts addition beyond the NinjaTrader TPO Profile v1.1.0, which
has no alerts. A live trade crossing the POC of the last completed session's profile sends an alert where the AMT
Toolkit's line alerts go (the app's alert channels, Market._deliver). Opt-in per symbol and off by default. It runs on the
server, so it alerts with no chart open, on the timeframe, hours (all, or the regular hours of an RTH chart) and TPO
settings of the chart it was switched on from; the store keeps them (STORE_KEY), so it runs on after a restart.

The target is the profile the chart draws for the last completed session, its POC worked out by tpo_service's own code
(the chart's bars rebuilt from the stored 1-minute bars, the same daily ATR and row height). A session is complete when
no later bar can join it (close_of): with Filter by Time on, at the end of its Session Time window (15:00 CT for ES's
0830-1500, 13:30 on CL with Use Instrument Hours on); with it off, at the end of its Globex day (16:00 CT, or a holiday's
halt or early close), on an RTH chart at its RTH close. Its POC is final then: the chart saves a session at its next bar
(Calculate.OnBarClose) and draws that same POC from then on. So yesterday's POC is the target until today's session
completes, through the overnight. The engine runs when the alert starts (switched on, a restart, a gap fill) and a few
seconds after each session completes (GRACE_MS: its last minute's trades in; a print later than that is not in it), over
the fewest sessions a chart loads (SESSIONS: the prior session's profile is the same over more); never per trade.

The cross is strict (StrictCross): price crosses when a trade lands strictly on the other side of the POC from the last
side it was strictly on. A trade at the POC keeps the side price came from, so a touch and back the same way sends
nothing (the AMT Toolkit's line alerts, amt.LevelAlertTracker in Cross mode, send that bounce as a cross; they are left as
they are), and a touch and on through sends. Each direction once per bar of the chart's timeframe, as amt_runner.fresh
keeps it once per bar. The first trade watched at a POC only records where price is, so nothing is sent when the alert
starts, after a restart or new settings, after a gap fill, or when the target switches to the next session's POC with
price already beyond it. From a gap fill until its new POC is worked out, nothing is watched. While the stretch before
the live trades is being filled (gapfill.filling) and for ROLL_HOLD_MS after a roll's first trade, crosses count as sent
and are not sent, as the AMT Toolkit's. After a contract roll the prior session's POC is the old contract's price (the
stored bars are not adjusted): the alert pauses until a session that began after the roll completes, and watches its POC.
From an RTH chart it watches the regular hours only, each day afresh from the first trade after the open."""
import asyncio
import logging
import sqlite3
import time
from datetime import datetime, timedelta

from . import sessions, tpo
from .amt import LevelAlertTracker, LevelWatch, Notice, price_str
from .amt_hub import ROLL_HOLD_MS
from .amt_runner import ct, epoch_ms
from .gapfill import filling
from .sessions import first_closure, next_session_start, session_start
from .studies import RthClock
from .tpo_service import EXTRA_SESSIONS, own_hours, session_end

log = logging.getLogger(__name__)
STORE_KEY = "tpo_alerts"   # the store's: symbol -> {"on", "minutes", "rth", "set"}
NAME = "TPO prior POC"     # the alert's line name: "[ES] TPO prior POC Cross Up @ 6912.25 | close 6912.50 | 10:14:03 CT"
# The TPO settings that move a profile's POC, kept from the chart the alert was switched on from. The others draw only
# (and Letter Days and Polyline Days only say how many days a chart loads: SESSIONS)
KEYS = ("FilterByTime", "SessionTime", "UseInstrumentHours", "BlockMinutes", "AutoRowHeight", "TargetRows", "RowHeightTicks",
        "ShiftAtRoll")
SESSIONS = 1 + 1 + EXTRA_SESSIONS   # loaded back from the current session: a chart's fewest (Letter Days 1, Polyline Days 1)
MAX_MINUTES = 1440                  # a minute or hour chart (/api/tpo's), up to 24 hours
GRACE_MS = 3000                     # a completed session's profile is worked out this long after it ends
RETRY_MS = 60_000                   # a run that failed is tried again after this long
NONE_YET = "no completed session in the stored 1-minute bars yet"
STARTING = "working it out"
PAUSED = "paused after the contract roll: the prior session's POC is the old contract's price"


def clean_set(own) -> dict:
    """The chart's TPO settings the alert keeps (KEYS), checked as /api/tpo checks them (ValueError: one that is no TPO
    setting too), and a Session Time whose start is its end refused (it holds no session: nothing to alert on); missing
    ones at NinjaTrader's defaults. The TPO settings that only draw are taken and left out."""
    if own is None:
        own = {}
    if not isinstance(own, dict):
        raise ValueError("TPO settings must be an object")
    s = tpo.settings(own)
    ok, a, b = tpo.TpoProfile.ParseSession(s["SessionTime"])
    if ok and a == b:
        raise ValueError(f"Session Time {s['SessionTime']} starts where it ends: it holds no session")
    return {k: s[k] for k in KEYS}


def close_of(eng: tpo.TpoProfile, rth, calendar: str | None) -> int:
    """When the engine's live session completes (epoch ms): no later bar can join it then. rth: an RTH chart's regular
    hours (CT "HH:MM" open and close), else None; calendar: the instrument's holiday group."""
    if eng.FilterByTime:
        ok, a, b = tpo.TpoProfile.ParseSession(eng.SessionTime)
        if not ok:   # a Session Time it can't read filters nothing: a session per day of the bars' close (GetSessionOpen)
            d = eng.sessionStartTime
            return epoch_ms(datetime(d.year, d.month, d.day) + timedelta(days=1))
        return epoch_ms(eng.sessionStartTime + timedelta(minutes=(b - a) % 1440))
    start = epoch_ms(eng.sessionStartTime)   # the Globex open, or an RTH chart's RTH open (TemplateSessionOpen)
    end = RthClock(rth).window(sessions.to_ct(start))[1] if rth else session_end(start)
    return first_closure(start + 1, end, calendar) if calendar else end


def _trades(a: int, b: int, calendar: str | None) -> bool:
    """Whether the market trades at some time in (a, b] (epoch ms), looked at every 5 minutes: a window on a weekend or a
    closed holiday never completes a session."""
    return any(sessions.is_open(x, calendar) for x in range(a + 60_000, b + 1, 300_000)) or \
        sessions.is_open(b - 60_000, calendar)


def next_close(t: int, s: dict, rth, calendar: str | None) -> int | None:
    """The first time after t (epoch ms) a session can complete: the end of the next Session Time window the market
    trades in (Filter by Time on), else of the next Globex day or RTH session that trades. None: never (a window of no
    length), or none in the next two weeks."""
    if s["FilterByTime"]:
        ok, a, b = tpo.TpoProfile.ParseSession(s["SessionTime"])
        n = ct(t)
        day = datetime(n.year, n.month, n.day)
        if not ok:   # one session per calendar day, to midnight
            a, span = -1440, 1440
        else:
            span = (b - a) % 1440
            if not span:   # (start, end] holds no time: IsInSession is never true
                return None
        for k in range(-1, 15):
            end = epoch_ms(day + timedelta(days=k, minutes=a + span))
            if end > t and _trades(epoch_ms(day + timedelta(days=k, minutes=a)), end, calendar):
                return end
        return None
    if rth:
        hours, d = RthClock(rth), sessions.to_ct(t)
        for k in range(15):
            x = d + timedelta(days=k)
            if x.weekday() < 5:
                o, c = hours.window(x)
                c = first_closure(o + 1, c, calendar) if calendar else c
                if c > t and _trades(o, c, calendar):
                    return c
        return None
    o = session_start(t)
    for _ in range(15):
        c = session_end(o)
        c = first_closure(o + 1, c, calendar) if calendar else c
        if c > t and _trades(o, c, calendar):
            return c
        o = next_session_start(o)
    return None


def pick(eng: tpo.TpoProfile, now: int, s: dict, rth=None, calendar: str | None = None):
    """The target at `now` of an engine run over the chart's closed bars: the last completed session's profile (None:
    none yet), when it next switches (epoch ms; None: never), and whether a session was in progress (its profile still
    to complete: a run when it does has more of it)."""
    if eng.hasLive and eng.liveRows:
        end = close_of(eng, rth, calendar)
        if now < end:
            return (eng.saved[-1] if eng.saved else None), end, True
        # complete: the profile the engine saves at its next bar (the same rows, start, end and row height)
        done = eng.BuildProfileFromMap(eng.liveRows, eng.drawStartTime, eng.lastSessBarTime, eng.liveStep)
        return done, next_close(now, s, rth, calendar), False
    return (eng.saved[-1] if eng.saved else None), next_close(now, s, rth, calendar), False


def bar_open(ts: int, minutes: int, hours: RthClock | None) -> int | None:
    """The open of the chart bar a trade at ts falls in (tpo_service.chart_bars' bucketing), or None outside an RTH
    chart's hours: the cross is sent once per bar and direction."""
    period = minutes * 60_000
    if hours is not None:
        if hours.day(ts) is None:
            return None
        o = hours.window(sessions.to_ct(ts))[0]
    else:
        o = session_start(ts)
    return o + (ts - o) // period * period


class StrictCross(LevelAlertTracker):
    """The AMT Toolkit's tracker (its points: each line's last price, price, half width, enabled) with a strict cross:
    each line's side (side: +1 above, -1 below) is the last one price was strictly on, a trade at the line (within a
    thousandth of a tick) keeping it; a trade strictly on the other side is a cross (Up or Down, the AMT notices' keys
    and text). A line's first side only records, as does one after its price changed (not Moving) or a Reset."""

    def __init__(self):
        super().__init__()
        self.side: dict[str, int] = {}

    def Reset(self):
        super().Reset()
        self.side.clear()

    def Observe(self, levels: list[LevelWatch], close: float, mode: str, root: str, tick: float) -> list[Notice]:
        result, present = [], set()
        for l in levels:
            present.add(l.Name)
            p = self.points.get(l.Name)
            same = p is not None and p[3] and l.Enabled and (l.Moving or abs(p[1] - l.Price) < tick * .001)
            if not same:
                self.side.pop(l.Name, None)
            s = 0 if abs(close - l.Price) < tick * .001 else (1 if close > l.Price else -1)
            if s:
                was = self.side.get(l.Name)
                if was is not None and s != was:
                    d = "Up" if s > 0 else "Down"
                    result.append(Notice(l.Name + d, f"{l.Name} Cross {d} @ {price_str(l.Price, root, tick)}"))
                self.side[l.Name] = s
            self.points[l.Name] = (close, l.Price, l.HalfWidth, l.Enabled)
        for k in [k for k in self.points if k not in present]:
            del self.points[k]
            self.side.pop(k, None)
        return result


class Watch:
    """One symbol's alert: the settings it runs on, its target and the tracker watching it."""

    def __init__(self, cfg: dict, inst):
        self.cfg = cfg
        self.minutes = int(cfg["minutes"])
        self.rth = tuple(inst.rth) if cfg.get("rth") and inst.rth else None
        self.hours = RthClock(self.rth) if self.rth else None
        self.calendar = getattr(inst, "calendar", None)
        self.tick = inst.tick_size
        self.s = own_hours(tpo.settings(cfg["set"]), inst.rth)   # Session Time at the instrument's hours, as the chart
        self.target: tuple | None = None   # (first bar's close ms, last bar's close ms, POC) of the session watched
        self.level: list = []
        self.why = STARTING
        self.switch_at: int | None = None  # the target stops at this time (ms): the session after it completes
        self.build_at: int | None = 0      # the engine runs at this time (0: now)
        self.task: asyncio.Task | None = None
        self.gen = 0                       # one more when the history changes: a run from before is dropped, and nothing
        self.built_gen = -1                # is watched until a run with it (built_gen) is done
        self.pending = True                # a session was in progress at the last run
        self.paused = False                # after a contract roll: no target until a session from after it completes
        self.tracker = StrictCross()
        self.sent: set = set()             # the notices' keys sent in the current bar (sent_bar: its open)
        self.sent_bar = None
        self.builds = 0
        self.build_ms = None

    def set_target(self, target: tuple | None):
        """A new session's POC (or none): watched afresh, its first trade only recording where price is."""
        self.target = target
        self.level = [LevelWatch(NAME, target[2], 0.0, True, False)] if target else []
        self.tracker.Reset()
        self.sent, self.sent_bar = set(), None

    def status(self) -> dict:
        t = self.target
        return {"poc": t[2] if t else None, "from": t[0] if t else None, "to": t[1] if t else None,
                "next": self.switch_at, "why": "" if t else self.why, "paused": self.paused,
                "session": self.s["SessionTime"] if self.s["FilterByTime"] else None}


class TpoAlerts:
    def __init__(self, market):
        self.m = market
        self.cfg: dict = self._load(market.store.get_setting(STORE_KEY, {}))
        self.watches: dict[str, Watch] = {}
        self.refused: dict[str, str] = {}      # symbol -> why its alert couldn't start
        self.roll_hold: dict[str, int] = {}    # symbol -> no alert sent before this (ms): just rolled to another contract
        self.roll_pending: set[str] = set()    # rolled, the new contract not traded yet: the hold starts with its first trade
        self.failed_at = -1e9                  # when a trade's check last failed (monotonic s): logged once a minute

    @staticmethod
    def _load(cfg) -> dict:
        """The stored configs, each checked as set_alerts checks it: one that doesn't check (stored by hand, or before a
        newer version's checks) is off, logged, until switched on again from a chart."""
        out = {}
        for sym, c in (cfg if isinstance(cfg, dict) else {}).items():
            if not isinstance(c, dict):
                continue
            m = c.get("minutes")
            try:
                own = clean_set(c.get("set"))
            except ValueError:
                own = None
            if isinstance(m, int) and not isinstance(m, bool) and 1 <= m <= MAX_MINUTES and own is not None:
                out[sym] = {"on": c.get("on") is True, "minutes": m, "rth": c.get("rth") is True, "set": own}
            else:
                if c.get("on") is True:
                    log.warning("TPO alert for %s off: its stored settings don't check (%s)", sym, c)
                out[sym] = {"on": False}
        return out

    # --- settings -------------------------------------------------------------------------------------------
    def set_alerts(self, sym: str, on: bool, minutes: int | None = None, rth: bool = False, own: dict | None = None):
        """Per symbol on/off. Switched on from a chart: its minutes (a minute or hour chart), whether it is an RTH chart and
        its TPO settings, which the alert runs on (ValueError for ones that don't check). Switched off: kept as they were
        (the Studies panel can say so), nothing runs. On again starts afresh: nothing from while it was off is sent."""
        if on:
            if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= MAX_MINUTES:
                raise ValueError("The TPO alert needs a minute or hour chart, up to 24 hours")
            cfg = {"on": True, "minutes": minutes, "rth": bool(rth), "set": clean_set(own)}
        else:
            cfg = {**self.cfg.get(sym, {}), "on": False}
        self.cfg[sym] = cfg
        self.m.store.set_setting(STORE_KEY, self.cfg)
        w = self.watches.pop(sym, None)
        if w is not None and w.task is not None:
            w.task.cancel()
        self.refused.pop(sym, None)
        self.ensure()
        self.said()

    def shown(self) -> dict:
        """Each instrument's config with its status: the POC watched (poc, its session's first and last bar close: from,
        to), when it next switches (next), why there is none (why) and the Session Time it runs (session; None: Filter by
        Time off)."""
        out = {}
        for sym, c in self.cfg.items():
            if sym not in self.m.instruments:
                continue
            d = dict(c)
            if c.get("on"):
                w = self.watches.get(sym)
                d.update(w.status() if w is not None else {"poc": None, "why": self.refused.get(sym, STARTING)})
            out[sym] = d
        return out

    def said(self):
        """Every page hears each symbol's alert and what it watches (the Studies panel's line)."""
        self.m.broadcast({"type": "tpo_alerts", "alerts": self.shown()})

    # --- running ---------------------------------------------------------------------------------------------
    def ensure(self):
        """A watch for each instrument whose alert is on (one added back to Instruments too), its engine run now."""
        for sym, c in self.cfg.items():
            if c.get("on") and sym in self.m.instruments and sym not in self.watches:
                try:
                    self.watches[sym] = Watch(c, self.m.instruments[sym])
                except (ValueError, KeyError, TypeError) as e:
                    log.warning("TPO alert for %s not started: %s", sym, e)
                    self.refused[sym] = f"not started: {e}"
        self.step()

    async def loop(self):
        while True:
            await asyncio.sleep(1.0)
            try:
                self.step()
            except Exception:
                log.exception("TPO alert step failed")

    def step(self):
        """Starts each watch's engine run that is due (at most one at a time per symbol)."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:   # no loop here (a call from a thread): the loop's next pass starts it
            return
        now = int(time.time() * 1000)
        for sym, w in list(self.watches.items()):
            if w.task is None and w.build_at is not None and now >= w.build_at:
                w.task = loop.create_task(self._build(sym, w))

    async def _build(self, sym: str, w: Watch):
        gen = w.gen
        try:
            t0 = time.perf_counter()
            eng, _, now = await self.m.tpo.engine(sym, w.minutes, w.s, w.rth is not None, SESSIONS)
            if self.watches.get(sym) is not w or w.gen != gen:
                return   # new settings, switched off, or the history changed meanwhile (a run with it is due)
            prof, switch_at, pending = pick(eng, now, w.s, w.rth, w.calendar)
            # a session whose first bar opened before the last contract roll is (partly) the old contract's: paused
            rolled = getattr(self.m, "_rolled_at", lambda _s: 0)(sym)
            w.paused = prof is not None and epoch_ms(prof.TimeStart) - w.minutes * 60_000 < rolled
            target = (epoch_ms(prof.TimeStart), epoch_ms(prof.TimeEnd), prof.PocPrice) \
                if prof is not None and not w.paused else None
            if target != w.target:
                w.set_target(target)
                log.info("TPO alert %s: prior POC %s", sym,
                         f"{price_str(target[2], sym, w.tick)} ({ct(target[1]):%Y-%m-%d %H:%M} CT session)" if target
                         else "paused after the contract roll" if w.paused else "none")
            w.why = "" if target else PAUSED if w.paused else NONE_YET
            w.switch_at, w.pending, w.built_gen = switch_at, pending, gen
            w.build_at = None if switch_at is None else switch_at + GRACE_MS
            w.builds += 1
            w.build_ms = round((time.perf_counter() - t0) * 1000, 1)
            self.said()
        except asyncio.CancelledError:
            raise
        except Exception as e:   # the store unreadable (a full disk, a lock): no target until a run works
            log.exception("TPO alert for %s: the prior POC not worked out", sym)
            if self.watches.get(sym) is w:
                w.set_target(None)
                w.why = f"not worked out ({type(e).__name__}); tried again in a minute"
                w.build_at = int(time.time() * 1000) + RETRY_MS
                self.said()
        finally:
            w.task = None

    # --- hooks from Market --------------------------------------------------------------------------------------
    def on_live_tick(self, tk):
        """Every live trade: a cross of the watched POC (amt.LevelAlertTracker, Cross mode). The per-trade cost is a
        dictionary lookup and one comparison. Never the feed's failure: an error is logged (at most once a minute) and
        the trade goes on to the rest."""
        w = self.watches.get(tk.symbol)
        if w is None:
            return
        try:
            self._observe(w, tk)
        except Exception:
            if time.monotonic() - self.failed_at > 60:
                self.failed_at = time.monotonic()
                log.exception("TPO alert for %s: a trade not watched", tk.symbol)

    def _observe(self, w: Watch, tk):
        sym = tk.symbol
        if sym in self.roll_pending:   # the new contract's first trade: its alerts held from now
            self.roll_pending.discard(sym)
            self.roll_hold[sym] = int(time.time() * 1000) + ROLL_HOLD_MS
        if not w.level or w.gen != w.built_gen or (w.switch_at is not None and tk.ts >= w.switch_at):
            return   # none (yet, or paused), the history changed (its run is due), or its session's successor completed
        if w.hours is not None and w.hours.day(tk.ts) is None:
            w.tracker.Reset()   # an RTH chart's: outside its hours nothing is watched, each day starts afresh
            return
        got = w.tracker.Observe(w.level, tk.price, "Cross", sym, w.tick)
        if not got:
            return
        bar = bar_open(tk.ts, w.minutes, w.hours)
        if bar != w.sent_bar:
            w.sent, w.sent_bar = set(), bar
        for n in got:
            if n.Key in w.sent:
                continue
            w.sent.add(n.Key)   # counted as sent even when held below (amt_runner.fresh)
            if filling(self.m, sym) or sym in self.roll_pending or time.time() * 1000 < self.roll_hold.get(sym, 0):
                continue
            self._emit(sym, tk, n.Text, w)

    def _emit(self, sym: str, tk, text: str, w: Watch):
        msg = f"[{sym}] {text} | close {price_str(tk.price, sym, w.tick)} | {ct(tk.ts):%H:%M:%S} CT"
        log.info("TPO ALERT %s", msg)
        ev = {"alert_id": None, "symbol": sym, "ts": int(time.time() * 1000), "price": tk.price, "message": msg}
        try:
            ev["id"] = self.m.store.add_event(ev)
        except sqlite3.Error as e:   # the database can't be written (a full disk, another program's lock): sent all the same
            log.warning("TPO alert for %s not saved: %s", sym, e)
            ev["id"] = None
        self.m.broadcast({"type": "alert", "event": ev})
        asyncio.get_running_loop().create_task(self.m._deliver(ev))

    def history_changed(self, sym: str):
        """The symbol's stored history changed (a gap fill): its target is worked out again now, from the history as it
        is. Nothing is watched until then (the POC from before can be the one of a session with a hole in it), and the
        target afterwards is watched afresh, its first trade only recording."""
        w = self.watches.get(sym)
        if w is not None:
            w.gen += 1
            w.tracker.Reset()
            w.build_at = 0
            self.step()

    def rolled(self, sym: str):
        """`sym` moved to another contract: the prior session's POC is the old contract's price, off by the spread
        between the two (the stored bars are not adjusted). Paused: no target until a session that began after the roll
        completes (its run at the next switch, _build; Market.on_contract stores the roll's time first). And nothing is
        sent for ROLL_HOLD_MS from the new contract's first trade (the AMT Toolkit's hold)."""
        self.roll_pending.add(sym)
        self.roll_hold[sym] = int(time.time() * 1000) + ROLL_HOLD_MS
        w = self.watches.get(sym)
        if w is not None:
            w.set_target(None)
            w.paused, w.why = True, PAUSED
            self.said()

    def health(self) -> dict:
        return {sym: {**w.status(), "builds": w.builds, "build_ms": w.build_ms}
                for sym, w in self.watches.items()}
