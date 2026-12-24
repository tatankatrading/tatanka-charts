"""Save data (CSV) in the page itself: Chrome through Playwright (export_page.js) on a sim server with 13 weeks of ES and
NQ minutes (Thanksgiving in them, the first weeks backfilled: no side known) and three sessions of ES trades. Every file
the page saves is read back here with Python's csv module and held to what the chart had when it was saved: its bars, its
lines (series.data() and, by itself, the data window's text), the server's older bars, the drawings and alerts.
EXPORT_SHOTS: where the screenshots go (default: the test's temp dir)."""
import contextlib
import csv
import io
import json
import os
import random
import re
import subprocess
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import pytest
import test_plus_price
from test_plus_price import ROOT, _playwright, _sim_server

from chartsrv import sessions
from chartsrv.config import load_holidays
from chartsrv.sessions import CT

MIN = 60_000


def ms(*a) -> int:
    return int(datetime(*a, tzinfo=CT).timestamp() * 1000)


START, SIDES, TRADES, END = ms(2026, 9, 20, 17), ms(2026, 10, 18, 17), ms(2026, 12, 15, 17), ms(2026, 12, 18, 16)


def _minutes(price: float, step: float, seed: int, dec: int = 2) -> list[tuple]:
    """1-minute bars from START to END at the moments CME's equity futures trade, a random walk; before SIDES as a gap
    fill stores them: no buys or sells."""
    rng, out, c, t = random.Random(seed), [], price, START
    while t < END:
        if sessions.is_open(t, "equity"):
            o = c
            c = round(o + rng.randint(-4, 4) * step + (price - o) * 0.0005 // step * step, dec)
            v = rng.randint(20, 900)
            buy, sell = (0, 0) if t < SIDES else (rng.randint(0, v), 0)
            sell = 0 if t < SIDES else v - buy
            out.append((t, o, round(max(o, c) + rng.randint(0, 3) * step, dec), round(min(o, c) - rng.randint(0, 3) * step, dec), c, v, buy, sell, 9))
        t += MIN
    return out


@contextlib.contextmanager
def export_server(data: Path, env: dict | None = None):
    """_sim_server with this test's own history: its minutes and trades written before the page opens."""
    sessions.set_calendar(load_holidays(ROOT / "config"))
    try:
        es, nq = _minutes(6880.0, 0.25, 1), _minutes(25000.0, 0.25, 2)
        rng, ticks, t, c = random.Random(3), [], TRADES, 6880.0
        while t < END:
            t += rng.randint(1500, 9000)
            if sessions.is_open(t, "equity"):
                c += rng.randint(-2, 2) * 0.25
                ticks.append(("ES", t, c, rng.randint(1, 9), rng.choice((1, -1))))
    finally:
        sessions.set_calendar({"days": []})
    real, test_plus_price._bars = test_plus_price._bars, lambda: []
    try:
        from chartsrv.store import connect
        with _sim_server(data, {"CHART_WORKERS": "2", **(env or {})}) as port:
            db = connect(data / "chart.db")
            with db:
                for sym, bars in (("ES", es), ("NQ", nq)):
                    db.executemany("INSERT OR IGNORE INTO bars_1m VALUES (?,?,?,?,?,?,?,?,?,?)", [(sym, *b) for b in bars])
                db.executemany("INSERT INTO ticks VALUES (?,?,?,?,?)", ticks)
                db.executemany("INSERT INTO alert_events (alert_id, symbol, ts, price, message, delivered, note) VALUES (?,?,?,?,?,?,?)",
                               [(i % 9, "ES" if i % 3 else "NQ", ms(2026, 9, 3, 9) + i * 4 * 3_600_000, 6900.25, f"alert {i}", "push", "") for i in range(600)])
            db.close()
            yield port
    finally:
        test_plus_price._bars = real


# ---- one walk of the page for the tests below --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("export")
    shots = Path(os.environ.get("EXPORT_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    with export_server(tmp / "data") as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("export_page.js")), str(port), str(shots)], capture_output=True, text=True, timeout=1500, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out


COLUMNS = ["Trade date", "Time (CT)", "Time (UTC)", "Open", "High", "Low", "Close", "Volume", "Delta"]


def saved(out: dict, key: str) -> tuple[dict, list[str], list[list[str]]]:
    """A file as it was saved: what the page said of it, its header, its rows."""
    f = out["files"][key]
    raw = Path(f["file"]).read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and raw.endswith(b"\r\n") and raw.count(b"\n") == raw.count(b"\r\n"), key
    head, *rows = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""))
    assert all(len(r) == len(head) for r in rows) and len(set(head)) == len(head), key
    return f, head, rows


def utc_ms(cell: str) -> int:
    d = datetime.fromisoformat(cell.replace(" ", "T") + "+00:00")
    return round(d.timestamp() * 1000)


def num(cell: str):
    return None if cell == "" else float(cell)


def ct_text(t: int, fine=False) -> str:
    d = datetime.fromtimestamp(t // 1000, CT)
    return d.strftime("%Y-%m-%d %H:%M:%S") + (f".{t % 1000:03d}" if fine else "")


@pytest.fixture
def cme():
    sessions.set_calendar(load_holidays(ROOT / "config"))


def trade_date(t: int) -> str:
    """The trade date by the server's own calendar: a holiday halt's session counts toward the next day that trades."""
    return str(sessions.to_ct(sessions.counts_toward(sessions.session_start(t), "equity") + 7 * 3_600_000).date())


def holds_the_bars(rows, now, fine=False, first=0):
    """Rows of a live chart's file against the bars it had in that moment, from its bar `first` on."""
    bars = now["bars"][first:]
    assert len(rows) == len(bars)
    for r, (t, o, h, lo, c, v, d) in zip(rows, bars):
        assert utc_ms(r[2]) == t and r[1] == ct_text(t, fine) and [float(x) for x in r[3:7]] == [o, h, lo, c] and int(r[7]) == v
        assert num(r[8]) == d, r


# ---- 1: the file is the chart ---------------------------------------------------------------------------------------------
FULL = ["VWAP (session)", "VWAP (session) +1 SD", "VWAP (session) -1 SD", "VWAP (session) +2.5 SD", "VWAP (session) -2.5 SD", "HTF EMA(60 Minute,21)"]
INDS = ["EMA 21", "Bollinger 14 2 Upper", "Bollinger 14 2 Middle", "Bollinger 14 2 Lower", "SuperTrend 10 3 Up trend", "SuperTrend 10 3 Down trend",
        "RSI 14 3 RSI", "RSI 14 3 Avg", "MACD 12 26 9 MACD", "MACD 12 26 9 Signal", "MACD 12 26 9 Histogram", "NQ (compared)"]


def test_the_file_equals_the_chart(walk, cme):
    """Every bar and every line, against series.data() in the same moment; the hidden SMA is not in it."""
    f, head, rows = saved(walk, "full")
    now = f["now"]
    assert head[:9] == COLUMNS and head[9:15] == FULL and head[-len(INDS):] == INDS and not any(h.startswith("SMA") for h in head)
    holds_the_bars(rows, now)
    assert [r[0] for r in rows] == [trade_date(b[0]) for b in now["bars"]]
    for name, want in now["lines"].items():
        col = head.index(name)
        got = [num(r[col]) for r in rows]
        assert sum(v is not None for v in want) > 1000 or "trend" in name, name
        for g, w in zip(got, want):
            assert (g is None) == (w is None) and (w is None or abs(g - w) <= 1e-9 * max(1, abs(w))), name
    assert set(now["lines"]) == set(FULL + INDS)
    assert f["name"] == f"ES_5m_{rows[0][0]}_{rows[-1][0]}.csv" and f["after"]["phase"] == "closed"
    assert f["after"]["toast"] == f"Saved {f['name']}: {len(rows):,} bars, {len(head)} columns, {os.path.getsize(f['file']) / 1e6:.1f} MB"
    # Choose: none and all of them in a click, and only the panel scrolls
    assert [t[0] for t in walk["ticks"]] == [9, 0, 9] and walk["ticks"][1][1] == "None ticked." and walk["ticks"][2] == walk["ticks"][0]
    assert walk["ticks"][0][2] == "none"
    # each group of Choose says how many of them are its own
    counts = {name: int(n.split()[0]) for name, n in walk["groups"]["rows"]}
    assert list(counts) == ["VWAP (session)", "HTF EMA(60 Minute,21)", "Opening range", "EMA 21", "Bollinger 14 2", "SuperTrend 10 3", "RSI 14 3", "MACD 12 26 9", "NQ (compared)"]
    assert counts["VWAP (session)"] == 5 and counts["MACD 12 26 9"] == 3 and sum(counts.values()) == len(head) - 9


def test_supertrend_has_one_side_a_bar(walk):
    _, head, rows = saved(walk, "full")
    up, down = head.index("SuperTrend 10 3 Up trend"), head.index("SuperTrend 10 3 Down trend")
    sides = [(r[up] != "", r[down] != "") for r in rows]
    first = next(i for i, s in enumerate(sides) if any(s))
    assert all(a != b for a, b in sides[first:]) and {s[0] for s in sides[first:]} == {True, False}


def test_the_file_equals_the_data_window(walk):
    """By itself, against the text the data window shows with the crosshair on 20 bars: bars, VWAP and its bands, the
    opening range's lines, each indicator."""
    _, head, rows = saved(walk, "full")
    by = {utc_ms(r[2]): dict(zip(head, r)) for r in rows}
    seen, ranges = 0, 0
    for t, cells in walk["dwin"]["cells"]:
        r, got = by[t], {}
        for k, v in cells:   # (its labels repeat: MACD's Signal after its name)
            name = {"O": "Open", "H": "High", "L": "Low", "C": "Close", "+1\u03c3": "VWAP (session) +1 SD", "\u22121\u03c3": "VWAP (session) -1 SD", "+2.5\u03c3": "VWAP (session) +2.5 SD",
                    "\u22122.5\u03c3": "VWAP (session) -2.5 SD", "High": "Session high", "Low": "Session low", "Bollinger 14 2": "Bollinger 14 2 Upper", "Middle": "Bollinger 14 2 Middle",
                    "Lower": "Bollinger 14 2 Lower", "RSI 14 3": "RSI 14 3 RSI", "Avg": "RSI 14 3 Avg", "MACD 12 26 9": "MACD 12 26 9 MACD", "Signal": "MACD 12 26 9 Signal",
                    "Histogram": "MACD 12 26 9 Histogram"}.get(k, k)
            if k == "SuperTrend 10 3":
                got[k] = v
                assert float(v) == pytest.approx(float(r["SuperTrend 10 3 Up trend"] or r["SuperTrend 10 3 Down trend"]), abs=0.0051)
            elif name in r:
                got[name] = v
                text = v.replace("\u2212", "-")
                dec = len(text.partition(".")[2])
                assert float(text) == pytest.approx(float(r[name]), abs=0.51 * 10 ** -dec + 1e-9), (t, name, v, r[name])
                ranges += k.startswith("OR 15")
        assert {"Open", "Close", "VWAP (session)", "Session high", "Prior close", "EMA 21", "SuperTrend 10 3", "RSI 14 3 Avg", "MACD 12 26 9 Histogram"} <= set(got)
        # a cell the data window has none of is empty
        assert all(not r[h] for h in head if h.startswith("OR 15") and h not in got)
        seen += 1
    assert seen == 20 and ranges >= 10


def test_a_study_left_out_and_no_lines_at_all(walk):
    _, full, _ = saved(walk, "full")
    _, less, rows = saved(walk, "less")
    assert less == [h for h in full if not h.startswith("MACD")]
    f, plain, rows = saved(walk, "plain")
    assert plain == COLUMNS
    holds_the_bars(rows, f["now"])


def test_other_kinds_of_plot(walk):
    """Pivots, Ichimoku's lagging line, the regression's last bars, cumulative delta's candles, SAR's dots, Volume MA."""
    f, head, rows = saved(walk, "kinds")
    assert head[9:] == [h for h in head[9:] if h in walk["kinds"]] and set(head[9:]) == set(walk["kinds"])
    for name, want in f["now"]["lines"].items():
        col = head.index(name)
        for r, w in zip(rows, want):
            g = num(r[col])
            assert (g is None) == (w is None) and (w is None or abs(g - w) <= 1e-9 * max(1, abs(w))), name
    lag, reg = head.index("Ichimoku 9 26 52 26 Lagging span"), head.index("Regression 35 2 Middle")
    assert [r[lag] for r in rows[-26:]].count("") >= 25 and float(rows[0][lag]) == float(rows[25][6])
    assert [r[reg] != "" for r in rows] == [False] * (len(rows) - 35) + [True] * 35


# ---- 2: other hours, bar types and styles --------------------------------------------------------------------------------
def test_regular_hours_a_day_a_bar_and_trades_a_bar(walk, cme):
    f, _, rows = saved(walk, "rth")
    assert f["name"] == f"ES_5m_RTH_{rows[0][0]}_{rows[-1][0]}.csv"
    holds_the_bars(rows, f["now"])
    assert all("08:30:00" <= r[1][11:] < "15:00:00" and r[0] == trade_date(utc_ms(r[2])) for r in rows)
    assert {r[0] for r in rows if r[1][:10] == "2026-11-26"} <= {"2026-11-27"}   # (Thanksgiving's hours are Friday's)
    f, head, rows = saved(walk, "daily")
    holds_the_bars(rows, f["now"])
    assert [r[0] for r in rows] == f["axis"]   # as the chart's axis has them
    days = [r[0] for r in rows]
    assert "2026-11-26" not in days and days[days.index("2026-11-27") - 1] == "2026-11-25"   # Thanksgiving's session is in Friday's bar
    assert next(r for r in rows if r[0] == "2026-11-25")[1] == "2026-11-24 17:00:00"
    f, _, rows = saved(walk, "ticks")
    assert f["name"].startswith("ES_100t_")
    holds_the_bars(rows, f["now"], fine=True)
    assert any(not r[1].endswith(".000") for r in rows)


def test_heikin_ashi_keeps_the_real_bars_beside_its_own(walk):
    f, head, rows = saved(walk, "ha")
    assert head[9:] == ["EMA 21", "HA open", "HA high", "HA low", "HA close"]
    holds_the_bars(rows, f["now"])
    for name, want in f["now"]["lines"].items():
        assert [num(r[head.index(name)]) for r in rows] == pytest.approx(want), name
    assert sum(r[3] != r[10] for r in rows) > 1000


def test_the_columns_are_empty_only_where_no_side_is_known(walk):
    """The minutes before Oct 18 were backfilled: no side, so no delta, not one of 0."""
    _, _, rows = saved(walk, "older5m")
    first = "2026-10-18 17:00:00"
    assert all((r[8] == "") == (r[1] < first) for r in rows) and any(r[1] < first for r in rows)


# ---- 3: a stock and a ratio -----------------------------------------------------------------------------------------------
def test_a_stock_and_a_ratio(walk):
    f, head, rows = saved(walk, "stock")
    assert f["name"] == "AAPL_5m_2026-12-14_2026-12-15.csv" and len(rows) == 156 and head == COLUMNS
    assert rows[0][:8] == ["2026-12-14", "2026-12-14 08:30:00", "2026-12-14 14:30:00", "224", "224.5", "223.75", "224.13", "1000"]
    assert all(r[8] == "" for r in rows)
    f, _, dates = saved(walk, "stockDates")
    assert dates == rows and f["after"]["phase"] == "done" and f["after"]["notes"] == ["AAPL's 5m bars here start Dec 14, 2026: the source sends no more."]
    assert walk["stockSay"]["older"] == "AAPL's 5m bars here start Dec 14, 2026: the source sends no more."
    f, _, rows = saved(walk, "ratio")
    assert f["name"] == f"VIXM-VIXY_1D_2026-09-21_{rows[-1][0]}.csv" and len(rows) == 60
    assert all(r[1] == r[2] == r[7] == r[8] == "" for r in rows)
    assert [[float(x) for x in r[3:7]] for r in rows] == [[round(x, 6) for x in b[1:5]] for b in f["now"]["bars"]]
    assert all(datetime.fromisoformat(r[0]).weekday() < 5 for r in rows)


def test_a_much_split_stocks_old_prices_are_the_charts(walk):
    """Months of a stock since 1999, from 0.0416 up on a chart of 2 decimals: every price within the last of its six figures,
    with none of the noise of the source's short floats."""
    f, head, rows = saved(walk, "split")
    assert f["name"].startswith("NVDA_1mo_1999-02-01_") and head[9:] == ["EMA 21"] and rows[0][3] == "0.0416"
    for r, b in zip(rows, f["now"]["bars"], strict=True):
        assert [float(x) for x in r[3:7]] == pytest.approx(b[1:5], rel=5.1e-6) and max(map(len, r[3:7])) <= 9, r


def test_a_chart_that_did_not_load_says_why(walk):
    assert walk["noData"]["file"] == "No bars on the chart: no data for ZZZZ" and walk["noData"]["off"] is True


# ---- 4: in view ------------------------------------------------------------------------------------------------------------
def test_the_bars_in_view(walk):
    f, _, rows = saved(walk, "view")
    assert len(rows) == 51 and utc_ms(rows[0][2]) == f["now"]["bars"][100][0] and utc_ms(rows[-1][2]) == f["now"]["bars"][150][0]
    assert walk["viewSay"].startswith("51 bars")
    assert walk["viewNone"]["off"] is True and walk["viewNone"]["file"] == "No bars in view."


# ---- 5: dates before the loaded bars, from the server ---------------------------------------------------------------------
def long_chart(spec: str, rth=False) -> list[list]:
    """The bars one long chart over the stored minutes has: [trade date, open ms, o, h, l, c, v, delta]."""
    from chartsrv.bars import make_series, parse_spec
    from chartsrv.models import Bar
    s = make_series(parse_spec(spec), 0.25, 2, 10 ** 6, ("08:30", "15:00"), studies=False, rth_only=rth, group="equity")
    for m in _minutes(6880.0, 0.25, 1):
        s.on_bar(Bar(*m))
    return [[b.t, b.o, b.h, b.l, b.c, b.v, None if b.v and not b.bv and not b.sv else b.bv - b.sv] for b in s.bars]


@pytest.mark.parametrize("key,spec,rth", [("older5m", "5m", False), ("older5mRth", "5m", True), ("older1D", "1D", False), ("older1W", "1W", False), ("older1h", "1h", False)])
def test_dates_past_the_loaded_bars_join_the_charts(walk, cme, key, spec, rth):
    """The server's bars and the chart's own, no bar missing or twice: as one long chart from the stored minutes has them."""
    f, head, rows = saved(walk, key)
    assert head == COLUMNS and f["after"]["phase"] == "closed", f["after"]
    date = (lambda t: str(sessions.to_ct(t + 7 * 3_600_000).date())) if spec[-1] in "DW" else trade_date
    want = [b for b in long_chart(spec, rth) if "2026-10-12" <= date(b[0]) <= "2026-12-17"]
    got = [[utc_ms(r[2]), *[float(x) for x in r[3:7]], int(r[7]), num(r[8])] for r in rows]
    assert got == want
    assert [r[0] for r in rows] == [date(b[0]) for b in want]
    if spec == "5m":
        assert "come from this app's stored history (since Sep 21, 2026)" in f["say"]["older"] and f["now"]["n"] == 3000 < len(rows)
    if spec == "1W":
        assert [r[0] for r in rows][-1] == "2026-12-14"   # To is that week's Thursday: the week whole, Friday in it


def test_the_5m_volume_of_a_trade_date_is_the_1d_bars(walk):
    _, _, five = saved(walk, "older5m")
    _, _, days = saved(walk, "older1D")
    by = defaultdict(int)
    for r in five:
        by[r[0]] += int(r[7])
    assert dict(by) == {r[0]: int(r[7]) for r in days} and "2026-11-27" in by and "2026-11-26" not in by


def test_seconds_go_back_as_far_as_the_trades_and_it_says_so(walk):
    f, _, rows = saved(walk, "older15s")
    # (the evening of the 15th is of the 16th: a trade date, as in the name and the boxes)
    assert rows[0][:2] == ["2026-12-16", "2026-12-15 17:00:00"] and f["name"].startswith("ES_15s_2026-12-16_") and f["after"]["phase"] == "done"
    assert f["after"]["notes"] == ["The stored trades start Dec 16, 2026: 15s bars go back no further."]
    ts = [utc_ms(r[2]) for r in rows]
    assert ts == sorted(set(ts))


def test_range_bars_of_days_without_trades_say_they_are_built_from_minutes(walk):
    f, _, rows = saved(walk, "older16r")
    assert rows[0][0] == "2026-12-14" and f["after"]["notes"] == ["Some of the older bars are built from 1-minute bars, as no trades are stored for those days: close to the real ones, not the same."]
    ts = [utc_ms(r[2]) for r in rows]
    assert ts == sorted(ts)


def test_from_before_anything_stored(walk):
    f, _, rows = saved(walk, "olderAll")
    assert f["name"] == "ES_5m_2026-09-21_2026-12-10.csv" and rows[0][1] == "2026-09-20 17:00:00"
    assert f["after"]["phase"] == "done" and f["after"]["notes"] == ["The stored history starts Sep 21, 2026."]


def test_a_file_cut_at_its_limit_says_so_in_the_first_day_too(walk):
    """The limit lowered by the test. Cut inside the first day asked for: that day is only partly there, and it says so."""
    for key in ("cutFirst", "cutLater"):
        f, _, rows = saved(walk, key)
        _, _, whole = saved(walk, key + "Whole")
        assert rows == whole[len(whole) - len(rows):] and len(whole) - len(rows) == {"cutFirst": 100, "cutLater": 400}[key]
        y, m, d = rows[0][1][:10].split("-")
        at = f"{datetime(int(y), int(m), int(d)):%b} {int(d)}, {y} at {rows[0][1][11:16]} CT"
        why = "part way into the first day. Save that day as another file." if key == "cutFirst" else "not Nov 20, 2026. Save the earlier dates as another file."
        assert f["after"]["phase"] == "done" and f["after"]["notes"] == [f"The file has 1,000,000 rows, the most one takes: it starts {at}, {why}"]
        assert (rows[0][0] == "2026-11-24") == (key == "cutFirst")


def test_dates_before_anything_stored_say_so(walk):
    for s in walk["before"].values():
        assert s["older"] == "Nothing is stored on those dates: the history starts Sep 21, 2026." and s["file"] == "No bars on those dates." and s["off"] is True


def test_an_opening_range_not_drawn_on_the_days_is_named(walk):
    """One set to the last day only: ticked, but with nothing on an earlier one."""
    f, head, _ = saved(walk, "noRange")
    assert "Opening range" in walk["rangeSay"] and head == [*COLUMNS, "EMA 21"]
    assert f["after"]["phase"] == "done" and f["after"]["notes"] == ["Left out, as nothing is drawn on these bars: Opening range."]


# ---- 6: dates before the loaded bars, with the lines ----------------------------------------------------------------------
def test_with_lines_the_chart_loads_back_and_the_view_stays(walk, cme):
    f, head, rows = saved(walk, "back")
    now = f["now"]
    assert "The chart loads back to Nov 16, 2026 first" in walk["backSay"]["older"]
    assert walk["backWas"][:2] == walk["backNow"][:2] and 3000 <= walk["backWas"][2] < 3010 < now["n"]
    i0 = next(i for i, b in enumerate(now["bars"]) if trade_date(b[0]) >= "2026-11-16")
    i1 = next(i for i, b in enumerate(now["bars"]) if trade_date(b[0]) > "2026-12-11")
    assert [r[0] for r in (rows[0], rows[-1])] == ["2026-11-16", "2026-12-11"] and i0 > 0
    holds_the_bars(rows, {"bars": now["bars"][i0:i1]})
    assert set(now["lines"]) <= set(head) and [h for h in head if h.startswith("Daily SMA")]
    for name, want in now["lines"].items():
        col = [num(r[head.index(name)]) for r in rows]
        assert all((g is None) == (w is None) and (w is None or abs(g - w) <= 1e-9 * max(1, abs(w))) for g, w in zip(col, want[i0:i1])), name
        assert None not in col, name


def test_the_chart_has_its_own_bars_again_after_a_file(walk):
    """A chart left with all it loaded back for a file would be slow on every trade: it has the bars it had, its view where it
    was, also when Stop came with older ones on their way; and it goes back again when asked to."""
    assert walk["backNow"] == walk["backWas"]
    assert walk["backStopped"][:3] == walk["backWas"] and walk["backStopped"][3] == [20_000, None, ""]
    assert walk["backAgain"] > 3500


# ---- 7: an answer cut short, a server without the route, Stop --------------------------------------------------------------
def test_an_answer_without_its_end_is_never_a_file(walk):
    cut = walk["cut"]
    assert cut["files"] == 0 and cut["phase"] == "choose" and cut["from"] == "2026-10-12" and cut["off"] is False
    assert cut["err"] == "Not saved: the connection to the server ended early. Try again."


def test_stop_saves_nothing_and_the_next_one_works(walk):
    assert walk["work"]["say"] == "Reading the stored bars back to Oct 12, 2026" and walk["work"]["count"] == "500 bars" and walk["work"]["width"].endswith("%")
    assert walk["workStays"] == "work"   # a click outside does nothing while it works
    assert walk["stopped"] == {**walk["stopped"], "files": 0, "phase": "choose", "err": "", "aborted": True}
    assert saved(walk, "afterStop")[2] == saved(walk, "older5m")[2]
    assert walk["escaped"] == "closed"


def test_cancel_as_the_file_is_just_begun_stops_it(walk):
    """In the first 300 ms, before the progress shows: the choices are back, nothing goes on behind them, and no error."""
    for key in ("cancelLines", "cancelStream"):
        soon, later = walk[key][:2]
        assert soon == later == {"phase": "choose", "bars": later["bars"], "until": False, "off": False} and 3000 <= later["bars"] < 3010, key
    assert walk["cancelStream"][2] is True and walk["cancelFiles"] == 1   # (the one after the change below)


def test_another_timeframe_meanwhile_lets_the_server_go(walk):
    """The answer is dropped, not left open for the server to go on with; and the next file comes at once."""
    assert walk["changed"]["err"] == "The chart loaded again while the file was being made. Press Save CSV again." and walk["changed"]["dropped"] is True
    f, _, rows = saved(walk, "afterChange")
    assert f["name"] == "ES_16r_2026-12-14_2026-12-17.csv" and rows and walk["took"]["afterChange"] < 9000


# ---- dates by the keyboard ------------------------------------------------------------------------------------------------
def test_a_later_range_typed_from_then_to(walk):
    """From goes past the old To on the way: the boxes are only put in order once both are left."""
    for way in (walk["typedBars"], walk["typedLog"]):
        assert way == [["2026-12-17", "2026-12-15"], ["2026-12-17", "2026-12-18"]]
    f, _, rows = saved(walk, "typedBars")
    assert f["name"] == "ES_5m_2026-12-17_2026-12-18.csv" and {r[0] for r in rows} == {"2026-12-17", "2026-12-18"}
    there, left = walk["typedBack"]   # the wrong way round: counted in order, the boxes turned as they are left
    assert there["boxes"] == ["2026-12-17", "2026-12-15"] and left["boxes"] == ["2026-12-15", "2026-12-17"]
    assert there["file"].startswith("ES_5m_2026-12-15_2026-12-17.csv") and there["file"] == left["file"] and there["off"] is False
    assert saved(walk, "typedEnter")[0]["name"] == "ES_5m_2026-12-15_2026-12-17.csv"


def test_a_date_half_typed_is_a_sentence_never_an_error(walk):
    for c, box, file, older, err in walk["typing"]:   # what it says is of the date in the box, or that there is none yet
        if box.startswith("0"):
            assert file == "Check the dates." and older == "" and not err, (c, box, file, older)
        else:
            assert re.match(rf"ES_5m_({box}|2026-09-21)_2026-12-15\.csv \u00b7 about ", file) and older.startswith("About ") and not err, (c, box, file, older)
    assert [t[1][:4] for t in walk["typing"]] == ["2026"] * 4 + ["0002", "0020", "0202", "2026"] and walk["typing"][-1][1] == "2026-10-12"
    y = walk["year5"]
    assert y["half"]["file"] == "Check the dates." and y["half"]["off"] is True and y["half"]["boxes"][0] == "0266-10-12"
    assert y["left"]["boxes"][0] == "2026-10-12" and y["left"]["file"].startswith("ES_5m_2026-10-12_") and y["left"]["off"] is False   # as it was
    assert walk["throughFeb31"][1] == "2026-11-15"   # through Nov 31, a day that is none


# ---- 8: a replay -----------------------------------------------------------------------------------------------------------
def test_nothing_after_the_replay_clock(walk):
    clock = ms(2026, 12, 17, 10, 2)
    for key in ("replay", "replayLines", "replayDates"):
        f, head, rows = saved(walk, key)
        assert f["now"]["replay"] == clock
        assert utc_ms(rows[-1][2]) + 5 * MIN <= clock, key   # its last bar had closed
        assert ("EMA 21" in head) == (key != "replayDates")
    first = walk["files"]["replay"]["now"]["bars"][0][0]
    _, _, lines = saved(walk, "replayLines")
    assert utc_ms(lines[0][2]) == first and "In replay the lines go back to the first bar loaded" in walk["replaySay"]["older"]
    assert walk["files"]["replayLines"]["after"]["notes"][0].startswith("In replay the lines go back to the first bar loaded, ")
    _, _, dates = saved(walk, "replayDates")
    assert dates[0][0] == "2026-10-12" and utc_ms(dates[-1][2]) == utc_ms(lines[-1][2])


# ---- 9: while trades come ---------------------------------------------------------------------------------------------------
def test_the_last_row_is_of_one_moment(walk, cme):
    """10 saves in a row on a live 1m chart: each file's last EMA is the one its own closes give. An opening range (drawn
    again on trades, at most every 150 ms) and an RSI on 1h bars never keep a save waiting."""
    if not walk["liveTrades"] or not sessions.is_open(int(time.time() * 1000), "equity"):
        pytest.skip("no trades from the simulator now (the market is closed)")
    ends = set()
    for k in range(10):
        f, head, rows = saved(walk, f"live{k}")
        col, ema = head.index("EMA 21"), None
        for r in rows:
            c = float(r[6])
            ema = c if ema is None else ema + (c - ema) * 2 / 22
        assert float(rows[-1][col]) == pytest.approx(ema, abs=1e-7), k
        assert "RSI 14 3 1h RSI" in head and f["after"]["phase"] == "closed" and "Still loading" not in str(f["after"]), f["after"]
        ends.add(tuple(rows[-1][:9]))
    assert len(ends) > 1 and sorted(walk["live"])[5] < 3000, walk["live"]


# ---- 10: the most bars a chart holds ------------------------------------------------------------------------------------------
def test_a_chart_full_of_bars_never_holds_the_page_up(walk):
    f, head, rows = saved(walk, "most")
    assert 60_000 <= walk["mostBars"][0] < 61_000 and 3000 <= walk["mostBars"][1] < 3200 and "With lines a file holds 60,000 at most, so it would start about" in walk["mostSay"]["older"]
    assert {"VWAP (session)", "EMA 21", "Bollinger 14 2 Upper", "MACD 12 26 9 Histogram", "RSI 14 3 Avg"} <= set(head) and len(rows) > 55_000
    # and one that cuts the first day asked for, on a chart its owner took that far back
    first, _, part = saved(walk, "mostFirst")
    assert walk["mostLoaded"][0] >= 60_000 and part[0][0] == walk["mostLoaded"][1]
    for x, r, asked, where in ((f, rows, "2026-09-21", ""), (first, part, walk["mostLoaded"][1], ", part way into the first day")):
        at, start = (datetime.fromisoformat(t) for t in (r[0][1], asked))
        assert x["after"]["notes"] == [f"With lines a file holds the 60,000 bars a chart does: it starts {at:%b} {at.day}, {at.year} at {at:%H:%M} CT{where}. "
                                       f"Untick the lines for every bar from {start:%b} {start.day}, {start.year}."]
    assert min(walk["tasks"]) < 500, walk["tasks"]


# ---- 11: a phone --------------------------------------------------------------------------------------------------------------
def test_on_a_phone_by_touch(walk):
    menu = walk["phoneMenu"]
    assert menu[menu.index("Save picture") + 1] == "Save data (CSV)\u2026"
    for fit in (*walk["phoneFits"], walk["phoneDone"]["fits"], walk["phoneNarrow"]):
        assert not fit["sideways"] and fit["l"] >= 0 and fit["r"] <= fit["w"] and fit["t"] >= 0 and fit["b"] <= fit["h"] and fit["small"] == [], fit
    assert all(fit["oneRow"] for fit in (*walk["phoneFits"], walk["phoneNarrow"]))   # the four of What, at 360 px too
    assert walk["phoneDone"]["files"] == 0 and walk["phoneDone"]["buttons"] == ["Save file", "Share\u2026"]   # it waits for a tap
    f, head, rows = saved(walk, "phone")
    name, kind, text = walk["shared"]
    assert name == f["name"] and kind == "text/csv" and list(csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""))) == [head, *rows]
    assert walk["phoneClosed"] == "closed"


def test_interactive_brokers_data_is_never_shared(walk):
    assert walk["ibSays"] == "Interactive Brokers data: the file is for your own use, on your own devices." and walk["ibButtons"] == ["Save file"]


# ---- 12: the other three files, a layout ----------------------------------------------------------------------------------------
def test_the_drawings_file_has_the_names_the_list_has(walk):
    """One drawing of every tool, a trend line running on to the right: the Type column read from the bottom up is the
    object tree, newest first, whatever the tools are called."""
    f, head, rows = saved(walk, "drawings")
    assert walk["tree"]["head"][-3:-1] == ["CSV", "Hide all"]
    assert [r[0] for r in rows][::-1] == walk["tree"]["names"] and len(rows) >= 14
    assert walk["drawSay"] == ["Drawings", f"{len(rows)} on ES"] and f["name"].startswith("ES_drawings_2")
    by = {r[-1]: dict(zip(head, r)) for r in rows}
    trend = next(r for r in by.values() if r["Extend right"] == "yes")
    assert trend["Points"] == "2" and trend["Time 1 (CT)"] and trend["Price 2"]
    assert next(r for r in by.values() if r["Type"] == "Text")["Text"] == "'=SUM(A1)"
    assert all(r["Price 1"] == "" and r["Time 1 (CT)"] for r in by.values() if r["Type"] in ("Vertical line", "Date range", "Range volume profile"))
    f, head, pts = saved(walk, "points")
    assert head == ["Id", "Type", "Text", "Point", "Time (CT)", "Time (UTC)", "Price"] and len(pts) == sum(int(r[2]) for r in rows)
    assert [p[3] for p in pts if p[1] == "Long position"] == ["Entry", "Target", "Stop"]
    for p in pts:
        assert not p[4] or ct_text(utc_ms(p[5])) == p[4]


def test_the_alert_log_whole_and_in_part(walk):
    f, head, rows = saved(walk, "log")
    assert walk["logSay"][0] == "Alert log" and walk["logSay"][1] == f"{len(rows)} alerts since Sep 3, 2026" and walk["logSay"][2].startswith("alert-log_2026-09-03_")
    assert head == ["Time (CT)", "Time (UTC)", "Symbol", "Message", "Price", "Sent to", "Note", "Alert id"] and len(rows) >= 600
    assert [r[3] for r in rows[:600]] == [f"alert {i}" for i in range(600)] and rows[0][:3] == ["2026-09-03 09:00:00", "2026-09-03 14:00:00", "NQ"]
    f, _, part = saved(walk, "logPart")
    assert part == [r for r in rows if r[2] == "ES" and "2026-10-01" <= r[0][:10] <= "2026-10-03"] and len(part) > 5
    assert f["name"] == f"alert-log_{part[0][0][:10]}_{part[-1][0][:10]}.csv"
    assert walk["logNone"]["file"] == "No alerts fired on those dates." and walk["logNone"]["off"] is True and walk["logNone"]["err"] == ""


def test_the_alert_log_says_how_many_before_it_is_saved(walk):
    """All kept, dates with none, dates with some, those of one symbol: the count, the name and whether it can be saved."""
    whole, none, some, es = walk["logCounts"]
    assert whole["counts"][0].startswith("600 alerts since Sep 3, 2026") and whole["file"] == "alert-log_2026-09-03_2026-12-12.csv" and whole["off"] is False
    assert none["file"] == "No alerts fired on those dates." and none["older"] == "" and none["off"] is True and none["counts"][0] == whole["counts"][0]
    for s, key in ((some, "logCounted"), (es, "logCountedEs")):
        f, _, rows = saved(walk, key)
        assert s["older"] == f"{len(rows)} alerts." and s["file"] == f["name"] and s["off"] is False and len(rows) > 50
        assert rows[0][0][:10] >= "2026-11-24" and rows[-1][0][:10] <= "2026-12-10"
    assert es["counts"][0] == "400 alerts since Sep 3, 2026" and {r[2] for r in saved(walk, "logCountedEs")[2]} == {"ES"}


def test_the_server_out_of_reach_and_what_was_said_of_another_choice(walk):
    failed, after = walk["logUnreached"]
    assert failed["err"] == "Not saved: no answer from the server. Try again." and failed["phase"] == "choose" and after["err"] == ""


def test_the_alerts_tabs_buttons_fit_one_row(walk):
    """With an alert stopped there are three, on a small PC screen."""
    assert [b[0] for b in walk["alTop"]] == ["+ Create alert", "Delete stopped", "CSV\u2026"] and len({b[1] for b in walk["alTop"]}) == 1, walk["alTop"]


def test_the_alert_list_as_the_tab_words_it(walk):
    _, head, rows = saved(walk, "alerts")
    now = {str(a[0]): a for a in walk["alertsNow"]}
    assert len(rows) == len(now) >= 1
    for r in rows:
        _, sym, cond, trig, state = now[r[0]]
        assert f"{r[1]} {r[3]}" == cond and r[1] == sym and r[7] == trig and r[4] == state and json.loads(r[12])


def test_a_layouts_frames_save_their_own_chart(walk):
    assert walk["around"] == ["Alert log", "Alerts"] and walk["aroundKey"] == "closed"
    f, head, rows = saved(walk, "frame")
    assert f["name"].startswith("NQ_") and head[:9] == COLUMNS and float(rows[0][3]) > 20_000


def test_a_small_chart_on_a_pc_has_the_sizes_of_a_mouse(walk):
    """One of four charts on 1366 x 768: narrow, but no phone. The dates and the lines are in sight."""
    f = walk["four"]
    assert f["w"] <= 520 and f["lab"] == 0 and f["body"][2] <= 0, f
    assert max(f["rows"]) < 34 and max(f["buttons"]) < 38 and f["head"] < 50 and f["seen"] == [True, True], f


# ---- 13: the keys -------------------------------------------------------------------------------------------------------------
def test_the_keys(walk):
    k = walk["keys"]
    assert k["both"] == [True, 0]                  # Alt+Shift+S: the dialog, no picture
    assert k["behind"][1] is True                  # nothing opens behind it
    assert k["picture"] == [False, ["png"]]        # Alt+S: the picture, no dialog
    assert k["typing"] == [False, 0]               # in a text field: neither
    assert k["listed"] == ["Alt+Ssave a picture", "Alt+Shift+Ssave data (CSV)"]
    assert k["camera"] == ["Save pictureAlt+S", "Save data (CSV)\u2026Alt+Shift+S"]
    assert k["menu"][k["menu"].index("Save picture") + 1] == "Save data (CSV)\u2026"
    assert k["overMenu"] == [True, True]           # pressed over an open menu, as the menu says it: the menu closes
