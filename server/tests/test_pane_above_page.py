"""Indicator panes above the price pane, collapsed panes and the Tatanka studies' pane controls in the page itself:
Chrome through Playwright (pane_above_page.js) on a sim server with a day of ES's 1-minute bars (test_plus_price.py's),
at 1400 x 900 in Central Time. PANE_ABOVE_SHOTS: where the screenshots go (default: the test's temp dir)."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from test_plus_price import _playwright, _sim_server


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("paneabove")
    shots = Path(os.environ.get("PANE_ABOVE_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    with _sim_server(tmp / "data") as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("pane_above_page.js")), str(port), str(shots)],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out


def order(state):
    """The panes from the top: what is in each (the price pane as 'price')."""
    out = {state["candles"]: "price"}
    for t, x in state["inds"].items():
        assert x["lib"] == x["at"], (t, x)   # made where the layout says
        out[x["lib"]] = t if x["lib"] not in out else f"{out[x['lib']]}+{t}"
    return [out[i] for i in sorted(out)]


def test_a_pane_goes_above_the_price_pane_from_its_menu_and_shift_up(page):
    """MACD's menu: Move pane up (RSI's and MACD's change places), then Shift+↑ on its header: above the price pane, the
    focus staying on its header. The price pane is the library's second; the legend sits at its top, under MACD's."""
    assert order(page["start"]) == ["price+ema", "rsi", "macd"]
    assert "Move pane upShift+↑" in page["macdMenu"] and "Move to new pane above" not in page["macdMenu"]   # (alone in its pane)
    assert order(page["macdUp"]) == ["price+ema", "macd", "rsi"]
    a = page["above"]
    assert order(a) == ["macd", "price+ema", "rsi"] and a["pp"] == 1 and a["candles"] == 1
    assert a["recs"]["macd"] == {"n": 0, "up": True} and a["recs"]["rsi"] == {"n": 1} and a["recs"]["ema"] is None
    assert abs(a["ppTop"] - a["panes"][1]["top"]) <= 1 and abs(a["legendTop"] - (a["ppTop"] + 6)) <= 1   # (half pixels)
    assert [h["top"] for h in a["heads"] if h["id"] == page["ids"]["macd"]][0] < a["ppTop"]   # MACD's header over its pane, above
    assert page["focus"] == "Hide MACD 12 26 9"


def test_the_price_panes_pointer_menu_and_axis_follow_it_below_a_pane(page):
    """Below MACD's pane, the price under the pointer is the price pane's at that row (not the row's from the chart's
    top), the + and its price tag are on that row, the right-click menu offers an alert at that price, and a drag on
    the price axis there takes the price pane's scale off auto, not MACD's."""
    h = page["hover"]
    assert abs(h["row"] - h["want"]) <= 1.5 and not h["plusHidden"] and abs(h["plusTop"] - h["y"]) <= 2   # (the crosshair's whole pixels)
    at = float(next(x for x in page["ctx"] if x.startswith("Add alert at ")).removeprefix("Add alert at "))
    assert abs(at - float(page["ctxWant"])) <= 0.25, (page["ctxWant"], page["ctx"])   # (a tick: the half pixel; the pane above is 190 px)
    assert page["axisDrag"] == {"price": False, "macd": True}


def test_move_to_new_pane_above_and_a_reload_keep_it(page):
    assert "Move to new pane above" in page["emaMenu"] and "Move pane up" in " ".join(page["emaMenu"])
    e = page["emaAbove"]
    assert order(e) == ["macd", "ema", "price", "rsi"] and e["recs"]["ema"] == {"g": page["ids"]["ema"], "n": 1, "up": True}
    assert order(page["reloaded"]) == order(e) and page["reloaded"]["recs"] == e["recs"]


def test_a_pane_collapsed_to_its_header_keeps_its_values_going(page):
    """Collapse pane: RSI's pane is its header's height, its lines and levels not drawn, its header shown with Expand
    pane, its values still moving with the trades; kept on its record. Expand pane gives it its height back."""
    assert "Collapse pane" in page["rsiMenu"]
    f = page["folded"]
    rsi = f["inds"]["rsi"]
    assert f["recs"]["rsi"] == {"n": 2, "fold": True} and not rsi["visible"] and sum(rsi["levels"]) == 0
    assert 22 <= f["panes"][rsi["lib"]]["h"] <= 30
    head = [x for x in f["heads"] if x["id"] == page["ids"]["rsi"]][0]
    assert not head["hidden"] and head["expand"] and head["text"].startswith("RSI 14 3")
    assert len(page["foldValues"]) >= 2 and len(set(page["foldValues"])) >= 2
    x = page["expanded"]
    assert x["inds"]["rsi"]["visible"] and x["panes"][x["inds"]["rsi"]["lib"]]["h"] > 80 and "fold" not in (x["recs"]["rsi"] or {})


def test_a_tatanka_studys_menu_moves_and_maximizes_the_price_pane(page):
    """The AMT Toolkit's legend row has a ⋯: Settings, Hide, the price pane's Move pane up, Move pane down and Maximize
    pane, Remove (no Move to another pane or Collapse: it draws on the bars). Move pane up takes the price pane past the
    EMA's pane; Shift+↓ on its row brings it back; Maximize pane gives it the chart, Restore pane (by the legend) the
    heights back."""
    m = page["amtMenu"]
    assert m[:2] == ["Settings…", "Hide"] and m[-1] == "Remove from the chart"
    assert [x for x in m if x.startswith(("Move pane", "Maximize"))] == ["Move pane upShift+↑", "Move pane downShift+↓", "Maximize pane"]
    assert not any(x.startswith(("Merge", "Move to", "Collapse")) for x in m)
    assert order(page["amtUp"]) == ["macd", "price", "ema", "rsi"] and order(page["amtDown"]) == ["macd", "ema", "price", "rsi"]
    assert page["amtFocus"] == "amt"   # (the focus stays on its row)
    pm = page["pmax"]
    assert pm["ppRestore"] and pm["panes"][pm["pp"]]["h"] > 600 and all(x["h"] <= 4 for i, x in enumerate(pm["panes"]) if i != pm["pp"])
    assert all(r and r.get("pmax") for r in pm["recs"].values())
    r = page["pRestored"]
    assert not r["ppRestore"] and not any(x and x.get("pmax") for x in r["recs"].values())
    assert [p["f"] for p in r["panes"]] == [p["f"] for p in page["amtDown"]["panes"]]
