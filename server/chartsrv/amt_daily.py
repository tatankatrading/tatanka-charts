# Copyright (c) 2026 Tatanka Trading LLC.
# This Source Code Form is subject to the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, obtain one at https://mozilla.org/MPL/2.0/.
"""Tatanka Charts addition beyond the NinjaTrader v1.2.4 source: the AMT Toolkit's prior week and month high and low
(pwHigh, pwLow, pmHigh, pmLow) and its Daily ATR from the daily bars a 1D chart shows, where the stored 1-minute bars are
short (Fill From Daily Bars When Minutes Are Short, the daily_fill setting, on by default; off, the Toolkit is NinjaTrader
v1.2.4's).

The daily bars are the 1D chart's (AmtHub._daily_bars): the stored days, built from the stored minutes (so a stored day is
the Toolkit's own day), and before them Yahoo's front month (Market._older_days). A first stored day the minutes hold only
part of (the store starting after its open, or at a holiday halt's reopen) is taken as the 1D chart merges it with Yahoo's
whole day. The hub looks them
up once per symbol in the background, the runner hands them to the engine (Engine.DailyHL, the seeded Daily ATR). Minutes
win: a week or month the minutes cover whole is the engine's own, and a whole day of minutes is never a daily bar's. No
day from the trade date the runner stands on is used (a replay's clock's, or today's: not done); a line that can't be
checked yet for that is asked for again at each new trade date (Engine.Process). The prior month's value area and profile
(pmPOC, pmVAH, pmVAL) stay minutes only: they need the volume at each price.

Contract rolls. Prices are not adjusted for rolls here, as nowhere in the Toolkit, but one line's high and low never come
from two contracts. The app records only its own last roll (contract_rolled_at) and the contract it is on now, and Yahoo
never says when its front month changes (on Sunday Dec 13 2026 its ES=F still named itself the December contract, three
sessions after the chart rolled to March). So a line from daily bars is drawn only when, from the day after its period's
first trade date to its last (or to the day its Yahoo bars are checked on, if later):
- no roll the chart recorded falls there;
- no contract change can fall there by the exchange's calendar (ROLL_WINDOWS: a window around each contract's roll and
  last trading day, wide enough for the chart's roll by volume or by NinjaTrader's dates and for Yahoo's change, which
  comes at the latest the session after the old contract's last trading day); a future not listed can't be ruled out;
- where it takes Yahoo's days and stored days together, Yahoo's high and low agree with the stored minutes' (within
  YAHOO_AGREE_TICKS ticks) on the first whole stored day, so both are one contract.
Else the line is left off and the Toolkit's status says why."""
import math
from datetime import date, datetime, timedelta

from . import sessions
from .config import CALENDARS

NAN = float("nan")
YAHOO_AGREE_TICKS = 4   # Yahoo's daily high and low against the stored minutes': further apart, another contract
SEED_DAYS = 250         # the Daily ATR's seed: at most this many daily bars before the minutes (Wilder's average forgets
                        # older ones: their weight after 250 more days is under a millionth)


def _third(y: int, m: int, weekday: int) -> date:
    """The third `weekday` (Monday 0) of a month."""
    first = date(y, m, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 14)


def _day(y: int, m: int, months: int, day: int) -> date:
    """Day `day` of the month `months` after (or before) y-m."""
    k = y * 12 + m - 1 + months
    return date(k // 12, k % 12 + 1, day)


# The windows in which a future's front contract can change, for each contract month (year, month): the chart's roll
# by volume (or two days after NinjaTrader's roll date, or on its dates) and Yahoo's front month (at the latest the
# session after the old contract's last trading day) both fall inside. Generous on purpose: a period that touches one is
# left off, never drawn across a roll.
def _index(y, m):
    """Equity index (quarterly): last trading day the third Friday; CME's roll date the Thursday 8 days before it."""
    f = _third(y, m, 4)
    return f - timedelta(days=12), f + timedelta(days=4)


def _nkd(y, m):
    """Nikkei 225 (quarterly): last trading day the business day before the second Friday (Osaka's SQ day); the roll
    about a week before it."""
    f2 = _third(y, m, 4) - timedelta(days=7)
    return f2 - timedelta(days=14), f2 + timedelta(days=4)


def _fx(y, m):
    """Currencies (quarterly): last trading day two business days before the third Wednesday; the roll a week before."""
    w = _third(y, m, 2)
    return w - timedelta(days=14), w + timedelta(days=3)


def _late(y, m):
    """Metals and the 10-year, Ultra 10-year, bond and Ultra bond futures: the roll before first notice (the month
    before's last business day); the last trading day inside the contract month (the metals': its third-last business
    day; the notes' and bonds': 7 business days before its last), so the next session too."""
    return _day(y, m, -1, 10), _day(y, m, 1, 3)


def _late_last(y, m):
    """2- and 5-year notes: as _late, but the last trading day is the contract month's last business day, so the next
    session can be the 4th of the month after (Dec 31 2026, then Monday Jan 4 2027: New Year's Day closed)."""
    return _day(y, m, -1, 10), _day(y, m, 1, 7)


def _crude(y, m):
    """Crude (every month): the next contract's last trading day 3 business days before the 25th; the roll before it."""
    return date(y, m, 3), date(y, m, 27)


def _month_end(y, m):
    """Natural gas (3 business days before the next month), gasoline and heating oil (the month's last business day),
    crypto (its last Friday), every month: the last trading day near the month's end, the roll a week or so before."""
    return date(y, m, 12), _day(y, m, 1, 6)


QUARTERS = (3, 6, 9, 12)
EVERY = tuple(range(1, 13))
ROLL_WINDOWS = {}   # root -> (contract months, window(year, month) -> (first day, last day))
for _roots, _months, _fn in (
        ("ES MES NQ MNQ RTY M2K YM MYM EMD", QUARTERS, _index),
        ("NKD", QUARTERS, _nkd),
        ("6E M6E 6B 6J 6A 6C 6S 6N 6M", QUARTERS, _fx),
        ("ZT ZF", QUARTERS, _late_last),
        ("ZN TN ZB UB", QUARTERS, _late),
        ("GC MGC", (2, 4, 6, 8, 10, 12), _late),
        ("SI SIL HG MHG", (3, 5, 7, 9, 12), _late),
        ("PL", (1, 4, 7, 10), _late),
        ("PA", QUARTERS, _late),
        ("CL MCL QM", EVERY, _crude),
        ("NG RB HO BTC MBT ETH MET", EVERY, _month_end)):
    for _r in _roots.split():
        ROLL_WINDOWS[_r] = (_months, _fn)


def roll_window(root: str, a: date, b: date) -> tuple[date, date, str] | None:
    """The first window of `root` in which its contract can change that overlaps a to b (both included): (its first and
    last day, the contract it is about), or None. KeyError for a future with no calendar here."""
    months, fn = ROLL_WINDOWS[root]
    for k in range(a.year * 12 + a.month - 3, b.year * 12 + b.month + 2):
        y, m = k // 12, k % 12 + 1
        if m not in months:
            continue
        first, last = fn(y, m)
        if first <= b and last >= a:
            return first, last, ("its monthly roll" if months is EVERY else f"its {date(y, m, 1):%B %Y} contract")
    return None


def trade_dates(start: date, end: date, group: str | None) -> list[date]:
    """The trade dates from start to end (end left out) by the engine's rules (Engine.TradeDate): each weekday whose
    session (opening at 17:00 CT the evening before) trades, a holiday halt's folded into the next trade date."""
    out, d = set(), start - timedelta(days=7)
    while d < end:
        if d.weekday() < 5 and sessions.is_open(sessions.day_open(d) + 60_000, group):
            t = sessions.fold_trade_date(d, group)
            if start <= t < end:
                out.add(t)
        d += timedelta(days=1)
    return sorted(out)


def period_end(kind: str, start: date) -> date:
    return start + timedelta(days=7) if kind == "week" else _day(start.year, start.month, 1, 1)


def first_new_day(ms: int, group: str | None) -> tuple[date, bool]:
    """The first trade date on the contract a roll at `ms` went to, and whether that day is both contracts (the roll came
    while the market was open: the change in the app took effect at once)."""
    inside = sessions.is_open(ms, group)
    t = ms if inside else sessions.next_session_start(sessions.session_start(ms))
    for _ in range(14):
        if inside or sessions.is_open(t + 60_000, group):
            break
        t = sessions.next_session_start(t)
    ct = sessions.to_ct(t).replace(tzinfo=None)
    d = ct.date() + timedelta(days=1) if ct.hour >= 17 else ct.date()
    return sessions.fold_trade_date(d, group), inside


def _d(x: date) -> str:
    return f"{x:%b} {x.day}"


def _p(x: float, tick: float) -> str:
    decimals, q = 0, tick
    while decimals < 8 and abs(q - round(q)) > 1e-8:
        q *= 10
        decimals += 1
    return f"{x:.{decimals}f}"


class DailyBars:
    """One symbol's daily bars as AmtHub._daily_bars found them (`data`, plain lists so they pickle and compare):
    days: [[ISO date, open, high, low, close, source]] oldest first, the 1D chart's bars up to its first stored day
          (source "1D": Yahoo's, before the stored minutes; "1m": the first stored day; "1m+1D": that day merged with
          Yahoo's, as the 1D chart shows it, taken only when the minutes hold part of it);
    yahoo: {ISO date: [high, low]} Yahoo's own bars from the first stored day on (to check its contract against them);
    first_ms: the store's first 1-minute bar (ms); rolled: the chart's last roll (ms, 0: none recorded) and contract:
    the contract it is on; group: its holiday group; note: why there are no daily bars before the stored minutes (""
    when there are)."""

    def __init__(self, data: dict):
        self.data = data
        self.days = {date.fromisoformat(x[0]): tuple(x[1:]) for x in data.get("days") or []}
        self.yahoo = {date.fromisoformat(k): tuple(v) for k, v in (data.get("yahoo") or {}).items()}
        self.first = min((d for d, x in self.days.items() if x[4] != "1D"), default=None)
        self.first_ms = data.get("first_ms")
        self.note = data.get("note") or ""

    def seeds(self, before: date) -> list[tuple[date, float, float, float]]:
        """Daily bars before `before` (the minutes' first trade date), Yahoo's only, for the Daily ATR's seed."""
        rows = [(d, x[1], x[2], x[3]) for d, x in sorted(self.days.items()) if d < before and x[4] == "1D"]
        return rows[-SEED_DAYS:]

    def whole_first(self, group: str | None = None) -> bool:
        """Whether the first stored day is whole: the store's first minute is the open of the first session counting
        toward its trade date (after a holiday halt, the halt's session from the evening before, not the reopen).
        group: the instrument's holiday group (else the data's; with none known, a halt of any group's counts)."""
        if self.first_ms is None or sessions.session_start(self.first_ms) != self.first_ms:
            return False
        group = group or self.data.get("group")
        return all(sessions.trade_key(self.first_ms, g) == self.first_ms for g in ([group] if group else CALENDARS))

    def period(self, kind: str, start: date, own: dict, root: str, group: str | None, tick: float,
               upto: date | None = None) -> tuple[float, float, str]:
        """The high and low of the week or month starting `start` from the daily bars, the stored days from the runner's
        own minutes (`own`: trade date -> (high, low)), and "" ; or NaN, NaN and why not (in plain words). upto: the
        trade date the runner stands on (a replay's clock's, or today's): no day from it on is used, nor Yahoo's bar of
        one (it isn't done)."""
        span = "week" if kind == "week" else "month"
        dates = trade_dates(start, period_end(kind, start), group)
        if not dates:
            return NAN, NAN, f"that {span} has no trade date"
        hi, lo, yahoo, stored = -math.inf, math.inf, False, False
        first = self.first
        for d in dates:
            if first is None or d < first:
                x = self.days.get(d)
                if x is None:
                    return NAN, NAN, f"no daily bar for {_d(d)}" + (f" ({self.note})" if self.note else "")
                h, low, yahoo = x[1], x[2], True
            elif d == first and not self.whole_first(group):   # a part of the day stored: as the 1D chart shows it
                if self.days.get(d, ("",) * 5)[4] != "1m+1D":
                    t = sessions.to_ct(self.first_ms)
                    return NAN, NAN, (f"the stored minutes start {_d(t.date())} {t:%H:%M} CT, after that trade date's open, "
                                      "and no daily bar has the whole day")
                h, low, yahoo, stored = self.days[d][1], self.days[d][2], True, True
            elif d in own:   # a whole stored day: the minutes' own, never a daily bar's (the period ends before upto)
                h, low = own[d]
                stored = True
            else:
                return NAN, NAN, f"no stored minutes for {_d(d)}"
            hi, lo = max(hi, h), min(lo, low)
        last = dates[-1]
        check = None
        if yahoo and stored:   # one line from Yahoo's days and stored days: Yahoo checked on the first whole stored day
            whole = self.whole_first(group)
            check = next((d for d in sorted(own) if (first < d or (d == first and whole)) and (upto is None or d < upto)
                          and d in self.yahoo), None)
            if check is None:
                return NAN, NAN, ("Yahoo's daily bars can't be checked yet: no whole day of stored minutes"
                                  + (f" before {_d(upto)}" if upto else "") + " (asked again at each new trade date)")
            last = max(last, check)
        rolled = int(self.data.get("rolled") or 0)
        if rolled:
            new, inside = first_new_day(rolled, group)
            if dates[0] < new <= last or (inside and dates[0] <= new <= last):
                to = self.data.get("contract") or "another contract"
                return NAN, NAN, f"the chart rolled to {to} for {_d(new)}, inside that {span}"
        try:
            w = roll_window(root, dates[0] + timedelta(days=1), last)
        except KeyError:
            return NAN, NAN, f"no roll calendar for {root} here, so a contract change inside that {span} can't be ruled out"
        if w is not None:
            return NAN, NAN, f"{root} can change contract from {_d(w[0])} to {_d(w[1])} ({w[2]}), inside that {span}"
        if check is not None:
            (yh, yl), (sh, sl) = self.yahoo[check], own[check]
            tol = YAHOO_AGREE_TICKS * tick + 1e-9
            if abs(yh - sh) > tol or abs(yl - sl) > tol:
                return NAN, NAN, (f"Yahoo's daily bars are another contract than the stored minutes ({_d(check)}: high "
                                  f"{_p(yh, tick)} against {_p(sh, tick)}, low {_p(yl, tick)} against {_p(sl, tick)})")
        return hi, lo, ""


def own_days(days: dict) -> dict:
    """AmtRunner.days (trade date as a datetime -> [high, low, close]) as DailyBars.period takes them."""
    return {k.date() if isinstance(k, datetime) else k: (v[0], v[1]) for k, v in days.items()}
