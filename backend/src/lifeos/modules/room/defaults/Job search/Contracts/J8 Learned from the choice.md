---
room: contract
id: J8
code: J8
label: Learned from the choice
process: jobs
sender: start
receiver: job-learning
summary: The job learning compared the started application with the other suggestions of its scenario and rewrote what was learned.
trigger: Becomes due when an application to a posting of the pool is started (J7 green); written when the job learning is done.
deadline_minutes: 240
overdue: "deadline passed: nothing learned within {minutes} minutes"
repair: retry-job-learning
fix: Press "Run the job learning again". The job learning takes the application at its next round.
fields:
  - {key: posting, label: Posting, required: true}
  - {key: learned, label: Wishes (section Gelernt aus Bewerbungen), required: true, reference: true}
  - {key: compared, label: Suggestions compared, required: false}
  - {key: changes, label: What changed, required: false}
  - {key: open, label: For the owner to decide, required: false}
  - {key: tokens, label: Tokens, required: false}
  - {key: ticket, label: Ticket, required: true}
criteria:
  - id: field-learned
    text: The section of the wishes was written (or needed no change).
  - id: learned
    check: reported
    text: The chosen posting is still in the pool.
    fix: The posting was removed from the pool before the job learning took it; there is nothing to compare.
  - id: in-time
    text: The job learning is done within {minutes} minutes after the application was started.
---
# J8 · Learned from the choice

## Meaning

The owner's choice was learned from. [[Job learning]] compared the posting he applied to with
the postings of the same living scenario that were suggested to him and that he left, and
rewrote the section `## Gelernt aus Bewerbungen` of `Career/Wishes.md`.

## Subject

One state per application, like [[J7 Applied]]. Applications registered later (started before
this contract existed) have no J8: they teach nothing new.

## Colours

- **Grey:** no application to a posting of the pool.
- **Under way:** it waits for the job learning.
- **Green:** the section is written (or needed no change).
- **Red:** the model broke or gave no valid answer, the posting was gone, or it took too long.

## How to repair

"Run the job learning again" makes the contract due once more. To undo what a run wrote:
revert its commit in the vault (`agent(job-learning): …`).
