"""web/csv.js: the CSV every export writes. Run in node, read back with Python's csv module."""
import csv
import io
import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "web"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def run(expr: str):
    code = f"const Csv = require({json.dumps(str(WEB / 'csv.js'))}); process.stdout.write(JSON.stringify({expr}));"
    return json.loads(subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout)


def test_a_file_reads_back_as_it_was():
    header, rows = ["time", "note", "price"], [["2026-12-22 08:30", 'said "go", then\nstopped', 6905.25], ["", "é, ü", -0.5]]
    text = run(f"Csv.text({json.dumps(header)}, {json.dumps(rows)})")
    assert text.endswith("\r\n") and list(csv.reader(io.StringIO(text, newline=""))) == [
        header, ["2026-12-22 08:30", 'said "go", then\nstopped', "6905.25"], ["", "é, ü", "-0.5"]]


def test_numbers_and_blanks():
    assert run("[1, 0, -3.25, 1e21, null, undefined, NaN, Infinity, true].map(Csv.cell)") == ["1", "0", "-3.25", "1e+21", "", "", "", "", "true"]


def test_text_that_would_run_as_a_formula_is_made_safe_and_numbers_are_not():
    got = run('["=1+1", "+cmd", "-lift", "@x", "\\t=1", "-12.5", "+3", "6905.25", "a=b", "=A1,B1"].map(Csv.cell)')
    assert got == ["'=1+1", "'+cmd", "'-lift", "'@x", "'\t=1", "-12.5", "+3", "6905.25", "a=b", "\"'=A1,B1\""]


def test_file_names():
    assert run('["ES_5m.csv", "A/B: \\"x\\"?", "", "x. "].map(Csv.fileName)') == ["ES_5m.csv", "A-B- -x--.csv", "export.csv", "x.csv"]


def test_loaded_by_the_page_and_kept_by_the_service_worker():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert html.index('src="csv.js"') < html.index('src="app.js"') and "'csv.js'" in (WEB / "sw.js").read_text(encoding="utf-8")
