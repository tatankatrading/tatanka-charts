"""Jigsaw's trades in the page itself: Chrome through Playwright (jigsaw_page.js) on a server with a Documents folder of made-up
logs, ES minutes they fit, and two accounts of NinjaTrader's. The first run, the card on other days, problems and questions,
an MES trade on the ES chart, a new line written while the chart is open, the log taken away; on a PC (2000 x 1590), an iPad
and a phone by touch. JIGSAW_SHOTS: where the screenshots go (default: the test's folder)."""
import json
import os
import random
import subprocess
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from jigsaw_made import O, P
from test_plus_price import _playwright, _sim_server

from chartsrv import roll_shift, sessions
from chartsrv.gapfill import ROLLED
from chartsrv.models import Bar
from chartsrv.store import Store

MIN, LIVE, SIM, XSS = 60_000, "LIVE-1@Broker", "SIM-1", "<img src=x onerror=window.__xss=1>"


def quarters(day: date) -> list[tuple[int, int]]:
    """The equity index contract charted on a day and the one before it, (year, month)."""
    y, m = day.year, (day.month - 1) // 3 * 3 + 3
    if day > roll_shift.third_friday(y, m) - timedelta(days=9):
        y, m = (y, m + 3) if m < 12 else (y + 1, 3)
    return [(y, m), (y, m - 3) if m > 3 else (y - 1, 12)]


def seed(data: Path, docs: Path, now: int) -> dict:
    """The database and the logs, up to `now`. Returns what the page's walk needs to know, and the lines it writes itself."""
    rng, today = random.Random(4), sessions.to_ct(now).date()
    (year, month), (old_year, old_month) = quarters(today)
    code = lambda sym, y, m: f"{sym}{'FGHJKMNQUVXZ'[m - 1]}{y % 100:02d}"
    mes, old, con = code("MES", year, month), code("MES", old_year, old_month), f"{month:02d}-{year % 100:02d}"
    st, px, close, bars = Store(data / "chart.db"), 6900.0, {}, []
    dates = [d for i in range(50, -2, -1) if (d := today - timedelta(days=i)).weekday() < 5]
    for d in dates:
        a = sessions.day_open(d)
        for i in range(1380):
            if a + i * MIN > now:
                break
            o, px = px, round((px + rng.gauss(0, 1.1)) * 4) / 4
            bars.append(Bar(t=a + i * MIN, o=o, h=max(o, px) + .5, l=min(o, px) - .5, c=px, v=rng.randint(40, 900)))
            close[a + i * MIN] = px
    st.insert_bars_if_missing("ES", bars)
    at = lambda d, h, m, s=0: int(datetime(d.year, d.month, d.day, h, m, s, tzinfo=sessions.CT).timestamp() * 1000)
    logs, n, fills = {}, 100, {LIVE: 0, SIM: 0}
    traded = [d for d in dates if at(d, 11, 30) < now][-30:]

    def trip(lines, d, acct, h, m, side, qty, points, sym=None, shift=0.0):
        """In at h:m, out up to 8 minutes later, a position line after each."""
        nonlocal n
        sym = sym or (mes if d >= traded[-5] else old)   # (the chart rolled that day)
        out = m + rng.randint(2, 8)
        p0, p1 = close[at(d, h, m)] + shift, close[at(d, h, out)] + shift
        for t, sd, p, held in ((f"{h:02d}:{m:02d}:20", side, p0, qty), (f"{h:02d}:{out:02d}:35", -side, p1, 0)):
            n += 1
            word = "Buy" if sd > 0 else "Sell"
            lines += [O(t, n, word, qty, 0, f"{p:.2f}", sym=sym, acct=acct, day=d), O(t, n, word, qty, qty, f"{p:.2f}", sym=sym, acct=acct, day=d),
                      P(t, "" if not held else "Long" if side > 0 else "Short", held, f"{p:.2f}" if held else "", sym=sym, acct=acct, day=d)]
            fills[acct] += 1
    for i, d in enumerate(traded):
        if i == 12:
            continue   # no log that day
        lines = logs.setdefault(d, [])
        if i == 17:
            lines.append(O("09:00:00", 1, "Buy", 1, 0, "6900.00", sym=mes, acct=LIVE, day=d))   # a log without a fill
            continue
        for h, m in [(9, 31), (9, 45), (10, 5), (10, 25), (10, 40)][:rng.randint(1, 5)]:
            trip(lines, d, LIVE, h, m, rng.choice((1, -1)), rng.randint(1, 5), 0)
        if i % 3 == 0:
            trip(lines, d, SIM, 11, 2, 1, 2, 0)
    trip(logs[traded[-3]], traded[-3], LIVE, 11, 10, 1, 3, 0, sym=old, shift=-52.0)   # the month before, after the chart's roll
    logs[traded[-1]].append(P("11:20:00", "", 0, sym=mes, acct="SIM-2", day=traded[-1]))
    folder = docs / "Jigsaw Trading" / "TradeLogs"
    folder.mkdir(parents=True)
    for d, lines in logs.items():
        (folder / f"Ex {d:%Y_%m_%d}.csv").write_text("\r\n".join(lines) + "\r\n", newline="")
    st.set_setting("contracts", {"ES": f"ES {con}"})
    st.set_setting(ROLLED, {"ES": at(traded[-5], 0, 0)})
    # NinjaTrader's: a simulated account, and one whose fills are in the log's Copy-9 as well (its lines come later)
    d, twin, k = traded[-2], [], 0
    for h, m, side in [(12 + i // 6, i % 6 * 10, 1 if i % 2 == 0 else -1) for i in range(24)]:
        k += 1
        p = close[at(d, h, m)]
        st.add_fill({"account": "Live-7", "symbol": "MES", "contract": f"MES {con}", "ts": at(d, h, m, 21), "price": p, "qty": 1, "side": side, "point_value": 5.0,
                     "commission": .67, "exec_id": f"n{k}", "order_id": f"o{k}", "name": "Entry"})
        twin.append(O(f"{h:02d}:{m:02d}:20", f"c{k}", "Buy" if side > 0 else "Sell", 1, 1, f"{p:.2f}", sym=mes, acct="Copy-9@Broker", day=d))
    st.add_fill({"account": "Sim101", "symbol": "ES", "contract": f"ES {con}", "ts": at(d, 9, 50), "price": close[at(d, 9, 50)], "qty": 1, "side": 1, "point_value": 50.0,
                 "commission": 2.0, "exec_id": "s1", "order_id": "s1", "name": "Entry"})
    st.close()
    return {"folder": str(folder), "mes": mes, "old": old, "con": con, "last": close[max(close)], "fills": fills, "twin": twin, "twinFile": f"Ex {d:%Y_%m_%d}.csv",
            "traded": [str(d) for d in traded], "xss": XSS}


def walked(tmp: Path, put: dict, docs: Path, name: str) -> dict:
    """The walk on a server of tmp/data and the Documents folder. What each step saw."""
    shots = Path(os.environ.get("JIGSAW_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    with _sim_server(tmp / "data", {"CHART_FEED": "none", "CHART_QUOTES_FEED": "none", "CHART_DOCUMENTS_DIR": str(docs)}) as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("jigsaw_page.js")), str(port), str(shots), json.dumps(put)],
                           capture_output=True, text=True, timeout=900, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    (tmp / f"{name}.json").write_text(json.dumps([out, put], indent=1))
    assert not out.get("error"), out.get("error")
    return out


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("jigsaw")
    (tmp / "data").mkdir()
    put = seed(tmp / "data", tmp / "docs", int(time.time() * 1000))
    return walked(tmp, put, tmp / "docs", "walk"), put


def test_the_card_from_datas_plus_when_the_logs_are_elsewhere(tmp_path):
    if _playwright():
        pytest.skip(_playwright())
    folder = tmp_path / "docs" / "Trading" / "Logs"
    folder.mkdir(parents=True)
    d = sessions.to_ct(int(time.time() * 1000)).date()
    (folder / f"Ex {d:%Y_%m_%d}.csv").write_text(O("00:00:01", 1, "Buy", 1, 1, "6900.00", sym="MESH27", acct=LIVE, day=d) + "\r\n")
    out = walked(tmp_path, {"draft": True, "other": "Trading\\Logs"}, tmp_path / "docs", "draft")
    x = out["draft"]
    assert out["failed"] == [] and out["errors"] == []
    assert x["sim"] == {"off": True, "msg": "Simulator running: Jigsaw is read with a real feed"}
    assert x["line"] is None and "Jigsaw" not in x["foot"]
    assert x["outside"] and x["none"].startswith("That folder: ") and x["small"] == [] and x["wide"] <= 0
    assert [a["name"] for a in x["card"]["accounts"]] == [LIVE] and x["card"]["use"]["off"] is False


def test_every_step_went_through(walk):
    assert walk[0]["failed"] == [] and walk[0]["errors"] == []


def test_the_first_run_asks_which_accounts_count_and_nothing_counts_before(walk):
    out, put = walk
    for x in (out["firstPhone"], out["first"]):
        assert x["line"]["text"] == f"Jigsaw trades found: 3 accounts, {sum(put['fills'].values())} fills" and x["line"]["button"] == "Choose accounts" and x["line"]["calm"]
        c = x["card"]
        assert {a["name"]: a["on"] for a in c["accounts"]} == {LIVE: True, SIM: False, "SIM-2": False}
        assert [a["tags"] for a in c["accounts"] if a["name"] == SIM] == [["simulated"]]
        live = next(a for a in c["accounts"] if a["name"] == LIVE)
        assert live["n"].startswith(f"{put['fills'][LIVE]} fills") and "net" in live["lines"][0]
        assert c["use"] == {"text": "None of them counts until you press this", "off": False} and c["wide"] == [] and c["settings"]
    assert out["first"]["total"] == 13 and LIVE not in out["first"]["fills"]   # (NinjaTrader's own)
    assert out["first"]["none"] == {"text": "Tick the accounts that count", "off": True}
    assert out["firstPhone"]["wide"] <= 0 and out["firstPhone"]["small"] == []


def test_the_card_is_in_front_of_the_journal_it_was_opened_from(walk):
    x = walk[0]["first"]
    assert x["front"] and x["fullFront"] and x["fullStays"] == [True, False]   # (Escape shuts Connections, not the full Journal under it)


def test_use_these_puts_the_trades_in_the_journal(walk):
    out, put = walk
    assert out["first"]["status"] == 200 and out["chosen"]["use"] is None and out["chosen"]["dot"] == "ok"
    assert out["after"]["line"] is None and LIVE in out["after"]["accounts"] and SIM not in out["after"]["accounts"]
    assert out["after"]["total"] > 30 and "Jigsaw" in out["after"]["foot"]


def test_the_full_view_has_both_programs_trades(walk):
    out = walk[0]
    assert out["full"]["accounts"] == [LIVE, "Live-7", "Sim101"] and out["full"]["text"] and out["full"]["wide"] <= 0
    assert out["fullPhone"]["wide"] <= 0
    assert out["sheet"]["picture"] and out["sheet"]["note"] is False   # (the micro's trade, drawn on ES's minutes)


def test_an_mes_trade_shows_on_the_es_chart_and_one_of_the_month_before_does_not(walk):
    out, put = walk
    c = out["chart"]
    assert c["syms"] == ["ES", "MES"] and any(t.startswith("+") and t.endswith(" MES") for t in c["texts"])
    assert len(c["off"]) == 2 and c["note"]["seen"] and c["note"]["tick"]
    assert c["note"]["text"] == f"Not drawn: {c['off'][0]} (2 fills), another month than this chart's."
    assert not any("MES" in t for t in c["without"])
    assert out["show"]["symbol"] == "ES" and out["show"]["seen"] and out["show"]["mark"] and out["show"]["mae"] is not None


def test_a_new_line_is_an_arrow_within_five_seconds(walk):
    assert walk[0]["live"]["ms"] < 5000 and walk[0]["live"]["fill"] == ["MES", 5, 1, LIVE]


def test_what_was_not_understood_is_said_shown_and_seen(walk):
    x = walk[0]["problem"]
    probs = x["card"]["problems"]
    assert any("2 lines not understood" in t for t in probs) and any(t.startswith("! EP is") for t in probs) and any("1 position put right" in t for t in probs)
    assert x["line"]["text"].startswith("Jigsaw: ") and x["line"]["button"] == "Choose"   # (the new accounts first)
    assert x["xss"] == [None, 0] and XSS.replace("<", "_").replace(">", "_") in [a["name"] for a in x["card"]["accounts"]]
    assert "Bought" in x["lists"][0][0] and LIVE in x["lists"][1][0]
    assert x["scroll"][0] > 0 and x["scroll"][1] == x["scroll"][0]   # (drawn again under the reader's eyes)
    assert not any(t.startswith("!") and "not understood" in t for t in x["seen"])   # (listed under Settings, calm)


def test_the_question_whether_it_is_one_account(walk):
    out = walk[0]
    assert "counted twice" in out["twice"]["text"]
    assert any("23 of 23 fills are also in NinjaTrader's Live-7" in x for x in out["question"]["lines"])
    assert any("The same account as NinjaTrader's Live-7" in x for x in out["linked"]["lines"])


def test_the_settings(walk):
    out = walk[0]
    assert out["settings"]["days"] == 30 and out["settings"]["none"] >= 1 and out["settings"]["wide"] == [] and out["settings"]["read"]
    assert out["costSaved"] == 200 and out["cost"]["msg"] == "Saved" and out["cost"]["open"]
    assert ["MES", "2.50", ""] in out["cost"]["costs"] and any(c[0] == "MES" and c[2] == "dim" for c in out["costBack"])
    assert out["costBad"] == "MES: $0 to $100 a contract, in and out"
    assert out["folderBad"]["msg"] and out["folderBad"]["value"] == "..\\Elsewhere" and out["typing"] == "Jigsaw Trading\\Trade"
    assert out["ask"][0] == "Read every Jigsaw log again?"


def test_a_cost_half_typed_is_not_saved_by_escape_and_said_when_it_is(walk):
    start, after, shut, shown, saved, said = walk[0]["esc"]
    assert after == start and shut and shown == f"{start:.2f}" and saved == 3 and said == "Jigsaw: MES costs $3.00 a contract now, in and out"


def test_an_account_the_journal_or_this_device_leaves_out_is_said_and_added(walk):
    out = walk[0]
    assert any(x.startswith("Not in the Journal") for x in out["left"]["live"]) and out["left"]["only"].startswith("This device's chart shows Sim101's fills only")
    assert not any(x.startswith("Not in the Journal") for x in out["added"]["live"]) and out["added"]["only"] is None and out["added"]["acct"] == ""


def test_the_switch_takes_the_trades_out_at_once(walk):
    status, text, fills, line, foot = walk[0]["switch"]
    assert status == 200 and text == "Off" and fills is False and line is None and "Jigsaw" not in foot


@pytest.mark.parametrize("name", ["phone", "ipad"])
def test_the_card_by_touch(walk, name):
    x = walk[0][name]
    assert x["card"]["wide"] == [] and x["open"]["wide"] == [] and x["small"] == [] and x["smallOpen"] == [] and x["card"]["settings"] is False and x["card"]["whole"]


@pytest.mark.parametrize("name", ["pc", "phone"])
def test_a_clock_an_hour_off_is_one_press(walk, name):
    x, sent = walk[0]["said"][name], walk[0]["said"]["sent"]
    assert x["zone"] == "Use New York" and f'{name} PUT /api/jigsaw {{"zone":"America/New_York"}}' in sent
    text, button, line = x["text"], x["button"], x["prob"]
    assert text[2] <= button[0] and button[2] <= line[2] + 1 and text[2] - text[0] > line[2] - line[0] - (button[2] - button[0]) - 30   # (the text has the room the button leaves)


@pytest.mark.parametrize("name", ["pc", "phone"])
def test_a_long_account_name_stays_in_its_row(walk, name):
    x = walk[0]["said"][name]
    who, tag, n, tick, row = x["name"], x["tag"], x["n"], x["tick"], x["row"]
    assert who[0] >= tick[2] and who[1] < tick[3] and who[3] > tick[1]   # beside its tick, not under it
    assert max(who[2], tag[2], n[2]) <= row[2] + 1 and x["card"]["wide"] == []
    assert n[1] >= max(who[3], tag[3]) - 1 if name == "phone" else n[0] >= max(who[2], tag[2])   # its fills are over neither


@pytest.mark.parametrize("name", ["pc", "phone"])
def test_what_an_account_without_fill_prices_says(walk, name):
    rows = {a["name"]: a for a in walk[0]["said"][name]["card"]["accounts"]}
    assert rows["OLD-7"]["n"] == "left out" and rows["OLD-7"]["on"] is False
    assert rows["OLD-7"]["lines"] == ["Jigsaw wrote no price for its market orders (Jul 16, 2024 to Jun 16, 2025), so its P&L can't be worked out."]
    assert "Counts from after Jan 7: up to then Jigsaw wrote no price for its market orders." in rows[LIVE]["lines"]
    assert "1,200 prices up to Jan 9 worked out: Jigsaw wrote the order's limit instead of the fill." in rows[LIVE]["lines"]


@pytest.mark.parametrize("name", ["pc", "phone"])
def test_days_without_a_file_are_kept_and_taken_out_on_a_word(walk, name):
    x, sent = walk[0]["said"][name], walk[0]["said"]["sent"]
    assert x["gone"] == "· 2 days (Jan 5 to Jan 6) have no file in this folder: their trades are kept"
    assert x["ask"][0] == "Take out 2 days of Jigsaw's trades?" and x["ask"][2] == "Take out" and f"{name} POST /api/jigsaw/reread?gone=true" in sent


def test_a_log_taken_away_is_said_and_what_was_read_stays(walk):
    u = walk[0]["unread"]
    assert u["before"] is None and "can't be read" in u["line"]["text"] and not u["line"]["calm"] and u["total"] > 10
    assert u["card"]["dot"] == "warn" and u["card"]["status"].startswith("Folder not found") and u["back"] is None
