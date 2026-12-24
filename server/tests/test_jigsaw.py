"""Jigsaw's logs read, stored and shown (jigsaw.py): the folder and new lines followed step by step, restarts, the views the
Journal and the chart read, accounts and settings, one account under two names, the checks, and every failure. The logs are
made up; the loop's steps are called by hand."""
import io
import json
import os
import random
import shutil
import sqlite3
import threading
import time
from dataclasses import replace
from pathlib import Path

import pytest
from jigsaw_made import A, COST, D, O, P, TICKS, market, week_of
from test_jigsaw_log import EXAMPLE_A, O_DAY1, O_DAY2, ct

from chartsrv import jigsaw as jg, jigsaw_log as jl, journal, sessions
from chartsrv.jigsaw import Jigsaw
from chartsrv.store import SCHEMA, Store, connect

D2, SIM = "2026-12-23", "SIM-1"
F, PC = jg.FILLS, jg.POSITIONS


def name(day: str) -> str:
    return f"Ex {day.replace('-', '_')}.csv"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A Documents folder with Jigsaw's log folder in it, a server without the simulator, the loop not running."""
    folder = tmp_path / "docs" / "Jigsaw Trading" / "TradeLogs"
    folder.mkdir(parents=True)
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "none")
    monkeypatch.setenv("CHART_DOCUMENTS_DIR", str(tmp_path / "docs"))

    async def still(self):
        pass
    monkeypatch.setattr(Jigsaw, "run", still)
    at(monkeypatch, ct(D, "16:00:00"))
    return folder


def at(monkeypatch, ms: int):
    """The server's clock put at a moment, running on from there."""
    real, off = time.monotonic, ms / 1000 - time.monotonic()
    monkeypatch.setattr(time, "time", lambda: real() + off)


class Server:
    """The app on its database, its Jigsaw steps taken by hand."""
    def __init__(self):
        from fastapi.testclient import TestClient
        from chartsrv.app import app
        self.client = TestClient(app)
        self.app = app

    def __enter__(self):
        self.client.__enter__()
        self.m = self.app.state.market
        self.j = self.m.jigsaw
        self.sent = []
        self.m.broadcast = self.sent.append
        return self

    def __exit__(self, *a):
        self.client.__exit__(*a)

    def call(self, f, *a):
        """On the app's own loop: its database connection is that thread's."""
        async def there():
            r = f(*a)
            return await r if hasattr(r, "__await__") else r
        return self.client.portal.call(there)

    def step(self, look=True):
        """One step of the loop; look: the folder is looked at too, as it is every 30 s."""
        if look:
            self.j.look_at = 0
        return self.call(self.j.turn)

    def get(self, path, status=200, **q):
        r = self.client.get(path, params=q)
        assert r.status_code == status, r.text
        return r.json()

    def put(self, status=200, **body):
        r = self.client.put("/api/jigsaw", json=body)
        assert r.status_code == status, r.text
        return r.json()

    def take(self, *names, **more):
        self.call(lambda: (self.j._store_cfg({"accounts": {n: {"take": True} for n in names}, **more}), self.j._tell()))

    def trades(self, **q):
        q = {"start": 0, "end": ct("2027-02-01", "00:00:00"), **q}
        return [(t["account"], t["contract"], t["side"], t["qty"], t["entry"], t["exit"], None if t["net"] is None else round(t["net"], 2))
                for t in self.get("/api/journal", **q)["trades"]]

    def fills(self, **q):
        return self.get("/api/fills", **{"start": 0, "end": ct("2027-02-01", "00:00:00"), **q})["fills"]

    def rows(self):
        return table(self.m.store.path)


def table(path) -> tuple[list, list]:
    """What is stored of the logs: the fills and the known positions."""
    db = connect(path, readonly=True)
    try:
        return (db.execute(f"SELECT {', '.join(jg.MINE)} FROM jigsaw_fills ORDER BY account, exec_id").fetchall(),
                db.execute("SELECT account, contract, ts, qty, avg_price, why, open FROM jigsaw_positions ORDER BY account, contract, ts").fetchall())
    finally:
        db.close()


def straight(week: dict[str, list[str]]) -> tuple[list, list]:
    """The rows of one straight reading."""
    r, fills, points = jl.Reader(ticks=TICKS), {}, {}
    for day, lines in week.items():
        r.fresh(day)
        for n, x in enumerate(lines, 1):
            r.line(x, day, n)
        fills |= {(f["account"], f["exec_id"]): tuple(f[k] for k in jg.MINE) for f in r.fills}
        points |= {(p["account"], p["contract"], p["ts"]): (*(p[k] for k in ("account", "contract", "ts", "qty", "avg_price", "why")), 0) for p in r.points}
        if r.blank:   # nothing of these accounts up to here
            fills, points = ({k: x for k, x in xs.items() if k[0] not in r.blank} for xs in (fills, points))
    points |= {(p["account"], p["contract"], p["ts"]): (*(p[k] for k in ("account", "contract", "ts", "qty", "avg_price", "why")), 1) for p in r.pending() if p["account"] not in r.blank}
    return [fills[k] for k in sorted(fills)], [points[k] for k in sorted(points)]


def write(folder, day, lines, end="\n"):
    (folder / name(day)).write_bytes(("\n".join(lines) + end).encode())


# what a micro's round turn costs, as the app starts out
MES = jg.COSTS["MES"]
NET_A = round(40 - 2 * MES, 2)
TRADE_A = (A, "MES 03-27", "long", 2, 6900.0, 6904.0, NET_A)


# ---- the first run, the views ---------------------------------------------------------------------------------------------
def test_nothing_counts_until_the_accounts_are_chosen(env):
    write(env, "2026-12-18", [O("10:00:00", 1, "Sell", 1, 1, "6950.00", day="2026-12-18", acct=SIM), O("10:05:00", 2, "Buy", 1, 1, "6940.00", day="2026-12-18", acct=SIM)])
    write(env, "2026-12-21", [O("10:00:00", 1, "Sell", 1, 1, "6950.00", day="2026-12-21"), O("10:05:00", 2, "Buy", 1, 1, "6940.00", day="2026-12-21")])
    write(env, D, EXAMPLE_A)
    with Server() as s:
        before = s.get("/api/journal", start=0, end=1 << 41), s.get("/api/fills", start=0, end=1 << 41)
        s.step()
        assert len(s.rows()[0]) == 7 and sorted(s.j.have) == [A, SIM]
        assert (s.get("/api/journal", start=0, end=1 << 41), s.get("/api/fills", start=0, end=1 << 41)) == before
        s.take(A)
        assert s.trades() == [(A, "MES 03-27", "short", 1, 6950.0, 6940.0, round(50 - MES, 2)), TRADE_A]
        assert s.get("/api/fills", start=0, end=1 << 41)["accounts"] == [A] and len(s.fills()) == 5 and s.fills(account=SIM) == []
        f = s.fills()[-1]
        assert {k: f[k] for k in ("symbol", "point_value", "commission", "name", "side", "qty")} == \
            {"symbol": "MES", "point_value": 5.0, "commission": MES, "name": "Limit", "side": -1, "qty": 2}
        assert "off" not in f and len(f) == 12
        rows = s.rows()
    with Server() as s:   # a second start: the same rows
        s.step()
        assert s.rows() == rows and s.trades()[-1] == TRADE_A


def test_the_other_tables_are_untouched(env):
    """fills, positions and every table that was there: row for row and word for word the same through an import, a tick, a
    reread and a restart; without Jigsaw's part the journal's answer is the same byte for byte."""
    fill = {"account": A, "symbol": "MES", "contract": "MES 03-27", "ts": ct(D, "09:00:00"), "price": 6900.0, "qty": 1, "side": 1, "point_value": 5.0,
            "commission": .5, "exec_id": "n1", "order_id": "x", "name": "x"}

    def seen():
        db = connect(env.parents[2] / "chart.db", readonly=True)
        try:
            return ([tuple(r) for r in db.execute("SELECT * FROM fills")], [tuple(r) for r in db.execute("SELECT * FROM positions")],
                    db.execute("SELECT type, name, sql FROM sqlite_master WHERE name NOT LIKE '%jigsaw%' ORDER BY name").fetchall())
        finally:
            db.close()
    with Server() as s:
        s.call(s.m.store.add_fill, fill)
        s.call(s.m.store.add_fill, {**fill, "exec_id": "n2", "ts": fill["ts"] + 1000, "side": -1, "price": 6901.0})
        had = seen()
        write(env, D, EXAMPLE_A)
        s.step()
        s.take(A)
        s.trades()
        s.j.again = True
        s.step()
        assert seen() == had
        with_none = s.client.get("/api/journal", params={"start": 0, "end": 1 << 41})
        s.call(lambda: s.j._store_cfg({"accounts": {A: {"take": False}}}))
        a = s.client.get("/api/journal", params={"start": 0, "end": 1 << 41}).content
        s.m.store.fills_more = None
        assert s.client.get("/api/journal", params={"start": 0, "end": 1 << 41}).content == a != with_none.content
    with Server():
        assert seen() == had


def test_no_commit_from_another_connection(env):
    write(env, D, EXAMPLE_A)
    with Server() as s:
        had = s.call(s.m.store.data_version)
        s.step()
        s.take(A)
        s.trades()
        s.step()
        assert len(s.rows()[0]) == 3 and s.call(s.m.store.data_version) == had


def test_the_servers_own_connection_never_sees_them(env):
    write(env, D, EXAMPLE_A)
    pos = {"account": A, "symbol": "MES", "contract": "MES 03-27", "ts": ct(D, "12:00:00"), "qty": 1, "avg_price": 6900.0, "point_value": 5.0}
    with Server() as s:
        s.step()
        s.take(A)
        st = s.m.store
        with pytest.raises(ValueError):
            s.call(s.j.overlay, st.db)
        assert s.call(st.fills, 0, 1 << 41) == [] and s.call(st.flat_others, A, ct(D, "15:00:00")) == []   # NinjaTrader's connect
        assert s.call(st.add_fill, {**pos, "price": 6900.0, "side": 1, "commission": 1.0, "exec_id": "n1", "order_id": "x", "name": "x"})
        s.call(s.m.on_position, pos)
        assert len(s.call(st.fills, 0, 1 << 41)) == 1 and len(s.call(st.positions, 0, 1 << 41)) == 1

        def write_there():
            db = st.fills_db()
            try:
                assert len(st.fills(0, 1 << 41, db=db)) == 4
                db.execute("INSERT INTO main.jigsaw_fills SELECT * FROM main.jigsaw_fills")
            finally:
                db.close()
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            s.call(write_there)


def _split(n: int, seed: int, folder):
    """The same random fills and positions in two databases: J1's and J2's in Jigsaw's tables, and all in one."""
    r, base = random.Random(seed), 1_760_000_000_000
    split, one = Store(folder / f"s{seed}.db"), Store(folder / f"o{seed}.db")
    split.db.executescript(jg.SCHEMA)
    for accts in (("Sim101", "N2"), ("J1", "J2")):
        pos = {}
        for i in range(n):
            a, (sym, pv, c) = r.choice(accts), r.choice((("ES", 50.0, 2.24), ("MES", 5.0, .60)))
            con, ts, q, sd = f"{sym} 12-26", base + i * r.randrange(1000, 90_000), r.randrange(1, 4), r.choice((1, -1))
            f = (a, f"{a}-{i}", sym, con, ts, 6900 + r.randrange(-80, 80) * .25, q, sd, pv, c * q, f"o{i}", "x")
            one.db.execute(f"INSERT INTO fills VALUES ({','.join('?' * 12)})", f)
            if a[0] == "J":
                split.db.execute(f"INSERT INTO jigsaw_fills VALUES ({','.join('?' * 13)})", (*f[:8], *f[10:], "d", 1, q))
            else:
                split.db.execute(f"INSERT INTO fills VALUES ({','.join('?' * 12)})", f)
            pos[a, con] = pos.get((a, con), 0) + sd * q
            if r.random() < .15:
                pos[a, con] = 0 if r.random() < .6 else pos[a, con]
                p = (a, con, ts, sym, pos[a, con], 6900.0 if pos[a, con] else 0.0)
                one.db.execute("INSERT OR REPLACE INTO positions VALUES (?,?,?,?,?,?,?)", (*p, pv))
                if a[0] == "J":
                    split.db.execute("INSERT OR REPLACE INTO jigsaw_positions VALUES (?,?,?,?,?,?,?,?,?)", (*p, "d", "flat", 0))
                else:
                    split.db.execute("INSERT OR REPLACE INTO positions VALUES (?,?,?,?,?,?,?)", (*p, pv))
    split.db.commit()
    one.db.commit()
    return split, one, base, base + n * 90_000


def stand_in(store, cfg):
    """Jigsaw's part on a store alone."""
    from types import SimpleNamespace as NS
    m = NS(store=store, s=NS(config_dir=jg.Path("nowhere")), instruments={"ES": NS(tick_size=.25, point_value=50.0), "MES": NS(tick_size=.25, point_value=5.0)},
           connections=NS(base=NS(feed="none")), contracts={})
    store.set_setting(jg.SETTING, cfg)
    return Jigsaw(m)


def test_the_views_answer_as_one_table_would(tmp_path):
    """200 questions of the two tables through the views, and of one table that holds everything."""
    cost = {"ES": 4.48, "MES": 1.20}
    for seed in range(8):
        split, one, lo, hi = _split(150, seed, tmp_path)
        stand_in(split, {"on": True, "accounts": {"J1": {"take": True}, "J2": {"take": True}}, "costs": cost})
        a, b, r = split.fills_db(), one.fills_db(), random.Random(seed)
        plain = lambda v: sorted(json.dumps({**x, **({"commission": round(x["commission"], 6)} if "commission" in x else {})}, sort_keys=True) for x in v)
        for _ in range(25):
            start = r.randrange(lo, hi)
            q = (start, r.randrange(start, hi + 2), r.choice((None, "ES", "MES")), r.choice((None, "J1", "Sim101")))
            x, y = split.from_flat(*q, db=a), one.from_flat(*q, db=b)
            assert [plain(v) for v in x] == [plain(v) for v in y] and plain(split.fills(*q, db=a)) == plain(one.fills(*q, db=b))
            assert [{**t, "commission": round(t["commission"], 2), "net": t["net"] and round(t["net"], 4)} for t in journal.trades(*x)] == \
                [{**t, "commission": round(t["commission"], 2), "net": t["net"] and round(t["net"], 4)} for t in journal.trades(*y)]
        assert split.fill_accounts() == one.fill_accounts() == ["J1", "J2", "N2", "Sim101"]
        for x in (a, b, split, one):
            x.close()


# ---- following the logs -----------------------------------------------------------------------------------------------------
def test_new_lines_as_they_are_written(env, monkeypatch):
    path = env / name(D)
    write(env, D, EXAMPLE_A[:2])
    with Server() as s:
        s.step()
        s.take(A)
        stat = os.stat(path)
        monkeypatch.setattr(jg.os, "stat", lambda p, *a, **k: stat if str(p) == str(path) else os.lstat(p))   # Windows: late while it is open
        s.sent.clear()
        with open(path, "ab", buffering=0) as fh:
            fh.write(EXAMPLE_A[3][:40].encode())
            s.step(look=False)
            assert len(s.rows()[0]) == 1 and not s.sent
            fh.write((EXAMPLE_A[3][40:] + "\n").encode())
            s.step(look=False)
            assert len(s.rows()[0]) == 2
            assert [(m["type"], m["fill"]["exec_id"], m["fill"]["symbol"], m["fill"]["commission"]) for m in s.sent] == [("fill", f"jig:{D}:101:2", "MES", MES / 2)]
            assert s.fills()[-1] == s.sent[0]["fill"]   # as the chart reads it
            fh.write(("\n".join(EXAMPLE_A[4:]) + "\n").encode())
            s.step()
        assert s.trades() == [TRADE_A] and s.step(look=False) == jg.STEP_S


def test_a_last_line_without_its_line_end(env):
    write(env, D, EXAMPLE_A[:4] + EXAMPLE_A[5:6], end="")
    with Server() as s:
        s.step()
        assert len(s.rows()[0]) == 2
        s.j.tail[1] -= 31
        s.step(look=False)
        rows = s.rows()
        assert len(rows[0]) == 3
        with open(env / name(D), "ab") as fh:
            fh.write(b"\r\n")
        s.step(look=False)
        assert s.rows() == rows and s.j.n == 5
        write(env, D2, [O("08:00:00", 9, "Buy", 1, 1, "6900.00", day=D2)], end="")
        s.step()
        assert len(s.rows()[0]) == 3   # (the newest file's: not yet)
        write(env, "2026-12-24", [O("08:00:00", 10, "Buy", 1, 1, "6900.00", day="2026-12-24")])
        s.step()
        assert [f[1] for f in s.rows()[0] if f[10] >= D2] == [f"jig:{D2}:9:1", "jig:2026-12-24:10:1"]


def test_a_position_line_before_its_order_line_reaches_the_disk(env, monkeypatch):
    """Example N: after 10 s with nothing more the position shows; with its order line it is gone, also over a restart."""
    late = [O("09:00:00", 1, "Buy", 1, 1, "6900.00"), O("09:05:00", 2, "Sell", 1, 1, "6904.00"), P("09:05:00", "", 0)]
    write(env, D, [O("08:00:00", 0, "Buy", 1, 0, "6900.00")])
    with Server() as s:
        s.step()
        s.take(A)
        with open(env / name(D), "ab") as fh:
            fh.write((P("09:00:00", "Long", 1, "6900.00") + "\n").encode())
        s.step()
        assert s.rows()[1] == [] and s.trades() == []
        now = time.time()
        monkeypatch.setattr(time, "time", lambda: now + 11)
        s.sent.clear()
        s.step()
        assert [(p[3], p[5], p[6]) for p in s.rows()[1]] == [(1, "position", 1)] and s.sent == [{"type": "fill"}]
        assert s.trades() == [(A, "MES 03-27", "long", 1, 6900.0, None, None)]
        s.sent.clear()
        s.step()
        assert not s.sent
    with Server() as s:
        s.step()
        assert [(p[3], p[6]) for p in s.rows()[1]] == [(1, 1)]
        with open(env / name(D), "ab") as fh:
            fh.write(("\n".join(late) + "\n").encode())
        s.step()
        assert [(p[3], p[5], p[6]) for p in s.rows()[1]] == [(0, "start", 0), (0, "flat", 0)]
        assert s.trades() == [(A, "MES 03-27", "long", 1, 6900.0, 6904.0, round(20 - MES, 2))]


def test_a_file_replaced_cut_short_or_added_later(env):
    two = lambda day, a, b: [O("10:00:00", 1, "Buy", 1, 1, a, day=day), O("10:05:00", 2, "Sell", 1, 1, b, day=day)]
    write(env, "2026-12-21", two("2026-12-21", "6900.00", "6901.00"))
    write(env, D, [O("10:00:00", 3, "Buy", 1, 1, "6910.00"), O("10:05:00", 4, "Sell", 1, 1, "6911.00")])
    with Server() as s:
        s.step()
        s.take(A)
        entries = lambda: [t[4:6] for t in s.trades()]
        assert entries() == [(6900.0, 6901.0), (6910.0, 6911.0)]
        write(env, "2026-12-18", [x.replace(";1;A1", ";8;A1").replace(";2;A1", ";9;A1") for x in two("2026-12-18", "6890.00", "6892.00")])
        s.step()
        assert entries() == [(6890.0, 6892.0), (6900.0, 6901.0), (6910.0, 6911.0)]
        write(env, "2026-12-21", two("2026-12-21", "6900.00", "6903.00"))   # another file for that day
        s.step()
        assert entries() == [(6890.0, 6892.0), (6900.0, 6903.0), (6910.0, 6911.0)]
        write(env, D, [O("10:00:00", 3, "Buy", 1, 1, "6910.00")])                # the one being followed, cut short
        s.step(look=False)
        s.step()
        assert entries()[-1] == (6910.0, None)
        (env / name("2026-12-18")).unlink()                                       # gone: its rows stay
        s.j.again = True
        s.step()
        assert entries() == [(6890.0, 6892.0), (6900.0, 6903.0), (6910.0, None)] and not s.j.again


def test_what_a_gone_file_left_counts_for_the_days_after(env):
    """Held over a day whose file is gone: the days after are read with what it left."""
    write(env, "2026-12-18", [O("10:00:00", 1, "Buy", 1, 1, "6900.00", day="2026-12-18"), P("10:00:00", "Long", 1, "6900.00", day="2026-12-18")])
    write(env, "2026-12-21", [O("10:00:00", 2, "Buy", 2, 1, "6900.00", day="2026-12-21"), P("10:00:00", "Long", 2, "6900.00", day="2026-12-21")])
    write(env, D, [O("09:00:00", 2, "Buy", 2, 2, "6901.00"), P("09:00:00", "Long", 3, "6900.33"), O("10:00:00", 3, "Sell", 3, 3, "6910.00"), P("10:00:00", "", 0)])
    with Server() as s:
        s.step()
        rows = s.rows()
        assert [f[6] for f in rows[0]] == [1, 1, 1, 3] and [p[5] for p in rows[1]] == ["start", "flat"]
        (env / name("2026-12-21")).unlink()
        s.j.again = True
        s.step()
        assert s.rows() == rows


def test_a_week_in_pieces_with_restarts_is_one_straight_reading(env):
    for seed in range(4):
        r, week, disk = random.Random(seed), week_of(random.Random(seed)), {}
        for f in (*env.iterdir(), *env.parents[2].glob("chart.db*")):
            f.unlink()
        s = Server().__enter__()
        try:
            for day, lines in week.items():
                text, have = "\n".join(lines) + "\n", 0
                while have < len(text):
                    cut = min(len(text), have + r.choice((140, 400, 2000)))
                    with open(env / name(day), "ab") as fh:
                        fh.write(text[have:cut].encode())
                    have, disk[day] = cut, text[:text.rfind("\n", 0, cut) + 1].splitlines()
                    s.step(look=r.random() < .5 or have == len(text))
                    if r.random() < .06:
                        s.__exit__(None, None, None)
                        s = Server().__enter__()
                        s.step()
                    if r.random() < .15:
                        s.j.rd.said = {k: (*v[:5], 0, *v[6:]) for k, v in s.j.rd.said.items()}   # (10 s later)
                        s.step(look=True)
                        assert s.rows() == straight(disk), (seed, day)
            s.__exit__(None, None, None)
            s = Server().__enter__()
            s.step()
            assert s.rows() == straight(week), seed
        finally:
            s.__exit__(None, None, None)


def test_the_price_column_turns_and_every_file_is_read_again_once(env, monkeypatch):
    """Three days that say nothing, a fourth whose part tells the column is the average: the first day's prices are put right."""
    days = ["2026-12-17", "2026-12-18", "2026-12-21"]
    for i, day in enumerate(days):
        write(env, day, [O("10:00:00", f"a{i}", "Buy", 5, 4, "6900.00", day=day), O("10:00:01", f"a{i}", "Buy", 5, 5, "6900.25", day=day),
                         O("10:05:00", f"b{i}", "Sell", 5, 5, "6902.00", day=day)])
    read = []
    whole = Jigsaw._whole
    monkeypatch.setattr(Jigsaw, "_whole", lambda self, f, later: (read.append(f.day), whole(self, f, later))[1])
    with Server() as s:
        s.step()
        assert read == days and [f[5] for f in s.rows()[0]][:2] == [6900.0, 6900.25]
        read.clear()
        write(env, D, [O("10:00:00", 7, "Buy", 2, 1, "6900.00"), O("10:00:01", 7, "Buy", 2, 2, "6900.125")])
        s.step()
        assert read == [D, *days, D] and s.j.column == "average"
        assert [f[5] for f in s.rows()[0] if f[1].startswith("jig:2026-12-17:a0")] == [6900.0, 6901.25] and s.rows()[0][-1][5] == 6900.25
        read.clear()
        s.step()
        assert not read
    with Server() as s:   # known again after a start
        s.step()
        assert s.j.column == "average" and read == [D]


def test_reading_ends_for_a_changed_setting_and_begins_again(env):
    for d in range(10, 20):
        write(env, f"2026-12-{d}", [O("10:00:00", d, "Buy", 1, 1, "6900.00", day=f"2026-12-{d}")])
    with Server() as s:
        real = s.j._save

        def save(f, whole=False):
            if f.day == "2026-12-14" and s.j.cfg["zone"] == "America/Chicago":
                s.j._store_cfg({"zone": "America/New_York"})
            return real(f, whole)
        s.j._save = save
        s.step()
        assert s.j.rd is None and len(s.rows()[0]) == 5
        s.step()
        assert len(s.rows()[0]) == 10 and all(sessions.to_ct(f[4]).hour == 9 for f in s.rows()[0])


# ---- failures ------------------------------------------------------------------------------------------------------------------
def test_a_file_that_cannot_be_opened(env, monkeypatch):
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.step()
        s.take(A)

        def no(path, *a, **k):
            raise PermissionError(13, "Permission denied", str(path))
        monkeypatch.setattr(jg, "open", no, raising=False)
        assert s.step() == jg.RETRY_S and s.j.error == "The log can't be read: Permission denied"
        assert s.trades() == [TRADE_A]
        monkeypatch.undo()
        s.step()
        assert not s.j.error


def test_a_write_that_fails_is_tried_again_and_nothing_is_lost(env):
    write(env, D, EXAMPLE_A[:2])
    with Server() as s:
        s.step()
        s.take(A)
        write(env, D, EXAMPLE_A)
        db = s.m.store.db

        class Full:
            def __getattr__(self, k):
                return getattr(db, k)

            def __enter__(self):
                return db.__enter__()

            def __exit__(self, *a):
                return db.__exit__(*a)

            def executemany(self, *a):
                raise sqlite3.OperationalError("database or disk is full")
        s.m.store.db = Full()
        s.step()
        assert s.j.error == "Not saved: the database cannot be written now" and len(s.rows()[0]) == 1
        s.m.store.db = db
        s.step()
        assert not s.j.error and s.trades() == [TRADE_A]


def test_a_view_that_fails_leaves_ninjatraders_fills(env, monkeypatch):
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.step()
        s.take(A)
        s.call(s.m.store.add_fill, {"account": "Sim101", "symbol": "ES", "contract": "ES 03-27", "ts": ct(D, "09:00:00"), "price": 6900.0, "qty": 1, "side": 1,
                                    "point_value": 50.0, "commission": 2.0, "exec_id": "n1", "order_id": "x", "name": "x"})
        monkeypatch.setattr(jg, "VIEWS", "CREATE TEMP VIEW fills AS SELECT nothing FROM nowhere; CREATE TEMP VIEW positions AS SELECT")
        assert [t[0] for t in s.trades()] == ["Sim101"] and s.j.overlay_failed[1] == "OperationalError"
        monkeypatch.undo()
        assert len(s.trades()) == 2 and s.j.overlay_failed is None


def test_folder_missing_or_elsewhere(env, tmp_path):
    shutil.rmtree(env)
    with Server() as s:
        assert s.step() == jg.FOLDER_S and s.j.look.where == "not found in your Documents" and not s.j.on()
        (tmp_path / "docs" / "Other").mkdir()
        (tmp_path / "Private").mkdir()
        write(tmp_path / "docs" / "Other", D, EXAMPLE_A)
        where = lambda spec: (s.call(lambda: s.j._store_cfg({"folder": spec})), s.step(), s.j.look)[2]
        for spec in ("Other", r"C:\Users\you\Documents\Other", r"C:\Users\you\OneDrive - X\Documents\Other", str(tmp_path / "docs" / "Other"), "./Other/"):
            assert where(spec).folder == tmp_path / "docs" / "Other", spec
        for spec in ("../Private", r"..\Private", r"D:\Logs", str(tmp_path / "Private"), "Other/../../Private"):
            assert where(spec).where == "outside your Documents" and s.j.look.folder is None, spec


def test_other_files_are_never_opened(env):
    write(env, D, EXAMPLE_A)
    for x in ("Ex 2026_13_40.csv", "Ex 2026_12_22.csv.bak", "notes.txt", "Orders 2026_12_22.csv"):
        (env / x).write_text("secret")
    (env / "Ex 2026_12_21.csv").mkdir()
    with Server() as s:
        s.step()
        assert sorted(s.j.files) == [D] and s.j.look.other == 4


# ---- the simulator, an old database, a backup --------------------------------------------------------------------------------------
def test_with_the_simulator_nothing_is_read_or_shown(env, monkeypatch):
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.step()
        s.take(A)
        assert s.trades() == [TRADE_A]
        s.m.connections.base = replace(s.m.connections.base, feed="sim")
        assert s.j.counted() == [] and s.trades() == [] and s.step() == jg.FOLDER_S


def test_backup_and_an_older_version(env, tmp_path):
    from chartsrv import backup
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.step()
        rows = s.rows()
    saved = backup.make(tmp_path / "chart.db", tmp_path / "b")
    bare = Store(tmp_path / "other.db")   # a database this never ran on
    assert not bare.db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE 'jigsaw%'").fetchall()
    bare.close()
    backup.restore(tmp_path / "other.db", saved)
    assert table(tmp_path / "other.db") == rows
    db = sqlite3.connect(tmp_path / "chart.db")   # the older version's start on this one
    db.executescript(SCHEMA)
    db.close()
    old = Store(tmp_path / "chart.db")
    assert old.fill_accounts() == [] and old.fills(0, 1 << 41) == []
    old.close()
    db = sqlite3.connect(tmp_path / "third.db")
    db.execute("ATTACH DATABASE ? AS bk", (str(saved),))
    assert not backup._real_feed(db)   # its fills are no sign of a real feed
    db.close()


# ---- another contract month than the chart's -------------------------------------------------------------------------------------------
def test_other_month():
    from chartsrv.roll_shift import other_month
    rolled = ct("2026-12-10", "17:00:00")
    off = lambda con, day, at=rolled: other_month(con, ct(day, "10:00:00"), "ES 03-27", at)
    assert not off("MES DEC26", "2026-12-09") and off("MES DEC26", "2026-12-14") and off("MES MAR27", "2026-12-09") and not off("MES MAR27", "2026-12-14")
    assert not off("MES MAR26", "2026-01-09") and not off("MES DEC26", "2026-12-09", 0) and off("MES JUN27", "2026-12-09", 0)
    assert not other_month("odd", 0, "ES 03-27", 0) and not other_month("MES DEC26", 0, None, 0)


def test_a_micros_fills_for_the_full_size_chart(env):
    from chartsrv.gapfill import ROLLED
    write(env, "2026-12-14", [O("10:00:00", 1, "Buy", 1, 1, "6850.00", sym="MESZ26", day="2026-12-14"), O("10:05:00", 2, "Sell", 1, 1, "6851.00", sym="MESZ26", day="2026-12-14")])
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.step()
        s.take(A)
        plain = s.fills(symbol="MES"), s.get("/api/journal", start=0, end=1 << 41, symbol="MES")
        s.m.contracts["ES"] = "ES 03-27"
        s.call(s.m.store.set_setting, ROLLED, {"ES": ct("2026-12-10", "17:00:00")})
        assert [(f["contract"], f.get("off")) for f in s.fills(symbol="MES", on="es")] == [("MES 12-26", True)] * 2 + [("MES 03-27", None)] * 3
        assert [t.get("off") for t in s.get("/api/journal", start=0, end=1 << 41, symbol="MES", on="ES")["trades"]] == [True, None]
        assert (s.fills(symbol="MES"), s.get("/api/journal", start=0, end=1 << 41, symbol="MES")) == plain


# ---- one account in two programs ----------------------------------------------------------------------------------------------
def nt(s, account, fills, sym="MES", con="MES 03-27", pv=5.0, cost=.5):
    """NinjaTrader's fills [(ms, side, qty, price)] of one account, as the add-on sends them."""
    for i, (ts, side, qty, price) in enumerate(fills):
        s.call(s.m.store.add_fill, {"account": account, "symbol": sym, "contract": con, "ts": ts, "price": price, "qty": qty, "side": side, "point_value": pv,
                                    "commission": cost * qty, "exec_id": f"{account}-{ts}-{i}", "order_id": "o", "name": "Entry"})


def test_an_account_of_ninjatraders_too_counts_each_fill_once(env):
    """1234567 in 1234567@Broker: by its name. A fill both have is NinjaTrader's; one it missed is Jigsaw's, under NinjaTrader's name."""
    acct = "1234567@Broker"
    write(env, D, [x.replace(A, acct) for x in EXAMPLE_A] + [O("11:00:00", 201, "Buy", 1, 1, "6890.00", acct=acct), O("11:05:00", 202, "Sell", 1, 1, "6892.00", acct=acct)])
    with Server() as s:
        s.step()
        s.take(acct)
        alone = [t[1:] for t in s.trades()]
        assert [t[0] for t in s.trades()] == [acct] * 2
        nt(s, "1234567", [(ct(D, "09:31:06") + 200, 1, 1, 6900.0), (ct(D, "09:31:07"), 1, 1, 6900.0), (ct(D, "09:40:13"), -1, 2, 6904.0)])
        assert s.trades() == [("1234567", "MES 03-27", "long", 2, 6900.0, 6904.0, 38.0), ("1234567", "MES 03-27", "long", 1, 6890.0, 6892.0, round(10 - MES, 2))]
        got = s.get("/api/jigsaw")["accounts"][0]
        assert (got["linked"], got["same"], got["ask"], got["journal"]) == ("1234567", None, None, True)
        assert s.get("/api/fills", start=0, end=1 << 41)["accounts"] == ["1234567"]
        nt(s, "1234567", [(ct(D, "11:00:01"), 1, 1, 6890.0)])   # sent later: still one trade
        assert [t[2:6] for t in s.trades()] == [("long", 2, 6900.0, 6904.0), ("long", 1, 6890.0, 6892.0)] and len(s.fills()) == 5
        s.put(accounts={acct: {"same": ""}})                    # No on the card always wins
        assert len(s.trades(account=acct)) == 2 and [t[1:] for t in s.trades(account=acct)] == alone and len(s.trades()) == 4
        s.put(accounts={acct: {"same": "1234567"}})
        assert len(s.trades()) == 2


@pytest.mark.parametrize("price", ["6900.15", "6900.25"])   # the parts' average, the last one's
def test_an_order_of_two_prices_in_both_programs_counts_once(env, price):
    write(env, D, [x.replace(A, "1234567@Broker") for x in (O("09:00:00", 1, "Buy", 5, 5, price), O("09:05:00", 2, "Sell", 5, 5, "6901.00"),
                   O("09:10:00", 3, "Buy", 1, 1, "6902.00"), O("09:10:03", 4, "Buy", 1, 1, "6902.00"), O("09:20:00", 5, "Sell", 2, 2, "6903.00"))])
    with Server() as s:
        t = ct(D, "09:00:00") + 2000   # NinjaTrader's clock is 2 s ahead
        nt(s, "1234567", [(t, 1, 2, 6900.0), (t + 5, 1, 3, 6900.25), (t + 300_000, -1, 5, 6901.0), (t + 600_000, 1, 1, 6902.0), (t + 603_000, 1, 1, 6902.0), (t + 1_200_000, -1, 2, 6903.0)])
        s.step()
        s.take("1234567@Broker")
        assert s.trades() == [("1234567", "MES 03-27", "long", 5, 6900.15, 6901.0, 16.25), ("1234567", "MES 03-27", "long", 2, 6902.0, 6903.0, 8.0)]


def test_the_event_loop_makes_no_views_and_one_fill_matches_one_contract(env, monkeypatch):
    """The live chart runs on that loop. With one account in both programs a new fill has only its own contract matched again."""
    acct, day = "1234567@Broker", "2026-12-14"
    write(env, day, [x.replace(A, acct) for x in along(10, day, "MESZ26")])
    write(env, D, [x.replace(A, acct) for x in along(10, first=50)])
    with Server() as s:
        s.step()
        s.take(acct)
        nt(s, "1234567", [(ct(day, "10:00:06"), 1, 1, 6960.0)], con="MES 12-26")
        nt(s, "1234567", [(ct(D, "10:00:06"), 1, 1, 6960.0)])
        loop, on_loop, matched = s.call(threading.get_ident), [], []
        views, link = s.m.store.fills_db, jg.Jigsaw._link
        monkeypatch.setattr(s.m.store, "fills_db", lambda: (on_loop.append(threading.get_ident() == loop), views())[1])
        monkeypatch.setattr(jg.Jigsaw, "_link", lambda self, *a: (matched.append(a[-1]), link(self, *a))[1])

        def ask():
            matched.clear()
            for path in ("/api/fills", "/api/journal"):
                s.get(path, start=0, end=1 << 41)
            assert s.get("/api/journal/report", range="all")["accounts"][0]["name"] == "1234567"
            return sorted(set(matched)), len(matched)
        ask()
        assert ask() == ([], 0)
        nt(s, "1234567", [(ct(D, "10:01:06"), -1, 1, 6961.0)])
        assert ask() == ([("MES", "202703")], 1)
        t = s.get("/api/journal/report", range="all")["trades"][0]
        s.client.put("/api/journal/note", json={"account": t["account"], "key": t["key"], "tags": [], "note": "x"}).raise_for_status()
        matched.clear()
        s.put(costs={"MES": 2.0})   # (its answer has them all matched)
        assert len(matched) == 2 and ask()[1] == 0 and len(on_loop) > 8 and not any(on_loop)


def test_ninjatrader_reports_only_from_the_second_day_and_a_stop_is_missing(env):
    """Example O, through the Journal's answer."""
    write(env, D, O_DAY1)
    write(env, D2, O_DAY2)
    with Server() as s:
        nt(s, "Live-7", [(ct(D2, "09:00:00") + 1200, 1, 1, 6895.0), (ct(D2, "09:20:00") + 1200, -1, 1, 6897.0)], cost=MES / 2)
        s.step()
        s.take(A)
        s.put(accounts={A: {"same": "Live-7"}})
        got = [(t[2], t[4], t[5]) for t in s.trades(start=0, end=ct(D2, "16:00:00"))]
        assert got == [("long", 6900.0, None), ("long", 6880.0, 6884.0), ("short", 6890.0, 6886.0), ("long", 6895.0, 6897.0)]
        assert [t["unseen_exit"] for t in s.get("/api/journal", start=0, end=1 << 41)["trades"]] == [True, False, False, False]


def _ten(day=D, n=5, first=0):
    """n fills of 6900 and up, a minute apart."""
    return [O(f"10:{first + i:02d}:00", f"t{first + i}", "Buy" if i % 2 == 0 else "Sell", 1, 1, f"{6900 + i:.2f}", day=day) for i in range(n)]


@pytest.mark.parametrize("nt_too", [False, True])
@pytest.mark.parametrize("closed", [True, False])
def test_the_first_trade_of_a_contract_held_for_more_than_a_week(env, closed, nt_too):
    """Bought on Dec 10, added to on Dec 18, sold on Dec 22: the same trade in every period, also those that begin more than a week
    after its entry, and on the card; and on an account that is NinjaTrader's too, which was off all the while."""
    acct, days = "1234567@Clearing", ("2026-12-10", "2026-12-18", D)
    line = lambda day, i, side, q, px, held, avg: [P("12:00:00.000", "Long", held, avg, day=day, acct=acct), O("12:00:00.033", i, side, q, q, px, day=day, acct=acct)]
    write(env, days[0], line(days[0], "b1", "Buy", 2, "6900", 2, "6900"))
    write(env, days[1], line(days[1], "b2", "Buy", 2, "6950", 4, "6925"))
    if closed:
        write(env, D, line(D, "s1", "Sell", 4, "6960", 0, "6925"))
    theirs = acct[:7] if nt_too else acct
    want = (theirs, "MES 03-27", "long", 4, 6925.0, 6960.0 if closed else None, round(700 - 4 * MES, 2) if closed else None)
    for again in (False, True):   # as it is read, and after a restart
        with Server() as s:
            if nt_too and not again:
                nt(s, theirs, [(ct("2026-12-01", "09:00:00"), 1, 1, 6800.0), (ct("2026-12-01", "09:01:00"), -1, 1, 6800.0)], "ES", "ES 03-27", 50.0, 0.0)
            s.step()
            s.take(acct)
            for since in (days[0], "2026-12-15", days[1], "2026-12-21", D):
                assert s.trades(start=ct(since, "00:00:00")) == [want], since
            for period in ("today", "week", "month", "30", "all"):
                got = s.get("/api/journal/report", range=period)
                mine = [t for t in got["trades"] if t["symbol"] == "MES"]
                assert [(t["side"], t["qty"], t["entry"], t["exit"], t["open"], t["unseen_exit"]) for t in mine] == [("long", 4, *want[4:6], not closed, False)], period
                assert not closed or got["summary"]["net"] == want[6], period
            got = s.get("/api/jigsaw")
            assert got["fixed"]["n"] == 0
            if closed:
                assert got["accounts"][0]["day"] == {"date": D, "turns": 4, "gross": 700.0, "costs": round(4 * MES, 2), "net": want[6], "unseen": 0}


@pytest.mark.parametrize("matched, asks", [(4, True), (3, False)])
def test_the_question_of_one_account_or_two(env, matched, asks):
    write(env, D, _ten())
    with Server() as s:
        nt(s, "Live-7", [(ct(D, "09:00:00"), 1, 1, 5000.0), *((ct(D, f"10:{i:02d}:00") + 900, 1 if i % 2 == 0 else -1, 1, 6900.0 + i) for i in range(matched)),
                         (ct(D, "12:00:00"), -1, 1, 5000.0)])
        s.step()
        got = s.get("/api/jigsaw")
        assert got["accounts"][0]["ask"] == ({"name": "Live-7", "n": 4, "of": 5} if asks else None)
        s.put(accounts={A: {"take": True}})
        line = s.get("/api/jigsaw")["line"]
        if not asks:
            assert line is None
            return
        assert line == {"kind": "double", "text": f"4 of 5 fills are in two accounts, Live-7 and {A}: counted twice", "ts": None, "button": "Settle"}
        assert s.get("/api/jigsaw")["text"] == "One account or two? See below" and len(s.fills()) == 11
        assert s.put(accounts={A: {"same": "Live-7"}})["line"] is None and len(s.fills()) == 7
        got = s.put(accounts={A: {"same": ""}})
        assert got["line"] is None and got["accounts"][0]["ask"] is None and len(s.fills()) == 11


# ---- the card: accounts, costs, futures --------------------------------------------------------------------------------------------
def test_accounts_on_and_off_and_a_new_one(env):
    write(env, D, EXAMPLE_A + [O("12:00:00", 5, "Buy", 1, 1, "6900.00", acct=SIM), O("12:01:00", 6, "Sell", 1, 1, "6901.00", acct=SIM)])
    with Server() as s:
        s.step()
        got = s.get("/api/jigsaw")
        assert (got["chosen"], got["state"], got["text"]) == (False, "warn", "Found: 2 accounts, 5 fills. Choose below")
        assert got["line"] == {"kind": "choose", "text": "Jigsaw trades found: 2 accounts, 5 fills", "ts": None, "button": "Choose accounts"}
        a, sim = got["accounts"]
        assert (a["name"], a["sim"], a["take"], a["fills"], a["first"], a["last"]) == (A, False, None, 3, ct(D, "09:31:05"), ct(D, "09:40:12"))
        assert a["day"] == {"date": D, "turns": 2, "gross": 40.0, "costs": 2 * MES, "net": NET_A, "unseen": 0} and sim["sim"] and sim["day"]["gross"] == 5.0
        assert got["symbols"] == [{"symbol": "MES", "cost": MES, "start": True, "accounts": [A, SIM]}]
        assert (got["files"], got["first"], got["last"], got["where"], got["column"], got["bad"]["n"]) == (1, D, D, "in your Documents", "last", 0)
        assert len(got["days"]) == 30 and got["days"][-1] == [D, 3] and got["days"][-2][1] is None
        rows = s.rows()
        got = s.put(accounts={A: {"take": True}, SIM: {"take": False}})
        assert got["chosen"] and got["line"] is None and got["text"] == "Reading · today 3 fills, last 09:40 CT" and got["state"] == "ok"
        assert s.trades() == [TRADE_A]
        s.put(accounts={SIM: {"take": True}})
        assert len(s.trades()) == 2
        got = s.put(accounts={A: {"take": False}, SIM: {"take": False}})
        assert s.trades() == [] and s.rows() == rows and got["text"] == "Reading · no account counts"
        s.put(accounts={A: {"take": True}})
        # two that turn up later: one whose name says simulated asks nothing
        with open(env / name(D), "ab") as fh:
            fh.write((O("13:00:00", 7, "Buy", 1, 1, "6900.00", acct="LIVE-2@Broker") + "\n" + O("13:00:00", 8, "Buy", 1, 1, "6900.00", acct="demo 9") + "\n").encode())
        s.sent.clear()
        s.step()
        assert s.sent == [{"type": "fill"}]   # an open Journal asks again: the line below
        got = s.get("/api/jigsaw")
        assert got["text"] == "New account LIVE-2@Broker: count it?" and got["line"]["text"] == "Jigsaw: a new account, LIVE-2@Broker, 1 fill" and got["line"]["button"] == "Choose"
        assert s.trades() == [TRADE_A] and s.put(accounts={"LIVE-2@Broker": {"take": False}})["line"] is None


def test_the_last_day_is_the_journals_own(env):
    from chartsrv import journal_stats
    r = random.Random(5)
    for day, lines in week_of(r).items():
        write(env, day, lines)
    with Server() as s:
        s.step()
        s.put(accounts={A: {"take": True}})
        got = s.get("/api/jigsaw")["accounts"][0]["day"]
        start = sessions.day_open(jg.date.fromisoformat(got["date"]))
        trs = [t for t in s.get("/api/journal", start=start, end=start + 86_400_000)["trades"] if not t["open"] and t["exit_ts"] >= start]
        assert got["unseen"] == sum(t["net"] is None for t in trs) and got["net"] == round(sum(t["net"] or 0 for t in trs), 2) != 0
        assert got["net"] == round(got["gross"] - got["costs"], 2) and journal_stats.trade_date(start).isoformat() == got["date"]


def test_costs_and_a_future_that_is_not_known(env):
    write(env, D, EXAMPLE_A + [O("12:00:00", 5, "Buy", 1, 1, "6900.00", sym="EPH27"), O("12:01:00", 6, "Sell", 1, 1, "6901.00", sym="EPH27")])
    with Server() as s:
        s.step()
        s.put(accounts={A: {"take": True}})
        s.put(costs={"MES": 2.5})
        assert s.trades() == [(*TRADE_A[:6], 35.0)]
        got = s.put(costs={"MES": None})
        assert s.trades() == [TRADE_A] and got["symbols"][0]["start"]
        assert got["unknown"] == ["EP"] and got["text"] == "EP: which future is it?"
        assert got["line"] == {"kind": "root", "text": "Jigsaw: EP trades are left out until you say which future it is", "ts": None, "button": "Open"}
        assert "no future known here" in s.client.put("/api/jigsaw", json={"roots": {"EP": "NOPE"}}).json()["detail"]
        s.put(roots={"EP": "ES"})
        s.step()
        assert s.get("/api/jigsaw")["line"] is None
        assert s.trades()[-1] == (A, "ES 03-27", "long", 1, 6900.0, 6901.0, round(50 - jg.COSTS["ES"], 2)) and s.fills(symbol="ES")[0]["commission"] == jg.COSTS["ES"] / 2


def test_what_a_change_must_be(env):
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.step()
        for body in ([], {"x": 1}, {"names": "MM-YY"}, {"on": 3}, {"folder": 5}, {"folder": "a" * 301}, {"folder": "../.."}, {"zone": "Mars"}, {"zone": 3}, {"zone": "../etc"},
                     {"accounts": []}, {"accounts": {"x": 1}}, {"accounts": {"x": {"take": 2}}}, {"accounts": {"x": {"same": 4}}}, {"accounts": {"x" * 81: {}}},
                     {"costs": {"MES": 101}}, {"costs": {"MES": "1"}}, {"costs": {"MES": True}}, {"costs": {"m e s": 1}}, {"roots": {"EP": "es!"}}, {"seen": -1},
                     {"journal": "nobody"}, {"accounts": {f"n{i}": {} for i in range(201)}}):
            r = s.client.put("/api/jigsaw", json=body)
            assert r.status_code in (400, 422) and r.json()["detail"], body
        assert s.j.cfg["accounts"] == {} and s.j.cfg["zone"] == "America/Chicago"
        s.call(s.m.store.set_setting, jg.SETTING, {"on": "x", "zone": "Mars", "accounts": {A: {"take": True}}, "later": 1, "costs": 5})
    with Server() as s:   # stored by hand, or by a later version: what is right of it
        assert s.j.cfg == {**jg.DEFAULTS, "accounts": {A: {"take": True, "same": None}}}


def test_read_all_again(env):
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.step()
        s.put(accounts={A: {"take": True}})
        s.call(lambda: s.m.store.db.execute("UPDATE jigsaw_fills SET price=1") and s.m.store.db.commit())
        assert s.trades()[0][4] == 1.0
        r = s.client.post("/api/jigsaw/reread")
        assert r.status_code == 200 and s.j.poke.is_set()
        s.step(look=False)
        assert s.trades() == [TRADE_A]
        s.j.reading = (1, 3)
        assert s.client.post("/api/jigsaw/reread").status_code == 409 and s.get("/api/jigsaw")["text"] == "Reading 1 of 3 files"
        s.j.reading = None
        s.put(on=False)
        assert s.client.post("/api/jigsaw/reread").status_code == 409


def test_days_of_another_folder_are_taken_out_when_asked(env):
    """The logs of another PC read by mistake: the folder set right keeps their days, until they are to go."""
    wrong = env.parent / "Other"
    wrong.mkdir()
    write(wrong, "2026-12-21", [x.replace(D, "2026-12-21").replace(";10", ";90") for x in EXAMPLE_A])
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.put(folder=str(wrong.relative_to(env.parents[1])))
        s.step()
        s.put(accounts={A: {"take": True}})
        assert s.get("/api/jigsaw")["gone"] == []
        s.put(folder=jg.FOLDER)
        s.step()
        s.step()   # (the file followed is not there: from its beginning)
        assert s.get("/api/jigsaw")["gone"] == ["2026-12-21"] and len(s.trades()) == 2
        s.client.post("/api/jigsaw/reread")
        s.step(look=False)
        assert len(s.trades()) == 2   # (a file cleaned up by the user: its trades stay)
        nt(s, "Sim101", [(ct(D, "10:00:00"), 1, 1, 6900.0)])
        assert s.client.post("/api/jigsaw/reread?gone=true").status_code == 200
        s.step(look=False)
        got = s.get("/api/jigsaw")
        assert got["gone"] == [] and s.trades(account=A) == [TRADE_A] and got["accounts"][0]["fills"] == 3 and len(s.fills(account="Sim101")) == 1


def test_an_error_in_its_state_stays_in_its_card(env, monkeypatch, caplog):
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.step()
        s.put(accounts={A: {"take": True}})
        monkeypatch.setattr(jg.Jigsaw, "_lately", lambda self: 1 / 0)
        caplog.clear()
        for _ in range(3):
            card = next(c for c in s.get("/api/connections")["connections"] if c["id"] == "jigsaw")
            assert (card["state"], card["status"]) == ("error", "Its state can't be read") and s.get("/api/journal/report", range="all")["total"] == 1
        assert s.client.post("/api/connections/jigsaw/test").json() == {"ok": False, "message": "Its state can't be read"}
        monkeypatch.setattr(jg.Jigsaw, "asked", lambda self: 1 / 0)
        assert s.j.line() is None and s.call(s.j.turn) > 0 and s.j.error == ""   # (the loop goes on)
        assert sum("can't be read" in r.message for r in caplog.records) == 1


def test_off_and_on_again(env):
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.step()
        s.put(accounts={A: {"take": True}})
        got = s.put(on=False)
        assert (got["on"], got["state"], got["text"], got["line"], got["listed"]) == (False, "off", "Off", None, True) and s.trades() == [] and len(s.rows()[0]) == 3
        with open(env / name(D), "ab") as fh:
            fh.write((O("12:00:00", 9, "Buy", 1, 1, "6900.00") + "\n").encode())
        assert s.step() == jg.FOLDER_S and len(s.rows()[0]) == 3
        assert s.put(on=True)["on"]
        s.step()
        assert len(s.rows()[0]) == 4 and s.trades()[0] == TRADE_A


# ---- what is said when something is wrong --------------------------------------------------------------------------------------------
def test_the_line_after_a_minute_without_a_step(env, monkeypatch):
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.step()
        s.put(accounts={A: {"take": True}})
        went = s.j.went
        shutil.move(env, env.parent / "elsewhere")
        s.step(look=False)
        s.step()
        assert s.get("/api/jigsaw")["text"] == "Folder not found · 3 fills read before are shown" and s.get("/api/jigsaw")["line"] is None
        now = time.time()
        monkeypatch.setattr(time, "time", lambda: now + 61)
        s.sent.clear()
        s.step()
        line = s.get("/api/jigsaw")["line"]
        assert (line["kind"], line["text"]) == ("unread", "Jigsaw's log can't be read since {t}: trades may be missing") and line["ts"] >= went
        assert s.sent == [{"type": "fill"}] and s.trades() == [TRADE_A]
        shutil.move(env.parent / "elsewhere", env)
        s.step()
        assert s.get("/api/jigsaw")["line"] is None and s.get("/api/jigsaw")["state"] == "ok"
        # the views can't be made: at once
        monkeypatch.setattr(jg, "VIEWS", "CREATE TEMP VIEW fills AS SELECT")
        s.trades()
        got = s.get("/api/jigsaw")
        assert (got["state"], got["text"], got["line"]["kind"]) == ("error", "Its trades are left out: OperationalError", "unread")
        assert [(a["name"], a["fills"], a["day"]) for a in got["accounts"]] == [(A, 3, None)]


def test_lines_not_understood_until_seen(env):
    wrong = O("12:00:00", 9, "Bought", 1, 1, "6900.00")
    write(env, D, EXAMPLE_A + [wrong])
    with Server() as s:
        s.step()
        s.put(accounts={A: {"take": True}})
        got = s.get("/api/jigsaw")
        assert got["bad"] == {"n": 1, "new": 1, "rows": [{"file": name(D), "line": 8, "why": "side not known: Bought", "raw": wrong}]}
        assert got["text"] == "1 line not understood" and got["line"]["text"] == "1 line of Jigsaw's log not understood: a trade may be missing"
        got = s.put(seen=True)
        assert got["bad"]["new"] == 0 and len(got["bad"]["rows"]) == 1 and got["line"] is None and got["state"] == "ok"
        with open(env / name(D), "ab") as fh:
            fh.write((wrong + "\n" + wrong + "\n2026-12-22 12:00:00;Account Status;x\n").encode())
        s.step()
        got = s.get("/api/jigsaw")
        assert got["line"]["text"] == "2 lines of Jigsaw's log not understood: trades may be missing" and got["other"] == {"Account Status": 1}
        write(env, D, EXAMPLE_A)   # another file, all understood: the count of those seen goes back too
        s.step(look=False)
        s.step()
        assert s.j.bad_n() == s.j.cfg["seen"] == 0


def test_a_closing_line_of_another_position_is_said(env):
    """Long 5 from 6959; its stop and a new buy of 5 at 7000 happen outside the log: the line that closes it says 7000."""
    write(env, D, [P("09:00:00.000", "Long", 5, "6959"), O("09:00:00.033", "b1", "Buy", 5, 5, "6959"), P("14:00:00.000", "Long", 0, "7000"), O("14:00:00.033", "s1", "Sell", 5, 5, "7010")])
    with Server() as s:
        s.step()
        got = s.put(accounts={A: {"take": True}})
        assert got["bad"]["rows"] == [{"file": name(D), "line": 3, "why": "it says this position was bought at 7000, the lines before it say 6959", "raw": ""}]
        assert (got["state"], got["text"]) == ("warn", "1 line not understood") and got["line"]["text"] == "1 line of Jigsaw's log not understood: a trade may be missing"
        assert s.put(seen=True)["line"] is None


def test_positions_put_right_are_listed(env):
    write(env, D, O_DAY1)
    write(env, D2, O_DAY2)
    with Server() as s:
        s.step()
        s.put(accounts={A: {"take": True}})
        got = s.get("/api/jigsaw")["fixed"]
        assert got["n"] == 1 and got["rows"] == [{"ts": ct(D, "09:59:59") + 999, "account": A, "contract": "MES 03-27", "why": "before", "qty": 0, "avg_price": 0.0}]


def test_a_position_from_before_the_logs_is_closed_and_never_a_short(env):
    """Lines as Jigsaw writes them as the only file, written while it is followed; then the day after with a trade of its own."""
    acct, day = "100001@Clearing", "2026-12-17"
    text = (Path(__file__).parent / "jigsaw_shape.csv").read_bytes()
    at = text.index(b"2026-12-17 10:12:05.214")   # the fill's line; the position line before it says what it closes
    (env / name(day)).write_bytes(text[:at])
    short3 = (acct, "MES 03-27", "short", 3, 6950.5, 6941.75, round(3 * 5 * 8.75 - 1.5 * MES, 2))
    with Server() as s:
        s.step()
        s.put(accounts={acct: {"take": True}})
        (env / name(day)).write_bytes(text)
        s.step(look=False)
        assert s.trades() == [short3] and s.fills()[0]["qty"] == 3
        got = s.get("/api/jigsaw")
        assert (got["state"], got["bad"]["n"], got["line"]) == ("ok", 0, None) and got["accounts"][0]["day"]["turns"] == 3
        assert [(r["why"], r["qty"], r["avg_price"]) for r in got["fixed"]["rows"]] == [("held", -3, 6950.5)] and got["fixed"]["n"] == 1
        rows = s.rows()
    with Server() as s:
        s.step()
        assert s.rows() == rows and s.trades() == [short3]
        lines = [P("09:00:00.000", "Long", 5, "7000"), O("09:00:00.033", "b1", "Buy", 5, 5, "7000"), P("09:10:00.000", "Long", 0, "7000"), O("09:10:00.033", "s1", "Sell", 5, 5, "7001")]
        write(env, D, [x.replace(A, acct) for x in lines])
        s.step()
        assert s.trades() == [short3, (acct, "MES 03-27", "long", 5, 7000.0, 7001.0, round(25 - 5 * MES, 2))]
        got = s.get("/api/jigsaw")
        assert got["accounts"][0]["day"] == {"date": D, "turns": 5, "gross": 25.0, "costs": round(5 * MES, 2), "net": round(25 - 5 * MES, 2), "unseen": 0} and got["fixed"]["n"] == 1


def test_no_folder_and_the_simulator_in_connections(env):
    from chartsrv import connections
    shutil.rmtree(env)
    card = lambda s: next(c for c in s.get("/api/connections")["connections"] if c["id"] == "jigsaw")
    with Server() as s:
        s.step()
        assert not card(s)["listed"] and card(s)["jigsaw"] and (card(s)["state"], card(s)["status"]) == ("off", "No Jigsaw logs in your Documents")
        got = [r for r in s.call(connections.check_all, s.m) if r["id"] == "jigsaw"]
        assert got == [{"id": "jigsaw", "title": "Jigsaw daytradr", "ok": None, "message": "No Jigsaw logs in your Documents"}]
        env.mkdir()
        write(env, D, EXAMPLE_A)
        s.step()
        s.put(accounts={A: {"take": True}})
        assert card(s)["listed"] and card(s)["state"] == "ok"
        assert [r["ok"] for r in s.call(connections.check_all, s.m) if r["id"] == "jigsaw"] == [True]
        s.m.connections.base = replace(s.m.connections.base, feed="sim")
        got = s.get("/api/jigsaw")
        assert (got["on"], got["state"], got["text"], got["line"]) == (False, "off", "Simulator running", None)


# ---- the checks -----------------------------------------------------------------------------------------------------------------------
def bars(s, sym, day, frm="09:00:00", minutes=240, at=6900.0):
    t0 = ct(day, frm)
    s.call(lambda: (s.m.store.db.executemany("INSERT OR REPLACE INTO bars_1m (symbol, t, o, h, l, c, v) VALUES (?,?,?,?,?,?,1)",
                    [(sym, t0 + i * 60_000, at + i, at + i + 1, at + i - 1, at + i) for i in range(minutes)]), s.m.store.db.commit()))


def along(n, day=D, sym="MESH27", shift=0, first=1):
    """n fills at the price the bars have at their minute (a point a minute), written `shift` hours off."""
    return [O(f"{10 + i // 60 + shift:02d}:{i % 60:02d}:05", f"{sym}{first + i}", "Buy" if i % 2 == 0 else "Sell", 1, 1, f"{6900 + 60 + i:.2f}", sym=sym, day=day) for i in range(n)]


def test_the_check_against_the_charts_prices(env):
    write(env, D, along(50))
    with Server() as s:
        bars(s, "ES", D)
        s.step()
        assert s.get("/api/jigsaw")["checks"] == [{"ok": True, "text": "50 of the last 50 fills lie inside the chart's prices at their minute"}]
        write(env, D, along(50, shift=-1))
        s.step(look=False)
        s.step()
        s.put(accounts={A: {"take": True}})
        got = s.get("/api/jigsaw")
        assert got["checks"][0] == {"ok": False, "short": "Its trades look 1 hour off", "hours": 1, "zones": ["America/Denver", "America/Phoenix"],
                                    "text": "Only 0 of the last 50 fills lie inside the chart's prices at their minute. They fit 1 hour later: the PC's clock set below is not the right one."}
        assert (got["state"], got["text"]) == ("warn", "Its trades look 1 hour off")
        assert got["line"] == {"kind": "clock", "text": "Jigsaw trades look 1 hour off", "ts": None, "button": "Fix"} and s.get("/api/journal/report", range="all")["jigsaw"]["line"] == got["line"]
        now = s.put(zone="America/Denver")   # the clock that is one hour behind: what was said of the other says nothing of this one
        for got in (now, s.put(costs={"MES": 1.3}), s.get("/api/jigsaw")):   # (and another change before the logs are read again)
            assert (got["zone"], got["checks"], got["line"], got["state"]) == ("America/Denver", [], None, "ok")
        assert s.get("/api/journal/report", range="all")["jigsaw"]["line"] is None
        s.step()
        got = s.get("/api/jigsaw")
        assert got["checks"] == [{"ok": True, "text": "50 of the last 50 fills lie inside the chart's prices at their minute"}] and got["line"] is None


def test_a_check_that_ends_after_the_clock_was_changed_says_nothing(env, monkeypatch):
    write(env, D, along(50, shift=-1))
    with Server() as s:
        bars(s, "ES", D)
        real = jg.inside

        def slow(*a):   # the user presses the button while it is being checked
            s.j.cfg = {**s.j.cfg, "zone": "America/Denver"}
            return real(*a)
        monkeypatch.setattr(jg, "inside", slow)
        s.step()
        assert s.j.checks == [] and s.j.asks == {}
        monkeypatch.setattr(jg, "inside", real)
        s.step()
        assert [c["ok"] for c in s.j.checks] == [True]


def test_the_check_leaves_out_another_contract_month(env):
    """Bars of ES 03-27, 50 points above the MES DEC26 fills made after the roll."""
    from chartsrv.gapfill import ROLLED
    write(env, "2026-12-14", along(20, "2026-12-14", "MESZ26"))
    with Server() as s:
        s.m.contracts["ES"] = "ES 03-27"
        s.call(s.m.store.set_setting, ROLLED, {"ES": ct("2026-12-10", "17:00:00")})
        bars(s, "ES", "2026-12-14", at=6950.0)
        s.step()
        assert s.get("/api/jigsaw")["checks"] == []
        bars(s, "ES", D)
        write(env, D, along(20))
        s.step()
        assert s.get("/api/jigsaw")["checks"] == [{"ok": True, "text": "20 of the last 20 fills lie inside the chart's prices at their minute"}]


def test_the_check_of_the_entry_prices(env):
    """The order's price in the column where the fill's should be: five entries of six are off the position's average."""
    lines = []
    for i in range(6):
        t = lambda m: f"{9 + i}:{m:02d}:00".zfill(8)
        lines += [O(t(0), f"e{i}", "Buy", 1, 1, "6900.00", typ="Market"), P(t(0), "Long", 1, "6900.00" if i == 5 else "6901.50"),
                  O(t(5), f"x{i}", "Sell", 1, 1, "6902.00"), P(t(5), "", 0)]
    write(env, D, lines)
    with Server() as s:
        s.step()
        got = s.get("/api/jigsaw")["checks"]
        assert got == [{"ok": False, "short": "5 of 6 entry prices differ", "text": "5 of 6 entry prices differ from the position's average price in the log: the price column may be the order's, not the fill's."}]


# ---- logs without the fill prices of market orders ------------------------------------------------------------------------
OLD, NEW = "OLD-77@Clearing", "2026-11-16"


def _eras() -> dict[str, list[str]]:
    """An account whose log has no prices, and one of the limits and then the prices, on five days."""
    out = {}
    for i, day in enumerate(("2025-06-18", "2025-06-19", "2026-11-13", NEW, "2026-11-17")):
        era, acct, kw = ("none", OLD, {"acct": OLD}) if i < 2 else ("limit" if i < 3 else "real", A, {})
        two = lambda n, t, px, up, era: [*market(f"{t}:00:00", f"{i}a{n}", "Buy", 2, px, era, day=day, **kw), P(f"{t}:00:01", "Long", 2, px, day=day, acct=acct),
                                         *market(f"{t}:30:00", f"{i}b{n}", "Sell", 2, px + up, era, day=day, **kw), P(f"{t}:30:01", "Long", 0, px, day=day, acct=acct)]
        out[day] = two(1, "09", 6900, 4, "limit" if day == NEW else era) + two(2, "10", 6950, -2, era)
        if i == 1:
            out[day] += [O("11:00:00", "x", "Bought", 1, 1, "6900", day=day, acct=OLD), O("11:01:00", "y", "Buy", 1, 1, "6900", day=day, acct=OLD), P("11:01:00", "Long", 1, "6900", day=day, acct=OLD)]
    return out


def test_an_account_without_prices_is_left_out_and_worked_out_prices_are_said(env):
    week = _eras()
    for day, lines in week.items():
        write(env, day, lines)
    with Server() as s:
        s.step()
        got = s.get("/api/jigsaw")
        assert got["text"] == "Found: 2 accounts, 12 fills. Choose below" and got["bad"] == {"n": 0, "new": 0, "rows": []}
        by = {a["name"]: a for a in got["accounts"]}
        assert (by[OLD]["fills"], by[OLD]["blank"], by[OLD]["worked"]) == (0, ["2025-06-18", "2025-06-19"], None)
        assert (by[A]["fills"], by[A]["blank"], by[A]["worked"]) == (12, None, [6, NEW])
        assert s.j.asked() == [A] and not any(r[0] == OLD for rows in s.rows() for r in rows)
        got = s.put(accounts={A: {"take": True}})
        assert (got["state"], got["line"], got["fixed"]["n"]) == ("ok", None, 0)
        net = lambda x: round(x - 2 * MES, 2)
        assert [(t[4], t[5], t[6]) for t in s.trades()] == [(6900.0, 6904.0, net(40)), (6950.0, 6948.0, net(-20))] * 3
        s.put(accounts={OLD: {"take": True}})   # said to count all the same: there is nothing of it
        assert len(s.trades()) == 6 and s.rows() == straight(week)
        # once its log has the prices it counts from the day after, and only what is not understood since then is said
        write(env, D, [O("09:00:00", 1, "Buy", 1, 1, "6900", acct=OLD), O("09:05:00", 2, "Sell", 1, 1, "6901", acct=OLD), O("09:06:00", 3, "Bought", 1, 1, "6900", acct=OLD)])
        s.step()
        got = {a["name"]: a for a in s.get("/api/jigsaw")["accounts"]}[OLD]
        assert (got["fills"], got["blank"]) == (2, ["2025-06-18", "2025-06-19"]) and s.j.bad_n() == 1 and len(s.trades()) == 7


def test_a_fill_without_a_price_takes_what_was_read_before_it_out(env):
    first = [*market("09:00:00", 1, "Buy", 1, 6900, "limit"), P("09:00:01", "Long", 1, 6900), *market("09:05:00", 2, "Sell", 1, 6901, "limit"), P("09:05:01", "Long", 0, 6900)]
    write(env, D, first)
    with Server() as s:
        s.step()
        s.take(A)
        assert len(s.trades()) == 1
        s.sent.clear()
        with open(env / name(D), "ab") as fh:
            fh.write(("\n".join(market("10:00:00", 3, "Buy", 1, 80, "limit", sym="CLG27")) + "\n").encode())
        s.step(look=False)
        assert s.trades() == [] and s.rows() == ([], []) and s.j.fills_n(A) == 0
        write(env, D2, [O("09:00:00", 4, "Buy", 1, 1, "6900", day=D2), O("09:05:00", 5, "Sell", 1, 1, "6902", day=D2)])
        s.step()
        assert len(s.trades()) == 1 and s.rows() == straight({D: first + market("10:00:00", 3, "Buy", 1, 80, "limit", sym="CLG27"), D2: (env / name(D2)).read_text().splitlines()})
        rows = s.rows()
    with Server() as s:
        s.step()
        assert s.rows() == rows


@pytest.mark.parametrize("seed", range(4))
def test_the_eras_in_pieces_with_restarts_are_one_straight_reading(env, seed):
    r, week = random.Random(seed), _eras()
    s = Server().__enter__()
    try:
        for day, lines in week.items():
            text, have = "\n".join(lines) + "\n", 0
            while have < len(text):
                cut = min(len(text), have + r.choice((140, 400, 2000)))
                with open(env / name(day), "ab") as fh:
                    fh.write(text[have:cut].encode())
                have = cut
                s.step(look=r.random() < .5 or have == len(text))
                if r.random() < .15:
                    s.__exit__(None, None, None)
                    s = Server().__enter__()
                    s.step()
        s.__exit__(None, None, None)
        s = Server().__enter__()
        s.step()
        assert s.rows() == straight(week)
    finally:
        s.__exit__(None, None, None)


# ---- python -m chartsrv.jigsaw check -----------------------------------------------------------------------------------------------------
def test_check_prints_no_account_price_or_order_id(env, capsys):
    acct, oid = "LIVE-88231@Broker", "ab77c1"
    swap = lambda x: x.replace(A, acct).replace(";101;", f";{oid};")
    write(env, D, [swap(x) for x in EXAMPLE_A] + [O("11:00:00", 9, "Bought", 1, 1, "6900.00", acct=SIM), O("11:00:01", 10, "Buy", 1, 1, "6,912.25", acct=acct),
                                                  O("11:00:02", 10, "Buy", 1, 1, "", acct=acct), swap(EXAMPLE_A[3]), f"2026-12-22 11:00:03;Account Status;{acct};{acct};6900.25"], end="")
    assert jg.main(["check"]) == 0
    out = capsys.readouterr().out
    for secret in (acct, "88231", "LIVE", SIM, oid, "6900", "6904", "6,912", "912.25", "6912"):
        assert secret not in out, secret
    for text in ("Files: 1, 2026-12-22 to 2026-12-22", "last line has a line end: 0 of 1", "Accounts: A1, A2 (its name says simulated)", "Order Status: 8 lines", "Position Status: 3 lines",
                 "Buy 6", "Bought 1", "Partially Filled 1", "MESH27", "side not known: Bought: 1", "price not a number: 9,999.99: 1", "a fill with no price: 1", "Order lines written again: 1"):
        assert text in out, text
    for day, lines in _eras().items():
        write(env, day, lines)
    assert jg.main(["check"]) == 0
    out = capsys.readouterr().out
    assert "Market and stop orders: A1 8 fills with no price, the last on 2025-06-19; A2 6 prices worked out, the last on 2026-11-16; the price filled at from 2026-11-16 on" in out and OLD not in out
    for day in _eras():
        (env / name(day)).unlink()
    (env / name(D)).write_bytes((Path(__file__).parent / "jigsaw_shape.csv").read_bytes())
    assert jg.main(["check", str(env)]) == 0
    out = capsys.readouterr().out
    assert "Position lines after their order line: 0; before it: 1" in out and "Fills: 1; positions put right: 1" in out and "6950" not in out
    assert jg.main(["check", str(env.parent / "none")]) == 2 and not (env.parents[2] / "chart.db").exists()
