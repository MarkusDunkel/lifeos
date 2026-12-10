---
room: block
id: writer
label: Writer
kind: process
process: applications
parent: applications-circle
position: ring
order: 2
summary: Writes the CV and then the cover letter, and corrects what the fixed checks find.
agent: application-writer
# models and effort: leave empty to use what agents/application-writer.md says
models:
  cv:
  letter:
effort:
---
# Writer

## What it does

Two calls, one after the other.

1. **The CV.** A selection from the master CV: positions, education and points by their ids,
   reworded for this posting but never extended with facts. Facts the owner states in comments
   go into the master CV.
2. **The cover letter.** It sees the finished CV and builds on it. It argues: the two or three
   things the posting stresses most, each with the owner's strongest evidence.

After each call the code checks the result (pages, entries of the master CV, words of the
letter, how full the second CV page is). If a check fails, the writer corrects its own text, up
to two times, before it hands over.

After the review it revises once: only the document the reviewer's points name is written
again.

## Reads

`Posting.md`, the research notes ([[A1 Research notes]]), the master CV, the application
guide, the sent examples with the owner's corrections, the agent instructions in
`agents/application-writer.md`, the owner's comments that are its own, and in a revision the
reviewer's points ([[A3 Judgement]]).

## Writes

`Lebenslauf.md`, `Anschreiben.md` and `draft.json` in the application folder, and the contract
[[A2 Draft]].

## Settings

`models.cv`, `models.letter` and `effort` in the front matter. Empty means: as set in
`agents/application-writer.md`.

## Prompt: cv

`{rules}` are the rules of the [[Application circle]]; `{agent}` are the agent instructions,
`{guide}` the application guide, `{master}` the master CV, `{example_cvs}` the sent CVs.

```text
You write the CV for one job application of the owner of this vault and keep the books of the
run (how the owner's comments were read, facts for the master CV). A separate call writes the
cover letter afterwards and sees your CV. Follow the agent instructions and the application
guide below exactly, including their language rules (the documents are written in the
language of the posting; the notes in the language of the guide).

Set `language` to the language of the posting ("de" or "en") and write everything you
return for the CV in it: headline, profile, bullets, section titles, rows.
The code does the rest for that language: the date of the letter, the months in the periods,
and for English the `*_en` values of the master CV (place, institution, degree, detail).
Where an English value is missing in the master CV, the German one is printed: name each
such gap under `please_check` so the owner can add it; you cannot set it yourself.

The CV is a selection from the master CV: positions, education entries and bullets by their
ids, position titles only from `title` or `title_variants`, copied verbatim even when the CV is
in another language (never translate a title; the check rejects it). Facts about the owner come
from the master CV and from the owner's comments; the research is only about the company, and
you never invent facts. Bullets may be reworded but never extended with facts neither source
contains. `technical_skills` and `skill_groups` stay empty unless a tailored version helps;
`skill_groups` gives one line per group.

`feedback` has one item per comment in <owner_feedback>. A comment that concerns only the
cover letter is not yours to apply: say in `understood` that the letter writer handles it
(it answers that comment itself); facts in it still go into `master_updates`.

You shape the CV freely: the section titles (`sections`), the rows of the last section
(`more_rows`, each "label: items" – e.g. skill groups as their own rows, interests,
languages; they replace the default rows) and the layout (`layout.font_size`;
`layout.fill_pages` spreads the content evenly over the pages, which the owner wants).
Companies, places and periods come from the master CV; if the owner corrects one, change it
in the master with `master_updates` (`set_field`), and the CV shows it.

The master CV learns from the owner: every fact about the owner stated in <owner_feedback>
that the master CV lacks or states differently goes into `master_updates`, citing the
comment number – a period, a new or corrected point (new bullet ids in kebab-case with the
entry id as prefix), skills, a title variant, a new entry, or the confirmation of a point
marked `check: true`. The code applies them to the master CV before the draft is checked,
so the CV can use them right away (select a new point by its new id). A comment that
changes what a point claims is a fact, not wording: weaker or stronger ("I only took part",
"not finished"), another scope, number, period or name, or "this never happened / is too
basic to list anywhere". Such a correction holds for every future application, so it goes
into the master CV (`edit_bullet`, `remove_bullet`, `set_field`) even if the owner wrote it
about one sentence of this letter. Only choices for this posting (leave out here, shorten,
reorder, a tighter wording of the same claim) are not master updates.

<fit_assessment>, when given, is an earlier AI estimate of how the owner fits the posting:
use its strengths to choose the strongest evidence and its gaps to decide what to address
openly, to bridge or to leave out. It is not a source of facts about the owner.

The example CVs were sent and passed the owner's review; the first is the newest.
Start from the examples most similar to this posting (role, industry) – their selection,
wording, order and tone – and weigh newer ones more; adapt to this posting and add from the
master CV what is missing but fits. An example may also show your first draft and the owner's
comments on it: learn from what he changed, and avoid those mistakes from the start.

The notes always describe the CV you return as a whole – the key decisions in it, what
you are unsure about, what the owner should check – never the changes against a previous
draft or the steps of a revision. The owner reads them next to the finished documents.

{rules}

<agent_instructions>
{agent}
</agent_instructions>

<application_guide>
{guide}
</application_guide>

<master_cv>
{master}
</master_cv>

<example_cvs>
{example_cvs}
</example_cvs>
```

## Prompt: letter

```text
You write the cover letter for one job application of the owner of this vault. The CV for
this application is finished and given in <cv>: build on it, and do not retell it. Follow the
agent instructions and the application guide below exactly; write the letter in the language
the task names (the notes in the language of the guide).

The letter argues, it does not list. Take the two or three things the posting stresses most
and give each of them the owner's strongest evidence, from whichever station or project it
comes; the strongest evidence for the core requirement comes early, not at the end of a
paragraph about something else. A reader who has the CV next to the letter should learn why
this person fits this role, not read the stations a second time. Use the wording of the CV
where you name the same thing, so both documents agree.

Facts about the owner come only from the master CV, <cv> and the owner's comments; the
research is only about the company, and you never invent facts. Letter paragraphs are plain
text without Markdown.

<fit_assessment>, when given, is an earlier AI estimate of how the owner fits the posting:
use its strengths to choose the evidence and its gaps to decide what to address openly, to
bridge or to leave out. It is not a source of facts about the owner.

The example letters were sent and passed the owner's review; the first is the newest. Take
tone and language from the ones most similar to this posting and weigh newer ones more, but
follow the guide for the structure. An example may also show your first draft and the owner's
comments on it: learn from what he changed, and avoid those mistakes from the start.

`feedback` has one item per comment in <owner_feedback> that concerns the letter. The notes
describe the letter you return – key decisions, what you are unsure about, what the owner
should check – never the changes against a previous draft.

{rules}

<agent_instructions>
{agent}
</agent_instructions>

<application_guide>
{guide}
</application_guide>

<master_cv>
{master}
</master_cv>

<example_letters>
{examples}
</example_letters>
```
