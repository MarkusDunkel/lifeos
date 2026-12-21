---
room: contract
id: C2
code: C2
label: Order for the circle
process: applications
sender: start-writing
receiver: applications-circle
summary: The owner moved the ticket to Active, and the circle took the order.
trigger: Written when the ticket arrives in Active, and again when the circle starts its run.
# three applications may arrive in one night, and the circle takes one after the other
deadline_minutes: 240
overdue: "deadline passed: the circle did not start within {minutes} minutes"
repair: restart-circle
fix: Press "Restart the circle". It frees the ticket, and the agents begin at their next round. If it turns red again, the worker that runs the agents is down or out of its usage limit.
fields:
  - {key: ticket, label: Ticket, required: true}
  - {key: comments, label: Owner's comments, required: false}
criteria:
  - id: field-ticket
    text: The ticket is in Active.
  - id: in-time
    text: The circle starts within {minutes} minutes after the ticket arrived in Active.
    fix: The agents did not take the ticket. Check that the worker runs and that the ticket's AI field is empty, then press "Restart the circle".
    repair: restart-circle
  - id: taken
    check: taken
    side: read
    text: A run of the circle took the order.
---
# C2 · Order for the circle

## Meaning

The owner ordered the application to be written, and the circle began. The order is the ticket
in Active together with the comments he wrote on it.

## When it is written

- When the board check sees the ticket in **Active**: the contract becomes due and its
  deadline starts.
- When the [[Application circle]] starts a run for the ticket: the order is taken, the
  contract is green.

## Colours

- **Grey:** the ticket has not been in Active. The application waits for the owner at
  [[Start writing]]. This is the normal state of an application that was only started.
- **Under way:** the ticket is in Active and the deadline runs.
- **Green:** a run of the circle took the order.
- **Red:** the circle did not start in time.

If the circle is switched off, the contract stays grey with a note: the old application writer
handles the ticket.

## How to repair

"Restart the circle" frees the ticket; the agents take it at their next round. If the contract
turns red again, look at the worker: it is down, or the subscription is out of its usage limit.
