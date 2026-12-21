"""The pool: every posting of every job source, in ``lifeos.db`` (tables ``job_…``).

One row per posting (``job_postings``) with

- its life: ``first_seen``, ``last_seen``, ``gone_at`` (a posting is known from the moment
  its source lists it; ``posting`` is NULL until it was fetched or pushed),
- the posting itself as JSON, the facts its source reported and columns to filter on,
- duplicates (see :mod:`lifeos.modules.jobsearch.dedup`): a posting that matches an active
  one gets ``duplicate_of`` = the leading active posting of that job (the one of the
  preferred board, ``SOURCE_PRIORITY``, then the earliest; a posting of a preferred board
  takes the lead from one of another board); a posting that matches only postings that
  went offline gets ``repost_of`` = the latest of them. When a posting with duplicates goes
  offline, its leading duplicate takes over. This is the only logic across sources,
- the prefilter result (``fit``, ``fit_profile``, ``reach``, ``penalty``, ``fit_detail``
  under the inputs' ``fit_signature``) and the AI prescreen (``screen``),
- ``application``: the ticket of the application started from it.

``job_suggestions`` holds what was suggested to the owner, on which day, for which living
scenario and why (``kind``: ``regular``, ``challenger``, ``migrated``).

Beside it: ``job_assessments`` (the AI assessment per posting), ``job_trace`` (what the AI
stages and the owner decided, with the version of the inputs), ``job_runs`` (collecting
runs per source), ``job_geo`` (coordinates of place names), ``job_findings`` (proposals the
owner accepted or dismissed) and ``job_metrics`` (daily snapshots for the learning curves).

Postings that have been offline for ``RETENTION_DAYS`` are deleted. The database is not
reproducible; the owner's decisions therefore live in the vault, not here.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from lifeos.core.db import Database
from lifeos.core.vault import Vault
from lifeos.modules.jobsearch.dedup import cities, match_key, same_place
from lifeos.modules.jobsearch.model import Posting, is_assigned
from lifeos.modules.jobsearch.source import SourceItem

MAX_RUNS = 50
MAX_ATTEMPTS = 3
RETENTION_DAYS = 365
# Kinds of suggestions that count against the places of a day (not the migrated ones).
COUNTED = ("regular", "challenger")
# Boards whose posting leads when a job is on several (lower first); others come after.
SOURCE_PRIORITY = {"devjobs": 0}

Index = dict[str, dict[str, Any]]

# The pool began as the "market" tables of one board; these two steps are that history
# (released, never changed) so that old and new databases reach the same schema.
LEGACY_MIGRATIONS = [
    """
    CREATE TABLE market_postings (
        source TEXT NOT NULL,
        id TEXT NOT NULL,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        gone_at TEXT,
        lastmod TEXT,
        fetched_at TEXT,
        fetch_error TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        title TEXT,
        company TEXT,
        cities TEXT,
        region TEXT,
        country TEXT,
        date_posted TEXT,
        salary_year REAL,
        employment TEXT,
        job_level TEXT,
        home_office INTEGER,
        agency INTEGER,
        company_size TEXT,
        posting TEXT,
        facts TEXT,
        skills TEXT,
        fit INTEGER,
        fit_profile TEXT,
        reach INTEGER,
        fit_signature TEXT,
        decision TEXT,
        decided_at TEXT,
        PRIMARY KEY (source, id)
    );
    CREATE INDEX market_postings_active ON market_postings (source, gone_at);
    CREATE INDEX market_postings_decision ON market_postings (decision);
    CREATE TABLE market_runs (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        source TEXT NOT NULL,
        kind TEXT NOT NULL,
        at TEXT NOT NULL,
        data TEXT NOT NULL
    );
    CREATE INDEX market_runs_source ON market_runs (source, kind, at);
    CREATE TABLE market_geo (
        query TEXT PRIMARY KEY,
        lat REAL,
        lon REAL,
        label TEXT,
        at TEXT NOT NULL
    )
    """,
    """
    DELETE FROM market_geo;
    UPDATE market_postings SET posting = NULL, fetched_at = NULL, fit = NULL,
        fit_signature = NULL, skills = NULL WHERE decision IS NULL
    """,
]

MIGRATIONS = [
    # one pool for all sources
    """
    ALTER TABLE market_postings RENAME TO job_postings;
    ALTER TABLE market_runs RENAME TO job_runs;
    ALTER TABLE market_geo RENAME TO job_geo;
    ALTER TABLE job_postings ADD COLUMN match TEXT;
    ALTER TABLE job_postings ADD COLUMN match_cities TEXT;
    ALTER TABLE job_postings ADD COLUMN duplicate_of TEXT;
    ALTER TABLE job_postings ADD COLUMN repost_of TEXT;
    ALTER TABLE job_postings ADD COLUMN application TEXT;
    ALTER TABLE job_postings ADD COLUMN penalty REAL;
    ALTER TABLE job_postings ADD COLUMN places TEXT;
    ALTER TABLE job_postings ADD COLUMN fit_detail TEXT;
    ALTER TABLE job_postings ADD COLUMN screen INTEGER;
    ALTER TABLE job_postings ADD COLUMN screen_note TEXT;
    ALTER TABLE job_postings ADD COLUMN screen_at TEXT;
    ALTER TABLE job_postings ADD COLUMN screen_version TEXT;
    CREATE INDEX job_postings_match ON job_postings (match);
    CREATE INDEX job_postings_duplicate ON job_postings (duplicate_of);
    CREATE TABLE job_assessments (
        source TEXT NOT NULL,
        id TEXT NOT NULL,
        at TEXT NOT NULL,
        kind TEXT,
        recommendation TEXT,
        fit INTEGER,
        best_profile TEXT,
        signature TEXT,
        error TEXT,
        record TEXT NOT NULL,
        PRIMARY KEY (source, id)
    );
    CREATE TABLE job_trace (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        source TEXT NOT NULL,
        id TEXT NOT NULL,
        stage TEXT NOT NULL,
        outcome TEXT NOT NULL,
        score REAL,
        detail TEXT,
        version TEXT,
        at TEXT NOT NULL
    );
    CREATE INDEX job_trace_posting ON job_trace (source, id);
    CREATE INDEX job_trace_stage ON job_trace (stage, at);
    CREATE TABLE job_findings (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        status TEXT NOT NULL,
        data TEXT NOT NULL,
        at TEXT NOT NULL
    );
    CREATE TABLE job_metrics (
        day TEXT NOT NULL,
        name TEXT NOT NULL,
        scope TEXT NOT NULL,
        value REAL,
        PRIMARY KEY (day, name, scope)
    )
    """,
    # the suggestions to the owner: which posting came on which day for which scenario
    """
    CREATE TABLE job_suggestions (
        source TEXT NOT NULL,
        id TEXT NOT NULL,
        day TEXT NOT NULL,
        scenario TEXT NOT NULL,
        kind TEXT NOT NULL,
        note TEXT,
        at TEXT NOT NULL,
        PRIMARY KEY (source, id)
    );
    CREATE INDEX job_suggestions_day ON job_suggestions (day)
    """,
]


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def is_active(entry: dict[str, Any]) -> bool:
    return not entry.get("goneAt")


def is_primary(entry: dict[str, Any]) -> bool:
    return is_active(entry) and not entry.get("duplicateOf")


def split_key(key: str) -> tuple[str, str]:
    source, _, posting_id = key.partition(":")
    return source, posting_id


def priority(key: str) -> int:
    """Which posting of a job leads when several boards carry it: a curated board first."""
    return SOURCE_PRIORITY.get(key.partition(":")[0], len(SOURCE_PRIORITY))


def summary(posting: Posting) -> dict[str, Any]:
    """What identifies a posting for the search and for finding duplicates."""
    return {
        "title": posting.title,
        "company": posting.company,
        "skills": posting.skills,
        "match": match_key(posting),
        "cities": cities(posting),
    }


def _entry(row: Any) -> dict[str, Any]:
    """A row in the shape the rest of LifeOS reads (optional keys only when set)."""
    entry: dict[str, Any] = {
        "firstSeen": row["first_seen"],
        "lastSeen": row["last_seen"],
        "title": row["title"] or "",
        "company": row["company"] or "",
        "skills": json.loads(row["skills"] or "[]"),
        "match": row["match"] or "",
        "cities": json.loads(row["match_cities"] or "[]"),
    }
    for column, name in (("gone_at", "goneAt"), ("duplicate_of", "duplicateOf"),
                         ("repost_of", "repostOf"), ("application", "application")):  # fmt: skip
        if row[column]:
            entry[name] = row[column]
    return entry


ENTRY_COLUMNS = (
    "source, id, first_seen, last_seen, gone_at, title, company, skills, match, "
    "match_cities, duplicate_of, repost_of, application"
)


class JobStore:
    def __init__(self, vault: Vault, db: Database | None = None) -> None:
        self.vault = vault
        self.db = db or Database.for_vault(vault)
        self.db.migrate("market", LEGACY_MIGRATIONS)
        self.db.migrate("jobs", MIGRATIONS)

    def _conn(self):
        return self.db.connect()

    # -- collecting ---------------------------------------------------------------------------

    def apply_listing(
        self, source: str, listing: dict[str, str | None], at: str | None = None
    ) -> dict[str, int]:
        """Record what the board lists now: new ids, ids seen again, ids that went."""
        if is_assigned(source):
            raise ValueError(f"postings of {source!r} are assigned: they never enter the pool")
        at = at or now_iso()
        with self.db.transaction() as tx:
            rows = tx.execute(
                "SELECT id, gone_at, lastmod FROM job_postings WHERE source = ?", (source,)
            ).fetchall()
            known = {r["id"]: r for r in rows}
            new = back = changed = 0
            for pid, lastmod in listing.items():
                row = known.get(pid)
                if row is None:
                    tx.execute(
                        "INSERT INTO job_postings (source, id, first_seen, last_seen, lastmod) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (source, pid, at, at, lastmod),
                    )
                    new += 1
                    continue
                back += row["gone_at"] is not None
                changed += bool(lastmod and row["lastmod"] and lastmod != row["lastmod"])
                tx.execute(
                    "UPDATE job_postings SET last_seen = ?, gone_at = NULL, "
                    "lastmod = COALESCE(?, lastmod) WHERE source = ? AND id = ?",
                    (at, lastmod, source, pid),
                )
            gone = [pid for pid, r in known.items() if r["gone_at"] is None and pid not in listing]
            for pid in gone:
                self._gone(tx, source, pid, at)
        return {
            "listed": len(listing),
            "new": new,
            "back": back,
            "gone": len(gone),
            "changed": changed,
        }

    def diff(self, source: str, ids: list[str]) -> dict[str, Any]:
        """For importers that push: compare the board's current ids with the pool. Known
        ids are marked as seen (or as back), missing ones as gone; returns the ids whose
        posting the pool does not have yet."""
        result = self.apply_listing(source, dict.fromkeys(ids))
        have = {
            r["id"]
            for r in self._conn().execute(
                "SELECT id FROM job_postings WHERE source = ? AND posting IS NOT NULL", (source,)
            )
        }
        unknown = [i for i in dict.fromkeys(ids) if i not in have]
        return {
            "unknown": unknown,
            "known": len(set(ids)) - len(unknown),
            "gone": result["gone"],
            "back": result["back"],
        }

    def pending(self, source: str, limit: int) -> list[str]:
        """Online postings not fetched yet, the newest first."""
        rows = self._conn().execute(
            "SELECT id FROM job_postings WHERE source = ? AND gone_at IS NULL "
            "AND posting IS NULL AND attempts < ? "
            "ORDER BY first_seen DESC, length(id) DESC, id DESC LIMIT ?",
            (source, MAX_ATTEMPTS, limit),
        )
        return [r["id"] for r in rows]

    def add(self, items: Iterable[Posting | SourceItem], at: str | None = None) -> dict[str, int]:
        """Store fetched or pushed postings; a posting stored for the first time is linked
        to the postings of the same job."""
        at = at or now_iso()
        stored = added = duplicates = reposts = 0
        with self.db.transaction() as tx:
            for raw in items:
                item = raw if isinstance(raw, SourceItem) else SourceItem(raw)
                p = item.posting
                if is_assigned(p.source):
                    raise ValueError(
                        f"postings of {p.source!r} are assigned: they never enter the pool"
                    )
                stored += 1
                row = tx.execute(
                    "SELECT posting IS NOT NULL AS has FROM job_postings "
                    "WHERE source = ? AND id = ?",
                    (p.source, p.id),
                ).fetchone()
                if row is None:
                    tx.execute(
                        "INSERT INTO job_postings (source, id, first_seen, last_seen) "
                        "VALUES (?, ?, ?, ?)",
                        (p.source, p.id, at, at),
                    )
                self._save(tx, item, at)
                if row is not None and row["has"]:  # sent again
                    tx.execute(
                        "UPDATE job_postings SET last_seen = ?, gone_at = NULL "
                        "WHERE source = ? AND id = ?",
                        (at, p.source, p.id),
                    )
                    continue
                linked = self._link(tx, p)
                duplicates += linked == "duplicate"
                reposts += linked == "repost"
                added += 1
        return {"stored": stored, "added": added, "duplicates": duplicates, "reposts": reposts}

    def _save(self, tx: Any, item: SourceItem, at: str) -> None:
        p, f = item.posting, item.facts
        names = list(dict.fromkeys(loc.city for loc in p.locations if loc.city))
        first = p.locations[0] if p.locations else None
        tx.execute(
            "UPDATE job_postings SET fetched_at = ?, fetch_error = NULL, title = ?, "
            "company = ?, cities = ?, region = ?, country = ?, date_posted = ?, "
            "salary_year = ?, employment = ?, job_level = ?, home_office = ?, agency = ?, "
            "company_size = ?, posting = ?, facts = ?, skills = ?, match = ?, match_cities = ?, "
            "fit_signature = NULL WHERE source = ? AND id = ?",
            (
                at,
                p.title,
                p.company,
                json.dumps(names, ensure_ascii=False),
                first.region if first else None,
                first.country if first else None,
                p.date_posted,
                p.salary.yearly() if p.salary else None,
                json.dumps(p.employment_type),
                f.get("job_level"),
                _bool(f.get("home_office")),
                _bool(f.get("agency")),
                f.get("company_size"),
                p.model_dump_json(),
                json.dumps(f, ensure_ascii=False),
                json.dumps(p.skills, ensure_ascii=False),
                match_key(p),
                json.dumps(cities(p), ensure_ascii=False),
                p.source,
                p.id,
            ),
        )

    def _link(self, tx: Any, posting: Posting) -> str | None:
        """Mark the new posting as duplicate of the leading active posting of the same job
        – the one of the preferred board, then the earliest –, or as repost of the latest
        offline one. If it comes from a preferred board, it takes the lead."""
        key = posting.key
        mine = cities(posting)
        rows = tx.execute(
            f"SELECT {ENTRY_COLUMNS} FROM job_postings WHERE match = ? AND posting IS NOT NULL "
            "AND NOT (source = ? AND id = ?)",
            (match_key(posting), posting.source, posting.id),
        ).fetchall()
        same = {f"{r['source']}:{r['id']}": _entry(r) for r in rows}
        same = {k: e for k, e in same.items() if same_place(mine, e["cities"])}
        primaries = sorted((k for k, e in same.items() if is_primary(e)),
                           key=lambda k: (priority(k), same[k]["firstSeen"]))  # fmt: skip
        offline = sorted((k for k, e in same.items() if not is_active(e)),
                         key=lambda k: same[k]["goneAt"])  # fmt: skip
        if primaries:
            head = primaries[0]
            if priority(key) < priority(head):  # the new posting takes the lead
                tx.execute(
                    "UPDATE job_postings SET duplicate_of = ? "
                    "WHERE duplicate_of = ? OR (source = ? AND id = ?)",
                    (key, head, *split_key(head)),
                )
                return None
            self._set(tx, key, duplicate_of=head)
            return "duplicate"
        if offline:
            self._set(tx, key, repost_of=offline[-1])
            return "repost"
        return None

    def _set(self, tx: Any, key: str, **columns: Any) -> None:
        names = ", ".join(f"{c} = ?" for c in columns)  # column names are ours
        tx.execute(
            f"UPDATE job_postings SET {names} WHERE source = ? AND id = ?",  # noqa: S608
            (*columns.values(), *split_key(key)),
        )

    def _gone(self, tx: Any, source: str, posting_id: str, at: str) -> None:
        """Mark a posting as offline; its leading active duplicate becomes the primary."""
        key = f"{source}:{posting_id}"
        tx.execute(
            "UPDATE job_postings SET gone_at = ? WHERE source = ? AND id = ?",
            (at, source, posting_id),
        )
        rows = tx.execute(
            "SELECT source, id, first_seen FROM job_postings "
            "WHERE duplicate_of = ? AND gone_at IS NULL",
            (key,),
        ).fetchall()
        dupes = sorted(
            ((f"{r['source']}:{r['id']}", r["first_seen"]) for r in rows),
            key=lambda kv: (priority(kv[0]), kv[1]),
        )
        if not dupes:
            return
        head = dupes[0][0]
        self._set(tx, head, duplicate_of=None)
        for other, _ in dupes[1:]:
            self._set(tx, other, duplicate_of=head)

    def fetch_failed(self, source: str, posting_id: str, error: str) -> None:
        self._conn().execute(
            "UPDATE job_postings SET attempts = attempts + 1, fetch_error = ? "
            "WHERE source = ? AND id = ?",
            (error[:500], source, posting_id),
        )

    def mark_gone(self, source: str, posting_id: str, at: str | None = None) -> None:
        with self.db.transaction() as tx:
            self._gone(tx, source, posting_id, at or now_iso())

    def prune(self, days: int = RETENTION_DAYS) -> int:
        """Delete postings that have been offline for more than ``days`` days."""
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat(timespec="seconds")
        with self.db.transaction() as tx:
            old = [
                f"{r['source']}:{r['id']}"
                for r in tx.execute(
                    "SELECT source, id FROM job_postings WHERE gone_at IS NOT NULL AND gone_at < ?",
                    (cutoff,),
                )
            ]
            for key in old:
                tx.execute("DELETE FROM job_postings WHERE source = ? AND id = ?", split_key(key))
                tx.execute("UPDATE job_postings SET repost_of = NULL WHERE repost_of = ?", (key,))
        return len(old)

    # -- runs ---------------------------------------------------------------------------------

    def add_run(self, source: str, kind: str, data: dict[str, Any], at: str | None = None) -> None:
        self._conn().execute(
            "INSERT INTO job_runs (source, kind, at, data) VALUES (?, ?, ?, ?)",
            (source, kind, at or now_iso(), json.dumps(data, ensure_ascii=False)),
        )

    def last_run(self, source: str, kind: str) -> dict[str, Any] | None:
        row = (
            self._conn()
            .execute(
                "SELECT at, data FROM job_runs WHERE source = ? AND kind = ? "
                "ORDER BY seq DESC LIMIT 1",
                (source, kind),
            )
            .fetchone()
        )
        return {"at": row["at"], **json.loads(row["data"])} if row else None

    def source_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT source, kind, at, data FROM job_runs ORDER BY seq DESC LIMIT ?", (limit,)
        )
        return [
            {**json.loads(r["data"]), "source": r["source"], "kind": r["kind"], "at": r["at"]}
            for r in rows
        ]

    def finish(self, run: dict[str, Any]) -> dict[str, Any]:
        """Close a pushed import: prune and record the run."""
        record = {"at": now_iso(), **run, "pruned": self.prune()}
        self.add_run(str(run.get("source", "")), "import", record, record["at"])
        return record

    def runs(self) -> list[dict[str, Any]]:
        """The latest pushed imports, the newest first."""
        rows = self._conn().execute(
            "SELECT data FROM job_runs WHERE kind = 'import' ORDER BY seq DESC LIMIT ?",
            (MAX_RUNS,),
        )
        return [json.loads(r["data"]) for r in rows]

    # -- reading ------------------------------------------------------------------------------

    def entry(self, key: str) -> dict[str, Any] | None:
        row = (
            self._conn()
            .execute(
                f"SELECT {ENTRY_COLUMNS} FROM job_postings "
                "WHERE source = ? AND id = ? AND posting IS NOT NULL",
                split_key(key),
            )
            .fetchone()
        )
        return _entry(row) if row else None

    def index(self, where: str = "", args: Iterable[Any] = ()) -> Index:
        """Every stored posting (``where``: an extra SQL condition of ours). Bulk views
        should query what they need instead of reading everything."""
        clause = f" AND ({where})" if where else ""
        rows = self._conn().execute(
            f"SELECT {ENTRY_COLUMNS} FROM job_postings "  # noqa: S608
            f"WHERE posting IS NOT NULL{clause} ORDER BY first_seen, source, id",
            tuple(args),
        )
        return {f"{r['source']}:{r['id']}": _entry(r) for r in rows}

    def duplicates(self, key: str) -> list[str]:
        """The other postings of the same job (the leader or its duplicates)."""
        entry = self.entry(key)
        if entry is None:
            return []
        head = entry.get("duplicateOf") or key
        rows = self._conn().execute(
            "SELECT source, id FROM job_postings WHERE posting IS NOT NULL AND "
            "(duplicate_of = ? OR (source = ? AND id = ?))",
            (head, *split_key(head)),
        )
        return [k for r in rows if (k := f"{r['source']}:{r['id']}") != key]

    def posting(self, key: str) -> Posting | None:
        row = (
            self._conn()
            .execute("SELECT posting FROM job_postings WHERE source = ? AND id = ?", split_key(key))
            .fetchone()
        )
        return Posting.model_validate_json(row["posting"]) if row and row["posting"] else None

    def row(self, key: str) -> dict[str, Any] | None:
        row = (
            self._conn()
            .execute("SELECT * FROM job_postings WHERE source = ? AND id = ?", split_key(key))
            .fetchone()
        )
        return dict(row) if row else None

    def rows(self, columns: str, where: str = "1", args: Iterable[Any] = ()) -> list[Any]:
        """``columns`` of the stored postings matching ``where`` (both SQL of ours)."""
        return (
            self._conn()
            .execute(
                f"SELECT {columns} FROM job_postings WHERE posting IS NOT NULL AND ({where})",  # noqa: S608
                tuple(args),
            )
            .fetchall()
        )

    def mark(self, key: str, **fields: Any) -> None:
        """Attach extra fields to a posting (``application``)."""
        if "application" in fields:
            with self.db.transaction() as tx:
                self._set(tx, key, application=fields["application"])

    def counts(self) -> dict[str, int]:
        row = (
            self._conn()
            .execute(
                "SELECT "
                "SUM(gone_at IS NULL AND duplicate_of IS NULL) AS active, "
                "SUM(gone_at IS NULL AND duplicate_of IS NOT NULL) AS duplicates, "
                "SUM(gone_at IS NULL AND repost_of IS NOT NULL) AS reposts, "
                "SUM(gone_at IS NOT NULL) AS gone "
                "FROM job_postings WHERE posting IS NOT NULL"
            )
            .fetchone()
        )
        return {k: int(row[k] or 0) for k in ("active", "duplicates", "reposts", "gone")}

    def source_counts(self) -> dict[str, dict[str, int]]:
        rows = (
            self._conn()
            .execute(
                "SELECT source, "
                "SUM(gone_at IS NULL) AS listed, "
                "SUM(gone_at IS NULL AND posting IS NOT NULL) AS fetched, "
                "SUM(gone_at IS NULL AND posting IS NULL AND attempts < ?) AS pending, "
                "SUM(gone_at IS NULL AND posting IS NULL AND attempts >= ?) AS failed, "
                "SUM(gone_at IS NULL AND posting IS NOT NULL AND fit_signature IS NULL) "
                "AS unscored, "
                "SUM(gone_at IS NOT NULL) AS gone, "
                "COUNT(*) AS total "
                "FROM job_postings GROUP BY source",
                (MAX_ATTEMPTS, MAX_ATTEMPTS),
            )
            .fetchall()
        )
        names = ("listed", "fetched", "pending", "failed", "unscored", "gone", "total")
        return {r["source"]: {k: int(r[k] or 0) for k in names} for r in rows}

    def sources(self) -> list[str]:
        return [
            r["source"]
            for r in self._conn().execute(
                "SELECT DISTINCT source FROM job_postings ORDER BY source"
            )
        ]

    def facts(self, key: str) -> dict[str, Any]:
        row = (
            self._conn()
            .execute("SELECT facts FROM job_postings WHERE source = ? AND id = ?", split_key(key))
            .fetchone()
        )
        return json.loads(row["facts"] or "{}") if row else {}

    # -- coordinates of place names -----------------------------------------------------------

    def geo(self, query: str) -> tuple[float | None, float | None] | None:
        """Cached coordinates of ``query``; ``(None, None)`` = looked up, not found."""
        row = (
            self._conn()
            .execute("SELECT lat, lon FROM job_geo WHERE query = ?", (query,))
            .fetchone()
        )
        return (row["lat"], row["lon"]) if row else None

    def save_geo(self, query: str, lat: float | None, lon: float | None, label: str) -> None:
        self._conn().execute(
            "INSERT OR REPLACE INTO job_geo (query, lat, lon, label, at) VALUES (?, ?, ?, ?, ?)",
            (query, lat, lon, label, now_iso()),
        )

    # -- the prefilter ------------------------------------------------------------------------

    def to_score(
        self, source: str, signature: str, limit: int, after: str = ""
    ) -> list[tuple[Posting, dict[str, Any]]]:
        """Stored online postings of ``source`` not scored under ``signature``, in id order
        after ``after`` – one pass visits every posting once. With their facts."""
        rows = (
            self._conn()
            .execute(
                "SELECT posting, facts FROM job_postings WHERE source = ? AND gone_at IS NULL "
                "AND posting IS NOT NULL AND (fit_signature IS NULL OR fit_signature != ?) "
                "AND id > ? ORDER BY id LIMIT ?",
                (source, signature, after, limit),
            )
            .fetchall()
        )
        return [
            (Posting.model_validate_json(r["posting"]), json.loads(r["facts"] or "{}"))
            for r in rows
        ]

    def save_fits(self, rows: Iterable[tuple[Posting, dict[str, Any]]], signature: str) -> None:
        """``rows``: (posting as prepared, its fit as a dict – see ``prefilter.Fit``)."""
        with self.db.transaction() as tx:
            for posting, fit in rows:
                places = [fit["scenario"]] if fit.get("scenario") else []
                tx.execute(
                    "UPDATE job_postings SET posting = ?, skills = ?, fit = ?, fit_profile = ?, "
                    "reach = ?, penalty = ?, places = ?, fit_detail = ?, fit_signature = ? "
                    "WHERE source = ? AND id = ?",
                    (
                        posting.model_dump_json(),
                        json.dumps(posting.skills, ensure_ascii=False),
                        fit.get("fit", 0),
                        fit.get("profile"),
                        int(bool(fit.get("reach"))),
                        fit.get("penalty", 1.0),
                        json.dumps(places, ensure_ascii=False),
                        json.dumps(fit, ensure_ascii=False),
                        signature,
                        posting.source,
                        posting.id,
                    ),
                )

    def fits(self, keys: Iterable[str]) -> dict[str, tuple[dict[str, Any], str | None]]:
        """The stored fit of ``keys``: key → (fit, signature)."""
        out: dict[str, tuple[dict[str, Any], str | None]] = {}
        conn = self._conn()
        for key in keys:
            row = conn.execute(
                "SELECT fit_detail, fit_signature FROM job_postings WHERE source = ? AND id = ?",
                split_key(key),
            ).fetchone()
            if row and row["fit_detail"]:
                out[key] = (json.loads(row["fit_detail"]), row["fit_signature"])
        return out

    # -- the AI prescreen ---------------------------------------------------------------------

    def save_screen(self, key: str, score: int, note: str, version: str) -> None:
        self._conn().execute(
            "UPDATE job_postings SET screen = ?, screen_note = ?, screen_at = ?, "
            "screen_version = ? WHERE source = ? AND id = ?",
            (score, note[:300], now_iso(), version, *split_key(key)),
        )

    # -- the suggestions ----------------------------------------------------------------------

    def add_suggestion(self, key: str, day: str, scenario: str, kind: str,
                       note: str = "") -> None:  # fmt: skip
        self._conn().execute(
            "INSERT OR IGNORE INTO job_suggestions (source, id, day, scenario, kind, note, at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (*split_key(key), day, scenario, kind, note[:300], now_iso()),
        )

    def has_suggestions(self) -> bool:
        return self._conn().execute("SELECT 1 FROM job_suggestions LIMIT 1").fetchone() is not None

    def suggestion(self, key: str) -> dict[str, Any] | None:
        row = (
            self._conn()
            .execute("SELECT * FROM job_suggestions WHERE source = ? AND id = ?", split_key(key))
            .fetchone()
        )
        return dict(row) if row else None

    def suggested_on(self, day: str, kinds: tuple[str, ...] = COUNTED) -> dict[str, int]:
        """How many postings were suggested on ``day``, per scenario."""
        marks = ", ".join("?" for _ in kinds)
        rows = (
            self._conn()
            .execute(
                "SELECT scenario, COUNT(*) AS n FROM job_suggestions "  # noqa: S608
                f"WHERE day = ? AND kind IN ({marks}) GROUP BY scenario",
                (day, *kinds),
            )
            .fetchall()
        )
        return {r["scenario"]: r["n"] for r in rows}

    def last_suggested(self, kind: str) -> dict[str, str]:
        """The newest day a suggestion of ``kind`` was made, per scenario."""
        rows = self._conn().execute(
            "SELECT scenario, MAX(day) AS day FROM job_suggestions WHERE kind = ? "
            "GROUP BY scenario",
            (kind,),
        )
        return {r["scenario"]: r["day"] for r in rows}

    def first_suggested(self) -> dict[str, str]:
        """The first day anything was suggested, per scenario."""
        rows = self._conn().execute(
            "SELECT scenario, MIN(day) AS day FROM job_suggestions GROUP BY scenario"
        )
        return {r["scenario"]: r["day"] for r in rows}

    def suggestions(self, since: str = "") -> list[dict[str, Any]]:
        """Every suggestion since ``since`` (a day), newest first, with its posting's state."""
        rows = (
            self._conn()
            .execute(
                "SELECT s.source, s.id, s.day, s.scenario, s.kind, s.note, s.at, p.gone_at, "
                "p.application, p.duplicate_of FROM job_suggestions s LEFT JOIN job_postings p "
                "ON p.source = s.source AND p.id = s.id WHERE s.day >= ? "
                "ORDER BY s.day DESC, s.at DESC",
                (since,),
            )
            .fetchall()
        )
        return [dict(r) for r in rows]

    def open_suggestions(self) -> int:
        """Suggestions that still wait for the owner: online, no application, no duplicate."""
        row = (
            self._conn()
            .execute(
                "SELECT COUNT(*) AS n FROM job_suggestions s JOIN job_postings p "
                "ON p.source = s.source AND p.id = s.id WHERE p.gone_at IS NULL "
                "AND p.application IS NULL AND p.duplicate_of IS NULL"
            )
            .fetchone()
        )
        return int(row["n"]) if row else 0

    def new_since(self, since: str) -> dict[str, int]:
        """Postings first listed since ``since`` (an ISO time), per source; every source that
        ever delivered is named, with 0 when it brought nothing."""
        out = dict.fromkeys(self.sources(), 0)
        rows = self._conn().execute(
            "SELECT source, COUNT(*) AS n FROM job_postings WHERE first_seen >= ? GROUP BY source",
            (since,),
        )
        out |= {r["source"]: int(r["n"]) for r in rows}
        return out

    def prefilter_stats(self, before: str) -> dict[str, int]:
        """Online postings: scored, waiting for driving minutes (``pending``), and fetched
        before ``before`` but not scored yet (``backlog``)."""
        row = (
            self._conn()
            .execute(
                "SELECT SUM(CASE WHEN fit_detail IS NOT NULL THEN 1 ELSE 0 END) AS scored, "
                "SUM(CASE WHEN json_extract(fit_detail, '$.pending') THEN 1 ELSE 0 END) "
                "AS pending, SUM(CASE WHEN fit_signature IS NULL AND first_seen < ? "
                "THEN 1 ELSE 0 END) AS backlog FROM job_postings "
                "WHERE gone_at IS NULL AND posting IS NOT NULL",
                (before,),
            )
            .fetchone()
        )
        return {k: int(row[k] or 0) for k in ("scored", "pending", "backlog")} if row else {}

    def suggestable(self) -> list[Any]:
        """Assessed postings the AI did not rule out, still online, without an application and
        never suggested: the pool the suggestions are filled from."""
        return (
            self._conn()
            .execute(
                "SELECT p.source, p.id, p.places, a.fit, a.recommendation FROM job_assessments a "
                "JOIN job_postings p ON p.source = a.source AND p.id = a.id "
                "LEFT JOIN job_suggestions s ON s.source = p.source AND s.id = p.id "
                "WHERE a.recommendation IN ('apply', 'maybe') AND p.gone_at IS NULL "
                "AND p.duplicate_of IS NULL AND p.application IS NULL AND p.reach = 1 "
                "AND s.id IS NULL"
            )
            .fetchall()
        )

    def appliable(self) -> list[Any]:
        """Postings with a verdict of "apply" that are still online and without an
        application: the pool of the daily picks."""
        return (
            self._conn()
            .execute(
                "SELECT p.source, p.id, p.places, p.title, p.company, p.first_seen, a.fit "
                "FROM job_assessments a "
                "JOIN job_postings p ON p.source = a.source AND p.id = a.id "
                "WHERE a.recommendation = 'apply' AND p.gone_at IS NULL "
                "AND p.duplicate_of IS NULL AND p.application IS NULL AND p.reach = 1 "
                "AND p.posting IS NOT NULL"
            )
            .fetchall()
        )

    # -- the trace ----------------------------------------------------------------------------

    def trace(self, key: str, stage: str, outcome: str, score: float | None = None,
              detail: str = "", version: str = "", at: str | None = None) -> None:  # fmt: skip
        """Record what a stage (prescreen, assess, review) decided about a posting, with the
        version of the inputs it decided under."""
        self._conn().execute(
            "INSERT INTO job_trace (source, id, stage, outcome, score, detail, version, at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (*split_key(key), stage, outcome, score, detail[:500], version, at or now_iso()),
        )

    def traces(self, key: str) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT stage, outcome, score, detail, version, at FROM job_trace "
            "WHERE source = ? AND id = ? ORDER BY seq",
            split_key(key),
        )
        return [dict(r) for r in rows]

    # -- findings and metrics -----------------------------------------------------------------

    def findings(self, kind: str | None = None) -> dict[str, dict[str, Any]]:
        """Proposals the owner accepted or dismissed (and open ones that are stored):
        id → {kind, status, at, …data}."""
        rows = self._conn().execute(
            "SELECT id, kind, status, data, at FROM job_findings"
            + (" WHERE kind = ?" if kind else ""),
            (kind,) if kind else (),
        )
        return {
            r["id"]: {**json.loads(r["data"]), "kind": r["kind"], "status": r["status"],
                      "at": r["at"]}
            for r in rows
        }  # fmt: skip

    def save_finding(self, finding_id: str, kind: str, status: str,
                     data: dict[str, Any] | None = None) -> None:  # fmt: skip
        conn = self._conn()
        if data is None:
            row = conn.execute(
                "SELECT data FROM job_findings WHERE id = ?", (finding_id,)
            ).fetchone()
            data = json.loads(row["data"]) if row else {}
        conn.execute(
            "INSERT OR REPLACE INTO job_findings (id, kind, status, data, at) "
            "VALUES (?, ?, ?, ?, ?)",
            (finding_id, kind, status, json.dumps(data, ensure_ascii=False), now_iso()),
        )

    def save_metric(self, day: str, name: str, scope: str, value: float | None) -> None:
        self._conn().execute(
            "INSERT OR REPLACE INTO job_metrics (day, name, scope, value) VALUES (?, ?, ?, ?)",
            (day, name, scope, value),
        )

    def metrics(self, name: str) -> list[dict[str, Any]]:
        rows = self._conn().execute(
            "SELECT day, scope, value FROM job_metrics WHERE name = ? ORDER BY day", (name,)
        )
        return [dict(r) for r in rows]


def _bool(value: Any) -> int | None:
    return None if value is None else int(bool(value))
