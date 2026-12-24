"""ES levels on SPX (chartsrv/index_levels.py): the basis at 08:31 CT from the same minute of ES and SPX (each one's 08:30
one-minute bar's close, never SPX's first 08:30 print), the later minutes up to 08:35 when one is missing, ES from the
chart's own feed else Yahoo's ES=F (and on a contract roll the levels' contract), the provisional basis before 08:31 from
the session before's close and its switch to the open's, each day of history with its own levels and basis, Thanksgiving
(no SPX), the day after's 12:00 close, bar replay without lookahead, the reasons when there is no conversion, the
arithmetic, and the API route. Invented levels and minutes: ES = SPX + the day's basis + a quarter point a minute
after 08:31, so any other minute than the rule's gives another number."""
import asyncio
import json
import subprocess
import time
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_avwap import LIBS
from test_hunt_web_chart import needs_node

from chartsrv import index_levels as il
from chartsrv import sessions
from chartsrv.levels import LevelSet
from chartsrv.models import Bar
from chartsrv.store import Store

ROOT = Path(__file__).resolve().parents[2]
CT = sessions.CT
BASIS = {"2026-11-20": 21.5, "2026-11-23": 19.25, "2026-11-24": 17.75, "2026-11-25": 16.0, "2026-11-27": 14.5, "2026-11-30": 12.25}
DAYS = list(BASIS)


@pytest.fixture(autouse=True)
def calendar():
    sessions.set_calendar(json.loads((ROOT / "config/holidays.json").read_text()))
    yield


def ct(s: str) -> int:
    return int(datetime.fromisoformat(s).replace(tzinfo=CT).timestamp() * 1000)


def spx_close(t: int) -> float:
    """SPX's close of the minute starting at t: 6000 + 0.1 a minute from the day's 08:30, plus 10 a day."""
    d = datetime.fromtimestamp(t / 1000, CT)
    k = (d.hour * 60 + d.minute) - (8 * 60 + 30)
    return round(6000 + DAYS.index(d.date().isoformat()) * 10 + k * 0.1, 2)


def es_close(t: int) -> float:
    """ES's: SPX's + the day's basis, and from the 08:31 bar to the 08:35 bar a quarter point more each minute (so the
    basis at 08:31 is exactly the day's, and at any other minute it is not); before 08:30 the day's basis + 3; after
    08:35, + 2 and a cent a minute (so the close's minute is told apart from the one before)."""
    d = datetime.fromtimestamp(t / 1000, CT)
    k = (d.hour * 60 + d.minute) - (8 * 60 + 30)
    extra = 3.0 if k < 0 else k * 0.25 if k <= 5 else 2 + k * 0.01
    return round(spx_close(t) + BASIS[d.date().isoformat()] + extra, 2)


def spx_minutes(day: str, a="08:30", b=None, skip=()) -> list[tuple[int, float]]:
    """(open ms, close) of SPX's 1-minute bars of a day, from a to its close (12:00 on the day after Thanksgiving)."""
    b = b or ("12:00" if day == "2026-11-27" else "15:00")
    return [(t, spx_close(t)) for t in range(ct(f"{day}T{a}"), ct(f"{day}T{b}"), 60_000) if t not in skip]


def es_minutes(day: str, a="07:00", b="16:00", skip=()) -> list[tuple[int, float]]:
    return [(t, es_close(t)) for t in range(ct(f"{day}T{a}"), ct(f"{day}T{b}"), 60_000) if t not in skip]


def lv(day: str, pivot: float, origin="paste", price=None, created="") -> LevelSet:
    """Invented ES levels for a day: R1-R5 and S1-S5 every 12.5 points around the pivot."""
    return LevelSet(symbol="ES", pivot=pivot, resistance=tuple(pivot + 12.5 * i for i in range(1, 6)),
                    support=tuple(pivot - 12.5 * i for i in range(1, 6)), date=day, origin=origin, price=price, created=created)


class Levels:
    """The market's Levels: versions [(first seen ms, set)]; get the newest seen by now (the clock ask() gives), as_of
    the newest seen by then."""

    def __init__(self, versions):
        self.v = sorted(versions, key=lambda x: x[0])
        self.now = None

    def get(self, sym):
        return self.as_of(sym, self.now)

    def as_of(self, sym, at):
        got = [s for t, s in self.v if t <= at]
        return got[-1] if got else None


class Ext:
    """ext.ExtBars: the index chart's bars (bars) and Yahoo's (_yahoo), from lists of (t, c); fail: why it has none."""

    def __init__(self, idx1, ycf1, idx5=(), ycf5=(), source="yahoo", fail=None):
        self.idx = {"1m": list(idx1), "5m": list(idx5)}
        self.y = {"1m": list(ycf1), "5m": list(ycf5)}
        self.source, self.fail, self.asked = source, fail, []

    async def bars(self, sym, spec, rth=True):
        self.asked.append((sym, spec))
        if self.fail:
            raise ValueError(self.fail)
        return {"bars": [{"t": t, "c": c} for t, c in self.idx[spec]], "source": self.source}

    async def _yahoo(self, ticker, spec):
        self.asked.append((ticker, spec))
        return [{"t": t, "c": c} for t, c in self.y[spec]], {}


def market(tmp_path, levels, ext, feed=None):
    st = Store(tmp_path / "chart.db")
    rows = feed if feed is not None else [m for d in DAYS for m in es_minutes(d)]
    st.insert_bars_if_missing("ES", [Bar(t=t, o=c, h=c, l=c, c=c, v=10) for t, c in rows])
    return SimpleNamespace(instruments={"ES": None}, levels=levels, store=st, ext=ext, flush_for_read=lambda s: [])


def all_spx(**kw):
    return [m for d in DAYS for m in spx_minutes(d, **kw)]


def ask(m, clock, until=None, days=10, fut="ES"):
    m.levels.now = clock
    return asyncio.run(il.answer(m, fut, days, until, clock))


def by_day(ans):
    return {r["date"]: r for r in ans["days"]}


LEVELS = Levels([(ct(f"{d}T08:15"), lv(d, 6050 + 10 * i)) for i, d in enumerate(DAYS)])


# ---- the basis at 08:31, same minute ----------------------------------------------------------------------------------

def test_the_basis_is_es_minus_spx_at_0831_from_each_ones_0830_bar_close(tmp_path):
    """SPX's first 08:30 print is stale (the day before's close): not that, but the 08:30 bar's close against ES's 08:30
    bar's close: the day's basis exactly, at 08:31, from the feed and Yahoo's index."""
    spx = all_spx()
    stale = {t: c for t, c in spx}
    m = market(tmp_path, LEVELS, Ext(spx, es_minutes("2026-11-24")))
    a = by_day(ask(m, ct("2026-11-24T10:00")))
    b = a["2026-11-24"]["basis"]
    assert stale[ct("2026-11-24T08:30")] == 6020.0 and b["value"] == 17.75
    assert (b["minute"], b["kind"], b["es_from"], b["es_name"], b["index_name"]) == ("08:31", "open", "feed", "your ES feed", "Yahoo")
    assert b["at"] == ct("2026-11-24T08:31") and b["es"] == 6037.75 and b["index"] == 6020.0 and not b["coarse"]


def test_the_lines_are_each_level_minus_that_days_basis_to_the_cent(tmp_path):
    m = market(tmp_path, LEVELS, Ext(all_spx(), []))
    r = by_day(ask(m, ct("2026-11-24T10:00")))["2026-11-24"]
    assert r["levels"]["date"] == "2026-11-24"
    names = [x[0] for x in r["lines"]]
    assert names == ["P", "R1", "R2", "R3", "R4", "R5", "S1", "S2", "S3", "S4", "S5"]
    for name, es, spx in r["lines"]:
        assert spx == round(es - 17.75, 2)
    assert r["lines"][0] == ["P", 6070.0, 6052.25]
    assert il.convert([("R1", 6850.25), ("S1", 6811.0)], 41.37) == [["R1", 6850.25, 6808.88], ["S1", 6811.0, 6769.63]]


def test_a_missing_minute_takes_the_next_one_both_have_up_to_0835(tmp_path):
    """SPX without its 08:30 bar: 08:32 (the 08:31 bars), ES's quarter point more; the feed without 08:30 to 08:32 too:
    08:34; with nothing to 08:35: no conversion, and why."""
    day = "2026-11-24"
    gap = {ct(f"{day}T08:30")}
    m = market(tmp_path, LEVELS, Ext([x for x in all_spx() if x[0] not in gap], []))
    b = by_day(ask(m, ct(f"{day}T10:00")))[day]["basis"]
    assert (b["minute"], b["value"]) == ("08:32", 18.0)
    feed_gap = {ct(f"{day}T08:3{k}") for k in range(3)}
    m = market(tmp_path / "b", LEVELS, Ext([x for x in all_spx() if x[0] not in gap], []),
               feed=[x for d in DAYS for x in es_minutes(d) if x[0] not in feed_gap])
    b = by_day(ask(m, ct(f"{day}T10:00")))[day]["basis"]
    assert (b["minute"], b["value"]) == ("08:34", 18.5)
    none = {ct(f"{day}T08:3{k}") for k in range(5)}
    m = market(tmp_path / "c", LEVELS, Ext([x for x in all_spx() if x[0] not in none], []))
    r = by_day(ask(m, ct(f"{day}T10:00")))[day]
    assert r["basis"] is None and r["lines"] == [] and r["why"] == "basis not available: no SPX price from 08:31 to 08:35 CT"


def test_es_from_yahoo_when_the_feed_has_none_and_named(tmp_path):
    day = "2026-11-24"
    m = market(tmp_path, LEVELS, Ext(all_spx(), es_minutes(day)), feed=[])
    b = by_day(ask(m, ct(f"{day}T10:00")))[day]["basis"]
    assert (b["value"], b["es_from"], b["es_name"]) == (17.75, "yahoo", "Yahoo ES=F")
    m = market(tmp_path / "b", LEVELS, Ext(all_spx(), []), feed=[])
    r = by_day(ask(m, ct(f"{day}T10:00")))[day]
    assert r["basis"] is None and r["why"] == "basis not available: no ES price from 08:31 to 08:35 CT"


def test_on_a_roll_the_basis_takes_the_contract_the_levels_are_for(tmp_path):
    """The feed has rolled (50 points above ES=F, still on the old contract). Levels made at ES=F's price: ES=F's minutes;
    levels without a price (a levels file): the feed's; the same contract (a point apart): the feed's."""
    day = "2026-11-24"
    old = [(t, round(c - 50, 2)) for t, c in es_minutes(day)]
    made = f"{day}T08:15:00-06:00"
    at_made = dict(old)[ct(f"{day}T08:14")]
    lvs = Levels([(ct(f"{day}T08:15"), lv(day, 6000, origin="link", price=at_made + 1.0, created=made))])
    m = market(tmp_path, lvs, Ext(all_spx(), old))
    b = by_day(ask(m, ct(f"{day}T10:00")))[day]["basis"]
    assert (b["value"], b["es_from"]) == (-32.25, "yahoo") and "next one" in b["note"]
    m = market(tmp_path / "b", Levels([(ct(f"{day}T08:15"), lv(day, 6000))]), Ext(all_spx(), old))
    b = by_day(ask(m, ct(f"{day}T10:00")))[day]["basis"]
    assert (b["value"], b["es_from"], b["note"]) == (17.75, "feed", "")
    near = [(t, round(c - 1, 2)) for t, c in es_minutes(day)]
    m = market(tmp_path / "c", lvs, Ext(all_spx(), near))
    assert by_day(ask(m, ct(f"{day}T10:00")))[day]["basis"]["es_from"] == "feed"


# ---- provisional before 08:31, and the switch ---------------------------------------------------------------------------

def test_before_0831_the_basis_is_provisional_from_the_session_befores_close_then_the_opens(tmp_path):
    """At 08:20 Tuesday: Monday's 15:00 (ES at the close's minute minus SPX's close, the same minute), dashed; at 08:31:30
    with SPX's 08:31 bar come: 08:31's. Between (08:31:10, Yahoo's 08:30 bar still the last it has): still provisional."""
    day = "2026-11-24"
    m = market(tmp_path, LEVELS, Ext([x for x in all_spx() if x[0] < ct(f"{day}T08:20")], []))
    a = ask(m, ct(f"{day}T08:20"))
    r = by_day(a)[day]
    b = r["basis"]
    prov = es_close(ct("2026-11-23T14:59")) - spx_close(ct("2026-11-23T14:59"))
    assert (b["kind"], b["minute"], b["from"], b["value"]) == ("provisional", "15:00", "2026-11-23", round(prov, 2))
    assert r["lines"][0][2] == round(r["lines"][0][1] - b["value"], 2) and a["poll_ms"] == 60_000
    # 08:31:10: SPX's 08:30 bar is Yahoo's last (it may still form): provisional, asked again in 10 s
    m.ext = Ext([x for x in all_spx() if x[0] <= ct(f"{day}T08:30")], [])
    a = ask(m, ct(f"{day}T08:31") + 10_000)
    assert by_day(a)[day]["basis"]["kind"] == "provisional" and a["poll_ms"] == 10_000
    m.ext = Ext([x for x in all_spx() if x[0] <= ct(f"{day}T08:31")], [])
    b = by_day(ask(m, ct(f"{day}T08:31") + 30_000))[day]["basis"]
    assert (b["kind"], b["minute"], b["value"]) == ("open", "08:31", 17.75)
    # still none at 08:50 (no SPX minutes that day): no conversion
    m.ext = Ext([x for x in all_spx() if x[0] < ct(f"{day}T08:00")], [])
    r = by_day(ask(m, ct(f"{day}T08:50")))[day]
    assert r["basis"] is None and r["why"].startswith("basis not available")


def test_the_provisional_basis_takes_the_last_minute_both_have_before_the_close(tmp_path):
    """SPX without Monday's 14:59 bar (the minute ending at 15:00): 14:59's, the minute before (a cent less: ES's cent a
    minute); with none of the close's last five minutes: no provisional basis, and why."""
    day = "2026-11-24"
    gap = {ct("2026-11-23T14:59")}
    m = market(tmp_path, LEVELS, Ext([x for x in all_spx() if x[0] < ct(f"{day}T08:00") and x[0] not in gap], []))
    b = by_day(ask(m, ct(f"{day}T08:20")))[day]["basis"]
    want = es_close(ct("2026-11-23T14:58")) - spx_close(ct("2026-11-23T14:58"))
    assert (b["kind"], b["minute"], b["value"]) == ("provisional", "14:59", round(want, 2))
    gap = {ct(f"2026-11-23T14:5{k}") for k in range(5, 10)}
    m.ext = Ext([x for x in all_spx() if x[0] < ct(f"{day}T08:00") and x[0] not in gap], [])
    r = by_day(ask(m, ct(f"{day}T08:20")))[day]
    assert r["basis"] is None and r["why"] == "no provisional basis: no SPX price at Mon's close"


def test_before_the_open_the_next_poll_is_just_after_0831(tmp_path):
    day = "2026-11-24"
    m = market(tmp_path, LEVELS, Ext([x for x in all_spx() if x[0] < ct(f"{day}T08:00")], []))
    assert ask(m, ct(f"{day}T08:30") + 20_000)["poll_ms"] == 43_000
    assert ask(m, ct(f"{day}T08:30"), until=ct(f"{day}T08:30"))["poll_ms"] == 0   # replay: none


def test_the_evening_before_the_next_days_levels_are_provisional_from_todays_close(tmp_path):
    """Wednesday 17:30 (Thursday is Thanksgiving: no SPX): the next day is Friday; its levels, out already, take
    Wednesday's 15:00 basis; with none out yet it says so."""
    lvs = Levels([*LEVELS.v, (ct("2026-11-25T16:45"), lv("2026-11-27", 6200))])
    m = market(tmp_path, lvs, Ext(all_spx(), []))
    a = ask(m, ct("2026-11-25T17:30"), days=3)
    assert [r["date"] for r in a["days"]] == ["2026-11-24", "2026-11-25", "2026-11-27"]
    b = by_day(a)["2026-11-27"]["basis"]
    assert (b["kind"], b["from"], b["minute"]) == ("provisional", "2026-11-25", "15:00")
    m.levels = LEVELS   # the newest are Wednesday's
    r = by_day(ask(m, ct("2026-11-25T17:30"), days=3))["2026-11-27"]
    assert r["basis"] is None and r["why"] == "no ES levels for Fri Nov 27 yet"


# ---- history, holidays, early closes -----------------------------------------------------------------------------------

def test_each_day_of_history_has_its_own_levels_and_basis(tmp_path):
    m = market(tmp_path, LEVELS, Ext(all_spx(), []))
    a = ask(m, ct("2026-11-30T12:00"), days=6)
    assert [r["date"] for r in a["days"]] == DAYS
    for i, r in enumerate(a["days"]):
        assert r["basis"]["kind"] == "open" and r["basis"]["value"] == BASIS[r["date"]]
        assert r["levels"]["date"] == r["date"] and r["lines"][0] == ["P", 6050 + 10 * i, round(6050 + 10 * i - BASIS[r["date"]], 2)]


def test_thanksgiving_has_no_spx_day_and_the_day_after_closes_at_noon(tmp_path):
    """Nov 26 (CME's halt, NYSE shut) is no day of the study; Nov 27's close is 12:00 CT; Monday's provisional basis
    before 08:31 is Friday's at 12:00 (11:59's bar); a closed day (Christmas) is skipped too."""
    m = market(tmp_path, LEVELS, Ext([x for x in all_spx() if x[0] < ct("2026-11-30T08:00")], []))
    a = ask(m, ct("2026-11-30T08:20"), days=4)
    assert [r["date"] for r in a["days"]] == ["2026-11-24", "2026-11-25", "2026-11-27", "2026-11-30"]
    fri = by_day(a)["2026-11-27"]
    assert fri["half"] and fri["close"] == ct("2026-11-27T12:00") and not by_day(a)["2026-11-25"]["half"]
    b = by_day(a)["2026-11-30"]["basis"]
    want = es_close(ct("2026-11-27T11:59")) - spx_close(ct("2026-11-27T11:59"))
    assert (b["kind"], b["from"], b["minute"], b["value"]) == ("provisional", "2026-11-27", "12:00", round(want, 2))
    assert [d.isoformat() for d in il.day_list(ct("2026-12-28T09:00"), 3)] == ["2026-12-23", "2026-12-24", "2026-12-28"]


def test_older_days_than_the_one_minute_bars_take_the_five_minute_bars_at_0835(tmp_path):
    """The index's 1-minute bars start Nov 25 (Yahoo keeps a week): Nov 23 and 24 take its 5-minute bars, whose 08:30 bar
    closes at 08:35, with ES at 08:35 (a point more than 08:31: four quarter points)."""
    one = [x for x in all_spx() if x[0] >= ct("2026-11-25T08:30")]
    five = [(t, spx_close(t + 4 * 60_000)) for t, _ in all_spx() if (t // 60_000) % 5 == 0]
    ext = Ext(one, [], idx5=five)
    m = market(tmp_path, LEVELS, ext)
    a = by_day(ask(m, ct("2026-11-25T10:00"), days=3))
    assert ("SPX", "5m") in ext.asked
    b = a["2026-11-24"]["basis"]
    assert (b["minute"], b["value"], b["coarse"]) == ("08:35", 18.75, True)
    assert (a["2026-11-25"]["basis"]["minute"], a["2026-11-25"]["basis"]["coarse"]) == ("08:31", False)


# ---- replay -----------------------------------------------------------------------------------------------------------

def test_replay_never_looks_past_its_clock(tmp_path):
    """A replayed 08:20 has the provisional basis (all of the day's minutes are there: none counts); the levels are the
    version shown then (08:15's, not 10:00's); at 10:30 the open's basis and the 10:00 version."""
    day = "2026-11-24"
    lvs = Levels([*LEVELS.v, (ct(f"{day}T10:00"), lv(day, 7000))])
    m = market(tmp_path, lvs, Ext(all_spx(), es_minutes(day)))
    a = ask(m, ct("2026-11-30T12:00"), until=ct(f"{day}T08:20"), days=2)
    assert a["replay"] and [r["date"] for r in a["days"]] == ["2026-11-23", day]
    r = by_day(a)[day]
    assert r["basis"]["kind"] == "provisional" and list(r["levels"]["lines"][0]) == ["P", 6070.0]
    assert by_day(a)["2026-11-23"]["basis"]["kind"] == "open"
    r = by_day(ask(m, ct("2026-11-30T12:00"), until=ct(f"{day}T10:30"), days=2))[day]
    assert (r["basis"]["kind"], r["basis"]["value"], list(r["levels"]["lines"][0])) == ("open", 17.75, ["P", 7000.0])
    # history in replay: the day before's levels as they stood at its close, not a later version
    r = by_day(ask(m, ct("2026-11-30T12:00"), until=ct(f"{day}T10:30"), days=2))["2026-11-23"]
    assert list(r["levels"]["lines"][0]) == ["P", 6060.0]


# ---- the reasons -------------------------------------------------------------------------------------------------------

def test_the_reasons_when_there_is_no_conversion(tmp_path):
    day = "2026-11-24"
    m = market(tmp_path, Levels([]), Ext(all_spx(), []))
    assert by_day(ask(m, ct(f"{day}T10:00"), until=ct(f"{day}T10:00")))[day]["why"] == "no ES levels kept for that day"
    m.levels = Levels([(ct("2026-11-23T08:15"), lv("2026-11-23", 6000))])
    assert by_day(ask(m, ct("2026-11-30T12:00"), until=ct(f"{day}T10:00")))[day]["why"] == \
        "no ES levels for that day (the newest then were for 2026-11-23)"
    m.levels, m.ext = LEVELS, Ext([], [], fail="Yahoo did not answer (ConnectError)")
    r = by_day(ask(m, ct(f"{day}T10:00")))[day]
    assert r["levels"] and r["basis"] is None and r["why"] == "basis not available: no SPX minutes (Yahoo did not answer (ConnectError))"
    # no provisional basis: no SPX minute at the close before
    m2 = market(tmp_path / "b", LEVELS, Ext([x for x in all_spx() if x[0] >= ct(f"{day}T00:00")], []))
    r = by_day(ask(m2, ct(f"{day}T08:20"), days=1))[day]
    assert r["basis"] is None and r["why"] == "no provisional basis: no SPX price at Mon's close"


def test_no_minute_counts_before_it_ends():
    bars = [(ct("2026-11-24T08:30"), 1.0), (ct("2026-11-24T08:31"), 2.0), (ct("2026-11-24T08:31") + 40_000, 3.0)]
    assert il.closes(bars, 60_000, ct("2026-11-24T08:31"), False) == {ct("2026-11-24T08:31"): 1.0}
    assert il.closes(bars, 60_000, ct("2026-11-24T08:31") + 59_000, False) == {ct("2026-11-24T08:31"): 1.0}
    assert il.closes(bars[:2], 60_000, ct("2026-11-24T08:32"), True) == {ct("2026-11-24T08:31"): 1.0, ct("2026-11-24T08:32"): 2.0}
    assert il.closes(bars[:2], 60_000, ct("2026-11-24T08:32"), False) == {ct("2026-11-24T08:31"): 1.0}   # its last: may form
    assert il.closes(bars[:2], 60_000, ct("2026-11-24T08:47"), False)[ct("2026-11-24T08:32")] == 2.0     # 15 minutes on: done


def test_the_pairs_and_nq_on_ndx(tmp_path):
    assert (il.pair_of("SPX"), il.pair_of("^gspc"), il.pair_of("NDX"), il.pair_of("SPY")) == ("ES", "ES", "NQ", None)
    nq = Levels([(ct("2026-11-24T08:15"), LevelSet(symbol="NQ", pivot=21000, resistance=(21050,), support=(20950,), date="2026-11-24"))])
    ext = Ext(all_spx(), [])
    m = SimpleNamespace(instruments={"NQ": None}, levels=nq, store=None, ext=ext, flush_for_read=lambda s: [])
    a = ask(m, ct("2026-11-24T10:00"), days=1, fut="NQ")
    assert a["index"] == "NDX" and ("NDX", "1m") in ext.asked and ("NQ=F", "1m") in ext.asked
    assert by_day(a)["2026-11-24"]["why"] == "basis not available: no NQ price from 08:31 to 08:35 CT"


# ---- the route ---------------------------------------------------------------------------------------------------------

def test_the_route_answers_with_the_pasted_levels_and_the_stored_minutes(tmp_path, monkeypatch):
    """GET /api/index_levels/ES on the app: the Plan tab's pasted ES levels for the day, the feed's stored minutes, the
    index's from the chart's source (here a stand-in); 404 for a future without an index; days 1 to 60."""
    from fastapi.testclient import TestClient
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_DOCUMENTS_DIR", str(tmp_path))
    real, at = time.time, ct("2026-11-24T10:00") / 1000
    start = real()
    monkeypatch.setattr(time, "time", lambda: at + (real() - start))
    monkeypatch.setenv("CHART_SIM_WARMUP_MIN", "1")   # the simulator's trades: none before 09:59
    st = Store(tmp_path / "chart.db")
    st.insert_bars_if_missing("ES", [Bar(t=t, o=x, h=x, l=x, c=x, v=1) for t, x in es_minutes("2026-11-24", "08:00", "09:00")])
    st.close()
    from chartsrv.app import app
    with TestClient(app) as c:
        m = app.state.market
        sessions.set_calendar(json.loads((ROOT / "config/holidays.json").read_text()))
        monkeypatch.setattr(m.ext, "bars", Ext(all_spx(), []).bars)
        monkeypatch.setattr(m.ext, "_yahoo", Ext([], [])._yahoo)
        assert c.put("/api/amt/levels/ES", json={"text": "2026-11-24, 6070.00, 6082.50, 6057.50"},
                     headers={"host": "127.0.0.1:8800"}).status_code == 200
        r = c.get("/api/index_levels/es?days=2")
        assert r.status_code == 200
        d = r.json()
        today = d["days"][-1]
        assert d["index"] == "SPX" and today["date"] == "2026-11-24" and today["basis"]["value"] == 17.75
        assert today["lines"] == [["P", 6070.0, 6052.25], ["R1", 6082.5, 6064.75], ["S1", 6057.5, 6039.75]]
        assert c.get("/api/index_levels/CL").status_code == 404
        assert c.get("/api/index_levels/ES?days=61").status_code == 422


# ---- the chart's side (web/studies.js), in node, on the server's answer ---------------------------------------------------

def js_ix(ans, bars, settings, o, at=-1):
    """web/studies.js ixClean, ixBuild, ixBasisText, ixName and ixDayAt on an answer and the chart's bars [(t, c)]."""
    src = LIBS + f"""
const set = ixClean({json.dumps(settings)});
const x = ixBuild({json.dumps(ans)}, {json.dumps([{"t": t, "o": c, "h": c, "l": c, "c": c} for t, c in bars])}, set, {json.dumps(o)});
console.log(JSON.stringify({{ set, days: x.days.map((d) => ({{ date: d.date, shown: d.shown, ahead: d.ahead, j0: d.j0, j1: d.j1, prov: d.prov }})),
  latest: x.latest && x.latest.date, live: x.latest ? x.latest.live : null, texts: x.days.map(ixBasisText),
  names: ['P', 'R1', 'S3'].map((n) => ixName(n, set)), at: ixDayAt(x, {at})?.date || null, pair: [ixPairOf('spx'), ixPairOf('^NDX'), ixPairOf('SPY')],
  fut: [ixFutureOf(set, 'NDX'), ixFutureOf(ixClean({{ pair: 'ES' }}), 'NDX')] }}));
"""
    r = subprocess.run(["node", "-"], input=src, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().split("\n")[-1])


@needs_node
def test_the_chart_draws_each_day_on_its_bars_and_the_day_to_open_right_of_them(tmp_path):
    """At 08:20 Tuesday the chart's bars end Monday 14:59: Friday and Monday on their own bars (08:30 to the close),
    Tuesday's provisional lines right of the last bar; with provisional lines off, none for Tuesday; on a daily chart
    the latest day alone. The legend's words for each basis."""
    day = "2026-11-24"
    spx = [x for x in all_spx() if x[0] < ct(f"{day}T08:20")]
    m = market(tmp_path, LEVELS, Ext(spx, []))
    ans = ask(m, ct(f"{day}T08:20"), days=3)
    bars = [x for x in spx if x[0] >= ct("2026-11-20T08:30")] + [(ct("2026-11-23T15:00"), 6050.0)]   # Yahoo's closing print row
    out = js_ix(ans, bars, {}, {"now": ct(f"{day}T08:20")}, at=10)
    assert [(d["date"], d["shown"], d["ahead"], d["j0"], d["j1"], d["prov"]) for d in out["days"]] == [
        ("2026-11-20", True, False, 0, 389, False), ("2026-11-23", True, False, 390, 779, False), (day, True, True, -1, -1, True)]
    assert out["latest"] == day and out["live"] and out["at"] == "2026-11-20"
    assert out["texts"][0] == "basis 21.50 (08:31 CT, your ES feed and Yahoo)"
    prov = ans["days"][-1]["basis"]["value"]
    assert out["texts"][2] == f"provisional basis {prov:.2f} (Mon 15:00 CT close, your ES feed and Yahoo) until 08:31"
    assert out["set"] == {"pair": "auto", "prov": True, "labels": "price", "axis": True,
                          "pivot": {"show": True, "color": "#eae857", "opacity": 100, "width": 2, "dash": "solid", "text": "P"},
                          "res": {"show": True, "color": "#ff3333", "opacity": 100, "width": 1, "dash": "solid", "text": "R"},
                          "sup": {"show": True, "color": "#00b300", "opacity": 100, "width": 1, "dash": "solid", "text": "S"}}
    assert out["names"] == ["P", "R1", "S3"] and out["pair"] == ["ES", "NQ", None] and out["fut"] == ["NQ", "ES"]
    off = js_ix(ans, bars, {"prov": False, "res": {"text": "SPX R", "width": 9}, "labels": "bad"}, {"now": ct(f"{day}T08:20")})
    assert not off["days"][-1]["shown"] and off["latest"] == "2026-11-23" and off["live"] is False
    assert off["names"] == ["P", "SPX R1", "S3"] and off["set"]["res"]["width"] == 1 and off["set"]["labels"] == "price"
    cal = js_ix(ans, [(ct("2026-11-19T17:00"), 1.0), (ct("2026-11-22T17:00"), 1.0)], {}, {"cal": True})
    assert [d["date"] for d in cal["days"] if d["shown"]] == [day]
    # a missing minute and a roll, as the legend says them
    gap = {ct(f"{day}T08:30")}
    m2 = market(tmp_path / "b", LEVELS, Ext([x for x in all_spx() if x[0] not in gap], []))
    ans2 = ask(m2, ct(f"{day}T10:00"), days=1)
    assert js_ix(ans2, all_spx(), {}, {})["texts"] == ["basis 18.00 (08:32 CT, the first minute both had, your ES feed and Yahoo)"]
