---
room: block
id: prefilter
label: Prefilter
kind: process
process: jobs
order: 2
summary: Code gives every posting its living scenario. Only the place decides here.
---
# Prefilter

## What it does

Plain code, no model. Every posting of the pool is prepared as its board needs (places looked
up, skills read from the text). The one thing it decides is the **place**: every posting in a
living scenario goes on to the [[Prescreen]], whatever words it uses.

The **living scenario** of a posting is the first scenario of
`Career/Applications/Master/personal.yaml` (in the order of the file) under which the owner
could take the job, by the driving minutes from its home. A posting no scenario reaches is out
of reach and goes no further. While driving minutes that could change the scenario are still
missing (job `commute`, OpenRouteService), the posting is **pending**: it is scored with what
is known and scored again later.

The keyword **fit** (0 to 100) against the job profiles is still worked out for sorting the
catalogue. It decides nothing: words are too easily missed (a plural, another spelling).

## Where it runs

In the server job `job-collect`, after collecting; `commute` fetches the driving minutes.

## Hands over

Postings with their scenario: the contract [[J2 Prefiltered]].
