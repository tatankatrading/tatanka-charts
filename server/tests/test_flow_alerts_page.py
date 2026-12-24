"""Order flow alerts in the page itself: Chrome through Playwright (flow_alerts_page.js) on a sim server holding ES trades of
the session before this one (test_footprint_page.py's six 5-minute bars: a buy stack at 09:00, a sell stack at 09:20, its
zone still open), at 1400 x 800 and at a phone's 390 x 844 by touch, each on a server of its own. From the Footprint panel's
Add alert… to a tag on the chart, read back from the screen's pixels, and the page with flowalerts.js blocked.
FLOW_ALERTS_SHOTS: where the page's screenshots go (default: the test's temp dir). The rules: test_flow_rules.py; the forms
and the words: test_flow_alerts_web.py."""
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from chartsrv import sessions
from chartsrv.bars import make_series, parse_spec
from chartsrv.models import Tick
from chartsrv.replay import trading_session
from chartsrv.store import Store
from test_footprint_page import BARS, tinted
from test_plus_price import _playwright, _sim_server

P0 = round(6900 / 0.25) + 38   # the sim's price stays round 6900: 48 ticks and more under the 09:20 bar's sell zone


def morning() -> tuple[list[Tick], list, list[int]]:
    """The six bars' trades in the session before this one, their minutes, and the six open times."""
    day = sessions.previous_session_start(trading_session(int(time.time() * 1000)))
    date = sessions.to_ct(sessions.next_session_start(day) - 8 * 3_600_000).date()   # the day it trades
    at = [int(sessions.to_ct(day).replace(year=date.year, month=date.month, day=date.day, hour=int(hm[:2]), minute=int(hm[3:])).timestamp() * 1000) for hm in BARS]
    ticks = [Tick("ES", t0 + 2000 * j, (P0 + k) * 0.25, size, side) for t0, trades in zip(at, BARS.values(), strict=True) for j, (k, side, size) in enumerate(trades)]
    s = make_series(parse_spec("1m"), 0.25, 2)
    for tk in ticks:
        s.on_tick(tk)
    return ticks, list(s.bars), at


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("flow")
    shots = Path(os.environ.get("FLOW_ALERTS_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    out = {}
    for name in ("desktop", "phone"):
        ticks, bars, at = morning()
        with _sim_server(tmp / name) as port:
            st = Store(tmp / name / "chart.db")
            st.write(ticks, [])
            st.insert_bars_if_missing("ES", bars)
            st.close()
            r = subprocess.run(["node", str(Path(__file__).with_name("flow_alerts_page.js")), str(port), str(shots), json.dumps({"t": at, "p0": P0}), name],
                               capture_output=True, text=True, timeout=400, check=False)
        assert r.returncode == 0, r.stderr
        o = json.loads(r.stdout.strip().split("\n")[-1])
        if "skip" in o:
            pytest.skip(o["skip"])
        assert not o.get("error"), f"{o['error']}\nso far: {json.dumps(o)}"
        out[name] = o
    return out


DEVICES = pytest.mark.parametrize("dev", ["desktop", "phone"])
rgb = lambda h: [int(h[i:i + 2], 16) for i in (1, 3, 5)]   # noqa: E731
like = lambda a, b, n=40: max(abs(x - y) for x, y in zip(a, b, strict=True)) <= n   # noqa: E731
UP, DOWN = rgb("#00b4ff"), rgb("#ff5252")


@DEVICES
def test_no_error_on_the_page(walk, dev):
    assert walk[dev]["errors"] == []


@DEVICES
def test_from_the_footprint_panel_with_the_charts_own_rules(walk, dev):
    s = walk[dev]["stack"]
    assert s["src"] == "f:stack" and s["menu"] is True and s["group"] == "Order flow" and s["trig"] == "Every time"
    assert (s["spec"], s["rows"], s["ratio"], s["diff"], s["stack"]) == ("5m", "1", "250", "10", "3")
    assert s["own"] == "As this chart's footprint." and s["use"]


@DEVICES
def test_every_form_fits(walk, dev):
    """Each condition's form as it starts and with every row it can show: nothing past the sheet, nothing scrolls sideways."""
    for t, both in walk[dev]["fits"].items():
        for f in both:
            assert f["bad"] == [] and f["scroll"] <= 0 and f["page"] <= 0 and f["sheet"], (t, f)
    assert set(walk[dev]["numbers"]) == {"#al-fmin", "#al-fn", "#al-fvol", "#al-fval"}
    for t, (room, *words) in walk[dev]["numbers"].items():   # 13200, and the word an empty box shows, beside its arrows
        assert max(words) <= room, (t, room, words)


@DEVICES
def test_try_it_marks_the_bars_the_footprint_marks(walk, dev):
    """Two bars: the buy stack's under 09:00's bar in the up color, the sell stack's over 09:20's in the down color, outlined on
    the chart's background (an edge is 1.5 px, blended with it)."""
    o = walk[dev]
    assert ": 2 bars, " in o["tried"]["line"] and "With this trigger: 2 alerts." in o["tried"]["line"], o["tried"]["line"]
    assert o["tried"]["pill"] == {"text": "ES stacked imbalances: 2 would have fired", "hidden": False}
    marks = sorted(o["tried"]["marks"], key=lambda m: m["bar"])
    assert [(m["letter"], m["side"], m["bar"]) for m in marks] == [("S", 1, 0), ("S", -1, 4)]
    bg = rgb(o["bg"])
    assert like(marks[0]["edge"], UP, 60) and like(marks[1]["edge"], DOWN, 60) and all(like(m["inside"], bg, 25) for m in marks), marks
    f = o["tried"]["fits"]
    assert f["bad"] == [] and f["page"] <= 0


@DEVICES
def test_the_pill_lies_on_no_control(walk, dev):
    """Alone, with the drawing row, and with its editor and the replay bar too: inside the window, over none of them and
    over the footprint's bar statistics; ✕ takes the marks off, 40 px wide for a finger."""
    p = walk[dev]["pill"]
    assert all(x["over"] == [] and x["inside"] and x["stats"] >= 5 for x in p), p
    assert "#replay-bar" in p[2]["on"] and "#draw-bar" in p[1]["on"]
    assert p[0]["h"] == 28 and p[0]["x"] >= 40
    assert walk[dev]["pillOff"] == {"hidden": True, "marks": 0}


@DEVICES
def test_made_listed_and_saved_unchanged_it_is_the_same_alert(walk, dev):
    o = walk[dev]
    assert o["list"]["cond"] == "ES back in a stacked zone (3 rows, 250%) on 5m" and o["list"]["details"] == "Every time · re-arms 8 ticks away · open-ended"
    assert o["list"]["now"].startswith("1 zone open: sell ") and "09:20" in o["list"]["now"] and o["list"]["wide"] <= 0 and o["list"]["sw"] is True
    assert o["edit"] == {"src": "f:zone", "title": "Edit alert on ES"} and o["saved"] == [o["list"]["id"]]


@DEVICES
def test_the_zone_it_watches_is_a_band_to_the_right_edge(walk, dev):
    z = walk[dev]["zone"]
    assert z["n"] == 1 and z["z"]["side"] == -1 and z["z"]["lo"] == (P0 + 10) * .25 and z["z"]["hi"] == (P0 + 12) * .25
    assert tinted(z["in"], 0) and not tinted(z["out"], 0), z


@DEVICES
def test_an_alert_that_comes_in_is_a_tag_with_its_words(walk, dev):
    """Two alerts of one moment: both marked, filled: the delta under the bar that closed, the big sell over its bar, with an arrow
    at its price.
    A hover (a tap on a phone) says the alert's words; the switch hides them and shows them again."""
    o = walk[dev]
    tags = {m["letter"]: m for m in o["tags"]}
    assert set(tags) == {"Δ", "B"} and tags["Δ"]["bar"] == tags["B"]["bar"] == 1
    assert like(tags["Δ"]["inside"], UP) and like(tags["B"]["inside"], DOWN) and tags["Δ"]["y"] > tags["B"]["y"], tags
    assert o["arrow"] == [1, -1, True]
    said = o["words"]["toast" if dev == "phone" else "tip"]
    assert "ES 5m bar 09:00: delta +118 (91% of 130)" in said, o["words"]
    if dev == "desktop":
        assert o["tip"] == [True, True, True]
    assert o["hidden"] == 0 and o["shown"] == 2


@DEVICES
def test_a_real_one_fires_is_marked_and_kept(walk, dev):
    """A big trade alert on the sim's own trades: the server fires it, the open page marks it, a reload finds it again.
    Deleted, it takes its tags along; its message stays in the log."""
    o = walk[dev]
    assert o["live"]["ev"].startswith("ES big ") and o["live"]["hit"]["type"] == "big" and o["live"]["hit"]["text"] in o["live"]["ev"]
    assert o["kept"] is True and o["gone"][0] > 0 and o["gone"][1:] == [0, True], o["gone"]


@DEVICES
def test_an_index_offers_none(walk, dev):
    assert walk[dev]["index"] == [7, True, True]


@DEVICES
def test_the_page_works_without_the_file(walk, dev):
    """flowalerts.js blocked: the bars come, the socket is open, the dialog opens and offers no order flow condition."""
    b = walk[dev]["blocked"]
    assert b["bars"] > 50 and b["live"] == 1 and b["offered"] is False and b["on"] is False and b["adds"] == 0
