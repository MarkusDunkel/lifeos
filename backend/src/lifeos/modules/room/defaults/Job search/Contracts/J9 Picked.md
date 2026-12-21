---
room: contract
id: J9
code: J9
label: Picked
process: jobs
subject: day
sender: suggestions
receiver: daily-picks
summary: Last night what waited in New went to Active, and the next postings were picked.
trigger: Checked after the daily picks and after every round of the job matcher, once per day.
fields:
  - {key: moved, label: Moved to Active, required: false}
  - {key: picks, label: Picked, required: false}
criteria:
  - id: moved
    check: new_moved
    params: {hour: 6}
    text: By {hour}:00 the applications waiting in New were moved to Active.
    fix: Read the last message of the job daily-picks. "Run now" goes on where it stopped.
  - id: picked
    check: picks_made
    params: {hour: 6}
    text: By {hour}:00 the picks of the night are finished.
    fix: Read the last message of the job daily-picks. A usage limit of the subscription stops the check of the candidates until it resets; "Run now" goes on where it stopped.
---
# J9 · Picked

## Meaning

The night did its work: see [[Daily picks]]. Fewer picks than `per_day` are not a fault; the note
says when no further posting had a verdict of apply.

## Subject

This contract is about **days**, not applications: one state per day, and the chain shows the
newest day. Before the first night there is none (grey).
