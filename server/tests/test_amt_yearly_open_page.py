"""The AMT Toolkit's yearly open (a Tatanka Charts addition) in the page itself: Chrome through Playwright
(amt_yearly_open_page.js) on a sim server with ES's stored minutes of the last 100 days and the year's first session. The
Toolkit on a 15m, 1m, 2000t, 16r and 1D chart (each loading its own history, the tick and range charts only days of it)
draws the prior day, week and month lines and both opens at the same prices on every one, yrOpen at the stored first
minute's open; the settings dialog has the yearly open's rows beside the weekly open's, shown and its alert off; Show
Yearly Open off on a chart takes the line off there. Screenshots (AMT_SHOTS, else the test's folder): the 15m and 1D charts
with wkOpen and yrOpen, and the dialog's group."""
import json
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from amt_parity import synth
from chartsrv import amt, amt_hub, sessions
from chartsrv.config import load_holidays
from chartsrv.models import Bar
from chartsrv.store import Store
from test_plus_price import ROOT, _playwright, _sim_server

STATIC = ("pdHigh", "pdLow", "pdPOC", "pdVAH", "pdVAL", "pwHigh", "pwLow", "pmHigh", "pmLow", "pmPOC", "pmVAH", "pmVAL",
          "wkOpen", "yrOpen")
YEAR_OPEN = 6912.25


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("yearly_open")
    shots = Path(os.environ.get("AMT_SHOTS") or tmp)
    shots.mkdir(parents=True, exist_ok=True)
    sessions.set_calendar(load_holidays(ROOT / "config"))
    try:
        with _sim_server(tmp / "data") as port:
            now = datetime.now(sessions.CT).replace(tzinfo=None, second=0, microsecond=0) - timedelta(minutes=3)
            o = amt_hub.year_first_open(amt.trading_date(now).year, "equity")
            first = []   # the year's first session, opening at YEAR_OPEN
            for k in range(23 * 60):
                t = o + k * 60_000
                if sessions.is_open(t, "equity"):
                    p = YEAR_OPEN + (k % 9 - 4) * 0.25 * (k > 0)
                    first.append(Bar(t=t, o=p, h=p + 0.5, l=p - 0.5, c=p, v=40))
            bars = synth(100, 11, now)
            shift = 6900.0 - bars[-1].c   # ending where the simulator trades on
            st = Store(tmp / "data" / "chart.db")
            st.insert_bars_if_missing("ES", first)
            st.insert_bars_if_missing("ES", [Bar(t=b.t, o=b.o + shift, h=b.h + shift, l=b.l + shift, c=b.c + shift, v=b.v) for b in bars])
            stored = st.db.execute("SELECT o FROM bars_1m WHERE symbol='ES' AND t=?", (o,)).fetchone()[0]
            st.close()
            r = subprocess.run(["node", str(Path(__file__).with_name("amt_yearly_open_page.js")), str(port), str(shots)],
                               capture_output=True, text=True, timeout=900, check=False)
    finally:
        sessions.set_calendar({"days": []})
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out, o, stored, shots


def test_every_chart_draws_the_same_lines_with_the_yearly_open(walk):
    out, o, stored, _ = walk
    assert stored == YEAR_OPEN
    base = {li[0]: li[1] for li in out["charts"]["15m"]["lines"] if li[0] in STATIC}
    assert set(base) == set(STATIC), base
    yr = next(li for li in out["charts"]["15m"]["lines"] if li[0] == "yrOpen")
    assert (yr[1], yr[2]) == (YEAR_OPEN, o)
    for spec, c in out["charts"].items():
        got = {li[0]: li[1] for li in c["lines"] if li[0] in STATIC}
        assert got == base, (spec, got)
        assert "Yearly open" not in c["warning"], (spec, c["warning"])
    # their engines: 1m on 1-minute bars, tick and range charts on 5, 15m on 15, 1D on 30; their own history short or long
    # (the tick chart only the simulator's trades since the server started: no stored trades to build more; the range
    # chart from those and, for the sessions before, from their 1-minute bars as far back as the 500 bars the page asks
    # for reach (older.py): 3.7 to 5.9 days over two weeks of clocks, by how far the synthetic prices moved, so 10 days
    # with margin, never the 15m chart's months)
    c = out["charts"]
    assert [c[s]["minutes"] for s in ("1m", "2000t", "16r", "15m", "1D")] == [1, 5, 5, 15, 30]
    day, now = 86_400_000, c["15m"]["last"]
    assert c["2000t"]["first"] > now - day and c["16r"]["first"] > now - 10 * day
    assert c["15m"]["first"] < now - 20 * day and c["1m"]["first"] < c["2000t"]["first"]


def test_the_dialog_has_the_yearly_opens_settings_beside_the_weekly_opens(walk):
    out, _, _, shots = walk
    names = [n for n, _ in out["dialog"]["rows"]]
    for wk, yrs in (("wk_open_style", ["yr_showOpen", "yr_c_open", "yr_open_width", "yr_open_style"]),
                    ("wk_open_offset", ["yr_open_lb_size", "yr_open_offset"]), ("wk_alert_open", ["yr_alert_open"])):
        i = names.index(wk)
        assert names[i + 1:i + 1 + len(yrs)] == yrs, names
    assert dict(out["dialog"]["rows"])["yr_showOpen"].startswith("Show Yearly Open")
    v = out["dialog"]["values"]
    assert (v["yr_showOpen"], v["yr_alert_open"], v["yr_open_style"], v["yr_open_lb_size"], v["wk_showOpen"]) == \
        (True, False, "Solid", "Normal", True)
    assert str(v["yr_open_width"]) == "2" and str(v["yr_open_offset"]) == "2"
    for f in ("es_15m_wkopen_yropen.png", "es_1D_wkopen_yropen.png", "amt_dialog_group8.png"):
        assert (shots / f).stat().st_size > 10_000, f


def test_show_yearly_open_off_takes_the_line_off_that_chart(walk):
    out, _, _, _ = walk
    assert out["off"]["own"] == {"yr_showOpen": False}
    assert "wkOpen" in out["off"]["names"] and "yrOpen" not in out["off"]["names"]
