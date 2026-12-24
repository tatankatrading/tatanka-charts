"""Alerts on the "ES levels on SPX" lines (kind lvidx): SPX's quotes against ES's daily levels converted with the day's
basis, the lines the chart draws, worked out on the server the same way (index_levels.answer, kept by AlertLines and
asked again as the chart asks: every minute, every 10 s around the open, at once on new levels), the provisional lines
before 08:31 CT and the switch to the open's. On test_index_levels.py's invented minutes of Monday Nov 23, 2026 (ES =
SPX + the day's basis, 19.25, at 08:31; the provisional one from Friday's close), its levels published at 08:15.

Bar for bar: at every second from 08:15 to 09:15 the server's lines are those web/studies.js ixBuild draws for the
latest day from the answer the chart has then (its own polls, its 10 days), and each fire is a crossing of a line as
drawn then. Then the API, the watchlist's quote feeding it (free_alerts), and the re-arm."""
import asyncio
import json
import subprocess

import pytest
from test_avwap import LIBS
from test_hunt_web_chart import needs_node
from test_index_levels import LEVELS, ROOT, Ext, all_spx, ask, ct, es_close, market, spx_close

from chartsrv import index_levels as il
from chartsrv import sessions
from chartsrv.alerts import AlertEngine
from chartsrv.models import Tick

DAY = "2026-11-23"


@pytest.fixture(autouse=True)
def calendar():
    sessions.set_calendar(json.loads((ROOT / "config/holidays.json").read_text()))
    yield


def engine(m, fired, *alerts):
    """An AlertEngine on the market's store with these lvidx alerts on SPX ((params, repeat) each), its lines from
    AlertLines on that market."""
    for params, repeat in alerts:
        m.store.add_alert("SPX", "lvidx", params, repeat, "", None)
    eng = AlertEngine(m.store, {}, None, fired.append)
    m.alerts = eng
    lines = il.AlertLines(m)
    eng.index_lines, eng.index_tick = lines.lines, lambda fut: 0.25
    return eng, lines


def at_clock(m, clock):
    """The market as of the clock: the levels seen by then, SPX's 1-minute bars that have begun (the index chart's source)."""
    m.levels.now = clock
    m.ext = Ext([x for x in all_spx() if x[0] < clock], [])


def run_day(tmp_path, quotes, alerts, start="08:15", end="09:15"):
    """A second-by-second clock from start to end: AlertLines.step each second (as its loop), each quote as SPX's value
    then. Returns (fires, refresh times, lines seen [(t, kind, lines)] at each refresh)."""
    m = market(tmp_path, LEVELS, Ext([], []))
    fired = []
    eng, lines = engine(m, fired, *alerts)
    asked, seen = [], []
    real = lines.refresh

    async def refresh(fut, now):
        asked.append(now)
        await real(fut, now)
        seen.append((now, lines.got[fut]["kind"], lines.got[fut]["lines"]))
    lines.refresh = refresh
    q = dict(quotes)

    async def go():
        for t in range(ct(f"{DAY}T{start}"), ct(f"{DAY}T{end}") + 1, 1000):
            at_clock(m, t)
            await lines.step(t)
            if t in q:
                eng.on_tick(Tick("SPX", t, q[t], 0, 0), free=True)
    asyncio.run(go())
    return fired, asked, seen


def prov_and_open(tmp_path):
    """The day's provisional lines (as at 08:20) and the open's (as at 08:40): name -> index level."""
    m = market(tmp_path, LEVELS, Ext([], []))
    out = []
    for hm in ("08:20", "08:40"):
        at_clock(m, ct(f"{DAY}T{hm}"))
        d = ask(m, ct(f"{DAY}T{hm}"), days=1)["days"][-1]
        out.append(({n: x for n, _, x in d["lines"]}, d["basis"]))
    return out


def test_the_alert_watches_the_provisional_lines_then_switches_to_the_opens_at_0831(tmp_path):
    """Before 08:31 SPX crossing the provisional S2 fires, named with its provisional basis; at the switch every line
    moves and takes a first look, so the open's S2, landing right on SPX's price, does not fire for that; SPX 1 point
    off it does not re-arm it (8 ticks are 2 points: back through it, nothing), 3 points off does, and the cross back
    fires, with the day's basis.
    An alert set to leave the provisional lines out fires only that second time."""
    (prov, pb), (opn, ob) = prov_and_open(tmp_path / "lines")
    assert pb["kind"] == "provisional" and ob == {**ob, "kind": "open", "value": 19.25}
    ps2, os2 = prov["S2"], opn["S2"]
    assert os2 == round(6035 - 19.25, 2) and ps2 == round(6035 - pb["value"], 2) and os2 < prov["S1"]
    t = lambda hm, s=0: ct(f"{DAY}T{hm}") + s * 1000   # noqa: E731
    quotes = [(t("08:20"), ps2 - 3), (t("08:30", 20), ps2 + 0.5), (t("08:30", 55), os2), (t("08:31", 20), os2),
              (t("08:35"), os2 + 1), (t("08:36"), os2 - 0.25), (t("08:38"), os2 + 3), (t("08:45"), os2 - 0.5), (t("08:46"), os2 - 0.25)]
    base = {"free": True, "future": "ES", "tolerance_ticks": 0, "rearm_ticks": 8}
    fired, asked, seen = run_day(tmp_path, quotes, [(base, True), ({**base, "prov": False}, True)])
    assert [(e["alert_id"], e["ts"], e["message"]) for e in fired] == [
        (1, t("08:30", 20), f"SPX touched S2 {ps2:.2f} (ES 6035.00, provisional basis {pb['value']:.2f}) (last {ps2 + 0.5:.2f})"),
        (1, t("08:45"), f"SPX touched S2 {os2:.2f} (ES 6035.00, basis 19.25) (last {os2 - 0.5:.2f})"),
        (2, t("08:45"), f"SPX touched S2 {os2:.2f} (ES 6035.00, basis 19.25) (last {os2 - 0.5:.2f})")]
    # asked as the chart asks: each minute to 08:31 (SPX's 08:30 bar still its last then: provisional, again in 10 s),
    # at 08:31:10 the open's basis, then each minute
    minutes = list(range(t("08:15"), t("08:31") + 1, 60_000))
    assert asked == minutes + list(range(t("08:31", 10), t("09:15") + 1, 60_000))
    assert [kind for at, kind, _ in seen] == ["provisional"] * len(minutes) + ["open"] * (len(asked) - len(minutes))


CHART = LIBS + """
const D = JSON.parse(require('fs').readFileSync(process.argv.at(-1), 'utf8'));
const out = D.jobs.map(([ans, bars, now, set]) => {
  const x = ixBuild(ans, bars.map(([t, c]) => ({ t, o: c, h: c, l: c, c })), ixClean(set), { now });
  const d = x.latest;
  return d && d.live ? { date: d.date, prov: d.prov, lines: d.lines.map(([n, es, px]) => [n, px]) } : null;
});
console.log(JSON.stringify(out));
"""


@needs_node
@pytest.mark.parametrize("prov", [True, False])
def test_bar_for_bar_the_server_watches_the_lines_the_chart_draws(tmp_path, prov):
    """The chart's own polls (its answer of 10 days, asked again at its poll_ms, from 08:15) and ixBuild's latest day
    drawn live at the close of each SPX minute from 08:15 to 09:15 (provisional lines on, and off as a copy can have
    them): at every minute the lines the server's alert watches are those, the same names and the same prices, the
    provisional ones until the chart switches, and none where the chart draws none."""
    _, asked, seen = run_day(tmp_path / "srv", [], [({"free": True, "future": "ES", "tolerance_ticks": 0, "rearm_ticks": 8,
                                                      **({} if prov else {"prov": False})}, True)])
    m = market(tmp_path / "chart", LEVELS, Ext([], []))
    polls, t, end = [], ct(f"{DAY}T08:15"), ct(f"{DAY}T09:15")
    while t <= end:
        at_clock(m, t)
        a = ask(m, t, days=10)
        polls.append((t, a))
        t += max(il.POLL_MIN_MS, a["poll_ms"])
    assert [p for p, _ in polls] == asked   # the same moments
    jobs, want = [], []
    for minute in range(ct(f"{DAY}T08:15"), end, 60_000):
        now = minute + 60_000 - 1
        ans = [a for p, a in polls if p <= now][-1]
        bars = [x for x in all_spx() if ct("2026-11-20T08:30") <= x[0] < now]
        jobs.append([ans, bars, now, {} if prov else {"prov": False}])
        got = [g for g in seen if g[0] <= now][-1]
        want.append(None if not got[2] or (got[1] == "provisional" and not prov) else
                    {"prov": got[1] == "provisional", "lines": [[n, x] for n, _, x in got[2]]})
    f = tmp_path / "jobs.json"
    f.write_text(json.dumps({"jobs": jobs}))
    r = subprocess.run(["node", "-", str(f)], input=CHART, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    drawn = [None if d is None else {"prov": d["prov"], "lines": d["lines"]} for d in json.loads(r.stdout.strip().split("\n")[-1])]
    assert drawn == want
    assert sum(d is not None for d in drawn) >= (60 if prov else 44)
    assert any(d and d["prov"] for d in drawn) == prov and any(d and not d["prov"] for d in drawn)


def test_new_levels_are_asked_for_at_once_and_a_line_moved_onto_price_does_not_fire(tmp_path):
    """New levels at 09:00:02 (a paste, the levels file): the lines are asked for again on the next second, not at the
    next minute. Every line moved 5 points, S1 right onto SPX's price: it takes a first look and does not fire (as
    the old S1, armed 5 points away, would have on that price); 3 points off and back, it fires."""
    from test_index_levels import Levels, lv
    m = market(tmp_path, LEVELS, Ext([], []))
    fired = []
    eng, lines = engine(m, fired, ({"free": True, "future": "ES", "tolerance_ticks": 0, "rearm_ticks": 8}, True))
    t0 = ct(f"{DAY}T09:00")

    async def go():
        at_clock(m, t0)
        await lines.step(t0)
        assert lines.due["ES"] == t0 + 60_000
        s1 = {n: x for n, _, x in lines.got["ES"]["lines"]}["S1"]
        eng.on_tick(Tick("SPX", t0, s1 - 5, 0, 0), free=True)   # first look: armed, 5 points away
        m.levels = Levels([(ct(f"{DAY}T08:15"), lv(DAY, 6060)), (t0 + 2000, lv(DAY, 6055))])
        lines.levels_changed()   # (Market.levels_changed)
        at_clock(m, t0 + 3000)
        await lines.step(t0 + 3000)
        moved = {n: x for n, _, x in lines.got["ES"]["lines"]}["S1"]
        for k, px in enumerate((moved, moved + 3, moved - 0.25)):
            eng.on_tick(Tick("SPX", t0 + 4000 + k * 1000, px, 0, 0), free=True)
        return s1, moved
    s1, moved = asyncio.run(go())
    assert moved == s1 - 5
    assert [e["ts"] for e in fired] == [t0 + 6000] and fired[0]["message"].startswith(f"SPX touched S1 {moved:.2f} (ES 6042.50, basis 19.25)")


def test_the_api_and_the_index_quotes(tmp_path, monkeypatch):
    """POST /api/alerts takes an lvidx alert on SPX (ES's, by the chart) and NDX (NQ's), with its provisional lines or
    not; not on ES (a future), AAPL, or a future the index has no levels of. Its re-arm is PATCHed as a level alert's.
    SPX is quoted while it is on, and its quotes (the watchlist's, as a price alert's) are checked against the lines."""
    from fastapi.testclient import TestClient

    from chartsrv import market as market_mod
    from chartsrv.app import app, M
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "none")
    monkeypatch.setenv("CHART_QUOTES_FEED", "none")
    with TestClient(app) as c:
        ok = c.post("/api/alerts", json={"symbol": "SPX", "kind": "lvidx", "tolerance_ticks": 1})
        assert ok.status_code == 201, ok.text
        a = ok.json()
        assert a["params"] == {"free": True, "future": "ES", "tolerance_ticks": 1, "rearm_ticks": 8} and a["repeat"] is True
        nq = c.post("/api/alerts", json={"symbol": "NDX", "kind": "lvidx", "prov": False}).json()
        assert nq["params"]["future"] == "NQ" and nq["params"]["prov"] is False
        for bad in ({"symbol": "ES"}, {"symbol": "AAPL"}, {"symbol": "SPX", "future": "CL"}):
            assert c.post("/api/alerts", json={**bad, "kind": "lvidx"}).status_code in (400, 422), bad
        assert c.patch(f"/api/alerts/{a['id']}", json={"rearm_ticks": 12}).json()["params"]["rearm_ticks"] == 12
        m = M()
        assert "SPX" in m.free_alerts.keys and "SPX" in m.watch_keys and "NDX" in m.watch_keys
        assert m.index_alerts.wanted() == {"ES", "NQ"}
        # the lines as AlertLines keeps them (not asked again meanwhile), and SPX's quotes through the watchlist's path
        m.index_alerts.due["ES"] = now_far = market_mod.now_ms() + 3_600_000
        m.index_alerts.got["ES"] = {"day": DAY, "kind": "open", "basis": 19.25, "lines": [["S2", 6035.0, 6015.75]]}
        events = []
        monkeypatch.setattr(m, "_on_alert", events.append)
        m.alerts.on_fire = events.append
        now = market_mod.now_ms()
        m.on_quote("SPX", 6010.0, 6000.0, source="yahoo", at=now)
        m.on_quote("SPX", 6012.0, 6000.0, source="yahoo", at=now + 15_000)
        m.on_quote("SPX", 6016.0, 6000.0, source="yahoo", at=now + 30_000)
        assert [e["message"] for e in events] == ["SPX touched S2 6015.75 (ES 6035.00, basis 19.25) (last 6016.00)"]
        assert m.index_alerts.due["ES"] == now_far


def test_the_basis_arithmetic_the_minutes_use():
    """(The invented minutes, as test_index_levels.py has them: ES is SPX plus 19.25 at 08:31 on Nov 23.)"""
    assert round(es_close(ct(f"{DAY}T08:30")) - spx_close(ct(f"{DAY}T08:30")), 2) == 19.25
