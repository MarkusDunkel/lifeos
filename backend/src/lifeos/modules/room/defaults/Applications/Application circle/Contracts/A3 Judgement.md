---
room: contract
id: manager
code: A3
label: Fresh read
process: applications
sender: manager
receiver: writer
summary: The reviewer's version of the letter and the head of the CV, its judgement, and what happens next.
trigger: Written when a run starts (who begins), when the fixed checks send the draft back to the writer once, and when the reviewer has read and rewritten it.
deadline_minutes:
repair: resume-run
fix: Press "Resume the run at this agent". The reviewer runs again.
fields:
  - {key: decision, label: Decision, required: true}
  - {key: round, label: Round, required: true}
  - {key: judgement, label: Judgement, required: false, reference: true}
  - {key: goal, label: "Would have invited the first draft, and why", required: false}
  - {key: cv, label: CV after the fresh read, required: false, reference: true}
  - {key: letter, label: Cover letter after the fresh read, required: false, reference: true}
  - {key: definitions, label: Agent definitions used (state), required: false}
  - {key: comments, label: Owner's comments and who took them, required: false}
  - {key: open, label: Fixed checks still open, required: false}
  - {key: limits, label: Stop limits, required: false}
criteria:
  - id: field-decision
    text: The reviewer's decision is recorded.
  - id: budget
    check: reported
    text: The run stayed within its budget when the revision was due.
    fix: The run spent its budget before the revision. The first draft is in the application folder. Raise `budget_eur` in the block file "Application circle" if runs need more, then press "Restart the circle".
    repair: restart-circle
  - id: checks-closed
    check: reported
    text: After the revision no fixed check and no comment of the owner is open.
    fix: The writer could not close these in two attempts and one revision. Read what is open (field "Fixed checks still open"), say in a comment how to resolve it, and move the ticket to Active.
    repair: restart-circle
---
# A3 · Fresh read

## Meaning

What the reviewer made of the draft: it read posting, CV and cover letter with fresh eyes and
wrote the cover letter and the head of the CV again, so that the owner is invited. It holds
its version, its judgement, and what happens next.

## When it is written

Per run, inside the [[Application circle]]:

- at the start of a run: who begins, and how the owner's comments were routed
- when the writer's draft still fails a fixed check or left a comment of the owner open:
  "back to Writer once"
- after the fresh read: "read with fresh eyes and rewritten: to the owner", or, when its
  version failed the fixed checks, the writer's draft goes to the owner
- when the run stops: why

## Colours

- **Green:** the run goes on or ends as planned.
- **Red:** the run stopped: the budget was reached before the revision, the fixed checks
  still failed after it, or the reviewer broke.

## How to repair

A technical fault: "Resume the run at this agent". A stop goes to the owner: read what is open,
comment, and move the ticket to Active.
