---
room: contract
id: J6
code: J6
label: Suggested
process: jobs
subject: day
sender: assessment
receiver: suggestions
summary: The day's suggestions are made, and over seven days every living scenario gets its share.
trigger: Checked after every round of the job matcher, once per day.
fields:
  - {key: today, label: Suggested today, required: false}
  - {key: scenarios, label: Share of seven days per scenario (target), required: false}
  - {key: sources, label: Share of seven days per job board, required: false}
criteria:
  - id: filled
    check: suggestions_filled
    text: Today's places for suggestions are filled while assessed postings wait to be suggested.
    fix: The suggestions are made by the job matcher after each round; read its last message.
  - id: shares
    check: scenario_share
    params: {tolerance: 10, min: 14}
    text: Over seven days every living scenario gets its share of the suggestions within {tolerance} points, where it has postings to suggest (checked from {min} suggestions on).
    fix: A scenario short of its share although it has postings to suggest means the selection does not follow the shares. Compare the places of the day (J4) and open an issue if they are wrong.
  - id: sources
    check: source_share
    params: {min: 25, suggestions: 14}
    text: "A watch: every job board with postings to suggest gets at least {min} % of the suggestions of seven days (checked from {suggestions} suggestions on)."
    fix: Sources are not rationed. A board far below the others may be collected badly (J1) or its postings may not fit; look at its postings on the Jobs page before changing anything.
---
# J6 · Suggested

## Meaning

The suggestions follow the shares of the living scenarios, so that postings in the country are
not drowned by the many postings of the city. Over seven days the share each scenario really got
is compared with its target. Suggestions taken over from the former review do not count.

## Subject

This contract is about **days**, not applications: the job search runs every day whether an
application is under way or not. The code checks it after every round of its job and keeps
one state per day; the chain shows the newest day. A day older than yesterday counts as not
checked (grey).
