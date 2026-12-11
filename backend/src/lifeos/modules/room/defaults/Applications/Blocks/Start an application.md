---
room: block
id: start
label: Start an application
kind: process
process: applications
order: 2
summary: Creates the application folder, the snapshot of the posting and the ticket.
---
# Start an application

## What it does

When the owner chooses "Apply" for a posting, the code creates everything an application
needs: a folder in the vault, a snapshot of the posting in it, and a ticket on the board
LifeOS Applications. No model is involved.

## Reads

The posting (its text is fetched once and kept, because postings go offline).

## Writes

- the application folder in the vault, with `Posting.md`
- a ticket on the applications board, in the column New
- for a posting the employment service assigned ("Apply now" in the tab AMS): the folder
  lies in `Career/Applications/AMS/Drafts/`, and the ticket goes to Active at once
- the contract [[C1 Application started]]
