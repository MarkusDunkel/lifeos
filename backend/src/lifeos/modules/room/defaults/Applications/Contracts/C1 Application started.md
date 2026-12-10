---
room: contract
id: C1
code: C1
label: Application started
process: applications
sender: start
receiver: start-writing
summary: Starting an application left a folder with a snapshot of the posting and a ticket.
trigger: Written once, when the owner chooses "Apply" for a posting.
deadline_minutes:
repair: recreate-snapshot
fix: Press "Recreate the posting snapshot". It fetches the posting again and checks the contract.
fields:
  - {key: snapshot, label: Posting snapshot, required: true, reference: true}
  - {key: company, label: Company, required: true}
  - {key: folder, label: Folder, required: true}
  - {key: ticket, label: Ticket, required: true}
criteria:
  - id: field-snapshot
    text: The posting is saved as Posting.md in the application folder.
    fix: Press "Recreate the posting snapshot". If the posting is offline, paste its text into Posting.md in the application folder and press the button once more.
    repair: recreate-snapshot
  - id: field-company
    text: The company is known.
    fix: The index of applications has no company for this ticket. Start the application again from the Jobs page.
  - id: field-folder
    text: The application folder exists in the vault.
    fix: The folder was moved or deleted. Restore it from git, then press "Recreate the posting snapshot".
    repair: recreate-snapshot
  - id: field-ticket
    text: The ticket on the applications board is known.
---
# C1 · Application started

## Meaning

An application exists and has what the writers need to begin: a folder in the vault, the text
of the posting saved in it, and a ticket on the board. Nothing is written yet.

## When it is written

Once, by [[Start an application]], at the moment the owner chooses "Apply". It is checked
against what really lies in the vault, not against what the code meant to write.

## Colours

- **Green:** folder, snapshot, company and ticket are there.
- **Red:** one of them is missing. Most often the posting could not be fetched.
- **Grey:** does not occur for an application the room knows.

There is no deadline: this contract is green or red at once.

## How to repair

"Recreate the posting snapshot" fetches the posting again. If the posting went offline, paste
its text into `Posting.md` in the application folder and press the button once more.

## What follows

Green here does not start the writers. The application now waits at [[Start writing]] until
the owner moves the ticket to Active.
