---
room: contract
id: C5
code: C5
label: Learned
process: applications
sender: learning
receiver: knowledge
summary: What the sent application teaches is worked out and the knowledge folder kept, by a session with the owner before he sent or by the learning agent after.
trigger: Becomes due when the sent application is frozen (C4 green); written when the learning agent is done.
deadline_minutes: 240
overdue: "deadline passed: nothing learned within {minutes} minutes"
repair: retry-learning
fix: Press "Run the learning again". The agent takes the application at its next round.
fields:
  - {key: application, label: The sent application, required: true}
  - {key: learned, label: Report (Learned.md), required: true, reference: true}
  - {key: by, label: Learned by (session or agent), required: false}
  - {key: knowledge, label: Knowledge files changed, required: false}
  - {key: lessons, label: Lessons, required: false}
  - {key: refused, label: Changes outside its places (taken back), required: false}
  - {key: tokens, label: Tokens, required: false}
  - {key: ticket, label: Ticket, required: true}
criteria:
  - id: field-application
    text: The application lies in `Sent/`.
    fix: The application has no folder in `Sent/`. Move the ticket to Sent (again) so that it is frozen first.
  - id: field-learned
    text: The report `Learned.md` lies in the application's folder.
  - id: learned
    check: reported
    text: There is a sent application to learn from.
    fix: The folder of the application is missing in `Sent/`. Freeze it first ("Retry freezing the documents" on C4).
    repair: retry-learning
  - id: in-time
    text: The learning is done within {minutes} minutes after the documents were frozen.
---
# C5 · Learned

## Meaning

The sent application was learned from. [[Learning]] compared the first draft, the owner's
comments and the documents that went out, and reworked the [[Application knowledge]]. The
contract names the report and the knowledge files that changed.

A green C5 ends the application: it is closed and leaves the pipeline after seven days.

## When it is written

- When the documents are frozen ([[C4 Archive]] green): the contract becomes due.
- When the learning agent is done: green, with its report.

## Colours

- **Grey:** the application was not sent.
- **Under way:** it waits for the learning agent, or the agent works on it.
- **Green:** the report is there; the knowledge folder is reworked (or needed no change).
- **Red:** the agent broke or gave no valid answer (its changes were taken back), or it took
  too long.

## How to repair

"Run the learning again" makes the contract due once more. The agent starts from the
knowledge as it is then, so running it twice does no harm: what is already there is not
added again.

To undo what a run changed: revert its commit in the vault (`agent(application-learning): …`).
