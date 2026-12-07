"""Reading media files: pictures and scanned PDFs by a model, voice messages by Whisper,
documents by the text extraction.

``MediaReader.read`` returns a :class:`Reading` for one file. It raises
:class:`Unavailable` when the tool for that kind of file cannot be used right now (no
model set up, subscription limit, Whisper not installed): the file is then simply tried
again later, without counting as a failure.
"""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from lifeos.core.extract import ExtractError, supported, to_markdown

log = logging.getLogger("lifeos.media")

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
AUDIO_SUFFIXES = {".ogg", ".opus", ".oga", ".m4a", ".mp3", ".aac", ".amr", ".wav", ".flac"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".3gp", ".mkv", ".webm"}
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PDF_BYTES = 30 * 1024 * 1024

IMAGE_SYSTEM = """You read one picture that was shared in a study group chat, so that its \
content can be found and used later without opening the picture.

- `text`: every legible piece of text in the picture, word for word, as Markdown. Keep the \
structure: headings, lists, tables as Markdown tables, formulas as LaTeX in `$…$`. Mark \
words you cannot read as `[unleserlich]`. Do not translate, do not summarise, do not add \
anything that is not in the picture. Empty when the picture has no text.
- `description`: one to three sentences on what the picture shows and what it is about \
(for a chat screenshot: who says what; for a diagram: what it explains).
- `kind`: slide (lecture slide), board (blackboard or whiteboard), handwriting (handwritten \
notes), screenshot, document (photo or scan of a printed page), photo (anything else \
photographed), other."""

PDF_SYSTEM = """You read a scanned document that was shared in a study group chat and has no \
text layer. Return its complete content as Markdown in `markdown`: every page under a \
`## Page N` heading, text word for word, tables as Markdown tables, formulas as LaTeX in \
`$…$`, figures as one line in italics saying what they show. Mark words you cannot read as \
`[unleserlich]`. Do not translate and do not summarise."""


class Unavailable(Exception):  # noqa: N818 - a signal, not an error
    """The tool for this kind of file cannot be used right now; try the file again later."""


class ImageReading(BaseModel):
    kind: Literal["slide", "board", "handwriting", "screenshot", "document", "photo", "other"]
    text: str = Field(default="", description="All legible text, word for word, as Markdown")
    description: str = Field(description="One to three sentences: what the picture shows")


class DocumentReading(BaseModel):
    markdown: str


@dataclass
class Reading:
    status: str  # ok | error | skipped
    kind: str  # image | audio | document | video
    text: str = ""  # text in the picture, transcript or the document as Markdown
    description: str = ""
    label: str = ""  # kind of picture, see ImageReading.kind
    error: str = ""
    model_calls: int = 0


class Looker(Protocol):
    def image(self, data: bytes) -> ImageReading: ...

    def pdf(self, data: bytes) -> str: ...


class ModelLooker:
    """Pictures and scanned PDFs read by a model (``lifeos.agents.llm.Llm``)."""

    def __init__(self, llm: Any, effort: str = "low", language: str = "", rules: str = "") -> None:
        self.llm = llm
        self.effort = effort
        extra = ""
        if language:
            extra += f"\n\nWrite `description` in {language}."
        if rules.strip():
            extra += f"\n\nRules of the owner:\n{rules.strip()}"
        self.extra = extra

    def image(self, data: bytes) -> ImageReading:
        reading, _ = self.llm.parse(
            IMAGE_SYSTEM + self.extra, "Read this picture.", ImageReading, self.effort,
            images=[data],
        )  # fmt: skip
        return reading

    def pdf(self, data: bytes) -> str:
        reading, _ = self.llm.parse(
            PDF_SYSTEM, "Read this document.", DocumentReading, self.effort, documents=[data]
        )
        return reading.markdown


class Whisper:
    """Speech to text on the CPU with faster-whisper (optional dependency ``voice``)."""

    def __init__(self, model: str, cache_dir: Path) -> None:
        self.model_name = model
        self.cache_dir = cache_dir
        self._model: Any = None

    @staticmethod
    def installed() -> bool:
        return importlib.util.find_spec("faster_whisper") is not None

    def __call__(self, path: Path) -> str:
        if self._model is None:
            from faster_whisper import WhisperModel

            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self._model = WhisperModel(
                self.model_name,
                device="cpu",
                compute_type="int8",
                download_root=str(self.cache_dir),
            )
        segments, _ = self._model.transcribe(str(path), vad_filter=True, beam_size=5)
        return " ".join(s.text.strip() for s in segments).strip()

    def close(self) -> None:
        self._model = None  # frees the model's memory after a run


def kind_of(filename: str, mime: str = "") -> str:
    """image | audio | video | document, from the MIME type and the file ending."""
    suffix = PurePosixPath(filename).suffix.lower()
    main = mime.split("/", 1)[0].strip().lower()
    if suffix in IMAGE_SUFFIXES or (main == "image" and suffix not in (".heic", ".svg")):
        return "image"
    if suffix in AUDIO_SUFFIXES or main == "audio":
        return "audio"
    if suffix in VIDEO_SUFFIXES or main == "video":
        return "video"
    return "document"


class MediaReader:
    def __init__(
        self,
        looker: Looker | None = None,
        transcribe: Callable[[Path], str] | None = None,
        no_looker: str = "no model is set up for pictures",
        no_transcriber: str = "speech recognition is not installed",
        later: tuple[type[Exception], ...] = (),
    ) -> None:
        """``later`` names the looker's exceptions that mean "not now" (for a model: the
        subscription limit). The caller passes them in, so this module stays free of the
        packages above the core; they are turned into :class:`Unavailable`."""
        self.looker = looker
        self.transcribe = transcribe
        self.no_looker = no_looker
        self.no_transcriber = no_transcriber
        self.later = later

    def close(self) -> None:
        close = getattr(self.transcribe, "close", None)
        if close:
            close()

    def _look(self, call: Callable[[], Any]) -> Any:
        try:
            return call()
        except self.later as exc:  # e.g. the subscription limit: later
            raise Unavailable(str(exc)) from exc

    def read(self, path: Path, filename: str = "", mime: str = "") -> Reading:
        """Read one stored file. ``filename`` is the sender's name of it (for its type)."""
        name = filename or path.name
        if not PurePosixPath(name).suffix:
            name += path.suffix
        kind = kind_of(name, mime)
        try:
            if kind == "image":
                return self._image(path)
            if kind == "audio":
                return self._audio(path)
            if kind == "document":
                return self._document(path, name)
        except Unavailable:
            raise
        except Exception as exc:  # one unreadable file must not stop the others
            log.warning("reading %s failed: %s", path.name, exc)
            return Reading("error", kind, error=f"{type(exc).__name__}: {exc}"[:300])
        return Reading("skipped", kind)

    def _image(self, path: Path) -> Reading:
        if self.looker is None:
            raise Unavailable(self.no_looker)
        if path.stat().st_size > MAX_IMAGE_BYTES:
            return Reading("skipped", "image", error="picture too large")
        data = path.read_bytes()
        looker = self.looker
        seen = self._look(lambda: looker.image(data))
        return Reading(
            "ok", "image", text=seen.text.strip(), description=seen.description.strip(),
            label=seen.kind, model_calls=1,
        )  # fmt: skip

    def _audio(self, path: Path) -> Reading:
        if self.transcribe is None:
            raise Unavailable(self.no_transcriber)
        return Reading("ok", "audio", text=self.transcribe(path))

    def _document(self, path: Path, name: str) -> Reading:
        if not supported(name):
            return Reading("skipped", "document")
        data = path.read_bytes()
        try:
            extracted = to_markdown(name, data)
        except ExtractError as exc:
            return Reading("error", "document", error=str(exc))
        if not extracted.empty:
            return Reading("ok", "document", text=extracted.body.strip())
        if not name.lower().endswith(".pdf"):
            return Reading("ok", "document", text="")
        # a scan without a text layer: the model reads the pages
        if self.looker is None:
            raise Unavailable(self.no_looker)
        if len(data) > MAX_PDF_BYTES:
            return Reading("skipped", "document", error="scanned PDF too large")
        looker = self.looker
        text = self._look(lambda: looker.pdf(data))
        return Reading("ok", "document", text=text.strip(), label="scan", model_calls=1)
