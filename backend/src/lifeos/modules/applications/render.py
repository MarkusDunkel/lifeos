"""Turn a draft into the cover letter and CV PDFs with Typst.

Templates and the font (XCharter, a free Bitstream Charter) ship with the app in
``lifeos/templates/typst``; system fonts are ignored so the result is the same on every
machine. The photo is copied next to the template for the compile run.

The CV is spread evenly over its pages: every vertical gap in the template is scaled by
``spread``, and the code raises it as far as the page count allows, so the last page is
filled instead of ending with empty space. It never goes beyond :data:`MAX_SPREAD`: a short
CV keeps its natural gaps and ends early on its last page rather than with gaps so wide that
the pages fall apart.
"""

from __future__ import annotations

import io
import json
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from lifeos.modules.applications.model import SECTIONS, Draft, long_date, resolve_cv
from lifeos.modules.applications.profile import Profile

TEMPLATES = Path(__file__).resolve().parents[2] / "templates" / "typst"
FONTS = TEMPLATES / "fonts"
MAX_PAGES = {"letter": 1, "cv": 2}
MAX_SPREAD = 1.5  # at most one and a half times the normal gaps
SPREAD_STEPS = 6  # bisection steps: precise to about 1 %
IMAGE_PPI = 80  # page images for the reviewer: readable, small
MIN_FILL = 0.5  # a second CV page is filled at least this far down
LONELY_WORDS = 2  # a text whose last line holds at most this many words breaks badly
LONELY_CHARS = 24  # ... and at most this many characters
LONG_LINE = 50  # the line before it is a full one: the text did wrap
NEXT_LINE = 16.0  # pt: the next line of the same text is at most this far below


class RenderError(Exception):
    pass


@dataclass
class Rendered:
    letter: bytes
    cv: bytes
    pages: dict[str, int]
    spread: float = 1.0
    images: dict[str, list[bytes]] = field(default_factory=dict)  # PNG per page
    fill: float = 1.0  # how far down the CV's last page its text goes (see last_page_fill)
    lonely: list[str] = field(default_factory=list)  # see lonely_ends


def _pages(pdf: bytes) -> int:
    return len(PdfReader(io.BytesIO(pdf)).pages)


def last_page_fill(pdf: bytes) -> float:
    """How far down the last page the text goes, as a share of the page height: 0 for an
    empty page, about 0.94 for a full one (the bottom margin stays white)."""
    page = PdfReader(io.BytesIO(pdf)).pages[-1]
    box = page.mediabox
    lows: list[float] = []

    def visit(text: str, cm: list[float], tm: list[float], *_: Any) -> None:
        if text.strip():  # the baseline of this piece of text, in page coordinates
            lows.append(tm[4] * cm[1] + tm[5] * cm[3] + cm[5])

    page.extract_text(visitor_text=visit)
    if not lows:
        return 0.0
    share = (float(box.top) - min(lows)) / float(box.height)
    return round(min(1.0, max(0.0, share)), 3)


def _rows(page: Any) -> dict[float, list[tuple[float, str]]]:
    """The text of a page by baseline: each piece with its x position."""
    rows: dict[float, list[tuple[float, str]]] = {}

    def visit(text: str, cm: list[float], tm: list[float], *_: Any) -> None:
        if text.strip():
            y = round(tm[4] * cm[1] + tm[5] * cm[3] + cm[5], 1)
            x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
            rows.setdefault(y, []).append((x, text))

    page.extract_text(visitor_text=visit)
    return rows


def lonely_ends(pdf: bytes) -> list[str]:
    """Texts whose last line holds only one or two words, like a headline that wraps for
    one word: each as the end of the full line before it and the lonely words."""
    found: list[str] = []
    for page in PdfReader(io.BytesIO(pdf)).pages:
        rows = _rows(page)
        lines = [(y, "".join(t for _, t in sorted(rows[y])).strip())
                 for y in sorted(rows, reverse=True)]  # fmt: skip
        for (above_y, above), (y, line) in zip(lines, lines[1:], strict=False):
            if (any(c.isalnum() for c in line)  # a bullet sign is no text of its own
                    and len(line.split()) <= LONELY_WORDS and len(line) <= LONELY_CHARS
                    and len(above) >= LONG_LINE and above_y - y <= NEXT_LINE):  # fmt: skip
                tail = " ".join(above.split()[-4:])
                found.append(f"…{tail} / {line}")
    return found


def render(
    draft: Draft, profile: Profile, on: date | None = None, images: bool = False
) -> Rendered:
    import typst  # imported lazily: only needed where PDFs are made

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in ("cv.typ", "letter.typ"):
            shutil.copy(TEMPLATES / name, root / name)
        photo = None
        if profile.photo is not None:
            photo = "photo" + profile.photo.suffix.lower()
            shutil.copy(profile.photo, root / photo)
        data = {
            "personal": profile.personal.model_dump(),
            "photo": photo,
            "lang": draft.language,
            "cv_title": SECTIONS[draft.language]["cv"],
            "date": long_date(on or date.today(), draft.language),
            "letter": draft.letter.model_dump(),
            "cv": resolve_cv(draft.cv, profile.master, draft.language),
        }
        payload = json.dumps(data, ensure_ascii=False)

        def compile_(kind: str, spread: float = 1.0, fmt: str = "pdf") -> bytes | list[bytes]:
            try:
                return typst.compile(
                    str(root / f"{kind}.typ"),
                    root=str(root),
                    font_paths=[str(FONTS)],
                    ignore_system_fonts=True,
                    sys_inputs={"data": payload, "spread": f"{spread:.4f}"},
                    format=fmt,
                    **({"ppi": IMAGE_PPI} if fmt == "png" else {}),
                )
            except Exception as exc:  # typst raises its own error types
                detail = getattr(exc, "diagnostic", None) or exc
                raise RenderError(f"{kind}: Typst failed: {detail}") from exc

        pdfs: dict[str, bytes] = {kind: compile_(kind) for kind in ("letter", "cv")}
        pages = {kind: _pages(pdf) for kind, pdf in pdfs.items()}
        too_long = [
            f"{'cover letter' if k == 'letter' else 'CV'} has {n} pages (max. {MAX_PAGES[k]})"
            for k, n in pages.items()
            if n > MAX_PAGES[k]
        ]
        if too_long:
            raise RenderError("; ".join(too_long))

        spread = 1.0
        if draft.cv.layout.fill_pages:
            low, high = 1.0, MAX_SPREAD
            for _ in range(SPREAD_STEPS):
                mid = (low + high) / 2
                if _pages(compile_("cv", mid)) == pages["cv"]:
                    low = mid
                else:
                    high = mid
            if low > 1.0:
                spread = low
                pdfs["cv"] = compile_("cv", spread)
        out = Rendered(pdfs["letter"], pdfs["cv"], pages, spread)
        out.fill = last_page_fill(out.cv)
        out.lonely = lonely_ends(out.cv)
        if images:

            def pngs(kind: str, spread: float = 1.0) -> list[bytes]:
                result = compile_(kind, spread, fmt="png")
                return result if isinstance(result, list) else [result]  # one page: bytes

            out.images = {"letter": pngs("letter"), "cv": pngs("cv", spread)}
        return out
