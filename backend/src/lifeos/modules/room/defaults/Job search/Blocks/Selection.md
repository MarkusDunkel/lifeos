---
room: block
id: selection
label: Selection
kind: process
process: jobs
order: 4
summary: Code splits the places of the day over the living scenarios by their shares.
# empty: the value in agents/job-matcher.md applies
assessments_per_day:
suggestions_per_day:
sample_slots:
pass_fit:
manual_limit:
---
# Selection

## What it does

Plain code. It decides which postings get the thorough assessment, and later which assessed
postings are suggested. Every number of the day is split over the living scenarios by their
`share:` in `Career/Applications/Master/personal.yaml`; the postings of a scenario compete only
with each other. A scenario that has fewer candidates than places hands the rest to the other
scenarios, in the ratio of their shares.

For the assessment it always takes the best posting (by the prescreen) of the scenario
furthest behind its places. A few places (`sample_slots`) go to postings just under the pass
mark, so that the pass mark can be checked against what the assessment says.

Nothing learned changes the shares: they come only from the file.

## Settings

- `assessments_per_day`: thorough assessments per day.
- `suggestions_per_day`: postings suggested on the Jobs page per day.
- `sample_slots`: of the assessments, samples below the pass mark.
- `pass_fit`: the least prefilter fit, `"*"` for all or per scenario key.
- `manual_limit`: assessments per day on request ("Assess with AI").

Empty: the value in `agents/job-matcher.md` applies.

## Hands over

The postings to assess: the contract [[J4 Selected]].
