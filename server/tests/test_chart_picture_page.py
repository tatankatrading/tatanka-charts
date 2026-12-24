"""A picture of the chart (Save picture, Post to Discord, chartImage) taken right after a time-scale change in the same
task froze the page: Lightweight Charts' takeScreenshot drew the chart's pending invalidation without taking it off the
chart first, so with a time-scale change pending it merged that mask into itself and never ended (web/vendor, patched as
its animation-frame draw does it). It hung test_index_levels_page now and then (a study hidden, which moves the right
margin, then a picture). Chrome through Playwright (chart_picture_page.js) on a sim server."""
import json
import subprocess
from pathlib import Path

import pytest

from test_plus_price import _playwright, _sim_server


def test_a_picture_right_after_a_time_scale_change_comes_back(tmp_path):
    if _playwright():
        pytest.skip(_playwright())
    with _sim_server(tmp_path / "data") as port:
        r = subprocess.run(["node", str(Path(__file__).with_name("chart_picture_page.js")), str(port)],
                           capture_output=True, text=True, timeout=120, check=False)
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout.strip().split("\n")[-1])
    if "skip" in out:
        pytest.skip(out["skip"])
    assert not out.get("hung"), "the page froze taking a picture"
    assert not out.get("error"), out.get("error")
    assert out["errors"] == [] and len(out["pictures"]) == 5
    assert all(p["size"][0] > 100 and p["size"][1] > 100 and p["ms"] < 5000 for p in out["pictures"]), out["pictures"]
