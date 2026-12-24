"""Indicator panes: a pane above the price pane (Move pane up past it, Shift+↑, Move
to new pane above), a pane collapsed to its header, and the Tatanka studies' pane controls (their legend row's ⋯: the
price pane up, down, maximized). Each kept on the copies' records (ta.js indPaneClean: up, fold, pmax), so a chart saved
before opens the same. web/app.js's parts and web/ta.js in node over the stand-in chart (ind_harness.py); the page
itself is test_pane_above_page.py's."""
import pytest
from test_ind_panes import DRAW, EDITS, PANES, needs_node, run

EDITS_MORE = EDITS + ["paneSz", "IND_FOLD_PX", "indPaneSizes", "ppRestore", "indPaneItems", "pricePaneItems"]

RECORD = r"""
const t = (pane) => indClean({ type: 'rsi', id: 'r1', pane }).pane ?? null;
console.log(JSON.stringify([t({ n: 0, up: true, fold: true, pmax: true }), t({ up: 1, fold: 'yes', pmax: 0 }), t({ g: 'price', pmax: true })]));
"""


@needs_node
def test_the_record_keeps_up_fold_and_the_price_panes_max():
    out = run([], RECORD)
    assert out == [{"n": 0, "up": True, "fold": True, "pmax": True}, None, {"g": "price", "pmax": True}]


LAYOUT = r"""
const c = (type, id, pane) => indClean({ type, id, v: 2, color: '#123456', ...(pane ? { pane } : {}) });
const look = () => { const lay = indPanes(), at = indPlaces(lay);
  return { above: lay.above, pmax: lay.pmax, panes: lay.panes.map((p) => [p.key, p.fold]), lib: Object.fromEntries([...at].map(([x, a]) => [x.id, [a.pane, a.lib, a.fold ?? false]])) }; };
const out = {};
S.indCfg = [c('rsi', 'r1', { n: 1 }), c('macd', 'm1', { n: 0, up: true }), c('atr', 'a1', { n: 2, fold: true }), c('ema', 'e1')];
out.one = look();
// a record that says up after one that doesn't (another device's older copy): the panes above first all the same
S.indCfg = [c('rsi', 'r1', { n: 0 }), c('macd', 'm1', { n: 1, up: true }), c('ema', 'e1', { pmax: true })];
out.two = look();
// saved before: none above, none collapsed, the price pane at the top
S.indCfg = [c('rsi', 'r1'), c('macd', 'm1')];
out.before = look();
// the panes made, the price pane moved below the one above it: the library's places
made.length = 0; nPanes = 1;
const moved = [];
chart.swapPanes = (i, j) => moved.push([i, j]);
S.indCfg = [c('rsi', 'r1', { n: 1 }), c('macd', 'm1', { n: 0, up: true })];
const byCopy = indsMake(indPanes());
out.made = { moved, pp: S.pp, at: S.indCfg.map((x) => byCopy.get(x).at) };
console.log(JSON.stringify(out));
"""


@needs_node
def test_the_panes_above_the_price_pane_come_first_and_the_price_pane_moves_below_them():
    """MACD's pane is above the price pane (up), RSI's and ATR's below (ATR's collapsed): the library's places are 0 for
    MACD's, 1 the price pane, 2 and 3 the others; the copies are made in their panes as before (MACD's first, made 1)
    and the price pane is then moved below MACD's. A record saying up after one that doesn't still goes first. A chart
    saved before has none above and the price pane at the top, as it was."""
    out = run(DRAW + PANES, LAYOUT)
    one = out["one"]
    assert one["above"] == 1 and one["panes"] == [["m1", False], ["r1", False], ["a1", True]]
    assert one["lib"] == {"m1": [1, 0, False], "e1": [0, 1, False], "r1": [2, 2, False], "a1": [3, 3, True]}
    assert out["two"]["above"] == 1 and [p[0] for p in out["two"]["panes"]] == ["m1", "r1"] and out["two"]["pmax"] is True
    assert out["before"] == {"above": 0, "pmax": False, "panes": [["r1", False], ["m1", False]],
                             "lib": {"r1": [1, 1, False], "m1": [2, 2, False]}}
    m = out["made"]
    assert m["moved"] == [[0, 1]] and m["pp"] == 1
    assert [(a["pane"], a["lib"]) for a in m["at"]] == [(2, 2), (1, 0)]


MOVES = r"""
let saved = 0;
const indsChanged = () => { saved += 1; }, indsSave = () => { saved += 1; };
const c = (type, id) => indClean({ type, id, v: 2, color: '#123456' });
const recs = () => Object.fromEntries(S.indCfg.map((x) => [x.id, x.pane ?? null]));
// the panes from the top, the price pane as 'P'
const shape = () => { const lay = indPanes(), out = lay.panes.map((p) => p.list.map((x) => x.id).join('+')); out.splice(lay.above, 0, `P:${lay.price.map((x) => x.id).join('+')}`); return out; };
S.indCfg = [c('rsi', 'r1'), c('macd', 'm1'), c('ema', 'e1')];
const out = { start: shape() };
indPaneMove('r1', -1);   out.rsiUp = { shape: shape(), recs: recs() };   // RSI's pane, the first below, goes above the price pane
indPaneMove('m1', -1);   out.macdUp = shape();
indPaneMove('m1', -1);   out.macdTop = shape();                           // MACD's to the top, past RSI's
indPaneMove('m1', -1);   out.stays = [shape(), saved];                     // at the top already: nothing
indPaneMove('r1', 1);    out.rsiDown = shape();                            // the last above goes below the price pane
pricePaneMove(-1);       out.priceUp = shape();                            // the price pane up past MACD's
pricePaneMove(-1);       out.priceTop = [shape(), saved];                  // at the top already
pricePaneMove(1);        out.priceDown = { shape: shape(), recs: recs() };
indMoveTo('e1', 'newUp'); out.emaAbove = { shape: shape(), rec: recs().e1 };   // the EMA from the price pane into a new pane right above it
indMoveTo('e1', 'price', 'price'); out.emaBack = { shape: shape(), rec: recs().e1 };
indMoveTo('r1', 'm1');   out.merged = shape();                             // RSI into MACD's pane (above): RSI's pane goes
indMoveTo('r1', 'newUp'); out.rsiNewUp = shape();                          // out of it to a new pane above MACD's
indPaneFold('r1', true); out.fold = recs();
indPaneMax('r1', true);  out.maxUnfolds = recs().r1;                       // maximized: expanded
indPaneFold('r1', true); out.foldUnmax = recs().r1;                        // collapsed: restored
pricePaneMax(true);      out.pmax = recs();
indPaneMove('m1', 1);    out.moveRestores = recs();
indRemove('r1');         out.removedAbove = shape();                       // the pane above removed (MACD's went below): none above
console.log(JSON.stringify(out));
"""


@needs_node
def test_moving_panes_past_the_price_pane_and_back_kept_on_the_records():
    """Move pane up on the first pane below the price pane puts it above (up on its copies); further up it changes
    places with the next one, at the top nothing; Move pane down on the last one above puts it below. The price pane
    moves too (each Tatanka study's Move pane up and down): the pane above it goes below, at the top nothing. Move to
    new pane above from the price pane: a pane right above it, back as it was after. A collapsed pane maximized is
    expanded; collapsing a maximized one restores it; Maximize pane on the price pane writes pmax on every copy, and any
    move restores it. The pane above removed: the price pane is at the top again."""
    out = run(DRAW + EDITS_MORE, MOVES)
    assert out["start"] == ["P:e1", "r1", "m1"]
    assert out["rsiUp"]["shape"] == ["r1", "P:e1", "m1"] and out["rsiUp"]["recs"] == {"r1": {"n": 0, "up": True}, "m1": {"n": 1}, "e1": None}
    assert out["macdUp"] == ["r1", "m1", "P:e1"] and out["macdTop"] == ["m1", "r1", "P:e1"]
    assert out["stays"][0] == out["macdTop"]
    assert out["rsiDown"] == ["m1", "P:e1", "r1"]
    assert out["priceUp"] == ["P:e1", "m1", "r1"] and out["priceTop"][0] == ["P:e1", "m1", "r1"] and out["priceTop"][1] == out["stays"][1] + 2
    assert out["priceDown"]["shape"] == ["m1", "P:e1", "r1"] and out["priceDown"]["recs"]["m1"] == {"n": 0, "up": True}
    assert out["emaAbove"]["shape"] == ["m1", "e1", "P:", "r1"] and out["emaAbove"]["rec"] == {"g": "e1", "n": 1, "up": True}
    assert out["emaBack"]["shape"] == ["m1", "P:e1", "r1"] and out["emaBack"]["rec"] is None
    assert out["merged"] == ["r1+m1", "P:e1"] and out["rsiNewUp"] == ["r1", "m1", "P:e1"]   # (a pane's copies in the list's order)
    assert out["fold"]["r1"] == {"n": 0, "up": True, "fold": True} and "fold" not in out["fold"]["m1"]
    assert out["maxUnfolds"] == {"n": 0, "max": True, "up": True} and out["foldUnmax"] == {"n": 0, "up": True, "fold": True}
    assert all(x["pmax"] for x in out["pmax"].values()) and "max" not in out["pmax"]["r1"]
    assert not any("pmax" in (x or {}) for x in out["moveRestores"].values())
    assert out["removedAbove"] == ["P:e1", "m1"]


SIZES = r"""
var layoutControls = () => {};
const set = [], opts = { layout: { panes: { enableResize: true } } }, cls = {};
let heights = [60, 500, 240];
chart.panes = () => heights.map((_, i) => ({ getStretchFactor: () => -1, setStretchFactor: (f) => { set[i] = f; } }));
chart.paneSize = (i) => ({ height: heights[i], width: 800 });
chart.options = () => opts;
chart.applyOptions = (o) => { opts.layout.panes.enableResize = o.layout.panes.enableResize; };
$ = () => ({ classList: { toggle: (k, on) => { cls[k] = on; } } });
const c = (type, id, pane) => indClean({ type, id, v: 2, color: '#123456', ...(pane ? { pane } : {}) });
const out = {};
S.pp = 1;
S.indCfg = [c('rsi', 'r1', { n: 0, up: true, h: 0.4 }), c('macd', 'm1', { n: 1, fold: true })];
indPaneSizes(indPanes());
out.fold = { set: [...set], fold: S.paneFold };
S.indCfg = [c('rsi', 'r1', { n: 0, up: true, h: 0.4 }), c('macd', 'm1', { n: 1, fold: true }), c('stoch', 's1', { g: 'm1', n: 1, fold: true })];
indPaneSizes(indPanes());
out.fold2 = [...set];
S.indCfg = [c('rsi', 'r1', { n: 0, up: true, h: 0.4, pmax: true }), c('macd', 'm1', { n: 1, pmax: true })];
indPaneSizes(indPanes());
out.pmax = { set: [...set], resize: opts.layout.panes.enableResize, cls: cls['pane-max'] };
console.log(JSON.stringify(out));
"""


@needs_node
def test_a_collapsed_pane_is_its_headers_height_and_the_price_pane_can_fill_the_chart():
    """RSI's pane above the price pane at 0.4, MACD's collapsed below it: the price pane 1, RSI's 0.4, MACD's the share
    that makes it 26 px of the 800 px the panes have (7 px and 19 a header row), 45 px with Stochastics in it too. The
    price pane maximized: it 1, the others a sliver, the separators fixed, the price pane's legend shown."""
    out = run(DRAW + EDITS_MORE, SIZES)
    rsi, price, macd = out["fold"]["set"]
    assert (rsi, price) == (0.4, 1) and out["fold"]["fold"] == [2]
    assert macd / (rsi + price + macd) * 800 == pytest.approx(26)
    assert out["fold2"][2] / sum(out["fold2"]) * 800 == pytest.approx(45)
    assert out["pmax"] == {"set": [0.003, 1, 0.003], "resize": False, "cls": False}


MENUS = r"""
let saved = 0;
const indsChanged = () => { saved += 1; };
const c = (type, id, pane) => indClean({ type, id, v: 2, color: '#123456', ...(pane ? { pane } : {}) });
var matchMedia = () => ({ matches: true });
const items = (xs) => xs.map((x) => (x === 'sep' ? '-' : `${x.label}${x.disabled ? ' [off]' : ''}${x.key ? ` (${x.key})` : ''}`));
S.indCfg = [c('macd', 'm1', { n: 0, up: true }), c('rsi', 'r1', { n: 1 }), c('stoch', 's1', { n: 2 }), c('atr', 'a1', { n: 3, fold: true }), c('ema', 'e1')];
const out = { macd: items(indPaneItems(indById('m1'))), rsi: items(indPaneItems(indById('r1'))), atr: items(indPaneItems(indById('a1'))),
  ema: items(indPaneItems(indById('e1'))), price: items(pricePaneItems()) };
S.indCfg = [c('ema', 'e1')];
out.none = items(pricePaneItems());
console.log(JSON.stringify(out));
"""


@needs_node
def test_the_menus_say_where_each_pane_can_go(tmp_path):
    """MACD's pane is at the top (above the price pane): Move pane up off, Move pane down on (it goes below the price
    pane); Move to pane below is not offered across the price pane (RSI's is merged into instead). RSI's, the first
    below: up on, its neighbour below Stochastics'. ATR's, collapsed and last: Expand pane, Move pane down off. An EMA
    on the price pane: the price pane's Move pane up, down and Maximize pane, then new panes above and below. With no
    indicator pane the price pane has nothing to move."""
    out = run(DRAW + EDITS_MORE, MENUS)
    assert out["macd"][:5] == ["Move pane up [off] (Shift+↑)", "Move pane down (Shift+↓)", "Maximize pane", "Collapse pane", "-"]
    assert "Move to pane below (RSI 14 3)" not in out["macd"] and "Merge into pane with RSI 14 3" in out["macd"]
    assert "Move to new pane above" not in out["macd"]   # alone in its pane
    assert out["rsi"][:2] == ["Move pane up (Shift+↑)", "Move pane down (Shift+↓)"] and "Move to pane below (Stochastics 14 3 7)" in out["rsi"]
    assert "Move to pane above (MACD 12 26 9)" not in out["rsi"] and "Merge into pane with MACD 12 26 9" in out["rsi"]
    assert out["atr"][:4] == ["Move pane up (Shift+↑)", "Move pane down [off] (Shift+↓)", "Maximize pane", "Expand pane"]
    assert out["ema"][:4] == ["Move pane up (Shift+↑)", "Move pane down (Shift+↓)", "Maximize pane", "-"]
    assert "Move to new pane above" in out["ema"] and "Move to new pane below" in out["ema"]
    assert out["price"] == ["Move pane up (Shift+↑)", "Move pane down (Shift+↓)", "Maximize pane"] and out["none"] == []
