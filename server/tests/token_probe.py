"""ReadToken of a NinjaTrader add-on (ninjatrader/*.cs), compiled with mono and called on folders made here: what token
its HELLO line would carry and what it says in NinjaScript Output, for each folder."""
import subprocess
from pathlib import Path

HARNESS = Path(__file__).resolve().parent / "addon_csharp"
PROBE = """
using System;
using System.Reflection;
public static class TokenProbe
{
	public static int Main(string[] dirs)
	{
		Type t = typeof(NinjaTrader.NinjaScript.AddOns.%s);
		MethodInfo m = t.GetMethod("ReadToken", BindingFlags.NonPublic | BindingFlags.Static);
		foreach (string d in dirs)
		{
			object[] a = { d, null };
			string token = (string)m.Invoke(null, a);
			Console.WriteLine("[" + token + "]\\t" + ((string)a[1] ?? "(nothing said)"));
		}
		return 0;
	}
}
"""


def folders(tmp: Path) -> dict[str, Path]:
    """The token file as it may be found: none, a token with spaces and a line end, after a BOM and a blank line (as
    Notepad may save it), empty, blank lines only, and a folder of that name ("unreadable": no file)."""
    out = {}
    for name, body in [("none", None), ("plain", b"  s3cret-Tok_1  \r\n"), ("bom", b"\xef\xbb\xbf\r\n\r\n  s3cret-Tok_2\r\nsecond\r\n"),
                       ("empty", b""), ("blank", b" \r\n\t\r\n"), ("unreadable", "dir")]:
        d = tmp / name
        d.mkdir()
        if body == "dir":
            (d / "tatanka_token.txt").mkdir()
        elif body is not None:
            (d / "tatanka_token.txt").write_bytes(body)
        out[name] = d
    return out


def run(tmp: Path, cls: str, sources: list[Path], dirs: list[Path], token_const: str = "") -> list[tuple[str, str]]:
    src = sources[-1].read_text(encoding="utf-8")
    assert 'private const string Token    = "";' in src
    addon = tmp / sources[-1].name
    addon.write_text(src.replace('private const string Token    = "";', f'private const string Token    = "{token_const}";'), encoding="utf-8")
    probe = tmp / "TokenProbe.cs"
    probe.write_text(PROBE % cls, encoding="utf-8")
    exe = tmp / "probe.exe"
    r = subprocess.run(["mcs", "-langversion:Latest", "-r:System.Core.dll", f"-out:{exe}", *map(str, sources[:-1]), str(addon), str(probe)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    r = subprocess.run(["mono", str(exe), *map(str, dirs)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return [tuple(line.split("\t", 1)) for line in r.stdout.splitlines()]
