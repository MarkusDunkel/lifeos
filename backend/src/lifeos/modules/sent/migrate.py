"""One-off migration: PDFs leave the vault, sent applications get their record.

- ``Career/Project-Page/`` (one hand-made sheet) becomes the first project sheet,
  ``Career/Project-Sheets/<slug>/``, published as version 1 and marked as the default.
- Applications frozen before the file store existed have their PDFs beside the sources:
  they move to the file store, ``review.yaml`` points there, and ``sent.yaml`` is written
  (date = the day they were frozen). Archived (abandoned) applications only lose their PDFs
  to the file store.

Safe to run again: what is already migrated is left alone. Returns the vault paths that
changed, for one commit. The PDFs stay in the vault's git history; only new commits are
free of them.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

import yaml

from lifeos.core.files import FileStore
from lifeos.core.vault import KNOWLEDGE, Vault, write_atomic
from lifeos.modules.applications.profile import APPLICATIONS_DIR
from lifeos.modules.reviews.package import PACKAGE_FILE
from lifeos.modules.sent.service import SENT_FILE, application_store
from lifeos.modules.sheets.service import (
    META_FILE,
    SHEETS_DIR,
    SOURCE_FILE,
    TEXT_FILE,
    Sheets,
    package_yaml,
)

OLD_SHEET_DIR = f"{KNOWLEDGE}/Career/Project-Page"


def migrate_sheet(vault: Vault, sheets: Sheets, slug: str, title: str) -> list[str]:
    """The old project page as the first sheet; nothing happens if it is gone or done."""
    old = vault.resolve(OLD_SHEET_DIR)
    target = f"{SHEETS_DIR}/{slug}"
    if not old.is_dir() or vault.resolve(f"{target}/{META_FILE}").is_file():
        return []
    source = next(iter(sorted(old.glob("*.typ"))), None)
    if source is None:
        return []
    write_atomic(vault.resolve(f"{target}/{SOURCE_FILE}"), source.read_bytes())
    text = next(iter(sorted(old.glob("*.md"))), None)
    write_atomic(
        vault.resolve(f"{target}/{TEXT_FILE}"),
        text.read_bytes() if text else f"# {title}\n".encode(),
    )
    write_atomic(vault.resolve(f"{target}/{PACKAGE_FILE}"), package_yaml(title))
    meta = {"title": title, "focus": "", "default": True, "versions": []}
    write_atomic(
        vault.resolve(f"{target}/{META_FILE}"),
        yaml.safe_dump(meta, allow_unicode=True, sort_keys=False),
    )
    sheets.ensure_version(slug, "migrated from Project-Page")
    for file in old.iterdir():  # the old folder goes, with its PDF
        if file.is_file():
            file.unlink()
    if not any(old.iterdir()):
        old.rmdir()
    return [OLD_SHEET_DIR, target]


def migrate_application(vault: Vault, files: FileStore, folder: str) -> bool:
    """Move the frozen PDFs of one application to the file store; True if anything moved."""
    file = vault.resolve(f"{folder}/{PACKAGE_FILE}")
    data: Any = yaml.safe_load(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("frozen"):
        return False
    moved = False
    for doc in data.get("documents") or []:
        view = doc.get("view") if isinstance(doc, dict) else None
        if not isinstance(view, dict) or view.get("type") != "pdf" or view.get("store"):
            continue
        pdf = vault.resolve(str(view.get("file") or ""), zone=folder)
        if not pdf.is_file():
            continue
        stored = f"{application_store(folder)}/{PurePosixPath(str(view['file'])).name}"
        write_atomic(files.resolve(stored), pdf.read_bytes())
        pdf.unlink()
        doc["view"] = {"type": "pdf", "store": "files", "file": stored}
        moved = True
    if moved:
        write_atomic(file, yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    return moved


def migrate(vault: Vault, files: FileStore, applications: Any, sheets: Sheets,
            slug: str, title: str) -> list[str]:  # fmt: skip
    """Run both steps; ``applications`` is the ``Applications`` service (for ``sent.yaml``)."""
    paths = migrate_sheet(vault, sheets, slug, title)
    root = vault.resolve(APPLICATIONS_DIR)
    tickets = {e.get("folder"): e.get("issue_url") for e in applications.index().values()}
    # one level below Drafts, Sent or Archive; directly below the root in the layout before
    packages = [*root.glob(f"*/{PACKAGE_FILE}"), *root.glob(f"*/*/{PACKAGE_FILE}")]
    for package in sorted(packages) if root.is_dir() else []:
        folder = vault.relative(package.parent)
        data = yaml.safe_load(package.read_text(encoding="utf-8")) or {}
        if not data.get("frozen"):
            continue
        changed = migrate_application(vault, files, folder)
        archived = package.parent.parent.name == "Archive"  # abandoned: no sent record
        if not archived and not vault.resolve(f"{folder}/{SENT_FILE}").is_file():
            applications.record_sent(folder, str(data["frozen"]), tickets.get(folder), [])
            changed = True
        if changed:
            paths.append(folder)
    if sheets.slugs():
        paths.append(SHEETS_DIR)
    return list(dict.fromkeys(paths))
