---
room: contract
id: J3
code: J3
label: Screened
process: jobs
subject: day
sender: prescreen
receiver: selection
summary: The prescreen read the best postings of every living scenario that has some waiting.
trigger: Checked after every round of the job matcher, once per day.
fields:
  - {key: screened, label: Screened today per scenario, required: false}
  - {key: waiting, label: Waiting for the prescreen per scenario, required: false}
criteria:
  - id: scenarios
    check: screened_scenarios
    params: {hour: 12}
    text: Each living scenario with postings waiting for the prescreen got some of them screened today, once the day's places are used or by {hour}:00.
    fix: The prescreen runs in the job matcher (job job-matcher); read its last message. A scenario with share 0 gets no places of its own.
---
# J3 · Screened

## Meaning

The cheap model sorted the best prefiltered postings, scenario by scenario. When the prescreen
is switched off (`screen_per_day: 0`) the fit of the prefilter decides and this contract has
nothing to check.

## Subject

This contract is about **days**, not applications: the job search runs every day whether an
application is under way or not. The code checks it after every round of its job and keeps
one state per day; the chain shows the newest day. A day older than yesterday counts as not
checked (grey).
