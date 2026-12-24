"""The app for test_amt_daily_fill_page.py: uvicorn on chartsrv.app, Yahoo's daily bars read from a file instead of the
network (ExtBars._yahoo, as the in-process tests fake it), and ES's roll calendar (amt_daily.ROLL_WINDOWS) left out: the
page test's days follow the clock, so a roll week of ES's never takes the prior week's line away on the day it runs (the
roll rule has its own tests in test_amt_daily_fill.py). Everything else is the app as it runs.
    python amt_daily_fill_server.py <port> <yahoo rows: JSON {ticker: [rows]}>"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import uvicorn  # noqa: E402

from chartsrv import amt_daily, ext  # noqa: E402

ROWS = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))


async def _yahoo(self, ticker: str, spec: str, prepost: bool = False):
    if spec != "1D" or ticker not in ROWS:
        raise ValueError(f"Yahoo has no {ticker}")
    return [dict(r) for r in ROWS[ticker]], {}


ext.ExtBars._yahoo = _yahoo
amt_daily.ROLL_WINDOWS["ES"] = ((), None)
uvicorn.run("chartsrv.app:app", host="127.0.0.1", port=int(sys.argv[1]), loop="asyncio", log_level="warning")
