"""chartsrv.rolls: a roll by volume the add-on asks about (U line, add-on 24) goes (K line) only in the break, about the
session just ended, with the next contract's count over both NinjaTrader's and this server's count of the one on, and
TWS agreeing when it is connected; one TWS could not check is checked once it connects, and undone if it was wrong."""
import asyncio
import dataclasses
import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from chartsrv import rolls, sessions
from chartsrv.feeds.ibkr import IBKRQuotes
from chartsrv.feeds.ninjatrader import NinjaTraderFeed
from chartsrv.gapfill import ROLLED
from chartsrv.models import Bar
from test_review_fixes import build_market

CT = sessions.CT


def _weekday_at(hour, minute, back_from=None):
    """The latest weekday (Mon-Thu, not a CME holiday or the day before one) at hour:minute CT."""
    cfg = Path(__file__).resolve().parents[2] / "config" / "holidays.json"
    off = {date.fromisoformat(d["date"]) for d in json.loads(cfg.read_text()).get("days", [])} if cfg.exists() else set()
    day = (back_from or datetime.now(CT)).date()
    while day.weekday() > 3 or day in off or day + timedelta(days=1) in off:
        day -= timedelta(days=1)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=CT)


@pytest.fixture
def clock(monkeypatch):
    """time.time() at a given CT datetime, moving on from there."""
    real = time.time

    def at(t: datetime):
        off = t.timestamp() - real()
        monkeypatch.setattr(time, "time", lambda: real() + off)
        return t
    return at


class FakeNT:
    name = "ninjatrader"

    def __init__(self):
        self.lines = []

    def send(self, line):
        self.lines.append(line)
        return True


class FakeTWS:
    name = "ibkr"

    def __init__(self, got=None, up=True):
        self.got, self.up, self.asked = got, up, []

    def connected(self):
        return self.up

    @staticmethod
    def supports(root):
        return root != "BTC"

    async def day_volumes(self, root, contracts, day):
        self.asked.append((root, tuple(contracts), day))
        return self.got


@pytest.fixture
def m(tmp_path, monkeypatch, clock):
    """ES on 12-26 by volume, the break of the latest Mon-Thu (16:30 CT), the session's 800,000 contracts stored here."""
    brk = clock(_weekday_at(16, 30))
    mk, notifier = build_market(tmp_path, monkeypatch)
    mk.contracts["ES"] = "ES 12-26"
    mk.nt, mk.tws, mk.notes, mk.day = FakeNT(), FakeTWS(), notifier, brk.date()
    mk.feed_objs[:] = [mk.nt, mk.tws]
    end = int(brk.replace(hour=16, minute=0).timestamp() * 1000)
    mk.store.write([], [("ES", Bar(t=end - 60_000 * k, o=7400, h=7400, l=7400, c=7400, v=8000, n=1)) for k in range(1, 101)])
    return mk


def check(m, cur_vol=800_000, nxt_vol=1_200_000, cur="ES 12-26", nxt="ES 03-27", day=None):
    return asyncio.run(m.rolls.check(m.nt, "ES", cur, cur_vol, nxt, nxt_vol, day or m.day))


def test_tws_agreeing_rolls_it(m):
    m.tws.got = {"ES 12-26": 900_000, "ES 03-27": 1_300_000}
    assert check(m) == "rolled"
    assert m.nt.lines == ["K|ES|ES 03-27"]
    assert m.tws.asked == [("ES", ("ES 12-26", "ES 03-27"), m.day)]
    e = m.store.get_setting(rolls.CHECKS)["ES"]
    assert (e["from"], e["to"], e["date"], e["tws"]) == ("ES 12-26", "ES 03-27", m.day.isoformat(), "agreed")
    assert e["opened"] == int(datetime(m.day.year, m.day.month, m.day.day, 17, tzinfo=CT).timestamp() * 1000)
    assert "TWS" in m.rolls.note("ES", "ES 03-27") and m.rolls.note("ES", "ES 06-27") == ""


def test_tws_disagreeing_or_this_servers_count_keeps_it(m):
    m.tws.got = {"ES 12-26": 1_400_000, "ES 03-27": 1_300_000}
    assert "TWS says ES 12-26 traded more" in check(m)
    m.tws.got = {"ES 12-26": 900_000, "ES 03-27": 1_300_000}
    why = check(m, cur_vol=300, nxt_vol=700_000)   # NinjaTrader's count of the one on started again: this server has 800,000
    assert "this server counted 800,000 for ES 12-26" in why
    assert "do not cross" in check(m, cur_vol=1_200_000)
    assert m.nt.lines == [] and rolls.CHECKS not in {k for (k,) in m.store.db.execute("SELECT key FROM settings")}


def test_only_in_the_break_about_the_session_just_ended_on_the_contract_it_is_on(m, clock):
    m.tws.got = {"ES 12-26": 900_000, "ES 03-27": 1_300_000}
    assert "about the session just ended" in check(m, day=m.day - timedelta(days=1))
    assert "it is on ES 12-26" in check(m, cur="ES 09-26", nxt="ES 12-26")
    es = m.instruments["ES"]
    m.instruments["ES"] = dataclasses.replace(es, contract="dates")
    assert "does not roll by volume" in check(m)
    m.instruments["ES"] = es
    for h, mi in ((15, 59), (17, 0), (10, 0)):   # (16:00-17:00 on this clock: the add-on's margins are its own)
        clock(datetime(m.day.year, m.day.month, m.day.day, h, mi, tzinfo=CT))
        assert check(m) == "not in the break"
    assert m.nt.lines == []


def test_a_roll_inside_the_session_leaves_out_this_servers_count(m):
    end = int(datetime(m.day.year, m.day.month, m.day.day, 16, tzinfo=CT).timestamp() * 1000)
    assert m.rolls.own_volume("ES", m.day) == 800_000
    m.store.set_setting(ROLLED, {"ES": end - 3_600_000})
    assert m.rolls.own_volume("ES", m.day) is None
    m.tws.got = {"ES 12-26": 900_000, "ES 03-27": 1_300_000}
    assert check(m, cur_vol=300, nxt_vol=700_000) == "rolled"   # (NinjaTrader's and TWS's counts only)


def c_line(m, contract):
    """The add-on's C line for ES (Market.on_contract: the roll, its message, the check marked done)."""
    async def run():
        m.on_contract("ES", contract)
        await asyncio.sleep(0.01)
    asyncio.run(run())


def test_without_tws_it_rolls_and_tws_says_later_it_was_wrong_so_it_goes_back(m):
    m.tws.up = False
    assert check(m) == "rolled" and m.nt.lines == ["K|ES|ES 03-27"]
    assert m.store.get_setting(rolls.CHECKS)["ES"]["tws"] == "unchecked"
    c_line(m, "ES 03-27")
    (title, text), = m.notes.sent
    assert title == "Contract roll" and "checked with TWS once it can" in text
    assert m.store.get_setting(rolls.CHECKS)["ES"]["done"] is True
    asyncio.run(m.rolls.recheck())   # still down: nothing
    assert m.nt.lines == ["K|ES|ES 03-27"] and m.tws.asked == []
    m.tws.up, m.tws.got = True, {"ES 12-26": 1_411_222, "ES 03-27": 1_333_444}
    asyncio.run(m.rolls.recheck())
    assert m.nt.lines == ["K|ES|ES 03-27", "K|ES|ES 12-26"]
    assert m.store.get_setting(rolls.CHECKS)["ES"]["tws"] == "wrong"
    title, text = m.notes.sent[1]
    opened = datetime(m.day.year, m.day.month, m.day.day, 17).strftime("%Y-%m-%d %H:%M")
    assert title == "Contract roll undone" and "goes back to ES 12-26 now" in text
    assert f'fix_roll ES --from "{opened}" --yes' in text
    assert "1411" not in text.replace(",", "") and "1333" not in text.replace(",", "")   # never TWS's numbers
    asyncio.run(m.rolls.recheck())   # done: not again
    assert len(m.nt.lines) == 2 and len(m.notes.sent) == 2


def test_found_wrong_a_day_later_it_stays_and_is_only_told(m, clock):
    m.tws.up = False
    check(m)
    c_line(m, "ES 03-27")
    clock(datetime(m.day.year, m.day.month, m.day.day, 17, 30, tzinfo=CT) + timedelta(days=1))   # the session after
    m.tws.up, m.tws.got = True, {"ES 12-26": 1_400_000, "ES 03-27": 1_300_000}
    asyncio.run(m.rolls.recheck())
    assert m.nt.lines == ["K|ES|ES 03-27"]   # never switched back mid-way through later sessions
    title, text = m.notes.sent[-1]
    assert title == "Contract roll was early" and "It stays on ES 03-27" in text


def test_a_roll_whose_c_line_never_came_is_never_undone(m):
    m.tws.up = False
    check(m)   # K written, but the add-on never rolled (a connection that was closing)
    m.tws.up, m.tws.got = True, {"ES 12-26": 1_400_000, "ES 03-27": 1_300_000}
    asyncio.run(m.rolls.recheck())
    assert m.store.get_setting(rolls.CHECKS)["ES"]["tws"] == "not rolled"
    assert m.nt.lines == ["K|ES|ES 03-27"] and m.notes.sent == [] and m.tws.asked == []


def test_with_the_add_on_gone_nothing_is_recorded(m):
    m.tws.got = {"ES 12-26": 900_000, "ES 03-27": 1_300_000}
    m.nt.send = lambda line: False
    assert check(m) == "the add-on is gone"
    assert m.store.get_setting(rolls.CHECKS) is None


def test_tws_that_cannot_say_while_connected_is_given_up_on(m):
    m.tws.up = False
    check(m)
    c_line(m, "ES 03-27")
    m.tws.up, m.tws.got = True, None   # a date with no daily bar (a holiday)
    for k in range(rolls.RECHECK_TRIES):
        asyncio.run(m.rolls.recheck())
    e = m.store.get_setting(rolls.CHECKS)["ES"]
    assert e["tws"] == "never" and e["tries"] == rolls.RECHECK_TRIES and len(m.tws.asked) == rolls.RECHECK_TRIES
    asyncio.run(m.rolls.recheck())
    assert len(m.tws.asked) == rolls.RECHECK_TRIES


def test_tws_agreeing_later_changes_nothing(m):
    m.tws.up = False
    check(m)
    c_line(m, "ES 03-27")
    m.tws.up, m.tws.got = True, {"ES 12-26": 900_000, "ES 03-27": 1_300_000}
    asyncio.run(m.rolls.recheck())
    assert m.nt.lines == ["K|ES|ES 03-27"] and [t for t, _ in m.notes.sent] == ["Contract roll"]
    assert m.store.get_setting(rolls.CHECKS)["ES"]["tws"] == "agreed later"


def test_a_recheck_keeps_another_futures_record_written_meanwhile(m):
    m.tws.up = False
    check(m)
    c_line(m, "ES 03-27")
    m.tws.up = True
    rty = {"from": "RTY 12-26", "to": "RTY 03-27", "date": m.day.isoformat(), "tws": "unchecked", "at": 1, "done": False}

    async def meanwhile(root, contracts, day):   # RTY's roll checked while TWS answers about ES
        m.rolls._put("RTY", rty)
        return {"ES 12-26": 900_000, "ES 03-27": 1_300_000}
    m.tws.day_volumes = meanwhile
    asyncio.run(m.rolls.recheck())
    got = m.store.get_setting(rolls.CHECKS)
    assert got["RTY"] == rty and got["ES"]["tws"] == "agreed later"


def test_a_wrong_roll_found_after_it_was_set_back_by_hand_only_tells(m):
    m.tws.up = False
    check(m)
    c_line(m, "ES 03-27")
    m.contracts["ES"] = "ES 12-26"   # set back in the app meanwhile
    m.tws.up, m.tws.got = True, {"ES 12-26": 1_400_000, "ES 03-27": 1_300_000}
    asyncio.run(m.rolls.recheck())
    assert m.nt.lines == ["K|ES|ES 03-27"]
    title, text = m.notes.sent[-1]
    assert title == "Contract roll was early" and "It is on ES 12-26 now" in text and "fix_roll ES" in text


def test_the_add_ons_u_line_is_read_and_asked_once(m, monkeypatch):
    got = []
    monkeypatch.setattr(m.rolls, "check", lambda *a: asyncio.sleep(0, got.append(a[1:])))
    feed = NinjaTraderFeed("127.0.0.1", 0, None)

    async def run():
        line = f"U|ES|ES DEC26|800000|ES MAR27|1200000|{m.day.isoformat()}\n".encode()
        feed._line(m, line)
        feed._line(m, line)   # (an add-on started again in the break asks again: once)
        feed._line(m, b"U|ES|ES DEC26|x|ES MAR27|1200000|2026-12-03\n")
        feed._line(m, b"U|ZZ|ZZ DEC26|1|ZZ MAR27|2|2026-12-03\n")
        await asyncio.sleep(0.01)
    asyncio.run(run())
    assert got == [("ES", "ES DEC26", 800000, "ES MAR27", 1200000, m.day)]
    assert feed.stats["bad_lines"] == 2


def test_next_open_after_a_roll():
    def ms(*a):
        return int(datetime(*a, tzinfo=CT).timestamp() * 1000)
    assert rolls.next_open(ms(2026, 12, 3, 16, 30)) == ms(2026, 12, 3, 17)   # Thursday's break
    assert rolls.next_open(ms(2026, 12, 4, 16, 30)) == ms(2026, 12, 6, 17)   # Friday after the close: Sunday
    assert rolls.next_open(ms(2026, 12, 5, 12, 0)) == ms(2026, 12, 6, 17)    # Saturday
    assert rolls.next_open(ms(2026, 12, 6, 16, 50)) == ms(2026, 12, 6, 17)   # Sunday before the open


def test_twss_daily_bars_give_each_contracts_volume():
    class Bar_:
        def __init__(self, d, v):
            self.date, self.volume = d, v

    class IB:
        def __init__(self):
            self.asked = []

        def isConnected(self):
            return True

        async def qualifyContractsAsync(self, c):
            self.asked.append(c.lastTradeDateOrContractMonth)
            return [c]

        async def reqHistoricalDataAsync(self, c, end, span, size, show, rth, formatDate=1, timeout=0):
            v = {"202612": 900000.0, "202703": 1300000.0}[c.lastTradeDateOrContractMonth]
            return [Bar_(date(2026, 12, 2), 1.0), Bar_(date(2026, 12, 3), v)]

    pytest.importorskip("ib_async")
    q = IBKRQuotes.__new__(IBKRQuotes)
    q.ib = IB()
    got = asyncio.run(q.day_volumes("ES", ["ES DEC26", "ES 03-27"], date(2026, 12, 3)))
    assert got == {"ES DEC26": 900000, "ES 03-27": 1300000} and q.ib.asked == ["202612", "202703"]
    assert asyncio.run(q.day_volumes("ES", ["ES DEC26", "ES 03-27"], date(2026, 12, 4))) is None   # no bar that day
    assert asyncio.run(q.day_volumes("ES", ["NQ DEC26"], date(2026, 12, 3))) is None
    assert IBKRQuotes.supports("ES") and not IBKRQuotes.supports("BTC")


def test_a_recheck_never_writes_over_a_newer_roll_of_the_same_future(m):
    """ES checked again (a later break's U) while TWS answers about its earlier roll: the newer record stays."""
    m.tws.up = False
    check(m)
    c_line(m, "ES 03-27")
    m.tws.up = True
    newer = {"from": "ES 03-27", "to": "ES 06-27", "date": m.day.isoformat(), "tws": "agreed", "at": 2, "done": True}

    async def meanwhile(root, contracts, day):
        m.rolls._put("ES", newer)
        return {"ES 12-26": 1_400_000, "ES 03-27": 1_300_000}
    m.tws.day_volumes = meanwhile
    asyncio.run(m.rolls.recheck())
    assert m.store.get_setting(rolls.CHECKS)["ES"] == newer
    assert m.nt.lines == ["K|ES|ES 03-27"] and [t for t, _ in m.notes.sent] == ["Contract roll"]   # nothing undone
