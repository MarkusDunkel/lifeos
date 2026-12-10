"""Review packages: list, read, show the rendered view, and feedback rounds on documents.

Feedback uses the same md4h rounds as workspace reports (``workspaces/rounds.py``), on the
document's ``source``. Generated views (``pdf-generated``) come from registered generators
and are cached in memory by the content of their input; nothing is written to the vault.
Freezing stores them as files: in the file store when the caller names a folder there
(applications do), otherwise beside the source.
"""

from __future__ import annotations

import hashlib
import re
import threading
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

import yaml

from lifeos.agents.comments import Texts
from lifeos.core.files import FileStore
from lifeos.core.vault import FEEDBACK, READY, Vault, VaultPathError, write_atomic
from lifeos.modules.reviews import handoff
from lifeos.modules.reviews.package import PACKAGE_FILE, Document, Package, parse_package
from lifeos.modules.workspaces.feedback import Region, Scope, parse
from lifeos.modules.workspaces.rounds import FeedbackError, FeedbackRounds, sha256_of

Generator = Callable[[Vault, Path], bytes]  # (vault, input file) -> PDF
Committer = Callable[[list[str], str], None]  # (vault paths, message), e.g. in the background
TICKET_RE = re.compile(r"^([\w.-]+/[\w.-]+)#(\d+)$")
CACHE_SIZE = 16


class ViewError(Exception):
    """A view cannot be produced (HTTP 422)."""


def application_generators() -> dict[str, Generator]:
    """PDF views of applications: the letter and the CV made from ``draft.json``."""

    def make(kind: str) -> Generator:
        def generate(vault: Vault, input_path: Path) -> bytes:
            from lifeos.modules.applications.model import Draft
            from lifeos.modules.applications.profile import application_address, load_profile
            from lifeos.modules.applications.render import render

            draft = Draft.model_validate_json(input_path.read_text(encoding="utf-8"))
            address = application_address(vault, vault.relative(input_path.parent))
            rendered = render(draft, load_profile(vault, address))
            return rendered.letter if kind == "letter" else rendered.cv

        def also(vault: Vault, input_path: Path) -> list[Path]:
            from lifeos.modules.applications.profile import MASTER_FILE, PERSONAL_FILE

            return [input_path.parent / "Application.md", vault.resolve(PERSONAL_FILE),
                    vault.resolve(MASTER_FILE)]  # fmt: skip

        generate.also = also  # type: ignore[attr-defined]
        return generate

    return {"application-letter": make("letter"), "application-cv": make("cv")}


def application_editors() -> dict[str, Any]:
    """Who can change the text behind a generated view, by generator (``DraftEditor``)."""
    from lifeos.modules.applications.review import DraftEditor

    return {"application-letter": DraftEditor("letter"), "application-cv": DraftEditor("cv")}


def default_generators() -> dict[str, Generator]:
    from lifeos.modules.sheets.render import sheet_generators

    return application_generators() | sheet_generators()


def _utc(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


class ReviewService:
    def __init__(
        self,
        vault: Vault,
        rounds: FeedbackRounds | None = None,
        generators: dict[str, Generator] | None = None,
        github: Callable[[], Any] | None = None,
        committer: Committer | None = None,
        public_url: str = "",
        files: FileStore | None = None,
        editors: dict[str, Any] | None = None,
    ) -> None:
        self.vault = vault
        self.github = github  # a GitHub client factory; None without a token
        self.committer = committer
        self.public_url = public_url.rstrip("/")
        self.feedback = rounds or FeedbackRounds(vault)
        self.generators = generators if generators is not None else default_generators()
        self.files = files
        self.editors = editors if editors is not None else application_editors()
        self._cache: OrderedDict[tuple[str, str], bytes] = OrderedDict()
        self._lock = threading.Lock()
        self._edit_lock = threading.Lock()

    # -- packages ---------------------------------------------------------------------

    def _package(self, path: str) -> tuple[Package, Path]:
        path = path.strip("/")
        if not (path == READY or path.startswith(f"{READY}/")):
            raise VaultPathError(f"review packages live below {READY}/: {path}")
        folder = self.vault.resolve(path)
        file = folder / PACKAGE_FILE
        if not file.is_file():
            raise FileNotFoundError(f"{path}/{PACKAGE_FILE}")
        return parse_package(file.read_text(encoding="utf-8"), path), folder

    def load(self, path: str) -> Package:
        return self._package(path)[0]

    def _document(self, path: str, doc: int) -> tuple[Package, Document, Path]:
        package, folder = self._package(path)
        if not 0 <= doc < len(package.documents):
            raise FileNotFoundError(f"document {doc} of {path}")
        return package, package.documents[doc], folder

    def _inside(self, folder: Path, inner: str) -> Path:
        return self.vault.resolve(inner, zone=self.vault.relative(folder))

    def list(self) -> list[dict[str, Any]]:
        root = self.vault.resolve(READY)
        out = []
        for file in root.rglob(PACKAGE_FILE):
            rel_parts = file.relative_to(self.vault.root).parts
            if any(part.startswith(".") for part in rel_parts):
                continue
            path = "/".join(rel_parts[:-1])
            try:
                package = parse_package(file.read_text(encoding="utf-8"), path)
            except (OSError, ValueError) as exc:
                out.append({"path": path, "title": path, "error": str(exc),
                            "modified": _utc(file.stat().st_mtime), "documents": 0})  # fmt: skip
                continue
            out.append({
                "path": path,
                "title": package.title,
                "ticket": package.ticket,
                "frozen": package.frozen,
                "documents": len(package.documents),
                "modified": _utc(file.stat().st_mtime),
            })  # fmt: skip
        out.sort(key=lambda p: p["modified"], reverse=True)
        return out

    def package(self, path: str) -> dict[str, Any]:
        package, folder = self._package(path)
        documents = []
        for i, d in enumerate(package.documents):
            source = self._inside(folder, d.source)
            exists = source.is_file()
            content = source.read_text(encoding="utf-8", errors="replace") if exists else ""
            sha = sha256_of(source) if exists else ""
            rel = package.rel(d.source)
            blocks: list[dict[str, Any]] = []
            if exists and not package.frozen:
                blocks = self._blocks(d, folder, content)
            made_from = self._inside(folder, d.view.input) if d.view.input else None
            documents.append({
                "index": i,
                "label": d.label,
                "source": rel,
                "exists": exists,
                "content": content,
                "sha256": sha,
                "view": d.view.type,
                "blocks": blocks,  # the texts that can be edited here, by source lines
                # what a generated view is made from: the page offers a fresh view when it changes
                "input_sha256": sha256_of(made_from)
                if made_from is not None and made_from.is_file() else "",
                "rounds": [r.__dict__ for r in self.feedback.rounds(rel, sha)] if exists else [],
            })  # fmt: skip
        return {"path": package.path, "title": package.title, "ticket": package.ticket,
                "frozen": package.frozen, "documents": documents}  # fmt: skip

    # -- editing the text behind a generated view ---------------------------------------------

    def _editor(self, d: Document, folder: Path) -> tuple[Any, Path] | None:
        if d.view.type != "pdf-generated" or d.view.input is None:
            return None
        editor = self.editors.get(d.view.generator or "")
        source = self._inside(folder, d.view.input)
        return (editor, source) if editor is not None and source.is_file() else None

    def _blocks(self, d: Document, folder: Path, content: str) -> list[dict[str, Any]]:
        """The editable blocks of a document.

        None when the document on disk is not what its input says now (e.g. the master CV
        changed since the agent wrote it): the lines would point at the wrong text.
        """
        found = self._editor(d, folder)
        if found is None:
            return []
        editor, source = found
        try:
            found_text: tuple[str, list[dict[str, Any]]] = editor.document(self.vault, source)
            text, blocks = found_text
        except Exception:  # an unreadable draft or master: the page still shows the text
            return []
        if text != content.replace("\r\n", "\n"):
            return []
        return blocks

    def edit(self, path: str, doc: int, field: str, text: str, *, note: str | None = None,
             base: str | None = None, exact: bool = False) -> dict[str, Any]:  # fmt: skip
        """Change one text of a document's input and record the change as feedback.

        The input (``draft.json``) gets the new text and the documents made from it are
        written again; the open feedback draft of the document follows and keeps the edit
        as an item (see :meth:`FeedbackRounds.record_edit`). ``base`` is the SHA-256 of the
        input the page showed; a different one means it changed meanwhile.
        """
        from lifeos.modules.applications.review import EditError

        package, d, folder = self._document(path, doc)
        if package.frozen:
            raise FeedbackError("this package was sent and can no longer change")
        found = self._editor(d, folder)
        if found is None:
            raise FeedbackError("the text of this document cannot be edited here", 400)
        editor, source = found
        if not exact:  # one text, one line (an undo restores the old text as it was)
            text = " ".join(text.split())
        rel = self._source(path, doc)
        with self._edit_lock:
            if base and base != sha256_of(source):
                raise FeedbackError("the draft changed meanwhile; reload the page")
            target = self._inside(folder, d.source)
            try:
                before_text, blocks = editor.document(self.vault, source)
                if before_text != target.read_text(encoding="utf-8").replace("\r\n", "\n"):
                    raise FeedbackError("the text is older than its draft; let the agent "
                                        "write it again before editing")  # fmt: skip
                block = next((b for b in blocks if b["field"] == field), None)
                if block is None:
                    raise FeedbackError(f"{field} cannot be edited here", 400)
                if not text:
                    raise FeedbackError("the new text must not be empty", 400)
                if text == block["text"]:
                    return {"changed": False, "round": None}
                data, new_input = editor.change(source, field, text)
                # every document made from this input, as it reads afterwards
                writes: list[tuple[Path, str]] = [(source, new_input)]
                new_end = block["end"]
                for other in package.documents:
                    made = self._editor(other, folder)
                    if made is None or made[1] != source:
                        continue
                    markdown, new_blocks = made[0].document(self.vault, source, data)
                    file = self._inside(folder, other.source)
                    if other.source == d.source:
                        new_end = next(b["end"] for b in new_blocks if b["field"] == field)
                    old = file.read_text(encoding="utf-8") if file.is_file() else ""
                    if markdown != old.replace("\r\n", "\n"):
                        writes.append((file, markdown))
            except EditError as exc:
                raise FeedbackError(str(exc), 400) from exc

            def rewrite() -> None:
                for file, content in writes:
                    write_atomic(file, content)

            result: dict[str, Any] = self.feedback.record_edit(
                rel, field=field, before=block["text"], after=text, start_line=block["start"],
                end_line=block["end"], new_end_line=new_end, rewrite=rewrite, note=note,
            )  # fmt: skip
        if self.committer:
            paths = [self.vault.relative(file) for file, _ in writes]
            paths.append(self.feedback.feedback_rel(rel, result["round"]))
            self.committer(paths, f"review: edited {d.label} – {package.title}")
        return {"changed": True, "round": result}

    # -- the rendered view --------------------------------------------------------------

    def view(self, path: str, doc: int) -> bytes:
        """The PDF of a ``pdf`` or ``pdf-generated`` view."""
        _, d, folder = self._document(path, doc)
        if d.view.type == "pdf":
            assert d.view.file is not None
            if d.view.store == "files":
                if self.files is None:
                    raise ViewError("this PDF lives in the file store, which is not set up")
                file = self.files.resolve(d.view.file)
            else:
                file = self._inside(folder, d.view.file)
            if not file.is_file():
                raise FileNotFoundError(d.view.file)
            return file.read_bytes()
        if d.view.type != "pdf-generated":
            raise ViewError(f"the view of this document is {d.view.type!r}, not a PDF")
        assert d.view.input is not None and d.view.generator is not None
        generator = self.generators.get(d.view.generator)
        if generator is None:
            raise ViewError(f"no generator {d.view.generator!r}")
        source = self._inside(folder, d.view.input)
        if not source.is_file():
            raise FileNotFoundError(d.view.input)
        key = self._view_key(d, folder)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        try:
            pdf = generator(self.vault, source)
        except Exception as exc:  # show why, instead of a broken viewer
            raise ViewError(f"{d.view.generator}: {exc}") from exc
        with self._lock:
            self._cache[key] = pdf
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return pdf

    def _view_key(self, d: Document, folder: Path) -> tuple[str, str]:
        """What a generated view is made of: its input and the files the generator names
        (``also``), as one SHA-256. Empty when it cannot be made."""
        generator = self.generators.get(d.view.generator or "")
        source = self._inside(folder, d.view.input or "")
        if generator is None or not d.view.input or not source.is_file():
            return (d.view.generator or "", "")
        digest = hashlib.sha256(source.read_bytes())
        for other in getattr(generator, "also", lambda *_: [])(self.vault, source):
            digest.update(other.read_bytes() if other.is_file() else b"-")
        return (d.view.generator or "", digest.hexdigest())

    # -- freezing: the generated views become files ----------------------------------------

    def freeze(self, path: str, day: str, into: str | None = None) -> list[str]:
        """Store every generated view as a PDF and record the date.

        ``Anschreiben.md`` with a generated view gets ``Anschreiben.pdf``: in the folder
        ``into`` of the file store (the vault then holds no PDF), or beside its source when
        no folder is named. ``review.yaml`` then points at that file (view ``pdf``) and says
        ``frozen: <day>``. Returns the written vault paths; empty if the package was frozen
        before. Nothing is written when a view cannot be generated.
        """
        if into is not None and self.files is None:
            raise ViewError("the file store is not set up")
        package, folder = self._package(path)
        if package.frozen:
            return []
        pdfs: list[tuple[int, str, bytes]] = []
        for i, d in enumerate(package.documents):
            if d.view.type == "pdf-generated":
                name = PurePosixPath(d.source).with_suffix(".pdf").as_posix()
                pdfs.append((i, name, self.view(path, i)))  # all first: no half-frozen package
        file = folder / PACKAGE_FILE
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
        written = []
        for i, name, pdf in pdfs:
            if into is not None and self.files is not None:
                stored = f"{into.strip('/')}/{name}"
                write_atomic(self.files.resolve(stored), pdf)
                data["documents"][i]["view"] = {"type": "pdf", "store": "files", "file": stored}
                continue
            write_atomic(self._inside(folder, name), pdf)
            data["documents"][i]["view"] = {"type": "pdf", "file": name}
            written.append(package.rel(name))
        data["frozen"] = day
        write_atomic(file, yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
        return [*written, package.rel(PACKAGE_FILE)]

    # -- feedback rounds on a document ----------------------------------------------------

    def _source(self, path: str, doc: int) -> str:
        package, d, folder = self._document(path, doc)
        if not self._inside(folder, d.source).is_file():
            raise FileNotFoundError(d.source)
        rel = package.rel(d.source)
        if rel.startswith(FEEDBACK):
            raise FeedbackError("feedback files cannot be reviewed", 400)
        return rel

    def round(self, path: str, doc: int, round_id: str) -> dict:
        return self.feedback.round(self._source(path, doc), round_id)

    def start(self, path: str, doc: int) -> dict:
        return self.feedback.start(self._source(path, doc))

    def add_item(self, path: str, doc: int, round_id: str, *, start_line: int, end_line: int,
                 scope: Scope, feedback: str, quote: str | None = None,
                 region: Region | None = None) -> dict:  # fmt: skip
        if scope == "rendered-region":
            _, d, _ = self._document(path, doc)
            if d.view.type not in ("pdf", "pdf-generated"):
                raise FeedbackError("areas can only be marked in a PDF view", 400)
        return self.feedback.add_item(self._source(path, doc), round_id, start_line=start_line,
                                      end_line=end_line, scope=scope, feedback=feedback,
                                      quote=quote, region=region)  # fmt: skip

    def update_item(self, path: str, doc: int, round_id: str, item_id: str, text: str) -> dict:
        return self.feedback.update_item(self._source(path, doc), round_id, item_id, text)

    def delete_item(self, path: str, doc: int, round_id: str, item_id: str) -> dict[str, Any]:
        """Delete a comment; deleting an edit takes the change back (undo)."""
        source = self._source(path, doc)
        current = self.feedback.round(source, round_id)
        items: list[dict[str, Any]] = current["items"]
        item = next((i for i in items if i["id"] == item_id), None)
        if item is not None and item["scope"] == "edit" and current["editable"]:
            result = self.edit(path, doc, item["field"], item["quote"], exact=True)
            return result["round"] or self.feedback.round(source, round_id)
        return self.feedback.delete_item(source, round_id, item_id)

    def seal(self, path: str, doc: int, round_id: str) -> dict:
        return self.feedback.seal(self._source(path, doc), round_id)

    def discard(self, path: str, doc: int, round_id: str) -> None:
        self.feedback.discard(self._source(path, doc), round_id)

    # -- send feedback to the ticket --------------------------------------------------------

    def pending(self, package: Package) -> list[handoff.SentRound]:
        """The open LifeOS drafts with comments, one per source file at most."""
        out: list[handoff.SentRound] = []
        for d in package.documents:
            rel = package.rel(d.source)
            if not self.vault.resolve(rel).is_file() or any(s.source == rel for s in out):
                continue
            for info in self.feedback.rounds(rel):
                if info.editable and info.items:
                    text = self.feedback.round_file(rel, info.round).read_text(encoding="utf-8")
                    out.append(handoff.SentRound(d.label, rel, parse(text)))
                    break
        return out

    def send(self, path: str) -> dict[str, Any]:
        """Post the open comments of all documents to the ticket, then seal their rounds.

        The ticket is not moved: the owner moves it back to the agent when it should rework.
        The comment is posted first, so a failure leaves the drafts open for another try.
        """
        package, _ = self._package(path)
        match = TICKET_RE.match(package.ticket or "")
        if not match:
            raise FeedbackError("this package names no ticket (owner/repo#number)", 400)
        if self.github is None:
            raise FeedbackError("GitHub is not configured (LIFEOS_GITHUB_TOKEN)", 503)
        rounds = self.pending(package)
        if not rounds:
            raise FeedbackError("there are no comments to send", 400)

        url = f"{self.public_url}/reviews/{quote(package.path)}" if self.public_url else None
        refs = [{"label": s.label, "source": s.source, "round": s.round.round} for s in rounds]
        body = "\n".join([handoff.marker(package.path, refs),
                          handoff.summary(Texts.load(self.vault), rounds, url)])  # fmt: skip
        gh = self.github()
        issue = gh.issue(match.group(1), int(match.group(2)))
        gh.add_comment(issue["id"], body)

        paths = []
        for s in rounds:
            self.feedback.seal(s.source, s.round.round)
            paths.append(self.feedback.feedback_rel(s.source, s.round.round))
        if self.committer:
            self.committer(paths, f"review: feedback on {package.title} ({package.ticket})")
        return {
            "ticket": package.ticket,
            "url": issue.get("url"),
            "comments": sum(len(s.round.items) for s in rounds),
            "rounds": refs,
        }
