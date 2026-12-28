"""The rules for Jigsaw's trade log (jigsaw_log.py): the worked examples, lines not understood, orders written again, times,
positions that put a missing fill right, the price column, and an account NinjaTrader reports too. The logs are made up."""
import json
import random
from datetime import datetime
from pathlib import Path

import pytest
from jigsaw_made import A, D, O, P, TICKS, beaten, column_log, day_of, hms, market, midway, read, rows, trades, week_of

from chartsrv import jigsaw_log as jl
from chartsrv import sessions

C = "MES 03-27"
D2 = "2026-12-23"


def ct(day: str, t: str) -> int:
    d = datetime.fromisoformat(f"{day} {t}").replace(tzinfo=sessions.CT)
    return round(d.timestamp() * 1000)


def signed(r) -> list[tuple]:
    return [(f["side"] * f["qty"], f["price"]) for f in r.fills]


def short(ts) -> list[tuple]:
    """(side, quantity, entry, exit, net to the cent, open, unseen exit, from a position)"""
    return [(t["side"], t["qty"], t["entry"], t["exit"], None if t["net"] is None else round(t["net"], 2), t["open"], t["unseen_exit"], t["from_position"]) for t in ts]


def plain(side, qty, entry, exit_, net) -> tuple:
    return (side, qty, entry, exit_, net, False, False, False)


def told(points) -> list[dict]:
    """The known points without the one before a contract's first fill (test_the_first_trade_of_a_contract_says_where_it_was_flat)."""
    return [p for p in points if p["why"] != "start"]


EXAMPLE_A = [O("09:30:58", 101, "Buy", 2, 0, "6900.00"), O("09:31:05", 101, "Buy", 2, 1, "6900.00"), P("09:31:05", "Long", 1, "6900.00"),
             O("09:31:06", 101, "Buy", 2, 2, "6900.00"), P("09:31:06", "Long", 2, "6900.00"),
             O("09:40:12", 102, "Sell", 2, 2, "6904.00"), P("09:40:12", "", 0)]


# ---- the worked examples -------------------------------------------------------------------------------------------------
def test_a_plain_trade():
    r = read(EXAMPLE_A)
    assert signed(r) == [(1, 6900.0), (1, 6900.0), (-2, 6904.0)]
    assert [f["exec_id"] for f in r.fills] == ["jig:2026-12-22:101:1", "jig:2026-12-22:101:2", "jig:2026-12-22:102:2"]
    assert r.fills[0] == {"account": A, "exec_id": "jig:2026-12-22:101:1", "symbol": "MES", "contract": C, "ts": ct(D, "09:31:05"), "price": 6900.0,
                          "qty": 1, "side": 1, "order_id": "101", "name": "Limit", "day": D, "line": 2, "cum": 1}
    assert [(p["ts"], p["qty"], p["why"]) for p in r.points] == [(ct(D, "09:31:05") - 1, 0, "start"), (ct(D, "09:40:12"), 0, "flat")]
    got = trades(*rows(r))
    assert short(got) == [plain("long", 2, 6900.0, 6904.0, 37.32)] and got[0]["gross"] == 40.0 and got[0]["commission"] == 2.68
    assert not r.bad and not r.other and r.repeats == 0 and r.checks == {A: [1, 0]} and r.accounts == {A}


def test_a2_lines_sent_again():
    once, twice = read(EXAMPLE_A), read(EXAMPLE_A[:5] * 2 + EXAMPLE_A[5:])
    strip = lambda fs: [{k: v for k, v in f.items() if k != "line"} for f in fs]
    assert strip(twice.fills) == strip(once.fills) and twice.points == once.points and twice.repeats == 2


def test_b_the_price_column_is_the_average():
    lines = [O("10:00:00", 7, "Buy", 2, 1, "6900.00"), O("10:00:00", 7, "Buy", 2, 2, "6900.125"), O("10:05:00", 8, "Sell", 2, 2, "6901.00")]
    assert read(lines).votes == [1, 0] and jl.finding([[1, 0]]) == "average"
    r = read(lines, column="average")
    assert signed(r) == [(1, 6900.0), (1, 6900.25), (-2, 6901.0)] and r.fills[1]["ts"] == ct(D, "10:00:00") + 1
    assert short(trades(*rows(r))) == [plain("long", 2, 6900.125, 6901.0, 6.07)]


def test_c_in_and_out_within_a_second():
    r = read([O("11:00:05", "z9", "Buy", 1, 1, "6900.00"), O("11:00:05", "a1", "Sell", 1, 1, "6900.50")])
    assert [f["ts"] - ct(D, "11:00:05") for f in r.fills] == [0, 1]
    assert short(trades(*rows(r))) == [plain("long", 1, 6900.0, 6900.5, 1.16)]


def test_d_the_position_line_first():
    r = read([P("12:00:00", "Long", 1, "6900.00"), O("12:00:01", 5, "Buy", 1, 1, "6900.00"), P("12:03:00", "", 0), O("12:03:00", 6, "Sell", 1, 1, "6902.00")])
    assert [p["why"] for p in r.points] == ["start", "flat"] and short(trades(*rows(r))) == [plain("long", 1, 6900.0, 6902.0, 8.66)]


def test_e_a_stop_filled_while_jigsaw_was_closed():
    r = read([O("13:00:00", 20, "Buy", 1, 1, "6900.00"), P("13:00:00", "Long", 1, "6900.00"),
              O("14:10:00", 21, "Buy", 1, 1, "6890.00"), P("14:10:00", "Long", 1, "6890.00"), O("14:20:00", 22, "Sell", 1, 1, "6893.00"), P("14:20:00", "", 0)])
    assert [(p["ts"], p["qty"], p["why"]) for p in r.points] == [(ct(D, "13:00:00") - 1, 0, "start"), (ct(D, "14:10:00") - 1, 0, "before"), (ct(D, "14:20:00"), 0, "flat")]
    assert short(trades(*rows(r))) == [("long", 1, 6900.0, None, None, False, True, False), plain("long", 1, 6890.0, 6893.0, 13.66)]


def test_f_held_before_the_first_log():
    r = read([P("08:00:00", "Short", 1, "6910.00"), O("08:30:00", 30, "Buy", 1, 1, "6905.00"), P("08:30:00", "", 0)])
    got = trades(*rows(r))
    assert [(p["qty"], p["avg_price"], p["why"]) for p in r.points][0] == (-1, 6910.0, "position")
    assert short(got) == [("short", 1, 6910.0, 6905.0, 24.33, False, False, True)] and got[0]["gross"] == 25.0 and got[0]["commission"] == .67


def test_g_cancelled_with_a_part_filled():
    r = read([O("09:00:00", 40, "Sell", 3, 1, "6900.00"), O("09:00:30", 40, "Sell", 3, 1, "6900.00", status="Cancelled")])
    assert signed(r) == [(-1, 6900.0)] and r.repeats == 1


def test_h_lines_not_understood():
    cut = ";".join(O("09:00:00", 53, "Buy", 1, 1, "6900.00").split(";")[:15])
    r = read([O("09:00:00", 50, "Bought", 1, 1, "6900.00"), O("09:00:00", 51, "Buy", 1, 1, ""), O("09:00:00", 52, "Buy", 1, 1, "6900.00", sym="FUT_EP"), "x;y",
              cut, f"{D} 09:00:00;Account Status;;A1", O("09:00:00", 54, "Buy", 1, 0, "")])
    assert [(day, n, why) for day, n, why, _ in r.bad] == [
        (D, 1, "side not known: Bought"), (D, 2, "a fill with no price"), (D, 3, "symbol not known: FUT_EP"), (D, 4, "time not known: x"),
        (D, 5, "an order line of 15 columns (18 expected)")]
    assert r.bad[4][3] == cut and r.other == {"Account Status": 1} and not r.fills and not r.points


@pytest.mark.parametrize("day", ["2026-12-26", "2026-12-28", "2027-01-07"])   # two days on, a long weekend, two weeks
def test_i_an_order_written_again_is_no_fill_however_old(day):
    first = [O("10:00:00", 101, "Buy", 1, 1, "6900.00", day="2026-12-24"), P("10:00:00", "Long", 1, "6900.00", day="2026-12-24"),
             O("10:30:00", 102, "Sell", 1, 1, "6904.00", day="2026-12-24"), P("10:30:00", "", 0, day="2026-12-24")]
    later = [O("07:30:00", 101, "Buy", 1, 1, "6900.00", day=day), O("09:00:00", 201, "Sell", 1, 1, "6950.00", day=day), P("09:00:00", "Short", 1, "6950.00", day=day),
             O("09:10:00", 202, "Buy", 1, 1, "6948.00", day=day), P("09:10:00", "", 0, day=day)]
    r = read(later, day, read(first, "2026-12-24"))
    assert short(trades(*rows(r))) == [plain("long", 1, 6900.0, 6904.0, 18.66), plain("short", 1, 6950.0, 6948.0, 8.66)] and r.repeats == 1


def test_j_an_id_used_again_on_the_other_side():
    two = [("Buy", "6900.00"), ("Sell", "6902.00")]
    r = read([O("09:00:00", 5, *two[0][:1], 1, 1, two[0][1]), O("09:10:00", 5, "Sell", 1, 1, "6902.00"), *(O("09:20:00", 5, s, 1, 1, px) for s, px in two)])
    assert signed(r) == [(1, 6900.0), (-1, 6902.0)] and r.repeats == 2 and r.fills[1]["exec_id"] == "jig:2026-12-22:5:1~2"
    assert short(trades(*rows(r))) == [plain("long", 1, 6900.0, 6902.0, 8.66)]


def test_j2_an_id_used_again_on_the_same_side_is_put_right_by_the_position():
    r = read([O("09:00:00", 1, "Buy", 1, 1, "6900.00"), P("09:00:00", "Long", 1, "6900.00"), O("09:05:00", 2, "Sell", 1, 1, "6901.00"), P("09:05:00", "", 0),
              O("11:00:00", 1, "Buy", 1, 1, "6910.00"), P("11:00:00", "Long", 1, "6910.00"), O("11:05:00", 3, "Sell", 1, 1, "6912.00"), P("11:05:00", "", 0)])
    assert [(p["ts"], p["qty"], p["avg_price"]) for p in told(r.points)][1] == (ct(D, "11:00:00"), 1, 6910.0)
    assert short(trades(*rows(r))) == [plain("long", 1, 6900.0, 6901.0, 3.66), ("long", 1, 6910.0, 6912.0, 9.33, False, False, True)]


@pytest.mark.parametrize("every", [1, 10])
def test_k_a_position_line_every_second_does_not_put_it_off(every):
    beat = [P(hms(9 * 3600 + 1800 + i), "Long", 1, "6900.00") for i in range(0, 120, every)]
    r = read([*beat, O("09:32:00", 9, "Sell", 1, 1, "6910.00"), P("09:32:00", "", 0), *(P(f"09:32:{i:02d}", "", 0) for i in range(1, 30, every))])
    assert [(p["ts"], p["qty"]) for p in r.points] == [(ct(D, "09:30:00"), 1), (ct(D, "09:32:00"), 0)]
    assert short(trades(*rows(r))) == [("long", 1, 6900.0, 6910.0, 49.33, False, False, True)]


def test_l_an_average_that_lands_on_the_tick():
    lines = [O("10:00:00", 7, "Buy", 5, 4, "6900.00"), O("10:00:01", 7, "Buy", 5, 5, "6900.25"), P("10:00:01", "Long", 5, "6900.25"),
             O("10:05:00", 8, "Sell", 5, 5, "6902.00"), P("10:05:00", "", 0)]
    a, b = read(lines, column="average"), read(lines)
    assert a.fills[1]["price"] == 6901.25 and short(trades(*rows(a))) == [plain("long", 5, 6900.25, 6902.0, 37.05)] and a.checks == {A: [1, 0]}
    assert b.fills[1]["price"] == 6900.25 and short(trades(*rows(b))) == [plain("long", 5, 6900.05, 6902.0, 42.05)] and b.checks == {A: [0, 1]}
    assert a.votes == b.votes == [0, 0]


def test_m_a_vote_for_the_last_price():
    r = read([O("10:00:00", 7, "Buy", 3, 1, "6900.00"), O("10:00:01", 7, "Buy", 3, 3, "6900.25")])
    assert r.votes == [0, 1] and signed(r) == [(1, 6900.0), (2, 6900.25)]


def test_n_a_position_line_alone_shows_after_ten_seconds_and_goes_again():
    r = jl.Reader(ticks=TICKS)
    r.clock = 1_000
    r.line(P("09:00:00", "Long", 1, "6900.00"), D, 1)
    assert r.pending(10_999) == [] and [(p["qty"], p["avg_price"], p["why"]) for p in r.pending(11_000)] == [(1, 6900.0, "position")]
    assert r.pending(11_000) == r.pending(11_000)
    r.clock = 16_000
    for n, x in enumerate([O("09:00:00", 1, "Buy", 1, 1, "6900.00"), O("09:05:00", 2, "Sell", 1, 1, "6904.00"), P("09:05:00", "", 0)], 2):
        r.line(x, D, n)
    assert short(trades(*rows(r))) == [plain("long", 1, 6900.0, 6904.0, 18.66)]


O_DAY1 = [O("09:00:00", 1, "Buy", 1, 1, "6900.00"), P("09:00:00", "Long", 1, "6900.00"), O("10:00:00", 2, "Buy", 1, 1, "6880.00"), P("10:00:00", "Long", 1, "6880.00"),
          O("10:10:00", 3, "Sell", 1, 1, "6884.00"), P("10:10:00", "", 0), O("11:00:00", 4, "Sell", 1, 1, "6890.00"), P("11:00:00", "Short", 1, "6890.00"),
          O("11:10:00", 5, "Buy", 1, 1, "6886.00"), P("11:10:00", "", 0)]
O_DAY2 = [O("09:00:00", 6, "Buy", 1, 1, "6895.00", day=D2), P("09:00:00", "Long", 1, "6895.00", day=D2),
          O("09:20:00", 7, "Sell", 1, 1, "6897.00", day=D2), P("09:20:00", "", 0, day=D2)]


def test_o_an_account_ninjatrader_reports_only_from_the_second_day():
    r = read(O_DAY2, D2, read(O_DAY1))
    fills, points = rows(r)
    a, b = (f["ts"] for f in fills if f["day"] == D2)
    nt = [{**fills[-2], "ts": a + 1200, "exec_id": "n1"}, {**fills[-1], "ts": b + 1200, "exec_id": "n2"}]
    theirs = [{"ts": a - 3_600_000, "qty": 0}, {"ts": a + 1700, "qty": 1}, {"ts": b + 1700, "qty": 0}]
    left = [{**f, "qty": q} for s in (1, -1) for f, q in jl.left_over([f for f in fills if f["side"] == s], [f for f in nt if f["side"] == s], .25)]
    keep = jl.still_count(nt + left, theirs, points)
    assert [p["why"] for p in points] == ["start", "before", "flat", "flat", "flat"]   # (the last is a second before NinjaTrader's exit)
    assert [(p["why"], p["ts"]) for p in keep if p["why"] not in jl.AGREES] == [("before", ct(D, "10:00:00") - 1)] and len(keep) == 4
    base = {"account": A, "symbol": "MES", "contract": C, "avg_price": 6895.0}
    assert short(trades(nt + left, [{**base, **p} for p in theirs] + keep)) == [
        ("long", 1, 6900.0, None, None, False, True, False), plain("long", 1, 6880.0, 6884.0, 18.66), plain("short", 1, 6890.0, 6886.0, 18.66),
        plain("long", 1, 6895.0, 6897.0, 8.66)]


def test_q_a_position_ends_with_its_contract():
    day = "2026-12-17"
    r = read([O("10:00:00", 1, "Buy", 1, 1, "6900.00", sym="MESZ26", day=day), P("10:00:00", "Long", 1, "6900.00", sym="MESZ26", day=day)], day)
    assert told(rows(r, now=ct("2026-12-18", "15:00:00"))[1]) == []
    for x in (r, jl.Reader(ticks=TICKS, left=json.loads(json.dumps(r.left())))):   # also of one that starts the day after
        assert [(p["ts"], p["qty"], p["why"]) for p in x.pending(now=ct("2026-12-19", "09:00:00"))] == [(ct("2026-12-18", "08:30:00"), 0, "expired")]
    assert short(trades(*rows(r, now=ct("2026-12-19", "09:00:00")))) == [("long", 1, 6900.0, None, None, False, True, False)]


def test_a_contracts_end():
    t = lambda c: jl.ends(c)
    assert t("MES 12-26") == t("MES DEC26") == (ct("2026-12-18", "08:30:00"), ct("2026-12-19", "00:00:00"))
    assert t("CL 01-27") == (ct("2027-02-01", "00:00:00"),) * 2 and t("GC 12-26") == (ct("2027-01-01", "00:00:00"),) * 2 and t("odd") is None


# ---- symbols, numbers, reasons ------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("sym, day, dash, name", [
    ("MESZ26", D, "MES 12-26", "MES DEC26"), ("mesz26", D, "MES 12-26", "MES DEC26"), ("MESZ6", D, "MES 12-26", "MES DEC26"),
    ("MESZ9", "2029-06-01", "MES 12-29", "MES DEC29"), ("MESH0", "2029-12-20", "MES 03-30", "MES MAR30"), ("NQ MAR24", "2024-02-01", "NQ 03-24", "NQ MAR24"),
    ("6EH27", D, "6E 03-27", "6E MAR27"), ("M2KZ26", D, "M2K 12-26", "M2K DEC26"), ("GCG26", D, "GC 02-26", "GC FEB26"), ("HGH27", D, "HG 03-27", "HG MAR27")])
def test_contract(sym, day, dash, name):
    root = dash.split()[0]
    assert jl.contract(sym, day) == (root, dash) and jl.contract(sym, day, "MMMYY") == (root, name)


@pytest.mark.parametrize("sym", ["MES", "FUT_EP", "", "ESZ2026", "NQ MRZ24"])
def test_contract_not_known(sym):
    with pytest.raises(jl.Bad, match="symbol not known"):
        jl.contract(sym, D)


def test_numbers():
    r = read([O("09:00:00", 1, "Buy", 1, 1, "6900,25"), O("09:00:01", 2, "Buy", 1, 1, "6,900"), O("09:00:02", 3, "Buy", 2, "1.5", "6900"), O("09:00:03", 4, "Buy", 2, "", "6900"),
              O("09:00:04", 5, "Buy", 2, "a", "6900"), O("09:00:05", 6, "Buy", 2, "99999999999999999999", "6900"), O("09:00:06", 7, "Buy", "1.0", "1.0", "6900.")])
    assert signed(r) == [(1, 6900.25)]
    assert [why for _, _, why, _ in r.bad] == ["price not a number: 6,900", "filled quantity not whole: 1.5", "filled quantity not a number: a",
                                               "filled quantity not a number: 99999999999999999999", "price not a number: 6900."]


def test_the_other_reasons():
    p = P("09:00:00", "Long", 1, "6900.00").split(";")
    r = read([O("09:00:00", "", "Buy", 1, 1, "6900.00"), O("09:00:00", 1, "Buy", 1, 1, "6900.00", acct=""), ";".join(p[:7]), P("09:00:00", "Up", 1, "6900.00"),
              P("09:00:00", "Long", "x", "6900.00"), P("09:00:00", "Long", "1.5", "6900.00"), P("09:00:00", "Long", 1, "abc"), P("09:00:00", "", 0, acct=""),
              O("25:00:00", 1, "Buy", 1, 1, "6900.00"), O("09:00:00", 1, "", 1, 1, "6900.00")])
    assert [why for _, _, why, _ in r.bad] == [
        "no order id or account", "no order id or account", "a position line of 7 columns (9 expected)", "position side not known: Up", "position not a number: x",
        "position not whole: 1.5", "average price not a number: abc", "no account", "time not known: 2026-12-22 25:00:00", "side not known: (empty)"]
    assert not r.fills and not r.points


def test_what_is_skipped_with_no_word():
    r = read(["Time;Event;Id;Account", "", "   ", ";;;", O("09:00:00", 1, "Buy", 1, 1, "6900.00")])
    assert len(r.fills) == 1 and not r.bad and not r.other
    assert read(["\ufeff" + O("09:00:00", 1, "Buy", 1, 1, "6900.00")]).fills   # a mark at the file's start


def test_sides_and_words_in_any_case():
    r = read([O(f"09:00:0{i}", i, s, 1, 1, "6900.00") for i, s in enumerate(("buy", "SELL", "Sell Short", "SellShort"))])
    assert [f["side"] for f in r.fills] == [1, -1, -1, -1]
    assert read([P("09:00:00", "short", 2, "6900.00")]).said[(A, C)][1] == -2 and read([P("09:00:00", "", -2, "6900.00")]).said[(A, C)][1] == -2


def test_a_name_is_made_plain():
    r = read([O("09:00:00", "a<b>", "Buy", 1, 1, "6900.00", acct="<img src=x onerror=alert(1)>" + "x" * 100)])
    assert "<" not in r.fills[0]["account"] and len(r.fills[0]["account"]) == 80 and r.fills[0]["order_id"] == "a_b_"


# ---- orders -------------------------------------------------------------------------------------------------------------------
def test_another_month_under_one_id_is_another_order():
    lines = [O("09:00:00", 5, "Buy", 1, 1, "6900.00", sym="MESZ26"), O("09:01:00", 5, "Buy", 1, 1, "6950.00")]
    r = read(lines + lines)
    assert [(f["contract"], f["exec_id"]) for f in r.fills] == [("MES 12-26", "jig:2026-12-22:5:1"), (C, "jig:2026-12-22:5:1~2")]
    assert r.repeats == 2


def test_filled_over_two_days_and_a_quantity_changed():
    r = read([O("23:59:00", 5, "Buy", 3, 1, "6900.00")])
    read([O("00:05:00", 5, "Buy", 3, 3, "6900.00", day=D2), O("00:06:00", 6, "Sell", 1, 1, "6901.00", day=D2), O("00:07:00", 6, "Sell", 2, 2, "6901.00", day=D2)], D2, r)
    assert signed(r) == [(1, 6900.0), (2, 6900.0), (-1, 6901.0), (-1, 6901.0)] and r.fills[1]["exec_id"] == "jig:2026-12-23:5:3"


def test_the_first_trade_of_a_contract_says_where_it_was_flat():
    """The journal goes back to the last known flat before a period, and a week without one. So each contract has one before its
    first fills once a position line agrees with them, from flat; once, whatever is read after, and by whatever reader."""
    trip = lambda day, sym, i: [P("09:00:00", "Long", 1, "6900.00", sym=sym, day=day), O("09:00:01", f"b{i}", "Buy", 1, 1, "6900.00", sym=sym, day=day),
                                P("09:10:00", "Long", 0, "6900.00", sym=sym, day=day), O("09:10:01", f"s{i}", "Sell", 1, 1, "6901.00", sym=sym, day=day)]
    r = read([*trip(D, "MESH27", 1), *trip(D, "ESH27", 2)])
    first = ct(D, "09:00:01") - 1
    assert [(p["contract"], p["ts"], p["qty"], p["avg_price"]) for p in r.points if p["why"] == "start"] == [(C, first, 0, 0.0), ("ES 03-27", first, 0, 0.0)]
    r.fresh(D2)
    assert [p["why"] for p in read(trip(D2, "MESH27", 3), D2, r).points] == ["flat"]
    before = read(trip(D, "MESH27", 1))   # one that starts the day after asks for it
    now = jl.Reader(ticks=TICKS, before=Kept(before.fills, before.points), left=before.left())
    assert [(p["contract"], p["why"]) for p in read([*trip(D2, "MESH27", 3), *trip(D2, "MNQH27", 4)], D2, now).points] == [(C, "flat"), ("MNQ 03-27", "start"), ("MNQ 03-27", "flat")]
    buy = O("09:00:00", 1, "Buy", 2, 2, "6900.00")
    assert read([buy]).points == [] and [p["why"] for p in read([buy, P("09:00:00", "Long", 2)]).points] == ["start"]   # not before it is confirmed
    late = read([buy, O("09:30:00", 2, "Sell", 1, 1, "6901.00"), O("08:00:00", 3, "Buy", 1, 1, "6890.00"), P("09:31:00", "Long", 2, "6895.00")])
    assert [(p["ts"], p["why"]) for p in late.points] == [(ct(D, "08:00:00") - 1, "start")]   # before the earliest, a line with an older time too
    assert [p["why"] for p in read([P("08:00:00", "Long", 1, "6900.00"), O("08:30:00", 1, "Sell", 1, 1, "6901.00"), P("08:30:00", "", 0)]).points] == ["position", "flat"]   # held before
    bare = read([P("08:00:00", "Long", 2), P("08:01:00", "Long", 2), O("08:30:00", 1, "Sell", 2, 2, "6901.00"), P("08:30:00", "", 0)])
    assert [p["why"] for p in bare.points] == ["flat"] and bare.bad   # held at no known price: it was not flat before that sale


def test_a_long_log_without_position_lines_does_not_grow_what_is_left():
    r = jl.Reader(ticks=TICKS)
    for i in range(1000):
        r.line(O(hms(3600 + i * 10), i, "Sell" if i % 2 else "Buy", 1, 1, "6900.00"), D, i + 1)
        assert not r.left() or len(r.left()[0][4]) <= jl.SINCE_MAX + 2


# ---- times --------------------------------------------------------------------------------------------------------------------
def test_times():
    at = lambda lines: [f["ts"] - ct(D, "09:00:00") for f in read(lines).fills]
    buy = lambda t, i: O(t, i, "Buy", 1, 1, "6900.00")
    assert at([buy("09:00:00", 1), buy("09:00:00", 2), buy("09:00:00", 3)]) == [0, 1, 2]
    assert at([buy("09:00:00.250", 1), buy("09:00:00,2505", 2), buy("09:00:00.5", 3)]) == [250, 251, 500]
    assert at([buy("09:00:05", 1), buy("09:00:04", 2), buy("09:00:06", 3)]) == [5000, 5001, 6000]          # a second back: the file's order
    assert at([buy("10:00:00", 1), buy("09:00:00", 2), buy("09:00:00", 3)]) == [3_600_000, 0, 1]             # an hour back: its own time
    assert read([buy("09:00:00", 1)], zone="America/New_York").fills[0]["ts"] == ct(D, "08:00:00")


# ---- positions -----------------------------------------------------------------------------------------------------------------
ENTRY = [O("09:00:00", 1, "Buy", 1, 1, "6900.00"), P("09:00:00", "Long", 1, "6900.00")]


def test_put_right_after_five_seconds():
    """Flat is said and the exit is not in the log: 4.999 s later the line may still come, 5 s later it is missing."""
    late = lambda t: read([*ENTRY, P("09:10:00", "", 0), O(t, 2, "Sell", 1, 1, "6904.00")])
    assert [p["why"] for p in late("09:10:04.999").points] == ["start", "flat"] and short(trades(*rows(late("09:10:04.999")))) == [plain("long", 1, 6900.0, 6904.0, 18.66)]
    r = late("09:10:05.000")
    assert [(p["ts"], p["why"]) for p in told(r.points)] == [(ct(D, "09:10:00"), "position")]
    assert short(trades(*rows(r))) == [("long", 1, 6900.0, None, None, False, True, False), ("short", 1, 6904.0, None, None, True, False, False)]
    every = read([*ENTRY, *(P(f"09:10:{i:02d}", "", 0) for i in range(6))])
    assert [(p["ts"], p["why"]) for p in told(every.points)] == [(ct(D, "09:10:00"), "position")]


def test_another_quantity_starts_the_clock_again():
    r = read([*ENTRY, P("09:10:00", "Long", 3, "6900.00"), P("09:10:04", "Long", 2, "6900.00"), P("09:10:06", "Long", 2, "6901.00")])
    assert not told(r.points) and r.said[(A, C)][:3] == (ct(D, "09:10:04"), 2, 6901.0)
    r.line(P("09:10:09", "Long", 2, "6901.00"), D, 6)
    assert [(p["ts"], p["qty"], p["avg_price"]) for p in told(r.points)] == [(ct(D, "09:10:04"), 2, 6901.0)]


def test_two_positions_of_one_second_each_have_a_time():
    """Flat, and in again within the second by an order the log does not have."""
    r = read([*ENTRY, O("09:10:00", 2, "Sell", 1, 1, "6904.00"), P("09:10:00", "", 0), P("09:10:00", "Long", 2, "6903.00"), P("09:20:00", "", 0)])
    assert [(p["ts"] - ct(D, "09:10:00"), p["qty"]) for p in told(r.points)] == [(0, 0), (1, 2)]
    assert short(trades(*rows(r)))[1][:3] == ("long", 2, 6903.0)


def test_a_position_without_its_average_price():
    r = read([P("09:00:00", "Long", 2), P("09:00:10", "Long", 2)])
    assert not r.points and [x[:3] for x in r.bad] == [(D, 1, "position +2 with no average price")] and r.pos[(A, C)] == 2
    assert read([P("09:00:00", "Long", 2)]).pending() == []


def test_pending_changes_nothing():
    lines = [*ENTRY, P("09:10:00", "", 0), P("09:10:03", "", 0), O("09:10:00", 2, "Sell", 1, 1, "6904.00"), O("10:00:00", 3, "Buy", 1, 1, "6890.00")]
    a, b = read(lines), jl.Reader(ticks=TICKS)
    for n, x in enumerate(lines, 1):
        b.line(x, D, n)
        b.pending()
        b.pending(now=1 << 50)
        b.left()
    assert rows(a) == rows(b) and a.left() == b.left()


# ---- held before the logs begin (or while Jigsaw was closed), and closed in them ------------------------------------------------
# Lines as Jigsaw writes them, a made-up trade: a short 3 from 6950.50 sold the day before is bought back at 6941.75, the position line
# (0 left, of a short at 6950.50) just before the fill's; the fill is written twice; then an order placed and cancelled.
SHAPE = (Path(__file__).parent / "jigsaw_shape.csv").read_text().splitlines()
SHAPE_DAY, SHORT_3 = "2026-12-17", ("short", 3, 6950.5, 6941.75, 129.24, False, False, True)   # (one side's commission: 131.25 - 2.01)


def test_the_logs_shape_alone_is_the_close_of_a_short():
    r = read(SHAPE, SHAPE_DAY)
    fills, points = rows(r)
    assert signed(r) == [(3, 6941.75)] and r.repeats == 1 and not r.bad and r.other == {"Order Create": 2, "Order Cancel": 1}
    assert [(p["ts"] - fills[0]["ts"], p["qty"], p["avg_price"], p["why"]) for p in points] == [(-1, -3, 6950.5, "held"), (0, 0, 0.0, "flat")]
    got = trades(fills, points)
    assert short(got) == [SHORT_3] and got[0]["key"].startswith("pos:")


def test_the_logs_shape_and_the_days_around_it():
    eve = [P("14:00:00.000", "Short", 3, "6950.5", day="2026-12-16"), O("14:00:00.033", "a0", "Sell", 3, 3, "6950.5", day="2026-12-16")]
    eve = [x.replace(A, "100001@Clearing") for x in eve]
    r = read(SHAPE, SHAPE_DAY, read(eve, "2026-12-16"))   # with the day before it: nothing to put right
    assert [p["why"] for p in rows(r)[1]] == ["start", "flat"] and short(trades(*rows(r))) == [plain("short", 3, 6950.5, 6941.75, 127.23)]
    after = [P("09:00:00.000", "Long", 5, "7000"), O("09:00:00.033", "b1", "Buy", 5, 5, "7000"), P("09:10:00.000", "Long", 0, "7000"), O("09:10:00.033", "s1", "Sell", 5, 5, "7001")]
    for quick in (False, True):   # the next trade the next day, or 3 s after
        xs = [x.replace(A, "100001@Clearing") for x in after]
        if quick:
            xs = [x.replace(f"{D} 09:00:00.0", f"{SHAPE_DAY} 10:12:08.0").replace(f"{D} 09:10", f"{SHAPE_DAY} 10:25") for x in xs]
        r = read(xs, SHAPE_DAY if quick else D, read(SHAPE, SHAPE_DAY))
        assert short(trades(*rows(r))) == [SHORT_3, plain("long", 5, 7000.0, 7001.0, 18.30)], quick
    left = json.loads(json.dumps(read(SHAPE, SHAPE_DAY).left()))   # and one that starts the day after
    r = read([x.replace(A, "100001@Clearing") for x in after], D, jl.Reader(ticks=TICKS, left=left))
    assert [p["why"] for p in r.points] == ["held", "flat", "flat"] and not r.bad


FLAT = P("09:00:00.000", "Long", 0, "6959")


@pytest.mark.parametrize("lines", [
    [FLAT, P("09:00:02.000", "Short", 2, "6960"), O("09:00:02.033", 1, "Sell", 2, 2, "6960")],                     # its own position line first
    [FLAT, O("09:00:02.000", 1, "Sell", 2, 2, "6960"), P("09:00:02.033", "Short", 2, "6960")],                     # or after it
    [FLAT, O("09:00:02.000", 1, "Buy", 2, 2, "6960")], [P("09:00:00.000", "", 0), O("09:00:02.000", 1, "Sell", 2, 2, "6960")],
    [P("09:00:00.000", "Long", 0, "0"), O("09:00:02.000", 1, "Sell", 2, 2, "6960")], [FLAT, O("09:00:05.000", 1, "Sell", 2, 2, "6960")]])
def test_a_real_entry_after_a_flat_line_is_no_close(lines):
    r = read(lines)
    assert told(rows(r)[1]) == [] and [(t["qty"], t["entry"], t["open"], t["from_position"]) for t in trades(*rows(r))] == [(2, 6960.0, True, False)]


def test_a_flat_line_written_again_after_its_fill_is_no_close():
    """The fill first, its position line twice, then short within the 5 s with no position line of its own."""
    r = read([O("09:00:00", 1, "Buy", 1, 1, "6959"), P("09:00:00", "Long", 1, "6959"), O("09:01:00", 2, "Sell", 1, 1, "6960"), P("09:01:00", "Long", 0, "6959"),
              P("09:01:01", "Long", 0, "6959"), O("09:01:03", 3, "Sell", 1, 1, "6961")])
    assert [p["why"] for p in rows(r)[1]] == ["start", "flat"] and [t["side"] for t in trades(*rows(r))] == ["long", "short"]


@pytest.mark.parametrize("lines", [
    [FLAT, O("09:00:00.033", 1, "Sell", 5, 2, "6965"), O("09:00:00.040", 1, "Sell", 5, 5, "6965")],                 # one line for both
    [P("09:00:00.000", "Long", 3, "6959"), O("09:00:00.033", 1, "Sell", 5, 2, "6965"), P("09:00:00.036", "Long", 0, "6959"), O("09:00:00.066", 1, "Sell", 5, 5, "6965")],
    [P("09:00:00.000", "Long", 3, "6959"), P("09:00:00.001", "Long", 0, "6959"), O("09:00:00.033", 1, "Sell", 5, 2, "6965"), O("09:00:00.034", 1, "Sell", 5, 5, "6965")],
    [P("09:00:00.000", "Long", 3, "6959"), O("09:00:00.033", 1, "Sell", 2, 2, "6965"), FLAT.replace("09:00:00", "09:20:00"), O("09:20:00.033", 2, "Sell", 3, 3, "6965")],
    [O("09:00:00.000", 1, "Sell", 2, 2, "6965"), P("09:00:00.033", "Long", 3, "6959"), O("09:20:00.000", 2, "Sell", 3, 3, "6965"), FLAT.replace("09:00:00", "09:20:01")]])
def test_part_fills_of_what_was_held_are_put_right_once(lines):
    r = read(lines)
    fills, points = rows(r)
    assert [(p["qty"], p["avg_price"], p["why"]) for p in points] == [(5, 6959.0, "held"), (0, 0.0, "flat")] and points[0]["ts"] == fills[0]["ts"] - 1
    assert short(trades(fills, points)) == [("long", 5, 6959.0, 6965.0, 146.65, False, False, True)]


def test_added_to_what_was_held():
    """Long 5 from 6959, 2 more at 6966: the log says long 7 at 6961. Before the 2 it was 5 at 6959."""
    r = read([P("09:00:00.000", "Long", 7, "6961"), O("09:00:00.033", 1, "Buy", 2, 2, "6966"), P("09:20:00.000", "Long", 0, "6961"), O("09:20:00.033", 2, "Sell", 7, 7, "6965")])
    assert [(p["qty"], p["avg_price"], p["why"]) for p in r.points] == [(5, 6959.0, "held"), (0, 0.0, "flat")]
    assert short(trades(*rows(r))) == [("long", 7, 6961.0, 6965.0, 133.97, False, False, True)]


LONG_6959 = [P("09:00:00.000", "Long", 5, "6959"), O("09:00:00.033", "b1", "Buy", 5, 5, "6959")]
OTHER = (D, 3, "it says this position was bought at 7000, the lines before it say 6959")


@pytest.mark.parametrize("lines, notes", [
    ([P("14:00:00.000", "Long", 0, "7000"), O("14:00:00.033", "s1", "Sell", 5, 5, "7010")], [OTHER]),                                       # all of it closed
    ([O("14:00:00.000", "s1", "Sell", 5, 5, "7010"), P("14:00:00.033", "Long", 0, "7000")], [(D, 4, OTHER[2])]),
    ([P("14:00:00.000", "Long", 3, "7000"), P("14:00:00.001", "Long", 0, "7000"), O("14:00:00.033", "s1", "Sell", 5, 2, "7010"), O("14:00:00.034", "s1", "Sell", 5, 5, "7010")],
     [(D, 4, OTHER[2])]),
    ([P("14:00:00.000", "Long", 3, "7000"), O("14:00:00.033", "s1", "Sell", 2, 2, "7010"), P("14:10:00.000", "Long", 0, "7000"), O("14:10:00.033", "s2", "Sell", 3, 3, "7011")],
     [OTHER]),                                                                                                                             # in parts: said once
    ([P("14:00:00.000", "Long", 5, "7000"), P("14:10:00.000", "Long", 0, "7000"), O("14:10:00.033", "s1", "Sell", 5, 5, "7010")], [OTHER]),   # still held, nothing done
    ([P("14:00:00.000", "Long", 0, "6959.25"), O("14:00:00.033", "s1", "Sell", 5, 5, "7010")], []),                                         # a tick: rounded
    ([P("14:00:00.000", "Long", 0, ""), O("14:00:00.033", "s1", "Sell", 5, 5, "7010")], []), ([P("14:00:00.000", "", 0), O("14:00:00.033", "s1", "Sell", 5, 5, "7010")], [])])
def test_a_line_of_another_position_of_the_same_size_is_said(lines, notes):
    """Long 5 from 6959; its stop and a new buy of 5 at 7000 are not in the log. The contracts agree, the average entry does not."""
    r = read(LONG_6959 + lines)
    assert [x[:3] for x in r.bad] == notes
    fresh = jl.Reader(ticks=TICKS, before=Kept(*rows(read(LONG_6959))), left=json.loads(json.dumps(read(LONG_6959).left())))   # one that starts the day after
    assert [x[2] for x in read([x.replace(D, D2) for x in lines], D2, fresh).bad] == [x[2] for x in notes]


def test_a_short_of_the_same_size_is_said_too():
    r = read([x.replace("Long", "Short").replace("Buy", "Sell") for x in LONG_6959] + [P("14:00:00.000", "Short", 0, "6900"), O("14:00:00.033", "s1", "Buy", 5, 5, "6890")])
    assert [x[2] for x in r.bad] == ["it says this position was sold at 6900, the lines before it say 6959"]


@pytest.mark.parametrize("average", ["cost", "first in, first out", "all entries"])
def test_the_average_of_a_position_closed_in_parts_is_no_other_position(average):
    """2 at 6900, 2 more at 6910, 2 sold, 1 more at 6920, then the rest: whatever the program calls the average of what is left."""
    after = {"cost": ("6905", "6910", "6910"), "first in, first out": ("6910", "6913.3333", "6913.3333"), "all entries": ("6905", "6908", "6908")}[average]
    line = lambda t, side, q, px, held, avg: [P(f"{t}.000", "Long", held, avg), O(f"{t}.033", t, side, q, q, px)]
    r = read([*line("09:00:00", "Buy", 2, "6900", 2, "6900"), *line("09:10:00", "Buy", 2, "6910", 4, "6905"), *line("09:20:00", "Sell", 2, "6915", 2, after[0]),
              *line("09:30:00", "Buy", 1, "6920", 3, after[1]), *line("09:40:00", "Sell", 3, "6925", 0, after[2])])
    assert not r.bad and [p["why"] for p in rows(r)[1]] == ["start", "flat"]


def test_a_position_known_from_its_line_and_closed_in_parts_is_no_other_position():
    """Held before the logs begin, its entries not known: the average of what is left may be any."""
    r = read([P("09:00:00.000", "Long", 3, "6959"), O("09:00:00.033", 1, "Sell", 2, 2, "6965"), P("09:10:00.000", "Long", 1, "6962"), O("09:10:00.033", 2, "Sell", 2, 2, "6966"),
              P("09:20:00.000", "Long", 0, "6962"), O("09:20:00.033", 3, "Sell", 1, 1, "6967")])
    assert not r.bad and [(p["qty"], p["why"]) for p in rows(r)[1]] == [(5, "held"), (0, "flat")]


def test_a_close_over_midnight():
    """The flat line is the day's last, its fill the next file's first, also for a reader that starts there."""
    sale = [O("00:00:00.020", 1, "Sell", 5, 5, "6965.00", day=D2)]
    first = read([P("23:59:59.990", "Long", 0, "6959")])
    left = json.loads(json.dumps(first.left()))
    assert len(left) == 1 and read([FLAT]).left() == []   # (kept only where it can matter)
    for r in (read(sale, D2, first), read(sale, D2, jl.Reader(ticks=TICKS, left=left))):
        assert short(trades(*rows(r))) == [("long", 5, 6959.0, 6965.0, 146.65, False, False, True)] and r.left()[0][2] == -5


def test_logs_that_begin_in_the_middle_give_the_true_trades():
    for seed in range(200):
        r = random.Random(seed)
        lines, want = midway(r, seed % 4 and r.randrange(1, 12))
        rd = read(lines)
        got = trades(*rows(rd))
        assert not any(t["unseen_exit"] for t in got) and not rd.bad, seed
        assert [(1 if t["side"] == "long" else -1, t["traded"]) for t in got if not t["open"]] == [w[:2] for w in want], seed
        assert [t["gross"] for t in got if not t["open"]] == pytest.approx([w[2] for w in want], abs=.05), seed
        assert seed % 4 or not any(p["why"] not in jl.AGREES for p in rd.points)


def test_a_time_far_from_the_files_day():
    r = read([O("23:59:59", 1, "Buy", 1, 1, "6900.00", day="9999-12-31"), O("09:00:00", 2, "Buy", 1, 1, "6900.00", day="2025-12-22"), O("17:30:00", 3, "Buy", 1, 1, "6900.00", day="2026-12-21")])
    assert [why for _, _, why, _ in r.bad] == ["a time far from its file's day: 9999-12-31 23:59:59", "a time far from its file's day: 2025-12-22 09:00:00"] and len(r.fills) == 1


# ---- a last line without its line end -------------------------------------------------------------------------------------------
def test_a_last_line_without_its_line_end():
    order, pos = O("09:10:00", 2, "Sell", 1, 1, "6904.00"), P("09:10:00", "Long", 1, "6900.00")
    cut = lambda x, n: ";".join(x.split(";")[:n])
    whole = jl.Reader.whole
    assert whole(order) and whole(cut(order, 17) + ";") and not whole(cut(order, 17)) and not whole(cut(order, 16))
    assert not whole(cut(pos, 14)) and whole(cut(pos, 14) + ";") and not whole("") and not whole("2026-12-22 09:00:00")
    r = read(ENTRY)
    r.line(order, D, 3, early=True)
    had = json.dumps([r.fills, r.points, r.left()])
    assert len(r.fills) == 2
    r.line(order, D, 3)
    assert json.dumps([r.fills, r.points, r.left()]) == had and r.repeats == 0
    r.line(order, D, 4)
    assert r.repeats == 1
    r.line("junk;Order Status" + ";" * 20, D, 5, early=True)
    assert not r.bad
    r.line("junk;Order Status" + ";" * 20, D, 5)
    assert len(r.bad) == 1


# ---- the price column -----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["last", "average", "average2"])
def test_the_price_column_is_found_from_the_log(kind):
    for seed in range(10):
        log = column_log(random.Random(seed), kind)
        found = jl.finding([read([x for x, _ in log]).votes])
        assert found == kind.rstrip("2")
        assert [f["price"] for f in read([x for x, _ in log], column=found).fills] == [px for _, px in log]


def test_one_odd_price_does_not_turn_the_finding():
    lines = [x for i in range(20) for x in (O(hms(36000 + i * 10), i, "Buy", 3, 1, "6900.00"), O(hms(36001 + i * 10), i, "Buy", 3, 3, "6900.25"))]
    odd = [O("12:00:00", 99, "Buy", 2, 1, "6900.00"), O("12:00:01", 99, "Buy", 2, 2, "6900.125")]
    r = read(lines + odd)
    assert r.votes == [1, 20] and jl.finding([r.votes]) == "last" and jl.finding([]) == "last" and jl.finding([[1, 0], [0, 1]]) == "last"


def test_no_tick_known_takes_the_line_as_it_stands():
    r = jl.Reader(ticks={}, column="average")
    for n, x in enumerate([O("10:00:00", 7, "Buy", 2, 1, "6900.00"), O("10:00:00", 7, "Buy", 2, 2, "6900.125")], 1):
        r.line(x, D, n)
    assert signed(r) == [(1, 6900.0), (1, 6900.125)] and r.votes == [0, 0]


# ---- random days and weeks -----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("beat", [False, True])
def test_random_days_give_the_true_trades(beat):
    for seed in range(150):
        r = random.Random(seed)
        lines, truth = day_of(r)
        rd = read(beaten(r, lines) if beat else lines)
        want = trades([{"account": A, "symbol": "MES", "contract": C, "ts": i, "price": px, "qty": abs(q), "side": 1 if q > 0 else -1, "exec_id": f"{i:06d}"}
                       for i, (q, px) in enumerate(truth)])
        clean = lambda ts: [(*x[:2], round(x[2], 6), x[3] and round(x[3], 6), *x[4:]) for x in short(ts)]
        assert not rd.bad and clean(trades(*rows(rd))) == clean(want), seed


class Kept(jl.Before):
    """The rows of the days before, as jigsaw.py asks its table for them."""
    def __init__(self, fills, points):
        self.fills, self.points = fills, points

    def order(self, account, order_id, con, side):
        fs = [f for f in self.fills if (f["account"], f["order_id"], f["contract"], f["side"]) == (account, order_id, con, side)]
        return [max(f["cum"] for f in fs), sum(f["qty"] * f["price"] for f in fs), min(f["day"] for f in fs)] if fs else None

    def last(self, account, con):
        return max((x["ts"] for x in self.fills + self.points if (x["account"], x["contract"]) == (account, con)), default=0)

    def taken(self, account, con, ts, point=False):
        return any((x["account"], x["contract"], x["ts"]) == (account, con, ts) for x in ([] if point else self.fills) + self.points)

    def known(self, account, con):
        return any((p["account"], p["contract"]) == (account, con) for p in self.points)


def test_a_week_read_in_pieces_with_restarts_is_one_straight_reading():
    """Written in random pieces, also cut inside a line; the reader starts again at random from the newest day's beginning,
    with left() and the rows of the days before it."""
    waiting = 0
    for seed in range(60):
        r = random.Random(seed)
        week = week_of(r)
        straight, left = jl.Reader(ticks=TICKS), {}
        by_day = {}
        for day, lines in week.items():
            straight.fresh(day)
            read(lines, day, straight)
            by_day[day], left[day] = (straight.fills, straight.points), json.dumps(straight.left())
        rd, days, kept = jl.Reader(ticks=TICKS), list(week), {}
        for i, day in enumerate(days):
            rd.fresh(day)
            text, at, n, have = "\n".join(week[day]) + "\n", 0, 0, 0
            while have < len(text):
                have = min(len(text), have + r.choice((3, 40, 140, 400, 2000)))
                if r.random() < .06:   # the server starts again
                    before = [kept[d] for d in days[:i]]
                    rd = jl.Reader(ticks=TICKS, before=Kept([f for x in before for f in x[0]], [p for x in before for p in x[1]]), left=json.loads(left[days[i - 1]]) if i else ())
                    rd.fresh(day)
                    at = n = 0
                end = text.rfind("\n", 0, have) + 1
                for x in text[at:end].splitlines():
                    n += 1
                    rd.line(x, day, n)
                at = max(at, end)
                waiting += bool(rd.pending())
                if have == len(text) or r.random() < .1:
                    now = jl.Reader(ticks=TICKS, before=Kept([f for d in days[:i] for f in kept[d][0]], [p for d in days[:i] for p in kept[d][1]]),
                                    left=json.loads(left[days[i - 1]]) if i else ())
                    now.fresh(day)
                    read(text[:end].splitlines(), day, now)
                    assert (now.fills, now.points, now.pending()) == (rd.fills, rd.points, rd.pending()), (seed, day)
            kept[day] = (rd.fills, rd.points)
            assert kept[day] == by_day[day] and json.dumps(rd.left()) == left[day], (seed, day)
    assert waiting > 50


# ---- an account NinjaTrader reports too ------------------------------------------------------------------------------------------
def test_names():
    assert jl.same_name("Sim101", "SIM101") and jl.same_name("1234567@X", "1234567") and jl.same_name("X-1234567", "1234567")
    assert not jl.same_name("91234567@X", "1234567") and not jl.same_name("1234567a@X", "1234567") and not jl.same_name("SIM-101", "Sim101")
    assert not jl.same_name("Live@X", "Live") and not jl.same_name("A1234@X", "A123") and not jl.same_name("Trader@X", "Trader")
    assert all(jl.simulated(x) for x in ("SIM-1", "Sim101", "myDemo", "Paper 2", "Replay@X")) and not jl.simulated(A) and not jl.simulated("LIVE-1@Broker")


def test_the_same_fill_in_both():
    T = 1_760_000_000_000
    f = lambda dt, qty, px: {"ts": T + dt, "qty": qty, "price": px}
    left = lambda ours, theirs: [(x["ts"] - T, x["price"], q) for x, q in jl.left_over(ours, theirs, .25)]
    assert left([f(0, 2, 6900.0)], [f(1200, 1, 6900.0), f(1210, 1, 6900.0)]) == []
    assert left([f(0, 2, 6900.125)], [f(300, 1, 6900.0), f(310, 1, 6900.25)]) == []                       # an average of two prices
    assert left([f(0, 1, 6900.0), f(60_000, 1, 6901.0)], [f(200, 1, 6900.0)]) == [(60_000, 6901.0, 1)]    # NinjaTrader was off
    assert left([f(0, 1, 6900.0)], [f(200, 1, 6900.5)]) == [(0, 6900.0, 1)]
    assert left([f(0, 1, 6900.0), f(3000, 1, 6900.0)], [f(3100, 1, 6900.0)]) == [(0, 6900.0, 1)]          # the nearest in time is the pair
    assert left([f(0, 1, 6900.0)], [f(5001, 1, 6900.0)]) == [(0, 6900.0, 1)] and left([f(0, 3, 6900.0)], [f(0, 1, 6900.0)]) == [(0, 6900.0, 2)]


def test_an_order_of_two_prices_that_jigsaw_writes_as_one_line():
    """The average of the parts, or the last one's price: none of it is counted twice, whatever the parts."""
    T = 1_760_000_000_000
    f = lambda dt, qty, px, order=0: {"ts": T + dt, "qty": qty, "price": px, "order_id": str(order)}
    for a in range(1, 6):
        for b in range(1, 6):
            for step in (.25, .5, 1.0):
                theirs, avg = [f(400, a, 6900.0, 1), f(410, b, 6900.0 + step, 1)], round(6900 + step * b / (a + b), 4)
                for price in (avg, 6900.0 + step):
                    assert jl.left_over([f(0, a + b, price)], theirs, .25) == [], (a, b, step, price)
                    other = [*theirs, f(900, a + b, 6900.0, 2)]   # another order beside it
                    assert jl.left_over([f(0, a + b, price), f(500, a + b, 6900.0)], other, .25) == [], (a, b, step, price)
                    late = f(4000, 2, price)   # one NinjaTrader did not see: only it is left
                    assert jl.left_over([f(0, a + b, price), late], theirs, .25) == [(late, 2)], (a, b, step, price)
    parts = [f(100, 2, 6900.0, 1), f(105, 1, 6900.25, 2), f(110, 3, 6900.25, 1)]   # two orders filled at once
    assert jl.left_over([f(0, 5, 6900.15), f(1, 1, 6900.25)], parts, .25) == []


def test_clocks_seconds_apart_and_equal_fills_close_together():
    T, r = 1_760_000_000_000, random.Random(5)
    f = lambda dt, qty=1, px=6900.0: {"ts": T + dt, "qty": qty, "price": px}
    for apart in (500, 2000, 3000, 4000):
        for ahead in (1, -1):
            for gap in (900, 2000, 3500, 5000):
                assert jl.left_over([f(0), f(gap)], [f(ahead * apart), f(ahead * apart + gap)], .25) == [], (apart, ahead, gap)
            for _ in range(60):
                at, xs = 0, []
                for _ in range(8):
                    at += r.randrange(400, 6000)
                    xs.append((at, r.randrange(1, 3), 6900 + r.randrange(2) * .25))
                gone = r.randrange(8)   # the fill NinjaTrader did not see: as many contracts are left, of that price
                assert jl.left_over([f(*x) for x in xs], [f(x[0] + ahead * apart, *x[1:]) for x in xs], .25) == []
                left = jl.left_over([f(*x) for x in xs], [f(x[0] + ahead * apart, *x[1:]) for i, x in enumerate(xs) if i != gone], .25)
                assert sum(q for _, q in left) == xs[gone][1] and {x["price"] for x, _ in left} == {xs[gone][2]}


def test_points_that_only_differ_by_the_clocks_are_left_out():
    f = lambda ts, q: {"ts": ts, "side": 1 if q > 0 else -1, "qty": abs(q)}
    flat = {"ts": 100_000, "qty": 0}
    assert jl.still_count([f(1_000, 1), f(101_500, -1)], [], [flat]) == []        # NinjaTrader's exit 1.5 s after Jigsaw's flat
    assert jl.still_count([f(1_000, 1), f(105_001, -1)], [], [flat]) == [flat]
    assert jl.still_count([f(1_000, 1)], [{"ts": 98_000, "qty": 2}], [flat]) == jl.still_count([f(1_000, 1)], [], [flat]) == [flat]
    held = {"ts": 100_000, "qty": 1}
    assert jl.still_count([f(1_000, 1)], [], [held]) == []
    # flat for both at that very time: it stays, or a trade held for long has no beginning (from_flat goes back to it)
    assert jl.still_count([f(1_000, 1), f(100_000, -1)], [], [flat]) == [flat] == jl.still_count([f(1_000, 1)], [{"ts": 98_000, "qty": 0}], [flat])


def _both(r: random.Random):
    """A random run of trades reported by two programs, each of them off at times and never both: the truth [(ms, signed,
    price)], Jigsaw's lines, NinjaTrader's fills and positions."""
    truth, log, nt, pts = [], [], [], []
    t, pos, average, jig_off, nt_off = 3_600_000, 0, 0.0, False, r.random() < .3
    for i in range(r.randrange(6, 40)):
        t += r.choice((8, 30, 300, 1500)) * 1000
        if r.random() < .15:
            nt_off = not nt_off and not jig_off
            if not nt_off:   # it connects: the position it finds
                pts.append((t - 3000, pos, average))
        if r.random() < .12:
            jig_off = not jig_off and not nt_off
        side, q = r.choice((1, -1)), r.randrange(1, 4)
        if pos and r.random() < .6:
            side, q = (-1 if pos > 0 else 1), abs(pos)
        price, old = 6900 + r.randrange(-40, 40) * .25, pos
        pos += side * q
        average = price if old == 0 or old * pos < 0 else (average * abs(old) + price * q) / abs(pos) if old * side > 0 else average
        truth.append((t, side * q, price))
        if not jig_off:
            log += [O(hms(t // 1000), f"o{i}", "Buy" if side > 0 else "Sell", q, q, price), P(hms(t // 1000), "Long" if pos > 0 else "Short" if pos else "", abs(pos), round(average, 4) if pos else "")]
        if not nt_off:
            at = t + r.randrange(-1500, 1500)
            nt.append((at, side, q, price, i))
            pts.append((at + r.randrange(0, 900), pos, average))
    return truth, log, nt, pts


def test_a_linked_account_has_the_true_trades_when_one_of_the_two_saw_each_fill():
    zero = ct(D, "00:00:00")
    base = {"account": A, "symbol": "MES", "contract": C}
    for seed in range(200):
        truth, log, nt, pts = _both(random.Random(seed))
        fills, points = rows(read(log))
        theirs = [{**base, "ts": zero + a, "side": s, "qty": q, "price": px, "exec_id": f"n{i:03d}"} for a, s, q, px, i in nt]
        known = [{**base, "ts": zero + a, "qty": q, "avg_price": v if q else 0.0} for a, q, v in pts]
        left = [{**f, "qty": q} for s in (1, -1) for f, q in jl.left_over([f for f in fills if f["side"] == s], [f for f in theirs if f["side"] == s], .25)]
        got = trades(theirs + left, known + jl.still_count(theirs + left, known, points))
        want = trades([{**base, "ts": zero + t, "side": 1 if q > 0 else -1, "qty": abs(q), "price": px, "exec_id": f"{i:05d}"} for i, (t, q, px) in enumerate(truth)])
        clean = lambda ts: [(x[0], x[1], round(x[2], 3), x[3] and round(x[3], 3), *x[5:]) for x in short(ts)]
        assert clean(got) == clean(want), seed


# ---- market and stop orders before Nov 16, 2026 ---------------------------------------------------------------------------
def test_the_limit_in_place_of_the_fill_is_taken_off():
    """A short of 5 at 6900 covered at 6904, a long stopped out: the log has the limits, 5 points worse, and the position's average."""
    lines = [*market("09:00:00", 1, "Sell", 5, 6900, "limit"), P("09:00:00", "Short", 5, "6900"),
             *market("09:05:00", 2, "Buy", 5, 6904, "limit"), P("09:05:00", "Short", 0, "6900"),
             *market("10:00:00", 3, "Buy", 1, 25000, "limit", sym="MNQH27"), P("10:00:00", "Long", 1, "25000", sym="MNQH27"),
             *market("10:05:00", 4, "Sell", 1, 24990, "limit", "Stop", sym="MNQH27"), P("10:05:00", "Long", 0, "25000", sym="MNQH27")]
    r = read(lines)
    assert signed(r) == [(-5, 6900.0), (5, 6904.0), (1, 25000.0), (-1, 24990.0)]
    assert not r.bad and not r.real and r.worked == {A: 4} and not r.blank and r.checks == {A: [2, 0]}


def test_from_the_first_market_order_with_its_own_price_on_the_log_is_believed():
    lines = [*market("09:00:00", 1, "Buy", 1, 6900, "limit"), *market("09:01:00", 2, "Sell", 1, 6901, "real"), *market("09:02:00", 3, "Buy", 1, 6902, "real", slip=.25),
             *market("09:03:00", 4, "Sell", 1, 6899, "real", "Stop", slip=.75), O("09:04:00", 5, "Buy", 1, 0, 6910, typ="Market"), O("09:04:00", 5, "Buy", 1, 1, 6910, typ="Market")]
    r = read(lines)
    assert signed(r) == [(1, 6900.0), (-1, 6901.0), (1, 6902.25), (-1, 6898.25), (1, 6910.0)]   # (the last: filled at its very limit)
    assert r.real and r.worked == {A: 1} and not r.bad
    assert signed(read(lines[-2:], real=True)) == [(1, 6910.0)] and signed(read(lines[-2:])) == [(1, 6905.0)]


def test_a_stop_before_that():
    line = lambda filled, limit, stop=6890, typ="Stop": O("09:00:00", 1, "Sell", 1, filled, limit, typ=typ, stop=stop)
    assert signed(read([line(0, 0), line(0, 6885), line(1, 6885, typ="Limit")])) == [(-1, 6890.0)]
    assert signed(read([line(0, 6885), line(0, 6887, 6892), line(1, 6885, 6892, "Limit")])) == [(-1, 6892.0)]   # moved; its first limit written
    assert signed(read([line(1, 6885, typ="Limit")])) == [(-1, 6890.0)]   # placed on a day that was not read
    r = read([line(0, 6885), line(1, 6889.5, typ="Limit")])   # its own price: believed, though a stop alone does not say from when on
    assert signed(r) == [(-1, 6889.5)] and not r.real and not r.worked.get(A)
    assert signed(read([O("09:00:00", 1, "Buy", 1, 0, 0, typ="Stop", stop=6950), O("09:00:01", 1, "Buy", 1, 1, 0, typ="Stop", stop=6950)])) == [(1, 6950.0)]


def test_a_market_order_whose_lines_do_not_say_that_it_is_the_limit():
    for before in ([], [O("09:00:00", 1, "Buy", 1, 0, 0, typ="Market")], [O("09:00:00", 1, "Buy", 1, 0, "", typ="Market")]):
        r = read([*before, O("09:00:00", 1, "Buy", 1, 1, 6900, typ="Market")])
        assert signed(r) == [(1, 6900.0)] and not r.worked.get(A) and not r.real


def test_a_market_order_with_no_price_leaves_the_day_out():
    r = read([*market("09:00:00", 1, "Buy", 2, 6900, "none"), P("09:00:00", "Long", 2, "6900"), *market("09:00:00", 1, "Buy", 2, 6900, "none")[2:],
              *market("09:05:00", 2, "Sell", 2, 6901, "none"), P("09:05:00", "Long", 0, "6900")])
    assert not r.fills and not r.bad and {a: len(x) for a, x in r.blank.items()} == {A: 2} and r.left() == []
    r = read(market("09:00:00", 1, "Buy", 1, 80, "limit", sym="CLG27"))   # how far its limit lies is not known
    assert not r.fills and not r.bad and list(r.blank) == [A]
    r = read(market("09:00:00", 1, "Buy", 1, 6900, "none"), real=True)
    assert not r.blank and [x[2] for x in r.bad] == ["a fill with no price"] and r.bad_of == [A]


def test_the_day_after_begins_as_a_logs_first():
    """Long 2 held over midnight from a day that is left out: closed on the next as a position from before the logs."""
    r = read([*market("09:00:00", 1, "Buy", 2, 6900, "none"), P("09:00:00", "Long", 2, "6900")])
    r.fresh(D2)
    read([*market("09:00:00", 2, "Sell", 2, 6910, "real", day=D2), P("09:00:00", "Long", 0, "6900", day=D2),
          O("10:00:00", 3, "Buy", 1, 1, "6905.00", day=D2), P("10:00:00", "Long", 1, "6905", day=D2)], D2, r)
    assert not r.blank and signed(r) == [(-2, 6910.0), (1, 6905.0)] and [(p["qty"], p["avg_price"], p["why"]) for p in r.points][0] == (2, 6900.0, "held")
    alone = read([*market("09:00:00", 2, "Sell", 2, 6910, "real", day=D2), P("09:00:00", "Long", 0, "6900", day=D2),
                  O("10:00:00", 3, "Buy", 1, 1, "6905.00", day=D2), P("10:00:00", "Long", 1, "6905", day=D2)], D2)
    assert (alone.fills, alone.points) == (r.fills, r.points)


@pytest.mark.parametrize("seed", range(20))
def test_a_random_day_comes_out_the_same_in_the_limits_as_in_the_prices(seed):
    """Market orders, stops and limits, one after another; the log turns to the fills' own prices at a random place."""
    r, s, pos, lines, truth = random.Random(seed), 9 * 3600, 0, [], []
    turn = r.randrange(0, 40)
    for i in range(40):
        s += r.choice((1, 5, 60))
        side, q, px = r.choice((1, -1)), r.randrange(1, 4), 6900 + r.randrange(-40, 40) * .25
        if pos and r.random() < .6:
            side, q = (-1 if pos > 0 else 1), abs(pos)
        word, kind = "Buy" if side > 0 else "Sell", r.choice(("Market", "Market", "Stop", "Limit"))
        lines += [O(hms(s), i, word, q, 0, px), O(hms(s), i, word, q, q, px)] if kind == "Limit" else market(hms(s), i, word, q, px, "limit" if i < turn else "real", kind)
        truth.append((side * q, px))
        pos += side * q
        lines.append(P(hms(s), "Long" if pos > 0 else "Short", abs(pos), "" if pos else "6900"))
    got = read(lines)
    assert signed(got) == truth and not got.blank
