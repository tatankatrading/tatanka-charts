"""The journal's numbers (journal_stats.py) on cases worked out by hand: averages and their 95% intervals leaving out a day
at a time, entries copied over accounts, the equity curve, its drawdown and the losing run, a scaled trade a contract, every
group's edges and the filters."""
import math
import random
import statistics
from datetime import date, datetime, timedelta

import pytest

from chartsrv import amt, journal, journal_stats as js, sessions
from chartsrv.daily_levels import Source
from chartsrv.levels import level_set
from test_journal import fill

D0 = date(2026, 12, 14)   # a Monday
A = [[100, -50, 100, -50, 100], [-50, -50, 100, -50, -50], [100, 100, -50, 100, -50], [-50, 100, -50, -50, 100],
     [100, 100, 100, -50, -50], [-50, -50, -50, 100, 100]]


def ct(day: date, h, m=0, s=0, ms=0) -> int:
    return int(datetime(day.year, day.month, day.day, h, m, s, tzinfo=sessions.CT).timestamp() * 1000) + ms


def weekday(n: int) -> date:
    """The n-th weekday from D0."""
    return D0 + timedelta(days=n // 5 * 7 + n % 5)


_n = [0]


@pytest.fixture(autouse=True)
def count_again():
    """Each test's trades from the first second on: they close 7 seconds apart, in the order they are made."""
    _n[0] = 0


def trade(net, day=0, at=None, account="Sim101", side="long", symbol="ES", held=60_000, qty=1, traded=None, tags=(), lv=None, made=None,
          comm=0.0, **kw):
    """A closed trade as journal_report gives them to the numbers; day: the n-th weekday."""
    _n[0] += 1
    out = at if at is not None else ct(weekday(day), 9, 0) + _n[0] * 7_000
    d = js.trade_date(out).isoformat()
    t = {"account": account, "symbol": symbol, "contract": f"{symbol} 12-26", "side": side, "qty": qty, "traded": traded or qty,
         "entry_ts": out - held, "exit_ts": out, "net": net, "commission": comm, "open": False, "from_position": False, "held": held,
         "key": f"k{_n[0]:06d}", "tags": list(tags), "date": d, "day": d, "lv": lv or {"state": "none", "pct": None, "on": None}}
    if made is not None:
        t["made"], t["day"] = made, sessions.to_ct(made).date().isoformat()
    return {**t, **kw}


def ready(trs, practice=False):
    js.entries(trs, practice)
    return trs


def rows(days):
    return [(i, float(x)) for i, d in enumerate(days) for x in d]


# ---- the interval of an average ------------------------------------------------------------------------------------------

def test_t975():
    assert [js.t975(v) for v in (1, 5, 30)] == [12.706, 2.571, 2.042]
    assert [round(js.t975(v), 4) for v in (40, 60, 120)] == [2.0211, 2.0003, 1.9799]
    assert js.t975(30) > js.t975(31) > js.t975(32) > 1.96 and round(js.t975(31), 3) == 2.040


def test_example_a_even_days_and_one_a_day():
    m, lo, hi = js.interval(rows(A))
    assert (m, round(lo, 2), round(hi, 2)) == (20, -5.71, 45.71)
    flat = [(i, x) for i, (_, x) in enumerate(rows(A))]
    m, lo, hi = js.interval(flat)
    assert (m, round(lo, 2), round(hi, 2)) == (20, -8.42, 48.42)
    s = statistics.stdev(x for _, x in flat)   # one trade a day: the ordinary t interval, exactly
    assert math.isclose(hi - m, 2.045 * s / math.sqrt(30)) and round(s, 4) == 76.1124


def test_even_days_equal_the_summed_day_form():
    r = random.Random(4)
    x = [(d, r.gauss(10, 100)) for d in range(9) for _ in range(4)]
    n, m = 36, sum(v for _, v in x) / 36
    sums = [sum(v - m for k, v in x if k == d) for d in range(9)]
    want = js.t975(8) * math.sqrt(9 / 8 * sum(v * v for v in sums)) / n
    assert math.isclose(js.interval(x)[2] - m, want)


def test_example_e_uneven_days():
    u = [[100] * 9 + [-50] * 5, [100] * 3 + [-50] * 5, [100, -50, -50, -50], [100, -50], [-50, -50]]
    m, lo, hi = js.interval(rows(u))
    assert (m, round(lo, 2), round(hi, 2)) == (20, -41.32, 81.32)
    assert round((hi - m) / 2.776, 4) == 22.0888


def test_example_b_the_difference_of_two_groups():
    b = [(i // 5, [80, -100, -100][i % 3]) for i in range(30)]
    d, lo, hi = js.diff(rows(A), b)
    assert (d, round(lo, 2), round(hi, 2)) == (60, 25.35, 94.65)


def test_example_f_copies_do_not_make_it_surer():
    one = [100, -50, 80, -60, 120, -40, 70, -90, 60, -30]
    single = js.interval(list(enumerate(one)))
    thrice = js.interval([(i, x) for _ in range(3) for i, x in enumerate(one)])
    assert [round(x, 2) for x in thrice] == [16.0, -39.12, 71.12] == [round(x, 2) for x in single]
    trs = ready([trade(x, day=i, at=ct(weekday(i), 9) + k * 500, account=a) for i, x in enumerate(one) for k, a in enumerate("ABC")])
    s = js.summary(trs)
    assert (s["trades"], s["entries"], s["few"], s["why"], s["lo"], s["hi"]) == (30, 10, True, "few", None, None)
    assert (s["net"], s["drawdown"]["max"], s["run"]["n"], s["run"]["net"]) == (480, 270, 1, -150)


def test_few_and_too_few_days():
    def g(n, days):
        return js.group(ready([trade(x, day=i % days) for i, x in enumerate([50, -20, 80, -60, 10, -30, 90] * 6) if i < n]))
    assert (g(29, 29)["few"], g(29, 29)["why"], g(29, 29)["lo"]) == (True, "few", None)
    assert (g(30, 4)["few"], g(30, 4)["why"], g(30, 4)["lo"]) == (False, "days", None)
    full = g(30, 5)
    assert (full["few"], full["why"]) == (False, "") and full["lo"] < full["avg"] < full["hi"]


def test_a_difference_needs_days_on_both_sides():
    one_day = ready([trade(x, day=0) for x in [150, -50] * 15])
    five = ready([trade(x, day=1 + i // 6) for i, x in enumerate([60, -60, 40, -50, 20, -40] * 5)])
    c = js.compare(one_day, five)
    assert (c["why"], c["d"], c["lo"], c["hi"], c["a"], c["b"], c["da"], c["db"]) == ("days", None, None, None, 30, 30, 1, 5)
    assert js.diff([(0, 1.0)] * 30, [(i, 1.0) for i in range(30)])[1:] == (None, None)
    assert js.compare(ready([trade(1, day=i) for i in range(29)]), five)["why"] == "few"


def test_the_side_with_fewer_days_sets_how_sure_a_difference_is():
    r = random.Random(9)
    a = [(d, r.gauss(0, 100)) for d in range(5) for _ in range(6)]
    b = [(d, r.gauss(0, 100)) for d in range(5, 45) for _ in range(5)]
    d, lo, hi = js.diff(a, b)
    q = []
    for day in range(45):
        x, y = [v for k, v in a if k != day], [v for k, v in b if k != day]
        q.append((sum(x) / len(x) - sum(y) / len(y) - d) ** 2)
    assert math.isclose(hi - d, 2.776 * math.sqrt(44 / 45 * sum(q))) and math.isclose(d - lo, hi - d)


# ---- entries -------------------------------------------------------------------------------------------------------------

def test_entries_one_decision_over_accounts():
    t = ct(D0, 9)
    e = lambda ms, acct, **kw: trade(10, at=t + 600_000, held=600_000 - ms, account=acct, **kw)   # noqa: E731
    n = js.entries
    assert n([e(0, "Sim101"), e(3000, "Sim101"), e(500, "Sim102"), e(3500, "Sim102")]) == 2
    assert n([e(0, "Sim101"), e(5000, "Sim102")]) == 1 and n([e(0, "Sim101"), e(5001, "Sim102")]) == 2
    assert n([e(0, "Sim101"), e(200, "Sim102", side="short")]) == 2
    assert n([e(0, "Sim101"), e(200, "Sim102", symbol="MES")]) == 1 and n([e(0, "Sim101"), e(200, "Sim102", symbol="NQ")]) == 2
    many = [e(0, "Sim101"), e(100, "Sim102"), e(200, "Sim103")]
    assert n(many) == 1 and n(many, practice=True) == 3


# ---- the curve ------------------------------------------------------------------------------------------------------------

C = [100, -50, -75, 40, -60, -60, 0, -10, 200]
C_DAY = [0, 0, 0, 1, 1, 1, 1, 2, 2]


def test_example_c():
    trs = ready([trade(x, day=d) for x, d in zip(C, C_DAY)])
    pts, dd = js.curve(trs)
    assert [p[2] for p in pts] == [100, 50, -25, 15, -45, -105, -105, -115, 85] and {p[3] for p in pts} == {100}
    s = js.summary(trs)
    assert s["drawdown"] == {"max": 215, "from": "2026-12-14", "to": "2026-12-16", "back": None, "now": 15, "by_day": 105}
    assert dd["at"] == [0, 7]
    assert s["run"] == {"n": 3, "net": -130, "from": "2026-12-15"}
    assert (s["wins"], s["losses"], s["scratch"], s["win_rate"]) == (3, 5, 1, 33.33)
    assert (s["avg_win"], s["avg_loss"], s["profit_factor"], s["avg"], s["of_loss"]) == (113.33, -51, 1.3333, 9.44, 0.1852)
    assert (s["largest_win"], s["largest_loss"], s["net"]) == (200, -75, 85)
    days, dd = js.by_day(trs)
    assert days == [["2026-12-14", -25, -25, 0], ["2026-12-15", -80, -105, 0], ["2026-12-16", 190, 85, 85]]
    assert {k: dd[k] for k in ("max", "from", "to", "back", "now")} == {"max": 105, "from": None, "to": "2026-12-15", "back": "2026-12-16", "now": 0}
    assert js.day_bars(trs, {"2026-12-15"})[1] == {"date": "2026-12-15", "net": -80, "trades": 4, "on": True}


def test_example_g_practice_in_the_order_it_was_practiced():
    """Two replays of one morning: by market time they would interleave."""
    d, made = D0, ct(date(2026, 12, 21), 18)
    r12 = [trade(-200, at=ct(d, 8, 31), made=made), trade(-200, at=ct(d, 9, 30), made=made + 60_000)]
    r13 = [trade(300, at=ct(d, 8, 35), made=made + 600_000), trade(300, at=ct(d, 9, 0), made=made + 660_000)]
    trs = ready(r13 + r12, practice=True)
    s = js.summary(trs)
    assert [p[2] for p in js.curve(trs)[0]] == [-200, -400, -100, 200]
    assert (s["drawdown"]["max"], s["run"]["n"], s["run"]["net"], s["drawdown"]["from"]) == (400, 2, -400, None)


def test_the_first_trade_a_loss_falls_from_zero():
    dd = js.curve(ready([trade(-50), trade(20)]))[1]
    assert (dd["max"], dd["from"], dd["at"], dd["back"]) == (50, None, [None, 0], None)


def test_a_tie_is_the_first_drawdown_and_the_first_run():
    trs = ready([trade(x, day=i) for i, x in enumerate([100, -40, 40, -20, -20, 60, -30, -10])])
    s = js.summary(trs)
    assert (s["drawdown"]["max"], s["drawdown"]["from"], s["drawdown"]["to"], s["drawdown"]["back"]) == (40, "2026-12-14", "2026-12-15", "2026-12-16")
    assert s["run"] == {"n": 2, "net": -40, "from": weekday(3).isoformat()}


def test_exits_in_one_millisecond_keep_one_order():
    t = ct(D0, 10)
    a, b, c = trade(1, at=t, held=5000), trade(2, at=t, held=9000), trade(3, at=t, held=5000, account="Sim100")
    assert [p[1] for p in js.curve(ready([a, b, c]))[0]] == [2, 3, 1]   # by exit, entry, account


def test_cents_that_do_not_add_up_exactly_still_get_back():
    """0.1 + 0.2 a hundred times over: the high is reached again to the cent."""
    s = js.summary(ready([trade(30.3)] + [trade(-0.1) for _ in range(3)] + [trade(0.3)]))
    assert s["drawdown"]["max"] == 0.3 and s["drawdown"]["back"] == "2026-12-14" and s["drawdown"]["now"] == 0


def test_a_long_curve_is_thinned_but_keeps_its_drawdown_and_end():
    r = random.Random(2)
    pts, dd = js.curve(ready([trade(r.gauss(0, 100), at=ct(D0, 9) + i * 1000) for i in range(5000)]))
    got = js.thin(pts, dd["at"])
    assert len(got) <= 3 * js.CURVE_RUNS + 2 and got[-1] == pts[-1] and pts[dd["at"][0]] in got and pts[dd["at"][1]] in got
    assert (min(p[2] for p in got), max(p[2] for p in got)) == (min(p[2] for p in pts), max(p[2] for p in pts))
    assert js.thin(pts[:4000]) == pts[:4000]


# ---- a trade's value -------------------------------------------------------------------------------------------------------

def test_a_contract_is_a_contract_closed():
    """Long 2 at 6900, out 1 at 6902, in 1 at 6901, out 2 at 6904, commission 2.04 a fill: 3 contracts closed."""
    T = ct(D0, 9)
    t = journal.trades([fill(T, 1, 2, 6900.0, 1), fill(T + 1000, -1, 1, 6902.0, 2), fill(T + 2000, 1, 1, 6901.0, 3), fill(T + 3000, -1, 2, 6904.0, 4)])[0]
    assert (t["qty"], t["traded"], round(t["gross"], 2), round(t["net"], 2), round(js.value(t, "contract"), 2)) == (2, 3, 450.0, 441.84, 147.28)
    trs = ready([trade(441.84, qty=2, traded=3), trade(-100, qty=2, side="short"), trade(-20)])
    a, b = js.summary(trs), js.summary(trs, "contract")
    assert (b["avg_win"], b["avg_loss"], b["avg"]) == (147.28, -35, 25.76) and a["avg_loss"] == -60
    for k in ("net", "drawdown", "run", "profit_factor", "largest_win", "wins", "losses"):
        assert a[k] == b[k], k
    assert js.curve(trs)[0][-1][2] == b["net"]
    for x, y in zip(js.breakdown(trs, "side"), js.breakdown(trs, "side", "contract")):
        assert x["net"] == y["net"]
    assert js.breakdown(trs, "side", "contract")[1]["avg"] == -50


def test_a_scratch_counts_in_the_win_rate_only():
    trs = ready([trade(x) for x in (0, 0.004, -0.004, 100)])
    s = js.summary(trs)
    assert (s["wins"], s["losses"], s["scratch"], s["win_rate"], s["avg_loss"], s["profit_factor"], s["of_loss"]) == (1, 0, 3, 25, None, None, None)
    st = journal.stats(trs)
    assert (st["wins"], st["losses"], st["scratch"], st["win_rate"]) == (1, 0, 3, 25)


def test_open_and_unseen_trades_are_counted_apart():
    trs = ready([trade(10), trade(None), trade(None, open=True, exit_ts=None)])
    s = js.summary(trs)
    assert (s["trades"], s["open"], s["unseen"], s["net"], s["avg"]) == (1, 1, 1, 10, 10)
    none = js.summary([])
    assert (none["trades"], none["net"], none["avg"], none["win_rate"], none["few"], none["run"]["n"]) == (0, 0, None, None, True, 0)
    assert none["drawdown"] == {"max": 0, "from": None, "to": None, "back": None, "now": 0, "by_day": 0}


# ---- groups ------------------------------------------------------------------------------------------------------------------

def entered(at, **kw):
    return trade(1, at=at + 60_000, held=60_000, **kw)


@pytest.mark.parametrize("h, m, s, ms, want", [(6, 59, 59, 999, "night"), (7, 0, 0, 0, "0700"), (8, 29, 59, 999, "0800"), (8, 30, 0, 0, "0830"),
                                               (15, 59, 59, 999, "1530"), (16, 0, 0, 0, "break"), (17, 0, 0, 0, "eve"), (0, 0, 0, 0, "night")])
def test_time_of_day(h, m, s, ms, want):
    assert js.classify(entered(ct(D0, h, m, s, ms)), "tod") == [want]
    assert js.classify(entered(ct(date(2026, 7, 14), h, m, s, ms)), "tod") == [want]   # on summer time too


def test_day_of_week_is_the_trade_date_s():
    assert js.classify(entered(ct(date(2026, 12, 13), 17)), "dow") == ["mon"]          # Sunday evening
    assert js.classify(entered(ct(date(2026, 12, 14), 16, 59, 59)), "dow") == ["mon"]
    assert js.classify(entered(ct(date(2026, 12, 17), 17)), "dow") == ["fri"]


def test_held_size_and_distance_edges():
    assert [js.classify(trade(1, held=h), "hold")[0] for h in (59_999, 60_000, 299_999, 300_000, 7_199_999, 7_200_000)] == ["0", "1", "1", "5", "60", "120"]
    assert [js.classify(trade(1, qty=q), "size")[0] for q in (1, 3, 4, 5, 6, 10, 11, 20, 21)] == ["1", "3", "4", "4", "6", "6", "11", "11", "21"]
    pct = lambda p: js.classify(trade(1, lv={"state": "away", "pct": p, "on": None}), "dist")   # noqa: E731
    assert [pct(p) for p in (0.0, 0.999, 1.0, 2.999, 3.0, 10.0, None)] == [["0"], ["0"], ["1"], ["2"], ["3"], ["10"], []]


LV = {"touch": {"state": "touch", "name": "S1", "pct": 1.5, "act": "fade", "on": [["low", 0.0], ["VAL", 0.5]]},
      "after": {"state": "after", "name": "R1", "pct": 5, "act": "with", "on": []},
      "blind": {"state": "touch", "name": "P", "pct": 0, "act": "unclear", "on": None},
      "away": {"state": "away", "name": "P", "pct": 12, "act": None, "on": None}, "none": {"state": "none", "pct": None, "on": None}}


def test_the_level_groups():
    got = {k: {d: js.classify(trade(1, lv=v), d) for d in ("at", "act", "level", "prior", "which")} for k, v in LV.items()}
    assert got["touch"] == {"at": ["yes", "touch"], "act": ["fade"], "level": ["S1"], "prior": ["yes"], "which": ["low", "VAL"]}
    assert got["after"] == {"at": ["yes", "after"], "act": ["with"], "level": ["R1"], "prior": ["no"], "which": []}
    assert got["blind"] == {"at": ["yes", "touch"], "act": ["unclear"], "level": ["P"], "prior": ["none"], "which": []}
    for k in ("away", "none"):
        assert got[k] == {"at": ["no" if k == "away" else "none"], **{d: [] for d in ("act", "level", "prior", "which")}}


def test_the_ladder_runs_top_down_from_the_first_used_to_the_last():
    trs = ready([trade(1, lv={**LV["touch"], "name": n}) for n in ("S2", "R2", "P", "P")])
    assert [(g["id"], g["n"]) for g in js.breakdown(trs, "level")] == [("R2", 1), ("R1", 0), ("P", 2), ("S1", 0), ("S2", 1)]


def test_the_ladder_holds_the_furthest_level_there_can_be():
    """A levels line has up to 50 prices a side: a trade at R10 or S10 counted as at a level and was in no row of the card."""
    up, down = ([6900 + k * i for i in range(1, 51)] for k in (1, -1))
    names = [n for n, _ in level_set("ES", amt.levels_from_prices(6900, up + down), None, Source(origin="paste")).lines()]
    with pytest.raises(ValueError, match="Maximum 50"):
        amt.levels_from_prices(6900, [*up, 6951, *down])
    card = js.breakdown(ready([trade(1, lv={**LV["touch"], "name": n}) for n in names]), "level")
    assert [g["id"] for g in card] == [*names[50:0:-1], "P", *names[51:]] and {g["n"] for g in card} == {1} and len(card) == 101
    far = js.breakdown(ready([trade(1, lv={**LV["touch"], "name": n}) for n in ("S12", "S9")]), "level")
    assert [(g["id"], g["n"]) for g in far] == [("S9", 1), ("S10", 0), ("S11", 0), ("S12", 1)]


def test_every_trade_is_in_one_group_of_the_whole_dims():
    r = random.Random(3)
    trs = ready([trade(r.choice((5, -5, 0)), at=ct(D0, 0) + r.randrange(0, 6 * 86_400_000), held=r.randrange(0, 10_000_000), side=r.choice(("long", "short")),
                       qty=r.randrange(1, 30), lv=r.choice(list(LV.values())), from_position=r.random() < .1) for _ in range(500)])
    for d in ("tod", "dow", "side", "hold", "size", "symbol", "account", "tag"):
        assert sum(g["n"] for g in js.breakdown(trs, d)) == 500, d
    at = {g["id"]: g["n"] for g in js.breakdown(trs, "at")}
    assert at["touch"] + at["after"] + at["no"] + at["none"] == 500 and at["yes"] == at["touch"] + at["after"]


def test_the_time_card_lists_the_half_hours_between_and_the_break_only_when_used():
    trs = ready([entered(ct(D0, 9, 40)), entered(ct(D0, 11, 5))])
    assert [(g["id"], g["n"]) for g in js.breakdown(trs, "tod")] == [("eve", 0), ("night", 0), ("0930", 1), ("1000", 0), ("1030", 0), ("1100", 1)]
    ids = [g["id"] for g in js.breakdown(ready(trs + [entered(ct(D0, 16, 5)), entered(ct(D0, 9), from_position=True)]), "tod")]
    assert ids[-2:] == ["break", "none"]
    assert [g["id"] for g in js.breakdown(trs, "dow")] == ["mon", "tue", "wed", "thu", "fri"]


def test_tags_by_count_and_no_tag_last():
    trs = ready([trade(10, tags=("Planned", "A+")), trade(-5, tags=("Planned",)), trade(1), trade(1), trade(1)])
    got = js.breakdown(trs, "tag")
    assert [(g["id"], g["label"], g["n"], g["net"]) for g in got] == [("Planned", "Planned", 2, 5), ("A+", "A+", 1, 10), ("", "No tag", 3, 3)]


# ---- filters -----------------------------------------------------------------------------------------------------------------

def test_filters_any_in_a_dim_all_across_dims():
    a, b, c, d = (entered(ct(D0, 9, 5), side="long"), entered(ct(D0, 9, 35), side="long"), entered(ct(D0, 9, 40), side="short"), entered(ct(D0, 10, 5), side="long"))
    trs = ready([a, b, c, d])
    only = js.parse_only(["tod:0900", "tod:0930", "side:long"])
    assert js.keep(trs, only) == [a, b] and js.keep(trs, only, but="tod") == [a, b, d] and js.keep(trs, only, but="side") == [a, b, c]
    card = {g["id"]: (g["n"], g["on"]) for g in js.breakdown(js.keep(trs, js.parse_only(["tod:0900"]), but="tod"), "tod", on={"0900"})}
    assert card["0900"] == (1, True) and card["0930"] == (2, False)   # the one beside it can still be added
    assert js.summary(js.keep(trs, js.parse_only(["tod:0900", "tod:0930"])))["net"] == 3
    assert js.keep(trs, js.parse_only(["level:S1"])) == []   # no value in the dim: dropped
    assert js.keep(trs, js.parse_only(["tag:"])) == trs


def test_a_day_or_a_run_of_days():
    trs = ready([trade(1, day=i) for i in range(8)])
    pick = lambda *only: [t["day"][-2:] for t in js.keep(trs, js.parse_only(list(only)))]   # noqa: E731
    assert pick("day:2026-12-16") == ["16"] and pick("day:2026-12-16..2026-12-21") == ["16", "17", "18", "21"]
    assert pick("day:2026-12-14", "day:2026-12-23") == ["14", "23"]


@pytest.mark.parametrize("bad, says", [("tod2:1", "unknown filter tod2"), ("side", "unknown filter side"), ("day:2026-13-01", "unknown filter day:2026-13-01"),
                                       ("day:2026-12-18..2026-12-14", "unknown filter day:2026-12-18..2026-12-14")])
def test_a_filter_there_is_not(bad, says):
    with pytest.raises(ValueError, match=says.replace(".", r"\.")):
        js.parse_only([bad])


def test_trades_whose_fills_came_with_no_commission_are_counted():
    assert js.summary(ready([trade(5, comm=4.08), trade(5), trade(-3)]))["bare"] == 2
    assert js.summary(ready([trade(5, comm=4.08)]))["bare"] == 0 and js.summary([])["bare"] == 0
