"""Never a real trade removed: the live check (gapfill.later_copies at a gap's Z and once its burst is over: marked
trades only) and fix_catchup (the rule without marks, on what a server before 25 stored), over 500 random cases per
family and path. Families: a thin market (one print 50 to 95% of the tape) or a busy ES-like one (2 to 5 prices, real
trades 0 to 3 ms apart), each NinjaTrader started mid-session (the catch-up's copies in the gap's history), the server
restarted while it ran on (the catch-up repeats trades stored live, at the PC's stamps: monotone, 0 to 200 ms after
each trade's own time, or 30 to 70 ms: restart40; the gap's history 2 lost ones), or a plain reconnect (no catch-up).
In each: the catch-up raised its last trade first, newest first or oldest first, marked (add-on 25) or not (add-on 22
to 24); real trades just before and after it at the market's pace, and among it as fast as its lines; a trade of it
missing from the rows before (a history's gap, a stored line lost) inside its run; at a restart, trades lost between
the stored rows and the history (with no earlier copy anywhere); the history's Z before the catch-up.

Each trade is tracked by every row that can stand for it (its live line as stamped, its history row, its row stored
before): after the run every trade must still have one (none removed). Copies left twice (two rows) are counted and
reported, not failed: a copy left twice can be mended, a real trade removed cannot.

Dense: a busy market whose trades are 1 to 3 ms apart in time too: no price and size may ever be stored fewer times
than it traded; a swap (a trade's own rows gone while another of its price and size stays twice in its place) is
counted apart. Across starts: two NinjaTrader starts within a catch-up's span, start 1's catch-up in chunks: every row
fix_catchup takes out, the rule before server 25 took out too.

Tagged (server 26: each marked trade stored as a catch-up row): every catch-up marked, the hard cases too, after the
live check or none: fix_catchup takes out no untagged row, no real trade goes, and after a start every marked trade is
stored once (its copy gone where the history holds it, else its only row kept). Every fix_catchup look here is
followed by a second over the same days (update.cmd's looks overlap by an hour): it takes nothing."""
import os
import random
from collections import Counter

import pytest

from chartsrv import fix_catchup
from chartsrv.gapfill import EARLY_MS, GapFill
from chartsrv.models import Bar, Tick

from test_gapfill_copies import START, STORED, bars_of, feed, market, ms

SEEDS = int(os.environ.get("CATCHUP_SEEDS", "500"))   # (more for a longer look)
OTHERS = [(7000.25, 1), (7000.0, 2), (7000.25, 2), (7000.0, 3), (7000.25, 5), (7000.0, 10), (7000.25, 25)]
ES_SIZES = (1, 1, 1, 1, 2, 2, 3, 4, 5, 10)
FAMILIES = [f"{m}-{k}" for m in ("thin", "busy") for k in ("start", "restart", "restart40", "plain")]
DENSE = ["dense-start", "dense-restart", "dense-restart40"]
DELAY = {"restart": (0, 200), "restart40": (30, 70)}   # the PC's stamps after each trade's own time, ms


class Market:
    """Prints and pace of a thin or a busy market; `dense`: busy, and its trades 1 to 3 ms apart in time too (now and
    then a pause of 50 to 800 ms), not only on the wire."""
    def __init__(self, rng, busy, dense=False):
        self.rng, self.busy, self.dense = rng, busy, dense
        self.p1 = rng.uniform(0.5, 0.95)
        self.levels = rng.randint(2, 5)
        self.lv = 0

    def print_(self):
        rng = self.rng
        if self.busy:
            self.lv = min(self.levels - 1, max(0, self.lv + rng.choice((-1, 0, 0, 1))))
            return 7000.0 + self.lv * 0.25, rng.choice(ES_SIZES)
        return (7000.0, 1) if rng.random() < self.p1 else rng.choice(OTHERS)

    def pace(self):
        """Between two real trades as the add-on stamps them."""
        return self.rng.randint(0, 3) if self.busy else self.rng.randint(30, 3000)

    def tape(self, t0, t1, n):
        rng = self.rng
        if self.dense:   # ending just before t1
            gaps = [rng.randint(1, 3) if rng.random() < 0.9 else rng.randint(50, 800) for _ in range(n)]
            times = [t1 - 1 - sum(gaps[k + 1:]) for k in range(n)]
            assert times[0] > t0
        else:
            times = sorted(rng.sample(range(t0 + 1, t1), n))
        return [(t, *self.print_(), rng.choice((-1, 1))) for t in times]


def case(m, rng, family, path, hard=True, marked=None):
    """One random case through the add-on's lines. Returns [the row keys that can stand for each trade]. `hard` False:
    no real trade among the catch-up's lines and no copy missing (fix_catchup has no mark to tell those apart: see
    test_fix_catchup_never_removes_more_than_before). `marked`: the catch-up marked (True) or not, else either; the
    row keys of each trade sent marked go in m.marked."""
    tape_kind, kind = family.split("-")
    mk = Market(rng, tape_kind != "thin", tape_kind == "dense")
    kind, delay = ("restart", DELAY[kind]) if kind in DELAY else (kind, None)
    f = feed(25)
    order = rng.choice(["last", "newest", "oldest"])
    marks = rng.random() < 0.5
    marks = marks if marked is None else marked
    m.marked = []
    n_cu = rng.randint(55, 220)
    if kind == "start":
        t0, t1, hello = STORED[0] + 1000, START - 5000, START - 1000
    else:
        t0, t1 = ms(10, 10), ms(10, 14)
        hello = t1 + 20_000
    tp = mk.tape(t0, t1, n_cu + rng.randint(50, 250))
    keys = {x[0]: set() for x in tp}   # each tape trade: the rows that stand for it
    trades: list = []                 # real trades: their live line only
    lines: list = []                  # (stamp, price, size, side, own time or None)
    written: set = set()
    cu = tp[-n_cu:] if kind != "plain" else []
    lost = set()
    if kind != "start":   # stored live by the old server, at the PC's stamps (monotone, `delay` late); 2 lost
        sided = rng.random() < 0.5
        old, last = [], 0
        for t, px, size, side in tp[:-2]:
            last = max(last, t + rng.randint(*(delay or (0, 200))))
            old.append((last, px, size, side if sided else 0))
            keys[t].add((last, px, size))
        if kind == "restart" and rng.random() < 0.4 and hard:   # lost between the stored rows and the history
            lost |= {x[0] for x in cu[-rng.randint(3, 6):-2]}
        if kind == "restart" and rng.random() < 0.4 and hard:   # a stored line lost inside the catch-up's stretch
            lost.add(rng.choice(cu[5:-8])[0])
        keep = [r for r, x in zip(old, tp) if x[0] not in lost]
        m.store.write([Tick("ES", *r) for r in keep], [("ES", Bar(k, *v)) for k, v in bars_of(keep).items()])
        written |= {r[:3] for r in keep}
    m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
    clock = hello + rng.randint(50, 500)

    def real(n):
        nonlocal clock
        for _ in range(n):
            px, size = mk.print_()
            lines.append((clock, px, size, 1, None))
            trades.append({(clock, px, size)})
            clock += mk.pace()
    hist: list = []
    z_first = False
    if kind == "plain":
        real(rng.randint(5, 80))
        hist = tp[-2:] if rng.random() < 0.5 else []
    else:
        before = rng.randint(0, 4) if rng.random() < 0.5 else 0
        real(before)
        new_t = t1 + 1
        sent = [cu[-1]] + cu[:-1] if order == "last" else cu[::-1] if order == "newest" else list(cu)
        first_live = (new_t if before else sent[0][0]) // 1000 * 1000
        if kind == "start" and rng.random() < 0.4 and hard:   # one the history misses (a provider's gap), in the run
            lost.add(rng.choice(cu[5:-8])[0])
        among = rng.random() < 0.3 and hard
        every = rng.randint(15, 60)
        clock += mk.pace() + 1
        for k, (t, px, size, side) in enumerate(sent):
            if k and among and k % every == 0:   # a real trade among the catch-up's lines, as fast as they come
                g = mk.print_()
                lines.append((clock, *g, 1, None))
                trades.append({(clock, *g)})
                clock += rng.randint(0, 3)
            at = t if marks and t < first_live else None
            if at is not None:
                m.marked.append(keys[t])
            lines.append((clock, px, size, side, at))
            keys[t].add((clock, px, size))
            clock += rng.randint(0, 3)
        clock += mk.pace() + 1
        real(rng.randint(0, 8) if rng.random() < 0.8 else 0)
        z_first = kind == "start" and not before and rng.random() < 0.2
        if kind == "start":
            hist = [x for x in tp if x[0] < (START if z_first else first_live) and x[0] not in lost]
        else:
            hist = [x for x in tp[-2:] if x[0] not in lost]
    edge = max((r[0] for r in keep), default=STORED[0]) if kind != "start" else STORED[0]
    for t, px, size, _ in hist:
        keys[t].add((t, px, size))
    if z_first:
        send_hist(f, m, hist)
    for stamp, px, size, side, at in lines:
        f._line(m, f"T|ES|{stamp}|{px}|{size}|{side}{'' if at is None else f'|{at}'}\n".encode())
    if not z_first:
        send_hist(f, m, hist)
    f._line(m, f"H|{clock + EARLY_MS}\n".encode())
    m.flush_for_read()
    # (a history trade at or before where the stored data ends, at the PC's stamps, is not kept: the gap starts there)
    written |= {(s, px, size) for s, px, size, _, _ in lines} | {(t, px, size) for t, px, size, _ in hist if t > edge}
    trades += [keys[x[0]] for x in tp]
    return [ks for ks in trades if ks & written]   # the trades of this case: each with a row written for it


def send_hist(f, m, hist):
    for t, px, size, _ in hist:
        f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    f._line(m, f"Z|ES|ticks|{len(hist)}|ok\n".encode())


def second_look(m) -> int:
    """fix_catchup again over the same days (update.cmd's next look overlaps the last by an hour; fix_catchup --days N
    run twice): the rows it takes out now (none, after a look that fixed)."""
    before = {r[0] for r in m.store.db.execute("SELECT rowid FROM ticks")}
    fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lambda s: None, now=START + 86_400_000)
    return len(before - {r[0] for r in m.store.db.execute("SELECT rowid FROM ticks")})


def tally(m, trades):
    rows: dict = {}
    for r in m.store.db.execute("SELECT ts, price, size FROM ticks WHERE symbol='ES'"):
        rows[tuple(r)] = rows.get(tuple(r), 0) + 1
    n = [sum(rows.get(k, 0) for k in ks) for ks in trades]
    return sum(c == 0 for c in n), sum(c >= 2 for c in n), len(trades)


def short(m, trades):
    """Prints (price and size) stored fewer times than they traded: a real trade gone with no row of its print left in
    its place."""
    have = Counter(tuple(r) for r in m.store.db.execute("SELECT price, size FROM ticks WHERE symbol='ES'"))
    return sum((Counter(next(iter(ks))[1:] for ks in trades) - have).values())


def in_order(cu, order):
    return [cu[-1]] + cu[:-1] if order == "last" else cu[::-1] if order == "newest" else list(cu)


def across(m, rng, tape_kind):
    """Two NinjaTrader starts within a catch-up's span, add-on 22 (no marks) on a server before 25 (stored as it came).
    Start 1: its catch-up in chunks (5 to 60 lines 0 to 3 ms apart, pauses of 25 to 240 ms: over TIGHT_MS, within
    the burst), its history; NinjaTrader's trades after it (stamped 0 to 50 ms late). NinjaTrader restarts: trades
    while it is down, then start 2: its catch-up repeats those, the trades after start 1 and part of start 1's stretch
    (1 to 3 ms apart), its history the downtime's trades; a few trades after it. Returns the trades' row keys."""
    mk = Market(rng, tape_kind != "thin", tape_kind == "dense")
    n1 = rng.randint(80, 220)
    tp = mk.tape(STORED[0] + 1000, START - 5000, n1 + rng.randint(50, 250))
    keys = {x[0]: set() for x in tp}
    f = feed(22)
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    sent = in_order(tp[-n1:], rng.choice(["last", "newest", "oldest"]))
    first = sent[0][0] // 1000 * 1000
    clock, left = START + rng.randint(50, 500), 0
    for t, px, size, side in sent:
        if not left:
            left = rng.randint(5, 60)
            clock += rng.randint(25, 240) if t != sent[0][0] else 0
        f._line(m, f"T|ES|{clock}|{px}|{size}|{side}\n".encode())
        keys[t].add((clock, px, size))
        clock += rng.randint(0, 3)
        left -= 1
    hist = [x for x in tp if x[0] < first]
    for x in hist:
        keys[x[0]].add(x[:3])
    send_hist(f, m, hist)
    post, te = [], clock
    for _ in range(rng.randint(0, 40)):
        te += mk.pace() + 1
        stamp = max(clock, te + rng.randint(0, 50))
        px, size = mk.print_()
        f._line(m, f"T|ES|{stamp}|{px}|{size}|1\n".encode())
        post.append((te, px, size, 1))
        keys[te] = {(stamp, px, size)}
        clock = stamp + 1
    edge = clock - 1
    down = mk.tape(edge + 1000, edge + 30_000, rng.randint(2, 30))
    for x in down:
        keys[x[0]] = set()
    f2 = feed(22)
    hello = down[-1][0] + rng.randint(1000, 5000)
    m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
    allt = tp + post + down
    n2 = min(len(allt), len(post) + len(down) + rng.randint(10, n1))
    sent2 = in_order(allt[-n2:], rng.choice(["last", "newest", "oldest"]))
    first2 = sent2[0][0] // 1000 * 1000
    clock = hello + rng.randint(50, 500)
    for t, px, size, side in sent2:
        f2._line(m, f"T|ES|{clock}|{px}|{size}|{side}\n".encode())
        keys[t].add((clock, px, size))
        clock += rng.randint(0, 3)
    after = []
    for _ in range(rng.randint(0, 8)):
        clock += mk.pace() + 1
        px, size = mk.print_()
        f2._line(m, f"T|ES|{clock}|{px}|{size}|1\n".encode())
        after.append({(clock, px, size)})
    hist2 = [x for x in post + down if x[0] < first2]
    for x in hist2:
        if x[0] > edge:   # (the server keeps only the history after where its stored data ends)
            keys[x[0]].add(x[:3])
    send_hist(f2, m, hist2)
    f2._line(m, f"H|{clock + EARLY_MS}\n".encode())
    m.flush_for_read()
    return [ks for ks in keys.values() if ks] + after


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("path", ["live", "fix_catchup"])
def test_no_real_trade_is_ever_removed(tmp_path, monkeypatch, path, family, capsys):
    """The live check, every case; fix_catchup, all but real trades among a catch-up's lines and copies missing, and a
    second look over the same days taking nothing."""
    removed, twice, total = 0, 0, 0
    bad, again = [], []
    if path == "fix_catchup":   # a server before 25 stored it all as it came; then the look
        monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)
    for seed in range(SEEDS):
        (tmp_path / str(seed)).mkdir()
        m = market(tmp_path / str(seed), monkeypatch)
        rng = random.Random(f"property-{family}-{seed}")
        trades = case(m, rng, family, path, hard=path == "live")
        if path == "fix_catchup":
            fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lambda s: None, now=START + 86_400_000)
            if second_look(m):
                again.append(seed)
        r, t, n = tally(m, trades)
        removed += r
        twice += t
        total += n
        if r:
            bad.append(seed)
        m.store.db.close()
    with capsys.disabled():
        print(f"\n{path} {family}: {SEEDS} cases, {total:,} trades: {removed} real trades removed (cases {bad[:10]}), "
              f"{twice:,} left twice" + (f"; a second look took rows in {len(again)} cases {again[:10]}"
                                         if path == "fix_catchup" else ""))
    assert removed == 0 and not again, (bad, again)


@pytest.mark.parametrize("family", ["thin-start", "thin-restart", "busy-start", "busy-restart"])
def test_fix_catchup_never_removes_more_than_before(tmp_path, monkeypatch, family, capsys):
    """Real trades among a catch-up's lines, or a copy missing (a history's gap, a stored line lost): with no mark in
    the database, nothing tells those from copies, and fix_catchup as it was (copies() of the burst and the unsided
    history) took some, in a market printing the same thing again. It still may; never one it would not have taken
    before (each case: the same with the rule before, untrimmed and uncut), and fewer."""
    from chartsrv.gapfill import copies, later_copies
    monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)
    now_removed, before_removed, worse, more = 0, 0, [], []

    def checked(h, lv, *a, **k):   # each pair taken now, one the rule before took too
        got = later_copies(h, lv, *a, **k)
        if not set(got) <= set(copies([r[2:4] for r in h], [r[2:4] for r in lv])):
            more.append(seed)
        return got
    for seed in range(SEEDS // 2):
        counts = []
        for rule in ("now", "before"):
            d = tmp_path / f"{seed}{rule}"
            d.mkdir()
            m = market(d, monkeypatch)
            trades = case(m, random.Random(f"hard-{family}-{seed}"), family, "fix_catchup")
            monkeypatch.setattr(fix_catchup, "later_copies", checked if rule == "now" else
                                lambda h, lv, *a, **k: copies([r[2:4] for r in h], [r[2:4] for r in lv]))
            fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lambda s: None, now=START + 86_400_000)
            monkeypatch.setattr(fix_catchup, "later_copies", later_copies)
            counts.append(tally(m, trades)[0])
            m.store.db.close()
        now_removed += counts[0]
        before_removed += counts[1]
        if counts[0] > counts[1]:
            worse.append(seed)
    with capsys.disabled():
        print(f"\nfix_catchup {family}, real trades among the catch-up and copies missing: {now_removed} real trades "
              f"removed now, {before_removed} by the rule before, over {SEEDS // 2} cases")
    assert not more and not worse and now_removed <= before_removed


@pytest.mark.parametrize("family", DENSE)
@pytest.mark.parametrize("path", ["live", "fix_catchup"])
def test_dense_trades_never_leave_a_price_and_size_short(tmp_path, monkeypatch, path, family, capsys):
    """Trades 1 to 3 ms apart in time (a busy market's tape, not only its lines): many trades of one price and size
    within OFFSET_MS of each other. What is stored must never be short of a price and size that traded (the count,
    volume and prices exact). A swap is counted apart: a trade whose own rows are all gone while another of its price
    and size is left twice in its place (only its time and side are the other's)."""
    lost, swaps, twice, total, bad = 0, 0, 0, 0, []
    if path == "fix_catchup":
        monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)
    for seed in range(SEEDS):
        (tmp_path / str(seed)).mkdir()
        m = market(tmp_path / str(seed), monkeypatch)
        trades = case(m, random.Random(f"property-{family}-{seed}"), family, path, hard=path == "live")
        if path == "fix_catchup":
            fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lambda s: None, now=START + 86_400_000)
        gone, t, n = tally(m, trades)
        k = short(m, trades)
        lost += k
        swaps += gone - k
        twice += t
        total += n
        if k:
            bad.append(seed)
        m.store.db.close()
    with capsys.disabled():
        print(f"\n{path} {family}: {SEEDS} cases, {total:,} trades: {lost} prices and sizes short (cases {bad[:10]}), "
              f"{swaps} swaps, {twice:,} left twice")
    assert lost == 0, bad


@pytest.mark.parametrize("tape_kind", ["thin", "busy", "dense"])
def test_fix_catchup_across_starts_takes_only_what_the_rule_before_took(tmp_path, monkeypatch, tape_kind, capsys):
    """Two NinjaTrader starts within a catch-up's span (across()): every row fix_catchup takes out, the rule before
    server 25 (copies() of each burst and the unsided history, every pair kept out of the next look) took out too,
    whatever start 1's cut and trim left; and the real trades either removes, reported."""
    from chartsrv.gapfill import copies, later_copies
    monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)
    more, taken, gone, k_short = [], [0, 0], [0, 0], [0, 0]
    for seed in range(SEEDS):
        snaps, out = [], []
        for x, rule in enumerate(("now", "before")):
            d = tmp_path / f"{seed}{rule}"
            d.mkdir()
            m = market(d, monkeypatch)
            trades = across(m, random.Random(f"across-{tape_kind}-{seed}"), tape_kind)
            rows = Counter(tuple(r) for r in m.store.db.execute("SELECT rowid, ts, price, size FROM ticks"))
            if rule == "before":
                monkeypatch.setattr(fix_catchup, "later_copies",
                                    lambda h, lv, *a, **k: copies([r[2:4] for r in h], [r[2:4] for r in lv]))
            fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lambda s: None, now=START + 86_400_000)
            monkeypatch.setattr(fix_catchup, "later_copies", later_copies)
            left = Counter(tuple(r) for r in m.store.db.execute("SELECT rowid, ts, price, size FROM ticks"))
            snaps.append(rows)
            out.append(rows - left)
            taken[x] += sum((rows - left).values())
            g, _, _ = tally(m, trades)
            gone[x] += g
            k_short[x] += short(m, trades)
            m.store.db.close()
        assert snaps[0] == snaps[1]   # (the same case both ways)
        if out[0] - out[1]:
            more.append(seed)
    with capsys.disabled():
        print(f"\nfix_catchup across two starts, {tape_kind}: {SEEDS} cases: rows taken out {taken[0]:,} now, "
              f"{taken[1]:,} by the rule before; real trades removed {gone[0]} now ({k_short[0]} prices and sizes "
              f"short), {gone[1]} by the rule before ({k_short[1]} short); cases taking one it would not: {more[:10]}")
    assert not more


TAGGED = ["thin-start", "thin-restart", "thin-restart40", "busy-start", "busy-restart", "dense-start", "dense-restart"]


@pytest.mark.parametrize("family", TAGGED)
@pytest.mark.parametrize("path", ["live", "fix_catchup"])
def test_tagged_catch_ups_lose_no_real_trade_and_go_once(tmp_path, monkeypatch, path, family, capsys):
    """Every catch-up marked (add-on 26; 23+ connected first), so stored as catch-up rows, with the hard cases (real
    trades among its lines, a copy the history misses, a stored line lost, the Z first, trades lost at a restart).
    After the live check (`live`) or none (`fix_catchup` alone: a server that compared nothing), fix_catchup takes out
    no untagged row (by rowid) and no real trade goes (none short of its price and size, in a dense market), and a
    second look over the same days takes nothing (catchup_spans: the burst had tags, though none is left). After a
    start no tagged row is left whose trade the history holds (an untagged row of its price and size at its mark's
    millisecond), but one the live check paired with another's history row (that row stands for one copy of it). At a
    restart the rows stored before are at the PC's time: the copies the live check left stay twice (reported). A case
    whose catch-up came oldest first has no copy (its history stops before it) nor tag: the rule before's (above)."""
    gone, short_, untagged_out, stuck, twice, total, bad, plain_cases, relooks = 0, 0, 0, 0, 0, 0, [], 0, 0
    if path == "fix_catchup":
        monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)
    for seed in range(SEEDS // 2):
        (tmp_path / str(seed)).mkdir()
        m = market(tmp_path / str(seed), monkeypatch)
        trades = case(m, random.Random(f"tagged-{family}-{seed}"), family, path, marked=True)
        db = m.store.db
        tags = {r[0] for r in db.execute("SELECT tick FROM catchup_rows")}
        if not tags:
            plain_cases += 1
            m.store.db.close()
            continue
        plain = {r[0] for r in db.execute("SELECT rowid FROM ticks")} - tags
        fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lambda s: None, now=START + 86_400_000)
        left = {r[0] for r in db.execute("SELECT rowid FROM ticks")}
        relook = second_look(m)
        relooks += relook
        g, t, n = tally(m, trades)
        k = short(m, trades)
        out = len(plain - left)
        held = 0
        if family.split("-")[1] == "start":
            held = db.execute("SELECT COUNT(*) FROM catchup_rows c WHERE EXISTS (SELECT 1 FROM ticks t WHERE t.symbol=c.symbol "
                              "AND t.ts=c.at AND t.price=c.price AND t.size=c.size AND t.rowid NOT IN (SELECT tick FROM "
                              "catchup_rows) AND t.rowid NOT IN (SELECT tick FROM catchup_kept))").fetchone()[0]
        gone += g
        short_ += k
        untagged_out += out
        stuck += held
        twice += t
        total += n
        if (k if family.startswith("dense") else g) or out or held or relook:
            bad.append(seed)
        m.store.db.close()
    with capsys.disabled():
        print(f"\ntagged, {path}, {family}: {SEEDS // 2 - plain_cases} cases with tags, {total:,} trades: {gone} real "
              f"trades gone ({short_} prices and sizes short), {untagged_out} untagged rows taken out, {stuck} tagged "
              f"rows left whose trade the history holds, {relooks} taken by a second look, {twice:,} left twice (cases "
              f"{bad[:10]})")
    assert not bad
