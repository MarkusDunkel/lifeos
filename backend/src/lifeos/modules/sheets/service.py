"""Project sheets: one-page overviews attached to applications, in versions.

Layout below ``ready/knowledge/Career/Project-Sheets/<slug>/`` (text only)::

    sheet.yaml          title, focus, default, forked_from, versions
    sheet.typ           the working copy (Typst), edited in sessions or after review comments
    Sheet.md            the text of the sheet, for review comments
    review.yaml         review package; its PDF view is generated from sheet.typ
    versions/v<n>.typ   the source of every published version

A **version** is a published state: its PDF is stored once in the file store
(``project-sheets/<slug>/v<n>.pdf``) and never changes, so an application can always be
downloaded with the sheet it went out with. A **fork** starts a new sheet from the working
copy of another one (e.g. the same project told for another kind of job).
"""

from __future__ import annotations

import hashlib
import re
import threading
from collections.abc import Callable
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from lifeos.core.files import SHEETS_DIR as STORE_DIR
from lifeos.core.files import FileStore
from lifeos.core.vault import KNOWLEDGE, Vault, write_atomic
from lifeos.modules.sheets.render import SheetRenderError, render_sheet

SHEETS_DIR = f"{KNOWLEDGE}/Career/Project-Sheets"
META_FILE = "sheet.yaml"
SOURCE_FILE = "sheet.typ"
TEXT_FILE = "Sheet.md"
PACKAGE_FILE = "review.yaml"
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
NONE = "none"  # an application without a sheet


class SheetError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def slugify(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")[:60]


def stored_pdf(slug: str, version: int) -> str:
    """Path of a version's PDF in the file store."""
    return f"{STORE_DIR}/{slug}/v{version}.pdf"


def package_yaml(title: str) -> str:
    """``review.yaml`` of a sheet: comments on the text, the PDF generated beside it."""
    data = {
        "title": f"Project sheet – {title}",
        "documents": [{
            "label": "Project sheet",
            "source": TEXT_FILE,
            "view": {"type": "pdf-generated", "generator": "project-sheet", "input": SOURCE_FILE},
        }],
    }  # fmt: skip
    return yaml.safe_dump(data, allow_unicode=True, sort_keys=False)


class Sheets:
    def __init__(
        self,
        vault: Vault,
        files: FileStore,
        committer: Callable[[list[str], str], None] | None = None,
        timezone: str = "UTC",
        render: Callable[..., bytes] = render_sheet,
    ) -> None:
        self.vault = vault
        self.files = files
        self.committer = committer
        self.tz = ZoneInfo(timezone)
        self.render = render
        self._lock = threading.Lock()
        self._cache: tuple[str, bytes] | None = None  # (sha of a source, its PDF)

    # -- reading ------------------------------------------------------------------------

    def _folder(self, slug: str) -> str:
        if not SLUG_RE.match(slug):
            raise SheetError(f"invalid sheet name: {slug!r}")
        return f"{SHEETS_DIR}/{slug}"

    def _meta(self, slug: str) -> dict[str, Any]:
        path = self.vault.resolve(f"{self._folder(slug)}/{META_FILE}")
        if not path.is_file():
            raise SheetError(f"no project sheet {slug!r}", 404)
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if not isinstance(data, dict):
            raise SheetError(f"{slug}/{META_FILE} must contain a mapping", 422)
        data["versions"] = [v for v in data.get("versions") or [] if isinstance(v, dict)]
        return data

    def _write_meta(self, slug: str, meta: dict[str, Any]) -> str:
        rel = f"{self._folder(slug)}/{META_FILE}"
        write_atomic(
            self.vault.resolve(rel), yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
        )
        return rel

    def _source(self, slug: str) -> bytes:
        path = self.vault.resolve(f"{self._folder(slug)}/{SOURCE_FILE}")
        if not path.is_file():
            raise SheetError(f"{slug}/{SOURCE_FILE} is missing", 404)
        return path.read_bytes()

    def slugs(self) -> list[str]:
        root = self.vault.resolve(SHEETS_DIR)
        if not root.is_dir():
            return []
        return sorted(p.name for p in root.iterdir() if (p / META_FILE).is_file())

    def get(self, slug: str) -> dict[str, Any]:
        meta = self._meta(slug)
        versions = meta["versions"]
        sha = hashlib.sha256(self._source(slug)).hexdigest()
        return {
            "slug": slug,
            "title": str(meta.get("title") or slug),
            "focus": str(meta.get("focus") or ""),
            "default": bool(meta.get("default")),
            "forked_from": meta.get("forked_from"),
            "versions": versions,
            "latest": versions[-1]["n"] if versions else None,
            # the working copy differs from the last published version
            "changed": not versions or versions[-1].get("sha") != sha,
            "source_sha": sha,
            "review": self._folder(slug),
        }

    def list(self) -> list[dict[str, Any]]:
        return [self.get(slug) for slug in self.slugs()]

    def default(self) -> str | None:
        sheets = self.list()
        chosen = next((s for s in sheets if s["default"]), sheets[0] if sheets else None)
        return chosen["slug"] if chosen else None

    def current_pdf(self, slug: str) -> bytes:
        """The working copy as a PDF (not stored)."""
        source = self._source(slug)
        sha = hashlib.sha256(source).hexdigest()
        if self._cache and self._cache[0] == sha:
            return self._cache[1]
        try:
            pdf = self.render(self.vault.resolve(f"{self._folder(slug)}/{SOURCE_FILE}"))
        except SheetRenderError as exc:
            raise SheetError(str(exc), 422) from exc
        self._cache = (sha, pdf)
        return pdf

    def version_pdf(self, slug: str, version: int) -> bytes:
        self._folder(slug)
        path = self.files.resolve(stored_pdf(slug, version))
        if not path.is_file():
            raise SheetError(f"{slug} has no stored version {version}", 404)
        return path.read_bytes()

    # -- writing ------------------------------------------------------------------------

    def _commit(self, paths: list[str], message: str) -> None:
        if self.committer:
            self.committer(paths, message)

    def _publish(self, slug: str, note: str) -> tuple[dict[str, Any], list[str]]:
        meta = self._meta(slug)
        source = self._source(slug)
        sha = hashlib.sha256(source).hexdigest()
        versions = meta["versions"]
        if versions and versions[-1].get("sha") == sha:
            raise SheetError("nothing changed since the last version", 409)
        pdf = self.current_pdf(slug)
        n = (versions[-1]["n"] if versions else 0) + 1
        write_atomic(self.files.resolve(stored_pdf(slug, n)), pdf)
        copy = f"{self._folder(slug)}/versions/v{n}.typ"
        write_atomic(self.vault.resolve(copy), source)
        entry: dict[str, Any] = {
            "n": n,
            "date": datetime.now(self.tz).date().isoformat(),
            "sha": sha,
        }
        if note.strip():
            entry["note"] = note.strip()
        meta["versions"] = [*versions, entry]
        return entry, [copy, self._write_meta(slug, meta)]

    def publish(self, slug: str, note: str = "") -> dict[str, Any]:
        """Publish the working copy as the next version."""
        with self._lock:
            entry, paths = self._publish(slug, note)
        self._commit(paths, f"sheet: {slug} v{entry['n']}\n")
        return self.get(slug)

    def ensure_version(self, slug: str, note: str = "") -> tuple[int, list[str]]:
        """The version that matches the working copy; published now if there is none yet.

        Returns the version and the vault paths written (not committed: the caller does).
        """
        with self._lock:
            info = self.get(slug)
            if not info["changed"]:
                return info["latest"], []
            entry, paths = self._publish(slug, note)
            return entry["n"], paths

    def fork(self, slug: str, title: str, new_slug: str = "") -> dict[str, Any]:
        """A new sheet that starts from the working copy of ``slug``."""
        title = title.strip()
        target = slugify(new_slug or title)
        if not title or not target:
            raise SheetError("the new sheet needs a title")
        with self._lock:
            origin = self.get(slug)
            if target in self.slugs():
                raise SheetError(f"a sheet {target!r} exists already", 409)
            src, dst = self._folder(slug), self._folder(target)
            paths = []
            for name in (SOURCE_FILE, TEXT_FILE):
                file = self.vault.resolve(f"{src}/{name}")
                if file.is_file():
                    write_atomic(self.vault.resolve(f"{dst}/{name}"), file.read_bytes())
                    paths.append(f"{dst}/{name}")
            write_atomic(self.vault.resolve(f"{dst}/{PACKAGE_FILE}"), package_yaml(title))
            paths.append(f"{dst}/{PACKAGE_FILE}")
            meta = {
                "title": title,
                "focus": "",
                "default": False,
                "forked_from": {"slug": slug, "version": origin["latest"]},
                "versions": [],
            }
            paths.append(self._write_meta(target, meta))
        self._commit(paths, f"sheet: {target} forked from {slug}\n")
        return self.get(target)

    def set_default(self, slug: str) -> dict[str, Any]:
        with self._lock:
            self._meta(slug)
            paths = []
            for other in self.slugs():
                meta = self._meta(other)
                if bool(meta.get("default")) != (other == slug):
                    meta["default"] = other == slug
                    paths.append(self._write_meta(other, meta))
        if paths:
            self._commit(paths, f"sheet: {slug} is the default\n")
        return self.get(slug)
