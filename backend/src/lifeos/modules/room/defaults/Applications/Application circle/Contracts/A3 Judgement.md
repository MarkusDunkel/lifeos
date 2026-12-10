---
room: contract
id: manager
code: A3
label: Reviewer's judgement
process: applications
sender: manager
receiver: writer
summary: The reviewer's decision and its points for the writer.
trigger: Written when a run starts (who begins), after the review (accepted, or back once), and when the run ends.
deadline_minutes:
repair: resume-run
fix: Press "Resume the run at this agent". The reviewer runs again.
fields:
  - {key: decision, label: Decision, required: true}
  - {key: round, label: Round, required: true}
  - {key: scores, label: Assessment per agent, required: false}
  - {key: points, label: Points for the writer (at most five), required: false}
  - {key: judgement, label: Judgement, required: false, reference: true}
  - {key: goal, label: "Judgement: defensible, as good as the sent ones, invite", required: false}
  - {key: rubrics, label: Rubrics used (state), required: false}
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
# A3 · Reviewer's judgement

## Meaning

What the reviewer decided and what it gave the writer to work on. It is the one contract that
goes against the direction of the ring: from the middle back to the writer.

## When it is written

Per run, inside the [[Application circle]]:

- at the start of a run: who begins, and how the owner's comments were routed
- after the review of the first draft: "accepted" with no point, or "back to Writer once" with
  the points
- at the end: "revised once: to the owner", or why the run stopped

## What it holds

- the **points** for the writer, at most five: document, place, problem, change
- **defensible**: whether the owner can defend every claim in an interview
- scores per agent against the rubrics in [[A1 Research notes]] and [[A2 Draft]]
- which state of the rubrics and of the agents' definitions was used
- the stop limits: revisions done, money spent

## Colours

- **Green:** the reviewer decided and the run goes on or ends as planned.
- **Red:** the run stopped: the budget was reached before the revision, fixed checks still
  failed after it, or the reviewer broke.

The scores do not make this contract red. They inform the owner.

## How to repair

A technical fault: "Resume the run at this agent". A stop goes to the owner: read what is open,
comment, and move the ticket to Active.
