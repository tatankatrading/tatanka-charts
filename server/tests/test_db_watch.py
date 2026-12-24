"""app.watch_db: another program's write restarts the server, update.cmd's note that it found nothing does not."""
import asyncio

import pytest

from chartsrv import app as appmod
from chartsrv import fix_catchup
from chartsrv.models import Tick
from chartsrv.store import Store


def watched(tmp_path, monkeypatch, write) -> bool:
    """Whether the server restarts when another connection does `write(path)`."""
    path, hits = tmp_path / "chart.db", []
    store = Store(path)
    monkeypatch.setattr(appmod, "DB_QUIET_S", 0.1)
    monkeypatch.setattr(appmod, "restart_server", lambda: hits.append(1))

    async def go():
        t = asyncio.create_task(appmod.watch_db(store, every=0.02))
        await asyncio.sleep(0.1)
        write(path)
        await asyncio.wait([t], timeout=0.8)
        t.cancel()
    asyncio.run(go())
    store.close()
    return bool(hits)


def add_trade(path):
    other = Store(path)
    other.write([Tick("ES", 1_790_000_000_000, 7000.0, 1, 1)], [])
    other.close()


def test_another_programs_trades_restart_the_server(tmp_path, monkeypatch):
    assert watched(tmp_path, monkeypatch, add_trade)


@pytest.mark.parametrize("result", ["none", "declined"])
def test_the_updates_look_does_not(tmp_path, monkeypatch, result):
    assert not watched(tmp_path, monkeypatch, lambda p: fix_catchup.remember(p, result))
    assert fix_catchup.checked(tmp_path / "chart.db")["result"] == result


@pytest.mark.parametrize("first", ["trade", "look"])
def test_an_import_at_the_same_moment_as_the_look_still_restarts_it(tmp_path, monkeypatch, first):
    def both(path):
        if first == "trade":
            add_trade(path)
        fix_catchup.remember(path, "none")
        if first == "look":
            add_trade(path)
    assert watched(tmp_path, monkeypatch, both)


def test_the_look_kept_as_a_setting_before_counts_until_the_next_one(tmp_path):
    path = tmp_path / "chart.db"
    store = Store(path)
    store.set_setting(fix_catchup.CHECKED, {"at": 5, "result": "none"})
    assert fix_catchup.update_since(path) == (5, True)
    fix_catchup.remember(path, "declined", now=fix_catchup.OVERLAP_MS + 9)
    assert fix_catchup.update_since(path) == (9, True)
    store.close()


def test_a_database_put_in_its_place_is_looked_at_again(tmp_path):
    path, other = tmp_path / "chart.db", tmp_path / "other.db"
    Store(path).close()
    Store(other).close()
    fix_catchup.remember(path, "none")
    other.replace(path)
    assert fix_catchup.checked(path) is None
    fix_catchup.note_path(path).write_text("{half")
    assert fix_catchup.checked(path) is None
