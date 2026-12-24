"""What a year's Journal costs a running server: 275 days of ES and NQ minutes, their levels, 5,000 trades on four accounts.
Slow (it builds a database of that size) and about time, so it runs only when asked: JOURNAL_LOAD=1."""
import asyncio
import json
import os
import random
import time
from datetime import date, timedelta
from pathlib import Path

import pytest

from chartsrv import journal_notes, journal_report as jr, journal_stats as js, sessions
from chartsrv.config import load_instruments
from chartsrv.store import Store

MIN = 60_000
FIRST, LAST = date(2025, 12, 1), date(2026, 12, 18)


def build(path):
    st, rng, d, days, close = Store(path), random.Random(1), FIRST, [], {}
    px = {"ES": 6900.0, "NQ": 25000.0}
    while d <= LAST:
        if d.weekday() < 5:
            days.append(d)
            a = sessions.day_open(d)
            for sym in px:
                rows, c = [], px[sym]
                for i in range(1380):
                    o, c = c, round((c + rng.choice((-1, 0, 1)) * rng.randint(0, 8) * .25) * 4) / 4
                    rows.append((a + i * MIN, o, max(o, c) + .5, min(o, c) - .5, c, rng.randint(10, 900), 0))
                    close[sym, a + i * MIN] = c
                st.insert_rows_if_missing(sym, rows)
                px[sym] = c
                p = round(c)
                st.db.execute("INSERT INTO levels_kept VALUES (?,?,?,?,?,?)", (sym, d.isoformat(), a + 15 * 60 * MIN, "link", "x", json.dumps(
                    [["PIVOT", p, 0]] + [[f"RES{i}", p + i * 12.0, -1] for i in range(1, 6)] + [[f"SUPP{i}", p - i * 12.0, 1] for i in range(1, 6)])))
        d += timedelta(days=1)
    fills = []
    for k in range(5000):
        a, sym, i = sessions.day_open(rng.choice(days)), rng.choice(("ES", "NQ")), rng.randint(930, 1300)
        j, s = i + rng.randint(1, 40), rng.choice((-1, 1))
        for x, side in ((i, s), (j, -s)):
            ts = a + x * MIN + k % 50_000
            fills.append((f"Sim{100 + k % 4}", f"{len(fills):032x}", sym, f"{sym} 12-26", ts, close[sym, ts - ts % MIN], 1, side, 50., 2.04, "o", "n"))
    st.db.executemany("INSERT INTO fills VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", fills)
    st.db.commit()
    return st


async def lateness(job):
    """How late (ms) the event loop is while the job runs, the 99th percentile and the most, and how long the job took."""
    late, on = [], True

    async def beat():
        while on:
            t = time.perf_counter()
            await asyncio.sleep(.002)
            late.append((time.perf_counter() - t - .002) * 1000)
    b = asyncio.create_task(beat())
    await asyncio.sleep(.3)
    late.clear()
    t = time.perf_counter()
    out = await job()
    took, on = time.perf_counter() - t, False
    await b
    late.sort()
    return out, took, late[int(len(late) * .99)], late[-1]


@pytest.mark.skipif(not os.environ.get("JOURNAL_LOAD"), reason="JOURNAL_LOAD is not set: a year's database is built for it")
def test_a_year_s_report_leaves_the_event_loop_alone(tmp_path):
    """The whole year with every card, in its thread: the loop (the live chart's bars and quotes) is late by under 50 ms. The answer is made ready there as well."""
    st = build(tmp_path / "load.db")
    now = sessions.day_open(LAST) + 1400 * MIN
    inst = load_instruments(Path(__file__).resolve().parents[2] / "config")
    first, last, start, end = jr.period("all", None, None, now)
    snap = {"source": "live", "first": first, "last": last, "start": start, "end": end, "now": now, "only": js.parse_only([]), "unit": "trade", "view": "full",
            "limit": 300, "offset": 0, "instruments": inst, "settings": journal_notes.settings(st), "rolls": jr.rolls(st), "daily": None, "accounts": st.fill_accounts()}
    for limit in (300, 20_000):   # the full view, then all of it for the CSV file
        snap["limit"] = limit
        raw, took, p99, most = asyncio.run(lateness(lambda: asyncio.to_thread(lambda: jr.encoded(jr.build(st.path, st, snap)))))
        got = json.loads(raw)
        print(f"\n{len(got['trades'])} of {got['total']} trades, {len(raw):,} bytes in {took:.2f} s; the event loop late by {p99:.1f} ms (99%), {most:.1f} ms at most")
        assert got["total"] > 4500 and got["levels"]["yes"]["n"] > 500 and len(got["groups"]) > 8
        assert most < 50, (limit, took, p99, most)
