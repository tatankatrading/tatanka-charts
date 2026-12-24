"""The Headlines view's server side (headlines.py): reading feeds and Alpaca's news politely, storing each headline once,
settings, word alerts, the routes, the check command. The network is a stand-in here (httpx.MockTransport) and the clock is the test's own; the
headlines are invented."""
import asyncio
import dataclasses
import gzip
import json
import logging
import sqlite3
import threading
import time
from datetime import datetime

import httpx
import pytest
from test_review_fixes import build_market

from chartsrv import headline_rules as hr
from chartsrv import headlines as hl
from chartsrv.headline_rules import DAY, HOUR, MIN, SOURCES
from chartsrv.notify import Notifier
from chartsrv.sessions import CT

FED, BLS = SOURCES["fed_press"].url, SOURCES["bls"].url
MINE = "https://wire.example/feed?key=SECRETKEY"
PUBLIC = "93.184.216.34"


def ct(*a) -> int:
    return int(datetime(*a, tzinfo=CT).timestamp() * 1000)


NOW = ct(2026, 12, 9, 13, 3)


def when(ms) -> str:
    return datetime.fromtimestamp(ms / 1000, CT).strftime("%a, %d %b %Y %H:%M:%S %z")


def item(title, t=None, link="", guid="", summary=""):
    tag = lambda k, v: f"<{k}>{v}</{k}>" if v else ""   # noqa: E731
    return "<item>" + tag("title", title) + tag("link", link) + tag("guid", guid) + tag("description", summary) + \
        tag("pubDate", when(t) if isinstance(t, int) else t) + "</item>"


def rss(*items, title="Example Wire") -> bytes:
    return f"<?xml version='1.0'?><rss><channel><title>{title}</title>{''.join(items)}</channel></rss>".encode()


async def _parts(body, size=65_536):
    for i in range(0, len(body), size):
        yield body[i:i + size]


def answer(body=b"", status=200, chunks=None, **headers):
    """An answer as the network gives one: its body a stream, read raw."""
    return httpx.Response(status, headers={k.replace("_", "-"): v for k, v in headers.items()}, content=chunks or _parts(body))


class Web:
    """The sites: address (without its query, or with it) -> what it answers (bytes, a status, a function of the request)."""

    def __init__(self):
        self.pages, self.asked = {}, []

    async def __call__(self, req):
        self.asked.append(req)
        p = self.pages.get(str(req.url), self.pages.get(str(req.url).split("?")[0], 404))
        r = p(req) if callable(p) else p
        if asyncio.iscoroutine(r):
            r = await r
        return answer(status=r) if isinstance(r, int) else answer(r) if isinstance(r, bytes) else r

    def urls(self):
        return [str(r.url) for r in self.asked]


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def __call__(self):
        return self.t


def rig(tmp_path, monkeypatch, on=("fed_press",), clock=None, addresses=None, **env):
    """A market with a Headlines reading the stand-in sites; only the sources in `on` are on."""
    web, clock = Web(), clock or Clock()
    monkeypatch.setattr(hl, "now_ms", clock)
    monkeypatch.setattr(hl.random, "random", lambda: 0.0)

    async def lookup(self, host, port):
        got = (addresses or {}).get(host, [PUBLIC])
        if got is None:
            raise OSError("no such name")
        return got
    monkeypatch.setattr(hl.Reader, "lookup", lookup)
    m, _ = build_market(tmp_path, monkeypatch, http=httpx.AsyncClient(transport=httpx.MockTransport(web)), **env)
    m.notifier = Notifier(m.http, None, None)
    m.notifier.push = m.push
    m.heard = []
    m.broadcast = m.heard.append
    h = m.headlines
    h.put_settings({"sources": {k: k in on for k in SOURCES}})
    m.heard.clear()
    return m, h, web, clock


def online(m):
    """As outside the tests (their CHART_SYMBOLS_ONLINE=0 has nothing read by itself, and the settings say so)."""
    m.s = dataclasses.replace(m.s, symbols_online=True)


def rows(m, cols="title"):
    return [tuple(r) if "," in cols else r[0] for r in m.store.db.execute(f"SELECT {cols} FROM headlines ORDER BY t DESC, id DESC")]


# ---- storing ------------------------------------------------------------------------------------------------------------

def test_a_read_stores_and_an_unchanged_feed_is_not_read_again(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch)

    def fed(req):
        if req.headers.get("if-none-match") == '"v1"':
            return answer(status=304)
        return answer(rss(item("Fed holds", NOW - 3 * MIN, "https://www.federalreserve.gov/a"), item("Fed speaks", NOW - HOUR)),
                      etag='"v1"', last_modified="Wed, 09 Dec 2026 19:00:00 GMT")
    web.pages[FED] = fed

    async def go():
        assert await h.one_pass() == 2
        assert rows(m) == ["Fed holds", "Fed speaks"] and "if-none-match" not in web.asked[0].headers
        assert {"type": "headlines", "n": 2, "from": NOW - HOUR} in m.heard   # from: the oldest of them
        clock.t += 4 * MIN
        assert await h.one_pass() == 0 and len(web.asked) == 1   # not due yet
        clock.t += MIN
        assert await h.one_pass() == 0
        assert web.asked[1].headers["if-none-match"] == '"v1"' and web.asked[1].headers["if-modified-since"].endswith("GMT")
        assert h.state["fed_press"]["ok_at"] == clock.t and len(rows(m)) == 2 and m.heard[-1]["n"] == 2   # (nothing new: not said)
        with m.store.db:
            m.store.db.execute("DELETE FROM headlines")
        clock.t += 5 * MIN
        assert await h.one_pass() == 2   # none kept: all of it, not a 304
        assert "if-none-match" not in web.asked[2].headers
    asyncio.run(go())
    again = hl.Headlines(m)   # a restart: the state is kept, so it is no first read
    assert again.state["fed_press"]["ok_at"] == clock.t and again.due(clock.t) == [] and again.due(clock.t + 5 * MIN) == ["fed_press"]


def test_an_update_keeps_its_row_and_time(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch)
    web.pages[FED] = rss(item("CPI rises 0.3", NOW - 5 * MIN, "https://x.gov/a", "g1"))

    async def go():
        await h.one_pass()
        first = rows(m, "id,t,seen,updated")
        web.pages[FED] = rss(item("CPI rises 0.3%, core 0.2%", NOW - 4 * MIN, "https://x.gov/b", "g1", "Table A"))
        clock.t += 5 * MIN
        assert await h.one_pass() == 0
        assert rows(m, "id,t,seen,updated") == [(*first[0][:3], clock.t)]
        assert rows(m, "title,url,summary,title_key") == [("CPI rises 0.3%, core 0.2%", "https://x.gov/b", "Table A", "")]
    asyncio.run(go())


def test_two_months_on_one_link_are_two_headlines(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("bls",), clock=Clock(ct(2026, 11, 13, 7, 35)))
    h.cfg["keep_days"] = 30
    cpi = "https://www.bls.gov/cpi/"
    web.pages[BLS] = rss(item("CPI +0.2% in October", ct(2026, 11, 13, 7, 30), cpi, cpi))

    async def go():
        await h.one_pass()
        clock.t = ct(2026, 11, 13, 7, 41)
        web.pages[BLS] = rss(item("CPI +0.2% in October (corrected)", ct(2026, 11, 13, 7, 31), cpi, cpi))
        assert await h.one_pass() == 0
        clock.t = ct(2026, 12, 10, 7, 31)
        web.pages[BLS] = rss(item("CPI +0.3% in November", ct(2026, 12, 10, 7, 30), cpi, cpi))
        assert await h.one_pass() == 1
        assert rows(m) == ["CPI +0.3% in November", "CPI +0.2% in October (corrected)"]
        clock.t += 5 * MIN
        assert await h.one_pass() == 0
    asyncio.run(go())


def test_two_items_of_one_read_with_one_link_are_two(tmp_path, monkeypatch):
    m, h, web, _ = rig(tmp_path, monkeypatch, on=("bls",))
    ces = "https://www.bls.gov/ces/"
    web.pages[BLS] = rss(item("Payrolls +120,000", NOW - MIN, ces, ces), item("Unemployment rate 4.1%", NOW - MIN, ces, ces))
    assert asyncio.run(h.one_pass()) == 2 and sorted(rows(m)) == ["Payrolls +120,000", "Unemployment rate 4.1%"]


def test_a_feed_that_changes_its_guids_and_one_with_no_dates(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("fed_press", "bls"))
    web.pages[FED] = rss(item("Same story", NOW - HOUR, "https://x.gov/a?utm_source=1", "one"))
    web.pages[BLS] = rss(item("No date at all", None, "https://x.gov/n", "n1"))

    async def go():
        await h.one_pass()
        assert rows(m, "title,how,t") == [("No date at all", "day", NOW), ("Same story", "time", NOW - HOUR)]
        web.pages[FED] = rss(item("Same story", NOW - HOUR, "https://x.gov/a?utm_source=2", "two"))
        web.pages[BLS] = rss(item("Another", None, "https://x.gov/m", "n2"), item("No date at all", None, "https://x.gov/n", "other"))
        clock.t += 6 * MIN
        assert await h.one_pass() == 1
        assert rows(m, "title,how,t")[0] == ("Another", "seen", clock.t) and len(rows(m)) == 3   # first seen now, by a feed read 6 min ago
    asyncio.run(go())


def test_one_story_from_two_sources_is_one_row(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("fed_press", "bls"))
    long = "Federal Reserve Board announces its schedule for next year"
    web.pages[FED] = rss(item(long, NOW - HOUR, "https://x.gov/a", "f"))
    web.pages[BLS] = rss(item(long.upper() + "!", NOW - 30 * MIN, "https://other.gov/z", "b"), item("Other words", NOW - 20 * MIN, "http://www.x.gov/a/#t", "c"),
                         item("Fed up", NOW, "https://other.gov/y", "d"))

    async def go():
        assert await h.read("fed_press") == 1 and await h.read("bls") == 1
        assert rows(m, "title,source,also") == [("Fed up", "bls", "[]"), (long, "fed_press", '["bls"]')]   # by its title, then by its link
        clock.t += 6 * MIN
        await h.one_pass()
        assert len(rows(m)) == 2
        a = await h.answer("ES", 10, q="schedule")
        assert a["items"][0]["name"] == "Fed press releases" and a["items"][0]["also"] == ["BLS latest numbers"]
        assert [i["title"] for i in (await h.answer("", 10, source="bls"))["items"]] == ["Fed up", long]   # carried by it too
        h.put_settings({"sources": {"fed_press": False}})   # turned off: the story is still the BLS's
        assert [(i["title"], i["name"], i["also"]) for i in (await h.answer("", 10))["items"]] == [
            ("Fed up", "BLS latest numbers", []), (long, "BLS latest numbers", [])]
    asyncio.run(go())


def test_a_message_says_since_when_there_is_something_new(tmp_path, monkeypatch):
    """The charts ask only for the headlines from there on: none older may be new, or another than it was."""
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("fed_press", "bls"))
    title = "Federal Reserve Board announces its schedule for next year"
    web.pages[FED] = rss(item(title, NOW - 5 * HOUR, "https://x.gov/a", "f"), item("Old one", NOW - DAY, "https://x.gov/b", "g"))
    said = lambda: [(x["n"], x["from"]) for x in m.heard if x["type"] == "headlines"]   # noqa: E731

    async def go():
        await h.read("fed_press")
        assert said() == [(2, NOW - DAY)]
        web.pages[BLS] = rss(item("Prices rise", NOW - MIN), item("Prices rose", NOW - HOUR))
        await h.read("bls")
        assert said()[1:] == [(2, NOW - HOUR)]
        clock.t += 5 * MIN
        web.pages[FED] = rss(item(title + ", corrected", NOW - 5 * HOUR, "https://x.gov/a", "f"))   # a changed one alone is not said at once
        assert await h.read("fed_press") == 0 and len(said()) == 2
        web.pages[BLS] = rss(item("Prices fall", clock.t))
        await h.read("bls")
        assert said()[2:] == [(1, NOW - 5 * HOUR)]   # ...but with the next new one
        clock.t += 5 * MIN
        web.pages[FED] = rss(item("Prices rise and rise, the Board says", clock.t), item("Its schedule", clock.t - 9 * HOUR, "https://x.gov/a", "z"))
        await h.read("fed_press")
        assert said()[3:] == [(2, clock.t - 9 * HOUR)]
    asyncio.run(go())


def test_a_day_later_another_sources_same_title_is_news_again(tmp_path, monkeypatch):
    m, h, web, _ = rig(tmp_path, monkeypatch, on=("fed_press", "bls"))
    title = "Weekly report on money market funds"
    web.pages[FED], web.pages[BLS] = rss(item(title, NOW - 30 * HOUR)), rss(item(title, NOW - HOUR))
    asyncio.run(h.one_pass())
    assert rows(m) == [title, title]


# ---- keeping ----------------------------------------------------------------------------------------------------------------

def fill(m, n, t0=NOW, step=MIN, **over):
    base = {"source": "alpaca", "url": "", "summary": "", "tags": "[]", "how": "time", "updated": 0, "url_key": "", "title_key": "", "also": "[]"}
    with m.store.db:
        for i in range(n):
            r = {**base, "guid": f"g{i}", "title": f"Headline {i}", "t": t0 - i * step, "seen": t0 - i * step + 1, **over}
            m.store.db.execute(f"INSERT INTO headlines ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", tuple(r.values()))


def test_old_ones_go_and_are_not_stored_again_and_again(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("fed_press", "bls"))
    web.pages[FED] = rss(item("Eight days old", NOW - 8 * DAY), item("Six days old", NOW - 6 * DAY), item("Its date only", "2026-12-02"))
    web.pages[BLS] = rss(item("No date, always listed", None, "https://x.gov/n"), item("Put off", NOW + 20 * DAY, "https://x.gov/p"))

    async def go():
        await h.one_pass()
        assert set(rows(m)) == {"Six days old", "No date, always listed", "Put off"}
        clock.t += 7 * DAY + HOUR   # all are old now, and all still in their feeds
        for _ in range(3):
            clock.t += HOUR
            await h.one_pass()
            assert rows(m) == []
        web.pages[BLS] = rss(item("No date, always listed", None, "https://x.gov/n"), item("Fresh", None, "https://x.gov/f"))
        clock.t += 5 * MIN
        await h.one_pass()
        assert rows(m, "title,how") == [("Fresh", "seen")]
        web.pages[BLS] = rss(item("Fresh", None, "https://x.gov/f"))
        clock.t += 5 * MIN
        await h.one_pass()
        assert h.state["bls"]["known"] == []   # what a feed lists no more is forgotten
    asyncio.run(go())


def test_pruning_by_days_and_by_rows(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=())
    fill(m, 2500, step=10 * MIN)   # 17 days of them
    h.cfg["keep_days"] = 14
    asyncio.run(h.prune(NOW))
    assert len(rows(m)) == 14 * 144 + 1
    h.put_settings({"keep_days": 3})
    assert h.next_prune == 0
    asyncio.run(h.upkeep(NOW))
    assert len(rows(m)) == 3 * 144 + 1
    monkeypatch.setattr(hl, "MAX_ROWS", 100)
    asyncio.run(h.prune(NOW))
    assert rows(m)[-1] == "Headline 99" and len(rows(m)) == 100
    assert h.cut(NOW) == NOW - 99 * 10 * MIN   # full: nothing older is taken in
    fill(m, 3, source="u7")   # of a feed there is no more
    asyncio.run(h.prune(NOW))
    assert len(rows(m)) == 100


def test_no_write_is_by_another_connection_and_none_holds_the_loop_long(tmp_path, monkeypatch):
    """app.watch_db restarts the server when another connection commits."""
    m, h, web, clock = rig(tmp_path, monkeypatch)
    web.pages[FED] = rss(*(item(f"Headline number {i} of a long list of them", NOW - i * MIN, f"https://x.gov/{i}") for i in range(200)))
    seen = m.store.data_version()
    sizes, real = [], h._keep
    monkeypatch.setattr(h, "_keep", lambda *a: (sizes.append(m.store.db.in_transaction), real(*a))[1])

    async def go():
        await h.one_pass()
        await h.answer("ES", 100)
        await h.settings("ES")
        await h.prune(NOW + 30 * DAY)
        h.put_settings({"alert": True})
        h.save_state()
    asyncio.run(go())
    assert m.store.data_version() == seen and sizes.count(False) == 200 // hl.BATCH   # a transaction every 50 rows


# ---- settings -----------------------------------------------------------------------------------------------------------------

def test_settings_and_their_limits(tmp_path, monkeypatch):
    m, h, _, _ = rig(tmp_path, monkeypatch)
    h.cfg = {**hl.DEFAULTS}
    h.put_settings({"words": ["Fed", "tariff"], "quiet_words": ["tariff", "gone"], "from": "17:00", "to": "16:00", "hide": ["price target"],
                    "keep_days": 14, "contact": " me@example.com ", "alert": 1, "sources": {"sec_press": True, "bls": True}})
    c = h.cfg
    assert (c["words"], c["quiet_words"], c["from"], c["to"], c["hide"]) == (["Fed", "tariff"], ["tariff"], "17:00", "16:00", ["price target"])
    assert (c["keep_days"], c["contact"], c["alert"], c["sources"]) == (14, "me@example.com", True, {"sec_press": True})   # only what differs
    h.put_settings({"words": ["FED", "CPI"]})
    assert h.cfg["quiet_words"] == []
    h.put_settings({"charts": {"ES": {"words": ["Waller"], "big": False}}})
    h.put_settings({"charts": {"ES": {"words": []}, "CL": {"words": ["rig count"]}}})   # none: back to the starting words
    assert h.cfg["charts"] == {"ES": {"big": False}, "CL": {"words": ["rig count"]}} and h.topic("ES").big is False
    h.put_settings({"charts": {"ES": {"big": True}, "CL": {"words": list(hr.TOPICS["CL"][0])}}})
    assert h.cfg["charts"] == {}
    before = h.cfg
    for bad in ({"words": ["a"]}, {"words": "Fed"}, {"from": "24:00"}, {"to": 5}, {"keep_days": 5}, {"keep_days": True}, {"contact": "a(b)"},
                {"contact": "a;b"}, {"contact": "x" * 101}, {"contact": "a\nb"}, {"contact": "é"}, {"sources": {"nope": True}}, {"sources": []},
                {"charts": {"<b>": {}}}, {"charts": {"ES": 5}}, {"charts": {"ES": {"words": ["*"]}}}, {"hide": [1]}, {"quiet_words": 3}, []):
        with pytest.raises(ValueError):
            h.put_settings(bad)
    assert h.cfg == before and hl.Headlines(m).cfg == before   # kept across a restart
    assert m.heard[-1] == {"type": "headlines", "n": 0}


def test_saved_settings_that_no_longer_pass_are_left_out_one_by_one(tmp_path, monkeypatch, caplog):
    m, _, _, _ = rig(tmp_path, monkeypatch)
    m.store.set_setting(hl.SETTING, {"words": ["x"], "keep_days": 30, "sources": {"gone": True, "bls": False}, "feeds": [{"id": "u1"}], "from": None})
    c = hl.Headlines(m).cfg
    assert c == {**hl.DEFAULTS, "keep_days": 30, "sources": {"bls": False}}
    for odd in ([], "x", None, 5):
        m.store.set_setting(hl.SETTING, odd)
        m.store.set_setting(hl.STATE, odd)
        assert hl.Headlines(m).cfg == hl.DEFAULTS


def test_the_two_counts_of_a_chart(tmp_path, monkeypatch):
    m, h, _, _ = rig(tmp_path, monkeypatch, on=("alpaca", "fed_press"))
    made = [("Federal Reserve Board announces approval", [], "fed_press", 1), ("Trump delays tariffs", [], "alpaca", 2), ("CPI rises", [], "alpaca", 3),
            ("Big funds rebalance", ["SPY", "X", "Y"], "alpaca", 4),                                            # 4 without
            ("Nvidia unveils a new chip", ["NVDA"], "alpaca", 5), ("Eli Lilly wins approval", [], "alpaca", 6), ("Chip demand", ["AVGO"], "alpaca", 7),   # 3 more with
            ("Acme rises", ["ACME"], "alpaca", 8), ("OPEC+ agrees", ["USO"], "alpaca", 9), ("10 stocks", ["NVDA", *"ABCDEFGHI"], "alpaca", 10),
            ("Fed price target raised", [], "alpaca", 11), ("Fed holds", [], "alpaca", 25 * 60)]               # one never shown, one a day old
    for i, (title, tags, src, mins) in enumerate(made):
        fill(m, 1, t0=NOW - mins * MIN, title=title, tags=json.dumps(tags), source=src, guid=f"x{i}")
    h.put_settings({"hide": ["price target"]})

    async def go():
        for big in (True, False):   # whatever the tick says now
            h.put_settings({"charts": {"ES": {"big": big}}})
            s = await h.settings("ES")
            assert s["chart"]["day"] == {"without": 4, "with": 7} and (s["chart"]["topic"], s["chart"]["big"]) == ("ES", big)
        assert (await h.settings("ZC1!"))["chart"] is None
        assert (await h.settings("CL"))["chart"]["big"] is None   # it has no big companies to choose
    asyncio.run(go())


# ---- fetching -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("status, headers, mins, said", [
    (500, {}, (10, 20, 40, 80, 160, 320, 360, 360), "No answer (HTTP 500): next try 13:13 CT"),
    (429, {}, (10, 20), "Asked to wait: next try 13:13 CT"),
    (429, {"retry_after": "1020"}, (17, 17), "Asked to wait: next try 13:20 CT"),
    (503, {"retry_after": "5"}, (1, 1), "Asked to wait: next try 13:04 CT"),
    (503, {"retry_after": "Wed, 09 Dec 2026 19:33:00 GMT"}, (30, 25), "Asked to wait: next try 13:33 CT"),
    (403, {}, (360, 360), "Refused (HTTP 403): next try 19:03 CT. This site may want a contact address (below)"),
    (404, {}, (1440, 1440), "Not found at its address (HTTP 404)"),
])
def test_how_long_a_failing_source_is_left_alone(tmp_path, monkeypatch, status, headers, mins, said):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("fed_press", "bls"))
    web.pages[FED], web.pages[BLS] = (lambda req: answer(status=status, **headers)), rss(item("The BLS goes on", NOW))

    async def go():
        for i, wait in enumerate(mins):
            before = sum(u == FED for u in web.urls())
            await h.one_pass()
            assert sum(u == FED for u in web.urls()) == before + 1
            st = h.state["fed_press"]
            if i == 0:
                assert st["said"] == said and rows(m) == ["The BLS goes on"]   # one down, the other read
                a = await h.answer("", 10)
                assert (a["failing"], a["read_at"], a["idle"]) == (1, clock.t, "offline")   # (the tests' CHART_SYMBOLS_ONLINE=0)
            assert st["fails"] == i + 1
            if status == 503 and "GMT" in str(headers):
                assert st["next_at"] == max(ct(2026, 12, 9, 13, 33), clock.t + MIN)
                return
            assert st["next_at"] == clock.t + wait * MIN, i
            clock.t = st["next_at"] - 1
            assert "fed_press" not in h.due(clock.t)
            clock.t += 1
        web.pages[FED] = rss(item("Back again", NOW))
        await h.one_pass()
        assert h.state["fed_press"]["fails"] == 0 and h.state["fed_press"]["next_at"] == clock.t + 5 * MIN
    asyncio.run(go())


def test_a_feed_that_broke_off_says_so_until_it_is_whole(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch)
    online(m)
    good = [item(f"Release number {i}", NOW - i * HOUR, f"https://x.gov/{i}") for i in range(30)]
    body = [rss(*good[:2], "<item><title>x</titel></item>", *good[2:])]
    web.pages[FED] = lambda req: answer(status=304) if req.headers.get("if-none-match") == '"1"' and len(rows(m)) == 30 else answer(body[0], etag='"1"')

    async def go():
        async def fed():
            return next((x["state"], x["said"]) for x in (await h.settings())["sources"] if x["id"] == "fed_press")
        await h.one_pass()
        assert len(rows(m)) == 2 and await fed() == ("part", "read 13:03 CT; cut off or broken at line 1: 2 headlines read")
        clock.t += 5 * MIN
        await h.one_pass()   # read whole again, not asked whether it changed
        assert "if-none-match" not in web.asked[-1].headers and await fed() == ("part", "read 13:08 CT; cut off or broken at line 1: 2 headlines read")
        body[0] = rss(*good).replace(b"Release number 3<", b"The Fed\x92s \x93dots\x94<")   # one bad byte is no break
        clock.t += 5 * MIN
        await h.one_pass()
        assert len(rows(m)) == 30 and "The Fed\u2019s \u201cdots\u201d" in rows(m) and await fed() == ("ok", "read 13:13 CT")
        clock.t += 5 * MIN
        await h.one_pass()
        assert web.asked[-1].headers["if-none-match"] == '"1"' and await fed() == ("ok", "read 13:18 CT")
    asyncio.run(go())


def test_what_is_no_feed_is_said_and_tried_later(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch)
    for page, said in ((b"<!doctype html><html></html>", "That address is a web page, not a feed: next try 13:13 CT"),
                       (b"{}", "Not a feed (no XML): next try 13:13 CT"), (answer(b"x", content_encoding="br"), "Packed in a way this does not read (br): next try 13:13 CT"),
                       (answer(b"not gzip", content_encoding="gzip"), "Broken: what it sent does not unpack: next try 13:13 CT")):
        web.pages[FED] = page
        h.state.clear()
        asyncio.run(h.one_pass())
        assert h.state["fed_press"]["said"] == said and rows(m) == []

    def boom(req):
        raise httpx.ConnectError("https://wire.example/feed?key=SECRETKEY")
    web.pages[FED] = boom
    h.state.clear()
    asyncio.run(h.one_pass())
    assert h.state["fed_press"]["said"] == "No answer: next try 13:13 CT"


def test_a_full_disk_loses_nothing(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch)
    web.pages[FED] = lambda req: answer(rss(item("Fed holds", NOW)), etag='"v1"')
    monkeypatch.setattr(h, "_keep", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("database or disk is full")))

    async def go():
        await h.one_pass()
        assert not h.state["fed_press"].get("etag") and "could not be written" in h.state["fed_press"]["said"]
        monkeypatch.undo()
        monkeypatch.setattr(hl, "now_ms", clock)
        clock.t += HOUR
        assert await h.one_pass() == 1
    asyncio.run(go())


def test_never_two_reads_of_one_source_at_once_and_three_sources_at_a_time(tmp_path, monkeypatch):
    on = ("fed_press", "fed_speeches", "bls", "bea", "eia_press")
    m, h, web, clock = rig(tmp_path, monkeypatch, on=on)
    now, most, twice = [], [], []

    async def slow(req):
        twice.extend(u for u in now if u == str(req.url))
        now.append(str(req.url))
        most.append(len(now))
        await asyncio.sleep(0.01)
        now.remove(str(req.url))
        return rss()
    for k in on:
        web.pages[SOURCES[k].url] = slow

    async def go():
        await asyncio.gather(h.one_pass(), h.one_pass(), h.read("bls"))
    asyncio.run(go())
    assert len(web.asked) >= len(on)   # (two passes and a read at once here; the loop runs one)
    asyncio.run(h.one_pass())
    most.clear(), web.asked.clear()
    clock.t += HOUR
    asyncio.run(h.one_pass())
    assert len(web.asked) == len(on) and max(most) == 3 and twice == []


def test_a_big_answer_and_one_that_unpacks_to_gigabytes_are_cut(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, CHART_WORKERS="0")
    sent = []

    async def endless(first):
        yield first
        while len(sent) < 1000:
            sent.append(1)
            yield b" " * 65_536
    head = b"<rss><channel>" + item("Kept", NOW).encode()
    web.pages[FED] = lambda req: answer(chunks=endless(head))
    t0 = time.perf_counter()
    asyncio.run(h.one_pass())
    assert rows(m) == ["Kept"] and len(sent) < 40   # about 2 MB read of 64
    assert h.state["fed_press"]["said"].startswith("read 13:03 CT; cut off or broken at line 1: 1 headline read")
    bomb = gzip.compress(head + b" " * 300_000_000, 1)
    monkeypatch.setattr(hr, "clean_text", (lambda real: lambda s, most=300: real(s, most))(hr.clean_text))
    for body in (bomb, gzip.compress(rss(item("Packed", NOW + MIN)))):
        web.pages[FED] = lambda req, body=body: answer(body, content_encoding="gzip")
        clock.t += HOUR
        asyncio.run(h.one_pass())
        assert h.state["fed_press"]["fails"] == 0
    assert rows(m) == ["Packed", "Kept"] and time.perf_counter() - t0 < 10
    assert all(r.headers["accept-encoding"] == "gzip" for r in web.asked)


def test_a_feed_over_64_kb_is_parsed_in_a_worker_process(tmp_path, monkeypatch):
    m, h, web, _ = rig(tmp_path, monkeypatch)
    jobs = []

    async def run(kind, fn, *args):
        jobs.append((kind, fn.__name__))
        return fn(*args)
    monkeypatch.setattr(hl.workers, "run", run)
    web.pages[FED] = rss(*(item(f"Headline {i}", NOW - i * MIN, summary="x" * 900) for i in range(100)))
    assert asyncio.run(h.one_pass()) == 100 and jobs == [("study", "feed_items")]


def test_redirects(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, addresses={"inside.example": ["10.0.0.9"]})
    h.cfg["contact"] = "me@example.com"
    to = lambda u, s=302: lambda req: answer(status=s, location=u)   # noqa: E731
    web.pages[FED] = to("/feeds/new.xml", 301)
    web.pages["https://www.federalreserve.gov/feeds/new.xml"] = to("https://cdn.example/fed.xml")
    web.pages["https://cdn.example/fed.xml"] = rss(item("Moved", NOW, "/a"))

    async def go(said=None):
        h.state.clear()
        web.asked.clear()
        await h.one_pass()
        assert said is None or h.state["fed_press"]["said"].startswith(said), h.state["fed_press"]
    asyncio.run(go())
    assert rows(m, "title,url") == [("Moved", "https://cdn.example/a")]
    assert ["me@example.com" in r.headers["user-agent"] for r in web.asked] == [True, True, False]   # named to the Fed's own site only
    for url, said in (("https://inside.example/x", "That address is not on the public internet"), ("javascript:alert(1)", "No answer"),   # (httpx refuses it itself)
                      ("https://u:p@cdn.example/x", "Sent on to an address that is none"), (FED, "Sent on too many times")):
        web.pages[FED] = to(url)
        asyncio.run(go(said))
        assert not any("inside" in u for u in web.urls()) and len(web.asked) <= 4


PRIVATE = {"127.0.0.1": ["127.0.0.1"], "192.168.1.5": ["192.168.1.5"], "100.64.0.1": ["100.64.0.1"], "host.docker.internal": ["192.168.65.254"],
           "localhost": ["::1", "127.0.0.1"], "two.example": [PUBLIC, "10.1.2.3"], "six.example": ["::ffff:127.0.0.1"], "link.example": ["fe80::1%eth0"],
           "none.example": None, "tail.example": ["fd7a:115c:a1e0::1"], "moved.example": [PUBLIC]}


@pytest.mark.parametrize("url, why", [
    *((f"http://{x}/feed", "That address is not on the public internet") for x in
      ("127.0.0.1:8800", "192.168.1.5", "100.64.0.1", "host.docker.internal", "localhost", "two.example", "six.example", "link.example", "tail.example")),
    ("https://moved.example/feed", "That address is not on the public internet"), ("https://none.example/feed", "No answer from none.example"),
    ("javascript:alert(1)", "Not an address (http or https)"), ("file:///etc/passwd", "Not an address (http or https)"), ("", "Not an address (http or https)"),
    ("https://u:p@x.example/", "Not an address (http or https)"), (None, "Not an address (http or https)"), (FED, "Already in the list"),
    ("https://page.example/", "That address is a web page, not a feed"), ("https://down.example/", "down.example: no answer (HTTP 500)"),
    ("https://shut.example/", "shut.example: refused (HTTP 403)"), ("https://gone.example/", "gone.example: not found at its address (HTTP 404)"),
])
def test_a_feed_that_cannot_be_added(tmp_path, monkeypatch, url, why):
    """Never one inside the house: this PC, its network, Docker's or the tailnet."""
    m, h, web, _ = rig(tmp_path, monkeypatch, addresses=PRIVATE)
    web.pages.update({"https://page.example/": b"<html></html>", "https://down.example/": 500, "https://shut.example/": 403,
                      "https://moved.example/feed": lambda req: answer(status=302, location="http://192.168.1.5/feed")})
    with pytest.raises(ValueError) as e:
        asyncio.run(h.add_feed(url))
    assert str(e.value) == why and h.cfg["feeds"] == []
    if "public internet" in why:
        assert web.urls() in ([], ["https://moved.example/feed"])


def test_a_feed_of_the_traders_own(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    m, h, web, clock = rig(tmp_path, monkeypatch)
    h.cfg["contact"] = "me@example.com"
    web.pages[FED] = rss()
    web.pages["https://wire.example/feed"] = rss(item("New", NOW - MIN), item("Older", NOW - HOUR), item("Old", NOW - 2 * HOUR), item("Too old", NOW - 9 * DAY))

    async def go():
        got = await h.add_feed(MINE.removeprefix("https://"))   # typed without https://
        assert got["feed"] == {"id": "u1", "name": "Example Wire", "url": MINE, "every": 15, "on": True}
        assert (got["kept"], got["found"], got["sample"]) == (3, 4, ["New", "Older", "Old"])
        with pytest.raises(ValueError, match="Already in the list"):
            await h.add_feed(MINE)
        assert await h.one_pass() == 0
        clock.t += 15 * MIN
        web.pages["https://wire.example/feed"] = rss(item("Newest", NOW + MIN))
        assert await h.one_pass() == 1 and h.put_feed("u1", {"name": "Wire", "every": 60})["every"] == 60
        assert h.state["u1"]["next_at"] == clock.t + 60 * MIN
        online(m)
        s = await h.settings()
        mine = [x for x in s["sources"] if x["mine"]]
        assert mine == [{"id": "u1", "name": "Wire", "on": True, "official": False, "mine": True, "every": 60, "state": "ok", "said": "read 13:18 CT",
                         "kept": 4, "url": MINE}] and not any("url" in x for x in s["sources"] if not x["mine"])
        assert "feeds" not in s["settings"]
        for bad in ({"name": ""}, {"every": 7}, {"every": True}):
            with pytest.raises(ValueError):
                h.put_feed("u1", bad)
        h.put_feed("u1", {"on": False})
        assert (await h.answer("", 10))["items"] == [] and "u1" not in h.due(clock.t + DAY)
        h.remove_feed("u1")
        assert rows(m) == [] and "u1" not in m.store.get_setting(hl.STATE)
        with pytest.raises(KeyError):
            h.remove_feed("u1")
        assert (await h.add_feed(MINE))["feed"]["id"] == "u2"   # never one a feed had before
        monkeypatch.setattr(hl, "FEEDS_MAX", 1)
        with pytest.raises(ValueError, match="1 feeds at most"):
            await h.add_feed("https://more.example/")
    asyncio.run(go())
    # (httpx's own INFO lines print addresses: app.py turns them off)
    assert not any("SECRETKEY" in r.getMessage() for r in caplog.records if r.name != "httpx")
    assert "me@example.com" not in " ".join(r.headers["user-agent"] for r in web.asked if r.url.host == "wire.example")


FOMC = "Federal Reserve issues FOMC statement"


@pytest.mark.parametrize("how", ["removed", "gone with a restored backup"])
def test_a_removed_feed_leaves_the_stories_others_carry(tmp_path, monkeypatch, how):
    """A story two sources carry is one row, the first one's. That source gone, it is the other's: neither a feed that did
    not change (304) nor Alpaca, asked for what is new only, would bring it again."""
    m, h, web, clock, _ = alert_rig(tmp_path, monkeypatch, discord=False, on=("fed_press", "alpaca"), ALPACA_KEY_ID="KEY1", ALPACA_SECRET="SECRET1")
    long = "Trump delays tariffs on Canada until the end of March"
    al = web.pages[ALPACA] = Alpaca([article(1, NOW - HOUR, "Another story, of Alpaca's only")])
    h.state.pop("alpaca")   # (not there yet at the rig's first read)
    web.pages["https://wire.example/feed"] = rss()

    async def go():
        await h.add_feed(MINE, every=5)
        await passed(h)
        t = clock.t
        clock.t += 5 * MIN
        web.pages["https://wire.example/feed"] = rss(item(long, t, "https://wire.example/1"), item(FOMC, t + MIN, "https://www.federalreserve.gov/fomc"),
                                                     item("Fed story of the wire's own", t + 2 * MIN))
        await passed(h)
        web.pages[FED] = lambda req: answer(status=304) if req.headers.get("if-none-match") else answer(
            rss(item(FOMC, t + MIN, "https://www.federalreserve.gov/fomc"), item("Older", t - DAY)), etag='"1"')
        al.stories.append(article(6, t + 3 * MIN, long))
        clock.t += 5 * MIN
        await passed(h)
        mine = [(FOMC, "u1", '["fed_press"]'), (long, "u1", '["alpaca"]')]
        assert [r for r in rows(m, "title,source,also") if r[1] == "u1"][1:] == mine
        ids, sent = dict(rows(m, "title,id")), list(m.push.sent)
        assert len(sent) == 1 and h.waiting == []
        h.waiting = [{"id": ids[x], "t": t, "how": "time", "title": x, "source": "u1", "word": "Fed"} for x in ("Fed story of the wire's own", long)]
        if how == "removed":
            h.remove_feed("u1")
        else:
            h.cfg["feeds"] = []
            await h.prune(clock.t)
        assert [(x["id"], x["source"]) for x in h.waiting] == [(ids[long], "alpaca")]   # one still to be sent is sent
        h.waiting.clear()
        now = [(FOMC, "fed_press", "[]"), (long, "alpaca", "[]")]
        assert [r for r in rows(m, "title,source,also") if r[0] in (long, FOMC)] == now and "Fed story of the wire's own" not in rows(m)
        for i in range(4):   # both read on: the same rows, not new ones, and no second alert
            clock.t += 5 * MIN
            al.stories.append(article(20 + i, clock.t - MIN))
            await passed(h)
        assert [r for r in rows(m, "title,source,also") if r[0] in (long, FOMC)] == now and m.push.sent == sent
        assert (ids[long], ids[FOMC]) == (dict(rows(m, "title,id"))[long], dict(rows(m, "title,id"))[FOMC])
        assert "Story 23 & more" in rows(m)   # (its own time said nothing about how far Alpaca is read)
        al.stories[1] = article(6, t + 3 * MIN, long + ", corrected", clock.t)   # known by its own name from now on
        clock.t += MIN
        await passed(h)
        web.pages[FED] = rss(item(FOMC + " (updated)", t + MIN, "https://www.federalreserve.gov/fomc"))
        clock.t += 5 * MIN
        await passed(h)
        got = {t: i for t, i in rows(m, "title,id") if t.startswith((long, FOMC))}
        assert got == {long + ", corrected": ids[long], FOMC + " (updated)": ids[FOMC]} and m.push.sent == sent
    asyncio.run(go())


def test_a_feed_removed_while_it_is_read_leaves_nothing(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=())
    page = rss(*(item(f"Headline {i}", NOW - i * MIN) for i in range(120)))
    web.pages["https://wire.example/feed"] = page

    async def go():
        await h.add_feed(MINE)
        h.remove_feed("u1")
        await h.add_feed(MINE)
        with m.store.db:
            m.store.db.execute("DELETE FROM headlines")

        async def slow(req):
            await asyncio.sleep(0.02)
            return page
        web.pages["https://wire.example/feed"] = slow
        t = asyncio.create_task(h.read("u2"))
        await asyncio.sleep(0.01)
        h.remove_feed("u2")
        await t
        assert rows(m) == [] and h.cfg["feeds"] == []
    asyncio.run(go())


# ---- Alpaca --------------------------------------------------------------------------------------------------------------------

ALPACA = SOURCES["alpaca"].url


def iso(t):
    return datetime.fromtimestamp(t / 1000, CT).isoformat()


def article(i, t, title=None, updated=None, symbols=()):
    return {"id": i, "headline": title or f"Story {i} &amp; more", "summary": "", "created_at": iso(t), "updated_at": iso(updated or t),
            "url": f"https://www.benzinga.com/{i}", "symbols": list(symbols), "source": "benzinga", "images": [], "content": ""}


class Alpaca:
    """Its news endpoint: newest first, 50 a page, from `start` on."""

    def __init__(self, stories):
        self.stories, self.keys, self.fail_page = stories, {("KEY1", "SECRET1")}, None

    def __call__(self, req):
        q = dict(req.url.params)
        if (req.headers.get("apca-api-key-id"), req.headers.get("apca-api-secret-key")) not in self.keys:
            return answer(b'{"message": "forbidden."}', 401)
        assert q["limit"] == "50" and q["sort"] == "desc" and q["include_content"] == "false" and q["start"].endswith("Z")
        page = int(q.get("page_token") or 0)
        if page == self.fail_page:
            return answer(status=500)
        got = [s for s in sorted(self.stories, key=lambda s: s["updated_at"], reverse=True)
               if hr.ts_ms(s["updated_at"]) >= hr.ts_ms(q["start"])]
        more = str(page + 1) if len(got) > (page + 1) * 50 else None
        return answer(json.dumps({"news": got[page * 50:(page + 1) * 50], "next_page_token": more}).encode())


def test_alpacas_news(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("alpaca",), ALPACA_KEY_ID="KEY1", ALPACA_SECRET="SECRET1")
    al = web.pages[ALPACA] = Alpaca([article(i, NOW - i * 10 * MIN, symbols=["SPY"]) for i in range(1, 121)])   # 20 hours

    async def go():
        assert await h.one_pass() == 120 and len(web.asked) == 3
        assert rows(m, "title,url,tags,how")[0] == ("Story 1 & more", "https://www.benzinga.com/1", '["SPY"]', "time")
        assert web.asked[0].url.params["start"] == "2026-12-08T19:03:00Z"   # a day back at first
        clock.t += MIN
        al.stories += [article(200, clock.t - 20_000), article(1, NOW - 10 * MIN, "Story 1, corrected", clock.t - 10_000)]
        web.asked.clear()
        assert await h.one_pass() == 1 and len(web.asked) == 1
        assert rows(m)[:2] == ["Story 200 & more", "Story 1, corrected"] and len(rows(m)) == 121
        clock.t += MIN
        assert await h.one_pass() == 0 and web.asked[-1].url.params["start"] == "2026-12-09T19:01:50Z"   # the last change, less 2 minutes
        clock.t += 5 * DAY   # the PC slept: three days back, ten pages at most
        al.stories = [article(1000 + i, clock.t - i * MIN) for i in range(5000)]
        web.asked.clear()
        assert await h.one_pass() == 500 and len(web.asked) == 10 and h.state["alpaca"]["back"] == 0
    asyncio.run(go())
    assert {r.url.host for r in web.asked} == {"data.alpaca.markets"}


def test_an_update_stamped_ahead_does_not_stop_alpacas_news(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("alpaca",), ALPACA_KEY_ID="KEY1", ALPACA_SECRET="SECRET1")
    al = web.pages[ALPACA] = Alpaca([article(1, NOW - 5 * MIN, updated=NOW + 6 * HOUR)])

    async def go():
        nonlocal h
        for i in range(6):
            assert await h.one_pass() == 1, i
            clock.t += 30 * MIN
            al.stories.append(article(10 + i, clock.t - MIN))
            assert hr.ts_ms(web.asked[-1].url.params["start"]) < clock.t
            if i == 3:
                h = hl.Headlines(m)   # a restart: how far it is read comes from the rows
                h.cfg = {**h.cfg}
        with m.store.db:
            m.store.db.execute("UPDATE headlines SET updated=?", (clock.t + DAY,))   # a database from before
        h = hl.Headlines(m)
        assert await h.one_pass() == 1
        al.stories.append(article(20, clock.t + MIN))
        clock.t += HOUR   # the server was off
        h = hl.Headlines(m)
        assert await h.one_pass() == 1
    asyncio.run(go())


def test_a_page_of_alpacas_that_fails_is_asked_for_again(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("alpaca",), ALPACA_KEY_ID="KEY1", ALPACA_SECRET="SECRET1")
    al = web.pages[ALPACA] = Alpaca([article(i, NOW - i * 10 * MIN) for i in range(1, 121)])
    al.fail_page = 1

    async def go():
        await h.one_pass()
        assert len(rows(m)) == 50 and h.state["alpaca"]["said"] == "No answer (HTTP 500): next try 13:05 CT"
        al.fail_page = None
        clock.t += 2 * MIN
        h2 = hl.Headlines(m)   # (a restart in between)
        h2.cfg = h.cfg
        # the first page has nothing new, and yet the rest is asked for
        assert await h2.one_pass() == 70 and len(rows(m)) == 120
    asyncio.run(go())


def test_alpacas_keys(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("alpaca", "fed_press"))
    al = web.pages[ALPACA] = Alpaca([article(1, NOW)])
    web.pages[FED] = lambda req: answer(status=302, location="https://elsewhere.example/feed")
    web.pages["https://elsewhere.example/feed"] = rss()

    async def go():
        await h.one_pass()
        assert ALPACA not in str(web.urls()) and (await h.answer("", 5))["keys"] is False   # none: nothing asked
        said = {x["id"]: (x["state"], x["said"]) for x in (await h.settings())["sources"]}
        assert said["alpaca"] == ("keys", "Needs Alpaca's keys (Connections > Quotes > Alpaca)")
        m.connections.put("alpaca", {"alpaca_key_id": "BADKEY22", "alpaca_secret": "BADSECRET22"})
        m.s = m.connections.effective()
        await h.one_pass()
        online(m)
        x = (await h.settings())["sources"][0]
        assert (x["state"], x["said"]) == ("error", "Alpaca refused the keys (Connections > Quotes > Alpaca)")
        n = len(web.asked)
        clock.t += 20 * MIN
        await h.read("fed_press")
        assert h.due(clock.t) == [] and len(web.asked) == n + 2   # not asked again with the same keys
        al.keys = {("GOODKEY33", "GOODSECRET33")}
        m.connections.put("alpaca", {"alpaca_key_id": "GOODKEY33", "alpaca_secret": "GOODSECRET33"})
        m.s = m.connections.effective()
        online(m)
        assert (await h.settings())["sources"][0]["said"] == "not read yet with these keys"
        assert h.due(clock.t) == ["alpaca"] and await h.one_pass() == 1
    asyncio.run(go())
    for r in web.asked:
        assert ("apca-api-key-id" in r.headers) == (r.url.host == "data.alpaca.markets")


def test_alpacas_answer_sent_on_elsewhere_is_not_followed(tmp_path, monkeypatch):
    m, h, web, _ = rig(tmp_path, monkeypatch, on=("alpaca",), ALPACA_KEY_ID="KEY1", ALPACA_SECRET="SECRET1")
    web.pages[ALPACA] = lambda req: answer(status=302, location="https://evil.example/")
    asyncio.run(h.one_pass())
    assert len(web.asked) == 1 and h.state["alpaca"]["fails"] == 1
    web.pages[ALPACA] = b"<html>not json"
    h.state.clear()
    asyncio.run(h.one_pass())
    assert h.state["alpaca"]["said"] == "No answer that can be read: next try 13:05 CT"


def test_the_reader_says_what_it_is_and_names_the_contact_to_official_sites_only(tmp_path, monkeypatch):
    on = tuple(SOURCES)
    m, h, web, _ = rig(tmp_path, monkeypatch, on=on, ALPACA_KEY_ID="KEY1", ALPACA_SECRET="SECRET1")
    web.pages.update({s.url: rss() for s in SOURCES.values()})
    web.pages["https://wire.example/feed"], web.pages[ALPACA] = rss(), Alpaca([])

    async def go():
        await h.add_feed(MINE)
        await h.one_pass()
        assert {r.headers["user-agent"] for r in web.asked} == {"tatanka-charts (personal feed reader)"}
        web.asked.clear()
        h.put_settings({"contact": "me@example.com"})
        h.state.clear()
        await h.one_pass()
        for r in web.asked:
            ua = r.headers["user-agent"]
            assert "Mozilla" not in ua and (ua == "tatanka-charts (personal feed reader; me@example.com)") == (r.url.host.endswith(".gov"))
        assert len(web.asked) == len(SOURCES) + 1
    asyncio.run(go())


def test_a_contact_given_after_a_refusal_is_tried_at_once(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("bls",))
    web.pages[BLS] = lambda req: rss(item("Read", NOW)) if "@" in req.headers["user-agent"] else 403

    async def go():
        await h.one_pass()
        assert h.due(clock.t) == []
        h.put_settings({"contact": "me@example.com"})
        assert h.due(clock.t) == ["bls"] and await h.one_pass() == 1
    asyncio.run(go())


def test_around_a_release_the_agencies_are_read_every_minute(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("bls", "bea", "fed_speeches"))
    for k in ("bls", "bea", "fed_speeches"):
        web.pages[SOURCES[k].url] = rss()
    m.calendar.events = [{"id": "x", "t": NOW + 2 * MIN, "title": "CPI", "country": "USD", "impact": "High"},
                         {"id": "y", "t": NOW + HOUR, "title": "Low", "country": "USD", "impact": "Low"}]

    async def go():
        reads = []
        for i in range(80):
            web.asked.clear()
            await h.one_pass()
            reads.append(sum(u == BLS for u in web.urls()))
            clock.t += MIN
        assert [i for i, n in enumerate(reads) if n][:15] == [0, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 16, 21, 26, 31]
    asyncio.run(go())


def test_a_clock_set_back_does_not_stop_the_reading(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch)
    web.pages[FED] = rss()
    asyncio.run(h.one_pass())
    assert h.due(NOW + MIN) == [] and h.due(NOW - 3 * DAY) == ["fed_press"]


def test_what_is_not_read_is_not_said_to_be_waiting(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("fed_press", "bls", "alpaca"))
    web.pages[FED], web.pages[BLS] = rss(item("Fed holds", NOW)), 500

    async def go():
        async def now():
            s, a = await h.settings(), await h.answer("", 10)
            return {x["id"]: (x["state"], x["said"]) for x in s["sources"] if x["on"]}, a["idle"], len(a["items"])
        await h.one_pass()
        online(m)
        keys = ("keys", "Needs Alpaca's keys (Connections > Quotes > Alpaca)")
        assert await now() == ({"alpaca": keys, "fed_press": ("ok", "read 13:03 CT"), "bls": ("error", "No answer (HTTP 500): next try 13:13 CT")}, "", 1)
        off = {"alpaca": keys, "fed_press": ("off", "not being read"), "bls": ("off", "not being read")}
        h.put_settings({"on": False})
        assert await now() == (off, "off", 1)
        h.put_settings({"on": True})
        m.s = dataclasses.replace(m.s, symbols_online=False)
        assert await now() == (off, "offline", 1)
    asyncio.run(go())


def test_a_source_whose_address_changed_starts_afresh(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch)
    h.state["fed_press"] = {"at": "another", "etag": '"old"', "ok_at": NOW, "next_at": NOW + DAY}
    assert h.due(NOW) == ["fed_press"] and "etag" not in h.state["fed_press"]


# ---- the loop -------------------------------------------------------------------------------------------------------------------

def test_the_loop(tmp_path, monkeypatch):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("fed_press", "bls"), CHART_SYMBOLS_ONLINE=1)
    m.s = m.connections.effective()
    monkeypatch.setattr(hl, "FIRST_S", 0)
    monkeypatch.setattr(hl, "PASS_S", 0.01)

    async def never(req):
        await asyncio.sleep(60)
    web.pages[FED], web.pages[BLS] = never, rss(item("The other goes on", NOW))

    async def go():
        t = asyncio.create_task(h.run())
        await asyncio.sleep(0.3)
        assert rows(m) == ["The other goes on"] and web.urls().count(FED) == 1   # a source that hangs holds up nobody
        monkeypatch.setattr(h, "due", lambda now: 1 / 0)
        await asyncio.sleep(0.05)
        assert not t.done()   # a pass that throws: the next one later
        t0 = time.monotonic()
        t.cancel()
        with pytest.raises(asyncio.CancelledError):
            await t
        assert time.monotonic() - t0 < 1 and h.reading == set()   # the read under way ended with it
        off = hl.Headlines(m)
        m.s = type("S", (), {"symbols_online": False})()
        await asyncio.wait_for(off.run(), 1)   # nothing is read online
    asyncio.run(go())


# ---- the check command ------------------------------------------------------------------------------------------------------------

def test_the_check_command_reads_everything_once_and_writes_nothing(tmp_path, monkeypatch, capsys):
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("alpaca", "fed_press"), ALPACA_KEY_ID="KEY1", ALPACA_SECRET="SECRET1")
    web.pages["https://wire.example/feed"] = rss(item("Wire story", NOW - 2 * HOUR))

    async def setup():
        await h.add_feed(MINE)
        h.put_settings({"contact": "me@example.com"})
        h.save_state()
    asyncio.run(setup())
    fill(m, 3, title="Trump delays tariffs")
    fill(m, 1, title="Nvidia unveils a new chip", tags='["NVDA"]', guid="n")
    m.store.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    web.pages.update({SOURCES["fed_press"].url: lambda req: answer(rss(item("Fed holds", "Wed, 09 Dec 2026 19:00:00 GMT")), etag='"1"'),
                      SOURCES["bea"].url: rss(item("GDP", "2026-12-09")), BLS: 403, SOURCES["eia_press"].url: b"<html></html>",
                      ALPACA: Alpaca([article(7, NOW - MIN)])})
    web.asked.clear()
    seen, before = m.store.data_version(), m.store.path.read_bytes()
    from chartsrv.config import load_settings
    out = asyncio.run(hl.check(load_settings(), m.http))
    assert m.store.data_version() == seen and m.store.path.read_bytes() == before
    lines = out.split("\n")
    assert lines[0] == "Tatanka Charts headlines check · 2026-12-09 13:03 CT"
    text = " ".join(out.split())
    assert "OK Fed press releases 1 headlines time of day: yes ETag: yes Last-Modified: no" in text
    assert 'newest: "Wed, 09 Dec 2026 19:00:00 GMT" read as Wed Dec 09 13:00 CT Fed holds' in text
    assert 'time of day: no ETag: no Last-Modified: no newest: "2026-12-09" read as Wed Dec 09 11:00 CT (only its date) GDP' in text
    assert "FAIL BLS latest numbers Refused (HTTP 403)" in text and "FAIL EIA press releases That address is a web page, not a feed" in text
    assert "FAIL SEC press releases Not found at its address (HTTP 404)" in text and "OK Alpaca (Benzinga) 1 headlines" in text
    assert "OK Example Wire 1 headlines" in text
    assert lines[-1] == "Kept in the last 24 hours: 5. About ES 4 (3 without its biggest companies), NQ 4 (3 without its biggest companies), CL 0, GC 0."
    for secret in ("KEY1", "SECRET", "wire.example", "me@example.com", "https://"):
        assert secret not in out
    assert len(web.asked) == len(SOURCES) + 1


def test_the_check_command_on_a_database_from_before(tmp_path, monkeypatch, capsys):
    from chartsrv.store import Store
    monkeypatch.setenv("CHART_DB", str(tmp_path / "old.db"))
    assert hl.main(["check"]) == 2 and "no database" in capsys.readouterr().out
    Store(tmp_path / "old.db").close()

    class None_(httpx.AsyncBaseTransport):
        async def handle_async_request(self, req):
            raise httpx.ConnectError("no network here")
    real = httpx.AsyncClient
    monkeypatch.setattr(hl.httpx, "AsyncClient", lambda **kw: real(transport=None_(), **kw))
    assert hl.main(["check"]) == 0
    out = capsys.readouterr().out
    assert "Needs Alpaca's keys" not in out and "off   Alpaca (Benzinga)" in out and "Kept: none yet" in out
    assert out.count("no answer (ConnectError)") == len(SOURCES) - 1


# ---- word alerts --------------------------------------------------------------------------------------------------------------------

DISCORD, OTHER, NTFY = "https://discord.invalid/api/webhooks/1/alerts", "https://discord.invalid/api/webhooks/2/others", "https://ntfy.invalid/topic"
LINE = "tariff: Trump delays tariffs on Canada until March (Fed press releases, 13:02 CT)"


def alert_rig(tmp_path, monkeypatch, devices=1, private=("discord",), on=("fed_press",), discord=True, **kw):
    """A market with the alert on (discord: to the private channels too), its channels as test_ibkr_app_only's rig has them: a Discord alert channel, another
    one, an ntfy topic, and the app on `devices` devices; Notifier.send, which goes to all of them, fails the test."""
    from test_ibkr_app_only import Push
    m, h, web, clock = rig(tmp_path, monkeypatch, on=on, **kw)
    out = []

    def took(req):
        out.append((str(req.url), json.loads(req.content)["content"]))
        return httpx.Response(200)
    n = Notifier(httpx.AsyncClient(transport=httpx.MockTransport(took)), DISCORD, NTFY)
    n.push = m.push = Push(devices)
    n.extra, n.private = [("discord-2", "discord", OTHER)], set(private)

    async def never(*a):
        raise AssertionError("a headline went by Notifier.send, to every channel")
    n.send = never
    m._on_alert = m._deliver = never
    m.notifier = n
    web.pages[FED] = rss()
    asyncio.run(h.one_pass())   # its first read
    h.put_settings({"alert": True, "discord": discord, "from": "00:00", "to": "00:00"})
    clock.t += 5 * MIN
    return m, h, web, clock, out


async def passed(h):
    n = await h.one_pass()
    if h.sending:
        await asyncio.gather(*h.sending)
    return n


def test_a_word_alert_goes_to_the_app_and_the_private_channel_only(tmp_path, monkeypatch):
    m, h, web, clock, out = alert_rig(tmp_path, monkeypatch)
    web.pages[FED] = rss(item("Trump delays tariffs on Canada until March", clock.t - 6 * MIN), item("Nothing of mine", clock.t - MIN))
    asyncio.run(passed(h))
    assert m.push.sent == [("Headline alert", LINE)] and out == [(DISCORD, f"**Headline alert**\n{LINE}")]
    ev = m.store.list_events()[0]
    note = "Sent to your app notifications and your private Discord channel. Headlines go nowhere else."
    assert (ev["symbol"], ev["alert_id"], ev["price"], ev["message"], ev["ts"]) == ("NEWS", None, None, LINE, clock.t)
    assert (ev["delivered"], ev["note"]) == ("discord,app", note)
    assert [x["event"] for x in m.heard if x["type"] == "alert"] == [
        {"alert_id": None, "symbol": "NEWS", "ts": clock.t, "price": None, "message": LINE, "id": ev["id"], "kind": "headline"}]
    assert [x for x in m.heard if x["type"] == "alert_sent"] == [{"type": "alert_sent", "id": ev["id"], "ts": clock.t, "delivered": "discord,app", "note": note}]
    clock.t += 5 * MIN
    asyncio.run(passed(h))
    assert len(m.push.sent) == 1   # once


@pytest.mark.parametrize("devices, private, discord, shared, where, note", [
    (1, ("discord",), False, False, [], "Sent to your app notifications. Headlines go nowhere else."),   # at the start: no Discord at all
    (0, ("discord",), False, False, [], "Shown here only: turn on app notifications (Connections)."),
    (0, ("discord-2",), True, False, [OTHER], "Sent to your private Discord channel. Headlines go nowhere else."),
    (1, ("discord",), True, True, [], "Sent to your app notifications. Headlines go nowhere else."),   # its webhook is one others read
    (1, (), True, False, [], "Sent to your app notifications. Headlines go nowhere else."),
    (0, (), True, False, [], "Shown here only: turn on app notifications, or mark a Discord channel private (Connections)."),
])
def test_where_it_goes_with_other_channels(tmp_path, monkeypatch, devices, private, discord, shared, where, note):
    from chartsrv import ibkr_rule
    assert hl.DEFAULTS["discord"] is False and hl.DEFAULTS["alert"] is False
    m, h, web, clock, out = alert_rig(tmp_path, monkeypatch, devices, private, discord=discord)
    monkeypatch.setattr(ibkr_rule, "shared", lambda url: shared)
    web.pages[FED] = rss(item("Trump delays tariffs on Canada until March", clock.t - 6 * MIN))
    asyncio.run(passed(h))
    assert [u for u, _ in out] == where and len(m.push.sent) == devices
    assert m.store.list_events()[0]["note"] == note


def test_what_never_alerts(tmp_path, monkeypatch):
    m, h, web, clock, out = alert_rig(tmp_path, monkeypatch)
    h.put_settings({"quiet_words": ["OPEC"], "hide": ["price target"], "from": "06:00", "to": "16:00", "sources": {"bls": True}})

    async def go():
        web.pages[BLS] = rss(item("Fed CPI on a first read", clock.t))
        web.pages[FED] = rss(item("Fed raises price target", clock.t), item("OPEC meets", clock.t), item("FedEx up", clock.t),
                             item("Fed news of 16 minutes ago", clock.t - 16 * MIN), item("Fed date only", when(clock.t - DAY)[:16]))
        await passed(h)
        assert len(rows(m)) == 6 and h.waiting == []
        clock.t += 5 * MIN
        web.pages[FED] = rss(item("Fed now", clock.t, "https://x.gov/a", "g1"))
        h.put_settings({"to": "13:13"})   # 13:13 CT now: outside
        await passed(h)
        h.put_settings({"to": "16:00"})
        clock.t += 5 * MIN
        web.pages[FED] = rss(item("Fed now, corrected", clock.t, "https://x.gov/a", "g1"))   # an update
        await passed(h)
        assert m.push.sent == [] and out == [] and m.store.list_events() == []
        clock.t += 5 * MIN
        web.pages[FED] = rss(item("Fed with no date of its own", None))
        await passed(h)
        assert [t for _, t in m.push.sent] == ["Fed: Fed with no date of its own (Fed press releases, ~13:23 CT)"]
        h.put_settings({"alert": False})
        clock.t += 5 * MIN
        web.pages[FED] = rss(item("Fed again", clock.t))
        await passed(h)
        assert len(m.push.sent) == 1
    asyncio.run(go())


def new(h, clock, *titles, ago=0):
    """New headlines, as a read stores them, straight into the line."""
    for t in titles:
        h._match({"id": len(h.waiting), "t": clock.t - ago, "how": "time", "title": t, "source": "fed_press"}, clock.t, first=False)


def test_one_message_a_minute_twelve_an_hour_and_nothing_late(tmp_path, monkeypatch):
    m, h, web, clock, _ = alert_rig(tmp_path, monkeypatch)
    t0 = clock.t = ct(2026, 12, 9, 10, 41)
    web.pages[FED] = 304

    async def go():
        for s in range(0, 121, 5):   # the loop's passes; matches at 0, 10 and 20 s
            clock.t = t0 + s * 1000
            if s in (0, 10, 20):
                new(h, clock, f"Fed {s}")
            await h.upkeep(clock.t)
        await asyncio.gather(*h.sending)
        assert [(e["ts"] - t0) // 1000 for e in reversed(m.store.list_events())] == [0, 60]
        assert [t for _, t in m.push.sent] == ["Fed: Fed 0 (Fed press releases, 10:41 CT)", "2 headlines: 10:41 Fed 20 · 10:41 Fed 10"]
        m.push.sent.clear()
        h.sent.clear()
        t1 = clock.t = t0 + 2 * HOUR
        for i in range(12):
            new(h, clock, f"Fed number {i}")
            await h.upkeep(clock.t)
            clock.t += 2 * MIN
        new(h, clock, "Fed thirteenth")
        await h.upkeep(clock.t)
        await asyncio.gather(*h.sending)
        assert len(m.push.sent) == 12 and len(h.waiting) == 1
        clock.t += 16 * MIN
        await h.upkeep(clock.t)
        assert h.waiting == [] and len(m.push.sent) == 12   # old by then: dropped, never sent late
        clock.t = t1 + HOUR
        new(h, clock, "Fed an hour on")
        await h.upkeep(clock.t)
        await asyncio.gather(*h.sending)
        assert len(m.push.sent) == 13
    asyncio.run(go())


def test_a_restart_between_two_reads_still_alerts(tmp_path, monkeypatch):
    m, h, web, clock, _ = alert_rig(tmp_path, monkeypatch)
    h2 = m.headlines = hl.Headlines(m)
    web.pages[FED] = rss(item("Fed cuts", clock.t - MIN))
    asyncio.run(passed(h2))
    assert len(m.push.sent) == 1


def test_a_pings_and_a_masked_links_teeth_are_drawn(tmp_path, monkeypatch):
    m, h, web, clock, out = alert_rig(tmp_path, monkeypatch)
    title = "@everyone Fed [win](https://evil.example/x)"
    web.pages[FED] = rss(item(title, clock.t))
    asyncio.run(passed(h))
    assert "@everyone" not in out[0][1] and "](" not in out[0][1] and "://" not in out[0][1] and "evil.example/x" in out[0][1]
    assert title in m.store.list_events()[0]["message"]   # the log keeps it as it was


def test_an_alert_that_cannot_be_logged_is_sent_and_one_that_cannot_be_sent_is_contained(tmp_path, monkeypatch):
    m, h, web, clock, out = alert_rig(tmp_path, monkeypatch)

    def full(ev):
        raise sqlite3.OperationalError("disk is full")
    monkeypatch.setattr(m.store, "add_event", full)
    web.pages[FED] = rss(item("Fed cuts", clock.t))
    asyncio.run(passed(h))
    assert len(m.push.sent) == 1 and [x["event"]["id"] for x in m.heard if x["type"] == "alert"] == [None]

    async def broken(*a):
        raise RuntimeError("x")
    m.notifier.send_private = broken
    clock.t += 5 * MIN
    web.pages[FED] = rss(item("Fed holds", clock.t))
    asyncio.run(passed(h))


# ---- the routes ----------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    (tmp_path / "logs").mkdir()
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("CHART_FEED", "none")
    from chartsrv.app import app
    with TestClient(app) as c:
        c.db = sqlite3.connect(tmp_path / "chart.db")
        yield c
        c.db.close()


def put(client, *made):
    """Rows (title, tags, source, t, how) straight into the client's database."""
    with client.db:
        for title, tags, src, t, how in made:
            client.db.execute("INSERT INTO headlines (source, guid, title, tags, t, how, seen, title_key) VALUES (?,?,?,?,?,?,?,?)",
                              (src, title, title, json.dumps(tags), t, how, t, hr.title_key(title)))


def got(client, **q):
    r = client.get("/api/headlines", params=q)
    assert r.status_code == 200, r.text
    return [x["title"] for x in r.json()["items"]]


def test_the_list_and_its_chips(client):
    now = hl.now_ms()
    put(client, ("Trump delays tariffs on Canada until March", ["SPY", "EWC"], "alpaca", now - MIN, "time"),
        ("Nvidia unveils a new chip", ["NVDA"], "alpaca", now - 2 * MIN, "time"),
        ("OPEC+ agrees to hold output", ["USO"], "alpaca", now - 3 * MIN, "time"),
        ("Federal Reserve Board announces approval", [], "fed_press", now - 4 * MIN, "seen"),
        ("Acme rises", ["ACME"], "alpaca", now - 5 * MIN, "time"),
        ("Fed's Waller: no rush", [], "fed_speeches", now - DAY, "day"),
        ("SEC sues", [], "sec_press", now - 6 * MIN, "time"))   # off at the start: not shown
    r = client.get("/api/headlines", params={"symbol": "ES1!"}).json()
    assert r["items"][0] == {"id": 1, "t": now - MIN, "how": "time", "seen": now - MIN, "title": "Trump delays tariffs on Canada until March", "url": "",
                             "host": "", "source": "alpaca", "name": "Alpaca (Benzinga)", "also": [], "summary": "", "tags": ["SPY", "EWC"], "hits": [[13, 20]]}
    assert (r["topic"], r["days"], r["more"], r["keys"], r["failing"], r["read_at"], r["idle"]) == ("ES", 7, False, False, 0, None, "offline")
    assert [x["id"] for x in r["sources"]] == ["alpaca", "fed_press", "fed_speeches", "bls", "bea", "eia_press"] and len(r["items"]) == 6
    tariff, nvidia, opec, fed, acme, waller = got(client)
    assert got(client, symbol="ES", chart=1) == [tariff, nvidia, fed, waller] and got(client, symbol="CL", chart=1) == [opec]
    assert got(client, symbol="ES", chart=1, words=1) == [tariff, waller] and got(client, words=1) == [tariff, opec, waller]
    assert got(client, source="official") == [fed, waller] and got(client, source="fed_speeches") == [waller] and got(client, source="sec_press") == []
    assert got(client, q="alpaca -opec") == [tariff, nvidia, acme] and got(client, q='"no rush"') == [waller] and got(client, q="nvda") == [nvidia]
    assert got(client, symbol="ES", chart=1, source="alpaca", q="chip") == [nvidia]
    assert got(client, symbol="ZC1!", chart=1) == got(client) and client.get("/api/headlines", params={"symbol": "ZC1!"}).json()["topic"] is None
    # the marks: Key is official releases for this chart and the trader's words; a day headline is never one
    assert got(client, symbol="ES", marks="key") == [tariff, opec, fed] and got(client, symbol="CL", marks="key") == [tariff, opec]
    assert got(client, symbol="ES", marks="chart") == [tariff, nvidia, fed]
    assert got(client, symbol="ZC1!", marks="key") == [tariff, opec] and got(client, symbol="ZC1!", marks="chart") == []
    client.put("/api/headlines/settings", json={"hide": ["Waller", "OPEC"], "charts": {"ES": {"big": False}}})
    assert got(client) == [tariff, nvidia, fed, acme] and got(client, symbol="ES", chart=1) == [tariff, fed]
    client.put("/api/headlines/settings", json={"hide": []})
    assert waller in got(client)   # it was kept


def test_paging_loses_and_repeats_nothing(client):
    now = hl.now_ms()
    put(client, *((f"Headline {i}", [], "alpaca", now - (i // 7) * MIN, "time") for i in range(250)))   # seven at each time
    seen, at = [], {}
    while True:
        r = client.get("/api/headlines", params={"limit": 30, **at}).json()
        seen += r["items"]
        if not r["more"]:
            break
        at = {"before_t": r["items"][-1]["t"], "before_id": r["items"][-1]["id"]}
    assert len(seen) == 250 == len({x["id"] for x in seen})
    assert [(x["t"], x["id"]) for x in seen] == sorted(((x["t"], x["id"]) for x in seen), reverse=True)
    r = client.get("/api/headlines", params={"limit": 250}).json()
    assert len(r["items"]) == 250 and r["more"] is False   # exactly all: no empty page after it


def test_as_of_a_replays_clock(client):
    t = hl.now_ms() - 2 * DAY
    put(client, ("Before", [], "alpaca", t - 1, "time"), ("At it", [], "alpaca", t, "time"), ("After", [], "alpaca", t + 1, "time"),
        ("Its date only, that day", [], "fed_press", t - 11 * HOUR, "day"), ("Its date only, the day before", [], "fed_press", t - 12 * HOUR, "day"))
    assert got(client, end=t) == ["At it", "Before", "Its date only, the day before"]
    assert got(client, end=t + HOUR) == ["After", "At it", "Before", "Its date only, that day", "Its date only, the day before"]
    assert got(client, start=t, end=t) == ["At it"]


def test_the_settings_routes(client):
    s = client.get("/api/headlines/settings", params={"symbol": "es"}).json()
    assert s["settings"] == {k: v for k, v in hl.DEFAULTS.items() if k not in ("feeds", "last_feed")} and s["online"] is False
    assert s["goes"] == {"app": False, "discord": 0}
    assert s["chart"]["topic"] == "ES" and s["chart"]["big"] is True and s["chart"]["words"] == s["chart"]["start_words"]
    assert s["chart"]["day"] == {"without": 0, "with": 0}
    assert [(x["id"], x["state"]) for x in s["sources"]][:3] == [("alpaca", "keys"), ("fed_press", "off"), ("fed_speeches", "off")]
    assert s["sources"][1]["said"] == "not being read"   # (CHART_SYMBOLS_ONLINE=0 here)
    assert s["sources"][-1] == {"id": "sec_press", "name": "SEC press releases", "on": False, "official": True, "mine": False, "every": 30, "state": "off",
                                "said": "off", "kept": 0}
    r = client.put("/api/headlines/settings", params={"symbol": "ES"}, json={"words": ["Fed", "jobs"], "charts": {"ES": {"words": ["Waller"]}}}).json()
    assert r["settings"]["words"] == ["Fed", "jobs"] and r["chart"]["words"] == ["Waller"]
    r = client.put("/api/headlines/settings", json={"words": ["x"]})
    assert r.status_code == 400 and "2 to 40 characters" in r.json()["detail"]
    for q in ({"limit": 0}, {"limit": 501}, {"q": "x" * 101}, {"symbol": "x" * 201}, {"marks": "all"}, {"start": -1}):
        assert client.get("/api/headlines", params=q).status_code == 422, q
    assert client.post("/api/headlines/feeds", json={"url": "javascript:x"}).json() == {"detail": "Not an address (http or https)"}
    assert client.post("/api/headlines/feeds", json={"url": "http://127.0.0.1/feed"}).json() == {"detail": "That address is not on the public internet"}
    assert client.post("/api/headlines/feeds", json={"url": "https://x.example/", "every": 7}).status_code == 400
    assert client.put("/api/headlines/feeds/u9", json={}).status_code == client.delete("/api/headlines/feeds/u9").status_code == 404


def test_the_login_covers_them(client):
    assert client.put("/api/auth/password", json={"new": "a long password 1"}).status_code == 200
    client.cookies.clear()
    for method, path in (("get", ""), ("get", "/settings"), ("put", "/settings"), ("post", "/feeds"), ("delete", "/feeds/u1")):
        assert getattr(client, method)(f"/api/headlines{path}").status_code == 401, path


# ---- it can break nothing else ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["its import", "its start", "its table"])
def test_a_broken_module_leaves_the_app_as_it_was(tmp_path, monkeypatch, how, caplog):
    import sys

    from fastapi.testclient import TestClient

    from chartsrv.models import Tick
    if how == "its import":
        monkeypatch.setitem(sys.modules, "chartsrv.headlines", None)
    elif how == "its start":
        monkeypatch.setattr(hl.Headlines, "__init__", lambda self, m: 1 / 0)
    else:
        monkeypatch.setattr(hl, "SCHEMA", "CREATE TABLE headlines (id) WITHOUT ROWID;")
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "none")
    from chartsrv.app import app
    with TestClient(app) as c:
        m = app.state.market
        assert m.headlines is None and "Headlines not loaded" in caplog.text
        assert c.get("/api/headlines").status_code == 404 and c.get("/api/headlines").json()["detail"] == "Headlines are not loaded"
        c.portal.call(m.on_tick, Tick("ES", hl.now_ms(), 6900.0, 1, 1))
        c.portal.call(m.flush)
        assert c.portal.call(m.store.counts)["ticks"] == 1 and c.get("/api/calendar").status_code == 200


def test_a_read_that_throws_is_its_own_trouble(tmp_path, monkeypatch, caplog):
    m, h, web, _ = rig(tmp_path, monkeypatch, on=("fed_press", "bls"))
    web.pages[FED], web.pages[BLS] = rss(item("x y", NOW)), rss(item("The BLS goes on", NOW))
    real = h.store

    async def broken(src, *a, **k):
        if src.id == "fed_press":
            raise RuntimeError("a mistake of ours")
        return await real(src, *a, **k)
    h.store = broken

    async def go():
        await asyncio.gather(h._read_task("fed_press"), h._read_task("bls"))
    asyncio.run(go())
    assert rows(m) == ["The BLS goes on"] and h.state["fed_press"]["said"].startswith("Not read (RuntimeError): next try")


def test_an_old_database_gets_the_table_and_a_backup_has_none(tmp_path, monkeypatch):
    from chartsrv import backup
    m, h, web, _ = rig(tmp_path, monkeypatch, CHART_BACKUP_DIR=str(tmp_path / "bk"))
    web.pages[FED] = rss(item("Kept through a restore", NOW))
    asyncio.run(h.one_pass())
    h.put_settings({"words": ["OPEC", "Fed"]})
    p = asyncio.run(m.backups.now())
    b = sqlite3.connect(p)
    assert "headlines" not in {r[0] for r in b.execute("SELECT name FROM sqlite_master")}
    b.close()
    h.put_settings({"words": ["CPI"]})
    h.state["fed_press"]["ok_at"] = 5
    h.changed = True
    h.save_state()
    m.store.close()
    backup.restore(tmp_path / "chart.db", p)
    monkeypatch.setattr(hl.random, "random", lambda: 0.0)
    m2, _ = build_market(tmp_path, monkeypatch)
    assert rows(m2) == ["Kept through a restore"] and m2.headlines.cfg["words"] == ["OPEC", "Fed"]
    assert m2.headlines.state["fed_press"]["ok_at"] == 5   # when it was read goes with the headlines here, not with the backup


def test_trades_go_on_while_twenty_thousand_headlines_are_filtered(tmp_path, monkeypatch):
    from chartsrv.models import Tick
    m, h, _, _ = rig(tmp_path, monkeypatch, on=("alpaca",))
    fill(m, 20_000, step=1000, title="Acme widget shares target raised by analyst after strong quarter results")
    t0 = ct(2026, 12, 9, 10, 0)
    ticks = [Tick("ES", t0 + i * 50, 6900 + (i * 7 % 40) * 0.25, 1 + i % 5, 1 if i % 3 else -1) for i in range(5000)]

    async def go(filtering):
        for sr in m.m1.values():
            sr.bars.clear()
        asks = [asyncio.create_task(h.answer("ES", 100, chart=True, q="nothing")) for _ in range(3)] if filtering else []
        await asyncio.sleep(0)
        for i, tk in enumerate(ticks):
            m.on_tick(tk)
            if i % 100 == 0:
                await asyncio.sleep(0)
        for a in asks:
            assert (await a)["items"] == []
        return [b.to_dict() | {"seq": 0} for b in m.m1["ES"].bars]
    assert asyncio.run(go(False)) == asyncio.run(go(True)) != []


def test_the_loop_is_never_held(tmp_path, monkeypatch):
    """The heavy parts run beside the event loop (which carries the trades), and what must write on it takes turns with it."""
    m, h, web, clock = rig(tmp_path, monkeypatch, on=("alpaca", "fed_press"), ALPACA_KEY_ID="KEY1", ALPACA_SECRET="SECRET1")
    web.pages[ALPACA] = Alpaca([article(1, NOW)])
    web.pages[FED] = rss(*(item(f"Headline number {i} of a long list of them", NOW - i * MIN, f"https://x.gov/{i}") for i in range(hr.ITEMS_MAX)))
    fill(m, 1000, t0=NOW - 20 * DAY, source="alpaca")   # for prune
    ran, turns, now = {}, {"_keep": set(), "slice": set()}, [0]
    for mod, name in ((hl, "listing"), (hl, "counts"), (hl, "kept"), (hr, "feed_items"), (hr, "alpaca_items")):
        def beside(*a, real=getattr(mod, name), name=name, **k):
            ran[name] = threading.current_thread() is not threading.main_thread()
            return real(*a, **k)
        monkeypatch.setattr(mod, name, beside)
    keep = h._keep
    monkeypatch.setattr(h, "_keep", lambda *a: (turns["_keep"].add(now[0]), keep(*a))[1])

    async def go():
        async def others():
            while True:
                now[0] += 1
                await asyncio.sleep(0)
        t = asyncio.create_task(others())
        await h.read("alpaca")
        await h.read("fed_press")
        m.store.db.set_trace_callback(lambda q: turns["slice"].add(now[0]) if q.startswith("DELETE FROM headlines") else None)
        await h.prune(NOW)
        m.store.db.set_trace_callback(None)
        await h.answer("ES", 100)
        await h.settings("ES")
        t.cancel()
    asyncio.run(go())
    assert ran == dict.fromkeys(("listing", "counts", "kept", "feed_items", "alpaca_items"), True)
    assert len(turns["_keep"]) == 1 + hr.ITEMS_MAX // hl.BATCH and len(turns["slice"]) == 1000 // hl.SLICE == 4
