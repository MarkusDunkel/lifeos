"""The file store: binary files (PDFs) that must never reach the vault's git history.

The vault holds text only. Certificates, the PDFs of sent applications and the published
versions of project sheets live in a directory beside it (``LIFEOS_FILES_ROOT``), which is
not a git repository. Paths are checked like vault paths; the vault refers to a stored file
by its path relative to the store.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lifeos.core.vault import Vault

CERTIFICATES_DIR = "certificates"
APPLICATIONS_DIR = "applications"
SHEETS_DIR = "project-sheets"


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
