"""Opening range and session levels: the chart's study (web/studies.js orCompute, orPeriods; app.js 'orng') worked out
here the same way, for its alerts. From 1-minute bars of the symbol's hours (all hours, or the regular hours on an RTH
chart):

- a session is a trade date, as the 1D chart's bars: from its 17:00 CT open to its close, a holiday halt's short
  session counted toward the next trade date (sessions.fold_trade_date, the chart's taTradeDay);
- an opening range window starts at the regular-hours open ("rth": ES and NQ 08:30 CT, CL 08:00, GC 07:20), at the
  17:00 CT Globex open the evening before ("globex"), at London's 08:00 ("london") or at a time ("HH:MM", from 17:00 on
  the evening before), and lasts `min` minutes, or to the regular-hours open or close or London's 08:00 (`to`: "rth",
  "close", "london"), which follow the market; its high and low are those of the minutes opening in it; its lines run
  from its end to the regular-hours close when it starts in regular hours and ends before it, else to the 16:00 CT
  Globex close, a holiday's halt or early close ending them sooner;
- the session's open, high, low and mid (as of each minute), the regular-hours open (the first trade at or after it),
  the prior session's high, low and close (its last trade before its regular-hours close: 15:00 CT on ES), and the
  prior week's and month's high and low from the 1D bars (weeks Monday to Friday, months by trade date).

The first two trade dates in the minutes given are left out: the first can start part way through, and the second is
only the prior session of the third. Tests hold this to the chart's code on the same bars (tests/test_orng.py)."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import sessions

LINES = ("hi", "lo", "open", "mid", "rth_open", "prior_hi", "prior_lo", "prior_close", "week_hi", "week_lo", "month_hi",
         "month_lo")
OR_LINES = ("high", "low", "mid", "ext")
NAMES = {"hi": "session high", "lo": "session low", "open": "session open", "mid": "session mid",
         "rth_open": "RTH open", "prior_hi": "prior high", "prior_lo": "prior low", "prior_close": "prior close",
         "week_hi": "prior week high", "week_lo": "prior week low", "month_hi": "prior month high",
         "month_lo": "prior month low"}
MAX_MIN = 1380            # a window's minutes: up to a whole Globex session
DAY_MS = 86_400_000
LONDON = ZoneInfo("Europe/London")
ENDS = {"rth": "RTH", "close": "close", "london": "London"}   # where a window can end besides after its minutes, and its name


def ct(day: date, hhmm: str) -> int:
    return sessions._ct_ms(day, hhmm)


def holiday(day: date, group: str | None) -> str | None:
    """CME's hours that day for the group: "closed", a halt's or early close's "HH:MM", or None (studies.js orHoliday)."""
    d = sessions.holidays().get(day) if group else None
    if not d:
        return None
    if d.get("closed"):
        return "closed"
    return sessions._time_for(d.get("halt"), group) or sessions._time_for(d.get("close"), group)


def ends(day: date, rth, rth_only: bool, group: str | None) -> dict:
    """Where a trade date's lines end (studies.js orEnds): glx the Globex close, rth the regular-hours close, end the
    session's."""
    hol = holiday(day, group)
    cut = ct(day, hol) if hol and hol != "closed" else float("inf")
    glx = min(ct(day, "16:00"), cut)
    rth_end = min(ct(day, rth[1]), cut) if rth else glx
    return {"glx": glx, "rth": rth_end, "end": rth_end if rth_only else glx}


def win_start(day: date, start: str, rth) -> int | None:
    """A window's start on trade date day (studies.js orWinStart)."""
    if start == "rth":
        return ct(day, rth[0]) if rth else None
    if start == "globex":
        return ct(day - timedelta(days=1), "17:00")
    if start == "london":
        return london(day)
    if not valid_time(start):
        return None
    return ct(day - timedelta(days=1) if start >= "17:00" else day, start)


def london(day: date) -> int:
    """08:00 in London that day (studies.js orLondon): 02:00 CT, or 03:00 where only one of the two has moved its clocks."""
    return int(datetime.combine(day, time(8), LONDON).timestamp() * 1000)


def win_end(day: date, w: dict, start: int, e: dict, rth) -> int | None:
    """A window's end: its minutes after its start, or where `to` says (studies.js orWinEnd); e: ends()."""
    to = w.get("to")
    if not to:
        return start + w["min"] * 60_000
    if to == "london":
        return london(day)
    return None if not rth else ct(day, rth[0]) if to == "rth" else e["rth"]


def valid_time(v) -> bool:
    return isinstance(v, str) and len(v) == 5 and v[2] == ":" and v[:2].isdigit() and v[3:].isdigit() \
        and int(v[:2]) < 24 and int(v[3:]) < 60


def _from(minutes, ms, lo=0, hi=None) -> int:
    hi = len(minutes) if hi is None else hi
    while lo < hi:
        m = (lo + hi) >> 1
        if minutes[m][0] < ms:
            lo = m + 1
        else:
            hi = m
    return lo


class _Days:
    """Trade dates by minute, cached per hour (the chart's sessionDay is cached so too)."""

    def __init__(self, group):
        self.group, self.cache = group, {}

    def __call__(self, t: int) -> date:
        h = t // 3_600_000
        d = self.cache.get(h)
        if d is None:
            d = self.cache[h] = sessions.fold_trade_date((sessions.to_ct(h * 3_600_000) + timedelta(hours=7)).date(), self.group)
        return d


def compute(minutes, rth, rth_only: bool, windows, days: int, as_of: float, group: str | None, cut: int | None = None) -> list[dict]:
    """The levels of the latest `days` trade dates in minutes ((t, o, h, l, c) in time order), as studies.js orCompute
    gives them: each {day, i0, i1, start, end, glx, rth_end, open, hi, lo, rth_at, rth_open, prior: {hi, lo, close},
    wins: [{start, end, line_end, hi, lo, done} or None], dh, dl}."""
    n = _from(minutes, cut) if cut is not None else len(minutes)
    trade_day = _Days(group)
    groups = []
    g = None
    for i in range(n):
        t, o, h, lo, c = minutes[i]
        day = trade_day(t)
        if g is None or g["day"] != day:
            g = {"day": day, "i0": i, "i1": i, "hi": h, "lo": lo}
            groups.append(g)
            continue
        g["i1"] = i
        if h > g["hi"]:
            g["hi"] = h
        if lo < g["lo"]:
            g["lo"] = lo
    out = []
    last_t = minutes[n - 1][0] if n else float("-inf")
    for k in range(max(2, len(groups) - max(1, days or 1)), len(groups)):
        d, p = groups[k], groups[k - 1]
        e, pe = ends(d["day"], rth, rth_only, group), ends(p["day"], rth, rth_only, group)
        pi = _from(minutes, pe["rth"], p["i0"], p["i1"] + 1) - 1
        prior = {"hi": p["hi"], "lo": p["lo"], "close": minutes[pi if pi >= p["i0"] else p["i1"]][4]}
        rth_at = rth_open = None
        if rth:
            i = _from(minutes, ct(d["day"], rth[0]), d["i0"], d["i1"] + 1)
            if i <= d["i1"] and minutes[i][0] < e["rth"]:
                rth_at, rth_open = minutes[i][0], minutes[i][1]
        wins = []
        for w in windows or []:
            s = win_start(d["day"], w["start"], rth)
            if s is None:
                wins.append(None)
                continue
            end = win_end(d["day"], w, s, e, rth)
            if end is None or end <= s:   # (one that ends before it starts on this market)
                wins.append(None)
                continue
            hi, lo = float("-inf"), float("inf")
            i = _from(minutes, s, d["i0"], d["i1"] + 1)
            while i <= d["i1"] and minutes[i][0] < end:
                if minutes[i][2] > hi:
                    hi = minutes[i][2]
                if minutes[i][3] < lo:
                    lo = minutes[i][3]
                i += 1
            if hi == float("-inf"):
                wins.append(None)
                continue
            in_rth = bool(rth) and ct(d["day"], rth[0]) <= s < e["rth"]
            wins.append({"start": s, "end": end, "line_end": e["rth"] if rth_only or (in_rth and w.get("to") != "close") else e["glx"], "hi": hi, "lo": lo,
                         "done": as_of >= end or last_t >= end})
        dh, dl = [], []
        hi, lo = float("-inf"), float("inf")
        for i in range(d["i0"], d["i1"] + 1):
            if minutes[i][2] > hi:
                hi = minutes[i][2]
            if minutes[i][3] < lo:
                lo = minutes[i][3]
            dh.append(hi)
            dl.append(lo)
        out.append({"day": d["day"], "i0": d["i0"], "i1": d["i1"], "start": minutes[d["i0"]][0], "end": e["end"], "glx": e["glx"],
                    "rth_end": e["rth"], "open": minutes[d["i0"]][1], "hi": d["hi"], "lo": d["lo"], "rth_at": rth_at,
                    "rth_open": rth_open, "prior": prior, "wins": wins, "dh": dh, "dl": dl})
    return out


def dev_at(minutes, d: dict, t: int):
    """A day's high and low from its first minute to the last one opening before t (studies.js orDevAt), or None."""
    i = _from(minutes, t, d["i0"], d["i1"] + 1) - 1
    return None if i < d["i0"] else (d["dh"][i - d["i0"]], d["dl"][i - d["i0"]])


def week_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def periods(daily, day: date, group: str | None) -> dict:
    """The prior week's and month's high and low for trade date day from 1D bars ((t, h, l): the chart's), as
    studies.js orPeriods."""
    trade_day = _Days(group)
    wk, mo = week_of(day), (day.year, day.month)
    acc = {"week": [None, float("-inf"), float("inf")], "month": [None, float("-inf"), float("inf")]}
    for t, h, lo in daily or ():
        td = trade_day(t)
        for name, k, cur in (("week", week_of(td), wk), ("month", (td.year, td.month), mo)):
            p = acc[name]
            if k >= cur or (p[0] is not None and k < p[0]):
                continue
            if p[0] is None or k > p[0]:
                p[:] = [k, float("-inf"), float("inf")]
            if h > p[1]:
                p[1] = h
            if lo < p[2]:
                p[2] = lo
    return {name: None if p[0] is None else {"hi": p[1], "lo": p[2]} for name, p in acc.items()}


def clean(line, rth: bool) -> dict:
    """An alert's line, checked: {"line": a session level (LINES)} or {"or": {"start", "min", "to", "name"}, "line": high, low, mid or
    ext, "m": the extension's signed multiple}; with rth, the regular hours only (an RTH chart's). ValueError if wrong."""
    if not isinstance(line, dict):
        raise ValueError("pick a line: an opening range's or a session level")
    out = {"rth": True} if rth else {}
    if "or" in line:
        w = line["or"]
        if not isinstance(w, dict):
            raise ValueError("an opening range needs its start and minutes")
        start, mins = w.get("start"), w.get("min")
        if start not in ("rth", "globex", "london") and not valid_time(start):
            raise ValueError("opening range start: rth, globex, london or a time HH:MM (CT)")
        if valid_time(start) and "16:00" <= start < "17:00":
            raise ValueError("opening range start: 16:00 to 17:00 CT is the daily break, nothing trades then")
        if type(mins) is not int or not 1 <= mins <= MAX_MIN:
            raise ValueError(f"opening range minutes: a whole number from 1 to {MAX_MIN}")
        if line.get("line") not in OR_LINES:
            raise ValueError("opening range line: high, low, mid or ext")
        to = w.get("to")
        if to is not None and (not isinstance(to, str) or to not in ENDS or (start, to) in (("rth", "rth"), ("rth", "london"), ("london", "london"))):
            raise ValueError("opening range end: rth, close or london, after its start")
        name = w.get("name")   # the window's own name on the chart ("London"), for the message
        name = name.strip() if isinstance(name, str) and 0 < len(name.strip()) <= 16 and name.strip().isprintable() else None
        out.update({"or": {"start": start, "min": mins, **({"to": to} if to else {}), **({"name": name} if name else {})}, "line": line["line"]})
        if line["line"] == "ext":
            m = line.get("m")
            if isinstance(m, bool) or not isinstance(m, (int, float)) or not 0 < abs(m) <= 100:
                raise ValueError("extension: a multiple of the range from -100 to 100, not 0")
            out["m"] = int(m) if m == int(m) else round(float(m), 4)
        return out
    if line.get("line") not in LINES:
        raise ValueError("session level: " + ", ".join(LINES))
    out["line"] = line["line"]
    return out


def describe(p: dict) -> str:
    """The line's name in alert messages and the list: "OR 15 high", "OR 30 Globex +1x", "prior close"."""
    if "or" in p:
        w = p["or"]
        at = {"rth": "RTH", "globex": "Globex", "london": "London"}.get(w["start"], w["start"])
        words = f"OR {at} to {ENDS[w['to']]}" if w.get("to") else f"OR {w['min']}{'' if at == 'RTH' else f' {at}'}"
        what = f"{'+' if p['m'] > 0 else '-'}{abs(p['m']):g}x" if p["line"] == "ext" else p["line"]
        name = f"{w.get('name') or words} {what}"
    else:
        name = NAMES[p["line"]]
    return name + (" (RTH)" if p.get("rth") else "")


def trade_day(t: int, group: str | None) -> date:
    """The trade date of a moment (the chart's taTradeDay)."""
    return sessions.fold_trade_date((sessions.to_ct(t) + timedelta(hours=7)).date(), group)


def level(minutes, daily, p: dict, t: int, rth, group: str | None, cache: dict | None = None):
    """The level an alert's line is at, at time t, and the session it belongs to: (price, key), or None when it has
    none then (outside its session, an opening range not done yet or past its lines' end, a day without it). minutes:
    the 1-minute bars up to the one t is in (the last, forming); the closed ones are worked out once a minute (cache),
    the forming one's high and low added to the session's as they move."""
    if not minutes:
        return None
    rth_only = bool(p.get("rth")) and bool(rth)
    w = p.get("or")
    wins = [w] if w else []
    cur = minutes[-1]
    key = (len(minutes), cur[0], (w["start"], w["min"], w.get("to")) if w else None)
    base = cache.get(key) if cache is not None else None
    if base is None:
        base = compute(minutes[:-1], rth, rth_only, wins, 1, float("-inf"), group)
        if cache is not None:
            if len(cache) > 50:
                cache.clear()
            cache[key] = base
    now = cur[0] <= t
    if base and base[-1]["day"] == trade_day(cur[0], group):
        d, extra = base[-1], cur if now else None
    else:   # the forming minute opens a trade date (or none has closed): worked out with it
        got = compute(minutes, rth, rth_only, wins, 1, t, group)
        if not got or got[-1]["day"] != trade_day(cur[0], group):
            return None
        d, extra = got[-1], None
    end = d["end"]
    if not d["start"] <= t < end:
        return None
    line, day_key = p["line"], d["day"].isoformat()
    if w:
        x = d["wins"][0]
        if x is None or t < x["end"] or not x["end"] <= t < x["line_end"]:
            return None
        r = x["hi"] - x["lo"]
        if line == "ext":
            v = x["hi"] + p["m"] * r if p["m"] > 0 else x["lo"] + p["m"] * r
        else:
            v = {"high": x["hi"], "low": x["lo"], "mid": (x["hi"] + x["lo"]) / 2}[line]
        return v, f"{day_key} {w['start']} {w.get('to') or w['min']}"
    if line in ("hi", "lo", "mid"):
        hl = dev_at(minutes, d, t + 1) if extra is None else dev_at(minutes, d, cur[0])
        if extra is not None:
            hl = (extra[2], extra[3]) if hl is None else (max(hl[0], extra[2]), min(hl[1], extra[3]))
        if hl is None:
            return None
        return {"hi": hl[0], "lo": hl[1], "mid": (hl[0] + hl[1]) / 2}[line], day_key
    if line == "open":
        return d["open"], day_key
    if line == "rth_open":
        if d["rth_at"] is None and extra is not None and rth and ct(d["day"], rth[0]) <= extra[0] < d["rth_end"]:
            return (extra[1], day_key) if t < d["rth_end"] else None   # the open's minute is forming
        return (d["rth_open"], day_key) if d["rth_at"] is not None and d["rth_at"] <= t < d["rth_end"] else None
    if line.startswith("prior_"):
        return d["prior"][line[6:]], day_key
    name, side = line.split("_")
    per = periods(daily, d["day"], group)[name]
    return None if per is None else (per[side], day_key)
