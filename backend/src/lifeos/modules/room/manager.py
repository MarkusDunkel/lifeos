"""The room manager: it tells the owner about what is red in the control room.

Plain code, no model. For every red contract there is at most one open report: a ticket
that names the contract, the reason, the kind of fault, the application and the entry
point for the repair, and that links to the place in the control room. It judges nothing,
starts no agent and changes no contract.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import urlencode

from lifeos.modules.room.contracts import (
    AGENT_LABELS,
    AGENTS,
    C3,
    CENTER,
    EARLIER_AGENTS,
    MANAGER,
    MISSING,
    PIPELINE,
    QUALITY,
    R43_AGENTS,
    R43_CENTER,
    RED,
    REPAIRS,
    TYPES,
    State,
)
from lifeos.modules.room.service import APPLICATIONS, CIRCLE, Room

REPORTED = "reported"  # the event that remembers a report
AUTHOR = "control-room"
FAULTS = {
    "technical": "technical (an error, a limit or a timeout)",
    "quality": "quality (a check or the manager's judgement did not pass)",
    "missing": "missing (the deadline passed and nothing arrived)",
}

# title and body -> {"url", "number"} of the new ticket, or None when there is no board
OpenTicket = Callable[[str, str], dict[str, Any] | None]


def link(base: str, state: State) -> str:
    """The deep link to a red contract: the list of its pipeline contract, or its run."""
    if state.contract in PIPELINE:
        query = {"process": APPLICATIONS, "contract": state.contract, "ticket": state.ticket}
    else:
        query = {"process": CIRCLE, "run": state.run, "contract": state.contract}
    return f"{base.rstrip('/')}/control-room?{urlencode(query)}"


class RoomManager:
    def __init__(self, room: Room, open_ticket: OpenTicket, is_open: Callable[[int], bool],
                 public_url: str = "") -> None:  # fmt: skip
        self.room, self.open_ticket, self.is_open = room, open_ticket, is_open
        self.public_url = public_url

    def findings(self) -> list[State]:
        """Every red contract of a running application: the pipeline contracts, and the
        contracts of an application's last run of the circle once that run has stopped (a
        red contract in a live run is the manager of the circle's business)."""
        store = self.room.store
        tickets = {s.ticket for s in self.room.running()}
        circle: list[State] = []
        for ticket in sorted(tickets):
            last = next(iter(store.runs(CIRCLE, ticket, limit=1)), None)
            if last is None or last.outcome == "running":
                continue
            red = [
                s for s in store.of_run(last.number)
                if s.contract in {*AGENTS, *CENTER, *EARLIER_AGENTS, *R43_AGENTS, *R43_CENTER}
                and s.status == RED
            ]  # fmt: skip
            if any(s.contract == MANAGER for s in red):
                # the manager stopped the circle: its contract names the agents that stay
                # open, so their quality faults are not reported a second time
                red = [s for s in red if s.contract == MANAGER or s.fault != QUALITY]
            circle += red
        broken = {s.ticket for s in circle}
        pipeline = [
            s for s in store.latest(PIPELINE)
            if s.ticket in tickets and s.status == RED
            # one fault, one report: a result that is missing because the run broke
            and not (s.contract == C3 and s.fault == MISSING and s.ticket in broken)
        ]  # fmt: skip
        return pipeline + circle

    def _since(self, state: State) -> str:
        """When the contract turned red this time."""
        since = state.at
        for old in reversed(self.room.store.history(state.contract, state.ticket, state.run)):
            if old.status != RED:
                break
            since = old.at
        return since

    def _body(self, state: State) -> tuple[str, str]:
        subject = self.room.store.subject(state.ticket)
        company = subject.company if subject else ""
        position = subject.position if subject else ""
        name = AGENT_LABELS.get(state.contract) or TYPES[state.contract].label
        where = f"{state.contract} {name}" if state.contract in PIPELINE else f"{name} contract"
        run = f", run {state.run}" if state.run and state.contract not in PIPELINE else ""
        title = f"Control room: {where} is red for #{state.ticket} {company}".strip()
        lines = [
            "A contract in the control room is red.",
            "",
            f"- **Contract:** {where}{run}",
            f"- **Application:** #{state.ticket} {company} – {position}".rstrip(" –"),
            f"- **Reason:** {state.reason or '–'}",
            f"- **Kind of fault:** {FAULTS.get(state.fault, state.fault or '–')}",
        ]
        if state.error:
            lines.append(f"- **Error:** `{state.error[:500]}`")
        if state.repair:
            label = REPAIRS.get(state.repair, state.repair)
            lines.append(
                f"- **Entry point for the repair:** {label} (button in the contract view, or "
                f"`POST /api/room/repair` with `{state.repair}`)"
            )
        if self.public_url:
            lines += ["", f"🔎 [Open it in the control room]({link(self.public_url, state)})"]
        return title, "\n".join(lines)

    def run(self) -> list[str]:
        """Report what is red and has no open report yet. Returns one line per new report."""
        store = self.room.store
        events: list[str] = []
        for state in self.findings():
            key = (
                f"{state.contract}:{state.run or 0}"
                if state.contract not in PIPELINE
                else state.contract
            )
            since = self._since(state)
            before = [
                e for e in store.events_of(state.ticket, REPORTED) if e.detail.get("key") == key
            ]
            last = before[-1].detail if before else None
            if last is not None and (
                last.get("since") == since or self.is_open(int(last["number"]))
            ):
                continue  # this red was reported, or an older report on it is still open
            title, body = self._body(state)
            created = self.open_ticket(title, body)
            if not created:
                continue
            store.add_event(state.ticket, REPORTED, self.room.now(), agent=AUTHOR,
                            detail={"key": key, "since": since, "url": created["url"],
                                    "number": created.get("number") or 0})  # fmt: skip
            events.append(f"reported {state.contract} of #{state.ticket}: {created['url']}")
        return events
