"""The feed light's server part (feedlight.py): one code per chart future once a second, how long is longer than normal,
the learning, and the message to the pages that asked. No network and no waiting: the clock is the test's own. The
trades and prices are invented."""
import asyncio
import itertools
import json
import logging
import random
import sqlite3
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as N

import pytest

from chartsrv import feedlight as F
from chartsrv import sessions
from chartsrv.config import load_holidays
from chartsrv.feedlight import Facts, judge
from chartsrv.models import Tick
from chartsrv.store import Store

S = 1000
RTH, HOURS = ("08:30", "15:00"), 3_600_000


def ct(s: str) -> int:
    return int(datetime.fromisoformat(s).replace(tzinfo=sessions.CT).timestamp() * 1000)


T, OPEN = ct("2026-12-22T09:41:45"), ct("2026-12-21T17:00")   # a Tuesday morning, and its session's open


def j(ago=1, peers=(1, 1), plim=15, **k) -> str:
    """ago: s since its last trade was heard; peers: the same of the feed's other markets, plim their limit."""
    h = T - int(ago * S)
    return judge(Facts(**{**dict(now=T, opened=OPEN, last=h, heard=h, flow=T - S,
                                 peers=[(T - int(p * S), plim and plim * S) for p in peers]), **k}))


# ---- the table: the first row that fits ---------------------------------------------------------------------------------

BACK = dict(fault=True, ago=400)   # it had stopped, and no trade of it has come since


@pytest.mark.parametrize("code, facts", [
    ("off", dict(feed=None)),
    ("closed", dict(open=False)),
    ("closed", dict(open=False, down=OPEN)),                                    # shut comes before gone
    ("start", dict(fresh=True, heard=None)), ("ok", dict(fresh=True)), ("start", dict(fresh=True, late=1)),
    ("start", dict(ago=8, fresh=True, up=T - 3 * S)),                           # nothing since the feed came up
    ("ok", dict(ago=4, down=T - 4 * S)), ("gone", dict(ago=5, down=T - 5 * S)),   # an F5 in NinjaTrader is back in under 5 s
    ("gone", dict(ago=20, down=T - 9 * S, fault=True, fresh=True)), ("gone", dict(ago=13, limit=30 * S, down=T, fault=True)),   # a stop stands: at once
    ("ok", dict(ago=10, flow=T - 10 * S, cut=True)), ("nodata", dict(ago=11, flow=T - 11 * S, cut=True)),   # its quotes were cut off
    ("ok", dict(ago=11, flow=T - 11 * S)),                                      # not cut off: nothing said under the limit
    ("nodata", dict(ago=75, peers=(80,), plim=70, limit=70 * S, flow=T - 11 * S)),   # silent, and its quotes ended by silence too
    ("stopped", dict(ago=59, limit=30 * S, peers=(60,), flow=T - 59 * S, quotes=False)),   # no quote on this connection yet: 60 s
    ("nodata", dict(ago=61, limit=30 * S, peers=(61,), flow=T - 61 * S, quotes=False)),
    ("ok", dict(ago=15)), ("quiet", dict(ago=16)),
    ("stopped", dict(ago=16, peers=(17, 15))),                                  # within 2 s of it: the same stop
    ("quiet", dict(ago=16, peers=(17, 10))),                                    # heard in the last 10 s: the feed works
    ("silent", dict(ago=16, peers=(17, 13))), ("silent", dict(ago=18, peers=(19, 15))),   # heard since, not lately: no claim...
    ("stopped", dict(ago=19, peers=(20, 16))),                                  # ...until that one is over its own limit
    ("stopped", dict(ago=40, peers=(13,), plim=None)),                          # one with no limit proves nothing after 10 s
    ("silent", dict(ago=16, peers=())),                                         # nobody to compare with
    ("silent", dict(ago=66, peers=(71, 72), quoted=True)), ("stopped", dict(ago=62, peers=(63, 64), quoted=True)),
    ("silent", dict(ago=71, peers=(75, 72), limit=70 * S, plim=70, quoted=True)),   # overnight: never "stopped" first
    ("ok", dict(ago=70, limit=None)), ("usual", dict(ago=71, limit=None)),      # a market with no limit
    ("ok", dict(ago=1, late=1)), ("behind", dict(ago=1, late=2)), ("behind", dict(ago=1, late=1, fault=True)),
    ("ok", dict(ago=5, last=T - 3 * HOURS)),                                    # heard now counts, not its stamp
    ("back", dict(**BACK, up=T - 5 * S, fresh=True, peers=(400,))), ("stopped", dict(**BACK, up=T - 21 * S, peers=(400,))),
    ("back", dict(**BACK, up=T - 60 * S, peers=(1,))), ("back", dict(**BACK, up=T - 60 * S, limit=48 * S, peers=(1,))),   # others trade: never "no trades for 6:40"
    ("back", dict(**BACK, up=T - 60 * S, limit=None)), ("usual", dict(**BACK, up=T - 71 * S, limit=None)),
    ("back", dict(fault=True, ago=20, up=OPEN, peers=(1,))),                    # the feed never went, the others trade again
])
def test_every_row(code, facts):
    assert j(**facts) == code


def test_the_session_open_counts_from_17_00():
    """Yesterday's last trade says nothing of a session that has just opened, and green needs a trade."""
    new = dict(opened=OPEN, last=OPEN - HOURS, heard=None, limit=70 * S, peers=[])
    at = lambda s, **k: judge(Facts(now=OPEN + s * S, **new, **k))   # noqa: E731
    assert at(10, flow=None) == "start" and at(71, flow=None) == "silent"
    assert at(11, flow=OPEN - HOURS) == "start" and at(71, flow=OPEN - HOURS) == "nodata"


def test_what_may_never_be_said_over_every_combination():
    n = 0
    for feed, op, fresh, fault, down, ago, lim, quotes, cut, late, quoted, peers, up in itertools.product(
            (None, "x"), (True, False), (True, False), (True, False), (None, 4, 5), (None, 1, 16, 66, 1000), (None, 15, 70), (True, False),
            (True, False), (0, 1, 2), (True, False), ((), ((300, 15),), ((12, 15),), ((1, 15),)), (3, 5000)):
        h = None if ago is None else T - ago * S
        c = judge(Facts(now=T, feed=feed, open=op, opened=OPEN, fresh=fresh, up=T - up * S, fault=fault, down=down and T - down * S,
                        flow=T - 11 * S, quotes=quotes, cut=cut, last=h, heard=h, limit=lim and lim * S, late=late, quoted=quoted,
                        peers=[(T - a * S, b * S) for a, b in peers]))
        n += 1
        assert c in F.CODES
        if feed and not op:
            assert c == "closed"
        if c == "ok":        # green only on trades within the limit, never while a stop stands
            assert ago is not None and ago <= (lim or 70) and not fault
        if c == "quiet":     # "other markets are trading": one was heard in the last 10 s
            assert any(a <= 10 for a, _ in peers)
        if c == "stopped":
            assert not any(a <= 10 and a < (ago or 1e9) - 2 for a, _ in peers) or fault
        if fault and feed and op:   # a stop never turns grey or green without a trade
            assert c in ("gone", "nodata", "back", "behind", "stopped", "usual")
    assert n == 138_240


# ---- a market second by second ------------------------------------------------------------------------------------------

def market(syms=("ES", "NQ"), feed="ninjatrader", own=None, names=("ninjatrader",), started=T - HOURS, quiet=()):
    rows = {}
    f = N(name=feed, stats={"connected": True, "last_msg_ms": None})
    return N(store=N(get_setting=lambda k, d=None: rows.get(k, d), set_setting=rows.__setitem__, path="none"), started=started,
             trade_owner=own or {}, feed_names=list(names), last_tick={}, clients=set(), tasks=[], feed_objs=[f], quote_from={},
             instruments={s: N(rth=RTH, quiet=s in quiet, calendar="equity") for s in syms}), f


def quotes(m, now, syms=None):   # NinjaTrader's Q lines, once a second
    for s in m.instruments if syms is None else syms:
        m.quote_from[f"{s}1!"] = ("ninjatrader", now, None)


def play(step, end, syms=("ES", "NQ"), t0="2026-12-22T09:39:00", limits=None, **k):
    """step(i, now, m, feed, light) -> [(symbol, its stamp's age)] of the trades of second i. Each symbol's codes as they change."""
    m, feed = market(syms, **k)
    light, t0, said = F.FeedLight(m), ct(t0), {s: [] for s in syms}
    light.usual = limits or {}
    for i in range(end):
        now = t0 + i * S
        for s, age in step(i, now, m, feed, light):
            m.last_tick[s] = Tick(s, now - age, 1.0, 1, 1)
        for s, x in light.look(now).items():
            if not said[s] or said[s][-1][1] != x[0]:
                said[s].append((i, x[0]))
    return said


def since(said, t=120):   # seconds after second t, the ones before it left out
    return [(i - t, c) for i, c in said if i > 1]


def cut_then_gone(clock=0, cut=(38, 98), gone=130, end=160):
    def step(i, now, m, feed, light):
        feed.stats["connected"] = i < gone
        if i < gone:
            feed.stats["last_msg_ms"] = now
        if i % 5 == 0:
            feed.stats["clock_ms"] = clock
        if cut[0] <= i < cut[1] or i >= gone:
            return []
        quotes(m, now)
        return [(s, clock) for s in m.instruments]
    return play(step, end, t0="2026-12-22T09:40:29")["ES"]


def test_prices_lost_for_a_minute_then_the_add_on_gone():
    said = [(0, "start"), (1, "ok"), (48, "nodata"), (98, "ok"), (135, "gone")]
    assert cut_then_gone() == said
    assert cut_then_gone(clock=14 * S) == said and cut_then_gone(clock=-14 * S) == said   # Docker's clock off the PC's: nothing said of it
    assert cut_then_gone(cut=(5, 40), gone=60, end=62) == [(0, "start"), (1, "ok"), (15, "nodata"), (40, "ok")]   # held to it at once


def learned(ms) -> dict:
    return {f"d{i}": [ms] * F.SLOTS for i in range(20)}


FAST = {s: learned(4000) for s in ("ES", "NQ")}   # 15 s in regular hours


def test_the_whole_feed_frozen_but_connected():
    """At second 120, CL's last trade 3 s before the others': never "other markets are trading"."""
    three = ("ES", "NQ", "CL")

    def step(i, now, m, feed, light):
        feed.stats["last_msg_ms"] = now
        if feed.name == "ninjatrader":   # its Q lines end 60 s after its last market data
            quotes(m, now, [s for s in m.instruments if i <= (177 if s == "CL" else 180)])
        return [(s, 0) for s in (("ES", "NQ") if i <= 120 else ())] + [("CL", 0) for _ in range(i <= 117 and (i % 4 == 1 or i == 117))]
    r = play(step, 1200, three)
    assert since(r["ES"]) == [(31, "stopped"), (71, "nodata")] and since(r["CL"]) == [(28, "silent"), (31, "stopped"), (71, "nodata")]
    r = play(step, 1200, three, feed="databento", own={s: "databento" for s in three})   # a futures plugin: no quotes to prove anything
    assert since(r["ES"]) == [(31, "stopped")] and since(r["CL"]) == [(28, "silent"), (31, "stopped")]
    r = play(step, 1200, three, limits={**FAST, "CL": learned(24_000)})
    assert since(r["ES"]) == [(16, "stopped"), (71, "nodata")] and since(r["CL"]) == [(46, "stopped"), (71, "nodata")]


@pytest.mark.parametrize("sleep", [False, True])
def test_the_add_on_gone_for_a_minute(sleep):
    """Its data comes 30 s after its return: a stop stands until the first trade, also with the PC asleep in between."""
    def away(queued=False, **k):
        def step(i, now, m, feed, light):
            feed.stats["connected"] = not 120 < i <= 180
            if feed.stats["connected"]:
                feed.stats["last_msg_ms"] = now
            if sleep and i == 150:
                light.heard.clear()
            if i <= 120 or i > 210:
                quotes(m, now)
                return [(s, 0) for s in m.instruments]
            return [(s, 60_000 - (i - 185) * 2000) for s in m.instruments] if queued and i >= 185 else []
        return since(play(step, 400, **k)["ES"])
    assert away() == [(6, "gone"), (61, "back"), (91, "ok")]
    assert away(limits=FAST) == [(6, "gone"), (61, "back"), (81, "stopped"), (91, "ok")]
    assert away(queued=True) == [(6, "gone"), (61, "back"), (65, "behind"), (90, "ok")]   # what it queued meanwhile, catching up


def test_an_f5_in_ninjatrader():
    def step(i, now, m, feed, light):
        up = not 120 < i <= 124
        feed.stats.update(connected=up, **({"last_msg_ms": now} if up else {}))
        return [(s, 0) for s in m.instruments] if i <= 120 or i > 133 else []
    assert since(play(step, 200)["ES"]) == [(5, "start"), (14, "ok")]


def test_the_add_on_connected_and_mute():
    """Its socket died without a word (the server drops it after 30 s only): no line for 12 s is a dead connection, and with
    its prices already said to be cut off that is said at once, never "NinjaTrader is back" meanwhile."""
    def step(i, now, m, feed, light):
        if i <= 120:
            feed.stats["last_msg_ms"] = now
            quotes(m, now)
        return [(s, 0) for s in m.instruments] if i <= 120 else []
    r = since(play(step, 160, limits={s: learned(24_000) for s in ("ES", "NQ")})["ES"])
    assert r == [(11, "nodata"), (13, "gone")]


def test_after_a_sleep_of_the_pc():
    """Two looks a minute apart: grey until the first trade; what was heard before the sleep says nothing of now."""
    m, feed = market()
    light = F.FeedLight(m)
    for i in range(3):
        m.last_tick["ES"] = Tick("ES", T + i * S, 1.0, 1, 1)
        code = light.look(T + i * S)["ES"][0]
    assert code == "ok"
    assert light.look(T + 62 * S)["ES"][0] == "start"
    m.last_tick["ES"] = Tick("ES", T + 63 * S, 1.0, 1, 1)
    assert light.look(T + 63 * S)["ES"][0] == "ok"


def test_a_fault_from_before_a_sleep_stays_one():
    m, feed = market()
    light = F.FeedLight(m)
    m.last_tick["ES"] = Tick("ES", T, 1.0, 1, 1)
    light.look(T)
    feed.stats["connected"] = False
    codes = [light.look(T + i * S)["ES"][0] for i in range(1, 8)]
    assert codes[-1] == "gone"
    feed.stats["connected"] = True
    assert light.look(T + 600 * S)["ES"][0] == "back"   # not "checking" in grey


def test_this_servers_clock_set_back_an_hour():
    """What was heard "in an hour" is no trade within the limit: grey, then the truth; the first new trade is green."""
    for trades in (True, False):
        m, feed = market()
        light = F.FeedLight(m)
        for i in range(30):
            m.last_tick["ES"] = Tick("ES", T + i * S, 1.0, 1, 1)
            light.look(T + i * S)
        back, said = T - HOURS, []
        for i in range(60):
            if trades and i > 2:
                m.last_tick["ES"] = Tick("ES", back + i * S, 1.0, 1, 1)
            said.append(light.look(back + i * S)["ES"][0])
        assert said[0] == "start" and "ok" not in said[:3]
        assert said[-1] == ("ok" if trades else "silent" if len(m.instruments) == 1 else "stopped"), said


def test_a_future_of_a_plugin_goes_by_the_plugins_own_word():
    m, plugin = market(("ES", "NQ"), feed="databento", own={"ES": "databento", "NQ": "databento"}, names=("ninjatrader",))
    light = F.FeedLight(m)
    m.last_tick["ES"] = Tick("ES", T, 1.0, 1, 1)
    light.look(T)
    said = []
    for i in range(1, 200):
        plugin.stats["connected"] = i < 100
        if i < 20:
            m.last_tick["ES"] = Tick("ES", T + i * S, 1.0, 1, 1)
        said.append(light.look(T + i * S)["ES"])
    assert "nodata" not in {x[0] for x in said} and said[-1][:2] == ["gone", "databento"]
    light.now = light.look(T + 200 * S)
    assert light.message(T + 200 * S)["names"] == {"databento": F.FeedLight.title("databento")}


def test_the_simulator_trades_on_a_saturday():
    m, feed = market(feed="sim", names=("sim",))
    m.feed_objs = [N(name="sim")]   # it has no stats
    light, sat = F.FeedLight(m), ct("2026-12-19T11:00")
    for i in range(3):
        m.last_tick["ES"] = Tick("ES", sat + i * S, 1.0, 1, 1)
        x = light.look(sat + i * S)
    assert x["ES"][:2] == ["ok", "sim"] and F.FeedLight.title("sim") == "Simulator"


def test_a_market_that_does_not_trade_while_es_does():
    def step(i, now, m, feed, light):
        feed.stats["last_msg_ms"] = now
        quotes(m, now)
        return [("ES", 0)] + ([("MES", 0)] if i <= 20 else [])
    r = play(step, 60, ("ES", "MES"))
    assert r["ES"][-1][1] == "ok" and since(r["MES"], 20) == [(31, "quiet")]
    r = play(step, 100, ("ES", "MES"), quiet=("MES",))   # one added by opening it, nothing learned yet: grey, never amber
    assert since(r["MES"], 20) == [(71, "usual")]


NONE = ("quiet", "silent", "usual")


def test_no_trade_since_the_open_is_counted_from_the_open():
    """CL's last trade Friday 15:59:58, the others trade again from Sunday 17:00: what the page counts from is 17:00, not
    Friday (1:10, never 2 d 1 h); its own first trade, and it is the last trade again."""
    m, feed = market(("ES", "NQ", "CL"), started=ct("2026-12-18T08:00"))
    light, t0 = F.FeedLight(m), ct("2026-12-20T16:59:50")
    light.usual = {s: learned(4000) for s in m.instruments}
    m.last_tick["CL"] = Tick("CL", ct("2026-12-18T15:59:58"), 1.0, 1, 1)
    said = {}
    for i in range(200):
        now = t0 + i * S
        feed.stats["last_msg_ms"] = now
        quotes(m, now)
        for s in ("ES", "NQ") if i >= 10 else ():
            m.last_tick[s] = Tick(s, now, 1.0, 1, 1)
        if i == 100:
            m.last_tick["CL"] = Tick("CL", now, 1.0, 1, 1)
        code, _, last, limit, when = light.look(now)["CL"]
        said.setdefault(code, []).append((i, when))
        assert when is None or code in ("closed", *NONE)
    opened = ct("2026-12-20T17:00")
    assert said["quiet"][0] == (81, opened) and dict(said["quiet"])[99] == opened   # 70 s after the open
    assert dict(said["quiet"])[171] is None   # quiet again after a trade of its own: counted from that


def test_what_traded_before_this_server_ran_is_not_claimed():
    """Started at 09:00 with a last trade stored yesterday: "no trades since 09:00", not since 17:00."""
    started = ct("2026-12-22T09:00")
    m, feed = market(("ES", "RTY"), started=started, quiet=("RTY",))
    light = F.FeedLight(m)
    m.last_tick["RTY"] = Tick("RTY", ct("2026-12-21T15:59:00"), 1.0, 1, 1)
    for i in range(1, 90):
        feed.stats["last_msg_ms"] = started + i * S
        m.last_tick["ES"] = Tick("ES", started + i * S, 1.0, 1, 1)
        x = light.look(started + i * S)["RTY"]
    assert (x[0], x[4]) == ("usual", started)


@pytest.mark.parametrize("quiet", [False, True])
def test_a_future_added_while_the_server_runs(quiet):
    """YM added at 10:00:26 (Connections > Instruments; by opening it: marked quiet): grey "checking" for 20 s, then counted from
    when this server began to listen for it, not from 17:00: amber after its limit of 30 s, never at once."""
    m, feed = market()
    light, t0, said = F.FeedLight(m), ct("2026-12-22T10:00:00"), []
    for i in range(140):
        now = t0 + i * S
        feed.stats["last_msg_ms"] = now
        quotes(m, now, ("ES", "NQ"))
        for s in ("ES", "NQ"):
            m.last_tick[s] = Tick(s, now, 1.0, 1, 1)
        if i == 26:
            m.instruments["YM"] = N(rth=RTH, quiet=quiet, calendar="equity")
        x = light.look(now).get("YM")
        if x and (not said or said[-1][1] != x[0]):
            said.append((i - 26, x[0], x[4] and x[4] - t0))
    assert said == [(0, "start", None), (71, "usual", 26 * S) if quiet else (31, "quiet", 26 * S)]
    del m.instruments["YM"]   # taken out and put back later: from then on
    light.look(now + S)
    m.instruments["YM"] = N(rth=RTH, quiet=quiet, calendar="equity")
    assert light.look(now + 2 * S)["YM"][0] == "start"


def test_a_future_that_another_feed_supplies_now():
    """ES moved to a plugin in Connections after NinjaTrader's stop: checking, not "the plugin is back"."""
    m, nt = market()
    plugin = N(name="databento", stats={"connected": True})
    m.feed_objs.append(plugin)
    light = F.FeedLight(m)
    m.last_tick["ES"] = Tick("ES", T, 1.0, 1, 1)
    light.look(T)
    nt.stats["connected"] = False
    codes = [light.look(T + i * S)["ES"][0] for i in range(1, 20)]
    m.trade_owner["ES"] = "databento"
    assert codes[-1] == "gone" and light.look(T + 20 * S)["ES"][:2] == ["start", "databento"]
    m.last_tick["ES"] = Tick("ES", T + 21 * S, 1.0, 1, 1)
    assert light.look(T + 21 * S)["ES"][:2] == ["ok", "databento"]


def test_nobody_supplies_futures():
    m, _ = market(names=())
    m.feed_objs = []
    light = F.FeedLight(m)
    assert light.look(T)["ES"] == ["off", None, None, 30, None] and light.message(T)["names"] == {}


# ---- the hours, on the app's own calendar -----------------------------------------------------------------------------------

@pytest.fixture
def calendar():
    sessions.set_calendar(load_holidays(Path(__file__).resolve().parents[2] / "config"))


@pytest.mark.parametrize("at, group, opens", [
    ("2026-12-22T15:59:59", "equity", None), ("2026-12-22T16:00:00", "equity", "2026-12-22T17:00"), ("2026-12-22T17:00:00", "equity", None),
    ("2026-12-18T16:00", "equity", "2026-12-20T17:00"),
    ("2026-12-24T12:30", "equity", "2026-12-27T17:00"), ("2026-12-24T12:30", "energy", None), ("2026-12-24T12:30", "metals", None),
    *((t, g, "2026-12-27T17:00") for t in ("2026-12-24T12:50", "2026-12-25T12:00") for g in ("equity", "energy", "metals")),
    ("2027-01-18T13:40", "equity", "2027-01-18T17:00"),
    ("2027-03-12T16:00", "equity", "2027-03-14T17:00"),   # over the weekend the clocks change
])
def test_the_hours(calendar, at, group, opens):
    m, _ = market()
    m.instruments = {"X": N(rth=RTH, quiet=False, calendar=group)}
    m.last_tick["X"] = Tick("X", ct(at) - S, 1.0, 1, 1)
    x = F.FeedLight(m).look(ct(at))["X"]
    assert (x[0], x[4]) == (("closed", ct(opens)) if opens else ("start", None))
    if opens:
        assert x[3] is None   # no limit while it is shut


def test_a_holidays_short_session_has_limits_four_times_longer(calendar):
    m, _ = market()
    light = F.FeedLight(m)
    assert light.limit("ES", ct("2026-12-23T09:45")) == 30_000 and light.limit("ES", ct("2026-12-24T09:45")) == 120_000
    light.put(times=2)
    assert light.limit("ES", ct("2026-12-23T09:45")) == 60_000


# ---- how long is longer than normal --------------------------------------------------------------------------------------

def days(*ms):
    return [[m] * F.SLOTS for m in ms]


@pytest.mark.parametrize("silences, rth, limit", [
    ([4000] * 20, True, 15_000), ([4000] * 20, False, 70_000),                 # the floors
    ([4000] * 17 + [9000, 110_000, 55_000], True, 18_000),                      # two bad moments of our own left out: 2 x 9 s
    ([60_000] * 20, False, 120_000), ([600_000] * 20, False, 900_000),           # the most
    ([9000, 9000, 9000, 20_000, 300_000], True, 40_000),                        # five sessions: only the longest is left out
    ([-1] * 17 + [1000] * 3, False, None), ([-1] * 16 + [1000] * 4, False, 900_000),   # usually nothing trades then
    ([4000] * 17 + [None] * 3, True, 15_000), ([4000] * 5 + [None] * 15, True, 15_000),   # holes: not known, never quiet
    ([4000] * 4 + [None] * 16, True, 30_000), ([4000] * 4 + [None], True, 30_000), ([4000] * 6 + [None] * 2, True, 15_000),
])
def test_the_limit(silences, rth, limit):
    assert F.usual_ms(days(*silences), 33, rth, 30_000) == limit


def test_the_half_hour_and_the_regular_hours():
    assert [F.slot_of(ct(t)) for t in ("2026-12-21T17:00", "2026-12-22T09:41:45", "2026-12-22T15:59:59")] == [0, 33, 45]
    assert F.in_rth(ct("2026-12-22T08:30"), RTH) and not F.in_rth(ct("2026-12-22T15:00"), RTH) and not F.in_rth(T, None)


@pytest.fixture
def db():
    db = sqlite3.connect(":memory:")
    db.executescript("""CREATE TABLE ticks (symbol TEXT, ts INTEGER, price REAL, size INTEGER, side INTEGER); CREATE INDEX ix ON ticks(symbol, ts);
                        CREATE TABLE bars_1m (symbol TEXT, t INTEGER, v INTEGER, PRIMARY KEY (symbol, t));""")
    yield db
    db.close()


def trades(db, sym, ts):
    db.executemany("INSERT INTO ticks VALUES (?,?,1,1,1)", [(sym, t) for t in ts])


END = OPEN + 23 * HOURS


def test_the_silences_of_a_session(db):
    trades(db, "X", [ct(t) for t in ("2026-12-21T17:00:04", "2026-12-21T17:00:10", "2026-12-21T17:29:50", "2026-12-21T17:30:20",
                                     "2026-12-21T18:40:00", "2026-12-22T15:59:58")])
    v, longest = F.silences(db, "X", OPEN), (21 * 3600 + 19 * 60 + 58) * S
    assert v[:5] == [(29 * 60 + 40) * S, (69 * 60 + 40) * S, -1, longest, -1] and v[45] == longest and len(v) == F.SLOTS
    assert F.silences(db, "Y", OPEN) is None   # no trade in the session: that day says nothing
    trades(db, "Y", range(OPEN, END, 20 * S))
    assert F.silences(db, "X", OPEN, ["Y", "Z"]) == v   # another market traded all along: X was quiet


def test_a_hole_is_not_a_quiet_market(db):
    """The PC off from 09:10 to 12:20: those half hours are not known, by the other markets or by the bars' own volume."""
    off, on = ct("2026-12-22T09:10"), ct("2026-12-22T12:20")
    for s, step in (("W", 4), ("Y", 20)):
        trades(db, s, [t for t in range(OPEN, END, step * S) if not off < t < on])
    w = F.silences(db, "W", OPEN, ["Y"])
    assert [i for i, x in enumerate(w) if x is None] == list(range(32, 39)) and {x for x in w if x is not None} == {4 * S}
    assert F.silences(db, "W", OPEN)[32] == on - off   # nothing to compare with: the market's
    db.execute("INSERT INTO bars_1m VALUES ('W',?,250)", (ct("2026-12-22T10:00"),))   # a gap filled as bars, with volume
    assert F.silences(db, "W", OPEN) == w


# ---- learning, while CME is shut -------------------------------------------------------------------------------------------

def learner(store, cl=True):
    m, _ = market(("NQ", "ES"))
    m.store = store
    if cl:
        m.instruments["CL"] = N(rth=("08:00", "13:30"), quiet=False, calendar="energy")
    return m


@pytest.fixture
def quick(monkeypatch):
    """The learning without its rests, and a clock of the test's own."""
    async def nap(s):
        naps.append(s)
    naps, clock = [], N(now=T, naps=[])
    clock.naps = naps
    monkeypatch.setattr(F, "now_ms", lambda: clock.now)
    monkeypatch.setattr(F.asyncio, "sleep", nap)
    return clock


def fill(store, *evenings, outage=None):
    rng = random.Random(2)
    for eve in evenings:
        t, rows = ct(f"2026-{eve}T17:00"), []
        end = t + 23 * HOURS
        while (t := t + int(rng.expovariate(1 / 8000)) + 1) < end:
            if outage is None or not outage[0] < t < outage[1]:
                rows.append(("ES", t, 1.0, 1, 1))
        with store.db:
            store.db.executemany("INSERT INTO ticks VALUES (?,?,?,?,?)", rows + [("NQ", *r[1:]) for r in rows if r[1] % 5])


def test_learning_from_the_stored_trades(tmp_path, quick, monkeypatch):
    sessions.set_calendar({"days": [{"date": "2026-12-18", "name": "made up", "halt": "12:00"}]})
    st = Store(tmp_path / "t.db")
    fill(st, "12-13", "12-14", "12-15", "12-16", "12-17", "12-20", "12-21", outage=(ct("2026-12-21T09:00"), ct("2026-12-21T10:10")))
    light = F.FeedLight(learner(st))
    for at, due in (("15:59", None), ("16:04", None), ("16:34", None), ("16:35", OPEN)):   # not during the afternoon's review
        quick.now = ct(f"2026-12-22T{at}")
        assert light._due() == due
    asyncio.run(light.learn())
    assert light._due() is None   # once a break
    assert sorted(light.usual["ES"]) == ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-21", "2026-12-22"]   # not the holiday's
    assert "CL" not in light.usual
    assert [i for i, x in enumerate(light.usual["ES"]["2026-12-21"]) if x is None] == [31, 32, 33, 34]   # our own outage, 09:00 to 10:10
    known = [d[33] for d in light.usual["ES"].values()]
    assert known.count(None) == 1 and light.limit("ES", ct("2026-12-23T09:45")) == 2 * sorted(x for x in known if x is not None)[-2]
    assert light.limit("CL", ct("2026-12-23T09:45")) == 30_000   # starting values
    assert len(json.dumps(st.get_setting(F.KNOWN))) < 6000 and F.FeedLight(light.m).usual == light.usual   # kept over a restart

    # the next evening one session a market is read, also when the trades of the older ones were deleted since
    fill(st, "12-22")
    with st.db:
        st.db.execute("DELETE FROM ticks WHERE ts<?", (ct("2026-12-20T17:00"),))
    read, real = [], light._read
    monkeypatch.setattr(light, "_read", lambda sym, start: read.append((sym, start)) or real(sym, start))
    quick.now = ct("2026-12-23T16:40")
    asyncio.run(light.learn())
    assert [r for r in read if r[0] != "CL" and r[1] >= ct("2026-12-13T17:00")] == [("NQ", ct("2026-12-22T17:00")), ("ES", ct("2026-12-22T17:00"))]
    assert "2026-12-14" in light.usual["ES"] and "2026-12-23" in light.usual["ES"]
    st.close()


def test_learning_stops_when_the_market_opens_and_when_its_time_is_up(tmp_path, quick, monkeypatch):
    st = Store(tmp_path / "t.db")
    light, read = F.FeedLight(learner(st, cl=False)), []

    def slow(sym, start):   # five minutes each
        read.append(sym)
        quick.now += 300 * S
        return [1000] * F.SLOTS
    monkeypatch.setattr(light, "_read", slow)
    quick.now = ct("2026-12-22T16:50")
    asyncio.run(light.learn())
    assert read == ["NQ", "NQ"] and quick.now == ct("2026-12-22T17:00") and light._due() is None   # 16:50, 16:55, open
    read.clear()
    quick.now = ct("2026-12-23T16:35")
    mono = [0.0]
    monkeypatch.setattr(F, "time", N(monotonic=lambda: mono[0], time=F.time.time))

    def slower(sym, start):
        read.append(sym)
        mono[0] += 250
        return [1000] * F.SLOTS
    monkeypatch.setattr(light, "_read", slower)
    asyncio.run(light.learn())
    assert len(read) == 3 and quick.naps[-1] == pytest.approx(500.05)   # ten minutes a break; reading a third of the time
    assert light._due() is None, "ten minutes a break at the most: the rest at the next one"
    quick.now = ct("2026-12-24T16:35")
    assert light._due() is not None
    st.close()


def test_learning_over_a_holidays_halt(calendar, quick):
    """Christmas Eve: equities shut at 12:15, energy and metals at 12:45. Due 35 minutes after the last of them."""
    light = F.FeedLight(learner(N(get_setting=lambda k, d=None: d, set_setting=None, path="none")))
    for at, due in (("12-24T12:50", False), ("12-24T13:19", False), ("12-24T13:20", True), ("12-26T11:00", True), ("12-27T17:00", False)):
        quick.now = ct(f"2026-{at}")
        assert (light._due() is not None) is due, at


def test_a_read_that_fails_is_tried_again_at_the_next_break(tmp_path, quick, monkeypatch, caplog):
    st = Store(tmp_path / "t.db")
    fill(st, "12-20", "12-21")
    light, real = F.FeedLight(learner(st, cl=False)), F.FeedLight._read

    def locked(sym, start):
        if start == OPEN:
            raise sqlite3.OperationalError("database is locked")
        return real(light, sym, start)
    monkeypatch.setattr(light, "_read", locked)
    quick.now = ct("2026-12-22T16:40")
    asyncio.run(light.learn())
    assert sorted(light.usual["ES"]) == ["2026-12-21"] and "database is locked" in caplog.text
    monkeypatch.setattr(light, "_read", lambda sym, start: real(light, sym, start))
    quick.now = ct("2026-12-23T16:40")
    asyncio.run(light.learn())
    assert sorted(light.usual["ES"]) == ["2026-12-21", "2026-12-22"]

    def full(k, v):
        raise sqlite3.OperationalError("disk is full")
    monkeypatch.setattr(st, "set_setting", full)
    light.usual.clear()
    quick.now = ct("2026-12-24T16:40")
    asyncio.run(light.learn())
    assert light.usual["ES"] and "not saved" in caplog.text   # kept in memory
    st.close()


def test_malformed_settings_read_as_the_starting_ones():
    good = [1000] * F.SLOTS
    rows = {F.KNOWN: {"ES": {"a": good, "b": [1.5] + good[1:], "c": good[1:], "d": ["x"] + good[1:], "e": None, "f": [None, -1] + good[2:], "g": [True] + good[1:]},
                      "NQ": [good], "CL": 7}, F.SETTING: ["strip"]}
    m, _ = market()
    m.store.get_setting = lambda k, d=None: rows.get(k, d)
    light = F.FeedLight(m)
    assert {s: sorted(v) for s, v in light.usual.items()} == {"ES": ["a", "f"]} and light.cfg == {"strip": True, "times": 1}
    for bad, cfg in (({"strip": False, "times": 3}, {"strip": False, "times": 1}), ({"strip": None, "times": "4"}, {"strip": True, "times": 1}),
                     ({"strip": False, "times": 4, "x": 1}, {"strip": False, "times": 4}), ({"times": [1]}, {"strip": True, "times": 1}), (None, {"strip": True, "times": 1})):
        rows[F.SETTING] = bad
        assert F.FeedLight(m).cfg == cfg
    rows[F.KNOWN] = "text"
    assert F.FeedLight(m).usual == {}

    def no_json(k, d=None):
        raise json.JSONDecodeError("no", "x", 0)
    m.store.get_setting = no_json
    assert F.FeedLight(m).usual == {} and F.FeedLight(m).cfg["strip"] is True


# ---- the message -----------------------------------------------------------------------------------------------------------

class Page:
    def __init__(self):
        self.got = []

    def put(self, m):
        self.got.append(json.loads(json.dumps(m)))   # it must go over the wire


@pytest.fixture
def clock(monkeypatch):
    c = N(s=0.0)
    monkeypatch.setattr(F, "now_ms", lambda: T + int(c.s * 1000))
    monkeypatch.setattr(F, "time", N(monotonic=lambda: 1000 + c.s, time=lambda: (T + c.s * 1000) / 1000))
    return c


def asked(m, *pages, n=None):
    """The pages ask; the looks are then turned by hand (light.tick)."""
    async def go():
        for p in pages:
            m.clients.add(p)
            F.ask(m, p, n)
        for t in m.tasks:
            t.cancel()
    asyncio.run(go())
    return m.feedlight


def second(m, light, c, trade=("ES", "NQ")):
    c.s += 1
    for s in trade:
        m.last_tick[s] = Tick(s, F.now_ms(), 6001.25, 1, 1)
        m.quote_from[f"{s}1!"] = ("ninjatrader", F.now_ms(), None)
    light.tick()


def test_told_on_a_change_and_every_3_s_and_only_those_that_asked(clock):
    m, feed = market()
    a, b, silent = Page(), Page(), Page()
    m.clients.add(silent)
    light = asked(m, a, b, n=7)
    assert a.got[0]["n"] == 7 and a.got[0]["s"]["ES"][:2] == ["start", "ninjatrader"] and a.got[0]["names"] == {"ninjatrader": "NinjaTrader"}
    a.got.clear()
    second(m, light, clock)
    second(m, light, clock)
    assert [x["s"]["ES"][0] for x in a.got] == ["ok"] and "n" not in a.got[0]   # the change, at once; its number is in its own answer only
    a.got.clear()
    for _ in range(9):
        second(m, light, clock)
    assert len(a.got) == 3 and a.got == b.got[-3:]   # the beat
    feed.stats["connected"] = False
    a.got.clear()
    for _ in range(6):
        second(m, light, clock, trade=())
    assert [x["s"]["ES"][0] for x in a.got][-1] == "gone" and a.got[-1]["s"]["ES"][2] == T + 11 * S   # when its last trade was
    assert not silent.got
    m.clients.discard(b)   # its page is gone
    n = len(b.got)
    for _ in range(5):
        second(m, light, clock)
    assert len(b.got) == n and light.asked == {a}


def test_no_price_is_in_it(clock):
    m, _ = market()
    p = Page()
    light = asked(m, p)
    for _ in range(4):
        second(m, light, clock)

    def numbers(x):
        if isinstance(x, dict):
            for v in x.values():
                yield from numbers(v)
        elif isinstance(x, list):
            for v in x:
                yield from numbers(v)
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            yield x
    assert m.last_tick["ES"].price == 6001.25 and 6001.25 not in list(numbers(p.got)) and len(json.dumps(p.got[-1])) < 400


def test_a_changed_setting_reaches_every_page_with_the_next_look(clock):
    m, _ = market()
    p = Page()
    light = asked(m, p)
    second(m, light, clock)
    second(m, light, clock)
    p.got.clear()
    assert light.put(strip=False) == {"strip": False, "times": 1} and light.put(times=4) == {"strip": False, "times": 4}
    second(m, light, clock)
    assert len(p.got) == 1 and p.got[0]["strip"] is False and p.got[0]["s"]["ES"][3] == 120
    with pytest.raises(ValueError):
        light.put(times=3)


def test_the_clock_line(clock):
    """This server's clock 14 s ahead of NinjaTrader's PC: the last trade's time on this server's clock; under 2 s it is the wire's."""
    m, feed = market()
    p = Page()
    light = asked(m, p)
    for off, said in ((14 * S, 14 * S), (1900, 0), (-14 * S, -14 * S)):
        feed.stats["clock_ms"] = off
        clock.s += 1
        m.last_tick["ES"] = Tick("ES", F.now_ms() - off, 1.0, 1, 1)
        x = light.look(F.now_ms())["ES"]
        assert light.message(F.now_ms())["clock"] == said and x[0] == "ok" and abs(x[2] - F.now_ms()) < 2000


def test_the_quote_feeds_that_fail_by_their_own_word():
    m, nt = market()
    """10 s without its connection; a polled one 6 minutes after its last answer (they ask every 5 minutes at the most)."""
    feed = lambda name, **st: N(name=name, stats=st)   # noqa: E731
    old, new = T - 361 * S, T - 301 * S
    m.trade_owner = {"ES": "databento"}
    m.feed_objs = [feed("ninjatrader", connected=False), feed("ibkr", connected=False, symbols=0), feed("coinbase", connected=True), feed("databento", connected=False),
                   feed("alpaca", symbols=3, last_msg_ms=old), feed("yahoo", symbols=3, last_msg_ms=new), feed("fred", connected=False), N(name="sim")]
    light = F.FeedLight(m)
    assert [light.bad_quotes(T + i * S) for i in (0, 9, 10)] == [["alpaca"], ["alpaca"], ["alpaca", "ibkr"]]
    m.feed_objs[4].stats["symbols"] = 0   # nothing to ask for
    assert light.bad_quotes(T + 11 * S) == ["ibkr"]
    m.feed_objs[1].stats["connected"] = True
    assert light.bad_quotes(T + 12 * S) == []


def test_a_quote_feed_that_is_well_is_never_named():
    """Coinbase opens its connection again at every change of the watchlist (seconds), and has none without a symbol of its
    own; Yahoo asked every 300 s, each answer 0.7 s after the question; both after an hour's sleep of the PC."""
    m, _ = market()
    coinbase, yahoo = N(name="coinbase", stats={"connected": False, "symbols": 0}), N(name="yahoo", stats={"symbols": 9, "last_msg_ms": T})
    m.feed_objs += [coinbase, yahoo]
    light, said, asked_at = F.FeedLight(m), set(), T
    for i in range(3 * 3600):
        now = T + i * S + (HOURS if i > 7200 else 0)
        coinbase.stats.update(symbols=2 * (i > 600), connected=i > 600 and i % 900 > 5)
        if now - asked_at >= 300_700:
            asked_at += 300_700 * ((now - asked_at) // 300_700)
            yahoo.stats["last_msg_ms"] = asked_at
        light.look(now)
        said |= {(i, x) for x in light.bad_quotes(now)}
    assert not said
    coinbase.stats["connected"] = False
    assert [light.bad_quotes(now + i * S) for i in (1, 10, 11)] == [[], [], ["coinbase"]]


def test_a_look_that_raises(clock, caplog):
    """The beat goes on, bare, so that the page says it does not know (never a stale green), and it is logged once an hour."""
    m, _ = market()
    p = Page()
    light = asked(m, p)
    for _ in range(3):
        second(m, light, clock)
    held, m.last_tick = m.last_tick, None
    p.got.clear()
    caplog.clear()
    clock.s += 1
    light.tick()
    assert len(p.got) == 1 and (p.got[0]["s"], p.got[0]["bad"], p.got[0]["names"]) == ({}, [], {})   # at once
    for _ in range(9):
        clock.s += 1
        light.tick()
    assert len(p.got) == 4 and light.errors == 10
    asked(m, p, n=8)
    assert p.got[-1]["n"] == 8 and p.got[-1]["s"] == {}
    for _ in range(3500):
        light.tick()
    assert len([r for r in caplog.records if r.levelno >= logging.ERROR]) == 1
    m.last_tick = held
    second(m, light, clock)
    assert p.got[-1]["s"]["ES"][0] in ("start", "ok")   # the first good look


def test_a_message_that_cannot_be_made(clock, monkeypatch):
    m, _ = market()
    p = Page()
    light = asked(m, p)

    def bad(name):
        raise KeyError(name)
    monkeypatch.setattr(light, "title", bad)
    p.got.clear()
    second(m, light, clock)
    assert p.got[-1]["s"] == {} and light.errors == 1


def test_the_database_unreadable_later_on(clock):
    """The settings are read once, at the start: a look reads no database."""
    m, _ = market()
    p = Page()
    light = asked(m, p)

    def locked(*a):
        raise sqlite3.OperationalError("database is locked")
    m.store.get_setting = m.store.set_setting = locked
    p.got.clear()
    for _ in range(7):
        second(m, light, clock)
    assert p.got[-1]["s"]["ES"][0] == "ok" and light.errors == 0
    with pytest.raises(sqlite3.OperationalError):
        light.put(times=2)
    assert light.cfg["times"] == 1


def test_the_first_start_with_the_database_unreadable(clock, caplog):
    """No answer (the page says so and asks again), never an exception, and what was learned is not taken for forgotten."""
    m, _ = market()

    def locked(*a):
        raise sqlite3.OperationalError("database is locked")
    p, good, m.store.get_setting = Page(), m.store.get_setting, locked
    m.clients.add(p)
    F.ask(m, p, 9)
    assert not p.got and getattr(m, "feedlight", None) is None and "not answered" in caplog.text
    m.store.get_setting = good
    asked(m, p, n=10)
    assert p.got[0]["n"] == 10


def test_the_looks_go_on_by_themselves_and_start_again_when_they_ended(monkeypatch):
    """run(): a look a second, one task however many ask; ended, the next question starts it again with fresh states."""
    m, _ = market()
    p = Page()
    m.clients.add(p)
    monkeypatch.setattr(F, "now_ms", lambda: T)
    monkeypatch.setattr(F, "LOOK_S", 0.001)

    async def go():
        for _ in range(3):
            F.ask(m, p)
        light = m.feedlight
        await asyncio.sleep(0.02)
        assert len(m.tasks) == 1 and light.looked == T
        light.task.cancel()
        await asyncio.sleep(0.01)
        light.now = {"ES": ["ok", "ninjatrader", T, 15, None]}   # from before it ended
        F.ask(m, p, 4)
        assert p.got[-1]["n"] == 4 and p.got[-1]["s"]["ES"][0] == "start"
        assert not light.task.done()
        light.task.cancel()
    asyncio.run(go())


def test_a_long_message_goes_in_pieces_to_the_pages_that_asked(clock):
    """A chart's history is one message of 600,000 characters: on a weak line a page would hear nothing until its last byte."""
    m, _ = market()
    p, other = Page(), Page()
    asked(m, p)
    m.clients.add(other)
    long, short = {"type": "history", "id": 1, "bars": [{"t": T + i, "o": 7400.25, "n": 'é "x" \\ \u2028 😀'} for i in range(3000)]}, {"type": "quotes", "quotes": [1]}
    got = F.pieces(m, p, long)
    said = [json.loads(x) for x in got]
    assert len(got) > 5 and {x["type"] for x in said} == {"piece"} and [x["i"] for x in said] == list(range(len(got))) and {x["of"] for x in said} == {len(got)}
    assert json.loads("".join(x["s"] for x in said)) == long and max(map(len, got)) < 1.5 * F.PIECE
    whole = json.dumps(long, separators=(",", ":"), ensure_ascii=False)   # as Starlette's send_json
    assert F.pieces(m, other, long) == [whole] == ["".join(x["s"] for x in said)] and F.pieces(m, p, short) == ['{"type":"quotes","quotes":[1]}']
    m.feedlight = None
    assert F.pieces(m, p, long) == [whole]


# ---- through the app --------------------------------------------------------------------------------------------------------

@pytest.fixture
def client(tmp_path, monkeypatch, in_session):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_DOCUMENTS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_SIM_WARMUP_MIN", "5")
    from chartsrv.app import app
    with TestClient(app, headers={"host": "127.0.0.1:8800"}) as c:   # the PC itself: it may change settings
        yield c


def heard(ws, kind="feed", limit=400):
    for _ in range(limit):
        m = ws.receive_json()
        assert not (m["type"] == "error" and m.get("op") == "feed"), m   # the page would show it as a toast on every connect
        if m["type"] == kind:
            return m
    raise AssertionError(f"no {kind} message")


def test_over_the_socket_and_the_routes(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"op": "feed", "n": 3})
        m = heard(ws)
        assert m["n"] == 3 and m["s"]["ES"][1] == "sim" and m["names"] == {"sim": "Simulator"} and m["bad"] == []
        assert "n" not in heard(ws)
        for n in ("x", True, 1.5, None, [1]):
            ws.send_json({"op": "feed", "n": n})
            assert "n" not in heard(ws)
        r = client.get("/api/feedlight").json()
        assert r["settings"] == {"strip": True, "times": 1} and r["choices"] == [1, 2, 4] and r["need"] == 5 and r["errors"] == 0 and r["keep"] == 20 and r["start"] == [30, 180]
        assert set(r["learned"].values()) == {0} and set(r["learned"]) == set(r["s"])
        assert client.put("/api/feedlight", json={"times": 3}).status_code == 400
        assert client.put("/api/feedlight", json={"strip": False, "times": 2}).json() == {"strip": False, "times": 2}
        assert client.get("/api/feedlight").json()["settings"] == {"strip": False, "times": 2}
        assert any(heard(ws)["strip"] is False for _ in range(5))


def test_a_charts_history_in_pieces_over_the_socket(client, monkeypatch):
    """To a page that asked; whole to any other program. The same bars either way, and nothing between the pieces of one message."""
    monkeypatch.setattr(F, "PIECE", 1500)   # (its simulator has a few minutes only)
    with client.websocket_connect("/ws") as asks, client.websocket_connect("/ws") as other:
        asks.send_json({"op": "feed"})
        heard(asks)
        sub = {"op": "sub", "id": 1, "symbol": "ES", "spec": "5s", "rth": False}
        asks.send_json(sub)
        other.send_json(sub)
        whole, parts, joined = heard(other, "history"), [], None
        while joined is None or joined["type"] != "history":
            x = asks.receive_json()
            assert x["type"] != "history" and (not parts or x["type"] == "piece" and x["i"] == len(parts)), x
            if x["type"] == "piece":
                parts.append(x["s"])
                if x["i"] == x["of"] - 1:
                    joined, parts = json.loads("".join(parts)), []
        assert len(whole["bars"]) >= 20 and [b["t"] for b in joined["bars"]][:20] == [b["t"] for b in whole["bars"]][:20]


def test_ninjatraders_card_agrees_with_the_dot():
    """Connections: "last" is the last trade, not the add-on's last beat; with its prices gone the card says so, in yellow."""
    from chartsrv.connections import Connections
    m, feed = market(("ES", "NQ"))
    m.s, now = N(nt_port=8801), F.now_ms()
    feed.stats.update(ticks=5289, last_msg_ms=now)
    conns = Connections(m.store, N(feed="ninjatrader"))
    card = lambda: tuple(conns._status("ninjatrader", m, {"ninjatrader": feed}).values())   # noqa: E731
    assert card() == ("ok", "Add-on connected · 5,289 trades")   # none yet, and no light
    m.last_tick = {"ES": Tick("ES", now - 24_500, 1.0, 1, 1), "NQ": Tick("NQ", now - 60_000, 1.0, 1, 1)}
    assert card() == ("ok", "Add-on connected · 5,289 trades · last 24s ago")
    feed.stats["clock_ms"] = 24_000   # its PC's clock is 24 s behind: the trade came just now
    assert card() == ("ok", "Add-on connected · 5,289 trades · last just now")
    feed.stats["clock_ms"], m.feedlight = 0, F.FeedLight(m)
    m.feedlight.looked = now
    for code, state in (("ok", "ok"), ("stopped", "ok"), ("nodata", "warn")):
        m.feedlight.now = {"ES": [code, "ninjatrader", now - 24_500, 15, None], "ZN": ["closed", "ninjatrader", now, None, now]}
        assert card()[0] == state
    assert card()[1] == "Add-on connected, but NinjaTrader sends no prices · last trade 24s ago"
    m.feedlight.looked = now - 60_000   # its looks ended: what it said then says nothing of now
    assert card()[0] == "ok"
    m.trade_owner["ES"] = "databento"   # another feed's trades are not the add-on's
    assert card()[1].endswith("last 60s ago")


def test_the_route_says_when_a_look_fails(client):
    m = client.app.state.market
    assert client.get("/api/feedlight").json()["errors"] == 0
    light, light.now = m.feedlight, {}
    light.look = None   # calling it raises
    r = client.get("/api/feedlight")
    assert r.status_code == 200 and r.json()["s"] == {} and r.json()["errors"] >= 1


def test_only_those_that_ask_and_its_trouble_is_no_error_box(client, monkeypatch, caplog):
    import chartsrv.app as app
    with client.websocket_connect("/ws") as asks, client.websocket_connect("/ws") as other:
        asks.send_json({"op": "feed"})
        heard(asks)
        other.send_json({"op": "tape", "symbol": "ES", "min": 1})   # an old page, another program: it never sees the message
        assert "feed" not in {other.receive_json()["type"] for _ in range(12)}
        monkeypatch.setattr(F, "light", lambda m: 1 / 0)
        asks.send_json({"op": "feed", "n": 5})
        m = heard(asks)   # no "error" message, and the beats go on
        assert "n" not in m and "not answered" in caplog.text
        monkeypatch.setattr(app, "_feedlight", None)   # it did not load
        other.send_json({"op": "feed", "n": 6})
        assert not {"feed", "error"} & {other.receive_json()["type"] for _ in range(12)}


def test_the_module_does_not_load(monkeypatch):
    """app.py's hook in a try: without the module the app starts, the op is ignored."""
    src = (Path(__file__).resolve().parents[1] / "chartsrv" / "app.py").read_text()
    block = src[src.index("_feedlight = None"):src.index('log.error("the feed light not loaded')]
    said = []
    code = compile(block + "said.append(type(_e).__name__)", "hook", "exec")
    monkeypatch.setattr(F, "install", None)
    env = {"__package__": "chartsrv", "__name__": "chartsrv.app", "app": None, "M": None, "said": said}
    exec(code, env)
    assert env["_feedlight"] is None and said == ["TypeError"]
