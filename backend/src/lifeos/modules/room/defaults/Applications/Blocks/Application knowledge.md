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
    - {path: Career/Applications/Knowledge/, note: "the applicant, what a good letter and a good CV are, the lessons, approved passages, the quality bar"}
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
- `Knowledge/`: who the applicant is, what a good cover letter and a good CV are, the lessons
  from every review so far, passages the owner approved, and the quality bar.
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
- The [[Writer]], after a review round: a short note under the heading for new lessons in
  `Knowledge/Lessons.md`.
- [[Learning]], after an application was sent: it reworks the whole folder `Knowledge/`.

Every change is a commit in the vault and can be undone there.

## Where it comes from

The contract [[C5 Learned]].
