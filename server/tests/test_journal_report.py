"""The Journal's routes (journal_report.py): the report of a period with its filters, the bars of a trade's picture, tags,
notes and settings, and what a failure leaves. A stored day of its own (test_journal_levels), asked through the app."""
import asyncio
import json
import sqlite3
import time
from datetime import date, datetime, timedelta

import pytest

from chartsrv import journal_report as jr, journal_stats as js, sessions
from chartsrv.store import SCHEMA, Store
from test_journal import fill
from test_journal_levels import D, MON, bar, ct, full_sessions, kept, regular_hours, the_day

MIN = 60_000


@pytest.fixture
def at_time(monkeypatch):
    """The server's clock put at a moment, running on from there."""
    real = time.time

    def put(ms):
        off = ms / 1000 - real()
        monkeypatch.setattr(time, "time", lambda: real() + off)
    return put


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "none")
    return tmp_path


def client():
    from fastapi.testclient import TestClient
    from chartsrv.app import app
    return TestClient(app)


def market():
    from chartsrv.app import app
    return app.state.market


def store_day(st: Store):
    st.insert_bars_if_missing("ES", full_sessions(D, 14) + regular_hours(MON) + the_day())
    kept(st, D, ct(D, "08:15"))


def round_trip(side, at, px, out_at, out_px, i, acct="Sim101", qty=1, contract="ES 12-26"):
    s = 1 if side == "long" else -1
    return [fill(ct(D, at), s, qty, px, f"{i}a", acct, contract), fill(ct(D, out_at), -s, qty, out_px, f"{i}b", acct, contract)]


@pytest.fixture
def api(app_env, at_time):
    """The app with the day's bars and levels and five trades: the long at S1 on two accounts at once (Sim101, Live-1), on
    Algo-2 one after a reaction and a short through S1, and one at 10:00 nowhere near a level; the clock at 16:30 CT."""
    at_time(ct(D, "16:30"))
    s = Store(app_env / "chart.db")
    store_day(s)
    for f in (round_trip("long", "09:37:20", 6901.25, "09:48:20", 6897.25, 1) + round_trip("long", "09:37:21", 6901.25, "09:48:21", 6897.25, 1, "Live-1")
              + round_trip("short", "09:42:05", 6898.5, "09:44:05", 6894.0, 2, "Algo-2") + round_trip("long", "09:36:30", 6902.5, "09:38:30", 6901.0, 3, "Algo-2")
              + round_trip("long", "10:00:00", 6930.0, "10:05:00", 6930.25, 4, qty=2)):
        s.add_fill(f)
    s.close()
    with client() as c:
        yield c


def report(c, *only, status=200, **q):
    q = {"range": "today", **q}
    r = c.get("/api/journal/report", params=[*q.items(), *(("only", o) for o in only)])
    assert r.status_code == status, r.text
    return r.json()


# ---- the report -------------------------------------------------------------------------------------------------------------
def test_the_answer_is_encoded_as_json_would(monkeypatch):
    """In pieces, in the thread: the same as json's own, whatever the lists' lengths; no NaN gets out."""
    monkeypatch.setattr(jr, "PIECE", 2)
    for n in range(6):
        out = {"a": 1.5, "trades": [{"i": i, "note": 'a "b", ü\n'} for i in range(n)], "days": [], "x": {"y": [1, None, True]}}
        assert json.loads(jr.encoded(out)) == out
    with pytest.raises(ValueError):
        jr.encoded({"a": float("nan")})



def test_the_report_of_a_day(api):
    r = report(api, view="full")
    assert (r["source"], r["from"], r["to"], r["start"], r["total"]) == ("live", "2026-11-17", "2026-11-17", ct(MON, "17:00"), 5)
    s = r["summary"]
    # nets: -4 x 50 - 4.08 twice, +4.5 x 50 - 4.08, -1.5 x 50 - 4.08, +0.25 x 100 - 4.08
    assert (s["trades"], s["entries"], s["net"], s["wins"], s["losses"], s["commission"], s["few"]) == (5, 4, -245.4, 2, 3, 20.4, True)
    assert [g[k] for g in (r["levels"][x] for x in ("yes", "touch", "after", "no", "none")) for k in ("n", "net")] == [4, -266.32, 3, -187.24, 1, -79.08, 1, 20.92, 0, 0]
    assert r["levels"]["diff"]["why"] == "few" and (r["levels"]["diff"]["a"], r["levels"]["diff"]["b"]) == (3, 1)
    assert [c["id"] for c in r["groups"]] == ["act", "level", "prior", *(["combo"] if "combo" in js.DIMS else []), "which", "dist", "tod", "dow", "side", "hold", "size", "account"]   # one symbol, no tag
    assert "groups" not in report(api)
    assert r["accounts"] == [{"name": "Algo-2", "trades": 2, "net": 141.84, "on": True, "seen": False},
                             {"name": "Live-1", "trades": 1, "net": -204.08, "on": True, "seen": False},
                             {"name": "Sim101", "trades": 2, "net": -183.16, "on": True, "seen": False}]
    assert r["days"] == [{"date": "2026-11-17", "net": -245.4, "trades": 5, "on": False}] and r["curve"][-1][2] == s["net"] == r["day_curve"][-1][2]
    assert r["adr"] == {"ES": 80}
    t = r["trades"][-1]
    assert (t["key"], t["ids"], t["traded"], t["held"], t["date"], t["day"], t["tags"], t["note"]) == ("x3a", ["x3a"], 1, 120_000, "2026-11-17", "2026-11-17", [], "")
    assert (t["lv"]["state"], t["lv"]["name"], t["lv"]["act"], t["lv"]["touched"]) == ("after", "S1", "fade", ct(D, "09:35"))
    assert t["pic"] == [ct(D, "09:06"), ct(D, "09:54")] and "was" not in t and not {"every", "_in", "entry_no", "last_ts"} & set(t)
    assert [t["key"] for t in r["trades"]] == ["x4a", "x2a", "x1a", "x1a", "x3a"] and (t["mae"], t["mfe"]) == (2.25, 0.25)


def test_filters_pages_and_units(api):
    r = report(api, "tod:0930", "side:long", view="full")
    assert r["total"] == 3 and {t["key"] for t in r["trades"]} == {"x1a", "x3a"}
    side = next(g for g in r["groups"] if g["id"] == "side")["groups"]
    assert [(g["id"], g["n"], g["on"]) for g in side] == [("long", 3, True), ("short", 1, False)]   # of 09:30's, the short still to be added
    r = report(api, "account:Live-1", view="full")
    assert r["total"] == 1 and [a["on"] for a in r["accounts"]] == [False, True, False] and [a["trades"] for a in r["accounts"]] == [2, 1, 2]
    assert [g["id"] for g in next(g for g in r["groups"] if g["id"] == "account")["groups"]] == ["Live-1"]
    assert report(api, "at:yes")["total"] == 4 and report(api, "at:yes")["levels"]["no"]["n"] == 1
    r = report(api, limit=2, offset=1)
    assert [t["key"] for t in r["trades"]] == ["x2a", "x1a"] and r["total"] == 5 and r["summary"]["trades"] == 5
    a, b = report(api), report(api, unit="contract")
    assert a["summary"]["net"] == b["summary"]["net"] and b["unit"] == "contract" and b["summary"]["avg_win"] == round((220.92 + 20.92 / 2) / 2, 2)
    assert report(api, "day:2026-11-17")["days"][0]["on"] is True and report(api, "day:2026-11-16")["total"] == 0


def test_what_is_refused(api):
    for q, says in (({"range": "custom"}, "from and to"), ({"range": "custom", "from": "2026-11-18", "to": "2026-11-17"}, "from and to"),
                    ({"range": "custom", "from": "2026-11-31", "to": "2026-12-17"}, "from and to")):
        assert says in report(api, status=400, **q)["detail"]
    assert report(api, "tod2:1", status=400)["detail"] == "unknown filter tod2"
    assert report(api, *["tag:x"] * 301, status=400)["detail"] == "up to 300 filters"
    assert report(api, status=422, range="8")["detail"] and api.get("/api/journal/report?limit=0").status_code == 422


def test_a_trade_ended_by_an_unseen_fill_is_listed_and_in_no_number(app_env, at_time):
    at_time(ct(D, "16:30"))
    with client() as c:
        st = market().store
        for f in round_trip("long", "09:37:20", 6901.25, "09:48:20", 6905.25, 1) + [fill(ct(D, "10:00"), 1, 1, 6930.0, "9a")]:
            c.portal.call(st.add_fill, f)
        c.portal.call(st.add_position, {"account": "Sim101", "symbol": "ES", "contract": "ES 12-26", "ts": ct(D, "10:30"), "qty": 0, "avg_price": 0.0, "point_value": 50.0})
        c.portal.call(st.add_position, {"account": "Sim101", "symbol": "NQ", "contract": "NQ 12-26", "ts": ct(D, "11:00"), "qty": 2, "avg_price": 25000.0, "point_value": 20.0})
        r = report(c, view="full")
        assert (r["summary"]["trades"], r["summary"]["unseen"], r["summary"]["open"], r["summary"]["net"], r["total"]) == (1, 1, 1, 195.92, 3)
        held, lost = r["trades"][0], r["trades"][1]
        assert (lost["unseen_exit"], lost["net"], lost["key"], lost["held"], held["open"], held["key"]) == (True, None, "x9a", None, True, f"pos:NQ 12-26:{ct(D, '11:00')}")
        assert held["lv"]["why"] == "position" and held["pic"][1] > ct(D, "16:29") and sum(g["n"] for g in next(g for g in r["groups"] if g["id"] == "tod")["groups"]) == 1
        for t in (lost, held):   # both can be tagged
            assert c.put("/api/journal/note", json={"account": "Sim101", "key": t["key"], "ids": t["ids"], "tags": ["News"], "note": ""}).status_code == 200
        assert [t["tags"] for t in report(c)["trades"]] == [["News"], ["News"], []] and report(c, "tag:News")["total"] == 2


# ---- the period --------------------------------------------------------------------------------------------------------------------

def when(ms):
    return sessions.to_ct(ms).strftime("%Y-%m-%d %H:%M:%S")


@pytest.mark.parametrize("now, range_, want", [
    ("2026-12-22 16:30:00", "today", "2026-12-21 17:00:00"), ("2026-12-22 16:59:59", "today", "2026-12-21 17:00:00"),
    ("2026-12-22 17:00:00", "today", "2026-12-22 17:00:00"), ("2026-12-19 12:00:00", "today", "2026-12-17 17:00:00"),
    ("2026-12-20 17:00:00", "today", "2026-12-20 17:00:00"), ("2026-12-22 12:00:00", "7", "2026-12-15 17:00:00"),
    ("2026-12-22 12:00:00", "week", "2026-12-20 17:00:00"), ("2026-12-22 12:00:00", "month", "2026-11-30 17:00:00"),
    ("2026-12-22 12:00:00", "30", "2026-11-22 17:00:00"), ("2026-07-15 17:00:40", "today", "2026-07-15 17:00:00"),
    ("2026-07-15 08:45:40", "today", "2026-07-14 17:00:00"), ("2026-07-15 08:45:40", "365", "2025-07-15 17:00:00"),
    ("2026-11-02 08:00:00", "7", "2026-10-26 17:00:00")])     # over the clock change
def test_live_periods_start_at_the_17_00_open(now, range_, want):
    ms = int(datetime.fromisoformat(now).replace(tzinfo=sessions.CT).timestamp() * 1000) + 250
    first, last, start, end = jr.period(range_, None, None, ms)
    assert when(start) == want and end == ms + MIN and start == sessions.day_open(first)


def test_a_closed_holiday_is_no_today():
    from chartsrv.config import load_holidays
    from test_journal_levels import CONFIG
    sessions.set_calendar(load_holidays(CONFIG))
    xmas = ct(date(2026, 12, 25), "10:00")
    assert jr.period("today", None, None, xmas)[1] == date(2026, 12, 24)
    assert jr.period("today", None, None, ct(date(2026, 11, 26), "10:00"))[1] == date(2026, 11, 26)   # Thanksgiving's halt trades


def test_custom_and_all():
    now = ct(date(2026, 12, 22), "12:00")
    a, b, start, end = jr.period("custom", "2026-12-14", "2026-12-18", now)
    assert (when(start), when(end)) == ("2026-12-13 17:00:00", "2026-12-18 17:00:00") and (a, b) == (date(2026, 12, 14), date(2026, 12, 18))
    assert jr.period("custom", "2026-12-14", "2026-12-30", now)[3] == now + MIN
    assert jr.period("all", None, None, now)[::2] == (None, 0)


def test_practice_periods_are_calendar_days():
    tue, sat = ct(date(2026, 12, 22), "16:30"), ct(date(2026, 12, 19), "12:00")
    assert when(jr.period("7", None, None, tue, "practice")[2]) == "2026-12-16 00:00:00"
    assert when(jr.period("today", None, None, sat, "practice")[2]) == "2026-12-19 00:00:00"
    a, b, start, end = jr.period("custom", "2026-07-04", "2026-07-05", tue, "practice")
    assert (when(start), when(end)) == ("2026-07-04 00:00:00", "2026-07-06 00:00:00")


# ---- tags, notes and settings through the routes ---------------------------------------------------------------------------------------

def note(c, t, status=200, **kw):
    r = c.put("/api/journal/note", json={"account": t["account"], "key": t["key"], "ids": t["ids"], "was": t.get("was", []), "tags": t["tags"], "note": t["note"], **kw})
    assert r.status_code == status, r.text
    return r.json()


def test_a_note_saved_read_filtered_and_told(api):
    m, sent = market(), []
    m.broadcast = sent.append
    a, b = (t for t in report(api)["trades"] if t["key"] == "x1a")
    got = note(api, a, tags=["planned", "my tag"], note=" waited for it \n", page="p1")
    assert (got["tags"], got["note"], got["account"], got["key"]) == (["Planned", "my tag"], "waited for it", a["account"], "x1a")
    assert sent == [{"type": "journal", "source": "live", "page": "p1"}]
    r = report(api, "tag:Planned", view="full")
    assert r["total"] == 1 and r["trades"][0]["account"] == a["account"] and r["tags"] == ["my tag", "Planned"]   # the other account's keeps none
    assert [g["id"] for g in next(g for g in r["groups"] if g["id"] == "tag")["groups"]] == ["my tag", "Planned", ""]
    assert api.post("/api/journal/tags/rename", json={"from": "my tag", "to": "Mine", "page": "p1"}).json() == {"changed": 1}
    assert report(api, "tag:Mine")["total"] == 1 and sent[-1] == {"type": "journal", "source": None, "page": "p1"}
    note(api, a, tags=[], note="")
    assert report(api, "tag:Mine")["total"] == 0 and api.portal.call(lambda: m.store.db.execute("SELECT COUNT(*) FROM trade_notes").fetchone()[0]) == 0


def test_notes_refused(api):
    t = report(api)["trades"][0]
    assert note(api, t, 404, key="gone")["detail"] == jr.GONE and note(api, t, 404, key="pos:ES 12-26:12")["detail"] == jr.GONE
    assert note(api, t, 404, account="Live-1")["detail"] == jr.GONE                    # another account's trade
    assert "4,000" in note(api, t, 400, note="x" * 4001)["detail"] and "up to 12" in note(api, t, 400, tags=[f"t{i}" for i in range(13)])["detail"]
    assert note(api, t, 422, ids=["x"] * 201) and note(api, t, 422, source="sim")
    assert api.post("/api/journal/tags/rename", json={"from": "News", "to": "a;b"}).status_code == 400
    assert api.delete("/api/journal/note", params={"source": "live", "account": "Sim101", "key": "x4a"}).status_code == 404


def test_a_period_that_ends_inside_a_trade_gives_it_no_later_trade_s_note(app_env, at_time):
    """Dates to the 16th: the long held into the 17th is still open there, and the notes of the long after it are of a trade
    whose fills were not read: not its own (a tap on it would have deleted them), and no note without a trade."""
    at_time(ct(D, "16:30"))
    s = Store(app_env / "chart.db")
    for f in ([fill(ct(MON, "15:00"), 1, 1, 6900.0, "1a"), fill(ct(D, "09:00"), -1, 1, 6904.0, "1b")]
              + round_trip("long", "10:00", 6910.0, "10:20", 6909.0, 2) + round_trip("long", "11:00", 6911.0, "11:20", 6915.0, 3)):
        s.add_fill(f)
    s.close()
    mon = {"range": "custom", "from": "2026-11-16", "to": "2026-11-16"}
    seen = lambda r: [(t["key"], t["open"], t["tags"], t["note"], t.get("was")) for t in r["trades"]]   # noqa: E731
    with client() as c:
        two, three = (next(t for t in report(c)["trades"] if t["key"] == k) for k in ("x2a", "x3a"))
        note(c, two, tags=["Chased"], note="late")
        note(c, three, tags=["A+"])
        r = report(c, **mon)
        assert (seen(r), r["orphans"], r["past"]) == ([("x1a", True, [], "", None)], [], True)
        note(c, r["trades"][0], tags=["Planned"])                                # as a tap on its tag there saves it
        r = report(c)
        assert (seen(r), r["past"]) == ([("x3a", False, ["A+"], "", None), ("x2a", False, ["Chased"], "late", None), ("x1a", False, ["Planned"], "", None)], False)


def test_a_tag_typed_with_another_capital_is_the_same_tag(api):
    """A phone's keyboard puts a capital first: one tag was two groups, and a filter on one missed the other."""
    trs = report(api)["trades"]
    assert [note(api, t, tags=[name])["tags"] for t, name in zip(trs, ("fomo", "fomo", "Fomo", "PLANNED"))] == [["fomo"], ["fomo"], ["fomo"], ["Planned"]]
    r = report(api, "tag:fomo", view="full")
    assert (r["total"], r["tags"]) == (3, ["fomo", "Planned"])
    api.put("/api/journal/settings", json={"tags": [{"name": "FOMO", "color": "#f5a524"}]})   # on the quick list since, so written its way
    assert (report(api)["tags"], report(api, "tag:FOMO")["total"]) == (["FOMO", "Planned"], 3)
    assert note(api, {**trs[1], "tags": []}, tags=["fomo"])["tags"] == ["FOMO"]


def test_a_tag_s_filter_finds_it_after_the_quick_list_gave_it_other_capitals(api):
    """A chip keeps what was picked: "breakout" stayed on while the quick list got a "Breakout", and nothing matched it."""
    note(api, report(api)["trades"][0], tags=["breakout"])
    quick = api.get("/api/journal/settings").json()["tags"]

    def on(tag):   # trades listed, the card's rows marked as picked
        r = report(api, f"tag:{tag}", view="full")
        return r["total"], [(g["id"], g["label"], g["n"]) for c in r["groups"] if c["id"] == "tag" for g in c["groups"] if g["on"]]
    assert on("breakout") == on("BREAKOUT") == (1, [("breakout", "breakout", 1)]) and on("break") == (0, [("break", "break", 0)])
    api.put("/api/journal/settings", json={"tags": [*quick, {"name": "Breakout", "color": "#112233"}]})
    assert on("breakout") == on("Breakout") == (1, [("Breakout", "Breakout", 1)])
    api.put("/api/journal/settings", json={"tags": quick})   # and off the list again
    assert on("Breakout") == on("breakout") == (1, [("breakout", "breakout", 1)])


def test_one_trade_s_own_tag_can_be_spelled_again(api):
    t = report(api)["trades"][0]
    assert note(api, t, tags=["fomo"])["tags"] == ["fomo"] and note(api, t, tags=["Fomo"])["tags"] == ["Fomo"]


def test_a_note_with_no_trade_is_shown_in_its_period_and_can_be_deleted(api):
    st = market().store
    t = report(api)["trades"][0]
    note(api, t, note="where did it go")
    api.portal.call(lambda: st.db.execute("DELETE FROM fills WHERE exec_id LIKE 'x4%'") and st.db.commit())
    r = report(api)
    assert r["orphans"] == [{"account": "Sim101", "key": "x4a", "contract": "ES 12-26", "side": "long", "entry_ts": t["entry_ts"], "tags": [], "note": "where did it go"}]
    assert report(api, range="custom", **{"from": "2026-11-02", "to": "2026-11-03"})["orphans"] == [] and report(api, "account:Live-1")["orphans"] == []
    assert api.delete("/api/journal/note", params={"source": "live", "account": "Sim101", "key": "x4a", "page": "z"}).status_code == 200
    assert report(api)["orphans"] == []


def test_settings_routes(api):
    s = api.get("/api/journal/settings").json()
    assert (s["at"], s["react"], s["within"], s["near"], s["accounts"], s["chosen"], len(s["tags"])) == (3.0, 10.0, 15, 2.0, {"live": None, "practice": None}, [], 8)
    assert report(api, "at:touch")["total"] == 3
    s = api.put("/api/journal/settings", json={"at": 4, "accounts": {"live": ["Sim101"]}, "page": "p2"}).json()
    assert s["at"] == 4 and s["chosen"] == ["live"] and report(api, "at:touch")["total"] == 4   # the reaction's 3.1% is a touch now
    assert report(api)["accounts"][0]["on"] is True                 # the page applies the choice, not the server
    r = api.put("/api/journal/settings", json={"react": 3.5})
    assert r.status_code == 400 and r.json()["detail"].startswith("react") and api.put("/api/journal/settings", json=[1]).status_code == 422


def test_a_database_that_cannot_be_written(api, monkeypatch):
    from chartsrv import journal_notes
    t = report(api)["trades"][0]

    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(journal_notes, "save", locked)
    assert note(api, t, 503, tags=["News"])["detail"] == "Not saved: the database cannot be written now"


# ---- the chart's own route is as it was -----------------------------------------------------------------------------------------------------

def test_the_chart_s_journal_keeps_its_shape(api, monkeypatch):
    from chartsrv import journal_levels

    def never(*a, **k):
        raise AssertionError("the chart asks on every fill: no levels")
    monkeypatch.setattr(journal_levels, "Matcher", never)
    r = api.get(f"/api/journal?start={ct(D, '00:00')}&end={ct(D, '16:30')}&excursions=false").json()
    assert set(r) == {"trades", "stats", "open_since", "accounts"} and r["accounts"] == ["Algo-2", "Live-1", "Sim101"]
    assert set(r["stats"]) == {"trades", "open", "net", "commission", "wins", "losses", "scratch", "win_rate", "avg_win", "avg_loss", "profit_factor",
                               "largest_win", "largest_loss", "days"}
    assert set(r["trades"][0]) == {"account", "symbol", "contract", "side", "qty", "entry_ts", "exit_ts", "entry", "exit", "points", "gross", "commission",
                                   "net", "open", "fills", "first_price", "last_price", "from_position", "unseen_exit", "key", "traded"}
    assert "mae" in api.get(f"/api/journal?start={ct(D, '00:00')}&end={ct(D, '16:30')}").json()["trades"][0]


# ---- failures -------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("what", ["match", "init"])
def test_a_failing_matcher_leaves_the_rest(api, monkeypatch, caplog, what):
    from chartsrv import journal_levels

    def boom(self, *a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(journal_levels.Matcher, "match" if what == "match" else "__init__", boom)
    r = report(api)
    assert r["summary"]["net"] == -245.4 and r["levels"]["reasons"] == {"error": 5} and r["levels"]["none"]["n"] == 5
    assert len([x for x in caplog.records if "not matched" in x.message]) == 1


def test_notes_that_cannot_be_read_leave_the_trades(api, monkeypatch):
    from chartsrv import journal_notes
    monkeypatch.setattr(journal_notes, "load", lambda *a: 1 / 0)
    assert report(api)["total"] == 5 and report(api)["trades"][0]["tags"] == []


def test_a_report_nobody_waits_for_any_more_is_not_made(api, monkeypatch):
    """Five quick filter clicks: the page drops the asks before the last one, and they must not hold up its answer. Asked
    through the whole app, whose login step hides from request.is_disconnected() that the page is gone."""
    from chartsrv.app import app
    made, whole = [], jr.build
    monkeypatch.setattr(jr, "build", lambda *a: made.append(1) or whole(*a))

    async def ask(leaves):
        told, sent = [{"type": "http.request", "body": b"", "more_body": False}], []

        async def receive():
            if not told and not leaves:
                await asyncio.sleep(30)
            return told.pop() if told else {"type": "http.disconnect"}

        async def send(m):
            sent.append(m)
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http", "path": "/api/journal/report",
                 "raw_path": b"/api/journal/report", "query_string": b"range=today", "root_path": "", "headers": [(b"host", b"testserver")],
                 "client": ("127.0.0.1", 5000), "server": ("testserver", 80)}
        try:
            await app(scope, receive, send)
        except Exception as e:   # noqa: BLE001   (the answer to a page that is gone)
            sent.append(e)
        return sent
    api.portal.call(ask, True)
    assert made == []
    sent = api.portal.call(ask, False)
    assert (sent[0]["status"], made) == (200, [1]) and json.loads(b"".join(m.get("body", b"") for m in sent[1:]))["total"] == 5


def test_a_report_and_a_save_write_on_no_other_connection(api):
    """watch_db takes a commit of another connection for another program's and restarts the server."""
    st = market().store
    before = api.portal.call(st.data_version)
    api.portal.call(st.set_setting, "contract_rolled_at", {"ES": ct(MON, "09:00")})
    note(api, report(api)["trades"][0], tags=["News"])
    api.put("/api/journal/settings", json={"at": 4})
    api.post("/api/journal/tags/rename", json={"from": "News", "to": "Press"})
    assert api.portal.call(st.data_version) == before
    assert api.portal.call(st.get_setting, "journal_rolls") == {"ES": [ct(MON, "09:00")]}


def test_the_rolls_are_kept_as_they_are_seen(app_env, caplog):
    st = Store(app_env / "r.db")
    assert jr.rolls(st) == {} and st.get_setting("journal_rolls") is None
    st.set_setting("contract_rolled_at", {"ES": 200, "NQ": 5, "bad": None})
    assert jr.rolls(st) == {"ES": [200], "NQ": [5]} == st.get_setting("journal_rolls")
    st.set_setting("contract_rolled_at", {"ES": 900})
    before = st.db.total_changes
    assert jr.rolls(st) == {"ES": [200, 900], "NQ": [5]} and st.db.total_changes == before + 1
    assert jr.rolls(st) == {"ES": [200, 900], "NQ": [5]} and st.db.total_changes == before + 1   # nothing new: nothing written
    st.set_setting("journal_rolls", {"ES": "x", "NQ": [5, "y", True]})
    assert jr.rolls(st) == {"ES": [900], "NQ": [5]}
    st.close()


# ---- a trade's picture ---------------------------------------------------------------------------------------------------------------------------------

def test_the_bars_of_a_picture(app_env):
    a = ct(D, "00:00")
    with client() as c:
        st = market().store
        c.portal.call(st.insert_bars_if_missing, "ES", [bar(a + i * MIN, 100 + i, 101 + i, 99 + i, 100.5 + i) for i in range(1440)])
        get = lambda s, e, sym="ES": c.get("/api/journal/bars", params={"symbol": sym, "start": s, "end": e})   # noqa: E731
        r = get(a, a + 240 * MIN).json()
        assert r["step"] == 1 and len(r["bars"]) == 240 and r["bars"][0] == [a, 100, 101, 99, 100.5]
        r = get(a, a + 241 * MIN).json()
        assert r["step"] == 2 and len(r["bars"]) == 121 and r["bars"][0] == [a, 100, 102, 99, 101.5]
        assert [get(a, a + n * MIN).json()["step"] for n in (480, 481, 1200, 1201, 1440)] == [2, 5, 5, 15, 15]
        assert get(a, a).json() == {"step": 1, "bars": []}
        assert get(a, a, "XX").status_code == 404 and get(0, 367 * 86_400_000).status_code == 400 and get(a, a - 1).status_code == 400


def test_an_old_database_and_the_old_schema(app_env):
    db = sqlite3.connect(app_env / "chart.db")
    db.executescript(SCHEMA)
    db.execute("DROP TABLE trade_notes")
    db.commit()
    db.close()
    with client() as c:
        assert report(c, range="all")["trades"] == [] and report(c, range="all")["from"] is None
