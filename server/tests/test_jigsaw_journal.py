"""Jigsaw's trades in the Journal's report: counted, tagged, the accounts chosen there, its line and its foot, MAE and MFE of a
micro from its full-size contract's bars."""
from jigsaw_made import A, D, O, P
from test_jigsaw import EXAMPLE_A, MES, NET_A, Server, along, bars, ct, env, nt, write   # noqa: F401   (env: the fixture)


def report(s, **q):
    return s.get("/api/journal/report", **{"range": "all", **q})


def test_the_report_counts_them(env):   # noqa: F811
    write(env, D, EXAMPLE_A)
    with Server() as s:
        nt(s, "Sim101", [(ct(D, "10:00:00"), 1, 1, 6900.0), (ct(D, "10:01:00"), -1, 1, 6901.0)])
        s.step()
        got = report(s)
        assert got["total"] == 1 and got["jigsaw"]["line"]["kind"] == "choose" and got["jigsaw"]["last"] == ct(D, "09:40:12")
        s.put(accounts={A: {"take": True}})
        got = report(s)
        assert got["total"] == 2 and got["summary"]["net"] == round(NET_A + 4.0, 2) and [a["name"] for a in got["accounts"]] == [A, "Sim101"]
        t = next(t for t in got["trades"] if t["account"] == A)
        assert (t["symbol"], t["contract"], t["commission"], t["net"], t["key"]) == ("MES", "MES 03-27", 2 * MES, NET_A, f"jig:{D}:101:1")
        assert got["jigsaw"] == {"line": None, "last": ct(D, "09:40:12")}
        assert report(s, source="practice")["jigsaw"] is None
        s.put(on=False)
        assert report(s)["jigsaw"] is None and report(s)["total"] == 1
        jig, s.m.jigsaw = s.m.jigsaw, None
        assert report(s)["jigsaw"] is None
        s.m.jigsaw = jig
        jig.line = lambda: 1 / 0   # whatever it raises, the report goes on
        assert report(s)["jigsaw"] is None and report(s)["total"] == 1


def test_a_tag_and_a_note_stay(env):   # noqa: F811
    write(env, D, EXAMPLE_A)
    with Server() as s:
        s.step()
        s.put(accounts={A: {"take": True}})
        t = report(s)["trades"][0]
        r = s.client.put("/api/journal/note", json={"account": A, "key": t["key"], "ids": t["ids"], "tags": ["Patient"], "note": "by the plan"})
        assert r.status_code == 200, r.text
        mine = lambda: [(x["tags"], x["note"]) for x in report(s)["trades"]]
        assert mine() == [(["Patient"], "by the plan")]
        s.client.post("/api/jigsaw/reread")
        s.step()
        assert mine() == [(["Patient"], "by the plan")]
        s.put(accounts={A: {"take": False}})
        assert mine() == []
        s.put(accounts={A: {"take": True}})
        assert mine() == [(["Patient"], "by the plan")]
        assert s.client.put("/api/journal/note", json={"account": A, "key": "jig:none", "tags": [], "note": "x"}).status_code == 404


L = "1234567@Broker"
LINES = [x.replace(A, L) for x in (O("09:00:00", "a", "Buy", 1, 1, "6900.00"), O("09:10:00", "b", "Sell", 1, 1, "6904.00"),
                                   O("10:00:00", "c", "Sell", 2, 2, "6900.00"), O("10:10:00", "d", "Buy", 2, 2, "6898.00"))]
NT_DAY = [(ct("2026-12-23", "09:00:00"), 1, 1, 6890.0), (ct("2026-12-23", "09:01:00"), -1, 1, 6891.0)]   # of another day: it links the account


def noted(s):
    """[(account, its key's kind, tags, note)] of the trades of the logs' day, and the notes without a trade."""
    got = report(s)
    return ([(t["account"], t["key"].split(":")[0], t["tags"], t["note"]) for t in sorted(got["trades"], key=lambda t: t["entry_ts"]) if t["day"] == D], got["orphans"])


def note(s, i, text):
    t = [t for t in sorted(report(s)["trades"], key=lambda t: t["entry_ts"]) if t["day"] == D][i]
    r = s.client.put("/api/journal/note", json={"account": t["account"], "key": t["key"], "ids": t["ids"], "was": t.get("was", []), "tags": t["tags"] or ["Patient"], "note": text})
    assert r.status_code == 200, r.text


def test_notes_stay_on_their_trades_as_an_account_is_linked_and_not(env):   # noqa: F811
    """Tagged while only Jigsaw had the account; then NinjaTrader reports it (by its name), then its fills of that day come too;
    then the two are said to be two accounts, and one again."""
    write(env, D, LINES)
    with Server() as s:
        s.step()
        s.take(L)
        note(s, 0, "one")
        note(s, 1, "two")
        want = lambda acct, *kinds: ([(acct, k, ["Patient"], n) for k, n in zip(kinds, ("one", "two"))], [])
        assert noted(s) == want(L, "jig", "jig")
        nt(s, "1234567", NT_DAY)
        assert noted(s) == want("1234567", "jig", "jig")
        t = ct(D, "09:00:00") + 1500
        nt(s, "1234567", [(t, 1, 1, 6900.0), (t + 600_000, -1, 1, 6904.0)])   # the first trade, 1.5 s later by its clock
        got = noted(s)
        assert [x[1:] for x in got[0]] == [(f"1234567-{t}-0", ["Patient"], "one"), ("jig", ["Patient"], "two")] and not got[1]
        s.put(accounts={L: {"same": ""}})
        got = noted(s)
        assert ([x for x in got[0] if x[0] == L], got[1]) == want(L, "jig", "jig") and [x[2:] for x in got[0] if x[0] != L] == [([], "")]
        s.put(accounts={L: {"same": "1234567"}})
        assert [x[2:] for x in noted(s)[0]] == [(["Patient"], "one"), (["Patient"], "two")]


def test_a_note_written_while_linked(env):   # noqa: F811
    """Saved under NinjaTrader's name, in place of the one under Jigsaw's: once, wherever the trade goes after."""
    write(env, D, LINES)
    with Server() as s:
        s.step()
        s.take(L)
        note(s, 1, "old")
        nt(s, "1234567", NT_DAY)
        note(s, 0, "one")
        note(s, 1, "two")
        assert [x[2:] for x in noted(s)[0]] == [(["Patient"], "one"), (["Patient"], "two")]
        assert s.m.store.path and s.call(lambda: s.m.store.db.execute("SELECT COUNT(*), COUNT(DISTINCT account) FROM trade_notes").fetchone()[:]) == (2, 1)
        s.put(accounts={L: {"same": ""}})
        assert noted(s) == ([(L, "jig", ["Patient"], "one"), (L, "jig", ["Patient"], "two")], [])
        s.put(accounts={L: {"same": "1234567"}})
        nt(s, "1234567", [(ct(D, "09:00:00") - 900, 1, 1, 6900.0), (ct(D, "09:10:00") - 900, -1, 1, 6904.0), (ct(D, "10:00:00") - 900, -1, 2, 6900.0), (ct(D, "10:10:00") - 900, 1, 2, 6898.0)])
        got = noted(s)   # NinjaTrader's fills of that day came last: the trades have its ids now
        assert [x[0] for x in got[0]] == ["1234567"] * 2 and [x[2:] for x in got[0]] == [(["Patient"], "one"), (["Patient"], "two")] and not got[1]


def test_a_note_on_what_was_held_before_the_logs(env):   # noqa: F811
    """Its key is its position's time: NinjaTrader's own position is another, a second later."""
    write(env, D, [x.replace(A, L) for x in (P("09:00:00.000", "Long", 0, "6900.00"), O("09:00:00.033", "a", "Sell", 1, 1, "6904.00"))])
    with Server() as s:
        s.step()
        s.take(L)
        note(s, 0, "held")
        assert noted(s) == ([(L, "pos", ["Patient"], "held")], [])
        nt(s, "1234567", NT_DAY)
        assert noted(s) == ([("1234567", "pos", ["Patient"], "held")], [])
        s.call(s.m.store.add_position, {"account": "1234567", "symbol": "MES", "contract": "MES 03-27", "ts": ct(D, "09:00:00") + 900, "qty": 1, "avg_price": 6900.0, "point_value": 5.0})
        nt(s, "1234567", [(ct(D, "09:00:01"), -1, 1, 6904.0)])
        assert noted(s) == ([("1234567", "pos", ["Patient"], "held")], [])


def test_the_journals_choice_goes_with_the_account(env):   # noqa: F811
    from chartsrv import journal_notes
    live = lambda s: s.call(lambda: journal_notes.settings(s.m.store)["accounts"]["live"])
    write(env, D, LINES)
    with Server() as s:
        nt(s, "Sim101", NT_DAY)
        s.step()
        s.take(L)
        s.call(lambda: journal_notes.save_settings(s.m.store, {"accounts": {"live": [L]}}))
        nt(s, "1234567", NT_DAY)   # linked by its name, while nobody looks
        s.sent.clear()
        s.step(look=False)
        assert live(s) == ["1234567"] and {"type": "journal", "source": None, "page": None} in s.sent
        s.put(accounts={L: {"same": ""}})
        assert live(s) == ["1234567", L]
        s.put(accounts={L: {"same": "Sim101"}})
        assert live(s) == ["1234567", "Sim101"]
        s.call(lambda: journal_notes.save_settings(s.m.store, {"accounts": {"live": ["1234567"]}}))   # taken out by hand: stays out
        s.step(look=False)
        assert live(s) == ["1234567"]


def test_the_accounts_chosen_in_the_journal(env):   # noqa: F811
    from chartsrv import journal_notes
    write(env, D, EXAMPLE_A)
    live = lambda s: s.call(lambda: journal_notes.settings(s.m.store)["accounts"]["live"])
    with Server() as s:
        s.step()
        s.put(accounts={A: {"take": True}})
        assert live(s) is None   # all of them: nothing to add
        s.put(accounts={A: {"take": False}})
        s.call(lambda: journal_notes.save_settings(s.m.store, {"accounts": {"live": ["Sim101"]}}))
        s.sent.clear()
        got = s.put(accounts={A: {"take": True}})
        assert live(s) == ["Sim101", A] and got["accounts"][0]["journal"]
        assert {"type": "journal", "source": None, "page": None} in s.sent and {"type": "fill"} in s.sent
        s.call(lambda: journal_notes.save_settings(s.m.store, {"accounts": {"live": ["Sim101"]}}))   # taken out in the Journal
        assert s.get("/api/jigsaw")["accounts"][0]["journal"] is False
        assert s.put(accounts={A: {"take": True}})["accounts"][0]["journal"] is False   # no change made here: stays out
        assert s.put(journal=A)["accounts"][0]["journal"] and live(s) == ["Sim101", A]


def test_a_micros_mae_and_mfe_from_the_full_size_bars(env):   # noqa: F811
    """No bars of MES stored: ES's, unless they are another contract month."""
    write(env, D, [O("10:00:05", 1, "Buy", 1, 1, "6960.00"), O("10:10:05", 2, "Sell", 1, 1, "6970.00"),
                   O("11:00:05", 3, "Buy", 1, 1, "7070.00"), O("11:10:05", 4, "Sell", 1, 1, "7080.00")])
    with Server() as s:
        bars(s, "ES", D)
        s.step()
        s.put(accounts={A: {"take": True}})
        far, near = report(s)["trades"]
        assert (near["mae"], near["mfe"]) == (1.0, 11.0) and far["mae"] is None and far["mfe"] is None
