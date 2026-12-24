"""chartsrv.roll_shift: at a roll the lines drawn on the old contract's prices can be moved by the spread (or, for an
equity index future, by the spread less the old contract's premium the day each was drawn), the old ones kept faded,
and the move undone; the spread comes from TWS's closes when it can say."""
import asyncio
from datetime import date, datetime

import pytest

from chartsrv import roll_shift as rs
from chartsrv import sessions
from chartsrv.config import Instrument
from chartsrv.feeds.ibkr import IBKRQuotes
from chartsrv.store import Store
from test_review_fixes import build_market

CT = sessions.CT
ES = Instrument("ES", "E-mini", 0.25, 50, "ES")


def ms(*a):
    return int(datetime(*a, tzinfo=CT).timestamp() * 1000)


ROLL_AT = ms(2026, 12, 14, 17, 0, 1)   # the first trade of the March contract, Monday's open


def hline(i, p, t=ms(2026, 11, 16, 10), updated=ms(2026, 11, 16, 10), **style):
    return {"id": i, "type": "hline", "pts": [{"t": t, "p": p}], "style": style,
            "alert": {"on": False, "direction": "cross", "repeat": False}, "updated": updated}


def test_contract_months_expiries_and_the_quarter_before():
    assert rs.third_friday(2026, 12) == date(2026, 12, 18) and rs.third_friday(2027, 3) == date(2027, 3, 19)
    assert rs.expiry("ES 12-26") == date(2026, 12, 18) and rs.expiry("ES MAR27") == date(2027, 3, 19)
    assert rs.expiry("CL 01-27") is None                       # not an equity index future
    assert rs.previous("ES 03-27") == "ES 12-26" and rs.previous("NQ 12-26") == "NQ 09-26"
    assert rs.previous("CL 01-27") is None and rs.previous("ES 02-27") is None
    assert rs.label("ES 03-27") == "03-27" and rs.label("ES MAR27") == "03-27"
    assert rs.index_way("ES 12-26", "ES 03-27") and not rs.index_way("CL 12-26", "CL 01-27")
    assert not rs.index_way("ES 12-26", "NQ 03-27")


def test_the_old_contracts_premium_falls_evenly_to_its_expiry():
    share = lambda *a: rs.premium_share(ms(*a), "ES 12-26", "ES 03-27")   # noqa: E731
    assert share(2026, 9, 10, 10) == 1.0                    # a quarter or more before its expiry: the whole spread
    assert share(2026, 11, 16, 10) == pytest.approx(32 / 91)
    assert share(2026, 12, 18, 10) == 0.0 and share(2026, 12, 21, 10) == 0.0
    # the index way's move: the spread less that premium, on the ticks
    r = rs.new_record("ES 12-26", "ES 03-27", ROLL_AT)
    assert rs.shift_of(hline("a", 6900.00, t=ms(2026, 11, 16, 10)), r, "index", 62.5, ES.round) == 40.5
    assert rs.shift_of(hline("a", 6900.00, t=ms(2026, 9, 14, 10)), r, "index", 62.5, ES.round) == 0.0
    assert rs.shift_of(hline("a", 6900.00, t=ms(2026, 12, 11, 10)), r, "index", 62.5, ES.round) == 57.75
    assert rs.shift_of(hline("a", 6900.00), r, "full", 62.5, ES.round) == 62.5


def test_the_session_that_ended_before_the_roll():
    assert rs.ended_day(ms(2026, 12, 14, 17, 0, 1)) == date(2026, 12, 14)   # the next session's first moments
    assert rs.ended_day(ms(2026, 12, 14, 16, 30)) == date(2026, 12, 14)     # the break
    assert rs.ended_day(ms(2026, 12, 13, 17, 0, 1)) == date(2026, 12, 11)   # Sunday's open: Friday's session
    assert rs.new_record("ES 12-26", "ES 03-27", ROLL_AT)["day"] == "2026-12-14"


def test_rows_tick_the_level_drawings_drawn_before_the_roll():
    r = rs.new_record("ES 12-26", "ES 03-27", ROLL_AT)
    ds = [hline("box", 6900.00, text="range low"),
          {**hline("late", 7100.0), "updated": ROLL_AT + 60_000},            # changed after the roll
          {**hline("note", 6800.0), "type": "text"},                          # marks the old bars
          {**hline("v", 7000.0), "type": "vline"},                            # no price
          hline("box-r2612", 6900.00, group="roll 12-26")]                    # an old line kept before
    got = rs.rows(ds, r, "full", 62.5, ES.round)
    assert [(x["id"], x["ticked"]) for x in got] == [("late", False), ("box", True), ("note", False)]
    box = got[1]
    assert box["before"] == [6900.00] and box["after"] == [6962.50] and box["shift"] == 62.5 and box["text"] == "range low"
    assert all(x["after"] is None for x in rs.rows(ds, r, "full", None, ES.round))   # no spread yet


def test_apply_keeps_the_old_lines_and_undo_puts_everything_back(tmp_path):
    store = Store(str(tmp_path / "chart.db"))
    rs.put_record(store, "ES", rs.new_record("ES 12-26", "ES 03-27", ROLL_AT))
    rect = {"id": "zone", "type": "rect", "pts": [{"t": ms(2026, 12, 1, 9), "p": 7200.00}, {"t": ms(2026, 12, 2, 9), "p": 6900.00}],
            "style": {"color": "#9c27b0", "fillOpacity": 15, "width": 2}, "alert": {"on": False}, "updated": ROLL_AT - 1}
    have = {"box": hline("box", 6900.00, text="range low", width=2), "zone": rect}
    writes, deletes = [], []

    def put(d):
        writes.append(d)
        have[d["id"]] = d

    def delete(i):
        deletes.append(i)
        have.pop(i, None)

    r = rs.apply(store, "ES", list(have.values()), ["box", "zone", "nope"], "full", 62.5, True, ES.round, put, delete)
    assert r["state"] == "moved" and set(r["moved"]["lines"]) == {"box", "zone"} and r["moved"]["copies"] == ["box-r2612", "zone-r2612"]
    assert have["box"]["pts"][0]["p"] == 6962.50 and [p["p"] for p in have["zone"]["pts"]] == [7262.50, 6962.50]
    old = have["box-r2612"]
    assert old["pts"][0]["p"] == 6900.00 and old["style"]["dash"] == "dotted" and old["style"]["locked"]
    assert old["style"]["group"] == "roll 12-26" and old["style"]["text"] == "range low (12-26)" and old["style"]["width"] == 1
    assert have["zone-r2612"]["style"]["fillOpacity"] == 5 and not old["alert"]["on"]
    with pytest.raises(ValueError, match="moved already"):
        rs.apply(store, "ES", list(have.values()), ["box"], "full", 62.5, True, ES.round, put, delete)
    with pytest.raises(ValueError, match="moved already"):
        rs.skip(store, "ES")
    have["box"]["style"] = {**have["box"]["style"], "color": "#ff0000"}   # changed since: kept by the undo
    r = rs.undo(store, "ES", list(have.values()), put, delete)
    assert r["state"] == "pending" and "moved" not in r and sorted(deletes) == ["box-r2612", "zone-r2612"]
    assert have["box"]["pts"][0]["p"] == 6900.00 and have["box"]["style"]["color"] == "#ff0000"
    assert [p["p"] for p in have["zone"]["pts"]] == [7200.00, 6900.00]
    with pytest.raises(ValueError, match="no move to undo"):
        rs.undo(store, "ES", list(have.values()), put, delete)
    assert rs.skip(store, "ES")["state"] == "skipped"


def test_the_index_way_is_only_for_equity_index_futures(tmp_path):
    store = Store(str(tmp_path / "chart.db"))
    rs.put_record(store, "CL", rs.new_record("CL 12-26", "CL 01-27", ROLL_AT))
    with pytest.raises(ValueError, match="index way"):
        rs.apply(store, "CL", [hline("a", 60.0)], ["a"], "index", 0.5, False, round, lambda d: None, lambda i: None)
    with pytest.raises(ValueError, match="no roll"):
        rs.apply(store, "GC", [], [], "full", 10, False, round, lambda d: None, lambda i: None)


def test_a_roll_records_itself_and_tells_the_channels_of_the_lines(tmp_path, monkeypatch):
    async def go():
        m, notifier = build_market(tmp_path, monkeypatch)
        sent = []
        m.broadcast = sent.append
        m.store.put_drawing("ES", hline("box", 6900.00))
        m.on_contract("ES", "ES 12-26")
        m.on_contract("ES", "ES 03-27")
        await asyncio.sleep(0)
        return m, notifier.sent, sent
    m, msgs, sent = asyncio.run(go())
    r = rs.record_of(m.store, "ES")
    assert r["from"] == "ES 12-26" and r["to"] == "ES 03-27" and r["state"] == "pending" and r["spread"] is None
    assert {"type": "roll_shift", "symbol": "ES"} in sent
    assert msgs[0][1].endswith("1 drawn line on the old prices: Roll shift on its chart moves them.")


def test_a_roll_from_before_this_is_found_from_what_the_server_kept(tmp_path, monkeypatch):
    from chartsrv.gapfill import ROLLED
    m, _ = build_market(tmp_path, monkeypatch)
    assert m.roll_shift.last("ES") is None
    m.contracts["ES"] = "ES 03-27"
    m.store.set_setting(ROLLED, {"ES": ROLL_AT})
    r = m.roll_shift.last("ES")
    assert (r["from"], r["to"], r["at"], r["state"]) == ("ES 12-26", "ES 03-27", ROLL_AT, "pending")
    assert rs.record_of(m.store, "ES") == r


def test_the_spread_comes_from_twss_closes(tmp_path, monkeypatch):
    class Tws:
        name = "ibkr"

        async def day_closes(self, root, contracts, day):
            assert (root, contracts, day) == ("ES", ["ES 12-26", "ES 03-27"], date(2026, 12, 14))
            return {"ES 12-26": 6986.25, "ES 03-27": 7048.75}

    async def go():
        m, _ = build_market(tmp_path, monkeypatch)
        m.feed_objs = [Tws()]
        rs.put_record(m.store, "ES", rs.new_record("ES 12-26", "ES 03-27", ROLL_AT))
        return m, await m.roll_shift.find_spread("ES")
    m, spread = asyncio.run(go())
    r = rs.record_of(m.store, "ES")
    assert spread == 62.5 and (r["spread"], r["source"]) == (62.5, "tws")


def test_twss_daily_bars_give_each_contracts_close():
    class Bar_:
        def __init__(self, d, c):
            self.date, self.close, self.volume = d, c, 1.0

    class IB:
        def isConnected(self):
            return True

        async def qualifyContractsAsync(self, c):
            return [c]

        async def reqHistoricalDataAsync(self, c, end, span, size, show, rth, formatDate=1, timeout=0):
            v = {"202612": 6986.25, "202703": 7048.75}[c.lastTradeDateOrContractMonth]
            return [Bar_(date(2026, 12, 11), 1.0), Bar_(date(2026, 12, 14), v)]

    pytest.importorskip("ib_async")
    q = IBKRQuotes.__new__(IBKRQuotes)
    q.ib = IB()
    assert asyncio.run(q.day_closes("ES", ["ES 12-26", "ES 03-27"], date(2026, 12, 14))) == {"ES 12-26": 6986.25, "ES 03-27": 7048.75}
    assert asyncio.run(q.day_closes("ES", ["ES 12-26", "ES 03-27"], date(2026, 12, 15))) is None   # no bar that day
    assert asyncio.run(q.day_volumes("ES", ["ES 12-26", "ES 03-27"], date(2026, 12, 14))) == {"ES 12-26": 1, "ES 03-27": 1}


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "none")
    from fastapi.testclient import TestClient
    from chartsrv.app import app
    with TestClient(app) as c:
        yield c


def test_the_roll_shift_api_moves_a_line_with_its_alert_and_undoes_it(client):
    def line_alerts():
        return [a for a in client.get("/api/alerts").json() if a["kind"] == "line"]

    m = client.app.state.market
    assert client.get("/api/roll-shift/ES").json() == {"roll": None}
    assert client.get("/api/roll-shift/AAPL").status_code == 404
    line = {"type": "hline", "pts": [{"t": ms(2026, 11, 16, 10), "p": 6900.00}], "style": {"text": "range low"},
            "alert": {"on": True, "direction": "cross"}}
    assert client.put("/api/drawings/ES/box", json=line).status_code == 200
    client.portal.call(lambda: m.store.put_drawing("ES", {**m.store.list_drawings("ES")[0], "updated": ROLL_AT - 1}))
    client.portal.call(lambda: rs.put_record(m.store, "ES", rs.new_record("ES 12-26", "ES 03-27", ROLL_AT)))
    got = client.get("/api/roll-shift/es", params={"spread": 62.5}).json()
    assert got["methods"] == ["full", "index"] and got["label"] == {"from": "12-26", "to": "03-27"}
    (row,) = got["rows"]
    assert row["id"] == "box" and row["ticked"] and row["after"] == [6962.50] and row["alert"]
    assert client.get("/api/roll-shift/ES", params={"spread": 62.5, "method": "index"}).json()["rows"][0]["after"] == [6940.50]
    r = client.post("/api/roll-shift/ES", json={"ids": ["box"], "spread": 62.5, "method": "full", "keep": True})
    assert r.status_code == 200 and r.json()["moved"] == 1 and r.json()["kept"] == 1
    ds = {d["id"]: d for d in client.get("/api/drawings/ES").json()["drawings"]}
    assert ds["box"]["pts"][0]["p"] == 6962.50 and ds["box-r2612"]["pts"][0]["p"] == 6900.00
    (a,) = line_alerts()
    assert a["params"]["drawing"] == "box" and a["params"]["p1"] == 6962.50   # the alert moved with its line
    assert client.post("/api/roll-shift/ES", json={"ids": ["box"], "spread": 62.5}).status_code == 400   # once
    assert client.get("/api/roll-shift/ES").json()["spread"] == 62.5
    assert client.post("/api/roll-shift/ES/undo").status_code == 200
    ds = {d["id"]: d for d in client.get("/api/drawings/ES").json()["drawings"]}
    assert set(ds) == {"box"} and ds["box"]["pts"][0]["p"] == 6900.00
    assert line_alerts()[0]["params"]["p1"] == 6900.00
    assert client.post("/api/roll-shift/ES/skip").json()["roll"]["state"] == "skipped"
    assert client.post("/api/roll-shift/ES", json={"ids": [], "spread": "x"}).status_code == 422


# --- the old contract's bars in the profiles and TPO (Shift At Roll) ---------------------------------------------------
from chartsrv import tpo, vp                                  # noqa: E402
from chartsrv.indicators import defaults                      # noqa: E402
from chartsrv.models import Bar                               # noqa: E402
from chartsrv.vp_service import MinuteState                   # noqa: E402

SINCE = ms(2026, 9, 10, 17)   # the roll before: the old contract's first session


def test_the_old_contract_began_at_the_roll_before():
    r = rs.new_record("ES 12-26", "ES 03-27", ROLL_AT)
    assert rs.since_of(r) == SINCE                                            # a week before September's expiry
    assert rs.since_of({**r, "prev_at": ms(2026, 9, 11, 17)}) == ms(2026, 9, 11, 17)
    assert rs.since_of(rs.new_record("CL 01-27", "CL 02-27", ROLL_AT)) == ROLL_AT - 30 * rs.DAY_MS


def test_a_roll_keeps_when_the_one_before_was(tmp_path, monkeypatch):
    m, _ = build_market(tmp_path, monkeypatch)
    m.broadcast = lambda msg: None
    m.roll_shift.rolled("ES", "ES 09-26", "ES 12-26", SINCE)
    m.roll_shift.rolled("ES", "ES 12-26", "ES 03-27", ROLL_AT)
    assert rs.record_of(m.store, "ES")["prev_at"] == SINCE
    m.roll_shift.rolled("ES", "ES 06-27", "ES 09-27", ROLL_AT + 1)        # not the contract the last one rolled to
    assert "prev_at" not in rs.record_of(m.store, "ES")


def test_bar_shift_once_the_spread_is_known(tmp_path):
    store = Store(str(tmp_path / "chart.db"))
    rs.put_record(store, "ES", rs.new_record("ES 12-26", "ES 03-27", ROLL_AT))
    assert rs.bar_shift(store, "ES") is None                                # no spread yet
    rs.set_spread(store, "ES", 62.5, "tws")
    b = rs.bar_shift(store, "ES")
    assert (b.since, b.at, b.spread) == (SINCE, ROLL_AT, 62.5) and b.key() == ("roll", SINCE, ROLL_AT, 62.5)
    assert rs.skip(store, "ES", 63.0)["spread"] == 63.0 and rs.bar_shift(store, "ES").spread == 63.0   # typed
    bars = [Bar(SINCE - 60_000, 1, 2, 0.5, 1.5), Bar(SINCE, 1, 2, 0.5, 1.5), Bar(ROLL_AT - 60_000, 1, 2, 0.5, 1.5),
            Bar(ROLL_AT, 1, 2, 0.5, 1.5)]
    got = list(rs.BarShift(SINCE, ROLL_AT, 62.5).bars(bars))
    assert [b.h for b in got] == [2, 64.5, 64.5, 2] and got[1].l == 63.0 and got[1].v == bars[1].v
    assert [b.h for b in rs.BarShift(SINCE, ROLL_AT, 62.5).bars(bars, lambda t: t > SINCE)] == [2, 2, 64.5, 2]


def _minute(t, p):
    return Bar(t, p, p, p, p, 100)


def _profile_pocs(state):
    return {p.window[0]: p.snapshot()["poc"] for p in state.series.profiles}


def test_a_periodic_profile_moves_only_the_periods_of_the_old_contract():
    """Weekly: the week the roll before fell in (it began on September's contract) stays as it traded; the weeks
    charted on December's move up by the spread; the roll's own week moves its December days only."""
    roll = rs.BarShift(SINCE, ROLL_AT, 62.5)
    bars = [_minute(ms(2026, 9, 11, 9), 6500.0),                 # Friday Sep 11: its week began Sep 7, on September's
            _minute(ms(2026, 9, 15, 9), 6600.0),                 # the week of Sep 14: December's
            _minute(ms(2026, 12, 14, 9), 7000.0),                # the roll's week: Monday on December's...
            _minute(ms(2026, 12, 15, 9), 7062.5), _minute(ms(2026, 12, 15, 9, 1), 7062.5)]   # ...then March's
    st = MinuteState(vp.PeriodicSeries("Weekly", 1, 20, 0.25, False, 1, 70.0, False), None, roll)
    st.feed(bars)
    assert _profile_pocs(st) == {date(2026, 9, 7): 6500.0, date(2026, 9, 14): 6662.5, date(2026, 12, 14): 7062.5}
    plain = MinuteState(vp.PeriodicSeries("Weekly", 1, 20, 0.25, False, 1, 70.0, False))
    plain.feed(bars)
    assert _profile_pocs(plain)[date(2026, 9, 14)] == 6600.0                # Shift At Roll off: as traded
    year = MinuteState(vp.AnchorSeries("Year", 0.25, False, 1, 70.0, False), None, roll)
    year.feed(bars[1:3])                                                     # a year's anchor began before: left as traded
    assert year.series.current.snapshot()["high_edge"] < 7001


def test_the_tpo_moves_the_old_contracts_sessions(tmp_path, monkeypatch):
    from chartsrv import tpo_service
    m, _ = build_market(tmp_path, monkeypatch)
    m.store.insert_bars_if_missing("ES", [_minute(ROLL_AT - 2 * 3_600_000, 7000.0), _minute(ROLL_AT + 3_600_000, 7070.0)])
    rs.put_record(m.store, "ES", {**rs.new_record("ES 12-26", "ES 03-27", ROLL_AT), "spread": 62.5})
    seen = []
    monkeypatch.setattr(tpo_service, "run", lambda s, tick, minutes, mins, *a, **k: (seen.append([b.c for b in mins]), (None, {}))[1])
    svc = m.tpo
    s = tpo.settings({})
    assert s["ShiftAtRoll"] is True and svc.roll("ES", s).spread == 62.5
    now = ROLL_AT + 2 * 3_600_000
    svc._engine("ES", 0.25, 30, s, now, [], now, roll=svc.roll("ES", s))
    svc._engine("ES", 0.25, 30, s, now, [], now, roll=svc.roll("ES", {**s, "ShiftAtRoll": False}))
    assert seen == [[7062.5, 7070.0], [7000.0, 7070.0]]


def test_shift_at_roll_is_on_by_default_in_each_study():
    for key in ("tpo", "pvp", "aavp", "prof"):
        assert defaults(key)["ShiftAtRoll"] is True, key
    assert tpo.DEFAULTS["ShiftAtRoll"] is True


def test_a_spread_kept_on_dont_move_rebuilds_the_profiles(client):
    m = client.app.state.market
    told = []
    client.portal.call(lambda: setattr(m.roll_shift, "spread_changed", told.append))
    client.portal.call(lambda: rs.put_record(m.store, "ES", rs.new_record("ES 12-26", "ES 03-27", ROLL_AT)))
    r = client.post("/api/roll-shift/ES/skip", json={"spread": 62.5})
    assert r.status_code == 200 and r.json()["roll"]["spread"] == 62.5 and told == ["ES"]
    assert client.post("/api/roll-shift/ES/skip").status_code == 200 and told == ["ES"]   # the same spread: nothing new


def test_a_session_profile_of_the_old_contract_moves_by_the_spread(tmp_path, monkeypatch):
    """Session VP (prof): Tuesday's 08:30-15:00 traded on the old contract at 7000; the roll came at Tuesday's 17:00
    open with a spread of 50. With Shift At Roll on it is drawn at 7050 (its per-minute values too); off, at 7000."""
    import time as time_mod
    from types import SimpleNamespace
    from chartsrv import vp_service
    from chartsrv.models import Tick

    def oct_(d, h, mi=0):
        return ms(2026, 10, d, h, mi)
    now, tue, tue_end = oct_(14, 10, 30), oct_(13, 8, 30), oct_(13, 15)
    monkeypatch.setenv("CHART_WORKERS", "0")
    monkeypatch.setattr(time_mod, "time", lambda: now / 1000)
    store = Store(tmp_path / "t.db")
    store.write([Tick("ES", t + 1000, 7000.0, 1, 1) for t in range(tue, tue_end, 60_000)],
                [("ES", Bar(t=t, o=7000, h=7000, l=7000, c=7000, v=1)) for t in range(tue, tue_end, 60_000)])
    rs.put_record(store, "ES", {**rs.new_record("ES 12-26", "ES 03-27", oct_(13, 17), oct_(1, 17)), "spread": 50.0})
    inst = SimpleNamespace(tick_size=0.25, rth=("08:30", "15:00"), calendar="equity")
    market = SimpleNamespace(store=store, instruments={"ES": inst}, ind=SimpleNamespace(overrides={}),
                             flush_for_read=lambda symbol="": [], recent_minutes=lambda symbol: (now // 60_000 * 60_000, []))
    svc = vp_service.VpService(market)

    async def go():
        on = await svc.get("prof", "ES")
        off = await svc.get("prof", "ES", given={**svc.settings("prof"), "ShiftAtRoll": False})
        await svc.settled()
        later = await svc.get("prof", "ES", key=on["key"], have={tue}, nodev={tue})
        return on, off, later
    on, off, later = asyncio.run(go())
    tue_of = lambda r: next(s for s in r["sessions"] if s["start"] == tue)   # noqa: E731
    assert tue_of(on)["poc"] == 7050.0 and tue_of(on)["rolled"] == 50.0
    assert tue_of(off)["poc"] == 7000.0 and "rolled" not in tue_of(off) and on["key"] != off["key"]
    assert all(v[1] == 7050.0 for v in tue_of(later)["dev"])   # held: its per-minute values come moved too


# --- the spread asked of TWS again until it answers -------------------------------------------------------------------
class LateTws:
    """TWS that isn't connected at first (the server just started), then is."""
    name = "ibkr"

    def __init__(self, closes=None):
        self.up, self.asked = False, 0
        self.closes = {"ES 12-26": 6986.25, "ES 03-27": 7048.75} if closes is None else closes

    def connected(self):
        return self.up

    async def day_closes(self, root, contracts, day):
        self.asked += 1
        return self.closes


def test_the_spread_is_asked_again_once_tws_connects(tmp_path, monkeypatch):
    """After an update the page asks for the roll before TWS has connected: the first ask can't say, and the loop's
    next one (or the dialog opened again) finds it."""
    tws = LateTws()

    async def go():
        m, _ = build_market(tmp_path, monkeypatch)
        m.feed_objs = [tws]
        sent = []
        m.broadcast = sent.append
        rs.put_record(m.store, "ES", rs.new_record("ES 12-26", "ES 03-27", rs.now_ms()))
        first = await m.roll_shift.find_spread("ES")
        why = rs.record_of(m.store, "ES")["why"]
        tws.up = True
        m.roll_shift.retry()
        await asyncio.gather(*m.roll_shift.running)
        return m, first, why, sent
    m, first, why, sent = asyncio.run(go())
    r = rs.record_of(m.store, "ES")
    assert first is None and why == "TWS is not connected" and tws.asked == 1
    assert (r["spread"], r["source"]) == (62.5, "tws") and "why" not in r
    assert sent.count({"type": "roll_shift", "symbol": "ES"}) == 2   # the reason, then the spread: the dialog updates


def test_a_spread_typed_while_tws_is_asked_stays(tmp_path, monkeypatch):
    class SlowTws(LateTws):
        async def day_closes(self, root, contracts, day):
            rs.skip(self.store, "ES", 60.0)   # typed (Don't move) before TWS answered
            return await super().day_closes(root, contracts, day)

    async def go():
        m, _ = build_market(tmp_path, monkeypatch)
        tws = SlowTws()
        tws.up, tws.store = True, m.store
        m.feed_objs = [tws]
        rs.put_record(m.store, "ES", rs.new_record("ES 12-26", "ES 03-27", rs.now_ms()))
        return m, await m.roll_shift.find_spread("ES")
    m, got = asyncio.run(go())
    r = rs.record_of(m.store, "ES")
    assert got is None and (r["spread"], r["source"], r["state"]) == (60.0, "typed", "skipped")


def test_tws_without_both_closes_is_asked_again_later_and_old_rolls_not_at_all(tmp_path, monkeypatch):
    tws = LateTws(closes={})
    tws.up = True
    clock = [rs.now_ms()]
    monkeypatch.setattr(rs, "now_ms", lambda: clock[0])

    async def go():
        m, _ = build_market(tmp_path, monkeypatch)
        m.feed_objs = [tws]
        rs.put_record(m.store, "ES", rs.new_record("ES 12-26", "ES 03-27", clock[0]))
        m.roll_shift.retry()
        await asyncio.gather(*m.roll_shift.running)
        m.roll_shift.retry()                       # a minute later: not asked yet
        await asyncio.gather(*m.roll_shift.running)
        once = tws.asked
        clock[0] += rs.NO_ANSWER_S * 1000
        m.roll_shift.retry()
        await asyncio.gather(*m.roll_shift.running)
        twice = tws.asked
        clock[0] += rs.RETRY_DAYS * rs.DAY_MS
        m.roll_shift.retry()
        await asyncio.gather(*m.roll_shift.running)
        return m, once, twice
    m, once, twice = asyncio.run(go())
    assert (once, twice, tws.asked) == (1, 2, 2)
    assert rs.record_of(m.store, "ES")["why"].startswith("TWS has no close of both contracts for ")


def test_opening_the_roll_asks_tws_again(client):
    m = client.app.state.market
    asked = []
    client.portal.call(lambda: setattr(m.roll_shift, "ask", asked.append))
    client.portal.call(lambda: rs.put_record(m.store, "ES", rs.new_record("ES 12-26", "ES 03-27", ROLL_AT)))
    client.get("/api/roll-shift/ES")
    assert asked == ["ES"]
    client.post("/api/roll-shift/ES/skip", json={"spread": 62.5})
    client.get("/api/roll-shift/ES")
    assert asked == ["ES"]   # a spread kept: nothing to ask


# --- bar replay from before a roll: the old contract's own prices ----------------------------------------------------
def _two_weeks(roll_at):
    """1-minute bars of Dec 7 to 18: the regular hours and an hour of each night, 62.50 lower until the roll."""
    out = []
    for i, d in enumerate((7, 8, 9, 10, 11, 14, 15, 16, 17, 18)):
        eve = ms(2026, 12, d, 0) - 7 * 3_600_000
        for start, n in ((eve, 60), (ms(2026, 12, d, 8, 30), 390)):
            for k in range(n):
                t = start + k * 60_000
                p = 7000 + 5 * i + (k * 7 % 23) * 0.25 - (62.5 if t < roll_at else 0)
                out.append(Bar(t, p, p + 0.5, p - 0.5, p + 0.25, 100 + k % 9))
    return out


def _levels(d, kind):
    if kind == "prof":
        return [(x["start"], x["vah"], x["poc"], x["val"]) for x in d["sessions"]]
    if kind == "tpo":
        return [(x["win"][0], *x["va"], x["poc"]) for x in d["profiles"]]
    ps = [d["profile"]] if kind == "aavp" else d["profiles"]
    return [(p["window"][0], p["vah"], p["poc"], p["val"]) for p in ps if p]


def test_a_replay_before_the_roll_is_on_the_old_contracts_prices(tmp_path, monkeypatch):
    """Bar replay's clock before a roll replays the old contract's bars as they traded, so nothing in its profiles is
    moved up by a spread that did not exist yet: the volume profiles and the TPO are those of Shift At Roll off. From the
    roll on, and live, the old contract's part is moved, as before."""
    import time as time_mod
    monkeypatch.setenv("CHART_WORKERS", "0")
    now = ms(2026, 12, 18, 16, 30)
    at = ms(2026, 12, 14, 17)
    monkeypatch.setattr(time_mod, "time", lambda: now / 1000)

    async def go():
        m, _ = build_market(tmp_path, monkeypatch)
        m.store.insert_bars_if_missing("ES", _two_weeks(at))
        rs.put_record(m.store, "ES", {**rs.new_record("ES 12-26", "ES 03-27", at), "spread": 62.5})
        out = {}
        for name, until in (("before", ms(2026, 12, 9, 14)), ("moment", at), ("after", ms(2026, 12, 16, 11)), ("live", None)):
            for kind, given in (("aavp", {"AnchorPeriod": "Month"}), ("pvp", {"Period": "Weekly"}), ("prof", {})):
                for on in (True, False):
                    d = await m.vp.get(kind, "ES", given={**given, "ShiftAtRoll": on}, until=until, rid=f"{name}{on}")
                    out[name, kind, on] = _levels(d, kind)
            for on in (True, False):   # (rows of 0.50: the spread is a whole number of them, so the rows line up)
                d = await m.tpo.get("ES", 30, tpo.settings({"ShiftAtRoll": on, "ShowLive": True, "ShowValueArea": True,
                                                            "AutoRowHeight": False, "RowHeightTicks": 2}), False, until)
                out[name, "tpo", on] = _levels(d, "tpo")
        await m.vp.settled()
        return out
    out = asyncio.run(go())
    for kind in ("aavp", "pvp", "prof", "tpo"):
        assert out["before", kind, True] and out["before", kind, True] == out["before", kind, False], kind
        for name in ("moment", "after", "live"):   # the roll counts from its own moment on
            on, off = out[name, kind, True], out[name, kind, False]
            assert len(on) == len(off) and on != off, (name, kind)
    day = lambda x: x[0] < at   # noqa: E731
    for name in ("moment", "after", "live"):
        for kind in ("prof", "tpo"):
            on, off = out[name, kind, True], out[name, kind, False]
            assert [x[1:] for x in on if day(x)] == [tuple(p + 62.5 for p in x[1:]) for x in off if day(x)], (name, kind)
            assert [x for x in on if not day(x)] == [x for x in off if not day(x)], (name, kind)


def test_a_roll_in_the_middle_of_a_session_counts_from_its_own_moment(tmp_path, monkeypatch):
    """Rolled by hand on Tuesday at 09:05: a replay at 03:00 is on the old contract's prices, at 09:05 on the new one's.
    roll_at: a profile as at an earlier moment, on the prices of a later one."""
    import time as time_mod
    monkeypatch.setenv("CHART_WORKERS", "0")
    at, now = ms(2026, 12, 15, 9, 5), ms(2026, 12, 18, 16, 30)
    monkeypatch.setattr(time_mod, "time", lambda: now / 1000)

    async def go():
        m, _ = build_market(tmp_path, monkeypatch)
        m.store.insert_bars_if_missing("ES", _two_weeks(at))
        rs.put_record(m.store, "ES", {**rs.new_record("ES 12-26", "ES 03-27", at), "spread": 62.5})

        async def poc(until, rid, **kw):
            d = await m.vp.get("pvp", "ES", given={"Period": "Weekly", "ProfilesToKeep": 1}, until=until, rid=rid, **kw)
            return d["profiles"][-1]["poc"]
        close = ms(2026, 12, 14, 17)
        return [await poc(ms(2026, 12, 15, h, mi), "r") for h, mi in ((3, 0), (9, 5), (9, 6), (3, 0))], \
            [await poc(close, "s"), await poc(close, "t", roll_at=ms(2026, 12, 15, 3)), await poc(close, "u", roll_at=at)]
    clocks, closes = asyncio.run(go())
    assert clocks[1] == clocks[2] == clocks[0] + 62.5 and clocks[3] == clocks[0]
    assert closes[0] == closes[1] and closes[2] == closes[0] + 62.5
