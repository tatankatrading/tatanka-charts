"""Headlines for the page tests of the Headlines view (test_headlines_page.py): a few days of them, invented, put
straight into a test server's database. Nothing here reads a site."""
import json
import sqlite3
import time

from chartsrv import headline_rules as hr

MIN, HOUR, DAY = 60_000, 3_600_000, 86_400_000
# (minutes ago, title, tags, source, how, summary, the other sources that carried it)
ROWS = [
    (3, "Trump delays tariffs on Canada until March", ["SPY", "EWC", "USO", "GM"], "alpaca", "time", "", []),
    (9, "Nvidia unveils a new chip for smaller data centers, shipping by summer", ["NVDA"], "alpaca", "time", "", []),
    (14, "Fed's Waller: no rush on rate cuts while inflation is sticky", [], "fed_speeches", "time", "", ["alpaca"]),
    (22, "OPEC+ agrees to hold output through the first quarter", ["USO", "XOM"], "alpaca", "time", "", []),
    (31, "Acme (NASDAQ:ACME) price target raised to $41 at Example Securities", ["ACME"], "alpaca", "time", "", []),
    (33, "10 stocks with unusual options activity this afternoon", ["NVDA", "AMD", "GME", "AMC", "PLTR", "SOFI", "RIVN", "NIO", "F", "T"], "alpaca", "time", "", []),
    (47, "Example Wire: ports reopen after a two-day stoppage on the Gulf Coast", [], "u1", "seen", "", []),
    (52, "Gold hits a record as Treasury yields fall", ["GLD", "TLT"], "alpaca", "time", "", []),
    (61, "Federal Reserve Board announces approval of application by Example Bancorp", [], "fed_press", "time", "", []),
    (64, "Apple supplier sees stronger demand into the new year", ["AAPL"], "alpaca", "time", "", []),
    (66, "Consumer Price Index for All Urban Consumers", [], "bls", "time", "All items +0.3% in November, seasonally adjusted; +2.7% over the last 12 months", ["alpaca"]),
    (67, "CPI rises 0.3% in November, core 0.2%", ["SPY", "QQQ", "TLT"], "alpaca", "time", "", []),
    (68, "Stock futures climb after inflation data", ["SPY", "QQQ"], "alpaca", "time", "", []),
    (95, "Short-Term Energy Outlook released", [], "eia_press", "time", "", []),
    (130, "Google appeals ruling on its ad business", ["GOOGL", "GOOG"], "alpaca", "time", "", []),
    (300, "Statement on bank supervision", [], "fed_press", "day", "", []),
    (1500, "Jobless claims hold near 220,000", ["SPY"], "alpaca", "time", "", []),
    (1560, "Eversource outlines its winter plan", ["ES"], "alpaca", "time", "", []),
    (1700, "Crude slips as inventories build", ["USO", "BNO"], "alpaca", "time", "", []),
    (2900, "Government shutdown averted as Senate passes a stopgap", ["SPY"], "alpaca", "time", "", []),
]
FEED = {"id": "u1", "name": "Example Wire", "url": "https://wire.example/feed", "every": 15, "on": True}


def prepare(db_path, rows=ROWS):
    """A database for a test server not yet started: the feed of the trader's own in its settings, and the rows."""
    from chartsrv.headlines import SCHEMA, SETTING
    from chartsrv.store import Store
    st = Store(db_path)
    st.db.executescript(SCHEMA)
    st.set_setting(SETTING, {"feeds": [FEED], "last_feed": 1})
    st.close()
    return add(db_path, rows)


def add(db_path, rows, now=None):
    """Puts rows (as ROWS) into a server's database, times counted back from now; their ids, first to last."""
    now, ids = now or int(time.time() * 1000), []
    db = sqlite3.connect(db_path, timeout=20)
    try:
        with db:
            for i, (ago, title, tags, src, how, summary, also) in enumerate(rows):
                t = now - ago * MIN
                url = f"https://www.{'benzinga.com' if src == 'alpaca' else 'example.gov'}/{i}"
                ids.append(db.execute("INSERT INTO headlines (source, guid, title, url, summary, tags, t, how, seen, url_key, title_key, also) "
                                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                                      (src, f"{src}{t}{i}", title, url, summary, json.dumps(tags), t, how, t + 20_000, hr.url_key(url),
                                       hr.title_key(title), json.dumps(also))).lastrowid)
    finally:
        db.close()
    return ids
