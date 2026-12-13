"""What a talk partner looks up: the hub note of a topic, how much the topic counts for the
job profiles, and where to go next.

Relevance comes from the career documents: a topic counts as much as the skill it serves
counts in the weighted profiles (:mod:`lifeos.modules.career.curriculum`). A topic is tied
to a skill by its name, by the skill's aliases in the overview, or by the ``skills`` its hub
note names (set by the talk gardener).

The frontier is what the hub points at but does not hold yet: neighbours of notes without a
note of their own, the more relevant the notes that name them, the higher.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from lifeos.core.vault import Vault
from lifeos.modules.career import curriculum
from lifeos.modules.career.profiles import CareerFiles, skill_key
from lifeos.modules.talk.store import Note, TalkLine, TalkStore, key

NOTE_LIMIT = 9000  # characters of a hub note handed to the talk partner
HOW_LIMIT = 2500
WEIGHT = {"high": 3, "medium": 2, "low": 1, "": 1}
SHARE_RELEVANCE = {"core": "high", "secondary": "medium", "edge": "low"}
ORDER = {"high": 0, "medium": 1, "low": 2}


@dataclass
class Fit:
    """A skill of the profiles a topic serves."""

    skill: str
    importance: float
    priority: float
    level: int | None
    bucket: str
    profiles: list[dict[str, str]] = field(default_factory=list[dict[str, str]])

    def relevance(self) -> str:
        shares = [SHARE_RELEVANCE.get(p["share"], "low") for p in self.profiles]
        return min(shares, key=lambda s: ORDER[s]) if shares else "low"

    def json(self) -> dict[str, Any]:
        return {
            "skill": self.skill,
            "profiles": [f"{p['title']} ({p['share']})" for p in self.profiles],
            "own_level": self.level,
            "learn": self.bucket,
        }


class TalkService:
    """The two things a talk needs: look up, and keep a note."""

    def __init__(self, vault: Vault, store: TalkStore) -> None:
        self.store = store
        self.career = CareerFiles(vault)

    # -- the profiles -------------------------------------------------------------------------

    def _curriculum(self) -> tuple[curriculum.Curriculum, dict[str, str]]:
        overview = self.career.overview()
        return curriculum.compute(self.career.profiles(), overview), overview.aliases()

    @staticmethod
    def _fit(item: curriculum.Item) -> Fit:
        return Fit(
            item.name, item.importance, item.priority, item.level, item.bucket,
            [{"title": s.title, "slug": s.slug, "share": s.share} for s in item.sources],
        )  # fmt: skip

    def fits(self, topic: str, note: Note | None) -> list[Fit]:
        """The skills of the active profiles the topic serves, the most important first."""
        plan, aliases = self._curriculum()
        wanted = {skill_key(topic)}
        if note is not None:
            wanted |= {skill_key(a) for a in note.aliases}
            wanted |= {skill_key(s["skill"]) for s in note.skills}
        wanted = {aliases.get(w, w) for w in wanted if w}
        found: list[Fit] = []
        for item in plan.items:
            parts = {p.strip() for p in item.key.split("/")} | {item.key}
            words = {word for w in wanted for word in re.split(r"[^\w+#.-]+", w) if len(word) > 2}
            if (
                wanted & parts
                or words & parts
                or any(len(w) >= 4 and w in item.key for w in wanted)
            ):
                found.append(self._fit(item))
        return sorted(found, key=lambda f: -f.importance)

    # -- the hub ------------------------------------------------------------------------------

    @staticmethod
    def find(topic: str, notes: list[Note]) -> Note | None:
        """The note of a topic: by its name or an alias, else the one name that contains it."""
        wanted = key(topic)
        if not wanted:
            return None
        for note in notes:
            if wanted in note.names():
                return note
        near = [n for n in notes if any(wanted in name or name in wanted for name in n.names())]
        return near[0] if len(near) == 1 else None

    def frontier(self, notes: list[Note], limit: int = 5) -> list[dict[str, Any]]:
        known = {name for n in notes for name in n.names()}
        known |= {key(p) for p in self.store.parked()}
        score: dict[str, float] = {}
        label: dict[str, str] = {}
        named_by: dict[str, list[str]] = {}
        for note in notes:
            for neighbour in note.neighbours:
                k = key(neighbour)
                if not k or k in known:
                    continue
                score[k] = score.get(k, 0) + WEIGHT.get(note.relevance, 1)
                label.setdefault(k, neighbour)
                named_by.setdefault(k, []).append(note.topic)
        ranked = sorted(score, key=lambda k: (-score[k], label[k].casefold()))
        return [{"topic": label[k], "next_to": named_by[k]} for k in ranked[:limit]]

    @staticmethod
    def _today(lines: list[TalkLine], topic: str | None = None) -> list[str]:
        wanted = key(topic) if topic else ""
        picked = [
            x for x in lines if not wanted or wanted in key(x.topic) or key(x.topic) in wanted
        ]
        return [f"{x.day} {x.time} · {x.topic} · {x.text}" for x in picked]

    # -- what the tools answer ----------------------------------------------------------------

    def start(self) -> dict[str, Any]:
        """Where a talk can begin: what counts most now, the frontier, what was talked of."""
        plan, _ = self._curriculum()
        notes = self.store.notes()
        fresh = self.store.lines(after=self.store.worked_until())
        focus = [self._fit(i).json() for i in plan.items if i.bucket == "now"][:6]
        recent = sorted((n for n in notes if n.last_talked), key=lambda n: n.last_talked,
                        reverse=True)[:6]  # fmt: skip
        profiles: list[dict[str, Any]] = []
        by_slug = {p.slug: p for p in self.career.profiles()}
        for w in plan.profiles:
            if w.status != "active":
                continue
            core = [s.name for s in by_slug[w.slug].skills if s.share == 3]
            profiles.append({"profile": w.title, "weight_percent": w.weight, "core_skills": core})
        return {
            "profiles": profiles,
            "learn_now": focus,
            "frontier": self.frontier(notes),
            "recent_topics": [
                {"topic": n.topic, "stage": n.stage or "heard", "last_talked": n.last_talked}
                for n in recent
            ],
            "notes_not_yet_in_the_hub": self._today(fresh)[-12:],
            "hub_topics": len(notes),
            "how_he_learns": self.store.how()[:HOW_LIMIT],
        }

    def lookup(self, topic: str) -> dict[str, Any]:
        notes = self.store.notes()
        note = self.find(topic, notes)
        fits = self.fits(topic, note)
        fresh = self.store.lines(after=self.store.worked_until())
        parked = any(key(topic) == key(p) for p in self.store.parked())
        out: dict[str, Any] = {"topic": note.topic if note else topic, "in_hub": note is not None}
        if note is not None:
            out["note"] = {
                "stage": note.stage or "heard",
                "last_talked": note.last_talked,
                "neighbours": note.neighbours,
                "text": note.text[:NOTE_LIMIT],
                "truncated": len(note.text) > NOTE_LIMIT,
            }
        out["notes_not_yet_in_the_hub"] = self._today(fresh, note.topic if note else topic)
        out["serves_skills"] = [f.json() for f in fits]
        if fits:
            out["relevance"] = min((f.relevance() for f in fits), key=lambda r: ORDER[r])
        elif note is not None and note.relevance:
            out["relevance"] = note.relevance
        elif parked:
            out["relevance"] = "low"
            out["parked"] = True
        else:
            out["relevance"] = "unknown"
            out["relevance_hint"] = (
                "No skill of the profiles carries this name. Judge it yourself against the "
                "profiles (call lookup without a topic to see their core skills) and say so."
            )
        out["go_on_with"] = self.frontier(notes, limit=3)
        return out

    def note(self, topic: str, text: str) -> dict[str, Any]:
        line = self.store.add(topic, text)
        return {"saved": True, "at": f"{line.day} {line.time}", "topic": line.topic}
