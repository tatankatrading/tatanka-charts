"""Higher timeframes, the later additions, in the page itself: Chrome through Playwright
(htf_more_page.js) on a sim server with nine days of ES's 1-minute bars (test_ind_htf_page.py's), at 1400 x 900 in Central
Time. A typed 45m on a 5-minute ES chart, a Wait-off 5m on a 2-minute chart (the 1-minute bars), and AAPL's chart (its
source's bars as ext.regroup builds them, given to the page as /api/ext/bars would). HTF_MORE_SHOTS: where the
screenshots go (default: the test's temp dir)."""
import json
import os
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest
from test_ind_htf_free import regroup, stock_minutes
from test_ind_htf_page import history
from test_plus_price import _playwright, _sim_server


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    """One walk of the page for the tests below: what each step saw."""
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("htfmore")
    shots = Path(os.environ.get("HTF_MORE_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    data = tmp / "data"
    data.mkdir()
    history(data / "chart.db")
    end = date.today() - timedelta(days=1)
    mins = stock_minutes(end - timedelta(days=20), end, seed=11)
    aapl = tmp / "aapl.json"
    aapl.write_text(json.dumps({spec: regroup(mins, spec) for spec in ("2m", "5m", "1h")}))
    with _sim_server(data, {"CHART_SIM_WARMUP_MIN": "60"}) as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("htf_more_page.js")), str(port), str(aapl), str(shots)],
                           capture_output=True, text=True, timeout=900, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    out["aapl"] = json.loads(aapl.read_text())
    return out


def test_a_typed_45m_on_a_5_minute_chart_draws_from_the_45_minute_charts_bars(page):
    """Timeframe ▸ Custom… asks for one ("Minutes (45m), hours (3h), ..."), "45 min" is taken as 45m and listed; the RSI
    draws steps on 45-minute bars, named "RSI 14 3 · 45m", and those bars are a 45-minute chart's, bar for bar."""
    assert page["choices"][-1] == "Custom…" and page["ask"]["title"] == "Timeframe" and page["ask"]["ph"] == "e.g. 45m, 3h, 2D"
    assert page["ask"]["msg"].startswith("Minutes (45m), hours (3h), days (2D)") and page["picked"] == "45m"
    m = page["m45"]
    assert m["recs"]["rsi"] == {"tf": "45m", "wait": None} and m["inds"]["rsi"]["steps"] == [1, 1] and m["inds"]["rsi"]["shown"] > 100
    assert m["heads"][0]["text"].startswith("RSI 14 3 · 45m") and m["htf"]["45m"]["n"] > 50
    chart = {b[0]: b for b in page["chart45"]}
    common = [b for b in page["m45bars"] if b[0] in chart]
    assert len(common) > 50 and all(chart[b[0]] == b for b in common[:-1])   # (the last one may have moved on since)


def test_its_alert_watches_45_minute_bars(page):
    a = page["alert"]
    assert a["spec"] == "45m" and "45m" in a["opts"] and a["on"] == "close"
    assert a["note"].startswith("This copy is on 45-minute bars with Wait for timeframe closes on, so the alert watches 45-minute bars")


def test_an_uneven_wait_off_copy_takes_the_1_minute_bars(page):
    u = page["uneven"]
    assert u["recs"]["rsi"] == {"tf": "5m", "wait": False} and set(u["htf"]) == {"5m", "1m"} and u["htf"]["1m"]["id"]
    assert u["htf"]["1m"]["first"] <= u["first"] - 300_000 and page["unevenSame"]["fine"]
    assert "estimate" not in u["heads"][0]["title"]


def test_a_stocks_chart_takes_a_higher_timeframe_from_its_source(page):
    """AAPL's 5-minute chart: RSI and EMA 20 on 1h, from /api/ext/bars?spec=1h (the chart's session), the bars as
    the source's answer has them; the EMA's legend row is on the price pane (the free-data chart's legend lists the
    indicators now), the RSI's pane header named; no Add alert… (a free-data chart has price alerts only)."""
    s = page["stock"]
    assert s["symbol"] == "AAPL" and s["recs"] == {"rsi": {"tf": "1h", "wait": None}, "ema": {"tf": "1h", "wait": None}}
    assert s["inds"]["rsi"]["shown"] > 100 and s["inds"]["ema"]["shown"] > 100 and s["inds"]["rsi"]["steps"] == [1, 1]
    assert s["htf"]["1h"]["key"] == "ext|AAPL|0|1h" and not s["htf"]["1h"]["id"] and not s["htf"]["1h"]["error"]   # (all hours: the chart's)
    assert page["stockHtf"] == [b["t"] for b in page["aapl"]["1h"]]
    assert [r["text"].split(" ")[:4] for r in s["legend"]] == [["EMA", "20", "·", "1h"]] and s["heads"][0]["text"].startswith("RSI 14 3 · 1h")
    assert "AAPL 1h 0" in page["asked"] and "AAPL 5m 0" in page["asked"] and "Add alert…" not in page["stockMenu"]


def test_a_stocks_wait_off_copy_on_a_timeframe_its_bars_dont_divide_says_it_is_estimated(page):
    o = page["stockOff"]
    assert o["spec"] == "2m" and o["inds"]["rsi"]["shown"] > 100
    assert "no 1-minute bars of AAPL here" in o["heads"][0]["title"] and "estimate" in o["legend"][0]["title"]
