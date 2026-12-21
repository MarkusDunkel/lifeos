"""Candidates: the two versions of an application the owner chooses between.

Every application is written by two pairs (:mod:`lifeos.modules.applications.pairs`). Each
leaves a candidate in the application's folder::

    candidates/<n>/draft.json          what the pair's writer made (a ``Draft``)
    candidates/<n>/final.json          what its editor made of it
    candidates/<n>/draft-letter.md …   both as text, for people and for the pair learning
    candidates/<n>/edited.json         the owner's working copy, kept when he switches away
    choice.yaml                        which pair is which candidate, and what the owner said

The owner reads them blind: which pair wrote which candidate is drawn by lot and shown only
after he chose. He reads the first one more closely, so the lot is balanced: among every four
comparisons each pair is the first one twice.
First he says of each writer's draft how far it is him (a mark from 1 to 5,
not a comparison: a draft is material for the editor, and a rough one may be the right one).
Then he chooses one final version, clearly or closely, with a reason if he likes. The chosen
one becomes the application's documents (``draft.json`` and the texts beside it), and from
there on everything works as before: he edits, comments, sends. He can change his choice
until the application is sent; what he edited stays with its candidate.

How an application ended (invited, rejected, no answer) is kept in ``Application.md``.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, date, datetime
from difflib import SequenceMatcher
from typing import Any, cast
from zoneinfo import ZoneInfo

import yaml

from lifeos.agents.comments import Texts, marker
from lifeos.core.extract.text import dump_front, front_matter
from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.applications.facts import heads_up
from lifeos.modules.applications.model import Draft, DraftError, Letter, resolve_cv
from lifeos.modules.applications.profile import (
    ASSIGNED_STAGES,
    FIRST_DRAFT_CV,
    FIRST_DRAFT_LETTER,
    MASTER_FILE,
    PERSONAL_FILE,
    STAGES,
    ProfileError,
    application_address,
    is_application_folder,
    is_assigned_folder,
    load_profile,
)
from lifeos.modules.applications.review import cv_markdown, letter_markdown

CANDIDATES_DIR = "candidates"
CHOICE_FILE = "choice.yaml"
DRAFT, FINAL, EDITED = "draft", "final", "edited"
STAGES_OF = (DRAFT, FINAL)  # what the owner compares: the writer's draft, the editor's version
DOCUMENTS = ("letter", "cv")
CLEAR, CLOSE = "clear", "close"
MARGINS = (CLEAR, CLOSE)
INVITED, REJECTED, NO_ANSWER = "invited", "rejected", "no_answer"
OUTCOMES = (INVITED, REJECTED, NO_ANSWER)
LOT_BLOCK = 4  # among so many comparisons each pair is candidate 1 equally often
SILENCE_DAYS = 42  # six weeks without an answer count as no answer
# the files of an application's documents when its review package does not name them
DEFAULT_NAMES = {"draft": "draft.json", "letter_text": "Cover-Letter.md", "cv_text": "CV.md"}
CACHE_SIZE = 16

# not the name of the agent that writes applications: its comments mark what it has read
CHOICE_MARKER = "application-choice"

log = logging.getLogger("lifeos.applications.candidates")

Committer = Callable[[list[str], str], Any]


class CandidateError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# -- files ----------------------------------------------------------------------------------


def candidate_rel(folder: str, key: str, name: str) -> str:
    return f"{folder}/{CANDIDATES_DIR}/{key}/{name}"


def read_choice(vault: Vault, folder: str) -> dict[str, Any]:
    """``choice.yaml`` of an application; empty when it has none."""
    try:
        data: Any = yaml.safe_load(vault.resolve(f"{folder}/{CHOICE_FILE}").read_text("utf-8"))
    except (OSError, yaml.YAMLError):
        return {}
    return cast("dict[str, Any]", data) if isinstance(data, dict) else {}


def write_choice(vault: Vault, folder: str, data: dict[str, Any]) -> str:
    rel = f"{folder}/{CHOICE_FILE}"
    write_atomic(vault.resolve(rel), yaml.safe_dump(data, allow_unicode=True, sort_keys=False))
    return rel


def planned(choice: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The candidates a choice file names, by key."""
    found: Any = choice.get("candidates")
    if not isinstance(found, dict):
        return {}
    return {str(k): cast("dict[str, Any]", v) for k, v in cast("dict[Any, Any]", found).items()
            if isinstance(v, dict)}  # fmt: skip


def read_draft(vault: Vault, folder: str, key: str, stage: str) -> Draft | None:
    path = vault.resolve(candidate_rel(folder, key, f"{stage}.json"))
    try:
        return Draft.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def store(vault: Vault, folder: str, key: str, stage: str, draft: Draft, master: Any) -> list[str]:
    """Keep one stage of a candidate: as data and as text. Returns the paths written."""
    paths = [candidate_rel(folder, key, f"{stage}.json"),
             candidate_rel(folder, key, f"{stage}-letter.md"),
             candidate_rel(folder, key, f"{stage}-cv.md")]  # fmt: skip
    write_atomic(vault.resolve(paths[0]), draft.model_dump_json(indent=1) + "\n")
    write_atomic(vault.resolve(paths[1]), letter_markdown(draft))
    try:
        cv = cv_markdown(resolve_cv(draft.cv, master, draft.language))
    except DraftError:  # the checks reported it; the choice of entries is still readable
        cv = draft.cv.model_dump_json(indent=1) + "\n"
    write_atomic(vault.resolve(paths[2]), cv)
    return paths


REVIEW_FILE = "review.md"  # per candidate: the reviewer's points and the writer's answers


def store_review(vault: Vault, folder: str, key: str, invite: Any, judgement: str,
                 points: list[dict[str, Any]], answers: list[dict[str, Any]],
                 cut: list[str] | None = None) -> str:  # fmt: skip
    """Keep what the reviewer said about a candidate's draft and how its writer answered."""
    said = {int(a["point"]): a for a in answers if "point" in a}
    lines = ["# Review", "", f"Would invite the draft: {invite or '–'} of 5", "", judgement]
    if points:
        lines += ["", "## Points and answers", ""]
    for i, p in enumerate(points, 1):
        lines.append(f"{i}. {p.get('point', '')} Why: {p.get('why', '')}")
        a = said.get(i)
        if a:
            lines.append(f"   → {'taken' if a.get('taken') else 'declined'}: {a.get('why', '')}")
    if cut:
        lines += ["", "## Cut without a point", "", *(f"- {c}" for c in cut)]
    rel = candidate_rel(folder, key, REVIEW_FILE)
    write_atomic(vault.resolve(rel), "\n".join(lines).rstrip() + "\n")
    return rel


def kept_share(draft: Letter, final: Letter) -> float:
    """How much of the writer's draft letter is still in the final one: the share of its
    words, in order. The step the review caused, from draft to final version."""
    before = " ".join(draft.paragraphs).split()
    after = " ".join(final.paragraphs).split()
    if not before:
        return 1.0
    matcher = SequenceMatcher(None, before, after, autojunk=False)
    return round(sum(b.size for b in matcher.get_matching_blocks()) / len(before), 2)


def package_names(vault: Vault, folder: str) -> dict[str, str]:
    """The files of the application's documents, as its review package names them."""
    from lifeos.modules.reviews.package import PACKAGE_FILE, parse_package

    names = dict(DEFAULT_NAMES)
    try:
        text = vault.resolve(f"{folder}/{PACKAGE_FILE}").read_text(encoding="utf-8")
        package = parse_package(text, folder)
    except (OSError, ValueError):
        return names
    for document in package.documents:
        view = document.view
        if view.generator == "application-letter" and view.input:
            names |= {"letter_text": document.source, "draft": view.input}
        elif view.generator == "application-cv" and view.input:
            names["cv_text"] = document.source
    return names


def update_summary(vault: Vault, folder: str, values: dict[str, Any]) -> str | None:
    """Set keys in the front matter of ``Application.md`` (None removes one). Returns the
    path when the file changed."""
    rel = f"{folder}/Application.md"
    path = vault.resolve(rel)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    front = front_matter(text)
    body = text[text.find("\n---\n", 4) + 5 :] if front else "\n" + text
    after = {k: v for k, v in (front | values).items() if v is not None}
    if after == front:
        return None
    write_atomic(path, dump_front(after) + body)
    return rel


def adopt(vault: Vault, folder: str, key: str, names: dict[str, str] | None = None) -> list[str]:
    """Make a candidate the application's documents: its working copy if the owner edited it
    before, else its final version. The first draft beside them is the final version as the
    pair made it. Returns the paths written."""
    names = names or package_names(vault, folder)
    final = read_draft(vault, folder, key, FINAL)
    draft = read_draft(vault, folder, key, EDITED) or final
    if draft is None or final is None:
        raise CandidateError(f"candidate {key} has no final version", 404)
    try:
        master = load_profile(vault, application_address(vault, folder)).master
        texts = {
            names["letter_text"]: letter_markdown(draft),
            names["cv_text"]: cv_markdown(resolve_cv(draft.cv, master, draft.language)),
            FIRST_DRAFT_LETTER: letter_markdown(final),
            FIRST_DRAFT_CV: cv_markdown(resolve_cv(final.cv, master, final.language)),
        }
    except (ProfileError, DraftError) as exc:
        raise CandidateError(f"candidate {key} cannot be shown: {exc}", 422) from exc
    texts[names["draft"]] = draft.model_dump_json(indent=1) + "\n"
    for name, text in texts.items():
        write_atomic(vault.resolve(f"{folder}/{name}"), text)
    return [f"{folder}/{name}" for name in texts]


# -- the outcome ------------------------------------------------------------------------------


def outcome_of(vault: Vault, folder: str, today: date | None = None) -> dict[str, Any]:
    """How the application ended: what the owner or the board said, or, six weeks after it
    was sent without a word, no answer (``assumed``)."""
    from lifeos.modules.sent.service import SENT_FILE

    try:
        summary = front_matter(vault.resolve(f"{folder}/Application.md").read_text("utf-8"))
    except OSError:
        summary = {}
    sent = ""
    try:
        record: Any = yaml.safe_load(vault.resolve(f"{folder}/{SENT_FILE}").read_text("utf-8"))
        sent = str(cast("dict[str, Any]", record).get("sent") or "") if isinstance(record, dict) \
            else ""  # fmt: skip
    except (OSError, yaml.YAMLError):
        pass
    said = str(summary.get("outcome") or "")
    out: dict[str, Any] = {"outcome": said if said in OUTCOMES else None,
                           "at": str(summary.get("outcome_at") or "") or None,
                           "sent": sent or None, "assumed": False}  # fmt: skip
    if out["outcome"] is None and sent:
        try:
            waited = ((today or date.today()) - date.fromisoformat(sent[:10])).days
        except ValueError:
            waited = 0
        if waited >= SILENCE_DAYS:
            out |= {"outcome": NO_ANSWER, "assumed": True}
    return out


def set_outcome(vault: Vault, folder: str, outcome: str | None, day: str) -> str | None:
    """Record how the application ended (None takes it back). Returns the path written."""
    if outcome is not None and outcome not in OUTCOMES:
        raise CandidateError(f"an outcome is one of {', '.join(OUTCOMES)}")
    return update_summary(vault, folder, {"outcome": outcome,
                                          "outcome_at": day if outcome else None})  # fmt: skip


# -- every choice of the vault, for the pair learning ---------------------------------------------


def votes(vault: Vault, today: date | None = None) -> list[dict[str, Any]]:
    """Every application that has candidates, oldest first: who wrote which, what the owner
    said, and how it ended. ``counts``: two candidates stood side by side and he chose."""
    out: list[dict[str, Any]] = []
    for stage in (*STAGES, *ASSIGNED_STAGES):
        root = vault.resolve(stage)
        if not root.is_dir():
            continue
        for path in sorted(p for p in root.iterdir() if (p / CHOICE_FILE).is_file()):
            folder = f"{stage}/{path.name}"
            choice = read_choice(vault, folder)
            candidates = planned(choice)
            chosen = str(choice.get("chosen") or "")
            if not candidates:
                continue
            out.append({
                "folder": folder,
                "created": str(choice.get("created") or ""),
                "assigned": is_assigned_folder(folder),
                "fit": choice.get("fit") if isinstance(choice.get("fit"), dict) else None,
                "counts": bool(choice.get("counts")) and chosen in candidates
                and len(candidates) > 1,
                "compared": bool(choice.get("counts")),  # side by side, chosen or not
                "candidates": candidates,
                "ratings": choice.get("ratings") or {},
                "chosen": chosen or None,
                "margin": choice.get("margin"),
                "reason": str(choice.get("reason") or ""),
                "chosen_at": str(choice.get("chosen_at") or ""),
                "outcome": outcome_of(vault, folder, today),
            })  # fmt: skip
    return sorted(out, key=lambda v: (v["chosen_at"] or v["created"], v["folder"]))


def lots_left(vault: Vault, pairs: tuple[str, str], but: str = "") -> tuple[int, int]:
    """How many lots each of the two pairs still has for candidate 1, the one read first.

    Every ``LOT_BLOCK`` comparisons share a bag with as many lots of one pair as of the other.
    What is gone is counted from the choice files, so nothing else has to be kept, and a
    comparison that was removed is evened out by the next lots. ``but``: the folder the lot
    is drawn for."""
    first = {key: 0 for key in pairs}
    for vote in votes(vault):
        by_key = {k: str(c.get("pair")) for k, c in vote["candidates"].items()}
        if vote["compared"] and vote["folder"] != but and set(by_key) == {"1", "2"} \
                and set(by_key.values()) == set(pairs):  # fmt: skip
            first[by_key["1"]] += 1
    each = (sum(first.values()) // LOT_BLOCK + 1) * (LOT_BLOCK // 2)
    one, two = (max(0, each - first[key]) for key in pairs)
    return one, two


# -- what the review page does ------------------------------------------------------------------


class Candidates:
    """The candidates of one application for the review page: show, mark, choose."""

    def __init__(self, vault: Vault, committer: Committer | None = None,
                 timezone: str = "UTC", sheets: Any = None,
                 on_choice: Callable[[int, str], None] | None = None) -> None:  # fmt: skip
        self.vault, self.committer, self.sheets = vault, committer, sheets
        # tells the ticket what the owner has to know about the candidate he chose
        self.on_choice = on_choice
        self.tz = ZoneInfo(timezone)
        self._lock = threading.Lock()
        self._cache: OrderedDict[str, Any] = OrderedDict()

    def _folder(self, folder: str) -> str:
        folder = folder.strip("/")
        if (
            not is_application_folder(folder)
            or not self.vault.resolve(f"{folder}/Application.md").is_file()
        ):
            raise CandidateError("not an application folder", 404)
        return folder

    def _sent(self, folder: str) -> bool:
        from lifeos.modules.sent.service import SENT_FILE

        return self.vault.resolve(f"{folder}/{SENT_FILE}").is_file()

    def _now(self) -> str:
        return datetime.now(UTC).isoformat(timespec="seconds")

    def _commit(self, paths: list[str], message: str) -> None:
        if self.committer and paths:
            self.committer(paths, message)

    def state(self, folder: str) -> dict[str, Any]:
        """What the page shows. Which pair wrote which candidate, and what its editor
        thought of the draft, is told only after the owner chose."""
        folder = self._folder(folder)
        choice = read_choice(self.vault, folder)
        candidates = planned(choice)
        chosen = str(choice.get("chosen") or "") or None
        ratings: dict[str, Any] = choice.get("ratings") or {}
        rows: list[dict[str, Any]] = []
        for key, info in candidates.items():
            row: dict[str, Any] = {
                "key": key,
                "draft": self.vault.resolve(candidate_rel(folder, key, "draft.json")).is_file(),
                "final": self.vault.resolve(candidate_rel(folder, key, "final.json")).is_file(),
                "sheet": info.get("sheet"),
                "rating": ratings.get(key),
                "edited": self.vault.resolve(candidate_rel(folder, key, "edited.json")).is_file(),
            }
            if chosen:
                row |= {"pair": info.get("pair"), "version": info.get("version"),
                        "label": info.get("label"), "invite": info.get("invite"),
                        "kept": info.get("kept"), "summary": info.get("summary")}  # fmt: skip
            rows.append(row)
        usable = [r for r in rows if r["final"]]
        return {
            "folder": folder,
            "candidates": rows,
            "compare": len(usable) > 1,
            # the final versions open when every draft that can be read has its mark
            "rated": all(r["rating"] for r in usable if r["draft"]),
            "chosen": chosen,
            "margin": choice.get("margin"),
            "reason": str(choice.get("reason") or ""),
            "counts": bool(choice.get("counts")),
            "sent": self._sent(folder),
            "assigned": is_assigned_folder(folder),
            "outcome": outcome_of(self.vault, folder),
        }

    def view(self, folder: str, key: str, stage: str, document: str) -> bytes:
        """One document of a candidate as a PDF, as it would go out."""
        from lifeos.modules.applications.render import RenderError, render

        folder = self._folder(folder)
        if stage not in STAGES_OF or document not in DOCUMENTS:
            raise CandidateError("no such view", 404)
        path = self.vault.resolve(candidate_rel(folder, key, f"{stage}.json"))
        if key not in planned(read_choice(self.vault, folder)) or not path.is_file():
            raise CandidateError(f"candidate {key} has no {stage}", 404)
        digest = hashlib.sha256(path.read_bytes())
        for other in (f"{folder}/Application.md", PERSONAL_FILE, MASTER_FILE):
            file = self.vault.resolve(other)
            digest.update(file.read_bytes() if file.is_file() else b"-")
        cache_key = digest.hexdigest()
        with self._lock:
            if cache_key in self._cache:
                self._cache.move_to_end(cache_key)
                return getattr(self._cache[cache_key], document)
        try:
            draft = Draft.model_validate_json(path.read_text(encoding="utf-8"))
            profile = load_profile(self.vault, application_address(self.vault, folder))
            rendered = render(draft, profile)
        except (ValueError, ProfileError, DraftError, RenderError) as exc:
            raise CandidateError(f"candidate {key} cannot be shown: {exc}", 422) from exc
        with self._lock:
            self._cache[cache_key] = rendered
            while len(self._cache) > CACHE_SIZE:
                self._cache.popitem(last=False)
        return getattr(rendered, document)

    def rate(self, folder: str, key: str, score: int, note: str = "") -> dict[str, Any]:
        """The owner's mark for a writer's draft: how far it is him, 1 to 5."""
        folder = self._folder(folder)
        if not 1 <= score <= 5:
            raise CandidateError("the mark is a number from 1 to 5")
        with self._lock:
            choice = read_choice(self.vault, folder)
            if key not in planned(choice):
                raise CandidateError(f"no candidate {key}", 404)
            if self._sent(folder):
                raise CandidateError("this application was sent; its marks are fixed", 409)
            ratings: dict[str, Any] = dict(choice.get("ratings") or {})
            ratings[key] = {"score": score, "note": " ".join(note.split()), "at": self._now()}
            choice["ratings"] = ratings
            rel = write_choice(self.vault, folder, choice)
        self._commit([rel], f"application: draft of candidate {key} marked – {_name(folder)}\n")
        return self.state(folder)

    def choose(self, folder: str, key: str, margin: str, reason: str = "") -> dict[str, Any]:
        """The owner's choice: the candidate becomes the application's documents. Choosing
        again, until the application is sent, switches to the other one; what he edited in
        the one he leaves is kept for the way back."""
        folder = self._folder(folder)
        if margin not in MARGINS:
            raise CandidateError(f"the choice is {' or '.join(MARGINS)}")
        with self._lock:
            choice = read_choice(self.vault, folder)
            candidates = planned(choice)
            if key not in candidates:
                raise CandidateError(f"no candidate {key}", 404)
            if self._sent(folder):
                raise CandidateError("this application was sent; the choice is fixed", 409)
            state = self.state(folder)
            if state["compare"] and not state["rated"]:
                raise CandidateError("mark both writer's drafts first", 409)
            names = package_names(self.vault, folder)
            paths: list[str] = []
            before = str(choice.get("chosen") or "")
            if before and before != key:
                paths += self._leave(folder, before, names)
            if before != key:
                paths += adopt(self.vault, folder, key, names)
                sheet = candidates[key].get("sheet")
                if sheet:  # the pair decided whether the project sheet goes out with it
                    changed = update_summary(self.vault, folder, {"project_sheet": sheet})
                    paths += [changed] if changed else []
            choice |= {"chosen": key, "margin": margin, "reason": reason.strip(),
                       "chosen_at": self._now()}  # fmt: skip
            paths.append(write_choice(self.vault, folder, choice))
        self._commit(paths, f"application: candidate {key} chosen – {_name(folder)}\n")
        if before != key:
            self._tell(choice, key, candidates[key])
        return self.state(folder)

    def _tell(self, choice: dict[str, Any], key: str, info: dict[str, Any]) -> None:
        """A comment on the ticket with what the chosen candidate's writer wants him to know:
        before the choice it would have told the candidates apart. The choice stands without
        it, so a failure is only logged."""
        items = heads_up([str(i) for i in cast("list[Any]", info.get("heads_up") or [])])
        number = choice.get("ticket")
        if self.on_choice is None or not items or not isinstance(number, int):
            return
        try:
            texts = Texts.load(self.vault)
            self.on_choice(number, "\n".join([
                marker(CHOICE_MARKER), texts("report_choice", candidate=key), "",
                texts("report_heads_up"), *(f"- {i}" for i in items)]))  # fmt: skip
        except Exception:
            log.exception("the comment after the choice on ticket %s failed", number)

    def _leave(self, folder: str, key: str, names: dict[str, str]) -> list[str]:
        """The owner switches away from ``key``: keep his working copy with the candidate,
        and drop the open comments on its texts (they are about a text that is gone)."""
        from lifeos.modules.workspaces.rounds import FeedbackError, FeedbackRounds

        paths: list[str] = []
        current = self.vault.resolve(f"{folder}/{names['draft']}")
        if current.is_file():
            rel = candidate_rel(folder, key, "edited.json")
            write_atomic(self.vault.resolve(rel), current.read_text(encoding="utf-8"))
            paths.append(rel)
        rounds = FeedbackRounds(self.vault)
        for name in (names["letter_text"], names["cv_text"]):
            source = f"{folder}/{name}"
            if not self.vault.resolve(source).is_file():
                continue
            for info in rounds.rounds(source):
                if info.state != "draft":
                    continue
                try:
                    rounds.discard(source, info.round)
                    paths.append(rounds.feedback_rel(source, info.round))
                except (FeedbackError, OSError):
                    continue
        return paths

    def outcome(self, folder: str, outcome: str | None) -> dict[str, Any]:
        folder = self._folder(folder)
        day = datetime.now(self.tz).date().isoformat()
        with self._lock:
            rel = set_outcome(self.vault, folder, outcome, day)
        message = f"application: outcome {outcome or 'cleared'} – {_name(folder)}\n"
        self._commit([rel] if rel else [], message)
        return self.state(folder)


def _name(folder: str) -> str:
    return folder.rsplit("/", 1)[-1]
