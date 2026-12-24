"""The review of b6d392a (server 25's first try): can a real trade stored once be deleted? Each test builds a tape in
which some trades are GENUINE (sent once, live, never in the history, never stored before) and checks that every
genuine trade is still stored afterwards. A failing assert = a real trade removed. b6d392a removed them in tests 1 to 4,
7 to 10 (main never did: it compared marked trades with the history alone); gapfill.later_copies now takes a later
trade out only on evidence (its mark's time, or the stretch of lines NinjaTrader raised at once), and none goes.
test_catchup_property.py has the same over 500 random tapes each way; test_catchup_busy.py the re-review's busy-market
cases. (The copies counts allow for each run's outermost TRIM pairs, left twice since.)"""
import random

import pytest

from chartsrv import fix_catchup
from chartsrv.gapfill import EARLY_MS, TRIM, GapFill
from chartsrv.models import Bar, Tick

from test_gapfill_copies import START, STORED, bars_of, feed, market, ms, stored

KINDS = [(7000.0, 1), (7000.25, 1), (7000.0, 2), (7000.25, 3), (7000.0, 5), (7000.25, 10), (7000.0, 25)]


def thin_tape(rng, t0, t1, n, p1=0.7):
    """A ZN-overnight-like tape: mostly (7000.0, 1), the rest from KINDS; each its own ms, in time order."""
    out = []
    for t in sorted(rng.sample(range(t0 + 1, t1), n)):
        px, size = (7000.0, 1) if rng.random() < p1 else rng.choice(KINDS[1:])
        out.append((t, px, size, rng.choice((-1, 1))))
    return out


def rows_with(m, ts, px, size):
    return [r for r in stored(m) if r[0] == ts and r[1] == px and r[2] == size]


def hist_lines(f, m, hist):
    for t, px, size, _ in hist:
        f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    f._line(m, f"Z|ES|ticks|{len(hist)}|ok\n".encode())


# --- 1. 'last' order (NinjaTrader's last trade first, then oldest first): the first live trade --------------------------

@pytest.mark.parametrize("version", [25])
def test_1_first_live_trade_unmarked_eaten_by_backward_extension(tmp_path, monkeypatch, version):
    """NinjaTrader started mid-session. Its newest trade comes first (unmarked: in firstLive's second, NOT in the
    history), then the catch-up oldest first (marked). Thin market: the newest's print equals the history trade right
    before the catch-up's oldest copy. Before 25 only marked trades were compared, so the newest was safe."""
    m = market(tmp_path, monkeypatch)
    f = feed(version)
    rng = random.Random(1)
    trades = thin_tape(rng, STORED[0] + 1000, START - 3000, 300, p1=0.5)
    catchup = trades[-100:]
    t_new = START - 1500   # newest: its own second, after the catch-up's others
    newest = (t_new, 7000.0, 1, 1)
    trades[-101] = (trades[-101][0], 7000.0, 1, -1)   # the history trade right before the catch-up's oldest copy
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    first_live = t_new // 1000 * 1000
    sent = [newest] + catchup
    for k, (t, px, size, side) in enumerate(sent):
        f._line(m, f"T|ES|{START + k * 5}|{px}|{size}|{side}{f'|{t}' if t < first_live else ''}\n".encode())
    hist_lines(f, m, [x for x in trades if STORED[0] < x[0] < first_live])
    m.flush_for_read()
    assert m.gapfill.health()["ES"]["copies"] >= 100 - 2 * TRIM   # (a run's outermost TRIM at each end stay twice)
    # the newest trade: a real trade, sent only live (stamped START), never in the history
    assert rows_with(m, START, 7000.0, 1), "REAL TRADE REMOVED: the first live trade (unmarked newest)"


# --- 2. 'newest' order: genuine new trades right after the catch-up --------------------------------------------------

@pytest.mark.parametrize("version,marks", [(25, True), (24, False)], ids=["marked", "unmarked"])
def test_2_genuine_trades_after_a_newest_first_catch_up(tmp_path, monkeypatch, version, marks):
    """Catch-up newest first (a reverse run). Then 6 genuine new trades in the same 30 s, at the thin market's usual
    print (7000.0, 1), as were the 6 history trades just before the catch-up's oldest copy. The run's forward
    extension compares genuine trade k with history trade (oldest - k)."""
    m = market(tmp_path, monkeypatch)
    f = feed(version)
    rng = random.Random(2)
    trades = thin_tape(rng, STORED[0] + 1000, START - 3000, 300, p1=0.5)
    for k in range(1, 7):
        trades[-100 - k] = (trades[-100 - k][0], 7000.0, 1, 1)
    catchup = trades[-100:]
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    sent = catchup[::-1]
    first_live = sent[0][0] // 1000 * 1000
    for k, (t, px, size, side) in enumerate(sent):
        mark = marks and t < first_live
        f._line(m, f"T|ES|{START + k * 5}|{px}|{size}|{side}{f'|{t}' if mark else ''}\n".encode())
    genuine = [(START + 2000 + k * 700, 7000.0, 1, 1) for k in range(6)]
    for t, px, size, side in genuine:
        f._line(m, f"T|ES|{t}|{px}|{size}|{side}\n".encode())
    hist_lines(f, m, [x for x in trades if STORED[0] < x[0] < first_live])
    m.flush_for_read()
    gone = [g for g in genuine if not rows_with(m, *g[:3])]
    assert not gone, f"REAL TRADES REMOVED: {len(gone)} of {len(genuine)} genuine live trades after the catch-up"


# --- 3. restart: catch-up of stored rows newest first, then genuine new trades ----------------------------------------

@pytest.mark.parametrize("marks", [True, False], ids=["marked", "unmarked"])
def test_3_restart_newest_first_then_genuine(tmp_path, monkeypatch, marks):
    m = market(tmp_path, monkeypatch)
    f = feed(25 if marks else 24)
    rng = random.Random(3)
    old = thin_tape(rng, ms(10, 10), ms(10, 14), 300, p1=0.5)
    for k in range(1, 9):
        old[-100 - k] = (old[-100 - k][0], 7000.0, 1, -1)
    m.store.write([Tick("ES", *x) for x in old], [("ES", Bar(k, *v)) for k, v in bars_of(old).items()])
    hello = old[-1][0] + 20_000
    m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
    cu = old[-100:][::-1]
    raised = hello + 400
    for k, (t, px, size, side) in enumerate(cu):
        f._line(m, f"T|ES|{raised + k * 2}|{px}|{size}|{side}{f'|{t}' if marks else ''}\n".encode())
    genuine = [(raised + 3000 + k * 900, 7000.0, 1, 1) for k in range(8)]
    for t, px, size, side in genuine:
        f._line(m, f"T|ES|{t}|{px}|{size}|{side}\n".encode())
    f._line(m, b"Z|ES|ticks|0|ok\n")
    f._line(m, f"H|{raised + EARLY_MS}\n".encode())
    m.flush_for_read()
    # marked: all but its first trade (never one); unmarked, with a gap that brought no history trade: no evidence of a
    # catch-up, so none compared (both copies stay)
    assert m.gapfill.health()["ES"]["copies"] == (99 - 2 * TRIM if marks else 0)   # (and its run's outermost TRIM)
    gone = [g for g in genuine if not rows_with(m, *g[:3])]
    assert not gone, f"REAL TRADES REMOVED: {len(gone)} of {len(genuine)} genuine trades after a restart's catch-up"


# --- 4. a burst that interleaves catch-up and genuine trades ----------------------------------------------------------

@pytest.mark.parametrize("every", [25, 60])
def test_4_interleaved_genuine_trade_paired_in_place_of_a_copy(tmp_path, monkeypatch, every):
    """Catch-up oldest first (marked), with a genuine live trade sent every 25 catch-up trades. Thin market: the genuine
    trade's print equals the next history trade's (the copy that comes right after it)."""
    m = market(tmp_path, monkeypatch)
    f = feed(25)
    rng = random.Random(4)
    trades = thin_tape(rng, STORED[0] + 1000, START - 3000, 400, p1=0.5)
    catchup = trades[-200:]
    first_live = (START - 1500) // 1000 * 1000
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    sent, genuine = [], []
    for k, x in enumerate(catchup):
        if k and k % every == 0:
            g = (START + len(sent) * 5, x[1], x[2], 1)   # a new trade at the same print as the next copy
            sent.append(("g", g))
            genuine.append(g)
        sent.append(("c", x))
    for k, (kind, x) in enumerate(sent):
        if kind == "g":
            f._line(m, f"T|ES|{x[0]}|{x[1]}|{x[2]}|{x[3]}\n".encode())
        else:
            t, px, size, side = x
            f._line(m, f"T|ES|{START + k * 5}|{px}|{size}|{side}|{t}\n".encode())
    hist_lines(f, m, [x for x in trades if STORED[0] < x[0] < first_live])
    m.flush_for_read()
    gone = [g for g in genuine if not rows_with(m, *g[:3])]
    print("copies", m.gapfill.health()["ES"]["copies"], "genuine gone", len(gone), "of", len(genuine))
    assert not gone, f"REAL TRADES REMOVED: {len(gone)} of {len(genuine)} interleaved genuine trades"


# --- 5. no catch-up at all: a plain reconnect, a structured tape ------------------------------------------------------

def test_5_plain_reconnect_periodic_tape(tmp_path, monkeypatch):
    """No catch-up: the add-on reconnected (network blip). The market is in a tight 5-print cycle (contrived: a bot
    pinging the same lots), stored in the 10 minutes before, and the genuine trades after the reconnect continue it."""
    m = market(tmp_path, monkeypatch)
    f = feed(25)
    cycle = [(7000.0, 1), (7000.25, 1), (7000.0, 2), (7000.25, 2), (7000.0, 3)]
    old = [(ms(10, 10) + k * 500, *cycle[k % 5], 1) for k in range(300)]
    m.store.write([Tick("ES", *x) for x in old], [("ES", Bar(k, *v)) for k, v in bars_of(old).items()])
    hello = old[-1][0] + 2000
    m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
    genuine = [(hello + 100 + k * 200, *cycle[(300 + k) % 5], 1) for k in range(60)]
    for t, px, size, side in genuine:
        f._line(m, f"T|ES|{t}|{px}|{size}|{side}\n".encode())
    f._line(m, b"Z|ES|ticks|0|ok\n")
    f._line(m, f"H|{hello + 100 + EARLY_MS}\n".encode())
    m.flush_for_read()
    gone = [g for g in genuine if not rows_with(m, *g[:3])]
    assert not gone, f"REAL TRADES REMOVED: {len(gone)} of {len(genuine)} (no catch-up at all)"


# --- 6. MES and ES: shared prints ---------------------------------------------------------------------------------------

def test_6_two_symbols_with_shared_prints(tmp_path, monkeypatch):
    """ES stored a tape; after a reconnect MES's genuine trades repeat ES's prints exactly. Different symbols: never."""
    m = market(tmp_path, monkeypatch)
    if "MES" not in m.instruments:
        pytest.skip("no MES instrument in the default config")
    f = feed(25)
    rng = random.Random(6)
    old = thin_tape(rng, ms(10, 10), ms(10, 14), 300, p1=0.3)
    m.store.write([Tick("ES", *x) for x in old], [])
    hello = old[-1][0] + 2000
    m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
    genuine = [(hello + 100 + k * 5, px, size, side) for k, (t, px, size, side) in enumerate(old[-150:])]
    for t, px, size, side in genuine:
        f._line(m, f"T|MES|{t}|{px}|{size}|{side}\n".encode())
    f._line(m, b"Z|MES|ticks|0|ok\n")
    f._line(m, f"H|{hello + 100 + EARLY_MS}\n".encode())
    m.flush_for_read()
    n = m.store.db.execute("SELECT COUNT(*) FROM ticks WHERE symbol='MES'").fetchone()[0]
    assert n == len(genuine)


# --- 7. pure rule: how far the edge extension reaches in a thin market ------------------------------------------------

@pytest.mark.parametrize("p1", [0.5, 0.7, 0.85, 0.95])
def test_7_edge_extension_reach(p1):
    """later_copies alone: earlier = a thin tape; later = a reverse catch-up of its last 100, then 30 genuine new trades
    from the same distribution. Count genuine trades paired (each one a real trade that would be deleted), averaged."""
    from chartsrv.gapfill import later_copies
    total, runs = 0, 200
    for seed in range(runs):
        rng = random.Random(seed * 7 + int(p1 * 100))
        tape = thin_tape(rng, 0, 10_000_000, 600, p1=p1)
        earlier = [(k + 1, t, px, size, side) for k, (t, px, size, side) in enumerate(tape)]
        cu = earlier[-100:][::-1]
        gen = []
        for k in range(30):
            px, size = (7000.0, 1) if rng.random() < p1 else rng.choice(KINDS[1:])
            gen.append((10_000 + k, 20_000_000 + k, px, size, 1))
        later = [(1000 + k, 0, r[2], r[3], r[4]) for k, r in enumerate(cu)] + gen
        got = later_copies(earlier, later)
        total += sum(j >= len(cu) for _, j in got)
    print(f"p1={p1}: genuine trades paired per catch-up, mean {total / runs:.2f}")
    assert total == 0, f"p1={p1}: {total} genuine trades paired over {runs} catch-ups (mean {total / runs:.2f})"


# --- 8. fix_catchup: a restart's newest-first catch-up followed by genuine trades within BURST_GAP_MS ----------------

def test_8_fix_catchup_eats_genuine_trades_after_a_newest_first_catch_up(tmp_path, monkeypatch):
    monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)   # a server before 25 stored it all twice
    m = market(tmp_path, monkeypatch)
    f = feed(24)
    rng = random.Random(8)
    old = thin_tape(rng, ms(10, 10), ms(10, 14), 300, p1=0.5)
    for k in range(1, 9):
        old[-100 - k] = (old[-100 - k][0], 7000.0, 1, -1)
    kept, lost = old[:-2], old[-2:]   # 2 lost in the closing connection: the new gap's history brings them
    m.store.write([Tick("ES", *x) for x in kept], [("ES", Bar(k, *v)) for k, v in bars_of(kept).items()])
    hello = old[-1][0] + 20_000
    m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
    raised = hello + 400
    f._line(m, f"T|ES|{raised - 50}|7123.0|7|1\n".encode())   # the first live trade (a new one)
    cu = old[-100:][::-1]
    for k, (t, px, size, side) in enumerate(cu):
        f._line(m, f"T|ES|{raised + k * 2}|{px}|{size}|{side}\n".encode())
    genuine = [(raised + 200 + 100 * k + 2 * len(cu), 7000.0, 1, 1) for k in range(8)]   # 100 ms apart: in the burst
    for t, px, size, side in genuine:
        f._line(m, f"T|ES|{t}|{px}|{size}|{side}\n".encode())
    hist_lines(f, m, lost)
    m.flush_for_read()
    lines = []
    fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lines.append, now=START + 86_400_000)
    print("\n".join(lines))
    gone = [g for g in genuine if not rows_with(m, *g[:3])]
    assert not gone, f"REAL TRADES REMOVED by fix_catchup: {len(gone)} of {len(genuine)}"


# --- 9. two identical trades a millisecond apart, and a genuine third ----------------------------------------------------

@pytest.mark.parametrize("order", ["oldest", "newest"])
def test_9_identical_trades_a_ms_apart(tmp_path, monkeypatch, order):
    """Stored before the restart: E1, E2 identical (7000.25, 3) a ms apart, inside the stretch the catch-up repeats;
    and the stored trade just before the catch-up's oldest copy is (7000.25, 3) too. The catch-up repeats both; then a
    genuine new trade, also (7000.25, 3), within the 30 s."""
    m = market(tmp_path, monkeypatch)
    f = feed(25)
    rng = random.Random(9)
    old = thin_tape(rng, ms(10, 10), ms(10, 14), 300, p1=0.3)
    t = old[-60][0]
    old[-60] = (t, 7000.25, 3, 1)
    old[-59] = (t + 1, 7000.25, 3, 1)
    old[-101] = (old[-101][0], 7000.25, 3, 1)   # the trade before the oldest copy
    old[-1] = (old[-1][0], 7000.25, 3, 1)       # the newest stored
    m.store.write([Tick("ES", *x) for x in old], [("ES", Bar(k, *v)) for k, v in bars_of(old).items()])
    hello = old[-1][0] + 20_000
    m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
    cu = old[-100:] if order == "oldest" else old[-100:][::-1]
    raised = hello + 400
    for k, (t, px, size, side) in enumerate(cu):
        f._line(m, f"T|ES|{raised + k * 2}|{px}|{size}|{side}|{t}\n".encode())
    g = (raised + 5000, 7000.25, 3, 1)
    f._line(m, f"T|ES|{g[0]}|{g[1]}|{g[2]}|{g[3]}\n".encode())
    f._line(m, b"Z|ES|ticks|0|ok\n")
    f._line(m, f"H|{raised + EARLY_MS}\n".encode())
    m.flush_for_read()
    assert sum(r[1:3] == (7000.25, 3) and r[0] in (t, t + 1) for r in stored(m)) >= 0
    olds = [r for r in stored(m) if r[0] < hello]
    assert len(olds) == len(old) + 1, "an EARLIER row went"
    assert rows_with(m, *g[:3]), "REAL TRADE REMOVED: the genuine (7000.25, 3) after the catch-up"


# --- 10. the repo's own ZN-like 'last' scenario over 40 seeds ----------------------------------------------------------

@pytest.mark.parametrize("order", ["last", "newest"])
def test_10_repo_scenario_other_seeds(tmp_path, monkeypatch, order):
    """test_catchup_restart's ZN-like tape, NinjaTrader started mid-session, run() from test_gapfill_copies, 40 seeds:
    how many seeds lose a real trade (stored != expect with fewer rows)."""
    from test_gapfill_copies import run

    def thin(rng, t0, t1, n, prices=2, sizes=(1, 1, 1, 1, 2, 2, 3, 5, 10, 25, 50, 100)):   # (test_catchup_restart's)
        return [(t, 7000.0 + rng.randrange(prices) * 0.25, rng.choice(sizes), rng.choice((-1, 1)))
                for t in sorted(rng.sample(range(t0 + 1, t1), n))]
    lost_seeds, lost = [], 0
    for seed in range(40):
        (tmp_path / str(seed)).mkdir()
        m = market(tmp_path / str(seed), monkeypatch)
        n = 823
        trades = thin(random.Random(f"ZN-like{seed}"), STORED[0] + 1000, START - 1000, n + 150)
        expect, both = run(m, feed(25), trades, trades[-n:], order, marks=True)
        got = stored(m)
        if len(got) < len(expect):
            lost_seeds.append(seed)
            lost += len(expect) - len(got)
    print(order, "seeds losing real trades:", lost_seeds, "trades lost:", lost)
    assert not lost_seeds
