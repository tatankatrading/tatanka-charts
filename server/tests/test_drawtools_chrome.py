"""The newer drawing tools in the page itself: Chrome through Playwright (drawtools_page.js) on a sim server whose clock
says Wednesday Dec 16 2026 10:32 CT, with ES's trades and 1-minute bars since Dec 8. Each tool drawn, reloaded and read
back; a range volume profile's levels the same on 5m, 1h and D; the tool column flat and grouped; the press on a profile;
a phone and an iPad by touch; two pages open."""
import contextlib
import json
import math
import os
import random
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from chartsrv import sessions
from chartsrv.models import Bar, Tick
from chartsrv.store import Store
from test_plus_price import ROOT, _playwright, _sim_server

AT = "2026-12-16T10:32:00"   # the server's clock when it starts, and the pages'
MINUTE = 60_000


def ct(text: str) -> int:
    return int(datetime.fromisoformat(text).replace(tzinfo=sessions.CT).timestamp() * 1000)


def history(start: str, end: str, seed: int = 5, price: float = 6850.0):
    """Trades and their 1-minute bars over CME's hours: a random walk held near a mean that drifts by the day, busy at
    the regular open and close, thin overnight."""
    rng, trades, bars, p, t = random.Random(seed), [], [], price / 0.25, ct(start)
    mean = p
    while t < ct(end):
        d = sessions.to_ct(t)
        if sessions.is_open(t, "equity"):
            h = d.hour + d.minute / 60
            if h == 17:
                mean += rng.randint(-60, 60)
            busy = 1.0 + 2.2 * math.exp(-((h - 8.6) ** 2) / 0.5) + 1.6 * math.exp(-((h - 14.9) ** 2) / 0.3) if 8.5 <= h < 15 else 0.22
            mine = []
            for k in range(max(1, round(7 * busy))):
                p += rng.choice((-2, -1, -1, 0, 0, 1, 1, 2)) + (mean - p) * 0.0006
                mine.append(Tick("ES", t + min(59_999, k * 60_000 // max(1, round(7 * busy)) + rng.randint(0, 900)), round(p) * 0.25,
                                 max(1, int(rng.expovariate(1 / 12) * busy)), rng.choice((1, -1))))
            px = [x.price for x in mine]
            trades += mine
            bars.append(("ES", Bar(t=t, o=px[0], h=max(px), l=min(px), c=px[-1], v=sum(x.size for x in mine))))
        t += MINUTE
    return trades, bars


@contextlib.contextmanager
def server(tmp: Path, at: str = AT, since: str = "2026-12-07T17:00"):
    """_sim_server on that history, its clock moved to `at` (time.time in it and its workers, by a sitecustomize)."""
    import time
    shift = ct(at) / 1000 - time.time()
    (tmp / "clock").mkdir(parents=True)
    (tmp / "clock" / "sitecustomize.py").write_text(f"import time as _t\n_real = _t.time\n_t.time = lambda: _real() + {shift!r}\n")
    before = {"CHART_QUOTES_FEED": "none", "PYTHONPATH": str(tmp / "clock"), "CHART_WORKERS": "1"}
    sessions.set_calendar(json.loads((ROOT / "config/holidays.json").read_text()))
    trades, bars = history(since, at)
    sessions.set_calendar({"days": []})

    real = Store.insert_bars_if_missing

    def seeded(self, symbol, rows):   # in place of _sim_server's own bars (a November day's)
        real(self, "ES", [])
        self.write(trades, bars)
    Store.insert_bars_if_missing = seeded
    try:
        cm = _sim_server(tmp / "data", before)
        port = cm.__enter__()
    finally:
        Store.insert_bars_if_missing = real
    try:
        yield port, shift
    finally:
        cm.__exit__(None, None, None)


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("drawtools")
    with server(tmp) as (port, shift):
        r = subprocess.run(["node", str(Path(__file__).with_name("drawtools_page.js")), str(port), str(shift), os.environ.get("DRAWTOOLS_SHOTS", "-")],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out


LEVELS = ("t", "poc", "vah", "val", "total")


def numbers(p: dict) -> list:
    return [p[k] for k in LEVELS]


def test_each_tool_drawn_by_mouse_is_there_after_a_reload(walk):
    """Each picked from the grouped column's lists, drawn, and the same after a reload: its points, its settings, and the
    range profile's numbers."""
    was, now = walk["tools"], walk["reloaded"]
    assert [d["name"] for d in was] == ["Ray", "Extended line", "Ellipse", "Callout", "Pitchfork", "Schiff pitchfork", "Modified Schiff pitchfork", "Path",
                                        "Brush", "Brush", "Highlighter", "Range volume profile"]
    assert {d["id"]: (d["type"], d["pts"], d["style"]) for d in now} == {d["id"]: (d["type"], d["pts"], d["style"]) for d in was}
    assert walk["callout"] == {"typing": "text", "tag": "TEXTAREA"}
    assert was[3]["style"]["text"] == "Failed auction\nbelow 6860"
    assert "double-click to end" in walk["pathHint"] and walk["pathEnd"] == {"tool": "select", "full": False, "pts": 4}
    assert walk["brushOn"] == ["brush", None]                         # on for the next stroke, nothing selected
    fp = walk["fpAgain"]
    assert fp["t"] == ["2026-12-16T03:00", "2026-12-16T06:00"] and fp["val"] <= fp["poc"] <= fp["vah"]


def test_a_ranges_levels_are_the_same_on_5m_1h_and_d_and_are_the_servers(walk):
    day = walk["day"]
    assert day["m5"]["t"] == ["2026-12-15T08:30", "2026-12-15T15:00"] and day["m5"]["source"] == "trades" and not day["m5"]["open"]
    assert walk["server"] == {k: day["m5"][k] for k in ("poc", "vah", "val", "total")} and day["m5"]["total"] > 0
    for k in ("h1", "d", "back"):
        assert numbers(day[k]) == numbers(day["m5"]), k
    assert (day["m5"]["l1"] - day["m5"]["l0"], day["h1"]["l1"] - day["h1"]["l0"], day["d"]["l1"] - day["d"]["l0"]) == (78, 6.5, 1)
    assert walk["smallBar"]["h"] < 50 and walk["smallBar"]["at"] == "Ends Dec 15 15:00" and walk["smallBar"]["to"] == ["Until 15:00 (regular close)", "Until 16:00 (session close)", "Goes on with new bars", "Ends Dec 15 15:00"]
    assert walk["rangeHint"].startswith("Range volume profile: drag, or click where it starts and ends") and walk["dragHint"].startswith("Range volume profile: let go where it ends (")
    s = walk["sheet"]
    assert s["full"] and s["in"] and s["wide"] and s["note"].startswith("from trades") and s["levels"] == [f"{k.upper()} {day['m5'][k]:.2f}" for k in ("poc", "vah", "val")]


def test_its_levels_buttons_the_tree_and_a_typed_from(walk):
    """In the sheet: Line draws a ray at the POC from the range's end, named; Alert opens the dialog at VAH; a time typed
    in From is on the bar holding it, one after its end is refused."""
    p, start = walk["day"]["m5"], walk["ct"]
    assert walk["level"]["line"] == ["hray", "POC Dec 15", "2026-12-15T15:00", p["poc"]]
    assert walk["level"]["alert"][0] is True and float(walk["level"]["alert"][1]) == p["vah"]
    row = f"POC {p['poc']:.2f} · Dec 15 08:30 → 15:00"
    assert ["Range volume profile", row, row] in walk["tree"]          # (the whole of it is the row's tooltip: it is cut off)
    assert walk["typed"] == [start[:2], start[:2], "The range must start before it ends", [start[2], start[1]]]


def test_in_bar_replay_it_counts_to_the_replays_clock(walk):
    r = walk["replay"]
    assert r["t"] == ["2026-12-15T08:30", "2026-12-15T15:00"] and r["open"] == [True] * 3
    assert r["totals"][0] < r["totals"][1] < r["totals"][2] < r["live"]["total"] and r["last"] == r["want"]
    assert not r["live"]["open"] and numbers(r["live"]) == numbers(walk["day"]["m5"])


def test_a_pan_from_a_profiles_rows_moves_the_chart_and_a_click_selects_it(walk):
    p = walk["pan"]
    assert walk["cursor"] == "pointer" and p["moved"] < -3 and p["selected"] is None and p["pts"] == p["was"]
    assert walk["clicked"] == walk["day"]["m5"]["id"]
    for k in ("phone", "ipad"):
        r = walk[k]
        assert r["pan"]["moved"] < -1 and r["pan"]["selected"] is None and r["pan"]["same"] and r["tapped"] == r["range"]["id"], k


def test_one_drawn_on_the_last_bar_goes_on_until_the_close(walk):
    p = walk["open"]
    assert p["t"] == ["2026-12-16T08:30", "2026-12-16T15:00"] and p["open"] and not p["follow"] and p["l1"] == p["n"] - 0.5
    assert walk["openTo"] == ["Until 15:00 (regular close)", "Until 16:00 (session close)", "Goes on with new bars", "Ends at the last bar"]
    assert walk["grew"] > p["total"] and walk["follows"] is True
    for k in ("phone", "ipad"):
        assert walk[k]["range"]["t"] == p["t"] and walk[k]["range"]["open"] and walk[k]["to"] == ["Until 15:00", True], k


def test_the_tool_column_flat_and_grouped(walk):
    """Every button where they fit (the seven actions and the arrow too: 34), else 16, in every height, nothing cut off;
    each group's list inside the window; the lists of a layout's chart inside its frame."""
    c = walk["column"]
    assert [(c[k]["grouped"], c[k]["n"]) for k in ("2150", "1440", "1080", "768", "up")] == [(False, 34), (False, 34), (True, 16), (True, 16), (False, 34)]
    assert all(x["fits"] and x["whole"] and x["wide"] for x in c.values())
    from_page = {"levels": 3, "lines": 8, "fibs": 2, "shapes": 5, "positions": 2, "measure": 3, "text": 2}
    assert {g: len(m["items"]) for g, m in walk["lists"].items()} == from_page and all(m["inside"] and m["row"] == 30 and m["on"] in m["items"] for m in walk["lists"].values())
    assert walk["keys"] == {"tool": "ray", "cur": "ray", "open": False, "kept": "ray"} and walk["back"] == ["ray", False] and walk["toggle"] == ["rect", "select"]
    for k in ("2", "4"):
        assert walk["cells"][k]["bar"]["grouped"] and walk["cells"][k]["menu"]["inside"] and len(walk["cells"][k]["menu"]["items"]) == 8, k


@pytest.mark.parametrize("where", ["phone", "ipad"])
def test_by_touch(walk, where):
    """One tap picks a tool, a second one opens its list; a path is ended with Done; the bar that says how is clear of the
    tools; the settings sheet scrolls and nothing in it, or the page, is wider than the screen."""
    r = walk[where]
    assert r["bar"]["grouped"] and r["tool0"] == "select" and r["first"] == ["rect", False]
    assert r["list"]["items"] == ["rect", "ellipse", "path", "brush", "highlight"] and r["list"]["inside"] and r["list"]["row"] == 44
    assert r["picked"] == ["path", False] and r["said"] == "Path: tap each point, Done to end" and r["path"] == [["path", 3]] and r["after"] == ["select", False]
    m, b = r["mini"], r["row"]
    assert m["r"] <= b["l"] or m["l"] >= b["r"] or m["b"] <= b["t"] or m["t"] >= b["b"]
    s = r["sheet"]
    assert s["full"] and s["wide"] <= 0 and s["out"] == [] and s["over"] == "auto" and r["page"][0] <= r["page"][1]
    assert r["small"]["b"] - r["small"]["t"] < 90 and r["small"]["r"] <= r["page"][1]      # its small bar: two rows
    assert r["callout"]["typing"] == "TEXTAREA" and r["callout"]["full"] is (where == "phone")


def test_two_pages_open(walk):
    """Drawn on one, on the other within 2 s with the same numbers; an edge moved on one, counted again on both."""
    t = walk["two"]
    assert t["ms"] < 2000 and t["a"] == t["b"] and t["a2"] == t["b2"] and t["a2"] != t["a"]
    assert t["a2"][0] == ["2026-12-15T09:00", "2026-12-15T13:05"]
