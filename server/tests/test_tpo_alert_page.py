"""The TPO Profile's prior POC alert in the page itself: Chrome through Playwright (tpo_alert_page.js) on a sim server
with ES's stored minutes of the last 12 days. The TPO Profile's Studies row has the box, off by default; ticked on a 30m
chart it is on on the server with that chart's bars, hours and TPO settings, and the panel says the POC it watches, the
chart's own profile's; a reload keeps it; the chart's own Block Size changed, the panel says the alert runs on another
chart's; on a 1D chart it can be switched off but not on; unticked it is off on the server. Screenshots (TPO_ALERT_SHOTS,
else the test's folder): the Studies panel with the alert on and its POC, and the chart."""
import json
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from amt_parity import synth
from chartsrv import sessions
from chartsrv.models import Bar
from chartsrv.store import Store
from test_plus_price import _playwright, _sim_server

KEYS = ("FilterByTime", "SessionTime", "UseInstrumentHours", "BlockMinutes", "AutoRowHeight", "TargetRows", "RowHeightTicks",
        "ShiftAtRoll")


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("tpo_alert")
    shots = Path(os.environ.get("TPO_ALERT_SHOTS") or tmp)
    shots.mkdir(parents=True, exist_ok=True)
    with _sim_server(tmp / "data") as port:
        now = datetime.now(sessions.CT).replace(tzinfo=None, second=0, microsecond=0) - timedelta(minutes=3)
        bars = synth(12, 5, now)
        shift = 6900.0 - bars[-1].c   # ending where the simulator trades on
        st = Store(tmp / "data" / "chart.db")
        st.insert_bars_if_missing("ES", [Bar(t=b.t, o=b.o + shift, h=b.h + shift, l=b.l + shift, c=b.c + shift, v=b.v) for b in bars])
        st.close()
        r = subprocess.run(["node", str(Path(__file__).with_name("tpo_alert_page.js")), str(port), str(shots)],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out, shots


def test_off_by_default_then_on_with_the_charts_bars_and_settings(walk):
    out, shots = walk
    before = out["before"]
    assert before["server"] is None and before["panel"]["box"] is False and before["panel"]["shown"]
    assert before["panel"]["label"] == "Alert prior POC cross (this symbol)" and before["panel"]["alert"] == ""
    on = out["on"]["server"]
    assert (on["on"], on["minutes"], on["rth"], on["why"], on["session"]) == (True, 30, False, "", "0830-1500")
    assert on["set"] == {"FilterByTime": True, "SessionTime": "0830-1500", "UseInstrumentHours": True, "BlockMinutes": 30,
                         "AutoRowHeight": True, "TargetRows": 80, "RowHeightTicks": 8, "ShiftAtRoll": True}
    assert set(on["set"]) == set(KEYS)
    assert out["on"]["panel"]["box"] is True and "TPO prior POC alert on for ES" in out["on"]["toasts"]
    poc = f"{on['poc']:.2f}"
    assert out["on"]["panel"]["alert"].startswith(f"Alert on: watching the prior POC {poc} (") and "0830-1500 CT), 30-minute bars." \
        in out["on"]["panel"]["alert"], out["on"]["panel"]["alert"]
    # the chart's own profile of that session: the same POC (unless it completed less than a bar ago: the chart saves it
    # at its next bar)
    chart = out["chart"]
    if chart["poc"] is not None and not chart["live"]:
        assert chart["poc"] == on["poc"]
    else:
        assert chart["now"] - on["to"] < 30 * 60_000, chart
    assert (shots / "tpo_alert_panel.png").stat().st_size > 5_000 and (shots / "tpo_alert_chart.png").stat().st_size > 20_000


def test_a_reload_keeps_it_and_other_settings_are_said(walk):
    out, _ = walk
    assert out["reloaded"]["box"] is True and out["reloaded"]["alert"].startswith("Alert on: watching the prior POC ")
    assert "another chart" not in out["reloaded"]["alert"]
    assert out["other"]["alert"].endswith("It runs on another chart's bars or TPO settings: switch it off and on here for "
                                          "this chart's.")


def test_a_daily_chart_can_switch_it_off_not_on(walk):
    out, _ = walk
    assert out["daily_off"]["server"]["on"] is False and out["daily_off"]["panel"]["box"] is False
    assert out["daily_off"]["panel"]["info"] == "Needs a minute or hour chart."
    assert out["daily_on"]["server"]["on"] is False and out["daily_on"]["panel"]["box"] is False
    assert "The TPO alert needs a minute or hour chart" in out["daily_on"]["toasts"]
    assert out["again"]["on"] is True and out["again"]["minutes"] == 30
    assert out["off"]["server"]["on"] is False and out["off"]["panel"]["box"] is False and out["off"]["panel"]["alert"] == ""
