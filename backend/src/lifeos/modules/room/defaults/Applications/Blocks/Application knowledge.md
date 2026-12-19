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
    - {path: Career/Applications/Knowledge/, note: "who the owner is and what he decided, with the reasons: context, not rules; shared by both pairs"}
    - {path: Career/Applications/Pairs/, note: "the two pairs that write every application: each a writer, an editor and their own principles"}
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
- `Knowledge/`: who the applicant is and what he decided, with the reasons. Context for the
  writers' judgement, not rules; within a word limit (see [[Learning]]). Both pairs read it.
- `Pairs/`: the two pairs that write every application. A pair is a writer and an editor that
  belong together, with their own prompts (`Writer.md`, `Editor.md`), their own principles of
  writing and a version number (`Pair.md`). The owner compares their candidates blind and
  chooses; see [[Pair learning]].
- `Master/`: the master CV, the only source of facts about the applicant.
- `Drafts/`, `Sent/`, `Archive/`: the applications themselves, one folder each. A sent one
  keeps the first draft, every comment of the owner (`Comments.md`), the text that went out
  and what was learned from it (`Learned.md`).

The list above (`access` in the front matter) is shown by the control room with what lies
there now.

## Who reads it

The writer of each pair gets `Knowledge/` and its pair's own files in full with every run,
and looks into the other applications when a similar one helps. The editors read nothing but
the posting and the writer's documents.

## Who changes it

- The owner, any time: it is plain Markdown.
- The [[Writer]], only when the owner asks in a comment to keep something for good: a note in
  `Knowledge/Lessons.md`.
- [[Learning]], after an application was sent: it decides which comments hold beyond that
  application and maintains the whole folder `Knowledge/`; every few applications it writes
  it anew from the sources. It never changes a pair.
- [[Pair learning]]: one change to the pair that clearly loses, with a new version number.

Every change is a commit in the vault and can be undone there.

## Where it comes from

The contract [[C5 Learned]].
