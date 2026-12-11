"""One-off: bring the applications of a vault into the layout of 2026-12-10.

Before, application folders lay flat below ``Career/Applications/``, the master CV in
``Career/CV/``, the guide in its own file and copies of the sent letters and CVs in
``Examples/``. Now one folder holds everything::

    Career/Applications/
      START.md  Knowledge/  Master/
      Drafts/<application>/   Sent/<application>/   Archive/<application>/

The move is safe to run again: what is in place already stays. Feedback rounds move with
their application; the index of the applications is rewritten; ``Examples/`` and the guide
are removed (a sent application is its own example, the guide went into ``Knowledge/``).
"""

from __future__ import annotations

import json
import shutil
from typing import Any

from lifeos.core.vault import FEEDBACK, Vault, write_atomic
from lifeos.modules.applications.profile import (
    APPLICATIONS_DIR,
    ARCHIVE_DIR,
    ASSIGNED_DIR,
    CV_DIR,
    DRAFTS_DIR,
    KNOWLEDGE_DIR,
    OLD_CV_DIR,
    OLD_EXAMPLE_CVS_DIR,
    OLD_EXAMPLES_DIR,
    OLD_GUIDE_FILE,
    SENT_DIR,
)
from lifeos.modules.applications.service import INDEX_FILE, move_application, write_comments

LETTER, CV = "Anschreiben.md", "Lebenslauf.md"


def _stages() -> set[str]:
    kept = (DRAFTS_DIR, SENT_DIR, ARCHIVE_DIR, KNOWLEDGE_DIR, CV_DIR, OLD_EXAMPLES_DIR,
            ASSIGNED_DIR)  # fmt: skip
    return {d.rsplit("/", 1)[-1] for d in kept}


def restructure(vault: Vault) -> list[tuple[str, str]]:
    """Move everything into place. Returns what moved, as (old, new); "" for removed."""
    from lifeos.modules.sent.service import SENT_FILE

    moved: list[tuple[str, str]] = []
    root = vault.resolve(APPLICATIONS_DIR)
    root.mkdir(parents=True, exist_ok=True)

    # 1. application folders: sent ones to Sent/, the others to Drafts/
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and p.name not in _stages()):
        stage = SENT_DIR if (folder / SENT_FILE).is_file() else DRAFTS_DIR
        old, new = f"{APPLICATIONS_DIR}/{folder.name}", f"{stage}/{folder.name}"
        if vault.resolve(new).exists():
            continue  # never overwrite: left for a look by hand
        move_application(vault, old, new)
        moved.append((old, new))

    # 2. the master CV and what lies next to it
    source = vault.resolve(OLD_CV_DIR)
    if source.is_dir():
        target = vault.resolve(CV_DIR)
        target.mkdir(parents=True, exist_ok=True)
        for item in sorted(source.iterdir()):
            if not (target / item.name).exists():
                shutil.move(str(item), str(target / item.name))
                moved.append((f"{OLD_CV_DIR}/{item.name}", f"{CV_DIR}/{item.name}"))
        if not any(source.iterdir()):
            source.rmdir()

    # 3. the examples: a sent application without a folder of its own gets one
    # (the folders as they are before this step: the letter's move must not hide the CV)
    folders = {p.name for stage in (SENT_DIR, DRAFTS_DIR, ARCHIVE_DIR)
               if vault.resolve(stage).is_dir()
               for p in vault.resolve(stage).iterdir() if p.is_dir()}  # fmt: skip
    for directory, name in ((OLD_EXAMPLES_DIR, LETTER), (OLD_EXAMPLE_CVS_DIR, CV)):
        examples = vault.resolve(directory)
        for file in sorted(examples.glob("*.md")) if examples.is_dir() else []:
            old = f"{directory}/{file.name}"
            if file.stem in folders:  # its folder holds the same texts, and the owner's comments
                file.unlink()
                moved.append((old, ""))
                continue
            new = f"{SENT_DIR}/{file.stem}/{name}"
            vault.resolve(new).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(file), str(vault.resolve(new)))
            moved.append((old, new))
    examples = vault.resolve(OLD_EXAMPLES_DIR)
    if examples.is_dir():
        shutil.rmtree(examples)
        moved.append((OLD_EXAMPLES_DIR, ""))

    # 4. the guide: its content lives in Knowledge/ now
    guide = vault.resolve(OLD_GUIDE_FILE)
    if guide.is_file() and vault.resolve(KNOWLEDGE_DIR).is_dir():
        guide.unlink()
        moved.append((OLD_GUIDE_FILE, ""))

    # 5. the index of the applications: where each ticket's folder lies now
    index_path = vault.resolve(INDEX_FILE)
    index: dict[str, dict[str, Any]]
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        index = {}
    changed = False
    for entry in index.values():
        folder = str(entry.get("folder") or "")
        name = folder.rsplit("/", 1)[-1]
        if not name or vault.resolve(folder).is_dir():
            continue
        for stage in (DRAFTS_DIR, SENT_DIR, ARCHIVE_DIR):
            if vault.resolve(f"{stage}/{name}").is_dir():
                entry["folder"], changed = f"{stage}/{name}", True
                break
    if changed:
        write_atomic(index_path, json.dumps(index, ensure_ascii=False, indent=1))

    # 6. every comment of the owner, readable next to the documents
    for stage in (DRAFTS_DIR, SENT_DIR):
        directory = vault.resolve(stage)
        for folder in sorted(directory.iterdir()) if directory.is_dir() else []:
            if folder.is_dir():
                write_comments(vault, f"{stage}/{folder.name}")
    return moved


def changed_paths() -> list[str]:
    """What a commit of the move covers."""
    career = APPLICATIONS_DIR.rsplit("/", 1)[0]
    return [career, f"{FEEDBACK}/{career}"]


def index_folders(vault: Vault) -> dict[int, str]:
    """Ticket → folder, as the index says now (for the stores that keep a copy)."""
    index: dict[str, dict[str, Any]]
    try:
        index = json.loads(vault.resolve(INDEX_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {int(n): str(e.get("folder") or "") for n, e in index.items() if str(n).isdigit()}
