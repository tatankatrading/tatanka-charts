"""ES levels on SPX in the page itself: Chrome through Playwright (index_levels_page.js) on a sim server, the SPX chart's
1-minute bars and the study's answers being index_levels.py's on the invented minutes of test_index_levels.py (at 08:20
Tuesday, then 08:31:30). Put on from the Studies menu; the provisional lines, then 08:31's with no reload; hovering a
line; the data window; the saved picture; the Indicators dialog and a reload; an alert from its legend row; replay off; a
layout's other chart."""
import json
import subprocess
from pathlib import Path

import pytest
from test_index_levels import LEVELS, ROOT, Ext, all_spx, ask, ct, market
from test_plus_price import _playwright, _sim_server

from chartsrv import sessions

DAY = "2026-11-24"


def ext_answer(bars):
    """/api/ext/bars' answer for SPX's 1-minute chart, as Yahoo's gives it."""
    return {"symbol": "SPX", "spec": "1m", "source": "yahoo", "name": "S&P 500", "type": "index", "decimals": 2, "tick": 0.01,
            "specs": ["1m", "5m", "15m", "30m", "1h", "1D", "1W", "1M"], "feed": "", "custom": True,
            "exchange": {"tz": "America/New_York", "rth": ["09:30", "16:00"], "day": "00:00"},
            "bars": [{"t": t, "o": c, "h": c + 0.5, "l": c - 0.5, "c": c, "v": 0, "seq": i + 1} for i, (t, c) in enumerate(bars)]}


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("ixpage")
    sessions.set_calendar(json.loads((ROOT / "config/holidays.json").read_text()))
    spx = [x for x in all_spx() if ct("2026-11-20T08:30") <= x[0]]
    a_bars = [x for x in spx if x[0] < ct(f"{DAY}T08:20")]
    b_bars = [x for x in spx if x[0] <= ct(f"{DAY}T08:31")]
    m = market(tmp / "m", LEVELS, Ext(a_bars, []))
    a = ask(m, ct(f"{DAY}T08:20"), days=3)
    a["poll_ms"] = 5000   # asked again soon, as about the open
    m.ext = Ext(b_bars, [])
    b = ask(m, ct(f"{DAY}T08:31") + 30_000, days=3)
    sessions.set_calendar({"days": []})
    data = tmp / "data.json"
    data.write_text(json.dumps({"bars": [ext_answer(a_bars), ext_answer(b_bars)], "ans": [a, b]}))
    with _sim_server(tmp / "data") as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("index_levels_page.js")), str(port), str(data)],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out, a, b


def test_put_on_from_the_studies_menu_it_draws_the_provisional_lines_then_0831s_with_no_reload(walk):
    """On the SPX chart the Studies row is there to tick; at 08:20 Tuesday's lines are provisional (dashed) right of the
    last bar, each the ES level minus the provisional basis; the next ask (5 s on) has 08:31's basis and the lines
    move to it on the same page."""
    out, a, b = walk
    assert out["row"]["name"].startswith("ES levels on SPX") and not out["row"]["disabled"]
    assert out["asked"] and out["asked"][0].startswith("/api/index_levels/ES?days=")
    before = out["before"]
    assert before["on"] and before["latest"] == DAY and before["days"][-1] == {"date": DAY, "shown": True, "ahead": True, "prov": True, "kind": "provisional"}
    assert [d["date"] for d in before["days"] if d["shown"]] == ["2026-11-20", "2026-11-23", DAY]
    assert "provisional basis" in before["legend"] and "until 08:31" in before["legend"] and before["room"] > 0
    assert out["drawn"] == {"prov": True, "ahead": True, "lines": a["days"][-1]["lines"]}
    assert out["noReload"] and out["after"]["days"][-1]["kind"] == "open" and not out["after"]["days"][-1]["prov"]
    assert out["afterLines"] == b["days"][-1]["lines"] and out["afterLines"][0] == ["P", 6070.0, 6052.25]
    assert "basis 17.75 (08:31 CT, your ES feed and Yahoo)" in out["after"]["legend"]


def test_hovering_a_line_shows_its_spx_value_and_es_level_and_the_data_window_lists_them(walk):
    out, a, _ = walk
    mon = next(d for d in a["days"] if d["date"] == "2026-11-23")
    p = mon["lines"][0]
    assert "Mon, Nov 23: basis 19.25 (08:31 CT, your ES feed and Yahoo)" in out["hover"]["legend"]
    assert f"P {p[2]:.2f} (ES {p[1]:.2f})" in out["hover"]["legend"]
    cells = {c[0]: c[1] for c in out["dwin"]}
    assert cells["Basis"] == "19.25" and cells["P"] == f"{p[2]:.2f} · ES {p[1]:.2f}" and len(out["dwin"]) == 12


def test_the_saved_picture_holds_the_lines_and_leaves_the_legend_row_out(walk):
    """The lines are in the saved picture (none with the study hidden); its legend row (its name and basis) is not: a
    picture leaves the price pane's study names out, while the screen keeps the row."""
    out, _, _ = walk
    assert out["picture"]["pivotPx"] > 200 and out["pictureHidden"]["pivotPx"] < out["picture"]["pivotPx"] / 10
    assert not any(t.startswith("ES levels on SPX") for t in out["picture"]["texts"])
    assert not any("basis" in t for t in out["picture"]["texts"])
    assert out["hover"]["legend"].startswith("ES levels on SPX")
    assert "off" in out["hiddenLegend"]


def test_the_dialog_saves_the_charts_settings_and_a_reload_keeps_them(walk):
    """Inputs, Style, Labels; provisional lines off and labels with the ES level are this chart's (saved as what differs
    from the defaults); 08:20's answer then draws no provisional day; a reload keeps them. Replay is off on an SPX
    chart (it runs on this app's own trades)."""
    out, _, _ = walk
    assert out["dialog"]["title"] == "ES levels on SPX" and out["dialog"]["groups"] == ["Inputs", "Style", "Labels"]
    assert out["provOff"]["saved"] == {"prov": False, "labels": "es"}
    assert not out["provOff"]["days"][-1]["shown"] and out["provOff"]["latest"] == "2026-11-23"
    assert out["reloaded"]["saved"] == {"prov": False, "labels": "es"} and out["reloaded"]["set"]["labels"] == "es" and out["reloaded"]["on"]
    assert out["replayOff"]


def test_each_chart_of_a_layout_keeps_its_own(walk):
    out, _, _ = walk
    a, b = out["layout"]["a"], out["layout"]["b"]
    assert a["on"] and b["on"] and a["saved"] == {"pair": "ES"} and b["saved"] == {"prov": False, "labels": "es"}
    assert a["latest"] == "2026-11-24" and b["latest"] == "2026-11-23"


def test_an_alert_from_its_legend_row_watches_the_lines_as_the_copy_draws_them(walk):
    """Add alert… in its legend row's menu: the dialog on ES levels on SPX (Price the only other condition on an index),
    with Touch within in ES's quarter-point ticks, Re-arm after, and the provisional lines' box as the chart's copy has
    it (off here); saved, the server keeps it on SPX's quotes for ES's levels, from 08:31 CT, and the Alerts tab says
    so."""
    out, _, _ = walk
    assert "Add alert…" in out["menu"]
    d = out["alertDlg"]
    assert d["src"] == "lvidx" and d["text"] == "ES levels on SPX" and sorted(d["offered"]) == ["lvidx", "price"]
    assert d["ix"] and d["prov"] is False and d["tol"] and d["unit"] == "ES ticks (0.25 points each)" and d["rearm"]
    assert d["hint"] == "Fires on each touch, again after price has moved 8 ticks away."
    (sym, params, (what, details)), = out["alertSaved"]
    assert sym == "SPX" and params == {"free": True, "future": "ES", "tolerance_ticks": 2, "rearm_ticks": 8, "prov": False}
    assert what == "SPX touches ES levels on SPX from 08:31 CT ±2t" and details.startswith("Every time · re-arms 8 ticks away")
