"""The TPO Profile's POC label on the price axis (this app's own setting, Visuals → POC label on price axis, on by
default; the NinjaTrader TPO Profile has none): the POC's price, to the tick, in a tag of the POC line's color with black
or white text, for the developing profile's POC and every POC line drawn on to the latest bar (Extend POC: the last
completed session's); none for a POC that ends with its session. The tags stack with the other price axis tags
(axisStack). web/studies.js's TpoPrimitive with web/app.js's state in node on the server's answers, the setting's schema
and validation, a saved chart's settings from before it, then the page itself in Chrome through Playwright
(tpo_poc_axis_page.js) on a sim server, replaying a stored day. TPO_POC_SHOTS: where the screenshots go (default: the
test's temp dir)."""
import json
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from test_hours_tpo_svp_gap import HERE, SERVER, WEB, _module
from test_hunt_web_chart import needs_node, run_app
from test_tpo import _run
from test_tpo_width import _draw, _lines

from chartsrv import sessions, tpo
from chartsrv.amt_runner import epoch_ms
from chartsrv.indicators import SCHEMA, by_name, clean

NAME = "PocAxisLabel"
YELLOW = "rgba(255, 255, 0, 1)"   # the default POC Color as drawTpo strokes it
DEFAULTS = {x["name"]: x["default"] for x in SCHEMA["tpo"]["settings"]}


# ---- the setting ----------------------------------------------------------------------------------------------------

def test_the_setting_sits_after_poc_color_on_by_default():
    names = [x["name"] for x in SCHEMA["tpo"]["settings"]]
    assert names[names.index("PocColor") + 1] == NAME
    x = by_name("tpo")[NAME]
    assert (x["group"], x["order"], x["label"], x["type"], x["default"]) == ("Visuals", 5, "POC label on price axis", "bool", True)
    d = x["description"]
    assert "has none" in d and "Show Developing" in d and "Extend POC" in d and "drawing only" in d
    assert "—" not in d and " ML " not in f" {d} "


def test_the_generator_puts_it_after_poc_color(tmp_path):
    """gen_nt_schema's EXTRA: after POC Color (then VAH/VAL labels on price axis: test_tpo_va_extend), in its group and
    order; the stored schema's is the generator's."""
    nt = _module(SERVER / "tools" / "gen_nt_schema.py")
    (tmp_path / "x.cs").write_text("""public class TatankaTpoProfile : Indicator
{
    protected override void OnStateChange()
    {
        if (State == State.SetDefaults)
        {
            PocColor = Brushes.Yellow;
            PolyColor = Brushes.Gray;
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
}
""")
    got = nt.parse(tmp_path / "x.cs", "tpo")
    assert [x["name"] for x in got] == ["PocColor", NAME, "VaAxisLabel", "PolyColor"]
    assert [x["name"] for x in nt.parse(tmp_path / "x.cs", "gap")] == ["PocColor", "PolyColor"]
    assert got[1] == by_name("tpo")[NAME]


def test_it_is_stored_as_other_settings_and_never_sent_to_the_engine():
    assert clean("tpo", {NAME: False}) == {NAME: False}
    assert clean("tpo", {NAME: True}) == {}   # the default: nothing stored
    for bad in (1, 0, "false", None):
        with pytest.raises(ValueError):
            clean("tpo", {NAME: bad})
    with pytest.raises(ValueError, match="unknown"):
        tpo.settings({NAME: True})   # /api/tpo refuses it: the page keeps it (TPO_DRAWING)
    assert NAME not in tpo.DEFAULTS


SAVED_JS = """
const baseOf = (k) => k, S = { symbol: 'ES', ind: { schema: %s, overrides: %s, symbols: {}, per_symbol: {} } };
let tab = {};
const tabSet = () => tab;
/*APP*/
const out = {};
for (const [name, t] of Object.entries(%s)) { tab = t; out[name] = indValues('tpo'); }
console.log(JSON.stringify(out));
"""


@needs_node
def test_settings_saved_before_it_get_it_on():
    """A chart (or the shared settings) saved before the setting existed has no PocAxisLabel: the default, on. One saved
    off stays off."""
    tabs = {"old": {"tpo": {"ShowLive": True, "ExtendPoc": True}}, "none": {}, "off": {"tpo": {"ShowLive": True, NAME: False}}}
    out = run_app(["indDefaults", "indSym", "indValues"],
                  SAVED_JS % (json.dumps({"tpo": SCHEMA["tpo"]}), json.dumps({"tpo": {"BlockMinutes": 15}}), json.dumps(tabs)))
    assert out["old"][NAME] is True and out["old"]["ShowLive"] is True and out["old"]["BlockMinutes"] == 15
    assert out["none"][NAME] is True
    assert out["off"][NAME] is False


# ---- the tags: TpoPrimitive.priceAxisViews with the app's state -------------------------------------------------------

TAGS_JS = (WEB / "studies.js").read_text() + """
let timeChart = true;
const S = { st: { tpo: true }, bars: [], spec: '30m', tpoSet: {}, tpo: null, symbol: 'ES',
  instruments: { ES: { symbol: 'ES', tick_size: 0.25, decimals: 2 } } };
const isTime = () => timeChart, indReady = () => true, specSeconds = () => 1800, candles = { attachPrimitive() {} };
/*APP*/
const series = { priceToCoordinate: (p) => (7100 - p) * 8 };   // 8 px a point
tpoPrim.attached({ series, chart: {}, requestUpdate() {} });
const tags = () => tpoPrim.priceAxisViews().map((v) => ({ y: v.coordinate(), raw: v.raw(), text: v.text(), back: v.backColor(),
  fg: v.textColor(), visible: v.visible() }));
const cases = /*CASES*/, out = {};
for (const [name, c] of Object.entries(cases)) {
  S.tpo = c.tpo; S.bars = c.bars; S.tpoSet = c.set; S.st.tpo = c.on ?? true; timeChart = c.time ?? true;
  axisStack.owners.clear(); axisStack.anchor = null;
  out[name] = tags();
  if (c.move) {   // a new answer: the developing POC moved
    S.tpo = { ...c.tpo, profiles: c.tpo.profiles.map((p) => (p.live ? { ...p, poc: c.move } : p)) };
    out[`${name}_moved`] = tags();
  }
  if (c.near != null) {   // another tag a tick away (an alert's), then the live price's label on the POC itself
    const other = {}, poc = c.near;
    axisStack.views(other, [{ coordinate: () => series.priceToCoordinate(poc + 0.25) }]);
    const mine = tpoPrim.priceAxisViews();
    axisStack.laid = false; axisStack.layout();
    const at = (t) => axisStack.pos.get(t);
    out[`${name}_near`] = { mine: mine.map(at), other: axisStack.owners.get(other).map(at), raw: mine.map((t) => t.raw()),
      otherRaw: series.priceToCoordinate(poc + 0.25), height: axisStack.height };
    axisStack.anchor = () => [series.priceToCoordinate(poc), 2];
    axisStack.laid = false; axisStack.layout();
    out[`${name}_anchor`] = { mine: mine.map(at), other: axisStack.owners.get(other).map(at), anchor: series.priceToCoordinate(poc) };
  }
}
console.log(JSON.stringify(out));
"""


def _tags(**cases) -> dict:
    return run_app(["inst", "px", "tpoPrim"], TAGS_JS.replace("/*CASES*/", json.dumps(cases)))


def _answer(**s) -> dict:
    """The server's answer on 5-minute bars of ES ending Oct 16 2026 12:07 CT (test_tpo._run): 15 outlines, 3 letter days
    and, with Show Developing, the developing profile; the chart's bars to its last closed one."""
    _, _, d = _run(s)
    bars = [{"t": d["through"] - i * 300_000} for i in range(50, -1, -1)]
    return {"tpo": d, "bars": bars}


def _case(d, **more) -> dict:
    return {**d, "set": {**DEFAULTS, **more.pop("set", {})}, **more}


def _px(p) -> str:
    return f"{round(p / 0.25) * 0.25:.2f}"


@needs_node
def test_the_developing_poc_and_the_extended_one_get_tags_in_the_lines_color():
    both = _answer(ShowLive=True, ExtendPoc=True)
    ps = both["tpo"]["profiles"]
    live, last = ps[-1], ps[-2]
    assert live["live"] and not last["live"] and last["poc_ext"] and live["poc"] != last["poc"]
    # earlier sessions' POCs run through the next session only: they end before the last closed bar
    assert all(p["poc_ext"] for p in ps[:-1]) and all(p["poc_end"] <= both["tpo"]["through"] for p in ps[:-2])
    move = live["poc"] + 3.25
    out = _tags(both=_case(both, move=move), blue=_case(both, set={"PocColor": "#3366cc"}))
    assert [(t["raw"], t["text"]) for t in out["both"]] == [((7100 - p["poc"]) * 8, _px(p["poc"])) for p in (last, live)]
    assert all(t["back"] == YELLOW and t["fg"] == "#000000" and t["visible"] for t in out["both"])
    assert all(t["y"] == t["raw"] for t in out["both"])   # nothing near them: at their prices
    # the line's own color as drawTpo strokes it, any POC Color: black text on a light one, white on a dark one
    assert {t["back"] for t in out["blue"]} == {"rgba(51, 102, 204, 1)"} and {t["fg"] for t in out["blue"]} == {"#ffffff"}
    drawn = _draw({"minutes": 5}, {"minutes": 5, "set": {"PocColor": "#3366cc"}})["logs"]
    assert _lines(drawn[0], YELLOW, 2) and _lines(drawn[1], "rgba(51, 102, 204, 1)", 2)
    # the developing POC moved (the next answer): its tag with it, the other where it was
    assert out["both_moved"][0] == out["both"][0]
    assert (out["both_moved"][1]["raw"], out["both_moved"][1]["text"]) == ((7100 - move) * 8, _px(move))


@needs_node
def test_a_poc_that_ends_with_its_session_gets_none():
    """Show Developing off: no developing profile, so the extended one alone; Extend POC off: the developing one alone;
    both off (the defaults): none. After the session (16:07) the day's POC, extended, is the one; the day before's ends
    with that session."""
    live = _answer(ShowLive=True)
    ext = _answer(ExtendPoc=True)
    after = {"tpo": _run({"ExtendPoc": True}, end=datetime(2026, 10, 16, 16, 7))[2]}
    after["bars"] = [{"t": after["tpo"]["through"]}]
    out = _tags(live=_case(live), ext=_case(ext), none=_case(_answer()), after=_case(after))
    assert [t["text"] for t in out["live"]] == [_px(live["tpo"]["profiles"][-1]["poc"])]
    assert [t["text"] for t in out["ext"]] == [_px(ext["tpo"]["profiles"][-1]["poc"])] and not ext["tpo"]["profiles"][-1]["live"]
    assert out["none"] == []
    ps = after["tpo"]["profiles"]
    assert datetime.fromtimestamp(ps[-1]["x0"] / 1000, sessions.CT).day == 16 and not any(p["live"] for p in ps)
    assert [t["text"] for t in out["after"]] == [_px(ps[-1]["poc"])]


@needs_node
def test_off_hidden_or_not_a_time_chart_none_and_an_older_schema_on():
    both = _answer(ShowLive=True, ExtendPoc=True)
    old = {k: v for k, v in DEFAULTS.items() if k != NAME}   # a schema cached before the setting: on
    out = _tags(off=_case(both, set={NAME: False}), study_off=_case(both, on=False), daily=_case(both, time=False),
                old={**both, "set": old}, none={"tpo": None, "bars": both["bars"], "set": DEFAULTS})
    assert out["off"] == [] and out["study_off"] == [] and out["daily"] == [] and out["none"] == []
    assert len(out["old"]) == 2


@needs_node
def test_every_poc_drawn_on_to_the_latest_bar_gets_its_own():
    """Two POC lines drawn on to the latest bar (a session's extension ending where the chart has no bar is drawn to the
    last one, as tpo_service.payload sends it): a tag each, in the answer's order. An outline of fewer than 2 rows is not
    drawn: none."""
    both = _answer(ShowLive=True, ExtendPoc=True)
    d = json.loads(json.dumps(both["tpo"]))
    edge = d["through"] + d["col"]
    d["profiles"][-3].update(poc_end=edge, poc_ext=True)
    thin = json.loads(json.dumps(d))
    thin["profiles"][0].update(poc_end=edge, poc_ext=True)
    thin["profiles"][0]["rows"] = thin["profiles"][0]["rows"][:1]
    out = _tags(two=_case({**both, "tpo": d}), thin=_case({**both, "tpo": thin}))
    assert [t["text"] for t in out["two"]] == [_px(p["poc"]) for p in d["profiles"][-3:]]
    assert out["thin"] == out["two"]


@needs_node
def test_the_tags_stack_with_the_others():
    """Another tag a tick above the developing POC (2 px): both spread a tag's height apart about their prices, neither
    over the other; the live price's label (and the countdown) on the POC itself: the POC's tag goes around it."""
    live = _answer(ShowLive=True)
    poc = live["tpo"]["profiles"][-1]["poc"]
    out = _tags(near=_case(live, near=poc))
    n, h = out["near_near"], out["near_near"]["height"]
    mine, other = n["mine"][-1], n["other"][0]
    assert other <= mine - h + 1e-9   # above it: higher price, smaller y; a whole tag apart
    assert abs((mine + other) / 2 - (n["raw"][-1] + n["otherRaw"]) / 2) < 1e-9   # centred on their prices
    a = out["near_anchor"]
    slots = [a["anchor"] + k * h for k in range(2)]
    assert all(abs(y - s) >= h - 1e-9 for y in a["mine"] + a["other"] for s in slots)


# ---- the page --------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def walk(tmp_path_factory):
    from amt_parity import synth
    from chartsrv.models import Bar
    from chartsrv.store import Store
    from test_plus_price import _playwright, _sim_server
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("tpo_poc")
    shots = Path(os.environ.get("TPO_POC_SHOTS") or tmp)
    shots.mkdir(parents=True, exist_ok=True)
    now = datetime.now(sessions.CT).replace(tzinfo=None, second=0, microsecond=0) - timedelta(minutes=3)
    bars = synth(12, 5, now)
    have = {b.t for b in bars}
    # the latest weekday before today with its whole session stored, and one before it: replayed from its 09:15
    day = next(d for d in (now.date() - timedelta(days=k) for k in range(1, 9))
               if d.weekday() < 5 and all(epoch_ms(datetime(d.year, d.month, d.day, 8, 30) + timedelta(minutes=m)) in have
                                          for m in (0, 389)))
    at = epoch_ms(datetime(day.year, day.month, day.day, 9, 15))
    with _sim_server(tmp / "data") as port:
        shift = 6900.0 - bars[-1].c   # ending where the simulator trades on
        st = Store(tmp / "data" / "chart.db")
        st.insert_bars_if_missing("ES", [Bar(t=b.t, o=b.o + shift, h=b.h + shift, l=b.l + shift, c=b.c + shift, v=b.v) for b in bars])
        st.close()
        r = subprocess.run(["node", str(HERE / "tpo_poc_axis_page.js"), str(port), str(shots), str(at)],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out, shots


def _drawn_right(tag):
    """The tag where the page has it: at its POC's price, the price to the tick, in the POC Color."""
    return (tag["want"] is not None and abs(tag["raw"] - tag["want"]["raw"]) < 1e-6 and tag["text"] == tag["want"]["text"]
            and tag["back"] == YELLOW and tag["fg"] == "#000000" and tag["visible"])


def _yellow(colors):
    """The tag's box on the axis as drawn: mostly the POC Color (its text black)."""
    (rgb, share), *_ = colors
    return rgb == [255, 255, 0] and share > 0.5


def test_the_developing_pocs_tag_on_the_axis_moves_with_it(walk):
    out, shots = walk
    assert out["saved"] == {"tab": {"ShowLive": True}, "label": True}   # saved before the setting: on
    steps = out["steps"]
    assert len(steps) >= 4
    for s in steps:
        live = [t for t in s["tags"] if t["live"]]
        assert len(live) == 1 and len(s["tags"]) == 1, s   # Extend POC off: the developing POC's alone
        assert _drawn_right(live[0]) and _yellow(s["colors"]), s
    pocs = [next(t for t in s["tags"] if t["live"])["poc"] for s in steps]
    assert len(set(pocs)) >= 2, pocs   # it moved, and its tag with it
    assert (shots / "tpo_poc_tag.png").stat().st_size > 20_000


def test_the_extended_poc_gets_its_own_tag_and_they_stack(walk):
    out, shots = walk
    e = out["extended"]
    assert e["wanted"] == len(e["tpo"]) == 2 and [t["live"] for t in e["tpo"]] == [False, True]
    assert e["tpo"][0]["ext"] and all(_drawn_right(t) for t in e["tpo"]) and all(_yellow(c) for c in e["colors"])
    # every other profile's POC ends with its session or the next: no tag
    assert sum(1 for p in e["profiles"] if p["live"] or (p["ext"] and p["end"] > e["through"])) == 2
    s = out["stacked"]
    mine, alert = next(t for t in s["tpo"] if t["live"]), s["alert"]
    assert alert and abs(alert["raw"] - mine["raw"]) < 6   # a tick apart
    assert mine["at"] - alert["at"] >= s["height"] - 1e-6
    ys = sorted(t["at"] for t in s["all"])
    assert all(b - a >= s["height"] - 1e-6 for a, b in zip(ys, ys[1:]))   # no tag over another
    assert (shots / "tpo_poc_tag_extended.png").stat().st_size > 20_000


def test_the_setting_and_the_hidden_lines_hide_it(walk):
    out, _ = walk
    assert out["off"]["tpo"] == [] and out["off"]["same"] and out["off"]["label"] is False   # a redraw, not asked again
    assert len(out["on"]["tpo"]) == 2 and out["on"]["same"]
    assert not out["noLive"]["live"] and [t["live"] for t in out["noLive"]["tpo"]] == [False]   # Show Developing off
    assert out["hidden"]["tpo"] == [] and out["hidden"]["st"] is False
    assert len(out["shown"]["tpo"]) == 2
    d = out["dialog"]
    assert d["group"] == "Visuals" and d["names"][d["names"].index("PocColor") + 1] == NAME
    assert d["label"] == "POC label on price axis" and d["checked"] is True


def test_a_saved_chart_keeps_it_on(walk):
    out, shots = walk
    r = out["reloaded"]
    assert r["tab"] == {"ShowLive": True, "ExtendPoc": True} and r["label"] is True
    assert r["wanted"] == len(r["tpo"]) >= 1 and all(_drawn_right(t) for t in r["tpo"])
    assert [p["poc"] for p in r["profiles"] if p["ext"] and not p["live"]] == [t["poc"] for t in r["tpo"] if not t["live"]]
    assert (shots / "tpo_poc_tag_live.png").stat().st_size > 20_000
