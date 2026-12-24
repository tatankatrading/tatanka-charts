"""Server 25: NinjaTrader's catch-ups, marked by add-on 25 (or 23 and 24 when connected first), kept once as they come,
also the two the live check missed before; unmarked ones stay twice, as on main; and fix_catchup on what a server
before 25 stored (old_server: its live check bypassed). Dec 11 2026, the server restarted by an update while
NinjaTrader ran on: fix_catchup found ZN 823 trades stored twice, RTY 54 (and MNQ 63 at the update the day before), with
ZN's and RTY's gap fill bringing 2 history trades each. Their catch-up came while the server was away, so add-on 24
queued it and sent it before the server's V line, without its 7th field (test_addon_marks: add-on 25 waits for the
line); and it repeated trades the server had stored already, before the gap, which the live check never compared.

Now a live-edge gap's marked trades of its first EARLY_MS (its burst) are compared (gapfill.later_copies) with the rows
before them: those stored before the gap, of any side, from BEFORE_MS before it, and its history; also when the
history's Z came first. Only a later copy inside a run of COPY_RUN or more alike one for one with COPY_KINDS different
prints, its copy's time agreeing with its mark, goes, never the run's outermost TRIM at either end; the earlier copy
stays (given the live trade's side if it had none). An unmarked trade is never taken out: in a busy market nothing tells
it from a real one (test_catchup_busy)."""
import random

import pytest

from chartsrv import fix_catchup
from chartsrv.gapfill import BEFORE_MS, COPY_KINDS, EARLY_MS, TRIM, GapFill
from chartsrv.models import Bar, Tick

from test_gapfill_copies import MIN, START, STORED, bars_of, check_bars, feed, market, ms, run, stored

DAY = 86_400_000
SIZES = {"RTY-like": 54, "MNQ-like": 63, "ZN-like": 823, "ES-like": 3000}


@pytest.fixture
def old_server(monkeypatch):
    """A server before 25 with a catch-up it could not compare (unmarked, or repeating trades stored before the gap):
    stored twice as it came. The live check bypassed."""
    monkeypatch.setattr(GapFill, "early", lambda self, *a, **k: None)


def busy(rng, t0, t1, n):
    """An ES-like tape: n trades in (t0, t1), each its own ms, a random walk, sizes 1..10."""
    px, out = 7000.0, []
    for t in sorted(rng.sample(range(t0 + 1, t1), n)):
        px = max(6900.0, px + rng.choice((-0.5, -0.25, 0, 0.25, 0.5)))
        out.append((t, px, rng.choice((1, 1, 1, 2, 2, 3, 4, 5, 8, 10)), rng.choice((-1, 1))))
    return out


def thin(rng, t0, t1, n, prices=2, sizes=(1, 1, 1, 1, 2, 2, 3, 5, 10, 25, 50, 100)):
    """A ZN-like tape: one or two prices, large sizes again and again."""
    out = []
    for t in sorted(rng.sample(range(t0 + 1, t1), n)):
        out.append((t, 7000.0 + rng.randrange(prices) * 0.25, rng.choice(sizes), rng.choice((-1, 1))))
    return out


def tape_for(name, rng, t0, t1, n):
    return (thin if name.startswith("ZN") else busy)(rng, t0, t1, n)


def stored_bars_are(m, expect):
    """The stored 1-minute bars: those of these trades (fix_catchup runs with the server stopped: no live feed's own)."""
    rows = {r[0]: tuple(r[1:]) for r in m.store.db.execute("SELECT t,o,h,l,c,v,bv,sv,n FROM bars_1m WHERE symbol='ES'")}
    assert rows == bars_of(expect)


def found(m):
    return sum(len(e["pairs"]) for e in fix_catchup.find(m.store.db, "ES", STORED[0] - MIN))


def repair(m):
    lines = []
    fix_catchup.fix(m.s.db_path, yes=True, days=2, out=lines.append, now=START + DAY)
    return lines


# --- NinjaTrader started mid-session: the catch-up's copies in the gap's history ---------------------------------------

@pytest.mark.parametrize("name", list(SIZES))
@pytest.mark.parametrize("marks", [True, False], ids=["marked", "unmarked"])
def test_a_marked_catch_up_is_kept_once_an_unmarked_one_stays_twice(tmp_path, monkeypatch, name, marks):
    """Marked (the add-on connected before NinjaTrader's catch-up, or add-on 25): each kept once, at the history's time
    with the live side, but each run's outermost TRIM at either end. Unmarked (add-on 24 sent a catch-up it queued
    before the server's V line without its 7th field; add-on 22): stored twice, as on main."""
    m = market(tmp_path, monkeypatch)
    n = SIZES[name]
    trades = tape_for(name, random.Random(f"{name}{marks}"), STORED[0] + 1000, START - 1000, n + 150)
    expect, both = run(m, feed(25 if marks else 22), trades, trades[-n:], "last", marks=marks)
    if marks:
        assert len(both) >= n - 5 - 2 * TRIM and m.gapfill.health()["ES"]["copies"] == len(both)
        assert stored(m) == sorted(expect)
        check_bars(m, expect)
    else:
        assert m.gapfill.health()["ES"].get("copies", 0) == 0 and len(stored(m)) == len(expect) + len(both)


@pytest.mark.parametrize("name", list(SIZES))
@pytest.mark.parametrize("marks", [True, False], ids=["marked", "unmarked"])
def test_fix_catchup_finds_them_where_the_live_check_did_not_run(tmp_path, monkeypatch, old_server, name, marks):
    """Unmarked: the rule before, a run's ends left twice. Marked (server 26 stores each as a catch-up row): every
    copy by its tag, the run's ends too."""
    m = market(tmp_path, monkeypatch)
    n = SIZES[name]
    trades = tape_for(name, random.Random(f"{name}{marks}"), STORED[0] + 1000, START - 1000, n + 150)
    expect, both = run(m, feed(24 if marks else 22), trades, trades[-n:], "last", marks=marks, trim=0 if marks else None)
    assert len(stored(m)) == len(expect) + len(both) and found(m) == len(both)
    repair(m)
    assert stored(m) == sorted(expect)


def z_first(m, f, trades, n):
    """The history's Z before the catch-up: the add-on's History found no live trade yet (firstLive) and asked up to
    its own now; the history holds the whole catch-up, its newest trade too. Then the catch-up (newest first), and the
    add-on's heartbeat once its 30 s are over. What should be stored, and the trades sent both ways, if all were paired."""
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    hist = [x for x in trades if STORED[0] < x[0] < START]
    for t, px, size, _ in hist:
        f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    f._line(m, f"Z|ES|ticks|{len(hist)}|ok\n".encode())
    sent = trades[-n:][::-1]
    first_live = sent[0][0] // 1000 * 1000
    for k, (t, px, size, side) in enumerate(sent):
        f._line(m, f"T|ES|{START + k * 2}|{px}|{size}|{side}{f'|{t}' if t < first_live else ''}\n".encode())
    f._line(m, f"H|{START + EARLY_MS}\n".encode())
    m.flush_for_read()
    side = {x[:3]: x[3] for x in sent}
    return [STORED] + [(t, px, size, side.get((t, px, size), 0)) for t, px, size, _ in hist], sent


def left_twice(expect, sent, keys):
    """`expect` with these trades (keys) stored twice: their history's row with no side, their live one as stamped."""
    stamp = {x[:3]: START + k * 2 for k, x in enumerate(sent)}
    return [x if x[:3] not in keys else (*x[:3], 0) for x in expect] + [(stamp[x[:3]], *x[1:]) for x in sent if x[:3] in keys]


@pytest.mark.parametrize("name", list(SIZES))
def test_a_catch_up_after_the_historys_z_is_kept_once(tmp_path, monkeypatch, name):
    m = market(tmp_path, monkeypatch)
    n = SIZES[name]
    trades = tape_for(name, random.Random(f"z{name}"), STORED[0] + 1000, START - 1000, n + 150)
    expect, sent = z_first(m, feed(25), trades, n)
    # unmarked (its first trade, and those of its second): never one; and the marked run's outermost TRIM at each end
    first_live = sent[0][0] // 1000 * 1000
    marked = [x for x in sent if x[0] < first_live]
    keys = {x[:3] for x in sent if x[0] >= first_live} | {x[:3] for x in marked[:TRIM] + marked[-TRIM:]}
    expect = left_twice(expect, sent, keys)
    assert stored(m) == sorted(expect) and m.gapfill.health()["ES"]["copies"] == n - len(keys)
    rows = {r[0]: tuple(r[1:]) for r in m.store.db.execute("SELECT t,o,h,l,c,v,bv,sv,n FROM bars_1m WHERE symbol='ES'")}
    assert {k: rows.get(k) for k in bars_of(expect)} == bars_of(expect)


@pytest.mark.parametrize("name", ["RTY-like", "ES-like"])
def test_fix_catchup_finds_a_catch_up_after_the_z_but_its_first_trade(tmp_path, monkeypatch, old_server, name):
    """(fix_catchup never takes out the first live trade, nor any unmarked one. Its marked ones are catch-up rows:
    each copy goes by its tag, a run's ends too; the history was written before them, after the hello.)"""
    m = market(tmp_path, monkeypatch)
    n = SIZES[name]
    trades = tape_for(name, random.Random(f"z{name}"), STORED[0] + 1000, START - 1000, n + 150)
    expect, sent = z_first(m, feed(24), trades, n)
    first_live = sent[0][0] // 1000 * 1000
    keys = {x[:3] for x in sent if x[0] >= first_live}   # unmarked: its first, and the others of its second
    assert len(stored(m)) == len(expect) + n and found(m) == n - len(keys)
    repair(m)
    expect = left_twice(expect, sent, keys)
    assert stored(m) == sorted(expect)
    stored_bars_are(m, expect)


@pytest.mark.parametrize("name", ["RTY-like", "ES-like"])
def test_a_catch_up_31_s_after_the_first_live_trade_is_left_by_the_live_check_and_settled_by_its_tags(tmp_path,
                                                                                                    monkeypatch, name):
    """The live check stops EARLY_MS after the first live trade: a catch-up sent later is left twice, as before, and
    the rule without marks never looks there. Its trades are catch-up rows (server 26): fix_catchup takes each copy
    out by its tag, the history's row at its mark's millisecond kept with the live side."""
    m = market(tmp_path, monkeypatch)
    f = feed(24)
    n = SIZES[name]
    trades = tape_for(name, random.Random(f"late{name}"), STORED[0] + 1000, START - 2000, n + 150)
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    f._line(m, f"T|ES|{START - 1000}|7100.0|1|1\n".encode())   # a live trade first: the cutoff, firstLive
    first_live = START // 1000 * 1000
    for k, (t, px, size, side) in enumerate(trades[-n:]):
        f._line(m, f"T|ES|{START + 30_000 + k * 2}|{px}|{size}|{side}|{t}\n".encode())
    hist = [x for x in trades if STORED[0] < x[0] < first_live]
    for t, px, size, _ in hist:
        f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    f._line(m, f"Z|ES|ticks|{len(hist)}|ok\n".encode())
    m.flush_for_read()
    assert len(stored(m)) == 1 + 1 + len(hist) + n and m.gapfill.health()["ES"]["copies"] == 0 and found(m) == n
    repair(m)
    side = {x[:3]: x[3] for x in trades[-n:]}
    expect = [STORED, (START - 1000, 7100.0, 1, 1)] + [(t, px, size, side.get((t, px, size), 0)) for t, px, size, _ in hist]
    assert stored(m) == sorted(expect)
    stored_bars_are(m, expect)


# --- the server restarted while NinjaTrader ran on: a catch-up of trades stored before the gap -----------------------

def restart(m, f, trades, n, sided, marks=True, store_bars=True):
    """The old server stored the tape live (sided, or unsided) up to its last trade; 2 more were lost in the closing
    connection; NinjaTrader then raised its catch-up (its newest trade first, a new one, then its last n oldest
    first: the 2 lost ones and n - 2 stored already), which the add-on queued and sent once the new server's hello was
    in: marked (add-on 25), or not (add-on 24 sent it before the V line). The new gap's history: the 2 lost ones. What
    should be stored, and the catch-up as sent. Marked: each kept once (where first stored, given the live side if it
    had none) but the run's outermost TRIM at each end (the 2 lost ones among them); unmarked: all of it twice."""
    old, lost = trades[:-2], trades[-2:]
    m.store.write([Tick("ES", t, px, size, side if sided else 0) for t, px, size, side in old],
                  [("ES", Bar(k, *v)) for k, v in bars_of([(t, px, size, side if sided else 0) for t, px, size, side in old]).items()]
                  if store_bars else [])
    newest = (lost[-1][0] // 1000 + 1) * 1000 + 300
    m.gapfill.requests(newest + 20_000, live=True, minutes=True, contracts=True)   # the new server's hello
    cu = trades[-n:]
    first_live = newest // 1000 * 1000
    raised = newest + 400
    sent = [(newest, 7123.0, 7, 1)] + cu
    for k, (t, px, size, side) in enumerate(sent):
        mark = marks and t < first_live
        f._line(m, f"T|ES|{raised + k * 2}|{px}|{size}|{side}{f'|{t}' if mark else ''}\n".encode())
    for t, px, size, _ in lost:
        f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    f._line(m, f"Z|ES|ticks|{len(lost)}|ok\n".encode())
    m.flush_for_read()
    return restart_expect(trades, n, sided, sent, raised, marks), sent


def restart_expect(trades, n, sided, sent, raised, marks):
    """What a restart's case should leave: marked, the catch-up kept once (where first stored, given the live side if
    it had none) but its run's outermost TRIM at each end, twice (the 2 lost ones among them); unmarked, all twice."""
    old, lost, cu = trades[:-2], trades[-2:], trades[-n:]
    stamp = {x[:3]: raised + 2 * k for k, x in enumerate(sent)}
    caught = {x[:3] for x in cu}
    twice = caught if not marks else {x[:3] for x in cu[:TRIM] + cu[-TRIM:]}
    expect = [STORED] + [(t, px, size, side if sided or ((t, px, size) in caught and (t, px, size) not in twice) else 0)
                         for t, px, size, side in old]
    expect += [(t, px, size, 0 if (t, px, size) in twice else side) for t, px, size, side in lost]
    return expect + [(raised, 7123.0, 7, 1)] + [(stamp[x[:3]], *x[1:]) for x in cu if x[:3] in twice]


def kept(n, marks=True):
    """How many of a restart's catch-up of n are kept once: marked, all but the run's outermost TRIM at each end."""
    return n - 2 * TRIM if marks else 0


RESTART = (ms(10, 10), ms(10, 14))   # the old server's trades: 4 minutes, within BEFORE_MS of where they end


@pytest.mark.parametrize("name", list(SIZES))
@pytest.mark.parametrize("sided", [True, False], ids=["earlier-sided", "earlier-unsided"])
@pytest.mark.parametrize("marks", [True, False], ids=["marked", "unmarked"])
def test_a_marked_catch_up_of_trades_stored_before_the_restart_is_kept_once(tmp_path, monkeypatch, name, sided, marks):
    assert RESTART[1] - RESTART[0] < BEFORE_MS
    m = market(tmp_path, monkeypatch)
    n = SIZES[name]
    trades = tape_for(name, random.Random(f"r{name}{sided}"), *RESTART, n + 150)
    expect, sent = restart(m, feed(25 if marks else 24), trades, n, sided, marks)
    assert m.gapfill.health()["ES"].get("copies", 0) == kept(n, marks) and stored(m) == sorted(expect)
    check_bars(m, expect)


@pytest.mark.parametrize("name", list(SIZES))
@pytest.mark.parametrize("sided", [True, False], ids=["earlier-sided", "earlier-unsided"])
def test_fix_catchup_finds_a_restarts_catch_up_only_where_the_earlier_rows_are_unsided(tmp_path, monkeypatch,
                                                                                        old_server, name, sided):
    """As on main: fix_catchup compares with the unsided rows before a burst (a history's); a catch-up of trades the
    server stored live is found only where those rows came with no side (Dec 11's ZN and RTY), each kept once but its
    run's ends; sided, it stays twice."""
    m = market(tmp_path, monkeypatch)
    n = SIZES[name]
    trades = tape_for(name, random.Random(f"r{name}{sided}"), *RESTART, n + 150)
    expect, sent = restart(m, feed(24), trades, n, sided, marks=False)
    before = stored(m)
    assert found(m) == (0 if sided else kept(n))
    repair(m)
    if sided:
        assert stored(m) == before
    else:
        expect = restart_expect(trades, n, sided, sent, sent[0][0] + 400, marks=True)
        assert stored(m) == sorted(expect)
        stored_bars_are(m, expect)


# --- never: a trade stored once ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", ["ZN-like", "ES-like"])
def test_a_quiet_markets_catch_up_under_copy_kinds_is_never_taken_out_live(tmp_path, monkeypatch, name):
    """Four prints only (one price, sizes 1, 2, 5, 10): no window of COPY_RUN has COPY_KINDS, so no run tells them
    apart; a real catch-up of them is left twice by the live check, after a start or a restart. After a start its
    marked trades are catch-up rows (server 26): fix_catchup takes each copy out by its tag, nothing else."""
    m = market(tmp_path, monkeypatch)
    trades = thin(random.Random(f"4{name}"), STORED[0] + 1000, START - 1000, 400, prices=1, sizes=(1, 1, 1, 2, 5, 10))
    assert len({x[1:3] for x in trades}) == COPY_KINDS - 1
    expect, both = run(m, feed(24), trades, trades[-300:], "last", trim=0)   # (each once: as fix_catchup leaves it)
    assert len(both) == 299 and len(stored(m)) == len(expect) + len(both)
    assert m.gapfill.health()["ES"]["copies"] == 0 and found(m) == 299
    repair(m)
    assert stored(m) == sorted(expect)
    stored_bars_are(m, expect)
    (tmp_path / "r").mkdir()
    m2 = market(tmp_path / "r", monkeypatch)
    quiet = thin(random.Random(f"4r{name}"), *RESTART, 400, prices=1, sizes=(1, 1, 1, 2, 5, 10))
    expect, sent = restart(m2, feed(24), quiet, 300, sided=True)
    assert len(stored(m2)) == 1 + len(quiet) + len(sent) and m2.gapfill.health()["ES"]["copies"] == 0   # every one


def test_a_real_trade_at_the_same_price_and_size_outside_a_matching_run_stays(tmp_path, monkeypatch):
    """After a restart, live trades with the same prints as those stored before (the same price and size), marked with
    those trades' own times, but not a run of them one for one: a shuffle of them, 49 in a row (under COPY_RUN), 98
    with one print changed in the middle (49 and 48): none is taken out, by the live check or fix_catchup."""
    rng = random.Random("same-prints")
    for k, burst in enumerate(("shuffled", "49", "98-broken")):
        (tmp_path / burst).mkdir()
        m = market(tmp_path / burst, monkeypatch)
        f = feed(25)
        old = busy(rng, *RESTART, 400)
        m.store.write([Tick("ES", *x) for x in old], [("ES", Bar(t, *v)) for t, v in bars_of(old).items()])
        prints = [(*x[1:], x[0]) for x in old[-150:]]   # (price, size, side, its own time)
        if burst == "shuffled":
            rng.shuffle(prints)
        elif burst == "49":
            prints = prints[:49] + [(7300.0 + j % 7 * 0.25, 1 + j % 4, 1, None) for j in range(91)]   # (then new ones)
        else:
            prints = prints[:98]
            prints[49] = (7300.0, 9, 1, prints[49][3])
        hello = old[-1][0] + 20_000
        m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
        f._line(m, f"T|ES|{old[-1][0] + 999}|7123.0|7|1\n".encode())   # the first live trade
        for j, (px, size, side, at) in enumerate(prints):
            f._line(m, f"T|ES|{old[-1][0] + 1000 + j * 3}|{px}|{size}|{side}{'' if at is None else f'|{at}'}\n".encode())
        f._line(m, b"Z|ES|ticks|0|ok\n")
        f._line(m, f"H|{old[-1][0] + 1000 + EARLY_MS}\n".encode())
        m.flush_for_read()
        assert len(stored(m)) == 1 + len(old) + 1 + len(prints), burst
        assert m.gapfill.health()["ES"]["copies"] == 0 and found(m) == 0, burst


def test_the_earlier_copy_stays_and_only_the_later_goes(tmp_path, monkeypatch):
    """The rows stored before keep their rowid (and side, a sided one); only rows stored after the gap opened go."""
    m = market(tmp_path, monkeypatch)
    trades = busy(random.Random("which"), *RESTART, 300)
    before = {r[0]: tuple(r[1:]) for r in m.store.db.execute("SELECT rowid, ts, price, size, side FROM ticks")}
    rowid0 = max(before)
    expect, sent = restart(m, feed(24), trades, 200, sided=True)
    rows = {r[0]: tuple(r[1:]) for r in m.store.db.execute("SELECT rowid, ts, price, size, side FROM ticks")}
    old_rows = {i: r for i, r in rows.items() if i <= rowid0 + len(trades) - 2}
    assert len(old_rows) == len(before) + len(trades) - 2   # every row stored before the restart: still there
    assert all(i > rowid0 + len(trades) - 2 for i in set(rows) - set(old_rows))
    assert m.gapfill.health()["ES"]["copies"] == kept(200) and stored(m) == sorted(expect)


# --- every reader of the stored trades: as for a gap fill ------------------------------------------------------------

def test_after_a_live_removal_bars_footprints_and_studies_follow_the_trades_kept(tmp_path, monkeypatch):
    """The chart's 1-minute bars (stored and the live feed's own) and the footprint of every minute either copy was in
    are those of the trades kept, and the symbol's history is reloaded as after any gap fill (Market.history_changed:
    charts, the AMT hub, volume profiles, every study built from the trades)."""
    from chartsrv import footprint as fp
    from chartsrv.store import Store, iter_ticks_back, iter_ticks_range

    from test_review_fixes import build_market
    m, _ = build_market(tmp_path, monkeypatch, feed="ninjatrader")
    t, px, size, side = STORED
    m.store.write([Tick("ES", t, px, size, side)], [("ES", Bar(t=t // MIN * MIN, o=px, h=px, l=px, c=px, v=size, bv=size, n=1))])
    heard = []
    real = m.history_changed
    monkeypatch.setattr(m, "history_changed", lambda sym, charts=True: (heard.append(("market", sym)), real(sym, charts)))
    amt_real = m.amt.reload
    monkeypatch.setattr(m.amt, "reload", lambda sym: (heard.append(("amt", sym)), amt_real(sym)))
    trades = busy(random.Random("downstream"), *RESTART, 600)
    expect, sent = restart(m, feed(24), trades, 400, sided=False)
    assert stored(m) == sorted(expect) and m.gapfill.health()["ES"]["copies"] == kept(400)
    check_bars(m, expect)
    want = Store(tmp_path / "want.db")   # a database holding only the trades kept
    want.write([Tick("ES", *x) for x in sorted(expect)], [])

    def footprint(path, cutoff, k):
        back = iter_ticks_back(path, "ES", k, cutoff)
        seed = fp.tick_rule_start(back)
        back.close()
        return fp.compute(iter_ticks_range(path, "ES", k if seed is None else seed, k + MIN, cutoff), [k], k + MIN, 0.25)
    minutes = sorted({x[0] // MIN * MIN for x in expect if x[0] >= RESTART[0]})
    assert len(minutes) >= 5
    for k in minutes:
        assert footprint(m.store.path, m.store.max_tick_rowid(), k) == footprint(want.path, want.max_tick_rowid(), k), k
    assert ("market", "ES") in heard and ("amt", "ES") in heard


# --- no evidence of a catch-up: never compared -----------------------------------------------------------------------

@pytest.mark.parametrize("version", [22, 23, 24])
def test_unmarked_trades_with_no_catch_up_evidence_are_never_removed(tmp_path, monkeypatch, version):
    """Unmarked (add-on 22 to 24), repeating 150 trades stored before the reconnect print for print, at the market's
    pace or as fast as a catch-up's lines, after a gap that brought a history trade or none: an unmarked trade is never
    taken out live (nothing tells it from a real one), as on main."""
    for how in ("market-pace", "no-history"):
        (tmp_path / how).mkdir()
        m = market(tmp_path / how, monkeypatch)
        f = feed(version)
        old = busy(random.Random(f"{how}{version}"), *RESTART, 300)
        m.store.write([Tick("ES", *x) for x in old], [("ES", Bar(k, *v)) for k, v in bars_of(old).items()])
        hello = old[-1][0] + 20_000
        m.gapfill.requests(hello, live=True, minutes=True, contracts=True)
        step = 400 if how == "market-pace" else 2
        for k, (t, px, size, side) in enumerate(old[-150:]):
            f._line(m, f"T|ES|{hello + 100 + k * step}|{px}|{size}|{side}\n".encode())
        if how == "market-pace":   # a history that brought trades: still no stretch raised at once
            f._line(m, f"X|ES|{old[-1][0] + 5}|7123.0|1\n".encode())
        f._line(m, f"Z|ES|ticks|{1 if how == 'market-pace' else 0}|ok\n".encode())
        f._line(m, f"H|{hello + 100 + 150 * step + EARLY_MS}\n".encode())
        m.flush_for_read()
        assert len(stored(m)) == 1 + len(old) + 150 + (how == "market-pace") and m.gapfill.health()["ES"]["copies"] == 0


def test_a_rowid_used_again_after_the_newest_row_went(tmp_path, monkeypatch):
    """The ticks table has no INTEGER PRIMARY KEY: the newest row deleted (a start's clean-up), the next one stored takes
    its rowid again, at or under the burst's rowid0. A burst row is still never an earlier copy (taken out by identity,
    not by rowid), one at or under rowid0 is not taken out either, and a row stored before stays: the trade whose stored
    copy went keeps its live one; the rest of the catch-up is kept once."""
    m = market(tmp_path, monkeypatch)
    f = feed(25)
    trades = busy(random.Random("rowid"), *RESTART, 300)
    old, lost = trades[:-2], trades[-2:]
    m.store.write([Tick("ES", *x) for x in old], [("ES", Bar(k, *v)) for k, v in bars_of(old).items()])
    newest = (lost[-1][0] // 1000 + 1) * 1000 + 300
    m.gapfill.requests(newest + 20_000, live=True, minutes=True, contracts=True)
    rowid0 = m.gapfill.bursts["ES"].rowid0
    with m.store.db:   # the newest stored row goes: old[-1]
        m.store.db.execute("DELETE FROM ticks WHERE rowid=?", (rowid0,))
    raised = newest + 400
    sent = [(newest, 7123.0, 7, 1)] + trades[-200:]
    for k, (t, px, size, side) in enumerate(sent):
        f._line(m, f"T|ES|{raised + k * 2}|{px}|{size}|{side}{f'|{t}' if k else ''}\n".encode())
    m.flush_for_read()
    assert m.store.db.execute("SELECT MIN(rowid) FROM ticks WHERE ts>=?", (raised,)).fetchone()[0] == rowid0   # used again
    for t, px, size, _ in lost:
        f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    f._line(m, f"Z|ES|ticks|{len(lost)}|ok\n".encode())
    m.flush_for_read()
    rows = stored(m)
    assert all(x in rows for x in old[:-1])   # every row stored before (but the one deleted) is there
    gone = old[-1]
    assert [r for r in rows if r[1:3] == gone[1:3] and r[0] == raised + 2 * sent.index(gone)]   # its live copy stays
    assert (raised, 7123.0, 7, 1) in rows   # the new trade sent first
    n = m.gapfill.health()["ES"]["copies"]
    assert n >= 190 - 2 * TRIM and len(rows) == 1 + (len(old) - 1) + len(lost) + len(sent) - n   # each one a copy


def test_copies_taken_out_after_the_z_reload_at_once_with_holes_still_to_ask(tmp_path, monkeypatch):
    """The burst's trades after the gap's Z, compared once its 30 s are over: every reader of the market's trades loads
    them again at once (Market.history_changed), not once its holes are asked (charts, footprints, profiles, the AMT
    would keep the removed copies meanwhile)."""
    m = market(tmp_path, monkeypatch)
    f = feed(25)
    trades = busy(random.Random("reload"), STORED[0] + 1000, START - 1000, 300)
    m.gapfill.requests(START - 1000, live=True, minutes=True, contracts=True)
    sent = trades[-150:][::-1]
    first_live = sent[0][0] // 1000 * 1000
    hist = [x for x in trades if STORED[0] < x[0] < first_live]
    for t, px, size, _ in hist:
        f._line(m, f"X|ES|{t}|{px}|{size}\n".encode())
    f._line(m, f"Z|ES|ticks|{len(hist)}|ok\n".encode())   # the Z first: no live trade yet
    m.gapfill.queue["ES"] = [(STORED[0] - 20 * MIN, STORED[0] - 10 * MIN)]   # a hole still to ask
    reloads = len(m.reloads)
    for k, (t, px, size, side) in enumerate(sent):
        f._line(m, f"T|ES|{START + k * 2}|{px}|{size}|{side}{f'|{t}' if t < first_live else ''}\n".encode())
    f._line(m, f"H|{START + EARLY_MS}\n".encode())
    assert m.gapfill.queue["ES"] and len(m.reloads) == reloads + 1 and m.reloads[-1] == "ES"
    assert len(stored(m)) < 1 + len(hist) + len(sent)   # (copies taken out)
