"""The Headlines view, its settings and the marks on the chart in the page itself: Chrome through Playwright
(headlines_page.js) on a sim server that reads nothing online, its database holding headlines_seed.py's headlines. On a
PC, and by touch on a phone and an iPad. HEADLINES_SHOTS=<folder> keeps screenshots."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

import headlines_seed as seed
from test_plus_price import _playwright, _sim_server

HERE = Path(__file__).parent


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    data = tmp_path_factory.mktemp("headlines") / "data"
    seed.prepare(data / "chart.db")   # before the server starts: it reads its settings (the feed added by hand) once
    with _sim_server(data, {"CHART_SIM_WARMUP_MIN": "300"}) as port:
        env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(HERE), str(HERE.parent)]), "PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run(["node", str(HERE / "headlines_page.js"), str(port), str(data / "chart.db"), sys.executable, os.environ.get("HEADLINES_SHOTS", "")],
                           capture_output=True, text=True, timeout=900, check=False, env=env)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    if out.get("error"):
        print(json.dumps(out, indent=1))
    assert not out.get("error"), out.get("error")
    return out


def test_no_errors_on_the_console_in_the_whole_walk(walk):
    assert walk["errors"] == []


def test_the_switch_shows_one_side_is_remembered_and_the_news_pill_opens_the_calendar(walk):
    assert walk["first"] == {"cal": True, "view": 0, "title": "Economic calendar and headlines"}
    assert walk["heads"]["cal"] == 0 and walk["kept"] == len(walk["list"]) > 10
    assert walk["pill"] == {"cal": True, "view": 0}


def test_the_list_is_about_the_chart_newest_first_with_the_words_marked(walk):
    got, h = walk["list"], walk["heads"]
    assert got[0] == "Trump delays tariffs on Canada until March" and "Google appeals ruling on its ad business" in got
    for t in ("Acme (NASDAQ:ACME) price target raised to $41 at Example Securities", "10 stocks with unusual options activity this afternoon",
              "Short-Term Energy Outlook released", "Example Wire: ports reopen after a two-day stoppage on the Gulf Coast"):
        assert t not in got   # not about ES
    assert h["chip"] == "ES" and h["bars"] == 0 and h["days"] >= 2   # the first time ever: nothing is "new"
    assert {"tariffs", "Fed's", "CPI"} <= set(h["marked"]) and "day" in h["cells"]
    assert "Alpaca (Benzinga)" in h["first"] and "SPYEWCUSO+1" in h["first"] and h["opens"] == "Opens benzinga.com"


def test_what_came_in_since_the_list_was_left_has_the_gold_bar(walk):
    assert walk["gold"] == ["Fed calls a surprise meeting on tariffs"]


def test_the_filters_the_search_and_another_symbol_change_the_list(walk):
    marked = ("Fed", "FOMC", "CPI", "tariff", "OPEC", "payrolls")
    assert walk["words"] and all(any(w in t for w in marked) for t in walk["words"])
    assert "Consumer Price Index for All Urban Consumers" in walk["official"] and "Nvidia unveils a new chip for smaller data centers, shipping by summer" not in walk["official"]
    assert walk["search"] == ["Nvidia unveils a new chip for smaller data centers, shipping by summer"]
    assert walk["nothing"] == [] and walk["empty"] == "No headlines about ES for zebra in the last 7 days. Nothing is read online here (CHART_SYMBOLS_ONLINE=0). Show all"
    assert len(walk["showAll"]) > len(walk["list"]) and walk["allChip"] == {"on": 0, "q": ""}
    assert walk["nqChip"] == "NQ" and walk["nq"] != walk["list"] and "Nvidia unveils a new chip for smaller data centers, shipping by summer" in walk["nq"]


def test_a_list_read_further_down_does_not_move_and_a_title_is_only_ever_text(walk):
    s, top = walk["scrolled"], walk["top"]
    assert s["pill"] == "2 new ↑" and s["now"] == s["before"] and s["now"]["top"] == 160
    assert top["top"] == 0 and top["pill"] and top["first"] == "FOMC minutes are out"
    assert top["hostile"] == '<img src=x onerror="window.owned=1"> tariff <b>bold</b>' and top["imgs"] == 0 and top["owned"] is None


def test_the_settings_show_what_the_biggest_companies_add_and_the_tick_changes_the_list(walk):
    d = walk["dlg"]
    n = [int(x) for x in d["counts"].replace(",", "").split() if x.isdigit()][1:]   # Last 24 hours: A headlines without them, B with them.
    assert d["counts"].startswith("Last 24 hours: ") and 0 < n[0] < n[1]
    assert d["topic"] == "ES" and d["big"] and d["words"] == ["Fed", "FOMC", "CPI", "payrolls", "tariff", "OPEC"] and d["sources"] == 10
    assert (d["alert"], d["discord"], d["from"], d["to"], d["goes"]) == (False, False, "06:00", "16:00", "")
    gone = set(walk["big"]) - set(walk["noBig"])
    assert gone == {"Nvidia unveils a new chip for smaller data centers, shipping by summer", "Apple supplier sees stronger demand into the new year",
                    "Google appeals ruling on its ad business", "OPEC+ agrees to hold output through the first quarter"}   # (tagged XOM and one other)


def test_words_alerts_and_feeds_are_changed_in_the_settings(walk):
    c, s = walk["changed"], walk["saved"]
    assert c["words"] == ["Fed", "payrolls", "tariff", "OPEC", "nvidia", "S&P 500"] == s["words"] and s["quiet_words"] == ["nvidia"]   # a comma parts two
    assert s["alert"] and not s["discord"]   # app notifications, unless Discord is ticked too
    assert c["goes"].startswith("Shown in the app only for now. No device has app notifications on")
    assert walk["refused"] == "That address is not on the public internet"
    assert walk["askOnTop"] and walk["closed"]


def test_a_refused_text_stays_in_its_box_with_the_reason_under_it(walk):
    t = walk["typed"]
    assert t["bad"] == ["\u201ca + b\u201d: use a word of 2 letters or more", "a + b", False]   # (and no message over the box)
    assert t["good"] == ["", "", False] and t["right"] == ["", "", False]
    assert t["hide"] == ["\u201cx\u201d: 2 to 40 characters", "price target, x", False] and t["kept"] == "price target, x"


def test_the_settings_say_what_reaches_no_alert_and_where_the_keys_go(walk):
    alert, tick, x = walk["cols"]
    assert abs(alert - tick) <= 2 and x - tick > 25   # the heading over the ticks, not over the button that removes a word
    assert walk["slow"] == [["eia_press", " Read every 30 min: too slow for most word alerts."]]
    assert walk["states"][:2] == ["keys: ", "off: not being read"] and not any("next try" in t or t.startswith(("ok", "wait")) for t in walk["states"])
    assert walk["toKeys"] == {"title": "Alpaca", "group": "Quotes", "seen": True}


def test_marks_are_off_until_put_on_and_their_card_opens_on_the_chart(walk):
    assert walk["marksOff"] == 0 and walk["row"] == ["econ", "heads"] and walk["legend"]
    assert len(walk["marks"]) >= 2 and {m["up"] for m in walk["marks"]} == {7}
    h, p = walk["hover"], walk["pinned"]
    assert "All items +0.3% in November" in walk["figure"]   # a release's number, not its name alone
    assert not h["pin"] and h["links"] == [] and "FOMC minutes are out" in h["text"] and h["inside"]
    assert walk["hoverStays"] and walk["hoverOff"] is None
    assert p["pin"] and p["inside"] and walk["linkUnder"] and walk["escaped"] is None
    assert all(a[1].startswith("https://www.benzinga.com/") and a[2] == "_blank" and a[3] == "noopener noreferrer" for a in p["links"]) and p["links"]
    assert walk["marksChart"] >= len(walk["marks"]) and walk["marksHidden"] == 0


def test_alt_click_and_a_drawing_tool_are_not_the_marks(walk):
    assert walk["alt"] == {"made": 1, "card": None} and walk["drawing"] is None


def test_a_chart_picture_has_the_marks_and_no_headline_text(walk):
    assert walk["picture"]["n"] > 10 and walk["picture"]["marks"] >= 2 and walk["picture"]["titles"] == []


def test_a_replay_shows_what_was_out_by_its_clock_and_the_marks_stand_above_its_bar(walk):
    r, m = walk["replay"], walk["replayMarks"]
    for (when, asof), how in (((r["when"], r["asof"]), "(?:after|the end of)"), (r["step"], "the end of"), (walk["late"], "(?:after|the end of)")):
        day, bar = when.rsplit(" ", 1)   # the replay bar names the last bar by its open; the list says both times
        said = re.fullmatch(rf"Headlines out by (\w+ \d+) \d\d:\d\d CT \({how} the ({day} )?{bar} bar\)", asof)
        assert said and (said[1] == day) == (said[2] is None), (when, asof)   # (the bar's own day only when it ended past midnight)
    assert r["first"] == "Gold hits a record as Treasury yields fall" and not r["day"]   # (its day is not over)
    assert m["now"] and all(k["py"] + 6 <= m["bar"]["top"] for k in m["now"])
    assert walk["replayCard"]["pin"] and "tariff" not in walk["replayCard"]["text"]


def test_a_phone_has_no_sideways_scroll_and_targets_for_a_finger(walk):
    p, d = walk["phone"], walk["phoneDlg"]
    assert p["overTags"]["wrong"] == [] and p["overTags"]["all"] > 10
    assert p["wide"] == [390, 0] and p["small"] == [] and p["rows"] >= 44 and p["site"]
    assert d["small"] == [] and d["wide"] == [12, 12, 0] and walk["phoneTag"] == "SPY"


def test_a_tap_on_a_mark_opens_its_card_whichever_bars_of_buttons_are_shown(walk):
    t = walk["touch"]
    for name in ("plain", "draw", "both", "replay"):
        assert t[name]["n"] >= 1 and t[name]["over"], (name, t[name])
        assert t[name]["card"] and t[name]["card"]["pin"] and t[name]["card"]["inside"], (name, t[name])
        assert t[name]["closed"], name
    assert t["plain"]["up"] == 7 < t["draw"]["up"] < t["both"]["up"] and t["replay"]["up"] > 7
    assert t["wide"] == 390
    i = walk["ipad"]
    assert i["card"]["pin"] and i["card"]["inside"] and i["small"] == [] and i["wide"] == 1024


def test_a_layout_has_the_list_around_its_charts_and_the_marks_on_them(walk):
    x = walk["layout"]
    assert x["rows"] > 10 and not x["view"] and x["marks"] >= 1 and x["around"] == 0
    assert x["small"]["wide"] < 760 and {k: x["small"][k] for k in ("tools", "up", "card")} == {"tools": True, "up": [7], "card": True}


def test_what_is_said_when_there_is_nothing_to_show(walk):
    s = walk["says"]
    assert s["reading"] == "Reading the first headlines…" and s["failing"] == "No source has answered yet. See why"
    assert s["off"] == "No headlines about ES in the last 7 days. No source is being read. Choose the sources · Show all"
    assert s["nothing"] == "No headlines about ES in the last 7 days. Show all"
    assert s["missing"] == "Headlines are not loaded: see the server log."
    assert walk["noWords"] == {"dim": True, "on": False, "off": True, "said": "No headline words for ES: headlines about any symbol are shown.", "link": False,
                               "kept": "1"}   # pressed: the other charts' filter stays
    k = walk["keys"]
    assert k["text"] == "Most headlines come from Alpaca, free: add its keys" and k["gone"] == "1" and k["to"] == "Alpaca"
    assert k["foot"].startswith("Read ") and k["foot"].endswith(" CT · 1 source not answering")


def test_reading_off_and_a_server_that_does_not_answer_are_said(walk):
    text, amber = walk["off"]
    assert text.startswith("Reading is off · last read ") and text.endswith(" CT") and amber   # and no source "not answering"
    a, says = walk["away"], "The server does not answer: trying again"
    assert a["list"] == says and a["foot"][0].startswith(says) and a["foot"][1]
    assert a["dlg"] == f"{says}. Try now" and a["open"] and "answer" not in a["back"]


def test_more_than_a_page_at_once_leaves_no_gap_in_the_list(walk):
    m = walk["many"]
    assert m["older"] == [True, True]
    assert re.fullmatch(r"\d{3}\+ new ↑", m["pill"][0]) and m["pill"][1] and m["page"] < 380   # (scrolled down: nothing moved until it was pressed)
    assert m["gap"] == [True, True] and m["late"] and m["mixed"] and m["hide"] and m["replay"] == [True, True]


def test_a_mark_of_many_shows_them_all_and_a_new_one_is_asked_for_alone(walk):
    m, n = walk["many"], int(walk["many"]["hover"].split()[0])
    assert m["hover"] == f"{n} more: click the mark to see all" and m["pinned"]["rows"] == n + 8
    assert m["pinned"]["scrolls"] and m["pinned"]["height"] <= 480
    assert m["asked"] == 1 and m["answer"] <= 3 and m["scroll"] == 200


def test_the_page_file_failing_leaves_the_chart_and_the_calendar_as_they_were(walk):
    assert walk["broken"] == {"heads": "undefined", "bars": True, "cal": True, "live": True}
