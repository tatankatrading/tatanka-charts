"""Where study alerts read their levels: the session, RTH, weekly, monthly, quarterly and yearly VWAP (and a band of
any multiplier, standard deviations or a percentage of the VWAP, as the chart's copy has it), the session profiles'
POC, VAH and VAL, and the Opening range and session levels study's lines (orng.py). Each symbol with a study alert gets
its own 1-minute series, built from history exactly as a chart's is, so the VWAP an alert fires on is the line on the
chart; profiles come from the symbol's profile book; an opening range or session level alert reads a 1-minute series of
its own hours (all, or the regular hours as an RTH chart has them) and the 1D bars the chart's prior week and month
come from. All of it keeps running with no chart open."""
import asyncio
import logging
import time

from . import orng
from .bars import make_series, parse_spec
from .gapfill import filling
from .models import Tick

log = logging.getLogger(__name__)
# The VWAPs by anchor period: the study's name -> the series' period (None: the session's, "rth": the RTH VWAP's)
VWAPS = {"vwap": None, "rth_vwap": "rth", "vwap_week": "week", "vwap_month": "month", "vwap_quarter": "quarter",
         "vwap_year": "year"}
VWAP_NAMES = {"vwap": "session VWAP", "rth_vwap": "RTH VWAP", "vwap_week": "weekly VWAP", "vwap_month": "monthly VWAP",
              "vwap_quarter": "quarterly VWAP", "vwap_year": "yearly VWAP"}
STUDIES = (*VWAPS, "poc", "vah", "val", "orng")
OR_MINUTES = 6000           # an opening range alert's 1-minute bars: the session and the one before it after a long weekend
OR_DAYS = 80                # ...and 1D bars, for the prior week and month


def band_level(m: float, sd: float, p: dict) -> float:
    """The line a VWAP alert watches: the VWAP, or a band `band` times its basis away, the standard deviation or (mode
    "pct", TradingView's Percentage bands) 1% of the VWAP, as the chart draws it (studies.js vwapBand)."""
    band = p.get("band", 0) or 0
    return m + band * (m / 100 if p.get("mode") == "pct" else sd)
PROFILE_TTL_MS = 1000       # POC and value area move slowly: recomputed at most once a second


class _Watch:
    def __init__(self, series):
        self.series = series
        self.ready = asyncio.Event()
        self.pending: list[Tick] = []
        self.ors: dict[bool, _OrSource] = {}   # opening range and session level alerts: by hours (True: RTH)


class _OrSource:
    """An opening range or session level alert's bars for one symbol and hours: a 1-minute series built and kept live as
    a chart's 1-minute bars are, and the 1D bars of the same hours (/api/older's), worked out again each trade date."""

    def __init__(self, series, rth: bool):
        self.series, self.rth = series, rth
        self.ready = asyncio.Event()
        self.pending: list[Tick] = []
        self.daily: list[tuple] = []      # (t, h, l)
        self.daily_for = None             # the trade date they were built on (None: not asked yet)
        self.daily_busy = False
        self.version = 0                  # one more each time a level can have moved: a new minute, a new high or low
        self.last = None                  # (t, h, l) of the last minute, as last seen
        self.mins: list[tuple] | None = None
        self.cache: dict = {}

    def seen(self):
        b = self.series.bars[-1] if self.series.bars else None
        now = None if b is None else (b.t, b.h, b.l)
        if now != self.last:
            self.last, self.version, self.mins, self.cache = now, self.version + 1, None, {}

    def minutes(self) -> list[tuple]:
        if self.mins is None:
            self.mins = [(b.t, b.o, b.h, b.l, b.c) for b in self.series.bars]
        return self.mins


class StudySources:
    def __init__(self, market):
        self.m = market
        self.watches: dict[str, _Watch] = {}
        self.cache: dict[tuple, tuple[int, dict | None]] = {}

    def ensure(self):
        """Loads what the enabled study alerts need (call on the event loop after alerts change)."""
        on = [a for a in self.m.alerts.alerts.values() if a.kind == "study" and a.enabled]
        wanted = {a.symbol for a in on}
        for a in on:   # an opening range or session level alert: its hours' bars
            w = self.watches.get(a.symbol)
            if a.params.get("study") == "orng" and w is not None and a.symbol in self.m.instruments:
                self._or_ensure(a.symbol, w, bool(a.params.get("rth")) and bool(self.m.instruments[a.symbol].rth))
        for sym in wanted:
            if sym in self.watches or sym not in self.m.instruments:
                continue
            inst = self.m.instruments[sym]
            w = self.watches[sym] = _Watch(make_series(parse_spec("1m"), inst.tick_size, inst.decimals, 3000, inst.rth,
                                                       group=inst.calendar))   # (holidays: the weekly to yearly VWAPs)
            # the same cut as chart history, made now: stored rows up to the cutoff, later ticks queued in `pending`
            from .market import now_ms
            m = self.m
            w.pending = m.flush_for_read(sym)
            cutoff = m.store.max_tick_rowid()
            last = m.m1[sym].last
            split = last.t if last and sym in m.m1_ticked else now_ms() // 60_000 * 60_000
            if w.pending:   # not written yet (a full disk): stored minutes are complete only before them
                split = min(split, min(tk.ts for tk in w.pending) // 60_000 * 60_000)
            asyncio.get_running_loop().create_task(self._load(sym, w, cutoff, split))
            asyncio.get_running_loop().create_task(self.m.book(sym))
            for a in on:
                if a.symbol == sym and a.params.get("study") == "orng":
                    self._or_ensure(sym, w, bool(a.params.get("rth")) and bool(self.m.instruments[sym].rth))
        for sym in list(self.watches):
            if sym not in wanted:
                del self.watches[sym]
        need = {(a.symbol, bool(a.params.get("rth")) and bool(self.m.instruments[a.symbol].rth)) for a in on
                if a.params.get("study") == "orng" and a.symbol in self.m.instruments}
        for sym, w in self.watches.items():   # an opening range alert's hours no alert needs now: their bars go
            for rth in [r for r in w.ors if (sym, r) not in need]:
                del w.ors[rth]

    def _cut(self, sym: str) -> tuple[list[Tick], int, int]:
        """A history load's cut, made now: the ticks not written yet (then queued), the stored ticks' last row and the
        minute the stored 1-minute bars are complete before."""
        from .market import now_ms
        m = self.m
        pending = m.flush_for_read(sym)
        cutoff = m.store.max_tick_rowid()
        last = m.m1[sym].last
        split = last.t if last and sym in m.m1_ticked else now_ms() // 60_000 * 60_000
        if pending:
            split = min(split, min(tk.ts for tk in pending) // 60_000 * 60_000)
        return pending, cutoff, split

    def _or_ensure(self, sym: str, w: _Watch, rth: bool):
        if rth in w.ors:
            return
        inst = self.m.instruments[sym]
        src = w.ors[rth] = _OrSource(make_series(parse_spec("1m"), inst.tick_size, inst.decimals, OR_MINUTES, inst.rth,
                                                 studies=False, rth_only=rth, group=inst.calendar), rth)
        src.pending, cutoff, split = self._cut(sym)
        asyncio.get_running_loop().create_task(self._or_load(sym, src, cutoff, split))

    async def _or_load(self, sym: str, src: _OrSource, cutoff: int, split: int):
        from .market import now_ms
        from .workers import build_series
        try:
            await asyncio.to_thread(build_series, self.m.store.path, src.series, sym, parse_spec("1m"), cutoff, split, now_ms())
            for tk in src.pending:
                src.series.on_tick(tk)
        except Exception:
            log.exception("opening range alert history failed for %s", sym)
        finally:
            src.pending = []
            src.seen()
            src.ready.set()

    async def _or_daily(self, sym: str, src: _OrSource, day):
        """The 1D bars of the source's hours (what the chart's prior week and month come from), built again for a new
        trade date."""
        from .bars import parse_spec as spec_of
        from .market import now_ms
        from .older import build_older
        inst = self.m.instruments[sym]
        try:
            d = await asyncio.to_thread(build_older, self.m.store.path, sym, spec_of("1D"), inst.tick_size, inst.decimals, inst.rth,
                                        src.rth, inst.calendar, now_ms() + 86_400_000, OR_DAYS, self.m.store.max_tick_rowid())
            src.daily = [(b["t"], b["h"], b["l"]) for b in d["bars"]]
            src.daily_for = day
            src.cache = {}
        except Exception:
            log.exception("opening range alert daily bars failed for %s", sym)
        finally:
            src.daily_busy = False

    async def _load(self, sym: str, w: _Watch, cutoff: int, split: int):
        from .market import now_ms
        from .workers import build_series   # (its weekly to yearly VWAPs from their periods' starts, as a chart's)
        m = self.m
        try:
            t0 = time.perf_counter()
            await asyncio.to_thread(build_series, m.store.path, w.series, sym, parse_spec("1m"), cutoff, split, now_ms())
            for tk in w.pending:
                w.series.on_tick(tk)
            log.info("study alerts for %s ready in %.1fs", sym, time.perf_counter() - t0)
        except Exception:
            log.exception("study alert history failed for %s", sym)
        finally:
            w.pending = []
            w.ready.set()

    def on_tick(self, tk: Tick):
        w = self.watches.get(tk.symbol)
        if w is None:
            return
        if w.ready.is_set():
            w.series.on_tick(tk)
        else:
            w.pending.append(tk)
        for src in w.ors.values():
            if src.ready.is_set():
                src.series.on_tick(tk)
                src.seen()
            else:
                src.pending.append(tk)

    def value(self, sym: str, p: dict, ts: int) -> tuple[float, int] | None:
        """The level a study alert watches at time ts and the session (or RTH day) it belongs to, or None when
        there is none (no data, outside RTH, the stretch up to the live trades still being filled). A new session's
        level starts over at its first trade."""
        if filling(self.m, sym):
            return None
        study = p["study"]
        if study == "orng":
            return self._or_value(sym, p, ts)
        if study in VWAPS:
            w = self.watches.get(sym)
            if w is None or not w.ready.is_set():
                return None
            s, kind = w.series, VWAPS[study]
            if kind is None:
                vw, key = s.vwap, s.clock.locate(ts)
            elif kind == "rth":
                vw, key = s.vwap_rth, s.rth_clock.day(ts) if s.rth else None
            else:   # a new week (month...) starts over at its first trade
                vw, key = s.periods[kind], s.period_keys(s.clock.locate(ts))[kind]
            v = vw.value() if key is not None and vw.key == key else None
            return None if v is None else (band_level(v[0], v[1], p), vw.key)
        be = self.m.books.get(sym)
        if be is None or not be.ready.is_set():
            return None
        rth = p.get("profile", "eth") != "eth"
        q = be.book.rth if rth else be.book.eth
        i = -1 if p.get("which", "current") == "current" else -2
        if rth and q and be.book.rth_clock.day(ts) != q[-1].key:
            # from the RTH close to the next open the last RTH profile is done: the previous one, none developing
            if i == -1:
                return None
            i = -1
        if len(q) < -i:
            return None
        prof = q[i]
        key = (sym, prof.kind, prof.key)
        hit = self.cache.get(key)
        if hit is None or ts - hit[0] > PROFILE_TTL_MS:
            hit = self.cache[key] = (ts, prof.to_dict(self.m.instruments[sym]))
            if len(self.cache) > 200:
                self.cache = {k: v for k, v in self.cache.items() if ts - v[0] <= PROFILE_TTL_MS}
        d = hit[1]
        return None if d is None else (d[study], prof.key)


    def _or_value(self, sym: str, p: dict, ts: int):
        """An opening range or session level alert's line at ts (orng.level), with its session; None while its bars load,
        outside its session, and for the prior week and month while the 1D bars of a new trade date are built."""
        w = self.watches.get(sym)
        inst = self.m.instruments.get(sym)
        src = w.ors.get(bool(p.get("rth")) and bool(inst.rth)) if w is not None and inst is not None else None
        if src is None or not src.ready.is_set():
            return None
        weekly = p["line"].startswith(("week_", "month_"))
        if weekly:
            day = orng.trade_day(ts, inst.calendar)
            if src.daily_for != day:
                if not src.daily_busy:
                    src.daily_busy = True
                    asyncio.get_running_loop().create_task(self._or_daily(sym, src, day))
                return None
        return orng.level(src.minutes(), src.daily, p, ts, inst.rth, inst.calendar, src.cache)


def describe(p: dict) -> str:
    """The level's name in alert messages."""
    if p["study"] == "orng":
        return orng.describe(p)
    if p["study"] in VWAPS:
        band = p.get("band", 0) or 0
        return VWAP_NAMES[p["study"]] + (f" {band:+g}{'%' if p.get('mode') == 'pct' else 'σ'}" if band else "")
    which = "developing" if p.get("which", "current") == "current" else "previous"
    return f"{which} {p.get('profile', 'eth').upper()} {p['study'].upper()}"
