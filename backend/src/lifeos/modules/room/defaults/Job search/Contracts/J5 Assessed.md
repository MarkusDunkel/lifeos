---
room: contract
id: J5
code: J5
label: Assessed
process: jobs
subject: day
sender: assessment
receiver: suggestions
summary: The selected postings were assessed without errors.
trigger: Checked after every round of the job matcher, once per day.
fields:
  - {key: assessed, label: Assessed today, required: false}
  - {key: failed, label: Failed today, required: false}
  - {key: waiting, label: Candidates waiting, required: false}
criteria:
  - id: errors
    check: assess_errors
    params: {max: 3}
    text: At most {max} assessments failed today.
    fix: Read the last message of the job job-matcher. A usage limit of the subscription or of the API key stops every assessment until it resets.
  - id: started
    check: assess_started
    params: {hour: 12}
    text: By {hour}:00 the first assessment of the day is made, when candidates wait.
    fix: The job job-matcher runs every ten minutes. Check that the worker runs and that agents/job-matcher.md is in the vault.
---
# J5 · Assessed

## Meaning

The thorough assessment ran: the day's places are used, or there was nothing left to assess.

## Subject

This contract is about **days**, not applications: the job search runs every day whether an
application is under way or not. The code checks it after every round of its job and keeps
one state per day; the chain shows the newest day. A day older than yesterday counts as not
checked (grey).
