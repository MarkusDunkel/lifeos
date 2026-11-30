"""One-off: move the job search of before the pool into it (``lifeos jobsearch migrate``).

Before, pushed postings lived in files (``.lifeos/jobsearch/index.json``,
``postings/<source>/<id>.json``), the AI assessments in ``assessments/<source>/<id>.json``
and the prefilter results in ``fit.json``; only one board had its postings in the database.
This reads the files into the pool:

- postings with their life (first seen, gone), duplicate links and application tickets;
  a posting the database already has keeps its row and gets the links,
- assessments as they are,
- postings that were in the database only get their match key and are linked to the
  postings of the same job,
- the prefilter results are not taken over: the worker scores everything again.

It can run again without harm (what is already there is skipped). The files are then moved
to ``.lifeos/jobsearch/legacy/`` and stay there as a backup.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from lifeos.core.vault import STATE, Vault
from lifeos.modules.career.matcher import save_record
from lifeos.modules.jobsearch.dedup import cities, match_key
from lifeos.modules.jobsearch.model import Posting
from lifeos.modules.jobsearch.source import SourceItem
from lifeos.modules.jobsearch.store import JobStore, split_key

ROOT = f"{STATE}/jobsearch"
LEGACY = ("index.json", "postings", "assessments", "fit.json", "imports.json")


def migrate(vault: Vault, log: Any = print) -> dict[str, int]:
    store = JobStore(vault)
    root = vault.resolve(ROOT)
    done = {"postings": 0, "merged": 0, "unreadable": 0, "assessments": 0, "linked": 0, "runs": 0}

    index_file = root / "index.json"
    index: dict[str, dict[str, Any]] = {}
    if index_file.is_file():
        index = json.loads(index_file.read_text(encoding="utf-8"))
    with store.db.transaction() as tx:
        for key, entry in index.items():
            source, posting_id = split_key(key)
            path = root / "postings" / source / f"{posting_id}.json"
            try:
                posting = Posting.model_validate_json(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                done["unreadable"] += 1
                continue
            row = tx.execute(
                "SELECT posting IS NOT NULL AS has FROM job_postings WHERE source = ? AND id = ?",
                (source, posting_id),
            ).fetchone()
            first = entry.get("firstSeen") or entry.get("lastSeen") or ""
            if row is None:
                tx.execute(
                    "INSERT INTO job_postings (source, id, first_seen, last_seen) "
                    "VALUES (?, ?, ?, ?)",
                    (source, posting_id, first, entry.get("lastSeen") or first),
                )
            if row is None or not row["has"]:
                store._save(tx, SourceItem(posting), entry.get("lastSeen") or first)
                done["postings"] += 1
            else:
                done["merged"] += 1
            tx.execute(
                "UPDATE job_postings SET gone_at = COALESCE(?, gone_at), match = ?, "
                "match_cities = ?, duplicate_of = ?, repost_of = ?, application = ? "
                "WHERE source = ? AND id = ?",
                (entry.get("goneAt"), match_key(posting),
                 json.dumps(cities(posting), ensure_ascii=False), entry.get("duplicateOf"),
                 entry.get("repostOf"), entry.get("application"), source, posting_id),
            )  # fmt: skip

    # postings that only the database had: match key, then the link to the same job
    rows = (
        store.db.connect()
        .execute(
            "SELECT source, id, posting FROM job_postings "
            "WHERE posting IS NOT NULL AND match IS NULL ORDER BY first_seen, id"
        )
        .fetchall()
    )
    with store.db.transaction() as tx:
        for row in rows:
            posting = Posting.model_validate_json(row["posting"])
            tx.execute(
                "UPDATE job_postings SET match = ?, match_cities = ?, skills = COALESCE(skills, ?) "
                "WHERE source = ? AND id = ?",
                (
                    match_key(posting),
                    json.dumps(cities(posting), ensure_ascii=False),
                    json.dumps(posting.skills, ensure_ascii=False),
                    row["source"],
                    row["id"],
                ),
            )
        for row in rows:
            posting = Posting.model_validate_json(row["posting"])
            if store._link(tx, posting):
                done["linked"] += 1
        tx.execute("UPDATE job_postings SET fit_signature = NULL")  # score everything again

    have = {
        f"{r['source']}:{r['id']}"
        for r in store.db.connect().execute("SELECT source, id FROM job_assessments")
    }
    for path in sorted((root / "assessments").glob("*/*.json")):
        key = f"{path.parent.name}:{path.stem}"
        if key in have:
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            done["unreadable"] += 1
            continue
        record.setdefault("key", key)
        record.setdefault("kind", "auto")
        save_record(store, key, record)
        done["assessments"] += 1

    runs_file = root / "imports.json"
    if runs_file.is_file() and not store.runs():
        for run in reversed(json.loads(runs_file.read_text(encoding="utf-8"))):
            store.add_run(str(run.get("source", "")), "import", run, run.get("at"))
            done["runs"] += 1

    _retire(root)
    log(", ".join(f"{v} {k}" for k, v in done.items()))
    return done


def _retire(root: Path) -> None:
    """Move the old files aside (kept as a backup)."""
    legacy = root / "legacy"
    for name in LEGACY:
        path = root / name
        if path.exists() and not (legacy / name).exists():
            legacy.mkdir(parents=True, exist_ok=True)
            path.rename(legacy / name)
