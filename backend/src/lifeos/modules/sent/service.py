"""Sent applications: what went out, kept as a record and offered as a download.

When an application is sent, ``sent.yaml`` in its folder records the facts (company,
position, contact, date) and the documents: the frozen letter and CV, the version of the
project sheet and the certificates of that day. The PDFs live in the file store, never in
the vault. The download puts them into a ZIP with one folder, split into files by one of
the modes (see ``MODES``). The mode belongs to the application (``download:`` in
``sent.yaml``): it is the form the company's portal asks for.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any, cast

import yaml
from pypdf import PdfReader, PdfWriter

from lifeos.core.extract.text import front_matter
from lifeos.core.files import APPLICATIONS_DIR as STORE_APPLICATIONS
from lifeos.core.files import CERTIFICATES_DIR, FileStore, compress_scans, pdf_pages
from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.applications.facts import Fact, read_facts
from lifeos.modules.applications.profile import (
    APPLICATIONS_DIR,
    ASSIGNED_STAGES,
    PERSONAL_FILE,
)

SENT_FILE = "sent.yaml"
CERTIFICATES = f"{CERTIFICATES_DIR}/Zeugnisse.pdf"  # the current file, replaced by an upload
CERTIFICATES_ORIGINAL = f"{CERTIFICATES_DIR}/Zeugnisse.original.pdf"  # as it was uploaded
MAX_UPLOAD = 40 * 1024 * 1024
DEFAULT_MODE = "bundle"
# What the download contains, per mode: (name of a file, its parts in order).
MODES: dict[str, list[tuple[str, tuple[str, ...]]]] = {
    # the application in one PDF, the certificates in a second one
    "bundle": [("application", ("letter", "cv", "sheet")), ("certificates", ("certificates",))],
    # like bundle, but the CV as a PDF of its own
    "bundle_cv": [("application", ("letter", "sheet")), ("cv", ("cv",)),
                  ("certificates", ("certificates",))],
    # the CV as a PDF of its own, everything else in one
    "cv_application": [("cv", ("cv",)), ("application", ("letter", "sheet", "certificates"))],
    # everything in one PDF
    "single": [("application", ("letter", "cv", "sheet", "certificates"))],
    # every document as its own PDF
    "separate": [("letter", ("letter",)), ("cv", ("cv",)), ("sheet", ("sheet",)),
                 ("certificates", ("certificates",))],
}  # fmt: skip
NAMES = {
    "de": {"application": "Bewerbung", "letter": "Anschreiben", "cv": "Lebenslauf",
           "sheet": "Projektblatt", "certificates": "Zeugnisse"},
    "en": {"application": "Application", "letter": "Cover Letter", "cv": "CV",
           "sheet": "Project Sheet", "certificates": "Certificates"},
}  # fmt: skip
CONTACT_RE = re.compile(r"^\s*(z\.\s*Hd\.?|zu\s+Handen|Attn\.?:?|Attention:?|c/o)\s+", re.I)


class SentError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def application_store(folder: str) -> str:
    """The folder of an application in the file store (same name as in the vault)."""
    return f"{STORE_APPLICATIONS}/{PurePosixPath(folder).name}"


def contact_of(recipient: list[str]) -> str:
    """The contact person among the address lines ("z. Hd. Frau Kreuzer"), or ""."""
    for line in recipient:
        if CONTACT_RE.match(line):
            return CONTACT_RE.sub("", line).strip()
    return ""


def addressed_to(vault: Vault, record: dict[str, Any]) -> dict[str, Any]:
    """Where the owner applies and to whom the letter went, each with its source: the letter
    as it was sent, checked against what research had found. Where the owner changed a line by
    hand, the source does not vouch for it (status ``owner``)."""
    recipient = [str(line) for line in cast("list[Any]", record.get("recipient") or [])]
    facts = read_facts(vault, record["folder"])
    person = facts.contact.line if facts else ""
    lines = [i for i in recipient if i != person and not CONTACT_RE.match(i)]
    out: dict[str, Any] = {
        "apply": None,
        "address": {"text": ", ".join(lines), "status": "", "source": "", "note": ""},
        "contact": {"text": str(record.get("contact") or ""), "status": "", "source": "",
                    "note": ""},
    }  # fmt: skip
    if facts is None:
        return out

    def shown(fact: Fact, same: bool) -> dict[str, str]:
        if not same:
            return {"status": "owner", "source": "", "note": ""}
        return {"status": fact.status, "source": fact.source, "note": fact.note}

    out["apply"] = {"url": facts.apply.url, "status": facts.apply.status,
                    "note": facts.apply.note}  # fmt: skip
    if lines:
        found = facts.address.status != "not_found"
        out["address"] |= shown(facts.address, not found or lines == facts.address.lines)
    if person and person in recipient:
        out["contact"] |= {"text": facts.contact.name} | shown(facts.contact, True)
    elif out["contact"]["text"]:
        out["contact"] |= shown(facts.contact, facts.contact.status == "not_found")
    return out


def freeze_certificates(files: FileStore, day: str) -> dict[str, str] | None:
    """Keep today's certificates under their content hash; ``None`` if there are none."""
    current = files.resolve(CERTIFICATES)
    if not current.is_file():
        return None
    data = current.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    folder = files.resolve(f"{CERTIFICATES_DIR}/sent")
    existing = sorted(folder.glob(f"*-{sha[:8]}.pdf")) if folder.is_dir() else []
    if existing:  # the same file went out before: one copy is enough
        return {"file": files.relative(existing[0]), "sha": sha}
    rel = f"{CERTIFICATES_DIR}/sent/{day}-{sha[:8]}.pdf"
    write_atomic(files.resolve(rel), data)
    return {"file": rel, "sha": sha}


def build_record(
    vault: Vault,
    folder: str,
    day: str,
    documents: dict[str, Any],
    ticket: str | None = None,
) -> dict[str, Any]:
    """The content of ``sent.yaml``: facts from the folder's files plus ``documents``."""

    def text(name: str) -> str:
        path = vault.resolve(f"{folder}/{name}")
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    application = front_matter(text("Application.md"))
    posting = front_matter(text("Posting.md"))
    try:
        draft = json.loads(text("draft.json") or "{}")
    except ValueError:
        draft = {}
    letter = draft.get("letter") or {}
    recipient = [str(line) for line in letter.get("recipient") or []]
    record = {
        "sent": day,
        "company": application.get("company") or posting.get("company") or "",
        "position": application.get("position") or posting.get("position") or "",
        "place": posting.get("place") or "",
        "contact": contact_of(recipient),
        "salutation": str(letter.get("salutation") or "").rstrip(",").strip(),
        "recipient": recipient,
        "language": draft.get("language") or "de",
        "ticket": ticket or application.get("ticket") or "",
        "posting_url": posting.get("source") or "",
        "documents": documents,
    }
    return {k: v for k, v in record.items() if v not in ("", [], None)}


def read_records(vault: Vault) -> list[dict[str, Any]]:
    """Every ``sent.yaml`` below the applications folder, the newest first."""
    root = vault.resolve(APPLICATIONS_DIR)
    out = []
    # sent applications lie in ``Sent/``; until they are moved there, wherever they are
    found: set[Any] = set()
    if root.is_dir():
        found = {
            *root.glob(f"*/{SENT_FILE}"),
            *root.glob(f"*/*/{SENT_FILE}"),
            # the tree of the assigned applications
            *vault.resolve(ASSIGNED_STAGES[1]).glob(f"*/{SENT_FILE}"),
        }
    for file in sorted(found):
        try:
            data = yaml.safe_load(file.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(data, dict):
            folder = vault.relative(file.parent)
            out.append({**data, "folder": folder, "name": file.parent.name})
    out.sort(key=lambda r: (str(r.get("sent", "")), r["name"]), reverse=True)
    return out


def used_sheets(vault: Vault) -> dict[tuple[str, int], list[dict[str, Any]]]:
    """The sent applications per (sheet, version)."""
    use: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for record in read_records(vault):
        sheet = (record.get("documents") or {}).get("sheet")
        if isinstance(sheet, dict) and sheet.get("slug") and sheet.get("version"):
            use.setdefault((str(sheet["slug"]), int(sheet["version"])), []).append({
                "name": record["name"],
                "company": record.get("company", ""),
                "sent": str(record.get("sent", "")),
            })  # fmt: skip
    return use


def merge(pdfs: list[bytes]) -> bytes:
    if len(pdfs) == 1:
        return pdfs[0]
    writer = PdfWriter()
    for pdf in pdfs:
        writer.append(PdfReader(io.BytesIO(pdf)))
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def mode_of(record: dict[str, Any]) -> str:
    mode = str(record.get("download") or "")
    return mode if mode in MODES else DEFAULT_MODE


class SentService:
    def __init__(
        self,
        vault: Vault,
        files: FileStore,
        committer: Callable[[list[str], str], None] | None = None,
    ) -> None:
        self.vault = vault
        self.files = files
        self.committer = committer

    # -- certificates -------------------------------------------------------------------

    def certificates(self) -> dict[str, Any]:
        path = self.files.resolve(CERTIFICATES)
        if not path.is_file():
            return {"present": False}
        data = path.read_bytes()
        return {
            "present": True,
            "pages": len(PdfReader(io.BytesIO(data)).pages),
            "bytes": len(data),
            "sha": hashlib.sha256(data).hexdigest(),
            "modified": int(path.stat().st_mtime),
        }

    def certificates_pdf(self) -> bytes:
        path = self.files.resolve(CERTIFICATES)
        if not path.is_file():
            raise SentError("no certificates stored yet", 404)
        return path.read_bytes()

    def set_certificates(self, data: bytes) -> dict[str, Any]:
        if len(data) > MAX_UPLOAD:
            raise SentError("the file is too large", 413)
        if not pdf_pages(data):
            raise SentError("this is not a PDF file", 422)
        # portals often take 2 MB at most: scans are stored smaller, the upload is kept beside
        write_atomic(self.files.resolve(CERTIFICATES_ORIGINAL), data)
        write_atomic(self.files.resolve(CERTIFICATES), compress_scans(data))
        return self.certificates()

    # -- the list -----------------------------------------------------------------------

    def _name(self) -> str:
        path = self.vault.resolve(PERSONAL_FILE)
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            return ""
        return str(data.get("name") or "").strip()

    def _parts(self, record: dict[str, Any]) -> dict[str, str]:
        """The stored file of every part that exists: part -> path in the file store."""
        documents = record.get("documents") or {}
        paths: dict[str, str] = {}
        for part in ("letter", "cv", "sheet", "certificates"):
            value = documents.get(part)
            rel = value.get("file") if isinstance(value, dict) else value
            if rel and self.files.resolve(str(rel)).is_file():
                paths[part] = str(rel)
        if "certificates" not in documents and self.files.resolve(CERTIFICATES).is_file():
            paths["certificates"] = CERTIFICATES  # none were kept: today's file instead
        return paths

    def list(self) -> dict[str, Any]:
        items = []
        for record in read_records(self.vault):
            parts = self._parts(record)
            documents = record.get("documents") or {}
            sheet = documents.get("sheet") if isinstance(documents.get("sheet"), dict) else None
            items.append({
                "folder": record["folder"],
                "name": record["name"],
                "sent": str(record.get("sent", "")),
                "company": record.get("company", ""),
                "position": record.get("position", ""),
                "place": record.get("place", ""),
                "contact": record.get("contact", ""),
                "salutation": record.get("salutation", ""),
                "language": record.get("language", "de"),
                "ticket": record.get("ticket", ""),
                "posting_url": record.get("posting_url", ""),
                "sheet": {"slug": sheet["slug"], "version": sheet["version"]} if sheet else None,
                "parts": sorted(parts),
                "to": addressed_to(self.vault, record),
                "mode": mode_of(record),
                # no certificates were kept when it was sent: the download adds today's
                "certificates_current": parts.get("certificates") == CERTIFICATES,
            })  # fmt: skip
        return {"items": items, "certificates": self.certificates(), "modes": list(MODES)}

    # -- the download -------------------------------------------------------------------

    def _record(self, folder: str) -> dict[str, Any]:
        record = next((r for r in read_records(self.vault) if r["folder"] == folder), None)
        if record is None:
            raise SentError("this application was not sent", 404)
        return record

    def set_mode(self, folder: str, mode: str) -> dict[str, Any]:
        """Remember how this application's download is split (``download:`` in ``sent.yaml``)."""
        if mode not in MODES:
            raise SentError(f"unknown mode {mode!r} (one of {', '.join(MODES)})")
        record = self._record(folder)
        rel = f"{record['folder']}/{SENT_FILE}"
        path = self.vault.resolve(rel)
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        if mode_of(data) != mode or "download" not in data:
            data["download"] = mode
            write_atomic(path, yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
            if self.committer:
                self.committer([rel], f"application: download as {mode} – {record['name']}\n")
        return {"folder": record["folder"], "mode": mode}

    def download(self, folder: str, mode: str | None = None) -> tuple[str, bytes]:
        """``(file name, ZIP)``: one folder with the PDFs of the application.

        Split by the application's own mode, or by ``mode`` when one is given.
        """
        record = self._record(folder)
        mode = mode or mode_of(record)
        if mode not in MODES:
            raise SentError(f"unknown mode {mode!r} (one of {', '.join(MODES)})")
        parts = {p: self.files.resolve(rel).read_bytes() for p, rel in self._parts(record).items()}
        if "letter" not in parts and "cv" not in parts:
            raise SentError("the PDFs of this application are not in the file store", 404)
        names = NAMES.get(str(record.get("language")), NAMES["de"])
        owner = self._name()
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
            for file, wanted in MODES[mode]:
                pdfs = [parts[p] for p in wanted if p in parts]
                if not pdfs:
                    continue
                label = names[file]
                name = f"{owner} – {label}.pdf" if owner else f"{label}.pdf"
                archive.writestr(f"{record['name']}/{name}", merge(pdfs))
        return f"{record['name']}.zip", out.getvalue()
