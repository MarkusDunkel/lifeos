---
room: vocabulary
statuses:
  green:
    label: Fulfilled
    meaning: Every criterion of the contract passed.
  running:
    label: Under way
    meaning: The contract is due and its deadline still runs, or its agent is working.
  grey:
    label: Not yet
    meaning: Nothing is due. The step before it has not happened, or an input changed and the contract is no longer valid.
  red:
    label: Broken
    meaning: A criterion failed or the deadline passed. Red is the only fault signal.
faults:
  technical:
    label: Technical fault
    meaning: The step broke with an error, a usage limit or a timeout. Nothing is wrong with the content.
  quality:
    label: Quality fault
    meaning: The step ran, but a criterion of the contract did not pass.
  missing:
    label: Missing
    meaning: The deadline passed and nothing arrived.
repairs:
  recreate-snapshot:
    label: Recreate the posting snapshot
    does: Fetches the posting again and writes Posting.md into the application folder. Then checks the contract again.
  retry-freeze:
    label: Retry freezing the documents
    does: Moves the sent application to the folder Sent and stores its PDFs in the file store. Then checks the contract again.
  retry-learning:
    label: Run the learning again
    does: Makes the learning due once more. The learning agent takes the sent application at its next round and reworks the knowledge folder from the state it has then.
  restart-circle:
    label: Restart the circle
    does: Frees the ticket and moves it to Active. The agents begin a new run with research at their next round.
  resume-run:
    label: Resume the run at this agent
    does: Frees the ticket and moves it to Active. The run continues at the agent where it broke; nothing that was done is done twice.
kinds:
  source:
    label: Source
    meaning: Where data comes from.
  process:
    label: Process
    meaning: Work done by code or by an agent. A process can have an inside made of blocks and contracts.
  dataset:
    label: Dataset
    meaning: What is kept.
  actionable:
    label: Actionable
    meaning: Something waiting for the owner. The chain goes on when he acts.
counters: A counter says how many applications have this contract in that colour. Counted are applications that are open, or were closed in the last seven days. An application without a stored state of the contract counts as grey. A contract about days has no counter, it shows the colour of the newest day.
---
# Vocabulary

The words the control room uses. The page takes its labels from the front matter of this file.

## Colours

A contract has one colour per application, worked out from data when the contract is written
and again every minute for deadlines.

- **Green, fulfilled.** Every criterion passed.
- **Under way.** The contract is due and its deadline still runs, or its agent is working.
- **Grey, not yet.** Nothing is due: the step before it has not happened. Grey is not a fault.
  Grey also marks a contract that is no longer valid because an input changed.
- **Red, broken.** A criterion failed or the deadline passed. Nothing else is ever red.

A block or a chip that stands for many applications shows the worst colour among them: red
before under way before green before grey.

## Kinds of fault

- **Technical.** The step broke: an error, a usage limit, a timeout.
- **Quality.** The step ran, but a criterion did not pass.
- **Missing.** The deadline passed and nothing arrived.

## Repairs

A repair is a fixed entry point that picks the work up where it broke. It is started with the
button in the contract view, or by `POST /api/room/repair` with `{"action": …, "ticket": …}`.

- **recreate-snapshot.** Fetches the posting again and writes `Posting.md`.
- **retry-freeze.** Moves a sent application to `Sent/` and stores its PDFs.
- **retry-learning.** Makes the learning from a sent application due once more.
- **restart-circle.** Frees the ticket; the circle begins a new run with research.
- **resume-run.** Frees the ticket; the run continues at the agent where it broke.

## Kinds of block

Source, process, dataset, actionable. See [[Control Room]].

## Counters

A counter on a contract says how many applications have this contract in that colour. Counted
are applications that are open, or were closed in the last seven days.
