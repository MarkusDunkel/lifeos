"""Compile a project sheet (one Typst file) to its PDF, with the fonts of the app."""

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import Path

from pypdf import PdfReader

from lifeos.core.vault import Vault
from lifeos.modules.applications.render import FONTS

MAX_PAGES = 1


class SheetRenderError(Exception):
    pass


def render_sheet(source: Path) -> bytes:
    import typst  # imported lazily: only needed where PDFs are made

    try:
        pdf = typst.compile(str(source), font_paths=[str(FONTS)], ignore_system_fonts=True)
    except Exception as exc:  # typst raises its own error types
        detail = getattr(exc, "diagnostic", None) or exc
        raise SheetRenderError(f"Typst failed: {detail}") from exc
    pages = len(PdfReader(io.BytesIO(pdf)).pages)
    if pages > MAX_PAGES:
        raise SheetRenderError(f"the sheet has {pages} pages (max. {MAX_PAGES})")
    return pdf


def sheet_generators() -> dict[str, Callable[[Vault, Path], bytes]]:
    """The view of a sheet's review package: its working copy as a PDF."""
    return {"project-sheet": lambda _vault, source: render_sheet(source)}
