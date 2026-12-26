---
room: contract
id: J6
code: J6
label: Suggested
process: jobs
subject: day
sender: assessment
receiver: suggestions
summary: Every good posting is on the Jobs page.
trigger: Checked after every round of the job matcher, once per day.
fields:
  - {key: today, label: Suggested today, required: false}
  - {key: scenarios, label: Suggested in seven days per scenario, required: false}
  - {key: sources, label: Suggested in seven days per job board, required: false}
criteria:
  - id: filled
    check: suggestions_filled
    text: Every posting with a good verdict is on the Jobs page.
    fix: The suggestions are made by the job matcher after each round; read its last message.
---
# J6 · Suggested

## Meaning

Whatever the AI found good can be seen, nothing is rationed. The numbers of seven days show where
the good postings come from. Suggestions taken over from the former review do not count.

## Subject

This contract is about **days**, not applications: the job search runs every day whether an
application is under way or not. The code checks it after every round of its job and keeps
one state per day; the chain shows the newest day. A day older than yesterday counts as not
checked (grey).
