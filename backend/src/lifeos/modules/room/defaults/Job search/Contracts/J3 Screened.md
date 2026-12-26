---
room: contract
id: J3
code: J3
label: Screened
process: jobs
subject: day
sender: prescreen
receiver: selection
summary: Every posting in a living scenario was read by the AI, soon after it appeared.
trigger: Checked after every round of the job matcher, once per day.
fields:
  - {key: screened, label: Read today per scenario, required: false}
  - {key: waiting, label: Waiting to be read per scenario, required: false}
criteria:
  - id: backlog
    check: reading_backlog
    params: {hours: 24, max: 50}
    text: At most {max} postings that appeared more than {hours} hours ago were never read.
    fix: The reading runs in the job matcher (job job-matcher); read its last message. A usage limit of the subscription stops it until it resets. After a new job board or a new living scenario it takes some hours to read everything once.
---
# J3 · Screened

## Meaning

No posting is left lying unread. A change of the job profiles or wishes has everything read
again; those postings wait too, but they were read before and are not late.

## Subject

This contract is about **days**, not applications: the job search runs every day whether an
application is under way or not. The code checks it after every round of its job and keeps
one state per day; the chain shows the newest day. A day older than yesterday counts as not
checked (grey).
