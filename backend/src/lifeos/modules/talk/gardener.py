"""The talk gardener: what the day's talks add to the knowledge hub and to the profiles.

During a talk the assistant only jots notes (``Learning/Talks/<day>.md``). Once a night
this agent (Claude Code with file and web tools, working in the vault) takes the notes it
has not worked in yet and

- creates or extends the hub note of each topic (``Learning/Knowledge/``), researches what
  stayed open, ties the topic to the skills of the job profiles and names its neighbours;
- parks topics of low relevance (``Learning/Parking.md``);
- keeps ``Learning/How I learn.md`` up to date;
- reports, per profile and skill, what the talks show: an estimate 0–3 with its evidence.

The code writes that report into ``Career/Profiles/<profile>/Progress.md``. The owner's own
level in the overview and the profile itself are never changed: the estimate stands beside
the own level, and a gap becomes a proposal.

What the agent may change is what its block states under ``access.write``; a change it made
elsewhere is taken back. The run ends with one commit and an entry in the gardener's log,
whose heading says up to when the talk notes are worked in. A run that breaks leaves nothing
behind and the notes wait for the next one.

The block ``talk-gardener`` of the control room holds the prompt, the model and the limits.
"""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, cast

from pydantic import BaseModel, Field, ValidationError

from lifeos.agents.assistant_work import changed_since, git_changes
from lifeos.agents.claude_code import (
    FILE_TOOLS,
    WEB_TOOLS,
    ClaudeCode,
    ClaudeCodeError,
    SubscriptionLimit,
)
from lifeos.core.vault import Vault, write_atomic
from lifeos.modules.career import curriculum, tables
from lifeos.modules.career.profiles import PROFILES_DIR, CareerFiles, Profile, skill_key
from lifeos.modules.room.access import knowledge_text, may_write, places_text
from lifeos.modules.room.definitions import BlockDef, Definitions
from lifeos.modules.talk.store import Note, TalkLine, TalkStore

log = logging.getLogger("lifeos.talk.gardener")

BLOCK = "talk-gardener"
AGENT = "talk-gardener"  # the marker of its commits
MODEL = "claude-opus-5-5"
EFFORT = "high"
TIMEOUT_MINUTES = 45
MAX_TURNS = 150
PROGRESS_FILE = "Progress.md"
PROGRESS_HEADER = ["Skill", "AI estimate", "Own level", "Evidence", "Topics", "Proposal", "Updated"]

Claude = Callable[[int], ClaudeCode]  # a client with this timeout in seconds
Commit = Callable[[list[str], str], Any]


class TopicChange(BaseModel):
    topic: str = Field(description="the topic as its hub note or parking line names it")
    action: Literal["created", "extended", "parked", "unchanged"]
    stage: Literal["heard", "explained", "defended", ""] = Field(
        default="", description="the stage the note has now; empty for a parked topic"
    )
    relevance: Literal["high", "medium", "low"]
    why: str = Field(description="one sentence: what it serves in the profiles, or why not")


class SkillProgress(BaseModel):
    profile: str = Field(description="the folder name of the profile, as <profiles> gives it")
    skill: str = Field(description="the skill exactly as the profile's table names it")
    estimate: int = Field(ge=0, le=3, description="0 none, 1 basics, 2 can use it, 3 strong")
    evidence: str = Field(
        description="what in the talks shows it, with dates; what is still missing for the "
        "next level"
    )
    topics: list[str] = Field(default_factory=list[str], description="hub topics it rests on")
    proposal: str = Field(
        default="",
        description="only when the estimate differs from the owner's own level: what you "
        "propose he sets, in one sentence",
    )


class Gardened(BaseModel):
    """What the gardener reports. The hub itself it has changed in the files."""

    summary: str = Field(description="two or three sentences: what the talks added")
    topics: list[TopicChange]
    progress: list[SkillProgress] = Field(
        default_factory=list[SkillProgress],
        description="one entry per profile skill the new talks say something about; each "
        "replaces the row of that skill, so state the whole picture, not only the news",
    )
    suggestions: list[str] = Field(
        default_factory=list[str],
        description="skills a profile lacks although the talks and the market point to "
        "them; you do not change the profiles yourself",
    )
    open: list[str] = Field(default_factory=list[str], description="what only the owner can decide")


def _undo(root: Path, rel: str) -> None:
    """Take one change back: a tracked file to its committed state, a new file away."""
    tracked = subprocess.run(["git", "-C", str(root), "ls-files", "--error-unmatch", "--", rel],
                             capture_output=True, check=False).returncode == 0  # fmt: skip
    if tracked:
        subprocess.run(["git", "-C", str(root), "checkout", "--quiet", "HEAD", "--", rel],
                       capture_output=True, check=False)  # fmt: skip
    else:
        (root / rel).unlink(missing_ok=True)


def _written(root: Path, uses: list[dict[str, Any]]) -> set[str]:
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


def talks_text(lines: list[TalkLine]) -> str:
    out: list[str] = []
    day = ""
    for line in lines:
        if line.day != day:
            day = line.day
            out.append(f"## {day}")
        out.append(f"- {line.time} · {line.topic} · {line.text}")
    return "\n".join(out)


def hub_text(notes: list[Note]) -> str:
    if not notes:
        return "(the hub is empty: these are its first notes)"
    rows: list[str] = []
    for n in notes:
        also = f" (also: {', '.join(n.aliases)})" if n.aliases else ""
        rows.append(
            f"- {n.topic}{also} · stage {n.stage or '–'} · relevance {n.relevance or '–'} · "
            f"last talked {n.last_talked or '–'} · `{n.path}`"
        )
    return "\n".join(rows)


def log_entry(result: Gardened, changed: list[str], refused: list[str],
              dropped: list[str]) -> str:  # fmt: skip
    lines = [result.summary.strip(), ""]
    for t in result.topics:
        stage = f", {t.stage}" if t.stage else ""
        lines.append(f"- **{t.topic}** – {t.action}{stage}, relevance {t.relevance}: {t.why}")
    for title, items in (
        ("Progress reported", [f"{p.profile} · {p.skill}: {p.estimate}" for p in result.progress]),
        ("Skills a profile may lack", result.suggestions),
        ("For the owner to decide", result.open),
        ("Files changed", [f"`{c}`" for c in changed]),
        ("Progress not written (unknown profile or skill)", dropped),
        ("Changes outside the gardener's places, taken back", [f"`{r}`" for r in refused]),
    ):
        if items:
            lines += ["", f"**{title}**", "", *(f"- {i}" for i in items)]
    return "\n".join(lines)


class Gardener:
    """Runs the talk gardener over the talk notes that are not in the hub yet."""

    def __init__(self, vault: Vault, store: TalkStore, definitions: Definitions, claude: Claude,
                 commit: Commit | None = None) -> None:  # fmt: skip
        self.vault, self.store, self.definitions = vault, store, definitions
        self.claude, self.commit = claude, commit
        self.career = CareerFiles(vault)

    # -- the profiles, for the prompt and for the progress files --------------------------------

    def _progress_path(self, slug: str) -> str:
        return f"{PROFILES_DIR}/{slug}/{PROGRESS_FILE}"

    def _progress_rows(self, slug: str) -> dict[str, list[str]]:
        """The rows of a profile's progress file, by skill."""
        path = self.vault.resolve(self._progress_path(slug))
        if not path.is_file():
            return {}
        table = tables.find(path.read_text(encoding="utf-8"), "skill")
        rows: dict[str, list[str]] = {}
        for row in table.rows if table else []:
            cells = [tables.cell(row, i) for i in range(len(PROGRESS_HEADER))]
            if cells[0]:
                rows[skill_key(cells[0])] = cells
        return rows

    def profiles_text(self) -> str:
        overview = self.career.overview()
        plan = curriculum.compute(self.career.profiles(), overview)
        weights = {w.slug: w for w in plan.profiles}
        aliases, levels = overview.aliases(), overview.level_of()
        parts: list[str] = []
        for profile in self.career.profiles():
            w = weights.get(profile.slug)
            if w is None or w.status != "active":
                continue
            before = self._progress_rows(profile.slug)
            rows: list[list[str]] = []
            for need in profile.skills:
                k = aliases.get(skill_key(need.name), skill_key(need.name))
                own = levels.get(k)
                old = before.get(skill_key(need.name))
                rows.append([
                    need.name, curriculum.SHARE_NAMES[need.share],
                    "–" if own is None or own.level is None else str(own.level),
                    old[1] if old else "–", old[3] if old else "",
                ])  # fmt: skip
            head = ["Skill", "Share", "Own level", "AI estimate so far", "Evidence so far"]
            parts.append(
                f"### {profile.title}\n\nfolder: `{profile.slug}` · weight {w.weight:g} %\n\n"
                + tables.render(head, rows)
            )
        return "\n\n".join(parts) or "(no active profile)"

    def write_progress(
        self, progress: list[SkillProgress], day: str
    ) -> tuple[list[str], list[str]]:
        """Merge the reported progress into the profiles' files. Returns the files written
        and what could not be placed."""
        profiles = {p.slug: p for p in self.career.profiles()}
        overview = self.career.overview()
        aliases, levels = overview.aliases(), overview.level_of()
        by_profile: dict[str, list[SkillProgress]] = {}
        dropped: list[str] = []
        for item in progress:
            profile = profiles.get(item.profile.strip().strip("`/"))
            if profile is None:
                dropped.append(f"{item.profile} · {item.skill}: no such profile")
            elif skill_key(item.skill) not in {skill_key(s.name) for s in profile.skills}:
                dropped.append(f"{item.profile} · {item.skill}: not a skill of this profile")
            else:
                by_profile.setdefault(profile.slug, []).append(item)
        written: list[str] = []
        for slug, items in by_profile.items():
            profile = profiles[slug]
            rows = self._progress_rows(slug)
            for item in items:
                k = aliases.get(skill_key(item.skill), skill_key(item.skill))
                own = levels.get(k)
                name = next(
                    s.name for s in profile.skills if skill_key(s.name) == skill_key(item.skill)
                )
                rows[skill_key(name)] = [
                    name, str(item.estimate),
                    "–" if own is None or own.level is None else str(own.level),
                    item.evidence.strip(), ", ".join(item.topics), item.proposal.strip(), day,
                ]  # fmt: skip
            write_atomic(self.vault.resolve(self._progress_path(slug)),
                         self._progress_markdown(profile, rows))  # fmt: skip
            written.append(self._progress_path(slug))
        return written, dropped

    @staticmethod
    def _progress_markdown(profile: Profile, rows: dict[str, list[str]]) -> str:
        order = [skill_key(s.name) for s in profile.skills]
        ordered = [rows[k] for k in order if k in rows] + [
            r for k, r in rows.items() if k not in order
        ]
        return (
            f"# Progress: {profile.title}\n\n"
            "Written by the talk gardener from the talks in `Learning/Talks/`; do not edit, "
            "a row is replaced when new talks touch its skill. The AI estimate is what the "
            "talks show (0 none, 1 basics, 2 can use it, 3 strong). The own level is the "
            "one set in the overview: only the owner changes it, a proposal says when the "
            "two drift apart.\n\n" + tables.render(PROGRESS_HEADER, ordered) + "\n"
        )

    # -- one run --------------------------------------------------------------------------------

    def run(self) -> str:
        """Work the waiting talk notes in. Returns what happened, in one line."""
        block = self.definitions.block(BLOCK)
        if block is None:
            return "off: the control room has no block `talk-gardener`"
        after, until = self.store.worked_until(), self.store.closed_minute()
        lines = self.store.lines(after=after, until=until)
        if not lines:
            return "no new talk notes"
        root = self.vault.root
        system = self.definitions.prompt(BLOCK).format(
            today=self.store.now().strftime("%Y-%m-%d"),
            knowledge=knowledge_text(self.vault, block),
            places=places_text(block),
            profiles=self.profiles_text(),
            hub=hub_text(self.store.notes()),
        )
        prompt = ("Work these talk notes into the hub and report the progress.\n\n<talks>\n"
                  + talks_text(lines) + "\n</talks>")  # fmt: skip
        before = git_changes(root)
        minutes = int(block.setting("timeout_minutes", TIMEOUT_MINUTES))
        try:
            call = self.claude(minutes * 60).call(
                system=system, prompt=prompt, model=str(block.setting("model", MODEL)),
                effort=str(block.setting("effort", EFFORT)), tools=(*FILE_TOOLS, *WEB_TOOLS),
                schema=Gardened.model_json_schema(),
                max_turns=int(block.setting("max_turns", MAX_TURNS)), workdir=root,
            )  # fmt: skip
        except SubscriptionLimit as exc:  # not a fault: the next attempt takes the notes
            self._discard(root, before, block)
            return f"waiting: {exc}"
        except ClaudeCodeError:
            self._discard(root, before, block)
            raise
        # Other processes write to the vault while a run lasts. Only what the agent itself
        # wrote is judged: its own places, and the files its write tools named.
        wrote = _written(root, call.tool_uses)
        touched = changed_since(before, git_changes(root))
        changed = [rel for rel in touched if may_write(block, rel)]
        refused = [rel for rel in touched if rel not in changed and rel in wrote]
        for rel in refused:
            _undo(root, rel)
        try:
            result = Gardened.model_validate(call.structured)
        except ValidationError as exc:
            for rel in changed:  # without a report nobody could follow the changes
                _undo(root, rel)
            raise RuntimeError(f"the answer did not match the expected format: {exc}") from exc

        progress, dropped = self.write_progress(
            result.progress, self.store.now().strftime("%Y-%m-%d")
        )
        log_rel = self.store.log(until, log_entry(result, changed, refused, dropped))
        if self.commit:
            message = (f"agent({AGENT}): {len(lines)} talk note(s) worked in\n\n"
                       f"{result.summary.strip()}\n")  # fmt: skip
            self.commit([*changed, *progress, log_rel, *self.store.talk_files(lines)], message)
        return (
            f"{len(lines)} note(s): {len(result.topics)} topic(s), "
            f"{len(changed)} hub file(s) changed, {len(progress)} progress file(s)"
        )

    @staticmethod
    def _discard(root: Path, before: dict[str, str | None], block: BlockDef) -> None:
        """A run that broke leaves nothing behind in its places: half a rework is worse than
        none. What changed elsewhere meanwhile is not its work and stays."""
        for rel in changed_since(before, git_changes(root)):
            if may_write(block, rel):
                _undo(root, rel)
