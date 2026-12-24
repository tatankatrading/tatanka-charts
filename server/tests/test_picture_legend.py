"""A saved or posted chart picture leaves the price pane's study names out (the AMT Toolkit, Level Lines and the rest in
the top-left legend), while the screen keeps them: web/app.js chartImage, which both Save picture (the camera button,
Alt+S, the chart's menu) and Post to Discord draw with. Each indicator pane's header (its name and values, as before
the price pane's rows were added) is still written at its pane. chartImage runs in node over a stand-in page; the real
page's picture is read in Chrome by test_pane_page.py, test_ind_htf_page.py and test_index_levels_page.py."""
from test_hunt_web_chart import APP, needs_node, run_app

PICTURE_JS = r"""
const asked = [], said = [];
const ctx2d = () => new Proxy({ measureText: (s) => ({ width: s.length * 6 }), fillText: (t, x, y) => said.push([t, Math.round(y)]) },
  { get: (t, k) => (k in t ? t[k] : () => {}), set: (t, k, v) => { t[k] = v; return true; } });
const span = (text, color) => ({ textContent: text, style: { color } });
// a row of the page: where it is on screen, its text (its .lg-t's spans), the selectors that find it
const row = (sel, top, parts, pane = false) => ({ sel, hidden: false, classList: { contains: (c) => (c === 'pane-hd' ? pane : false) },
  getBoundingClientRect: () => ({ left: 10, top, width: 200, height: 16, bottom: top + 16 }),
  querySelector: () => ({ children: parts.map(([t, c]) => span(t, c)), textContent: parts.map(([t]) => t).join('') }) });
const rows = [row('#legend-st .lg-row', 30, [['Tatanka AMT Toolkit', '']]), row('#legend-st .lg-row', 48, [['Tatanka Level Lines', '']]),
  row('#legend-st .lg-row', 66, [['EMA 21', '#2962ff'], [' 6801.25', '#2962ff']]),
  row('#pane-hds .pane-hd', 420, [['RSI 14 3', '#b39ddb'], ['55.20', '#b39ddb']], true)];
const document = {
  createElement: () => ({ width: 0, height: 0, getContext: ctx2d }),
  querySelectorAll: (q) => { asked.push(q); const want = q.split(',').map((s) => s.trim()); return rows.filter((r) => want.includes(r.sel)); },
};
const chart = { takeScreenshot: () => ({ width: 800, height: 600 }) };
const css = () => '#000000', zs = () => 'CT', brand = { powered: false };
const $ = (s) => (s === '#chart' ? { getBoundingClientRect: () => ({ left: 0, top: 0, width: 800 }) } : { textContent: 'ES 5m', complete: false });
const ax = { full: { format: () => 'Nov 30, 10:00' } };
/*APP*/
chartImage();
console.log(JSON.stringify({ asked, said: said.map(([t]) => t) }));
"""


@needs_node
def test_the_picture_leaves_the_price_panes_study_names_out_and_keeps_the_pane_headers():
    """On a chart showing the AMT Toolkit, Level Lines and an EMA in its legend and an RSI in a pane: the picture writes
    the RSI pane's header (its name and value) and the title line, and none of the legend's study names: it never even
    reads the legend's rows."""
    out = run_app(["chartImage"], PICTURE_JS)
    said = " ".join(out["said"])
    assert "RSI 14 3" in said and "55.20" in said and "ES 5m   Nov 30, 10:00 CT" in said
    assert not any(n in said for n in ("Tatanka AMT Toolkit", "Tatanka Level Lines", "EMA 21", "6801.25"))
    assert all("#legend-st" not in q for q in out["asked"])


def test_save_picture_and_post_to_discord_draw_the_same_picture():
    """The camera button's Save picture (Alt+S, the chart's menu too) and Post to Discord both take chartImage, so
    neither carries the study names. No other call draws the chart's picture."""
    save = APP[next(i for i, s in enumerate(APP) if s.startswith("function savePicture")):][:10]
    post = APP[next(i for i, s in enumerate(APP) if s.startswith("async function postDiscord")):][:3]
    assert any("chartImage().toBlob" in s for s in save) and any("chartImage().toDataURL" in s for s in post)
    calls = [s for s in APP if "chartImage()" in s and not s.startswith("function chartImage") and not s.lstrip().startswith("//")]
    assert len(calls) == 2
