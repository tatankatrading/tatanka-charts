"""Save data (CSV), the server's part (export.py): the bars of a file further back than the chart has loaded are the bars
one long chart would have there, whatever the bar type; a file cut short, or one that failed half way, says so; making
one never holds the server up; and the fired-alert log comes whole."""
import json
import sqlite3
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import pytest
from test_app import client  # noqa: F401  (the app on a database of the test's own)

from chartsrv import export, sessions
from chartsrv.bars import make_series, parse_spec
from chartsrv.config import load_holidays
from chartsrv.models import Bar, Tick
from chartsrv.older import build_older
from chartsrv.sessions import CT
from chartsrv.store import Store, connect

RTH = ("08:30", "15:00")
BIG = 2 ** 62
MIN = 60_000
HOLIDAYS = load_holidays(Path(__file__).resolve().parents[2] / "config")


def ms(*a) -> int:
    return int(datetime(*a, tzinfo=CT).timestamp() * 1000)


def walk(start, end, step, seed):
    """Prices at the moments the market trades, the holidays' halts and early closes out."""
    import random
    rnd, px, t = random.Random(seed), 6800.0, start
    while t < end:
        if sessions.is_open(t, "equity"):
            px = round(px + rnd.randint(-6, 6) * 0.25, 2)
            yield t, px
        t += step


def minute(t, p, v=10, bv=5, sv=3):
    return Bar(t=t, o=p, h=p + 0.5, l=p - 0.75, c=p + 0.25, v=v, bv=bv, sv=sv, n=4)


YEAR, NOW = ms(2026, 1, 4, 17), ms(2026, 12, 22, 14)
TRADES = ms(2026, 12, 13, 17)   # a week and a half of trades up to NOW


@pytest.fixture(scope="module")
def year(tmp_path_factory):
    """A year of minutes (one in five stored: quiet minutes have no bar) with its holidays, the last days' trades too."""
    sessions.set_calendar(HOLIDAYS)
    st = Store(tmp_path_factory.mktemp("export") / "t.db")
    mins = [minute(t, p, 10 + t // MIN % 7) for t, p in walk(YEAR, NOW, 5 * MIN, 1)]
    st.insert_bars_if_missing("ES", mins)
    ticks = [Tick("ES", t + (7 if t // 10_000 % 3 else 0), p, 1 + t // 10_000 % 5, 1 if t // 10_000 % 2 else -1)
             for t, p in walk(TRADES, NOW, 10_000, 2)]
    st.write(ticks, [])
    sessions.set_calendar({"days": []})
    st.mins, st.ticks = mins, ticks
    yield st
    st.close()


@pytest.fixture
def cme():
    """The holidays on (after conftest's no_holidays, which every test begins with)."""
    sessions.set_calendar(HOLIDAYS)


def rows_of(lines) -> list:
    """The stream's lines as one list, oldest first: each line's bars go in front of the ones before."""
    out = []
    for ln in lines:
        out = json.loads(ln).get("bars", []) + out
    return out


def blocks(path, spec, start, before, rth=False, have=0, limit=10 ** 6, symbol="ES", built=None, seen=None):
    """A file's stretches joined, and whether some are built from minutes."""
    got, approx, at = [], False, before
    while at is not None:
        lines, n, oldest, cut, apx, nxt = export.block(path, symbol, parse_spec(spec), 0.25, 2, RTH, rth, "equity", start, at, have,
                                                       limit, BIG, built)
        r = rows_of(lines)
        assert len(r) == n and (oldest == r[0][0] if r else oldest is None)
        assert nxt is None or nxt < at
        if seen is not None:
            seen.append((n, lines))
        got, approx, at, have = r + got, approx or apx, nxt, 0
    return got, approx


def paged(path, spec, start, before, rth=False, have=0, symbol="ES", built=None):
    """The same bars by older history's pages (older.build_older), which the chart scrolled back would load."""
    got, b, h = [], before, have
    while True:
        d = build_older(path, symbol, parse_spec(spec), 0.25, 2, RTH, rth, "equity", b, 5000, BIG, h, built)
        got = d["bars"] + got
        if not d["more"] or (got and got[0]["t"] < start):
            break
        if d["bars"]:
            b = d["bars"][0]["t"]
            h = sum(1 for x in got if x["t"] == b)
        else:
            b, h = d["next"], 0
    return [[x["t"], x["o"], x["h"], x["l"], x["c"], x["v"], None if x.get("nd") else x["d"]] for x in got if x["t"] >= start]


CASES = [("1m", False, YEAR, NOW), ("5m", False, ms(2026, 2, 1, 17), ms(2026, 11, 30, 17)), ("5m", True, YEAR, NOW),
         ("7m", False, YEAR, ms(2026, 12, 1, 17)), ("4h", False, YEAR, ms(2026, 12, 21, 17)),
         ("1D", False, YEAR, ms(2026, 12, 20, 17)), ("1D", True, YEAR, ms(2026, 12, 21, 8, 30)),
         ("2D", False, YEAR, ms(2026, 12, 10, 17)), ("1W", False, YEAR, ms(2026, 12, 13, 17)), ("1W", True, YEAR, ms(2026, 12, 13, 17)),
         ("1M", False, YEAR, ms(2026, 11, 30, 17)), ("3M", False, YEAR, ms(2026, 9, 30, 17)),
         ("15s", False, TRADES + 1, ms(2026, 12, 20, 17)), ("200t", False, TRADES + 1, ms(2026, 12, 20, 17)),
         ("500v", False, ms(2026, 12, 6, 17), ms(2026, 12, 20, 17)), ("16r", False, ms(2026, 12, 6, 17), ms(2026, 12, 20, 17)),
         ("8k", False, ms(2026, 12, 6, 17), ms(2026, 12, 20, 17))]


@pytest.mark.parametrize("spec,rth,start,before", CASES, ids=[f"{c[0]}{'-RTH' if c[1] else ''}" for c in CASES])
def test_a_file_has_the_bars_one_long_chart_would(year, cme, spec, rth, start, before, monkeypatch):
    monkeypatch.setattr(export, "STRETCH_MINUTES", 9_000)       # several stretches of this year, as of a real one
    monkeypatch.setattr(export, "CAL_STRETCH_MINUTES", 20_000)
    seen = []
    got, _ = blocks(year.path, spec, start, before, rth, built=NOW, seen=seen)
    assert got == paged(year.path, spec, start, before, rth, built=NOW)
    assert len(got) > 1 and len(seen) > 1
    assert all(start <= r[0] < before for r in got)


def test_the_holidays_sessions_are_in_the_bars_they_count_toward(year, cme):
    """Thanksgiving's halt is in Friday's daily bar, stamped at Friday's open, and Good Friday has none."""
    got, _ = blocks(year.path, "1D", YEAR, ms(2026, 12, 20, 17))
    opens = {datetime.fromtimestamp(r[0] / 1000, CT).strftime("%m-%d %H:%M") for r in got}
    assert "11-26 17:00" in opens and "11-25 17:00" not in opens
    assert "04-02 17:00" not in opens and "04-01 17:00" in opens
    fri = next(r for r in got if r[0] == ms(2026, 11, 26, 17))
    assert fri[5] == sum(b.v for b in year.mins if ms(2026, 11, 25, 17) <= b.t < ms(2026, 11, 27, 17))


@pytest.mark.parametrize("spec,rth", [("1W", False), ("1M", False), ("3M", False), ("2D", False), ("3D", False), ("2W", False), ("1D", False),
                                      ("1D", True), ("1W", True)])
def test_a_week_or_month_cut_by_the_end_date_is_whole(year, cme, spec, rth):
    s = make_series(parse_spec(spec), 0.25, 2, 10 ** 6, RTH, studies=False, rth_only=rth, group="equity")
    for b in year.mins:
        s.on_bar(b)
    whole = [[b.t, b.o, b.h, b.l, b.c, b.v, b.bv - b.sv] for b in s.bars]
    for d in ((12, 16), (11, 25), (11, 26), (11, 30), (7, 2), (7, 5), (1, 18), (1, 19), (4, 2), (12, 9)):
        before = ms(2026, *d, 17)
        got, _ = blocks(year.path, spec, ms(2025, 12, 1, 17), before, rth)   # (January's bar opens on Dec 31)
        assert got == [r for r in whole if r[0] < before], d
    if spec == "1W" and not rth:   # To = Wednesday Dec 16: the week has Friday's close and the week's volume
        week, _ = blocks(year.path, spec, ms(2026, 12, 13, 17), ms(2026, 12, 16, 17))
        days = [b for b in year.mins if ms(2026, 12, 13, 17) <= b.t < ms(2026, 12, 18, 17)]
        assert len(week) == 1 and week[0][4] == days[-1].c and week[0][5] == sum(b.v for b in days)


def test_an_rth_daily_file_reads_only_what_it_needs(year, cme, monkeypatch):
    """The bar a stretch ends in is looked for by its session, also from the night, when an RTH chart has no bar: never
    session after session on to the newest."""
    read, real = [], export.iter_bars_1m
    monkeypatch.setattr(export, "iter_bars_1m", lambda path, sym, since, upto, db: (read.append((since, upto)), real(path, sym, since, upto, db))[1])
    monkeypatch.setattr(export, "CAL_STRETCH_MINUTES", 20_000)
    before = ms(2026, 12, 9, 8, 30)
    blocks(year.path, "1D", YEAR, before, True)
    assert len(read) > 2 and max(b for _, b in read) <= ms(2026, 12, 9, 17)
    assert all(a[0] == b[1] for a, b in zip(read, read[1:]))   # each from where the one before began


def test_bars_opening_on_one_millisecond(tmp_path):
    st, o = Store(tmp_path / "t.db"), ms(2026, 12, 15, 17)
    ticks = [Tick("NQ", o + i * 1000, 20000 + (i % 3) * 0.25, 2, 1) for i in range(50)] + [Tick("NQ", o + 60_000, 20020.0, 5, -1)]
    ticks += [Tick("NQ", o + 61_000 + i, 20020 + (i % 2) * 0.25, 1, 1) for i in range(20)]
    st.write(ticks, [])
    s = make_series(parse_spec("16r"), 0.25, 2, 10 ** 6, RTH, studies=False)
    for t in ticks:
        s.on_tick(t)
    same = [b for b in s.bars if b.t == o + 60_000]
    assert len(same) > 2   # one print opened several
    for have in range(1, len(same) + 1):
        got, _ = blocks(st.path, "16r", o, o + 60_000, have=have, symbol="NQ")
        assert len([r for r in got if r[0] == o + 60_000]) == len(same) - have
        assert got == paged(st.path, "16r", o, o + 60_000, have=have, symbol="NQ")
    st.close()


def test_a_session_without_its_trades(tmp_path):
    """Range bars with one day of minutes only: that day is built from them, and said (approx); the others are exact."""
    st = Store(tmp_path / "t.db")
    a, b, c = ms(2026, 12, 13, 17), ms(2026, 12, 14, 17), ms(2026, 12, 15, 17)
    ticks = [Tick("ES", t, p, 2, 1) for t, p in walk(a, c + 6 * 3_600_000, 20_000, 3) if not b <= t < c]
    st.write(ticks, [])
    st.insert_bars_if_missing("ES", [minute(t, p) for t, p in walk(b, c, MIN, 4)])
    late = ms(2027, 1, 20, 12)   # (none of them the chart's own last sessions)
    got, approx = blocks(st.path, "16r", a, c + 6 * 3_600_000, built=late)
    assert approx and got == paged(st.path, "16r", a, c + 6 * 3_600_000, built=late)
    assert any(b <= r[0] < c for r in got)
    only, apx = blocks(st.path, "16r", a, b, built=late)
    s = make_series(parse_spec("16r"), 0.25, 2, 10 ** 6, RTH, studies=False)
    for t in ticks:
        if t.ts < b:
            s.on_tick(t)
    assert not apx and [r[:6] for r in only] == [[x.t, x.o, x.h, x.l, x.c, x.v] for x in s.bars]
    st.close()


def test_a_gap_is_stepped_over(tmp_path):
    st = Store(tmp_path / "t.db")
    old = [Tick("ES", t, p, 2, 1) for t, p in walk(ms(2026, 9, 21, 17), ms(2026, 9, 21, 20), 5_000, 3)]
    night = [Tick("ES", t, p, 2, 1) for t, p in walk(ms(2026, 12, 9, 17), ms(2026, 12, 9, 20), 5_000, 4)]
    day = [Tick("ES", t, p, 2, -1) for t, p in walk(ms(2026, 12, 11, 9), ms(2026, 12, 11, 11), 5_000, 5)]
    st.write(old + night + day, [])
    seen, start = [], ms(2026, 9, 1, 17)
    got, _ = blocks(st.path, "15s", start, NOW, seen=seen)   # 11 weeks with nothing stored between them
    assert [n > 0 for n, _ in seen] == [True, True, True, False] and got == paged(st.path, "15s", start, NOW)
    assert got[0][0] < ms(2026, 9, 22) and got[-1][0] > ms(2026, 12, 11)
    seen.clear()
    got, _ = blocks(st.path, "15s", start, NOW, rth=True, seen=seen)   # the nights have no bar of an RTH chart
    assert {r[6] for r in got} == {-6} and [n for n, _ in seen] == [len(got), 0, 0, 0]
    assert json.loads(seen[1][1][0]) == {"at": ms(2026, 12, 9, 17)}   # how far it got, for the progress
    st.close()


def test_delta_is_null_only_where_no_side_is_known(tmp_path):
    st, o = Store(tmp_path / "t.db"), ms(2026, 12, 14, 17)
    sides = [(100, 0, 0), (100, 40, 40), (0, 0, 0), (100, 10, 0)]
    st.insert_bars_if_missing("ES", [minute(o + i * MIN, 6900.0, *x) for i, x in enumerate(sides)])
    got, _ = blocks(st.path, "1m", o, o + 10 * MIN)
    assert [r[6] for r in got] == [None, 0, 0, 10]
    st.close()
    # the chart's own bars say it with a key of their own, only then
    dicts = [minute(o, 6900.0, *x).to_dict() for x in sides]
    assert [d.get("nd") for d in dicts] == [1, None, None, None] and [d["d"] for d in dicts] == [0, 0, 0, 10]


# --- the stream, through the app ----------------------------------------------------------------------------------
def fill(m, n: int, end: int, v=10, bv=5, sv=3) -> list[int]:
    """n stored ES minutes, the last one before `end`, one after another over the hours the market trades."""
    ts, t = [], end // MIN * MIN
    while len(ts) < n:
        t -= MIN
        if sessions.is_open(t):
            ts.append(t)
    ts.reverse()
    db = connect(m.store.path)   # (the market's own connection is its thread's)
    with db:
        db.executemany("INSERT INTO bars_1m VALUES (?,?,?,?,?,?,?,?,?,?)",
                       [("ES", t, 6900.0 + i % 40 * 0.25, 6911.0, 6899.0, 6900.5, v, bv, sv, 4) for i, t in enumerate(ts)])
    db.close()
    return ts


def fetch(c, **q):
    return c.get("/api/export/bars", params={"symbol": "ES", "spec": "1m", **q}, headers={"accept-encoding": "gzip"})


def ask(c, **q):
    r = fetch(c, **q)
    return r, [json.loads(x) for x in r.text.splitlines()]


@pytest.fixture
def old(client, in_session):  # noqa: F811
    """The app with 10,000 minutes stored from before the simulator's: their opens."""
    return fill(client.app.state.market, 10_000, in_session - 5 * 86_400_000)


def test_the_limit_drops_the_oldest_and_says_so(client, old, monkeypatch):  # noqa: F811
    before = old[-1] + MIN
    _, got = ask(client, start=0, before=before, limit=3000)
    bars = [r for d in reversed(got) for r in d.get("bars", [])]
    assert [r[0] for r in bars] == old[-3000:]
    assert got[-1] == {"end": True, "rows": 3000, "cut": True, "more": True, "approx": False}
    _, got = ask(client, start=0, before=before, limit=10_000)
    assert got[-1] == {"end": True, "rows": 10_000, "cut": False, "more": False, "approx": False}
    monkeypatch.setenv("CHART_WORKERS", "0")   # (the smaller stretches are this process's)
    monkeypatch.setattr(export, "STRETCH_MINUTES", 1000)
    for limit, cut in ((9_999, True), (10_000, False), (1, True)):   # a cut in any stretch, or just at one's end
        _, got = ask(client, start=0, before=before, limit=limit)
        assert (got[-1]["rows"], got[-1]["cut"]) == (limit, cut)
        assert sum(len(d.get("bars", [])) for d in got) == limit


def test_more_says_whether_anything_older_is_stored(client, old):  # noqa: F811
    before = old[-1] + MIN
    assert ask(client, start=old[5000], before=before)[1][-1]["more"] is True
    assert ask(client, start=old[0], before=before)[1][-1]["more"] is False
    assert ask(client, start=0, before=old[0])[1] == [{"end": True, "rows": 0, "cut": False, "more": False, "approx": False}]
    assert ask(client, start=0, before=old[0] + MIN)[1][-1]["rows"] == 1


def test_more_on_an_rth_chart_counts_its_hours_only(tmp_path):
    """The stored history begins on a Sunday evening: Monday's 08:30 bar is an RTH chart's first, with nothing older."""
    st, o = Store(tmp_path / "t.db"), ms(2026, 12, 13, 17)
    st.insert_bars_if_missing("ES", [minute(t, p) for t, p in walk(o, o + 3 * 86_400_000, MIN, 1)])
    first, second, sp = ms(2026, 12, 14, 8, 30), ms(2026, 12, 15, 8, 30), parse_spec("5m")
    assert export.stored_before(st.path, "ES", sp, RTH, True, first) is False
    assert export.stored_before(st.path, "ES", sp, RTH, False, first) is True
    assert export.stored_before(st.path, "ES", sp, RTH, True, second) is True
    assert export.stored_before(st.path, "ES", parse_spec("15s"), RTH, False, second) is False   # no trades
    st.close()


def test_the_stream_is_lines_newest_first(client, old):  # noqa: F811
    r, got = ask(client, start=0, before=old[-1] + MIN)
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip"
    assert r.headers["content-type"].startswith("application/x-ndjson") and r.headers["cache-control"] == "no-store"
    assert [("end" in d) for d in got] == [False] * (len(got) - 1) + [True]
    lines = [[b[0] for b in d["bars"]] for d in got[:-1]]
    assert len(lines) == 2 and all(0 < len(x) <= 5000 and x == sorted(set(x)) for x in lines)
    assert all(a[0] > b[-1] for a, b in zip(lines, lines[1:]))
    assert lines[1] + lines[0] == old


def test_a_failure_part_way_has_an_error_line_and_no_end(client, old, monkeypatch, caplog):  # noqa: F811
    monkeypatch.setenv("CHART_WORKERS", "0")   # in threads: the patched one
    monkeypatch.setattr(export, "STRETCH_MINUTES", 3000)
    real, calls = export.block, []

    def flaky(*a):
        calls.append(1)
        if len(calls) == 2:
            raise sqlite3.OperationalError("disk I/O error")
        return real(*a)
    monkeypatch.setattr(export, "block", flaky)
    r, got = ask(client, start=0, before=old[-1] + MIN)
    assert r.status_code == 200 and got[-1] == {"error": export.FAILED} and not any("end" in d for d in got)
    assert "bars" in got[0] and "disk I/O error" in caplog.text
    assert ask(client, start=0, before=old[-1] + MIN)[1][-1]["rows"] == 10_000   # the next file: the gate was let go


def test_a_client_that_leaves_frees_the_gate(client, old, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CHART_WORKERS", "0")
    monkeypatch.setattr(export, "STRETCH_MINUTES", 500)
    made, real = [], export.block

    def slow(*a):
        made.append(1)
        time.sleep(0.05)
        return real(*a)
    monkeypatch.setattr(export, "block", slow)

    async def leave():
        import asyncio
        gone, sent, asked = asyncio.Event(), [], []

        async def receive():
            if not asked:
                asked.append(1)
                return {"type": "http.request", "body": b"", "more_body": False}
            await gone.wait()
            return {"type": "http.disconnect"}

        async def send(m):
            sent.append(m)
            if sum(1 for x in sent if x["type"] == "http.response.body") >= 2:
                gone.set()
        q = f"symbol=ES&spec=1m&start=0&before={old[-1] + MIN}"
        scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1", "method": "GET", "scheme": "http",
                 "path": "/api/export/bars", "raw_path": b"/api/export/bars", "query_string": q.encode(), "root_path": "",
                 "headers": [(b"host", b"testserver")], "client": ("testclient", 1), "server": ("testserver", 80)}
        try:
            await asyncio.wait_for(client.app(scope, receive, send), 20)
        except TimeoutError:
            raise
        except Exception:   # noqa: BLE001  (a client gone is an error to some versions)
            pass
        for _ in range(100):
            if not client.app.state.market.export_gate.locked():
                return True
            await asyncio.sleep(0.05)
        return False
    assert client.portal.call(leave)
    n = len(made)
    assert 2 <= n < 20   # not the other stretches, for no one
    time.sleep(0.3)
    assert len(made) == n
    assert ask(client, start=0, before=old[-1] + MIN)[1][-1]["rows"] == 10_000


def test_two_at_once(client, old, monkeypatch):  # noqa: F811
    """Two files at once take turns, a stretch each: never two stretches at a time, and both files whole."""
    monkeypatch.setenv("CHART_WORKERS", "0")
    monkeypatch.setattr(export, "STRETCH_MINUTES", 1000)
    real, now, most, turns, on = export.block, [], [], [], threading.Event()

    def slow(*a):
        now.append(1)
        most.append(len(now))
        turns.append(a[2].text)
        on.set()
        time.sleep(0.05)
        try:
            return real(*a)
        finally:
            now.pop()
    monkeypatch.setattr(export, "block", slow)
    first = []
    t = threading.Thread(target=lambda: first.append(ask(client, start=0, before=old[-1] + MIN)[1]))
    t.start()
    assert on.wait(20)
    r, got = ask(client, start=0, before=old[-1] + MIN, spec="5m")
    t.join(30)
    assert r.status_code == 200 and got[-1]["end"] and first[0][-1]["rows"] == 10_000
    assert max(most) == 1 and "5m" in turns[:5], turns   # (not after the whole of the first)


def test_a_client_that_stops_reading_holds_no_one_up(client, old, monkeypatch):  # noqa: F811
    """A phone put away in the middle of a file: connected, reading nothing. The next file does not wait for it."""
    import asyncio
    monkeypatch.setenv("CHART_WORKERS", "0")
    monkeypatch.setattr(export, "STRETCH_MINUTES", 500)

    async def call(send, **q):
        asked = []

        async def receive():
            if not asked:
                asked.append(1)
                return {"type": "http.request", "body": b"", "more_body": False}
            await asyncio.Event().wait()
        query = "&".join(f"{k}={v}" for k, v in {"symbol": "ES", "spec": "1m", "start": 0, "before": old[-1] + MIN, **q}.items())
        await client.app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"}, "http_version": "1.1", "method": "GET", "scheme": "http",
                          "path": "/api/export/bars", "raw_path": b"/api/export/bars", "query_string": query.encode(), "root_path": "",
                          "headers": [(b"host", b"testserver")], "client": ("testclient", 1), "server": ("testserver", 80)}, receive, send)

    async def both():
        stuck, body = asyncio.Event(), []

        async def reads_no_more(m):
            if m["type"] == "http.response.body":
                stuck.set()
                await asyncio.Event().wait()   # (as uvicorn's send waits once the connection takes no more)

        async def reads(m):
            body.append(m.get("body", b""))
        away = asyncio.create_task(call(reads_no_more))
        try:
            await asyncio.wait_for(stuck.wait(), 20)
            await asyncio.wait_for(call(reads), 8)
        finally:
            away.cancel()
            await asyncio.gather(away, return_exceptions=True)
        return json.loads(b"".join(body).splitlines()[-1])
    assert client.portal.call(both) == {"end": True, "rows": 10_000, "cut": False, "more": False, "approx": False}


def test_bad_requests(client):  # noqa: F811
    def code(**q):
        return client.get("/api/export/bars", params={"symbol": "ES", "spec": "5m", "start": 0, "before": 10 ** 12, **q})
    r = code(symbol="XYZ")
    assert r.status_code == 404 and "unknown symbol XYZ" in r.text
    assert code(symbol="AAPL").status_code == 404
    assert code(spec="5x").status_code == 400 and "bad bar spec" in code(spec="5x").text
    assert code(start=10 ** 12).status_code == 400 and "start must be before before" in code(start=10 ** 12).text
    for bad in ({"limit": 0}, {"limit": 1_000_001}, {"start": -1}, {"have": 5001}, {"before": 10 ** 14}):
        assert code(**bad).status_code == 422, bad
    assert code(symbol="es").status_code == 200


def test_the_loop_stays_free(client, in_session):  # noqa: F811
    """300,000 minutes on their way to a file: the server answers everything else meanwhile. The rows are read after the
    measuring: json.loads here, in the server's own process, holds it up by itself (0.2 s, more on a slow machine)."""
    fill(client.app.state.market, 300_000, in_session - 5 * 86_400_000)
    worst = []
    for _ in range(3):   # (this machine's other work can hold any one of them up)
        got, slow = [], 0.0
        t = threading.Thread(target=lambda: got.append(fetch(client, start=0, before=in_session)))
        t.start()
        while t.is_alive():
            a = time.perf_counter()
            assert client.get("/api/health").status_code == 200
            slow = max(slow, time.perf_counter() - a)
            time.sleep(0.05)
        end = json.loads(got[0].text.splitlines()[-1])
        assert end["end"] and end["rows"] >= 300_000
        worst.append(slow)
        if slow < 0.25:
            break
    assert min(worst) < 0.25, worst


def events(m, n: int, t0: int, sym="ES"):
    db = connect(m.store.path)
    with db:
        db.executemany("INSERT INTO alert_events (alert_id, symbol, ts, price, message, delivered, note) VALUES (?,?,?,?,?,?,?)",
                       [(i, sym, t0 + i * MIN, 6900.25, f"{sym} crossed {i}", "discord", "app only" if i % 2 else "") for i in range(n)])
    db.close()


def test_info(client, old):  # noqa: F811
    m = client.app.state.market
    t = old[-1] + 7
    db = connect(m.store.path)
    with db:
        db.execute("INSERT INTO ticks VALUES ('ES', ?, 6900.0, 1, 1)", (t,))
    db.close()
    assert client.get("/api/export/info", params={"symbol": "ES"}).json() == {"minutes": old[0], "trades": t}
    r = client.get("/api/export/info", params={"symbol": "AAPL"})
    assert r.status_code == 200 and r.json() == {"minutes": None, "trades": None}


def get_count(client, **q):  # noqa: F811
    r = client.get("/api/export/alert-events", params={"count": 1, **q})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    return r.json()


def test_alert_log_whole_and_filtered(client, tmp_path, monkeypatch):  # noqa: F811
    m, t0 = client.app.state.market, 1_700_000_000_000
    events(m, 700, t0)   # more than /api/alert-events gives
    events(m, 5, t0 + 30_000, "NQ")

    def get(**q):
        r = client.get("/api/export/alert-events", params=q)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
        return r.json()["events"]
    ev = get()
    assert len(ev) == 705 and [e["ts"] for e in ev] == sorted(e["ts"] for e in ev)
    assert {"ts", "symbol", "message", "price", "delivered", "note", "alert_id"} <= set(ev[0]) and ev[2]["note"] == "app only"
    part = get(start=t0 + 10 * MIN, end=t0 + 20 * MIN)
    assert len(part) == 10 and part[-1]["ts"] == t0 + 19 * MIN   # `end` itself left out
    assert len(get(symbol="NQ")) == 5 and len(get(symbol="ES", start=t0 + 690 * MIN)) == 10 and get(symbol="CL") == []
    assert client.get("/api/export/alert-events", params={"start": -1}).status_code == 422
    # how many a choice takes, and the first and last: what the dialog says before the file is made
    assert get_count(client) == {"count": 705, "first": t0, "last": t0 + 699 * MIN}
    for q in ({"start": t0 + 10 * MIN, "end": t0 + 20 * MIN}, {"symbol": "NQ"}, {"symbol": "ES", "start": t0 + 690 * MIN}):
        ev = get(**q)
        assert get_count(client, **q) == {"count": len(ev), "first": ev[0]["ts"], "last": ev[-1]["ts"]}, q
    assert get_count(client, symbol="CL") == {"count": 0, "first": None, "last": None}
    monkeypatch.setattr(export, "MAX_EVENTS", 100)   # what the file takes, not what is stored
    assert get_count(client) == {"count": len(get()), "first": get()[0]["ts"], "last": t0 + 699 * MIN}
    # a database from before alerts had a note
    db = sqlite3.connect(tmp_path / "old.db")
    db.execute("CREATE TABLE alert_events (id INTEGER PRIMARY KEY, alert_id INTEGER, symbol TEXT, ts INTEGER, price REAL, message TEXT, delivered TEXT)")
    db.execute("INSERT INTO alert_events VALUES (1, 2, 'ES', 5, 6900.0, 'crossed é', 'push')")
    db.commit()
    db.close()
    assert json.loads(export.alert_log(tmp_path / "old.db", None, None, None)) == {"events": [
        {"id": 1, "alert_id": 2, "symbol": "ES", "ts": 5, "price": 6900.0, "message": "crossed é", "delivered": "push"}]}


def test_nothing_is_written(client, old):  # noqa: F811
    """Only reads: the tables are as they were, and there is no new one."""
    db = connect(client.app.state.market.store.path, readonly=True)

    def state():
        return (db.execute("SELECT COUNT(*), SUM(v) FROM bars_1m WHERE t<?", (old[-1] + MIN,)).fetchone(),
                {r[0] for r in db.execute("SELECT name FROM sqlite_master")})
    was = state()
    ask(client, start=0, before=old[-1] + MIN, spec="16r")
    client.get("/api/export/info?symbol=ES")
    client.get("/api/export/alert-events")
    assert state() == was
    db.close()
    src = Path(export.__file__).read_text(encoding="utf-8")
    assert not any(w in src for w in ("INSERT", "UPDATE", "DELETE", "ALTER", "CREATE", "trading"))


def test_needs_sign_in(client):  # noqa: F811
    assert client.put("/api/auth/password", json={"new": "a long enough one"}).status_code == 200
    cookies = dict(client.cookies)
    client.cookies.clear()
    routes = ["/api/export/info?symbol=ES", "/api/export/bars?symbol=ES&spec=5m&start=0&before=5", "/api/export/alert-events"]
    assert [client.get(r).status_code for r in routes] == [401, 401, 401]
    for k, v in cookies.items():
        client.cookies.set(k, v)


def test_the_server_starts_without_the_module():
    """export.py failing to load (here: made to) leaves the app whole: it starts, and a chart loads."""
    import os
    import subprocess
    import tempfile
    code = """
import sys
sys.path.insert(0, %r)
class Broken:
    def find_spec(self, name, path=None, target=None):
        if name == "chartsrv.export":
            raise RuntimeError("made to fail")
sys.meta_path.insert(0, Broken())
from fastapi.testclient import TestClient
from chartsrv.app import app
with TestClient(app) as c:
    assert c.get("/api/health").status_code == 200
    assert c.get("/api/export/info?symbol=ES").status_code == 404
    with c.websocket_connect("/ws") as ws:
        ws.send_json({"op": "sub", "id": 1, "symbol": "ES", "spec": "1m"})
        for _ in range(300):
            if ws.receive_json()["type"] == "history":
                print("CHART LOADED")
                break
""" % str(Path(__file__).resolve().parents[1])
    with tempfile.TemporaryDirectory() as d:
        env = {**os.environ, "CHART_DB": f"{d}/c.db", "CHART_DOCUMENTS_DIR": d, "CHART_SIM_WARMUP_MIN": "5", "CHART_WORKERS": "0"}
        r = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0 and "CHART LOADED" in r.stdout, r.stderr[-2000:]
    assert "the CSV files' routes not loaded (RuntimeError: made to fail)" in r.stderr
