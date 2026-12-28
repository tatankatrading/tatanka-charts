"""AMT Toolkit: profile rows on markets whose ticks are finer than Row Size's 0.25 (a Tatanka Charts addition, not in
NinjaTrader v1.2.4). 0.25 is ES's tick, and the Toolkit's default and minimum on every market: CL's rows were 25 ticks
tall. At the default such a market gets rows of its own tick; another size can be typed, down to one tick. ES, NQ, YM and
GC keep theirs, and an engine the hub doesn't run (the C# parity harness) keeps NinjaTrader's."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from amt_parity import synth
from chartsrv import amt, amt_hub
from chartsrv.amt import Profile
from chartsrv.amt_runner import AmtRunner
from chartsrv.config import Instrument

END = datetime(2026, 10, 16, 15, 30)   # a Friday afternoon
MARKETS = {   # root: (tick, a price, NinjaTrader's rows, this app's)
    "ES": (.25, 7450.0, .25, .25), "NQ": (.25, 26900.0, 1.25, 1.25), "YM": (1.0, 48000.0, 2.0, 2.0),
    "GC": (.1, 4300.0, .5, .5), "CL": (.01, 80.0, .25, .01), "MCL": (.01, 80.0, .25, .01), "NG": (.001, 3.5, .25, .001),
    "SI": (.005, 60.0, .25, .005), "HG": (.0005, 5.2, .25, .0005), "RTY": (.1, 2400.0, .25, .1),
    "ZN": (.015625, 112.0, .25, .015625), "6E": (.00005, 1.16, .25, .00005), "6J": (.0000005, .0065, .25, .0000005),
}


def _hub(**insts):
    hub = amt_hub.AmtHub.__new__(amt_hub.AmtHub)
    hub.m = SimpleNamespace(instruments=insts)
    hub._set({}, {})
    return hub


def _engine(root, overrides=None, hub=True):
    tick, price, *_ = MARKETS[root]
    inst = Instrument(root, root, tick, 1.0, root, rth=("08:30", "15:00"), calendar="equity")
    s = _hub(**{root: inst}).settings_for(root, amt_hub.clean_settings(overrides or {})) if hub else amt.Settings(overrides)
    return amt.Engine(s, root, tick, price, 5)


@pytest.mark.parametrize("root", MARKETS)
def test_rows_follow_the_markets_own_tick(root):
    *_, nt, ours = MARKETS[root]
    e = _engine(root)
    for p in (e.main, e.day, e.macro, e.nd, e.nw, e.nm, e.mm):   # the drawn one, and those the lines come from
        assert p.Step == pytest.approx(ours, rel=1e-9), root
    assert _engine(root, hub=False).main.Step == pytest.approx(nt)   # as the C#


@pytest.mark.parametrize("root,typed,rows", [
    ("CL", {"mvp_row_size": .05}, .05), ("CL", {"mvp_row_size": .01}, .01), ("CL", {"mvp_row_size": .0001}, .01),
    ("CL", {"mvp_row_size": .025}, .03),                        # whole ticks: each row holds as many
    ("CL", {"mvp_row_size": .5}, .5), ("CL", {"row_scale": "5x"}, .05), ("CL", {"row_scale": "10x", "mvp_row_size": .05}, .1),
    ("CL", {"tick_auto": False, "tick_manual_val": .02}, .02),
    ("GC", {"mvp_row_size": .1}, .1), ("GC", {"mvp_row_size": 1.0}, 1.0),
    ("ES", {"mvp_row_size": .01}, .25), ("ES", {"mvp_row_size": 1.0}, 1.0), ("NQ", {"mvp_row_size": .01}, 1.25),
    ("NQ", {"row_scale": "1x"}, .25),
])
def test_a_typed_row_size(root, typed, rows):
    """Down to one tick; one typed on a CL chart leaves the chart's ES and NQ as they were (the settings are the chart's)."""
    assert _engine(root, typed).main.Step == pytest.approx(rows)


def test_the_dialog_takes_a_finer_size():
    spec = amt_hub.SCHEMA_BY_NAME["mvp_row_size"]
    assert spec is next(x for x in amt_hub.SCHEMA if x["name"] == "mvp_row_size") and spec["min"] < .01
    assert amt_hub.DEFAULTS["mvp_row_size"] == .25 and amt_hub.clean_settings({"mvp_row_size": .01}) == {"mvp_row_size": .01}
    for bad in (0, -.01):
        with pytest.raises(ValueError, match="Row Size"):
            amt_hub.clean_settings({"mvp_row_size": bad})


def test_a_wide_bar_fills_all_its_rows():
    """NinjaTrader stops a bar at 200 rows, from its low: a $3 CL bar at 0.01 would have had nothing in its top dollar."""
    b = amt.Bar(END, END, 80.0, 83.0, 80.0, 83.0, 300.0)
    fine, nt = Profile(.01, 100_000, True), Profile(.01, 100_000)
    fine.Add(b, True)
    nt.Add(b, True)
    assert (len(fine.Rows), max(fine.Rows)) == (300, 8299) and (len(nt.Rows), max(nt.Rows)) == (200, 8199)
    assert sum(fine.Rows.values()) == pytest.approx(300)
    assert fine.Clone().Fine and not nt.Clone().Fine


def test_a_bar_whose_high_is_the_naked_poc_touches_it():
    """7010 rows of 0.01 are 70.10000000000001 in floating point: over a high of 70.10."""
    assert 7010 * .01 > 70.10
    p = Profile(.01, 100_000, True)
    p.AddPrices([(70.10, 9.0), (70.11, 1.0), (70.09, 1.0)])
    s = p.Stats(68)
    assert (s.Poc, s.Val, s.Vah) == (70.10, 70.10, 70.10)


def test_a_cl_week_has_hundreds_of_rows():
    """The whole way: a CL week through the runner, as the hub makes it, and what the page is sent."""
    out = {}
    for on in (False, True):
        s = amt.Settings()
        s.TickRows = on
        r = AmtRunner("CL", .01, 5, s)
        for b in synth(12, 5, END, .01, 80.0):
            r.add_minute(b)
        r.commit_ready()
        r.preview()
        r.frame = r.preview()[0]
        out[on] = r
    old, new = (out[k].engine.main for k in (False, True))
    span = max(new.Rows) * .01 - min(new.Rows) * .01
    assert old.Step == .25 and new.Step == .01 and len(old.Rows) <= span / .25 + 2 and len(new.Rows) > .9 * span / .01
    assert sum(new.Rows.values()) == pytest.approx(sum(old.Rows.values()))   # the same volume
    got = out[True]._profile(out[True].frame.Profiles[-1], True)
    assert got["step"] == .01 and len(got["v"]) > 100 and got["p0"] == pytest.approx(min(new.Rows) * .01)
    dev = next(x.Price for x in out[True].frame.Lines if x.Name == "Developing POC")
    assert dev == round(dev, 2)
