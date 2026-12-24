"""Add-on 24's roll by volume (RollHarness.cs): each contract's day count as NinjaTrader had it while CME was open, the
session just ended's of both, decided 16:05-16:55 and not right after a trade; a server of 24 asked first (U) and its K
line obeyed. Dec 3 2026: add-on 23 compared the contract on's count, started again at the open (heard before 17:00 on a
PC clock behind the exchange's), with the next one's from the day before, and rolled ES, RTY and GC a week early."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HARNESS = Path(__file__).resolve().parent / "addon_csharp"
pytestmark = pytest.mark.skipif(not (shutil.which("mcs") and shutil.which("mono")), reason="needs mono")


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    """{scenario: (contract on, [lines queued])}."""
    work = tmp_path_factory.mktemp("roll")
    exe = work / "roll.exe"
    r = subprocess.run(["mcs", "-langversion:Latest", "-r:System.Core.dll", f"-out:{exe}", str(HARNESS / "Stubs.cs"),
                        str(ROOT / "ninjatrader" / "TatankaChartFeed.cs"), str(HARNESS / "RollHarness.cs")],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run(["mono", str(exe)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    out = {}
    for line in r.stdout.splitlines():
        name, on, lines = line.split(" ", 2)
        out[name] = (on.replace("_", " "), [] if lines == "-" else lines.split("^"))
    return out


def test_a_count_started_again_at_the_open_is_never_compared(runs):
    """Dec 3: 12-26's count started again at the 17:00 open, heard at 16:59:30 on a PC clock behind the exchange's, was
    compared with 03-27's whole day and ES rolled. Now that count is left out (heard in the break), nothing is decided
    after 16:55, and at 16:30 the day's counts (1,500,000 against 200,000) keep it on 12-26."""
    assert runs["reset"] == ("ES 12-26", [])


def test_a_crossing_is_asked_of_the_server_once_and_its_k_line_rolls_it(runs):
    assert runs["crossed"] == ("ES 12-26", ["U|ES|ES 12-26|800000|ES 03-27|1200000|2026-12-03"])
    assert runs["crossed-K"] == ("ES 03-27", ["C|ES|ES 03-27"])


def test_with_a_server_of_23_it_rolls_on_its_counts_and_with_none_heard_not_by_volume(runs):
    """A server of 24 heard on an earlier connection is asked even before this connection's V line (crossed: a
    reconnect's R lines decided before V came rolled it on the add-on's own counts, a roll the server had refused)."""
    assert runs["oldserver"] == ("ES 03-27", ["C|ES|ES 03-27"])
    assert runs["noserver"] == ("ES 12-26", [])


def test_counts_from_different_days_or_right_after_a_trade_or_near_the_breaks_ends_decide_nothing(runs):
    assert runs["stale"] == ("ES 12-26", [])    # 03-27's from the day before
    assert runs["traded"] == ("ES 12-26", [])   # 12-26 traded 30 s ago: CME is open, whatever the PC's clock says
    assert runs["early"] == ("ES 12-26", [])    # 16:02 and 16:58


def test_over_a_weekend_it_asks_about_fridays_session(runs):
    assert runs["weekend-sunday"] == ("ES 12-26", [])   # Sunday 16:57: too near the open
    assert runs["weekend"] == ("ES 12-26", ["U|ES|ES 12-26|800000|ES 03-27|1200000|2026-12-04"])


def test_a_lower_count_later_the_same_day_never_replaces_the_most(runs):
    assert runs["most"] == ("ES 12-26", [])   # 1,000 kept (not 500), so 03-27's 900 is not more


def test_a_count_heard_in_the_break_counts_for_no_day(runs):
    """A count NinjaTrader gives in the break (a data reconnect's, the day before's) would be the next day's most."""
    assert runs["breaknoise"] == ("ES 12-26", [])


def test_the_servers_k_line_back_to_the_contract_before(runs):
    assert runs["back"] == ("ES 12-26", ["C|ES|ES 12-26"])   # once; another root's K line does nothing
