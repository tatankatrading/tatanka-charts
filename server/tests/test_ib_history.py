"""A stock charted from Interactive Brokers gets its volume profiles (AAVP, PVP, SVP) from history fetched there
(ib_history.py): 1-minute bars for the last year, 30-minute bars for three years before that, daily bars further
back, paced under IBKR's historical data limits, newest first, resumed after a restart, never over a futures feed's
minutes. Here the real IBKRQuotes asks a TWS stood in by FakeTWS (its history made up, the same every run), on a clock
of the test's own."""
import asyncio
import json
import math
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS


from chartsrv import ib_history as ih
from chartsrv.feeds import ibkr
from chartsrv.models import Bar
from chartsrv.sessions import CT
from test_hunt_web_chart import needs_node, run_app
from test_review_fixes import build_market

NYZ = ih.NY
MIN = 60_000
CON = 4321   # the stock's contract id at the fake TWS


def ct(*a) -> int:
    return int(datetime(*a, tzinfo=CT).timestamp() * 1000)


def ny(*a) -> int:
    return int(datetime(*a, tzinfo=NYZ).timestamp() * 1000)


NOW = ct(2026, 12, 16, 14, 0)   # a Wednesday, in regular hours


def price(t: int) -> float:
    """The made-up stock's price at t: a slow swing and a daily one, around 20."""
    return round(20 + 5 * math.sin(2 * math.pi * t / (90 * 86_400_000)) + 0.5 * math.sin(2 * math.pi * t / 86_400_000), 2)


def minute_vol(t: int) -> int:
    """100 shares a minute in regular hours (09:30-16:00 New York), 10 outside."""
    loc = datetime.fromtimestamp(t / 1000, NYZ)
    m = loc.hour * 60 + loc.minute
    return 100 if 570 <= m < 960 else 10


def trading_minutes(a: int, b: int, listed: int):
    """The minutes of [a, b) a stock trades (04:00-20:00 New York, Monday to Friday) from `listed` on."""
    t = max(a, listed) // MIN * MIN
    while t < b:
        d = datetime.fromtimestamp(t / 1000, NYZ).date()
        if d.weekday() < 5:
            lo, hi = ny(d.year, d.month, d.day, 4), ny(d.year, d.month, d.day, 20)
            yield from range(max(t, lo), min(hi, b), MIN)
        n = d + timedelta(days=1)
        t = max(t, ny(n.year, n.month, n.day))


def span_ms(span: str) -> int:
    n, u = span.split()
    return int(n) * {"S": 1000, "D": 86_400_000, "W": 7 * 86_400_000, "M": 30 * 86_400_000, "Y": 365 * 86_400_000}[u]


class Event:
    """ib_async's Event as IBKRQuotes uses it: += and -= handlers, emit."""

    def __init__(self):
        self.fns = []

    def __iadd__(self, f):
        self.fns.append(f)
        return self

    def __isub__(self, f):
        self.fns.remove(f)
        return self

    def emit(self, *a):
        for f in list(self.fns):
            f(*a)


class Clock:
    """The test's clocks: monotonic seconds (pacing, waits) and the wall's epoch ms, which moves with it from `wall`
    (set to move it on)."""

    def __init__(self, wall=NOW):
        self.mono, self.base = 1000.0, wall
        self.charts = None   # (every s, fn(t)): the chart's own requests, made as the clock passes them

    def monotonic(self):
        return self.mono

    def now(self):
        return self.base + int((self.mono - 1000) * 1000)

    @property
    def wall(self):
        return self.now()

    @wall.setter
    def wall(self, ms):
        self.base = ms - int((self.mono - 1000) * 1000)

    def advance(self, s: float):
        end = self.mono + s
        if self.charts:
            every, fn = self.charts
            nxt = (self.mono // every + 1) * every
            while nxt <= end:
                self.mono = nxt
                fn(nxt)
                nxt += every
        self.mono = end

    async def sleep(self, s: float):
        self.advance(s)
        await asyncio.sleep(0)


class FakeTWS:
    """ib_async's IB as IBKRQuotes uses it, with TWS's history of one stock behind it: 1-minute, 30-minute and daily
    TRADES bars over the span back from the end asked for, from `listed` on (none before). Each answer takes 1.5 s of
    the test's clock. refuse: (code, text) answered instead of bars (an error, as TWS sends one), for sizes in
    refuse_sizes."""

    def __init__(self, clock: Clock, listed: int = ny(2010, 1, 4), listed_30m: int | None = None):
        self.clock, self.listed, self.listed_30m = clock, listed, listed_30m
        self.log = []          # (clock, request, (contract, type), who): every request TWS got
        self.errorEvent = Event()
        self.refuse, self.refuse_sizes = None, ("1 min", "30 mins", "1 day")
        self.connected = True
        self.change = 0.0      # added to the latest minute's close (the forming minute moving between asks)

    def isConnected(self):
        return self.connected

    async def reqHistoricalDataAsync(self, c, end, span, size, show, rth, formatDate=1, timeout=60):
        self.log.append((self.clock.mono, (c.conId, str(end), span, size, show, rth), (c.conId, show), "own" if end else "chart"))
        self.clock.advance(1.5)
        await asyncio.sleep(0)
        if self.refuse and size in self.refuse_sizes:
            self.errorEvent.emit(7, self.refuse[0], self.refuse[1], c)
            return []
        if not end:   # the chart's own poll (history()): a few bars
            return [NS(date=datetime.fromtimestamp(NOW / 1000, timezone.utc), open=20, high=20, low=20, close=20, volume=1, barCount=1)]
        b = int(end.timestamp() * 1000)
        a = b - span_ms(span)
        if size == "1 min":
            out = []
            for t in trading_minutes(a, b, self.listed):
                o, cl = price(t), price(t + MIN)
                out.append(NS(date=datetime.fromtimestamp(t / 1000, timezone.utc), open=o, high=max(o, cl) + 0.01,
                              low=min(o, cl) - 0.01, close=cl, volume=minute_vol(t), barCount=3))
            if out and self.change:
                out[-1].close = round(out[-1].close + self.change, 2)
            return out
        if size == "30 mins":
            out, cur = [], None
            for t in trading_minutes(a, b, self.listed_30m or self.listed):
                k = t // (30 * MIN)
                if cur is None or cur[0] != k:
                    cur = [k, t, price(t), price(t), price(t), price(t), 0]
                    out.append(cur)
                p = price(t + MIN)
                cur[3], cur[4], cur[5] = max(cur[3], p, price(t)) , min(cur[4], p, price(t)), p
                cur[6] += minute_vol(t)
            return [NS(date=datetime.fromtimestamp(x[1] / 1000, timezone.utc), open=x[2], high=x[3] + 0.01, low=x[4] - 0.01,
                       close=x[5], volume=x[6], barCount=90) for x in out]
        assert size == "1 day" and rth
        out, d = [], datetime.fromtimestamp(a / 1000, NYZ).date()
        while ny(d.year, d.month, d.day, 16) <= b:
            if d.weekday() < 5 and ny(d.year, d.month, d.day) >= self.listed:
                o, cl = price(ny(d.year, d.month, d.day, 9, 30)), price(ny(d.year, d.month, d.day, 16))
                out.append(NS(date=d, open=o, high=max(o, cl) + 1, low=min(o, cl) - 1, close=cl, volume=39_000, barCount=999))
            d += timedelta(days=1)
        return out


def _market(tmp_path, monkeypatch, clock=None, tws=None, feed=True):
    """A market with the IBKR quotes feed on (IBKRQuotes over the fake TWS) and its history on the test's clocks."""
    monkeypatch.setenv("CHART_WORKERS", "0")
    m, _ = build_market(tmp_path, monkeypatch)
    clock = clock or Clock()
    tws = tws or FakeTWS(clock)
    q = ibkr.IBKRQuotes(NS(ibkr_market_data_type=1))
    q.ib, q.pace = tws, ibkr.HistPace(clock=clock.monotonic)

    async def details(ib, key):
        return NS(contract=NS(secType="STK", conId=CON, symbol=key), longName=key, minTick=0.01)
    q._details = details
    if feed:
        m.feed_objs.append(q)
    m.ibhist = ih.IbHistory(m, clock=clock.monotonic, now=clock.now, sleep=clock.sleep)
    return m, q, tws, clock


PVP = {"Period": "Weekly", "PeriodMultiplier": 1, "ProfilesToKeep": 20}
YEARLY = {"Period": "Yearly", "PeriodMultiplier": 1, "ProfilesToKeep": 10}


def chart_polls(q, tws, size):
    """The chart's own IBKR requests (ext.py's polls, through IBKRQuotes.history), one at each time the clock passes:
    counted in the pacing, never held, each asking from its last bar (no two alike)."""
    def poll(t):
        req = (CON, "", f"{1800 + int(t)} S", size, "TRADES", True)
        q.pace.note(req, (CON, "TRADES"))
        tws.log.append((t, req, (CON, "TRADES"), "chart"))
    return poll


async def ask_one(m, tws, steps=10):
    """Steps until one request went to TWS (past the pacing's waits)."""
    n = len(own(tws))
    for _ in range(steps):
        await m.ibhist.step()
        if len(own(tws)) > n:
            return
    raise AssertionError("nothing asked")


async def load(m, steps=600):
    """Steps the history until nothing is left to ask (nor held for a while); the number of steps."""
    h = m.ibhist
    for i in range(steps):
        if h._next(h.now()) is None and not any(n.get("retry", 0) > h.now() for n in h.note.values()):
            return i
        await h.step()
    raise AssertionError("still loading")


def own(tws):
    return [x for x in tws.log if x[3] == "own"]


def check_pacing(log):
    """IBKR's three limits over every request TWS got: at most 60 in any 10 minutes, none identical to one of the 15
    seconds before, fewer than 6 of one contract and type in any 2 seconds."""
    log = sorted(log, key=lambda x: x[0])
    for i, (t, req, kind, _) in enumerate(log):
        assert sum(1 for x in log[i:] if x[0] < t + 600) <= 60, f"over 60 in 10 minutes from {t}"
        assert sum(1 for x in log[i:] if x[0] < t + 2 and x[2] == kind) < 6, f"6 of one contract in 2 s from {t}"
        assert not any(r == req and t - u < 15 for u, r, _, _ in log[:i]), f"identical within 15 s: {req}"


# ---- fetching ------------------------------------------------------------------------------------------------------------
def test_a_weekly_pvp_loads_a_years_minutes_newest_first_paced(tmp_path, monkeypatch):
    """A Weekly PVP keeping 20 reads about 20 weeks: 1-minute bars only, a week a request, newest first, each of the
    history's own at least PACE_GAP_S after the last, and the chart's own polls (every 15 s, never held) fit beside them
    under IBKR's limits. The notice's progress counts weeks."""
    m, q, tws, clock = _market(tmp_path, monkeypatch)
    clock.charts = (15, chart_polls(q, tws, "5 mins"))

    async def go():
        m.ibhist.asked("ZIM", "pvp", PVP)
        st = m.ibhist.status("ZIM")
        assert (st["state"], st["done"], st["total"], [x["size"] for x in st["tiers"]]) == ("loading", 0, 20, ["1m"])
        await load(m)
        await asyncio.sleep(0)
    asyncio.run(go())
    mine = own(tws)
    assert all(x[1][3] == "1 min" and x[1][2] == "1 W" for x in mine) and 21 <= len(mine) <= 23
    ends = [datetime.fromisoformat(x[1][1]) for x in mine]
    assert ends == sorted(ends, reverse=True) and ends[0] == datetime.fromtimestamp(NOW / 1000, timezone.utc)
    assert all(b[0] - a[0] >= ibkr.PACE_GAP_S for a, b in zip(mine, mine[1:]))
    assert len(tws.log) > len(mine) + 10   # the chart's own were asked meanwhile
    check_pacing(tws.log)
    st = m.ibhist.status("ZIM")
    assert (st["state"], st["done"], st["total"]) == ("ready", 20, 20)
    n = m.store.db.execute("SELECT COUNT(*), SUM(bv IS NULL AND sv IS NULL) FROM bars_1m WHERE symbol='ZIM'").fetchone()
    assert n[0] == n[1] > 21 * 5 * 960 * 0.9   # every minute IBKR's (no up and down split), pre- and post-market too
    src = [tuple(r) for r in m.store.db.execute("SELECT size, source FROM bars_source WHERE symbol='ZIM'")]
    assert src == [("1m", "ibkr")]
    assert m.store.db.execute("SELECT COUNT(*) FROM bars_coarse").fetchone()[0] == 0


def test_ten_years_load_by_tiers_paced_and_resume_after_a_restart(tmp_path, monkeypatch):
    """A Yearly PVP keeping 10 reads 10 years: the newest week of minutes first, then the daily bars (one request of up
    to 10 years), then the minutes and the 30-minute bars by turns, each tier newest first, under IBKR's limits with
    the chart's own polls beside them. Stopped halfway (the server restarted), a new IbHistory on the same database goes
    on from what is stored: no stretch asked twice, and the whole asked for no more often than in one go."""
    m, q, tws, clock = _market(tmp_path, monkeypatch)
    clock.charts = (15, chart_polls(q, tws, "1 day"))

    async def half():
        m.ibhist.asked("ZIM", "pvp", YEARLY)
        for _ in range(45):
            await m.ibhist.step()
        await asyncio.sleep(0)
    asyncio.run(half())
    first = own(tws)
    sizes = [x[1][3] for x in first]
    assert sizes[0] == "1 min" and sizes[1] == "1 day" and set(sizes[2:10]) == {"1 min", "30 mins"}   # by turns
    st = m.ibhist.status("ZIM")
    assert st["state"] == "loading" and [x["size"] for x in st["tiers"]] == ["1d", "30m", "1m"]
    assert st["tiers"][0]["whole"] and not st["tiers"][1]["whole"] and st["tiers"][1]["unit"] == "month"
    # the server restarts: a new IbHistory on the same database (the symbol still wanted: kept in the settings)
    m.ibhist = ih.IbHistory(m, clock=clock.monotonic, now=clock.now, sleep=clock.sleep)
    assert "ZIM" in m.ibhist.wanted

    async def rest():
        await load(m)
        await asyncio.sleep(0)
    asyncio.run(rest())
    mine = own(tws)
    later = mine[len(first):]
    assert not {x[1] for x in later} & {x[1] for x in first}   # nothing asked again
    for size in ("1 min", "30 mins"):   # each tier newest first, across the restart
        ends = [datetime.fromisoformat(x[1][1]) for x in mine if x[1][3] == size]
        assert ends == sorted(ends, reverse=True), size
    counts = {s: sum(1 for x in mine if x[1][3] == s) for s in ("1 min", "30 mins", "1 day")}
    assert 52 <= counts["1 min"] <= 54 and 37 <= counts["30 mins"] <= 40 and counts["1 day"] == 1, counts
    check_pacing(tws.log)
    st = m.ibhist.status("ZIM")
    assert st["state"] == "ready" and all(x["whole"] for x in st["tiers"])
    rows = {r[0]: r[1] for r in m.store.db.execute("SELECT size, COUNT(*) FROM bars_coarse WHERE symbol='ZIM' GROUP BY size")}
    assert rows["1d"] > 2400 and rows["30m"] > 36 * 20 * 30
    assert {r[0] for r in m.store.db.execute("SELECT DISTINCT source FROM bars_coarse")} == {"ibkr"}


def test_a_tier_ibkr_has_nothing_of_goes_to_the_next(tmp_path, monkeypatch):
    """IBKR has 30-minute bars from 2024 only and the stock from 2019: the 30-minute tier stops where its bars start
    (two empty months), the daily tier where the stock's do; the days before 2024 take daily bars."""
    clock = Clock()
    tws = FakeTWS(clock, listed=ny(2019, 3, 4), listed_30m=ny(2024, 6, 3))
    m, q, tws, clock = _market(tmp_path, monkeypatch, clock, tws)

    async def go():
        m.ibhist.asked("ZIM", "pvp", YEARLY)
        await load(m)
    asyncio.run(go())
    rows = {r[0]: tuple(r)[1:] for r in m.store.db.execute("SELECT size, oldest, spans FROM bars_source WHERE symbol='ZIM'")}
    assert rows["30m"][0] is not None and abs(rows["30m"][0] - ny(2024, 6, 3)) < 31 * 86_400_000
    assert json.loads(rows["30m"][1])[0][0] >= rows["30m"][0]
    first = m.store.db.execute("SELECT MIN(t) FROM bars_coarse WHERE symbol='ZIM' AND size='1d'").fetchone()[0]
    assert first == ny(2019, 3, 4)
    st = m.ibhist.status("ZIM")
    assert st["state"] == "ready" and all(x["whole"] for x in st["tiers"])


# ---- reading: each day from its finest tier -----------------------------------------------------------------------------
def _put(m, size, rows, spans):
    db = m.store.db
    with db:
        if size == "1m":
            db.executemany(ih.UPSERT_1M, rows)
        else:
            db.executemany(ih.UPSERT_COARSE, rows)
        db.execute(ih.SOURCE_UP, ("ZIM", size, "ibkr", json.dumps(spans), None, 0.01, 0))


def test_where_tiers_overlap_the_finer_wins_and_no_day_counts_twice(tmp_path, monkeypatch):
    """Four days held in two or three tiers, with volumes that tell them apart (a minute 1, a 30-minute bar 1,000, a
    day 1,000,000): each day comes from the finest tier covering it whole, once. Friday has daily bars only; Monday
    30-minute and daily bars (the 30-minute ones win); Tuesday all three, but the minutes start at its noon (the
    oldest edge of the minutes: not whole), so its 30-minute bars count and its minutes do not; Wednesday's minutes win.
    A daily bar is placed at the regular hours, 08:30-15:00 CT."""
    m, *_ = _market(tmp_path, monkeypatch)
    fri, mon, tue, wed = date(2026, 2, 27), date(2026, 3, 2), date(2026, 3, 3), date(2026, 3, 4)
    mins, thirty, days = [], [], []
    for d in (fri, mon, tue, wed):
        for t in trading_minutes(ny(d.year, d.month, d.day), ny(d.year, d.month, d.day, 20), 0):
            mins.append(("ZIM", t, 20, 20.5, 19.5, 20, 1, 1))
            if t % (30 * MIN) == 0:
                thirty.append(("ZIM", "30m", t, 20, 20.5, 19.5, 20, 1000, 1, "ibkr"))
        days.append(("ZIM", "1d", ny(d.year, d.month, d.day), 20, 21, 19, 20, 1_000_000, 1, "ibkr"))
    _put(m, "1m", mins, [[ny(2026, 3, 3, 12), ny(2026, 3, 4, 20)]])        # from Tuesday noon
    _put(m, "30m", thirty, [[ny(2026, 3, 2), ny(2026, 3, 4)]])             # Monday and Tuesday whole
    _put(m, "1d", days, [[ny(2026, 2, 27), ny(2026, 3, 5)]])               # every day
    got = list(ih.tiered(m.store.path, "ZIM", ny(2026, 2, 27), ny(2026, 3, 5)))
    by_day = {}
    for b in got:
        d = ih.ny_day(b.t)
        tier = getattr(b, "tier", "1m")
        by_day.setdefault(d, {}).setdefault(tier, 0)
        by_day[d][tier] += b.v
    assert by_day == {fri: {"1d": 1_000_000}, mon: {"30m": 32_000}, tue: {"30m": 32_000}, wed: {"1m": 960}}
    daily = [b for b in got if getattr(b, "tier", "") == "1d"]
    assert [(b.t, b.t + b.span) for b in daily] == [(ct(2026, 2, 27, 8, 30), ct(2026, 2, 27, 15, 0))]
    ts = [b.t for b in got]
    assert ts == sorted(ts)


def test_a_yearly_pvp_on_a_d_chart_takes_all_three_tiers(tmp_path, monkeypatch):
    """A Yearly PVP keeping 10 on ZIM's D chart (its regular hours): this year's profile from 1-minute bars (and the
    30-minute bars before Dec 16), the years back to Dec 2022 from 30-minute bars, the years before from daily bars,
    each period saying which it took; the answer says from when each tier was used. Its profiles' volume is the stock's
    regular-hours volume, every day once (39,000 a day, whatever the tier)."""
    m, q, tws, clock = _market(tmp_path, monkeypatch)

    async def go():
        m.ibhist.asked("ZIM", "pvp", YEARLY)
        await load(m)
        return await m.vp.get("pvp", "ZIM", given={**m.vp.settings("pvp"), **YEARLY}, rth=True)
    d = asyncio.run(go())
    ps = d["profiles"]
    assert len(ps) == 10 and [p["window"][0][:4] for p in ps] == [str(y) for y in range(2017, 2027)]
    tiers = {p["window"][0][:4]: p["tiers"] for p in ps}
    assert tiers["2026"] == ["1m"]   # (the minutes' oldest day, Dec 16, 2025, whole from 30-minute bars)
    assert tiers["2025"] == ["1m", "30m"] and tiers["2024"] == ["30m"] and tiers["2023"] == ["30m"]
    assert tiers["2022"] == ["30m", "1d"] and all(tiers[str(y)] == ["1d"] for y in range(2017, 2022))
    f = d["tier_from"]
    assert ih.ny_day(f["1m"]) == date(2025, 12, 17)   # the first whole day of minutes
    assert date(2022, 11, 14) <= ih.ny_day(f["30m"]) <= date(2022, 12, 19)   # four years back, the last month asked whole
    assert d["ib"]["state"] == "ready" and d["tick"] == 0.01
    for p in ps[:-1]:   # every finished year: its weekdays' regular-hours volume, each day once
        y = int(p["window"][0][:4])
        weekdays = sum(1 for i in range((date(y + 1, 1, 1) - date(y, 1, 1)).days) if (date(y, 1, 1) + timedelta(days=i)).weekday() < 5)
        vol = sum(r[2] + r[3] for r in p["rows"])
        assert abs(vol - 39_000 * weekdays) < 1, (y, vol, weekdays)


def test_rth_reads_the_regular_hours_and_an_intraday_chart_takes_every_minute(tmp_path, monkeypatch):
    """IBKR's minutes are all stored, pre- and post-market too: a Daily PVP on an RTH chart counts 09:30-16:00 New York
    only (39,000 a day), on an ETH chart every minute (39,000 + 570 x 10); each day one profile, from midnight New
    York (the D chart's day)."""
    m, *_ = _market(tmp_path, monkeypatch)
    daily = {"Period": "Daily", "PeriodMultiplier": 1, "ProfilesToKeep": 5}

    async def go():
        m.ibhist.asked("ZIM", "pvp", daily)
        await load(m)
        s = {**m.vp.settings("pvp"), **daily}
        return await m.vp.get("pvp", "ZIM", given=s, rth=True), await m.vp.get("pvp", "ZIM", given=s, rth=False)
    rth, eth = asyncio.run(go())
    vol = lambda p: sum(r[2] + r[3] for r in p["rows"])   # noqa: E731
    done_rth, done_eth = [p for p in rth["profiles"] if p["closed"]], [p for p in eth["profiles"] if p["closed"]]
    assert done_rth and all(abs(vol(p) - 39_000) < 1 for p in done_rth)
    assert done_eth and all(abs(vol(p) - (39_000 + 570 * 10)) < 1 for p in done_eth)
    assert all(p["start"] == ih.ny_open(date.fromisoformat(p["window"][0])) for p in eth["profiles"])
    assert all(p["tiers"] == ["1m"] for p in eth["profiles"])


def test_svp_on_an_intraday_stock_chart_from_its_minutes_never_coarse_bars(tmp_path, monkeypatch):
    """SVP on ZIM's intraday chart: its sessions (08:30-15:00 CT) from the stored minutes, each minute from its bar.
    Days that have only 30-minute or daily bars make no session: a session is never built from them."""
    m, *_ = _market(tmp_path, monkeypatch)

    async def go():
        m.ibhist.asked("ZIM", "prof", {"SessionsToKeep": 5})
        await load(m)
        return await m.vp.get("prof", "ZIM", given={**m.vp.settings("prof"), "SessionsToKeep": 5})
    d = asyncio.run(go())
    ss = d["sessions"]
    assert len(ss) == 5 and all(s["approx"] == 390 for s in ss if s["done"])
    assert all(abs(sum(r[1] + r[2] for r in s["rows"]) - 39_000) < 1 for s in ss if s["done"])
    # a stock with coarse bars only (no minutes): no session
    rows = [("QQQX", "30m", t, 20, 21, 19, 20, 1000, 1, "ibkr") for t in range(ny(2026, 12, 14, 9, 30), ny(2026, 12, 14, 16), 30 * MIN)]
    with m.store.db:
        m.store.db.executemany(ih.UPSERT_COARSE, rows)
        m.store.db.execute(ih.SOURCE_UP, ("QQQX", "30m", "ibkr", json.dumps([[ny(2026, 12, 14), ny(2026, 12, 15)]]), None, 0.01, 0))
    svp = asyncio.run(m.vp.get("prof", "QQQX", given={**m.vp.settings("prof"), "SessionsToKeep": 5}))
    assert svp["sessions"] == []


# ---- keeping current, refusals, other feeds ---------------------------------------------------------------------------
def test_an_open_chart_tops_up_its_newest_minutes_while_the_stock_trades(tmp_path, monkeypatch):
    """Loaded, then TOPUP_S later in regular hours: the minutes since the newest stored one are asked again ("N S",
    the forming minute too), and the forming minute stored before is overwritten. On a Saturday: not asked."""
    m, q, tws, clock = _market(tmp_path, monkeypatch)

    async def go():
        m.ibhist.asked("ZIM", "pvp", PVP)
        await load(m)
        last = m.store.db.execute("SELECT MAX(t) FROM bars_1m WHERE symbol='ZIM'").fetchone()[0]
        before = m.store.db.execute("SELECT c FROM bars_1m WHERE symbol='ZIM' AND t=?", (last,)).fetchone()[0]
        with m.store.db:   # as it stood while forming (stored mid-minute)
            m.store.db.execute("UPDATE bars_1m SET c=c+1 WHERE symbol='ZIM' AND t=?", (last,))
        hi = json.loads(m.store.db.execute("SELECT spans FROM bars_source WHERE symbol='ZIM'").fetchone()[0])[-1][1]
        clock.wall += ih.TOPUP_S * 1000
        tws.change = 0.37
        m.ibhist.asked("ZIM", "pvp", PVP)   # (the chart asks every 3 s)
        n = len(own(tws))
        await ask_one(m, tws)
        req = own(tws)[n:]
        end = int(datetime.fromisoformat(req[0][1][1]).timestamp() * 1000)   # now
        assert len(req) == 1 and req[0][1][2] == f"{math.ceil((end - hi) / 1000) + 120} S"   # since the newest, 2 minutes more
        assert end - hi >= ih.TOPUP_S * 1000
        after = m.store.db.execute("SELECT c FROM bars_1m WHERE symbol='ZIM' AND t=?", (last,)).fetchone()[0]
        newest = m.store.db.execute("SELECT MAX(t) FROM bars_1m WHERE symbol='ZIM'").fetchone()[0]
        assert newest > last and after == before   # asked again and overwritten as it closed
        assert m.store.db.execute("SELECT c FROM bars_1m WHERE symbol='ZIM' AND t=?", (newest,)).fetchone()[0] == \
            round(price(newest + MIN) + 0.37, 2)
        clock.wall = ct(2026, 12, 19, 12, 0)   # Saturday: nothing traded since Friday's 19:00 CT
        m.store.db.execute("UPDATE bars_source SET spans=? WHERE symbol='ZIM'",
                           (json.dumps([[ct(2026, 7, 1), ct(2026, 12, 18, 19, 5)]]),))
        m.ibhist.asked("ZIM", "pvp", PVP)
        assert m.ibhist._job("ZIM", clock.wall) is None
    asyncio.run(go())


def test_a_refusal_and_a_disconnect_are_said_in_place(tmp_path, monkeypatch):
    """TWS answers "no market data permission" (354): the status says so (with when it is asked again, 30 minutes on)
    and nothing more is asked meanwhile; a pacing violation holds every request 10 minutes; with TWS not connected the
    status says that."""
    m, q, tws, clock = _market(tmp_path, monkeypatch)
    tws.refuse = (354, "Requested market data is not subscribed.")

    async def go():
        m.ibhist.asked("ZIM", "pvp", PVP)
        await ask_one(m, tws)
        st = m.ibhist.status("ZIM")
        assert (st["state"], st["size"]) == ("refused", "1m")
        assert st["why"] == "no market data permission for ZIM (IBKR error 354)" and abs(st["retry"] - clock.wall - 30 * 60_000) < 2000
        n = len(own(tws))
        for _ in range(5):
            await m.ibhist.step()
        assert len(own(tws)) == n
        tws.refuse = (162, "Historical Market Data Service error message:Historical data request pacing violation")
        m.ibhist.note.clear()
        await ask_one(m, tws)
        assert m.ibhist.status("ZIM")["state"] == "paced" and q.pace.held_until >= clock.mono + 590
        tws.connected = False
        assert m.ibhist.status("ZIM")["state"] == "offline"
    asyncio.run(go())


def test_never_over_a_futures_feeds_minutes(tmp_path, monkeypatch):
    """A future's symbol (an instrument) is never asked for; a symbol with another feed's minutes stored under it is
    not either (its status says so); an IBKR row is never written over a futures feed's; a stock whose ticker becomes
    a future's root has its IBKR bars removed, the future's own minutes kept."""
    m, q, tws, clock = _market(tmp_path, monkeypatch)
    assert not m.ibhist.can("ES") and m.ibhist.can("ZIM") and not m.ibhist.can("SPX")
    m.store.insert_bars_if_missing("XYZ", [Bar(t=ny(2026, 12, 15, 10), o=5, h=5, l=5, c=5, v=7, bv=4, sv=3, n=2)])
    m.ibhist.asked("XYZ", "pvp", PVP)
    assert m.ibhist.status("XYZ")["state"] == "foreign" and m.ibhist._next(NOW) is None
    assert m.ibhist._store("XYZ", "1m", [(datetime.fromtimestamp(ny(2026, 12, 15, 10) / 1000, timezone.utc), 9, 9, 9, 9, 99, 1)],
                           NOW, 7 * 86_400_000, False) == 0
    with m.store.db:   # even straight in: its row is not IBKR's, so not overwritten
        m.store.db.execute(ih.UPSERT_1M, ("XYZ", ny(2026, 12, 15, 10), 9, 9, 9, 9, 99, 1))
    assert [tuple(r) for r in m.store.db.execute("SELECT o, v, bv, sv FROM bars_1m WHERE symbol='XYZ'")] == [(5, 7, 4, 3)]

    async def go():
        m.ibhist.asked("MET", "pvp", PVP)
        for _ in range(3):
            await m.ibhist.step()
    asyncio.run(go())
    assert m.store.db.execute("SELECT COUNT(*) FROM bars_1m WHERE symbol='MET'").fetchone()[0] > 0
    m.store.insert_bars_if_missing("MET", [Bar(t=ny(2026, 12, 17, 3), o=1, h=1, l=1, c=1, v=1, bv=1, sv=0, n=1)])
    m.ibhist.purge({"MET"})
    assert [tuple(r) for r in m.store.db.execute("SELECT bv FROM bars_1m WHERE symbol='MET'")] == [(1,)]
    assert m.store.db.execute("SELECT COUNT(*) FROM bars_source WHERE symbol='MET'").fetchone()[0] == 0
    assert "MET" not in m.ibhist.wanted


def test_yahoo_only_charts_stay_as_they_were(tmp_path, monkeypatch):
    """Without the IBKR quotes connection a stock's chart has no history here: its ext answer says no "minutes", the
    profiles' API turns it away, and nothing is ever asked."""
    m, q, tws, clock = _market(tmp_path, monkeypatch, feed=False)
    assert not m.ibhist.can("ZIM") and m.ibhist.status("ZIM") == {"state": "none"}
    m.ibhist.asked("ZIM", "pvp", PVP)
    assert m.ibhist.wanted == {} and m.ibhist._next(NOW) is None
    monkeypatch.setenv(ih.YEARS_ENV, "0")
    (tmp_path / "off").mkdir()
    m2, *_ = _market(tmp_path / "off", monkeypatch)
    assert not m2.ibhist.can("ZIM")


def test_the_api_serves_a_stocks_profiles_only_from_ibkr(tmp_path, monkeypatch):
    """GET /api/vp for a stock: answered with its "ib" status when its history comes from IBKR; 404 otherwise."""
    from fastapi.testclient import TestClient
    from chartsrv import app as app_mod
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "none")
    monkeypatch.setenv("CHART_WORKERS", "0")
    with TestClient(app_mod.app) as c:
        assert c.get("/api/vp/pvp?symbol=ZIM").status_code == 404
        m = app_mod.M()
        q = ibkr.IBKRQuotes(NS(ibkr_market_data_type=1))
        m.feed_objs.append(q)   # (not connected)
        r = c.get("/api/vp/pvp?symbol=ZIM")
        assert r.status_code == 200 and r.json()["ib"]["state"] == "offline" and r.json()["profiles"] == []
        assert "ZIM" in m.ibhist.wanted
        assert c.get("/api/vp/pvp?symbol=SPX").status_code == 404


# ---- the page --------------------------------------------------------------------------------------------------------------
NOTES_JS = """
const S = { symbol: 'ZIM' }, TZ_EXCHANGE = 'America/Chicago';
const msToCtInput = (ms) => new Date(ms - 6 * 3600e3).toISOString().slice(0, 16);
/*APP*/
const at = Date.parse('2026-12-16T20:42:00Z');
const tiers = [{ size: '1d', unit: 'year', done: 10, total: 10, whole: true },
  { size: '30m', unit: 'month', done: 3, total: 36, whole: false }, { size: '1m', unit: 'week', done: 14, total: 52, whole: false }];
const out = {
  minutes: vpIbNote({ state: 'loading', done: 14, total: 52, tiers: [{ size: '1m', unit: 'week', done: 14, total: 52 }] }),
  tiers: vpIbNote({ state: 'loading', tiers }),
  paced: vpIbNote({ state: 'paced', tiers: tiers.slice(2), retry: at }),
  refused: vpIbNote({ state: 'refused', size: '1m', why: 'no market data permission for ZIM (IBKR error 354)', retry: at }),
  offline: vpIbNote({ state: 'offline', tiers: tiers.slice(2), last: Date.parse('2026-12-15T21:59:00Z') }),
  ready: vpIbNote({ state: 'ready', tiers }),
  coarse: vpTierNote('pvp', { tier_from: { '1m': Date.parse('2025-12-16T12:00:00Z'), '30m': Date.parse('2022-12-16T12:00:00Z') },
    profiles: [{ tiers: ['1d'] }, { tiers: ['30m', '1d'] }, { tiers: ['30m'] }, { tiers: ['1m', '30m'] }, { tiers: ['1m'] }] }),
  aavp: vpTierNote('aavp', { tier_from: { '1m': Date.parse('2025-12-16T12:00:00Z') }, profile: { tiers: ['1d', '1m'] } }),
  fine: vpTierNote('pvp', { profiles: [{ tiers: ['1m'] }] }),
  tipDaily: vpTierTip('pvp', { tiers: ['1d'], window: ['2019-01-01', '2020-01-01'] }),
  tipMixed: vpTierTip('aavp', { tiers: ['1m', '30m', '1d'], window: ['2020-01-01', '2030-01-01'] }),
  svp: vpSvpNote({ sessions: [1, 2], ib: { state: 'ready', minutes_from: Date.parse('2026-12-14T09:00:00Z') } }, { SessionsToKeep: 20 }),
};
console.log(JSON.stringify(out));
"""

BANNED = ("buy", "sell", "bullish", "bearish", "support", "resistance", "target", "will", "should", "expect", "\u2014")


@needs_node
def test_the_notice_and_hover_wording():
    out = run_app(["VP_TIER_WORDS", "vpCtTime", "vpDay", "vpIbNote", "vpTierNote", "vpSvpNote", "vpTierTip"], NOTES_JS)
    assert out["minutes"] == "Loading 1-minute history from Interactive Brokers: 14 of 52 weeks."
    assert out["tiers"] == ("Loading history from Interactive Brokers: daily bars: done; 30-minute bars: 3 of 36 months; "
                            "1-minute bars: 14 of 52 weeks.")
    assert out["paced"] == ("Loading 1-minute history from Interactive Brokers: 14 of 52 weeks, paused for IBKR's request "
                            "limits until 14:42 CT.")
    assert out["refused"] == ("Interactive Brokers refused ZIM's 1-minute bars: no market data permission for ZIM (IBKR "
                              "error 354). Asking again at 14:42 CT.")
    assert out["offline"] == ("Interactive Brokers is not connected, so no history of ZIM loads from it (its 1-minute bars "
                              "here end Dec 15, 2026 15:59 CT). Connections > Interactive Brokers.")
    assert out["ready"] == ""
    assert out["coarse"] == ("Periods before Dec 16, 2025 from 30-minute bars, before Dec 16, 2022 from daily bars: the "
                             "volume at each price is spread over each bar's range, so older profiles are coarser.")
    assert out["aavp"] == ("AAVP: its stretch before Dec 16, 2025 from daily bars: the volume at each price is spread over "
                           "each bar's range, so the older part is coarser.")
    assert out["fine"] == ""
    assert out["tipDaily"] == "PVP from 2019-01-01, this period: daily bars"
    assert out["tipMixed"] == "AAVP from 2020-01-01, this period: 1-minute, 30-minute and daily bars"
    assert out["svp"] == ("SVP: no sessions before Dec 14, 2026: the 1-minute bars of ZIM here start then, and a session "
                          "is not built from 30-minute or daily bars.")
    for k, text in out.items():
        assert not any(w in f" {text.lower()} " for w in (f" {b.lower()}" for b in BANNED)), (k, text)


GATE_JS = """
const S = { st: {}, stHidden: {}, vpErr: {}, vp: {}, vpSet: {}, bars: [{ t: 0 }], symbol: 'ZIM', spec: '1D', kind: 'time', ext: { minutes: 'ibkr', tick: 0.01 },
  instruments: {}, replay: null };
const indReady = () => true, baseOf = (k) => k.split('_')[0], inst = () => ({ tick_size: 0.01 }), VP_KINDS = ['prof', 'aavp', 'pvp'];
const isTime = () => true, calSpec = (spec = S.spec) => /^\\d+[DWM]$/.test(spec), specSeconds = () => 60, TZ_EXCHANGE = 'America/Chicago';
const barCloseMs = () => 0, extClose = () => 1, pxTick = (x) => x, msToCtInput = (ms) => new Date(ms - 6 * 3600e3).toISOString().slice(0, 16);
const EXT_OFF = { lv: 1, prof: 1, aavp: 1, pvp: 1, fp: 1 }, isVw = () => false, isOr = () => false, ixPairOf = () => null;
/*APP*/
const out = {};
S.st.pvp = true; S.vpSet.pvp = { SessionsToKeep: 20 };
S.vp.pvp = { symbol: 'ZIM', tick: 0.01, profiles: [], ib: { state: 'loading', tiers: [{ size: '1m', unit: 'week', done: 3, total: 21 }] } };
const b = vpBase('pvp');
out.ibkr = { cal: b.cal, ext: b.ext, note: b.ibNote, end: b.barEnd({ t: 0 }), blocked: stBlocked({ key: 'pvp' }), other: stBlocked({ key: 'fp' }) };
S.ext = { minutes: '' };
out.yahoo = { base: vpBase('pvp'), blocked: stBlocked({ key: 'pvp' }), other: stBlocked({ key: 'fp' }) };
console.log(JSON.stringify(out));
"""


@needs_node
def test_the_profiles_work_on_an_ibkr_stock_chart_and_stay_off_on_a_yahoo_one():
    out = run_app(["extMinutes", "vpOnExt", "VP_TIER_WORDS", "vpCtTime", "vpDay", "vpIbNote", "vpTierNote", "vpSvpNote",
                   "vpIntraday", "vpBase", "stBlocked"], GATE_JS)
    assert out["ibkr"] == {"cal": True, "ext": True, "note": "Loading 1-minute history from Interactive Brokers: 3 of 21 weeks.",
                           "end": 1, "blocked": "", "other": "Needs this app's own futures trades"}
    assert out["yahoo"] == {"base": None, "blocked": "Needs this app's own futures trades: there are no 1-minute bars of ZIM here",
                            "other": "Needs this app's own futures trades"}


DRAW_JS = """
/*STUDIES*/
const sessionDay = (ms) => new Date(ms + 7 * 3600e3 - 6 * 3600e3).toISOString().slice(0, 10);   // (CST)
const ct = (s) => Date.parse(s + '-06:00'), D = 86400e3;
// a stock's D chart (ext.py): each day's bar stamped at the 17:00 CT open before it, weekdays Nov 30 to Dec 11, 2026
const bars = [];
for (let d = 0; d < 14; d++) {
  const t = ct('2026-11-29T17:00:00') + d * D, day = new Date(t + D).getUTCDay();
  if (day > 0 && day < 6) bars.push({ t, o: 20, h: 21, l: 19, c: 20 });
}
const n = bars.length, sp = 10;
const ts = { getVisibleLogicalRange: () => ({ from: 0, to: n - 1 }), logicalToCoordinate: (i) => i * sp, options: () => ({ barSpacing: sp }) };
const chart = { timeScale: () => ts }, series = { coordinateToPrice: (y) => 100 - y / 10, priceToCoordinate: (p) => (100 - p) * 10 };
let drawn = [];
const vpBox = () => {}, vpLevel = () => {};
const vpMinuteRows = (ctx, p, tick, o, v, left, right) => { drawn.push({ left, right }); };
const v = vpView(chart, series, bars, 0, 1000);
// two weekly profiles as the server sends a stock's: from midnight New York (23:00 CT the day before) to the last
// regular-hours minute's end (15:00 CT)
const prof = (start, last, tiers) => ({ start, last, rows: [[1900, 2100, 1, 1]], max: 2, high_edge: 21, low_edge: 19, tiers, window: ['x'] });
const s = { set: { Placement: 'Left', WidthPercent: 100, ShowProfile: true }, bars, cal: true, hits: [],
  d: { profiles: [prof(ct('2026-11-29T23:00:00'), ct('2026-12-04T15:00:00'), ['1m']), prof(ct('2026-12-06T23:00:00'), ct('2026-12-11T15:00:00'), ['1d'])] } };
drawPvp(null, 200, 1000, v, s);
console.log(JSON.stringify({ drawn, hits: s.hits.map((h) => [h.left, h.right, h.top, h.bottom, h.p.tiers[0]]) }));
"""


@needs_node
def test_a_stocks_weekly_profiles_draw_across_their_days_on_its_d_chart():
    """On a stock's D chart (its days' bars stamped at the 17:00 CT open before), a week's profile from midnight New
    York on Monday to Friday's regular close runs from Monday's bar to Friday's, edge to edge; each one drawn is kept
    for its hover text (its tiers)."""
    from test_vp_calendar import part
    js = DRAW_JS.replace("/*STUDIES*/", "\n".join(part(f) for f in ("barIndexFrom", "barIndexTo", "logicalX", "vpView",
                                                                     "vpHalfBar", "vpHit", "drawPvp")))
    import subprocess
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out["drawn"] == [{"left": -5, "right": 45}, {"left": 45, "right": 95}]
    assert out["hits"] == [[-5, 45, 790, 810, "1m"], [45, 95, 790, 810, "1d"]]
