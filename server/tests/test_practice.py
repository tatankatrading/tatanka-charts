"""The practice fill rules (chartsrv/practice.py) on examples worked by hand, to the cent, through the journal's own
trades() and stats(), and on random runs: how the replay is stepped changes no fill, minutes without trades never flatter
beyond the few cases a minute can't tell, and nothing before an order's clock is used."""
import random
from datetime import date, datetime

import pytest

from chartsrv import amt_daily, journal, sessions
from chartsrv.practice import MIN, Engine, add_span, avg, breakeven, new_book, order, seen_at, starts
from chartsrv.sessions import CT

CFG = {"slip": 1, "stop_slip": 1, "touch": False}
TOUCH = {**CFG, "touch": True}


def ms(day, h, mi=0, s=0, f=0, mo=12, y=2026):
    return int(datetime(y, mo, day, h, mi, s, tzinfo=CT).timestamp() * 1000) + f


A = ms(10, 10, 35)   # Dec 10 2026, 10:35 CT: the clock of the examples


def K(p, tick=0.25):
    return round(p / tick)


def bar(m, o, h, lo, c):
    return m, K(o), K(h), K(lo), K(c)


def T(*x, tick=0.25):
    """(seconds after 10:35, price) or (seconds, price, ms) -> the stored trades."""
    return [(A + int(t[0] * 1000) + (t[2] if len(t) > 2 else 0), K(t[1], tick)) for t in x]


def bars_of(tr):
    out = {}
    for t, k in tr:
        b = out.setdefault(t // MIN * MIN, [t // MIN * MIN, k, k, k, k])
        b[2], b[3], b[4] = max(b[2], k), min(b[3], k), k
    return [tuple(v) for _, v in sorted(out.items())]


def reader(tr):
    return lambda a, z: [x for x in tr if a <= x[0] < z]


def book(last=6912.0, at=A, tick=0.25):
    b = new_book()
    b.update(last=K(last, tick), last_ts=at - 1, sess=sessions.session_start(at - 1))
    return b


def held(qty=1, entry=6912.25, stop=6908.25, target=6920.25, last=6912.0):
    """A position already on, and its entry fill."""
    b = book(last)
    b.update(qty=qty, cost=float(K(entry) * abs(qty)), trade=1, ts=A - MIN, stop=stop and {"k": K(stop), "live": 0},
             target=target and {"k": K(target), "live": 0, "fresh": False})
    ent = {"ts": A - MIN, "side": 1 if qty > 0 else -1, "qty": abs(qty), "k": K(entry), "kind": "market", "name": "Buy market",
           "basis": "trade", "mark": "", "trade": 1, "seen": 0, "order": 1}
    return b, [ent]


def go(b, bars=None, tr=(), cfg=CFG, start=A, to=None):
    tr = sorted(tr)
    bars = bars_of(tr) if bars is None else bars
    e = Engine(b, cfg)
    e.run(start, to or bars[-1][0] + MIN, bars, reader(tr))
    return e


def rows(fills, tick=0.25, pv=50.0, rate=2.87, sym="ES", run=1):
    return [{"account": "Practice", "symbol": sym, "contract": f"{sym} #{run}", "ts": f["ts"], "price": round(f["k"] * tick, 6), "qty": f["qty"],
             "side": f["side"], "point_value": pv, "commission": round(rate * f["qty"], 4), "exec_id": f"P{run:06d}-{i:05d}",
             "order_id": str(f["order"]), "name": f["name"]} for i, f in enumerate(fills, 1)]


def done(fills, **kw):
    """(side, size, entry, exit, net) of each finished trade."""
    return [(t["side"], t["qty"], round(t["entry"], 6), round(t["exit"], 6), round(t["net"], 2))
            for t in journal.trades(rows(fills, **kw)) if not t["open"]]


def got(fills, tick=0.25):
    """(side and size, price, mark) of each fill."""
    return [(f["side"] * f["qty"], round(f["k"] * tick, 6), f["mark"]) for f in fills]


def clock(t):
    return datetime.fromtimestamp(t / 1000, CT).strftime("%H:%M:%S.%f")[:-3]


# ---- the worked examples --------------------------------------------------------------------------------------------------------
def entry_two(tr, cfg=CFG):
    b = book()
    b["orders"].append(order(1, 1, "market", 2, A, sl=16, tp=32, last=b["last"]))
    return go(b, tr=tr, cfg=cfg)


def test_1_market_in_and_stopped_on_stored_trades():
    e = entry_two(T((0, 6912.0, 120), (9, 6910.0), (41, 6908.5), (75, 6908.25, 300), (76, 6907.0)))
    assert got(e.fills) == [(2, 6912.25, ""), (-2, 6908.0, "")]
    assert [clock(f["ts"]) for f in e.fills] == ["10:35:00.120", "10:36:15.300"]
    t = journal.trades(rows(e.fills))[0]
    assert (t["gross"], t["commission"], round(t["net"], 2)) == (-425.0, 11.48, -436.48)
    assert [f["name"] for f in e.fills] == ["Buy market", "Stop"] and [f["basis"] for f in e.fills] == ["trade", "trade"]


def test_2_a_target_needs_a_trade_through_it_or_a_touch():
    tr = T((0, 6912.0, 120), (30, 6918.0), (70, 6920.25), (71, 6919.5), (130, 6920.5), (131, 6921.0))
    e = entry_two(tr)
    assert done(e.fills) == [("long", 2, 6912.25, 6920.25, 788.52)] and clock(e.fills[1]["ts"]) == "10:37:10.000"
    e = entry_two(tr, TOUCH)
    assert done(e.fills) == [("long", 2, 6912.25, 6920.25, 788.52)] and clock(e.fills[1]["ts"]) == "10:36:10.000"


BOTH = [bar(A, 6912, 6921, 6907.75, 6915)]   # a minute with the stop and the target in its range


def test_3_both_in_a_minute_without_trades_counts_the_stop():
    b, ent = held()
    e = go(b, BOTH)
    assert done(ent + e.fills) == [("long", 1, 6912.25, 6908.0, -218.24)] and got(e.fills)[0][2] == "stop assumed"


def test_4_stored_trades_decide_when_they_reach_the_bars_high_and_low():
    b, ent = held()
    e = go(b, BOTH, T((1, 6912), (20, 6921), (40, 6907.75), (59, 6915)))
    assert done(ent + e.fills) == [("long", 1, 6912.25, 6920.25, 394.26)] and got(e.fills)[0][2] == ""
    b, ent = held()   # trades that miss the low: a gap filled from bars. The minute decides
    e = go(b, BOTH, T((1, 6912), (20, 6921), (59, 6915)))
    assert done(ent + e.fills) == [("long", 1, 6912.25, 6908.0, -218.24)] and got(e.fills)[0][2] == "stop assumed"
    b, ent = held()
    e = go(b, BOTH, T((1, 6912), (20, 6919), (59, 6915)))
    assert done(ent + e.fills) == [("long", 1, 6912.25, 6908.0, -218.24)]


OPEN17 = ms(10, 17)


def test_5_a_stop_gapped_over_the_break_fills_where_the_market_opens():
    b, ent = held()
    e = go(b, tr=[(OPEN17 + 15, K(6901.0)), (OPEN17 + 900, K(6903.0))], start=ms(10, 15, 55))
    assert done(ent + e.fills) == [("long", 1, 6912.25, 6900.75, -580.74)] and clock(e.fills[0]["ts"]) == "17:00:00.015"


def resting(last, limit, tr, start=A, cfg=CFG, side=1):
    b = book(last, start)
    b["orders"].append(order(1, side, "limit", 1, start, price=K(limit), last=K(last)))
    return got(go(b, tr=tr, start=start, cfg=cfg).fills)


def test_6_a_resting_limit_over_the_break_and_inside_a_session():
    assert resting(6905, 6900, [(OPEN17 + 15, K(6895.25))], ms(10, 15, 55)) == [(1, 6895.5, "")]
    assert resting(6905, 6900, T((2, 6905), (3, 6895.25))) == [(1, 6900.0, "")]
    assert resting(6905, 6900, T((2, 6901), (3, 6900), (9, 6903))) == []
    assert resting(6905, 6900, T((2, 6901), (3, 6900), (9, 6903)), cfg=TOUCH) == [(1, 6900.0, "")]
    assert resting(6905, 6910, T((2, 6905), (3, 6914.75)), side=-1) == [(-1, 6910.0, "")]
    assert resting(6905, 6910, [(OPEN17 + 15, K(6914.75))], ms(10, 15, 55), side=-1) == [(-1, 6914.5, "")]


def test_7_a_limit_through_the_market_fills_at_the_market():
    assert resting(6912, 6915, T((0, 6912.25, 40))) == [(1, 6912.5, "")]
    assert resting(6912, 6912.25, T((0, 6912.0, 40))) == [(1, 6912.25, "")]   # slippage never past the limit


def test_8_a_reversal_is_two_fills_and_the_new_side_has_its_exits():
    b, ent = held(qty=2)
    b["orders"].append(order(2, -1, "market", 3, A, sl=16, tp=32, last=K(6914)))
    e = go(b, tr=T((0, 6914.0, 5)))
    assert got(e.fills) == [(-2, 6913.75, ""), (-1, 6913.75, "")] and e.fills[1]["ts"] - e.fills[0]["ts"] == 1
    assert done(ent + e.fills) == [("long", 2, 6912.25, 6913.75, 138.52)]
    assert (b["qty"], b["stop"]["k"], b["target"]["k"]) == (-1, K(6917.75), K(6905.75)) and [f["trade"] for f in e.fills] == [1, 2]


def flipped(b, tr=(), bars=None, start=A, n=None, side=None):
    """Reverse pressed on b, then the market goes on."""
    q = b["qty"]
    b["orders"].append(order(9, side or (-1 if q > 0 else 1), "market", 2 * abs(q), start, sl=16, last=b["last"], name="Reverse", flip=n or abs(q)))
    return go(b, bars, tr=tr, start=start)


@pytest.mark.parametrize("stored", [True, False])
def test_reverse_ends_at_its_size_on_the_other_side_whatever_fills_before_it(stored):
    """The stop, the target or an older order takes the same trade first: what Reverse trades is worked out when it fills."""
    def after(b, price, **kw):
        e = flipped(b, **({"tr": T((0, price, 20))} if stored else {"bars": [bar(A, price, price, price, price)]}), **kw)
        return b["qty"], got(e.fills)
    assert after(held(last=6908.5, target=None)[0], 6908.5) == (-1, [(-1, 6908.25, ""), (-1, 6908.25, "")])           # nothing before it: two fills of one
    assert after(held(last=6908.5, target=None)[0], 6908.25) == (-1, [(-1, 6908.0, ""), (-1, 6908.0, "")])            # its stop: Stop, then short 1
    assert after(held(last=6916.0, target=6916.25)[0], 6916.5) == (-1, [(-1, 6916.25, ""), (-1, 6916.25, "")])         # its target
    assert after(held(qty=-2, stop=6916.25, target=None, last=6916)[0], 6916.25) == (2, [(2, 6916.5, ""), (2, 6916.5, "")])   # a short's
    b, _ = held(stop=None, target=None, last=6912)                                                                        # an older order that adds
    b["orders"].append(order(2, 1, "limit", 1, 0, price=K(6910), last=K(6912)))
    assert after(b, 6909) == (-1, [(1, 6910.0, ""), (-2, 6908.75, ""), (-1, 6908.75, "")])
    b, _ = held(stop=None, target=None, last=6912)                                                                        # one that takes it round already
    b["orders"].append(order(2, -1, "stop", 3, 0, price=K(6910), last=K(6912)))
    assert after(b, 6910) == (-2, [(-1, 6909.75, ""), (-1 - 1, 6909.75, "")]) and b["orders"] == []


def test_reverse_while_the_market_is_shut_and_its_stop_gapped_over():
    b, _ = held(qty=2, stop=6907.25, target=None, last=6912)
    e = flipped(b, bars=[bar(OPEN17, 6900, 6900.5, 6899.5, 6900)], start=ms(10, 16))
    assert [(f["name"], f["side"] * f["qty"], f["k"] * 0.25) for f in e.fills] == [("Stop", -2, 6899.75), ("Reverse", -2, 6899.75)] and b["qty"] == -2
    assert b["stop"]["k"] == K(6903.75)   # its own, from its fill


def test_9_average_cost_through_adds_and_a_partial_exit():
    b = book(6900)
    e = Engine(b, CFG)
    avgs = []
    for i, (p, side) in enumerate([(6900, 1), (6904, 1), (6908, -1), (6910, 1)], 1):
        e._fill(side, 1, K(p), A + i * 1000, "limit", "trade", order(i, side, "limit", 1, A, price=K(p)))
        avgs.append(avg(b) * 0.25)
    assert avgs == [6900, 6902, 6902, 6906]
    b["last"] = K(6912)
    e.end(A + MIN)
    t = journal.trades(rows(e.fills))[0]
    assert got(e.fills)[-1] == (-2, 6911.75, "") and (round(t["gross"], 2), t["commission"], round(t["net"], 2)) == (875.0, 17.22, 857.78)


@pytest.mark.parametrize("side,want", [(1, 6900.25), (-1, 6900.0)])
def test_10_break_even_is_never_on_the_losing_side_of_the_average(side, want):
    b = book(6900)
    e = Engine(b, CFG)
    for p in (6900, 6900, 6900.25):
        e._fill(side, 1, K(p), A, "market", "trade")
    assert breakeven(b) * 0.25 == want


def test_11_a_clock_inside_a_bigger_bar_uses_nothing_before_it():
    at = ms(10, 10, 37)
    b = book(6906, at)
    b["orders"].append(order(1, 1, "limit", 1, at, price=K(6904), last=K(6906)))
    bars = [bar(ms(10, 10, 35), 6908, 6908, 6903, 6906), bar(ms(10, 10, 36), 6906, 6907, 6903.5, 6906), bar(at, 6906, 6908, 6904, 6907),
            bar(ms(10, 10, 38), 6907, 6909, 6906, 6908), bar(ms(10, 10, 39), 6908, 6909, 6903.75, 6905)]
    e = go(b, bars, start=at, to=ms(10, 10, 40))
    assert got(e.fills) == [(1, 6904.0, "")] and clock(e.fills[0]["ts"]) == "10:39:30.000"


def within(kind, price, bars, sl=16, tp=32):
    b = book()
    b["orders"].append(order(1, 1, kind, 1, A, price=K(price), sl=sl, tp=tp, last=K(6912)))
    return go(b, bars).fills


def test_12_in_and_stopped_in_one_minute():
    f = within("limit", 6908, [bar(A, 6912, 6913, 6903, 6905)])
    assert got(f) == [(1, 6908.0, ""), (-1, 6903.75, "")] and done(f) == [("long", 1, 6908.0, 6903.75, -218.24)]


def test_13_a_target_that_may_have_traded_after_the_entry_is_marked_not_taken():
    f = within("limit", 6908, [bar(A, 6912, 6917, 6907, 6915), bar(A + MIN, 6915, 6918, 6914, 6917)])
    assert got(f) == [(1, 6908.0, "order assumed"), (-1, 6916.0, "")] and clock(f[1]["ts"]) == "10:36:30.000"
    assert done(f) == [("long", 1, 6908.0, 6916.0, 394.26)]


def test_14_a_buy_stop_whose_own_stop_is_in_the_same_minute():
    f = within("stop", 6915, [bar(A, 6912, 6916, 6910.5, 6915.5)])
    assert got(f) == [(1, 6915.25, ""), (-1, 6911.0, "stop assumed")] and done(f) == [("long", 1, 6915.25, 6911.0, -218.24)]


def test_15_out_at_the_close():
    b, ent = held(stop=None, target=None)
    b["flat_at"] = ms(10, 15, 59)
    e = go(b, [bar(ms(10, 15, 58), 6914, 6914.5, 6913.5, 6914), bar(ms(10, 15, 59), 6914.25, 6915, 6914, 6914.5)], start=ms(10, 15, 55))
    assert done(ent + e.fills) == [("long", 1, 6912.25, 6914.0, 81.76)] and clock(e.fills[0]["ts"]) == "15:59:00.000"
    assert e.fills[0]["name"] == "Close at the close" and b["flat_at"] is None


def test_16_going_back_counts_the_open_trade():
    b, ent = held(last=6915.0)
    e = Engine(b, CFG)
    e.end(A, mark="closed by going back")
    assert done(ent + e.fills) == [("long", 1, 6912.25, 6914.75, 119.26)]
    assert e.fills[0]["basis"] == "last" and e.fills[0]["mark"] == "closed by going back" and e.fills[0]["ts"] < A


def test_17_crude_oil_out_in_two_parts():
    b = book(65.40, tick=0.01)
    b["orders"].append(order(1, -1, "market", 2, A, sl=20, tp=40, last=b["last"]))
    tr = T((0, 65.40, 50), (70, 65.19), (80, 65.10), (200, 64.98), tick=0.01)
    e = go(b, tr=tr, to=A + MIN)
    b["orders"].append(order(2, 1, "limit", 1, A + MIN, price=K(65.20, 0.01), exit_=True, last=b["last"]))
    e.run(A + MIN, A + 5 * MIN, bars_of(tr), reader(tr))
    assert got(e.fills, 0.01) == [(-2, 65.39, ""), (1, 65.20, ""), (1, 64.99, "")]
    assert done(e.fills, tick=0.01, pv=1000.0, rate=3.0, sym="CL")[0][4] == 578.0


def test_18_a_ten_year_note_in_64ths():
    q = 1 / 64
    b = book(110.5, tick=q)
    b["orders"].append(order(1, 1, "market", 1, A, sl=8, tp=16))
    e = go(b, tr=T((0, 110.5, 5), (9, 110.78125), tick=q))
    assert done(e.fills, tick=q, pv=1000.0, rate=2.0, sym="ZN") == [("long", 1, 110.515625, 110.765625, 246.0)]


def adding(kind, price, stop, target=None):
    b, ent = held(stop=stop, target=target)
    b["orders"].append(order(2, 1, kind, 1, A, price=K(price), last=K(6912)))
    return b, ent


def test_19_an_add_on_the_way_to_the_stop_is_stopped_too():
    minute = [bar(A, 6912, 6913, 6902, 6905)]
    for tr in ([], T((1, 6912), (5, 6913), (10, 6908), (12, 6907.75), (20, 6903), (25, 6902), (59, 6905))):
        b, ent = adding("limit", 6908, 6903)
        e = go(b, minute, tr)
        assert got(e.fills) == [(1, 6908.0, ""), (-2, 6902.75, "")] and b["qty"] == 0
        t = journal.trades(rows(ent + e.fills))[0]
        assert (t["gross"], t["commission"], round(t["net"], 2)) == (-737.5, 11.48, -748.98)


def test_20_two_entries_share_the_first_ones_stop():
    b = book()
    for i, p in ((1, 6908), (2, 6906)):
        b["orders"].append(order(i, 1, "limit", 1, A, price=K(p), sl=16, last=K(6912)))
    e = go(b, [bar(A, 6912, 6912, 6903, 6905)])
    assert got(e.fills) == [(1, 6908.0, ""), (1, 6906.0, ""), (-2, 6903.75, "")]
    assert done(e.fills) == [("long", 2, 6907.0, 6903.75, -336.48)]


def test_21_the_target_first_then_the_add():
    b, ent = adding("limit", 6909, 6900, 6916)
    e = go(b, [bar(A, 6912, 6917, 6908, 6915)])
    assert got(e.fills) == [(-1, 6916.0, "order assumed"), (1, 6909.0, "")] and (b["qty"], avg(b) * 0.25) == (1, 6909.0)
    assert done(ent + e.fills) == [("long", 1, 6912.25, 6916.0, 181.76)]
    b, ent = adding("limit", 6909, 6900, 6916)
    e = go(b, [bar(A, 6912, 6917, 6908, 6915)], T((1, 6912), (10, 6908), (20, 6917), (59, 6915)))
    assert done(ent + e.fills) == [("long", 2, 6910.625, 6916.0, 526.02)]


def test_22_an_add_above_and_the_stop_below():
    b, ent = adding("stop", 6915, 6903)
    e = go(b, [bar(A, 6912, 6916, 6902, 6914)])
    assert got(e.fills) == [(1, 6915.25, ""), (-2, 6902.75, "stop assumed")]
    t = journal.trades(rows(ent + e.fills))[0]
    assert (t["gross"], round(t["net"], 2)) == (-1100.0, -1111.48)


def test_23_a_close_past_the_target_after_the_low_is_no_guess():
    f = within("limit", 6908, [bar(A, 6912, 6917, 6907, 6916.75)])
    assert got(f) == [(1, 6908.0, ""), (-1, 6916.0, "")] and done(f) == [("long", 1, 6908.0, 6916.0, 394.26)]


MORNING = [(6900, 6904, 6898, 6903), (6903, 6907, 6902, 6906), (6906, 6908.25, 6905, 6908), (6908, 6908.25, 6903.5, 6904),
           (6904, 6905, 6899, 6900), (6900, 6901, 6893, 6894), (6894, 6897, 6893.75, 6896), (6896, 6902, 6895.5, 6901)]


@pytest.mark.parametrize("step", [1, 3])
def test_a_scripted_morning_on_minutes_alone(step):
    at = [ms(10, 8, 30 + i) for i in range(9)]
    bars = [bar(m, *x) for m, x in zip(at, MORNING)]
    b = book(6900, at[0])
    e = Engine(b, CFG)

    def move(i, j):
        e.run(at[i], at[j], bars[i:j], reader([]))
    b["orders"].append(order(1, 1, "market", 2, at[0], sl=16, tp=32, last=b["last"]))
    move(0, 1)
    assert (b["qty"], avg(b) * 0.25, b["stop"]["k"] * 0.25, b["target"]["k"] * 0.25, b["last"] * 0.25) == (2, 6900.25, 6896.25, 6908.25, 6903.0)
    assert (b["last"] - avg(b)) * 0.25 * b["qty"] * 50 == 275.0
    b["orders"].append(order(2, -1, "limit", 1, at[1], price=K(6908), exit_=True, last=b["last"]))
    move(1, 3)
    assert got(e.fills)[-1] == (-1, 6908.0, "") and b["qty"] == 1 and (b["last"] - avg(b)) * 0.25 * 50 == 387.5
    b["stop"] = {"k": breakeven(b), "live": at[3]}
    assert b["stop"]["k"] * 0.25 == 6900.25
    move(3, 5)
    assert got(e.fills)[-1] == (-1, 6900.0, "") and b["qty"] == 0
    b["last"], b["last_ts"] = K(6900), at[5] - 1
    b["orders"].append(order(3, -1, "stop", 1, at[5], price=K(6893.5), sl=16, last=b["last"]))
    for i in range(5, 8, step):
        move(i, i + step)
    assert got(e.fills)[-2:] == [(-1, 6893.25, ""), (1, 6897.5, "stop assumed")]
    trs = journal.trades(rows(e.fills))
    st = journal.stats(trs)
    assert [round(t["net"], 2) for t in trs] == [363.52, -218.24]
    assert (round(st["net"], 2), round(st["commission"], 2), round(st["profit_factor"], 2), st["win_rate"]) == (145.28, 17.22, 1.67, 50.0)


# ---- random runs ------------------------------------------------------------------------------------------------------------------
N9 = ms(10, 9)


def walk(rnd, mins, per, steps):
    k, t, out = 27600, N9, []
    for _ in range(mins * per):
        t += max(1, int(rnd.expovariate(per / 60000)))
        k += rnd.choice(steps)
        out.append((t, k))
    return out


ONE, TWO = (-1, -1, 0, 0, 1, 1), (-2, -1, -1, 0, 0, 1, 1, 2)   # a tick a trade at most; trades that skip ticks


def key(fills):
    return [(f["ts"], f["side"], f["qty"], f["k"], f["kind"], f["mark"]) for f in fills]


def few_orders(rnd):
    b = book(6900, N9)
    for i in range(rnd.randint(1, 4)):
        side, kind, off = rnd.choice((1, -1)), rnd.choice(("market", "limit", "stop")), rnd.randint(1, 14)
        p = None if kind == "market" else b["last"] + (-side * off if kind == "limit" else side * off)
        b["orders"].append(order(i + 1, side, kind, rnd.randint(1, 3), N9, price=p, sl=rnd.choice((None, 6, 12)), tp=rnd.choice((None, 8, 20)),
                                 last=b["last"]))
    return b


def test_how_the_replay_is_stepped_changes_no_fill():
    for seed in range(300):
        rnd = random.Random(seed)
        tr = walk(rnd, 30, rnd.choice((5, 20, 60)), TWO)
        bars, end = bars_of(tr), tr[-1][0] // MIN * MIN + MIN
        state = rnd.getstate()

        def fresh():
            rnd.setstate(state)
            return few_orders(rnd)
        every = Engine(fresh(), CFG)
        for t, k in tr:
            every.trade(t, k)
        one = go(fresh(), bars, tr, start=N9, to=end)
        many = Engine(fresh(), CFG)
        cuts = sorted({N9, end, *(rnd.randint(N9, end) for _ in range(rnd.randint(0, 25)))})
        for a, z in zip(cuts, cuts[1:]):
            many.run(a, z, [x for x in bars if x[0] + MIN > a and x[0] < z], reader(tr))
        assert key(every.fills) == key(one.fills) == key(many.fills), seed
        # the same on minutes alone, cut on their edges
        one = go(fresh(), bars, start=N9, to=end)
        many = Engine(fresh(), CFG)
        cuts = sorted({N9, end, *(rnd.randrange(N9, end, MIN) for _ in range(8))})
        for a, z in zip(cuts, cuts[1:]):
            many.run(a, z, [x for x in bars if x[0] + MIN > a and x[0] < z], reader([]))
        assert key(one.fills) == key(many.fills), seed


def worth(e):
    return sum(-f["side"] * f["qty"] * f["k"] for f in e.fills) + e.b["qty"] * e.b["last"]


@pytest.mark.parametrize("kind", ["market", "limit", "stop"])
def test_minutes_alone_never_better_with_one_order_and_its_exits(kind):
    n = 0
    for seed in range(1500):
        rnd = random.Random(f"{kind} {seed}")
        tr = walk(rnd, 40, rnd.choice((6, 30)), ONE)
        bars, end = bars_of(tr), tr[-1][0] // MIN * MIN + MIN
        side, off, sl, tp = rnd.choice((1, -1)), rnd.randint(1, 8), rnd.randint(2, 14), rnd.randint(2, 20)

        def fresh():
            b = book(6900, N9)
            p = None if kind == "market" else b["last"] + (-side * off if kind == "limit" else side * off)
            b["orders"].append(order(1, side, kind, 1, N9, price=p, sl=sl, tp=tp, last=b["last"]))
            return b
        x, y = go(fresh(), bars, tr, start=N9, to=end), go(fresh(), bars, start=N9, to=end)
        if x.b["qty"] or y.b["qty"] or not x.fills:
            continue
        n += 1
        assert worth(y) <= worth(x), seed
    assert n > 500


def one_minute(seed, n, on):
    rnd = random.Random(f"{seed} {n} {on}")
    tr = [x for x in walk(rnd, 1, rnd.choice((30, 120, 400)), ONE) if x[0] < N9 + MIN]
    b = book(6900, N9)
    if on:
        side, q = rnd.choice((1, -1)), rnd.randint(1, 3)
        b.update(qty=side * q, cost=float((27600 - side * rnd.randint(-8, 8)) * q), trade=1)
        if rnd.random() < .8:
            b["stop"] = {"k": 27600 - side * rnd.randint(1, 14), "live": 0}
        if rnd.random() < .7:
            b["target"] = {"k": 27600 + side * rnd.randint(1, 14), "live": 0, "fresh": False}
    for i in range(n):
        side, kind, off, q = rnd.choice((1, -1)), rnd.choice(("limit", "stop")), rnd.randint(1, 12), rnd.randint(1, 3)
        out = bool(b["qty"]) and (b["qty"] > 0) != (side > 0) and q <= abs(b["qty"])
        b["orders"].append(order(i + 1, side, kind, q, N9, price=27600 + (-side * off if kind == "limit" else side * off), exit_=out,
                                 sl=rnd.choice((None, 4, 8, 12)), tp=rnd.choice((None, 5, 9, 16)), last=27600))
    return b, tr


@pytest.mark.parametrize("on,n,most", [(False, 1, 0), (False, 2, .01), (False, 3, .01), (True, 0, 0), (True, 1, .01), (True, 2, .01), (True, 3, .01)])
def test_a_minute_alone_hardly_ever_flatters_with_several_orders(on, n, most):
    """Worth at the minute's close, beside the same minute's trades. What is left: price through the whole range more than
    twice in one minute."""
    import copy
    total = better = 0
    for seed in range(1500):
        b, tr = one_minute(seed, n, on)
        if not tr:
            continue
        bars = bars_of(tr)
        x, y = go(copy.deepcopy(b), bars, tr, start=N9), go(copy.deepcopy(b), bars, start=N9)
        if x.fills or y.fills:
            total += 1
            better += worth(y) > worth(x)
    assert total > 300 and better <= most * total, (better, total)


def test_a_minute_whose_order_of_things_is_a_guess_leaves_a_mark():
    import copy
    differ = 0
    for seed in range(700):
        for n, on in ((1, False), (2, True), (3, False)):
            b, tr = one_minute(f"m{seed}", n, on)
            if not tr:
                continue
            m, o, h, lo, c = bars_of(tr)[0]
            p = Engine(copy.deepcopy(b), CFG)
            p.trade(m, o, "open")
            before = len(p.fills)
            ways = [[(f["side"], f["qty"], f["k"], f["kind"], f["order"]) for f in p._way(m, o, legs, h, lo, dip).fills]
                    for dip in (False, True) for legs in ((lo, h, c), (h, lo, c))]
            e = Engine(copy.deepcopy(b), CFG)
            e.minute(m, o, h, lo, c)
            if any(w != ways[0] for w in ways):
                differ += 1
                assert any("assumed" in f["mark"] for f in e.fills[before:]), (seed, n, on)
    assert differ > 100


# ---- no hindsight ------------------------------------------------------------------------------------------------------------------
def test_nothing_before_the_orders_clock_changes_a_fill():
    rnd = random.Random(5)
    for _ in range(60):
        tr = walk(rnd, 12, 20, TWO)
        at = N9 + 5 * MIN + rnd.randrange(MIN)
        other = [(t, k + (rnd.randint(-40, 40) if t < at else 0)) for t, k in tr]
        out = []
        for x in (tr, other):
            b = book(6900, at)
            b["orders"].append(order(1, 1, "limit", 1, at, price=27598, sl=6, tp=8, last=b["last"]))
            bars = [m for m in bars_of(tr) if m[0] + MIN > at]   # (the clock's own minute: never read as a bar)
            out.append(key(go(b, bars, x, start=at, to=tr[-1][0] + 1).fills))
        assert out[0] == out[1]


def test_a_part_of_a_minute_is_never_filled_from_its_bar():
    b = book()
    b["orders"].append(order(1, 1, "market", 1, A + 30_000, last=b["last"]))
    e = Engine(b, CFG)
    e.run(A + 30_000, A + MIN, [bar(A, 6912, 6930, 6890, 6925)], reader([]))
    assert e.fills == [] and len(b["orders"]) == 1
    e.run(A + 30_000, A + 45_000, [bar(A, 6912, 6930, 6890, 6925)], reader([]))
    assert e.fills == []


def test_a_chart_built_from_trades_leaves_out_the_clocks_own_millisecond():
    tr = T((0, 6900.0), (0, 6912.0, 1), (5, 6915.0))
    b = book()
    b["orders"].append(order(1, 1, "market", 1, A + 1, last=b["last"]))   # placed at A on such a chart: from the next ms
    assert got(go(b, tr=tr).fills) == [(1, 6912.25, "")]
    b, _ = held()
    b["stop"]["live"] = A + 1   # and a stop moved there
    assert go(b, tr=T((0, 6900.0), (0, 6912.0, 1))).fills == []


def test_a_stop_made_by_a_fill_counts_from_the_next_trade_in_the_same_millisecond_too():
    b = book()
    b["orders"].append(order(1, 1, "market", 1, A, sl=1, last=b["last"]))   # its stop at the very price that filled it
    e = go(b, tr=[(A, K(6912.0))])
    assert len(e.fills) == 1 and b["stop"]["k"] == K(6912.0)
    b = book()
    b["orders"].append(order(1, 1, "market", 1, A, sl=1, last=b["last"]))
    e = go(b, tr=[(A, K(6912.0)), (A, K(6912.0))])
    assert got(e.fills) == [(1, 6912.25, ""), (-1, 6911.75, "")]


# ---- fills, exits ----------------------------------------------------------------------------------------------------------------------
def test_no_two_fills_share_a_millisecond():
    for seed in range(200):
        rnd = random.Random(seed)
        tr = [(t - t % 5000, k) for t, k in walk(rnd, 10, 40, TWO)]   # many trades a millisecond
        ts = [f["ts"] for f in go(few_orders(rnd), tr=tr, start=N9).fills]
        assert ts == sorted(set(ts))


def test_an_exit_order_never_reverses_and_goes_when_flat_an_entry_stays():
    b, _ = held(qty=2, target=None)
    b["orders"] += [order(2, -1, "limit", 2, A, price=K(6914), exit_=True, last=K(6912)), order(3, -1, "limit", 1, A, price=K(6916), exit_=True, last=K(6912)),
                    order(4, -1, "limit", 1, A, price=K(6913), exit_=True, last=K(6912)), order(5, 1, "limit", 1, A, price=K(6905), last=K(6912))]
    e = go(b, tr=T((1, 6912), (2, 6913.25), (3, 6914.25), (4, 6920)))
    assert got(e.fills) == [(-1, 6913.0, ""), (-1, 6914.0, "")] and b["qty"] == 0   # the second one for what was left
    assert [o["id"] for o in b["orders"]] == [5]


def test_the_stop_and_target_follow_the_size_and_go_when_flat():
    b, ent = held(qty=1)
    b["orders"].append(order(2, 1, "market", 2, A, sl=4, tp=4, last=K(6912)))   # an add keeps them; its own are not used
    go(b, tr=T((1, 6912.0)))
    assert (b["qty"], b["stop"]["k"], b["target"]["k"]) == (3, K(6908.25), K(6920.25))
    e = go(b, tr=T((3, 6908.25)))
    assert got(e.fills) == [(-3, 6908.0, "")] and b["stop"] is None and b["target"] is None


# ---- what has been seen -----------------------------------------------------------------------------------------------------------------
def test_spans_that_touch_are_joined():
    s = add_span([], 10, 20)
    assert s == [(10, 20)] and add_span(s, 20, 30) == [(10, 30)] and add_span(s, 22, 30) == [(10, 20), (22, 30)]
    assert add_span([(10, 20), (22, 30)], 5, 25) == [(5, 30)] and add_span([[10, 20]], 12, 15) == [(10, 20)]


def test_an_order_where_later_bars_of_the_day_were_shown_is_seen_before():
    s = [(ms(10, 8, 30), ms(10, 11))]
    assert seen_at(s, ms(10, 10, 35)) == (True, ms(10, 11))
    assert seen_at(s, ms(10, 11)) == (False, None)                   # its end: nothing after it was shown
    assert seen_at(s, ms(9, 18)) == (True, ms(10, 11))               # the evening before is the same trading day
    assert seen_at(s, ms(9, 15)) == (False, None)                    # the day before is not
    assert seen_at([(ms(10, 13), ms(10, 14))], ms(10, 9)) == (True, ms(10, 14))   # a later part of the day alone
    assert seen_at([(ms(11, 13), ms(11, 14))], ms(10, 9)) == (False, None)        # of the next day
    long = [(ms(7, 9), ms(11, 12))]                                   # a look over days: each of them
    assert [seen_at(long, ms(d, 9))[0] for d in (7, 8, 9, 10, 11, 14)] == [True, True, True, True, True, False]
    assert seen_at(long, ms(9, 9)) == (True, None) and seen_at(long, ms(11, 9)) == (True, ms(11, 12))
    assert seen_at([], ms(9, 9)) == (False, None)


def test_a_seen_order_marks_its_trade_and_the_opening_fill():
    b = book()
    b["orders"].append(order(1, 1, "market", 1, A, last=b["last"], seen=1))
    e = go(b, tr=T((1, 6912.0)))
    assert (e.fills[0]["mark"], e.fills[0]["seen"], b["seen"]) == ("seen before", 1, 1)
    b, _ = held()   # an add, or a part taken out, at such a clock: the trade it belongs to
    b["orders"].append(order(2, 1, "market", 1, A, last=b["last"], seen=2))
    e = go(b, tr=T((1, 6912.0)))
    assert (e.fills[0]["mark"], e.fills[0]["seen"], b["seen"]) == ("", 2, 2)
    b, _ = held(qty=1)   # a reversal: the trade it ends and the one it begins
    b["orders"].append(order(2, -1, "market", 2, A, last=b["last"], seen=1))
    e = go(b, tr=T((1, 6912.0)))
    assert [(f["trade"], f["seen"], f["mark"]) for f in e.fills] == [(1, 1, ""), (2, 1, "seen before")]


# ---- contract rolls ------------------------------------------------------------------------------------------------------------------------
def roll_day(root):
    def f(ts):
        d = (sessions.to_ct(sessions.session_start(ts)).date())
        d = date.fromordinal(d.toordinal() + 1)
        try:
            return amt_daily.roll_window(root, d, d) is not None
        except KeyError:
            return False
    return f


def test_a_known_roll_closes_at_the_price_before_it():
    at = ms(14, 17)
    b, ent = held(last=6915.0)
    b["orders"].append(order(2, 1, "limit", 1, A, price=K(6890), last=b["last"]))
    tr = [(ms(14, 15, 59), K(6914.0)), (at + 20, K(6970.0))]
    e = go(b, tr=tr, start=ms(14, 15), cfg={**CFG, "rolls": [at]})
    assert got(e.fills) == [(-1, 6913.75, "closed at the roll")] and e.fills[0]["ts"] == ms(14, 15, 59) + 1
    assert e.fills[0]["name"] == "Roll" and b["orders"] == [] and e.dropped == [("roll", 1)]
    # the same on minutes alone, and with the roll inside a minute (the bar holds both contracts)
    for r in (at, ms(14, 15, 59) + 20_000):
        b, ent = held(last=6915.0)
        bars = [bar(ms(14, 15, 58), 6914, 6914.5, 6913.5, 6914.25), bar(ms(14, 15, 59), 6914, 6970, 6914, 6970), bar(at, 6970, 6971, 6969, 6970)]
        e = go(b, bars, start=ms(14, 15), cfg={**CFG, "rolls": [r]})
        want = 6969.75 if r == at else 6914.0
        assert got(e.fills)[-1][1:] == ((6920.25, "") if r == at else (want, "closed at the roll")), r   # (before the roll its target traded)


def test_a_step_in_the_roll_days_marks_the_trade_a_small_one_does_not():
    evening, prev = ms(14, 17), ms(14, 15, 59)   # Monday December 14 2026: into the 15th, in ES's roll days
    for to, want in ((6930.0, "maybe a roll"), (6921.0, "")):   # 0.23% and 0.1% from 6914
        b, _ = held(stop=None, target=None)
        b["orders"].append(order(2, -1, "stop", 1, A, price=K(6910), exit_=True, last=b["last"]))
        e = go(b, tr=[(prev, K(6914.0)), (evening + 5, K(to)), (evening + 60_000, K(6909.0))], start=ms(14, 15), cfg={**CFG, "roll_day": roll_day("ES")})
        assert [f["mark"] for f in e.fills] == [want]
    # the same step in November, no roll days of ES, and for a future with no calendar here
    for day, f in (((10, 11), roll_day("ES")), ((14, 12), roll_day("XX")), ((14, 12), None), ((14, 12), roll_day("ES"))):
        d, mo = day
        b, _ = held(stop=None, target=None)
        b.update(last_ts=ms(d, 14, mo=mo), sess=sessions.session_start(ms(d, 14, mo=mo)))
        go(b, tr=[(ms(d, 15, 59, mo=mo), K(6914.0)), (ms(d, 17, mo=mo), K(6930.0))], start=ms(d, 15, mo=mo), cfg={**CFG, "roll_day": f})
        assert b["maybe_roll"] is (mo == 12 and f is not None and f(ms(14, 17)))


# ---- the close ----------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("day,close", [(ms(10, 16), "15:59"), (ms(24, 12, 15), "12:14"), (ms(26, 12, mo=11), "11:59")])
def test_out_a_minute_before_the_close_a_short_day_too(day, close):
    b, _ = held(stop=None, target=None)
    b["flat_at"] = day - MIN
    bars = [bar(day - i * MIN, 6914, 6915, 6913, 6914) for i in range(4, 0, -1)]
    b.update(last_ts=day - 4 * MIN - 1, sess=sessions.session_start(day - 1), ts=0)
    e = go(b, bars, start=day - 4 * MIN)
    assert [(f["name"], clock(f["ts"])[:5], f["k"]) for f in e.fills] == [("Close at the close", close, K(6913.75))]


def test_no_trade_in_the_last_minute_closes_at_the_last_price():
    for bars, to in (([bar(ms(10, 15, 57), 6914, 6915, 6913, 6914.5)], ms(10, 17)),                          # nothing after it yet
                     ([bar(ms(10, 15, 57), 6914, 6915, 6913, 6914.5), bar(OPEN17, 6950, 6951, 6949, 6950)], OPEN17 + MIN)):
        b, _ = held(stop=None, target=None)
        b["orders"].append(order(3, 1, "limit", 1, A, price=K(6890), last=b["last"]))
        b["flat_at"] = ms(10, 15, 59)
        e = go(b, bars, start=ms(10, 15, 57), to=ms(10, 16))
        assert e.fills == [] and b["qty"] == 1                       # 16:00: the session is not over in the data yet
        e.run(ms(10, 16), to, [x for x in bars if x[0] >= ms(10, 16)], reader([]))
        assert got(e.fills) == [(-1, 6914.25, "")] and e.fills[0]["basis"] == "last" and ms(10, 15, 57) < e.fills[0]["ts"] <= ms(10, 15, 59)
        assert b["orders"] == [] and e.dropped == [("flat", 1)] and b["flat_at"] is None


def test_a_close_that_was_due_does_not_reach_the_next_sessions_orders():
    b, _ = held(target=None)
    b["flat_at"] = ms(10, 15, 59)
    e = go(b, tr=T((1, 6908.0)))   # stopped out before it
    assert len(e.fills) == 1 and b["flat_at"] is None


def test_starting_values():
    assert (starts("ES")["commission"], starts("mes")["commission"], starts("MCL")["commission"], starts("ZN")["commission"]) == (2.87, 0.94, 1.20, 3.10)
    assert (starts("NQ")["slip"], starts("CL")["slip"], starts("CL")["stop_slip"], starts("ES")["stop_slip"]) == (2, 1, 2, 1)
    assert (starts("ES")["stop"], starts("NQ")["target"], starts("GC")["stop"], starts("RTY")["target"]) == (20, 200, 50, 80)
    assert starts("ES")["stop_on"] is True and starts("ES")["target_on"] is False
