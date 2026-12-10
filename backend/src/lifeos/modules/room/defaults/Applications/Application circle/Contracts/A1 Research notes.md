---
room: contract
id: research
code: A1
label: Research notes
process: applications
sender: research
receiver: writer
summary: Research hands its notes about the company to the writer.
trigger: Written when research finishes a step of a run, and again when the writer takes the notes over and when the reviewer has judged them.
deadline_minutes:
repair: resume-run
fix: Press "Resume the run at this agent". Research runs again and the run goes on from there.
fields:
  - {key: notes, label: Research notes, required: true, reference: true}
  - {key: searches, label: Web searches, required: false}
  - {key: sources, label: Sources named, required: false}
  - {key: comments, label: Owner's comments taken, required: false}
  - {key: assessment, label: Reviewer's assessment, required: false}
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
  - id: reviewer-score
    check: reviewer_score
    side: read
    params: {min: 4}
    text: The reviewer scores the notes at least {min} of 5 against the rubric below.
    fix: Read the reviewer's findings in the field "Reviewer's assessment". If a fact about the company is missing, the reviewer has already sent it back to research; otherwise write what is missing as a comment on the ticket and move it to Active.
---
# A1 · Research notes

## Meaning

Research looked the company up and handed its notes to the writer. The notes are about the
company only. The cover letter may refer to nothing about the company that is not in them.

## When it is written

Per run and per step, inside the [[Application circle]]:

- when [[Research]] finishes: the notes of that step are stored and referenced
- when the [[Writer]] starts: "taken over by Writer"
- when the [[Reviewer]] has judged: its score and findings
- in a revision that begins at the writer, the notes of the earlier run are taken over

## Colours

- **Grey:** research has not run in this run, or its notes are no longer valid.
- **Green:** notes are stored and name a source.
- **Red:** the notes are empty or name no source, research broke, or the reviewer scored them
  below the minimum.

## How to repair

A technical fault: "Resume the run at this agent". A quality fault: say what is missing in a
comment on the ticket and move the ticket to Active; research looks that up first.

## Rubric

The reviewer scores the notes against these points, from 1 to 5. Change them freely; the
reviewer's contract shows which state of this file it used.

- The notes are about this company, not about its industry in general: products or
  services, customers, technology, what it is working on now.
- At least two facts are concrete enough that the letter can refer to them, and each has a
  source.
- What the owner asked about in the comments is answered, or it says plainly that it could
  not be found.
- Nothing about the applicant. Nothing invented: what is unconfirmed is marked.
