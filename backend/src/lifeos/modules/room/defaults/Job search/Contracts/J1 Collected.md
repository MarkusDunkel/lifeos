---
room: contract
id: J1
code: J1
label: Collected
process: jobs
subject: day
sender: job-boards
receiver: prefilter
summary: Every job board delivered new postings into the pool.
trigger: Checked after every round of the collector and of the job matcher, once per day.
fields:
  - {key: new, label: New postings per board, required: false}
criteria:
  - id: fresh
    check: source_fresh
    params: {hours: 24}
    text: Every job board delivered new postings in the last {hours} hours.
    fix: "devjobs.at is fetched on the PC: the scheduled task 'Job search import' runs hourly while the PC is on, `lifeos jobsearch import` starts it by hand. karriere.at is fetched by the server (job job-collect): read its last message on the old control room page."
---
# J1 · Collected

## Meaning

The pool is fed: each job board brought new postings within a day. A board that falls silent
starves its share of the suggestions without anybody noticing.

## Subject

This contract is about **days**, not applications: the job search runs every day whether an
application is under way or not. The code checks it after every round of its job and keeps
one state per day; the chain shows the newest day. A day older than yesterday counts as not
checked (grey).

## Colours

- **Green:** every board that ever delivered brought something new in the last 24 hours.
- **Red:** a board brought nothing new. Most often the PC was off (devjobs.at) or a board
  changed its pages.
