---
room: block
id: selection
label: Selection
kind: process
process: jobs
order: 4
summary: Code hands everything that passed the reading to the assessment, the most promising first.
# empty: the value in agents/job-matcher.md applies
read_mark:
maybe_fit:
sample_slots:
manual_limit:
round_minutes:
parallel:
---
# Selection

## What it does

Plain code. Every posting that passed the reading gets the thorough assessment; there is no
limit per day. The order only says who comes first: the score of the reading plus the points of
the living scenario (`points:` in `Career/Applications/Master/personal.yaml`).

After them come good verdicts made under older job profiles or wishes: they are assessed again.
Last, a few postings the reading had sorted out (`sample_slots`), picked at random: they show
whether the reading is too strict.

Which postings go on the board is decided later, by the [[Daily picks]].

## Settings

- `read_mark`: the least score of the reading for an assessment. 40 was measured on 26 December 2026:
  all 114 postings with an "apply" got at least 45, and about 3 of 100 others passed.
- `maybe_fit`: the least fit with which a "maybe" is suggested and may fill the board.
- `sample_slots`: assessments per day of postings the reading sorted out.
- `manual_limit`: assessments per day on request ("Assess with AI").
- `round_minutes`: how long one round of the job matcher may take; the rest waits for the next.
- `parallel`: model calls side by side.

Empty: the value in `agents/job-matcher.md` applies.

## Hands over

The postings to assess: the contract [[J4 Selected]].
