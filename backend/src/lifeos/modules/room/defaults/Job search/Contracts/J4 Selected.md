---
room: contract
id: J4
code: J4
label: Selected
process: jobs
subject: day
sender: selection
receiver: assessment
summary: What passed the reading waits for the assessment; the rest was sorted out.
trigger: Checked after every round of the job matcher, once per day.
fields:
  - {key: passed, label: Waiting for the assessment per scenario, required: false}
  - {key: sorted_out, label: Sorted out by the reading per scenario, required: false}
---
# J4 · Selected

## Meaning

Everything that passed the reading is assessed, without a limit per day. The counts show how
strict the reading is.

## Subject

This contract is about **days**, not applications: the job search runs every day whether an
application is under way or not. The code checks it after every round of its job and keeps
one state per day; the chain shows the newest day. A day older than yesterday counts as not
checked (grey).
