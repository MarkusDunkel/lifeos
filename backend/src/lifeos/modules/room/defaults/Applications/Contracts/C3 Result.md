---
room: contract
id: C3
code: C3
label: Result
process: applications
sender: applications-circle
receiver: review-and-send
summary: The circle handed CV and cover letter to the owner for review.
trigger: Becomes due when a run of the circle starts; written when the run ends.
deadline_minutes: 120
overdue: "deadline passed: no result within {minutes} minutes"
repair: resume-run
fix: Open the run of the circle and look where it stopped. "Resume the run at this agent" continues there; nothing that was done is done twice.
fields:
  - {key: cv_pdf, label: CV (PDF), required: true, reference: true}
  - {key: letter_pdf, label: Cover letter (PDF), required: true, reference: true}
  - {key: ticket, label: Ticket, required: true}
  - {key: outcome, label: Outcome of the circle, required: true}
criteria:
  - id: field-cv_pdf
    text: The CV of this run is stored as a PDF.
  - id: field-letter_pdf
    text: The cover letter of this run is stored as a PDF.
  - id: field-outcome
    text: The circle says how it ended (accepted, revised once, or why it stopped).
  - id: in-time
    text: The result arrives within {minutes} minutes after the run started.
    fix: The run is stuck or broke. Open it in the circle, read the red contract there, and press "Resume the run at this agent".
    repair: resume-run
---
# C3 · Result

## Meaning

The circle finished and handed the application to the owner: both documents as PDFs, exactly
as the run made them, and how the run ended. The ticket is in In Review.

## When it is written

- When a run of the [[Application circle]] starts: the result becomes due.
- When the run ends: the PDFs of that run are stored and referenced here.
- A new order ([[C2 Order for the circle]]) makes the old result void: it turns grey.

## Colours

- **Grey:** no run has started, or a new order made the last result void.
- **Under way:** a run is working.
- **Green:** both PDFs are there.
- **Red:** the run took too long or broke, or a PDF is missing.

A red result usually has its cause inside the circle. Open the run: the agent it broke in is
red there and says why.

## How to repair

"Resume the run at this agent" frees the ticket; the run continues where it broke.
