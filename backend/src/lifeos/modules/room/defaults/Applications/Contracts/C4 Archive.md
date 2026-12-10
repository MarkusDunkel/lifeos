---
room: contract
id: C4
code: C4
label: Archive
process: applications
sender: review-and-send
receiver: learning
summary: The sent application is frozen and lies in the folder of the sent applications.
trigger: Becomes due when the ticket arrives in Sent; written when the documents are frozen.
deadline_minutes: 30
overdue: "deadline passed: nothing frozen within {minutes} minutes"
repair: retry-freeze
fix: Press "Retry freezing the documents". It moves the application to `Sent/` and stores the PDFs.
fields:
  - {key: pdfs, label: Frozen PDFs, required: true}
  - {key: folder, label: Folder in Sent, required: true}
  - {key: comments, label: The owner's comments (Comments.md), required: false, reference: true}
  - {key: ticket, label: Ticket, required: true}
criteria:
  - id: field-pdfs
    text: Cover letter and CV are stored as PDFs in the file store, as they were sent.
  - id: field-folder
    text: The application lies in `Sent/`, with its documents and the owner's comments.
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

The application went out and is kept: the PDFs exactly as sent, and its folder, moved from
`Drafts/` to `Sent/`, with the first draft, every comment of the owner (`Comments.md`) and the
texts that went out. It is part of the [[Application knowledge]] now: the writer looks into it
when a similar posting comes. A frozen application is never rewritten.

## When it is written

- When the ticket arrives in **Sent**: the contract becomes due.
- When the code has frozen the documents: green. [[Learning]] takes the application next
  ([[C5 Learned]]).

## Colours

- **Grey:** the ticket has not been in Sent.
- **Under way:** the ticket is in Sent and freezing has not finished.
- **Green:** the PDFs are stored and the folder lies in `Sent/`.
- **Red:** freezing failed or took too long, or there was nothing to freeze.

## How to repair

"Retry freezing the documents" runs the step again.
