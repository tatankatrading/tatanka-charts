"""The TPO Profile's width settings, this app's own (the NinjaTrader TPO Profile has none): Width Mode, Letter Width
(Bars) and Profile Width (% of Session), in Visuals after X Offset. Drawing only: never sent to /api/tpo, a change
redraws. Their schema (the generator's EXTRA) and validation, the payload's poc_ext and block, and drawTpo
(web/studies.js) in node on a made-up chart (tests/tpo_draw.js): at the defaults it draws what it drew before them,
call for call; Bars 2 doubles every column; Percent 100 is 6 bars a letter on a 5-minute chart and 1 on a 30-minute
one; the POC and value area lines scale with the letters, an extended POC never ending short of them."""
import hashlib
import json
import re
import subprocess
from collections import Counter
from datetime import datetime
from itertools import pairwise

import pytest
from test_hours_tpo_svp_gap import HERE, ROOT, SERVER, WEB, _module
from test_hunt_web_chart import needs_node, run_app
from test_tpo import _run

from chartsrv import tpo
from chartsrv.amt_runner import epoch_ms
from chartsrv.indicators import SCHEMA, by_name, clean

WIDTH = ["WidthMode", "LetterWidthBars", "ProfileWidthPercent"]
POC, VA = "rgba(255, 255, 0, 1)", "rgba(0, 128, 128, 1)"
# sha256 of drawTpo's canvas calls on tests/tpo_draw.js's chart (5- and 30-minute bars) as drawn before the width
# settings (test_before_is_the_drawing_before_the_width_settings)
BEFORE = {5: "2082ca349a5fb6f2ef325d46bbd85b76d4427f46a11867ff86c811b033f803b5",
          30: "2a2232fe99c6fd2428caf6ced16a898acffa04dc6b484b0db036844c33a331bc"}


# ---- the settings ---------------------------------------------------------------------------------------------------

def test_the_width_settings_follow_x_offset_in_visuals():
    names = [x["name"] for x in SCHEMA["tpo"]["settings"]]
    i = names.index("XOffsetBars")
    assert names[i:i + 5] == ["XOffsetBars", *WIDTH, "ShowLive"]
    s = by_name("tpo")
    assert {n: (s[n]["group"], s[n]["label"], s[n]["type"], s[n].get("choices"), s[n].get("min"), s[n].get("max"),
                s[n]["default"]) for n in WIDTH} == {
        "WidthMode": ("Visuals", "Width Mode", "choice", ["Bars", "Percent"], None, None, "Bars"),
        "LetterWidthBars": ("Visuals", "Letter Width (Bars)", "float", None, 0.1, 50, 1.0),
        "ProfileWidthPercent": ("Visuals", "Profile Width (% of Session)", "int", None, 10, 300, 100)}
    d = {n: s[n]["description"] for n in WIDTH}
    assert "Bars: Letter Width (Bars)" in d["WidthMode"] and "Percent: Profile Width (% of Session)" in d["WidthMode"]
    assert "has none" in d["WidthMode"] and "drawing only" in d["WidthMode"]
    assert d["LetterWidthBars"].startswith("Used when Width Mode is Bars:")
    assert d["ProfileWidthPercent"].startswith("Used when Width Mode is Percent:")
    assert not any("—" in x or re.search(r"\bML\b", x) for x in d.values())


CS = """public class TatankaTpoProfile : Indicator
{
    protected override void OnStateChange()
    {
        if (State == State.SetDefaults)
        {
            XOffsetBars = 0;
            ShowLive = false;
        }
        else if (State == State.Configure)
        {
        }
    }

    [NinjaScriptProperty]
    [Display(Name = "X Offset (Bars)", GroupName = "Visuals", Order = 7)]
    public int XOffsetBars { get; set; }

    [NinjaScriptProperty]
    [Display(Name = "Show Developing (Current Day)", GroupName = "Visuals", Order = 8)]
    public bool ShowLive { get; set; }
}
"""


def test_the_generator_adds_them_after_x_offset_and_the_stored_ones_are_its(tmp_path):
    """gen_nt_schema.parse appends EXTRA's to the TPO's settings (only), in X Offset's group and order: right after it.
    The whole schema against the NinjaTrader sources is test_hours_tpo_svp_gap's (TATANKA_INDICATORS)."""
    nt = _module(SERVER / "tools" / "gen_nt_schema.py")
    (tmp_path / "x.cs").write_text(CS)
    got = nt.parse(tmp_path / "x.cs", "tpo")
    assert [x["name"] for x in got] == ["XOffsetBars", *WIDTH, "ShowLive"]
    assert [x["name"] for x in nt.parse(tmp_path / "x.cs", "gap")] == ["XOffsetBars", "ShowLive"]
    assert all((x["group"], x["order"]) == ("Visuals", 7) for x in got[1:4])
    stored = json.loads((SERVER / "chartsrv" / "nt_schema.json").read_text())["tpo"]["settings"]
    assert [x for x in stored if x["name"] in WIDTH] == got[1:4]


def test_validation_takes_the_schemas_limits():
    assert clean("tpo", {"WidthMode": "Percent", "LetterWidthBars": 2.5, "ProfileWidthPercent": 50}) == \
        {"WidthMode": "Percent", "LetterWidthBars": 2.5, "ProfileWidthPercent": 50}
    assert clean("tpo", {"WidthMode": "Bars", "LetterWidthBars": 1, "ProfileWidthPercent": 100}) == {}   # the defaults
    assert clean("tpo", {"LetterWidthBars": 0.1, "ProfileWidthPercent": 10}) == {"LetterWidthBars": 0.1, "ProfileWidthPercent": 10}
    assert clean("tpo", {"LetterWidthBars": 50, "ProfileWidthPercent": 300.0}) == {"LetterWidthBars": 50, "ProfileWidthPercent": 300}
    for bad in ({"WidthMode": "Pixels"}, {"WidthMode": "bars"}, {"WidthMode": 1}, {"LetterWidthBars": 0.09},
                {"LetterWidthBars": 0}, {"LetterWidthBars": 50.5}, {"LetterWidthBars": "2"}, {"LetterWidthBars": True},
                {"LetterWidthBars": float("nan")}, {"ProfileWidthPercent": 9}, {"ProfileWidthPercent": 301},
                {"ProfileWidthPercent": 50.5}, {"ProfileWidthPercent": None}):
        with pytest.raises(ValueError):
            clean("tpo", bad)
    for n in WIDTH:   # the engine has none of them: /api/tpo refuses them (the page never sends them)
        with pytest.raises(ValueError, match="unknown"):
            tpo.settings({n: by_name("tpo")[n]["default"]})


@needs_node
def test_every_tpo_setting_is_the_engines_or_a_drawing_one():
    """TPO_DRAWING (web/app.js) holds every setting the server's engine doesn't take: the page never sends those."""
    drawing = set(run_app(["TPO_DRAWING"], "/*APP*/\nconsole.log(JSON.stringify(TPO_DRAWING));"))
    assert set(WIDTH) <= drawing and not drawing & set(tpo.DEFAULTS)
    assert set(by_name("tpo")) == drawing | set(tpo.DEFAULTS)


# ---- the server's answer ----------------------------------------------------------------------------------------------

def test_the_payload_says_whether_the_poc_is_extended_and_the_block_size():
    for ext in (False, True):
        _, _, d = _run({"ExtendPoc": ext, "BlockMinutes": 15})
        assert d["block"] == 15 and any(p["poc_ext"] for p in d["profiles"]) == ext
        for p in d["profiles"]:
            plain = p["x0"] + p["cols"] * d["col"]
            assert p["poc_end"] > plain if p["poc_ext"] else p["poc_end"] == plain
    assert _run({})[2]["block"] == 30


# ---- the drawing ------------------------------------------------------------------------------------------------------

def _draw(*runs, studies=WEB / "studies.js") -> dict:
    r = subprocess.run(["node", str(HERE / "tpo_draw.js"), str(studies), json.dumps(list(runs))], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _logs(*runs) -> list:
    return _draw(*runs)["logs"]


def _digest(log) -> str:
    return hashlib.sha256(json.dumps(log, separators=(",", ":")).encode()).hexdigest()


def _rows(log) -> list[list]:
    """The letter boxes [x, y, w, h], row by row (a row's boxes share their y)."""
    rows = []
    for e in log:
        if e[0] == "rect":
            if not rows or rows[-1][0][1] != e[2]:
                rows.append([])
            rows[-1].append(e[1:5])
    return rows


def _lines(log, color, width=None) -> list[tuple]:
    """(x1, x2, y) of the horizontal lines drawn in a color (and width)."""
    return [(e[1][0][1], e[1][1][1], e[1][0][2]) for e in log
            if e[0] == "stroke" and len(e[1]) == 2 and e[2] == color and width in (None, e[3])]


def _outline(log) -> list:
    return [pt[1] for e in log if e[0] == "fill" for pt in e[1] if pt[0] != "Z"]


@needs_node
def test_at_the_defaults_it_draws_what_it_drew_before():
    none = {n: "__none__" for n in WIDTH}
    runs = [{"minutes": 5}, {"minutes": 30},
            {"minutes": 5, "set": none, "block": None},                           # an older server's schema and answer
            {"minutes": 5, "set": {"WidthMode": "Bars", "LetterWidthBars": 1}},
            {"minutes": 5, "set": {"WidthMode": "Pixels", "LetterWidthBars": 0.05}},   # out of range: the defaults
            {"minutes": 5, "set": {"LetterWidthBars": 51, "ProfileWidthPercent": 5}},
            {"minutes": 5, "set": {"LetterWidthBars": "2"}},
            {"minutes": 5, "set": {"LetterWidthBars": "NaN"}},
            {"minutes": 30, "set": {"WidthMode": "Percent"}},                        # 100% of 30-minute blocks: 1 bar
            {"minutes": 30, "set": {"WidthMode": "Percent", "ProfileWidthPercent": 301}}]
    logs = _logs(*runs)
    assert [_digest(x) for x in logs] == [BEFORE[r["minutes"]] for r in runs]
    assert Counter(e[0] for e in logs[0]) == {"rect": 118, "text": 118, "srect": 24, "stroke": 8, "fill": 1}
    assert {b[2] for row in _rows(logs[0]) for b in row} == {8}                     # one bar (8 px) a letter


@needs_node
def test_before_is_the_drawing_before_the_width_settings(tmp_path):
    """BEFORE is what web/studies.js drew before the commit that added the width settings (TPO_WIDTH): that one's
    drawTpo draws it, from git history where there is some (not in the public copy)."""
    log = subprocess.run(["git", "log", "--format=%H", "--reverse", "-S", "TPO_WIDTH", "--", "web/studies.js"], cwd=ROOT,
                         capture_output=True, text=True)
    added = log.stdout.split()[:1] if log.returncode == 0 else []
    old = subprocess.run(["git", "show", f"{added[0]}^:web/studies.js"], cwd=ROOT, capture_output=True) if added else None
    if not old or old.returncode or b"TPO_WIDTH" in old.stdout:
        pytest.skip("no git history of the drawing before the width settings here")
    (tmp_path / "studies.js").write_bytes(old.stdout)
    logs = _draw({"minutes": 5}, {"minutes": 30}, studies=tmp_path / "studies.js")["logs"]
    assert [_digest(x) for x in logs] == [BEFORE[5], BEFORE[30]]


@needs_node
def test_bars_2_doubles_every_column():
    one, two = _logs({"minutes": 5}, {"minutes": 5, "set": {"LetterWidthBars": 2}})
    r1, r2 = _rows(one), _rows(two)
    assert [len(r) for r in r1] == [len(r) for r in r2] and len(r1) == 22
    for a, b in zip(r1, r2):
        xl = a[0][0]
        assert b[0][0] == xl
        assert [(x - xl, y, w, h) for x, y, w, h in b] == [(2 * (x - xl), y, 2 * w, h) for x, y, w, h in a]
    xl = min(_outline(one))
    assert min(_outline(two)) == xl and [x - xl for x in _outline(two)] == [2 * (x - xl) for x in _outline(one)]
    # the letters' text in the middle of each box
    t1, t2 = [e for e in one if e[0] == "text"], [e for e in two if e[0] == "text"]
    assert [e[1] for e in t1] == [e[1] for e in t2]
    assert [e[2] for e in t2] == [x + w / 2 for r in r2 for x, _, w, _ in r]


@needs_node
@pytest.mark.parametrize("k", [0.5, 1.3, 2, 3, 6.7])
def test_boxes_abut_on_whole_pixels_at_any_width(k):
    for row in _rows(_logs({"minutes": 5, "set": {"LetterWidthBars": k}})[0]):
        assert all(isinstance(v, int) for b in row for v in b)
        assert all(a[0] + a[2] == b[0] for a, b in pairwise(row))          # no seams, no overlaps
        assert abs(sum(b[2] for b in row) - len(row) * 8 * k) <= 1


@needs_node
def test_percent_is_the_share_of_the_block_so_every_timeframe_looks_the_same():
    def pct(p, block=30, **more):
        return {"minutes": 5, "set": {"WidthMode": "Percent", "ProfileWidthPercent": p, **more}, "block": block}

    def bars(k, minutes=5):
        return {"minutes": minutes, "set": {"LetterWidthBars": k}}

    logs = _logs(pct(100), bars(6), pct(50), bars(3), pct(100, block=15), pct(100, block=None, BlockMinutes=60),
                 bars(12), pct(250), bars(15), {"minutes": 30, "set": {"WidthMode": "Percent", "ProfileWidthPercent": 200}},
                 bars(2, 30), {"minutes": 30})
    assert logs[0] == logs[1] and logs[2] == logs[3]                     # 5-minute bars, 30-minute blocks: 100% is 6 bars
    assert logs[4] == logs[3]                                            # the answer's block size: 15 minutes, 3 bars
    assert logs[5] == logs[6]                                            # an older answer: the setting's, 60 minutes
    assert logs[7] == logs[8] and logs[9] == logs[10]
    assert _digest(logs[11]) == BEFORE[30]
    # at 100% Nov 4's row of all 13 letters (08:30-15:00) spans the session: 78 five-minute bars, 624 px
    full = next(r for r in _rows(logs[0]) if len(r) == 13)
    assert full[-1][0] + full[-1][2] - full[0][0] == 78 * 8


def _poc(log):
    """The letter profiles' POC lines (solid, 2 px): [(x1, x2, y)], Nov 4's then Nov 5's."""
    return _lines(log, POC, 2)


@needs_node
def test_poc_and_value_area_ends_scale_with_the_letters():
    logs = _logs(*({"minutes": 5, "set": {"LetterWidthBars": k}} for k in (1, 2, 3)),
                 *({"minutes": 5, "set": {"LetterWidthBars": k}, "edit": {"0": {"poc_ext": False}}} for k in (1, 3)))
    for k, log in zip((1, 2, 3), logs):
        nov4, nov5 = _poc(log)
        assert nov4[1] - nov4[0] == 18 * 8 * k                          # 13 letters + 5 columns, not extended
        va = _lines(log, VA)
        assert [(a, b) for a, b, _ in va] == [nov4[:2]] * 2 + [(nov5[0], nov5[0] + 16 * 8 * k)] * 2   # 11 letters + 5
        assert nov5[1] == _poc(logs[0])[1][1]                           # extended one bar past the last bar: as it was
    # the outline's dashed one: extended to Nov 4 14:55, far past its widened end, where it was; not, its 9 + 3 columns
    assert _lines(logs[2], POC, 1) == _lines(logs[0], POC, 1)
    for k, log in zip((1, 3), logs[3:]):
        (a, b, _), = _lines(log, POC, 1)
        assert b - a == 12 * 8 * k


@needs_node
def test_an_extended_poc_never_ends_short_of_the_letters():
    """Nov 4's POC extended to one column past its 18 (19 bars) or to 60 bars: the longer of that and its own columns,
    never short of the letters (13 of them, 39 bars at 3 a letter). An answer without poc_ext (an older server's) is
    taken as not extended."""
    x0 = epoch_ms(datetime(2026, 11, 4, 8, 30))

    def run(k, end, ext=True, i="1"):
        return {"minutes": 5, "set": {"LetterWidthBars": k}, "edit": {i: {"poc_end": x0 + end * 300_000, "poc_ext": ext}}}
    logs = _logs(run(1, 19), run(3, 19), run(3, 60), run(1, 19, "__none__"), run(3, 60, "__none__"))
    assert [(p[0][1] - p[0][0]) // 8 for p in map(_poc, logs)] == [19, 54, 60, 18, 54]
    letters = max(x + w for r in _rows(logs[1])[:13] for x, _, w, _ in r)
    assert letters - _poc(logs[1])[0][0] == 39 * 8 and _poc(logs[1])[0][1] > letters
    old = _logs({"minutes": 5, "set": {"LetterWidthBars": 3}, "edit": {"2": {"poc_ext": "__none__"}}})[0]
    nov5 = _poc(old)[1]                                                  # Nov 5's: its 16 columns, not the server's end
    assert nov5[1] - nov5[0] == 16 * 3 * 8


@needs_node
def test_a_profile_widened_onto_the_chart_is_drawn():
    """Culling takes the widened end: Nov 4's profile, its 18 columns ending 12 bars left of the chart at 1 bar a
    letter (not drawn), comes onto it at 3 bars a letter."""
    at = ["2026-11-04T08:30:00", 30]
    one, three = _logs({"minutes": 5, "first": at}, {"minutes": 5, "first": at, "set": {"LetterWidthBars": 3}})
    assert len(_lines(one, VA)) == 2 and len(_poc(one)) == 1               # Nov 5's only
    assert len(_lines(three, VA)) == 4 and len(_poc(three)) == 2
    assert _poc(three)[0][1] == (54 - 30) * 8


@needs_node
def test_the_drawings_limits_are_the_schemas():
    w, s = _draw()["width"], by_name("tpo")
    for n in ("LetterWidthBars", "ProfileWidthPercent", "BlockMinutes"):
        assert w[n] == [s[n]["min"], s[n]["max"], s[n]["default"]], n
    assert w["BlockMinutes"] == [*tpo.RANGES["BlockMinutes"], tpo.DEFAULTS["BlockMinutes"]]


# ---- a change only redraws --------------------------------------------------------------------------------------------

APPLY_JS = """
const noop = () => {}, asked = [], drawn = [], prim = { update: noop };
const was = %s;
const S = { st: { dsma: false }, tpoSet: %s, gapSet: {}, hemaSets: {}, ifSet: {}, vpSet: {} };
const indSnap = () => ({ tpo: was, gap: {}, hema: {}, ifthen: {}, vp: {} });
const instKeys = () => [], vpKeys = () => [], vpRequest = noop;
const tpoRequest = () => asked.push('tpo'), tpoPrim = { update: () => drawn.push('tpo') };
const [indSets, renderTpoInfo, gapRequest, renderGapInfo, dsmaDraw, dsmaRequest, ifRequest, renderVpInfo, amtLayout,
  renderIfInfo, renderLlInfo, legend] = Array(12).fill(noop);
const gapPrim = prim, ifPrim = prim, llPrim = prim, vpPrim = () => prim;
/*APP*/
indApply();
console.log(JSON.stringify({ asked, drawn }));
"""

REQ_JS = """
const S = { st: { tpo: true }, symbol: 'ES', spec: '5m', rth: false, instruments: { ES: {} }, tpoSet: %s, replay: null };
const indReady = () => true, tpoPrim = { update() {} }, renderTpoInfo = () => {};
const asked = [];
const api = async (method, path) => { asked.push(path); return { profiles: [] }; };
/*APP*/
tpoRequest().then(() => console.log(JSON.stringify([...new URLSearchParams(asked[0].split('?')[1]).keys()])));
"""


@needs_node
@pytest.mark.parametrize("change", [{"WidthMode": "Percent"}, {"LetterWidthBars": 3}, {"ProfileWidthPercent": 50},
                                    {"WidthMode": "Percent", "ProfileWidthPercent": 200, "LetterWidthBars": 0.5}])
def test_a_width_change_redraws_without_asking_the_server(change):
    base = {**{x["name"]: x["default"] for x in SCHEMA["tpo"]["settings"]}}
    run = lambda new: run_app(["TPO_DRAWING", "indApply"], APPLY_JS % (json.dumps(base), json.dumps(new)))
    assert run({**base, **change}) == {"asked": [], "drawn": ["tpo"]}
    assert run({**base, **change, "ShowLive": True})["asked"] == ["tpo"]     # an engine setting: asked again


@needs_node
def test_the_request_carries_no_width_setting():
    sets = {**{x["name"]: x["default"] for x in SCHEMA["tpo"]["settings"]}, "WidthMode": "Percent", "LetterWidthBars": 4}
    sent = run_app(["replayUntil", "studyView", "TPO_DRAWING", "tpoSpecOk", "tpoBusy", "tpoRequest"], REQ_JS % json.dumps(sets))
    assert not set(sent) & set(WIDTH) and set(sent) - {"symbol", "spec"} == set(tpo.DEFAULTS)
