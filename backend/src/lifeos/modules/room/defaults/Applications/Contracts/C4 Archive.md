---
room: contract
id: C4
code: C4
label: Archive
process: applications
sender: review-and-send
receiver: examples
summary: The sent application is frozen and has become an example.
trigger: Becomes due when the ticket arrives in Sent; written when the documents are frozen.
deadline_minutes: 30
overdue: "deadline passed: nothing frozen within {minutes} minutes"
repair: retry-freeze
fix: Press "Retry freezing the documents". It stores the PDFs and copies letter and CV to the examples.
fields:
  - {key: pdfs, label: Frozen PDFs, required: true}
  - {key: examples, label: Examples (letter and CV), required: true}
  - {key: ticket, label: Ticket, required: true}
criteria:
  - id: field-pdfs
    text: Cover letter and CV are stored as PDFs in the file store, as they were sent.
  - id: field-examples
    text: Cover letter and CV are among the examples in the vault.
  - id: package
    check: reported
    text: There is a review package to freeze.
    fix: The application folder has no review package (review.yaml). Let the circle write the application first, then move the ticket to Sent again.
    repair: retry-freeze
  - id: in-time
    text: The documents are frozen within {minutes} minutes after the ticket arrived in Sent.
---
# C4 · Archive

## Meaning

The application went out and is kept: the PDFs exactly as sent, and cover letter and CV as
text among the [[Examples]], with the first draft and the owner's corrections. From now on the
writer and the reviewer learn from it. A frozen application is never rewritten.

## When it is written

- When the ticket arrives in **Sent**: the contract becomes due.
- When the code has frozen the documents: green. The application is then closed and leaves
  the pipeline after seven days.

## Colours

- **Grey:** the ticket has not been in Sent.
- **Under way:** the ticket is in Sent and freezing has not finished.
- **Green:** PDFs and examples are there.
- **Red:** freezing failed or took too long, or there was nothing to freeze.

## How to repair

"Retry freezing the documents" runs the step again.
