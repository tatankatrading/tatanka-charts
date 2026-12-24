"""The Ext hours watchlist columns, the details panel and the top row of a US stock outside regular hours (the quote's
fields from chartsrv/exthours.py). web/watchlist.js in node (web_harness.js), and the page in Chrome through Playwright
(ext_hours_page.js) at 1400 and 1100 wide and at phone widths. EXT_PAGE_SHOTS: where the page's screenshots go (default: the
test's temp dir)."""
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

# The quotes as the server sends them (exthours.py): DELL after hours, AAPL in the pre-market, SPY after its close with
# no trade since, MSFT in the session, SPX an index; AAPL+MSFT a formula of two of them.
QUOTES_JS = """
const q = (s, last, prev, extra = {}) => ({ s, last, prev, chg: last - prev, pct: (last - prev) / prev * 100, vol: 1e6, ts: 1, src: 'yahoo', rt: 'live', ...extra });
const ext = (close, rprev, last, k) => ({ reg_close: close, reg_prev: rprev, chg: close - rprev, pct: (close - rprev) / rprev * 100,
  ext: last, ext_chg: last - close, ext_pct: (last - close) / close * 100, ext_t: 1794958860000, ext_k: k });   // Tuesday 17 November 2026, 17:41 CT
const quotes = {
  DELL: q('DELL', 304.45, 336.66, ext(335.46, 336.66, 304.45, 'post')),
  HPQ: q('HPQ', 27.7, 28.9, ext(27.94, 28.9, 27.7, 'post')),
  AAPL: q('AAPL', 356.0, 354.07, ext(354.07, 349.08, 356.0, 'pre')),
  SPY: q('SPY', 718.78, 722.29, { reg_close: 718.78, reg_prev: 722.29, chg: -3.51, pct: -3.51 / 722.29 * 100 }),
  MSFT: q('MSFT', 496.13, 492.5),
  SPX: q('SPX', 7201.09, 7237.17),
  AVGO: q('AVGO', 1003, 1000, ext(1000, 1010, 1003, 'post')),   // down in the session, up after: a bigger move in price, a smaller one in %
};
const menus = [];
const w = makeWatchlist(WEB, { quotes, env: { menu: (x, y, items) => menus.push(items) } });
w.list.setDoc({ lists: [{ id: 'm', name: 'M', items: ['DELL', 'SPX', 'AAPL', 'HPQ', 'SPY', 'MSFT', 'AAPL+MSFT', 'AVGO'] }], flags: {}, names: {}, version: 1 });
const body = w.root.querySelector('.wl-body'), head = w.root.querySelector('.wl-head');
const cls = (e) => ['up', 'down'].filter((c) => e.className.split(' ').includes(c)).join('');
const row = (e) => { const g = (c) => e.querySelector(`.${c}`);
  return [g('tk').textContent, g('last').textContent, g('chg').textContent, g('pct').textContent,
    `${g('xchg').dataset.k || ''}|${g('xchg').textContent}|${cls(g('xchg'))}`, `${g('xpct').dataset.k || ''}|${g('xpct').textContent}`]; };
const rows = () => body.children.map(row);
const order = () => body.children.map((e) => e.querySelector('.tk').textContent);
const pick = (label) => { const items = menus.at(-1).filter((x) => x && x.label); const it = items.find((x) => x.label.startsWith(label)); it.fn(); return it; };
const more = () => w.root.querySelector('#wl-more').onclick();
const sortBy = (col) => head.listeners.click.forEach((f) => f({ target: { closest: () => ({ dataset: { col } }) } }));
const classes = () => ['stacked', 'wide', 'wider', 'hide-xchg', 'hide-xpct'].filter((c) => w.root.classList.contains(c));
"""


@needs_node
def test_the_ext_hours_columns_are_off_until_ticked_and_kept_per_device():
    """Off at first; ticked, a second line under Chg and Chg% (the header's "stacked"), never a smaller font."""
    out = node(QUOTES_JS + """
const o = { head: head.children.map((x) => [x.dataset.col, x.textContent]), start: classes() };
more();
o.labels = menus.at(-1).filter((x) => x && x.label).map((x) => `${x.check ? '[x] ' : ''}${x.label}`);
pick('Ext hours change');
o.one = classes();
more();
pick('Ext hours %');
o.both = classes();
more();
o.sortItems = menus.at(-1).filter((x) => x && x.label && x.label.startsWith('Sort by')).map((x) => x.label);
out(o);
""")
    assert out["head"] == [["sym", "Symbol"], ["last", "Last"], ["chg", "Chg"], ["pct", "Chg%"], ["vol", "Vol"], ["xchg", "Ext"],
                           ["xpct", "Ext%"]]
    assert out["start"] == ["hide-xchg", "hide-xpct"]
    assert out["labels"][2:7] == ["[x] Change column", "[x] Change % column", "Volume", "Ext hours change", "Ext hours %"]
    assert out["one"] == ["stacked", "hide-xpct"] and out["both"] == ["stacked"]
    assert out["sortItems"] == ["Sort by Symbol", "Sort by Last", "Sort by Change %", "Sort by Ext hours %"]


@needs_node
def test_the_cells_say_pre_or_post_with_the_signed_move_and_nothing_in_the_session():
    out = node(QUOTES_JS + """
more(); pick('Ext hours change'); more(); pick('Ext hours %');
const o = { rows: rows() };
quotes.DELL = q('DELL', 331.2, 336.66);   // the next morning's session: as any quote
w.list.onQuotes([quotes.DELL]);
o.session = row(body.children[0]);
out(o);
""")
    rows = {r[0]: r[1:] for r in out["rows"]}
    # Last is the regular session's price (At close); Chg and Chg% the regular session's change
    assert rows["DELL"] == ["335.46", "-1.20", "-0.36%", "post|-31.01|down", "post|-9.24%"]
    assert rows["HPQ"] == ["27.94", "-0.96", "-3.32%", "post|-0.24|down", "post|-0.86%"]
    assert rows["AAPL"] == ["354.07", "+4.99", "+1.43%", "pre|+1.93|up", "pre|+0.55%"]
    assert rows["SPY"] == ["718.78", "-3.51", "-0.49%", "||", "|"]   # its close, no trade since: empty
    assert rows["MSFT"] == ["496.13", "+3.63", "+0.74%", "||", "|"]   # in the session
    assert rows["SPX"] == ["7,201.09", "-36.08", "-0.50%", "||", "|"]   # an index
    assert rows["AAPL+MSFT"] == ["850.20", "+8.62", "+1.02%", "||", "|"]   # its parts' regular prices and changes
    assert rows["AVGO"] == ["1,000.00", "-10.00", "-0.99%", "post|+3.00|up", "post|+0.30%"]   # each its own color
    assert out["session"] == ["DELL", "331.20", "-5.46", "-1.62%", "||", "|"]


@needs_node
def test_sorting_by_the_ext_hours_columns():
    """By Ext%: the largest move first, then the other way; a symbol with none (in the session, an index, no trade since
    the close) at the bottom either way, in the list's order. By Ext (price), and back to the list's order."""
    out = node(QUOTES_JS + """
more(); pick('Ext hours change'); more(); pick('Ext hours %');
const o = {};
sortBy('xpct'); o.down = order();
sortBy('xpct'); o.up = order();
sortBy('xpct'); o.none = order();
sortBy('xchg'); o.chg = order();
sortBy('last'); o.last = order();
more(); o.menuSort = menus.at(-1).filter((x) => x && x.label && x.label.startsWith('Sort by Ext')).map((x) => [x.label, !!x.check]);
out(o);
""")
    assert out["down"] == ["AAPL", "AVGO", "HPQ", "DELL", "SPX", "SPY", "MSFT", "AAPL+MSFT"]
    assert out["up"] == ["DELL", "HPQ", "AVGO", "AAPL", "SPX", "SPY", "MSFT", "AAPL+MSFT"]
    assert out["none"] == ["DELL", "SPX", "AAPL", "HPQ", "SPY", "MSFT", "AAPL+MSFT", "AVGO"]
    assert out["chg"] == ["AVGO", "AAPL", "HPQ", "DELL", "SPX", "SPY", "MSFT", "AAPL+MSFT"]   # in price: AVGO's 3.00 first
    assert out["last"] == ["SPX", "AVGO", "AAPL+MSFT", "SPY", "MSFT", "AAPL", "DELL", "HPQ"]   # At close prices
    assert out["menuSort"] == [["Sort by Ext hours %", False]]


@needs_node
def test_the_details_panel_shows_the_close_and_the_move():
    out = node(QUOTES_JS + """
const walk = (e, f) => { f(e); for (const k of e.children || []) walk(k, f); };
const texts = () => { const t = []; walk(w.detail, (e) => { if (!e.children.length && e.textContent) t.push(e.textContent); }); return t; };
w.click(0);   // DELL
const o = { post: texts() };
w.click(2);   // AAPL
o.pre = texts();
w.click(5);   // MSFT: in the session
o.session = texts();
out(o);
""")
    post = out["post"]
    assert post[:2] == ["▾", "DELL"]
    assert post[post.index("At close"):post.index("At close") + 7] == [
        "At close", "335.46", "-1.20  -0.36%", "After hours", "304.45", "-31.01  -9.24%", "Tue 17:41 CT"]
    assert any("Prev close 336.66" in t for t in post)
    pre = out["pre"]
    assert pre[pre.index("At close"):pre.index("At close") + 6] == ["At close", "354.07", "+4.99  +1.43%", "Pre-market", "356.00", "+1.93  +0.55%"]
    assert any("Prev close 349.08" in t for t in pre)   # what the change is from: the close before the last one
    assert "At close" not in out["session"] and "496.13" in out["session"]


# ---- the page --------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def page(tmp_path_factory):
    """One walk of the page (ext_hours_page.js): what each step saw."""
    if _playwright():
        pytest.skip(_playwright())
    tmp = tmp_path_factory.mktemp("exthours")
    shots = Path(os.environ.get("EXT_PAGE_SHOTS") or tmp / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    with _sim_server(tmp / "data", {"CHART_QUOTES_FEED": "none"}) as port:
        base = f"http://127.0.0.1:{port}"
        doc = json.loads(urllib.request.urlopen(f"{base}/api/watchlists", timeout=10).read())
        doc["lists"].insert(0, {"id": "earn", "name": "Earnings", "items": [
            "###EARNINGS", "DELL", "HPQ", "AAPL", "###WATCHING", "SPY", "MSFT", "SPX", "ES1!"]})
        doc["base"] = doc["version"]
        urllib.request.urlopen(urllib.request.Request(f"{base}/api/watchlists", data=json.dumps(doc).encode(), method="PUT",
                                                      headers={"Content-Type": "application/json"}), timeout=10)
        r = subprocess.run(["node", str(Path(__file__).with_name("ext_hours_page.js")), str(port), str(shots)],
                           capture_output=True, text=True, timeout=600, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("error"), out.get("error")
    assert out["errors"] == []
    return out


def cells(state, *names):
    return {r["sym"]: [r[n] for n in names] for r in state["rows"]}


def test_page_the_columns_from_the_menu_and_their_cells(page):
    d = page["desk"]
    assert "Ext" not in d["before"]["head"] and d["before"]["tabWatch"] == ["hide-vol", "hide-xchg", "hide-xpct"]
    assert "Ext hours change" in d["menu"] and "Ext hours %" in d["menu"]
    assert "✓Ext hours change" in d["menuOn"] and "✓Ext hours %" in d["menuOn"]
    on = d["on"]
    assert on["head"] == ["Symbol", "Last", "Chg", "Chg%", "Ext", "Ext%"] and on["tabWatch"] == ["hide-vol", "stacked"]
    assert json.loads(on["stored"]["cols"]) == {"chg": True, "pct": True, "xchg": True, "xpct": True, "vol": False}
    c = cells(on, "last", "chg", "pct", "xchg", "xpct")
    assert c["DELL"] == ["335.46", "-1.20", "-0.36%", "post -31.01", "post -9.24%"]
    assert c["AAPL"] == ["354.07", "+4.99", "+1.43%", "pre +1.93", "pre +0.55%"]
    # nothing to show (Vol off): one line, the Ext cells not there
    assert c["SPY"][3:] == [None, None] and c["MSFT"][3:] == [None, None] and c["SPX"][3:] == [None, None]
    assert not any(r["clipped"] for r in on["rows"]), [(r["sym"], r["clipped"]) for r in on["rows"]]
    assert {r["sym"]: r["xrow"] for r in on["rows"]} == {"DELL": "2", "HPQ": "2", "AAPL": "2", "SPY": None, "MSFT": None, "SPX": None,
                                                          "ES1!": None}   # a second line, under Chg and Chg%
    dell = next(r for r in on["rows"] if r["sym"] == "DELL")
    assert dell["xtitle"] == "After hours 304.45 -31.01 -9.24% (17:41 CT)" and dell["lastTitle"].startswith("At close. After hours 304.45")
    assert not on["pageOverflow"]


def test_page_sorting_by_ext_hours(page):
    d = page["desk"]
    order = lambda s: [r["sym"] for r in s["rows"]]   # noqa: E731  (sorted within each section)
    assert order(d["sortDown"]) == ["AAPL", "HPQ", "DELL", "SPY", "MSFT", "SPX", "ES1!"] and "Ext% ▼" in d["sortDown"]["head"]
    assert order(d["sortUp"]) == ["DELL", "HPQ", "AAPL", "SPY", "MSFT", "SPX", "ES1!"] and "Ext% ▲" in d["sortUp"]["head"]
    assert json.loads(d["sortUp"]["stored"]["sort"]) == {"col": "xpct", "dir": 1}
    assert order(d["sortChg"]) == ["AAPL", "HPQ", "DELL", "SPY", "MSFT", "SPX", "ES1!"] and "Ext ▼" in d["sortChg"]["head"]
    assert order(d["unsorted"]) == ["DELL", "HPQ", "AAPL", "SPY", "MSFT", "SPX", "ES1!"]


def test_page_top_row_and_details_of_a_stock_outside_regular_hours(page):
    """DELL charted after hours: "At close 335.46 -1.20 -0.36%" and "After hours 304.45 -31.01 -9.24% (17:41 CT)"; the
    pre-market says so; in the session the top row is as before (the chart's last price and its change)."""
    d = page["desk"]
    post = d["post"]
    assert post["quote"] == "At close 335.46 -1.20 -0.36% After hours 304.45 -31.01 -9.24% (17:41 CT)" and post["quoteExt"]
    assert post["quoteTitle"] == "At close 335.46 -1.20 -0.36%. After hours 304.45 -31.01 -9.24% (17:41 CT)"
    assert "At close 335.46 -1.20 -0.36% After hours 304.45 -31.01 -9.24% 17:41 CT" in post["detail"]
    assert "Prev close 336.66" in post["detail"]
    assert d["pre"]["quote"] == "At close 335.46 -1.20 -0.36% Pre-market 304.45 -31.01 -9.24% (07:12 CT)"
    s = d["session"]
    assert not s["quoteExt"] and not s["extShown"] and "At close" not in s["quote"] and "After hours" not in s["quote"]
    assert re.fullmatch(r"\d+\.\d\d [+-]\d+\.\d\d [+-]\d+\.\d\d%", s["quote"])   # the chart's last price and its change, as before


def test_page_a_laptops_top_row_is_the_close_over_the_move(page):
    """At 1100 wide the two parts are two lines, so the header keeps its two rows (as in the session); at 1400 one line."""
    lap = page["laptop"]
    assert [x["text"] for x in lap["post"]["quoteLines"]] == ["At close 335.46 -1.20 -0.36%", "After hours 304.45 -31.01 -9.24% (17:41 CT)"]
    assert all(x["fits"] for x in lap["post"]["quoteLines"]) and lap["post"]["top"] == lap["session"]["top"]
    assert lap["post"]["stacked"] and not page["desk"]["post"]["stacked"] and page["phone"]["post"]["stacked"]
    assert page["desk"]["post"]["top"] == page["desk"]["session"]["top"]


@pytest.mark.parametrize("name", ["phone", "small"])
def test_page_phone_width(page, name):
    """At 390 and 360 wide: the top row is the close over the move, a word on each, the % only, each line fitting; the
    watchlist's Ext hours cells go on a third line of the row, nothing cut off, no page scrolling sideways."""
    p = page[name]
    if name == "phone":   # the first phone: off until ticked, as on the desk; the second has the phone workspace's
        assert p["before"]["tabWatch"] == ["hide-vol", "hide-xchg", "hide-xpct"] and "Ext hours %" in p["menu"]
    else:
        assert p["before"]["tabWatch"] == ["hide-vol", "stacked"] and "✓Ext hours %" in p["menu"]
    assert "✓Ext hours change" in p["menuOn"] and "Sort by Ext hours %" in p["menuOn"]
    post = p["post"]
    assert [x["text"] for x in post["quoteLines"]] == ["close 335.46 -0.36%", "post 304.45 -9.24%"]
    assert all(x["fits"] for x in post["quoteLines"]) and not post["pageOverflow"]
    assert [x["text"] for x in p["pre"]["quoteLines"]] == ["close 335.46 -0.36%", "pre 304.45 -9.24%"]
    assert not p["session"]["quoteExt"]
    lst = p["list"]
    c = cells(lst, "last", "chg", "pct", "xchg", "xpct", "xrow")
    assert c["DELL"] == ["335.46", "-1.20", "-0.36%", "post -31.01", "post -9.24%", "3"]
    assert c["MSFT"][3:5] == [None, None]   # empty: no third line
    assert not any(r["clipped"] for r in lst["rows"]) and not lst["pageOverflow"]
    assert all(r["right"] <= {"phone": 390, "small": 360}[name] for r in lst["rows"])
