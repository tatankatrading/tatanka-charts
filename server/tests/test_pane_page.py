"""Indicator panes in the page itself, as TradingView's: Chrome through Playwright (pane_page.js) on a sim server with a
day of ES's 1-minute bars (test_plus_price.py's), at 1400 x 900 in Central Time. PANE_PAGE_SHOTS: where the screenshots
go (default: the test's temp dir)."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from test_plus_price import _playwright, _sim_server


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    """One walk of the page (pane_page.js) for the tests below: what each step saw."""
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("panes")
    shots = Path(os.environ.get("PANE_PAGE_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    with _sim_server(tmp / "data") as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("pane_page.js")), str(port), str(shots)],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out


def panes_of(state):
    """Pane number -> the indicator types in it, as the library has their series."""
    out = {}
    for t, x in state["inds"].items():
        assert x["lib"] == x["pane"], (t, x)   # made where the layout says
        out.setdefault(x["pane"], set()).add(t)
    return out


def test_a_new_chart_draws_each_oscillator_in_a_pane_of_its_own(page):
    s = page["start"]
    assert panes_of(s) == {0: {"ema"}, 1: {"rsi"}, 2: {"stoch"}, 3: {"macd"}, 4: {"atr"}}
    assert [p["f"] for p in s["panes"]] == [1, 0.5, 0.5, 0.5, 0.5] and set(s["recs"].values()) == {None}


def test_merge_and_unmerge_from_the_menu(page):
    """Move to pane above: Stochastics joins RSI's pane, its header under RSI's, each with its own scale (RSI the pane's,
    with the axis), its own levels and fill; the pane it left goes. Move to new pane below: it is back in a pane of its
    own, right under RSI's."""
    items = [x["text"] for x in page["stochMenu"]]
    assert items[:3] == ["Settings…", "Hide", "Add alert…"] and items[-1] == "Remove from the chart"
    assert "Move to pane above (RSI 14 3)" in items and "Move to pane below (MACD 12 26 9)" in items
    assert "Merge into pane with ATR 14" in items and "Move to price pane, own scale" in items and "Move to price pane, price scale" in items
    assert "Move to new pane below" not in items   # alone in its pane
    m = page["merged"]
    assert panes_of(m) == {0: {"ema"}, 1: {"rsi", "stoch"}, 2: {"macd"}, 3: {"atr"}}
    rsi, stoch = m["inds"]["rsi"], m["inds"]["stoch"]
    assert (rsi["k"], stoch["k"]) == (0, 1) and rsi["scales"] == [""] and stoch["scales"] == [f"i-{stoch['id']}"]
    assert rsi["levels"] == [70, 50, 30] and stoch["levels"] == [80, 50, 20] and rsi["fill"] and stoch["fill"]
    assert rsi["tags"] and stoch["tags"]   # both 0 to 100: Stochastics' values sit right on RSI's axis
    heads = {h["id"]: h for h in m["heads"]}
    assert 14 <= heads[stoch["id"]]["top"] - heads[rsi["id"]]["top"] <= 30   # one row under the other
    assert m["recs"]["stoch"] == {"g": rsi["id"], "n": 0}
    u = page["unmerged"]
    assert panes_of(u) == {0: {"ema"}, 1: {"rsi"}, 2: {"stoch"}, 3: {"macd"}, 4: {"atr"}} and u["inds"]["stoch"]["scales"] == [""]


def test_shift_arrows_move_the_focused_headers_pane(page):
    assert panes_of(page["keyUp"])[1] == {"macd"} and panes_of(page["keyUp"])[2] == {"rsi", "stoch"}
    assert page["keyFocus"] == "Hide MACD 12 26 9"   # the focus stays on its header
    assert panes_of(page["keyDown"]) == panes_of(page["merged"])


def test_maximize_and_restore_from_the_keyboard(page):
    """The ⋯ menu opened with Enter takes the focus; ↓ reaches Maximize pane; Enter maximizes: MACD's pane has the
    chart, the others a sliver with no header, the price pane's legend hides, its header says Restore pane, and the
    saved picture writes only its header. Restore pane gives every pane its height back."""
    assert page["menuFocus"] == "Settings…" and page["menuAt"].startswith("Maximize pane")
    mx, total = page["max"], sum(p["h"] for p in page["max"]["panes"])
    macd = mx["inds"]["macd"]["pane"]
    assert mx["panes"][macd]["h"] > total - 20 and all(p["h"] <= 4 for i, p in enumerate(mx["panes"]) if i != macd)
    assert [h["id"] for h in mx["heads"] if not h["hidden"]] == [mx["inds"]["macd"]["id"]]
    assert [h["restore"] for h in mx["heads"] if not h["hidden"]] == [True]
    assert page["maxOverlay"] == "none" and mx["recs"]["macd"]["max"] is True
    said = " ".join(page["maxPicture"])
    assert "MACD 12 26 9" in said and "RSI 14 3" not in said and "Stochastics" not in said
    assert [p["h"] for p in page["restored"]["panes"]] == [p["h"] for p in page["before"]["panes"]]
    assert "max" not in page["restored"]["recs"]["macd"] and not any(h["restore"] for h in page["restored"]["heads"])


def test_onto_the_price_pane_and_back(page):
    """Move to price pane, own scale: ATR draws on the price pane on a scale of its own, in the legend (with its ⋯),
    no header; the pane it left goes. On the price scale: the price's. Move to new pane below: a pane of its own again,
    right under the price pane."""
    a = page["atrOwn"]
    atr = a["inds"]["atr"]
    assert atr["pane"] == 0 and atr["scales"] == [f"i-{atr['id']}"] and atr["id"] in a["legend"]
    assert not atr["tags"] and page["atrPrice"]["inds"]["atr"]["tags"]   # no 5.00 among the prices on its own scale
    assert atr["id"] not in [h["id"] for h in a["heads"]] and len(a["panes"]) == 4
    po = page["atrPriceOnly"]   # "Scale price chart only" leaves a scale of its own fitting its values
    assert po["fits"] and po["range"] and po["range"]["from"] <= po["last"] <= po["range"]["to"] and po["range"]["to"] - po["range"]["from"] < 100
    items = [x["text"] for x in page["atrMenu"]]
    assert "✓On its own scale" in items and "On the price scale" in items and "Move to new pane below" in items
    assert any(x.startswith("Merge into pane with RSI 14 3") for x in items)
    assert page["atrPrice"]["inds"]["atr"]["scales"] == [""] and page["atrPrice"]["inds"]["atr"]["pane"] == 0
    b = page["atrBack"]
    assert b["inds"]["atr"]["pane"] == 1 and b["inds"]["atr"]["scales"] == [""] and len(b["panes"]) == 5 and atr["id"] not in b["legend"]


def test_an_average_moves_to_a_pane_of_its_own_and_back_as_it_was(page):
    e = page["emaPane"]
    assert e["inds"]["ema"]["pane"] == 1 and e["inds"]["ema"]["scales"] == [""] and e["inds"]["ema"]["id"] in [h["id"] for h in e["heads"]]
    back = page["emaBack"]
    assert back["inds"]["ema"]["pane"] == 0 and back["recs"]["ema"] is None and back["inds"]["ema"]["id"] in back["legend"]


def test_the_data_window_and_the_picture_go_pane_by_pane(page):
    """The data window lists the indicators as the panes are on screen (the price pane's, then each pane from the top,
    a rule before each pane); the picture writes each pane's headers at its pane, from the top down."""
    st = page["pictureOrder"]
    order = sorted(st["inds"].values(), key=lambda x: (x["pane"], x["k"]))
    names = {"ema": "EMA 21", "atr": "ATR 14", "rsi": "RSI 14 3", "stoch": "Stochastics 14 3 7", "macd": "MACD 12 26 9"}
    by_id = {x["id"]: t for t, x in st["inds"].items()}
    want = [names[by_id[x["id"]]] for x in order]
    got = [k for k, _ in page["dwin"] if k in names.values()]
    assert got == want
    seps = [k for k, cls in page["dwin"] if cls == "dw-pane"]
    assert seps == [names[by_id[x["id"]]] for x in order if x["k"] == 0 and x["pane"] > 0]
    ys = {t: y for t, y in page["picture"] if t in names.values()}
    pane_rows = [names[by_id[x["id"]]] for x in order if x["pane"] > 0]
    assert all(t in ys for t in pane_rows) and [ys[t] for t in pane_rows] == sorted(ys[t] for t in pane_rows)


def test_a_dragged_separator_is_kept_over_a_reload(page):
    d, r = page["dragged"], page["reloaded"]
    assert d["panes"][1]["h"] > page["pictureOrder"]["panes"][1]["h"] + 40   # dragged 60 px down
    hs = [x["h"] for x in d["recs"].values() if x and "h" in x]
    assert hs and all(isinstance(h, float | int) for h in hs)
    assert [abs(a["h"] - b["h"]) <= 1 for a, b in zip(d["panes"], r["panes"])] == [True] * len(d["panes"])
    assert panes_of(r) == panes_of(d) and r["recs"] == d["recs"]


def test_each_tab_keeps_its_own_panes(page):
    """A tab saved before (RSI and MACD, no panes said) draws each in a pane of its own; merging there leaves the first
    tab as it was, and each tab shows its own again when opened."""
    t2 = page["tab2"]
    assert panes_of(t2) == {1: {"rsi"}, 2: {"macd"}} and [p["f"] for p in t2["panes"]] == [1, 0.5, 0.5] and set(t2["recs"].values()) == {None}
    assert panes_of(page["tab2Merged"]) == {1: {"rsi", "macd"}}
    assert panes_of(page["tab1Again"]) == panes_of(page["reloaded"]) and page["tab1Again"]["recs"] == page["reloaded"]["recs"]
    assert [round(p["f"], 3) for p in page["tab1Again"]["panes"]] == [round(p["f"], 3) for p in page["reloaded"]["panes"]]
    assert panes_of(page["tab2Again"]) == {1: {"rsi", "macd"}}


def test_the_workspace_keeps_them(page):
    w = page["workspace"]
    assert len(w) == 2 and any(pane for _, pane in w[0]) and dict(w[1])["macd"]["g"]
    assert page["wiped"] == 0
    f = page["fromWorkspace"]
    assert panes_of(f) == panes_of(page["reloaded"]) and f["recs"] == page["reloaded"]["recs"]


def test_a_layouts_charts_keep_their_own(page):
    """In a two-chart layout the first chart is the single chart's, the second starts as its copy; maximizing a pane on
    the second leaves the first as it was, and a reload keeps both."""
    a, b = page["cellA"], page["cellB"]
    assert panes_of(a) == panes_of(page["reloaded"]) and panes_of(b) == panes_of(a)
    assert page["cellBMax"]["recs"]["macd"].get("max") is True
    assert page["cellAAfter"]["recs"] == a["recs"] and "max" not in (page["cellAAfter"]["recs"]["macd"] or {})
    assert page["cellBReload"]["recs"]["macd"].get("max") is True and page["cellAReload"]["recs"] == a["recs"]


def test_removing_from_a_shared_pane_leaves_the_others_and_the_last_one_takes_the_pane(page):
    r = page["removedRsi"]
    assert "rsi" not in r["inds"] and r["inds"]["stoch"]["scales"] == [""] and len(r["panes"]) == page["panesBefore"]
    s = page["removedStoch"]
    assert "stoch" not in s["inds"] and len(s["panes"]) == page["panesBefore"] - 1
