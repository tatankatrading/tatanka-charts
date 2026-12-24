"""Practice trading in the page itself, in Chrome (needs Playwright for node; skipped without): practice_page.js walks the page of
practice_server.py (the app with a scripted morning, no feed) with a mouse, then looks at it at four more sizes, three of them
by touch. PRACTICE_SHOTS=<folder> keeps a picture of every state."""
import json
import os
import subprocess
from pathlib import Path

import pytest
from practice_server import server
from test_plus_price import _playwright
from test_practice import ms

pytestmark = pytest.mark.skipif(bool(_playwright()), reason="needs Playwright for node")
SIZES = ["wide", "ipad_wide", "ipad", "phone"]
TOUCH = SIZES[1:]


def drive(folder: Path, which: str) -> dict:
    shots = os.environ.get("PRACTICE_SHOTS", "")
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
    with server(folder / "data") as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("practice_page.js")), str(port), shots, which],
                           capture_output=True, text=True, timeout=400, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out["error"]
    return out


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    return drive(tmp_path_factory.mktemp("pc"), "pc")


@pytest.fixture(scope="module")
def look(tmp_path_factory):
    return drive(tmp_path_factory.mktemp("look"), "look")


def trade(see):
    """The open trade as the page holds it."""
    return {k: see["book"][k] for k in ("qty", "avg", "stop", "target")}


def test_no_page_errors(walk):
    assert walk["errors"] == []


def test_random_day_offers_its_days_and_their_count(walk):
    a, b = walk["pc"]["days"]
    assert a.startswith("✓Days with levels (") and a.endswith(" left)") and b.startswith("Any day (") and b.endswith(" left)")


def test_the_bar_and_the_server_say_the_same(walk):
    o = walk["pc"]
    assert o["flat"]["pos"].startswith("Flat") and o["waiting"]["book"]["orders"] and o["waiting"]["book"]["qty"] == 0 and o["waiting"]["ring"]
    b, s = o["long"]["book"], o["server"]["run"]["books"]["ES"]
    assert (b["qty"], b["avg"], b["stop"], b["target"], b["open_usd"]) == (2, 6900.25, 6896.25, 6908.25, 275.0)
    assert {k: s[k] for k in ("qty", "avg", "stop", "target", "open_usd")} == {k: b[k] for k in ("qty", "avg", "stop", "target", "open_usd")}
    assert "Long 2 @ 6900.25" in o["long"]["pos"] and "+$275.00" in o["long"]["pos"]
    # in a position the bar shows that trade's own stop and target, not the next order's
    assert o["long"]["own"] == ["Stop 6896.25 −$400.00", "Target 6908.25 +$800.00"] and o["long"]["risk"] is None and o["flat"]["own"] == [None, None]
    assert o["ownMenu"] == ["Change price…", "Remove"]


def test_the_scripted_morning_by_hand(walk):
    o = walk["pc"]
    assert "Practice: Sell limit 1 @ 6908.00" in o["menuAbove"] and "Practice: Sell stop 1 @ 6893.50" in o["menuBelow"]
    assert (o["scaled"]["book"]["qty"], o["even"]["book"]["stop"]) == (1, 6900.25)
    assert [f[1:] for f in o["morning"]["fills"]] == [[2, 6900.25, ""], [-1, 6908, ""], [-1, 6900, ""], [-1, 6893.25, ""], [1, 6897.5, "stop assumed"]]
    # the spec's morning, less the commission of this server's own fills (2.04 a side, not the starting 2.87): 162.50 - 6 x 2.04
    assert o["morning"]["n"] == 2 and round(o["morning"]["net"], 2) == 150.26
    assert "$150.26" in o["morning"]["run"] and "2 trades" in o["morning"]["run"]
    assert "150.26" in o["resultsText"] and "stop assumed" in o["resultsText"] and o["closed"] == 0
    assert "Commission" in o["settingsText"] and "Slippage" in o["settingsText"]


def test_dragging_on_the_chart(walk):
    o = walk["pc"]
    a = o["dragFrom"]
    assert abs(o["dragged"]["stop"] - 6891) <= 0.25 and o["dragged"]["stop"] != a["stop"] and o["dragged"]["qty"] == a["qty"]
    assert o["escaped"]["stop"] == o["off"]["stop"] == o["dragged"]["stop"]   # Escape, or let go off the chart: nothing moves
    assert abs(o["target"]["target"] - 6911) <= 0.25
    assert o["wrong"]["book"]["target"] == o["target"]["target"] and o["wrong"]["toast"]
    assert o["scroll"] is True


def test_other_bars_are_the_same_run(walk):
    o = walk["pc"]
    for k in ("five", "rth", "back"):
        assert o[k]["id"] == o["wrong"]["id"] and trade(o[k]) == trade(o["wrong"]) and o[k]["clock"] >= o["wrong"]["clock"], k


def test_the_keys(walk):
    o = walk["pc"]
    assert o["altKeys"] == []   # Alt+S and Alt+Shift+S are other things' keys
    assert o["shiftX"]["book"]["qty"] == 0
    assert o["keyed"] == [["order", -1], ["close", None]]


def test_playing_asks_for_every_bar_and_space_buys_nothing(walk):
    p = walk["pc"]["played"]
    assert walk["pc"]["playing"] is True
    ops = [x for x in p["ops"] if x[0] != "advance"]
    assert [x[0] for x in ops] == ["order"] and p["see"]["book"]["qty"] == 1
    at = [x[1] for x in p["ops"] if x[0] == "advance"]
    assert len(at) >= 5 and at == sorted(at) and at[-1] == p["see"]["at"] == p["see"]["clock"]


def test_the_close_asks(walk):
    o = walk["pc"]
    assert "Jump ahead" in " ".join(o["ahead"]["buttons"])
    assert "16:00" in o["close"]["title"] + o["close"]["text"] and any("15:59" in b for b in o["close"]["buttons"])
    assert o["closedAt"]["book"]["qty"] == 0 and o["closedAt"]["at"] == ms(10, 16)


def test_going_back_asks_and_counts(walk):
    o = walk["pc"]
    assert o["shut"]["book"]["qty"] == 0 and o["shut"]["book"]["orders"] and o["opened"]["book"]["qty"] == 1
    assert "Stay" in o["goBack"]["focus"] and any("Close and go back" in b for b in o["goBack"]["buttons"])
    assert o["stayed"]["at"] == o["opened"]["at"] and trade(o["stayed"]) == trade(o["opened"])
    assert o["went"]["at"] == ms(10, 9, 30) and (o["went"]["book"] is None or o["went"]["book"]["qty"] == 0)
    assert o["endFill"]["price"] == o["opened"]["book"]["last"] - 0.25 and o["endFill"]["side"] == -1   # a tick of slippage, as the question says
    assert o["went"]["chip"] and o["seen"]["nseen"] == 1


def test_leaving_and_resuming(walk):
    o = walk["pc"]
    assert o["before"]["book"]["qty"] == -1 and any("Opening _b_drives_/b_" in x for x in o["sessions"])   # (cleaned as the Journal's names are)
    assert not o["left"]["on"] and "Resume" in o["resume"]
    assert o["resumed"]["id"] == o["before"]["id"] and o["resumed"]["at"] == o["before"]["at"] and trade(o["resumed"]) == trade(o["before"])
    assert o["done"]["book"]["qty"] == 0 and not o["exit"]["on"]


def test_real_fills_are_hidden_only_while_it_is_on(walk):
    o = walk["pc"]
    assert o["realBefore"] == ["+1"] and o["realOn"] == [] and o["realLate"] == []   # the second real fill is at 08:52
    assert "+1" in o["realOff"] and "−1" in o["realOff"] and o["fills"] == 2


def inside(see):
    """Nothing of either bar out of the window, no part over another."""
    ps = [p for p in see["parts"] if p["r"] > p["l"]]
    for p in [*ps, *see["replayParts"]]:
        assert p["l"] >= -0.5 and p["r"] <= see["vw"] + 0.5 and p["b"] <= see["vh"] + 0.5, p
    for i, a in enumerate(ps):
        for b in ps[i + 1:]:
            if "pt-tag" in a["k"] or "pt-tag" in b["k"]:
                continue
            w, h = min(a["r"], b["r"]) - max(a["l"], b["l"]), min(a["b"], b["b"]) - max(a["t"], b["t"])
            assert not (w > 1 and h > 1) or a["text"] in b["text"] or b["text"] in a["text"], (a, b)
    assert see["wide"] <= see["vw"]


@pytest.mark.parametrize("size", SIZES)
def test_each_size(look, size):
    o = look[size]
    for k in ("flat", "waiting", "long", "seen", "seenLong", "closed"):
        s = o[k]
        inside(s)
        assert s["on"] and s["badge"] and "PRACTICE" in s["badge"] and s["edge"] not in ("", "rgba(0, 0, 0, 0)"), k
        assert s["chart"]["b"] - s["chart"]["t"] > 200, k
    s = o["long"]
    part = {"Buy": None, "Sell": None, "Close": None, "pos": None}
    for p in s["parts"]:
        for k in part:
            if (p["k"] == "#pt-pos" or p["k"] == "pt-pos") if k == "pos" else p["tag"] == "BUTTON" and p["text"].strip() == k:
                part[k] = p
    assert all(part.values()), {k: bool(v) for k, v in part.items()}
    if size == "phone":
        rows = sorted({round(p["t"]) for p in s["parts"] if p["tag"] == "BUTTON"})
        assert s["bar"]["b"] - s["bar"]["t"] < 220 and rows
    else:
        mid = [(p["t"] + p["b"]) / 2 for p in part.values()]
        assert max(mid) - min(mid) < 12   # one line
    assert o["pick"]["l"] >= 0 and all(x[0] >= -0.5 and x[1] <= s["vw"] + 0.5 for x in o["pick"]["parts"])
    r = o["results"]
    assert r["l"] >= 0 and r["r"] <= s["vw"] and r["t"] >= 0 and r["b"] <= s["vh"] + 0.5 and r["wide"]
    assert o["ask"]["l"] >= 0 and o["ask"]["r"] <= s["vw"] and o["ask"]["b"] <= o["ask"]["vh"] + 0.5


@pytest.mark.parametrize("size", SIZES)
def test_the_buttons_stay_put_as_an_order_fills(look, size):
    """Flat, waiting, long, flat again: Buy and Sell at the same place, the chart as high as it was."""
    at = [[(p["l"], p["t"]) for p in look[size][k]["parts"] if p["text"].strip() in ("Buy", "Sell")] for k in ("flat", "waiting", "long", "closed")]
    assert all(len(a) == 2 for a in at)
    assert max(abs(a[i][j] - at[0][i][j]) for a in at for i in (0, 1) for j in (0, 1)) <= 1, at


@pytest.mark.parametrize("size", TOUCH)
def test_by_touch(look, size):
    o = look[size]
    for k in ("flat", "long", "closed"):
        small = [(p["text"], round(p["b"] - p["t"])) for p in o[k]["parts"] if p["tag"] == "BUTTON" and p["b"] - p["t"] < 43.5]
        assert small == [], (k, small)
        assert o[k]["small"] == [], k   # the replay bar's own, 40 px
    assert min(o["ask"]["h"]) >= 43.5
    a, b = o["dragged"]
    assert abs(a - 3 - b) <= 0.5
    assert "Practice: Target at" in " ".join(o["menu"]) and any("Break-even" in x or "Close" in x or "Reverse" in x for x in o["posMenu"])


@pytest.mark.parametrize("size", ["side", "cell"])
def test_a_low_window_leaves_the_candles_to_see(look, size):
    """A phone on its side, a chart of a 2 x 2 layout: the bar is one row, the replay bar one line, and what they leave out is in the
    ⋯ menu."""
    o = look[size]
    for k in ("flat", "waiting", "long", "closed"):
        s = o[k]
        inside(s)
        mid = [(p["t"] + p["b"]) / 2 for p in s["parts"]]
        assert s["on"] and max(mid) - min(mid) < 6, (k, s["parts"])
        assert s["bar"]["b"] - s["bar"]["t"] <= (56 if size == "side" else 40), k
        line = [(p["t"] + p["b"]) / 2 for p in s["replayParts"]]
        assert max(line) - min(line) < 6 and s["replay"]["b"] - s["replay"]["t"] <= (48 if size == "side" else 36), k
    assert "Long" in o["long"]["pos"] and "$" in o["long"]["pos"]
    assert max(o["boxes"]) < 0.6 * o["long"]["pane"]["width"]   # the labels short, at the left: the last candles free
    if size == "side":
        assert o["long"]["pane"]["height"] - (o["long"]["replay"]["b"] - o["long"]["replay"]["t"]) > 130   # (was 140 less 70)
    more = " ".join(o["more"])
    assert all(x in more for x in ("Stop", "arget", "Break-even", "Reverse", "Jump to another time", "Results", "ettings"))
    assert o["menuAt"][0] >= 0 and o["menuAt"][1] <= o["long"]["vh"]


@pytest.mark.parametrize("size", ["wide", "ipad_wide", "ipad", "phone"])
def test_the_studys_note_is_never_over_the_bar(look, size):
    assert abs(look[size]["foot"] + 64) <= 1


def test_a_phone_keeps_the_rest_behind_its_menu(look):
    more = " ".join(look["phone"]["more"])
    assert "Results" in more and "ettings" in more


def test_turned_the_bar_goes_to_its_place(look):
    assert [p[1:] for p in look["ipad_wide"]["places"]] == [[True, 0], [True, 0], [True, 0]]
    assert look["errors"] == []
