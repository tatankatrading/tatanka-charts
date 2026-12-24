"""The TPO Profile's Extend VAH/VAL and VAH/VAL labels on price axis (this app's own settings, in Visuals: Extend VAH/VAL
right after Extend POC, off by default; VAH/VAL labels on price axis right after POC label on price axis, on by default;
the NinjaTrader TPO Profile has neither). Extend VAH/VAL carries each completed session's VAH and VAL lines through the
next session as Extend POC carries its POC: the same start and end (the answer's ext_end, Extend POC on or off), style,
width and color. The labels: the developing profile's VAH and VAL, and each extended one drawn on to the latest bar, get a
tag in the Value Area Color, stacked with the other tags (axisStack). Both are drawing settings: never sent to /api/tpo, a
change redraws. The answer's ext_end, the schema, its generator and validation, a saved chart's settings from before
them, drawTpo and TpoPrimitive (web/studies.js) in node on the server's answers, then the page in Chrome through
Playwright (tpo_va_extend_page.js) on a sim server, replaying a stored day. TPO_VA_SHOTS: where the screenshots go
(default: the test's temp dir)."""
import json
import os
import re
import subprocess
from datetime import datetime, time, timedelta
from itertools import combinations
from pathlib import Path

import pytest
from test_hours_tpo_svp_gap import HERE, SERVER, WEB, _module, _source, needs_indicators
from test_hunt_web_chart import needs_node, run_app
from test_tpo import _run
from test_tpo_poc_axis import SAVED_JS, YELLOW, _answer, _case, _px, _tags

from chartsrv import sessions, tpo
from chartsrv.amt_runner import ct, epoch_ms
from chartsrv.indicators import SCHEMA, by_name, clean

EXT, LABEL = "ExtendVa", "VaAxisLabel"
STATS_HB = ["ShowStats", "StatsVolume", "StatsDeltaVolume", "StatsTrades", "StatsDeltaTrades", "StatsRange", "ShowHalfback",
            "HalfbackColor", "HalfbackWidth", "HalfbackStyle", "ExtendHalfback"]
TEAL = "rgba(0, 128, 128, 1)"   # the default Value Area Color as drawTpo strokes it
DEFAULTS = {x["name"]: x["default"] for x in SCHEMA["tpo"]["settings"]}


# ---- the settings ---------------------------------------------------------------------------------------------------

def test_the_settings_sit_beside_the_pocs_extend_off_the_labels_on():
    names = [x["name"] for x in SCHEMA["tpo"]["settings"]]
    s = by_name("tpo")
    # Extend VAH/VAL ends Visuals; after it only the stats' and the 50% line's own groups (test_tpo_stats)
    assert names[names.index("ExtendPoc") + 1] == EXT and [n for n in names if s[n]["group"] == "Visuals"][-1] == EXT
    assert [s[n]["group"] for n in names[names.index(EXT) + 1:]] == ["Stats"] * 6 + ["Halfback (50% Line)"] * 5
    assert names[names.index("PocAxisLabel") + 1] == LABEL
    assert (s[EXT]["group"], s[EXT]["order"], s[EXT]["label"], s[EXT]["type"], s[EXT]["default"]) == \
        ("Visuals", s["ExtendPoc"]["order"], "Extend VAH/VAL Through Next RTH Session", "bool", False)
    assert (s[LABEL]["group"], s[LABEL]["order"], s[LABEL]["label"], s[LABEL]["type"], s[LABEL]["default"]) == \
        ("Visuals", s["PocAxisLabel"]["order"], "VAH/VAL labels on price axis", "bool", True)
    for n in (EXT, LABEL):
        d = s[n]["description"]
        assert "has none" in d and "drawing only" in d and "Show Value Area (VAH/VAL)" in d, n
        assert "—" not in d and not re.search(r"\bML\b", d), n
    assert "Extend POC" in s[EXT]["description"] and "Value Area Color" in s[EXT]["description"]
    assert "Show Developing" in s[LABEL]["description"] and "Extend VAH/VAL" in s[LABEL]["description"]


CS = """public class TatankaTpoProfile : Indicator
{
    protected override void OnStateChange()
    {
        if (State == State.SetDefaults)
        {
            PocColor = Brushes.Yellow;
            PolyColor = Brushes.Gray;
            VaColor = Brushes.Teal;
            ExtendPoc = false;
        }
        else if (State == State.Configure)
        {
        }
    }

    [XmlIgnore]
    [Display(Name = "POC Color", GroupName = "Visuals", Order = 5)]
    public Brush PocColor { get; set; }

    [XmlIgnore]
    [Display(Name = "Polyline Fill Color", GroupName = "Visuals", Order = 6)]
    public Brush PolyColor { get; set; }

    [XmlIgnore]
    [Display(Name = "Value Area Color", GroupName = "Visuals", Order = 10)]
    public Brush VaColor { get; set; }

    [NinjaScriptProperty]
    [Display(Name = "Extend POC Through Next RTH Session", GroupName = "Visuals", Order = 11)]
    public bool ExtendPoc { get; set; }
}
"""


def test_the_generator_puts_them_beside_the_pocs(tmp_path):
    """gen_nt_schema's EXTRA: the label after POC label on price axis, Extend VAH/VAL after Extend POC, each in the
    group and order of the one it follows, the TPO's only; the stored schema's are the generator's. The whole schema
    against the NinjaTrader sources is test_hours_tpo_svp_gap's (TATANKA_INDICATORS)."""
    nt = _module(SERVER / "tools" / "gen_nt_schema.py")
    (tmp_path / "x.cs").write_text(CS)
    got = nt.parse(tmp_path / "x.cs", "tpo")
    # then the stats' and the 50% line's, after Extend VAH/VAL in their own groups (test_tpo_stats)
    assert [x["name"] for x in got] == ["PocColor", "PocAxisLabel", LABEL, "PolyColor", "VaColor", "ExtendPoc", EXT, *STATS_HB]
    assert [x["name"] for x in nt.parse(tmp_path / "x.cs", "gap")] == ["PocColor", "PolyColor", "VaColor", "ExtendPoc"]
    mine = {x["name"]: x for x in got}
    assert mine[LABEL] == by_name("tpo")[LABEL] and mine[EXT] == by_name("tpo")[EXT]
    stored = json.loads((SERVER / "chartsrv" / "nt_schema.json").read_text())["tpo"]["settings"]
    assert [x for x in stored if x["name"] in (LABEL, EXT)] == [mine[LABEL], mine[EXT]]


@needs_indicators
def test_the_ninjatrader_tpo_profile_has_no_such_inputs():
    """Extend POC is the NinjaTrader TPO Profile's only extension input, and it labels nothing on the price axis: both
    settings are this app's own."""
    src = _source("TatankaTpoProfile.cs")
    names = re.findall(r'\[Display\(Name = "([^"]+)"', src)
    assert "Extend POC Through Next RTH Session" in names
    assert [n for n in names if re.search(r"extend|axis|label|\bva[hl]?\b|value area", n, re.I)] == \
        ["Show Value Area (VAH/VAL)", "Value Area Color", "Extend POC Through Next RTH Session"]


def test_they_are_stored_as_other_settings_and_never_sent_to_the_engine():
    assert clean("tpo", {EXT: True, LABEL: False}) == {EXT: True, LABEL: False}
    assert clean("tpo", {EXT: False, LABEL: True}) == {}   # the defaults: nothing stored
    for n in (EXT, LABEL):
        for bad in (1, 0, "true", None):
            with pytest.raises(ValueError):
                clean("tpo", {n: bad})
        with pytest.raises(ValueError, match="unknown"):
            tpo.settings({n: DEFAULTS[n]})   # /api/tpo refuses them: the page keeps them (TPO_DRAWING)
        assert n not in tpo.DEFAULTS


@needs_node
def test_they_are_drawing_settings():
    drawing = run_app(["TPO_DRAWING"], "/*APP*/\nconsole.log(JSON.stringify(TPO_DRAWING));")
    assert {EXT, LABEL} <= set(drawing)


@needs_node
def test_settings_saved_before_them_get_the_defaults():
    """A chart (or the shared settings) saved before the settings existed has neither: Extend VAH/VAL off, the labels
    on. Ones saved stay as saved."""
    tabs = {"old": {"tpo": {"ShowLive": True, "ShowValueArea": True, "ExtendPoc": True}}, "none": {},
            "saved": {"tpo": {EXT: True, LABEL: False}}}
    out = run_app(["indDefaults", "indSym", "indValues"],
                  SAVED_JS % (json.dumps({"tpo": SCHEMA["tpo"]}), json.dumps({"tpo": {"VaColor": "#3366cc"}}), json.dumps(tabs)))
    for k in ("old", "none"):
        assert out[k][EXT] is False and out[k][LABEL] is True and out[k]["VaColor"] == "#3366cc", k
    assert out["old"]["ExtendPoc"] is True and out["old"]["ShowValueArea"] is True
    assert out["saved"][EXT] is True and out["saved"][LABEL] is False


# ---- the server's answer ----------------------------------------------------------------------------------------------

def test_the_answer_says_where_a_line_through_the_next_session_ends():
    """ext_end: Extend POC's end whether Extend POC is on or not (poc_end where poc_ext), so the page extends the value
    area without asking again. A completed session's: the open of the next session's last bar; the last completed
    session's (and the developing one's): one bar past the last closed bar."""
    for s in ({"ShowValueArea": True}, {"ShowValueArea": True, "ShowLive": True}, {}):
        off, on = _run(s)[2], _run({**s, "ExtendPoc": True})[2]
        assert len(off["profiles"]) == len(on["profiles"])
        for a, b in zip(off["profiles"], on["profiles"]):
            assert a["ext_end"] == b["ext_end"] and not a["poc_ext"]
            assert b["poc_ext"] == (b["ext_end"] is not None)
            assert b["poc_end"] == (b["ext_end"] if b["poc_ext"] else b["x0"] + b["cols"] * on["col"])
    d = _run({"ShowValueArea": True, "ShowLive": True})[2]
    ps, edge = d["profiles"], d["through"] + d["col"]
    done = [p for p in ps if not p["live"]]
    for p, nxt in zip(done, done[1:]):
        e = ct(p["ext_end"])
        assert e.date() == ct(nxt["x0"]).date() and e.time() == time(14, 55) and p["ext_end"] < d["through"]
    assert done[-1]["ext_end"] == ps[-1]["ext_end"] == edge and ps[-1]["live"]
    assert all(p["va"] and p["va"][0] >= p["poc"] >= p["va"][1] for p in ps)


# ---- the drawing: drawTpo on the server's answers ---------------------------------------------------------------------

DRAW_JS = """
const vm = require('vm'), fs = require('fs');
const g = {};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), g);
const runs = JSON.parse(fs.readFileSync(process.argv[2], 'utf8')), out = [];
for (const run of runs) {
  // the chart: the answer's bars 8 px apart, 8 px a point; each profile drawn alone, its horizontal lines logged
  const ts = { logicalToCoordinate: (i) => i * 8, options: () => ({ barSpacing: 8 }) };
  const series = { priceToCoordinate: (p) => (7100 - p) * 8 };
  out.push(run.tpo.profiles.map((p) => {
    const log = [];
    let path = [];
    const c = { fillStyle: '', strokeStyle: '', lineWidth: 1, font: '', textAlign: '', textBaseline: '', dash: [],
      save() {}, restore() {}, setLineDash(a) { this.dash = a; }, beginPath() { path = []; }, moveTo(x, y) { path.push([x, y]); },
      lineTo(x, y) { path.push([x, y]); }, closePath() {}, fill() {}, fillRect() {}, strokeRect() {}, fillText() {},
      stroke() { if (path.length === 2 && path[0][1] === path[1][1]) log.push([path[0][0], path[1][0], path[0][1], this.strokeStyle, this.lineWidth, this.dash]); } };
    g.drawTpo(c, { width: 1e7, height: 1e5 }, { timeScale: () => ts }, series,
      { tpo: { ...run.tpo, profiles: [p] }, bars: run.bars, periodMs: run.tpo.col, set: run.set });
    return log;
  }));
}
console.log(JSON.stringify(out));
"""


def _drawn(tmp_path, *runs) -> list:
    """Each run's profiles, each drawn alone: its horizontal lines [x1, x2, y, color, width, dash]."""
    f = tmp_path / "runs.json"
    f.write_text(json.dumps(list(runs)))
    r = subprocess.run(["node", "-e", DRAW_JS, str(WEB / "studies.js"), str(f)], capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _chart(s) -> dict:
    """The server's answer (test_tpo._run: 5-minute ES bars ending Oct 16 2026 12:07 CT) with the chart's bars, every
    bar open it was built from."""
    _, open_of, d = _run(s)
    return {"tpo": d, "bars": [{"t": t} for t in sorted(open_of.values())]}


def _lines(log, p) -> dict:
    """A profile's POC line and its VAH and VAL lines, by their y."""
    Y = lambda x: round((7100 - x) * 8)   # noqa: E731
    poc = [x for x in log if x[3] == YELLOW and x[2] == Y(p["poc"])]
    va = [[x for x in log if x[3] == TEAL and x[2] == Y(v)] for v in p["va"]]
    assert len(poc) == 1 and all(len(v) == 1 for v in va), log
    return {"poc": poc[0], "vah": va[0][0], "val": va[1][0]}


@needs_node
def test_extended_vah_and_val_run_through_the_next_session_and_stop_where_the_poc_does(tmp_path):
    """Extend VAH/VAL on: every profile's VAH and VAL lines from where they start to where Extend POC ends its POC (an
    earlier session's at the open of the next session's last bar, the last completed session's one bar past the latest
    bar), dashed, 1 wide, in the Value Area Color, as in their own session. Off: to their own end, as before, whatever
    Extend POC does; on with Extend POC off: the same ends as with it on. Wide letters: never short of them, as the POC."""
    base = {"ShowValueArea": True, "ShowLive": True}
    off, on = _chart(base), _chart({**base, "ExtendPoc": True})
    sets = {k: {**DEFAULTS, **v} for k, v in {"plain": {}, "va": {EXT: True}, "wide": {EXT: True, "LetterWidthBars": 50}}.items()}
    old = {k: v for k, v in DEFAULTS.items() if k not in (EXT, LABEL)}   # a schema cached before the settings
    logs = _drawn(tmp_path, {**off, "set": sets["plain"]}, {**on, "set": sets["plain"]}, {**off, "set": sets["va"]},
                  {**on, "set": sets["va"]}, {**on, "set": sets["wide"]}, {**on, "set": old})
    neither, poc_only, va_only, both, wide, before = ([_lines(log, p) for log, p in zip(run, on["tpo"]["profiles"])] for run in logs)
    bars = [b["t"] for b in on["bars"]]

    def X(ms):   # a bar's open: its x; past the last bar, on by the bar period
        return round(8 * (bars.index(ms) if ms in bars else len(bars) - 1 + (ms - bars[-1]) / on["tpo"]["col"]))

    ps = on["tpo"]["profiles"]
    assert len(ps) == 19 and ps[-1]["live"]
    for i, p in enumerate(ps):
        own, ext = neither[i]["poc"][1], X(p["ext_end"])
        for k in ("vah", "val"):
            line = both[i][k]
            assert line[3:] == [TEAL, 1, [2, 2]] and line[3:] == neither[i][k][3:]   # its own style, width and color
            assert line[0] == neither[i][k][0] == both[i]["poc"][0]                   # from where it starts
            assert line[1] == both[i]["poc"][1] == ext > own                          # to where the POC's ends
            assert va_only[i][k][1] == ext and va_only[i]["poc"][1] == own            # Extend POC off: the same
            assert neither[i][k][1] == poc_only[i][k][1] == before[i][k][1] == own    # off: its own end
            assert wide[i][k][1] == wide[i]["poc"][1] >= ext                          # never short of the letters
        assert poc_only[i]["poc"] == both[i]["poc"] and before[i] == poc_only[i]
    assert any(wide[i]["vah"][1] > X(p["ext_end"]) for i, p in enumerate(ps))
    # the last completed session's run on through the developing one to the latest bar, the others through the next only
    assert both[-2]["vah"][1] == X(on["tpo"]["through"] + on["tpo"]["col"]) == round(len(bars) * 8)
    assert all(both[i]["vah"][1] < X(on["tpo"]["through"]) for i in range(len(ps) - 2))


# ---- the tags: TpoPrimitive.priceAxisViews with the app's state -------------------------------------------------------

def _tag(p) -> tuple:
    return ((7100 - p) * 8, _px(p))


@needs_node
def test_the_extended_and_developing_vah_and_val_get_tags_in_their_color():
    """After the POCs' tags: the last completed session's VAH and VAL (Extend VAH/VAL), then the developing profile's,
    in the Value Area Color with black or white text, at their prices to the tick. Extend VAH/VAL off (the default): the
    developing profile's only."""
    va = _answer(ShowLive=True, ShowValueArea=True, ExtendPoc=True)
    ps = va["tpo"]["profiles"]
    live, last = ps[-1], ps[-2]
    assert live["live"] and not last["live"] and last["ext_end"] > va["tpo"]["through"]
    assert all(p["ext_end"] <= va["tpo"]["through"] for p in ps[:-2])   # the earlier ones end before the latest bar
    out = _tags(on=_case(va, set={EXT: True}), off=_case(va), gold=_case(va, set={EXT: True, "VaColor": "#ffcc00"}),
                poc_off=_case(va, set={EXT: True, "PocAxisLabel": False}))
    want = [_tag(p) for p in (last["poc"], live["poc"], *last["va"], *live["va"])]
    assert [(t["raw"], t["text"]) for t in out["on"]] == want
    assert [t["back"] for t in out["on"]] == [YELLOW] * 2 + [TEAL] * 4
    assert [t["fg"] for t in out["on"]] == ["#000000"] * 2 + ["#ffffff"] * 4 and all(t["visible"] for t in out["on"])
    assert [(t["raw"], t["text"]) for t in out["off"]] == want[:2] + want[-2:]
    assert [t["back"] for t in out["gold"][2:]] == ["rgba(255, 204, 0, 1)"] * 4 and {t["fg"] for t in out["gold"][2:]} == {"#000000"}
    assert [(t["raw"], t["text"], t["back"]) for t in out["poc_off"]] == [(*w, TEAL) for w in want[2:]]


@needs_node
def test_no_tags_without_the_lines_or_the_extension_or_with_the_setting_off():
    """Show Value Area off (no value area in the answer), the labels off, the study off or hidden, a daily chart: no
    VAH/VAL tag. Extend VAH/VAL on without Show Developing: the last completed session's alone, with or without Extend
    POC; after the session the day's own. A schema from before the settings: the labels on, Extend VAH/VAL off."""
    va = _answer(ShowLive=True, ShowValueArea=True, ExtendPoc=True)
    plain = _answer(ShowLive=True, ExtendPoc=True)
    done = _answer(ShowValueArea=True)
    after = {"tpo": _run({"ShowValueArea": True}, end=datetime(2026, 10, 16, 16, 7))[2]}
    after["bars"] = [{"t": after["tpo"]["through"]}]
    old = {k: v for k, v in DEFAULTS.items() if k not in (EXT, LABEL)}
    out = _tags(plain=_case(plain, set={EXT: True}), label_off=_case(va, set={EXT: True, LABEL: False}),
                study_off=_case(va, set={EXT: True}, on=False), daily=_case(va, set={EXT: True}, time=False),
                done=_case(done, set={EXT: True}), done_off=_case(done), after=_case(after, set={EXT: True}),
                old={**va, "set": old})
    pocs = [_tag(p["poc"]) for p in va["tpo"]["profiles"][-2:]]
    assert [(t["raw"], t["text"]) for t in out["plain"]] == [_tag(p["poc"]) for p in plain["tpo"]["profiles"][-2:]]
    assert {t["back"] for t in out["plain"]} == {YELLOW}
    assert [(t["raw"], t["text"]) for t in out["label_off"]] == pocs
    assert out["study_off"] == [] and out["daily"] == [] and out["done_off"] == []
    last = done["tpo"]["profiles"][-1]
    assert not last["live"] and [(t["raw"], t["text"], t["back"]) for t in out["done"]] == [(*_tag(v), TEAL) for v in last["va"]]
    ps = after["tpo"]["profiles"]
    assert ct(ps[-1]["x0"]).day == 16 and not any(p["live"] for p in ps)
    assert [(t["raw"], t["text"]) for t in out["after"]] == [_tag(v) for v in ps[-1]["va"]]
    assert [(t["raw"], t["text"]) for t in out["old"]] == pocs + [_tag(v) for v in va["tpo"]["profiles"][-1]["va"]]


@needs_node
def test_the_tags_stack_with_the_poc_and_the_live_price_a_tick_apart():
    """The developing VAH a tick above its POC and the VAL a tick below, an alert's tag a tick above the POC (at the
    VAH): each a whole tag from the next, centred on their prices, in price order; the live price's label (and the
    countdown) on the POC itself: the tags go around it, none over it."""
    live = _answer(ShowLive=True, ShowValueArea=True)
    d = json.loads(json.dumps(live["tpo"]))
    poc = d["profiles"][-1]["poc"]
    d["profiles"][-1]["va"] = [poc + 0.25, poc - 0.25]
    out = _tags(near=_case({**live, "tpo": d}, near=poc))
    n, h = out["near_near"], out["near_near"]["height"]
    assert len(n["mine"]) == 3 and n["raw"][1:] == [(7100 - poc - 0.25) * 8, (7100 - poc + 0.25) * 8]
    ys = sorted(n["mine"] + n["other"])
    assert all(b - a >= h - 1e-9 for a, b in zip(ys, ys[1:]))
    assert abs(sum(ys) / 4 - (sum(n["raw"]) + n["otherRaw"]) / 4) < 1e-9   # centred on their prices
    order = sorted(range(3), key=lambda i: n["raw"][i])
    assert sorted(n["mine"]) == [n["mine"][i] for i in order] and order == [1, 0, 2]   # in price order: VAH, POC, VAL
    a = out["near_anchor"]
    slots = [a["anchor"] + k * h for k in range(2)]
    ys = a["mine"] + a["other"]
    assert all(abs(y - s) >= h - 1e-9 for y in ys for s in slots)
    assert all(abs(y - z) >= h - 1e-9 for y, z in combinations(ys, 2))


# ---- the page --------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    from amt_parity import synth
    from chartsrv.models import Bar
    from chartsrv.store import Store
    from test_plus_price import _playwright, _sim_server
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("tpo_va")
    shots = Path(os.environ.get("TPO_VA_SHOTS") or tmp)
    shots.mkdir(parents=True, exist_ok=True)
    now = datetime.now(sessions.CT).replace(tzinfo=None, second=0, microsecond=0) - timedelta(minutes=3)
    bars = synth(12, 5, now)
    have = {b.t for b in bars}
    # the latest weekday before today with its whole session stored: replayed from its 11:30, the session before it done
    day = next(d for d in (now.date() - timedelta(days=k) for k in range(1, 9))
               if d.weekday() < 5 and all(epoch_ms(datetime(d.year, d.month, d.day, 8, 30) + timedelta(minutes=m)) in have
                                          for m in (0, 389)))
    at = epoch_ms(datetime(day.year, day.month, day.day, 11, 30))
    with _sim_server(tmp / "data") as port:
        shift = 6900.0 - bars[-1].c   # ending where the simulator trades on
        st = Store(tmp / "data" / "chart.db")
        st.insert_bars_if_missing("ES", [Bar(t=b.t, o=b.o + shift, h=b.h + shift, l=b.l + shift, c=b.c + shift, v=b.v) for b in bars])
        st.close()
        r = subprocess.run(["node", str(HERE / "tpo_va_extend_page.js"), str(port), str(shots), str(at)],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == [] and out["wrapped"]
    return out, shots


TEAL_HEX, YELLOW_HEX = "#008080", "#ffff00"   # as the canvas gives back its strokeStyle


def _page_lines(a, p) -> dict:
    """A profile's POC, VAH and VAL lines as the page drew them: [x1, x2, y, color, width, dash], by their start and y."""
    def one(y, color):
        got = [s for s in a["strokes"] if s[0] == p["xL"] and s[2] == y and s[3] == color]
        assert len(got) == 1, (p, a["strokes"])
        return got[0]
    return {"poc": one(p["pocYr"], YELLOW_HEX), **({"vah": one(p["vaYr"][0], TEAL_HEX), "val": one(p["vaYr"][1], TEAL_HEX)} if p["va"] else {})}


def _want(a, ext) -> list:
    """The tags the page should have, in order: the POCs (the last completed session's extended, the developing one's),
    then the last completed session's VAH and VAL with Extend VAH/VAL on, then the developing one's."""
    ps = a["profiles"]
    live, last = ps[-1], ps[-2]
    assert live["live"] and not last["live"]
    pocs = [p["pocY"] for p in ps if p["live"] or (p["poc_ext"] and p["poc_end"] > a["through"])]
    vas = [y for p in ps if p["va"] and (p["live"] or (ext and p["ext_end"] > a["through"])) for y in p["vaY"]]
    return pocs + vas


def _teal(colors):
    (rgb, share), *_ = colors
    return rgb == [0, 128, 128] and share > 0.5


def test_the_page_extends_the_value_area_and_tags_it(walk):
    out, shots = walk
    assert out["saved"] == {"tab": {"ShowLive": True, "ShowValueArea": True, "ExtendPoc": True}, "ext": False, "label": True}
    off, on = out["off"], out["on"]
    assert off["set"][EXT] is False and on["set"][EXT] is True and on["same"]   # a redraw: the same answer
    ps = on["profiles"]
    last = ps[-2]
    # the last completed session's lines: off, the VAH and VAL end with their session; on, they run with its POC to the
    # latest bar, from where they started, as dashed, as wide and in the same color
    lo, ln = _page_lines(off, last), _page_lines(on, last)
    assert lo["poc"] == ln["poc"] and ln["poc"][1] >= on["latest"] > lo["vah"][1]
    for k in ("vah", "val"):
        assert ln[k][1] == ln["poc"][1] and ln[k][0] == lo[k][0] == last["xL"] and ln[k][3:] == lo[k][3:] == [TEAL_HEX, 1, [2, 2]]
        assert lo[k][1] < ln[k][1]
    # the tags: off, the POCs' and the developing VAH and VAL's; on, the last completed session's VAH and VAL too
    for a, ext in ((off, False), (on, True)):
        assert [t["raw"] for t in a["tpo"]] == _want(a, ext) and all(t["visible"] for t in a["tpo"])
    assert len(off["tpo"]) == 4 and len(on["tpo"]) == 6
    assert [t["back"] for t in on["tpo"]] == [YELLOW] * 2 + [TEAL] * 4 and [t["fg"] for t in on["tpo"][2:]] == ["#ffffff"] * 4
    fmt = [_px(p) for p in (*last["va"], *ps[-1]["va"])]
    assert [t["text"] for t in on["tpo"][2:]] == fmt
    assert all(_teal(c) for c in on["colors"][2:]), on["colors"]
    assert (shots / "tpo_va_extended.png").stat().st_size > 20_000


def test_the_tags_stack_on_the_page(walk):
    out, _ = walk
    s = out["stacked"]
    assert s["alert"] and abs(s["alert"]["raw"] - s["profiles"][-2]["vaY"][0]) < 6   # a tick above the extended VAH
    ys = sorted(t["at"] for t in s["all"])
    assert len([t for t in s["all"] if t["tpo"]]) == 6
    assert all(b - a >= s["height"] - 1e-6 for a, b in zip(ys, ys[1:]))   # no tag over another
    if s["anchor"]:   # the live price's label: none over it
        slots = [s["anchor"][0] + k * s["height"] for k in range(s["anchor"][1])]
        assert all(abs(y - z) >= s["height"] - 1e-6 for y in ys for z in slots)


def test_the_labels_off_and_the_value_area_off_hide_the_tags(walk):
    out, _ = walk
    lo, ln = out["labelOff"], out["labelOn"]
    assert lo["same"] and ln["same"] and lo["set"][LABEL] is False   # a redraw, not asked again
    assert [t["back"] for t in lo["tpo"]] == [YELLOW] * 2 and len(ln["tpo"]) == 6
    assert lo["strokes"] == ln["strokes"]   # the lines as they were
    nv = out["noVa"]
    assert not any(p["va"] for p in nv["profiles"]) and [t["back"] for t in nv["tpo"]] == [YELLOW] * 2
    assert not any(s[3] == TEAL_HEX for s in nv["strokes"])


def test_extend_poc_off_the_value_area_extends_all_the_same(walk):
    out, shots = walk
    a = out["vaOnly"]
    ps = a["profiles"]
    assert not any(p["poc_ext"] for p in ps) and a["set"][EXT] is True
    ln = _page_lines(a, ps[-2])
    assert ln["poc"][1] < a["latest"] <= ln["vah"][1] == ln["val"][1]
    assert [t["raw"] for t in a["tpo"]] == _want(a, True) and [t["back"] for t in a["tpo"]] == [YELLOW] + [TEAL] * 4


def test_the_dialog_has_them_in_visuals_beside_the_pocs(walk):
    out, shots = walk
    d = out["dialog"]
    assert d["names"][d["names"].index("ExtendPoc") + 1] == EXT and d["names"][d["names"].index("PocAxisLabel") + 1] == LABEL
    assert d[EXT] == {"group": "Visuals", "label": "Extend VAH/VAL Through Next RTH Session", "checked": False}
    assert d[LABEL] == {"group": "Visuals", "label": "VAH/VAL labels on price axis", "checked": True}
    assert (shots / "tpo_va_settings.png").stat().st_size > 20_000
