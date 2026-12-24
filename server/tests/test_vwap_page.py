"""The chart's VWAPs in the page itself: Chrome through Playwright (vwap_page.js) on a sim server with ES's 1-minute bars
of a Monday, as a trader uses them. A chart saved before opens as it was; each legend row is its line's color; the
session VWAP's bands set in the Indicators dialog leave the RTH VWAP's alone; + Add another puts a weekly VWAP beside
them; tabs and a layout's charts each keep their own; a reload keeps them; an alert from the weekly VWAP takes its band
from the chart's copy; Apply to all charts from one chart's weekly VWAP reaches the other chart's."""
import json
import subprocess
from pathlib import Path

import pytest

from test_plus_price import _playwright, _sim_server


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("vwap")
    with _sim_server(tmp / "data") as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("vwap_page.js")), str(port)],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out


def shown(v):
    """The lines a VWAP draws: name -> [color, width]."""
    return {p: line[:2] for p, line in v["lines"].items() if line[2]}


def test_a_chart_saved_before_opens_as_it_was_and_its_legend_is_in_the_lines_colors(walk):
    """The session and RTH VWAP on with the one 1σ switch from before: both drawn 2 px in their colors with their 1σ
    bands dashed and see-through, as before; the legend rows in the lines' colors (the session one was amber)."""
    b = walk["before"]
    assert shown(b["ve"]) == {"v": ["#b39ddb", 2], "u1": ["#b39ddb87", 1], "l1": ["#b39ddb87", 1]}
    assert shown(b["vr"]) == {"v": ["#4dd0e1", 2], "u1": ["#4dd0e187", 1], "l1": ["#4dd0e187", 1]}
    assert walk["legend"]["ve"][0] == "rgb(179, 157, 219)" and walk["legend"]["vr"][0] == "rgb(77, 208, 225)"


def test_the_session_vwaps_bands_in_the_dialog_leave_the_rth_vwaps_alone(walk):
    """In the Indicators dialog (TradingView's Inputs and Style), band 1 at 1.5 and band 2 on at 2.5 standard deviations
    and fill 2 at 20%: the session VWAP draws them, the RTH VWAP keeps its 1σ band only."""
    assert walk["dialog"]["title"] == "VWAP (session)" and walk["dialog"]["groups"] == ["Inputs", "Style"]
    assert {"VWAP (session)", "VWAP (RTH)"} <= set(walk["dialog"]["list"])
    ve, vr = walk["banded"]["ve"], walk["banded"]["vr"]
    assert ve["a"]["bands"] == [{"on": True, "m": 1.5}, {"on": True, "m": 2.5}, {"on": False, "m": 3}]
    assert set(shown(ve)) == {"v", "u1", "l1", "u2", "l2"} and set(shown(vr)) == {"v", "u1", "l1"}
    assert ve["a"]["fills"][1] == {"on": True, "color": "#b39ddb", "op": 20}
    assert walk["fills"][0] == [[2.5, "rgba(179, 157, 219, 0.2)"]] and walk["fills"][1] == []


def test_add_another_puts_a_weekly_vwap_beside_them(walk):
    """+ Add another in the session VWAP's panel: a weekly VWAP, its own color, TradingView's band 1 and fill, in the
    Studies menu and the legend in its color; a reload keeps all three as set."""
    assert walk["panel"]["anchor"] == "session" and "17:00 CT" in walk["panel"]["info"] and walk["panel"]["more"] == "+ Add another"
    w = walk["added"]["vw_2"]
    assert w["name"] == "VWAP (week)" and w["a"]["anchor"] == "week" and shown(w) == {"v": ["#ffb74d", 2], "u1": ["#ffb74d87", 1], "l1": ["#ffb74d87", 1]}
    assert sorted(walk["menu"]) == ["VWAP (RTH)", "VWAP (session)", "VWAP (week)"]
    assert walk["legend2"]["vw_2"][0] == "rgb(255, 183, 77)" and walk["legend2"]["vw_2"][1].startswith("VWAP (week) ")
    assert walk["fills"][2] == [[1, "rgba(255, 183, 77, 0.08)"]]
    assert {k: v["a"] for k, v in walk["reloaded"].items()} == {k: v["a"] for k, v in walk["added"].items()}


def test_each_tab_and_each_chart_of_a_layout_keeps_its_own(walk):
    """A new tab starts as a copy of the open one's; there the weekly VWAP taken off and the session bands turned off,
    tab 1 keeps both. In a two-chart layout of ES a monthly VWAP added on one chart is not on the other."""
    assert "vw_2" not in walk["tab2"] and not any(b["on"] for b in walk["tab2"]["ve"]["a"]["bands"])
    assert walk["tab1"]["vw_2"]["on"] and walk["tab1"]["ve"]["a"]["bands"][1] == {"on": True, "m": 2.5}
    assert "VWAP (month)" in walk["layout"]["a"] and "VWAP (month)" not in walk["layout"]["b"]


def test_an_alert_from_the_weekly_vwap_takes_its_band_from_the_chart(walk):
    """Add alert… from the weekly VWAP (bands at 1.25 and 2): Weekly VWAP, its Line list the VWAP and each band at the
    copy's multiplier; the lower 1.25σ band saved as such, named so in the list; with the copy on Percentage bands, its
    +2% band."""
    a = walk["alert"]
    assert a["src"] == "vwap_week" and a["shown"]
    assert a["lines"][:5] == [["0", "VWAP"], ["1.25", "+1.25σ band"], ["-1.25", "−1.25σ band"], ["2", "+2σ band"], ["-2", "−2σ band"]]
    assert walk["saved"] == [[{"study": "vwap_week", "tolerance_ticks": 0, "rearm_ticks": 8, "band": -1.25}, "ES touches weekly VWAP −1.25σ"],
                             [{"study": "vwap_week", "tolerance_ticks": 0, "rearm_ticks": 8, "band": 2, "mode": "pct"}, "ES touches weekly VWAP +2%"]]


def test_apply_to_all_charts_from_a_weekly_vwap_reaches_the_other_charts_weekly_vwap(walk):
    """In a two-chart layout, the Indicators dialog on chart 1's weekly VWAP has Apply to all charts: band 3 on at 3.5
    there, applied to all: chart 2's weekly VWAP takes all of chart 1's settings (its bands, mode and look) and stays
    hidden as it was; chart 1's monthly VWAP and both session VWAPs keep theirs; a reload keeps it."""
    assert walk["allButton"] and walk["vwAllAsk"].startswith("The weekly VWAP on every tab of every chart, layout and workspace")
    b, a = walk["vwAll"]["before"], walk["vwAll"]["after"]
    wa, wb = a["a"]["vw_2"], a["b"]["vw_2"]
    assert wa["a"]["bands"][2] == {"on": True, "m": 3.5} and wb["a"] == wa["a"]
    assert b["b"]["vw_2"]["a"] != wa["a"] and not b["b"]["vw_2"]["on"] and not wb["on"]
    assert a["b"]["ve"]["a"] == b["b"]["ve"]["a"] and a["a"]["ve"]["a"] == b["a"]["ve"]["a"]
    assert [v["a"] for k, v in a["a"].items() if v["a"]["anchor"] == "month"] == [v["a"] for k, v in b["a"].items() if v["a"]["anchor"] == "month"]
    r = walk["vwAllReloaded"]
    assert r["a"]["vw_2"]["a"] == wa["a"] and r["b"]["vw_2"]["a"] == wa["a"]
