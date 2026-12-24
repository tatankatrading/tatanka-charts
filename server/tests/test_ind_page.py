"""The standard indicators in the page itself: Chrome through Playwright (ind_page.js) on a sim server with a day of
ES's 1-minute bars (test_plus_price.py's), at 1400 x 900. IND_PAGE_SHOTS: where the screenshots go (default: the
test's temp dir)."""
import json
import os
import subprocess
from pathlib import Path

import pytest

from test_plus_price import _playwright, _sim_server


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    """One walk of the page (ind_page.js) for the tests below: what each step saw."""
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("ind")
    shots = Path(os.environ.get("IND_PAGE_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    with _sim_server(tmp / "data") as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("ind_page.js")), str(port), str(shots)],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out


def test_a_pane_indicator_has_its_eye_settings_and_more_on_the_chart(page):
    """RSI, MACD and the other pane indicators could only be changed from Studies and never hidden: their name was
    painted on the pane, with nothing to press. Now each pane has a header at its top left (its name and values),
    with an eye, settings and more (Settings, Hide, Add alert, its pane's moves, Remove) shown on hover, on focus or a tap; the eye
    hides it and stays to show it again; each is reached with Tab and pressed with Enter; Remove takes it off."""
    rsi, macd = page["heads"]
    for h in (rsi, macd):
        assert abs(h["top"] - h["paneTop"]) <= 4 and 0 <= h["left"] - h["paneLeft"] <= 60   # the pane's top left
        assert not any(b["shown"] for b in h["buttons"])   # until the pointer or the focus is there
    assert rsi["text"].startswith("RSI 14 3") and macd["text"].startswith("MACD 12 26 9")
    assert [b["name"] for b in rsi["buttons"]] == ["Hide RSI 14 3", "RSI 14 3 settings", "More for RSI 14 3"]
    assert all(b["shown"] for b in page["hover"]["buttons"])
    assert page["hidden"]["off"] and page["hiddenSaved"] and not any(page["hidden"]["visible"])
    assert page["hiddenAway"]["buttons"][0] == {"name": "Show RSI 14 3", "shown": True}
    assert not page["shownByKey"]["off"] and all(page["shownByKey"]["visible"])
    assert page["focusAfterEnter"] == "Hide RSI 14 3"
    assert (page["tab1"], page["tab2"]) == ("RSI 14 3 settings", "More for RSI 14 3")
    assert all(b["shown"] for b in page["focusShows"])
    assert page["menu"] == ["Settings…", "Hide", "Add alert…", "Move pane upShift+↑", "Move pane downShift+↓", "Maximize pane", "Collapse pane",
                            "Move to pane below (MACD 12 26 9)", "Move to price pane, own scale", "Move to price pane, price scale",
                            "Remove from the chart"]   # the pane's moves (test_pane_page.py, test_pane_above_page.py)
    assert page["rightMenu"] == [*page["menu"][:7], "Move to pane above (RSI 14 3)", *page["menu"][8:]]   # MACD's, under RSI's
    assert page["afterRemove"]["types"] == ["rsi"] and [h["id"] for h in page["afterRemove"]["heads"]] == [rsi["id"]]
    assert abs(page["moved"]["top"] - page["moved"]["paneTop"]) <= 4 and page["moved"]["paneTop"] != rsi["paneTop"]


def test_settings_from_a_pane_header_open_that_copy_in_the_indicators_dialog(page):
    s = page["settings"]
    assert s["dialog"] and s["title"] == "RSI 14 3" and not s["studies"]


# ---- the Indicators dialog on the standard indicators ---------------------------------------------------------------

def test_the_dialog_lists_each_copy_with_tradingviews_groups(page):
    """Every standard indicator on the chart is an entry of the Indicators dialog after the Tatanka ones, opened from
    its legend row's ⚙ (or its pane's header): its inputs, its style, its levels and fills where it has them, and the
    price scale; Reset goes back to this app's defaults, not NinjaTrader's."""
    d = page["emaDlg"]
    assert d["open"] and d["title"] == "EMA 21" and d["reset"] == "Reset to defaults"
    assert d["list"] == ["EMA 21", "RSI 14 3", "Ichimoku 9 26 52 26", "Bollinger 14 2", "MACD 12 26 9"]
    assert d["groups"] == ["Inputs", "Style", "Price scale"]
    assert page["rsiGroups"] == ["Inputs", "Style", "Levels", "Fills", "Price scale"]


def test_a_plots_style_reaches_the_drawn_line_and_is_kept(page):
    """An overlay (EMA): its color, width and line style set in the dialog are the line's, its last value leaves the
    price scale, the legend writes it in its color, and the copy keeps only what differs from its defaults."""
    assert page["emaChanged"] == "2 changed from the defaults"   # (marked as each is set: its style, the label)
    assert page["ema"] == [{"color": "#ff0000", "width": 3, "style": 2, "visible": True, "tag": False, "lines": []}]
    assert page["emaLegend"] == "rgb(255, 0, 0)"
    saved = page["emaSaved"]
    assert saved["plots"] == [{"color": "#ff0000", "width": 3, "dash": "dashed"}] and saved["scale"] == {"label": False}
    assert saved["color"] == "#ffb74d" and saved["len"] == 21


def test_an_oscillators_levels_fill_and_precision(page):
    """RSI: its Avg hidden (series and value), level 70 moved to 75, 50 hidden, a level added at 10, its background
    red at 20% and one decimal. The levels are price lines at those prices, dashed and dim as TradingView's; the fill
    is drawn between the highest and the lowest level shown (75 and 10) and nowhere else, by the screen's pixels."""
    rsi, avg = page["rsi"]
    assert avg["visible"] is False and rsi["visible"] is True
    assert [(x["price"], x["color"], x["lineStyle"], x["lineWidth"]) for x in rsi["lines"]] == [(75, "#787b86", 2, 1), (30, "#787b86", 2, 1), (10, "#787b86", 2, 1)]
    assert page["rsiHead"].startswith("RSI 14 3") and len(page["rsiHead"].split("3", 1)[1]) == 4   # one value, one decimal: 91.8
    inside, above, below = (page["rsiFill"][k] for k in ("inside", "above", "below"))
    assert inside[0] > inside[1] + 30 and inside[0] > inside[2] + 30   # red over the pane
    assert above == below and abs(above[0] - above[1]) < 6   # the pane's own gray above 75 and under 10
    assert page["rsiSaved"]["fills"] == [{"color": "#ff0000", "opacity": 20}] and page["rsiSaved"]["plots"] == [{}, {"show": False}]


def test_a_multi_plot_indicator_styles_each_line_and_its_cloud(page):
    """Ichimoku: its Base white, its lagging span hidden, its cloud blue where Span A is above; the other lines keep
    theirs."""
    conv, base, span_a, span_b, lag = page["ichi"]
    assert (conv["color"], base["color"], span_a["color"], span_b["color"]) == ("#2962ff", "#ffffff", "#43a047", "#ef5350")
    assert lag["visible"] is False and all(x["visible"] for x in (conv, base, span_a, span_b))
    assert page["ichiCloud"] == "rgba(0, 0, 255, 0.18)"


def test_band_fill_and_macd_four_colors_and_zero_line(page):
    """Bollinger's background between its upper and lower band (TradingView's fill, in its color); MACD's zero line,
    and its histogram in TradingView's four colors once picked: above or below zero, rising or falling from the bar
    before."""
    assert page["boll"]["prim"] and page["boll"]["fills"] == [{"kind": "plots", "a": 0, "b": 2, "color": "#ffb74d14"}]
    assert page["macdZero"][0] == [[0, "#787b867f"]]
    want = {(True, True): "#26a69a", (True, False): "#b2dfdb", (False, True): "#ffcdd2", (False, False): "#ff5252"}
    assert len(page["macd"]) == 40
    for color, v, prev in page["macd"]:
        assert color[:7] == want[(v >= 0, prev < v)], (color, v, prev)


def test_presets_and_reset(page):
    """RSI's settings saved as a preset (on the server: every device) and loaded into another RSI, which takes them
    (its own color kept); Reset to defaults puts back TradingView's levels and the copy's color. TradingView's own RSI
    settings come first."""
    assert page["presets"] == ["Presets ▾", "Load: TradingView's RSI", "Load: ES levels", "Save as preset…", "Delete: ES levels"]
    assert page["rsi2"]["levels"] == [[75, True], [50, False], [30, True], [10, True]]
    r = page["rsi2Reset"]
    assert r["levels"] == [70, 50, 30] and set(r["c"]) == {"type", "color", "len", "smooth", "id", "v"}


def test_apply_to_all_charts(page):
    """Apply to all charts on the first RSI: the first RSI of another tab takes its settings (its inputs and colors
    too) and keeps its eye; that tab's EMA is left as it is."""
    assert "The first RSI on every tab of every chart" in page["allAsk"]
    ema, rsi = page["otherTab"]
    assert ema == {"type": "ema", "len": 50, "color": None}
    here = {k: v for k, v in page["here"].items() if k != "id"}
    assert rsi == here


def test_an_alert_from_a_pane_starts_from_that_copy_and_says_what_it_watches(page):
    """Add alert… in RSI's pane menu: the dialog on RSI with that copy's period (14 here, set in its settings above
    from the preset's RSI), and on a 2000-tick chart it says under the indicator that it watches 5-minute bars."""
    a = page["alert"]
    assert a["src"] == "i:rsi" and a["len"] == "14" and a["spec"] == "5m" and a["under"] == "al-i-row"
    assert a["note"] == ("This chart has 2000-tick bars. Indicator alerts run on time bars of whole minutes or hours up to a day, days, "
                         "1 week and 1 month, so this one watches 5-minute bars, not the chart's.")
