"""The learning agent: what a sent application teaches every later one.

When a ticket arrives in Sent, the application is frozen and moved to ``Sent/`` (contract C4),
and the contract C5 becomes due. This module fulfils it, in its own worker job, because one
run takes long: an agent with file tools (Claude Code, working in the vault) compares the
first draft, every comment of the owner and the sent documents, reads the whole knowledge
folder and the other applications, and then maintains the knowledge. The knowledge is
context for the writer, not a rulebook: a few principles with their reasons, kept within a
word limit (``max_words``). The agent decides which comment holds beyond its application.

Two modes. Usually it *reworks* the knowledge as it stands. Every ``rederive_every``-th sent
application (and when the contract asks for it with ``rederive``) it writes the knowledge
anew from the sources – every comment of the owner and every sent application – so that
summaries of summaries do not drift away from what he said.

What the agent may change is what its block states under ``access.write``. Everything it
changed elsewhere is taken back and named in the report; git keeps every earlier state of
the knowledge. The run ends with one commit, the file ``Learned.md`` in the application's
folder, a comment on the ticket and a green C5, which closes the application.

The same learning can be done in a session with the owner instead (see
``lifeos.modules.applications.session``): it leaves ``Learned.md`` in the same form, marked
``by: session``, and the documents as they stood at its end. When the ticket then arrives in
Sent and the documents are still those, C5 is fulfilled without the agent. When he changed
them once more, the agent learns only from that difference and adds to the report.

What only the owner can answer goes into ``Open questions.md`` of the applications folder;
the next session asks him.

The block ``learning`` of the control room holds the prompts (``main`` for the agent,
``method`` for what both ways of learning share, ``session`` for the session), the model and
the limits.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, Field, ValidationError

from lifeos.agents.assistant_work import changed_since, git_changes
from lifeos.agents.claude_code import FILE_TOOLS, ClaudeCode, ClaudeCodeError, SubscriptionLimit
from lifeos.agents.comments import marker
from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.applications.profile import (
    APPLICATIONS_DIR,
    KNOWLEDGE_DIR,
    LEARNED_FILE,
    SENT_DIR,
    is_assigned_folder,
)
from lifeos.modules.applications.service import Applications
from lifeos.modules.room.access import knowledge_text, may_write, places_text
from lifeos.modules.room.contracts import ref
from lifeos.modules.room.definitions import BlockDef
from lifeos.modules.room.service import Room

log = logging.getLogger("lifeos.applications.learning")

BLOCK = "learning"
AGENT = "application-learning"  # the marker of its comments and commits
MODEL = "claude-opus-5-5"
EFFORT = "high"
TIMEOUT_MINUTES = 60
MAX_TURNS = 200
MAX_WORDS = 2500  # the whole knowledge folder, in words
REDERIVE_EVERY = 5  # every n-th sent application the knowledge is written anew
REWORK, REDERIVE = "rework", "rederive"
METHOD = "method"  # the prompt of the block that the agent and the session share
BY_AGENT, BY_SESSION = "agent", "session"
SESSION_LETTER, SESSION_CV = "session-letter.md", "session-cv.md"  # as the session left them
OPEN_FILE = f"{APPLICATIONS_DIR}/Open questions.md"  # what only the owner can answer
OPEN_OWNER, OPEN_WRITING = "## For the owner", "## About the writing"
OPEN_HEAD = (
    "# Open questions\n\n"
    "What the learning could not settle without the owner, newest last. The next session on "
    "an application asks him the most important ones and removes what he answered. Written "
    "by LifeOS and by the sessions.\n"
)

Claude = Callable[[int], ClaudeCode]  # a client with this timeout in seconds
Commit = Callable[[list[str], str], Any]
Comment = Callable[[str, str], Any]  # (issue id, body)


class Lesson(BaseModel):
    lesson: str = Field(
        description="the principle and why it matters to the owner, one or two sentences; "
        "for scope `here`: what the comment wanted in this application only"
    )
    scope: Literal["general", "kind", "here"] = Field(
        description="general: every application; kind: this kind of role or company; "
        "here: only this application (then it changed no knowledge file)"
    )
    evidence: str = Field(
        description="what in this application shows it: the comment or the change between "
        "first draft and sent text, in a few words"
    )
    where: str = Field(
        description="the knowledge file and section it went into; empty for scope `here`"
    )
    source: Literal["owner-words", "owner-edit", "choice", "inference"] = Field(
        default="inference",
        description="what carries the lesson: owner-words (he said or wrote it; give his "
        "words in `quote`), owner-edit (he changed the text himself), choice (which candidate "
        "he chose, his marks), inference (your own conclusion: it changes no knowledge and "
        "belongs into `open` as a question to him)",
    )
    quote: str = Field(
        default="", description="for owner-words: his words, verbatim, in his language"
    )


class Learned(BaseModel):
    """What the learning agent reports. The knowledge itself it has changed in the files."""

    summary: str = Field(description="two or three sentences: what this application taught")
    lessons: list[Lesson]
    reworked: list[str] = Field(
        default_factory=list[str],
        description="what you changed in the knowledge beyond adding: merged, moved, "
        "shortened, removed or corrected, each with the file and the reason",
    )
    master_cv: list[str] = Field(
        default_factory=list[str],
        description="facts about the applicant that the master CV lacks or states "
        "differently, as the owner stated them; you do not change the master CV yourself",
    )
    open: list[str] = Field(
        default_factory=list[str],
        description="what only the owner can decide, each as a question he can answer in a "
        "sentence: contradictions between his comments, a conclusion of yours, whether "
        "something holds beyond this application",
    )
    pairs: list[str] = Field(
        default_factory=list[str],
        description="what this application showed about how to write a letter or a CV: for "
        "the pairs, which are not yours; each with what shows it",
    )
    delete: list[str] = Field(
        default_factory=list[str],
        description="files of the knowledge folder to remove (vault paths), e.g. after you "
        "merged them into another file; the code removes them, only inside your places",
    )


class Shortened(BaseModel):
    """The answer to the request to bring the knowledge within its word limit."""

    reworked: list[str] = Field(description="what you shortened, merged or removed, and why")
    delete: list[str] = Field(default_factory=list[str],
                              description="files of the knowledge folder to remove")  # fmt: skip


def knowledge_words(root: Path, folder: str) -> int:
    """The words of every markdown file in the knowledge folder."""
    base = root / folder
    if not base.is_dir():
        return 0
    return sum(len(p.read_text(encoding="utf-8").split()) for p in sorted(base.rglob("*.md")))


def undo(root: Path, rel: str, tracked: bool) -> None:
    """Take one change of the agent back: a tracked file to its committed state, a new file
    away."""
    if tracked:
        subprocess.run(["git", "-C", str(root), "checkout", "--quiet", "HEAD", "--", rel],
                       capture_output=True, check=False)  # fmt: skip
    else:
        (root / rel).unlink(missing_ok=True)


def written(root: Path, uses: list[dict[str, Any]]) -> set[str]:
    """The vault paths the agent's write tools named in this run."""
    out: set[str] = set()
    base = root.resolve()
    for use in uses:
        data: Any = use.get("input")
        if use.get("name") not in ("Edit", "Write") or not isinstance(data, dict):
            continue
        raw = str(cast("dict[str, Any]", data).get("file_path") or "")
        if not raw:
            continue
        path = Path(raw) if Path(raw).is_absolute() else root / raw
        try:
            out.add(path.resolve().relative_to(base).as_posix())
        except ValueError:  # outside the vault: Claude Code refused it anyway
            continue
    return out


def tracked(root: Path, rel: str) -> bool:
    """Is the file known to git (then a change is taken back from the commit)?"""
    proc = subprocess.run(["git", "-C", str(root), "ls-files", "--error-unmatch", "--", rel],
                          capture_output=True, check=False)  # fmt: skip
    return proc.returncode == 0


def front_matter(by: str, mode: str = REWORK, at: str = "") -> str:
    """The head of ``Learned.md``: who learned (``agent`` or ``session``), how and when."""
    at = at or datetime.now(UTC).isoformat(timespec="seconds")
    return f"---\nby: {by}\nmode: {mode}\nat: '{at}'\n---\n"


def split_front(text: str) -> tuple[dict[str, Any], str]:
    """The head of a ``Learned.md`` and its body; reports from before the sessions have none."""
    if not text.startswith("---\n"):
        return {}, text
    head, mark, body = text[4:].partition("\n---\n")
    if not mark:
        return {}, text
    try:
        data: Any = yaml.safe_load(head)
    except yaml.YAMLError:
        return {}, text
    return (cast("dict[str, Any]", data) if isinstance(data, dict) else {}), body.lstrip("\n")


def session_record(vault: Vault, folder: str) -> dict[str, Any] | None:
    """The head of ``Learned.md`` when a session with the owner wrote it, else None."""
    try:
        text = vault.resolve(f"{folder}/{LEARNED_FILE}").read_text(encoding="utf-8")
    except OSError:
        return None
    head, _ = split_front(text)
    return head if head.get("by") == BY_SESSION and not head.get("agent_at") else None


def _same(a: Path, b: Path) -> bool:
    try:
        return (a.read_text(encoding="utf-8").replace("\r\n", "\n").strip()
                == b.read_text(encoding="utf-8").replace("\r\n", "\n").strip())  # fmt: skip
    except OSError:
        return False


def unchanged_since_session(vault: Vault, folder: str, names: dict[str, str]) -> bool:
    """Are letter and CV still what the session left (``session-letter.md``,
    ``session-cv.md``)? ``names`` as in ``candidates.package_names``."""
    base = vault.resolve(folder)
    return (_same(base / names["letter_text"], base / SESSION_LETTER)
            and _same(base / names["cv_text"], base / SESSION_CV))  # fmt: skip


def add_open(vault: Vault, name: str, questions: list[str], writing: list[str]) -> str | None:
    """Append to ``Open questions.md`` what only the owner can answer (``questions``) and what
    an application showed about the writing (``writing``), each with the application it comes
    from. Returns the vault path when something was added."""
    questions = [" ".join(q.split()) for q in questions if q.strip()]
    writing = [" ".join(q.split()) for q in writing if q.strip()]
    if not questions and not writing:
        return None
    path = vault.resolve(OPEN_FILE)
    try:
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    except OSError:
        text = ""
    if OPEN_OWNER not in text or OPEN_WRITING not in text:
        text = text.rstrip("\n") + "\n\n" if text.strip() else OPEN_HEAD + "\n"
        text += f"{OPEN_OWNER}\n\n{OPEN_WRITING}\n"
    head, _, rest = text.partition(OPEN_OWNER)
    owner, _, about = rest.partition(OPEN_WRITING)

    def more(section: str, items: list[str]) -> str:
        lines = [x for x in section.strip("\n").split("\n") if x.strip()]
        lines += [f"- ({name}) {item}" for item in items]
        return "\n\n" + "\n".join(lines) + "\n\n" if lines else "\n\n"

    text = (head + OPEN_OWNER + more(owner, questions)
            + OPEN_WRITING + more(about, writing)).rstrip("\n") + "\n"  # fmt: skip
    write_atomic(path, text)
    return OPEN_FILE


def learned_markdown(name: str, result: Learned, changed: list[str], refused: list[str],
                     mode: str = REWORK, words: str = "", by: str = BY_AGENT,
                     title: str = "") -> str:  # fmt: skip
    """The report ``Learned.md``, the same for the agent and for a session. ``title`` replaces
    the first heading (a report added to an earlier one)."""
    scopes = {"general": "every application", "kind": "this kind of role",
              "here": "only this application"}  # fmt: skip
    sources = {"owner-words": "his words", "owner-edit": "his edit", "choice": "his choice",
               "inference": "a conclusion, not his word"}  # fmt: skip
    lines = [title or f"# Learned from {name}", "", result.summary.strip(), ""]
    if by == BY_SESSION:
        lines += ["Learned in a session with the owner.", ""]
    if mode == REDERIVE:
        lines += ["The knowledge was written anew from every sent application and every "
                  "comment of the owner this time.", ""]  # fmt: skip
    if words:
        lines += [words, ""]
    lines += ["## Lessons", ""]
    for item in result.lessons:
        where = f" → `{item.where}`" if item.where.strip() else ""
        lines += [f"- **{scopes[item.scope]}:** {item.lesson.strip()}{where}",
                  f"  - Source: {sources[item.source]}"
                  + (f": “{' '.join(item.quote.split())}”" if item.quote.strip() else ""),
                  f"  - Evidence: {item.evidence.strip()}"]  # fmt: skip
    if not result.lessons:
        lines.append("- none: the knowledge already said what this application shows")
    for title, items in (
        ("Knowledge reworked", result.reworked),
        ("Files changed", [f"`{c}`" for c in changed]),
        ("For the master CV (not changed by the agent)", result.master_cv),
        ("For the owner to decide", result.open),
        ("About the writing (for the pairs)", result.pairs),
        ("Changes outside the agent's places, taken back", [f"`{r}`" for r in refused]),
    ):
        if items:
            lines += ["", f"## {title}", "", *(f"- {i}" for i in items)]
    return "\n".join(lines) + "\n"


class Learning:
    """Runs the learning agent for the applications whose C5 is due."""

    def __init__(self, vault: Vault, room: Room, applications: Applications, claude: Claude,
                 commit: Commit | None = None, comment: Comment | None = None) -> None:  # fmt: skip
        self.vault, self.room, self.applications = vault, room, applications
        self.claude, self.commit, self.comment = claude, commit, comment

    def run_due(self) -> list[str]:
        """One round: the oldest waiting application. Returns what happened, as events."""
        if self.room.definitions.block(BLOCK) is None:
            return []
        due = self.room.learning_due()
        if not due:
            return []
        ticket = due[0].ticket
        try:
            ask = bool(due[0].fields.get(REDERIVE))
            return [f"#{ticket} learning: {self.learn(ticket, rederive=ask)}"]
        except Exception as exc:  # the contract says what broke; the job goes on
            log.exception("learning from the application of ticket %s failed", ticket)
            fields = dict(due[0].fields)
            self.room.learned(ticket, fields, error=f"{type(exc).__name__}: {exc}")
            return [f"#{ticket} learning failed: {type(exc).__name__}: {exc}"]

    def mode(self, block: BlockDef, asked: bool) -> str:
        """Rederive every n-th sent application, or when asked; otherwise rework."""
        if asked:
            return REDERIVE
        every = int(block.setting("rederive_every", REDERIVE_EVERY))
        if every <= 0:
            return REWORK
        sent = self.vault.resolve(SENT_DIR)
        folders = list(sent.iterdir()) if sent.is_dir() else []
        done = sum(1 for p in folders if (p / LEARNED_FILE).is_file())
        return REDERIVE if (done + 1) % every == 0 else REWORK

    def learn(self, ticket: int, rederive: bool = False) -> str:
        entry = self.applications.index().get(str(ticket)) or {}
        folder = str(entry.get("folder") or "")
        fields: dict[str, Any] = {
            "application": folder,
            "ticket": {"number": ticket, "url": entry.get("issue_url") or "", "status": "Sent"},
        }
        if is_assigned_folder(folder):  # never: the owner did not choose that job
            self.room.learned(ticket, fields, reason="an assigned application: nothing to learn")
            return "an assigned application: nothing to learn"
        if not folder.startswith(SENT_DIR + "/") or not self.vault.resolve(folder).is_dir():
            self.room.learned(ticket, fields, reason="no sent application to learn from")
            return "no sent application to learn from"
        block = self.room.definitions.block(BLOCK)
        assert block is not None  # run_due checked it
        name = folder.rsplit("/", 1)[-1]
        root = self.vault.root
        # A session with the owner may have learned from this application already. Then the
        # agent has nothing to do, unless he changed the documents after the session.
        after_session = False
        if session_record(self.vault, folder) is not None:
            from lifeos.modules.applications.candidates import package_names

            if unchanged_since_session(self.vault, folder, package_names(self.vault, folder)):
                return self._session_done(ticket, entry, fields, folder)
            after_session = True
        # A run that was cut off (a deploy, a crash) may have left half a rework behind in
        # the knowledge: take it back, so this run starts from the committed state.
        for rel in git_changes(root):
            if may_write(block, rel):
                undo(root, rel, tracked=tracked(root, rel))
        files = sorted(p.name for p in self.vault.resolve(folder).iterdir() if p.is_file())
        system = self.room.definitions.prompt(BLOCK).format(
            knowledge=knowledge_text(self.vault, block),
            places=places_text(block, folder),
            application=folder,
            method=block.prompts.get(METHOD, ""),
        )
        mode = self.mode(block, rederive)
        limit = int(block.setting("max_words", MAX_WORDS))
        prompt = (f"Learn from the sent application in `{folder}`.\n\nIts files: "
                  + ", ".join(f"`{f}`" for f in files)
                  + f"\n\nMode: {mode}. The knowledge folder may have at most {limit} words "
                  f"(now {knowledge_words(root, KNOWLEDGE_DIR)}).")  # fmt: skip
        if after_session:
            prompt += (
                "\n\nA session with the owner already learned from this application: "
                f"`{LEARNED_FILE}` is its report. Read it first and repeat nothing of it. After "
                f"the session he changed the documents once more: `{SESSION_LETTER}` and "
                f"`{SESSION_CV}` are what the session left, the letter and the CV in the folder "
                "are what he sent. Learn only from that difference."
            )
        before = git_changes(root)
        minutes = int(block.setting("timeout_minutes", TIMEOUT_MINUTES))
        options: dict[str, Any] = {
            "system": system, "model": str(block.setting("model", MODEL)),
            "effort": str(block.setting("effort", EFFORT)), "tools": FILE_TOOLS,
            "max_turns": int(block.setting("max_turns", MAX_TURNS)), "workdir": root,
        }  # fmt: skip
        uses: list[dict[str, Any]] = []
        tokens = 0
        try:
            schema = Learned.model_json_schema()
            call = self.claude(minutes * 60).call(prompt=prompt, schema=schema, **options)
            uses, tokens = list(call.tool_uses), int(call.tokens or 0)
            result = Learned.model_validate(call.structured)
            words = knowledge_words(root, KNOWLEDGE_DIR)
            if words > limit:  # one request to shorten; what is still over goes to the report
                short = self.claude(minutes * 60).call(
                    prompt=(f"The knowledge folder `{KNOWLEDGE_DIR}` now has {words} words; the "
                            f"limit is {limit}. Bring it within the limit: merge, condense, drop "
                            "what is weakest or said twice. Keep every principle that carries "
                            "weight."),
                    schema=Shortened.model_json_schema(), **options,
                )  # fmt: skip
                uses += list(short.tool_uses)
                tokens += int(short.tokens or 0)
                done = Shortened.model_validate(short.structured)
                result.reworked += done.reworked
                result.delete += done.delete
        except SubscriptionLimit as exc:  # not a fault: the next round tries again
            self._discard(root, before, block, folder)
            return f"waiting: {exc}"
        except ClaudeCodeError:
            self._discard(root, before, block, folder)
            raise
        except ValidationError as exc:  # without a report nobody could follow the changes
            self._discard(root, before, block, folder)
            wrote = written(root, uses)
            for rel in changed_since(before, git_changes(root)):
                if rel in wrote:
                    undo(root, rel, tracked=tracked(root, rel))
            raise RuntimeError(f"the answer did not match the expected format: {exc}") from exc
        for rel in result.delete:  # files it merged away; only inside its places
            path = self.vault.resolve(rel) if rel.strip() else None
            if path is not None and path.is_file() and may_write(block, rel, folder):
                path.unlink()
        # Other processes write to the vault while a run lasts (a new application, a review
        # round). Only what the agent itself wrote is judged: its own places, and the files
        # its write tools named.
        wrote = written(root, uses)
        touched = changed_since(before, git_changes(root))
        changed = [rel for rel in touched if may_write(block, rel, folder)]
        refused = [rel for rel in touched if rel not in changed and rel in wrote]
        for rel in refused:
            undo(root, rel, tracked=tracked(root, rel))
        words = knowledge_words(root, KNOWLEDGE_DIR)
        over = (f"The knowledge folder has {words} words, above its limit of {limit}."
                if words > limit else "")  # fmt: skip

        learned_rel = f"{folder}/{LEARNED_FILE}"
        learned_path = self.vault.resolve(learned_rel)
        if after_session:  # the session's report stays; the agent's follows it
            head, body = split_front(learned_path.read_text(encoding="utf-8"))
            at = datetime.now(UTC).isoformat(timespec="seconds")
            front = front_matter(BY_SESSION, str(head.get("mode") or REWORK),
                                 str(head.get("at") or ""))  # fmt: skip
            title = "# After the session: what the sent documents add"
            added = learned_markdown(name, result, changed, refused, mode, over, title=title)
            text = (front.replace("\n---\n", f"\nagent_at: '{at}'\n---\n")
                    + "\n" + body.rstrip("\n") + "\n\n" + added)  # fmt: skip
        else:
            text = front_matter(BY_AGENT, mode) + "\n" + learned_markdown(
                name, result, changed, refused, mode, over)  # fmt: skip
        write_atomic(learned_path, text)
        open_rel = add_open(self.vault, name, result.open, result.pairs)
        if self.commit:
            message = f"agent({AGENT}): learned from {name}\n\n{result.summary.strip()}\n"
            self.commit([*changed, learned_rel, *([open_rel] if open_rel else [])], message)
        fields |= {
            "learned": ref(learned_rel, "vault", root),
            "knowledge": changed,
            "lessons": len(result.lessons),
            "refused": refused or None,
            "tokens": tokens,
            "mode": mode,
            "words": words,
            "by": "session, then agent" if after_session else BY_AGENT,
        }
        state = self.room.learned(ticket, fields)
        issue_id = str(entry.get("issue_id") or "")
        if self.comment and issue_id:
            try:
                self.comment(issue_id, self._report(result, changed, refused, learned_rel,
                                                    mode, over))  # fmt: skip
            except Exception:  # the learning is done; a missing comment does not undo it
                log.exception("the learning report for ticket %s could not be posted", ticket)
        return (f"{len(result.lessons)} lesson(s), {len(changed)} knowledge file(s) changed; "
                f"C5 is {state.status}")  # fmt: skip

    def _session_done(self, ticket: int, entry: dict[str, Any], fields: dict[str, Any],
                      folder: str) -> str:  # fmt: skip
        """C5 without the agent: a session with the owner learned from this application, and
        the documents that went out are the ones the session left."""
        learned_rel = f"{folder}/{LEARNED_FILE}"
        fields |= {"learned": ref(learned_rel, "vault", self.vault.root), "by": BY_SESSION}
        state = self.room.learned(ticket, fields)
        issue_id = str(entry.get("issue_id") or "")
        if self.comment and issue_id:
            body = ("🎓 **Learned in a session with the owner**\n\nThe documents went out as the "
                    "session left them, so the learning agent did not run.\n\n"
                    f"Full report: `{learned_rel}`.\n\n{marker(AGENT)}")  # fmt: skip
            try:
                self.comment(issue_id, body)
            except Exception:  # the learning is done; a missing comment does not undo it
                log.exception("the session note for ticket %s could not be posted", ticket)
        return f"learned in a session with the owner; C5 is {state.status}"

    def _discard(self, root: Path, before: dict[str, str | None], block: BlockDef,
                 folder: str) -> None:  # fmt: skip
        """A run that broke leaves nothing behind in its places: half a rework is worse than
        none. What changed elsewhere meanwhile is not its work and stays."""
        for rel in changed_since(before, git_changes(root)):
            if may_write(block, rel, folder):
                undo(root, rel, tracked=tracked(root, rel))

    @staticmethod
    def _report(result: Learned, changed: list[str], refused: list[str], learned: str,
                mode: str = REWORK, over: str = "") -> str:  # fmt: skip
        lines = ["🎓 **Learned from this application**", "", result.summary.strip()]
        if mode == REDERIVE:
            lines += ["", "This time the knowledge was written anew from every sent application "
                      "and every comment."]  # fmt: skip
        general = [i for i in result.lessons if i.scope != "here"]
        here = [i for i in result.lessons if i.scope == "here"]
        if general:
            lines += ["", "**Taken over for later applications**"]
            lines += [f"- {i.lesson.strip()}" + (f" (`{i.where}`)" if i.where.strip() else "")
                      for i in general]  # fmt: skip
        if here:
            lines += ["", "**Kept for this application only**"]
            lines += [f"- {i.lesson.strip()}" for i in here]
        if over:
            lines += ["", over]
        if changed:
            lines += ["", "**Knowledge files changed:** " + ", ".join(f"`{c}`" for c in changed)]
        for title, items in (("**For the master CV (please confirm)**", result.master_cv),
                             ("**For you to decide**", result.open)):  # fmt: skip
            if items:
                lines += ["", title, *(f"- {i}" for i in items)]
        if refused:
            lines += ["", "Taken back (outside my places): " + ", ".join(f"`{r}`" for r in refused)]
        lines += ["", f"Full report: `{learned}`. Every change is one commit in the vault and "
                  "can be undone there.", "", marker(AGENT)]  # fmt: skip
        return "\n".join(lines)
