"""The watchlist's rows with Vol and the Ext hours move on a second line, as on a phone: four columns at their full size
(Symbol, Last, Chg, Chg%) whatever is ticked; Vol under Last, the pre- or after-hours move under Chg and Chg%, the
header's second line to sort by them; a row with nothing for that line keeps one. web/watchlist.js in node
(web_harness.js), and the page in Chrome through Playwright (wl_stacked_page.js) at 1400 and 1100 wide and on phones of
390 and 360. WL_STACKED_SHOTS: where the page's screenshots go (default: the test's temp dir)."""
import itertools
import json
import os
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

import pytest

from test_hunt_web_ui import node
from test_plus_price import _playwright, _sim_server

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

# The quotes as the server sends them (exthours.py): DELL and HPQ after hours, AAPL in the pre-market, MSFT in the
# session, SPY after its close with no trade since, SPX an index with no volume, ES1! a future; AAPL+MSFT a formula (no
# volume). The local store: saved (wlCols as an older version saved it), else empty.
QUOTES_JS = """
const q = (s, last, prev, vol, extra = {}) => ({ s, last, prev, chg: last - prev, pct: (last - prev) / prev * 100, vol, ts: 1, src: 'yahoo', rt: 'live', ...extra });
const ext = (close, rprev, last, k) => ({ reg_close: close, reg_prev: rprev, chg: close - rprev, pct: (close - rprev) / rprev * 100,
  ext: last, ext_chg: last - close, ext_pct: (last - close) / close * 100, ext_t: 1794958860000, ext_k: k });
const quotes = {
  DELL: q('DELL', 310.48, 334.91, 19.76e6, ext(295.28, 334.91, 310.48, 'post')),
  HPQ: q('HPQ', 27.9, 28.9, 8.12e6, ext(27.94, 28.9, 27.9, 'post')),
  AAPL: q('AAPL', 356.0, 354.07, 50.2e6, ext(354.07, 349.08, 356.0, 'pre')),
  MSFT: q('MSFT', 496.13, 492.5, 20.3e6),
  SPY: q('SPY', 718.78, 722.29, 70.1e6, { reg_close: 718.78, reg_prev: 722.29, chg: -3.51, pct: -3.51 / 722.29 * 100 }),
  SPX: q('SPX', 7201.09, 7237.17, null),
  'ES1!': q('ES1!', 7210.75, 7254.5, 1.62e6, { src: 'ninjatrader' }),
};
const saved = typeof SAVED === 'undefined' ? {} : SAVED, store = new Map(Object.entries(saved));
const menus = [], props = {};
const w = makeWatchlist(WEB, { quotes, env: { menu: (x, y, items) => menus.push(items),
  local: { get: (k, d) => store.get(k) ?? d, set: (k, v) => store.set(k, v) } } });
w.root.style.setProperty = (k, v) => { props[k] = v; };
w.list.setDoc({ lists: [{ id: 'm', name: 'M', items: ['###STOCKS', 'DELL', 'HPQ', 'AAPL', 'MSFT', 'SPY', '###OTHER', 'ES1!', 'SPX', 'AAPL+MSFT'] }],
  flags: {}, names: {}, version: 1 });
const body = w.root.querySelector('.wl-body'), head = w.root.querySelector('.wl-head');
const rowsOnly = () => body.children.filter((e) => e.dataset.i != null && e.querySelector('.tk').textContent);
const order = () => rowsOnly().map((e) => e.querySelector('.tk').textContent);
const twos = () => rowsOnly().filter((e) => e.classList.contains('two')).map((e) => e.querySelector('.tk').textContent);
const line2 = () => Object.fromEntries(rowsOnly().map((e) => { const g = (c) => e.querySelector(`.${c}`);
  return [g('tk').textContent, [g('vol').textContent, `${g('xchg').dataset.k || ''} ${g('xchg').textContent}`.trim(), `${g('xpct').dataset.k || ''} ${g('xpct').textContent}`.trim()]]; }));
const labels = () => menus.at(-1).filter((x) => x && x.label).map((x) => `${x.check ? '[x] ' : ''}${x.label}`);
const more = () => w.root.querySelector('#wl-more').onclick();
const pick = (label) => { more(); const it = menus.at(-1).filter((x) => x && x.label).find((x) => x.label === label || x.label.startsWith(`${label} `)); it.fn(); return it; };
const sortBy = (col) => head.listeners.click.forEach((f) => f({ target: { closest: () => ({ dataset: { col } }) } }));
const classes = () => ['stacked', 'wide', 'wider', 'hide-chg', 'hide-pct', 'hide-vol', 'hide-xchg', 'hide-xpct'].filter((c) => w.root.classList.contains(c));
const ticks = { vol: 'Volume', xchg: 'Ext hours change', xpct: 'Ext hours %', chg: 'Change column', pct: 'Change % column' };
// ⋯'s ticks to these (each one clicked that differs)
const setCols = (want) => { for (const [c, on] of Object.entries(want)) { more(); const it = menus.at(-1).find((x) => x && x.label === ticks[c]); if (!!it.check !== on) it.fn(); } };
"""
COMBOS = list(itertools.product([False, True], repeat=3))   # (vol, xchg, xpct)


@needs_node
def test_four_columns_at_their_size_whatever_is_ticked():
    """Every combination of Vol, Ext and Ext% on and off: the grid is Symbol, Last, Chg and Chg% (named lines the cells
    are placed by), no smaller font for more numbers; the header's second line only with one of them on. Chg or Chg%
    off: its column stays while the line under it is on."""
    out = node(QUOTES_JS + f"""
const o = {{}};
for (const [vol, xchg, xpct] of {json.dumps(COMBOS)}) {{
  setCols({{ vol, xchg, xpct }});
  o[[vol, xchg, xpct].map(Number).join('')] = {{ cols: props['--wl-cols'], cls: classes() }};
}}
setCols({{ vol: false, xchg: true, xpct: false, chg: false }}); o.noChgExt = {{ cols: props['--wl-cols'], cls: classes() }};
setCols({{ xchg: false }}); o.noChg = {{ cols: props['--wl-cols'], cls: classes() }};
setCols({{ pct: false, xpct: true }}); o.noPctExt = {{ cols: props['--wl-cols'], cls: classes() }};
out(o);
""")
    for vol, xchg, xpct in COMBOS:
        o = out["".join(str(int(x)) for x in (vol, xchg, xpct))]
        names = re.findall(r"\[(\w+)\] minmax\(0, [\d.]+fr\)", o["cols"])
        assert names == ["sym", "last", "chg", "pct"], o
        assert len(re.findall(r"minmax", o["cols"])) == 4
        assert ("stacked" in o["cls"]) == (vol or xchg or xpct), o
        assert "wide" not in o["cls"] and "wider" not in o["cls"]
        hidden = {c for c in ("vol", "xchg", "xpct") if f"hide-{c}" in o["cls"]}
        assert hidden == {c for c, on in zip(("vol", "xchg", "xpct"), (vol, xchg, xpct)) if not on}
    # Chg off, Ext on: the column stays for the line under it; both off: it goes
    assert re.findall(r"\[(\w+)\]", out["noChgExt"]["cols"]) == ["sym", "last", "chg", "pct"] and "hide-chg" in out["noChgExt"]["cls"]
    assert re.findall(r"\[(\w+)\]", out["noChg"]["cols"]) == ["sym", "last", "pct"] and "stacked" not in out["noChg"]["cls"]
    assert re.findall(r"\[(\w+)\]", out["noPctExt"]["cols"]) == ["sym", "last", "pct"] and "hide-pct" in out["noPctExt"]["cls"]


@needs_node
def test_the_second_line_holds_the_volume_and_the_ext_move_and_only_when_there_is_one():
    """Vol under Last, the pre/post move under Chg and Chg%: a row with any of them ticked and something to show has a
    second line; one with nothing for it keeps one line (a future or a stock in the session with Vol off; SPX and a
    formula, which have no volume)."""
    out = node(QUOTES_JS + f"""
const o = {{ cells: line2() }};
for (const [vol, xchg, xpct] of {json.dumps(COMBOS)}) {{ setCols({{ vol, xchg, xpct }}); o[[vol, xchg, xpct].map(Number).join('')] = twos(); }}
setCols({{ vol: false, xchg: true, xpct: true }});
quotes.DELL = q('DELL', 301.2, 295.28, 3.1e6);   // the next morning's session: as any quote
w.list.onQuotes([quotes.DELL]);
o.session = twos();
quotes.HPQ = null;   // no quote
w.list.onQuotes([{{ s: 'HPQ' }}]);
o.noQuote = twos();
setCols({{ vol: true }});
o.volBack = twos();
out(o);
""")
    c = out["cells"]
    assert c["DELL"] == ["19.76M", "post +15.20", "post +5.15%"]   # from Last's 295.28
    assert c["HPQ"] == ["8.12M", "post -0.04", "post -0.14%"]
    assert c["AAPL"] == ["50.20M", "pre +1.93", "pre +0.55%"]
    assert c["MSFT"] == ["20.30M", "", ""] and c["SPY"] == ["70.10M", "", ""] and c["ES1!"] == ["1.62M", "", ""]
    assert c["SPX"] == ["", "", ""] and c["AAPL+MSFT"] == ["", "", ""]
    ext, vol = ["DELL", "HPQ", "AAPL"], ["DELL", "HPQ", "AAPL", "MSFT", "SPY", "ES1!"]
    for vo, xc, xp in COMBOS:
        want = [s for s in ["DELL", "HPQ", "AAPL", "MSFT", "SPY", "ES1!"] if (vo and s in vol) or ((xc or xp) and s in ext)]
        assert out["".join(str(int(x)) for x in (vo, xc, xp))] == want, (vo, xc, xp)
    assert out["session"] == ["HPQ", "AAPL"]   # DELL in the session, Vol off: one line again
    assert out["noQuote"] == ["AAPL"]
    assert out["volBack"] == ["DELL", "AAPL", "MSFT", "SPY", "ES1!"]   # ticked again: the rows as they are now


@needs_node
def test_sorting_by_vol_ext_and_ext_pct_from_the_header_and_the_menu():
    """The header's second line sorts as its first does (the biggest first, then the other way, then the list's order),
    within each section; nothing to sort by: at the bottom. ⋯'s Sort by (a phone has no header) has Volume while Vol
    is on, and Ext hours % while the Ext move is."""
    out = node(QUOTES_JS + """
const o = { head: head.children.map((x) => [x.dataset.col, x.textContent]) };
more(); o.sortOff = labels().filter((x) => x.includes('Sort by'));
setCols({ vol: true, xchg: true, xpct: true });
sortBy('vol'); o.vol = order(); o.sorted = JSON.parse(store.get('wlSort'));
sortBy('vol'); o.volUp = order();
sortBy('vol'); o.listOrder = order();
sortBy('xchg'); o.xchg = order();
sortBy('xpct'); o.xpct = order();
more(); o.sortOn = labels().filter((x) => x.includes('Sort by'));
pick('Sort by Volume'); o.menuVol = order(); o.stored = store.get('wlSort');
more(); o.sortVol = labels().filter((x) => x.includes('Sort by Volume'));
pick('Sort by Ext hours %'); o.menuXpct = order();
setCols({ vol: false });
more(); o.sortNoVol = labels().filter((x) => x.includes('Sort by'));
out(o);
""")
    assert out["head"] == [["sym", "Symbol"], ["last", "Last"], ["chg", "Chg"], ["pct", "Chg%"], ["vol", "Vol"], ["xchg", "Ext"], ["xpct", "Ext%"]]
    assert out["sortOff"] == ["Sort by Symbol", "Sort by Last", "Sort by Change %"]
    assert out["vol"] == ["SPY", "AAPL", "MSFT", "DELL", "HPQ", "ES1!", "SPX", "AAPL+MSFT"] and out["sorted"] == {"col": "vol", "dir": -1}
    assert out["volUp"] == ["HPQ", "DELL", "MSFT", "AAPL", "SPY", "ES1!", "SPX", "AAPL+MSFT"]
    assert out["listOrder"] == ["DELL", "HPQ", "AAPL", "MSFT", "SPY", "ES1!", "SPX", "AAPL+MSFT"]
    assert out["xchg"] == ["DELL", "AAPL", "HPQ", "MSFT", "SPY", "ES1!", "SPX", "AAPL+MSFT"]
    assert out["xpct"] == ["DELL", "AAPL", "HPQ", "MSFT", "SPY", "ES1!", "SPX", "AAPL+MSFT"]
    assert out["sortOn"] == ["Sort by Symbol", "Sort by Last", "Sort by Change %", "Sort by Volume", "[x] Sort by Ext hours % ▼"]
    assert out["menuVol"] == out["vol"] and json.loads(out["stored"]) == {"col": "vol", "dir": -1}
    assert out["sortVol"] == ["[x] Sort by Volume ▼"]
    assert out["menuXpct"] == out["xpct"]
    assert out["sortNoVol"] == ["Sort by Symbol", "Sort by Last", "Sort by Change %", "[x] Sort by Ext hours % ▼"]


@pytest.mark.parametrize("saved, ticked, cls", [
    # an older version's save, before the Ext hours columns: Vol on
    ({"chg": True, "pct": True, "vol": True}, ["[x] Change column", "[x] Change % column", "[x] Volume", "Ext hours change", "Ext hours %"],
     ["stacked", "hide-xchg", "hide-xpct"]),
    # the last version's, everything on
    ({"chg": True, "pct": True, "xchg": True, "xpct": True, "vol": True},
     ["[x] Change column", "[x] Change % column", "[x] Volume", "[x] Ext hours change", "[x] Ext hours %"], ["stacked"]),
    # Chg% off, Ext% on
    ({"chg": True, "pct": False, "xchg": False, "xpct": True, "vol": False},
     ["[x] Change column", "Change % column", "Volume", "Ext hours change", "[x] Ext hours %"], ["stacked", "hide-pct", "hide-vol", "hide-xchg"]),
    (None, ["[x] Change column", "[x] Change % column", "Volume", "Ext hours change", "Ext hours %"], ["hide-vol", "hide-xchg", "hide-xpct"]),
])
@needs_node
def test_a_saved_choice_of_columns_loads_as_it_was(saved, ticked, cls):
    out = node(f"const SAVED = {json.dumps({'wlCols': json.dumps(saved)} if saved else {})};" + QUOTES_JS + """
more();
out({ ticked: labels().slice(2, 7), cls: classes(), stored: store.get('wlCols') ?? null, twos: twos() });
""")
    assert out["ticked"] == ticked and out["cls"] == cls
    assert out["stored"] == (json.dumps(saved) if saved else None)   # loading saves nothing
    if saved and saved.get("vol"):
        assert out["twos"] == ["DELL", "HPQ", "AAPL", "MSFT", "SPY", "ES1!"]


# ---- the page --------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def page(tmp_path_factory):
    """One walk of the page (wl_stacked_page.js): what each step saw."""
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("wlstacked")
    shots = Path(os.environ.get("WL_STACKED_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    with _sim_server(tmp / "data", {"CHART_QUOTES_FEED": "none"}) as port:
        base = f"http://127.0.0.1:{port}"
        doc = json.loads(urllib.request.urlopen(f"{base}/api/watchlists", timeout=10).read())
        doc["lists"].insert(0, {"id": "stk", "name": "Stacked", "items": [
            "###STOCKS", "DELL", "HPQ", "AAPL", "MSFT", "SPY", "GOOGL", "NVDA", "AZO", "###OTHER", "ES1!", "NQ1!", "SPX", "AAPL+MSFT"]})
        doc["base"] = doc["version"]
        urllib.request.urlopen(urllib.request.Request(f"{base}/api/watchlists", data=json.dumps(doc).encode(), method="PUT",
                                                      headers={"Content-Type": "application/json"}), timeout=10)
        r = subprocess.run(["node", str(Path(__file__).with_name("wl_stacked_page.js")), str(port), str(shots)],
                           capture_output=True, text=True, timeout=900, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out


EXT = {"DELL", "HPQ", "AAPL", "NVDA", "AZO"}
VOL = {"DELL", "HPQ", "AAPL", "MSFT", "SPY", "GOOGL", "NVDA", "AZO", "ES1!", "NQ1!"}   # SPX and the formula: none
LIST = ["DELL", "HPQ", "AAPL", "MSFT", "SPY", "GOOGL", "NVDA", "AZO", "ES1!", "NQ1!", "SPX", "AAPL+MSFT"]
BY_VOL = ["NVDA", "SPY", "AAPL", "GOOGL", "MSFT", "DELL", "HPQ", "AZO", "ES1!", "NQ1!", "SPX", "AAPL+MSFT"]   # in each section
BY_EXT_PCT = ["DELL", "AAPL", "HPQ", "AZO", "NVDA", "MSFT", "SPY", "GOOGL", "ES1!", "NQ1!", "SPX", "AAPL+MSFT"]


def test_page_an_older_saved_choice_loads(page):
    """The first page load has wlCols as an older version saved it (Vol on, from before the Ext hours columns)."""
    d = page["desk"]["saved"]
    assert d["tabWatch"] == ["hide-xchg", "hide-xpct", "stacked"] and json.loads(d["stored"]) == {"chg": True, "pct": True, "vol": True}
    assert "✓Volume" in d["menu"] and "Ext hours change" in d["menu"] and "✓Change column" in d["menu"]
    assert [r["sym"] for r in d["rows"] if r["two"]] == [s for s in LIST if s in VOL]


@pytest.mark.parametrize("width", ["desk", "laptop"])
@pytest.mark.parametrize("combo", ["".join(map(str, c)) for c in itertools.product([0, 1], repeat=3)])
def test_page_the_grid_and_the_second_line(page, width, combo):
    """At 1400 and 1100 wide, each combination of Vol, Ext and Ext% (combo: those three, 1 on): four columns, the first
    line's numbers at 13 px; Vol under Last, Ext under Chg, Ext% under Chg%, right-aligned with them, smaller, below
    them; the header's second line likewise, only when one is on; one line (30 px) for a row with nothing on its
    second, two (40 px) for the others; nothing cut short (with a PC's scroll bar), tickers whole (a formula's name can
    be longer than its column, as before), no page scrolling sideways."""
    s = page[width]["combos"][combo]
    vol, xchg, xpct = (c == "1" for c in combo)
    assert s["tracks"] == 4 and s["errors"] == [] and not s["pageOverflow"]
    head = s["head"]
    assert [h["text"] for h in head if h["line"] == 1] == ["Symbol", "Last", "Chg", "Chg%"]
    line2 = [h["text"] for h in head if h["line"] == 2]
    assert line2 == [t for t, on in (("Vol", vol), ("Ext", xchg), ("Ext%", xpct)) if on]
    assert s["headHeight"] == (34 if vol or xchg or xpct else 26)
    for h in head:
        if h["line"] == 2:
            assert h["under"] == {"Vol": "Last", "Ext": "Chg", "Ext%": "Chg%"}[h["text"]] and h["alignedRight"], h
    for r in s["rows"]:
        want2 = (vol and r["sym"] in VOL) or ((xchg or xpct) and r["sym"] in EXT)
        assert r["two"] == want2 and r["height"] == (40 if want2 else 30), (combo, r)
        assert want2 or abs(r["lastMid"]) <= 1, r   # one line: in the middle of the row, as before
        assert r["fonts"] == {"last": "13px", "chg": "13px", "pct": "13px"}, r
        assert [c for c in r["clipped"] if c != "tk" or r["sym"] != "AAPL+MSFT"] == [] and (r["tkWhole"] or r["sym"] == "AAPL+MSFT"), r
        shown = {c["k"]: c for c in r["line2"]}
        assert set(shown) == ({"vol"} if vol and r["sym"] in VOL else set()) | {k for k, on in (("xchg", xchg), ("xpct", xpct)) if on and r["sym"] in EXT}
        for k, c in shown.items():
            assert c["under"] == {"vol": "last", "xchg": "chg", "xpct": "pct"}[k] and c["alignedRight"] and c["below"] and c["font"] == "11px", (r["sym"], c)
            assert not c["wordCut"], (r["sym"], c)   # "post -125.40" and "post -11.83%" whole at the panel's own width
        if want2 and xchg and r["sym"] in EXT:
            assert re.fullmatch(r"(pre|post) [+-]\d+\.\d\d", shown["xchg"]["text"]) and shown["xchg"]["word"] == shown["xchg"]["text"].split()[0]
            assert shown["xchg"]["color"] == r["chgColorOf"][shown["xchg"]["dir"]]   # up/down as the Chg cells


def test_page_the_cells_of_the_second_line(page):
    s = page["desk"]["combos"]["111"]
    c = {r["sym"]: [x["text"] for x in r["line2"]] for r in s["rows"]}
    assert c["DELL"] == ["19.76M", "post +15.20", "post +5.15%"] and c["HPQ"] == ["8.12M", "post -0.04", "post -0.14%"]
    assert c["AAPL"] == ["50.20M", "pre +1.93", "pre +0.55%"] and c["NVDA"] == ["359.53M", "post -17.66", "post -11.83%"]
    assert c["AZO"] == ["120.00K", "post -125.40", "post -3.27%"]
    assert c["MSFT"] == ["20.30M"] and c["GOOGL"] == ["40.80M"] and c["ES1!"] == ["1.62M"] and c["NQ1!"] == ["512.30K"]
    assert c["SPX"] == [] and c["AAPL+MSFT"] == []
    dell = next(r for r in s["rows"] if r["sym"] == "DELL")
    assert [x["dir"] for x in dell["line2"]] == ["", "up", "up"] and dell["volDim"]


def test_page_a_narrow_panel_cuts_the_word_not_the_number(page):
    """The panel dragged to 250 px, too narrow for "post -11.83%": the pre/post word is cut, each number stays whole."""
    n = page["desk"]["narrow"]
    assert {(x["sym"], x["k"]) for x in n} == {(s, k) for s in EXT for k in ("xchg", "xpct")}
    assert all(x["whole"] for x in n), n
    assert any(x["wordCut"] for x in n) and not all(x["wordCut"] for x in n)   # too narrow for some


def test_page_sorting_by_the_headers_second_line(page):
    d = page["desk"]
    order = lambda s: [r["sym"] for r in s["rows"]]   # noqa: E731  (sorted within each section)
    assert order(d["sortVol"]) == BY_VOL and "Vol ▼" in d["sortVol"]["head"]
    assert order(d["sortVolUp"]) == ["AZO", "HPQ", "DELL", "MSFT", "GOOGL", "AAPL", "SPY", "NVDA", "NQ1!", "ES1!", "SPX", "AAPL+MSFT"]
    assert "Vol ▲" in d["sortVolUp"]["head"]
    assert order(d["sortExt"]) == ["DELL", "AAPL", "HPQ", "NVDA", "AZO", "MSFT", "SPY", "GOOGL", "ES1!", "NQ1!", "SPX", "AAPL+MSFT"]
    assert "Ext ▼" in d["sortExt"]["head"]
    assert order(d["sortExtPct"]) == BY_EXT_PCT and "Ext% ▼" in d["sortExtPct"]["head"]
    assert json.loads(d["sortExtPct"]["stored"]["sort"]) == {"col": "xpct", "dir": -1}
    assert order(d["unsorted"]) == LIST


def test_page_two_line_rows_hover_select_mark_and_drag(page):
    """A two-line row: hovered and selected, its background is the whole row; the active chart's mark runs its height;
    in Edit list its grip is as tall as the row; dragged (the mouse) below the next row, the list's order changes."""
    d = page["desk"]["rowUse"]
    assert d["hover"]["two"] and d["hover"]["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") and d["hover"]["hit"] == "DELL"
    assert d["sel"]["cls"] and d["sel"]["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") and d["sel"]["detail"].startswith("▾ DELL")
    assert d["active"]["two"] and "inset" in d["active"]["shadow"] and d["active"]["sym"] == "ES1!"
    assert d["edit"]["row"] == 40 and d["edit"]["grip"] == 39 and d["edit"]["gripShown"]   # the row's height over its bottom line
    assert d["dragged"] == ["HPQ", "DELL"] + LIST[2:] and d["saved"][:4] == ["###STOCKS", "HPQ", "DELL", "AAPL"]
    assert d["draggedBack"] == LIST


@pytest.mark.parametrize("name", ["phone", "small"])
def test_page_phone(page, name):
    """At 390 and 360 wide: the rows as before (the symbol over its name, the price over its change and change %); Vol
    on a third line under the name, beside the pre/post move, when Volume is ticked and there is one; nothing cut short,
    nothing past the screen's edge; ⋯ Sort by Volume and Ext hours % sort."""
    p = page[name]
    w = {"phone": 390, "small": 360}[name]
    for key in ("both", "volOnly", "extOnly"):
        s = p[key]
        assert not s["pageOverflow"] and s["errors"] == []
        for r in s["rows"]:
            assert r["clipped"] == [] and r["tkWhole"] and r["right"] <= w, (key, r)
            assert r["fonts"] == {"last": "15px", "chg": "12.5px", "pct": "12.5px"}
            assert r["place"]["last"] == "1" and r["place"]["chg"] == "2" and r["place"]["pct"] == "2"
    rows = lambda s: {r["sym"]: r for r in s["rows"]}   # noqa: E731
    both = rows(p["both"])
    assert both["DELL"]["vol"] == {"text": "19.76M", "row": "3", "col": "1", "word": "vol", "underName": True}
    assert both["DELL"]["xchg"] == "post +15.20" and both["DELL"]["xpct"] == "post +5.15%" and both["DELL"]["xrow"] == "3"
    assert both["AZO"]["vol"]["text"] == "120.00K" and both["AZO"]["xchg"] == "post -125.40" and both["NVDA"]["xpct"] == "post -11.83%"
    assert both["MSFT"]["vol"]["text"] == "20.30M" and both["MSFT"]["xchg"] is None
    assert both["SPX"]["vol"] is None and both["SPX"]["lines"] == 2 and both["AAPL+MSFT"]["lines"] == 2
    assert both["DELL"]["lines"] == 3 and both["ES1!"]["lines"] == 3
    vol_only = rows(p["volOnly"])
    assert vol_only["DELL"]["vol"]["text"] == "19.76M" and vol_only["DELL"]["xchg"] is None and vol_only["DELL"]["lines"] == 3
    ext_only = rows(p["extOnly"])
    assert ext_only["DELL"]["vol"] is None and ext_only["DELL"]["xchg"] == "post +15.20" and ext_only["MSFT"]["lines"] == 2
    assert "Sort by Volume" in p["menu"] and "Sort by Ext hours %" in p["menu"] and "✓Volume" in p["menu"]
    assert [r["sym"] for r in p["sortVol"]["rows"]] == BY_VOL
    assert [r["sym"] for r in p["sortXpct"]["rows"]] == BY_EXT_PCT
