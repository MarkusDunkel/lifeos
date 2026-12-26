---
room: contract
id: J9
code: J9
label: Picked
process: jobs
subject: day
sender: suggestions
receiver: daily-picks
summary: Last night the top postings in New went to Active, as far as there was room, and New was filled up again.
trigger: Checked after the daily picks and after every round of the job matcher, once per day.
fields:
  - {key: moved, label: Moved to Active, required: false}
  - {key: picks, label: Picked, required: false}
criteria:
  - id: moved
    check: new_moved
    params: {hour: 6}
    text: By {hour}:00 the top applications in New were moved to Active, as far as there was room.
    fix: Read the last message of the job daily-picks. "Run now" goes on where it stopped.
  - id: picked
    check: picks_made
    params: {hour: 6}
    text: By {hour}:00 the picks of the night are finished.
    fix: Read the last message of the job daily-picks. A usage limit of the subscription stops the check of the candidates until it resets; "Run now" goes on where it stopped.
---
# J9 · Picked

## Meaning

The night did its work: see [[Daily picks]]. Places that stay empty are not a fault; the note
says when there was no further good posting. Nothing moved is no fault either when enough
applications still wait to be sent; the note says that too.

## Subject

This contract is about **days**, not applications: one state per day, and the chain shows the
newest day. Before the first night there is none (grey).
