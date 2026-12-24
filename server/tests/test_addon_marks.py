"""Add-on 25: what the add-on queued while the server was away waits for the server's V line before it goes (3 s at
most: a server before 23 sends none), so a catch-up NinjaTrader raised meanwhile keeps its 7th field (NinjaTrader's own
time) and the server keeps it once. Add-on 24 sent the queue as it connected, before the V line came: every T line of a
queued catch-up went without its 7th field (0 of 301), and the server stored it twice (Dec 11 2026: the server
restarted by an update, ZN 823 trades, RTY 54; Dec 10: MNQ 63). The real add-on (TatankaChartFeed.cs) in
addon_csharp/MarkHarness.cs, against a server here that sends its V line 150 ms after HELLO, or none."""
import shutil
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HARNESS = Path(__file__).resolve().parent / "addon_csharp"
# scenario -> (root, the V line its server sends 150 ms after HELLO, or None: a server before 23)
SCENARIOS = {"queued": ("ZN", "V|25"), "queued-old-server": ("ZB", None), "nowait": ("ZF", "V|25"),
             "connected": ("ZT", "V|25"), "full": ("ZC", None), "quotes": ("ZS", None), "backlog": ("ZK", "slow"),
             "hold": ("ZR", "late"), "hold-nowait": ("ZM", "late"), "hold-old": ("ZL", None), "hold-full": ("ZQ", None),
             "hold-reconnect": ("ZE", "drop")}
pytestmark = pytest.mark.skipif(not (shutil.which("mcs") and shutil.which("mono")), reason="needs mono")


@pytest.fixture(scope="module")
def heard(tmp_path_factory):
    """Per scenario: its T lines as its server got them, and when each came (s after the connection's HELLO). The
    servers: one sends V|25 150 ms after each HELLO (as the server's gf.requests might take: a server of 25 with add-on
    26), one sends none (before 23), one reads slowly, one sends V|26 only 2 s after HELLO (late), and one that closes
    its first connection 1 s after HELLO with no V line (stopped: an update) and sends V|26 on the next (drop)."""
    got: dict[str, list] = {name: [] for name in SCENARIOS}
    by_root = {root: name for name, (root, _) in SCENARIOS.items()}
    socks = []

    def server(v):
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        socks.append(srv)
        conns = []

        def serve(conn):
            conns.append(conn)
            with conn, conn.makefile("r", encoding="utf-8") as f:
                t0 = None
                for line in f:
                    line = line.strip()
                    if t0 is None and line.startswith("HELLO|"):
                        t0 = time.monotonic()
                        if v == "drop" and len(conns) == 1:   # gone 1 s on, its V line never sent
                            threading.Timer(1.0, conn.shutdown, args=(socket.SHUT_RDWR,)).start()
                        elif v == "drop":
                            threading.Timer(0.15, conn.sendall, args=(b"V|26\n",)).start()
                        elif v == "late":   # (a server busy at the hello: the add-on's queue half full goes first)
                            threading.Timer(2.0, conn.sendall, args=(b"V|26\n",)).start()
                        elif v:
                            threading.Timer(0.15, conn.sendall, args=(b"V|25\n",)).start()
                        if v == "slow":   # reads nothing for a second: the add-on's queue still going when V comes
                            time.sleep(1)
                    elif line[:2] in ("T|", "C|", "Q|") and (name := by_root.get(line.split("|")[1])):
                        got[name].append((line, time.monotonic() - t0))

        def accept():
            while True:
                try:
                    conn, _ = srv.accept()
                except OSError:
                    return
                threading.Thread(target=serve, args=(conn,), daemon=True).start()
        threading.Thread(target=accept, daemon=True).start()
        return srv.getsockname()[1]

    work = tmp_path_factory.mktemp("marks")
    exes = {}
    for v in ("V|25", None, "slow", "late", "drop"):
        port = server(v)
        d = work / str(port)
        d.mkdir()
        src = (ROOT / "ninjatrader" / "TatankaChartFeed.cs").read_text(encoding="utf-8")
        (d / "TatankaChartFeed.cs").write_text(src.replace("Port     = 8801;", f"Port     = {port};"), encoding="utf-8")
        exes[v] = d / "marks.exe"
        r = subprocess.run(["mcs", "-langversion:Latest", "-r:System.Core.dll", f"-out:{exes[v]}", str(HARNESS / "Stubs.cs"),
                            str(d / "TatankaChartFeed.cs"), str(HARNESS / "MarkHarness.cs")], capture_output=True, text=True)
        assert r.returncode == 0, r.stdout + r.stderr

    def run(name):
        root, v = SCENARIOS[name]
        mode = "queued" if name.startswith("queued") else name
        r = subprocess.run(["mono", str(exes[v]), mode, root], capture_output=True, text=True, timeout=90)
        assert r.returncode == 0, r.stderr
    try:
        with ThreadPoolExecutor(len(SCENARIOS)) as pool:
            list(pool.map(run, SCENARIOS))
        time.sleep(0.3)
    finally:
        for srv in socks:
            srv.close()
    return got


def marked(lines):
    return sum(len(line.split("|")) == 7 for line, _ in lines if line.startswith("T|"))


def trades(lines):
    return [x for x in lines if x[0].startswith("T|")]


def test_a_catch_up_queued_while_the_server_was_away_keeps_its_own_time(heard):
    lines = trades(heard["queued"])
    assert len(lines) == 301 and marked(lines) == 300   # its first trade sets the second the others are older than
    assert all(at >= 0.15 for _, at in lines)          # (after the V line, not before)


def test_without_the_wait_none_of_it_was_marked(heard):
    """As add-on 24 sent it: the queue went out as the add-on connected, before the V line said the server takes a 7th
    field, so Send left it off every line."""
    lines = trades(heard["nowait"])
    assert len(lines) == 301 and marked(lines) == 0 and min(at for _, at in lines) < 0.15


def test_a_server_before_23_gets_the_queue_after_3_s_unmarked(heard):
    lines = trades(heard["queued-old-server"])
    assert len(lines) == 301 and marked(lines) == 0   # (a server before 23 would drop a line of 7 fields)
    first = min(at for _, at in lines)
    assert 2.9 <= first < 4.5


def test_connected_first_the_catch_up_is_marked_as_before(heard):
    lines = trades(heard["connected"])
    assert len(lines) == 301 and marked(lines) == 300


def test_nothing_queued_is_dropped_for_the_wait(heard):
    """More than the queue holds (200,000) comes while it waits for a V line that never comes: it goes as soon as the
    queue is half full, so none is dropped (the queue drops its oldest when full)."""
    lines = trades(heard["full"])
    assert len(lines) == 210_000 and len({x[0].split("|")[2] for x in lines}) == 210_000
    assert min(at for _, at in lines) < 2.9   # (not after the 3 s: half full first)


def test_a_watchlist_futures_quotes_come_after_its_queued_contract_line(heard):
    lines = [x for x, _ in heard["quotes"]]
    first_q = next(k for k, x in enumerate(lines) if x.startswith("Q|ZS|"))
    assert any(x.startswith("C|ZS|") and x.endswith("|quote") for x in lines[:first_q])


def test_a_big_queue_sent_before_the_v_line_came_still_marks_what_goes_after_it(heard):
    """Over half the queue's room (180,000 lines) waiting: it goes at once, before the V line comes (nothing dropped
    for the wait); the 7th field is read for each line as it goes, so the catch-up queued last goes marked (it went
    unmarked when one reading served the whole queue)."""
    lines = trades(heard["backlog"])
    assert len(lines) == 301 and marked(lines) == 300


# --- add-on 26: a marked trade the queue reaches before the V line came waits for it ----------------------------------

def test_a_marked_trade_the_queue_reaches_before_the_v_line_waits_for_it(heard):
    """Over half the queue's room waiting (120,000 lines of another market): it goes at once, before the V line (here
    2 s after HELLO: a busy server). The catch-up queued behind them waits for the line from its first marked trade, and
    the 50 trades queued after it with it: all 300 marked, none before the line, nothing dropped or out of order."""
    lines = trades(heard["hold"])
    assert len(lines) == 351 and marked(lines) == 300
    cu = [x for x in lines if not x[0].split("|")[2].startswith("19")]
    assert len(cu) == 301 and all(at >= 1.95 for line, at in cu if len(line.split("|")) == 7)
    after = [x for x in lines if x[0].split("|")[2].startswith("19")]
    assert lines[-50:] == after and [x[0].split("|")[2] for x in after] == [str(1900000000000 + k) for k in range(50)]


def test_without_the_hold_that_catch_up_goes_unmarked(heard):
    """The same with the wait turned off (VersionWaitMs 0, no hold either: as add-on 25 sent a half-full queue): the
    catch-up went before the V line came, every line of it without its 7th field (the server stores it untagged, and
    fix_catchup cannot tell it from real trades). That is what add-on 26's hold closes."""
    lines = trades(heard["hold-nowait"])
    assert len(lines) == 351 and marked(lines) == 0 and max(at for _, at in lines) < 1.95


def test_to_a_server_before_23_the_held_trade_goes_after_3_s_unmarked(heard):
    """No V line ever comes (a server before 23): the held trade goes 3 s after connecting, without its 7th field (such a
    server would drop a line of 7 fields), the rest after it in order; nothing lost or stuck."""
    lines = trades(heard["hold-old"])
    assert len(lines) == 351 and marked(lines) == 0
    cu = [x for x in lines if not x[0].split("|")[2].startswith("19")]
    first_marked = cu[1]   # (its first line: NinjaTrader's last trade, unmarked; then the 300 it marked)
    assert 2.9 <= first_marked[1] < 4.5 and lines[-50:] == [x for x in lines if x[0].split("|")[2].startswith("19")]


def test_the_hold_ends_before_the_queue_would_drop_a_line(heard):
    """While the held trade waits (no V line), 160,000 more lines are queued: at three quarters of the queue's room it
    goes, unmarked, before the 3 s; all 160,351 lines come, none dropped (the queue drops its oldest when full), in
    order."""
    lines = trades(heard["hold-full"])
    assert len(lines) == 301 + 50 + 160_000 and marked(lines) == 0
    stamps = [int(x[0].split("|")[2]) for x in lines]
    assert stamps[301:] == [1900000000000 + k for k in range(50)] + [2000000000000 + k for k in range(160_000)]
    assert lines[1][1] < 2.9   # (the held one: the queue's room, not the 3 s)


def test_a_held_trade_over_a_connection_the_server_closes_goes_on_the_next(heard):
    """The server closes the connection 1 s after HELLO, no V line sent (stopped by an update), while a marked trade
    waits for that line: the add-on's reader sees the connection end and nothing more is written into it (lines written
    into a closed connection are lost: 64 of 351 were, the held one among them); the add-on connects again 5 s later and
    the held trade goes first there, after that server's V line: all 351 lines once, in order, the 300 marked ones
    marked."""
    lines = trades(heard["hold-reconnect"])
    assert len(lines) == 351 and marked(lines) == 300
    raised = [("112.5", "3")] + [(repr(112.5 + (k % 3) * 0.015625), str(1 + k % 7)) for k in range(300)]   # (CatchUp)
    assert [tuple(x[0].split("|")[3:5]) for x in lines[:301]] == raised
    assert [x[0].split("|")[2] for x in lines[301:]] == [str(1900000000000 + k) for k in range(50)]
    assert all(at >= 0.15 for line, at in lines if len(line.split("|")) == 7)   # (after the second one's V line)
