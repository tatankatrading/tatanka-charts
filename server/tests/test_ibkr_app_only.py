"""Data from Interactive Brokers goes only to your own devices and the Discord channels you mark private
(ibkr_rule.py): an alert whose trigger or any number in its text came from IBKR goes to the app notifications and the
private Discord alert channels, never ntfy or another Discord channel, and its log says where it went; with neither set
up nothing leaves the PC and the log says why. Post to Discord on a chart of IBKR's data goes to a private chart-post
channel only, the server refusing another. Every other alert and chart is as before. The values are invented."""
import asyncio
import base64
import json
import logging
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient
from test_hunt_web_chart import needs_node, run_app
from test_review_fixes import build_market

from chartsrv import ibkr_rule
from chartsrv import market as market_mod
from chartsrv.flow_alerts import clean as flow_clean
from chartsrv.market import QUOTE_HOLD_MS
from chartsrv.models import Tick
from chartsrv.notify import Notifier

DISCORD = "https://discord.invalid/api/webhooks/1/alerts"   # never contacted: a mock transport answers
OTHER = "https://discord.invalid/api/webhooks/2/others"     # another Discord alert channel, not ticked private
NTFY = "https://ntfy.invalid/topic"
CHARTS = "https://discord.com/api/webhooks/9876/chartPOSTS_xyz-1"
CHARTS2 = "https://discord.com/api/webhooks/9877/chartROOM_xyz-2"
ALERTS = "https://discord.com/api/webhooks/9878/alertS_xyz-3"
ALERTS2 = "https://discord.com/api/webhooks/9879/scalpS_xyz-4"
NOON = 1794938400000   # Tue Nov 17 2026 12:00 CT: the market is open whenever the tests run
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


@pytest.fixture(autouse=True)
def _noon(monkeypatch):
    monkeypatch.setattr(market_mod, "now_ms", lambda: NOON)


class Push:
    """The app's notifications on `n` devices (webpush.Push's count and send)."""

    def __init__(self, n=1):
        self.n, self.sent = n, []

    def count(self):
        return self.n

    async def send(self, title, message, tag=""):
        self.sent.append((title, message))
        return self.n


def rig(tmp_path, monkeypatch, devices=1, private=("discord",), extra=()):
    """A market whose alerts go to a Discord webhook (private by its definition unless `private` leaves it out), an ntfy
    topic, any `extra` Discord channels (id, url) (not private unless named in `private`), all answered here with every
    request kept, and the app notifications of `devices` devices; every page message kept."""
    m, _ = build_market(tmp_path, monkeypatch)
    out = []

    def answer(req):
        out.append((str(req.url), req.content.decode()))
        return httpx.Response(200)
    n = Notifier(httpx.AsyncClient(transport=httpx.MockTransport(answer)), DISCORD, NTFY)
    n.push = m.push = Push(devices)
    n.extra = [(cid, "discord", url) for cid, url in extra]
    n.private = set(private)
    m.notifier = n
    heard = []
    m.broadcast = heard.append
    return m, out, heard


async def settle():
    for _ in range(10):
        await asyncio.sleep(0)


def events(m):
    return {e["message"]: e for e in m.store.list_events(50)}


def forms(v: float) -> set[str]:
    """How a number may be printed: as a whole number and with 1 to 4 decimals, with and without a thousands comma."""
    out = {str(int(v)), f"{int(v):,}"}
    for d in (1, 2, 3, 4):
        out |= {f"{v:.{d}f}", f"{v:,.{d}f}"}
    return out


SENT_BOTH = ("Sent to your app notifications and your private Discord channel: Interactive Brokers data stays off ntfy "
             "and public channels.")


def test_an_alert_on_an_ibkr_quote_goes_to_the_app_and_the_private_channel_never_ntfy_or_another_one(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    m, out, heard = rig(tmp_path, monkeypatch, extra=[("discord-2", OTHER)])
    m.store.add_alert("ZIM", "price", {"price": 17.83, "direction": "cross", "free": True}, False, "")
    m.alerts_changed()

    async def go():
        m.on_quote("ZIM", 17.80, 17.5, source="ibkr")
        m.on_quote("ZIM", 17.86, 17.5, source="ibkr")
        await settle()
    asyncio.run(go())
    msg = "ZIM crossed above 17.83 (last 17.86)"
    assert m.push.sent == [("ZIM alert", msg)]
    assert [u for u, _ in out] == [DISCORD] and msg in out[0][1]   # the private channel; never ntfy, never discord-2
    ev = events(m)[msg]
    assert (ev["delivered"], ev["note"]) == ("discord,app", SENT_BOTH)
    assert ibkr_rule.note(["discord", "app"], []) == SENT_BOTH
    assert [h for h in heard if h["type"] == "alert"][0]["event"]["message"] == msg   # on screen as ever
    sent = [h for h in heard if h["type"] == "alert_sent"]
    assert sent == [{"type": "alert_sent", "id": ev["id"], "ts": ev["ts"], "delivered": "discord,app", "note": SENT_BOTH}]
    assert SENT_BOTH in caplog.text and "ZIM's quote came from Interactive Brokers" in caplog.text
    assert m.notifier.last["app"][0] is True and m.notifier.last["discord"][0] is True
    assert "ntfy" not in m.notifier.last and "discord-2" not in m.notifier.last


def test_an_extra_channel_ticked_private_gets_it_and_the_alert_channel_unticked_does_not(tmp_path, monkeypatch):
    m, out, _ = rig(tmp_path, monkeypatch, devices=0, private=("discord-2",), extra=[("discord-2", OTHER)])
    m.store.add_alert("ZIM", "price", {"price": 17.83, "direction": "cross", "free": True}, False, "")
    m.alerts_changed()

    async def go():
        m.on_quote("ZIM", 17.80, 17.5, source="ibkr")
        m.on_quote("ZIM", 17.86, 17.5, source="ibkr")
        await settle()
    asyncio.run(go())
    msg = "ZIM crossed above 17.83 (last 17.86)"
    assert [u for u, _ in out] == [OTHER] and m.push.sent == []
    assert (events(m)[msg]["delivered"], events(m)[msg]["note"]) == (
        "discord", "Sent to your private Discord channel: Interactive Brokers data stays off ntfy and public channels.")


def test_an_alert_on_ninjatraders_trades_or_another_feeds_quote_goes_everywhere_as_before(tmp_path, monkeypatch):
    m, out, heard = rig(tmp_path, monkeypatch, extra=[("discord-2", OTHER)])
    m.store.add_alert("ES", "price", {"price": 7000.25, "direction": "cross"}, False, "")
    m.store.add_alert("ZTS", "price", {"price": 230.5, "direction": "cross", "free": True}, False, "")
    m.alerts_changed()
    now = market_mod.now_ms()

    async def go():
        m.on_tick(Tick("ES", now, 6999.75, 1, 1))
        m.on_tick(Tick("ES", now + 1, 7000.50, 1, 1))
        m.on_quote("ZTS", 230.0, 229.0, source="yahoo")
        m.on_quote("ZTS", 230.75, 229.0, source="yahoo")
        await settle()
    asyncio.run(go())
    es, zts = "ES crossed above 7000.25 (last 7000.50)", "ZTS crossed above 230.50 (last 230.75)"
    assert sorted(m.push.sent) == [("ES alert", es), ("ZTS alert", zts)]
    assert sorted(u for u, _ in out) == [DISCORD, DISCORD, OTHER, OTHER, NTFY, NTFY]
    assert any(es in body for u, body in out if u == DISCORD) and any(zts in body for u, body in out if u == NTFY)
    for msg in (es, zts):
        assert (events(m)[msg]["delivered"], events(m)[msg]["note"]) == ("discord,ntfy,app", "")
    assert not [h for h in heard if h["type"] == "alert_sent"]


def test_a_future_whose_quote_falls_back_to_ibkr_while_ninjatrader_is_silent_skips_ntfy(tmp_path, monkeypatch):
    """ZS1! only quoted (on a list, not charted): NinjaTrader's quote first; silent past the hold, IBKR's takes the row,
    and the cross on it is IBKR's. Back on NinjaTrader's, the next cross goes everywhere again."""
    m, out, _ = rig(tmp_path, monkeypatch)
    clock = [market_mod.now_ms()]
    monkeypatch.setattr(market_mod, "now_ms", lambda: clock[0])
    m.store.add_alert("ZS1!", "price", {"price": 1051.25, "direction": "cross", "free": True}, True, "")
    m.alerts_changed()

    async def go():
        m.on_quote("ZS1!", 1050.75, 1049.0, source="ninjatrader")
        clock[0] += QUOTE_HOLD_MS + 1_000   # NinjaTrader down: IBKR's quote fills in
        m.on_quote("ZS1!", 1051.50, 1049.0, source="ibkr")
        await settle()
        assert m.quotes["ZS1!"]["src"] == "ibkr" and [u for u, _ in out] == [DISCORD] and len(m.push.sent) == 1
        clock[0] += 120_000                 # back: NinjaTrader's quote outranks IBKR's at once
        m.on_quote("ZS1!", 1050.50, 1049.0, source="ninjatrader")
        await settle()
    asyncio.run(go())
    ib = "ZS1! crossed above 1051.25 (last 1051.50)"
    nt = "ZS1! crossed below 1051.25 (last 1050.50)"
    assert [t for _, t in m.push.sent] == [ib, nt]
    assert events(m)[ib]["note"] == SENT_BOTH and events(m)[nt]["delivered"] == "discord,ntfy,app"
    assert sorted(u for u, _ in out) == [DISCORD, DISCORD, NTFY] and [ib in b for u, b in out] == [True, False, False]
    assert all(nt in b for u, b in out[1:])


def test_an_alert_on_a_future_fed_by_ibkrs_futures_feed_goes_to_the_app_and_private_discord_every_kind(tmp_path, monkeypatch):
    """NQ's trades from the Interactive Brokers futures feed: its price alert, an order flow alert and a gap, AMT or TPO alert
    (Market._deliver straight, by its symbol) go to the app notifications and the private channel only, never ntfy."""
    m, out, _ = rig(tmp_path, monkeypatch)
    m.trade_owner = {"NQ": "ibkr_trades-2"}
    m.store.add_alert("NQ", "price", {"price": 21357.25, "direction": "cross"}, False, "")
    m.store.add_alert("NQ", "flow", flow_clean({"type": "big", "min": 50}, m.instruments["NQ"]), True, "")
    now = market_mod.now_ms()

    async def go():
        m.alerts_changed()
        m.on_tick(Tick("NQ", now, 21357.00, 1, 1))
        m.on_tick(Tick("NQ", now + 1, 21357.50, 1, 1))
        m.on_tick(Tick("NQ", now + 2, 21357.50, 80, -1))
        m.on_tick(Tick("NQ", now + 3, 21357.50, 1, 1))
        await m._deliver({"id": None, "alert_id": None, "symbol": "NQ", "ts": now, "price": 21357.5,
                          "message": "[NQ] Value area high reclaimed | close 21357.50"})
        await settle()
    asyncio.run(go())
    assert sorted(t for _, t in m.push.sent) == ["NQ big sell: 80 at 21357.50 (last 21357.50)",
                                                 "NQ crossed above 21357.25 (last 21357.50)",
                                                 "[NQ] Value area high reclaimed | close 21357.50"]
    assert [u for u, _ in out] == [DISCORD] * 3


def test_a_price_alert_set_on_ibkrs_data_is_kept_so_and_one_on_a_stock_with_ibkr_history_stored_is_not(tmp_path, monkeypatch):
    """One the page says it set on an IBKR chart (its bars, or volume profiles drawn from IBKR's history: "Add alert at"
    a POC), or moved there, or on a stock whose latest chart's bars came from IBKR, is kept so (params "ibkr") and goes
    to the app notifications and the private channel only, even on another feed's quote. A stock whose IBKR history is
    merely stored here is not IBKR's for that: its alert, set before or now, goes everywhere as before (no over-marking).
    The price an order flow alert is asked for near is one too, whoever feeds the future when it fires."""
    for k in ("CHART_DISCORD_WEBHOOK", "CHART_NTFY_URL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(tmp_path))
    monkeypatch.setenv("CHART_FEED", "none")
    monkeypatch.setenv("CHART_SYMBOLS_ONLINE", "0")
    from chartsrv.app import app
    with TestClient(app) as c:
        m = app.state.market
        db = sqlite3.connect(tmp_path / "chart.db")   # (the server's own connection is its thread's)
        with db:
            db.execute("INSERT INTO bars_source (symbol, size, source) VALUES ('ZIM', '1m', 'ibkr')")
        db.close()
        a = c.post("/api/alerts", json={"symbol": "ZIM", "kind": "price", "price": 17.83, "direction": "cross"}).json()
        assert a["params"] == {"price": 17.83, "direction": "cross", "free": True}   # its history stored: not by that
        b = c.post("/api/alerts", json={"symbol": "AAPL", "kind": "price", "price": 230.5, "direction": "cross"}).json()
        assert b["params"] == {"price": 230.5, "direction": "cross", "free": True}
        said = c.post("/api/alerts", json={"symbol": "MSFT", "kind": "price", "price": 410.0, "ibkr": True}).json()
        assert said["params"]["ibkr"] is True
        assert "ibkr" not in c.patch(f"/api/alerts/{b['id']}", json={"note": "x"}).json()["params"]
        moved = c.patch(f"/api/alerts/{b['id']}", json={"price": 231.0, "ibkr": True}).json()
        assert moved["params"]["ibkr"] is True   # dragged on an IBKR chart: kept so for good
        again = c.patch(f"/api/alerts/{b['id']}", json={"price": 232.0}).json()
        assert again["params"]["ibkr"] is True
        edited = c.post("/api/alerts", json={"symbol": "ZTS", "kind": "price", "price": 1.0, "replaces": said["id"]}).json()
        assert edited["params"]["ibkr"] is True   # an edit of one set so keeps it
        m.ext.ibkr_seen.add("QQQ")   # its latest chart's bars came from IBKR
        assert c.post("/api/alerts", json={"symbol": "QQQ", "kind": "price", "price": 500.0}).json()["params"]["ibkr"] is True

        def flow(near=None, **more):
            f = {"type": "big", "min": 50, **({"near": near} if near else {})}
            return c.post("/api/alerts", json={"symbol": "ES", "kind": "flow", "flow": f, **more}).json()
        at, lv = {"price": 6912.25, "ticks": 4}, {"levels": "all", "ticks": 4}
        assert not any("ibkr" in flow(n, **k)["params"] for n, k in ((at, {}), (None, {"ibkr": True}), (lv, {"ibkr": True})))   # no price of it
        told = flow(at, ibkr=True)
        assert told["params"]["ibkr"] is True and told["params"]["near"] == at
        assert flow(at, replaces=told["id"])["params"]["ibkr"] is True   # an edit of it
        m.trade_owner = {"ES": "ibkr_trades"}
        fed = flow(at)   # the server's own record: ES is IBKR's now
        assert fed["params"]["ibkr"] is True
        m.trade_owner = {}
        assert "ibkr" not in flow(replaces=fed["id"])["params"]   # its price taken off: none of its numbers is IBKR's
        was = c.post("/api/alerts", json={"symbol": "ES", "kind": "price", "price": 6912.25, "ibkr": True}).json()
        moved = flow(at, replaces=was["id"])
        assert moved["params"]["ibkr"] is True   # the price alert made one of these: the same price
        assert c.post("/api/alerts", json={"symbol": "ES", "kind": "price", "price": 6912.25, "replaces": moved["id"]}).json()["params"]["ibkr"] is True

    (tmp_path / "fire").mkdir()
    m, out, _ = rig(tmp_path / "fire", monkeypatch)
    m.store.add_alert("ZIM", "price", {"price": 17.83, "direction": "cross", "free": True, "ibkr": True}, False, "")
    m.store.add_alert("QQQ", "price", {"price": 500.25, "direction": "cross", "free": True}, False, "")   # set before
    m.store.add_alert("SPY", "price", {"price": 600.25, "direction": "cross", "free": True}, False, "")
    near = {"price": 6912.25, "ticks": 4}   # ES from NinjaTrader now, one set near a price while it was IBKR's
    m.store.add_alert("ES", "flow", {**flow_clean({"type": "big", "min": 50, "side": "buy", "near": near}, m.instruments["ES"]), "ibkr": True}, True, "")
    m.store.add_alert("ES", "flow", flow_clean({"type": "big", "min": 50, "side": "sell", "near": near}, m.instruments["ES"]), True, "")
    with m.store.db:   # IBKR's history of QQQ stored here: its alert is not IBKR's for that
        m.store.db.execute("INSERT INTO bars_source (symbol, size, source) VALUES ('QQQ', '30m', 'ibkr')")

    async def go():
        m.alerts_changed()
        now = market_mod.now_ms()
        for i, (n, side) in enumerate(((60, 1), (70, -1), (1, 1))):
            m.on_tick(Tick("ES", now + i, 6912.5, n, side))
        for sym, a, b in (("ZIM", 17.80, 17.86), ("QQQ", 500.0, 500.5), ("SPY", 600.0, 600.5)):
            m.on_quote(sym, a, a, source="yahoo")
            m.on_quote(sym, b, a, source="yahoo")
        await settle()
    asyncio.run(go())
    assert [t.split(" (last")[0] for _, t in m.push.sent] == [
        "ES big buy: 60 at 6912.50, 1 tick from 6912.25", "ES big sell: 70 at 6912.50, 1 tick from 6912.25",
        "ZIM crossed above 17.83", "QQQ crossed above 500.25", "SPY crossed above 600.25"]
    for one in ("ZIM", "ES big buy"):                                         # the private channel, never ntfy
        assert [u for u, b in out if one in b] == [DISCORD], one
    for sym in ("QQQ", "SPY", "ES big sell"):                                 # no IBKR data: everywhere, as before
        assert sorted(u for u, b in out if sym in b) == [DISCORD, NTFY], sym


@pytest.mark.parametrize("index_from, es_owner, app_only", [("IBKR", None, True), ("Yahoo", "ibkr_trades", True),
                                                         ("Yahoo", None, False)])
def test_es_levels_on_spx_lines_worked_out_from_ibkr_skip_ntfy(tmp_path, monkeypatch, index_from, es_owner, app_only):
    """The lines' basis from IBKR's SPX bars, or from ES's trades the IBKR futures feed supplies: the touch on Yahoo's
    SPX quote is IBKR's all the same (its line and basis are). From Yahoo's SPX and NinjaTrader's ES: as before."""
    m, out, _ = rig(tmp_path, monkeypatch)
    if es_owner:
        m.trade_owner = {"ES": es_owner}
    m.store.add_alert("SPX", "lvidx", {"free": True, "future": "ES", "tolerance_ticks": 0, "rearm_ticks": 8}, True, "")
    m.alerts_changed()
    m.index_alerts.got["ES"] = {"day": "2026-12-16", "kind": "open", "basis": 19.25, "lines": [["S2", 6035.0, 6015.75]],
                                "index_from": index_from, "es_from": "feed"}

    async def go():
        m.on_quote("SPX", 6020.00, 6000.0, source="yahoo")   # the first look: armed
        m.on_quote("SPX", 6015.75, 6000.0, source="yahoo")
        await settle()
    asyncio.run(go())
    msg = "SPX touched S2 6015.75 (ES 6035.00, basis 19.25) (last 6015.75)"
    assert [t for _, t in m.push.sent] == [msg]
    assert sorted(u for u, _ in out) == ([DISCORD] if app_only else [DISCORD, NTFY])
    assert events(m)[msg]["note"] == (SENT_BOTH if app_only else "")


def test_with_neither_set_up_nothing_leaves_the_pc_and_the_log_says_why(tmp_path, monkeypatch, caplog):
    """No device with app notifications and no Discord channel that counts as private (the alert channel unticked; an
    extra one not ticked): nothing leaves the PC, never ntfy or another channel instead, and the log says why."""
    caplog.set_level(logging.INFO)
    m, out, heard = rig(tmp_path, monkeypatch, devices=0, private=(), extra=[("discord-2", OTHER)])
    m.store.add_alert("ZIM", "price", {"price": 17.83, "direction": "cross", "free": True}, False, "")
    m.alerts_changed()

    async def go():
        m.on_quote("ZIM", 17.80, 17.5, source="ibkr")
        m.on_quote("ZIM", 17.86, 17.5, source="ibkr")
        await settle()
    asyncio.run(go())
    msg = "ZIM crossed above 17.83 (last 17.86)"
    assert out == [] and m.push.sent == []   # no fall back to ntfy or a public channel
    assert [h["event"]["message"] for h in heard if h["type"] == "alert"] == [msg]   # still on screen
    ev = events(m)[msg]
    assert (ev["delivered"], ev["note"]) == ("", ibkr_rule.NONE)
    assert ev["note"].startswith("Nothing left this PC") and "Connections > App notifications" in ev["note"]
    assert "Private channel" in ev["note"] and ibkr_rule.NONE in caplog.text


def test_the_note_says_what_took_it_and_what_did_not():
    stays = "Interactive Brokers data stays off ntfy and public channels."
    assert ibkr_rule.note(["app"], []) == f"Sent to your app notifications: {stays}"
    assert ibkr_rule.note(["discord", "discord-3"], []) == f"Sent to your private Discord channels: {stays}"
    assert ibkr_rule.note(["app"], ["discord"]) == f"Sent to your app notifications; your private Discord channel did not take it. {stays}"
    assert ibkr_rule.note([], ["app"]) == f"Not sent: your app notifications did not take it. {stays}"
    assert ibkr_rule.note([], []) == ibkr_rule.NONE


def test_no_ibkr_number_reaches_ntfy_or_a_channel_not_private(tmp_path, monkeypatch):
    """IBKR's numbers (a stock's quote, a future fed by IBKR, a formula with an IBKR part, an alert at an IBKR price)
    beside NinjaTrader's: every ntfy body and every body to a Discord channel not private is searched for each IBKR number
    as a whole number and with decimals; NinjaTrader's do reach them. The private channel has them all."""
    m, out, _ = rig(tmp_path, monkeypatch, extra=[("discord-2", OTHER)])
    m.trade_owner = {"NQ": "ibkr_trades"}
    for sym, p, free in (("ZIM", 17.83, True), ("NQ", 21357.25, False), ("ES", 6987.25, False), ("ZIM/ES1!", 0.00255, True)):
        m.store.add_alert(sym, "price", {"price": p, "direction": "cross", **({"free": True} if free else {})}, True, "")
    m.store.add_alert("ZTS", "price", {"price": 4321.75, "direction": "cross", "free": True, "ibkr": True}, True, "")
    m.alerts_changed()
    now = market_mod.now_ms()

    async def go():
        m.on_tick(Tick("ES", now, 6987.00, 1, 1))
        m.on_quote("ZIM", 17.80, 17.5, source="ibkr")
        m.on_quote("ZIM", 17.86, 17.5, source="ibkr")          # ZIM, and ZIM/ES1! (0.002556) crossed
        m.on_tick(Tick("NQ", now + 1, 21357.00, 1, 1))
        m.on_tick(Tick("NQ", now + 2, 21357.50, 1, 1))
        m.on_quote("ZTS", 4321.50, 4300.0, source="yahoo")
        m.on_quote("ZTS", 4322.00, 4300.0, source="yahoo")      # at an IBKR price, on Yahoo's quote
        m.on_tick(Tick("ES", now + 3, 6987.50, 1, 1))           # NinjaTrader's: everywhere
        await m._deliver({"id": None, "alert_id": None, "symbol": "NQ", "ts": now, "price": 21358.75,
                          "message": "[NQ] gap filled | close 21358.75"})
        await settle()
    asyncio.run(go())
    texts = [t for _, t in m.push.sent]
    assert len(texts) == 6 and "ES crossed above 6987.25 (last 6987.50)" in texts
    assert any(t.startswith("ZIM/ES1! crossed above") for t in texts)
    ibkr = [17.83, 17.86, 21357.25, 21357.50, 21358.75, 4321.75, 4322.00, 0.00255, 0.002556]
    bodies = [b for u, b in out if u != DISCORD]
    assert len(bodies) == 2 and all("6987.25" in b for b in bodies)   # ES's, to ntfy and to the channel not private
    assert sorted(u for u, b in out if u != DISCORD) == [OTHER, NTFY]
    mine = [b for u, b in out if u == DISCORD]   # the private channel: every alert, IBKR's numbers in full
    assert len(mine) == 6 and any("21357.25" in b for b in mine) and any("4,321.75" in b or "4321.75" in b for b in mine)
    for b in bodies:
        for v in ibkr:
            for f in forms(v) - {"0"}:
                assert f not in b, (f, b)
        assert "Interactive Brokers" not in b and "ZIM" not in b and "NQ" not in b


def _share(tmp_path, monkeypatch):
    logs = tmp_path / "logs"
    logs.mkdir(exist_ok=True)
    monkeypatch.setenv("CHART_DB", str(tmp_path / "chart.db"))
    monkeypatch.setenv("CHART_LEVELS_DIR", str(logs))
    monkeypatch.setenv("CHART_FEED", "none")
    monkeypatch.setenv("CHART_SYMBOLS_ONLINE", "0")
    monkeypatch.delenv("CHART_DISCORD_CHARTS_WEBHOOK", raising=False)
    from chartsrv.app import app
    return app, TestClient(app)


def test_post_to_discord_of_ibkr_data_goes_to_a_private_channel_only_and_the_server_refuses_another(tmp_path, monkeypatch):
    sent = []

    def discord(req):
        sent.append(req)
        return httpx.Response(200, json={"id": "1"})
    app, client = _share(tmp_path, monkeypatch)
    img = base64.b64encode(PNG).decode()
    with client as c:
        m = app.state.market
        m.notifier.client = httpx.AsyncClient(transport=httpx.MockTransport(discord))
        assert c.put("/api/connections/discord_charts", json={"discord_charts_webhook": CHARTS}).status_code == 200
        m.trade_owner = {"NQ": "ibkr_trades"}
        m.ext.ibkr_seen.add("ZIM")
        ch = c.get("/api/share/channels").json()
        assert ch["channels"] == [{"id": "discord_charts", "name": "Discord", "private": False}]   # off until ticked
        assert ch["ibkr_futures"] == ["NQ"] and ch["ibkr_off"] == ibkr_rule.POST_OFF and ch["ibkr_note"] == ibkr_rule.POST_PRIVATE
        ibkr = ({"symbols": ["NQ"]}, {"symbols": ["ZIM"]}, {"symbols": ["ES", "ZIM"]}, {"symbols": ["ES"], "ibkr": True},
                {"symbols": ["ZIM/SPY"]}, {"symbols": ["nq1!"]})
        for body in ibkr:   # a channel not ticked private: refused by the server, whatever the page did
            r = c.post("/api/share/discord", json={"caption": "x", "image": img, **body})
            assert r.status_code == 403 and r.json()["detail"] == ibkr_rule.POST_REFUSED, body
        assert sent == []
        r = c.post("/api/share/discord", json={"caption": "ES 5m", "image": img, "symbols": ["ES"]})
        assert r.status_code == 200, r.text   # no IBKR data: any channel, as before
        assert len(sent) == 1 and b"ES 5m" in sent[0].content
        # ticked private (Connections > Discord: chart posts): IBKR data goes there
        assert c.put("/api/connections/discord_charts", json={"private": True}).status_code == 200
        assert c.get("/api/share/channels").json()["channels"][0]["private"] is True
        card = next(x for x in c.get("/api/connections").json()["connections"] if x["id"] == "discord_charts")
        tick = next(f for f in card["fields"] if f["key"] == "private")
        assert tick["value"] is True and tick["label"] == "Private channel: only you can see it"
        for body in ibkr:
            r = c.post("/api/share/discord", json={"caption": "NQ", "image": img, **body})
            assert r.status_code == 200, (body, r.text)
        assert len(sent) == 1 + len(ibkr)
        # another chart-post channel, not ticked: refused for IBKR data, posted for the rest
        n = c.post("/api/connections", json={"type": "discord_charts", "discord_charts_webhook": CHARTS2, "name": "Room"}).json()["id"]
        m.trade_owner = {"NQ": "ibkr_trades"}   # (a saved connection works out the feeds again: no IBKR feed is set here)
        assert {x["id"]: x["private"] for x in c.get("/api/share/channels").json()["channels"]} == {"discord_charts": True, n: False}
        r = c.post("/api/share/discord", json={"caption": "x", "image": img, "channel": n, "symbols": ["NQ"]})
        assert r.status_code == 403 and r.json()["detail"] == ibkr_rule.POST_REFUSED
        assert c.post("/api/share/discord", json={"caption": "x", "image": img, "channel": n, "symbols": ["ES"]}).status_code == 200


def test_the_alert_channel_is_private_by_definition_the_others_once_ticked(tmp_path, monkeypatch):
    app, client = _share(tmp_path, monkeypatch)
    monkeypatch.delenv("CHART_DISCORD_WEBHOOK", raising=False)
    with client as c:
        m = app.state.market
        assert m.notifier.private == set()   # no webhook set: nothing private yet
        assert c.put("/api/connections/discord", json={"discord_webhook": ALERTS}).status_code == 200
        two = c.post("/api/connections", json={"type": "discord", "discord_webhook": ALERTS2, "name": "Scalps"}).json()["id"]
        assert m.notifier.private == {"discord"}
        cards = {x["id"]: x for x in c.get("/api/connections").json()["connections"]}
        ticks = {cid: next(f["value"] for f in cards[cid]["fields"] if f["key"] == "private") for cid in ("discord", two)}
        assert ticks == {"discord": True, two: False}
        assert c.put(f"/api/connections/{two}", json={"private": True}).status_code == 200
        assert c.put("/api/connections/discord", json={"private": False}).status_code == 200
        assert m.notifier.private == {two}
        assert [cid for cid, _ in m.notifier.private_discord()] == [two]
        assert c.put("/api/connections/discord", json={"private": "yes"}).status_code == 400
        assert m.s.discord_webhook == ALERTS   # the tick is no setting of its own


PARTS = ["chartOwnIbkr", "chartIbkr", "postNote", "postItems"]
JS = """
const S = { symbol: 'NQ', ext: null, st: {} };
let cmpLines = [], shareChannels = [{ id: 'discord_charts', name: 'Charts', private: false }], shareIbkr = new Set(['NQ']);
const shareOff = %s, shareNote = %s;
const document = { createElement: (tag) => ({ tag }) }, postDiscord = () => {};
const extMinutes = () => S.ext?.minutes === 'ibkr', vpKeys = () => ['prof', 'pvp'];
/*APP*/
const look = () => postItems().map((x) => (x.tag ? { note: x.textContent } : { label: x.label, off: !!x.disabled }));
const out = { nq: look(), nqOwn: chartOwnIbkr() };
S.symbol = 'ES'; out.es = look();
cmpLines = [{ sym: 'NQ' }]; out.esVsNq = look(); out.esVsNqOwn = chartOwnIbkr(); cmpLines = [];
S.symbol = 'ZIM'; S.ext = { ibkr: true }; out.zim = look(); out.zimOwn = chartOwnIbkr();
S.ext = { ibkr: false }; out.yahoo = look();
cmpLines = [{ sym: 'QQQ', ibkr: true }]; out.yahooVsIbkr = look(); cmpLines = [];
S.ext = { ibkr: false, minutes: 'ibkr' }; out.canProfile = chartOwnIbkr();
S.st = { pvp: true }; out.drawsProfile = chartOwnIbkr();
shareChannels = [{ id: 'discord_charts', name: 'Charts', private: false }, { id: 'discord_charts-2', name: 'Mine', private: true }];
out.drawsProfileTwo = look();
S.st = {}; out.notIbkrTwo = look();
var drawings = { ibkr: () => true };   // a range volume profile drawn from its history, before IBKR's quotes went off
S.ext = { ibkr: false, minutes: '' }; out.rangeStays = [chartOwnIbkr(), look()];
drawings = { ibkr: () => false }; S.ext = { ibkr: false, minutes: 'ibkr' }; out.rangeNot = chartOwnIbkr();
console.log(JSON.stringify(out));
"""


@needs_node
def test_the_post_to_discord_item_names_the_private_channels_on_an_ibkr_chart_or_says_why_it_is_off():
    out = run_app(PARTS, JS % (json.dumps(ibkr_rule.POST_OFF), json.dumps(ibkr_rule.POST_PRIVATE)))
    off = [{"label": "Post to Discord…", "off": True}, {"note": ibkr_rule.POST_OFF}]
    on = [{"label": "Post to Discord…", "off": False}]
    assert out["nq"] == off and out["zim"] == off and out["esVsNq"] == off and out["yahooVsIbkr"] == off
    assert out["es"] == on and out["yahoo"] == on
    # a price alert set on the chart is IBKR's by the chart's own data, not by a line compared on it; a stock whose
    # profiles could come from IBKR's history only while one is drawn
    assert out["nqOwn"] is True and out["zimOwn"] is True and out["esVsNqOwn"] is False
    assert out["canProfile"] is False and out["drawsProfile"] is True
    assert out["drawsProfileTwo"] == [{"label": "Post to Mine…", "off": False}, {"note": ibkr_rule.POST_PRIVATE}]
    assert out["notIbkrTwo"] == [{"label": "Post to Charts…", "off": False}, {"label": "Post to Mine…", "off": False}]
    # a range volume profile says itself what it was counted from, whatever the chart's source is by now
    assert out["rangeStays"] == [True, out["drawsProfileTwo"]] and out["rangeNot"] is False
    assert ibkr_rule.POST_OFF == ("Off on this chart: Interactive Brokers data goes only to the Discord channels you mark "
                                  "private (Connections > Discord: chart posts, Private channel), and none is.")


@pytest.mark.parametrize("src, want", [("ibkr", True), ("ibkr_trades", True), ("ibkr_trades-3", True), ("ninjatrader", False),
                                       ("yahoo", False), ("alpaca", False), (None, False), ("ibkrx", False)])
def test_what_counts_as_interactive_brokers(src, want):
    assert ibkr_rule.is_ibkr(src) is want


