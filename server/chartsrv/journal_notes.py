"""The journal's settings (the `journal` setting) and the tags and notes on trades (the trade_notes table).

A note is kept under the trade's key, the execution id of the fill that opened it (journal._finish), with the ids of its
entry side beside it: a trade is made again from its fills on every ask, and a fill that comes late, or a longer period,
can start it a fill earlier. attach() finds its trade by the first that fits: the same key; its key among the trade's
ids; one of its ids among them; else the same contract and side, its entry inside the trade. A note with no trade is
listed as such, never deleted by itself. Live and practice notes never meet (`source`).

Written on the server's own connection only: another's commit would read as another program's (app.watch_db)."""
import json
import math
import re
import time
from collections import defaultdict

SETTING = "journal"
SOURCES = ("live", "practice")
TAG_MAX, TAG_LEN, NOTE_TAGS, NOTE_LEN, IDS_MAX, ACCOUNTS_MAX, NAME_LEN = 40, 24, 12, 4_000, 200, 200, 80
DEFAULTS = {
    "accounts": {"live": None, "practice": None},   # None: all, later ones too (practice: but for the ones already seen)
    "at": 3.0, "react": 10.0, "within": 15, "near": 2.0,   # journal_levels: % of the average day's range, minutes
    "tags": [{"name": n, "color": c} for n, c in (
        ("Planned", "#26a69a"), ("Not planned", "#ef5350"), ("Chased", "#ff9800"), ("Early exit", "#ffd54f"),
        ("Held too long", "#ab47bc"), ("Moved stop", "#ec407a"), ("News", "#42a5f5"), ("A+", "#cea236"))]}
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


# --- settings ---------------------------------------------------------------------------------------------------------
def _number(v, name: str, lo: float, hi: float) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise ValueError(f"{name}: a number from {lo:g} to {hi:g}")
    return v


def tag_name(v, field: str = "tags") -> str:
    name = v.strip() if isinstance(v, str) else ""
    if not 1 <= len(name) <= TAG_LEN or re.search(r"[,;\x00-\x1f\x7f]", name):
        raise ValueError(f"{field}: a tag has 1 to {TAG_LEN} characters, no comma or semicolon")
    return name


def _accounts(v, field: str):
    if v is None:
        return None
    if not isinstance(v, list) or not 1 <= len(v) <= ACCOUNTS_MAX or not all(isinstance(a, str) and 1 <= len(a) <= NAME_LEN for a in v):
        raise ValueError(f"{field}: all of them (null), or 1 to {ACCOUNTS_MAX} account names")
    return list(dict.fromkeys(v))


def _tags(v) -> list[dict]:
    if not isinstance(v, list) or len(v) > TAG_MAX or not all(isinstance(t, dict) for t in v):
        raise ValueError(f"tags: up to {TAG_MAX} of a name and a color")
    out = [{"name": tag_name(t.get("name")), "color": str(t.get("color", "")).lower()} for t in v]
    if not all(COLOR.match(t["color"]) for t in out):
        raise ValueError("tags: a color is #rrggbb")
    if len({t["name"].lower() for t in out}) < len(out):
        raise ValueError("tags: two have the same name")
    return out


def _apart(s: dict) -> bool:
    """The reaction's distance is less than the touch's: every trade in its reach would be at the touch."""
    return 0 < s["react"] < s["at"]


def clean(patch: dict, have: dict) -> dict:
    """The settings with a change (any part of them) in; ValueError names the field that is wrong."""
    out = _parts(patch, have)
    if _apart(out):
        raise ValueError(f"react: 0 (off), or no less than the touch's {out['at']:g}")
    return out


def _parts(patch: dict, have: dict) -> dict:
    """clean(), each part checked by itself."""
    if not isinstance(patch, dict) or (other := set(patch) - set(DEFAULTS)):
        raise ValueError(f"unknown setting {sorted(other)[0]}"[:80] if isinstance(patch, dict) else "settings: an object")
    out = {**have, "accounts": dict(have["accounts"])}
    if "accounts" in patch:
        acc = patch["accounts"]
        if not isinstance(acc, dict) or set(acc) - set(SOURCES):
            raise ValueError("accounts: live and practice")
        out["accounts"].update({k: _accounts(v, f"accounts.{k}") for k, v in acc.items()})
    if "at" in patch:
        out["at"] = _number(patch["at"], "at", 0.5, 20)
    if "react" in patch:
        out["react"] = _number(patch["react"], "react", 0, 30)
    if "near" in patch:
        out["near"] = _number(patch["near"], "near", 0.5, 10)
    if "within" in patch:
        out["within"] = _number(patch["within"], "within", 1, 120)
        if out["within"] != int(out["within"]):
            raise ValueError("within: whole minutes")
        out["within"] = int(out["within"])
    if "tags" in patch:
        out["tags"] = _tags(patch["tags"])
    return out


def settings(store) -> dict:
    """The settings as stored, a part that is missing or not right as it starts. The two distances are checked against
    each other once both are in: one of them beside the other's starting value can look wrong."""
    raw, out = store.get_setting(SETTING, {}), {**DEFAULTS}
    for k in DEFAULTS if isinstance(raw, dict) else ():
        if k in raw:
            try:
                out = _parts({k: raw[k]}, out)
            except ValueError:
                pass
    return {**out, "at": DEFAULTS["at"], "react": DEFAULTS["react"]} if _apart(out) else out


def chosen(store) -> list[str]:
    """The sources whose accounts were ever chosen (saved), all of them included."""
    raw = store.get_setting(SETTING, {})
    acc = raw.get("accounts") if isinstance(raw, dict) else None
    return [s for s in SOURCES if isinstance(acc, dict) and s in acc]


def save_settings(store, patch: dict) -> dict:
    """Only what was ever saved is stored: the rest follows the app's starting values."""
    now = clean(patch, settings(store))
    raw = store.get_setting(SETTING, {})
    raw = raw if isinstance(raw, dict) else {}
    accounts = {**(raw.get("accounts") if isinstance(raw.get("accounts"), dict) else {}), **{k: now["accounts"][k] for k in patch.get("accounts", ())}}
    store.set_setting(SETTING, {**raw, **{k: now[k] for k in patch}, **({"accounts": accounts} if accounts else {})})
    return now


# --- notes --------------------------------------------------------------------------------------------------------------
def load(db, source: str) -> list[dict]:
    """The source's notes, oldest saved first."""
    out = []
    for r in db.execute("SELECT account, key, contract, side, entry_ts, ids, tags, note, updated FROM trade_notes WHERE source=? "
                        "ORDER BY updated, key", (source,)):
        n = dict(zip(("account", "key", "contract", "side", "entry_ts", "ids", "tags", "note", "updated"), r))
        out.append({**n, "ids": json.loads(n["ids"]), "tags": json.loads(n["tags"])})
    return out


def join_tags(*lists) -> list[str]:
    out = {}
    for t in (t for tags in lists for t in tags):
        out.setdefault(t.lower(), t)
    return list(out.values())


def spellings(notes: list[dict], quick: list[dict]) -> dict[str, str]:
    """{a tag in small letters: how it is written}: as the quick list has it, else as most notes do (of two as many, the
    one saved last). A tag typed with another capital (a phone puts one first by itself) is the same tag."""
    n, last = defaultdict(int), {}
    for i, t in ((i, t) for i, note in enumerate(notes) for t in note["tags"]):
        n[t] += 1
        last[t] = i
    out = {t.lower(): t for t in sorted(n, key=lambda t: (n[t], last[t]))}   # the best one comes last and stays
    return out | {t["name"].lower(): t["name"] for t in quick}


def attach(trades: list[dict], notes: list[dict], until: int | None = None, both=None) -> list[dict]:
    """Each trade gets its tags and note ([] and ""), and `was`, the keys its notes are under ("account, line feed, key" of
    one under another account), when that is not simply its own: saving puts them together under it. Returns the notes with no trade.
    until: how far the fills were read (now, if None). A trade still open there goes no further, a practice one no further
    than its last fill (`last_ts`: its notes have the market's time): a note from after that is of a later trade, whose
    fills were not read, and never this one's.
    both: asked once, when a note's trade is not under its account by its ids: another program's accounts that are
    NinjaTrader's too, or were (Store.fills_same, jigsaw.Jigsaw.same). A trade of theirs changes its account, and its fills
    their ids, as such a link comes and goes; its note is found under the other name, or by what the fill is called there."""
    until = until or int(time.time() * 1000)
    by_key, by_id, by_side = {}, {}, defaultdict(list)
    for t in trades:
        t["tags"], t["note"] = [], ""
        by_key[(t["account"], t["key"])] = t
        by_id.update({(t["account"], i): t for i in t["ids"]})
        by_side[(t["account"], t["contract"], 1 if t["side"] == "long" else -1)].append(t)
    ends = lambda t: t["exit_ts"] or t.get("last_ts") or until   # noqa: E731
    keys, orphans = {}, []
    for n in notes:
        acct, ids, other = n["account"], (n["key"], *n["ids"]), None
        mine = lambda a: by_key.get((a, n["key"])) or next((t for i in ids if (t := by_id.get((a, i)))), None)   # noqa: B023, E731
        t = mine(acct)
        if t is None and both is not None:
            both = both() if callable(both) else both
            other = both["links"].get(acct)
            t = next((t for i in ids for x in both["same"].get((acct, i), ()) if (t := by_id.get(x))), None) or next(
                (t for a in ([other] if other else () if acct in both["ours"] else both["ours"]) if (t := mine(a))), None)
        t = t or max((t for t in by_side[(acct, n["contract"], n["side"])] if t["entry_ts"] <= n["entry_ts"] <= ends(t)), key=lambda t: t["entry_ts"], default=None)
        if t is None and other:   # (the two programs' clocks differ)
            t = min((t for t in by_side[(other, n["contract"], n["side"])] if t["entry_ts"] - both["apart"] <= n["entry_ts"] <= ends(t) + both["apart"]),
                    key=lambda t: abs(t["entry_ts"] - n["entry_ts"]), default=None)
        if t is None:
            orphans.append(n)
            continue
        keys.setdefault(id(t), []).append(n["key"] if acct == t["account"] else f"{acct}\n{n['key']}")
        t["tags"], t["note"] = join_tags(t["tags"], n["tags"]), "\n\n".join(x for x in (t["note"], n["note"]) if x)
        if keys[id(t)] != [t["key"]]:
            t["was"] = keys[id(t)]
    return orphans


def clean_note(tags, note, names: dict[str, str]) -> tuple[list[str], str]:
    """A trade's tags and note as saved, a tag there is already in its spelling (names: spellings()). ValueError on one too
    many or too long."""
    if not isinstance(tags, list) or not isinstance(note, str):
        raise ValueError("tags: a list of names, note: text")
    tags = join_tags([names.get((n := tag_name(t)).lower(), n) for t in tags])
    if len(tags) > NOTE_TAGS:
        raise ValueError(f"tags: up to {NOTE_TAGS} on a trade")
    if len(note) > NOTE_LEN:
        raise ValueError(f"note: up to {NOTE_LEN:,} characters")
    return tags, note.strip()


def _put(db, source: str, n: dict):
    db.execute("INSERT OR REPLACE INTO trade_notes VALUES (?,?,?,?,?,?,?,?,?,?)",
               (source, n["account"], n["key"], n["contract"], n["side"], n["entry_ts"], json.dumps(n["ids"]), json.dumps(n["tags"]),
                n["note"], n["updated"]))


def rows_of(account: str, keys) -> set[tuple[str, str]]:
    """{(account, key)} of a trade's key and its `was`."""
    return {tuple(k.split("\n", 1)) if "\n" in k else (account, k) for k in keys}


def save(store, source: str, n: dict, was=()) -> int:
    """One trade's tags and note under its present key, the ones they were under (`was`) gone with it; nothing left on it:
    no row. n: account, key, contract, side, entry_ts, ids, tags, note. Returns when."""
    now = int(time.time() * 1000)
    with store.db:
        store.db.executemany("DELETE FROM trade_notes WHERE source=? AND account=? AND key=?", [(source, *x) for x in rows_of(n["account"], (n["key"], *was))])
        if n["tags"] or n["note"]:
            _put(store.db, source, {**n, "updated": now})
    return now


def delete(store, source: str, account: str, key: str) -> bool:
    with store.db:
        return store.db.execute("DELETE FROM trade_notes WHERE source=? AND account=? AND key=?", (source, account, key)).rowcount > 0


def rename(store, old: str, new: str) -> int:
    """A tag's new name, in the quick list and on every trade that has it, in one step; one already there: they become one.
    Returns how many trades changed."""
    new, same, changed = tag_name(new, "to"), old.strip().lower(), 0
    if not same:
        raise ValueError("from: a tag's name")
    have = settings(store)
    tags, seen = [], set()
    for t in have["tags"]:
        name = new if t["name"].lower() in (same, new.lower()) else t["name"]
        if name.lower() not in seen:
            seen.add(name.lower())
            tags.append({**t, "name": name})
    raw = store.get_setting(SETTING, {})
    with store.db:   # (set_setting would commit by itself)
        if tags != have["tags"]:
            store.db.execute("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                             (SETTING, json.dumps({**(raw if isinstance(raw, dict) else {}), "tags": tags})))
        for source in SOURCES:
            for n in load(store.db, source):
                now = join_tags([new if t.lower() in (same, new.lower()) else t for t in n["tags"]])
                if now != n["tags"]:
                    store.db.execute("UPDATE trade_notes SET tags=? WHERE source=? AND account=? AND key=?", (json.dumps(now), source, n["account"], n["key"]))
                    changed += 1
    return changed


# --- for practice trading: inside its own transaction on store.db (these only execute, they never commit) ----------------------
def move(store, source: str, old: str, new: str, keys=None) -> int:
    """The notes of account `old` go to account `new`: all of them (a session renamed), or with `keys` (execution ids) those
    whose key or one of whose ids is among them (a trade that changes account). One already there under the same key: the
    two become one, as attach() joins them. A renamed account chosen in the menu stays chosen. Returns how many moved."""
    if old == new:
        return 0
    if keys is None:
        _rechoose(store, source, old, new)
    want, all_ = None if keys is None else set(keys), load(store.db, source)
    there = {n["key"]: n for n in all_ if n["account"] == new}
    moved = [n for n in all_ if n["account"] == old and (want is None or want & {n["key"], *n["ids"]})]
    for n in moved:
        store.db.execute("DELETE FROM trade_notes WHERE source=? AND account=? AND key=?", (source, old, n["key"]))
        have = there.get(n["key"])
        if have:
            a, b = sorted((have, n), key=lambda x: x["updated"])
            n = {**b, "ids": list(dict.fromkeys(a["ids"] + b["ids"])), "tags": join_tags(a["tags"], b["tags"]),
                 "note": "\n\n".join(x for x in (a["note"], b["note"]) if x)}
        _put(store.db, source, {**n, "account": new})
    return len(moved)


def _rechoose(store, source: str, old: str, new: str | None) -> None:
    """An account's new name (None: it is gone) in the accounts chosen for a source; none left of them: all."""
    raw = store.get_setting(SETTING, {})
    names = (raw.get("accounts") or {}).get(source) if isinstance(raw, dict) else None
    if isinstance(names, list) and old in names:
        names = list(dict.fromkeys(new if n == old else n for n in names if n != old or new)) or None
        store.db.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps({**raw, "accounts": {**raw["accounts"], source: names}}), SETTING))


def drop(store, source: str, account: str) -> int:
    """That account's notes, gone (its session deleted), and its place in the accounts chosen. Returns how many."""
    _rechoose(store, source, account, None)
    return store.db.execute("DELETE FROM trade_notes WHERE source=? AND account=?", (source, account)).rowcount
