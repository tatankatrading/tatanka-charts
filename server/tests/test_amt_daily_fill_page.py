"""The AMT Toolkit's Fill From Daily Bars When Minutes Are Short (a Tatanka Charts addition) in the page itself: Chrome
through Playwright (amt_daily_fill_page.js) on a server (amt_daily_fill_server.py: no live feed, Yahoo's daily bars from a
file) whose store holds ES's minutes and trades from the previous week's Tuesday 17:00 CT open only. The Toolkit on a
15m, 1m, 2000t, 16r and 1D chart draws the prior week and month (from Yahoo's days before the stored minutes and the
stored days) and every other line at the same prices on every one, with the same Daily ATR (seeded with the daily bars:
under 14 days of minutes), and says so in its status; the settings dialog has the setting in Global Settings, on, with
its hint; off on a chart, that chart's lines and ATR are the stored minutes' only. Screenshots (AMT_SHOTS, else the
test's folder): the 15m and 1D charts and the dialog's group."""
import contextlib
import json
import os
import random
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from chartsrv import amt, sessions
from chartsrv.amt_daily import trade_dates
from chartsrv.amt_runner import ct, epoch_ms
from chartsrv.config import load_holidays
from chartsrv.models import Bar, Tick
from chartsrv.store import Store
from test_plus_price import ROOT, _playwright

STATIC = ("pdHigh", "pdLow", "pdPOC", "pdVAH", "pdVAL", "pwHigh", "pwLow", "pmHigh", "pmLow", "wkOpen")
FILLED = ("pwHigh", "pwLow", "pmHigh", "pmLow")


@contextlib.contextmanager
def _server(data: Path, rows: Path):
    """amt_daily_fill_server.py on a free port over a data dir of its own (CHART_FEED none: only the stored bars and
    trades); stopped after."""
    for sub in ("config", "levels", "backups", "feeds"):
        (data / sub).mkdir(parents=True, exist_ok=True)
    for f in (ROOT / "config").glob("*.json"):
        shutil.copy(f, data / "config" / f.name)
    env = {k: v for k, v in os.environ.items() if not k.startswith("CHART_")}
    env.update({"CHART_DB": str(data / "chart.db"), "CHART_CONFIG_DIR": str(data / "config"), "CHART_FEED": "none",
                "CHART_QUOTES_FEED": "none", "CHART_LEVELS_DIR": str(data / "levels"), "CHART_SYMBOLS_ONLINE": "0",
                "CHART_RESTART_EXEC": "0", "CHART_DB_WATCH": "0", "CHART_UPDATE_REPO": "none",
                "CHART_BACKUP_DIR": str(data / "backups"), "CHART_FEEDS_DIR": str(data / "feeds")})
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = open(data / "server.log", "w")
    srv = subprocess.Popen([sys.executable, str(Path(__file__).with_name("amt_daily_fill_server.py")), str(port), str(rows)],
                           cwd=ROOT / "server", env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(120):
            try:
                urllib.request.urlopen(f"{base}/api/health", timeout=2)
                break
            except OSError:
                time.sleep(0.5)
        req = urllib.request.Request(f"{base}/api/setup", data=b'{"step":0,"done":true}', method="PUT",
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5)
        yield port
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except subprocess.TimeoutExpired:
            srv.kill()
        log.close()


def _data(now: datetime):
    """ES's minutes from the previous week's Tuesday 17:00 CT open to `now` (a random walk on the tick near 6900), four
    trades a minute for the last two sessions (the tick and range charts' bars), and Yahoo's daily rows: a stored day's
    from its minutes (the same contract), the days before made up near the same prices."""
    rng, c = random.Random(21), 6900.0
    td = amt.trading_date(now)
    start = amt.week(td) - timedelta(days=6) + timedelta(hours=17)
    bars, t = [], start
    while t < now:
        ms = epoch_ms(t)
        if sessions.is_open(ms, "equity"):
            o = c
            c = round((c + rng.choice([-1, 0, 1]) * rng.randint(0, 6) * 0.25) * 4) / 4
            bars.append(Bar(t=ms, o=o, h=max(o, c) + rng.randint(0, 3) * 0.25, l=min(o, c) - rng.randint(0, 3) * 0.25, c=c,
                            v=40 + rng.randint(0, 40)))
        t += timedelta(minutes=1)
    since = sessions.previous_session_start(sessions.session_start(epoch_ms(now)))
    ticks = [Tick("ES", b.t + k * 10_000, px, max(1, b.v // 4), 0) for b in bars if b.t >= since
             for k, px in enumerate((b.o, b.h, b.l, b.c))]
    stored: dict = {}
    for b in bars:
        stored.setdefault(amt.trading_date(ct(b.t)).date(), []).append(b)
    rows, d = [], td.date() - timedelta(days=420)
    for d in trade_dates(d, td.date(), "equity"):
        ms = stored.get(d)
        if ms:
            o, h, lo, cl = ms[0].o, max(b.h for b in ms), min(b.l for b in ms), ms[-1].c
        else:
            k = d.toordinal()   # (near the stored prices: the lines in the screenshot)
            cl = 6900.0 + (k * 37 % 41 - 20) * 0.5
            o, h, lo = cl - 2.0, cl + 6.0 + k % 5, cl - 6.0 - k % 4
        rows.append({"t": sessions.day_open(d), "o": o, "h": h, "l": lo, "c": cl, "v": 1000})
    return bars, ticks, rows, stored, td.date()


def _want(kind: str, start, rows, stored, first):
    """The period's high and low, worked out here: Yahoo's day before the stored minutes, the stored day from then."""
    by = {(sessions.to_ct(r["t"]) + timedelta(hours=7)).date(): r for r in rows}
    end = start + timedelta(days=7) if kind == "week" else (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    hs, ls = [], []
    for d in trade_dates(start, end, "equity"):
        if d < first:
            hs.append(by[d]["h"])
            ls.append(by[d]["l"])
        else:
            hs.append(max(b.h for b in stored[d]))
            ls.append(min(b.l for b in stored[d]))
    return max(hs), min(ls)


@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("daily_fill")
    shots = Path(os.environ.get("AMT_SHOTS") or tmp)
    shots.mkdir(parents=True, exist_ok=True)
    sessions.set_calendar(load_holidays(ROOT / "config"))
    try:
        now = datetime.now(sessions.CT).replace(tzinfo=None, second=0, microsecond=0) - timedelta(minutes=3)
        bars, ticks, rows, stored, today = _data(now)
        (tmp / "data").mkdir()
        st = Store(tmp / "data" / "chart.db")
        st.insert_bars_if_missing("ES", bars)
        st.write(ticks, [])
        st.close()
        (tmp / "yahoo.json").write_text(json.dumps({"ES=F": rows}))
        first = min(stored)
        wk = amt.week(datetime(today.year, today.month, today.day)).date() - timedelta(days=7)
        mo = (today.replace(day=1) - timedelta(days=1)).replace(day=1)
        want = {"week": _want("week", wk, rows, stored, first), "month": _want("month", mo, rows, stored, first)}
        with _server(tmp / "data", tmp / "yahoo.json") as port:
            r = subprocess.run(["node", str(Path(__file__).with_name("amt_daily_fill_page.js")), str(port), str(shots)],
                               capture_output=True, text=True, timeout=900, check=False)
    finally:
        sessions.set_calendar({"days": []})
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out, want, bars[0].t, shots


def test_every_chart_draws_the_same_lines_from_the_daily_bars(walk):
    out, want, first_t, _ = walk
    base = {li[0]: li[1] for li in out["charts"]["15m"]["lines"] if li[0] in STATIC}
    assert set(base) == set(STATIC), base
    assert (base["pwHigh"], base["pwLow"]) == want["week"] and (base["pmHigh"], base["pmLow"]) == want["month"]
    atr = out["charts"]["15m"]["dash"][5]
    t = ct(first_t)
    since = f"stored minutes start {t:%b} {t.day} {t:%H:%M} CT"
    for spec, c in out["charts"].items():
        got = {li[0]: li[1] for li in c["lines"] if li[0] in STATIC}
        assert got == base, (spec, got)
        assert c["dash"][5] == atr, (spec, c["dash"])   # the same Daily ATR ("---" outside the dashboard's hours)
        for words in (f"Prior week high/low from daily bars: {since}.", f"Prior month high/low from daily bars: {since}.",
                      f"Daily ATR from daily bars: {since}."):
            assert words in c["warning"], (spec, c["warning"])
        assert "Loading daily ATR" not in c["warning"], (spec, c["warning"])
    # their engines: 1m on 1-minute bars, tick and range charts on 5, 15m on 15, 1D on 30; the tick and range charts'
    # own bars from the stored trades of two sessions only
    c = out["charts"]
    assert [c[s]["minutes"] for s in ("1m", "2000t", "16r", "15m", "1D")] == [1, 5, 5, 15, 30]
    assert c["1D"]["first"] < first_t   # the 1D chart shows Yahoo's days before the stored minutes


def test_the_setting_is_in_global_settings_on_by_default_with_its_hint(walk):
    out, _, _, shots = walk
    names = [n for n, _ in out["dialog"]["rows"]]
    assert names[-3:] == ["daily_fill", "tzguard_enable", "inst_hours"], names
    assert dict(out["dialog"]["rows"])["daily_fill"].startswith("Fill From Daily Bars When Minutes Are Short")
    assert out["dialog"]["checked"] is True and out["dialog"]["hint"].startswith("Tatanka Charts addition")
    for f in ("es_15m_daily_fill.png", "es_1D_daily_fill.png", "amt_dialog_group1.png"):
        assert (shots / f).stat().st_size > 10_000, f


def test_off_on_a_chart_its_lines_are_the_stored_minutes_only(walk):
    out, _, _, _ = walk
    assert out["off"]["own"] == {"daily_fill": False}
    assert not set(FILLED) & set(out["off"]["names"]) and "wkOpen" in out["off"]["names"]
    assert "daily bars" not in out["off"]["warning"] and out["off"]["dash"][5] == "---"
