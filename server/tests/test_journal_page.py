"""The Journal in the page itself: Chrome through Playwright (journal_page.js) on a server with two months of ES and NQ
minutes, the daily levels it kept, some 120 trades on three accounts and a few practice trades. The tab, the full view, the
trade sheet, the trade drawn on the chart (in a replay too), a second page hearing what the first saved, the CSV file; on a
PC, a tablet and a phone. JOURNAL_SHOTS: where the screenshots go (default: the test's folder)."""
import json
import os
import random
import subprocess
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from chartsrv import journal_notes, sessions
from chartsrv.models import Bar
from chartsrv.store import Store
from test_journal_practice import TABLE
from test_plus_price import _playwright, _sim_server

MIN = 60_000
XSS = '<img src=x onerror="window.__xss=1"> waited for the second test of the level'


def _ct(d: date, h: int, m: int = 0) -> int:
    return int(datetime(d.year, d.month, d.day, h, m, tzinfo=sessions.CT).timestamp() * 1000)


def seed(path: Path, now: int, days: int = 62, seed_: int = 7) -> dict:
    """The database of the walk, up to `now` (ms). Returns what was put in, for the page's checks."""
    rng, st = random.Random(seed_), Store(path)
    with st.db:
        st.db.execute("DELETE FROM bars_1m")   # (_sim_server's own: a Monday at 6800)
    today = (sessions.to_ct(now) + timedelta(hours=7)).date()
    dates = [d for i in range(days, -1, -1) if (d := today - timedelta(days=i)).weekday() < 5]
    px, closes, fills, prior, n = {"ES": 6900.0, "NQ": 25000.0}, {}, [], None, [0]

    def fill(ts, acct, sym, side, qty, price):
        n[0] += 1
        fills.append({"account": acct, "symbol": sym, "contract": f"{sym} 03-27", "ts": ts, "price": price, "qty": qty, "side": side,
                      "point_value": 50.0 if sym == "ES" else 20.0, "commission": round(2.04 * qty, 2), "exec_id": f"e{n[0]:05d}", "order_id": f"o{n[0]}", "name": "Entry"})
    for k, d in enumerate(dates):
        a = sessions.day_open(d)
        for sym, step in (("ES", 1.2), ("NQ", 6.0)):
            rows, c = [], px[sym]
            for i in range(1380):
                t = a + i * MIN
                if t > now:
                    break
                o, busy = c, 1.7 if 15.5 <= i / 60 < 18 else 1.0 if i / 60 >= 15.5 else 0.6
                c = round((o + rng.gauss(0, step * busy)) * 4) / 4
                rows.append(Bar(t=t, o=o, h=max(o, c) + rng.randint(0, 3) * .25, l=min(o, c) - rng.randint(0, 3) * .25, c=c, v=rng.randint(40, 900)))
                closes[(sym, t)] = c
            px[sym] = c
            st.insert_bars_if_missing(sym, rows)
            if sym == "ES":
                es = rows
        t815 = _ct(d, 8, 15)
        if t815 > now:
            continue
        at = closes[("ES", t815 - MIN)]
        lines = [round((at + 18.5 * j + rng.uniform(-3, 3)) * 4) / 4 for j in range(3, -4, -1)]
        for p in prior or ():   # one near a prior day's high, low or close is put on it
            j = min(range(7), key=lambda j: abs(lines[j] - p))
            if abs(lines[j] - p) < 8:
                lines[j] = p
        lines.sort(reverse=True)
        rth = [b for b in es if _ct(d, 8, 30) <= b.t < _ct(d, 15)]
        if k not in (20, 21, 33):   # three days with none kept
            rows = [["PIVOT", lines[3], 0]] + [[f"RES{i}", x, -1] for i, x in enumerate(lines[2::-1], 1)] + [[f"SUPP{i}", x, 1] for i, x in enumerate(lines[4:], 1)]
            st.db.execute("INSERT INTO levels_kept VALUES (?,?,?,?,?,?)", ("ES", d.isoformat(), t815, "link", "levels", json.dumps(rows)))
        prior = (max(b.h for b in rth), min(b.l for b in rth), rth[-1].c) if len(rth) > 300 else prior
        i, took = 5, 0
        while i < len(rth) - 40 and took < 4:
            b, hit = rth[i], next((x for x in lines if rth[i].l <= x <= rth[i].h), None)
            if hit is not None and rng.random() < .5 or rng.random() < .006:
                j, held = i + rng.randint(1, 3), rng.choice((2, 4, 7, 11, 18, 30))
                came = 1 if rth[max(0, i - 6)].c > (hit or b.c) else -1
                side = came if rng.random() < .7 else -came
                e, x, qty = rth[j], rth[j + held], rng.choice((1, 1, 2, 3))
                off = rng.randint(2_000, 50_000)
                acct = "Live-1"
                fill(e.t + off, acct, "ES", side, qty, e.c)
                if qty > 1 and held > 4:   # scaled out
                    fill(rth[j + 3].t + off, acct, "ES", -side, 1, rth[j + 3].c)
                    fill(x.t + off, acct, "ES", -side, qty - 1, x.c)
                else:
                    fill(x.t + off, acct, "ES", -side, qty, x.c)
                if rng.random() < .45:   # the same decision on a second account
                    fill(e.t + off + 700, "Sim101", "ES", side, 1, e.c)
                    fill(x.t + off + 700, "Sim101", "ES", -side, 1, x.c)
                i, took = j + held + 5, took + 1
            i += 1
        if k % 4 == 1 and (sessions.day_open(d) + 1000 * MIN) < now:
            t = _ct(d, 9, rng.randint(0, 50))
            fill(t + 4000, "Algo-2", "NQ", 1, 1, closes[("NQ", t)])
            fill(t + 9 * MIN + 4000, "Algo-2", "NQ", -1, 1, closes[("NQ", t + 9 * MIN)])
    for f in fills:
        st.add_fill(f)
    trades = {}
    for f in fills:
        if f["account"] == "Live-1":
            trades.setdefault(f["ts"], f)
    first = [f for i, f in enumerate(x for x in fills if x["account"] == "Live-1") if i % 5 == 0]
    from chartsrv import journal
    live = [t for t in journal.trades(fills) if t["account"] == "Live-1"]
    for i, t in enumerate(live[:-4]):
        tags = [["Planned"], ["Not planned", "Chased"], ["Planned", "A+"], [], ["Early exit"], ["News"]][rng.randrange(6)]
        note = XSS if i == len(live) - 6 else "Second test of the level, delta turned first." if i % 9 == 0 else ""
        if tags or note:
            journal_notes.save(st, "live", {"account": t["account"], "key": t["key"], "contract": t["contract"], "side": 1 if t["side"] == "long" else -1,
                                            "entry_ts": t["entry_ts"], "ids": t["ids"], "tags": tags, "note": note})
    assert first and trades
    db, run, k = st.db, 0, 0
    db.execute(TABLE)
    for back, acct, mark in ((9, "Practice", ""), (9, "Practice", ""), (5, "Practice", ""), (1, "Practice", ""), (0, "Practice", ""), (0, "Practice (seen)", "seen before")):
        run += 1
        d = dates[8 + run]
        for j in range(3):
            t, side = _ct(d, 9, 5 + 20 * j), rng.choice((1, -1))
            made = now - back * 86_400_000 - (90 - run * 5 - j) * MIN
            for ts, s in ((t + 5_000, side), (t + 11 * MIN + 5_000, -side)):
                k += 1
                db.execute(f"INSERT INTO practice_fills VALUES ({','.join('?' * 20)})", (acct, "ES", f"ES #{run}", ts, closes[("ES", ts - ts % MIN)], 1, s, 50.0, 2.87, f"P{run:06d}-{k:05d}",
                                                                                          "o", "Buy market", 1, run, j + 1, "trade", 0, mark if s == side else "", made, made + (1000 if s != side else 0)))
    db.commit()
    last = live[-1]
    st.close()
    return {"trades": len(journal.trades(fills)), "live": len(live), "last": {"entry_ts": last["entry_ts"], "exit_ts": last["exit_ts"], "entry": last["entry"], "exit": last["exit"]}}


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("journal")
    shots = Path(os.environ.get("JOURNAL_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    with _sim_server(tmp / "data", {"CHART_FEED": "none", "CHART_QUOTES_FEED": "none"}) as port:
        put = seed(tmp / "data" / "chart.db", int(time.time() * 1000))
        r = subprocess.run(["node", str(Path(__file__).with_name("journal_page.js")), str(port), str(shots), json.dumps(put)],
                           capture_output=True, text=True, timeout=900, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    return out, put, shots


def _whole(wide):
    """Nothing is wider than the screen: the page, the full view, an open sheet."""
    assert all(x <= 0 for x in wide), wide


def _drawn(d, exit_too=True):
    """The trade as drawn: a ring at the entry's price and one at the exit's, its level at its own, the entry in view."""
    w = d["want"]
    assert sorted(d["rings"]) == pytest.approx(sorted({w["entry"], w["exit"]} if exit_too else {w["entry"]}), abs=0.2), d
    if w["level"] is not None:
        assert any(abs(y - w["level"]) <= 0.2 for y in d["level"]), d
        assert any(t.startswith(f"{d['mark']['level']['name']} {d['mark']['level']['price']:.2f} · ") for t in d["texts"]), d["texts"]
    assert d["seen"] and d["row"]


def test_no_page_errors(walk):
    assert walk[0]["errors"] == []


def test_the_tab_and_its_accounts(walk):
    """Every trade at first; an account left out is said, and the menu stays open; the choice is the server's, so it is there
    after a reload."""
    out, put, _ = walk
    t, left, one = out["tab"], out["left"], out["one"]
    assert t["n"] == t["total"] == put["trades"] and t["rows"] == min(300, put["trades"]) and t["days"] == "day"
    assert t["line"].startswith("3 accounts together: Algo-2 (") and f"Live-1 ({put['live']})" in t["line"]
    _whole(t["wide"])
    assert 80 < out["laptop"]["row"] <= out["laptop"]["room"] + 1, out["laptop"]   # 1366 x 768: a trade without scrolling
    assert left["menu"] and left["saved"]["live"] == ["Algo-2", "Live-1"] and left["line"] == f"Left out: Sim101 ({put['trades'] - left['n']})"
    assert one["n"] == put["live"] and one["button"] == "Live-1" and out["menuShut"]
    assert out["kept"]["n"] == put["live"]


def test_the_full_view_filters_by_a_click(walk):
    """A group's row filters everything to it, its card still shows the others with their numbers, a second one adds; a day's
    bar does the same; Clear goes back."""
    out, put, _ = walk
    f, a, b = out["full"], out["r0900"], out["r0930"]
    assert f["n"] == put["live"] and f["cols"] == 2
    assert f["cards"][:6] == ["Fade or with the break", "By level", "On a prior-day level", "Fade or with the break, on a prior-day level or not", "Which prior-day level", "Distance to the level"] or set(
        ["Fade or with the break", "By level", "On a prior-day level", "Time of day (entry, CT)", "Day of week", "Long or short", "How long it was held", "Size", "Tag"]) <= set(f["cards"])
    assert "Account" not in f["cards"] and "Symbol" not in f["cards"]   # one account, one symbol: nothing to compare
    _whole(f["wide"])
    one = out["one0900"]
    assert (one["n"], one["net"], one["chips"]) == (a["n"], a["net"], ["tod:0900"]) and a["n"] > 0 and b["n"] > 0
    assert one["other"]["n"] == b["n"] and one["other"]["off"] and one["me"]["on"]
    assert out["two"]["n"] == a["n"] + b["n"] and out["two"]["net"] == pytest.approx(a["net"] + b["net"], abs=0.011)
    day = out["day"]
    assert out["dayRead"][0].startswith(f"{out['dayRead'][1]} · ") and f"· {day['bar']['trades']} trade" in out["dayRead"][0]
    assert day["n"] == day["bar"]["trades"] and f"day:{day['bar']['id']}" in day["chips"]
    assert out["jump"] and out["cleared"]["n"] == put["live"] and out["cleared"]["chips"] == [] and out["quick"]


def test_a_trade_s_sheet_tags_by_tap_and_arrow(walk):
    """The picture has its bars; three trades tagged with a tap and → each, a note on the last: another page hears it, and it
    is all there after a reload. A note that looks like HTML is text."""
    out = walk[0]
    s, tagged = out["sheet"], out["tagged"]
    assert s["bars"] >= 30 and s["ink"] > 0.02 and s["text"].startswith(("At the touch of ", "After the reaction at ")) and s["tags"] == []
    assert tagged["now"]["id"] == tagged["first"]["ids"][2] and tagged["now"]["note"] == "typed here" and tagged["now"]["status"] == "Saved"
    want = [[[*had, "Held too long"], note] for had, note in zip(tagged["first"]["had"], ("", "", "typed here"))]
    for got in (out["heard"], out["again"]):
        assert [sorted(t) for t, _ in got] == [sorted(t) for t, _ in want] and got[2][1] == "typed here"
    assert out["xss"]["ran"] is None and out["xss"]["images"] == 0 and out["xss"]["note"].startswith("<img src=x")
    assert out["esc"] == [True, True]


def test_a_trade_on_the_chart_and_back(walk):
    """Show on chart closes the view, goes there and draws the trade with its own level; ↩ opens the same trade over the same
    filters at the same place; Esc takes the drawing off. In the tab a second click on the row does."""
    out = walk[0]
    assert out["chart"]["shut"] and out["chart"]["mark"]["level"] and out["chart"]["row"].startswith("Trade: long ")
    _drawn(out["chart"])
    b = out["back"]
    assert b["same"] and b["full"] and b["chips"] == ["side:long"] and b["off"] <= 40, b
    assert out["stillDrawn"] and out["takenOff"] == [None, True] and out["rowOn"] and out["rowOff"] is None
    assert out["rowDouble"]                                                # a double click is one


def test_a_drawn_trade_stays_in_view_and_its_row_goes_back_to_it(walk):
    """Another timeframe keeps it on the screen; when it is off the screen its row goes to it, and only then takes it off."""
    out = walk[0]
    assert out["frames"] == [True, True, True] and out["rowBack"] and out["rowBackOff"] is None


def test_the_drawn_trade_s_row_is_never_under_the_dashboard(walk):
    """A tablet upright: the Toolkit's dashboard lay over ↩ and ✕, and a tap on them folded it."""
    u = walk[0]["upright"]
    assert u["dash"] == [True, True] and not u["over"] and u["hit"] == [True, True] and u["off"]


def test_the_settings(walk):
    """A distance changes the match at once; one that does not fit the others is refused with the reason, and the field shows
    what holds; a tag renamed is renamed on every trade."""
    out = walk[0]
    assert "ES now: an average day of " in out["eg"] and out["touch6"]["n"] > out["touch0"]["n"]
    assert out["refused"][0] and out["refused"][1] == "10"
    assert all("Overstayed" in t and "Held too long" not in t for t in out["renamed"])


def test_the_csv_file(walk):
    c = walk[0]["csv"]
    assert c["name"].startswith("journal_") and c["name"].endswith(".csv") and c["bom"] and c["lines"] == c["total"] and c["xss"]


def test_practice_and_a_replay(walk):
    """Practice apart, the days already seen left out unless asked for; a practice trade drawn, and in a replay that has not
    got to its exit, no exit and no result."""
    out = walk[0]
    p, seen = out["practice"], out["seen"]
    assert p["n"] == 15 and p["badge"] and p["range"] == "all" and p["line"].startswith("Left out: 3 trades on days already seen, ")
    assert seen["n"] == 3 and "With 3 trades on days you had already seen" in seen["line"]
    assert out["badge"][0] == out["badge"][1] == ["rgb(21, 12, 36)", "rgb(179, 136, 255)"]   # dark on purple, in the full view too
    _drawn(out["practiceChart"])
    assert out["practiceChart"]["row"].startswith("Practice trade: ") and "$" in out["practiceChart"]["row"]
    _drawn(out["replay"], exit_too=False)
    assert "$" not in out["replay"]["row"] and out["replayLater"]


def test_in_a_layout_the_active_chart_draws_it(walk):
    """Only that chart, with no ↩ there: the Journal beside the charts never left."""
    r = walk[0]["layout"]
    assert sorted(r["marks"], key=str) == [None, {"back": False, "row": True}] and r["page"] is None
    _drawn(r["drawn"])


@pytest.mark.parametrize("name", ["ipad", "phone"])
def test_by_touch(walk, name):
    """A tablet and a phone: nothing wider than the screen, every control 36 px high for a finger, a trade opened, drawn on the
    chart and come back to."""
    r = walk[0][name]
    for w in r["wide"]:
        _whole(w)
    assert r["tapCurve"] == [] and r["rowOpens"] == ("sheet" if name == "phone" else "chart")
    assert r["group"]["n"] == r["group"]["n0"] > 0 and r["group"]["chips"] == ["side:short"]
    assert r["sheet"]["bars"] >= 1 and r["small"] == [] and r["back"]
    _drawn(r["chart"])
    assert r["chart"]["side"] is (name == "ipad")   # a phone goes to the chart
    if name == "phone":
        assert r["side"]["chips"] == ["side:short"]
