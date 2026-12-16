---
room: contract
id: J4
code: J4
label: Selected
process: jobs
subject: day
sender: selection
receiver: assessment
summary: The day's assessments went to the living scenarios by their shares.
trigger: Checked after every round of the job matcher, once per day.
fields:
  - {key: assessed, label: Assessed today per scenario, required: false}
  - {key: places, label: Places of the day per scenario, required: false}
criteria:
  - id: places
    check: places_used
    text: When the day's assessments are used up, no living scenario with a share and with candidates went without one.
    fix: The selection is code (lifeos.modules.career.selection). A scenario left out although it had candidates is a fault in the code; open an issue.
---
# J4 · Selected

## Meaning

The places for the thorough assessment went where the shares say. The counters of the day
show each scenario's places and how many it used.

## Subject

This contract is about **days**, not applications: the job search runs every day whether an
application is under way or not. The code checks it after every round of its job and keeps
one state per day; the chain shows the newest day. A day older than yesterday counts as not
checked (grey).
