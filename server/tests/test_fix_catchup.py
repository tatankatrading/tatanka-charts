"""chartsrv.fix_catchup: a NinjaTrader started mid-session with add-on 22 stored its catch-up twice (the live copies,
stamped as the add-on sent them, and the gap fill history's, at the exchange's time), on a server before 25 (old_server:
its live check bypassed; a server of 25 keeps those once as they come). The repair keeps each once, as the server does
now: the database comes out exactly as add-on 23 would have stored it, trades and 1-minute bars. A gap fill with
nothing sent twice, a failed history and a dry run change nothing. Two NinjaTrader starts close together: the second
look takes no pair the rule before server 25 would not (the third review's)."""
import random
from collections import Counter

import pytest

from chartsrv import fix_catchup
from chartsrv.gapfill import COPY_RUN, TRIM

from test_gapfill_copies import START, STORED, bars_of, feed, market, ms, run, stored, tape

DAY = 86_400_000


@pytest.fixture
def old_server(monkeypatch):
    """A server before 25: add-on 22's catch-up (no 7th field) was compared with nothing, stored twice as it came."""
    from chartsrv.gapfill import GapFill
    monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)


def stored_bars(m):
    return {r[0]: tuple(r[1:]) for r in m.store.db.execute("SELECT t,o,h,l,c,v,bv,sv,n FROM bars_1m WHERE symbol='ES'")}


def repair(m, yes, lines):
    return fix_catchup.fix(m.s.db_path, yes=yes, days=2, out=lines.append, now=START + DAY)


@pytest.mark.parametrize("span", [70_000, 4_000], ids=["over-a-minute", "in-4s"])
@pytest.mark.parametrize("order", ["last", "newest"])
def test_a_catch_up_stored_twice_comes_out_as_add_on_23_stores_it(tmp_path, monkeypatch, old_server, order, span):
    m = market(tmp_path, monkeypatch)
    trades, catchup = tape(random.Random(f"fix{order}{span}"), START - 1000, 300, span)
    expect, both = run(m, feed(22), trades, catchup, order, marks=False)
    assert len(both) >= COPY_RUN and len(stored(m)) == len(expect) + len(both)   # add-on 22: twice

    lines = []
    assert repair(m, False, lines) is None and len(stored(m)) == len(expect) + len(both)   # a dry run changes nothing
    assert f"{len(both):,} trades" in lines[0] and "Nothing changed" in lines[-1]
    lines = []
    backup = repair(m, True, lines)
    assert backup is not None and backup.exists()
    assert stored(m) == sorted(expect)   # each once: the history's copy, at its time, with the live side
    want = bars_of(expect)
    assert stored_bars(m) == want        # every minute either copy was in built again, none left empty
    assert any(f"trades {len(expect) + len(both):,} -> {len(expect):,}" in s for s in lines)
    lines = []
    assert repair(m, True, lines) is None and lines == ["No catch-up stored twice found."]   # nothing left to do


@pytest.mark.parametrize("answered,order", [(True, "oldest"), (False, "newest")], ids=["oldest-first", "failing"])
def test_nothing_sent_twice_is_left_as_it_is(tmp_path, monkeypatch, old_server, answered, order):
    """Oldest first, the history stops before the catch-up; a failed history brings nothing: no trade twice."""
    m = market(tmp_path, monkeypatch)
    trades, catchup = tape(random.Random(f"none{order}"), START - 1000, 300, 70_000)
    expect, both = run(m, feed(22), trades, catchup, order, answered=answered, marks=False)
    assert not both and stored(m) == sorted(expect)
    before, bars = stored(m), stored_bars(m)
    lines = []
    assert repair(m, True, lines) is None and lines == ["No catch-up stored twice found."]
    assert stored(m) == before and stored_bars(m) == bars


def test_add_on_23_left_only_its_run_ends_and_those_by_their_tags(tmp_path, monkeypatch):
    """The live check kept the run once but its outermost TRIM at each end; those copies are catch-up rows (server 26),
    and fix_catchup takes each out by its tag: every trade once, the history's row with the live side."""
    m = market(tmp_path, monkeypatch)
    trades, catchup = tape(random.Random("r23"), START - 1000, 300, 70_000)
    expect, both = run(m, feed(23), trades, catchup, "newest")
    assert both and stored(m) == sorted(expect)
    (tmp_path / "once").mkdir()   # (what run() expects with no run end left twice)
    once, _ = run(market(tmp_path / "once", monkeypatch), feed(23), trades, catchup, "newest", trim=0)
    lines = []
    assert repair(m, True, lines) is not None and stored(m) == sorted(once) and len(once) == len(expect) - 2 * TRIM
    assert stored_bars(m) == bars_of(once)
    lines = []
    assert repair(m, True, lines) is None and lines == ["No catch-up stored twice found."]


def test_a_live_tape_like_the_history_but_not_its_copy_is_kept(tmp_path, monkeypatch, old_server):
    """Live trades after a gap fill that only resemble its history (the same prices, other sizes and order) pair
    nothing: only runs of COPY_RUN alike one for one count."""
    m = market(tmp_path, monkeypatch)
    trades, catchup = tape(random.Random("alike"), START - 1000, 300, 70_000)
    rng = random.Random(5)
    other = [(t, px, rng.choice((1, 2, 3, 4, 5, 8)), s) for t, px, _, s in catchup]
    rng.shuffle(other)
    run(m, feed(22), trades, sorted(other), "oldest", marks=False)
    before = stored(m)
    lines = []
    assert repair(m, True, lines) is None and stored(m) == before


def test_only_the_days_asked_are_looked_at(tmp_path, monkeypatch, old_server):
    m = market(tmp_path, monkeypatch)
    trades, catchup = tape(random.Random("days"), START - 1000, 300, 4_000)
    expect, both = run(m, feed(22), trades, catchup, "newest", marks=False)
    lines = []
    assert fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lines.append, now=START + 5 * DAY) is None
    assert len(stored(m)) == len(expect) + len(both) and ms(10, 0) < START


@pytest.mark.parametrize("order", ["last", "newest"])
@pytest.mark.parametrize("how", ["chunks", "no-side"])
def test_older_servers_writes_and_a_catch_up_with_no_side(tmp_path, monkeypatch, old_server, order, how):
    """chunks: a server before 23 wrote the history as it came, CHUNK at a time (TAIL nothing held), some before the
    live trades were written. no-side: NinjaTrader has no bid or ask yet as it starts, so the catch-up comes with none.
    (chunks: the history's last chunk, written after the live trades, looks like a gap's history after the rows stored
    before it: no run crosses into it, so the copies of the trades next to it, up to a chunk, stay twice; none lost.)"""
    from chartsrv import gapfill
    if how == "chunks":
        monkeypatch.setattr(gapfill, "TAIL", 0)
        monkeypatch.setattr(gapfill, "CHUNK", 50)
    m = market(tmp_path, monkeypatch)
    trades, catchup = tape(random.Random(f"{how}{order}"), START - 1000, 400, 70_000)
    if how == "no-side":
        trades = trades[:150] + [(t, px, size, 0) for t, px, size, _ in trades[150:]]
        catchup = trades[150:]
    expect, both = run(m, feed(22), trades, catchup, order, marks=False)
    assert len(both) >= COPY_RUN and len(stored(m)) == len(expect) + len(both)
    lines = []
    assert repair(m, True, lines) is not None
    rows = stored(m)
    if how == "chunks":
        keys = {r[:3] for r in rows}
        assert all(x[:3] in keys for x in expect) and 0 <= len(rows) - len(expect) < 50   # none lost, a chunk at most
        assert stored_bars(m) == bars_of(rows)
    else:
        assert rows == sorted(expect) and stored_bars(m) == bars_of(expect)


def _old_server_db(path, order, force, gap):
    """A chart.db as a server before 23 wrote it, row by row: the stored trade, the catch-up as sent (a trade every
    5 ms, from START), live trades while the history downloads (the first `gap` ms after the catch-up's last), the
    history at its Z (no side), more live trades. force: a trade stored once has the print of the history's trade just
    before the catch-up (c0): newest first, the first new live trade; last first, the first one sent. Returns what
    must be left: every trade once."""
    import sqlite3

    from chartsrv.store import SCHEMA, UPSERT_BAR
    rng = random.Random(f"{order}{force}{gap}")
    px, tp = 7000.0, []
    for t in sorted(rng.sample(range(ms(10, 0, 31), START - 1000), 3000)):
        px = max(100.0, px + rng.choice((-2, -1, 0, 0, 0, 1, 2)) * 0.25)
        tp.append((t, px, rng.choice((1, 1, 1, 1, 2, 2, 3, 4, 5, 8, 10))))
    n = 300
    c0 = tp[-n - 1]
    if force and order == "last":
        tp[-1] = (tp[-1][0], c0[1], c0[2])
    cu = tp[-n:]
    sent = cu[::-1] if order == "newest" else [cu[-1]] + cu[:-1]
    first_live = sent[0][0] // 1000 * 1000
    hist = [(t, p, s, 0) for t, p, s in tp if t < first_live]
    live = [(START + 5 * k, p, s, rng.choice((-1, 1))) for k, (t, p, s) in enumerate(sent)]
    end = live[-1][0]
    xs = [(end + gap + 500 * k, cu[-1][1] + rng.choice((-1, 0, 1)) * 0.25, rng.choice((1, 2, 3, 5)), rng.choice((-1, 1)))
          for k in range(20)]
    if force and order == "newest":
        xs[0] = (xs[0][0], c0[1], c0[2], xs[0][3])
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    for rows in ([(ms(10, 0, 30), 7000.0, 2, 1)], live, xs[:10], hist, xs[10:]):
        db.executemany("INSERT INTO ticks VALUES ('ES',?,?,?,?)", rows)
    side = {(t, p, s): x for (t, p, s), (_, _, _, x) in zip(sent, live)}
    paired = [x for x in sent if x[0] < first_live]   # one run: its outermost TRIM at each end stay twice
    twice = set(paired[:TRIM] + paired[-TRIM:])
    keep = [(ms(10, 0, 30), 7000.0, 2, 1)] + [(t, p, s, side.get((t, p, s), 0) if (t, p, s) not in twice else 0)
                                              for t, p, s, _ in hist]
    keep += [r for r, x in zip(live, sent) if x[0] >= first_live or x in twice] + xs
    db.executemany(UPSERT_BAR, [("ES", k, *v) for k, v in bars_of(keep + [r for r, (t, p, s) in zip(live, sent)
                                                                           if t < first_live]).items()])
    db.commit()
    db.close()
    return keep


@pytest.mark.parametrize("force", [True, False], ids=["c0s-print", "any"])
@pytest.mark.parametrize("order", ["last", "newest"])
def test_a_trade_stored_once_next_to_the_catch_up_stays(tmp_path, order, force):
    """A run grows as far as the prints stay alike: past the catch-up's oldest trade it meets the history's trade before
    it (c0). The first live trade (sent first: the history stops before its second) and NinjaTrader's new trades
    after the burst are never compared, so one with c0's print stays."""
    import sqlite3
    path = tmp_path / "chart.db"
    keep = _old_server_db(path, order, force, gap=500)
    lines = []
    assert fix_catchup.fix(path, yes=True, days=2, out=lines.append, now=START + DAY) is not None
    db = sqlite3.connect(path)
    assert sorted(tuple(r) for r in db.execute("SELECT ts, price, size, side FROM ticks")) == sorted(keep)
    assert {r[0]: tuple(r[1:]) for r in db.execute("SELECT t,o,h,l,c,v,bv,sv,n FROM bars_1m")} == bars_of(keep)


# --- update.cmd's check: once per database ---------------------------------------------------------------------

def test_update_lists_them_asks_once_and_a_declined_fix_is_not_asked_again(tmp_path, monkeypatch, old_server):
    m = market(tmp_path, monkeypatch)
    trades, catchup = tape(random.Random("upd"), START - 1000, 300, 70_000)
    expect, both = run(m, feed(22), trades, catchup, "newest", marks=False)
    path, lines = m.s.db_path, []
    assert fix_catchup.update(path, out=lines.append, now=START + DAY) == fix_catchup.FOUND
    assert any(f"{len(both):,} trades" in s for s in lines) and "backs up your database first" in lines[-1]
    assert len(stored(m)) == len(expect) + len(both) and fix_catchup.checked(path) is None   # nothing changed or kept
    assert fix_catchup.main(["--db", str(path), "--decline"]) == 0
    assert fix_catchup.checked(path)["result"] == "declined"
    lines = []
    assert fix_catchup.update(path, out=lines.append, now=START + DAY) == 0 and lines == []   # never asked again
    assert len(stored(m)) == len(expect) + len(both)


def test_each_update_looks_since_the_last_look(tmp_path, monkeypatch, old_server):
    """A look before the catch-up (none found then) and the next update finds it; a look after it, nothing to ask."""
    m = market(tmp_path, monkeypatch)
    trades, catchup = tape(random.Random("upd-since"), START - 1000, 300, 70_000)
    expect, both = run(m, feed(22), trades, catchup, "newest", marks=False)
    fix_catchup.remember(m.s.db_path, "none", now=START + DAY)
    lines = []
    assert fix_catchup.update(m.s.db_path, out=lines.append, now=START + 2 * DAY) == 0 and lines == []
    fix_catchup.remember(m.s.db_path, "none", now=START - DAY)
    assert fix_catchup.update(m.s.db_path, out=lines.append, now=START + 2 * DAY) == fix_catchup.FOUND
    assert any(f"{len(both):,} trades" in s for s in lines)
    assert fix_catchup.main(["--db", str(m.s.db_path), "--update", "--yes"]) == 0   # the same days as the look
    assert stored(m) == sorted(expect) and fix_catchup.checked(m.s.db_path)["result"] == "fixed"


def test_update_with_none_found_remembers_it(tmp_path, monkeypatch, old_server):
    m = market(tmp_path, monkeypatch)
    trades, catchup = tape(random.Random("upd-none"), START - 1000, 300, 70_000)
    run(m, feed(22), trades, catchup, "oldest", marks=False)
    lines = []
    assert fix_catchup.update(m.s.db_path, out=lines.append, now=START + DAY) == 0 and lines[-1].strip() == "None found."
    assert fix_catchup.checked(m.s.db_path)["result"] == "none"
    lines = []
    assert fix_catchup.update(m.s.db_path, out=lines.append, now=START + DAY) == 0 and lines == []


def test_yes_fixes_and_remembers_and_no_room_changes_nothing(tmp_path, monkeypatch, old_server):
    m = market(tmp_path, monkeypatch)
    trades, catchup = tape(random.Random("upd-yes"), START - 1000, 300, 70_000)
    expect, both = run(m, feed(22), trades, catchup, "last", marks=False)
    path = str(m.s.db_path)
    import shutil
    from collections import namedtuple
    real = shutil.disk_usage
    monkeypatch.setattr(fix_catchup.shutil, "disk_usage", lambda p: namedtuple("U", "total used free")(1, 1, 1000))
    assert fix_catchup.main(["--db", path, "--yes", "--days", "36500"]) == 1   # no room for the backup
    assert len(stored(m)) == len(expect) + len(both) and fix_catchup.checked(m.s.db_path) is None
    monkeypatch.setattr(fix_catchup.shutil, "disk_usage", real)
    assert fix_catchup.main(["--db", path, "--yes", "--days", "36500"]) == 0
    assert stored(m) == sorted(expect) and fix_catchup.checked(m.s.db_path)["result"] == "fixed"


def test_update_on_a_new_install_has_nothing_to_check(tmp_path):
    assert fix_catchup.main(["--update", "--db", str(tmp_path / "chart.db")]) == 0


# Two NinjaTrader starts close together (the third review's test_r3_fix.py, b and c). Start 1's catch-up comes with
# pauses over TIGHT_MS between its lines (its pairs cut now, all taken by the rule before); start 2's, 40 s later,
# repeats the same stretch. Each pair the rule before found keeps its rows out of the next look, fixed or not, so the
# second look compares with the same rows as before: nothing taken that the rule before would not take.
OTHERS = [(7000.25, 1), (7000.0, 2), (7000.25, 3), (7000.0, 5), (7000.25, 10)]


def thin_ones(rng, t0, t1, n, p1):
    out = []
    for t in sorted(rng.sample(range(t0 + 1, t1), n)):
        px, size = (7000.0, 1) if rng.random() < p1 else rng.choice(OTHERS)
        out.append((t, px, size, rng.choice((-1, 1))))
    return out


def rule_before_pairs(db, since):
    """The pairs fix_catchup's rule before server 25 finds, catch-up by catch-up (its own `taken`): copies() of each
    burst and the unsided history before it, every pair taken."""
    from chartsrv.gapfill import copies
    pairs, taken = set(), set()
    for ts, rowid in fix_catchup.starts(db, "ES", since):
        live, prev = [], ts
        for r in db.execute("SELECT rowid, ts, price, size, side FROM ticks WHERE symbol='ES' AND ts>=? AND ts<? AND "
                            "rowid>? ORDER BY rowid LIMIT ?", (ts, ts + fix_catchup.EARLY_MS, rowid, fix_catchup.EARLY_MAX)):
            if r[1] - prev > fix_catchup.BURST_GAP_MS:
                break
            prev = max(prev, r[1])
            if r[0] not in taken:
                live.append(tuple(r))
        if len(live) < COPY_RUN:
            continue
        hist = list(db.execute("SELECT rowid, ts, price, size, side FROM ticks WHERE symbol='ES' AND ts>=? AND ts<? AND "
                               "side=0 ORDER BY ts DESC, rowid DESC LIMIT ?",
                               (ts - fix_catchup.BACK_MS, ts, fix_catchup.HIST_MAX)))[::-1]
        hist = [tuple(r) for r in hist if r[0] not in taken]
        for i, j in copies([r[2:4] for r in hist], [r[2:4] for r in live]):
            pairs.add((hist[i][0], live[j][0]))
            taken |= {hist[i][0], live[j][0]}
    return pairs



def two_starts(m, tp, second, sweep, rng):
    """Start 1: the tape's last 200 as add-on 22's catch-up, oldest first, 30 ms apart, and its history. Start 2, 40 s
    later: `second` (the same stretch again) 1 ms apart, then `sweep` one-lots at 7000.0 1 to 2 ms apart (one order
    hitting resting one-lots), its history the 5 trades of NinjaTrader's downtime. (The sweep, the downtime.)"""
    from chartsrv.gapfill import EARLY_MS
    f = feed(22)
    m.gapfill.requests(START - 1000, live=True)
    cu = tp[-200:]
    first_live = cu[-1][0] // 1000 * 1000
    clock = START
    for t, px, size, side in cu:
        f._line(m, f"T|ES|{clock}|{px}|{size}|{side}\n".encode())
        clock += 30
    hist1 = [x for x in tp if STORED[0] < x[0] < first_live]
    for t, px, size, _ in hist1:
        f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    f._line(m, f"Z|ES|ticks|{len(hist1)}|ok\n".encode())
    m.flush_for_read()
    down = [(clock + 5000 + k * 1000, 7000.25, 2, 1) for k in range(5)]
    f2 = feed(22)
    m.gapfill.requests(clock + 40_000 - 1000, live=True)
    clock += 40_000
    for t, px, size, side in second:
        f2._line(m, f"T|ES|{clock}|{px}|{size}|{side}\n".encode())
        clock += 1
    real = []
    for _ in range(sweep):
        clock += rng.randint(1, 2)
        f2._line(m, f"T|ES|{clock}|7000.0|1|1\n".encode())
        real.append((clock, 7000.0, 1, 1))
    for t, px, size, _ in down:
        f2._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    f2._line(m, f"Z|ES|ticks|{len(down)}|ok\n".encode())
    f2._line(m, f"H|{clock + EARLY_MS}\n".encode())
    m.flush_for_read()
    return real, down


def test_two_starts_a_second_look_takes_no_pair_the_rule_before_would_not(tmp_path, monkeypatch, old_server):
    """Start 2's catch-up repeats start 1's stretch, oldest first: start 1's pairs (cut now) must still keep those
    history rows out of start 2's look, or start 2 pairs its copies with them, pairs the rule before never took."""
    m = market(tmp_path, monkeypatch)
    rng = random.Random("two-starts")
    tp = thin_ones(rng, STORED[0] + 1000, START - 3000, 300, p1=0.4)
    _, down = two_starts(m, tp, tp[-150:], 0, rng)
    db = m.store.db
    before = rule_before_pairs(db, STORED[0] - 60_000)
    now = {(e[0], lt[0]) for ev in fix_catchup.find(db, "ES", STORED[0] - 60_000) for e, lt in ev["pairs"]}
    assert before and now <= before   # (start 1 cut over its 30 ms pauses: both left twice, as they came)
    fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lambda s: None, now=START + DAY)
    truth = Counter([STORED[1:3]] + [x[1:3] for x in tp if x[0] > STORED[0]] + [x[1:3] for x in down])
    assert not truth - Counter(r[1:3] for r in stored(m))   # no print short


def test_two_starts_a_sweep_after_the_second_catch_up_stays(tmp_path, monkeypatch, old_server):
    """As above, start 2's catch-up newest first and a sweep of 20 one-lots right after it (within TIGHT_MS), the 25
    history trades before its oldest copy one-lots at 7000.0 too. The rule before paired start 1's catch-up with that
    history (those rows taken: start 2 finds no run); with start 1's pairs cut and those rows free, start 2 would pair
    with them and its run reach the sweep. None of the sweep goes; nothing taken the rule before would not take."""
    m = market(tmp_path, monkeypatch)
    rng = random.Random("two-starts-c")
    tp = thin_ones(rng, STORED[0] + 1000, START - 3000, 300, p1=0.4)
    i0 = len(tp) - 150
    for k in range(1, 26):
        tp[i0 - k] = (tp[i0 - k][0], 7000.0, 1, 1)
    real, _ = two_starts(m, tp, tp[-150:][::-1], 20, rng)
    db = m.store.db
    before = rule_before_pairs(db, STORED[0] - 60_000)
    now = {(e[0], lt[0]) for ev in fix_catchup.find(db, "ES", STORED[0] - 60_000) for e, lt in ev["pairs"]}
    assert now <= before
    fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lambda s: None, now=START + DAY)
    have = Counter(r[:3] for r in stored(m))
    assert not [g for g in real if not have.get(g[:3])]   # 0 real one-lots removed
