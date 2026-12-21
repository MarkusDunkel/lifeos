---
room: contract
id: research
code: A1
label: Research notes
process: applications
sender: research
receiver: writer
summary: Research hands its notes about the company to the writer.
trigger: Written when research finishes a step of a run, and again when the writer takes the notes over.
deadline_minutes:
repair: resume-run
fix: Press "Resume the run at this agent". Research runs again and the run goes on from there.
fields:
  - {key: notes, label: Research notes, required: true, reference: true}
  - {key: facts, label: "Application page, address, contact person: how sure", required: false}
  - {key: searches, label: Web searches, required: false}
  - {key: sources, label: Sources named, required: false}
  - {key: comments, label: Owner's comments taken, required: false}
criteria:
  - id: field-notes
    text: The notes of this step are stored.
  - id: notes
    check: reported
    text: The notes are not empty.
    fix: The model returned nothing, usually after a failed web search. Press "Resume the run at this agent".
  - id: sources
    check: sources_named
    params: {min: 1}
    value: sources
    text: The notes name at least {min} source (a URL).
    fix: Research found nothing it could cite. Add the company's website to the ticket as a comment and move the ticket to Active again.
    repair: restart-circle
  - id: taken
    check: taken
    side: read
    text: The writer took the notes over.
---
# A1 · Research notes

## Meaning

Research looked the company up and handed its notes to the writer. The notes are about the
company only. With them come three facts for sending the application, each with its source:
the official page to apply on, the postal address and the contact person. The cover letter may refer to nothing about the company that is not in them.

## When it is written

Per run and per step, inside the [[Application circle]]:

- when [[Research]] finishes: the notes of that step are stored and referenced
- when the [[Writer]] starts: "taken over by Writer"
- in a revision that begins at the writer, the notes of the earlier run are taken over

## Colours

- **Grey:** research has not run in this run, or its notes are no longer valid.
- **Green:** notes are stored and name a source.
- **Red:** the notes are empty or name no source, or research broke.

## How to repair

A technical fault: "Resume the run at this agent". A quality fault: say what is missing in a
comment on the ticket and move the ticket to Active; research looks that up first.
