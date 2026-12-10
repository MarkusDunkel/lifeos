"""The one SQLite database of LifeOS: ``.lifeos/lifeos.db`` in the vault (gitignored).

Files stay the source of truth for content (notes, profiles, applications). The database
holds bulk machine data that is too large for files and is queried in many ways, such as
the pool of job postings (:mod:`lifeos.modules.jobsearch.store`). Unlike a cache it is **not
reproducible**: postings that went offline cannot be fetched again.

Rules:

- one file for all modules; every module owns tables with its own prefix (``job_…``),
- a module brings its schema as numbered steps (:meth:`Database.migrate`); the version
  reached per module is kept in ``schema_versions``, steps never change once released,
- WAL mode, so the web process and the worker read and write at the same time; one
  connection per thread.
"""

from __future__ import annotations

import contextlib
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from pathlib import Path

from lifeos.core.vault import STATE, Vault

DB_FILE = f"{STATE}/lifeos.db"
BUSY_MS = 30_000


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._local = threading.local()
        self._migrate_lock = threading.Lock()

    @classmethod
    def for_vault(cls, vault: Vault) -> Database:
        return cls(vault.resolve(DB_FILE))

    def connect(self) -> sqlite3.Connection:
        """This thread's connection (opened on first use)."""
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, timeout=BUSY_MS / 1000, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute(f"PRAGMA busy_timeout={BUSY_MS}")
            conn.execute("PRAGMA foreign_keys=ON")
            self._local.conn = conn
        return conn

    def close(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            conn.close()
            self._local.conn = None

    @contextlib.contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """``BEGIN IMMEDIATE`` … ``COMMIT`` (rolled back on an exception)."""
        conn = self.connect()
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")

    def migrate(self, module: str, steps: Sequence[str]) -> int:
        """Bring ``module``'s tables up to date: run the steps after the version reached so
        far (each step is a SQL script, run in one transaction). Returns the version."""
        with self._migrate_lock:
            conn = self.connect()
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_versions "
                "(module TEXT PRIMARY KEY, version INTEGER NOT NULL)"
            )
            row = conn.execute(
                "SELECT version FROM schema_versions WHERE module = ?", (module,)
            ).fetchone()
            version = row["version"] if row else 0
            for number, script in enumerate(steps[version:], start=version + 1):
                with self.transaction() as tx:
                    # another process (web and worker start together) may have run this
                    # step between the read above and this write lock
                    done = tx.execute(
                        "SELECT version FROM schema_versions WHERE module = ?", (module,)
                    ).fetchone()
                    if done is not None and done["version"] >= number:
                        version = max(version, done["version"])
                        continue
                    for statement in _statements(script):
                        tx.execute(statement)
                    tx.execute(
                        "INSERT INTO schema_versions (module, version) VALUES (?, ?) "
                        "ON CONFLICT(module) DO UPDATE SET version = excluded.version",
                        (module, number),
                    )
                version = number
            return version


def _statements(script: str) -> list[str]:
    """Split a migration script at ``;`` (the scripts contain no literal semicolons)."""
    return [s.strip() for s in script.split(";") if s.strip()]
