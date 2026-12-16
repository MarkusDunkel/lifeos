---
room: index
---
# Control Room

This folder is what the control room knows. The page at `/control-room` shows these files and
links back to them; the code reads them every time it checks a contract. Change a file here and
the control room changes with it, without a deploy.

## The model

There are two things, and nothing else.

- A **block** is a place where something happens or lies. There are four kinds: a **source**
  (where data comes from), a **process** (work done by code or by an agent), a **dataset**
  (what is kept), and an **actionable** (something waiting for the owner).
- A **contract** is the handover between two blocks. Exactly one contract lies between two
  blocks. It says what the sender must hand over, by when, and how to tell that it did.

A process can have an inside. The inside is again made of blocks and contracts. An agent is a
process block on the inside of another process. Clicking a process with an inside opens it.

## Colours

A contract has one colour per application. A contract about days (`subject: day`, the job
search) has one colour per day instead: the search runs every day whether an application is
under way or not, and the chain shows the newest day. The colours are explained in
[[Vocabulary]]. Red is the only fault signal: a criterion failed or a deadline passed. A red contract always names the
criterion that failed, how to fix it and the repair that picks the work up again.

## The files

- `Vocabulary.md`: colours, kinds of fault, repairs, kinds of block.
- One folder per chain of processes, with `Blocks/` and `Contracts/`: `Job search/` (job
  boards to suggestions) and `Applications/` (start an application to learning). The page
  shows one row per chain; the job search hands over to the applications in
  [[J7 Applied]].
- The inside of a process is a folder with its name, again with `Blocks/` and `Contracts/`.

Every file has a front matter for the machine and a text for people and agents. A file is
found by `room:` and `id:` in its front matter, so it can be renamed and moved inside this
folder. If a file is missing or broken, the starter version that ships with the app applies,
and the control room says so.

## What is in a contract file

- `sender`, `receiver`: the two blocks.
- `subject`: what one state is about, `ticket` (an application, the default) or `day`.
- `deadline_minutes`: how long the receiver may take before the contract turns red.
- `fields`: what is handed over. A `required` field must be there; a `reference` field must
  point to a document that exists.
- `criteria`: what makes the contract green. Each names a `check` (the logic, in code), its
  `params` (the thresholds, here), a `text` (what it means), and a `fix` (what to do when it
  fails).

## What is in a block file

`kind`, `process` (the chain it belongs to), `parent` (the process it lies inside, if any) and
`order`. An agent's block also holds its model, its effort and its prompt: the exact text the
model gets. The blocks of the job search hold its numbers of the day as well.

## Where the live state is

Which application stands where, the runs and the events are not in these files. They are in
the database of the vault (`.lifeos/lifeos.db`). The page and every agent read them through the
same interface: `/api/room/pipeline`, `/api/room/reds`, `/api/room/definitions`.
