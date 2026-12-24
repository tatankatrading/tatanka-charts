"""Tags and notes on trades (journal_notes.py): they stay with the trade when it is made again from its fills, per account
and source; moving and dropping an account's (practice sessions), renaming a tag, and the journal's settings."""
import json

import pytest

from chartsrv import journal, journal_notes as jn
from chartsrv.store import Store
from test_journal import T, fill

SCALE = [fill(T, 1, 1, 6900.0, 1), fill(T + 60_000, 1, 1, 6898.0, 2), fill(T + 120_000, -1, 1, 6905.0, 3),
         fill(T + 180_000, -1, 3, 6906.0, 4), fill(T + 240_000, 1, 2, 6902.0, 5)]   # long 2, then through flat to short 2


@pytest.fixture
def st(tmp_path):
    s = Store(tmp_path / "c.db")
    yield s
    s.close()


def put(st, t, tags=(), note="", source="live", was=()):
    return jn.save(st, source, {"account": t["account"], "key": t["key"], "contract": t["contract"], "side": 1 if t["side"] == "long" else -1,
                                "entry_ts": t["entry_ts"], "ids": t["ids"], "tags": list(tags), "note": note}, was)


def seen(st, trades, source="live"):
    """(tags, note) of each trade, the orphans' keys."""
    lost = jn.attach(trades, jn.load(st.db, source), T + 10**9)
    return [(t["tags"], t["note"]) for t in trades], [n["key"] for n in lost]


def table(st):
    return [tuple(r) for r in st.db.execute("SELECT source, account, key, tags, note FROM trade_notes ORDER BY source, account, key")]


def test_a_reversal_s_fill_is_the_key_of_the_trade_it_opens(st):
    lg, sh = journal.trades(SCALE)
    assert (lg["key"], round(lg["net"], 2), sh["key"], round(sh["net"], 2)) == ("x1", 643.2, "x4", 396.6)
    put(st, sh, ["Chased"], "sold the high")
    assert seen(st, journal.trades(SCALE)) == ([([], ""), (["Chased"], "sold the high")], [])


def test_a_fill_that_comes_late_moves_the_key_not_the_note(st):
    put(st, journal.trades(SCALE[1:3])[0], ["Planned"])               # x1 not in yet: the trade opens with x2
    trs = journal.trades(SCALE)
    assert seen(st, trs)[0] == [(["Planned"], ""), ([], "")] and trs[0]["was"] == ["x2"]
    put(st, trs[0], ["Planned", "A+"], was=trs[0]["was"])             # saved again: under the present key, one row
    assert [r[2] for r in table(st)] == ["x1"]


def test_a_longer_period_starts_the_trade_earlier(st):
    """The note's key is an exit side's or an unknown fill now, but one of its ids is an add of the trade."""
    fills = [fill(T - 60_000, 1, 1, 6890.0, 0)] + SCALE[:2] + [fill(T + 90_000, -1, 3, 6905.0, 9)]
    lg = journal.trades(SCALE[:2])[0]
    put(st, {**lg, "key": "gone", "ids": ["gone", "x2"]}, ["News"])
    trs = journal.trades(fills)
    assert trs[0]["key"] == "x0" and seen(st, trs) == ([(["News"], "")], [])


def test_a_position_s_note_finds_the_trade_made_from_its_fills_later(st):
    pos = {"account": "Sim101", "symbol": "ES", "contract": "ES 12-26", "ts": T + 30_000, "qty": 1, "avg_price": 6900.0, "point_value": 50.0}
    p = journal.trades([fill(T + 120_000, -1, 1, 6905.0, 3)], [pos])[0]
    assert p["key"] == f"pos:ES 12-26:{T + 30_000}"
    put(st, p, note="held from before")
    trs = journal.trades([fill(T, 1, 1, 6900.0, 1), fill(T + 120_000, -1, 1, 6905.0, 3), fill(T + 200_000, -1, 1, 6905.0, 6), fill(T + 300_000, 1, 1, 6905.0, 7)])
    assert seen(st, trs) == ([([], "held from before"), ([], "")], [])
    assert seen(st, trs[1:])[1] == [p["key"]]    # the short alone: no trade of that side then


def test_two_notes_on_one_trade_become_one(st, monkeypatch):
    now = iter((100, 200, 300))
    monkeypatch.setattr(jn.time, "time", lambda: next(now))
    lg = journal.trades(SCALE)[0]
    put(st, {**lg, "key": "x2", "ids": ["x2"]}, ["Planned", "News"], "first")
    put(st, lg, ["news", "A+"], "second")
    monkeypatch.undo()
    trs = journal.trades(SCALE)
    assert seen(st, trs)[0][0] == (["Planned", "News", "A+"], "first\n\nsecond") and trs[0]["was"] == ["x2", "x1"]
    put(st, trs[0], trs[0]["tags"], trs[0]["note"], was=trs[0]["was"])
    assert table(st) == [("live", "Sim101", "x1", '["Planned", "News", "A+"]', "first\n\nsecond")]
    put(st, trs[0], [], "")          # nothing left on it: no row
    assert table(st) == []


def test_two_accounts_with_the_same_trade_keep_two_notes(st):
    both = SCALE + [{**f, "account": "Live-1"} for f in SCALE]
    trs = journal.trades(both)
    a, b = (next(t for t in trs if t["account"] == x and t["side"] == "long") for x in ("Sim101", "Live-1"))
    assert a["key"] == b["key"]
    put(st, a, ["Planned"])
    put(st, b, ["Chased"])
    put(st, a, ["News"], source="practice")
    trs = journal.trades(both)
    seen(st, trs)
    assert {t["account"]: t["tags"] for t in trs if t["side"] == "long"} == {"Sim101": ["Planned"], "Live-1": ["Chased"]}
    assert seen(st, journal.trades(SCALE), "practice")[0][0] == (["News"], "")


def test_a_note_with_no_trade_is_listed_not_deleted(st):
    put(st, journal.trades(SCALE)[1], ["Chased"])
    assert seen(st, journal.trades(SCALE[:2])) == ([([], "")], ["x4"]) and len(table(st)) == 1
    assert jn.delete(st, "live", "Sim101", "x4") and not jn.delete(st, "live", "Sim101", "x4") and table(st) == []


# ---- practice: a session renamed, a trade that becomes seen, a session deleted ---------------------------------------------------

def _practice(st):
    lg, sh = journal.trades([{**f, "account": "Practice"} for f in SCALE])
    put(st, {**lg, "key": "x2", "ids": ["x2"]}, ["Planned"], "one", "practice")   # held under an add's id
    put(st, sh, ["Chased"], "", "practice")
    put(st, {**sh, "account": "Practice (seen)"}, [], "seen note", "practice")
    put(st, {**lg, "account": "Practice"}, ["News"], "", "live")
    return lg, sh


def test_move_a_whole_account(st):
    _practice(st)
    with st.db:
        assert jn.move(st, "practice", "Practice", "Practice: May") == 2
        assert jn.move(st, "practice", "Practice (seen)", "Practice: May (seen)") == 1
        assert jn.move(st, "practice", "Practice: May", "Practice: May") == 0
    assert [(r[0], r[1], r[2]) for r in table(st)] == [("live", "Practice", "x1"), ("practice", "Practice: May", "x2"), ("practice", "Practice: May", "x4"),
                                                       ("practice", "Practice: May (seen)", "x4")]


def test_move_one_trade_also_held_under_an_add_and_joined_with_one_there(st):
    lg, sh = _practice(st)
    with st.db:
        assert jn.move(st, "practice", "Practice", "Practice (seen)", keys=["x1", "x2", "x3"]) == 1
    assert [r[1:] for r in table(st) if r[0] == "practice"] == [("Practice", "x4", '["Chased"]', ""), ("Practice (seen)", "x2", '["Planned"]', "one"),
                                                                ("Practice (seen)", "x4", "[]", "seen note")]
    with st.db:
        assert jn.move(st, "practice", "Practice", "Practice (seen)", keys={"x4", "x5"}) == 1
    assert ("practice", "Practice (seen)", "x4", '["Chased"]', "seen note") in table(st) and len(table(st)) == 3


def test_move_and_drop_never_commit(st):
    _practice(st)
    before = table(st)
    with pytest.raises(RuntimeError):
        with st.db:
            jn.move(st, "practice", "Practice", "Practice: x")
            assert jn.drop(st, "practice", "Practice: x") == 2
            assert st.db.in_transaction
            raise RuntimeError
    assert table(st) == before
    with st.db:
        assert jn.drop(st, "practice", "Practice") == 2
    assert [r[:2] for r in table(st)] == [("live", "Practice"), ("practice", "Practice (seen)")]


def test_an_account_renamed_or_gone_in_the_accounts_chosen(st):
    jn.save_settings(st, {"accounts": {"practice": ["Practice: May", "Practice"], "live": ["Practice: May"]}})
    with st.db:
        jn.move(st, "practice", "Practice: May", "Practice: June")
        jn.move(st, "practice", "Practice", "Practice (seen)", keys=["x1"])   # one trade: the account is still there
    assert jn.settings(st)["accounts"] == {"live": ["Practice: May"], "practice": ["Practice: June", "Practice"]}
    with pytest.raises(RuntimeError):
        with st.db:
            jn.drop(st, "practice", "Practice")
            raise RuntimeError
    assert jn.settings(st)["accounts"]["practice"] == ["Practice: June", "Practice"]
    with st.db:
        jn.drop(st, "practice", "Practice")
        jn.drop(st, "practice", "Practice: June")
    assert jn.settings(st)["accounts"] == {"live": ["Practice: May"], "practice": None}


# ---- tags ------------------------------------------------------------------------------------------------------------------------------

def test_rename_a_tag_everywhere(st):
    lg, sh = journal.trades(SCALE)
    put(st, lg, ["Planned", "News"])
    put(st, sh, ["planned"], source="practice")
    assert jn.rename(st, "Planned", " By the plan ") == 2
    assert [json.loads(r[3]) for r in table(st)] == [["By the plan", "News"], ["By the plan"]]
    names = [t["name"] for t in jn.settings(st)["tags"]]
    assert names[0] == "By the plan" and len(names) == 8 and jn.settings(st)["tags"][0]["color"] == "#26a69a"
    assert jn.rename(st, "News", "by the plan") == 2                     # into one there: they become one, spelled as asked
    assert [json.loads(r[3]) for r in table(st)] == [["by the plan"], ["by the plan"]]
    assert [t["name"] for t in jn.settings(st)["tags"]].count("by the plan") == 1 and len(jn.settings(st)["tags"]) == 7
    for bad in ("", "x" * 25, "a,b", "a;b", "a\nb"):
        with pytest.raises(ValueError, match="^to: "):
            jn.rename(st, "Chased", bad)


def test_a_note_s_limits():
    quick = jn.spellings([], jn.DEFAULTS["tags"])
    assert jn.clean_note(["planned", " Planned ", "own tag"], " x \n", quick) == (["Planned", "own tag"], "x")
    for tags, note, says in (([f"t{i}" for i in range(13)], "", "up to 12"), ([], "x" * 4001, "4,000"), (["a,b"], "", "tags"), ("x", "", "list")):
        with pytest.raises(ValueError, match=says):
            jn.clean_note(tags, note, quick)
    assert jn.clean_note([f"t{i}" for i in range(12)], "x" * 4000, quick)[1] == "x" * 4000


# ---- settings ---------------------------------------------------------------------------------------------------------------------------

def test_settings_start_save_and_keep_only_what_was_saved(st):
    assert jn.settings(st) == jn.DEFAULTS and jn.chosen(st) == []
    assert jn.save_settings(st, {"at": 4, "accounts": {"live": ["Sim101", "Sim101", "Live-1"]}})["accounts"] == {"live": ["Sim101", "Live-1"], "practice": None}
    assert st.get_setting("journal") == {"at": 4, "accounts": {"live": ["Sim101", "Live-1"]}} and jn.chosen(st) == ["live"]
    jn.save_settings(st, {"accounts": {"live": None}})
    assert jn.settings(st)["accounts"]["live"] is None and jn.chosen(st) == ["live"] and jn.settings(st)["at"] == 4


@pytest.mark.parametrize("patch, field", [({"at": 0.4}, "at"), ({"at": 21}, "at"), ({"at": True}, "at"), ({"at": float("nan")}, "at"), ({"react": 31}, "react"),
                                          ({"react": 2.9}, "react"), ({"at": 11}, "react"), ({"within": 0}, "within"), ({"within": 121}, "within"),
                                          ({"within": 1.5}, "within"), ({"near": 0.4}, "near"), ({"near": 11}, "near"), ({"accounts": {"live": []}}, "accounts.live"),
                                          ({"accounts": {"live": ["x" * 81]}}, "accounts.live"), ({"accounts": {"sim": None}}, "accounts"),
                                          ({"tags": [{"name": "a", "color": "red"}]}, "tags"), ({"tags": [{"name": "", "color": "#112233"}]}, "tags"),
                                          ({"tags": [{"name": n, "color": "#112233"} for n in ("a", "A")]}, "tags"),
                                          ({"tags": [{"name": f"t{i}", "color": "#112233"} for i in range(41)]}, "tags"), ({"risk": 1}, "unknown setting risk")])
def test_settings_limits(st, patch, field):
    with pytest.raises(ValueError, match=f"^{field}"):
        jn.save_settings(st, patch)
    assert st.get_setting("journal") is None


def test_the_two_distances_are_read_back_as_a_pair(st):
    """The touch at 12 or 20 is fine with the reaction off or further out, but was read as 3 beside the reaction's 10."""
    for react, at in ((0, 12), (0, 20), (15, 12), (30, 20)):
        assert jn.save_settings(st, {"react": react})["react"] == react
        assert jn.save_settings(st, {"at": at})["at"] == at
        assert (jn.settings(st)["at"], jn.settings(st)["react"]) == (at, react)
        jn.save_settings(st, {"at": 3})
    st.set_setting(jn.SETTING, {"at": 12, "react": 5, "near": 4})        # not a pair the app saves: both as they start
    assert [jn.settings(st)[k] for k in ("at", "react", "near")] == [jn.DEFAULTS["at"], jn.DEFAULTS["react"], 4]


def test_a_tag_s_spelling():
    """As the quick list has it, else as most notes do, else the last one saved."""
    notes = [{"tags": t} for t in (["Fomo", "news"], ["fomo"], ["fomo", "Late"], ["LATE"])]
    got = jn.spellings(notes, jn.DEFAULTS["tags"])
    assert (got["fomo"], got["news"], got["late"], got["planned"]) == ("fomo", "News", "LATE", "Planned")


def test_a_change_is_checked_with_what_is_stored(st):
    jn.save_settings(st, {"at": 8})
    with pytest.raises(ValueError, match="^react: 0 .off., or no less than the touch's 8"):
        jn.save_settings(st, {"react": 7})
    assert jn.save_settings(st, {"react": 0})["react"] == 0
    st.set_setting("journal", {"at": "x", "react": 12, "tags": 5})   # not right in the database: as it starts
    assert {k: jn.settings(st)[k] for k in ("at", "react")} == {"at": 3.0, "react": 12} and jn.settings(st)["tags"] == jn.DEFAULTS["tags"]


# ---- the database -------------------------------------------------------------------------------------------------------------------------

def test_a_backup_brings_the_notes_back_and_leaves_this_database_s_rolls(tmp_path):
    from chartsrv import backup
    db = tmp_path / "chart.db"
    s = Store(db)
    lg, sh = journal.trades(SCALE)
    put(s, lg, ["Planned"], "kept")
    s.set_setting("journal_rolls", {"ES": [1]})
    s.close()
    file = backup.make(db, tmp_path / "backups")
    s = Store(db)
    s.db.execute("DELETE FROM trade_notes")
    s.db.commit()
    put(s, sh, ["News"])
    s.set_setting("journal_rolls", {"ES": [1, 2]})
    s.close()
    assert backup.restore(db, file)["trade_notes"] == 1
    s = Store(db)
    assert table(s) == [("live", "Sim101", "x1", '["Planned"]', "kept")] and s.get_setting("journal_rolls") == {"ES": [1, 2]}
    s.close()


def test_an_old_database_opens_and_the_old_code_opens_a_new_one(tmp_path):
    """The table is added on opening; a server before this knows neither it nor the settings, and changes nothing of them."""
    import sqlite3
    from chartsrv import store as st_mod
    old = st_mod.SCHEMA.replace("CREATE TABLE IF NOT EXISTS trade_notes", "CREATE TABLE IF NOT EXISTS never")
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript(old.replace("never", "gone"))
    db.execute("DROP TABLE gone")
    db.execute("INSERT INTO settings VALUES ('watchlists', '1')")
    db.commit()
    db.close()
    s = Store(path)
    put(s, journal.trades(SCALE)[0], ["Planned"])
    s.close()
    db = sqlite3.connect(path)
    db.executescript(old)   # the old code's start
    assert db.execute("SELECT COUNT(*) FROM trade_notes").fetchone()[0] == 1 and db.execute("SELECT value FROM settings").fetchone()[0] == "1"
    db.close()
