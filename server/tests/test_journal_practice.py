"""Practice trades (bar replay) in the Journal: read from the practice_fills table another part of the app keeps, here one
with the same columns. A source of their own, by when they were practiced; those of days already seen only by name."""
from datetime import date

import pytest

from chartsrv import journal_report as jr
from chartsrv.store import Store
from test_journal import fill
from test_journal_levels import bar, ct
from test_journal_report import MIN, app_env, at_time, client, market, note, report  # noqa: F401 (fixtures)

TABLE = """CREATE TABLE practice_fills (
    account TEXT NOT NULL, symbol TEXT NOT NULL, contract TEXT NOT NULL, ts INTEGER NOT NULL, price REAL NOT NULL, qty INTEGER NOT NULL, side INTEGER NOT NULL,
    point_value REAL NOT NULL, commission REAL NOT NULL, exec_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, name TEXT NOT NULL,
    session_id INTEGER NOT NULL, run_id INTEGER NOT NULL, trade INTEGER NOT NULL, basis TEXT NOT NULL, seen INTEGER NOT NULL DEFAULT 0,
    mark TEXT NOT NULL DEFAULT '', placed INTEGER NOT NULL, made INTEGER NOT NULL) WITHOUT ROWID"""
NOW = ct(date(2026, 12, 22), "16:30")
FEB = date(2026, 2, 10)            # the market day replayed, ten months ago
_n = [0]


def fills(run, day, at, side, px, out_at, out_px, made, acct="Practice", marks=("", ""), comm=0.0):
    """One round trip (out_at None: still open) of a run."""
    out = []
    for t, s, p, mk, dm in ((at, side, px, marks[0], 0), (out_at, -side, out_px, marks[1], 1000)):
        if t is not None:
            _n[0] += 1
            out.append((acct, "ES", f"ES #{run}", ct(day, t), p, 1, s, 50.0, comm, f"P{run:06d}-{_n[0]:05d}", "o", "Buy market", 1, run, 1, "open", 0, mk, made, made + dm))
    return out


def store(c, *rows, table=TABLE):
    def go():
        db = market().store.db
        with db:
            if table:
                db.execute(table)
            db.executemany(f"INSERT INTO practice_fills VALUES ({','.join('?' * 20)})", [x for r in rows for x in r])
    c.portal.call(go)


@pytest.fixture
def c(app_env, at_time):   # noqa: F811
    at_time(NOW)
    with client() as c:
        yield c


def practice(c, *only, **q):
    return report(c, *only, source="practice", **{"range": "all", **q})


def test_no_table_or_another_shape_is_no_practice(c):
    r = practice(c, view="full")
    assert (r["trades"], r["accounts"], r["summary"]["trades"], r["to"]) == ([], [], 0, "2026-12-22")
    j = c.get("/api/journal?start=0&end=4000000000000&source=practice").json()
    assert (j["trades"], j["accounts"], j["open_since"]) == ([], [], None)
    c.portal.call(lambda: market().store.db.execute("CREATE TABLE practice_fills (account TEXT, ts INTEGER)") and None)
    assert practice(c)["trades"] == [] and c.get("/api/journal?start=0&end=4000000000000&source=practice").json()["trades"] == []
    assert c.get("/api/journal/report", params={"source": "sim"}).status_code == 422


def test_an_old_market_day_practiced_a_minute_ago_is_in_today(c):
    store(c, fills(12, FEB, "09:00", 1, 6900, "09:30", 6902, NOW - 2 * MIN), fills(11, date(2026, 3, 3), "09:00", 1, 6900, "09:30", 6901, NOW - 86_400_000))
    whole = c.get("/api/journal/report", params={"source": "practice"}).json()    # no range: all
    assert (whole["total"], whole["from"]) == (2, "2026-12-21")
    assert [practice(c, range=x)["total"] for x in ("7", "today", "month")] == [2, 1, 2]
    t = practice(c, range="today")["trades"][0]
    assert (t["date"], t["day"], t["made"], t["entry_ts"]) == ("2026-02-10", "2026-12-22", NOW - 2 * MIN + 1000, ct(FEB, "09:00"))
    assert practice(c)["days"] == [{"date": "2026-12-21", "net": 50, "trades": 1, "on": False}, {"date": "2026-12-22", "net": 100, "trades": 1, "on": False}]
    assert practice(c, "day:2026-12-21")["total"] == 1 and practice(c, "tod:0900", "dow:tue")["total"] == 2   # the market's time and weekday


def test_practice_and_live_never_meet(c):
    st = market().store
    for i, f in enumerate((fill(NOW - 60 * MIN, 1, 1, 6900.0, "P000012-00001"), fill(NOW - 50 * MIN, -1, 1, 6901.0, "z"))):
        c.portal.call(st.add_fill, {**f, "exec_id": ("P000012-00001", "z")[i]})
    rows = fills(12, FEB, "09:00", 1, 6900, "09:30", 6902, NOW - 2 * MIN)
    store(c, [(*rows[0][:9], "P000012-00001", *rows[0][10:]), rows[1]])
    live, prac = report(c, range="all"), practice(c)
    assert (live["total"], prac["total"], live["summary"]["net"], prac["summary"]["net"]) == (1, 1, 45.92, 100)
    assert "made" not in live["trades"][0] and live["trades"][0]["key"] == prac["trades"][0]["key"] == "P000012-00001"
    note(c, live["trades"][0], tags=["News"])                                 # the same key in both: two notes
    note(c, {**prac["trades"][0], "account": "Practice: an old name"}, tags=["Planned"], source="practice")   # (its account now)
    assert report(c, range="all")["trades"][0]["tags"] == ["News"] and practice(c)["trades"][0]["tags"] == ["Planned"]
    assert [len(c.get(f"/api/journal?start=0&end=4000000000000{x}").json()["trades"]) for x in ("", "&source=practice")] == [1, 1]
    assert c.get("/api/journal?start=0&end=4000000000000").json()["accounts"] == ["Sim101"]


def test_days_already_seen_stay_out_unless_named(c):
    store(c, fills(12, FEB, "09:00", 1, 6900, "09:30", 6902, NOW - MIN), fills(13, FEB, "10:00", 1, 6900, "10:30", 6897.8, NOW - MIN, "Practice (seen)"))
    r = practice(c)
    assert (r["summary"]["trades"], r["summary"]["net"], r["total"]) == (1, 100, 1)
    assert r["accounts"] == [{"name": "Practice", "trades": 1, "net": 100, "on": True, "seen": False},
                             {"name": "Practice (seen)", "trades": 1, "net": -110, "on": False, "seen": True}]
    both = practice(c, "account:Practice", "account:Practice (seen)")
    assert both["summary"]["net"] == -10 and [a["on"] for a in both["accounts"]] == [True, True]
    q = "/api/journal?start=0&end=4000000000000&source=practice"
    j = c.get(q).json()
    assert (j["stats"]["net"], j["stats"]["trades"], j["accounts"]) == (100, 1, ["Practice", "Practice (seen)"])
    assert c.get(q + "&account=Practice (seen)").json()["stats"]["net"] == pytest.approx(-110)


def test_a_run_practiced_over_midnight_gives_its_open_trade_no_later_trade_s_note(c):
    late = ct(date(2026, 12, 10), "23:58")
    one, two = fills(7, FEB, "09:00", 1, 6900, "09:30", 6904, late, acct="Practice"), fills(7, FEB, "10:00", 1, 6903, "10:09", 6901, late + 8 * MIN)
    store(c, [one[0], (*one[1][:19], late + 5 * MIN)], two)
    note(c, practice(c)["trades"][0], tags=["Chased"], note="late", source="practice")
    r = practice(c, range="custom", **{"from": "2026-12-10", "to": "2026-12-10"})
    assert ([(t["key"], t["open"], t["tags"], t["note"]) for t in r["trades"]], r["orphans"]) == ([(one[0][9], True, [], "")], [])
    assert [t["tags"] for t in practice(c)["trades"]] == [["Chased"], []]


def test_the_curve_says_the_day_practiced(c):
    """Its points are in the order practiced; the market's time alone would run back and forth under them."""
    store(c, fills(12, date(2026, 11, 6), "09:00", 1, 6900, "09:16", 6902, NOW - 4 * 86_400_000), fills(13, FEB, "09:00", 1, 6900, "09:30", 6901, NOW - MIN))
    r = practice(c)
    assert [(p[0], p[2], p[4]) for p in r["curve"]] == [(ct(date(2026, 11, 6), "09:16"), 100, "2026-12-18"), (ct(FEB, "09:30"), 150, "2026-12-22")]
    assert r["summary"]["drawdown"]["max"] == 0


def test_two_replays_of_one_morning_in_the_order_practiced(c):
    a, b = NOW - 200 * MIN, NOW - 100 * MIN
    store(c, fills(12, FEB, "08:30", 1, 6900, "08:31", 6896, a), fills(12, FEB, "09:00", 1, 6900, "09:30", 6896, a + MIN),
          fills(13, FEB, "08:32", 1, 6900, "08:35", 6906, b), fills(13, FEB, "08:40", 1, 6900, "09:00", 6906, b + MIN))
    r = practice(c)
    assert (r["summary"]["drawdown"]["max"], r["summary"]["run"]["n"], r["summary"]["entries"]) == (400, 2, 4)
    assert [p[2] for p in r["curve"]] == [-200, -400, -100, 200] and [t["exit_ts"] for t in r["trades"]] == [ct(FEB, x) for x in ("09:00", "08:35", "09:30", "08:31")]


def test_an_open_trade_shows_nothing_of_after_the_clock(c):
    """Bars go on for months after the replay's clock."""
    st = market().store
    c.portal.call(st.insert_bars_if_missing, "ES", [bar(ct(FEB, "09:00") + i * MIN, 6900 + i, 6901 + i, 6899 + i) for i in range(300)])
    store(c, fills(12, FEB, "09:05", 1, 6905, None, None, NOW - 2 * MIN), fills(13, FEB, "09:05", 1, 6905, "09:20", 6920, NOW - 9 * MIN))
    held, done = practice(c)["trades"]
    assert held["open"] and (held["mae"], held["mfe"], held["pic"]) == (None, None, [ct(FEB, "08:35"), ct(FEB, "09:06")])
    assert (done["mae"], done["mfe"], done["pic"]) == (1, 16, [ct(FEB, "08:35"), ct(FEB, "09:21")])   # the exit's own minute, no more
    j = c.get("/api/journal?start=0&end=4000000000000&source=practice").json()["trades"]
    assert {(t["open"], t["mfe"]) for t in j} == {(True, None), (False, 16)}
    assert practice(c, range="today")["summary"]["open"] == 1


def test_marks_and_orphans(c):
    store(c, fills(12, FEB, "09:00", 1, 6900, "09:30", 6902, NOW - MIN, marks=("seen before", "stop assumed; seen before")),
          fills(11, FEB, "09:00", 1, 6900, "09:30", 6901, NOW - 3 * 86_400_000))
    new, old = practice(c)["trades"]
    assert (new["mark"], old["mark"]) == ("seen before; stop assumed", "")
    note(c, old, tags=["News"], source="practice")
    note(c, new, note="gone soon", source="practice")
    assert practice(c, range="custom", **{"from": "2026-12-01", "to": "2026-12-18"})["orphans"] == []   # (practiced after it: not read, not lost)
    c.portal.call(lambda: market().store.db.execute("DELETE FROM practice_fills WHERE run_id=12") and market().store.db.commit())
    r = practice(c, range="custom", **{"from": "2026-12-01", "to": "2026-12-02"})
    assert [o["note"] for o in r["orphans"]] == ["gone soon"] and r["orphans"][0]["contract"] == "ES #12"


def test_the_table_without_made_goes_by_the_market_s_time(tmp_path):
    st = Store(tmp_path / "c.db")
    st.db.execute(TABLE.replace(", placed INTEGER NOT NULL, made INTEGER NOT NULL", "").replace("    mark TEXT NOT NULL DEFAULT ''", "    x TEXT"))
    st.db.execute("INSERT INTO practice_fills VALUES ('Practice','ES','ES #1',5,1.0,1,1,1.0,0,'a','o','n',1,1,1,'open',0,NULL)")
    assert [(r["made"], r["mark"]) for r in jr.practice_rows(st.db)] == [(5, "")] and jr.practice_rows(st.db, made_before=5) == []
    st.close()


def test_the_same_numbers_as_the_report(c):
    """/api/journal and the report agree on one account's trades."""
    store(c, *(fills(20 + i, FEB, "09:00", 1, 6900, "09:30", 6900 + x, NOW - MIN * (9 - i), comm=2.87) for i, x in enumerate((2, -3, 4, 0))))
    a, b = c.get("/api/journal?start=0&end=4000000000000&source=practice&account=Practice").json()["stats"], practice(c, "account:Practice")["summary"]
    assert (a["trades"], round(a["net"], 2), round(a["win_rate"], 2), round(a["profit_factor"], 4)) == (b["trades"], b["net"], b["win_rate"], b["profit_factor"])
