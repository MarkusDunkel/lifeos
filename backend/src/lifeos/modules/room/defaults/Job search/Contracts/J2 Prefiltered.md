---
room: contract
id: J2
code: J2
label: Prefiltered
process: jobs
subject: day
sender: prefilter
receiver: prescreen
summary: The postings are scored and have their living scenario.
trigger: Checked after every round of the collector and of the job matcher, once per day.
fields:
  - {key: scored, label: Scored postings online, required: false}
  - {key: pending, label: Waiting for driving minutes, required: false}
  - {key: backlog, label: Not scored yet, required: false}
criteria:
  - id: backlog
    check: prefilter_backlog
    params: {hours: 6, max: 50}
    text: At most {max} postings fetched more than {hours} hours ago wait for the prefilter.
    fix: The server job job-collect scores the postings after collecting; read its last message. A changed rule or profile scores every posting again, which takes a few rounds.
  - id: pending
    check: pending_share
    params: {max: 25}
    text: At most {max} % of the scored postings wait for driving minutes.
    fix: The job commute fetches the driving minutes from OpenRouteService. Check that LIFEOS_ORS_API_KEY is set and read the job's last message.
---
# J2 · Prefiltered

## Meaning

Every fetched posting is scored against the job profiles and has its living scenario. A
posting that waits too long for the prefilter, or for the driving minutes that decide its
scenario, can be suggested in the wrong scenario or not at all.

## Subject

This contract is about **days**, not applications: the job search runs every day whether an
application is under way or not. The code checks it after every round of its job and keeps
one state per day; the chain shows the newest day. A day older than yesterday counts as not
checked (grey).
