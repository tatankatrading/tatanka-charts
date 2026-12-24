"""The journal's numbers: averages and how sure they are, the equity curve and its drawdown, the groups a trade falls in
and the filters over them. Pure: trades in (journal.trades() with what journal_report.py adds), numbers out.

Only counted trades make a statistic: closed, with a known P&L. Money (net, curve, drawdown, profit factor) is always
the whole trade's; averages and their intervals are of a trade's net or of its net a contract closed (unit).

An entry is one decision: the same order sent to several accounts (one side of one market within COPY_MS) counts once in
"few" (under FEW entries nothing is concluded) and in the losing run, and never changes money.

The interval of an average leaves out one day at a time (the days a trader has are the independent part, not the trades
of one morning), so ten scalps of one good day, or copies of a trade, do not make it look surer."""
import math
import re
from collections import defaultdict
from datetime import date, timedelta

from . import sessions
from .daily_levels import levels_root
from .journal import outcome

FEW = 30          # entries under which a group is marked few and has no interval
MIN_DAYS = 5      # days an interval needs
COPY_MS = 5_000   # the same entry on another account within this: a copy of one decision
CURVE_MAX, CURVE_RUNS = 4_000, 1_000   # a curve of more trades is thinned to these runs' lowest, highest and last points
CENT = 1e-6       # sums of cents differ in their last bits: nearer than this is equal

# Student's t, 97.5%, for 1 to 30 degrees of freedom; above, its expansion about the normal's
T975 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110,
        2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042)


def t975(v: int) -> float:
    if v <= len(T975):
        return T975[v - 1]
    z = 1.959964
    return (z + (z**3 + z) / (4 * v) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * v**2)
            + (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / (384 * v**3))


# --- one trade ----------------------------------------------------------------------------------------------------
def counted(t: dict) -> bool:
    return not t["open"] and t["net"] is not None


def value(t: dict, unit: str = "trade") -> float:
    """What averages are made of: the trade's net, or its net a contract closed."""
    return t["net"] / t["traded"] if unit == "contract" else t["net"]


def trade_date(ts_ms: int) -> date:
    """The trade date of a moment: from 17:00 CT the next day's."""
    return (sessions.to_ct(ts_ms) + timedelta(hours=7)).date()


def order(t: dict) -> tuple:
    """The curve's order: as they closed; practice trades (they have `made`) as they were practiced."""
    return t.get("made") or 0, t["exit_ts"] or 0, t["entry_ts"], t["account"], t["key"]


def r2(x):
    return None if x is None else round(x, 2) + 0.0   # (never -0.0)


# --- averages and how sure they are -----------------------------------------------------------------------------------
def _by_day(rows) -> tuple[int, float, dict]:
    """rows of (day, x) -> how many, their mean, {day: [how many, sum of (x - mean)]}."""
    n = len(rows)
    m = math.fsum(x for _, x in rows) / n
    days = defaultdict(lambda: [0, 0.0])
    for d, x in rows:
        days[d][0] += 1
        days[d][1] += x - m
    return n, m, days


def interval(rows: list[tuple]) -> tuple[float, float | None, float | None]:
    """(average, low, high) of (day, x) rows: the 95% interval from how far the average moves without each day in turn.
    With as many trades every day it is sqrt(D/(D-1) x sum r^2) / n, with one a day the ordinary t interval. No low
    and high on under MIN_DAYS days."""
    n, m, days = _by_day(rows)
    D = len(days)
    if D < MIN_DAYS:
        return m, None, None
    h = t975(D - 1) * math.sqrt((D - 1) / D * math.fsum((r / (n - k)) ** 2 for k, r in days.values()))
    return m, m - h, m + h


def diff(a: list[tuple], b: list[tuple]) -> tuple[float, float | None, float | None]:
    """(average of a less that of b, low, high), leaving out each day of either in turn. The side with fewer days sets how
    sure it can be, and each needs MIN_DAYS of its own: one day's trades would add no doubt at all."""
    na, ma, da = _by_day(a)
    nb, mb, db = _by_day(b)
    d = ma - mb
    if min(len(da), len(db)) < MIN_DAYS:
        return d, None, None
    q = []
    for day in {*da, *db}:
        ka, ra = da.get(day, (0, 0.0))
        kb, rb = db.get(day, (0, 0.0))
        q.append((rb / (nb - kb) - ra / (na - ka)) ** 2)
    D = len(q)
    h = t975(min(len(da), len(db)) - 1) * math.sqrt((D - 1) / D * math.fsum(q))
    return d, d - h, d + h


def _rows(trs: list[dict], unit: str) -> list[tuple]:
    return [(t["date"], value(t, unit)) for t in trs]


def compare(a: list[dict], b: list[dict], unit: str = "trade") -> dict:
    """Two groups' averages: a, b (entries) and da, db (days) of each, d their difference with its interval, why there is
    none: "few" entries or "days"."""
    a, b = [t for t in a if counted(t)], [t for t in b if counted(t)]
    out = {"a": _entries(a), "b": _entries(b), "da": len({t["date"] for t in a}), "db": len({t["date"] for t in b}),
           "d": None, "lo": None, "hi": None, "why": ""}
    if min(out["a"], out["b"]) < FEW:
        return {**out, "why": "few"}
    if min(out["da"], out["db"]) < MIN_DAYS:
        return {**out, "why": "days"}
    d, lo, hi = diff(_rows(a, unit), _rows(b, unit))
    return {**out, "d": r2(d), "lo": r2(lo), "hi": r2(hi)}


# --- entries: one decision sent to several accounts is one -----------------------------------------------------------------
def entries(trs: list[dict], practice: bool = False) -> int:
    """Numbers each counted trade's entry (t["entry_no"]) and returns how many there are. In time order, a trade joins the
    first entry of its market (MES with ES) and side made at most COPY_MS before it that has no trade of its account yet. A
    practice trade is always its own: two replays of a morning are two decisions."""
    n, recent = 0, defaultdict(list)
    for t in sorted((t for t in trs if counted(t)), key=lambda t: (t["entry_ts"], t["account"], t["key"])):
        near = recent[(levels_root(t["symbol"]), t["side"])]
        near[:] = [e for e in near if t["entry_ts"] - e[0] <= COPY_MS]
        e = None if practice else next((e for e in near if t["account"] not in e[1]), None)
        if e is None:
            e = (t["entry_ts"], set(), n)
            near.append(e)
            n += 1
        e[1].add(t["account"])
        t["entry_no"] = e[2]
    return n


def _entries(trs: list[dict]) -> int:
    return len({t["entry_no"] for t in trs})


# --- a set of trades in numbers ---------------------------------------------------------------------------------------
def group(trs: list[dict], unit: str = "trade") -> dict:
    """A group's row: its counts, net, average with its interval, and why there is none ("few" entries, or 30 and more on
    too few "days")."""
    done = [t for t in trs if counted(t)]
    wins, losses = (sum(1 for t in done if outcome(t["net"]) == k) for k in (1, -1))
    n, e = len(done), _entries(done)
    avg, lo, hi = interval(_rows(done, unit)) if n else (None, None, None)
    few = e < FEW
    return {"n": n, "entries": e, "wins": wins, "losses": losses, "scratch": n - wins - losses,
            "win_rate": r2(wins / n * 100) if n else None, "net": r2(math.fsum(t["net"] for t in done)), "avg": r2(avg),
            "lo": None if few else r2(lo), "hi": None if few else r2(hi),
            "why": "few" if few else "days" if lo is None else "", "few": few}


def day_bars(trs: list[dict], on=()) -> list[dict]:
    """Each day's net and trades, oldest first; on: the days a filter has picked (day ids)."""
    days = defaultdict(list)
    for t in trs:
        if counted(t):
            days[t["day"]].append(t["net"])
    spans = [_day_span(g) for g in on]
    return [{"date": d, "net": r2(math.fsum(v)), "trades": len(v), "on": any(a <= d <= b for a, b in spans)}
            for d, v in sorted(days.items())]


def curve(trs: list[dict], days: bool = False) -> tuple[list[list], dict]:
    """The equity curve of the counted trades in order(): [[exit ms, net, total, highest total so far], ...], and its largest
    drawdown: {"max", "from": the day of the trade that set the high it fell from (None: the start), "to", "back": the day
    it was made good (None: not yet), "now"}, with `at`, the places of its two ends in the list. days: each point's day
    last (practice: the day practiced, which its exit's time in the market does not tell)."""
    done = sorted((t for t in trs if counted(t)), key=order)
    pts, dd = _walk([(t["exit_ts"], t["net"], t["day"]) for t in done])
    return [[*p, t["day"]] for p, t in zip(pts, done)] if days else pts, dd


def by_day(trs: list[dict]) -> tuple[list[list], dict]:
    """curve() over the days' sums: [["2026-12-18", net, total, high], ...] and its drawdown, usually a smaller one."""
    days = defaultdict(list)
    for t in trs:
        if counted(t):
            days[t["day"]].append(t["net"])
    return _walk([(d, math.fsum(v), d) for d, v in sorted(days.items())])


def _walk(steps: list[tuple]) -> tuple[list[list], dict]:
    pts, cum, peak, peak_at = [], 0.0, 0.0, None
    most, ends, high = 0.0, (None, None), 0.0
    back = None
    for i, (x, net, day) in enumerate(steps):
        cum += net
        if cum > peak + CENT:
            peak, peak_at = cum, i
        pts.append([x, r2(net), r2(cum), r2(peak)])
        if peak - cum > most + CENT:   # the first of equals
            most, ends, high, back = peak - cum, (peak_at, i), peak, None
        elif most and back is None and cum >= high - CENT:
            back = day
    a, b = ends
    return pts, {"max": r2(most), "from": None if a is None else steps[a][2], "to": None if b is None else steps[b][2],
                 "back": back, "now": r2(peak - cum), "at": [a, b]}


def thin(pts: list, keep=(), most: int = CURVE_MAX, runs: int = CURVE_RUNS) -> list:
    """A curve of over `most` points as `runs` equal runs' lowest, highest and last points, and those at `keep`."""
    n = len(pts)
    if n <= most:
        return pts
    at = {i for i in keep if i is not None}
    for k in range(runs):
        run = range(k * n // runs, (k + 1) * n // runs)
        at |= {min(run, key=lambda i: pts[i][2]), max(run, key=lambda i: pts[i][2]), run[-1]}
    return [pts[i] for i in sorted(at)]


def losing_run(trs: list[dict]) -> dict:
    """The most losing entries in a row, each judged by the sum over its trades, in the order of its last one: {"n", "net",
    "from": the day of the first}. A win ends a run, a scratch neither adds nor ends one; the first of equals."""
    last, net = {}, defaultdict(float)
    for t in sorted((t for t in trs if counted(t)), key=order):
        e = t["entry_no"]
        last.pop(e, None)      # (its place is its last trade's)
        last[e] = t["day"]
        net[e] += t["net"]
    best, n, total, since = {"n": 0, "net": 0.0, "from": None}, 0, 0.0, None
    for e, day in last.items():
        o = outcome(net[e])
        if o > 0:
            n, total, since = 0, 0.0, None
        elif o < 0:
            n, total, since = n + 1, total + net[e], since or day
            if n > best["n"]:
                best = {"n": n, "net": r2(total), "from": since}
    return best


def summary(trs: list[dict], unit: str = "trade") -> dict:
    """The set's numbers. The average a trade is also its expectancy (win% x average win + loss% x average loss); of_loss
    is it as a share of the average loss. bare: the trades whose fills came with no commission, so their net is before it."""
    done = [t for t in trs if counted(t)]
    wins, losses = ([t for t in done if outcome(t["net"]) == k] for k in (1, -1))
    mean = lambda ts: math.fsum(value(t, unit) for t in ts) / len(ts) if ts else None   # noqa: E731
    g, avg, avg_loss = group(done, unit), mean(done), mean(losses)
    won, lost = math.fsum(t["net"] for t in wins), math.fsum(t["net"] for t in losses)
    dd = {k: v for k, v in curve(done)[1].items() if k != "at"}
    return {"trades": g["n"], "entries": g["entries"], "open": sum(1 for t in trs if t["open"]),
            "unseen": sum(1 for t in trs if not t["open"] and t["net"] is None),
            **{k: g[k] for k in ("wins", "losses", "scratch", "win_rate", "net", "avg", "lo", "hi", "why", "few")},
            "commission": r2(math.fsum(t["commission"] for t in done)), "bare": sum(1 for t in done if not t["commission"]),
            "of_loss": round(avg / -avg_loss, 4) if losses else None, "avg_win": r2(mean(wins)), "avg_loss": r2(avg_loss),
            "profit_factor": round(won / -lost, 4) if losses else None,
            "largest_win": r2(max(t["net"] for t in wins)) if wins else None,
            "largest_loss": r2(min(t["net"] for t in losses)) if losses else None,
            "drawdown": {**dd, "by_day": by_day(done)[1]["max"]}, "run": losing_run(done)}


# --- groups -------------------------------------------------------------------------------------------------------------
# Every way the trades are split: {id: (title, note, its groups in order)}. None for the groups: the ones there are, by
# count, then name (accounts by name).
_HALF = [(f"{h:02d}{m:02d}", f"{h:02d}:{m:02d}") for h in range(7, 16) for m in (0, 30)]
_SIDE = 50   # the most levels a side of the pivot (amt.levels_from_prices)
_LADDER = [(n, n) for n in [*(f"R{i}" for i in range(_SIDE, 0, -1)), "P", *(f"S{i}" for i in range(1, _SIDE + 1))]]
_DAYS = (("mon", "Mon"), ("tue", "Tue"), ("wed", "Wed"), ("thu", "Thu"), ("fri", "Fri"), ("sat", "Sat"), ("sun", "Sun"))
_HOLD = ((0, "0", "Under 1 min"), (60, "1", "1 to 5 min"), (300, "5", "5 to 15 min"), (900, "15", "15 to 30 min"),
         (1800, "30", "30 to 60 min"), (3600, "60", "1 to 2 h"), (7200, "120", "2 h or more"))
_SIZE = ((1, "1", "1"), (2, "2", "2"), (3, "3", "3"), (4, "4", "4 to 5"), (6, "6", "6 to 10"), (11, "11", "11 to 20"), (21, "21", "Over 20"))
_DIST = ((0, "0", "Under 1%"), (1, "1", "1 to 2%"), (2, "2", "2 to 3%"), (3, "3", "3 to 5%"), (5, "5", "5 to 10%"), (10, "10", "10% or more"))
DIMS = {
    "at": ("Trades at levels", "", (("yes", "At a level"), ("touch", "At the touch"), ("after", "After the reaction"),
                                    ("no", "Not at a level"), ("none", "No levels known"))),
    "act": ("Fade or with the break", "", (("fade", "Fade"), ("with", "With the break"), ("unclear", "Unclear"))),
    "level": ("By level", "", _LADDER),
    "prior": ("On a prior-day level", "", (("yes", "Yes"), ("no", "No"), ("none", "Not known"))),
    "which": ("Which prior-day level", "A level near two of them counts in both.",
              tuple((x, {"high": "High", "low": "Low", "close": "Close"}.get(x, x)) for x in ("high", "low", "close", "POC", "VAH", "VAL"))),
    "dist": ("Distance to the level", "In % of the average day's range.", tuple(x[1:] for x in _DIST)),
    "tod": ("Time of day (entry, CT)", "", (("eve", "17:00 to 24:00"), ("night", "00:00 to 07:00"), *_HALF,
                                            ("break", "16:00 to 17:00"), ("none", "Not known"))),
    "dow": ("Day of week", "", (*_DAYS, ("none", "Not known"))),
    "side": ("Long or short", "", (("long", "Long"), ("short", "Short"))),
    "symbol": ("Symbol", "", None),
    "hold": ("How long it was held", "", (*(x[1:] for x in _HOLD), ("none", "Not known"))),
    "size": ("Size", "The most contracts held at once.", tuple(x[1:] for x in _SIZE)),
    "tag": ("Tag", "A trade with two tags counts in both.", None),
    "account": ("Account", "", None),
}
IF_ANY = {("tod", "break"), ("tod", "none"), ("dow", "sat"), ("dow", "sun"), ("dow", "none"), ("hold", "none")}
# the groups that make a scale: listed from the first used to the last, the empty ones between with 0
SCALES = {"level": {g for g, _ in _LADDER}, "dist": {x[1] for x in _DIST}, "tod": {g for g, _ in _HALF},
          "hold": {x[1] for x in _HOLD}, "size": {x[1] for x in _SIZE}}
CARDS = [d for d in DIMS if d != "at"]   # the full view's, in order (trades at levels has a place of its own)
_DAY = re.compile(r"^(\d{4}-\d\d-\d\d)(?:\.\.(\d{4}-\d\d-\d\d))?$")


def _step(steps, x) -> str:
    return next(s[1] for s in reversed(steps) if x >= s[0])


def _classify(t: dict, dim: str) -> list[str]:
    lv = t.get("lv") or {}
    at, on = lv.get("state") in ("touch", "after"), lv.get("on")
    known = not t["from_position"]   # its entry's time is its position's, not the entry's
    if dim == "at":
        return {"touch": ["yes", "touch"], "after": ["yes", "after"], "away": ["no"]}.get(lv.get("state"), ["none"])
    if dim == "act":
        return [lv["act"]] if at else []
    if dim == "level":
        return [lv["name"]] if at else []
    if dim == "prior":
        return ["none" if on is None else "yes" if on else "no"] if at else []
    if dim == "which":
        return [k for k, _ in on] if at and on else []
    if dim == "dist":
        return [_step(_DIST, lv["pct"])] if lv.get("pct") is not None else []
    if dim == "tod":
        ct = sessions.to_ct(t["entry_ts"])
        half = f"{ct.hour:02d}{ct.minute // 30 * 30:02d}"
        return ["none" if not known else "eve" if ct.hour >= 17 else "break" if ct.hour == 16 else "night" if ct.hour < 7 else half]
    if dim == "dow":
        return [_DAYS[trade_date(t["entry_ts"]).weekday()][0] if known else "none"]
    if dim == "hold":
        return ["none" if not known or t["held"] is None else _step(_HOLD, t["held"] / 1000)]
    if dim == "size":
        return [_step(_SIZE, t["qty"])]
    if dim == "tag":
        return t["tags"] or [""]
    return [t[dim]]   # side, symbol, account, day


def classify(t: dict, dim: str) -> list[str]:
    """The groups of `dim` a trade is in (kept with it: every card and filter asks)."""
    seen = t.setdefault("_in", {})
    if dim not in seen:
        seen[dim] = _classify(t, dim)
    return seen[dim]


def _listed(dim: str, used: set[str], count) -> list[tuple[str, str]]:
    """A card's rows (id, label): its own groups, but for the ones only listed when used, a scale from its first used to
    its last; or the names there are."""
    fixed, scale = DIMS[dim][2], SCALES.get(dim, ())
    if fixed is None:
        return [(g, g or "No tag") for g in sorted(used, key=lambda g: (g == "", 0 if dim == "account" else -count(g), g.lower(), g))]
    at = [i for i, (g, _) in enumerate(fixed) if g in used and g in scale]
    return [(g, label) for i, (g, label) in enumerate(fixed)
            if (bool(at) and at[0] <= i <= at[-1] if g in scale else g in used or (dim, g) not in IF_ANY)]


def breakdown(trs: list[dict], dim: str, unit: str = "trade", on=()) -> list[dict]:
    """The rows of one card, in its order; `on`: the ids a filter has picked (always listed, so they can be let go)."""
    inside = defaultdict(list)
    for t in trs:
        if counted(t):
            for g in classify(t, dim):
                inside[g].append(t)
    rows = _listed(dim, {*inside, *on}, lambda g: len(inside.get(g, ())))
    return [{"id": g, "label": label, **group(inside.get(g, []), unit), "on": g in on} for g, label in rows]


# --- filters ------------------------------------------------------------------------------------------------------------
def parse_only(only: list[str]) -> dict[str, set[str]]:
    """["tod:0900", "side:long", ...] -> {"tod": {"0900"}, ...}; ValueError on one there is not."""
    out = defaultdict(set)
    for x in only:
        dim, sep, g = x.partition(":")
        if not sep or not (dim in DIMS or (dim == "day" and _day_span(g))):
            raise ValueError(f"unknown filter {x if dim == 'day' else dim}"[:80])
        out[dim].add(g)
    return dict(out)


def _day_span(g: str) -> tuple[str, str] | None:
    """A day filter's first and last day: "2026-12-18", or "2026-12-14..2026-12-18"."""
    m = _DAY.match(g)
    try:
        a, b = (date.fromisoformat(x).isoformat() for x in (m[1], m[2] or m[1])) if m else (None, None)
    except ValueError:
        return None
    return (a, b) if a and a <= b else None


def _passes(t: dict, dim: str, want: set[str]) -> bool:
    if dim == "day":
        return any(a <= t["day"] <= b for a, b in map(_day_span, want)) if t["day"] else False
    return any(g in want for g in classify(t, dim))


def keep(trs: list[dict], only: dict[str, set[str]], but: str | None = None) -> list[dict]:
    """The trades every filter lets through: any of the groups picked in one dim, all of the dims. but: without that
    dim's own, so a card still shows the groups beside the ones picked in it."""
    want = [(d, g) for d, g in only.items() if d != but]
    return [t for t in trs if all(_passes(t, d, g) for d, g in want)]
