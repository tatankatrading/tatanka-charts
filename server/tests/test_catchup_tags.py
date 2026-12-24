"""Server 26: every trade the server stores from a catch-up's marked T line (its 7th field, NinjaTrader's own time:
add-on 23 and later, to a server whose V line says it takes it) is a catch-up row: store.py's catchup_rows, by the ticks
rowid the trade got, with the symbol, time, price and size it was stored with, its mark and its catch-up (the highest
rowid when its add-on connection began). ticks itself is as it was (no column, no index: a rollback to the server
before still writes it, and an upgrade rewrites none of its rows).

fix_catchup then takes out a tagged row only, against an untagged row of its price and size at its mark's very
millisecond (the gap fill's history: NinjaTrader's own time, as the mark), one for one per catch-up, never a run's ends
left (no TRIM: the tag is the evidence), and never an untagged row of a burst that has or had tagged rows (the rule
before is kept, whole, for bursts with none). Here: thin markets' runs of identical one-lots with a sweep of real ones right
after; mixed sessions; a millisecond's trades one for one; the rows other tools delete taking their tags with them (no
tag left for a rowid given again); a rollback to the server before and back; a second look over the same days taking
nothing (catchup_spans: a burst that had tags keeps that rule once they are gone); live trades at a mark's
millisecond, never a history row (the gap's history stops at the connection's first live stamp); and that the tests
fail if fix_catchup may take an untagged row (the mutation check)."""
import asyncio
import random
import sqlite3
from collections import Counter

import pytest

from chartsrv import backup, fix_catchup, fix_roll, sessions, wipe_market_data
from chartsrv import store as store_mod
from chartsrv.gapfill import EARLY_MS, TRIM, GapFill
from chartsrv.models import Bar, Marked, Tick
from chartsrv.store import SCHEMA, Store
from chartsrv.upkeep import YEAR_MS, Upkeep

from test_gapfill_copies import START, STORED, bars_of, feed, market, ms, stored

DAY = 86_400_000
MIN = 60_000
LOOK = START - 2 * DAY   # fix_catchup's look: from here
ONE = (7000.0, 1)        # a thin market's usual print: a one-lot at one price
KINDS = [(7000.25, 1), (7000.0, 2), (7000.25, 3), (7000.0, 5), (7000.25, 10), (7000.0, 25)]
# The server before 26 wrote this SCHEMA and nothing after it (store.py only appends the catch-up's tables to it).
MAIN_SCHEMA = SCHEMA.split("CREATE TABLE IF NOT EXISTS catchup_rows")[0]


@pytest.fixture
def old_server(monkeypatch):
    """No live check (a server that compared nothing, or one whose burst was cut short): stored as it came."""
    monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)


def send(f, m, stamp, px, size, side, at=None):
    f._line(m, f"T|ES|{stamp}|{px}|{size}|{side}{'' if at is None else f'|{at}'}\n".encode())


def history(f, m, hist):
    for t, px, size, _ in hist:
        f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    f._line(m, f"Z|ES|ticks|{len(hist)}|ok\n".encode())


def tags(db) -> dict:
    return {r[0]: tuple(r[1:]) for r in db.execute("SELECT tick, symbol, ts, price, size, at, since FROM catchup_rows")}


def stale(db) -> int:
    """Tags (catch-up rows and kept rows) whose trade is gone, or whose rowid holds another trade now."""
    return db.execute("SELECT COUNT(*) FROM catchup_rows c WHERE NOT EXISTS (SELECT 1 FROM ticks t WHERE t.rowid=c.tick "
                      "AND t.symbol=c.symbol AND t.ts=c.ts AND t.price=c.price AND t.size=c.size)").fetchone()[0] + \
        db.execute("SELECT COUNT(*) FROM catchup_kept k WHERE NOT EXISTS (SELECT 1 FROM ticks t WHERE "
                   "t.rowid=k.tick)").fetchone()[0]


def repair(path, out=None):
    return fix_catchup.fix(path, yes=True, days=2, out=(out.append if out is not None else lambda s: None),
                           now=START + DAY)


def rowids(db) -> dict:
    return {r[0]: tuple(r[1:]) for r in db.execute("SELECT rowid, ts, price, size, side FROM ticks")}


# --- the tag: stored with the trade -------------------------------------------------------------------------------------

@pytest.mark.parametrize("version", [23, 24, 25, 26])
def test_each_marked_line_is_a_catch_up_row_by_the_rowid_it_got(tmp_path, monkeypatch, version):
    """Any add-on that marks (23 and later): each 7-field T line's trade tagged with its mark and catch-up, in the order
    the lines came, among unmarked ones and the history's (never tagged); add-on 22's 6-field lines never."""
    m = market(tmp_path, monkeypatch)
    f, old = feed(version), feed(22)
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    since = m.gapfill.since
    assert since == m.store.max_tick_rowid() == 1   # (the stored trade before the gap)
    lines = [(START, 7000.0, 1, 1, None), (START + 1, 7000.25, 2, -1, START - 30_000), (START + 1, 7000.0, 1, 1, None),
             (START + 2, 7000.0, 1, -1, START - 29_000), (START + 2, 7000.0, 1, 0, START - 29_000),
             (START + 3, 7000.5, 4, 1, START - 20_000)]
    for stamp, px, size, side, at in lines:
        send(f, m, stamp, px, size, side, at)
    send(old, m, START + 4, 7000.0, 3, 1)
    history(f, m, [(START - 30_000, 7000.25, 2, 0), (START - 29_000, 7000.0, 1, 0)])
    m.flush_for_read()
    db = m.store.db
    rows = rowids(db)
    got = tags(db)
    marked = [x for x in lines if x[4] is not None]
    assert len(got) == len(marked)   # (one each)
    for rowid, x in zip(sorted(got), marked):   # in the order the lines came
        assert got[rowid] == ("ES", x[0], x[1], x[2], x[4], since) and rows[rowid] == x[:4]
    untagged = [r for k, r in rows.items() if k not in got]
    assert len(untagged) == 1 + 2 + 1 + 2   # the stored one, the unmarked lines, add-on 22's, the history's
    assert stale(db) == 0


def test_a_marked_trade_moved_into_its_session_is_tagged_as_stored(tmp_path, monkeypatch):
    """Sent in the 16:00 CT break, the trade is stored at its session's last millisecond (Market.on_tick): its tag
    carries that time, the one its row has."""
    m = market(tmp_path, monkeypatch)
    f = feed(26)
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    stamp = ms(16, 10)
    send(f, m, stamp, 7000.0, 1, 1, ms(15, 59, 50))
    m.flush_for_read()
    (rowid, row), = [(k, r) for k, r in rowids(m.store.db).items() if r[0] != STORED[0]]
    assert row[0] == ms(15, 59, 59, 999) != stamp and tags(m.store.db) == {rowid: ("ES", row[0], 7000.0, 1,
                                                                                    ms(15, 59, 50), 1)}


def test_a_write_that_failed_keeps_the_tag_for_the_next(tmp_path, monkeypatch):
    """The database not writable for a moment (a full disk): the marked trade waits in the buffer as it came, and is
    stored tagged once a write works."""
    m = market(tmp_path, monkeypatch)
    f = feed(26)
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    real = m.store.write
    calls = []

    def failing(ticks, bars):
        calls.append(len(ticks))
        if len(calls) == 1:
            raise sqlite3.OperationalError("database or disk is full")
        real(ticks, bars)
    monkeypatch.setattr(m.store, "write", failing)
    send(f, m, START, 7000.0, 1, 1, START - 5000)
    m.flush_for_read()   # fails: logged, kept
    assert not tags(m.store.db) and m.tick_buf and type(m.tick_buf[0]) is Marked
    m.flush_for_read()
    assert [x[4] for x in tags(m.store.db).values()] == [START - 5000] and not m.tick_buf


def test_a_stale_tag_at_the_rowid_a_marked_trade_gets_is_replaced(tmp_path, monkeypatch):
    """A tag left at the next rowid (a backup of another time restored by a server before 26): the marked trade stored
    there gets its own tag, not that one (which, not matching its row, would leave the copy untagged)."""
    m = market(tmp_path, monkeypatch)
    nxt = m.store.max_tick_rowid() + 1
    with m.store.db:
        m.store.db.execute("INSERT INTO catchup_rows VALUES (?,'ES',1,7000.0,9,1,0)", (nxt,))
    m.store.write([Marked("ES", START, 7000.0, 1, 1, START - 5000, 1, START)], [])
    assert tags(m.store.db) == {nxt: ("ES", START, 7000.0, 1, START - 5000, 1)}


def test_the_catch_ups_since_is_taken_once_the_trades_before_it_are_stored(tmp_path, monkeypatch):
    """A trade of the connection before still waiting to be written at the hello (written every second): written
    first, so its rowid is among those stored before the new connection (`since`), never one of its own."""
    m = market(tmp_path, monkeypatch)
    m.on_tick(Tick("ES", START - 2000, 7000.0, 1, 0), live=False)
    assert m.tick_buf
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    assert m.gapfill.since == m.store.max_tick_rowid() == 2


# --- a thin market: runs of identical one-lots, real ones swept right after -------------------------------------------

def thin_case(m, f, n, rng, sweep=20):
    """A thin market's NinjaTrader start: 130 trades of mixed prints, 20 one-lots (ONE), then the catch-up: 40 trades of
    mixed prints and `n` one-lots, the newest alone in its second (firstLive: unmarked, never in the history). It comes
    newest first, the add-on marking all but that one; then `sweep` real one-lots 1 to 2 ms apart (one order sweeping
    resting one-lots), then the history (up to firstLive's second) and the add-on's heartbeat once the burst's 30 s are
    over. The rule without marks, on such a tape, runs from the catch-up into the 20 one-lots before it and pairs the
    sweep with them. Returns what must be stored (every trade once) and the sweep."""
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    clock = STORED[0] + 1000
    tp = []
    for _ in range(130):
        clock += rng.randint(300, 2000)
        tp.append((clock, *(ONE if rng.random() < 0.5 else rng.choice(KINDS)), 0))
    for _ in range(20):
        clock += rng.randint(150, 400)
        tp.append((clock, *ONE, 0))
    cu = []
    for k in range(40):
        clock += rng.randint(300, 900)
        cu.append((clock, *(KINDS[k % len(KINDS)] if k % 3 else ONE), rng.choice((-1, 1))))
    for _ in range(n - 1):
        clock += rng.randint(150, 400)
        cu.append((clock, *ONE, rng.choice((-1, 1))))
    newest = (clock // 1000 + 1) * 1000 + 100
    cu.append((newest, *ONE, 1))
    assert newest < START - 1000
    first_live = newest // 1000 * 1000
    stamp = START
    sent = []
    for t, px, size, side in cu[::-1]:
        send(f, m, stamp, px, size, side, t if t < first_live else None)
        sent.append((stamp, px, size, side))
        stamp += 2
    swept = []
    for _ in range(sweep):
        stamp += rng.randint(1, 2)
        send(f, m, stamp, *ONE, -1)
        swept.append((stamp, *ONE, -1))
    hist = [x for x in tp + cu if x[0] < first_live]
    history(f, m, hist)
    f._line(m, f"H|{stamp + EARLY_MS}\n".encode())
    m.flush_for_read()
    side = {x[0]: x[3] for x in cu}
    expect = [STORED] + [(t, px, size, side.get(t, 0)) for t, px, size, _ in hist] + [sent[0]] + swept
    return expect, swept


@pytest.mark.parametrize("n", [6, 12, 20, 50])
@pytest.mark.parametrize("live", [True, False], ids=["after-the-live-check", "no-live-check"])
def test_a_thin_markets_tagged_one_lots_go_and_none_of_the_real_ones(tmp_path, monkeypatch, n, live):
    """6, 12, 20 or 50 identical one-lots in the catch-up and 20 real ones swept right after it: every tagged copy goes
    (the history's row kept, with the live side), none of the real ones, nor any untagged row; no tag is left. The live
    check (when it ran) left its run's ends and the one-lots no run tells apart, tagged; fix_catchup settles them."""
    if not live:
        monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)
    m = market(tmp_path, monkeypatch)
    expect, swept = thin_case(m, feed(26), n, random.Random(f"thin{n}"))
    db = m.store.db
    before = rowids(db)
    tagged = set(tags(db))
    assert len(tagged) == 40 + n - 1 - (m.gapfill.health()["ES"].get("copies", 0) if live else 0)
    lines = []
    assert repair(m.s.db_path, lines) is not None
    after = rowids(db)
    assert set(before) - set(after) == tagged   # every tagged copy, nothing else
    assert stored(m) == sorted(expect) and all(x in after.values() for x in swept)
    assert not tags(db) and stale(db) == 0
    assert {r[0]: tuple(r[1:]) for r in db.execute("SELECT t,o,h,l,c,v,bv,sv,n FROM bars_1m WHERE symbol='ES'")} == \
        bars_of(expect)
    assert any(f"{len(tagged):,} trades" in s for s in lines) or len(tagged) == 0
    assert repair(m.s.db_path) is None   # nothing left to do


def test_mutation_letting_fix_catchup_take_an_untagged_row_loses_the_sweep(tmp_path, monkeypatch, old_server):
    """The mutation check: the same tape with fix_catchup allowed to take an untagged row of a burst with tagged rows
    (the rule without marks unfiltered there, as before server 26: tags and spans both bypassed): it pairs the sweep
    with the one-lots before the catch-up and real trades go, so test_a_thin_markets_tagged_one_lots_go_and_none_of_the_
    real_ones fails. With the guard, none goes (that test)."""
    monkeypatch.setattr(fix_catchup, "untagged", lambda pairs, *a, **k: pairs)
    m = market(tmp_path, monkeypatch)
    expect, swept = thin_case(m, feed(26), 20, random.Random("thin20"))
    repair(m.s.db_path)
    have = Counter(stored(m))
    lost = [x for x in swept if not have[x]]
    assert len(lost) >= 20 - TRIM and stored(m) != sorted(expect)


# --- one for one: a millisecond's trades, sides, times ------------------------------------------------------------------

def one_ms_case(m, f, in_hist, in_cu, sides):
    """A sweep of identical one-lots in one millisecond `t`: `in_hist` of them in the history, `in_cu` sent again by the
    catch-up (marked, sides as given), with a run-up of other trades before it in both."""
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    t = START - 20_000
    lead = [(t - 5000 + k * 50, *KINDS[k % len(KINDS)], 0) for k in range(60)]
    hist = lead + [(t, *ONE, 0)] * in_hist
    stamp = START
    send(f, m, stamp, 7001.0, 1, 1)   # the first live trade: its own second, after them
    for k, (at, px, size, _) in enumerate(lead):
        send(f, m, stamp + 1 + k, px, size, 1, at)
    for k in range(in_cu):
        send(f, m, stamp + 100 + k, *ONE, sides[k], t)
    history(f, m, hist)
    f._line(m, f"H|{stamp + EARLY_MS}\n".encode())
    m.flush_for_read()
    return t


@pytest.mark.parametrize("in_hist,in_cu", [(5, 3), (3, 5), (5, 5)], ids=["history-more", "catch-up-more", "same"])
def test_a_milliseconds_trades_one_for_one(tmp_path, monkeypatch, old_server, in_hist, in_cu):
    """5 one-lots in one millisecond: the catch-up's boundary in it (it sent 3), or the history short of 2 (a provider
    merging them): only as many copies go as there are history rows for them, each history row given one copy's side;
    the trades of that print and millisecond never fewer than either side has."""
    m = market(tmp_path, monkeypatch)
    sides = [1, -1, 1, -1, 1][:in_cu]
    t = one_ms_case(m, feed(26), in_hist, in_cu, sides)
    repair(m.s.db_path)
    rows = [r for r in stored(m) if r[1:3] == ONE]
    at_t = [r for r in rows if r[0] == t]
    copies_left = [r for r in rows if r[0] >= START + 100]
    assert len(at_t) == in_hist and len(copies_left) == max(0, in_cu - in_hist)
    assert len(at_t) + len(copies_left) == max(in_hist, in_cu)
    assert Counter(r[3] for r in at_t) == Counter(sides[:min(in_hist, in_cu)] + [0] * max(0, in_hist - in_cu))


def test_a_copy_one_millisecond_off_its_history_stays_twice(tmp_path, monkeypatch, old_server):
    """The history's time is NinjaTrader's own, as the mark: a row a millisecond off (a history whose times NinjaTrader
    rounds) is no copy's: left twice (both rows), never paired by print alone."""
    m = market(tmp_path, monkeypatch)
    f = feed(26)
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    lead = [(START - 20_000 + k * 50, *KINDS[k % len(KINDS)], 1) for k in range(60)]
    send(f, m, START, 7001.0, 1, 1)
    for k, (at, px, size, side) in enumerate(lead):
        send(f, m, START + 1 + k, px, size, side, at)
    history(f, m, [(at + (1 if k % 2 else 0), px, size, 0) for k, (at, px, size, _) in enumerate(lead)])
    m.flush_for_read()
    n = len(stored(m))
    repair(m.s.db_path)
    assert len(stored(m)) == n - 30 and len(tags(m.store.db)) == 30   # the even ones' copies went, the odd ones' stay


def test_copies_of_rows_stored_live_before_the_gap_are_left_to_the_live_check(tmp_path, monkeypatch, old_server):
    """The server restarted while NinjaTrader ran on: the catch-up repeats trades stored live before the gap, at the
    PC's time, not NinjaTrader's (here 0 to 40 ms late, some by chance at a mark's very millisecond, of its print): no
    tag pairs with those (only rows stored after the catch-up's connection began, as the history wrote them), so none
    goes here; the live check's runs keep those once (test_catchup_restart)."""
    m = market(tmp_path, monkeypatch)
    rng = random.Random("before")
    t0 = ms(10, 10)
    old = []
    for k in range(200):
        t = t0 + k * 700 + rng.randint(0, 300)
        old.append((t, *(ONE if k % 2 else KINDS[k % len(KINDS)]), 0))
    stored_live = [(t + rng.choice((0, 0, 15, 40)), px, size, 0) for t, px, size, _ in old]   # unsided, some on time
    m.store.write([Tick("ES", *x) for x in stored_live], [("ES", Bar(k, *v)) for k, v in bars_of(stored_live).items()])
    f = feed(26)
    hello = stored_live[-1][0] + 20_000
    m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
    send(f, m, hello + 400, 7001.0, 1, 1)
    for k, (t, px, size, _) in enumerate(old[-120:]):
        send(f, m, hello + 401 + k, px, size, 1, t)
    f._line(m, b"Z|ES|ticks|0|ok\n")
    f._line(m, f"H|{hello + 400 + EARLY_MS}\n".encode())
    m.flush_for_read()
    before = stored(m)
    assert sum(x[0] == y[0] for x, y in zip(old, stored_live)) > 20   # (on time: a mark's very millisecond)
    assert repair(m.s.db_path) is None and stored(m) == before


def test_a_second_look_keeps_the_copies_a_short_history_millisecond_left(tmp_path, monkeypatch, old_server):
    """5 copies (no side: NinjaTrader had no bid or ask yet) of one-lots in a millisecond whose history has 3 (a
    provider merging them): 3 go, the 2 left may be their trades' only rows. A second look over the same days
    (update.cmd's looks overlap by an hour; fix_catchup --days N again) must not take them: each history row kept for
    one of that catch-up's copies stands for no other copy of it (catchup_kept)."""
    m = market(tmp_path, monkeypatch)
    t = one_ms_case(m, feed(26), 3, 5, [0] * 5)
    repair(m.s.db_path)
    first = Counter(r for r in stored(m) if r[1:3] == ONE)
    repair(m.s.db_path)
    assert sum(first.values()) == 5 and Counter(r for r in stored(m) if r[1:3] == ONE) == first
    assert sum(n for r, n in first.items() if r[0] == t) == 3


def test_a_history_row_another_rule_paired_stands_for_no_more_copies(tmp_path, monkeypatch, old_server):
    """2 copies (sided) of one-lots in a millisecond whose history has 1 (a provider merging them). Another rule took
    one copy out against that history row and gave it the copy's side, keeping no catchup_kept row (the server before
    26 in a rollback, its live check or its fix_catchup): a sided row is no history row as written, so the other copy,
    perhaps its trade's only row, stays: 2 rows for the 2 trades the catch-up sent."""
    m = market(tmp_path, monkeypatch)
    t = one_ms_case(m, feed(26), 1, 2, [1, 1])
    db = m.store.db
    (hist,) = [k for k, r in rowids(db).items() if r == (t, *ONE, 0)]
    first = min(k for k, x in tags(db).items() if x[4] == t)
    with db:   # (the server before's keep_once: the copy out, its side on the history's row; no kept row)
        db.execute("DELETE FROM ticks WHERE rowid=?", (first,))
        db.execute("UPDATE ticks SET side=1 WHERE rowid=?", (hist,))
    repair(m.s.db_path)
    assert sum(1 for r in stored(m) if r[1:3] == ONE and (r[0] == t or r[0] >= START + 100)) == 2


def pc_behind(m, f, first_side=1, live=None, at_cut=False):
    """The PC's clock 1.5 s behind NinjaTrader's (the add-on stamps live trades with the PC's, marks with
    NinjaTrader's): the server keeps the history's trades only before the first live trade's stamp (gapfill: its
    cutoff), so the catch-up's copies marked in its last ~1.5 s are their trades' only rows; live trades of the
    connection carry stamps in that same stretch. The catch-up: 100 mixed prints, then 10 one-lots in its last 1.2 s,
    sent newest first after its last trade (its first line, `first_side`), ~4 lines a millisecond; then `live` (a live
    trade's line), the history and the heartbeat. `at_cut`: one more one-lot, marked at the first line's very stamp.
    Returns the first line's stamp (the cutoff) and the marks."""
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    s_ex = START + 5000                      # firstLive's second, NinjaTrader's clock
    stamp = s_ex + 200 + 20 - 1500           # the first line's stamp: its trade at s_ex + 200, 20 ms on the wire
    cu = [(s_ex - 30_000 + k * 280, *KINDS[k % len(KINDS)], 0) for k in range(100)] + \
        [(s_ex - 1200 + k * 100, *ONE, 0) for k in range(10)]
    cu = sorted(cu + ([(stamp, *ONE, 0)] if at_cut else []))
    send(f, m, stamp, *ONE, first_side)
    for k, (t, px, size, _) in enumerate(cu[::-1]):
        send(f, m, stamp + 1 + k // 4, px, size, 0, t)
    if live is not None:
        send(f, m, *live)
    history(f, m, [x for x in cu if x[0] < s_ex])   # the add-on sends up to s_ex; the server keeps those < stamp
    f._line(m, f"H|{stamp + EARLY_MS}\n".encode())
    m.flush_for_read()
    return stamp, [x[0] for x in cu]


@pytest.mark.parametrize("side", [0, -1], ids=["no-side", "sided"])
@pytest.mark.parametrize("live", [True, False], ids=["after-the-live-check", "no-live-check"])
def test_a_live_trade_at_a_marks_millisecond_is_no_history_row(tmp_path, monkeypatch, side, live):
    """A real one-lot sent live, stamped at the very millisecond of a catch-up one-lot's mark (above the cutoff: that
    copy is its trade's only row), with no side (NinjaTrader just started) or one: no copy pairs with it (the history
    stops before the connection's first live stamp), and the tagged row stays."""
    if not live:
        monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)
    m = market(tmp_path, monkeypatch)
    target = START + 5000 - 900   # a one-lot's mark, above the cutoff
    cut, marks = pc_behind(m, feed(26), live=(target, *ONE, side))
    assert target in marks and target > cut
    db = m.store.db
    (only,) = [k for k, x in tags(db).items() if x[4] == target]
    (real,) = [k for k, r in rowids(db).items() if r == (target, *ONE, side)]
    repair(m.s.db_path)
    assert only in rowids(db) and real in rowids(db)


def test_the_first_live_trade_at_a_marks_millisecond_is_no_history_row(tmp_path, monkeypatch, old_server):
    """The first line (NinjaTrader's last trade, unmarked, no side), stamped at the very millisecond of a catch-up
    one-lot's mark: it is the connection's first live trade, where the history stops (catchup_spans' cut), so it pairs
    with no copy, though it came before every tagged row."""
    m = market(tmp_path, monkeypatch)
    cut, marks = pc_behind(m, feed(26), first_side=0, at_cut=True)
    assert cut in marks
    db = m.store.db
    (only,) = [k for k, x in tags(db).items() if x[4] == cut]   # (its trade's only row: the history stops before it)
    assert [tuple(r) for r in db.execute("SELECT cut FROM catchup_spans")] == [(cut,)]
    repair(m.s.db_path)
    assert only in rowids(db)


# --- mixed sessions -----------------------------------------------------------------------------------------------------

def test_a_catch_up_partly_unmarked_only_its_tagged_rows_go(tmp_path, monkeypatch, old_server):
    """Add-on 25's queue went before the server's V line came (half full): the catch-up's first 30 lines unmarked, the
    rest marked, real trades after (stored as they came: no live check). fix_catchup takes the tagged copies alone: the
    unmarked lines stay twice (nothing tells them from the real trades of the same burst: the rule without marks is not
    used where tags are), no untagged row goes; so never a real trade the rule before would keep (it would take some
    of the unmarked ones)."""
    m = market(tmp_path, monkeypatch)
    f = feed(25)
    rng = random.Random("mixed")
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    tp = [(START - 90_000 + k * 400 + rng.randint(0, 300), *rng.choice([ONE] + KINDS), 0) for k in range(200)]
    cu = tp[-150:]
    newest = (START - 5000, 7001.0, 1, 1)
    sent = [newest] + cu[::-1]
    first_live = newest[0] // 1000 * 1000
    for k, (t, px, size, _) in enumerate(sent):
        send(f, m, START + 2 * k, px, size, 1, t if k > 30 and t < first_live else None)
    real = [(START + 400 + 3 * k, *ONE, -1) for k in range(20)]
    for x in real:
        send(f, m, *x)
    history(f, m, [x for x in tp if x[0] < first_live])
    f._line(m, f"H|{START + EARLY_MS}\n".encode())
    m.flush_for_read()
    db = m.store.db
    tagged = set(tags(db))
    before = rowids(db)
    snap = tmp_path / "snap.db"   # the same database for the rule before (tags not looked at)
    with sqlite3.connect(snap) as dst:
        db.backup(dst)
    repair(m.s.db_path)
    after = rowids(db)
    assert set(before) - set(after) <= tagged and not tags(db) and stale(db) == 0
    assert all(x in after.values() for x in real)
    unmarked = {(START + 2 * k, px, size) for k, (t, px, size, _) in enumerate(sent[:31])}
    assert sum(r[:3] in unmarked for r in after.values()) == 31   # (each still twice: its history row too)
    monkeypatch.setattr(fix_catchup, "tagged", lambda *a, **k: {})   # (the rule before: no tags, no spans)
    monkeypatch.setattr(fix_catchup, "spans", lambda *a, **k: {})
    repair(snap)
    rule_before = {k: r for k, r in rowids(sqlite3.connect(snap)).items()}
    assert set(before) - set(rule_before) - tagged   # it took untagged rows (unmarked catch-up lines), now kept


def half_full_case(m, f, copy_side, dense, rng):
    """Add-on 25 with server 26, its queue half full: the catch-up's newest 120 trades went before the V line came
    (unmarked), its older 60 one-lots after it (marked; `copy_side` 0: no bid or ask yet), ~4 lines a millisecond when
    `dense` is True, 2 ms apart when False, and when "spread" the marked ones 6 ms apart (taken out, they leave a pause
    over BURST_GAP_MS: the burst a later look finds ends before where they were); then 30 real one-lots swept 1 to 2 ms
    apart, the history, the heartbeat. Returns the sweep."""
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    clock = STORED[0] + 1000
    pre, ones, newest = [], [], []
    for k in range(100):
        clock += rng.randint(300, 900)
        pre.append((clock, *KINDS[k % len(KINDS)], 0))
    for _ in range(60):
        clock += rng.randint(150, 400)
        ones.append((clock, *ONE, 0))
    for k in range(120):
        clock += rng.randint(300, 900)
        newest.append((clock, *(KINDS[k % len(KINDS)] if k % 3 else ONE), 0))
    first_live = (clock // 1000 + 1) * 1000
    stamp = START
    send(f, m, stamp, 7001.0, 1, 1)   # firstLive's: unmarked
    for k, (t, px, size, _) in enumerate(newest[::-1] + ones[::-1], 1):
        stamp += 6 if dense == "spread" and k > 120 else (k % 4 == 0) if dense is True else 2
        send(f, m, stamp, px, size, *((rng.choice((-1, 1)), None) if k <= 120 else (copy_side, t)))
    sweep = []
    for _ in range(30):
        stamp += rng.randint(1, 2)
        send(f, m, stamp, *ONE, -1)
        sweep.append((stamp, *ONE, -1))
    history(f, m, [x for x in pre + ones + newest if x[0] < first_live])
    f._line(m, f"H|{stamp + EARLY_MS}\n".encode())
    m.flush_for_read()
    return sweep


@pytest.mark.parametrize("dense", [False, True, "spread"], ids=["stamps-2ms", "stamps-dense", "tagged-spread"])
@pytest.mark.parametrize("live", [False, True], ids=["no-live-check", "live-check"])
@pytest.mark.parametrize("copy_side", [0, 1], ids=["copies-no-side", "copies-sided"])
def test_a_second_look_over_a_burst_that_had_tags_takes_nothing(tmp_path, monkeypatch, copy_side, live, dense):
    """The first look takes the tagged copies, every one; the burst then holds none. The next look over the same days
    (update.cmd's looks overlap by an hour; fix_catchup --days N) still knows it had tags (catchup_spans) and takes
    nothing: not the unmarked lines left twice on purpose, nor the real sweep after them (with dense stamps, the rule
    without marks would take 22 of its 30 once the tagged rows no longer stood between them)."""
    if not live:
        monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)
    m = market(tmp_path, monkeypatch)
    sweep = half_full_case(m, feed(25), copy_side, dense, random.Random(f"relook{copy_side}{live}{dense}"))
    db = m.store.db
    tagged, before = set(tags(db)), rowids(db)
    repair(m.s.db_path)
    after = rowids(db)
    assert set(before) - set(after) == tagged and all(x in after.values() for x in sweep)
    lines = []
    assert repair(m.s.db_path, lines) is None and rowids(db) == after, lines
    assert [tuple(r)[:2] for r in db.execute("SELECT symbol, since FROM catchup_spans")] == [("ES", 1)]


def written(m, rows):
    """Rows written as one Store.write (a flush), in this order; their rowids."""
    before = m.store.max_tick_rowid()
    m.store.write(rows, [])
    return list(range(before + 1, m.store.max_tick_rowid() + 1))


def originals(n, t0=START - 60_000):
    """A gap fill's history: n trades of mixed prints 300 ms apart (in no repeating order: a run lines up one way
    only), no side."""
    rng = random.Random(f"originals{n}{t0}")
    return [Tick("ES", t0 + k * 300, *rng.choice(KINDS), 0) for k in range(n)]


def test_a_start_a_hole_fill_makes_inside_a_tagged_catch_up_takes_none_of_its_untagged_rows(tmp_path, monkeypatch):
    """A catch-up's 60 tagged copies (no side), then 58 of its lines unmarked, and a last tagged copy 0.6 s on; a hole
    fill's history written later at 3 milliseconds among them makes a start right there, after the catch-up's first
    tagged row: the burst from it holds no tagged row, yet lies inside the catch-up's span, which reaches over it: the
    rule without marks takes none of it (it would take most of its unmarked lines). Only the 60 tagged copies go."""
    m = market(tmp_path, monkeypatch)
    orig = originals(120)
    written(m, orig)   # (its Z came first)
    tagged = written(m, [Marked("ES", START + 1 + k, x.price, x.size, 0, x.ts, 1) for k, x in enumerate(orig[:60])]
                     + [Tick("ES", START + 65 + 2 * j, x.price, x.size, 1) for j, x in enumerate(orig[62:])]
                     + [Marked("ES", START + 600, 7002.0, 1, 0, START - 61_000, 1)])[:60]
    written(m, [Tick("ES", START + 62 + j, 7003.0, 1, 0) for j in range(3)])
    db = m.store.db
    assert START + 65 in {ts for ts, _ in fix_catchup.starts(db, "ES", LOOK)}
    before = rowids(db)
    repair(m.s.db_path)
    assert set(before) - set(rowids(db)) == set(tagged)


def test_a_catch_up_stored_in_writes_over_30_s_apart_keeps_its_whole_span(tmp_path, monkeypatch):
    """A catch-up's 60 unmarked lines (add-on 25's, before the V line) and 60 tagged copies (no side: the history rows
    they pair with keep none, and the second look finds the same start) in one write, 5 more tagged copies of it in a
    write 40 s later: its span is the whole of them (catchup_spans widened by each write), so once the first look took
    the 60 tagged copies out, the second still finds the burst's span starting within it and takes nothing (the 60
    unmarked lines stay twice; with the span the last write's alone, the rule without marks would take most)."""
    m = market(tmp_path, monkeypatch)
    orig = originals(120)
    written(m, orig)
    tagged = written(m, [Tick("ES", START + 2 * k, x.price, x.size, 1) for k, x in enumerate(orig[:60])]
                     + [Marked("ES", START + 120 + 2 * k, x.price, x.size, 0, x.ts, 1) for k, x in enumerate(orig[60:])])[60:]
    written(m, [Marked("ES", START + 40_000 + k, 7002.0, 1, 1, START - 61_000 - k, 1) for k in range(5)])
    db = m.store.db
    before = rowids(db)
    repair(m.s.db_path)
    after = rowids(db)
    assert set(before) - set(after) == set(tagged)
    assert repair(m.s.db_path) is None and rowids(db) == after


def test_with_no_cut_known_the_catch_ups_first_stamp_bounds_its_history_on_every_look(tmp_path, monkeypatch):
    """No cut known (its gap's window gone when its lines came): its tagged rows' first stamp, catchup_spans' lo, bounds
    the history. A live one-lot with no side at a later copy's mark (that copy its trade's only row: the PC's clock
    behind NinjaTrader's) is no history row: not on the first look, nor on the second, once the earlier tagged rows that
    held the bound down are gone."""
    m = market(tmp_path, monkeypatch)
    orig = originals(60, START - 30_000)
    written(m, orig)
    ids = written(m, [Marked("ES", START + k, x.price, x.size, 1, x.ts, 1) for k, x in enumerate(orig)]
                  + [Tick("ES", START + 100, *ONE, 0), Marked("ES", START + 101, *ONE, 1, START + 100, 1)])
    live, only = ids[-2:]
    repair(m.s.db_path)
    assert live in rowids(m.store.db) and only in rowids(m.store.db) and len(tags(m.store.db)) == 1
    repair(m.s.db_path)
    assert live in rowids(m.store.db) and only in rowids(m.store.db)


def test_a_tagged_row_before_the_looks_days_is_no_history_row(tmp_path, monkeypatch):
    """A look over the last day (fix_catchup --days 1): an earlier catch-up's tagged row (no side) stored before it,
    at a later copy's mark's millisecond and print, is still a catch-up row: no history row, though it is not among the
    look's own tagged rows; the copy, its trade's only row, stays."""
    m = market(tmp_path, monkeypatch)
    t = START - 3_600_000
    earlier, = written(m, [Marked("ES", t, *ONE, 0, t - 5000, 0)])
    copy, = written(m, [Marked("ES", START + 10, *ONE, 1, t, 1)])
    fix_catchup.fix(m.s.db_path, yes=True, days=1, out=lambda s: None, now=START + DAY)
    assert {earlier, copy} <= set(rowids(m.store.db))


def test_an_unmarked_catch_up_keeps_the_rule_before_beside_a_tagged_one(tmp_path, monkeypatch, old_server):
    """One look over two NinjaTrader starts: add-on 22's (unmarked: no tag) and, an hour later, add-on 26's (tagged).
    The first loses exactly the rows the rule before takes (its pairs and bookkeeping as before); the second only its
    tagged copies, every one."""
    m = market(tmp_path, monkeypatch)
    rng = random.Random("two-kinds")
    # start 1: add-on 22, the catch-up last-trade first (unmarked lines)
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    tp1 = [(STORED[0] + 1000 + k * 900 + rng.randint(0, 500), *rng.choice([ONE] + KINDS), 0) for k in range(300)]
    cu1 = tp1[-120:]
    f1 = feed(22)
    first1 = cu1[-1][0] // 1000 * 1000
    for k, (t, px, size, _) in enumerate([cu1[-1]] + cu1[:-1]):
        send(f1, m, START + 2 * k, px, size, 1)
    history(f1, m, [x for x in tp1 if x[0] < first1])
    m.flush_for_read()
    # start 2: an hour on, add-on 26, its catch-up newest first (marked)
    s2 = START + 3_600_000
    m.gapfill.requests(s2 - 1000, live=True, minutes=True, contracts=True)
    f2 = feed(26)
    tp2 = [(START + 60_000 + k * 9_000 + rng.randint(0, 500), *rng.choice([ONE] + KINDS), 0) for k in range(300)]
    cu2 = tp2[-100:]
    first2 = cu2[-1][0] // 1000 * 1000
    for k, (t, px, size, _) in enumerate(cu2[::-1]):
        send(f2, m, s2 + 2 * k, px, size, -1, t if t < first2 else None)
    history(f2, m, [x for x in tp2 if x[0] < first2])
    m.flush_for_read()
    db = m.store.db
    tagged = set(tags(db))
    before = rowids(db)
    snap = tmp_path / "snap.db"
    with sqlite3.connect(snap) as dst:
        db.backup(dst)
    repair(m.s.db_path)
    gone = set(before) - set(rowids(db))
    with monkeypatch.context() as mp:   # the rule before alone, on the same rows
        mp.setattr(fix_catchup, "tagged", lambda *a, **k: {})
        mp.setattr(fix_catchup, "spans", lambda *a, **k: {})
        repair(snap)
    gone_before = set(before) - set(rowids(sqlite3.connect(snap)))
    first_hour = {k for k, r in before.items() if r[0] < s2 - 1000}
    assert gone & first_hour == gone_before & first_hour and gone & first_hour   # start 1: exactly as before
    assert gone - first_hour == tagged and len(tagged) == 99   # start 2: every tagged copy, nothing else


def test_two_tagged_starts_settle_every_copy_once(tmp_path, monkeypatch):
    """Two NinjaTrader starts 40 s apart, both tagged: start 2's catch-up repeats 150 of start 1's trades (their history
    rows came with start 1's gap fill, before start 2's connection) and the 5 trades of its downtime. A history row kept
    for a copy of start 1's stands for one copy of start 2's too (one for one per catch-up): every trade once."""
    m = market(tmp_path, monkeypatch)
    rng = random.Random("two-tagged")
    tp = [(STORED[0] + 1000 + k * 900 + rng.randint(0, 500), *rng.choice([ONE] + KINDS), rng.choice((-1, 1)))
          for k in range(300)]
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    f1 = feed(26)
    cu1 = tp[-200:]
    first1 = cu1[-1][0] // 1000 * 1000
    clock = START
    for t, px, size, side in [cu1[-1]] + cu1[:-1]:
        send(f1, m, clock, px, size, side, t if t < first1 else None)
        clock += 2
    history(f1, m, [x for x in tp if x[0] < first1])
    f1._line(m, f"H|{clock + EARLY_MS}\n".encode())
    m.flush_for_read()
    down = [(clock + 5000 + k * 1000, 7000.25, 2, 1) for k in range(5)]
    hello2 = clock + 40_000
    m.gapfill.requests(hello2 - 1000, live=True, minutes=True, contracts=True)
    f2 = feed(26)
    cu2 = tp[-150:] + down
    first2 = (hello2 - 2000) // 1000 * 1000
    for k, (t, px, size, side) in enumerate(cu2[::-1]):
        send(f2, m, hello2 + 2 * k, px, size, side, t if t < first2 else None)
    history(f2, m, down)
    f2._line(m, f"H|{hello2 + EARLY_MS}\n".encode())
    m.flush_for_read()
    repair(m.s.db_path)
    newest1 = (START, *cu1[-1][1:])   # sent first by start 1: in its firstLive second, never in a history...
    again = (hello2 + 2 * len(down), *cu1[-1][1:])   # ...so start 2's copy of it has none to go against: twice
    want = [STORED] + [x if x in cu1[:-1] else (*x[:3], 0) for x in tp[:-1]] + [newest1, again] + down
    assert sorted(r[:3] for r in stored(m)) == sorted(r[:3] for r in want)
    assert [x[1:4] for x in tags(m.store.db).values()] == [again[:3]] and stale(m.store.db) == 0


# --- deleted rows take their tags with them -----------------------------------------------------------------------------

def tagged_market(tmp_path, monkeypatch, at=START, live=False):
    """A market with a tagged catch-up stored at `at` (newest first, its history), 120 trades: as they came (`live`:
    after the live check, its run's ends left tagged). Over a weekend (the feed leaves out a trade stamped then; one
    stored before it did, as the weekend clean-up finds): written as stored."""
    m = market(tmp_path, monkeypatch, last=(at - 600_000, 7000.0, 2, 1))
    rng = random.Random(f"tm{at}")
    tp = [(at - 400_000 + k * 1500 + rng.randint(0, 900), *rng.choice([ONE] + KINDS), 0) for k in range(200)]
    cu = tp[-120:]
    first = cu[-1][0] // 1000 * 1000
    if sessions.weekend(at):
        m.store.write([Tick("ES", *x) for x in tp] + [Marked("ES", at + 2 * k, px, size, 1, t, 1)
                                                       for k, (t, px, size, _) in enumerate(cu[::-1])], [])
        return m
    with monkeypatch.context() as mp:
        if not live:
            mp.setattr(GapFill, "early", lambda self, *a, **k: None)
        m.gapfill.requests(at - 1000, live=True, minutes=True, contracts=True)
        f = feed(26)
        for k, (t, px, size, _) in enumerate(cu[::-1]):
            send(f, m, at + 2 * k, px, size, 1, t if t < first else None)
        history(f, m, [x for x in tp if x[0] < first])
        f._line(m, f"H|{at + EARLY_MS}\n".encode())
        m.flush_for_read()
    assert len(tags(m.store.db)) == (2 * TRIM if live else 119)
    return m


@pytest.mark.parametrize("tool", ["retention", "fix_roll", "weekend", "wipe", "fix_catchup", "live", "server-before-26"])
def test_whatever_deletes_a_trade_takes_its_tags_and_a_rowid_given_again_is_untagged(tmp_path, monkeypatch, tool):
    """Retention (upkeep), fix_roll, the weekend clean-up, wipe_market_data, fix_catchup, the live check, and a server
    before 26 deleting rows its own way: no tag (catch-up row or kept row) is left for a trade gone, and a freed rowid
    (the newest, tagged both ways here), given again to a new trade (as SQLite does once the newest row is gone), is
    that trade's alone, untagged."""
    now = START + DAY
    at = {"retention": START - 6 * YEAR_MS, "weekend": ms(10, 20) + 3 * DAY}.get(tool, START)   # (Oct 17: a Saturday)
    m = tagged_market(tmp_path, monkeypatch, at, live=tool == "live")
    db, path = m.store.db, m.s.db_path
    if tool == "live":   # the live check's pairs left the history rows they kept for its catch-up
        assert m.gapfill.health()["ES"]["copies"] == 119 - 2 * TRIM and db.execute(
            "SELECT COUNT(*) FROM catchup_kept").fetchone()[0] == 119 - 2 * TRIM and stale(db) == 0
    newest, count = max(rowids(db)), len(rowids(db))
    if tool not in ("fix_catchup", "live"):
        with db:   # the newest stored trade tagged both ways too: its rowid is the one given again
            r = db.execute("SELECT ts, price, size FROM ticks WHERE rowid=?", (newest,)).fetchone()
            db.execute("INSERT OR REPLACE INTO catchup_rows VALUES (?,?,?,?,?,?,?)", (newest, "ES", *r, r[0], 1))
            db.execute("INSERT OR REPLACE INTO catchup_kept VALUES (?,?,?)", (newest, 7, r[0]))
    if tool == "retention":
        asyncio.run(Upkeep(m).prune(now))
    elif tool == "fix_roll":
        fix_roll.fix(path, ["ES"], at - 500_000, at + 600_000, yes=True, out=lambda s: None, now=at + 700_000)
    elif tool == "weekend":
        m.store.write([], [("ES", Bar(at // MIN * MIN, 7000.0, 7000.0, 7000.0, 7000.0, 1, n=1))])
        for _ in store_mod.drop_weekend_prints(path):
            pass
    elif tool == "wipe":
        wipe_market_data.wipe(path, yes=True, out=lambda s: None)
    elif tool in ("fix_catchup", "live"):
        repair(path)
    else:   # the server before 26: its own deletes (keep_once, retention, its fix_catchup), no idea of the tags
        with db:
            db.execute("DELETE FROM ticks WHERE rowid IN (SELECT tick FROM catchup_rows ORDER BY tick DESC LIMIT 40)")
    assert stale(db) == 0
    left = rowids(db)
    assert len(left) < count   # (each deleted some)
    if newest not in left:
        with db:
            db.execute("INSERT INTO ticks (rowid, symbol, ts, price, size, side) VALUES (?, 'ES', ?, 7100.0, 9, 1)",
                       (newest, now))
        assert newest not in tags(db) and not db.execute("SELECT 1 FROM catchup_kept WHERE tick=?", (newest,)).fetchone()
        assert newest not in fix_catchup.tagged(db, "ES", 0)
    else:
        assert tool in ("fix_catchup", "live")   # (the history's newest row: no copy of it)
    assert stale(db) == 0


def test_wipe_empties_trades_and_tags_at_once_and_keeps_the_trigger(tmp_path, monkeypatch):
    """wipe_market_data's DELETE FROM ticks runs with the trigger dropped (made again in the same transaction): with
    it, SQLite deletes a row at a time (3M rows: 0.05 s and no write-ahead log grew to 2.3 s and 126 MB; ~100 s and
    ~5.5 GB at 130M) instead of emptying the table. The tags and spans go with the trades; the trigger is there after."""
    m = tagged_market(tmp_path, monkeypatch)
    m.store.db.close()
    said = []
    real = wipe_market_data.connect

    def traced(path, *a, **k):
        db = real(path, *a, **k)
        db.set_trace_callback(said.append)
        return db
    monkeypatch.setattr(wipe_market_data, "connect", traced)
    wipe_market_data.wipe(m.s.db_path, yes=True, out=lambda s: None)
    at = {x: k for k, x in enumerate(said)}
    assert at["DROP TRIGGER catchup_rows_gone"] < at["DELETE FROM ticks"] < \
        min(k for x, k in at.items() if x.startswith("CREATE TRIGGER")) < at["COMMIT"]
    db = sqlite3.connect(m.s.db_path)
    assert [db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in
            ("ticks", "catchup_rows", "catchup_kept", "catchup_spans")] == [0, 0, 0, 0]
    assert db.execute("SELECT 1 FROM sqlite_master WHERE type='trigger' AND name='catchup_rows_gone'").fetchone()


def test_a_tag_whose_row_holds_another_trade_is_no_tag(tmp_path, monkeypatch, old_server):
    """A tag left by something that went around the trigger (a backup of another time restored by a server before 26,
    a VACUUM's new rowids): its row now holds another trade, an untagged one. fix_catchup takes it for none (a tag
    counts only while its row has the symbol, time, price and size it was stored with): that trade stays."""
    m = tagged_market(tmp_path, monkeypatch)
    db = m.store.db
    hist = [(k, r) for k, r in rowids(db).items() if k not in tags(db) and r[3] == 0 and r[0] < START]
    k, r = hist[-1]   # a history row: a stale tag would make it look like a copy of a row at its own time
    with db:
        db.execute("INSERT INTO catchup_rows VALUES (?,?,?,?,?,?,?)", (k, "ES", r[0] + 7, r[1], r[2], r[0], 1))
    assert k not in fix_catchup.tagged(db, "ES", LOOK)
    repair(m.s.db_path)
    assert k in rowids(db)


# --- a rollback to the server before, and back --------------------------------------------------------------------------

def test_a_rollback_to_the_server_before_and_back(tmp_path, monkeypatch, old_server):
    """Server 26 stores a tagged catch-up. Rolled back, the server before (its SCHEMA, its INSERT with no column list,
    its deletes) writes ticks as ever, its new rows untagged, the tags of the rows it deletes gone with them (the
    trigger stays in the database). Back on 26: opened as it is (nothing to migrate), fix_catchup takes the tagged copies
    still stored, nothing the server before stored."""
    m = tagged_market(tmp_path, monkeypatch)
    path = m.s.db_path
    m.store.db.close()
    db = sqlite3.connect(path)   # the server before: its Store, on this database
    db.executescript(MAIN_SCHEMA)
    assert [r[1] for r in db.execute("PRAGMA table_info(ticks)")] == ["symbol", "ts", "price", "size", "side"]
    with db:
        db.executemany("INSERT INTO ticks VALUES (?,?,?,?,?)",
                       [("ES", START + 600_000 + k * 50, 7000.0, 1, 1) for k in range(60)])   # (its live trades)
        db.execute("DELETE FROM ticks WHERE rowid IN (SELECT tick FROM catchup_rows ORDER BY tick LIMIT 10)")
    mains = {r[0] for r in db.execute("SELECT rowid FROM ticks WHERE ts>=?", (START + 600_000,))}
    assert not mains & set(tags(db)) and stale(db) == 0 and len(tags(db)) > 90
    db.close()
    st = Store(path)   # server 26 again: the same tables, the trigger, nothing rewritten (ticks: no column, no index)
    assert {r[0] for r in st.db.execute("SELECT name FROM sqlite_master WHERE type IN ('table', 'trigger')")} >= \
        {"ticks", "catchup_rows", "catchup_kept", "catchup_rows_gone"}
    assert [r[1] for r in st.db.execute("PRAGMA table_info(ticks)")] == ["symbol", "ts", "price", "size", "side"]
    assert [r[1] for r in st.db.execute("PRAGMA index_list(ticks)")] == ["ix_ticks_sym_ts"]
    before = rowids(st.db)
    tagged = set(tags(st.db))
    st.close()
    repair(path)
    db = sqlite3.connect(path)
    after = rowids(db)
    assert set(before) - set(after) == tagged and mains <= set(after) and stale(db) == 0


def test_a_backup_never_carries_the_tags_and_one_from_the_server_before_restored_leaves_none_in_force(tmp_path,
                                                                                                         monkeypatch,
                                                                                                         old_server):
    """Server 26's backups leave the catch-up tables out (market data) and its restore leaves them as they are. The
    server before backs them up as any table and restores them: after its fix_catchup deleted the tagged copies and
    their rowids went to new trades, its restore brings back tags whose rows hold other trades now: none counts, and
    fix_catchup takes none of those trades."""
    m = tagged_market(tmp_path, monkeypatch)
    path = m.s.db_path
    folder = tmp_path / "backups"
    mine = backup.make(path, folder)
    bk = sqlite3.connect(mine)
    assert not {r[0] for r in bk.execute("SELECT name FROM sqlite_master WHERE type='table'")} & {
        "catchup_rows", "catchup_kept", "catchup_spans"}
    bk.close()
    before26 = backup.MARKET - {"catchup_rows", "catchup_kept", "catchup_spans"}
    with monkeypatch.context() as mp:   # the server before's backup: the tags in it
        mp.setattr(backup, "MARKET", before26)
        theirs = backup.make(path, folder, "-x")
    db = m.store.db
    newest = sorted(tags(db))[-40:]
    with db:   # the newest 40 copies and what was stored after them deleted (its fix_catchup, a fix_roll); new
        db.execute("DELETE FROM ticks WHERE rowid>=?", (newest[0],))   # trades get their rowids
    m.store.write([Tick("ES", START + 900_000 + k, 7000.0, 1, 1) for k in range(300)], [])
    reused = set(newest) & set(rowids(db))
    assert reused and stale(db) == 0
    with monkeypatch.context() as mp:
        mp.setattr(backup, "MARKET", before26)
        m.store.db.close()
        backup.restore(path, theirs)
    db = sqlite3.connect(path)
    assert reused <= set(tags(db)) and stale(db) >= len(reused)   # back, pointing at the new trades
    new_rows = {k: r for k, r in rowids(db).items() if k in reused}
    db.close()
    repair(path)
    db = sqlite3.connect(path)
    assert all(k in rowids(db) for k in new_rows)   # none taken for a copy
    backup.restore(path, mine)   # server 26's restore: the tables as they were here
    db = sqlite3.connect(path)
    assert reused <= set(tags(db))


def test_a_database_no_server_26_opened_is_looked_at_by_the_rule_before(tmp_path, monkeypatch, old_server):
    """update.cmd's look runs before the new server ever opened the database: no catch-up tables, nothing tagged; the
    rule before, as it was (and a dry run creates nothing)."""
    path = tmp_path / "chart.db"
    db = sqlite3.connect(path)
    db.executescript(MAIN_SCHEMA)
    db.execute("INSERT INTO ticks VALUES ('ES',?,7000.0,1,1)", (START,))
    db.commit()
    db.close()
    assert fix_catchup.fix(path, yes=False, days=2, out=lambda s: None, now=START + DAY) is None
    db = sqlite3.connect(path)
    assert not store_mod.has_catchup(db) and fix_catchup.find(db, "ES", LOOK) == []
