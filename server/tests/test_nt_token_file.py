"""TatankaChartFeed reads the server's token from tatanka_token.txt in NinjaTrader's user folder (Documents\\NinjaTrader 8)
at each connection, so the token is never pasted into the add-on's source (git, a download, update.cmd's copy). No
file, or an empty one: the Token constant (empty in the repository: no token, as before)."""
import re
import shutil
from pathlib import Path

import pytest

from chartsrv.feeds.ninjatrader import ADDON_VERSION
from token_probe import HARNESS, folders, run

ROOT = Path(__file__).resolve().parents[2]
ADDON = ROOT / "ninjatrader" / "TatankaChartFeed.cs"
mono = pytest.mark.skipif(not (shutil.which("mcs") and shutil.which("mono")), reason="needs mono")


@mono
def test_the_token_comes_from_the_file_in_ninjatraders_folder(tmp_path):
    d = folders(tmp_path)
    names = ["none", "plain", "bom", "empty", "blank", "unreadable"]
    got = dict(zip(names, run(tmp_path, "TatankaChartFeed", [HARNESS / "Stubs.cs", ADDON], [d[n] for n in names])))
    f = lambda n: str(d[n] / "tatanka_token.txt")   # noqa: E731
    assert got["none"] == ("[]", "(nothing said)")   # no file: as before, nothing new in NinjaScript Output
    assert got["plain"] == ("[s3cret-Tok_1]", f"the token from {f('plain')}")   # never the token itself in the Output
    assert got["bom"] == ("[s3cret-Tok_2]", f"the token from {f('bom')}")   # its first line that isn't blank
    assert got["empty"] == ("[]", f"{f('empty')} is empty: no token")
    assert got["blank"] == ("[]", f"{f('blank')} is empty: no token")
    assert got["unreadable"] == ("[]", "(nothing said)")   # a folder by that name: no file


@mono
def test_a_token_still_in_the_source_is_used_without_a_file(tmp_path):
    d = folders(tmp_path)
    got = run(tmp_path, "TatankaChartFeed", [HARNESS / "Stubs.cs", ADDON], [d["none"], d["empty"], d["plain"]], token_const="old")
    assert got == [("[old]", "(nothing said)"), ("[old]", f"{d['empty'] / 'tatanka_token.txt'} is empty: the token in the add-on"),
                   ("[s3cret-Tok_1]", f"the token from {d['plain'] / 'tatanka_token.txt'}")]   # the file wins


def test_the_hello_line_carries_the_read_token_and_the_source_none():
    src = ADDON.read_text(encoding="utf-8")
    assert 'private const string Token    = "";' in src   # nothing pasted: the download and update.cmd still find it
    assert 'private const string TokenFile = "tatanka_token.txt";' in src
    assert "if (TokenDir == null) TokenDir = NtUserDir();" in src
    hellos = re.findall(r'w\.WriteLine\("HELLO\|" \+ (\w+) \+', src)
    assert hellos == ["token"] and "string said, token = ReadToken(TokenDir, out said);" in src
    assert re.search(r"private const int    Version  = (\d+);", src)[1] == str(ADDON_VERSION) == "27"
