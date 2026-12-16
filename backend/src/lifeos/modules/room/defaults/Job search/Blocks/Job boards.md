---
room: block
id: job-boards
label: Job boards
kind: source
process: jobs
order: 1
summary: karriere.at and devjobs.at. Every board feeds the same pool of postings.
---
# Job boards

## What it is

The job boards LifeOS reads. Each board is a source of the same pool; a board only differs in
how it is collected and in what its postings need before they can be scored.

- **karriere.at** is collected by the server itself (job `job-collect`, every few minutes, a
  time budget per round).
- **devjobs.at** blocks servers. A scheduled task on the PC ("Job search import", hourly and at
  logon) fetches it from home and sends the postings to the server. The PC must be on.

Sources are watched, not rationed: how many postings of a board end up as suggestions is
decided only by the living scenarios. The watch is a criterion of [[J6 Suggested]].

## Hands over

New postings into the pool: the contract [[J1 Collected]], checked once a day.
