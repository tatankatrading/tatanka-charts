"""The footprint's min and max delta (its bar statistics rows): the lowest and highest a bar's delta was trade by trade,
worked out on the server where the trades are (footprint.compute), so a closed bar and the forming one, whose
once-a-second refresh reads the trades not written yet too, give the same numbers. The rows of the statistics drawn on
the chart are test_footprint_imbalances.py's; the page, test_footprint_page.py."""
import time

import pytest

from chartsrv.bars import make_series, parse_spec
from chartsrv.footprint import compute
from chartsrv.models import Tick
from test_hunt_web_chart import app_client  # noqa: F401  (app_client: the app, as a fixture)
from test_redesign_footprint import T0
from test_redesign_footprint import chart as built


def tk(ts, price, size, side):
    return Tick("ES", ts, price, size, side)


def running(ticks) -> tuple[int, int]:
    """The lowest and highest delta after each trade with a side, the long way."""
    d, seen = 0, []
    for t in ticks:
        d += t.size if t.side > 0 else -t.size if t.side < 0 else 0
        seen.append(d)
    return min(seen), max(seen)


def test_min_and_max_delta_follow_the_trades_in_time_order():
    """+5, -12, +3, +20: the delta is 5, -7, -4, 16, so min -7 and max 16 (the bar's delta, 16, at its end). The same
    trades in another order fill the same rows but reach other extremes."""
    t = 1000
    ticks = [tk(t, 100.0, 5, 1), tk(t + 1, 99.75, 12, -1), tk(t + 2, 100.0, 3, 1), tk(t + 3, 100.25, 20, 1)]
    (bar,) = compute(ticks, [t], t + 60_000, 0.25)
    assert (bar["dmin"], bar["dmax"]) == (-7, 16) == running(ticks)
    swapped = [ticks[3], ticks[1], ticks[2], ticks[0]]
    swapped = [tk(t + i, x.price, x.size, x.side) for i, x in enumerate(swapped)]
    (other,) = compute(swapped, [t], t + 60_000, 0.25)
    assert other["rows"] == bar["rows"] and (other["dmin"], other["dmax"]) == (8, 20)


def test_the_first_trade_counts_and_an_all_buy_bar_has_a_positive_min():
    """From the bar's first trade, not from 0 before it: three buys of 4, 2, 6 give min 4 and max 12. A bar starting
    with a sell has a negative min at once. A trade without a side leaves the delta where it was (the rows give it the
    tick rule, the bar's delta leaves it out). A bar with no trades: 0 and 0."""
    t = 5000
    (a, b, c) = compute([tk(t, 100.0, 4, 1), tk(t + 1, 100.25, 2, 1), tk(t + 2, 100.5, 6, 1),
                         tk(t + 60_000, 100.0, 9, -1), tk(t + 60_001, 100.0, 50, 0), tk(t + 60_002, 100.25, 3, 1)],
                        [t, t + 60_000, t + 120_000], t + 180_000, 0.25)
    assert (a["dmin"], a["dmax"]) == (4, 12)
    assert (b["dmin"], b["dmax"]) == (-9, -6)   # -9, -9 (no side), -6
    assert b["rows"] == [[400, 59, 0], [401, 0, 3]]   # the 50 with no side: unchanged after a sell, a sell in the rows
    assert (c["rows"], c["dmin"], c["dmax"]) == ([], 0, 0)


def test_a_print_shared_by_bars_opening_in_its_millisecond_moves_each_ones_delta():
    """Tick, volume, range and Renko bars: one print finishing a bar and opening the next is shared out by their
    volumes, and each part moves its own bar's delta. Asked alone with its `pre`, the second bar gets the same."""
    t0, t1 = 1_000_000, 1_001_000
    ticks = [tk(t0, 6000.0, 300, 1), tk(t1, 6000.25, 400, -1), tk(t1, 6000.5, 10, 1)]
    s = make_series(parse_spec("500v"), 0.25, 2)
    for x in ticks:
        s.on_tick(x)
    bars = [b.to_dict() for b in s.bars]
    a, b = compute(ticks, [t0, t1], t1 + 1, 0.25, vols=[500, 210])
    assert (a["dmin"], a["dmax"]) == (100, 300) and bars[0]["d"] == 100   # +300, then -200 of the print
    assert (b["dmin"], b["dmax"]) == (-200, -190) and bars[1]["d"] == -190   # the print's other 200 sold, then 10 bought
    (alone,) = compute(ticks, [t1], t1 + 1, 0.25, vols=[210], pre=bars[1]["pre"])
    assert (alone["dmin"], alone["dmax"]) == (b["dmin"], b["dmax"])


@pytest.mark.parametrize("spec", ["1000v", "10t", "6r", "4k"])
def test_every_trade_built_bars_delta_ends_inside_its_min_and_max(spec):
    """On bars where prints finish several (test_redesign_footprint's cases), each share moving its own bar's delta:
    each bar's delta lies between its min and max, and on some bars they reach past it."""
    ticks, bars = built(spec)
    got = compute(ticks, [b["t"] for b in bars], ticks[-1].ts + 1, 0.25, vols=[b["v"] for b in bars])
    for b, f in zip(bars, got):
        assert f["dmin"] <= b["d"] <= f["dmax"], (spec, b, f)
    assert any(f["dmin"] < b["d"] or f["dmax"] > b["d"] for b, f in zip(bars, got)), spec   # not just the end


def test_the_forming_bar_agrees_with_the_closed_bar_and_with_any_request(app_client):
    """The forming bar's refresh reads the stored trades and those still in the write buffer; asked again once the
    rest of its trades are in, and once it has closed (asked alone, and with the bar before it), its min and max are
    the same, the extremes of its trades in time order."""
    t0 = T0   # 09:00 CT a weekday or more back: the forming bar's request reaches an hour past now, inside 8 days
    t1 = t0 + 60_000
    before = [tk(t0 + 1000, 6000.0, 7, 1), tk(t0 + 2000, 6000.25, 2, -1)]
    first = [tk(t1 + 1000, 6000.0, 6, -1), tk(t1 + 2000, 5999.75, 9, -1), tk(t1 + 3000, 6000.0, 4, 1)]
    rest = [tk(t1 + 4000, 6000.25, 30, 1), tk(t1 + 5000, 6000.5, 2, 0), tk(t1 + 6000, 6000.25, 25, -1)]

    def ask(c, starts, end):
        r = c.post("/api/footprint", json={"symbol": "ES", "starts": starts, "end": end})
        assert r.status_code == 200, r.text
        return r.json()["bars"]
    live = int(time.time() * 1000) + 3_600_000   # the chart's end for the forming bar: an hour ahead
    with app_client(before + first) as c:
        (f1,) = ask(c, [t1], live)
        assert (f1["dmin"], f1["dmax"]) == running(first) == (-15, -6)
        c.app.state.market.tick_buf.extend(rest)   # come in live, not written yet
        (f2,) = ask(c, [t1], live)
        assert (f2["dmin"], f2["dmax"]) == running(first + rest) == (-15, 19)
        closed = ask(c, [t1], t1 + 60_000)[0]
        both = ask(c, [t0, t1], t1 + 60_000)
        assert closed == both[1] == f2
        assert (both[0]["dmin"], both[0]["dmax"]) == (5, 7)
    with app_client(before + first + rest) as c:   # all of them written: the same
        assert ask(c, [t1], t1 + 60_000)[0] == ask(c, [t0, t1], t1 + 60_000)[1] == f2


@pytest.fixture
def sim(tmp_path, monkeypatch, in_session):
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "sim")
    monkeypatch.setenv("CHART_SIM_WARMUP_MIN", "30")
    from fastapi.testclient import TestClient
    from chartsrv.app import app
    with TestClient(app) as c:
        yield c


def test_on_the_sims_bars_each_delta_is_inside_its_min_and_max_whatever_bars_are_asked(sim):
    """The simulator's 1-minute bars: each closed bar's delta lies between its min and max, and a bar asked alone
    gives the same min and max as asked with the bars around it."""
    time.sleep(0.5)
    with sim.websocket_connect("/ws") as ws:
        ws.send_json({"op": "sub", "id": 1, "symbol": "ES", "spec": "1m"})
        for _ in range(500):
            m = ws.receive_json()
            if m["type"] == "history":
                break
    bars = m["bars"][:-1]
    starts = [b["t"] for b in bars]
    got = sim.post("/api/footprint", json={"symbol": "ES", "starts": starts, "end": starts[-1] + 60_000}).json()["bars"]
    for b, f in zip(bars, got):
        assert f["dmin"] <= b["d"] <= f["dmax"], (b, f)
    for k in (0, len(bars) // 2, len(bars) - 1):
        (one,) = sim.post("/api/footprint", json={"symbol": "ES", "starts": [starts[k]], "end": starts[k] + 60_000}).json()["bars"]
        assert (one["dmin"], one["dmax"]) == (got[k]["dmin"], got[k]["dmax"])
