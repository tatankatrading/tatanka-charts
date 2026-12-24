"""The Opening range and session levels study in the page itself: Chrome through Playwright (orng_page.js) on a sim
server with ES's 1-minute bars of a week. Turned on from the Studies menu with a 15 and a 30 minute RTH window and 1x
extensions; in replay at 11:00 CT it draws what the server works out from the stored minutes (orng.py) and the data
window lists the lines; Days shown in the Indicators dialog; a live minute with a new high moves the session's high; a
reload keeps the settings; a new tab and a layout's other chart keep their own; an alert from its legend row is saved
with the chart's line."""
import json
import subprocess
import time
from pathlib import Path

import pytest

from chartsrv import orng, sessions
from chartsrv.models import Bar
from chartsrv.store import Store, iter_bars_1m
from test_orng import ROOT, ct, minutes
from test_plus_price import _playwright, _sim_server

AT = "2026-11-17T11:00"
WINS = [{"start": "rth", "min": 15}, {"start": "rth", "min": 30}]


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    sessions.set_calendar(json.loads((ROOT / "config/holidays.json").read_text()))
    tmp = tmp_path_factory.mktemp("orng")
    with _sim_server(tmp / "data") as port:
        st = Store(tmp / "data" / "chart.db")
        st.insert_bars_if_missing("ES", [Bar(t=t, o=o, h=h, l=lo, c=c, v=50) for t, o, h, lo, c in minutes("ES", "2026-11-10T17:00", "2026-11-18T16:00", seed=21)])
        st.close()
        stored = [(b.t, b.o, b.h, b.l, b.c) for b in iter_bars_1m(tmp / "data" / "chart.db", "ES", ct("2026-11-10T17:00"), ct("2026-11-18T16:00"))]
        r = subprocess.run(["node", str(Path(__file__).with_name("orng_page.js")), str(port), AT],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    sessions.set_calendar({"days": []})
    return out, stored


def test_it_draws_what_the_server_works_out_from_the_stored_minutes(walk):
    """In replay at 11:00 CT on Tuesday Nov 17: the day's 15 and 30 minute windows, the session's high and low so far and
    the prior session's high, low and close are orng.py's from the stored minutes before the replay clock; its lines are
    labelled with them, the mid and the 1x extensions included; the data window lists them."""
    out, stored = walk
    sessions.set_calendar(json.loads((ROOT / "config/holidays.json").read_text()))
    want = orng.compute(stored, ("08:30", "15:00"), False, WINS, 1, ct(AT), "equity", cut=ct(AT))[-1]
    sessions.set_calendar({"days": []})
    (d,) = out["replay"]["orng"]["days"]
    assert d["day"] == "2026-11-17" and (d["hi"], d["lo"], d["open"]) == (want["hi"], want["lo"], want["open"]) and d["prior"] == want["prior"]
    for w, x in zip(d["wins"], want["wins"]):
        assert (w["hi"], w["lo"], w["done"], w["start"], w["end"], w["lineEnd"]) == (x["hi"], x["lo"], True, x["start"], x["end"], x["line_end"])
    lines = dict(out["replay"]["orng"]["lines"])
    w15, w30 = want["wins"]
    assert lines["OR 15 high"] == w15["hi"] and lines["OR 15 low"] == w15["lo"] and lines["OR 15 mid"] == (w15["hi"] + w15["lo"]) / 2
    assert lines["OR 30 +1x"] == w30["hi"] + (w30["hi"] - w30["lo"]) and lines["OR 30 -1x"] == w30["lo"] - (w30["hi"] - w30["lo"])
    assert lines["Prior close"] == want["prior"]["close"] and lines["High"] == want["hi"]
    names = [n for n, _ in out["dwin"]]
    assert {"OR 15 high", "OR 30 low", "OR 30 +1x", "High", "Low", "Prior high", "Prior low", "Prior close"} <= set(names)
    assert out["row"] and out["legend"].startswith("Opening range OR 15 ")


def test_the_dialog_days_shown_and_a_live_new_high(walk):
    """The Indicators dialog has its groups and windows; Days shown 2 draws two days. A live minute with a new high moves
    the session's high and its step line's last value at once."""
    out, _ = walk
    assert out["dialog"]["title"] == "Opening range and session levels" and out["dialog"]["windows"] == 2
    assert out["dialog"]["groups"] == ["Inputs", "Style", "Levels", "Price scale"]
    assert out["days2"] == ["2026-11-16", "2026-11-17"]
    live = out["live"]
    assert live["hi"] == live["up"] > live["was"]["hi"]
    sessions.set_calendar(json.loads((ROOT / "config/holidays.json").read_text()))
    if not sessions.is_open(int(time.time() * 1000), "equity"):
        pytest.skip("the market is closed now (a half day, a holiday): the simulator's next session has no bar on the chart yet")
    assert live["step"] == live["up"]


def test_settings_survive_a_reload_and_each_tab_and_chart_keeps_its_own(walk):
    """A reload keeps the windows, extensions and days. Tab 2 (a copy of tab 1) has its 30 minute window off and a
    second copy; tab 1 keeps both windows and one copy. In a two-chart layout a copy added on one chart is not on the
    other."""
    out, _ = walk
    a = out["reloaded"]["orng"]["a"]
    assert [(w["min"], w["start"], w["on"]) for w in a["wins"]] == [(15, "rth", True), (30, "rth", True)] and a["extOn"] and a["ext"] == [1] and a["days"] == 2
    assert [w["on"] for w in out["tab2"]["orng"]["a"]["wins"]] == [True, False] and out["tab2"]["orng_2"]["on"]
    assert [w["on"] for w in out["tab1"]["orng"]["a"]["wins"]] == [True, True] and "orng_2" not in out["tab1"]
    assert "Opening range and session levels 2" in out["layout"]["a"] and "Opening range and session levels 2" not in out["layout"]["b"]


def test_apply_to_all_charts_gives_the_first_copy_of_every_tab_these_settings(walk):
    """Apply to all charts on tab 1's first copy (Days shown 3): tab 2's first copy takes all of its settings (its 30
    minute window back on), its second copy keeps its own."""
    out, _ = walk
    assert out["allAsk"].startswith("The first Opening range on every tab of every chart")
    assert out["all"] == {"here": 3, "tab2": 3, "tab2wins": [True, True], "tab2second": 1}


def test_an_alert_from_its_legend_row_takes_the_charts_line(walk):
    """Add alert… on its legend row: the condition is the study, its Line list the copy's lines (each window's high,
    low, mid, extensions, then the session levels); the OR 15 high saved as the server keeps it."""
    out, _ = walk
    al = out["alert"]
    assert al["src"] == "orng" and al["shown"]
    assert al["lines"][:7] == ["OR 15 high", "OR 15 low", "OR 15 mid", "OR 15 +1x", "OR 15 -1x", "OR 30 high", "OR 30 low"]
    assert "prior close" in al["lines"] and "session high" in al["lines"]
    (params, name), = out["saved"]
    assert params["or"] == {"start": "rth", "min": 15} and params["line"] == "high" and name.startswith("ES touches OR 15 high")
