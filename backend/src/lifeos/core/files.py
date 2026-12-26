"""The file store: binary files (PDFs) that must never reach the vault's git history.

The vault holds text only. Certificates, the PDFs of sent applications, the published
versions of project sheets and the referral letters of the employment service live in a
directory beside it (``LIFEOS_FILES_ROOT``), which is not a git repository. Paths are checked
like vault paths; the vault refers to a stored file by its path relative to the store.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import StreamObject

from lifeos.core.vault import Vault

CERTIFICATES_DIR = "certificates"
APPLICATIONS_DIR = "applications"
SHEETS_DIR = "project-sheets"
AMS_DIR = "ams"  # the referral letters of the employment service, as they were uploaded
SCAN_QUALITY = 75  # JPEG quality of recompressed scans: no visible loss at full resolution
SCAN_GAIN = 0.8  # a scan is replaced only when it shrinks to this share or below


def pdf_pages(data: bytes) -> int:
    """How many pages an uploaded PDF has; 0 when ``data`` is not a PDF one can open."""
    if not data.startswith(b"%PDF"):
        return 0
    try:
        return len(PdfReader(io.BytesIO(data)).pages)
    except Exception:  # pypdf raises several types on broken files
        return 0


def _smaller_jpeg(image: StreamObject) -> bytes | None:
    """The scan with the same pixels at ``SCAN_QUALITY``; ``None`` when it stays as it is."""
    if image.get("/Subtype") != "/Image" or image.get("/Filter") not in (
        "/DCTDecode",
        ["/DCTDecode"],
    ):
        return None
    if any(key in image for key in ("/SMask", "/Mask", "/Decode", "/DecodeParms")):
        return None
    old: bytes = image._data  # pyright: ignore[reportPrivateUsage]  # the JPEG file itself
    with Image.open(io.BytesIO(old)) as picture:
        if picture.mode not in ("RGB", "L"):
            return None
        out = io.BytesIO()
        picture.save(out, "JPEG", quality=SCAN_QUALITY, optimize=True, progressive=True)
    new = out.getvalue()
    return new if len(new) <= len(old) * SCAN_GAIN else None


def compress_scans(data: bytes) -> bytes:
    """The PDF with its scanned pages saved smaller, at full resolution and in colour.

    Scanners store pages at nearly the highest JPEG quality, which makes a file too large
    for the upload limits of job portals. Text, and pictures that would gain little, stay
    untouched; when anything goes wrong the PDF comes back as it was.
    """
    try:
        writer = PdfWriter(clone_from=io.BytesIO(data))
        changed = False
        for page in writer.pages:
            resources: Any = page.get("/Resources")
            objects: Any = resources.get_object().get("/XObject") if resources else None
            for ref in objects.get_object().values() if objects else ():
                image: Any = ref.get_object()
                new = _smaller_jpeg(image)
                if new is not None:
                    image._data = new
                    changed = True
        if not changed:
            return data
        out = io.BytesIO()
        writer.write(out)
        result = out.getvalue()
    except Exception:  # pypdf and Pillow raise several types on unusual files
        return data
    return result if len(result) < len(data) and pdf_pages(result) == pdf_pages(data) else data


@dataclass(frozen=True)
class FileStore:
    root: Path

    @classmethod
    def open(cls, root: Path) -> FileStore:
        root.mkdir(parents=True, exist_ok=True)
        return cls(root.resolve(strict=True))

    def resolve(self, rel: str) -> Path:
        """``rel`` (POSIX-style, relative) inside the store; rejects ``..``, symlinks etc."""
        return Vault(self.root).resolve(rel)

    def relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()
