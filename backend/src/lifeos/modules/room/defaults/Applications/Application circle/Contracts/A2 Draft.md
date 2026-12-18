---
room: contract
id: writer
code: A2
label: "Draft: CV and cover letter"
process: applications
sender: writer
receiver: manager
summary: The writer hands CV and cover letter to the reviewer.
trigger: Written when the writer finishes a step of a run (the first draft, or the one revision), and again when the reviewer takes the draft over.
deadline_minutes:
repair: resume-run
fix: Press "Resume the run at this agent". The writer runs again and the run goes on from there.
fields:
  - {key: cv, label: CV, required: true, reference: true}
  - {key: letter, label: Cover letter, required: true, reference: true}
  - {key: plan, label: The thread of the application, required: false}
  - {key: pages, label: Pages, required: true}
  - {key: fill, label: Last CV page filled, required: false}
  - {key: words, label: "Words of the letter (without address, subject and greeting)", required: true}
  - {key: entries, label: Entries chosen from the master CV, required: true}
  - {key: master_updates, label: Master CV updates from the owner's comments, required: false}
  - {key: comments, label: Owner's comments taken, required: false}
criteria:
  - id: field-cv
    text: The CV of this step is stored.
  - id: field-letter
    text: The cover letter of this step is stored.
  - id: field-pages
    text: Both documents could be rendered, so their pages are known.
    fix: See the criterion "renders" for what stopped the rendering.
  - id: field-words
    text: The words of the cover letter were counted.
  - id: field-entries
    text: The entries chosen from the master CV were counted.
  - id: renders
    check: reported
    value: pages
    text: Both documents render within their page limits, from entries that exist in the master CV.
    fix: The writer already tried to correct this twice. Read the detail. A wrong id or title is fixed in the master CV; a page limit by a comment that says what to leave out. Then move the ticket to Active.
    repair: restart-circle
  - id: letter-words
    check: letter_words
    params: {min: 150, max: 480}
    value: words
    text: The body of the cover letter has between {min} and {max} words (a safety net, not a target).
    fix: Say in a comment what to cut or what to add and move the ticket to Active, or change the limits in this file.
    repair: restart-circle
  - id: cv-fill
    check: cv_fill
    params: {min: 0.5}
    value: fill
    text: "A CV on two pages fills its second page at least {min:.0%} down."
    fix: The master CV has too little that fits this posting for two pages, or too much for one. Say in a comment whether to shorten to one page or what to add, and move the ticket to Active.
    repair: restart-circle
  - id: taken
    check: taken
    side: read
    text: The reviewer took the draft over.
---
# A2 · Draft: CV and cover letter

## Meaning

The writer made both documents and handed them to the reviewer. The contract holds what was
written in this step and what the code measured: pages, words, how full the last CV page is,
how many entries of the master CV were chosen.

## When it is written

Per run and per step, inside the [[Application circle]]:

- when the [[Writer]] finishes the first draft, and again when it finishes the revision
- when the [[Reviewer]] starts: "taken over by Reviewer"
- when research runs again, this contract turns grey: the draft built on older notes

## Colours

- **Grey:** the writer has not run in this run, or its draft is no longer valid.
- **Green:** both documents are stored and every fixed check passed.
- **Red:** a fixed check still fails after the writer's own corrections, or the writer broke.

The fixed checks are code, not opinion. Their thresholds are the `params` in the front matter
of this file: change them here.

## How to repair

A technical fault: "Resume the run at this agent". A quality fault after the revision goes to
the owner: comment on the review page or the ticket and move the ticket to Active.
