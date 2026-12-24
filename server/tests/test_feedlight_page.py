"""The feed light in the page itself: Chrome through Playwright (feedlight_page.js) on a server that hears a NinjaTrader add-on
of the test's own, on a PC, a tablet, a phone and a layout of two charts. FEEDLIGHT_SHOTS: a folder for screenshots
(none are taken without it). The seconds are checked with room for a busy machine; test_feedlight.py and
test_feedlight_web.py check them to the second."""
import json
import os
import re
import socket
import subprocess
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from chartsrv import feedlight, sessions
from chartsrv.models import Bar
from chartsrv.store import Store
from test_plus_price import _playwright, _sim_server

MIN, SYMS = 60_000, {"ES": (7400, 0.25), "NQ": (27900, 0.25), "CL": (84, 0.01), "GC": (3615, 0.1), "MES": (7400, 0.25), "MNQ": (27900, 0.25)}
STOPPED = r"ES stopped \d\d:\d\d:\d\d CT, \d:\d\d ago"
# the server's clock in regular hours whatever the test's own is (as conftest's in_session), in its worker processes too
SITE = """import os, time
_real = time.time
time.time = lambda: _real() + {shift}
if not os.path.exists({pid!r}):
    open({pid!r}, "w").write(str(os.getpid()))
"""


def in_session() -> float:
    """Seconds from now to the latest weekday's 10:30 CT, no holiday nor the day after one."""
    cfg = json.loads((Path(__file__).resolve().parents[2] / "config" / "holidays.json").read_text())
    off, now = {date.fromisoformat(d["date"]) for d in cfg.get("days", [])}, time.time()
    day = datetime.fromtimestamp(now, sessions.CT).date()
    while True:
        at = datetime(day.year, day.month, day.day, 10, 30, tzinfo=sessions.CT).timestamp()
        if at <= now and day.weekday() < 5 and day not in off and day - timedelta(days=1) not in off:
            return at - now
        day -= timedelta(days=1)


def seed(path: Path, now: int):
    """Two days of 1-minute bars to now, and what the light learned of quiet spells: 4 s at every half hour, so 15 s is the limit."""
    st = Store(path)
    with st.db:
        st.db.execute("DELETE FROM bars_1m")   # (_sim_server's own)
    for k, (px, tick) in enumerate(SYMS.values()):
        bars, p, r = [], px, lambda x, t=tick: round(round(x / t) * t, 2)
        for i, t in enumerate(range(now // MIN * MIN - 2 * 1440 * MIN, now // MIN * MIN, MIN)):
            if not sessions.is_open(t):
                continue
            o = p
            p = px + tick * (((i * 7 + k) % 41) - 20)
            bars.append(Bar(t, r(o), r(max(o, p) + 2 * tick), r(min(o, p) - 2 * tick), r(p), 100 + i % 300, 50, 50, 20))
        st.insert_bars_if_missing(list(SYMS)[k], bars)
    st.set_setting("contracts", {s: f"{s} 03-27" for s in SYMS})
    st.set_setting(feedlight.KNOWN, {s: {f"2026-12-{d:02d}": [4000] * feedlight.SLOTS for d in range(1, 18)} for s in SYMS})
    st.close()


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("feedlight")
    shots = os.environ.get("FEEDLIGHT_SHOTS", "")
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
    shift, pid = in_session(), tmp / "pid"
    (tmp / "site").mkdir()
    (tmp / "site" / "sitecustomize.py").write_text(SITE.format(shift=shift, pid=str(pid)))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        nt = s.getsockname()[1]
    with _sim_server(tmp / "data", {"CHART_FEED": "ninjatrader", "CHART_QUOTES_FEED": "none", "CHART_NT_PORT": str(nt), "PYTHONPATH": str(tmp / "site")}) as port:
        seed(tmp / "data" / "chart.db", int((time.time() + shift) * 1000))
        r = subprocess.run(["node", str(Path(__file__).with_name("feedlight_page.js")), str(port), str(nt), pid.read_text(), str(round(shift * 1000)), shots],
                           capture_output=True, text=True, timeout=400, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    (tmp / "out.json").write_text(json.dumps(out, indent=1))
    if "skip" in out:
        pytest.skip(out["skip"])
    log = [x for x in (tmp / "data" / "server.log").read_text(errors="replace").splitlines() if "Traceback" in x or "feed light" in x]
    return out, log


def _inside(a: dict, wide: float):
    """The strip whole inside the price pane, left of the price axis, its words and its ✕ free to be clicked; the ✕ at least `wide` px."""
    (l, t, r, b), (wl, wt, wr, _), x = a["strip"], a["wrap"], a["x"]
    assert wl <= l and wt <= t and r <= wr - a["axis"] - 4 and a["free"] == {"x": True, "w": True}, a
    assert a["touch"][0] >= wide and (wide < 40 or a["touch"][1] >= 38) and x[2] <= r, a


def test_no_errors(walk):
    out, log = walk
    assert not out.get("error"), out["error"]
    assert out["errors"] == [] and log == []


def test_all_is_well(walk):
    ok = walk[0]["ok"]
    for p in ("pc", "phone", "layout"):
        assert (ok[p]["dot"], ok[p]["title"], ok[p]["strip"], ok[p]["tag"]) == ("fl-ok", "ES: trades arriving (NinjaTrader)", "", ""), p
    assert ok["pc"]["label"].startswith("ES: trades arriving") and "Connections" in ok["pc"]["label"]
    assert ok["tag"] == ["as it is", "as it is"] and ok["pc"]["detail"] == {"dim": False, "of": "ES1!", "says": "Live (NinjaTrader)"}
    assert not ok["pc"]["header"] and ok["pc"]["rows"] == {"ES": [False], "NQ": [False], "SPY": [False]}


def test_prices_cut_off_on_every_device(walk):
    """NinjaTrader's data connection lost, its add-on alive: red in 10 to 13 s, the strip with its seconds going up, the
    last price's tag and the countdown grey, the header, its rows and the details panel dim, a free source's row not."""
    out = walk[0]
    n = out["nodata"]
    assert all(9 < s < 30 for s in out["took"]["nodata"]), out["took"]
    assert all(n[p]["dot"] == "fl-red" and n[p]["tag"] == "#454d50" and n[p]["header"] for p in ("pc", "phone", "ipad"))
    assert re.fullmatch(STOPPED + " · NinjaTrader sends no prices", n["pc"]["strip"]) and n["pc"]["title"].endswith(": NinjaTrader is connected but sends no prices")
    assert re.fullmatch(STOPPED, n["phone"]["strip"]) and re.fullmatch(STOPPED, n["ipad"]["strip"])   # the part that matters
    assert n["later"][:20] == n["pc"]["strip"][:20] and n["later"] != n["pc"]["strip"]
    assert n["tag"] == n["phoneTag"] == ["grey", "grey"]
    assert n["pc"]["rows"] == {"ES": [True], "NQ": [True], "SPY": [False]}
    assert n["pc"]["detail"] == {"dim": True, "of": "ES1!", "says": "Stopped (NinjaTrader)"}


def test_where_the_strip_stands(walk):
    """Inside the chart, never over the axis; on the iPad clear of the legend; on the PC over the axis' "+", so that ✕ gets the click."""
    out = walk[0]
    at = out["nodata"]["at"]
    _inside(at["pc"], 20)
    _inside(at["phone"], 40)
    _inside(at["ipad"], 40)
    assert at["pc"]["legend"] + 8 <= at["pc"]["strip"][0] and at["ipad"]["legend"] + 8 <= at["ipad"]["strip"][0]
    assert out["plus"] == {"shown": True, "at": [True, True, True]}


def test_on_a_phone_the_table_and_the_legend_stay_free(walk):
    """The strip stands under both: a tap on the AMT tab opens the table, one on "6 studies" the legend, with the other one open too."""
    out = walk[0]
    shut, amt, fold = out["nodata"]["at"]["phone"], out["phone"]["amt"], out["phone"]["fold"]
    assert shut["amt"]["pill"] and all(shut["amt"]["free"]) and shut["fold"] and shut["strip"][1] >= shut["amt"]["box"][3]
    assert amt["at"]["amt"]["rows"] > 0 and amt["at"]["fold"] and all(amt["at"]["amt"]["free"]) and out["phone"]["folded"] == 0
    assert fold["legend"] > 0 and all(fold["at"]["amt"]["free"])
    for a in (amt["at"], fold["at"], out["quiet"]["phone"]):
        _inside(a, 40)
    assert amt["at"]["strip"][1] >= amt["at"]["amt"]["box"][3]


def test_the_phones_other_pages_carry_the_mark(walk):
    m = walk[0]["phone"]["mark"]
    assert m == {"mark": "rgb(229, 83, 75)", "header": False}


def test_connections_says_it_first(walk):
    """The strip tapped, the dot clicked: the dot's own sentence, the list open, the feed's trouble said once."""
    out = walk[0]
    for c in (out["phone"]["conns"], out["conns"]):
        assert c["shown"] and c["open"] and c["dot"] == "dot fl-red" and c["wide"] <= 0 and c["clock"] == ""
        assert c["card"][0] == "warn" and c["card"][1].startswith("Add-on connected, but NinjaTrader sends no prices · last trade "), c["card"]   # its card below agrees
        assert re.fullmatch(STOPPED + ": NinjaTrader is connected but sends no prices", c["first"])
        assert c["sum"] == "Prices now: 0 of 6 arriving" and re.fullmatch(r"NinjaTrader is connected but sends no prices: nothing since [\d:]+ CT", c["down"])
        assert len(c["rows"]) == 6 and all(re.fullmatch(r"red\|\w+\|\|last [\d:]+ CT", r) for r in c["rows"])
        assert "from 17 or more of its last 20 sessions" in c["set"]
    q = out["quietConns"]
    assert q["first"].startswith("ES: no trades for 0:") and q["sum"] == "Prices now: 5 of 6 arriving" and q["down"] == ""
    assert re.fullmatch(r"amber\|ES\|no trades for 0:\d\d\|last [\d:]+ CT · amber after 0:15", q["rows"][0]) and q["rows"][1].startswith("ok|NQ|arriving|last ")


def test_connections_on_a_small_screen(walk):
    """14 futures on a phone, 6 on one turned on its side: every row, the two choices and every list below them can be scrolled
    to and tapped, and the lists drawn again leave it where it was."""
    for r, n in zip(walk[0]["reach"], (14, 6), strict=True):
        assert r["rows"] == n and r["last"] and r["select"] and r["first"] and len(r["lists"]) >= 5 and all(r["lists"]) and r["kept"], r


def test_the_strip_under_a_drawings_toolbar(walk):
    """A drawing selected on the iPad: its toolbar comes where the strip stands, which goes under it, and up again after."""
    sel, off = walk[0]["toolbar"]
    _inside(sel["at"], 40)
    assert sel["bar"] and sel["bar"][3] <= sel["at"]["strip"][1] <= sel["bar"][3] + 8, sel
    assert off["bar"] is None and off["at"]["strip"] == walk[0]["nodata"]["at"]["ipad"]["strip"], off


def test_a_chart_loading_over_a_weak_line(walk):
    """A phone reconnects at 9 kbit/s: longer than the light waits for a dead line, and never red nor cut: one connection, and
    the chart's bars come over it."""
    r = walk[0]["slow"]
    assert r.get("got") and r["took"] > 15 and r["sockets"] == 1 and set(r["dots"]) <= {"ok", "grey", "slow"}, r


def test_put_away_and_a_free_data_tab(walk):
    """✕ holds over a tab of another symbol and back; the dot and the grey price stay. A free source is never said to have stopped."""
    out = walk[0]
    assert out["away"] == ["", "", "fl-red", "#454d50"]
    assert re.fullmatch(r"SPY: last price \d\d:\d\d:\d\d CT \(Alpaca \(IEX\)\)", out["spy"]["title"]) and (out["spy"]["dot"], out["spy"]["strip"], out["spy"]["tag"]) == ("fl-slow", "", "")
    assert out["spyFirst"]["first"] == out["spy"]["title"] and out["spyFirst"]["dot"] == "dot fl-slow"


def test_prices_again(walk):
    """All of it gone by itself with the first trades, and the next stop shows the strip again."""
    out = walk[0]
    assert all(s < 10 for s in out["took"]["ok"]), out["took"]
    a = out["again"]["pc"]
    assert (a["dot"], a["strip"], a["tag"], a["header"]) == ("fl-ok", "", "", False) and out["again"]["tag"] == ["as it is", "as it is"]
    assert a["rows"] == {"ES": [False], "NQ": [False], "SPY": [False]} and a["detail"]["says"] == "Live (NinjaTrader)" and not a["detail"]["dim"]
    assert all(4.5 < s < 20 for s in out["took"]["gone"]), out["took"]
    assert re.fullmatch(STOPPED + " · NinjaTrader is not connected", out["gone"]["pc"]["strip"]) and out["gone"]["tag"] == ["grey", "grey"]


def test_the_add_on_back_without_a_trade(walk):
    """Its return changes only the words: the price stays grey until the first trade."""
    out = walk[0]
    b = out["back"]["pc"]
    assert out["took"]["back"] < 10 and out["took"]["ok2"] < 10
    assert b["dot"] == "fl-amber" and re.fullmatch(STOPPED + " · NinjaTrader is back, no trade yet", b["strip"])
    assert b["tag"] == "#454d50" and out["back"]["tag"] == ["grey", "grey"] and b["detail"]["says"] == "Stopped (NinjaTrader)"


def test_one_market_quiet(walk):
    """ES alone: amber at its learned limit of 15 s, never "stopped"; the watchlist's rows stay bright (NinjaTrader quotes it still)."""
    out = walk[0]
    q = out["quiet"]["pc"]
    assert 14 < out["took"]["quiet"] < 35
    assert q["dot"] == "fl-amber" and re.fullmatch(r"ES: no trades for 0:\d\d · other markets are trading", q["strip"]) and q["tag"] == "#454d50"
    assert q["rows"] == {"ES": [False], "NQ": [False], "SPY": [False]} and q["detail"]["says"] == "Live (NinjaTrader)"
    assert out["stripOff"]["strip"] == "" and out["stripOff"]["tag"] == "#454d50" and out["stripOff"]["dot"] == "fl-amber"   # switched off on the PC: the phone hears
    assert out["times4"] == "4" and out["focus"] == ["strip", "strip", "times"]


def test_a_layout_of_two(walk):
    """Each chart its own strip; the one dot the worst of them, with a line for each that is not all right; one ✕ for both."""
    out = walk[0]
    g = out["layGone"]
    assert g["page"]["dot"] == "fl-red" and [x.split()[0] for x in g["page"]["title"].split("\n")] == ["ES", "NQ"] and g["page"]["strip"] == ""
    assert [c["strip"].split()[0] for c in g["cells"]] == ["ES", "NQ"]
    for a in out["layFold"]:   # the AMT table folded to its title row: the strip under it
        _inside(a, 20)
        assert a["amt"]["rows"] == 0 and a["amt"]["free"] == [True] * 3 and a["strip"][1] >= a["amt"]["box"][3]
    assert out["layOpened"] > 0
    assert [c["strip"] for c in out["layAway"]["cells"]] == ["", ""] and out["layAway"]["page"]["dot"] == "fl-red"
    assert [c["strip"] for c in out["back"]["layout"]["cells"]] == ["", ""]   # the same feed, still without a trade: still away
    q = out["quiet"]["layout"]
    assert q["page"]["dot"] == "fl-amber" and q["page"]["title"].startswith("ES: no trades for") and "\n" not in q["page"]["title"]
    assert [c["dot"] for c in q["cells"]] == ["fl-amber", "fl-ok"] and q["cells"][1]["strip"] == ""


def test_a_replay(walk):
    r = walk[0]["replay"]["pc"]
    assert (r["dot"], r["title"], r["strip"], r["tag"]) == ("fl-replay", "Replay: stored bars, not the market now", "", "")


def test_a_wake_on_dead_connections(walk):
    """A tablet, and a layout of two (three connections): grey at once, one new connection each, and what holds now in 4 to 6 s."""
    w = walk[0]["wake"]
    for k, n in (("ipad", 1), ("layout", 3)):
        assert (w[k]["dead"], w[k]["whileHidden"], w[k]["first"], w[k]["opened"]) == (n, 0, "fl-grey", n) and 3.5 < w[k]["took"] < 25, w
    assert w["layout"]["after"] == ["fl-red"] * 2 and w["ipad"]["after"][0] in ("fl-amber", "fl-ok"), w   # no prices then; ES quiet, or trading again


def test_the_server_hangs(walk):
    out = walk[0]
    assert all(4.5 < s < 25 for s in out["took"]["server"]), out["took"]
    s = out["server"]
    assert re.fullmatch(r"No answer from the server since \d\d:\d\d:\d\d CT · trying again", s["pc"]["strip"]) and s["pc"]["rows"]["ES"] == [True] and s["pc"]["tag"] == "#454d50"
    _inside(s["phone"], 40)   # two lines there
    assert out["serverBack"]["dot"] == "fl-ok" and out["serverBack"]["strip"] == ""
