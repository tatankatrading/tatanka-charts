"""The footprint in the page itself: Chrome through Playwright (footprint_page.js) on a sim server holding ES trades of
one morning, at 1400 x 800 and at a phone's 390 x 844, each on a server of its own (a chart's settings follow its
workspace to every device). Bar A is a buy stack, B and C touch its zone, D trades through it, E is a sell stack still
on, F an ask against an empty row. Settings saved before these load as they were; the zones, the imbalance marks in
every mode and zoomed out, and the statistics rows are read back from the screen's pixels; the minimum difference, Against
an empty row and the statistics rows are set from the panel and the Indicators dialog and kept. FOOTPRINT_SHOTS: where
the page's screenshots go (default: the test's temp dir). The rules themselves are test_footprint_imbalances.py's."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from chartsrv.bars import make_series, parse_spec
from chartsrv.models import Bar, Tick
from chartsrv.store import Store
from test_footprint_imbalances import ct
from test_plus_price import _bars, _playwright, _sim_server

DAY = "2026-11-17"   # a Tuesday; _sim_server's bars are the Monday before
P0 = round(_bars()[-1].c / 0.25)   # Monday's last close, as a price index: the morning trades around it
OLD = [{"rows": "1", "ratio": 250, "poc": False, "minVol": 0}, {"rows": "auto", "ratio": 400, "poc": True, "minVol": 0}]
NEW = {"minDiff": 10, "empty": False, "marks": True, "stack": 3, "extend": "through", "stats": ["vol", "delta", "cum"]}
# Each 5-minute bar's trades in time order: (ticks above P0, side, size); a buy on the ask is 1, a sell on the bid -1.
BARS = {
    "09:00": [(0, -1, 2), (1, -1, 1), (2, -1, 1), (3, -1, 1), (4, -1, 1), (0, 1, 2), (1, 1, 40), (2, 1, 40), (3, 1, 40), (4, 1, 2)],
    "09:05": [x for k in range(3, 9) for x in ((k, 1, 5), (k, -1, 5))],                  # low: the zone's top (P0 + 3)
    "09:10": [x for k in range(6, 0, -1) for x in ((k, -1, 4), (k, 1, 4))],              # low: its lowest price (P0 + 1)
    "09:15": [x for k in range(4, -1, -1) for x in ((k, -1, 3), (k, 1, 3))],             # a tick under it: through
    "09:20": [(9, 1, 2), (9, -1, 2), (10, 1, 1), (10, -1, 40), (11, 1, 1), (11, -1, 40), (12, 1, 1), (12, -1, 40), (13, 1, 1), (13, -1, 2)],
    "09:25": [(4, 1, 3), (4, -1, 3), (6, 1, 50), (7, 1, 3), (7, -1, 3)],                 # 50 bought at P0 + 6, nothing at + 5
}


def morning() -> tuple[list[Tick], list[Bar]]:
    """The trades of BARS and their 1-minute bars; then quiet minutes without trades to 15:00 (under E's zone), so the
    bars after F are close by."""
    ticks = []
    for hm, trades in BARS.items():
        t0 = ct(f"{DAY}T{hm}")
        ticks += [Tick("ES", t0 + 2000 * j, (P0 + k) * 0.25, size, side) for j, (k, side, size) in enumerate(trades)]
    s = make_series(parse_spec("1m"), 0.25, 2)
    for tk in ticks:
        s.on_tick(tk)
    quiet = [Bar(t=t, o=(P0 + 5) * 0.25, h=(P0 + 6) * 0.25, l=(P0 + 4) * 0.25, c=(P0 + 5) * 0.25, v=10, bv=5, sv=5, n=4)
             for t in range(ct(f"{DAY}T09:30"), ct(f"{DAY}T15:00"), 60_000)]
    return ticks, list(s.bars) + quiet


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("fp")
    shots = Path(os.environ.get("FOOTPRINT_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    ticks, bars = morning()
    data = json.dumps({"t": [ct(f"{DAY}T{hm}") for hm in BARS], "p0": P0, "old": OLD})
    out = {}
    for name in ("desktop", "phone"):
        with _sim_server(tmp / name) as port:
            st = Store(tmp / name / "chart.db")
            st.write(ticks, [])
            st.insert_bars_if_missing("ES", bars)
            st.close()
            r = subprocess.run(["node", str(Path(__file__).with_name("footprint_page.js")), str(port), str(shots), data, name],
                               capture_output=True, text=True, timeout=600, check=False)
        assert r.returncode == 0, r.stderr
        o = json.loads(r.stdout.strip().split("\n")[-1])
        if "skip" in o:
            pytest.skip(o["skip"])
        assert not o.get("error"), o.get("error")
        assert o["errors"] == []
        out[name] = o[name]
    return out


DEVICES = ["desktop", "phone"]
tinted = lambda c, ch: c[ch] - min(c) > 12   # noqa: E731  (that channel well over the others: a tint of a color)


@pytest.mark.parametrize("dev", DEVICES)
def test_settings_saved_before_load_as_they_were_each_tabs_own(walk, dev):
    """Two tabs saved before (rows, Imbalance %, POC and the old minVol): each loads its own as it was, the new settings
    at their defaults; the panel shows them."""
    o = walk[dev]
    assert o["loaded"]["tab"] == 0
    assert o["loaded"]["set"] == {"rows": "1", "ratio": 250, "poc": False, **NEW}
    assert o["loaded"]["ui"] == {"rows": "1", "ratio": "250", "poc": False, "min": "10"}
    assert o["tab2"] == {"tab": 1, "set": {"rows": "auto", "ratio": 400, "poc": True, **NEW}}


@pytest.mark.parametrize("dev", DEVICES)
def test_stacked_zones_go_on_until_price_trades_through_them(walk, dev):
    """A's buy zone (P0 + 1 to + 3) goes on through B and C, which only touch it, and stops at D, a tick under it; E's
    sell zone (P0 + 10 to + 12) goes on over F and the quiet bars after it, to the sim's live bars days later at its
    price far above. On the screen: B's slot at A's zone tinted the up color, E's not; right of F at E's zone tinted the
    down color, above it the background."""
    o = walk[dev]
    assert o["mode"] == "bidask" and o["sp"] >= 36   # cells
    live = len(BARS) + 66   # A..F, then 09:30 to 14:55
    assert o["zones"] == [{"i": 0, "side": 1, "lo": P0 + 1, "hi": P0 + 3, "end": 3}, {"i": 4, "side": -1, "lo": P0 + 10, "hi": P0 + 12, "end": live}]
    p = o["pixels"]
    bg = [int(p["background"][i:i + 2], 16) for i in (1, 3, 5)]
    assert tinted(p["buyZoneInB"], 2) and not tinted(p["buyZoneAfterD"], 2), p
    assert tinted(p["sellZoneRight"], 0), p
    assert max(abs(a - b) for a, b in zip(p["aboveSellZone"], bg)) <= 12, p


@pytest.mark.parametrize("dev", DEVICES)
def test_imbalances_are_marked_in_every_mode_and_zoomed_out(walk, dev):
    """A's buy imbalances a bar of the up color on their cells' right edge, E's sell ones of the down color on the left,
    in Bid x Ask, Delta and Volume, at bars too narrow for the numbers, and as ticks beside the candles zoomed out; a
    cell with none has no mark."""
    m = walk[dev]["marks"]
    up = lambda c: c[2] > 200 and c[2] - c[0] > 100   # noqa: E731  (#00b4ff, its edge blended a little)
    down = lambda c: c[0] > 200 and c[0] - c[2] > 80   # noqa: E731  (#ff5252)
    for mode in ("bidask", "delta", "volume"):
        assert up(m[mode]["buy"]) and down(m[mode]["sell"]), (mode, m[mode])
        assert not up(m[mode]["none"]) and not down(m[mode]["none"]), (mode, m[mode])
    assert up(m["narrow"]["buy"]) and 36 <= m["narrow"]["sp"] < 40
    assert m["zoomedOut"]["sp"] < 36 and up(m["zoomedOut"]["buy"]) and down(m["zoomedOut"]["sell"]), m["zoomedOut"]


@pytest.mark.parametrize("dev", DEVICES)
def test_the_statistics_rows(walk, dev):
    """Volume, delta and cumulative delta under the bars by default: A's delta (+118) shaded the up color, E's (-118)
    the down color; the cumulative delta starts with Tuesday's session (Monday's bars before it don't count); the min
    and max delta from the server; the price scale leaves room so the bars sit above the rows."""
    s = walk[dev]["stats"]
    assert s["values"]["vol"] == [130, 60, 48, 30, 130, 62]
    assert s["values"]["delta"] == [118, 0, 0, 0, -118, 50]
    assert s["values"]["cum"] == [118, 118, 118, 118, 0, 50]
    assert s["minmax"][0] == [-6, 118] and s["minmax"][4] == [-118, 2] and s["minmax"][5] == [0, 53]
    assert tinted(s["deltaA"], 2) and tinted(s["deltaE"], 0), s
    assert abs(s["margin"] - (s["band"] + 0.05)) < 0.01
    assert s["lowestBar"] < s["paneH"] * (1 - s["band"])


@pytest.mark.parametrize("dev", DEVICES)
def test_the_panel_and_the_dialog_set_them_and_a_reload_keeps_them(walk, dev):
    """The panel's minimum difference at 60 leaves no stack (40 against 1 or 2); back at 10. In Settings… (the
    Indicators dialog: its groups, nothing wider than the screen) Against an empty row on makes F's 50 against nothing
    an imbalance, marked; all seven statistics rows take more room; 1 row in a stack is refused. A reload keeps it all;
    the other tab keeps its own."""
    o = walk[dev]
    assert o["min60"]["set"] == 60 and o["min60"]["zones"] == 0 and "60 more contracts" in o["min60"]["info"]
    assert o["panelOverflow"] <= 0
    assert o["dialog"]["title"] == "Footprint" and o["dialog"]["groups"] == ["Cells", "Imbalances", "Stacked imbalances", "Bar statistics"]
    assert o["dialog"]["overflow"] <= 0
    assert o["stack1"]["bad"] and o["stack1"]["stack"] == 3 and "Rows in a stack" in o["stack1"]["toast"]
    want = {"rows": "1", "ratio": 250, "poc": False, **NEW, "empty": True, "stats": ["vol", "delta", "dpct", "dmin", "dmax", "cum", "dchg"]}
    assert o["after"]["set"] == want and o["after"]["buyF"] == [P0 + 6]
    assert o["after"]["markF"][2] > 200 and o["after"]["markF"][2] - o["after"]["markF"][0] > 100, o["after"]
    assert o["after"]["margin"] > walk[dev]["stats"]["margin"] + 0.05
    assert o["reloaded"] == {"set": want, "fp": "volume"} and o["back"] == want
    assert o["tab2"]["set"]["empty"] is False and o["tab2"]["set"]["stats"] == ["vol", "delta", "cum"]
