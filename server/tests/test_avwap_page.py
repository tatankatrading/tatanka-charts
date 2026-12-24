"""The anchored VWAP in the page itself: Chrome through Playwright (avwap_page.js) on a sim server with ES's 1-minute
bars of a Monday, as a trader uses it. Each one is the chart's own: in a two-chart layout of ES, and in two tabs of ES,
one added or removed on one leaves the other alone; another symbol shows none of ES's. The old per-symbol anchor goes
to the layout's first chart (two and three charts of ES, the first loading last) and its key goes. Tapping a bar, a quick anchor and a typed time add one; dragging its ▲ and typing a time
move it; its settings survive a reload; the legend and data window list its values."""
import json
import subprocess
from pathlib import Path

import pytest

from test_plus_price import _playwright, _sim_server


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("avwap")
    with _sim_server(tmp / "data") as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("avwap_page.js")), str(port)],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out


def _count(states):
    return [len(s["all"]) for s in states]


def test_the_old_per_symbol_anchor_goes_to_the_first_chart_of_a_layout_and_its_key_goes(walk):
    """Both charts of the layout show ES, chart 1's page held back so chart 2 loads first; the old anchor:ES is on
    chart 1 only (by its place in the layout, not by which loaded first), marked as the one moved from before and
    drawn there; the key is gone, and a second load moves nothing."""
    assert walk["cells"] == [["ES", 0], ["ES", 1]]
    assert walk["loadedAt"][1] < walk["loadedAt"][0]
    assert _count(walk["migrated"]) == [1, 0]
    one = walk["migrated"][0]
    assert one["all"][0][0] == "ES" and one["all"][0][2] is True and one["shown"] == 1 and one["lines"] == 1
    assert walk["keyAfter"] is None
    assert walk["migratedAgain"] == walk["migrated"]


def test_with_three_charts_of_one_symbol_the_first_one_takes_it(walk):
    """Three charts of ES side by side, chart 3 loading first and chart 1 last: the old anchor is chart 1's alone, and
    its key goes."""
    th = walk["three"]
    assert th["cells"] == [["ES", 0], ["ES", 1], ["ES", 2]]
    assert th["loadedAt"][2] < th["loadedAt"][1] < th["loadedAt"][0]
    assert th["old"] == [[["ES", th["t"]]], [], []] and th["key"] is None


def test_adding_and_removing_on_one_chart_of_a_layout_leaves_the_other_alone(walk):
    """+ Tap a bar, then a bar: a second one on that chart, at that bar's open; the other chart of ES has none. The ✕
    of the one moved from before takes it off and leaves the other. Each chart keeps them in its own tab's studies."""
    t = walk["tapped"]
    assert len(t["a"]["all"]) == 2 and t["at"] in [x[1] for x in t["a"]["all"]] and t["a"]["lines"] == 2
    assert t["b"] == {"all": [], "shown": 0, "lines": 0}
    assert walk["removed"]["a"]["all"] == [["ES", t["at"], False]]   # the one moved from before taken off, the tapped one kept
    assert walk["removed"]["b"]["all"] == []
    assert sorted([walk["layoutStore"]["c0"], walk["layoutStore"]["c1"]]) == [[0], [1]]


def test_two_tabs_of_es_each_keep_their_own(walk):
    """A new tab starts as a copy of the open one's studies, then each is its own: a quick anchor on tab 2 is not on
    tab 1, a time typed on tab 1 is not on tab 2, and removing it on tab 1 leaves tab 2 as it was."""
    tb = walk["tabs"]
    assert tb["tab2"] == tb["n0"] + 1 and tb["tab1"] == tb["n0"]
    assert tb["tab1b"] is True and tb["tab2Own"] is False and tb["tab1Count"] == tb["n0"] + 1
    assert walk["tabRemove"] == {"tab1": tb["n0"], "tab2": walk["tabRemove"]["tab2Before"], "tab2Before": tb["n0"] + 1}


def test_several_on_one_chart_and_none_on_another_symbol(walk):
    """Two on one chart, each with its VWAP and band 1 drawn (3 lines each) and its legend row; switched to NQ the
    chart shows none of ES's (no lines, no legend row, the Studies row off); back on ES they are there again."""
    assert walk["several"] == {"shown": 2, "lines": [3, 3], "legend": 2}
    assert walk["nq"] == {"shown": 0, "lines": 0, "legend": False, "menu": False}
    assert walk["es"]["shown"] == 2 and walk["es"]["lines"] == 2


def test_dragging_the_marker_and_typing_a_time_move_the_anchor(walk):
    """Its ▲ dragged 5 bars right: the anchor is that bar's open, saved, and the chart scrolls again after; its time
    typed (CT) in its settings: the anchor is that time."""
    d = walk["drag"]
    assert d["moved"] and d["saved"] and d["i0"] == d["from"] + 5 and d["scroll"]
    assert walk["typed"] == "2026-11-16T11:00"


def test_settings_survive_a_reload(walk):
    """Source close, percentage bands, band 2 on at 2.5, the VWAP green 3 px dotted (its bands follow the color), fill
    1 at 20%, no prices on the axis and no name: after a reload, the same, and its lines drawn so."""
    r = walk["reload"]
    assert r["same"]
    assert r["a"] == {"src": "close", "mode": "pct", "bands": [{"on": True, "m": 1}, {"on": True, "m": 2.5}, {"on": False, "m": 3}],
                      "fill": 20, "axis": False, "label": False, "t": "2026-11-16T11:00"}
    assert r["v"] == ["#00ff00", 3, 1, False, True]
    assert r["u1"] == ["#00ff0087", True] and r["u2"] == [True, True] and r["u3"] is False


def test_the_legend_and_data_window_list_its_values(walk):
    """Its legend row: its name, then the VWAP's and each band's value; the data window: its name and value, then
    each band (+1% −1% +2.5% −2.5%), as the chart has them at the bar."""
    ro = walk["readout"]
    vals = [v for _, v in ro["want"]]
    assert [k for k, _ in ro["want"]] == ["VWAP", "+1%", "−1%", "+2.5%", "−2.5%"]
    assert ro["legend"] == ro["name"] + "".join(f" {v}" for v in vals)
    assert f"{ro['name']}{vals[0]}" in ro["dwin"] and all(f"{k}{v}" in ro["dwin"] for k, v in ro["want"][1:])
