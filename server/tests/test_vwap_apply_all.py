"""Apply to all charts for the chart's VWAPs (session, RTH, weekly, monthly, quarterly, yearly), as the Indicators dialog
offers it for the other indicators: a VWAP's settings (its bands, lines, fills and prices on the scale) go to the VWAP of
the same anchor period in the same place on every tab of every chart, layout and workspace (the first weekly VWAP to
each chart's first weekly VWAP, the second to the second); each keeps its key and its eye, a chart without one is left as
it is. web/layout.js tkVwPut and web/app.js vwPlace, vwAllHere and the dialog's adapter run in node; the page itself (a
two-chart layout and another tab) is test_vwap_page.py's."""
import json
from pathlib import Path

from test_hunt_web_chart import needs_node, run_app
from test_vwap_chart import BARS, DRAW, STUBS

LAYOUT = (Path(__file__).resolve().parents[2] / "web" / "layout.js").read_text()


def layout_part(name: str, kind: str = "function") -> str:
    start = LAYOUT.index(f"\n{kind} {name}") + 1
    end = LAYOUT.index("\n}\n", start) + 2 if kind == "function" else LAYOUT.index("\n", start)
    return LAYOUT[start:end]


PUT_JS = """
/*LAYOUT*/
const wk = (color, m = 1) => ({ anchor: 'week', bands: [{ on: true, m }, { on: false, m: 2 }, { on: false, m: 3 }], plots: { v: { color } } });
const rec = { anchor: 'week', mode: 'pct', bands: [{ on: true, m: 0.5 }, { on: true, m: 1 }, { on: true, m: 1.5 }], plots: { v: { color: '#00ff00', width: 3 } } };
const st = { ve: false, vr: true, vw_2: true, vw_3: false, vw_5: true };   // vw_3 hidden (its key there, off), no vw_4
const set = { vw_2: { anchor: 'month' }, vw_3: wk('#111111'), vw_5: wk('#222222') };
const out = {
  first: tkVwPut(set, st, { k: 0, rec }),             // the chart's first weekly VWAP: vw_3 (vw_2 is its monthly), hidden or not
  second: tkVwPut(set, st, { k: 1, rec }),            // its second: vw_5
  third: tkVwPut(set, st, { k: 2, rec }) === set,     // none: the set as it was
  session: tkVwPut({}, { ve: false }, { k: 0, rec: { ...rec, anchor: 'session' } }),   // the session VWAP, on or off, never set
  rth: tkVwPut({ vr: { anchor: 'rth', plots: { v: { color: '#4dd0e1' } } } }, {}, { k: 0, rec: { ...rec, anchor: 'rth' } }),
  fresh: tkVwPut({}, { vw_2: true }, { k: 0, rec }),   // a weekly VWAP never set: it starts at week
  gone: tkVwPut(set, { vr: true }, { k: 0, rec }) === set,   // its key not on the chart: none
  same: (() => { const s2 = tkVwPut(set, st, { k: 0, rec }); return tkVwPut(s2, st, { k: 0, rec }) === s2; })(),
  bad: [tkVwPut(set, st, null) === set, tkVwPut(set, st, { k: -1, rec }) === set, tkVwPut(set, st, { k: 0, rec: {} }) === set],
};
console.log(JSON.stringify(out));
"""


@needs_node
def test_a_vwaps_settings_go_to_the_vwap_of_its_period_in_the_same_place():
    """tkVwPut: the first weekly VWAP's settings go to another chart's first weekly VWAP (vw_3, its vw_2 a monthly one,
    hidden or not), the second to its second; one it doesn't have, or a VWAP taken off, changes nothing. The session and
    RTH VWAPs take it on or off, set before or not; a VWAP never set is weekly, as it starts. The same again: the same
    set back."""
    from test_avwap import node
    out = node(PUT_JS.replace("/*LAYOUT*/", layout_part("TK_VW_RE", "const") + "\n" + layout_part("tkVwPut")))
    rec = {"anchor": "week", "mode": "pct", "bands": [{"on": True, "m": 0.5}, {"on": True, "m": 1}, {"on": True, "m": 1.5}],
           "plots": {"v": {"color": "#00ff00", "width": 3}}}
    assert out["first"]["vw_3"] == rec and out["first"]["vw_5"]["plots"]["v"]["color"] == "#222222" and out["first"]["vw_2"] == {"anchor": "month"}
    assert out["second"]["vw_5"] == rec and out["second"]["vw_3"]["plots"]["v"]["color"] == "#111111"
    assert out["third"] and out["gone"] and out["same"] and out["bad"] == [True, True, True]
    assert out["session"] == {"ve": {**rec, "anchor": "session"}} and out["rth"] == {"vr": {**rec, "anchor": "rth"}}
    assert out["fresh"] == {"vw_2": rec}


HERE_JS = """
const tabs = (o) => o;
let saved = 0, shown = 0;
var TK_CELL = null, TK_MULTI = false, workspaces = null;
const store = {}, local = { set: (k, v) => { store[k] = v; } }, rawLocal = (k, d) => (k in store ? JSON.parse(store[k]) : d);
const saveTabs = () => { saved += 1; }, vwSave = () => {}, vwShowAll = () => { shown += 1; };
S.tabs = [{ id: 'a', own: {} }, { id: 'b', own: { st: { ve: true, vw_2: true, vw_4: true }, vwaps: { vw_2: { anchor: 'month' }, vw_4: { anchor: 'week' } } } },
  { id: 'c', link: true }, { id: 'd', own: { st: { ve: true }, vwaps: {} } }];
S.tab = 0;
const ownTab = () => S.tabs[S.tab];
store.vwaps = JSON.stringify({ vw_2: { anchor: 'week', plots: { v: { color: '#123456' } } } });
store.studies = JSON.stringify({ vw_2: true });
// this chart: the session and RTH VWAPs, a weekly one and a monthly one; the weekly's bands set in the dialog
S.st = { ve: true, vr: true, vw_2: true, vw_3: true };
S.vwSet = vwSetClean({ vw_2: { anchor: 'week', plots: { v: { color: '#ffb74d' } } }, vw_3: { anchor: 'month' } });
const a = vwAdapter('vw_2');
(async () => {
  const freeze = await a.applyAll({ ...vwDlgValues(vwOf('vw_2')), m2: 2.5, b2: true, mode: 'Percentage' });
  vwAllHere(freeze);
  const out = { freeze: { vw: freeze.vw, key: freeze.key, anchor: freeze.anchor, k: freeze.k, rec: freeze.rec },
    msg: a.allMessage(), here: vwOf('vw_2'), tabB: S.tabs[1].own.vwaps, tabD: S.tabs[3].own.vwaps, shared: JSON.parse(store.vwaps), saved, shown,
    month: vwPlace('vw_3'), ve: vwPlace('ve') };
  S.st.vw_5 = true; S.vwSet = { ...S.vwSet, vw_5: vwClean({ anchor: 'week' }, 'vw_5') };
  out.secondMsg = vwAdapter('vw_5').allMessage();
  out.secondPlace = vwPlace('vw_5');
  console.log(JSON.stringify(out));
})();
"""


@needs_node
def test_apply_to_all_from_the_dialog_on_this_charts_tabs_and_shared_set():
    """The weekly VWAP's settings applied: the dialog's Apply first (this chart's vw_2, its percent bands 1 and 2.5),
    then on each other tab of its own the weekly VWAP in the same place (tab b's vw_4: its vw_2 is monthly), none on a
    tab without one, and in the chart's shared set (its linked tabs'). The message names the VWAP by its period and
    place: "The weekly VWAP", "The second weekly VWAP"."""
    out = run_app([*DRAW, "VW_MODES", "vwSchema", "vwDlgValues", "vwDlgRecord", "vwFresh", "VW_STUDY", "VW_STUDY_NAMES", "vwAdapter", "vwPlace",
                   "vwAllHere"], STUBS.replace("/*BARS*/", json.dumps(BARS)) + "const setWhere = () => 'this tab', hideStudy = () => {};\n/*APP*/\n"
                  + layout_part("TK_VW_RE", "const") + "\n" + layout_part("tkVwPut") + "\n" + HERE_JS)
    f = out["freeze"]
    assert f["vw"] is True and f["key"] == "vw_2" and f["anchor"] == "week" and f["k"] == 0
    assert f["rec"] == out["here"] and out["here"]["mode"] == "pct" and out["here"]["bands"][1] == {"on": True, "m": 2.5}
    assert out["tabB"]["vw_4"] == f["rec"] and out["tabB"]["vw_2"] == {"anchor": "month"}
    assert out["tabD"] == {} and out["shared"]["vw_2"] == f["rec"] and out["saved"] == 1
    assert out["msg"].startswith("The weekly VWAP on every tab of every chart, layout and workspace takes these settings")
    assert out["secondMsg"].startswith("The second weekly VWAP on every tab") and out["secondPlace"] == {"anchor": "week", "k": 1}
    assert out["month"] == {"anchor": "month", "k": 0} and out["ve"] == {"anchor": "session", "k": 0}
    assert json.dumps(out["here"]) == json.dumps(f["rec"])
