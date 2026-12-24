"""The Plan tab's If/Then Save on the wrong chart: rows whose prices are another market's (NQ's plan pasted on the ES
chart, which saves it as ES's plan in place of its own) are not saved by the first Save. It says whose prices they
look like and turns into "Save to ES anyway"; that saves them. Rows that fit, an edit, another symbol and a save go
back to plain Save. Runs the app's own lines (web/app.js) in node with the page stubbed."""
import shutil

import pytest

from test_hunt_web_chart import app_lines, run_app

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")

JS = """
const ids = {}, $ = (q) => (ids[q] ||= { dataset: {}, value: '', textContent: '', hidden: false,
  classList: { s: new Set(), add(c) { this.s.add(c); }, remove(c) { this.s.delete(c); }, contains(c) { return this.s.has(c); } } });
const puts = [], toasts = [], document = { activeElement: null };
const api = async (method, path, body) => { puts.push(`${path} ${body.rows}`); return { rows: body.rows, updated: 2 }; };
const S = { symbol: 'ES', instruments: { ES: {}, MES: {}, MNQ: {}, NQ: {}, CL: {} }, ifSet: { AtrLength: 14 }, ifData: null, ifRows: [],
  st: { ifthen: true }, quotes: { 'ES1!': { last: 6912.25 }, 'MES1!': { last: 6912.5 }, 'NQ1!': { last: 26701 }, 'MNQ1!': { last: 26700.5 },
  'CL1!': { last: 58.2 } }, bars: [{ c: 6910 }] };
const wlKey = (t, live) => (live?.[t] ? `${t}1!` : t);
const biasParse = (t) => t.split('\\n').filter((l) => l && l[0] !== '#').map((l) => l.split('|')).filter((p) => p.length >= 4)
  .map((p) => ({ Low: Number(p[1]), High: Number(p[2]) }));
const noop = () => {}, ax = { full: { format: () => 'then' } }, zs = () => '', toast = (m) => toasts.push(m);
const [renderIfInfo, amtLayout, fail, setStudy] = Array(4).fill(noop), ifPrim = { update() {} };
/*APP*/
/*PLAN*/
const box = $('#pl-if'), btn = $('#pl-if-save'), msg = $('#pl-if-msg');
const st = () => ({ puts: puts.splice(0), btn: btn.textContent || 'Save', armed: !!btn.dataset.sure, msg: msg.textContent, red: msg.classList.contains('bad'), toasts: toasts.splice(0) });
const NQ = 'D|26650|26750|NQ POC\\nU|26500|26525|NQ low\\n\\n# Notes\\n# 50 and more', ES = 'D|6900|6915|ES\\nU|0|6850|below\\nU|7000|9999999|above';
(async () => {
  const out = {};
  box.value = NQ; await btn.onclick(); out.first = st();
  await btn.onclick(); out.again = st();   // the same rows on the same symbol: saved
  box.value = ES; await btn.onclick(); out.fits = st();   // open ends (0, 9999999) left out
  box.value = NQ; await btn.onclick(); box.value = NQ + '\\nU|26400|26410|more'; box.dataset.dirty = '1'; renderPlanIf(false); out.edited = st();
  await btn.onclick(); out.editedSave = st();   // other rows: looked at afresh, not saved
  S.symbol = 'NQ'; renderPlanIf(false); out.switched = st();
  box.value = NQ; await btn.onclick(); out.onNq = st();   // NQ's rows on the NQ chart: saved at once
  S.symbol = 'CL'; box.value = 'U|4300|4310|gold?'; await btn.onclick(); out.unknown = st();   // no live future near: another market's
  S.symbol = 'ES'; box.value = 'N|0|9999999|no levels\\nN|0|9999999|none'; await btn.onclick(); out.openOnly = st();   // only open ends: saved
  S.symbol = 'ES'; S.quotes = {}; S.bars = []; box.value = NQ; await btn.onclick(); out.noPrice = st();   // no price known: saved
  console.log(JSON.stringify(out));
})();
"""


@needs_node
def test_rows_with_another_markets_prices_need_a_second_save():
    js = JS.replace("/*PLAN*/", app_lines("$('#pl-if').oninput = markDirty;", "};"))
    out = run_app(["markDirty", "fillBox", "ifThenOf", "ifBlock", "ifTake", "renderPlanIf"], js)
    first = out["first"]
    assert first["puts"] == [] and first["armed"] and first["btn"] == "Save to ES anyway" and first["red"]
    assert first["msg"] == ("These rows' prices (around 26,650) look like NQ's, not ES's (6,912.25). Saving here replaces "
                            "ES's plan. Open NQ to save them as NQ's.")
    assert first["toasts"] == ["ES: these If/Then rows look like NQ's prices. Not saved."]
    assert out["again"]["puts"] == ["/api/ifthen/ES " + "D|26650|26750|NQ POC\nU|26500|26525|NQ low\n\n# Notes\n# 50 and more"]
    assert out["again"]["btn"] == "Save" and not out["again"]["armed"] and not out["again"]["red"]
    assert out["fits"]["puts"] == ["/api/ifthen/ES D|6900|6915|ES\nU|0|6850|below\nU|7000|9999999|above"] and not out["fits"]["armed"]
    assert out["edited"] == {"puts": [], "btn": "Save", "armed": False, "msg": "3 bands, saved then ", "red": False,
                             "toasts": ["ES: these If/Then rows look like NQ's prices. Not saved."]}
    assert out["editedSave"]["puts"] == [] and out["editedSave"]["armed"]
    assert out["switched"]["btn"] == "Save" and not out["switched"]["armed"] and not out["switched"]["red"]
    assert out["onNq"]["puts"][0].startswith("/api/ifthen/NQ D|26650|") and not out["onNq"]["armed"]
    assert out["unknown"]["puts"] == [] and "look like another market's, not CL's (58.2)" in out["unknown"]["msg"]
    assert out["unknown"]["msg"].endswith("Saving here replaces CL's plan.")
    assert out["noPrice"]["puts"][0].startswith("/api/ifthen/ES D|26650|") and not out["noPrice"]["armed"]
    assert out["openOnly"]["puts"] == ["/api/ifthen/ES N|0|9999999|no levels\nN|0|9999999|none"] and not out["openOnly"]["armed"]


def test_an_edit_goes_back_to_plain_save():
    from test_hunt_web_chart import APP
    src = "\n".join(APP)
    assert "$('#pl-if').oninput = markDirty;" in src   # the box's own handler unchanged
    assert ("$('#pl-if').addEventListener('input', () => { if ($('#pl-if-save').dataset.sure) { ifSaveDisarm(); renderPlanIf(false); } });"
            in src)
