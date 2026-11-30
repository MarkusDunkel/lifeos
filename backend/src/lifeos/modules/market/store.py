"""The market pool: every posting of the market sources, in ``lifeos.db`` (``market_…``).

One row per posting with its life (``first_seen``, ``last_seen``, ``gone_at``), the
posting itself as JSON, columns the analysis filters on, and the triage: the prefilter
fit against the job profiles (``fit``, ``reach``, under the inputs' ``fit_signature``)
and the ``decision`` whether it goes on to the job search (``auto`` | ``manual`` |
``rejected``; NULL = not promoted). Rows are never deleted: offline postings are the
market's history. A promoted posting stays promoted even when the profiles change later.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from lifeos.core.db import Database
from lifeos.modules.jobsearch.model import Posting
from lifeos.modules.market.source import MarketItem

MAX_ATTEMPTS = 3
PROMOTED = ("auto", "manual")
DECISIONS = ("auto", "manual", "rejected")

MIGRATIONS = [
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
    # geocoding v2 (settlements only, city districts): forget the old places and read the
    # postings located with them again (those not decided yet)
    """
    DELETE FROM market_geo;
    UPDATE market_postings SET posting = NULL, fetched_at = NULL, fit = NULL,
        fit_signature = NULL, skills = NULL WHERE decision IS NULL
    """,
]


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class MarketStore:
    def __init__(self, db: Database) -> None:
        self.db = db
        db.migrate("market", MIGRATIONS)

    # -- listing and fetching ---------------------------------------------------------------

    def apply_listing(
        self, source: str, listing: dict[str, str | None], at: str | None = None
    ) -> dict[str, int]:
        """Record what the board lists now: new ids, ids seen again, ids that went."""
        at = at or now_iso()
        with self.db.transaction() as tx:
            rows = tx.execute(
                "SELECT id, gone_at, lastmod FROM market_postings WHERE source = ?", (source,)
            ).fetchall()
            known = {r["id"]: r for r in rows}
            new = back = changed = 0
            for pid, lastmod in listing.items():
                row = known.get(pid)
                if row is None:
                    tx.execute(
                        "INSERT INTO market_postings (source, id, first_seen, last_seen, lastmod) "
                        "VALUES (?, ?, ?, ?, ?)",
                        (source, pid, at, at, lastmod),
                    )
                    new += 1
                    continue
                back += row["gone_at"] is not None
                changed += bool(lastmod and row["lastmod"] and lastmod != row["lastmod"])
                tx.execute(
                    "UPDATE market_postings SET last_seen = ?, gone_at = NULL, "
                    "lastmod = COALESCE(?, lastmod) WHERE source = ? AND id = ?",
                    (at, lastmod, source, pid),
                )
            gone = [pid for pid, r in known.items() if r["gone_at"] is None and pid not in listing]
            for pid in gone:
                tx.execute(
                    "UPDATE market_postings SET gone_at = ? WHERE source = ? AND id = ?",
                    (at, source, pid),
                )
        return {
            "listed": len(listing),
            "new": new,
            "back": back,
            "gone": len(gone),
            "changed": changed,
        }

    def pending(self, source: str, limit: int) -> list[str]:
        """Online postings not fetched yet, the newest first."""
        rows = (
            self.db.connect()
            .execute(
                "SELECT id FROM market_postings WHERE source = ? AND gone_at IS NULL "
                "AND fetched_at IS NULL AND attempts < ? "
                "ORDER BY first_seen DESC, length(id) DESC, id DESC LIMIT ?",
                (source, MAX_ATTEMPTS, limit),
            )
            .fetchall()
        )
        return [r["id"] for r in rows]

    def save(self, item: MarketItem, at: str | None = None) -> None:
        p, f = item.posting, item.facts
        cities = list(dict.fromkeys(loc.city for loc in p.locations if loc.city))
        first = p.locations[0] if p.locations else None
        self.db.connect().execute(
            "UPDATE market_postings SET fetched_at = ?, fetch_error = NULL, title = ?, "
            "company = ?, cities = ?, region = ?, country = ?, date_posted = ?, "
            "salary_year = ?, employment = ?, job_level = ?, home_office = ?, agency = ?, "
            "company_size = ?, posting = ?, facts = ?, fit_signature = NULL "
            "WHERE source = ? AND id = ?",
            (
                at or now_iso(),
                p.title,
                p.company,
                json.dumps(cities, ensure_ascii=False),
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
                p.source,
                p.id,
            ),
        )

    def fetch_failed(self, source: str, posting_id: str, error: str) -> None:
        self.db.connect().execute(
            "UPDATE market_postings SET attempts = attempts + 1, fetch_error = ? "
            "WHERE source = ? AND id = ?",
            (error[:500], source, posting_id),
        )

    def mark_gone(self, source: str, posting_id: str, at: str | None = None) -> None:
        self.db.connect().execute(
            "UPDATE market_postings SET gone_at = ? WHERE source = ? AND id = ?",
            (at or now_iso(), source, posting_id),
        )

    # -- runs -----------------------------------------------------------------------------

    def add_run(self, source: str, kind: str, data: dict[str, Any], at: str | None = None) -> None:
        self.db.connect().execute(
            "INSERT INTO market_runs (source, kind, at, data) VALUES (?, ?, ?, ?)",
            (source, kind, at or now_iso(), json.dumps(data, ensure_ascii=False)),
        )

    def last_run(self, source: str, kind: str) -> dict[str, Any] | None:
        row = (
            self.db.connect()
            .execute(
                "SELECT at, data FROM market_runs WHERE source = ? AND kind = ? "
                "ORDER BY seq DESC LIMIT 1",
                (source, kind),
            )
            .fetchone()
        )
        return {"at": row["at"], **json.loads(row["data"])} if row else None

    def runs(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = (
            self.db.connect()
            .execute(
                "SELECT source, kind, at, data FROM market_runs ORDER BY seq DESC LIMIT ?", (limit,)
            )
            .fetchall()
        )
        return [
            {"source": r["source"], "kind": r["kind"], "at": r["at"], **json.loads(r["data"])}
            for r in rows
        ]

    # -- geocoding cache ------------------------------------------------------------------

    def geo(self, query: str) -> tuple[float | None, float | None] | None:
        """Cached coordinates of ``query``; ``(None, None)`` = looked up, not found."""
        row = (
            self.db.connect()
            .execute("SELECT lat, lon FROM market_geo WHERE query = ?", (query,))
            .fetchone()
        )
        return (row["lat"], row["lon"]) if row else None

    def save_geo(self, query: str, lat: float | None, lon: float | None, label: str) -> None:
        self.db.connect().execute(
            "INSERT OR REPLACE INTO market_geo (query, lat, lon, label, at) VALUES (?, ?, ?, ?, ?)",
            (query, lat, lon, label, now_iso()),
        )

    def update_posting(self, posting: Posting) -> None:
        """Store a changed posting (e.g. with coordinates added) without touching the rest."""
        self.db.connect().execute(
            "UPDATE market_postings SET posting = ?, fit_signature = NULL "
            "WHERE source = ? AND id = ?",
            (posting.model_dump_json(), posting.source, posting.id),
        )

    # -- triage ---------------------------------------------------------------------------

    def to_score(
        self, signature: str, limit: int, after: tuple[str, str] = ("", "")
    ) -> list[Posting]:
        """Fetched online postings not scored under ``signature``, in key order after
        ``after`` = (source, id) – one pass visits every posting once."""
        rows = (
            self.db.connect()
            .execute(
                "SELECT posting FROM market_postings WHERE gone_at IS NULL AND posting IS NOT NULL "
                "AND (fit_signature IS NULL OR fit_signature != ?) AND (source, id) > (?, ?) "
                "ORDER BY source, id LIMIT ?",
                (signature, *after, limit),
            )
            .fetchall()
        )
        return [Posting.model_validate_json(r["posting"]) for r in rows]

    def save_scores(self, rows: Iterable[tuple[Posting, int, str | None, bool]], signature: str):
        """``rows``: (posting with its extracted skills, fit, best profile, reachable)."""
        with self.db.transaction() as tx:
            for posting, fit, profile, reach in rows:
                tx.execute(
                    "UPDATE market_postings SET posting = ?, skills = ?, fit = ?, "
                    "fit_profile = ?, reach = ?, fit_signature = ? WHERE source = ? AND id = ?",
                    (
                        posting.model_dump_json(),
                        json.dumps(posting.skills, ensure_ascii=False),
                        fit,
                        profile,
                        int(reach),
                        signature,
                        posting.source,
                        posting.id,
                    ),
                )

    def promote_auto(self, min_fit: int, at: str | None = None) -> int:
        cur = self.db.connect().execute(
            "UPDATE market_postings SET decision = 'auto', decided_at = ? "
            "WHERE decision IS NULL AND gone_at IS NULL AND reach = 1 AND fit >= ?",
            (at or now_iso(), min_fit),
        )
        return cur.rowcount

    def decide(self, source: str, posting_id: str, decision: str | None) -> bool:
        if decision is not None and decision not in DECISIONS:
            raise ValueError("invalid decision")
        cur = self.db.connect().execute(
            "UPDATE market_postings SET decision = ?, decided_at = ? "
            "WHERE source = ? AND id = ? AND posting IS NOT NULL",
            (decision, now_iso(), source, posting_id),
        )
        return cur.rowcount > 0

    def promoted(self, source: str) -> list[str]:
        """Online postings of ``source`` that go on to the job search."""
        rows = (
            self.db.connect()
            .execute(
                "SELECT id FROM market_postings WHERE source = ? AND gone_at IS NULL "
                "AND decision IN ('auto', 'manual')",
                (source,),
            )
            .fetchall()
        )
        return [r["id"] for r in rows]

    def postings(self, source: str, ids: list[str]) -> list[Posting]:
        out = []
        conn = self.db.connect()
        for pid in ids:
            row = conn.execute(
                "SELECT posting FROM market_postings WHERE source = ? AND id = ?", (source, pid)
            ).fetchone()
            if row and row["posting"]:
                out.append(Posting.model_validate_json(row["posting"]))
        return out

    def row(self, source: str, posting_id: str) -> dict[str, Any] | None:
        r = (
            self.db.connect()
            .execute(
                "SELECT * FROM market_postings WHERE source = ? AND id = ?", (source, posting_id)
            )
            .fetchone()
        )
        return dict(r) if r else None

    # -- reading for the UI and the analysis -------------------------------------------------

    def counts(self) -> dict[str, dict[str, int]]:
        rows = (
            self.db.connect()
            .execute(
                "SELECT source, "
                "SUM(gone_at IS NULL) AS active, "
                "SUM(gone_at IS NULL AND posting IS NOT NULL) AS fetched, "
                "SUM(gone_at IS NULL AND posting IS NULL AND attempts < ?) AS pending, "
                "SUM(gone_at IS NULL AND posting IS NULL AND attempts >= ?) AS failed, "
                "SUM(gone_at IS NOT NULL) AS gone, "
                "SUM(gone_at IS NULL AND decision IN ('auto', 'manual')) AS promoted, "
                "SUM(gone_at IS NULL AND decision = 'rejected') AS rejected, "
                "COUNT(*) AS total "
                "FROM market_postings GROUP BY source",
                (MAX_ATTEMPTS, MAX_ATTEMPTS),
            )
            .fetchall()
        )
        names = [k for k in rows[0].keys() if k != "source"] if rows else []  # noqa: SIM118
        return {r["source"]: {k: int(r[k] or 0) for k in names} for r in rows}

    def active_rows(self, columns: str) -> list[dict[str, Any]]:
        """``columns`` of every fetched online posting (for the analysis)."""
        rows = (
            self.db.connect()
            .execute(
                f"SELECT {columns} FROM market_postings "  # noqa: S608 – columns are ours
                "WHERE gone_at IS NULL AND posting IS NOT NULL"
            )
            .fetchall()
        )
        return [dict(r) for r in rows]

    def search(
        self,
        q: str = "",
        source: str | None = None,
        decision: str | None = None,
        min_fit: int | None = None,
        reach: bool | None = None,
        profile: str | None = None,
        offset: int = 0,
        limit: int = 50,
        sort: str = "new",
    ) -> tuple[int, list[dict[str, Any]]]:
        where = ["gone_at IS NULL", "posting IS NOT NULL"]
        args: list[Any] = []
        if source:
            where.append("source = ?")
            args.append(source)
        if decision == "none":
            where.append("decision IS NULL")
        elif decision == "promoted":
            where.append("decision IN ('auto', 'manual')")
        elif decision:
            where.append("decision = ?")
            args.append(decision)
        if min_fit is not None:
            where.append("fit >= ?")
            args.append(min_fit)
        if reach is not None:
            where.append("reach = ?")
            args.append(int(reach))
        if profile:
            where.append("fit_profile = ?")
            args.append(profile)
        for word in q.lower().split():
            where.append("lower(title || ' ' || coalesce(company, '') || ' ' || "
                         "coalesce(cities, '') || ' ' || coalesce(skills, '')) LIKE ?")  # fmt: skip
            args.append(f"%{word}%")
        clause = " AND ".join(where)
        order = (
            "fit DESC, first_seen DESC"
            if sort == "fit"
            else "coalesce(date_posted, first_seen) DESC, id DESC"
        )
        conn = self.db.connect()
        total = conn.execute(
            f"SELECT COUNT(*) FROM market_postings WHERE {clause}", args
        ).fetchone()[0]
        rows = conn.execute(
            f"SELECT source, id, first_seen, title, company, cities, region, date_posted, "
            f"salary_year, job_level, home_office, agency, skills, fit, fit_profile, reach, "
            f"decision FROM market_postings WHERE {clause} ORDER BY {order} LIMIT ? OFFSET ?",
            [*args, limit, offset],
        ).fetchall()
        return total, [dict(r) for r in rows]


def _bool(value: Any) -> int | None:
    return None if value is None else int(bool(value))
