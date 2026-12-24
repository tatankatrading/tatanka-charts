"""The newer standard indicators (ADR, Swings, ZigZag, MA cross, KAMA, Squeeze, Choppiness, BandWidth, Aroon, Delta, CMF,
Accumulation/Distribution, the pivots' formulas) and the ready-made sessions in the page itself: Chrome through Playwright
(ind_more_page.js) on a sim server with four weeks of ES, CL and GC minutes, the first two of ES without buys and sells
(as a gap fill stores them). What the page drew is held to the bars it had, by the rules written another way, and to the
server's own formulas. IND_MORE_SHOTS: where the screenshots go (default: the test's temp dir)."""
import csv
import io
import json
import os
import random
import sqlite3
import subprocess
from pathlib import Path

import pytest

from chartsrv import orng, sessions, ta
from chartsrv.models import Bar
from chartsrv.store import Store
from test_orng import GROUP, ROOT, RTH, ct, minutes, wall
from test_plus_price import _playwright, _sim_server

AT, FROM, TO, SIDES = "2026-11-18T11:00", "2026-10-25T17:00", "2026-11-20T16:00", "2026-11-08T17:00"


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    sessions.set_calendar(json.loads((ROOT / "config/holidays.json").read_text()))
    tmp = tmp_path_factory.mktemp("indmore")
    shots = Path(os.environ.get("IND_MORE_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    mins = {s: minutes(s, FROM, TO, seed=k) for s, k in (("ES", 31), ("CL", 32), ("GC", 33))}
    with _sim_server(tmp / "data") as port:
        with sqlite3.connect(tmp / "data" / "chart.db", timeout=30) as db:   # the sim server's own ES minutes of one day out of the way
            db.execute("DELETE FROM bars_1m WHERE symbol = 'ES' AND t < ?", (ct(TO),))
        st, rng = Store(tmp / "data" / "chart.db"), random.Random(3)
        for sym, rows in mins.items():
            bars = []
            for t, o, h, lo, c in rows:
                v = rng.randint(40, 900)
                b = 0 if t < ct(SIDES) else round(v * min(0.9, max(0.1, 0.5 + rng.gauss((c > o) * 0.1 - (c < o) * 0.1, 0.05))))
                bars.append(Bar(t=t, o=o, h=h, l=lo, c=c, v=v, bv=b, sv=0 if t < ct(SIDES) else v - b))
            st.insert_bars_if_missing(sym, bars)
        st.close()
        r = subprocess.run(["node", str(Path(__file__).with_name("ind_more_page.js")), str(port), AT, str(shots)],
                           capture_output=True, text=True, timeout=900, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    yield out, mins
    sessions.set_calendar({"days": []})


def bars_of(rows):
    return [Bar(t=r[0], o=r[1], h=r[2], l=r[3], c=r[4], v=r[5]) for r in rows]


def swings(rows, n):
    """Every swing by its rule, from the closed bars: above each of the n highs before it, not below any of the n after."""
    out = []
    for i in range(n, len(rows) - n):
        for side, k, s in ((1, 2, 1), (-1, 3, -1)):
            v = [s * r[k] for r in rows[i - n:i + n + 1]]
            if v[n] > max(v[:n]) and v[n] >= max(v[n + 1:]):
                out.append((i + n, i, side, rows[i][k]))
    return [(rows[i][0], side, p) for _, i, side, p in sorted(out, key=lambda x: (x[0], -x[2]))]


def test_each_is_found_by_the_name_people_use(walk):
    out, _ = walk
    first = {"fractal": "swing", "zig zag": "zigzag", "adr": "adr", "ema cloud": "macross", "kaufman": "kama", "ttm": "squeeze", "choppiness": "chop", "bandwidth": "bbw", "aroon": "aroon",
             "accumulation": "adl", "pivot point": "pivots", "williams": "willr", "macd": "macd",
             # settings ready made for a row, under the name people look for
             "woodie": "r:Woodie", "fibonacci pivot": "r:Fibonacci", "demark": "r:DeMark", "awesome": "r:ao", "ao": "r:ao",
             "london": "r:sessions", "asia": "r:sessions", "killzone": "r:sessions", "overnight": "r:night"}
    for q, want in first.items():
        assert out["search"][q][0] == want, (q, out["search"][q])
    assert "pivots" in out["search"]["woodie"] and out["search"]["pivot point"][:2] == ["pivots", "camarilla"] and "r:ao" not in out["search"]["williams"] + out["search"]["macd"]
    assert out["search"]["volume delta"][0] == "delta" and "cmf" in out["search"]["money flow"][:3]
    assert out["on"] == ["swing", "zigzag", "adr", "macross", "kama", "squeeze", "chop", "bbw", "aroon", "delta", "cmf", "adl"]


def test_what_it_draws_is_the_rule_and_the_servers_numbers(walk):
    """In bar replay at 11:00 CT on Nov 18: the marks are the swings of the closed bars and no others; every plain one's last
    value is the server's over the same bars; ADR is the mean of the 14 whole trade dates before, from the day's open."""
    out, mins = walk
    d, rows = out["drawn"], out["drawn"]["bars"]
    assert d["at"] == ct(AT) and rows[-1][0] == ct(AT) - 300_000
    got = [(t[0], t[2], t[3]) for t in d["inds"]["swing"]["turns"]]
    assert got == swings(rows, 5) and len(got) > 20   # (the last bar has closed: the clock is at its end)
    assert all(rows[t[1]][0] == t[0] for t in d["inds"]["swing"]["turns"])
    for kind in ("macross", "kama", "squeeze", "chop", "bbw", "aroon", "cmf", "adl"):
        run = ta.runner(kind, {p[0]: p[1] for p in ta.IND[kind]["params"]})
        for b in bars_of(rows):
            want = run.step(b)
        have = d["inds"][kind]["last"]
        assert have[:len(want)] == pytest.approx(want, abs=1e-6), kind
    days = {}
    for t, o, h, lo, c in mins["ES"]:
        if t < ct(AT):
            x = days.setdefault(sessions.to_ct(t + 7 * 3_600_000).date(), [o, h, lo])
            x[1], x[2] = max(x[1], h), min(x[2], lo)
    *before, today = list(days.values())
    adr = sum(h - lo for _, h, lo in before[-14:]) / 14
    v = d["inds"]["adr"]["last"]
    assert v[:6] == pytest.approx([today[0] + adr, today[0] - adr, today[0] + adr / 2, today[0] - adr / 2, adr, 100 * (today[1] - today[2]) / adr], abs=1e-6) and v[6] == 14
    assert f"Used {round(v[5])}%" in out["legend"]["adr"] and "of 14 days" not in out["legend"]["adr"]
    assert "squeeze o" in out["legend"]["squeeze"]


def test_save_data_has_a_column_for_every_line_and_none_for_the_marks(walk):
    out, _ = walk
    head, *rows = csv.reader(io.StringIO(Path(out["csv"]).read_bytes().decode("utf-8-sig"), newline=""))
    bars, inds = out["drawn"]["bars"], out["drawn"]["inds"]
    assert len(rows) == len(bars) and len(set(head)) == len(head)
    lines = [h for h in head if h.split(" ")[0] in ("ADR", "Swings", "ZigZag", "MA", "KAMA", "Squeeze", "Choppiness", "BandWidth", "Aroon", "Delta", "CMF", "Accum/Dist")]
    assert [h for h in lines if "ark" in h or "Legs" in h or "not final" in h or "Labels" in h] == []
    last = dict(zip(head, rows[-1]))

    def cell(name, value, step=0.01):
        found = [h for h in head if h == name or h.startswith(name)]
        assert found, (name, lines)
        assert float(last[found[0]]) == pytest.approx(value, abs=step), found[0]
    t = {k: x["title"] for k, x in inds.items()}
    for kind, i, label in (("adr", 0, "ADR high"), ("adr", 3, "ADR inner low"), ("adr", 4, "Average"), ("adr", 5, "Used"), ("swing", 0, "Swing high"), ("swing", 1, "Swing low"),
                           ("macross", 0, "Fast"), ("macross", 1, "Slow"), ("squeeze", 0, "Momentum"), ("aroon", 0, "Up"), ("aroon", 1, "Down"), ("bbw", 1, "Highest")):
        cell(f"{t[kind].replace(' · ', ' ')} {label}", inds[kind]["last"][i])
    on = inds["squeeze"]["last"][1]
    name = t["squeeze"]
    assert (last[f"{name} Squeeze on"], last[f"{name} Squeeze off"]) == (("1", "") if on else ("", "1"))
    # a bar of a time whose buys and sells were not stored: empty, in the bars' own column and the indicator's
    col = [h for h in head if h.startswith("Delta")]
    assert len(col) == 2 or col[0] != col[-1]
    for r, b in zip(rows, bars):
        x = dict(zip(head, r))
        assert all((x[c] == "") == (b[6] is None) for c in col), b[0]
        if b[6] is not None:
            assert {float(x[c]) for c in col} == {float(b[6])}


def test_the_pivots_formula_and_the_presets(walk):
    out, mins = walk
    prev = [m for m in mins["ES"] if ct("2026-11-16T17:00") <= m[0] < ct("2026-11-17T16:00")]
    h, lo, op = max(m[2] for m in prev), min(m[3] for m in prev), next(m[1] for m in mins["ES"] if m[0] >= ct("2026-11-17T17:00"))
    pp = (h + lo + 2 * op) / 4
    assert out["pivots"]["last"][:7] == pytest.approx([pp, 2 * pp - lo, pp + h - lo, h + 2 * (pp - lo), 2 * pp - h, pp - h + lo, lo - 2 * (h - pp)])
    assert out["presets"]["swing"] == 2 and out["presets"]["macd"] == [5, 34, 5, "hl2", {"osc": "sma", "signal": "sma"}]
    mid = [(b[2] + b[3]) / 2 for b in out["drawn"]["bars"]]
    assert out["awesome"]["last"][0] == pytest.approx(sum(mid[-5:]) / 5 - sum(mid[-34:]) / 34)


def test_replay_steps_on_and_goes_back_as_if_loaded_there(walk):
    """30 bars on, one at a time: the same marks and values as worked out from all the bars at once. Four hours back: no mark
    that was not final by then."""
    out, _ = walk
    s = out["stepped"]
    assert s["at"] == ct(AT) + 30 * 300_000 and s["got"] == s["fresh"]
    assert [k for k, *_ in s["got"]] == ["swing", "zigzag", "adr"]
    b = out["back"]
    now, then = dict((k, t) for k, t, _ in s["got"]), dict((k, t) for k, t, _ in b["got"])
    assert b["last"] < b["at"] and all(t[0] < b["at"] - 2 * 300_000 for t in then["swing"])
    assert 0 < len(then["swing"]) and then["swing"][-1] in now["swing"]


def test_the_adr_alert_starts_on_its_days_each_trade(walk):
    out, _ = walk
    a = out["alert"]
    assert a["start"] == [["upper", "cross", "price", ""], ["used", "above", "value", "100"]] or a["start"][1] == ["used", "above", "value", "100"], a["start"]
    assert a["spec"] == "1D" and a["on"] == "bar" and a["lines"] == ["ADR high", "ADR low", "ADR inner high", "ADR inner low", "ADR", "ADR used"]
    assert a["note"].startswith("Its lines are the day's, as on the chart.") and "Bar close looks once" in a["note"]
    p, said = a["saved"]
    assert p["a"]["ind"] == "adr" and p["a"]["line"] == "used" and p["b"] == {"value": 100} and p["direction"] == "above" and p["on"] == "bar" and p["spec"] == "1D"
    assert "ADR used" in said and "Crossing up 100" in said


@pytest.mark.parametrize("sym", ["ES", "CL", "GC"])
def test_the_sessions_are_each_markets_own(walk, sym):
    """Asia, London and New York from Presets, on ES, CL and GC: the server's windows from the stored minutes, New York still
    forming at 11:00 CT, the two before it with lines and labels."""
    out, mins = walk
    assert out["sets"][:2] == ["Load: Asia, London, New York", "Load: Overnight high and low"]
    assert out["rows"] == [["To London open", "Globex open", "Asia"], ["To RTH open", "London open", "London"], ["To RTH close", "RTH open", "New York"]]
    assert "Window 3: it would end before it starts" in out["refused"][0] and out["refused"][1] == "close"
    wins = [{"start": "globex", "min": 540, "to": "london"}, {"start": "london", "min": 390, "to": "rth"}, {"start": "rth", "min": 390, "to": "close"}]
    upto = [m for m in mins[sym] if m[0] < ct(AT)]
    want = orng.compute(upto, RTH[sym], False, wins, 3, ct(AT), GROUP[sym])
    got = out["sessions"][sym]
    assert [d["day"] for d in got["days"]] == [d["day"].isoformat() for d in want] and len(want) == 3
    for g, w in zip(got["days"], want):
        assert [(x["start"], x["end"], x["lineEnd"], x["hi"], x["lo"], x["done"]) for x in g["wins"]] == [(x["start"], x["end"], x["line_end"], x["hi"], x["lo"], x["done"]) for x in w["wins"]]
    asia, london, ny = got["days"][-1]["wins"]
    assert [wall(x).strftime("%H:%M") for x in (asia["start"], asia["end"], london["end"], ny["start"], ny["end"])] == ["17:00", "02:00", RTH[sym][0], *RTH[sym]]
    assert {"Asia high", "Asia low", "London high", "London low"} <= set(got["labels"]) and "New York high" not in got["labels"] and not ny["done"]
    assert "Asia" in got["legend"] and "London high" in got["cells"]


def test_an_alert_on_a_session_line_and_a_reload(walk):
    out, _ = walk
    a = out["orAlert"]
    assert a["lines"][:3] == ["Asia high", "Asia low", "Asia mid"] and "New York high" in a["lines"]
    assert a["first"] == {"or": {"start": "globex", "min": 540, "to": "london", "name": "Asia"}, "line": "high"}
    assert orng.clean(a["first"], False)["or"]["to"] == "london"
    assert out["after"] == out["before"] and out["after"][1] == [["adr", 10, None], ["swing", 2, None], ["squeeze", 20, None], ["zigzag", 2, {"by": "percent"}]]
    assert out["after"][2] == [["Asia", "globex", "london"], ["London", "london", "rth"], ["New York", "rth", "close"]]


def test_a_regular_hours_chart(walk):
    """The night's windows have nothing on it; ADR is the average regular hours range."""
    out, mins = walk
    assert out["rth"]["wins"] == [False, False, True]
    days = {}
    for t, o, h, lo, c in mins["ES"]:
        w = wall(t)
        if t < ct(AT) and "08:30" <= w.strftime("%H:%M") < "15:00":
            x = days.setdefault(w.date(), [o, h, lo])
            x[1], x[2] = max(x[1], h), min(x[2], lo)
    *before, today = list(days.values())
    adr = sum(h - lo for _, h, lo in before[-10:]) / 10
    assert out["rth"]["adr"][:2] == pytest.approx([today[0] + adr, today[0] - adr], abs=1e-6)


def test_ready_made_ones_go_on_with_a_tick_and_change_nothing_else(walk):
    """Ticking "woodie" gave Floor pivots, "awesome" a MACD 12 26 9 and "london" an OR 15. Now each is a result of its own: its
    tick puts on that formula, that preset, those windows (as another copy, the opening range on the chart as it was), and takes
    only that off again. The pivots' formula is in their row too, the two session sets in the opening range's."""
    r = walk[0]["ready"]
    was = [["orng", [15], r["first"]["ors"][0][2]]]
    assert r["first"] == {"inds": [], "ors": was} and was[0][2] > 3
    assert r["woodie"] == {"on": {"inds": [["Pivots Daily Woodie", {"kind": "woodie"}]], "ors": was}, "ticked": True}
    pivots, *ao = r["awesome"]["on"]["inds"]
    assert pivots[0] == "Pivots Daily Woodie" and [x[0] for x in ao] == ["MACD 5 34 5 hl2 SMA SMA"] or ao[0][1] == {"osc": "sma", "signal": "sma"}
    assert r["awesome"]["ticked"] and r["awesome"]["off"] == r["woodie"]["on"]
    assert r["asia"]["on"]["ors"] == [*was, ["orng_2", ["Asia", "London", "New York"], 0]] and r["asia"]["ticked"] and r["asia"]["off"]["ors"] == was
    assert r["formula"]["inds"] == [["Pivots Daily DeMark", {"kind": "demark"}]] and r["name"] >= 78   # its name readable beside two menus
    panes = "Panes below the chart resize by dragging their top edge."
    assert r["hints"] == ["", "NinjaTrader 8 formulas.", f"NinjaTrader 8 formulas. {panes}", panes]
    assert r["button"]["ors"] == [*was, ["orng_2", ["Overnight"], 0]] and r["button"]["off"] == [False, True]


def test_settings_that_go_together(walk):
    out, _ = walk
    assert out["unit"] == ["3", "30", "0.5", "3", "2"]   # average ranges, points, percent, back, and one typed in stays
    assert all(x and x[0] == "0.00003" and x[1] >= x[2] for x in out["small"]) and len(out["small"]) == 2, out["small"]   # not cut off
    assert out["zzRow"] == ["checkbox", "color", "number"]   # shown, color, opacity: no width or line style for letters
    assert out["grey"] == [[True, False], [False, True]]


def _names(x):
    """No name over another, and none over the bars (left of the last bar's right edge)."""
    for i, (text, a, b, y) in enumerate(x["at"]):
        assert a > x["end"] and b < x["width"], (text, a, x["end"])
        assert not [o for o in x["at"][:i] if abs(o[3] - y) < 10 and a < o[2] and o[1] < b], text


def test_level_names_keep_off_the_bars_and_what_is_off_makes_no_room(walk):
    out, _ = walk
    b = out["boxes"]
    assert len(b) >= 11
    for i, (x0, x1, y0, y1) in enumerate(b):   # the two sets of sessions, the opening range and the pivots, each around the ones before
        assert not [q for q in b[:i] if x0 < q[1] and q[0] < x1 and y0 < q[3] - 1 and q[2] < y1 - 1], b[i]
    _names(out["names"])
    assert len(out["names"]["at"]) == 6 and any("% used" in t for t, *_ in out["names"]["at"])
    # ZigZag with a size no move reached, and one whose last turn is far back: said in the legend; the bars keep their height
    a = out["away"]
    assert a["range"] == pytest.approx(a["bare"], abs=0.01)
    assert a["legend"][0] == "ZigZag 40 % no turn yet"
    if a["turn"] and a["turn"][0] < a["turn"][2] - 200:
        assert "no turn in view, the last " in a["legend"][1] and a["legend"][1].endswith(f"{a['turn'][1]:.2f}") and "no turn" not in a["seen"]
    assert len(out["ownScale"]) == 4 and all(0 < y < 1 for y in out["ownScale"])
    assert out["aroon"][0] >= out["aroon"][1] - 3   # its 100 is under the pane's header


def test_a_stocks_chart_says_why_delta_is_empty_and_lets_it_go(walk):
    s = walk[0]["stock"]
    why = "Needs this app's own futures trades"
    assert why in s["header"]["delta"] and why in s["header"]["cvd"]
    assert sorted(s["boxes"]) == [["i:cvd", True, False], ["i:delta", True, False]] and s["more"] and s["hint"].startswith(f"{why}.")
    assert ["i:delta", False, True] in s["after"] and s["left"] == ["cvd"]   # off; on again only where there are trades


def test_a_phone_opens_with_the_letters_and_the_names_read(walk):
    n = walk[0]["phone"]["names"]
    assert n["spacing"] < 2.5
    _names(n)
    (turns, text), (turns2, text2) = n["marks"]
    assert turns >= 5 and len(text) >= turns * 2 / 3 and len(text2) >= turns2 / 2   # (all but those that would cover a newer one's)


def test_a_phone_and_a_tablet(walk):
    """At 390 px by touch nothing scrolls the page sideways and no control of a window's row is outside the dialog; a tap on a
    search result puts it on."""
    out, _ = walk
    assert max(out["phone"]["wide"]) <= 0 and out["tablet"] <= 0
    assert out["phone"]["on"] == ["adr", "zigzag", "macross", "squeeze", "swing"] and out["phone"]["rows"] == 0
    left, right, wide = out["menu"]
    assert 0 <= left and right <= wide   # the Studies menu, upright: whole (it ended 204 px past the edge)


@pytest.fixture(scope="module")
def ways(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("indmorefile")
    with _sim_server(tmp / "data") as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("ind_more_broken.js")), str(port), os.environ.get("IND_MORE_SHOTS") or ""],
                           capture_output=True, text=True, timeout=400, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    return out


@pytest.mark.parametrize("way", ["whole", "missing", "throws", "halfway", "fails"])
def test_the_chart_goes_on_without_the_indicators_drawing_file(ways, way):
    """web/indmore.js not there, broken as it loads or half way, and each of its functions failing: the candles and the lines are
    drawn, go on with the trades and are drawn again when scrolled, and the legend, the Studies menu and a dialog's rows are
    the whole page's; every other file's part is there."""
    o, whole = ways[way], ways["whole"]
    assert "error" not in o and "error" not in whole, (o.get("error"), whole.get("error"))
    assert set(o["errors"]) == ({"broken on purpose"} if way in ("throws", "halfway") else set())   # its own, nothing that follows from it
    for look in (o["first"], o["later"]):
        assert look["made"] == ["swing", "zigzag", "adr", "pivots", "supertrend", "ema"] and look["ema"] > 0
        assert [s.split(" ")[0] for s in look["legend"]] == [s.split(" ")[0] for s in whole["first"]["legend"]]
    assert o["later"]["trades"] != o["first"]["trades"] and o["drawnTo"][0] == pytest.approx(o["drawnTo"][1])
    assert min(o["paint"].values()) > 100 and min(o["scrolled"].values()) > 100
    assert o["rows"] == whole["rows"] and o["studies"] == whole["studies"] > 0 and o["parts"] == whole["parts"]
    if way == "fails":   # every one was called and failed, each said once (the page loads twice at most)
        assert set(o["failed"]) == {"why", "awayNote", "away", "dirTags", "drawTurns", "names", "room", "unitMove"}
        said = [s.split(" ")[1] for s in o["said"]]
        assert max(map(said.count, said)) <= 2 and set(said) == set(o["failed"])
    else:
        assert o["said"] == [] and o["failed"] is None
