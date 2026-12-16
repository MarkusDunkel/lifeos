---
room: block
id: prefilter
label: Prefilter
kind: process
process: jobs
order: 2
summary: Code scores every posting against the job profiles and gives it its living scenario.
---
# Prefilter

## What it does

Plain code, no model. Every posting of the pool is prepared as its board needs (places looked
up, skills read from the text) and scored against the job profiles: the **fit** (0 to 100).

It also decides the posting's **living scenario**: the first scenario of
`Career/Applications/Master/personal.yaml` (in the order of the file) under which the owner
could take the job, by the driving minutes from its home. A posting no scenario reaches is out
of reach and goes no further. While driving minutes that could change the scenario are still
missing (job `commute`, OpenRouteService), the posting is **pending**: it is scored with what
is known and scored again later.

## Where it runs

In the server job `job-collect`, after collecting; `commute` fetches the driving minutes.

## Hands over

Scored postings with their scenario: the contract [[J2 Prefiltered]].
