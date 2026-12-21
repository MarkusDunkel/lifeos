"""The criteria of a contract: what a definition asks for, and what a stored version shows.

A contract's definition (a file in the vault, see ``definitions.py``) lists criteria. Each
names a *check*: the logic, which is code. The file holds everything else: the text, the
thresholds (``params``), what to do when it fails (``fix``) and the repair that picks the work
up again.

There are two families of checks:

- checks the room works out itself from a stored version: ``field`` (a required field is
  there, a reference resolves), ``ran`` (no technical error), ``in_time`` (the deadline),
  ``taken`` (the receiver took it over) and ``reviewer_score`` (the reviewer's assessment);
- checks the code of a process runs where the work happens, with the ``params`` of the
  definition, and reports under the id of the criterion (``State.facts``): ``reported`` and
  its named kinds ``letter_words``, ``cv_fill`` and ``sources_named``.

:func:`evaluate` turns both into one list per stored version, so the page and every agent see
why a contract is green and which criterion made it red.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, cast

from lifeos.modules.room.contracts import (
    GREEN,
    GREY,
    MISSING,
    QUALITY,
    RED,
    TECHNICAL,
    ContractType,
    State,
    is_empty,
)

PASSED, FAILED, PENDING = "passed", "failed", "pending"
SKIPPED = "skipped"  # does not apply to this version; not stored
WRITTEN, READ = "written", "read"

FIELD, RAN, IN_TIME, TAKEN, SCORE, REPORTED = (
    "field", "ran", "in_time", "taken", "reviewer_score", "reported",
)  # fmt: skip
# what a check needs in ``params``: name -> type
CHECKS: dict[str, dict[str, type]] = {
    FIELD: {},
    RAN: {},
    IN_TIME: {},
    TAKEN: {},
    SCORE: {"min": int},
    REPORTED: {},
    "letter_words": {"min": int, "max": int},
    "cv_fill": {"min": float},
    "sources_named": {"min": int},
    # the job search, checked once per day (see lifeos.modules.career.jobroom)
    "source_fresh": {"hours": int},
    "prefilter_backlog": {"hours": int, "max": int},
    "pending_share": {"max": int},
    "screened_scenarios": {"hour": int},
    "places_used": {},
    "assess_errors": {"max": int},
    "assess_started": {"hour": int},
    "suggestions_filled": {},
    "scenario_share": {"tolerance": int, "min": int},
    "source_share": {"min": int, "suggestions": int},
    "picks_made": {"hour": int},
    "new_moved": {"hour": int},
}
OWN = {FIELD, RAN, IN_TIME, TAKEN, SCORE}  # worked out here; all others are reported


@dataclass(frozen=True)
class Criterion:
    """One criterion of a contract's definition."""

    id: str
    check: str = REPORTED
    text: str = ""
    side: str = WRITTEN  # whose side it is: the sender's (written) or the receiver's (read)
    params: dict[str, Any] = field(default_factory=dict[str, Any])
    value: str = ""  # the field whose value is shown next to it
    fault: str = QUALITY
    fix: str = ""  # what to do when it fails
    repair: str = ""  # the repair that picks the work up again

    def shown(self, **more: Any) -> str:
        """The text with its thresholds filled in."""
        try:
            return self.text.format(**(self.params | more))
        except (KeyError, IndexError, ValueError):
            return self.text


def param(kind: ContractType, criterion: str, name: str, default: Any) -> Any:
    """A threshold of ``criterion`` as the definition states it."""
    for c in criteria_of(kind):
        if c.id == criterion and name in c.params:
            return c.params[name]
    return default


def criteria_of(kind: ContractType) -> list[Criterion]:
    """Every criterion of a contract: one per required or referenced field, the ones its
    definition lists, that the step ran, and its deadline. What the definition says about a
    criterion (text, fix, repair) is kept; the rest is filled in."""
    listed: list[Criterion] = list(getattr(kind, "criteria", ()))
    by_id = {c.id: c for c in listed}

    def built(cid: str, check: str, text: str, params: dict[str, Any], value: str,
              fault: str) -> Criterion:  # fmt: skip
        said = by_id.pop(cid, None)
        return Criterion(cid, check, (said.text if said else "") or text, WRITTEN, params,
                         value, fault, said.fix if said else "",
                         said.repair if said else "")  # fmt: skip

    out: list[Criterion] = []
    for f in kind.fields:
        if f.required or f.reference:
            text = (f"{f.label} exists and its state is known." if f.reference
                    else f"{f.label} is there.")  # fmt: skip
            out.append(built(f"field-{f.key}", FIELD, text, {"field": f.key}, f.key, QUALITY))
    ran = built("ran", RAN, "The step ran without a technical error.", {}, "", TECHNICAL)
    timed = (built("in-time", IN_TIME, "It is done within {minutes} minutes.",
                   {"minutes": kind.deadline_minutes}, "", MISSING)
             if kind.deadline_minutes else None)  # fmt: skip
    out += [c for c in listed if c.id in by_id]
    out.append(ran)
    if timed is not None:
        out.append(timed)
    return out


def _show(value: Any) -> str:
    """A field's value in a few words."""
    if is_empty(value):
        return ""
    if isinstance(value, dict):
        data = cast("dict[str, Any]", value)
        if "path" in data:
            rev = f" · state {data['rev']}" if data.get("rev") else " · not found"
            return f"{data['path']}{rev}"
        if "number" in data:
            status = f" ({data['status']})" if data.get("status") else ""
            return f"#{data['number']}{status}"
        return ", ".join(f"{k}: {v}" for k, v in data.items() if not isinstance(v, dict | list))
    if isinstance(value, list):
        return f"{len(cast('list[Any]', value))} item(s)"
    return str(value)[:160]


def _resolves(value: Any) -> bool:
    return not isinstance(value, dict) or bool(cast("dict[str, Any]", value).get("rev"))


def _reported(state: State, cid: str) -> str:
    found: Any = state.facts.get(cid)
    if isinstance(found, list):
        return "; ".join(str(f) for f in cast("list[Any]", found))
    return str(found or "")


def _outcome(c: Criterion, state: State, kind: ContractType) -> tuple[str, str, str]:
    """Status, value and detail of one criterion for one stored version."""
    fields = state.fields
    value = _show(fields.get(c.value)) if c.value else ""
    written = state.written.status
    if c.check == FIELD:
        key = str(c.params.get("field") or "")
        spec = next((f for f in kind.fields if f.key == key), None)
        there = not is_empty(fields.get(key))
        ok = there and (spec is None or not spec.reference or _resolves(fields[key]))
        if ok:
            return PASSED, value, ""
        if not there and spec is not None and not spec.required:
            return SKIPPED, "", ""  # an optional document that was not handed over
        if written != RED:
            return PENDING, value, ""
        return FAILED, value, "not found" if there else "missing"
    if c.check == RAN:
        if state.error:
            return FAILED, "", state.error.splitlines()[0][:200]
        return (PENDING if state.status == GREY and written == GREY else PASSED), "", ""
    if c.check == IN_TIME:
        if state.status == RED and state.fault == MISSING:
            return FAILED, state.deadline or "", state.reason
        if state.status == GREEN:
            return PASSED, "", ""
        return PENDING, (f"until {state.deadline}" if state.deadline else ""), ""
    if c.check == TAKEN:
        read = state.read
        if read.status == GREY:
            return PENDING, "", ""
        took = read.reason if read.reason.startswith("taken") else ""
        return PASSED, took, ""
    if c.check == SCORE:
        found: Any = fields.get("assessment")
        if not isinstance(found, dict):
            return PENDING, "", ""
        a = cast("dict[str, Any]", found)
        if a.get("fixed_checks"):
            return FAILED, "not reviewed", "; ".join(str(p) for p in a["fixed_checks"])
        shown = f"score {a.get('score')} of 5"
        if a.get("passed", True):
            return PASSED, shown, ""
        findings: list[Any] = a.get("findings") or []
        return FAILED, shown, "; ".join(str(f) for f in findings)
    said = _reported(state, c.id)  # reported by the code of the process
    if said:
        return FAILED, value, said
    side = state.read.status if c.side == READ else written
    return (PENDING if side == GREY else PASSED), value, ""


def evaluate(state: State, kind: ContractType) -> list[dict[str, Any]]:
    """The criteria of ``state`` as they stand: what passed, what failed and why, and for a
    failed one what to do. Called after the status is settled; it explains the status, it
    does not change it."""
    general_fix = str(getattr(kind, "fix", "") or "")
    out: list[dict[str, Any]] = []
    for c in criteria_of(kind):
        status, value, detail = _outcome(c, state, kind)
        if status == SKIPPED:
            continue
        row: dict[str, Any] = {"id": c.id, "check": c.check, "side": c.side, "text": c.shown(),
                               "status": status, "value": value, "detail": detail}  # fmt: skip
        if status == FAILED:
            row |= {"fault": c.fault, "fix": c.fix or general_fix,
                    "repair": c.repair or kind.repair}  # fmt: skip
        out.append(row)
    # a fault the code reported that no criterion of the definition names is never lost
    known = {r["id"] for r in out}
    for key in state.facts:
        if key not in known and _reported(state, key):
            out.append(_unnamed(key, WRITTEN, _reported(state, key), general_fix, kind.repair))
    for side, check in ((WRITTEN, state.written), (READ, state.read)):
        if check.status != RED or check.reason.startswith("missing: "):
            continue
        said = [str(r["detail"]) for r in out if r["status"] == FAILED and r["side"] == side]
        if not any(d and (d in check.reason or check.reason in d) for d in said):
            out.append(_unnamed(f"reported-{side}", side, check.reason, general_fix,
                                kind.repair))  # fmt: skip
    return out


def _unnamed(cid: str, side: str, detail: str, fix: str, repair: str) -> dict[str, Any]:
    return {"id": cid, "check": REPORTED, "side": side, "text": "Reported by the code.",
            "status": FAILED, "value": "", "detail": detail, "fault": QUALITY, "fix": fix,
            "repair": repair}  # fmt: skip


def failed(criteria: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [c for c in criteria or [] if c.get("status") == FAILED]


def faulty_repair(state: State, kind: ContractType) -> str:
    """The repair of a red contract: the one its first failed criterion names."""
    if state.status != RED:
        return ""
    return next((str(c["repair"]) for c in failed(state.criteria) if c.get("repair")),
                kind.repair)  # fmt: skip


__all__ = [
    "CHECKS", "FAILED", "PASSED", "PENDING", "READ", "WRITTEN", "Criterion",
    "criteria_of", "evaluate", "failed", "faulty_repair", "param",
]  # fmt: skip
