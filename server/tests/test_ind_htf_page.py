"""Standard indicators on a higher timeframe in the page itself: Chrome through Playwright (htf_page.js) on a sim server
with nine days of ES's 1-minute bars before the simulator's own hour, at 1400 x 900 in Central Time, on a 2-minute chart.
HTF_PAGE_SHOTS: where the screenshots go (default: the test's temp dir)."""
import json
import os
import random
import subprocess
import time
from pathlib import Path

import pytest
from test_plus_price import _playwright, _sim_server

from chartsrv import sessions
from chartsrv.config import load_holidays
from chartsrv.models import Bar
from chartsrv.store import Store

ROOT = Path(__file__).resolve().parents[2]
HOUR, QUARTER = 3_600_000, 900_000


def history(db: Path):
    """ES's 1-minute bars in every open minute from nine days ago to an hour and ten minutes ago (the simulator makes
    the last hour itself): a walk about 6900, where the simulator starts."""
    sessions.set_calendar(load_holidays(ROOT / "config"))
    rng, c, out = random.Random(17), 6900.0, []
    now = int(time.time() * 1000) // 60_000 * 60_000
    t = now - 9 * 86_400_000
    while t < now - 70 * 60_000:
        if sessions.is_open(t, "equity"):
            o = c
            c = o + rng.choice((-1, 1)) * rng.randint(0, 4) * 0.25 + (0.25 if c < 6880 else -0.25 if c > 6920 else 0)
            out.append(Bar(t=t, o=o, h=max(o, c) + rng.randint(0, 2) * 0.25, l=min(o, c) - rng.randint(0, 2) * 0.25, c=c,
                           v=rng.randint(50, 900), n=rng.randint(10, 90)))
        t += 60_000
    st = Store(db)
    st.insert_bars_if_missing("ES", out)
    st.close()
    sessions.set_calendar({"days": []})


@pytest.fixture(scope="module")
def page(tmp_path_factory):
    """One walk of the page (htf_page.js) for the tests below: what each step saw."""
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("htf")
    shots = Path(os.environ.get("HTF_PAGE_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    data = tmp / "data"
    data.mkdir()
    history(data / "chart.db")
    with _sim_server(data, {"CHART_SIM_WARMUP_MIN": "60"}) as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("htf_page.js")), str(port), str(shots)],
                           capture_output=True, text=True, timeout=900, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out


def changes(vals):
    """The bars whose value differs from the bar before's (both drawn)."""
    return [i for i in range(1, len(vals)) if vals[i][1] is not None and vals[i - 1][1] is not None and vals[i][1] != vals[i - 1][1]]


def at_a_close(vals, i, period):
    """Whether 2-minute bar i is the first to end at or after a close of `period` (one past the bar before's end): it
    ends with it, holds it, or comes first after a stretch with no bars (a quiet market, the simulator's start). Or the
    session ended inside its hour (an early close: 12:15 CT the day after Thanksgiving), the next bar a session later."""
    before, end = vals[i - 1][0] + 120_000, vals[i][0] + 120_000
    return end // period > before // period or (i + 1 < len(vals) and vals[i + 1][0] - vals[i][0] > HOUR)


def test_the_dialog_has_timeframe_and_wait_for_timeframe_closes(page):
    assert page["rows"] == ["Timeframe", "Wait for timeframe closes"] and page["waitBox"] is True
    assert page["choices"] == ["Chart", "3m", "5m", "10m", "15m", "30m", "1h", "2h", "4h", "1D", "1W", "1M", "Custom…"]   # (Custom…: one typed)
    assert page["start"]["recs"] == {"rsi": {"tf": None, "wait": None}, "ema": {"tf": None, "wait": None}}


def test_rsi_on_1h_steps_at_the_bar_that_ends_each_hour(page):
    """Wait on: a step line; the value changes only at the first 2-minute bar to end at or after an hour's close, and
    holds until the next one; the legend and the pane header say "RSI 14 3 · 1h" and "EMA 20 · 15m"."""
    o = page["on"]
    assert o["recs"] == {"rsi": {"tf": "1h", "wait": None}, "ema": {"tf": "15m", "wait": None}}
    assert o["inds"]["rsi"]["steps"] == [1, 1] and o["inds"]["ema"]["steps"] == [1]
    assert o["inds"]["rsi"]["shown"] > 1000 and o["htf"]["1h"] > 100 and o["htf"]["15m"] > 400
    assert any(h.startswith("RSI 14 3 · 1h") for h in o["heads"]) and any(t.startswith("EMA 20 · 15m") for t in o["legend"])
    v = page["rsiOn"]
    ch = changes(v)
    assert len(ch) > 20
    assert all(at_a_close(v, i, HOUR) for i in ch), [i for i in ch if not at_a_close(v, i, HOUR)][:5]
    e = page["emaOn"]
    eq = changes(e)
    assert all(at_a_close(e, i, QUARTER) for i in eq), [i for i in eq if not at_a_close(e, i, QUARTER)][:5]
    assert len(eq) > 3 * len(ch)


def test_wait_off_shows_the_forming_hour_and_the_closed_one_at_each_hours_end(page):
    """Off: plain lines, a value on every bar from the forming hour; at a bar that ends with an hour (at its close) the
    same as with Wait on (the hour closed); between, it moves with the bars."""
    o = page["off"]
    assert o["recs"]["rsi"] == {"tf": "1h", "wait": False} and o["inds"]["rsi"]["steps"] == [0, 0]
    on, off = dict(page["rsiOn"]), page["rsiOff"]
    ends = [i for i in range(len(off) - 1) if (off[i][0] + 120_000) % HOUR == 0 and off[i][1] is not None]
    assert len(ends) > 20 and all(off[i][1] == on[off[i][0]] for i in ends)
    assert len(changes(off)) > 10 * len(ends)


def test_the_data_window_and_the_picture_name_the_timeframe(page):
    """The data window names both copies with their timeframes; the saved picture the RSI's pane header, not the EMA's
    legend row on the price pane (a picture leaves the price pane's study names out)."""
    assert any(t.startswith("RSI 14 3 · 1h") for t in page["dwin"]) and any(t.startswith("EMA 20 · 15m") for t in page["dwin"])
    said = " ".join(page["picture"])
    assert "RSI 14 3 · 1h" in said and "EMA 20" not in said


def test_add_alert_watches_the_copys_timeframe(page):
    off, on = page["alertOff"], page["alertOn"]
    assert off["src"] == "i:rsi" and off["spec"] == "1h" and off["on"] == "bar" and "starts on Intrabar" in off["note"]
    assert on["spec"] == "1h" and on["on"] == "close" and "starts on Bar close" in on["note"]


def test_below_the_charts_timeframe_it_draws_nothing_and_says_why_by_time_on_a_tick_chart(page):
    h4 = page["h4"]
    assert h4["inds"]["rsi"]["shown"] == 0 and h4["inds"]["ema"]["shown"] == 0
    assert any("1h is below this chart's 4h" in h for h in h4["heads"]) and any("15m is below this chart's 4h" in t for t in h4["legend"])
    t = page["tick"]
    assert t["kind"] == "tick" and t["inds"]["rsi"]["shown"] > 10 and t["inds"]["rsi"]["steps"] == [1, 1] and page["tickLast"]["k"] > 10
    assert page["back"]["inds"]["rsi"]["shown"] > 1000


def test_replay_shows_each_bar_as_the_live_chart_does(page):
    """In bar replay each bar shows what the live chart shows for it, Wait on and off, at the start and after 40 steps:
    nothing from after the replay clock (the higher timeframe's bars to come are there, unused). Where the replay's
    bars start partway into an hour, Wait off shows nothing until the next hour starts."""
    live, live_ema = dict(page["live"]["on"]), dict(page["live"]["ema"])
    for r in page["replay"]:
        both = [(t, v) for t, v in r["rsi"] if v is not None and live.get(t) is not None]
        assert len(both) > 500 and all(live[t] == v for t, v in both), [(t, v, live[t]) for t, v in both if live[t] != v][:3]
        assert all(t < r["at"] for t, _ in r["rsi"])
        be = [(t, v) for t, v in r["ema"] if v is not None and live_ema.get(t) is not None]
        assert len(be) > 500 and all(live_ema[t] == v for t, v in be)
    assert page["replay"][1]["at"] > page["replay"][0]["at"]
    off, live_off = page["replayOff"], dict(page["liveOff"])
    both = [(t, v) for t, v in off["rsi"] if v is not None and live_off.get(t) is not None]
    assert len(both) > 500 and all(live_off[t] == v for t, v in both)


def test_templates_and_a_layouts_charts_keep_the_timeframes(page):
    assert page["tpl"] == [["rsi", "1h", False], ["ema", "15m", None]]
    assert len(page["cells"]) == 2
    for c in page["cells"]:
        assert c["recs"]["rsi"]["tf"] == "1h" and c["inds"]["rsi"]["shown"] > 100 and c["htf"]["1h"] > 100
