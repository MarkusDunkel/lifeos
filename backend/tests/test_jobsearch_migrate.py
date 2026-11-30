from __future__ import annotations

import json
from pathlib import Path

from test_career_prefilter import posting

from lifeos.core.vault import Vault
from lifeos.modules.career.matcher import stored_assessment
from lifeos.modules.jobsearch.migrate import ROOT, migrate
from lifeos.modules.jobsearch.source import SourceItem
from lifeos.modules.jobsearch.store import JobStore


def test_files_of_before_the_pool_are_taken_over(tmp_path: Path) -> None:
    vault = Vault.open(tmp_path)
    root = vault.resolve(ROOT)
    old = {
        "a1": posting("a1", "Data Engineer", ["SQL"]),
        "a2": posting("a2", "Data Engineer", ["SQL"]),
        "a3": posting("a3", "QA Engineer", []),
    }
    for pid, p in old.items():
        path = root / "postings" / "devjobs" / f"{pid}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(p.model_dump_json(), encoding="utf-8")
    board = posting("b1", "Data Engineer", []).model_copy(update={"source": "board"})
    (root / "postings" / "board").mkdir()
    (root / "postings" / "board" / "b1.json").write_text(board.model_dump_json(), "utf-8")
    index = {
        "devjobs:a1": {"firstSeen": "2026-11-17T08:00:00+00:00",
                       "lastSeen": "2026-11-29T08:00:00+00:00",
                       "application": "https://example.org/issues/7"},
        "devjobs:a2": {"firstSeen": "2026-11-18T08:00:00+00:00",
                       "lastSeen": "2026-11-29T08:00:00+00:00", "duplicateOf": "devjobs:a1"},
        "devjobs:a3": {"firstSeen": "2026-11-17T08:00:00+00:00",
                       "lastSeen": "2026-11-20T08:00:00+00:00",
                       "goneAt": "2026-11-21T08:00:00+00:00"},
        "board:b1": {"firstSeen": "2026-11-30T08:00:00+00:00",
                     "lastSeen": "2026-11-30T08:00:00+00:00", "duplicateOf": "devjobs:a1"},
        "devjobs:lost": {"firstSeen": "2026-11-17T08:00:00+00:00"},  # its file is missing
    }  # fmt: skip
    (root / "index.json").write_text(json.dumps(index), encoding="utf-8")
    (root / "fit.json").write_text("{}", encoding="utf-8")
    (root / "imports.json").write_text(
        json.dumps([{"at": "2026-11-29T08:00:00+00:00", "source": "devjobs", "complete": True}]),
        "utf-8",
    )
    assess = root / "assessments" / "devjobs" / "a1.json"
    assess.parent.mkdir(parents=True)
    assess.write_text(json.dumps({"key": "devjobs:a1", "at": "2026-11-23T09:00:00+00:00",
                                  "signature": "s", "assessment": {
                                      "recommendation": "apply", "fit": 80,
                                      "best_profile": "data"}}), "utf-8")  # fmt: skip
    # the database already knows the other board: b1 as copied before, b2 only there
    store = JobStore(vault)
    store.apply_listing("board", {"b1": None, "b2": None}, at="2026-11-30T07:00:00+00:00")
    only = posting("b2", "QA Engineer", []).model_copy(
        update={"source": "board", "company": "Other"}
    )
    store.db.connect().execute(
        "UPDATE job_postings SET posting = ?, facts = '{\"agency\": true}' WHERE id = 'b1'",
        (board.model_dump_json(),),
    )
    store.db.connect().execute(
        "UPDATE job_postings SET posting = ? WHERE id = 'b2'", (only.model_dump_json(),)
    )

    done = migrate(vault, log=lambda text: None)
    assert done["postings"] == 3 and done["merged"] == 1 and done["unreadable"] == 1
    assert done["assessments"] == 1 and done["runs"] == 1
    store = JobStore(vault)
    entries = store.index()
    assert set(entries) == {"devjobs:a1", "devjobs:a2", "devjobs:a3", "board:b1", "board:b2"}
    assert entries["devjobs:a1"]["application"] == "https://example.org/issues/7"
    assert entries["devjobs:a1"]["firstSeen"] == "2026-11-17T08:00:00+00:00"
    assert entries["devjobs:a2"]["duplicateOf"] == "devjobs:a1"
    assert entries["board:b1"]["duplicateOf"] == "devjobs:a1"
    assert entries["devjobs:a3"]["goneAt"] and entries["board:b2"]["match"]
    assert store.facts("board:b1") == {"agency": True}  # what the database had stays
    assert stored_assessment(vault, "devjobs:a1")["recommendation"] == "apply"
    assert store.runs()[0]["complete"] is True
    assert store.counts() == {"active": 2, "duplicates": 2, "reposts": 0, "gone": 1}
    assert not (root / "index.json").exists() and (root / "legacy" / "index.json").is_file()
    assert (root / "legacy" / "assessments" / "devjobs" / "a1.json").is_file()
    # a second run finds nothing to do and breaks nothing
    again = migrate(vault, log=lambda text: None)
    assert again["postings"] == 0 and again["assessments"] == 0
    assert JobStore(vault).index() == entries

    assert isinstance(SourceItem(board).facts, dict)
