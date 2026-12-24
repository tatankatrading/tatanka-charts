"""Practice trading's service and routes (chartsrv/practice_service.py), on the app with stored bars and trades and no feed: the
scripted morning of test_practice.py through the page's own requests, runs over a restart and a lost answer, trades placed
where the chart had already shown what came next kept apart, sessions, settings, old databases and backups, Random day."""
import json
import sqlite3
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from test_practice import MORNING, ms

from chartsrv import app as app_mod
from chartsrv import backup, practice_service, sessions
from chartsrv.models import Bar, Tick
from chartsrv.practice_service import MIN, Practice
from chartsrv.sessions import CT
from chartsrv.store import Store

DAY = 86_400_000
M30 = ms(10, 8, 30)   # Dec 10 2026, 08:30 CT


def b1(t, o, h, lo, c):
    return Bar(t=t, o=o, h=h, l=lo, c=c, v=10)


def morning(day=10):
    """The night before at 6900, the scripted morning from 08:30, then flat at 6901 to 10:00."""
    a = ms(day, 8, 30)
    return [b1(a - i * MIN, 6900, 6900.25, 6899.75, 6900) for i in range(90, 0, -1)] \
        + [b1(a + i * MIN, *x) for i, x in enumerate(MORNING)] \
        + [b1(a + i * MIN, 6901, 6901.25, 6900.75, 6901) for i in range(len(MORNING), 90)]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "none")
    store = Store(tmp_path / "chart.db")
    store.insert_bars_if_missing("ES", morning())
    store.close()
    from fastapi.testclient import TestClient
    with TestClient(app_mod.app) as c:
        c.db_path = tmp_path / "chart.db"
        c.market = app_mod.app.state.market
        yield c


def add(c, bars=(), ticks=(), sym="ES"):
    if bars:
        c.portal.call(c.market.store.insert_bars_if_missing, sym, list(bars))
    if ticks:
        c.portal.call(c.market.store.write, [Tick(sym, t, p, 1, 1) for t, p in ticks], [])


def rows(c, sql, *args):
    db = sqlite3.connect(f"file:{c.db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in db.execute(sql, args)]
    finally:
        db.close()


class Page:
    """What the page sends: its run, an id of its own per action, the fills it holds, since when its chart has shown its symbol
    (`jump`: a new start)."""
    made = 0

    def __init__(self, c, sym="ES", **kw):
        Page.made += 1
        self.c, self.run, self.fills, self.n, self.kw, self.me, self.since = c, None, [], 0, {"symbol": sym, **kw}, Page.made, None

    def jump(self, at, sym=None):
        self.since = at
        self.kw["symbol"] = sym or self.kw["symbol"]

    def act(self, op, at, status=200, **kw):
        self.n += 1
        self.since = at if self.since is None else self.since
        r = self.c.post("/api/practice/act", json={"run": self.run, "id": f"{self.me}-{self.n}", "op": op, "at": at, "since": self.since,
                                                   "have": len(self.fills), **self.kw, **kw})
        assert r.status_code == status, (r.status_code, r.text)
        d = r.json()
        if status == 200:
            self.run, self.d = d["run"]["id"], d
            self.fills += d["fills"]
            return d["run"]
        return d["detail"]

    def book(self, sym="ES"):
        return self.d["run"]["books"][sym]


def the_morning(c, after_last, day=10):
    """2.9's scripted morning, by the page's requests. after_last: the clock's steps after the 08:35 order, in minutes."""
    p, t = Page(c), [ms(day, 8, 30 + i) for i in range(9)]
    p.act("order", t[0], side=1, type="market", qty=2, stop=16, target=32)
    p.act("advance", t[1])
    b = p.book()
    assert (b["qty"], b["avg"], b["stop"], b["target"], b["last"], b["open_usd"], b["open_pts"]) == (2, 6900.25, 6896.25, 6908.25, 6903.0, 275.0, 2.75)
    p.act("order", t[1], side=-1, type="limit", qty=1, price=6908.0)
    assert p.book()["orders"][0]["exit"] is True
    p.act("advance", t[2])
    p.act("advance", t[3])
    assert (p.book()["qty"], p.book()["open_usd"]) == (1, 387.5)
    p.act("breakeven", t[3])
    assert p.book()["stop"] == 6900.25
    p.act("advance", t[4])
    p.act("advance", t[5])
    assert p.book()["qty"] == 0 and p.d["run"]["net"] + p.d["run"]["seen_net"] == 363.52
    p.act("order", t[5], side=-1, type="stop", qty=1, price=6893.5, stop=16)
    at = 5
    for step in after_last:
        at += step
        p.act("advance", t[at])
    return p


def journal_has(path, param=None):
    r = next((r for r in app_mod.app.routes if getattr(r, "path", "") == path), None)
    return r is not None and (param is None or any(q.name == param for q in r.dependant.query_params))


# ---- the morning ------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("steps", [(1, 1, 1), (3,)])
def test_the_scripted_morning(client, steps):
    p = the_morning(client, steps)
    run = p.d["run"]
    assert (run["net"], run["ntrades"], run["nseen"], run["nfills"]) == (145.28, 2, 0, 5) and run["account"] == "Practice"
    assert [(f["side"] * f["qty"], f["price"], f["name"], f["mark"]) for f in p.fills] == [
        (2, 6900.25, "Buy market", ""), (-1, 6908.0, "Sell limit", ""), (-1, 6900.0, "Stop", ""), (-1, 6893.25, "Sell stop", ""), (1, 6897.5, "Stop", "stop assumed")]
    assert [round(t["net"], 2) for t in client.get(f"/api/practice/runs/{p.run}").json()["trades"]] == [363.52, -218.24]
    r = client.get("/api/practice/results", params={"session": 1}).json()
    assert (round(r["stats"]["net"], 2), r["stats"]["trades"], round(r["stats"]["profit_factor"], 2), r["assumed"], r["seen"]["trades"]) == (145.28, 2, 1.67, 1, 0)
    assert [t["mark"] for t in r["trades"]] == ["stop assumed", ""]   # newest first
    span = {"start": M30 - DAY, "end": M30 + DAY}
    if journal_has("/api/journal", "source"):
        got = client.get("/api/journal", params={**span, "source": "practice"}).json()
        assert (round(got["stats"]["net"], 2), got["stats"]["trades"]) == (145.28, 2)
    live = client.get("/api/journal", params=span).json()   # nothing of it among the real ones
    assert live["trades"] == [] and rows(client, "SELECT COUNT(*) AS n FROM fills")[0]["n"] == 0


def test_the_fills_table_starts_with_the_real_ones_columns(client):
    from chartsrv import journal
    the_morning(client, (3,))
    f = rows(client, "SELECT * FROM practice_fills ORDER BY exec_id")
    assert tuple(f[0])[:len(journal.FIELDS)] == journal.FIELDS
    assert (f[0]["contract"], f[0]["exec_id"], f[0]["commission"], f[0]["point_value"], f[0]["trade"]) == ("ES #1", "P000001-00001", 5.74, 50.0, 1)
    assert [x["basis"] for x in f] == ["open", "minute", "minute", "minute", "minute"] and f[0]["ts"] == M30 and f[0]["placed"] == M30
    assert all(a["ts"] < b["ts"] and a["made"] <= b["made"] for a, b in zip(f, f[1:]))


def test_the_same_day_practiced_twice(client):
    one = the_morning(client, (3,)).d["run"]
    two = the_morning(client, (1, 2)).d["run"]
    assert (one["id"], two["id"]) == (1, 2)
    assert (two["net"], two["ntrades"], two["seen_net"], two["nseen"]) == (0, 0, 145.28, 2) and two["seen"]["now"] == 0   # at its end: nothing later was shown
    from chartsrv import journal
    trs = journal.trades([{k: r[k] for k in journal.FIELDS} for r in rows(client, "SELECT * FROM practice_fills")])
    assert sorted((t["account"], t["contract"], round(t["net"], 2)) for t in trs) == [
        ("Practice", "ES #1", -218.24), ("Practice", "ES #1", 363.52), ("Practice (seen)", "ES #2", -218.24), ("Practice (seen)", "ES #2", 363.52)]
    r = client.get("/api/practice/results", params={"session": 1}).json()
    assert round(r["stats"]["net"], 2) == 145.28 and (r["seen"]["trades"], round(r["seen"]["net"], 2)) == (2, 145.28)
    assert [t["mark"] for t in r["trades"][:2]] == ["seen before; stop assumed", "seen before"]
    o = client.get("/api/practice", params={"symbol": "ES"}).json()
    assert o["sessions"] == [{"id": 1, "name": "Practice", "account": "Practice", "trades": 2, "net": 145.28, "seen_trades": 2}] and o["open"] == []


# ---- hindsight ------------------------------------------------------------------------------------------------------------------------
def seen(c, lo, hi, sym="ES", status=200):
    r = c.post("/api/practice/seen", json={"symbol": sym, "lo": lo, "hi": hi})
    assert r.status_code == status, r.text


def marked(c, at, sym="ES"):
    """Whether an order at `at` would be marked, for a chart with no run."""
    d = c.get("/api/practice/seen", params={"symbol": sym, "at": at}).json()
    return {k: d[k] for k in ("now", "until")}


def spans(c):
    return [(r["market"], r["lo"], r["hi"]) for r in rows(c, "SELECT * FROM practice_seen ORDER BY market, lo")]


def test_a_jump_ahead_shows_nothing_of_the_days_between(client):
    """What an action marks as shown begins where the chart's present stretch does, not where the run began: a day a jump passed
    over stays clean, and stays one of Random day's. Flat or with a trade open, and for the run's other symbol."""
    d7, d8, d9 = ms(7, 9), ms(8, 9), ms(9, 9)
    for sym, p in (("ES", 6900), ("NQ", 25000)):
        for d in (d7, d8, d9):
            add(client, [b1(d - 5 * MIN + i * MIN, p, p + 0.25, p - 0.25, p) for i in range(30)], sym=sym)

    def clean(sym):
        q = Page(client, sym)
        q.act("order", d8, side=1, type="market", qty=1)
        q.act("advance", d8 + MIN)
        q.act("end", d8 + MIN)
        got = {r["account"] for r in rows(client, "SELECT account FROM practice_fills WHERE run_id=?", q.run)}

        def wipe():
            with client.market.store.db as db:
                for t in ("seen", "fills", "runs"):
                    db.execute(f"DELETE FROM practice_{t}")
        client.portal.call(wipe)
        return got == {"Practice"}
    # flat, then an order two days on
    p = Page(client)
    p.act("order", d7, side=1, type="market", qty=1)
    p.act("close", d7 + MIN)
    p.act("advance", d7 + 2 * MIN)
    p.jump(d9)
    p.act("order", d9, side=1, type="market", qty=1)
    p.act("advance", d9 + MIN)
    assert spans(client) == [("ES", d7, d7 + 2 * MIN), ("ES", d9, d9 + MIN)] and marked(client, d8)["now"] == 0 and clean("ES")
    # a trade open on the way
    p = Page(client)
    p.act("order", d7, side=1, type="market", qty=1)
    p.act("advance", d7 + 2 * MIN)
    p.jump(d9)
    p.act("advance", d9)
    p.act("advance", d9 + MIN)
    assert spans(client) == [("ES", d7, d7 + 2 * MIN), ("ES", d9, d9 + MIN)] and clean("ES")
    # NQ, on the chart only from there on; ES still held, its P&L beside NQ's chart: both, from there
    p = Page(client)
    p.act("order", d7, side=1, type="market", qty=1)
    p.act("advance", d7 + 2 * MIN)
    p.jump(d9)
    p.act("advance", d9 + MIN)
    p.jump(d9 + MIN, "NQ")
    p.act("order", d9 + MIN, side=1, type="market", qty=1)
    p.act("advance", d9 + 3 * MIN)
    assert spans(client) == [("ES", d7, d7 + 2 * MIN), ("ES", d9, d9 + 3 * MIN), ("NQ", d9 + MIN, d9 + 3 * MIN)] and clean("NQ")
    # a start that can't be is no span
    p = Page(client)
    p.jump(0)
    p.act("order", d9, side=1, type="market", qty=1)
    p.jump(d9 + 5 * MIN)
    p.act("advance", d9 + MIN)
    assert spans(client) == []


def test_a_trade_becomes_seen_by_a_stop_moved_where_the_chart_had_gone_on(client, monkeypatch):
    moved = []
    monkeypatch.setattr(practice_service, "journal_notes", SimpleNamespace(move=lambda store, source, old, new, keys=None: moved.append((source, old, new, keys)),
                                                                           drop=lambda *a: None))
    p = Page(client)
    p.act("order", M30, side=1, type="market", qty=2, stop=16)
    p.act("advance", M30 + MIN)
    p.act("order", M30 + MIN, side=-1, type="limit", qty=1, price=6906.0)
    p.act("advance", M30 + 2 * MIN)
    assert {f["account"] for f in rows(client, "SELECT account FROM practice_fills")} == {"Practice"} and p.book()["qty"] == 1
    seen(client, M30, M30 + 5 * MIN)   # another replay of that day went on to 08:35
    p.act("protect", M30 + 2 * MIN, stop=6896.25)   # where it is already: nothing changed
    assert p.book()["seen"] == 0 and moved == []
    run = p.act("protect", M30 + 2 * MIN, stop=6898.0)
    assert run["seen"] == {"now": 1, "until": M30 + 5 * MIN}
    f = rows(client, "SELECT * FROM practice_fills ORDER BY exec_id")
    assert [(x["account"], x["seen"], x["mark"]) for x in f] == [("Practice (seen)", 1, "seen before"), ("Practice (seen)", 1, "")]
    assert moved == [("practice", "Practice", "Practice (seen)", ["P000001-00001", "P000001-00002"])]
    run = p.act("advance", M30 + 6 * MIN)   # stopped out: counted apart
    assert (run["net"], run["ntrades"], run["nseen"]) == (0, 0, 1) and run["seen_net"] == 151.02 and len(moved) == 1


def test_a_span_that_ends_inside_a_run(client):
    seen(client, M30 - 60 * MIN, M30 + 2 * MIN)
    p = Page(client)
    p.act("order", M30, side=1, type="market", qty=1)
    p.act("advance", M30 + 2 * MIN)
    p.act("close", M30 + 2 * MIN)   # nothing later was shown from here on, but the trade was entered where it was
    p.act("advance", M30 + 3 * MIN)
    p.act("order", M30 + 3 * MIN, side=-1, type="market", qty=1)
    p.act("advance", M30 + 5 * MIN)
    p.act("close", M30 + 5 * MIN)
    run = p.act("advance", M30 + 6 * MIN)
    assert (run["ntrades"], run["nseen"]) == (1, 1)
    # in 6900.25, out at 08:32's open 6906.00 less a tick; then short at 6907.75, out at 08:35's 6900.00 and a tick
    assert (run["seen_net"], run["net"]) == (round(5.5 * 50 - 5.74, 2), round(7.5 * 50 - 5.74, 2))


def test_a_micro_sees_what_its_full_size_future_showed(client):
    add(client, morning(), sym="MES")
    seen(client, M30, M30 + 30 * MIN)
    assert Page(client, "MES").act("order", M30, side=1, type="market", qty=1)["seen"] == {"now": 1, "until": M30 + 30 * MIN}
    assert rows(client, "SELECT * FROM practice_seen") == [{"market": "ES", "lo": M30, "hi": M30 + 30 * MIN}]


def test_the_session_trading_now_is_marked(client, monkeypatch):
    monkeypatch.setattr(practice_service, "now_ms", lambda: ms(10, 12))
    p = Page(client)
    assert p.act("order", M30, side=1, type="market", qty=1)["seen"] == {"now": 2, "until": None}
    p.act("advance", M30 + MIN)
    assert p.fills[0]["mark"] == "today's session" and rows(client, "SELECT account FROM practice_fills")[0]["account"] == "Practice (seen)"
    monkeypatch.setattr(practice_service, "now_ms", lambda: ms(10, 16, 30))   # the market shut: that day is over
    assert Page(client).act("order", M30 + 2 * MIN, side=1, type="market", qty=1)["seen"]["now"] == 0


def test_an_order_while_the_market_is_shut_belongs_to_the_session_it_fills_in(client):
    """At 16:30 the 10th is over: what counts is what was shown of the 11th, whose first trade the order gets."""
    shut, eve = ms(10, 16, 30), ms(10, 17)
    add(client, [b1(eve + i * MIN, 6900, 6900.25, 6899.75, 6900) for i in range(5)])
    at = lambda t: marked(client, t)   # noqa: E731
    assert at(shut)["now"] == 0
    seen(client, ms(11, 8), ms(11, 12))   # the morning after, on the live chart as the replay began
    assert at(shut) == at(eve) == {"now": 1, "until": ms(11, 12)} and at(ms(10, 15, 59))["now"] == 0
    p = Page(client)
    p.act("order", shut, side=1, type="market", qty=1)
    p.act("advance", eve + MIN)
    assert p.fills[0]["ts"] == eve and p.fills[0]["mark"] == "seen before"
    assert rows(client, "SELECT account FROM practice_fills")[0]["account"] == "Practice (seen)"
    # over a weekend too: from Friday's close to Sunday's open
    assert at(ms(11, 16, 30))["now"] == 0
    seen(client, ms(13, 18), ms(13, 20))
    assert at(ms(11, 16, 30)) == {"now": 1, "until": ms(13, 20)}


def test_the_spans_route(client):
    seen(client, M30, M30 + MIN)
    seen(client, M30 + MIN, M30 + 3 * MIN)
    seen(client, M30 + 10 * MIN, M30 + 12 * MIN)
    assert [(r["lo"], r["hi"]) for r in rows(client, "SELECT lo, hi FROM practice_seen ORDER BY lo")] == [(M30, M30 + 3 * MIN), (M30 + 10 * MIN, M30 + 12 * MIN)]
    at = lambda t: marked(client, t)   # noqa: E731
    assert at(M30) == {"now": 1, "until": M30 + 12 * MIN} and at(M30 + 12 * MIN) == {"now": 0, "until": None} and at(M30 - DAY) == {"now": 0, "until": None}
    seen(client, M30, 4_000_000_000_000)   # to the end of time: cut at now
    assert rows(client, "SELECT MAX(hi) AS hi FROM practice_seen")[0]["hi"] <= practice_service.now_ms()
    for lo, hi, sym, status in ((M30, M30, "ES", 400), (M30 + 1, M30, "ES", 400), (1, M30, "ES", 400), (M30, M30 + 1, "ZZ", 404)):
        seen(client, lo, hi, sym, status)


def test_an_open_trade_shows_nothing_of_the_future(client):
    a = ms(10, 10, 35)
    add(client, [b1(a + i * MIN, 6912, 6912.25, 6911.75, 6912) for i in range(-5, 5)] + [b1(a + i * MIN, 6930, 6950, 6929, 6950) for i in range(5, 60)])
    p = Page(client)
    p.act("order", a, side=1, type="market", qty=1, stop=20)
    p.act("advance", a + 5 * MIN)
    assert (p.book()["avg"], p.book()["last"]) == (6912.25, 6912.0)
    answers = [p.d, client.get(f"/api/practice/runs/{p.run}").json(), client.get("/api/practice", params={"symbol": "ES"}).json(),
               client.get("/api/practice/results", params={"session": 1}).json()]
    # a clock inside a minute: that minute's bar is not read, its close included
    q = Page(client)
    q.act("order", a + 5 * MIN + 30_000, side=1, type="limit", qty=1, price=6900)
    assert q.book()["last"] == 6912.0
    text = json.dumps([*answers, q.d])
    assert not any(x in text for x in ("6930", "6950", "6929"))
    if journal_has("/api/journal", "source"):
        t = client.get("/api/journal", params={"start": a - DAY, "end": a + DAY, "source": "practice"}).json()["trades"][0]
        assert t["open"] and t.get("mae") is None and t.get("mfe") is None
    if journal_has("/api/journal/report"):
        r = client.get("/api/journal/report", params={"source": "practice"}).json()
        assert all(t.get("mae") is None and t.get("mfe") is None for t in r["trades"] if t["open"])


def test_practice_and_the_journal_agree(client):
    if not journal_has("/api/journal/report"):
        pytest.skip("the Journal's report is not here yet")
    the_morning(client, (3,))
    the_morning(client, (3,))   # (seen: in neither number)
    mine = client.get("/api/practice/results", params={"session": 1}).json()["stats"]
    rep = client.get("/api/journal/report", params={"source": "practice", "range": "all", "only": "account:Practice"}).json()
    st = rep.get("stats") or rep.get("summary")
    assert (round(st["net"], 2), st["trades"]) == (round(mine["net"], 2), mine["trades"]) == (145.28, 2)
    assert abs(st["win_rate"] - mine["win_rate"]) < 0.01 and abs(st["profit_factor"] - mine["profit_factor"]) < 0.01


# ---- the clock, lost answers, a restart ----------------------------------------------------------------------------------------------------
def test_going_back_ends_the_run_and_counts_it(client):
    p = Page(client)
    p.act("order", M30, side=1, type="market", qty=2)
    p.act("order", M30, side=1, type="limit", qty=1, price=6890)
    p.act("advance", M30 + MIN)
    assert "already gone past" in p.act("order", M30, 409, side=1, type="market", qty=1)
    run = p.act("end", M30 + MIN, why="back")
    assert p.fills[-1]["price"] == 6902.75 and p.fills[-1]["mark"] == "closed by going back" and p.fills[-1]["basis"] == "last"
    assert run["ended"] and run["books"]["ES"]["orders"] == [] and run["net"] == 2 * 2.5 * 50 - 11.48
    assert p.act("advance", M30 + 2 * MIN, 409) == "This practice run has ended."


def test_an_answer_that_got_lost(client):
    p = Page(client)
    first = {"run": None, "id": "a1", "op": "order", "at": M30, "symbol": "ES", "side": 1, "type": "market", "qty": 1, "stop": 16}
    one, two = (client.post("/api/practice/act", json=first).json() for _ in range(2))   # sent again: its answer never came
    assert one == two and len(rows(client, "SELECT id FROM practice_runs")) == 1 and len(one["run"]["books"]["ES"]["orders"]) == 1
    p.run = one["run"]["id"]
    nxt = {**first, "run": p.run, "id": "a2", "op": "advance", "at": M30 + MIN}
    one, two = (client.post("/api/practice/act", json=nxt).json() for _ in range(2))
    assert one["fills"] == two["fills"] and len(one["fills"]) == 1 and len(rows(client, "SELECT exec_id FROM practice_fills")) == 1
    # steps that never arrived: the next action's clock brings them in, with the same fills
    whole = the_morning(client, (1, 1, 1))
    q, t = Page(client), [ms(10, 8, 30 + i) for i in range(9)]
    q.act("order", t[0], side=1, type="market", qty=2, stop=16, target=32)
    q.act("order", t[1], side=-1, type="limit", qty=1, price=6908.0)
    q.act("breakeven", t[3])
    q.act("order", t[5], side=-1, type="stop", qty=1, price=6893.5, stop=16)
    q.act("advance", t[8])
    want = [(f["ts"], f["price"], f["qty"], f["side"], f["name"]) for f in whole.fills]
    assert [(f["ts"], f["price"], f["qty"], f["side"], f["name"]) for f in q.fills] == want


def test_a_clock_at_the_end_of_a_bar_whose_hours_are_over(client, monkeypatch):
    """At 16:30 the day's last 4h bar has ended trading, but it ends at 17:00: the chart's clock, half an hour from now. Taken as now:
    nothing trades until then."""
    shut, now = ms(10, 16), [ms(10, 16, 30)]
    add(client, [b1(ms(10, 15, 30) + i * MIN, 6912, 6912.5, 6911.5, 6912) for i in range(30)] + [b1(ms(10, 17), 6920, 6920.5, 6919.5, 6920)])
    monkeypatch.setattr(practice_service, "now_ms", lambda: now[0])
    p = Page(client)
    p.act("order", ms(10, 15, 40), side=1, type="market", qty=1, stop=20)
    p.act("advance", shut)
    assert p.act("advance", ms(10, 17))["clock"] == now[0] and p.book()["qty"] == 1
    now[0] += 1000
    p.act("close", ms(10, 17))
    now[0] -= 1500   # (the PC's clock set right meanwhile)
    run = p.act("order", ms(10, 17), side=-1, type="limit", qty=1, price=6930)
    assert run["clock"] == ms(10, 16, 30) + 1000 and len(p.book()["orders"]) == 2
    now[0] = ms(10, 17, 2)
    p.act("advance", ms(10, 17, 1))
    assert (p.fills[-1]["name"], p.fills[-1]["price"], p.fills[-1]["ts"]) == ("Close", 6919.75, ms(10, 17))
    q = Page(client)   # a run that begins there
    now[0] = ms(10, 16, 30)
    q.act("order", ms(10, 17), side=1, type="market", qty=1)
    q.act("end", ms(10, 17), why="data")
    assert q.act("advance", ms(10, 17) + 11 * DAY, 400) == "at must be in the past"


def test_the_last_price_at_a_clock_inside_a_longer_bar(client):
    """For a chart with no run: at 09:55 a 1h chart's last bar is 08:00's; the last trade was a minute ago."""
    last = lambda t: client.get("/api/practice/seen", params={"symbol": "ES", "at": t}).json()["last"]   # noqa: E731
    assert last(M30 + MIN) == 6903.0 and last(M30) == 6900.0 and last(M30 - DAY) is None
    assert last(M30 + MIN + 30_000) == 6903.0   # (never the bar the clock is in: it shows what comes after)
    add(client, ticks=[(M30 + MIN + 10_000, 6904.25), (M30 + MIN + 40_000, 6907.0)])
    assert last(M30 + MIN + 30_000) == 6904.25


def test_a_restart_goes_on_where_it_was(client):
    p = Page(client)
    p.act("order", M30, side=1, type="market", qty=2, stop=16, target=32)
    p.act("advance", M30 + MIN)
    was = p.act("order", M30 + MIN, side=-1, type="limit", qty=1, price=6908.0)
    client.market.practice = None   # another server on the same database
    assert client.get(f"/api/practice/runs/{p.run}").json()["run"] == was
    o = client.get("/api/practice", params={"symbol": "ES"}).json()["open"]
    assert [(r["id"], r["clock"], r["books"]["ES"]["qty"]) for r in o] == [(1, M30 + MIN, 2)]
    run = p.act("advance", M30 + 3 * MIN)
    assert run["books"]["ES"]["qty"] == 1 and p.fills[-1]["price"] == 6908.0


def test_an_open_trade_is_found_behind_many_flat_runs(client):
    """Tabs closed without leaving the replay leave flat runs with no end: they never push an open trade out of Resume."""
    p = Page(client)
    p.act("order", M30, side=1, type="market", qty=1)
    p.act("advance", M30 + MIN)
    db = sqlite3.connect(client.db_path)
    r = db.execute("SELECT session_id, symbol, started, clock, made, ended FROM practice_runs").fetchone()
    flat = json.dumps({"books": {}, "acts": [], "fill": 0, "order": 0, "made": 0, "sum": {"net": 0.0, "ntrades": 0, "seen_net": 0.0, "nseen": 0}})
    with db:
        db.executemany("INSERT INTO practice_runs (session_id, symbol, started, clock, made, ended, state) VALUES (?,?,?,?,?,?,?)",
                       [(*r[:4], r[4] + i, None, flat) for i in range(1, 251)])
    db.close()
    assert [x["id"] for x in client.get("/api/practice?symbol=ES").json()["open"]] == [p.run]


def test_a_failed_write_changes_nothing(client, monkeypatch):
    p = Page(client)
    p.act("order", M30, side=1, type="market", qty=1, stop=16)
    was = [rows(client, f"SELECT * FROM {t}") for t in ("practice_runs", "practice_fills", "practice_seen")]
    monkeypatch.setattr(client.market.practice, "_put_span", lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("disk full")))
    assert "Nothing was recorded" in p.act("advance", M30 + MIN, 503)
    assert [rows(client, f"SELECT * FROM {t}") for t in ("practice_runs", "practice_fills", "practice_seen")] == was
    monkeypatch.undo()
    # an error in the Journal's notes takes the whole action back too, and a rename
    sid = client.post("/api/practice/sessions", json={"name": "Drives"}).json()["id"]
    monkeypatch.setattr(practice_service, "journal_notes", SimpleNamespace(move=lambda *a, **k: 1 / 0, drop=lambda *a: 1 / 0))
    assert client.patch(f"/api/practice/sessions/{sid}", json={"name": "Opens"}).status_code == 503
    assert client.delete(f"/api/practice/sessions/{sid}").status_code == 503
    assert [r["name"] for r in rows(client, "SELECT name FROM practice_sessions")] == ["Practice", "Drives"]
    p.act("advance", M30 + MIN)
    seen(client, M30, M30 + 10 * MIN)
    assert "Nothing was recorded" in p.act("protect", M30 + MIN, 503, stop=6890.0)
    assert rows(client, "SELECT account, seen FROM practice_fills") == [{"account": "Practice", "seen": 0}]
    monkeypatch.undo()
    assert p.act("protect", M30 + MIN, stop=6890.0)["books"]["ES"]["stop"] == 6890.0


# ---- old databases, backups, one writer --------------------------------------------------------------------------------------------------------
def test_an_old_database_and_a_run_number_never_given_twice(tmp_path, monkeypatch):
    path = tmp_path / "t.db"
    st = Store(path)
    assert not st.db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'practice%'").fetchall()   # made on first use
    st.insert_bars_if_missing("ES", morning())
    told = []

    def market():
        from chartsrv.config import Instrument
        s = Store(path)
        return SimpleNamespace(store=s, instruments={"ES": Instrument("ES", "E-mini", 0.25, 50, "ES", rth=("08:30", "15:00"))}, daily=None,
                               flush_for_read=lambda sym="": [], broadcast=told.append)

    def order(p, aid, sid=None, run=None, at=M30):
        import asyncio
        if sid:
            p.put_settings({"session": sid})
        fields = dict(run=run, id=aid, op="order", at=at, since=at, tied=False, symbol="ES", rth=False, daily=False, have=0, side=1, type="market", qty=1, price=None, stop=None,
                      target=None, order=None, on=True, why="back")
        return asyncio.run(p.act(SimpleNamespace(**fields, model_fields_set=set())))["run"]["id"]
    st.close()
    m = market()
    p = Practice.of(m)
    assert m.practice is p and Practice.of(m) is p
    sid = p.add_session("Drives")
    assert [order(p, "a"), order(p, "b", sid)] == [1, 2]
    p.delete_session(sid)
    assert order(p, "c") == 3   # not 2 again: a page may still hold "ES #2"
    assert p.active() == 1 and told[-1] == {"type": "journal", "source": "practice"}
    sid = p.add_session("Drives")
    order(p, "d", sid)
    p.delete_session(sid)
    b = backup.make(path, tmp_path / "backups")
    m.store.close()
    old = sqlite3.connect(path)   # a server without practice: it opens, and leaves the tables alone
    old.execute("SELECT * FROM fills")
    old.close()
    backup.restore(path, b, say=lambda *_: None)
    m = market()
    assert order(Practice.of(m), "e") >= 4 and [r[0] for r in m.store.db.execute("SELECT name FROM practice_sessions")] == ["Practice"]
    m.store.close()


def test_only_the_servers_own_connection_writes(client):
    """A commit on another connection reads as another program's, and the server restarts a minute later (app.watch_db)."""
    client.get("/api/practice")
    other = sqlite3.connect(client.db_path)
    mine, theirs = client.portal.call(client.market.store.data_version), other.execute("PRAGMA data_version").fetchone()[0]
    p = the_morning(client, (1, 2))
    seen(client, M30, M30 + 40 * MIN)
    client.get("/api/practice/days", params={"symbol": "ES"})
    client.get("/api/practice/results", params={"session": 1})
    client.post("/api/practice/sessions", json={"name": "X"})
    p.act("end", M30 + 8 * MIN)
    assert client.portal.call(client.market.store.data_version) == mine
    assert other.execute("PRAGMA data_version").fetchone()[0] != theirs
    other.close()


# ---- refusals, settings, sessions -----------------------------------------------------------------------------------------------------------------
def test_refusals(client):
    p = Page(client)
    assert p.act("advance", M30, 400) == "There is no practice run yet: place an order first."
    assert Page(client).act("order", M30 - DAY, 400, side=1, type="market", qty=1) == "No stored price before this time."
    assert "unknown symbol" in Page(client, "ZZZ").act("order", M30, 404, side=1, type="market", qty=1)
    assert Page(client).act("order", practice_service.now_ms() + 11 * DAY, 400, side=1, type="market", qty=1) == "at must be in the past"
    p.act("order", M30, side=1, type="market", qty=2)
    p.act("advance", M30 + MIN)   # long 2 at 6900.25, last 6903.00
    at = M30 + MIN
    for op, kw, text in (
            ("order", dict(side=1, type="stop", qty=1, price=6903.0), "A buy stop goes above the last price."),
            ("order", dict(side=-1, type="stop", qty=1, price=6903.0), "A sell stop goes below the last price."),
            ("order", dict(side=1, type="market", qty=101), "At most 100 contracts."),
            ("order", dict(side=1, type="market", qty=0), "At least 1 contract."),
            ("order", dict(side=1, type="limit", qty=1), "A limit order needs a price."),
            ("order", dict(side=1, type="market", qty=1, stop=0), "The stop is 1 to 10,000 ticks from the entry."),
            ("order", dict(side=1, type="market", qty=1, target=10_001), "The target is 1 to 10,000 ticks from the entry."),
            ("order", dict(side=3, type="market", qty=1), "An order needs a side and a type."),
            ("protect", dict(stop=6903.0), "A long's stop goes below the last price."),
            ("protect", dict(stop=6904.0), "A long's stop goes below the last price."),
            ("protect", dict(target=6903.0), "A long's target goes above the last price."),
            ("cancel", dict(order=99), "That order is no longer working."),
            ("change", dict(order=99, price=6890), "That order is no longer working."),
            ("close", dict(qty=3), "That is more than you hold.")):
        assert p.act(op, at, 400, **kw) == text, (op, kw)
    p.act("reverse", at)
    assert p.act("reverse", at, 400) == "A market order is waiting for the next trade already."
    p.act("cancel", at)
    p.act("order", at, side=-1, type="market", qty=4)   # through flat: short 2 from 6902.75, and the minute runs up
    p.act("advance", at + MIN)
    b = p.book()
    assert (b["qty"], b["avg"], b["last"]) == (-2, 6902.75, 6906.0)
    at += MIN
    assert p.act("breakeven", at, 400) == "The last price is not past your entry: a stop there would fill at once."
    assert p.act("protect", at, 400, stop=6906.0) == "A short's stop goes above the last price."
    assert p.act("protect", at, 400, target=6907.0) == "A short's target goes below the last price."
    p.act("protect", at, stop=6920.0, target=6880.0)
    assert (p.book()["stop"], p.book()["target"]) == (6920.0, 6880.0)
    p.act("protect", at, target=None)
    assert (p.book()["stop"], p.book()["target"]) == (6920.0, None)
    for i in range(20):
        p.act("order", at, side=1, type="limit", qty=1, price=6800 - i)
    assert p.act("order", at, 400, side=1, type="market", qty=1) == "At most 20 working orders."
    assert p.act("close", at)["books"]["ES"]["orders"][0]["name"] == "Close" and len(p.book()["orders"]) == 1
    p.act("cancel", at)
    p.act("close", at, qty=1)
    p.act("advance", at + MIN)
    assert p.book()["qty"] == -1
    p.act("close", at + MIN)
    p.act("advance", at + 2 * MIN)
    for op in ("protect", "breakeven", "reverse", "close"):
        assert p.act(op, at + 2 * MIN, 400) == "There is no open position."


def test_no_sentence_of_the_server_holds_a_clock_time_or_a_price():
    """The page writes times in the chart's zone and prices as the symbol is quoted."""
    import re
    from pathlib import Path
    src = Path(practice_service.__file__).read_text(encoding="utf-8")
    for text in re.findall(r'Refused\((.*)', src) + re.findall(r'return f"(.*)"', src):
        assert not re.search(r"\d:\d\d|\b[AP]M\b|strftime|_ct\(", text), text


def test_reverse_when_the_stop_or_the_target_takes_the_same_trade(client):
    """Long 1 becomes short 1, not 2: what Reverse trades is worked out when it fills. On minutes, on stored trades, over the break."""
    def go(at, first, qty=1, to=MIN, **kw):
        p = Page(client)
        p.act("order", at, side=1, type="market", qty=qty, **kw)
        p.act("advance", at + first)
        p.act("reverse", at + first)
        p.act("advance", at + first + to)
        return p.book()["qty"], [(f["name"], f["side"] * f["qty"], f["price"]) for f in p.fills[1:]]
    a = ms(10, 10, 35)
    add(client, [b1(a, 6912, 6912.5, 6908.5, 6908.5), b1(a + MIN, 6908.25, 6909, 6907, 6908), b1(a + 10 * MIN, 6912, 6912.5, 6908.5, 6908.5), b1(a + 11 * MIN, 6908.5, 6909, 6907, 6908)])
    assert go(a, MIN, stop=16) == (-1, [("Stop", -1, 6908.0), ("Sell market", -1, 6908.0)])
    assert go(a + 10 * MIN, MIN, stop=16) == (-1, [("Sell market", -1, 6908.25), ("Sell market", -1, 6908.25)])   # nothing before it
    t = a + 60 * MIN
    add(client, ticks=[(t + 100, 6912.0), (t + 50_000, 6916.0), (t + MIN + 20, 6916.5), (t + MIN + 40_000, 6915.0)])
    add(client, [b1(t, 6912, 6916, 6912, 6916), b1(t + MIN, 6916.5, 6916.5, 6915, 6915)])
    assert go(t, MIN, stop=16, target=16) == (-1, [("Target", -1, 6916.25), ("Sell market", -1, 6916.25)])
    shut, eve = ms(10, 15, 59), ms(10, 17)
    add(client, [b1(shut, 6912, 6912, 6912, 6912), b1(eve, 6900, 6900.5, 6899.5, 6900)])
    assert go(shut, MIN, qty=2, to=62 * MIN, stop=20) == (-2, [("Stop", -2, 6899.75), ("Sell market", -2, 6899.75)])


def test_changing_an_order_makes_it_a_new_one(client):
    p = Page(client)
    p.act("order", M30, side=1, type="limit", qty=1, price=6895, stop=8, target=12)
    o = p.book()["orders"][0]
    assert (o["price"], o["stop"], o["target"], o["exit"], o["name"]) == (6895.0, 8, 12, False, "Buy limit")
    p.act("change", M30, order=o["id"], price=6899.10, qty=3)   # to the tick
    o = p.book()["orders"][0]
    assert (o["price"], o["qty"], o["stop"], o["target"]) == (6899.0, 3, 8, 12)
    p.act("change", M30, order=o["id"], stop=None, target=20)
    assert (p.book()["orders"][0]["stop"], p.book()["orders"][0]["target"]) == (None, 20)
    p.act("advance", M30 + MIN)
    assert p.fills[0]["price"] == 6899.0 and p.book()["target"] == 6904.0 and p.book()["stop"] is None
    # an exit made bigger than the position turns it round; its own stop comes only then
    p.act("order", M30 + MIN, side=-1, type="limit", qty=3, price=6905)
    x = p.book()["orders"][0]
    assert x["exit"] is True
    p.act("change", M30 + MIN, order=x["id"], qty=4)
    assert p.book()["orders"][0]["exit"] is False


def test_settings(client):
    s = client.get("/api/practice", params={"symbol": "es"}).json()
    assert (s["session"], s["random"], s["limit"], s["at_close"], s["sym"]["commission_from"], s["sym"]["commission"]) == (1, None, "through", "ask", "start", 2.87)
    from test_journal import fill
    for i, (qty, comm) in enumerate([(1, 2.04), (2, 4.08), (1, 9.0), (1, 0.0)]):
        client.portal.call(client.market.on_fill, fill(M30 + i, 1, qty, 6900.0, i, comm=comm))
    s = client.get("/api/practice", params={"symbol": "ES"}).json()["sym"]   # your own: the middle one of a contract's
    assert (s["commission"], s["commission_from"]) == (2.04, "fills") and rows(client, "SELECT COUNT(*) AS n FROM fills")[0]["n"] == 4
    put = lambda status=200, **body: client.put("/api/practice/settings", json=body)   # noqa: E731
    r = put(symbol="ES", set={"commission": 1.5, "slip": 0, "stop_slip": 4, "qty": 3, "stop": 12, "target_on": True, "unit": "ticks"}).json()["sym"]
    assert (r["commission"], r["commission_from"], r["slip"], r["stop_slip"], r["qty"], r["stop"], r["target"], r["target_on"], r["unit"]) == (
        1.5, "set", 0, 4, 3, 12, 40, True, "ticks")
    assert client.get("/api/practice", params={"symbol": "NQ"}).json()["sym"]["slip"] == 2   # each symbol its own
    for bad, text in (({"slip": 5}, "Slippage: 0 to 4 ticks."), ({"commission": 51}, "Commission: 0 to 50 a contract."), ({"commission": "2"}, "Commission: 0 to 50 a contract."),
                      ({"qty": 0}, "Size: 1 to 100."), ({"stop": 1.5}, "Stop: 1 to 10,000 ticks."), ({"unit": "$"}, "unknown setting unit"),
                      ({"stop_on": 1}, "unknown setting stop_on"), ({"slip": True}, "Slippage: 0 to 4 ticks.")):
        r = put(symbol="ES", set=bad)
        assert (r.status_code, r.json()["detail"]) == (400, text)
    assert put(symbol="ZZ", set={}).status_code == 404 and put(limit="maybe").status_code == 400 and put(session=99).status_code == 404 and put(x=1).status_code == 400
    assert put(limit="touch", at_close="close", random="any").status_code == 200
    s = client.get("/api/practice", params={"symbol": "ES"}).json()
    assert (s["limit"], s["at_close"], s["random"]) == ("touch", "close", "any")
    p = Page(client)   # and they are what the fills use: no slippage, 1.50 a contract
    p.act("order", M30, side=1, type="market", qty=2)
    p.act("advance", M30 + MIN)
    assert p.fills[0]["price"] == 6900.0 and rows(client, "SELECT commission FROM practice_fills")[0]["commission"] == 3.0
    assert put(symbol="ES", set=None).json()["sym"]["commission_from"] == "fills"


def test_sessions(client):
    post = lambda name: client.post("/api/practice/sessions", json={"name": name})   # noqa: E731
    sid = post("  Opening   drives <b>").json()["id"]
    assert rows(client, "SELECT name FROM practice_sessions WHERE id=?", sid)[0]["name"] == "Opening drives _b_"
    for name in ("", "   ", "x" * 41, "Days (seen)", "days (SEEN)", "practice", "opening drives <b>"):
        assert post(name).status_code == 400, name
    assert post("x" * 40).status_code == 200
    client.put("/api/practice/settings", json={"session": sid})
    the_morning(client, (3,))
    the_morning(client, (3,))
    acc = lambda: {r["account"] for r in rows(client, "SELECT account FROM practice_fills")}   # noqa: E731
    assert acc() == {"Practice: Opening drives _b_", "Practice: Opening drives _b_ (seen)"}
    assert client.patch(f"/api/practice/sessions/{sid}", json={"name": "Drives"}).status_code == 200
    assert acc() == {"Practice: Drives", "Practice: Drives (seen)"}
    assert client.patch(f"/api/practice/sessions/{sid}", json={"name": "drives"}).status_code == 200   # its own name, in small letters
    assert client.patch("/api/practice/sessions/1", json={"name": "X"}).status_code == 400 and client.delete("/api/practice/sessions/1").status_code == 400
    assert client.patch("/api/practice/sessions/77", json={"name": "X"}).status_code == 404
    client.put("/api/practice/settings", json={"session": 1})
    p = the_morning(client, (3,))
    client.put("/api/practice/settings", json={"session": sid})
    gone = Page(client)
    gone.act("order", M30, side=1, type="market", qty=1)
    assert client.delete(f"/api/practice/sessions/{sid}").status_code == 200
    assert gone.act("advance", M30 + MIN, 404) == "That practice run was deleted." and client.get("/api/practice/results", params={"session": sid}).status_code == 404
    assert {r["run_id"] for r in rows(client, "SELECT run_id FROM practice_fills")} == {p.run} and acc() == {"Practice (seen)"}
    assert client.get("/api/practice", params={"symbol": "ES"}).json()["session"] == 1


def test_a_run_deleted_while_it_moves_does_not_come_back(client, monkeypatch):
    sid = client.post("/api/practice/sessions", json={"name": "Drives"}).json()["id"]
    client.put("/api/practice/settings", json={"session": sid})
    p = Page(client)
    p.act("order", M30, side=1, type="market", qty=1)
    pr = client.market.practice
    real = pr._commit

    def commit(run, a, engines):
        pr.delete_session(sid)
        monkeypatch.setattr(pr, "_commit", real)
        return real(run, a, engines)
    monkeypatch.setattr(pr, "_commit", commit)
    p.act("advance", M30 + MIN, 404)
    assert rows(client, "SELECT * FROM practice_fills") == [] and rows(client, "SELECT * FROM practice_runs") == []


# ---- the close, the night, another symbol ------------------------------------------------------------------------------------------------------------
def test_an_rth_chart_held_over_the_night_fills_in_it(client):
    a = ms(10, 14, 55)
    night = ms(10, 18, 14)
    add(client, [b1(a + i * MIN, 6912, 6912.5, 6911.5, 6912) for i in range(-3, 65)] + [b1(ms(10, 17) + i * MIN, 6912, 6912.5, 6911.5, 6912) for i in range(74)]
        + [b1(night, 6912, 6912, 6905, 6906)] + [b1(ms(11, 8, 30) + i * MIN, 6930, 6930.5, 6929.5, 6930) for i in range(5)])
    p = Page(client, rth=True)
    run = p.act("order", a, side=1, type="market", qty=1, stop=20)
    assert run["close_at"] == ms(10, 15) and run["opens"] is None
    p.act("advance", a + 5 * MIN)
    assert p.d["run"]["close_at"] == ms(11, 15)   # that session's is behind it: the next one's
    p.act("advance", ms(11, 8, 31))   # the RTH chart's next bar
    assert [(f["price"], f["name"]) for f in p.fills] == [(6912.25, "Buy market"), (6907.0, "Stop")] and night <= p.fills[1]["ts"] < night + MIN


def test_out_at_the_close_and_an_order_in_the_break(client):
    a = ms(10, 15, 55)
    add(client, [b1(a + i * MIN, 6914, 6914.5, 6913.5, 6914) for i in range(-3, 5)] + [b1(ms(10, 17), 6920, 6920.5, 6919.5, 6920)])
    p = Page(client)
    p.act("order", a, side=1, type="market", qty=1)
    p.act("order", a, side=1, type="limit", qty=1, price=6890)
    run = p.act("flat", a, on=True)
    assert run["close_at"] == ms(10, 16) and run["flat_at"] == ms(10, 15, 59)
    assert p.act("flat", a, on=False)["flat_at"] is None
    p.act("flat", a, on=True)
    run = p.act("advance", ms(10, 16))
    assert [(f["name"], f["price"], f["ts"]) for f in p.fills][-1] == ("Close at the close", 6913.75, ms(10, 15, 59)) and run["flat_at"] is None
    assert p.d["said"] == ["The close: 1 working order cancelled."] and run["opens"] == ms(10, 17) and run["books"]["ES"]["orders"] == []
    p.act("order", ms(10, 16), side=-1, type="market", qty=1)
    p.act("advance", ms(10, 17))
    assert len(p.fills) == 2
    p.act("advance", ms(10, 17, 1))
    assert (p.fills[-1]["price"], p.fills[-1]["ts"]) == (6919.75, ms(10, 17))
    assert Page(client, daily=True).act("order", a, side=1, type="market", qty=1)["close_at"] is None


@pytest.mark.parametrize("op", ["cancel", "close"])
def test_a_close_chosen_goes_with_the_orders_it_was_for(client, op):
    """The orders cancelled by hand after the close was chosen for them: the next session's order fills like any other, not taken off
    at its first trade."""
    a, b = ms(10, 15, 57), ms(10, 17, 5)
    add(client, [b1(a + i * MIN, 6914, 6914.5, 6913.5, 6914) for i in range(-3, 3)] + [b1(ms(10, 17) + i * MIN, 6920, 6920.5, 6919.5, 6920) for i in range(9)])
    p = Page(client)
    p.act("order", a, side=1, type="limit", qty=1, price=6890)
    assert p.act("flat", a + MIN, on=True)["flat_at"] == ms(10, 15, 59)
    assert p.act(op, a + 2 * MIN)["flat_at"] is None and p.book()["orders"] == []
    p.act("order", b, side=1, type="market", qty=1, stop=20)
    run = p.act("advance", b + MIN)
    assert [(f["name"], f["price"], f["ts"]) for f in p.fills] == [("Buy market", 6920.25, b)] and p.d["said"] == []
    assert run["books"]["ES"]["qty"] == 1 and run["flat_at"] is None
    # with one of two symbols still held, its close stays chosen
    add(client, [b1(a + i * MIN, 25000, 25001, 24999, 25000) for i in range(-3, 3)], sym="NQ")
    q = Page(client)
    q.act("order", a, side=1, type="market", qty=1)
    q.act("advance", a + MIN)
    q.jump(a + MIN, "NQ")
    q.act("order", a + MIN, side=1, type="limit", qty=1, price=24900)
    q.act("flat", a + MIN, on=True)
    assert q.act(op, a + MIN)["flat_at"] == ms(10, 15, 59)
    q.act("advance", ms(10, 16))
    assert q.fills[-1]["name"] == "Close at the close" and q.fills[-1]["symbol"] == "ES"


def test_two_symbols_in_one_run(client):
    add(client, [b1(M30 + i * MIN, 25000, 25010, 24990, 25005) for i in range(-5, 30)], sym="NQ")
    p = Page(client)
    p.act("order", M30, side=1, type="market", qty=1)
    p.kw["symbol"] = "NQ"
    p.act("order", M30, side=-1, type="market", qty=1, stop=400)
    run = p.act("advance", M30 + MIN)
    assert {s: b["qty"] for s, b in run["books"].items()} == {"ES": 1, "NQ": -1} and run["symbol"] == "ES"
    assert {f["symbol"]: f["price"] for f in p.fills} == {"ES": 6900.25, "NQ": 24999.5}   # NQ slips two ticks
    assert {r["contract"] for r in rows(client, "SELECT contract FROM practice_fills")} == {"ES #1", "NQ #1"}
    run = p.act("end", M30 + 2 * MIN, why="data")
    assert run["books"]["NQ"]["qty"] == 0 and len(p.fills) == 4 and all(f["mark"] == "" for f in p.fills)
    assert spans(client) == [("ES", M30, M30 + 2 * MIN), ("NQ", M30, M30 + 2 * MIN)]


def test_a_known_roll_closes_the_position(client):
    a = ms(10, 9)
    c = client
    from chartsrv.gapfill import ROLLED
    add(c, [b1(ms(10, 17) + i * MIN, 6960, 6961, 6959, 6960) for i in range(10)])
    c.portal.call(c.market.store.set_setting, ROLLED, {"ES": ms(10, 17)})
    p = Page(c)
    p.act("order", a, side=1, type="market", qty=1)
    p.act("advance", a + 5 * MIN)
    p.act("order", a + 5 * MIN, side=1, type="limit", qty=1, price=6800)
    p.act("advance", ms(10, 17, 5))
    assert (p.fills[-1]["name"], p.fills[-1]["price"], p.fills[-1]["mark"]) == ("Roll", 6900.75, "closed at the roll")
    assert p.d["said"] == ["The contract rolled here: 1 working order cancelled."] and p.book()["qty"] == 0


def test_a_charts_own_millisecond_when_its_bars_are_made_of_trades(client):
    t = M30 + 20 * MIN + 500
    add(client, ticks=[(t - 1, 6901.0), (t, 6888.0), (t, 6901.0), (t + 5, 6902.0)])
    p = Page(client, tied=True)
    p.act("order", t, side=1, type="limit", qty=1, price=6890)
    p.act("order", t, side=1, type="market", qty=1)
    p.act("advance", t + 10)
    assert [(f["name"], f["price"]) for f in p.fills] == [("Buy market", 6902.25)] and len(p.book()["orders"]) == 1
    q = Page(client)   # the same on a time chart: that millisecond's trades came after the clock
    q.act("order", t, side=1, type="limit", qty=1, price=6890)
    q.act("advance", t + 10)
    assert [f["price"] for f in q.fills] == [6890.0]


# ---- Random day ------------------------------------------------------------------------------------------------------------------------------------------
def whole_day(d, upto=None, sym="ES"):
    """Every regular minute of a day (ES 08:30 to 15:00 CT)."""
    a = int(datetime(d.year, d.month, d.day, 8, 30, tzinfo=CT).timestamp() * 1000)
    return [b1(a + i * MIN, 6900, 6901, 6899, 6900) for i in range(upto or 390)]


@pytest.fixture
def days(client, monkeypatch):
    """Two weeks of whole days before Thursday, Dec 10 2026, with Thanksgiving (Nov 26) and the short day after it."""
    monkeypatch.setattr(practice_service, "now_ms", lambda: ms(17, 12))
    d = date(2026, 11, 20)
    while d <= date(2026, 12, 17):
        if d.weekday() < 5:
            add(client, whole_day(d))
        d += timedelta(days=1)
    return client


def left(c, sym="ES"):
    return c.get("/api/practice/days", params={"symbol": sym}).json()


def draw(c, of="any", n=60):
    out = set()
    for _ in range(n):
        r = c.get("/api/practice/random", params={"symbol": "ES", "of": of})
        if r.status_code != 200:
            return r.json()["detail"]
        d = r.json()
        assert sessions.to_ct(d["at"]).strftime("%H:%M") == "08:30" and sessions.to_ct(d["at"]).date().isoformat() == d["date"]
        out.add(d["date"][5:])
    return out


def test_random_day(days):
    # trade dates Nov 20 to Dec 10 (the last five left out), less Thanksgiving and the 12:15 close after it
    want = {"11-20", "11-23", "11-24", "11-25", "11-30", "12-01", "12-02", "12-03", "12-04", "12-07", "12-08", "12-09", "12-10"}
    assert left(days) == {"levels": 0, "any": len(want), "why": None} and draw(days, n=250) == want
    assert draw(days, "levels") == "No day with levels left that you have not replayed: choose Any day."
    add(days, ticks=[(ms(3, 9), 6900.0), (ms(2, 9), 6900.0)])   # days with stored trades come first
    assert draw(days) == {"12-02", "12-03"}
    seen(days, ms(3, 8, 30), ms(3, 8, 40))
    seen(days, ms(2, 8, 30), ms(2, 8, 40))
    assert left(days)["any"] == len(want) - 2 and draw(days, n=250) == want - {"12-02", "12-03"}
    seen(days, ms(20, 9, mo=11), ms(10, 9))
    none = "No day left that you have not replayed: pick a date."
    assert left(days) == {"levels": 0, "any": 0, "why": none} and draw(days) == none
    assert left(days, "NQ")["any"] == 0 and days.get("/api/practice/days", params={"symbol": "ZZ"}).status_code == 404


def test_no_stored_day_is_not_every_day_replayed(client, monkeypatch):
    """A new install, or only the last few days stored: nothing was replayed, there is just no day to pick from."""
    monkeypatch.setattr(practice_service, "now_ms", lambda: ms(17, 12))
    none = "No stored day to pick from yet: Random day needs a whole day older than the last 5 sessions."
    assert left(client) == {"levels": 0, "any": 0, "why": none} and draw(client) == draw(client, "levels") == none
    assert client.get("/api/practice/random", params={"symbol": "NQ"}).json()["detail"] == none   # no minute stored at all


def test_a_day_with_holes_is_no_random_day(client, monkeypatch):
    monkeypatch.setattr(practice_service, "now_ms", lambda: ms(17, 12))
    add(client, whole_day(date(2026, 12, 1), 350) + whole_day(date(2026, 12, 2), 352))   # 90% of 390 is 351
    assert draw(client) == {"12-02"}


def test_the_bars_a_replay_looks_back_on_are_seen(days):
    """A replay of Dec 11 on a 1h chart shows about 150 bars at its start: six trading days."""
    seen(days, ms(3, 9), ms(11, 10))
    assert draw(days, n=200).isdisjoint({"12-03", "12-04", "12-07", "12-08", "12-09", "12-10"})
    p = Page(days)
    assert p.act("order", ms(10, 9), side=1, type="market", qty=1)["seen"] == {"now": 1, "until": None}


def test_days_with_levels(days):
    lv = json.dumps([["Pivot", 6900.0, 0]])

    def keep(day, h, mi, levels=lv, on=None):
        on = on or day
        c = days.market.store
        with c.db:
            c.db.execute("INSERT INTO levels_kept VALUES (?,?,?,?,?,?)", ("ES", date(2026, 12, day).isoformat(), ms(on, h, mi), "file", "x", levels))

    def put(*a, **k):
        days.portal.call(lambda: keep(*a, **k))
    put(1, 8, 15)              # out before the open
    put(2, 8, 45)              # after it: the chart had the day before's
    put(3, 16, 50, on=2)       # the evening before
    put(4, 8, 15)
    put(4, 8, 20, "[]")        # taken away again
    assert left(days)["levels"] == 2 and draw(days, "levels") == {"12-01", "12-03"}
    seen(days, ms(1, 9), ms(1, 10))
    assert left(days)["levels"] == 1 and draw(days, "levels") == {"12-03"}
