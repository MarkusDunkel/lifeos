from __future__ import annotations

import threading
from pathlib import Path

import pytest

from lifeos.core.db import DB_FILE, Database
from lifeos.core.vault import Vault

STEPS = [
    "CREATE TABLE t_items (id INTEGER PRIMARY KEY, name TEXT)",
    "ALTER TABLE t_items ADD COLUMN size INTEGER; CREATE INDEX t_items_name ON t_items (name)",
]


def test_lives_in_the_vault_state(tmp_path: Path) -> None:
    vault = Vault.open(tmp_path)
    db = Database.for_vault(vault)
    db.connect()
    assert (tmp_path / DB_FILE).is_file()


def test_migrate_runs_each_step_once(tmp_path: Path) -> None:
    db = Database(tmp_path / "x.db")
    assert db.migrate("t", STEPS[:1]) == 1
    assert db.migrate("t", STEPS[:1]) == 1  # nothing new
    assert db.migrate("t", STEPS) == 2  # only the new step
    db.connect().execute("INSERT INTO t_items (name, size) VALUES ('a', 1)")
    assert db.migrate("other", []) == 0
    versions = dict(db.connect().execute("SELECT module, version FROM schema_versions"))
    assert versions == {"t": 2}


def test_a_step_another_process_ran_meanwhile_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # web and worker start together: both read version 1, one runs step 2 first
    slow, fast = Database(tmp_path / "x.db"), Database(tmp_path / "x.db")
    slow.migrate("t", STEPS[:1])
    begin = slow.transaction
    raced: list[int] = []

    def transaction():  # noqa: ANN202
        if not raced:
            raced.append(fast.migrate("t", STEPS))
        return begin()

    monkeypatch.setattr(slow, "transaction", transaction)
    assert slow.migrate("t", STEPS) == 2
    assert raced == [2]
    slow.connect().execute("INSERT INTO t_items (name, size) VALUES ('a', 1)")


def test_a_failed_step_leaves_no_trace(tmp_path: Path) -> None:
    db = Database(tmp_path / "x.db")
    with pytest.raises(Exception, match="syntax"):
        db.migrate("t", ["CREATE TABLE t_ok (a); CREATE TABLE broken syntax here"])
    tables = [r[0] for r in db.connect().execute("SELECT name FROM sqlite_master")]
    assert "t_ok" not in tables
    assert db.migrate("t", ["CREATE TABLE t_ok (a)"]) == 1


def test_transaction_rolls_back(tmp_path: Path) -> None:
    db = Database(tmp_path / "x.db")
    db.migrate("t", STEPS)
    with pytest.raises(RuntimeError), db.transaction() as tx:
        tx.execute("INSERT INTO t_items (name) VALUES ('a')")
        raise RuntimeError
    assert db.connect().execute("SELECT COUNT(*) FROM t_items").fetchone()[0] == 0


def test_threads_write_through_own_connections(tmp_path: Path) -> None:
    db = Database(tmp_path / "x.db")
    db.migrate("t", STEPS)

    def work(n: int) -> None:
        for i in range(20):
            with db.transaction() as tx:
                tx.execute("INSERT INTO t_items (name) VALUES (?)", (f"{n}-{i}",))
        db.close()

    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert db.connect().execute("SELECT COUNT(*) FROM t_items").fetchone()[0] == 80
