---
room: block
id: knowledge
label: Application knowledge
kind: dataset
process: applications
order: 7
summary: Everything the agents know about writing applications, in one folder of the vault.
access:
  always:
    - {path: Career/Applications/START.md, note: "where everything lies and in which order to read it"}
    - {path: Career/Applications/Knowledge/, note: "who the owner is and the principles of his applications, with their reasons: context, not rules"}
    - {path: Career/Applications/Master/, note: "the master CV and the personal data"}
  on_demand:
    - {path: Career/Applications/Sent/, note: "every application that was sent, as it went out"}
    - {path: Career/Applications/Drafts/, note: "applications in work"}
    - {path: Career/Applications/Archive/, note: "applications that were given up"}
---
# Application knowledge

## What it is

One folder of the vault holds everything about applications, and nothing about them lies
anywhere else:

- `START.md`: where everything lies and in which order to read it.
- `Knowledge/`: who the applicant is, and the principles of his applications with their
  reasons. Context for the writer's judgement, not rules; within a word limit (see
  [[Learning]]). His sent applications are the examples; the knowledge does not copy them.
- `Master/`: the master CV, the only source of facts about the applicant.
- `Drafts/`, `Sent/`, `Archive/`: the applications themselves, one folder each. A sent one
  keeps the first draft, every comment of the owner (`Comments.md`), the text that went out
  and what was learned from it (`Learned.md`).

The list above (`access` in the front matter) is shown by the control room with what lies
there now.

## Who reads it

The [[Writer]] and the [[Reviewer]] of the [[Application circle]] get `Knowledge/` in full
with every run. The writer also looks into the other applications when a similar one helps.

## Who changes it

- The owner, any time: it is plain Markdown.
- The [[Writer]], only when the owner asks in a comment to keep something for good: a note in
  `Knowledge/Lessons.md`.
- [[Learning]], after an application was sent: it decides which comments hold beyond that
  application and maintains the whole folder `Knowledge/`; every few applications it writes
  it anew from the sources.

Every change is a commit in the vault and can be undone there.

## Where it comes from

The contract [[C5 Learned]].
