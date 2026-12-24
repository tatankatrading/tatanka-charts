"""Data from Interactive Brokers goes only to your own devices and the Discord channels you mark private.

IBKR licenses its market data for the subscriber's own use. So nothing worked out from it leaves the PC for a place
other people read or whose server reads the text: ntfy (its server reads every message) and a Discord channel others
can see. It may go to the app's own notifications, each only to your own devices, encrypted for each one (RFC 8291), so
the push services pass it on without reading it; and to a Discord channel only you can see:

- the alert channel (Connections > Discord), a private channel by its definition: private unless you untick its
  "Private channel: only you can see it";
- another Discord alert channel, or a chart-post channel (Connections > Discord: chart posts), once you tick it there
  (off until you do).


What counts as Interactive Brokers data, by the source the app records for each value:
- a future whose trades come from the Interactive Brokers futures feed (Market.trade_owner: Connections > Futures
  feed): every alert on it (price, drawn line, level, study, If/Then, indicator and channel, order flow, AMT, TPO,
  gap) and its chart;
- a quote IBKR sent (Market.quotes' "src"): the watchlist takes NinjaTrader's, then IBKR's, then Yahoo's, so a future
  only quoted falls back to IBKR's while NinjaTrader is down. A stock's, an index's or a formula's price alert checked
  on one (a formula's part on a live future: its trades, as free_alerts reads it);
- a chart of IBKR's bars (ext.py's answer: its source; ExtBars.ibkr_seen), or one drawing volume profiles from IBKR's
  history (the page says so), and a price alert set or moved on one, or the price an order flow alert is asked for near:
  it may be one read off those bars or profiles ("Add alert at" on a profile's POC). That is kept with the alert (its
  params' "ibkr");
- an ES levels on SPX line worked out from IBKR's SPX, or from ES's trades when IBKR's futures feed supplies them
  (index_levels.AlertLines: the basis).

Such an alert goes to the app notifications and the private Discord alert channels only (Notifier.send_private),
whatever other channels are set: never ntfy, never another Discord channel. The Alerts tab's log of it says where it
went (the event's note, note()); with neither set up, nothing leaves the PC and the note says why (NONE). It still shows
and sounds on screen. Post to Discord on such a chart goes to a private chart-post channel only, and the server refuses
another. Every other alert and chart goes as before."""
import re

SOURCE = "Interactive Brokers"
IDS = {"ibkr", "ibkr_trades"}   # the IBKR quotes connection and the IBKR futures feed (ibkr_trades-2: another of it)
PRIVATE_LABEL = "Private channel: only you can see it"   # the tick on a Discord channel's card (Connections)
STAYS = "Interactive Brokers data stays off ntfy and public channels."
NONE = ("Nothing left this PC: Interactive Brokers data goes only to your app notifications and the Discord channels you "
        "mark private, and neither is set up (Connections > App notifications, or Private channel on a Discord channel). "
        "It stays off ntfy and public channels.")
POST_OFF = ("Off on this chart: Interactive Brokers data goes only to the Discord channels you mark private "
            "(Connections > Discord: chart posts, Private channel), and none is.")
POST_PRIVATE = "Interactive Brokers data on this chart: only to the channels you marked private."
POST_REFUSED = ("Not posted: this channel is not marked private, and Interactive Brokers data goes only to the Discord "
                "channels you mark private.")
_HOOK_ID = re.compile(r"/api/webhooks/(\d+)(?:/|$)")


def hook_id(url) -> str:
    """A Discord webhook's id (the number after /api/webhooks/), '' when there is none: one webhook whatever host name
    (discord.com, discordapp.com, ptb., canary.) or token it is written with."""
    m = _HOOK_ID.search(url) if isinstance(url, str) else None
    return m.group(1) if m else ""


def shared_hooks() -> dict[str, str]:
    """The Discord webhooks the server knows other people read, by name: a channel set to one of them is never private."""
    out: dict[str, str] = {}
    return out


def shared(url) -> bool:
    """Whether a Discord address is one of shared_hooks(), as text or as the same webhook (its id)."""
    u = url.strip() if isinstance(url, str) else ""
    return bool(u) and any(u == o or (hook_id(u) and hook_id(u) == hook_id(o)) for o in shared_hooks().values())


def where(app: int, discord: int) -> str:
    """"your app notifications", "your private Discord channel(s)", or both."""
    parts = (["your app notifications"] if app else []) + \
        ([f"your private Discord channel{'s' if discord > 1 else ''}"] if discord else [])
    return " and ".join(parts)


def note(took: list[str], failed: list[str]) -> str:
    """The Alerts tab's note on an alert on Interactive Brokers data, from the channels that took it and the ones that did
    not ("app", "discord", "discord-2"...): "Sent to your app notifications and your private Discord channel: ..."."""
    def count(names):
        return sum(1 for n in names if n == "app"), sum(1 for n in names if n != "app")
    ok, bad = where(*count(took)), where(*count(failed))
    if not ok and not bad:
        return NONE
    if not bad:
        return f"Sent to {ok}: {STAYS}"
    if ok:
        return f"Sent to {ok}; {bad} did not take it. {STAYS}"
    return f"Not sent: {bad} did not take it. {STAYS}"


def is_ibkr(source) -> bool:
    """Whether a recorded source (a quote's src, a trade owner, a chart's source) is Interactive Brokers'."""
    return isinstance(source, str) and re.sub(r"-\d+$", "", source) in IDS


def trades(m, root: str) -> bool:
    """Whether a chart future's trades come from Interactive Brokers (its futures feed supplies it)."""
    return is_ibkr((getattr(m, "trade_owner", None) or {}).get(root))


def quoted(m, key: str) -> bool:
    """Whether the quote shown now for a quote key is Interactive Brokers'."""
    q = (getattr(m, "quotes", None) or {}).get(key)
    return bool(q) and is_ibkr(q.get("src"))


def _parts(m, symbol: str) -> list[str]:
    from .formula import is_formula, symbols
    try:
        return symbols(symbol) if is_formula(symbol) else [symbol]
    except ValueError:
        return [symbol]


def value_why(m, symbol: str) -> str:
    """Why a free alert symbol's value now is Interactive Brokers data ("" when it is not): its quote, or a part's, as
    free_alerts.FreeAlerts._part reads them (a live future's part from its last trade, else its quote)."""
    from . import watchlists as wl
    from .formula import live_root
    for p in _parts(m, symbol):
        root = live_root(p, m.instruments)
        if root is not None and (getattr(m, "last_tick", None) or {}).get(root) is not None:
            if trades(m, root):
                return f"{root}'s trades come from {SOURCE}"
            continue
        if quoted(m, wl.quote_key(p, m.instruments)):
            return f"{p}'s quote came from {SOURCE}"
    return ""


def chart_why(m, symbol: str) -> str:
    """Why a chart of `symbol` shows Interactive Brokers data ("" when it does not), by the server's own records: a
    future fed by IBKR; a free-data chart whose latest bars came from IBKR (ExtBars.ibkr_seen); its live quote (which
    moves its last bar) from IBKR; a formula with any such part. Volume profiles from IBKR's history are the page's to
    say (only a chart that draws one shows them)."""
    from . import watchlists as wl
    from .formula import is_formula, live_root
    if symbol in m.instruments:
        return f"{symbol}'s trades come from {SOURCE}" if trades(m, symbol) else ""
    parts = _parts(m, symbol) if is_formula(symbol) else [symbol]
    for p in parts:
        root = live_root(p, m.instruments)
        if root is not None:
            if trades(m, root):
                return f"{root}'s trades come from {SOURCE}"
            continue
        ext = getattr(m, "ext", None)
        if ext is not None and p in getattr(ext, "ibkr_seen", {}):
            return f"{p}'s chart came from {SOURCE}"
        if quoted(m, wl.quote_key(p, m.instruments)):
            return f"{p}'s quote came from {SOURCE}"
    return ""


def lvidx_why(m, a) -> str:
    """An ES levels on SPX alert's lines worked out from IBKR's index bars, or from ES's trades IBKR supplies."""
    from .index_levels import SOURCES
    fut = a.params.get("future")
    got = (getattr(getattr(m, "index_alerts", None), "got", None) or {}).get(fut) or {}
    if got.get("index_from") == SOURCES["ibkr"]:
        return f"its lines are worked out from {SOURCE}' index bars"
    if got.get("es_from") == "feed" and trades(m, fut):
        return f"its lines are worked out from {fut}'s trades, which come from {SOURCE}"
    return ""


def alert_why(m, ev: dict) -> str:
    """Why a fired alert (its event) is Interactive Brokers data ("" when it is not): what fired it or a number in its
    text came from IBKR. Read as it fires, from the sources recorded then (the quote or trade it was checked on)."""
    aid = ev.get("alert_id")
    a = m.alerts.alerts.get(aid) if aid is not None and getattr(m, "alerts", None) is not None else None
    sym = ev.get("symbol") or ""
    if a is not None:
        if a.params.get("ibkr"):
            return f"it was set on a chart of {SOURCE} data"
        if a.params.get("free"):   # what it is checked on now: its quote (an ES levels on SPX line: its basis too)
            return value_why(m, a.symbol) or (lvidx_why(m, a) if a.kind == "lvidx" else "")
        sym = a.symbol
    if sym in m.instruments and trades(m, sym):
        return f"{sym}'s trades come from {SOURCE}"
    return ""
