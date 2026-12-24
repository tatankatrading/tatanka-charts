"""Re-review of b549fed: the unmarked paths (add-on 22-24 live, and fix_catchup) in a BUSY market, where real trades
arrive a few ms apart, so the real trades right after (or before) NinjaTrader's catch-up fall inside the same stretch
of lines stamped TIGHT_MS apart. Each real trade is sent once, live; a failing assert = a real trade removed.
b549fed removed real trades in u1, u2, u5[fast] and u6 (main never did; u3 and u4 main's fix_catchup did too). Now the
live check takes out marked trades only, each run's outermost TRIM pairs stay twice, and fix_catchup compares with
the unsided history alone, as on main, trimmed: none goes."""
import random

import pytest

from chartsrv import fix_catchup
from chartsrv.gapfill import EARLY_MS, GapFill
from chartsrv.models import Bar, Tick

from test_gapfill_copies import START, STORED, bars_of, feed, market, ms, stored

STORED_ROW = STORED

SIZES = (1, 1, 1, 1, 2, 2, 3, 4, 5, 10)   # ES-like


def busy(rng, t0, t1, n, levels):
    """An ES-like tape in a tight range: `levels` prices, sizes as SIZES, each trade its own ms."""
    out, lv = [], 0
    for t in sorted(rng.sample(range(t0 + 1, t1), n)):
        lv = min(levels - 1, max(0, lv + rng.choice((-1, 0, 0, 1))))
        out.append((t, 7000.0 + lv * 0.25, rng.choice(SIZES), rng.choice((-1, 1))))
    return out


def gone(m, real):
    have = {}
    for r in stored(m):
        have[r[:3]] = have.get(r[:3], 0) + 1
    return [g for g in real if not have.get(g[:3])]


def live_case(m, rng, order, levels, gap_ms, adversarial):
    """NinjaTrader started mid-session with add-on 24 (or a 7th field stripped): no marks. The catch-up's lines come
    1 ms apart; real trades follow (and, for 'last', precede) at the market's pace `gap_ms` (busy ES: 1-3 ms)."""
    f = feed(24)
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    tp = busy(rng, STORED[0] + 1000, START - 3000, 900, levels)
    cu = tp[-300:]
    sent = cu[::-1] if order == "newest" else [cu[-1]] + cu[:-1]
    first_live = sent[0][0] // 1000 * 1000
    clock = START
    real, lines = [], []
    if order == "last":   # real trades just before the catch-up (busy market), the catch-up, then more
        for _ in range(5):
            px, size = 7000.0 + rng.randrange(levels) * 0.25, rng.choice(SIZES)
            lines.append((clock, px, size, 1))
            real.append((clock, px, size, 1))
            clock += rng.randint(1, gap_ms)
    for t, px, size, side in sent:
        lines.append((clock, px, size, side))
        clock += 1
    i0 = len(tp) - 300   # the catch-up's oldest copy; the rows before it: tp[i0 - 1], tp[i0 - 2], ...
    for k in range(30):
        clock += rng.randint(1, gap_ms)
        if adversarial and k < 3:   # the market prints again what printed just before the catch-up's stretch
            px, size = tp[i0 - 1 - k][1:3]
        else:
            px, size = 7000.0 + rng.randrange(levels) * 0.25, rng.choice(SIZES)
        lines.append((clock, px, size, 1))
        real.append((clock, px, size, 1))
    for stamp, px, size, side in lines:
        f._line(m, f"T|ES|{stamp}|{px}|{size}|{side}\n".encode())
    hist = [x for x in tp if STORED[0] < x[0] < first_live]
    for t, px, size, _ in hist:
        f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    f._line(m, f"Z|ES|ticks|{len(hist)}|ok\n".encode())
    f._line(m, f"H|{START + EARLY_MS}\n".encode())
    m.flush_for_read()
    return real


@pytest.mark.parametrize("order", ["newest", "last"])
def test_u1_adversarial_live_unmarked_busy(tmp_path, monkeypatch, order):
    """The 3 real trades right after the catch-up print what printed just before its oldest copy (newest first), or,
    in 'last' order, the real trades just before it do so by chance."""
    m = market(tmp_path, monkeypatch)
    real = live_case(m, random.Random(1), order, 3, 3, adversarial=True)
    print("copies", m.gapfill.health()["ES"].get("copies"))
    assert not gone(m, real), f"REAL TRADES REMOVED: {gone(m, real)}"


@pytest.mark.parametrize("levels", [2, 3, 5])
@pytest.mark.parametrize("order", ["newest", "last"])
def test_u2_random_live_unmarked_busy(tmp_path, monkeypatch, order, levels):
    """Random ES-like tapes in a 2-5 tick range, real trades 1-3 ms apart around the catch-up: over 60 seeds, how many
    real trades go."""
    lost, cases, copies = 0, [], 0
    for seed in range(60):
        (tmp_path / str(seed)).mkdir()
        m = market(tmp_path / str(seed), monkeypatch)
        real = live_case(m, random.Random(f"{order}{levels}{seed}"), order, levels, 3, adversarial=False)
        g = gone(m, real)
        copies += m.gapfill.health()["ES"].get("copies", 0)
        if g:
            lost += len(g)
            cases.append(seed)
        m.store.db.close()
    print(f"{order} levels={levels}: {lost} real trades removed in {len(cases)} of 60 cases; copies kept once {copies}")
    assert not lost


def fix_case(m, rng, levels, gap_ms, adversarial):
    """A server before 25 stored NinjaTrader's start as it came (add-on 24): live catch-up 1 ms apart, real trades
    after at gap_ms; the history after. Then fix_catchup."""
    monkey_f = feed(24)
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    tp = busy(rng, STORED[0] + 1000, START - 3000, 900, levels)
    cu = tp[-300:]
    sent = cu[::-1]
    first_live = sent[0][0] // 1000 * 1000
    clock, real = START, []
    lines = []
    for t, px, size, side in sent:
        lines.append((clock, px, size, side))
        clock += 1
    i0 = len(tp) - 300
    for k in range(30):
        clock += rng.randint(1, gap_ms)
        if adversarial and k < 3:
            px, size = tp[i0 - 1 - k][1:3]
        else:
            px, size = 7000.0 + rng.randrange(levels) * 0.25, rng.choice(SIZES)
        lines.append((clock, px, size, 1))
        real.append((clock, px, size, 1))
    for stamp, px, size, side in lines:
        monkey_f._line(m, f"T|ES|{stamp}|{px}|{size}|{side}\n".encode())
    hist = [x for x in tp if STORED[0] < x[0] < first_live]
    for t, px, size, _ in hist:
        monkey_f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    monkey_f._line(m, f"Z|ES|ticks|{len(hist)}|ok\n".encode())
    m.flush_for_read()
    fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lambda s: None, now=START + 86_400_000)
    return real


def test_u3_adversarial_fix_catchup_busy(tmp_path, monkeypatch):
    monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)
    m = market(tmp_path, monkeypatch)
    real = fix_case(m, random.Random(3), 3, 3, adversarial=True)
    assert not gone(m, real), f"REAL TRADES REMOVED by fix_catchup: {gone(m, real)}"


@pytest.mark.parametrize("levels", [2, 3, 5])
def test_u4_random_fix_catchup_busy(tmp_path, monkeypatch, levels):
    monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)
    lost, cases = 0, []
    for seed in range(60):
        (tmp_path / str(seed)).mkdir()
        m = market(tmp_path / str(seed), monkeypatch)
        real = fix_case(m, random.Random(f"fix{levels}{seed}"), levels, 3, adversarial=False)
        g = gone(m, real)
        if g:
            lost += len(g)
            cases.append(seed)
    print(f"fix_catchup levels={levels}: {lost} real trades removed in {len(cases)} of 60 cases")
    assert not lost


# --- marked, restart, rows stored at the PC's stamps (OFFSET_MS branch), one original missing in the stored rows ------

@pytest.mark.parametrize("spacing", [(10, 60), (150, 400)], ids=["fast", "paced"])
def test_u5_marked_restart_pc_stamps_missing_original(tmp_path, monkeypatch, spacing):
    """The old server stored the tape live, at the add-on's stamps (NinjaTrader's time + 40 ms + 0-15 ms jitter), but
    missed one trade M (its line lost: a queue overflow, a failed write). NinjaTrader's catch-up (marked, newest first)
    repeats the last 150, M among them, 4 from the oldest; the trades from M to the oldest, and the one before, all
    print (7000.0, 1). M's marked line is the only row of a real trade."""
    m = market(tmp_path, monkeypatch)
    f = feed(25)
    rng = random.Random(5)
    t, old = ms(10, 10), []
    for k in range(300):
        t += rng.randint(*spacing)
        px, size = (7000.0, 1) if rng.random() < 0.6 else rng.choice([(7000.25, 1), (7000.0, 2), (7000.25, 3),
                                                                        (7000.0, 5), (7000.25, 10)])
        old.append((t, px, size, rng.choice((-1, 1))))
    for k in range(300 - 150 - 2, 300 - 150 + 6):   # the oldest copies and the two before: one print
        old[k] = (old[k][0], 7000.0, 1, old[k][3])
    m_idx = 300 - 150 + 3
    M = old[m_idx]
    pc, last = [], 0   # the add-on's stamps: NinjaTrader's time + latency, never going back
    for x in old:
        last = max(last, x[0] + 40 + rng.randint(0, 15))
        pc.append((last, *x[1:]))
    kept = [x for k, x in enumerate(pc) if k != m_idx]
    m.store.write([Tick("ES", *x) for x in kept], [("ES", Bar(b, *v)) for b, v in bars_of(kept).items()])
    hello = pc[-1][0] + 20_000
    m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
    raised = hello + 400
    first = (raised, 7123.0, 7, 1)   # a new trade first (firstLive), then the catch-up, newest first, marked
    f._line(m, f"T|ES|{first[0]}|{first[1]}|{first[2]}|{first[3]}\n".encode())
    stamp_of = {}
    for k, (tt, px, size, side) in enumerate(old[-150:][::-1]):
        s = raised + 2 + k * 2
        stamp_of[tt] = s
        f._line(m, f"T|ES|{s}|{px}|{size}|{side}|{tt}\n".encode())
    f._line(m, b"Z|ES|ticks|0|ok\n")
    f._line(m, f"H|{raised + EARLY_MS}\n".encode())
    m.flush_for_read()
    rows = stored(m)
    print("copies", m.gapfill.health()["ES"].get("copies"), "rows", len(rows), "expected at least", len(kept) + 2)
    from collections import Counter
    truth = Counter([(px, size) for _, px, size, _ in [STORED_ROW] + old + [first]])
    have = Counter([(px, size) for _, px, size, _ in rows])
    print("prints short:", dict(truth - have), "prints extra:", dict(have - truth))
    left = sorted((s_, tt) for tt, s_ in stamp_of.items() if any(r[0] == s_ for r in rows))
    order = {tt: k for k, (tt, *_ ) in enumerate(old[-150:][::-1])}
    print("left twice (catch-up index from newest):", [order[tt] for _, tt in left], "M index", order[M[0]])
    assert (stamp_of[M[0]], M[1], M[2], M[3]) in rows, "REAL TRADE REMOVED: M's marked line, its only row"
    assert len(rows) >= 1 + len(kept) + 1 + 1, "fewer rows than the trades"


# --- fix_catchup, restart (new in 25: rows of any side), busy market ---------------------------------------------------

@pytest.mark.parametrize("adversarial", [True, False], ids=["adversarial", "random"])
def test_u6_fix_catchup_restart_busy(tmp_path, monkeypatch, adversarial):
    """A server before 25 restarted while NinjaTrader ran on (add-on 24): its catch-up (newest first, lines 1 ms apart)
    repeats 300 trades it stored live, the 2 lost ones in the new gap's history; real trades follow at ES's pace (1-3
    ms). Then fix_catchup."""
    monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)
    lost_total, cases = 0, 0
    for seed in range(1 if adversarial else 60):
        (tmp_path / str(seed)).mkdir()
        m = market(tmp_path / str(seed), monkeypatch)
        f = feed(24)
        rng = random.Random(f"u6{seed}")
        tp = busy(rng, ms(10, 10), ms(10, 14), 900, 3)
        old, lost2 = tp[:-2], tp[-2:]
        m.store.write([Tick("ES", *x) for x in old], [("ES", Bar(b, *v)) for b, v in bars_of(old).items()])
        hello = tp[-1][0] + 20_000
        m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
        clock = hello + 400
        f._line(m, f"T|ES|{clock}|7123.0|7|1\n".encode())   # the first live trade, a new one
        clock += 1
        for t, px, size, side in tp[-300:][::-1]:
            f._line(m, f"T|ES|{clock}|{px}|{size}|{side}\n".encode())
            clock += 1
        i0, real = len(tp) - 300, []
        for k in range(30):
            clock += rng.randint(1, 3)
            px, size = tp[i0 - 1 - k][1:3] if adversarial and k < 3 else (7000.0 + rng.randrange(3) * 0.25, rng.choice(SIZES))
            f._line(m, f"T|ES|{clock}|{px}|{size}|1\n".encode())
            real.append((clock, px, size, 1))
        for t, px, size, _ in lost2:
            f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
        f._line(m, "Z|ES|ticks|2|ok\n".encode())
        m.flush_for_read()
        fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lambda s: None, now=START + 86_400_000)
        g = gone(m, real)
        lost_total += len(g)
        cases += bool(g)
    print(f"u6 {'adversarial' if adversarial else 'random'}: {lost_total} real trades removed in {cases} cases")
    assert not lost_total
