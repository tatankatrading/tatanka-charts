"""The app for practice trading's page tests (test_practice_page.py): no feed, ES's 1-minute bars
from Monday, Dec 7 2026 to noon of the 11th (a seeded walk on the tick, with the scripted morning of test_practice.py on the
10th from 08:30), trades stored for the 10th from 10:00 to 11:00, two real fills on the 10th, and daily levels kept for two
days. Run it by hand to look at the page: python tests/practice_server.py <folder> (prints its address)."""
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
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from test_practice import MORNING, ms  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MIN = 60_000


def bars_and_trades(day0=7):
    from chartsrv import sessions
    from chartsrv.models import Bar, Tick
    rng, out, ticks, c = random.Random(7), [], [], 6902.0
    t, end = ms(day0 - 1, 17), ms(11, 12)
    walk_from, walk_to = ms(10, 10), ms(10, 11)
    while t < end:
        if not sessions.is_open(t):
            t += MIN
            continue
        i = (t - ms(10, 8, 30)) // MIN
        if 0 <= i < len(MORNING):   # the scripted morning
            o, h, lo, c = MORNING[i]
        else:
            if i < 0 and i >= -20:   # the walk comes back to the morning's first price
                c += (6900 - c) / -i // 0.25 * 0.25
            hour = sessions.to_ct(t).hour
            size = 5 if 8 <= hour < 15 else 1
            o = c
            if walk_from <= t < walk_to:   # made of trades
                px, n = o, 0
                hi = low = o
                for _ in range(24):
                    n += rng.randint(500, 2400)
                    px += rng.choice((-2, -1, 0, 1, 2)) * 0.25
                    ticks.append(Tick("ES", t + n, px, rng.randint(1, 9), rng.choice((-1, 1))))
                    hi, low = max(hi, px), min(low, px)
                o, c, h, lo = ticks[-24].price, px, max(x.price for x in ticks[-24:]), min(x.price for x in ticks[-24:])
            else:
                c = o + rng.choice((-1, 1)) * rng.randint(0, size) * 0.25
                h, lo = max(o, c) + rng.randint(0, size // 2 + 1) * 0.25, min(o, c) - rng.randint(0, size // 2 + 1) * 0.25
        out.append(Bar(t=t, o=o, h=h, l=lo, c=c, v=rng.randint(50, 900)))
        t += MIN
    return out, ticks


def real_fill(ts, side, qty, price, i):
    return {"account": "Sim101", "symbol": "ES", "contract": "ES 12-26", "ts": ts, "price": price, "qty": qty, "side": side, "point_value": 50.0,
            "commission": 2.04 * qty, "exec_id": f"r{i}", "order_id": f"o{i}", "name": "Entry"}


def fill_database(path):
    from chartsrv import config, sessions
    from chartsrv.store import Store
    sessions.set_calendar(config.load_holidays(ROOT / "config"))
    st = Store(path)
    bars, ticks = bars_and_trades()
    st.insert_bars_if_missing("ES", bars)
    st.write(ticks, [])
    by = {b.t: b for b in bars}
    for i, (mi, side) in enumerate([(28, 1), (52, -1)]):
        t = ms(10, 8, mi)
        st.add_fill(real_fill(t, side, 1, by[t].c, i))
    with st.db:
        for d in (8, 10):
            lv = json.dumps([["Pivot", 6900.0, 0], ["R1", 6912.0, 1], ["S1", 6888.0, 2]])
            st.db.execute("INSERT INTO levels_kept VALUES (?,?,?,?,?,?)", ("ES", f"2026-12-{d:02d}", ms(d, 8, 15), "paste", "x", lv))
    st.close()


@contextlib.contextmanager
def server(data: Path, env_over: dict | None = None):
    """The app on a free port over a fresh folder; only this server is stopped after."""
    for sub in ("config", "levels", "backups", "feeds"):
        (data / sub).mkdir(parents=True, exist_ok=True)
    for f in (ROOT / "config").glob("*.json"):
        shutil.copy(f, data / "config" / f.name)
    if not (data / "chart.db").exists():
        fill_database(data / "chart.db")
    env = {k: v for k, v in os.environ.items() if not k.startswith("CHART_")}
    env.update({"CHART_DB": str(data / "chart.db"), "CHART_CONFIG_DIR": str(data / "config"), "CHART_FEED": "none", "CHART_QUOTES_FEED": "none",
                "CHART_LEVELS_DIR": str(data / "levels"), "CHART_SYMBOLS_ONLINE": "0", "CHART_RESTART_EXEC": "0", "CHART_DB_WATCH": "0",
                "CHART_UPDATE_REPO": "none", "CHART_BACKUP_DIR": str(data / "backups"), "CHART_FEEDS_DIR": str(data / "feeds"), **(env_over or {})})
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    log = open(data / "server.log", "a")
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "chartsrv.app:app", "--host", "127.0.0.1", "--port", str(port), "--loop", "asyncio"],
                           cwd=ROOT / "server", env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        base = f"http://127.0.0.1:{port}"
        for _ in range(120):
            try:
                urllib.request.urlopen(f"{base}/api/health", timeout=2)
                break
            except OSError:
                time.sleep(0.5)
        req = urllib.request.Request(f"{base}/api/setup", data=b'{"step":0,"done":true}', method="PUT", headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5)
        yield port
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except subprocess.TimeoutExpired:
            srv.kill()
        log.close()


if __name__ == "__main__":
    with server(Path(sys.argv[1])) as p:
        print(f"http://127.0.0.1:{p}/", flush=True)
        with contextlib.suppress(KeyboardInterrupt):
            time.sleep(float(sys.argv[2]) if len(sys.argv) > 2 else 3600)
