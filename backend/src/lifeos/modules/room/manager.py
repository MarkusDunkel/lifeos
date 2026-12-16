"""The room manager: it tells the owner about what is red in the control room.

Plain code, no model. For every red contract there is at most one open report: a ticket
that names the contract, the criterion that failed, what to do about it and the repair that
picks the work up, and that links to the place in the control room and to the contract's
definition in the vault. It reads what the page reads (:meth:`Room.reds`); it judges nothing,
starts no agent and changes no contract.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import quote

from lifeos.modules.room.contracts import State
from lifeos.modules.room.service import Room

REPORTED = "reported"  # the event that remembers a report
AUTHOR = "control-room"

# title and body -> {"url", "number"} of the new ticket, or None when there is no board
OpenTicket = Callable[[str, str], dict[str, Any] | None]


class RoomManager:
    def __init__(self, room: Room, open_ticket: OpenTicket, is_open: Callable[[int], bool],
                 public_url: str = "") -> None:  # fmt: skip
        self.room, self.open_ticket, self.is_open = room, open_ticket, is_open
        self.public_url = public_url

    def findings(self) -> list[State]:
        """Every red contract the room reports (see :meth:`Room.red_states`)."""
        return self.room.red_states()

    def _body(self, state: State) -> tuple[str, str]:
        red = self.room.red_json(state, self.public_url)
        subject, contract = red["subject"], red["contract"]
        company, position = subject["company"], subject["position"]
        day = subject.get("day")
        chain = state.contract in self.room.pipeline_ids() or bool(day)
        where = (f"{contract['code']} {contract['label']}" if chain
                 else f"{contract['sender']} contract")  # fmt: skip
        run = f", run {state.run}" if state.run and not chain else ""
        about = f"on {day}" if day else f"for #{state.ticket} {company}"
        title = f"Control room: {where} is red {about}".strip()
        vocabulary = self.room.definitions.load().vocabulary
        meaning = vocabulary.meaning("faults", state.fault)
        fault = f"{state.fault}: {meaning}" if meaning else state.fault or "–"
        lines = [
            "A contract in the control room is red.",
            "",
            f"- **Contract:** {where}{run} ({contract['sender']} → {contract['receiver']})",
            f"- **Day:** {day}"
            if day
            else f"- **Application:** #{state.ticket} {company} – {position}".rstrip(" –"),
            f"- **Reason:** {state.reason or '–'}",
            f"- **Kind of fault:** {fault}",
        ]
        if state.error:
            lines.append(f"- **Error:** `{state.error[:500]}`")
        for failed in red["failed"]:
            lines += ["", f"**Failed:** {failed['text']}"]
            if failed.get("detail"):
                lines.append(f"- **Found:** {failed['detail']}")
            if failed.get("value"):
                lines.append(f"- **Value:** {failed['value']}")
            if failed.get("fix"):
                lines.append(f"- **What to do:** {failed['fix']}")
        if red["repair"]:
            repair = red["repair"]
            lines += ["", f"**Entry point for the repair:** {repair['label']} (button in the "
                      "contract view, or `POST /api/room/repair` with "
                      f"`{repair['action']}`)"]  # fmt: skip
        doc = red["definition"]
        if doc.get("store") == "vault":
            target = f"`{doc['path']}`"
            if self.public_url and doc.get("knowledge"):
                page = f"{self.public_url.rstrip('/')}/knowledge/{quote(doc['knowledge'])}"
                target = f"[{doc['path']}]({page})"
            lines += ["", f"What this contract asks for is defined in the vault: {target}."]
        if self.public_url:
            lines += ["", f"🔎 [Open it in the control room]({red['link']})"]
        return title, "\n".join(lines)

    def _red_before(self, state: State) -> bool:
        """The day before was red as well: the red goes on, it is no new finding."""
        older = [s for s in self.room.store.days(state.contract, 2) if s.ticket < state.ticket]
        return bool(older) and older[0].status == "red"

    def run(self) -> list[str]:
        """Report what is red and has no open report yet. Returns one line per new report."""
        store = self.room.store
        events: list[str] = []
        chain = self.room.pipeline_ids()
        days = self.room.day_ids()
        for state in self.findings():
            inner = state.contract not in chain and state.contract not in days
            key = f"{state.contract}:{state.run or 0}" if inner else state.contract
            # a contract about days is reported once while it stays red, not once a day
            ticket = 0 if state.contract in days else state.ticket
            since = self.room.since(state)
            before = [e for e in store.events_of(ticket, REPORTED) if e.detail.get("key") == key]
            last = before[-1].detail if before else None
            if last is not None and (
                last.get("since") == since
                or self.is_open(int(last["number"]))
                # a day contract red since yesterday too: the open or closed report holds
                or (ticket == 0 and self._red_before(state))
            ):
                continue  # this red was reported, or an older report on it is still open
            title, body = self._body(state)
            created = self.open_ticket(title, body)
            if not created:
                continue
            store.add_event(ticket, REPORTED, self.room.now(), agent=AUTHOR,
                            detail={"key": key, "since": since, "url": created["url"],
                                    "number": created.get("number") or 0})  # fmt: skip
            events.append(f"reported {state.contract} of #{state.ticket}: {created['url']}")
        return events
