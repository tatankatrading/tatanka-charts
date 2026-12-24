"""The Headlines view's rules (headline_rules.py): clean text and links, times, the RSS and Atom reader on whole, broken
and hostile feeds, the trader's words, which headlines are about a chart, and an alert's text. The feeds are invented."""
import random
import time
from datetime import datetime

import pytest

from chartsrv import headline_rules as hr
from chartsrv.sessions import CT

NY = "America/New_York"


def ct(*a) -> int:
    return int(datetime(*a, tzinfo=CT).timestamp() * 1000)


# ---- text and links -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw, clean", [
    ("Fed&#8217;s Waller: &quot;No rush&quot; on cuts", "Fed\u2019s Waller: \"No rush\" on cuts"),
    ("AT&amp;amp;T cuts jobs", "AT&T cuts jobs"),
    ("S&P < 5000 &amp; falling", "S&P < 5000 & falling"),
    ("&lt;script&gt;alert(1)&lt;/script&gt; Oil", "alert(1) Oil"),
    ("Evil <img src=x onerror=alert(1)>", "Evil"),
    ("&amp;lt;script&amp;gt;x", "<script>x"),
    ("<b>CPI</b>  rises\n 0.3%", "CPI rises 0.3%"),
    ("Evil \u202egnp.exe\u202c now", "Evil gnp.exe now"),          # the text turned round: the characters out
    ("a\u200bb\ufeffc\x00d\u2028e", "abc d e"),
    ("Oil \ud83d up", "Oil up"),                                   # half a pair (Alpaca's JSON can hold one)
    ("Cafe\u0301", "Caf\u00e9"),
    (None, ""), ("   ", ""), (5, "5"),
])
def test_clean_text(raw, clean):
    assert hr.clean_text(raw) == clean


def test_clean_text_is_cut():
    assert hr.clean_text("x" * 400) == "x" * 299 + "…"
    assert hr.clean_text("word " * 100, 80) == ("word " * 16).strip()[:79].rstrip() + "…" and len(hr.clean_text("word " * 100, 80)) <= 80
    t0 = time.perf_counter()
    hr.clean_text("<" * 500_000 + "&" * 500_000)
    assert time.perf_counter() - t0 < 0.5


@pytest.mark.parametrize("u, out", [
    ("/news/a.htm", "https://www.bls.gov/news/a.htm"), ("//cdn.example/a", "https://cdn.example/a"),
    ("https://x.example/a?b=1#c", "https://x.example/a?b=1#c"), ("HTTP://x.example/", "HTTP://x.example/"),
    ("javascript:alert(1)", ""), ("JaVaScRiPt:alert(1)", ""), ("data:text/html,x", ""), ("ftp://x/a", ""), ("https:///a", "https://www.bls.gov/a"),
    ("https://www.federalreserve.gov@evil.example/a", ""), ("https://u:p@evil.example/a", ""), ("https://x.example/a b", ""),
    ("https://x.example/\x07a", ""), ("https://x.example:abc/", ""), ("https://x.example/" + "a" * 2000, ""), ("", ""), (None, ""),
    ("https://x.example/\ud83d", ""), ("https://evil.example\\.good.example/", ""),   # (a browser reads \ as /)
])
def test_clean_url(u, out):
    assert hr.clean_url(u, "https://www.bls.gov/feed/x.rss") == out


def test_keys():
    assert hr.url_key("https://www.X.com/A/?utm_source=rss&id=7#top") == "x.com/A?id=7"
    assert hr.url_key("http://x.com:80/A?b=2&a=1&fbclid=z") == hr.url_key("https://x.com/A/?a=1&b=2") == "x.com/A?a=1&b=2"
    assert hr.url_key("https://x.com:8443/") == "x.com:8443" and hr.url_key("") == ""
    assert hr.title_key("Fed holds rates steady, signals two cuts!") == "fed holds rates steady signals two cuts"
    assert hr.title_key("Oil rises 2%") == ""
    assert hr.host_of("https://www.benzinga.com/x") == "benzinga.com" and hr.host_of("") == ""


# ---- times --------------------------------------------------------------------------------------------------------------

T1, NOON = (1796842800000, "time"), (1796835600000, "day")
JULY = (1783513800000, "time")


def test_the_tables_times_are_what_they_say():
    assert (T1[0], NOON[0], JULY[0]) == (ct(2026, 12, 9, 13), ct(2026, 12, 9, 11), ct(2026, 7, 8, 7, 30))
    assert (1783533600000, 1783499400000) == (ct(2026, 7, 8, 13), ct(2026, 7, 8, 3, 30))


@pytest.mark.parametrize("s, out", [
    *((s, T1) for s in ("Wed, 09 Dec 2026 14:00:00 EST", "Wed, 09 Dec 2026 19:00:00 GMT", "Wed, 09 Dec 2026 14:00:00 -0500",
                        "2026-12-09T19:00:00Z", "2026-12-09T14:00:00.123-05:00", "2026-12-09 14:00", "Wed, 09 Dec 2026 14:00")),
    *((s, NOON) for s in ("2026-12-09", "Wed, 09 Dec 2026", "Wed, 09 Dec 2026 00:00:00 -0500", "9 Dec 2026", "2026-12-09T00:00:00Z")),
    *((f"Wed, 08 Jul 2026 {x}", JULY) for x in ("08:30:00 EDT", "08:30:00 EST", "08:30:00 ET", "08:30:00 -0400 (EDT)", "08:30:00 QQT",
                                                "08:30 AM ET", "8:30 a.m.", "8:30")),
    ("2026-07-08 08:30 ET", JULY),
    ("Wed, 08 Jul 2026 02:00 PM ET", (1783533600000, "time")), ("Wed, 08 Jul 2026 02:00 PM", (1783533600000, "time")),
    ("Wed, 08 Jul 2026 2:00 p.m.", (1783533600000, "time")), ("Wed, 08 Jul 2026 12:30 AM ET", (ct(2026, 7, 7, 23, 30), "time")),
    ("Wed, 08 Jul 2026 08:30:00 GMT", (1783499400000, "time")), ("Wed, 08 Jul 2026 08:30:00 PDT", (ct(2026, 7, 8, 10, 30), "time")),
    ("Wed, 08 Jul 2026 00:00:00 EST", (ct(2026, 7, 8, 11), "day")),
    ("Dec 9, 2026 2:00 PM", T1), ("December 9, 2026", NOON), ("December 9, 2026, 2:00 p.m. EST", T1), ("Wed, 09 Dec 2026 14:00:00 PM EST", T1),
    *((s, (None, "")) for s in ("garbage", "2026-13-45", "", None, "2026-12-09T25:00:00Z", "Wed, 40 Dec 2026", "9" * 5000, "EST", "2026-12-09T14:00:00+99:99")),
])
def test_an_agencys_dates(s, out):
    assert hr.parse_when(s, NY) == out


@pytest.mark.parametrize("zone", [NY, "UTC"])
def test_a_written_zone_is_that_zone_in_any_feed(zone):
    days = ("Wed, 09 Dec 2026", "09 Dec 2026", "2026-12-09", "Dec 9, 2026", "Wed Dec 09 2026")
    fourteen = ("14:00", "14:00:00", "02:00 PM", "2:00 p.m.")
    zones = {T1[0]: ("-0500", "-05:00", "GMT-0500", "GMT-05:00", "UTC-5", "-0500 (EST)", "-0500 EST", "-05:00 (Eastern Standard Time)",
                     "GMT-0500 (Eastern Standard Time)", "EST", "EDT", "ET", "est", "(EST)"),
             ct(2026, 12, 9, 8): ("GMT", "UTC", "UT", "Z", "+0000", "+00:00", "-0000", "+0000 UTC", "GMT+0000", "UTC+0", "gmt"),
             ct(2026, 12, 9, 14): ("CST", "-0600", "-06:00", "-0600 CST"), ct(2026, 12, 9, 16): ("PST", "-08:00"),
             ct(2026, 12, 9, 7): ("+0100", "+01:00", "GMT+1", "+0100 CET"), ct(2026, 12, 9, 2, 30): ("+0530", "+05:30", "GMT+0530 (IST)")}
    for day in days:
        for t in fourteen:
            for ms, names in zones.items():
                for z in names:
                    for s in (f"{day} {t} {z}", *([f"{day} {t}{z}"] if z[0] in "+-" or (z == "Z" and t[-1] == "0") else [])):
                        assert hr.parse_when(s, zone) == (ms, "time"), (s, zone)
    assert hr.parse_when("2026-12-09T14:00:00-05", zone) == hr.parse_when("2026-12-09T14:00:00.123456789-0500", zone) == T1
    assert hr.parse_when("Wed Dec 09 19:00:00 UTC 2026", zone) == hr.parse_when("Wed Dec 09 19:00:00 GMT 2026", zone) == T1
    for s in ("Wed, 09 Dec 2026 00:00:00 EST", "2026-12-09T00:00:00 EST", "2026-12-09 00:00 -0500 (EST)", "Wed, 09 Dec 2026 12:00 AM ET"):
        assert hr.parse_when(s, zone) == NOON, s   # its date only


@pytest.mark.parametrize("s, out", [
    ("Wed, 08 Jul 2026 08:30:00 EST", JULY), ("Wed, 08 Jul 2026 08:30:00 ET", JULY),   # New York's clock in any feed
    ("Wed, 08 Jul 2026 08:30:00 QQT", (ct(2026, 7, 8, 3, 30), "time")), ("2026-07-08 08:30", (ct(2026, 7, 8, 3, 30), "time")),
])
def test_a_users_feeds_dates(s, out):
    assert hr.parse_when(s, "UTC") == out


@pytest.mark.parametrize("given, how, prev, out", [
    (T1[0], "time", (12, 58), T1),
    (ct(2026, 12, 9, 14), "time", (12, 58), (ct(2026, 12, 9, 13, 3), "time")),      # in the future: when it was seen
    (NOON[0], "day", (12, 58), (ct(2026, 12, 9, 13, 3), "seen")),
    (NOON[0], "day", None, NOON), (NOON[0], "day", (9, 0), NOON),                   # never read, or the server was off
    (ct(2026, 12, 7, 11), "day", (12, 58), (ct(2026, 12, 7, 11), "day")),           # another day's, put up only now
    (None, "", (12, 58), (ct(2026, 12, 9, 13, 3), "seen")), (None, "", None, (ct(2026, 12, 9, 13, 3), "day")),
])
def test_when_a_headline_came_out(given, how, prev, out):
    seen = ct(2026, 12, 9, 13, 3)
    assert hr.shown_time(given, how, seen, None if prev is None else ct(2026, 12, 9, *prev), 5 * hr.MIN) == out


# ---- the feed reader ------------------------------------------------------------------------------------------------------

RSS = b"""<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/" xmlns:dc="http://purl.org/dc/elements/1.1/">
<channel><title>Example Wire</title><atom:link href="https://x.example/feed" rel="self"/><image><title>logo</title></image>
<item><media:title>a picture</media:title><title>Oil &amp;amp; gas <![CDATA[rise <b>2%</b>]]></title><atom:link href="https://x.example/feed" rel="self"/>
 <link>https://x.example/a</link><guid isPermaLink="false">a1</guid><description>&lt;p&gt;Crude up&lt;/p&gt;</description>
 <media:group><media:title>another</media:title><link>https://evil.example/</link></media:group>
 <pubDate>Wed, 09 Dec 2026 14:00:00 EST</pubDate></item>
<item><title>No link but its guid</title><guid>https://x.example/b</guid><dc:date>2026-12-09</dc:date></item>
<item><description>Only a summary, long enough to be cut somewhere because a title should stay short: it goes on and on, and on, and
 on until the end of it.</description><link>javascript:alert(1)</link></item>
<item><link>https://x.example/nothing</link></item>
<item><title>Same as its summary</title><description>Same as its summary</description></item>
</channel></rss>"""


def test_an_rss_feed():
    got = hr.feed_items(RSS, NY, "https://x.example/feed")
    assert got["title"] == "Example Wire" and got["error"] == ""
    a, b, c, d = got["items"]
    assert (a["title"], a["url"], a["guid"], a["summary"]) == ("Oil & gas rise 2%", "https://x.example/a", "a1", "Crude up")
    assert (a["given"], a["how"], a["when"]) == (*T1, "Wed, 09 Dec 2026 14:00:00 EST")
    assert (b["url"], b["guid"], b["given"], b["how"]) == ("https://x.example/b", "https://x.example/b", *NOON)
    assert c["title"].startswith("Only a summary") and len(c["title"]) <= 120 and c["title"].endswith("…") and c["url"] == ""
    assert (c["given"], c["how"], c["when"]) == (None, "", "")
    assert d["title"] == "Same as its summary" and d["summary"] == "" and d["guid"] == "|Same as its summary"


def test_atom_rdf_and_the_oldest_rss():
    atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>T</title><link href="https://x.example/" rel="self"/>
      <entry><title type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">Fed <b>holds</b></div></title><id>urn:1</id>
       <link rel="self" href="https://x.example/self"/><link rel="alternate" href="/one"/>
       <link rel="enclosure" href="https://x.example/pic"/><updated>2026-12-10T19:00:00Z</updated><published>2026-12-09T19:00:00Z</published></entry>
      <entry><title>Two</title><id>urn:2</id><link href="https://x.example/two"/><updated>2026-12-09T19:00:00Z</updated></entry></feed>"""
    got = hr.feed_items(atom, "UTC", "https://x.example/feed")
    assert [(i["title"], i["url"], i["guid"], i["given"]) for i in got["items"]] == [
        ("Fed holds", "https://x.example/one", "urn:1", T1[0]), ("Two", "https://x.example/two", "urn:2", T1[0])]
    rdf = """<?xml version="1.0" encoding="ISO-8859-1"?><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
      xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/"><channel><title>Bank</title></channel>
      <item><title>Résumé of the meeting</title><link>https://x.example/r</link><dc:date>2026-12-09T14:00:00-05:00</dc:date></item></rdf:RDF>""".encode("latin-1")
    got = hr.feed_items(rdf, NY, "https://x.example/")
    assert got["title"] == "Bank" and [(i["title"], i["given"]) for i in got["items"]] == [("Résumé of the meeting", T1[0])]
    old = b"""<?xml version="1.0"?><!DOCTYPE rss PUBLIC "-//Netscape Communications//DTD RSS 0.91//EN"
      "http://my.netscape.com/publish/formats/rss-0.91.dtd"><rss version="0.91"><channel><title>Old</title><item><title>One</title>
      <link>https://x.example/1</link></item></channel></rss>"""
    assert [i["title"] for i in hr.feed_items(old, NY, "https://x.example/")["items"]] == ["One"]
    for data in (atom.decode().encode("utf-16"), b"\xef\xbb\xbf\n" + atom):   # its marks of the encoding
        assert len(hr.feed_items(data, "UTC", "https://x.example/feed")["items"]) == 2


def test_two_items_with_one_guid_are_told_apart():
    """The BLS links one page for payrolls and the unemployment rate."""
    x = b"".join(b"<item><title>%s</title><guid>https://www.bls.gov/ces/</guid><link>https://www.bls.gov/ces/</link></item>" % t
                 for t in (b"Payrolls +120,000", b"Unemployment rate 4.1%"))
    got = hr.feed_items(b"<rss><channel>" + x + b"</channel></rss>", NY, "")["items"]
    assert [i["guid"] for i in got] == ["bls.gov/ces|Payrolls +120,000", "bls.gov/ces|Unemployment rate 4.1%"]
    assert len(hr.item_guid("g" * 501, "", "")) == 40 and hr.item_guid("g" * 500, "", "") == "g" * 500


def test_a_cut_off_feed_keeps_its_whole_items_and_common_mistakes_are_put_right():
    items = b"".join(b"<item><title>Headline %d</title></item>\n" % i for i in range(30))
    got = hr.feed_items(b"<rss><channel>\n" + items[:-400], NY, "")
    n = len(got["items"])
    assert 15 < n < 30 and got["error"] == f"cut off or broken at line {n + 2}: {n} headlines read"
    broken = (b"<rss><channel><item><title>one</title></item><item><title>two&nbsp;x</title></item>"
              b"<item><title>AT&T &rsquo;s</title></item><item><title>&bogus; &#38; &amp;</title></item></channel></rss>")
    assert [i["title"] for i in hr.feed_items(broken, NY, "")["items"]] == ["one", "two x", "AT&T \u2019s", "&bogus; & &"]
    assert hr.feed_items(broken, NY, "")["error"] == ""


def wire(*titles, head=b"", tail=b""):
    return head + b"<rss><channel>" + b"".join(b"<item><title>%s</title></item>" % t for t in titles) + tail + b"</channel></rss>"


@pytest.mark.parametrize("bad, reads", [
    (b"The Fed\x92s \x93dot plot\x94", "The Fed\u2019s \u201cdot plot\u201d"),   # pasted from Word into a UTF-8 page
    (b"R\xe9sum\xe9", "R\u00e9sum\u00e9"), (b"R\xc3\xa9sum\xe9", "R\u00e9sum\u00e9"), (b"Oil\x81 up", "Oil\ufffd up"),
    (b"Oil\x0b up\x00 2%\x1f", "Oil up 2%"), (b"Oil&#11; up&#x1F; 2%&#xD800;&#xFFFF;&#1114112;", "Oil up 2%"), (b"A&#65; &#x42; &#128200;", "AA B \U0001f4c8"),
])
def test_a_stray_byte_does_not_cost_the_rest_of_the_feed(bad, reads):
    for head in (b"", b'<?xml version="1.0"?>', b'<?xml version="1.0" encoding="UTF-8"?>\n', b"\xef\xbb\xbf"):
        got = hr.feed_items(wire(b"One", b"Two", bad, *(b"Headline %d" % i for i in range(28)), head=head), NY, "")
        assert got["error"] == "" and [i["title"] for i in got["items"]][:4] == ["One", "Two", reads, "Headline 0"] and len(got["items"]) == 31
    got = hr.feed_items(wire(b"One", tail=b"<x>\x92</x>"), NY, "")
    assert got["error"] == "" and len(got["items"]) == 1   # after its last headline: nothing lost, and nothing to say
    said = wire(b"R\xe9sum\xe9 & more", head=b'<?xml version="1.0" encoding="ISO-8859-1"?>')   # another encoding's bytes are its own
    assert [i["title"] for i in hr.feed_items(said, NY, "")["items"]] == ["R\u00e9sum\u00e9 & more"]


BOMB = b"""<!DOCTYPE l [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;">]><rss><channel><item><title>&b;</title></item></channel></rss>"""


@pytest.mark.parametrize("body, why", [
    (b"<!doctype html><html><body>hi</body></html>", "That address is a web page, not a feed"),
    (b"<?xml version='1.0'?><HTML xmlns='http://www.w3.org/1999/xhtml'/>", "That address is a web page, not a feed"),
    (b"", "not a feed (no XML)"), (b'{"a": 1}', "not a feed (no XML)"), (b"\x00\xff\x13" * 50, "not a feed (no XML)"),
    (b"<svg/>", "not a feed (<svg>)"), (BOMB, "its document type declares its own entities"),
    (b'<!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]><rss><channel><item><title>&x;</title></item></channel></rss>',
     "its document type declares its own entities"),
    (b"<rss>" + b"<a>" * 60 + b"</a>" * 60 + b"</rss>", "nested too deep"),
    (b"<?xml version='1.0' encoding='no-such-thing'?><rss/>", "not a feed (no XML)"),
])
def test_what_is_no_feed_or_a_hostile_one_is_refused_quickly(body, why):
    t0 = time.perf_counter()
    with pytest.raises(hr.Bad) as e:
        hr.feed_items(body, NY, "")
    assert str(e.value) == why and time.perf_counter() - t0 < 0.5


def test_an_outside_entity_is_never_read_and_limits_hold(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("the secret")
    body = b'<!DOCTYPE rss SYSTEM "%s"><rss><channel><item><title>x &y; z</title></item><item><title>ok</title></item></channel></rss>' % secret.as_uri().encode()
    assert "secret" not in str(hr.feed_items(body, NY, "")["items"])
    many = b"<rss><channel>" + b"".join(b"<item><title>n %d</title></item>" % i for i in range(1000)) + b"</channel></rss>"
    assert len(hr.feed_items(many, NY, "")["items"]) == hr.ITEMS_MAX
    huge = b"<rss><channel><item><title>" + b"y" * 1_900_000 + b"</title></item><item><title>after it</title></item></channel></rss>"
    t0 = time.perf_counter()
    got = hr.feed_items(huge, NY, "")["items"]
    assert [len(i["title"]) for i in got] == [300, 8] and time.perf_counter() - t0 < 1
    quoted = b"<rss><channel><item><title>How to write &lt;html&gt;</title><description><![CDATA[<html><b>x</b>]]></description></item></channel></rss>"
    assert hr.feed_items(quoted, NY, "")["items"][0]["title"] == "How to write"   # a page quoted inside a feed is not one


def test_the_worst_two_megabytes_are_read_in_time():
    for part in (b"<item><title>a & b &nbsp; c</title><description>" + b"&lt;p&gt; x &amp;nbsp; " * 60 + b"</description></item>\n", b"& ", b"<a>&x;</a>",
                 b"<item><title>a\x92 & b\x01 &#1;</title></item>", b"\x92a", b"\x92"):
        body = (b"<rss><channel>" + part * (2_000_000 // len(part)))[:2_000_000]
        t0 = time.perf_counter()
        hr.feed_items(body, NY, "")
        assert time.perf_counter() - t0 < 3, part[:20]


def test_tags():
    assert hr.clean_tags(["SPY", "BRK.B", "BTC/USD", "SPY", "spy", "<b>", "", None, 5, "X" * 13]) == ["SPY", "BRK.B", "BTC/USD"]
    assert hr.clean_tags("SPY") == [] and len(hr.clean_tags([f"A{i}" for i in range(99)])) == 30


# ---- words ------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("term, title, spans", [
    ("tariff", "Trump delays tariffs on Canada until March", [(13, 20)]),
    ("Fed", "Fed's Waller says no rush", [(0, 5)]), ("Fed", "Fed\u2019s Waller says no rush", [(0, 5)]),
    ("Fed", "FedEx raises outlook", []), ("Fed", "Investors are fed up with fees", [(14, 17)]),
    ("rate cut", "A rate-cut in March?", [(2, 10)]), ("rate cut", "Rate cuts likely in 2027, Fed says", [(0, 9)]),
    ("IT", "It is time for IT stocks", [(15, 17)]), ("US", "U.S. adds 120,000 jobs", [(0, 4)]), ("US", "Tell us more", []),
    ("Nvidia + export", "Nvidia export curbs widen", [(0, 6), (7, 13)]), ("Nvidia + export", "Nvidia rises", []),
    ("OPEC", "OPEC+ agrees to hold output", [(0, 4)]), ("S&P 500", "S&P 500 ends higher", [(0, 7)]),
    ("infl*", "Inflation cools", [(0, 9)]), ("Fed", "Federal funds", []), ("tax", "Taxes rise", [(0, 5)]),
    ("S&P", "The S&P\u2019s record", [(4, 9)]), ("P&G", "P&G raises prices", [(0, 3)]), ("M&A", "M&A picks up", [(0, 3)]),
    *((t, "U.S. adds 120,000 jobs", [(0, 4)]) for t in ("U.S.", "u.s.", "U.S")), ("U.S.", "US adds jobs", [(0, 2)]), ("U.S.", "Tell us more", []),
    ("U.S. + jobs", "US adds 120,000 jobs", [(0, 2), (16, 20)]),
    # the feeds write curly quotes, the keyboard straight ones, a phone's either
    *((t, x, [(0, 7)]) for t in ("Moody's", "Moody\u2019s") for x in ("Moody\u2019s cuts US credit rating", "Moody's keeps its outlook")),
    ("\u201cno rush\u201d", 'Fed: "no rush" on cuts', [(5, 14)]),
])
def test_words(term, title, spans):
    assert hr.hits(title, term) == spans
    w = hr.Words([term])
    assert w.any(title) == (term if spans else "") and w.spans(title) == spans


def test_the_quick_look_equals_the_patterns_alone():
    bits = ["Fed", "fed", "Fed's", "FedEx", "S&P 500", "S&P-500", "S&P", "500", "U.S.", "US", "us", "rate", "cut", "cuts", "rate-cut",
            "tariffs", "Tariff", "OPEC+", "IT", "it", "Nvidia", "export", "(Fed)", "éFed", "Fed,", "“Fed”", "rate\u2013cut", "inflation", "infl",
            "S&P\u2019s", "Moody\u2019s", "Moody's", "U.S.\u2019s"]
    terms = ["Fed", "S&P 500", "US", "rate cut", "tariff", "OPEC", "IT", "Nvidia + export", "infl*", "tariff*", "S&P", "Moody's", "U.S.", "Moody\u2019s + U.S."]
    one, rnd = {t: hr.Words([t]) for t in terms}, random.Random(7)
    found = 0
    for _ in range(20_000):
        title, t = " ".join(rnd.choice(bits) for _ in range(4)), rnd.choice(terms)
        want = bool(hr.hits(title, t))
        assert bool(one[t].any(title)) == want and sorted(one[t].spans(title)) == sorted(hr.hits(title, t)), (title, t)
        found += want
    assert found > 2_000


def test_filtering_twenty_thousand_titles_is_quick():
    rnd = random.Random(3)
    F = "acme widget shares target raised by analyst after strong quarter results beat estimates new deal signed in Texas plant opening".split()
    titles = [" ".join(rnd.choice(F) for _ in range(12)) for _ in range(20_000)]
    es = hr.make_topic("ES", live=("ES",))
    t0 = time.perf_counter()
    assert not any(es.about(x, ["ACME"], ["alpaca"]) for x in titles)
    assert time.perf_counter() - t0 < 1.5


def test_marked_spans_are_javascripts_and_join():
    fed = hr.Words(["Fed", "OPEC", "Moody's"])
    assert hr.marked("\U0001F4C8 Fed holds", fed) == [[3, 6]]
    assert hr.marked("Fed cut bets rise", fed, hr.search_parts('"fed cut" -bets')) == [[0, 7]]
    assert hr.marked("Nothing here", fed) == [] == hr.marked("Fed holds", hr.Words([]))
    assert hr.marked("Moody\u2019s: \u201cno rush\u201d", fed, hr.search_parts('"no rush"')) == [[0, 7], [10, 17]]


def test_terms_as_typed():
    assert hr.clean_terms([" Fed ", "fed", "rate   cut", "", "infl *", "S&P 500", "Nvidia + export*"]) == ["Fed", "rate cut", "infl*", "S&P 500", "Nvidia + export*"]
    assert hr.clean_terms(["tariff, OPEC,Fed,", "S&P", "U.S.", "P&G", "J&J"]) == ["tariff", "OPEC", "Fed", "S&P", "U.S.", "P&G", "J&J"]
    assert hr.clean_terms(["Moody\u2019s", "Moody's"]) == ["Moody\u2019s"]
    for bad in (["a"], ["*"], ["a + b"], ["&&"], ["ta*iff"], ["<b>x"], ["x" * 41], ["--"], ["Fed + -"], ["ok", 5], "Fed", None, [f"word{i}" for i in range(51)]):
        with pytest.raises(ValueError):
            hr.clean_terms(bad)


@pytest.mark.parametrize("bad, why", [("x", "2 to 40 characters"), ("x" * 41, "2 to 40 characters"), ("<b>", "no < or >"), ("ta*iff", "a * only at the end"),
                                      ("&&", "use a word of 2 letters or more"), ("a + b", "use a word of 2 letters or more")])
def test_a_term_that_is_refused_says_why(bad, why):
    with pytest.raises(ValueError) as e:
        hr.clean_terms(["Fed", bad])
    assert str(e.value) == f"\u201c{bad[:40]}\u201d: {why}"


@pytest.mark.parametrize("q, ok", [("fed cut", True), ("fed\u2019s", True), ("fed's -waller", False),
                                   ("\u201crate cut\u201d", True), ("\u201ccut rate\u201d", False), ('"rate cut"', True), ("fed -waller", False), ("aapl", True), ("opec", False),
                                   ('"cut rate"', False), ("press", True), ('"rate c', True), ("fed -", True), ("", True), ("-opec", True)])
def test_search(q, ok):
    assert hr.search_ok(hr.search_parts(q), "Fed's Waller backs a rate cut", "Fed press releases", ["AAPL"]) is ok
    assert hr.search_ok(hr.search_parts(q), "Fed\u2019s Waller backs a rate cut", "Fed press releases", ["AAPL"]) is ok


# ---- about this chart ---------------------------------------------------------------------------------------------------------

LIVE = ("ES", "NQ", "CL", "GC", "MES", "MNQ")


def stock(k):   # (feeds.alpaca.is_stock's answer for these)
    return k in ("AAPL", "ZIM", "SI", "ZS", "V", "BRK.B")


def topic(sym, charts=None):
    return hr.make_topic(sym, charts, LIVE, ("6E", "SR3"), stock)


ABOUT = [
    ("Federal Reserve Board announces approval of application", [], "fed_press", "ES NQ GC"),
    ("Trump delays tariffs on Canada until March", [], "alpaca", "ES NQ"),
    ("Nvidia unveils a new chip", ["NVDA"], "alpaca", "ES NQ"),
    ("Big tech leads the rebound", ["AAPL", "MSFT", "NVDA", "AMZN", "SMCI"], "alpaca", "ES NQ"),
    ("10 stocks with unusual options activity", ["NVDA"] + [f"X{i}" for i in range(9)], "alpaca", ""),
    ("12 stocks moving before the bell", ["NVDA"] + [f"X{i}" for i in range(11)], "alpaca", ""),
    ("Supplier jumps on a new order", ["ACME", "NVDA", "SMCI"], "alpaca", ""),
    ("Nvidia backs two start-ups", ["ACME", "NVDA", "SMCI"], "alpaca", "ES NQ"),
    ("OPEC+ agrees to hold output", ["USO"], "alpaca", "CL"),
    ("Gold hits a record as yields fall", ["GLD"], "alpaca", "GC"),
    ("Acme (NASDAQ:ACME) price target raised", ["ACME"], "alpaca", ""),
    ("Short-Term Energy Outlook released", [], "eia_press", "CL"),
    ("Eli Lilly wins approval", ["LLY"], "alpaca", "ES"),
    ("Google appeals ruling", [], "u1", "ES NQ"),
]


@pytest.mark.parametrize("title, tags, source, where", ABOUT)
def test_what_is_about_a_chart(title, tags, source, where):
    assert [s for s in ("ES", "NQ", "CL", "GC") if topic(s).about(title, tags, [source])] == where.split()


def test_its_biggest_companies_can_be_left_out():
    es = topic("ES", {"ES": {"big": False}})
    big = {"Nvidia unveils a new chip", "Big tech leads the rebound", "Nvidia backs two start-ups", "Eli Lilly wins approval", "Google appeals ruling"}
    for title, tags, source, where in ABOUT:
        assert bool(es.about(title, tags, [source])) == ("ES" in where.split() and title not in big), title
        assert bool(es.about(title, tags, [source], big=True)) == ("ES" in where.split())   # (the settings' two counts)
    assert es.about("Big funds rebalance", ["SPY", "X", "Y"], ["alpaca"]) == "tag"
    assert topic("ES").about("Fed holds", [], ["fed_press"]) == "source" and topic("ES").about("Fed holds", [], ["u1"]) == "word"
    assert topic("ES").about("Nvidia unveils a new chip", ["NVDA"], ["alpaca"]) == "big"
    assert (es.big, topic("ES").big, topic("CL").big) == (False, True, None)


@pytest.mark.parametrize("sym, key", [
    ("ES", "ES"), ("ES1!", "ES"), ("CME_MINI:ES1!", "ES"), ("MES", "ES"), ("MNQ", "NQ"), ("M2K1!", "RTY"), ("MYM1!", "YM"), ("MCL1!", "CL"),
    ("QM1!", "CL"), ("MGC1!", "GC"), ("SI1!", "SI"), ("SIL1!", "SI"), ("MHG1!", "HG"), ("M6E1!", "6E"), ("6E", "6E"), ("MBT1!", "BTC"),
    ("MET1!", "ETH"), ("SPX", "ES"), ("SPY", "ES"), ("NDX", "NQ"), ("QQQ", "NQ"), ("DIA", "YM"), ("IWM", "RTY"), ("VIX", "ES"),
    ("ZB1!", "Rates"), ("SR3", "Rates"), ("FRED:DGS10", "Rates"), ("EIA:PET.WCESTUS1.W", "CL"), ("BTCUSD", "BTC"), ("AAPL", "AAPL"),
    ("SI", "$SI"), ("ZC1!", None), ("EURUSD", None), ("DATA:x.y", None), ("", None),
    ("ES/NQ", "ES + NQ"), ("MES1!/ES1!", "ES"), ("(GC1!/SI1!)*100", "GC + SI"), ("ES1!/ZC1!", "ES"), ("FRED:DGS10-FRED:DGS2", "Rates"),
])
def test_a_charts_topic(sym, key):
    t = topic(sym)
    assert (t.key if t else None) == key


def test_a_stocks_headlines():
    a, z, si = topic("AAPL"), topic("ZIM"), topic("SI")
    assert a.words == ["Apple"] and z.words == [] and a.big is None
    assert a.about("Apple cuts prices", [], ["u1"]) == "word" and a.about("Pineapple prices", [], ["u1"]) == ""
    assert a.about("Chips slide", ["AAPL", "NVDA"], ["alpaca"]) == "tag" and a.about("Chips slide", ["NVDA"], ["alpaca"]) == ""
    for t in ("Zim Integrated (NYSE:ZIM) falls", "Shipping (ZIM) falls", "$ZIM falls"):
        assert z.about(t, [], ["u1"]) == "word", t
    for t in ("ZIM falls", "$ZIMX falls", "(NYSE:AZIM) falls", "(zim)"):   # the letters alone are often a word
        assert z.about(t, [], ["u1"]) == "", t
    assert si.about("Silver jumps", [], ["u1"]) == "" and si.about("Shoulder Innovations (SI) jumps", [], ["u1"]) == "word"
    assert topic("BRK.B").about("x", ["BRK/B"], ["alpaca"]) == "tag"
    assert z.about("Fed holds", [], ["fed_press"]) == ""


def test_the_traders_own_words_for_a_chart():
    es = topic("ES", {"ES": {"words": ["Waller"]}})
    assert es.words == ["Waller"] and "Fed" in es.start and es.about("Waller speaks", [], ["u1"]) == "word"
    assert es.about("Payrolls rise", [], ["u1"]) == "" and es.about("Nvidia rises", [], ["u1"]) == "big"
    assert topic("MES", {"ES": {"words": ["Waller"]}}).words == ["Waller"]            # the micro's are the full-size one's
    both = topic("ES/GC", {"ES": {"words": ["Waller"]}})
    assert both.words[:2] == ["Waller", "gold"] and both.key == "ES + GC"               # a formula's: its parts' as set
    assert topic("ES/GC", {"ES + GC": {"words": ["ratio"]}}).words == ["ratio"]       # ...or its own
    assert topic("ES", {"ES": {"words": []}}).words == es.start                        # none: the starting ones


def test_every_starting_word_is_one_the_settings_take():
    for k, (words, tags, sources, members) in hr.TOPICS.items():
        assert hr.clean_terms(list(words)) == list(words), k
        assert set(sources) <= hr.OFFICIAL and set(members) <= set(hr.BIG) and hr.clean_tags(list(tags)) == list(tags)
        assert not any(w.lower().startswith("rig") for w in words), k   # (the oil drillers' count is not one)


# ---- alerts ----------------------------------------------------------------------------------------------------------------------

def row(title, h, m, word="tariff", how="time", id=1):
    return {"id": id, "title": title, "t": ct(2026, 12, 22, h, m), "how": how, "name": "Alpaca (Benzinga)", "word": word}


def test_an_alerts_text():
    one = row("Trump delays tariffs on Canada until March", 10, 41)
    assert hr.alert_text([one]) == "tariff: Trump delays tariffs on Canada until March (Alpaca (Benzinga), 10:41 CT)"
    assert hr.alert_text([{**one, "how": "seen"}]).endswith("(Alpaca (Benzinga), ~10:41 CT)")
    rows = [row("C", 10, 40), row("A", 10, 41, id=3), row("B", 10, 41, id=2)]
    assert hr.alert_text(rows) == "3 headlines: 10:41 A · 10:41 B · 10:40 C"
    assert hr.alert_text(rows + [row("D", 10, 39), row("E", 10, 38)]) == "5 headlines: 10:41 A · 10:41 B · 10:40 C · and 2 more in the Headlines list"
    assert len(hr.alert_text([row("x" * 300, 10, 41)])) < 210


def test_a_message_is_made_safe_for_discord():
    assert hr.safe_note("@everyone [win](https://evil.example/x)") == "@\u200beveryone [win]\u200b(https:\u200b//evil.example/x)"
    assert hr.safe_note("Fed holds") == "Fed holds"


@pytest.mark.parametrize("now, frm, to, ok", [("06:00", "06:00", "16:00", True), ("15:59", "06:00", "16:00", True), ("16:00", "06:00", "16:00", False),
                                              ("05:59", "06:00", "16:00", False), ("18:00", "17:00", "16:00", True), ("16:30", "17:00", "16:00", False),
                                              ("03:00", "17:00", "16:00", True), ("03:00", "08:00", "08:00", True)])
def test_the_hours(now, frm, to, ok):
    assert hr.in_hours(int(now[:2]) * 60 + int(now[3:]), frm, to) is ok


def test_where_an_alert_went():
    assert hr.alert_note(["app", "discord"], []) == "Sent to your app notifications and your private Discord channel. Headlines go nowhere else."
    assert hr.alert_note(["app"], ["discord-2"]) == ("Sent to your app notifications; your private Discord channel did not take it. "
                                                     "Headlines go nowhere else.")
    assert hr.alert_note([], ["app"]) == "Not sent: your app notifications did not take it."
    assert hr.alert_note([], []) == "Shown here only: turn on app notifications (Connections)."
    assert hr.alert_note([], [], True) == "Shown here only: turn on app notifications, or mark a Discord channel private (Connections)."
