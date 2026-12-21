---
room: contract
id: J7
code: J7
label: Applied
process: jobs
sender: daily-picks
receiver: start
summary: An application was started to a posting of the pool; it says whether the posting had been suggested.
trigger: Written once, when an application to a posting of the pool is started, by the daily picks or by the owner.
fields:
  - {key: posting, label: Posting, required: true}
  - {key: ticket, label: Ticket, required: true}
  - {key: suggestion, label: Suggested on, required: false}
  - {key: picked, label: Picked automatically, required: false}
---
# J7 · Applied

## Meaning

An application was started to a posting: by the [[Daily picks]] (then it says why) or by the
owner himself. Nothing is learned from it.

An application to a posting that was never suggested (found in the catalogue or on the map)
says where the posting stopped in the chain; the Jobs page shows it at the application.

## Subject

One state per application, like the contracts of the application chain. Applications to
postings pasted by hand or assigned by the employment service have no J7.
