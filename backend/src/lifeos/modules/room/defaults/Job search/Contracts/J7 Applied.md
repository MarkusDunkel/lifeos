---
room: contract
id: J7
code: J7
label: Applied
process: jobs
sender: suggestions
receiver: start
summary: An application was started to a posting of the pool; it says whether the posting had been suggested.
trigger: Written once, when the owner starts an application to a posting of the pool.
fields:
  - {key: posting, label: Posting, required: true}
  - {key: ticket, label: Ticket, required: true}
  - {key: suggestion, label: Suggested on, required: false}
---
# J7 · Applied

## Meaning

The owner chose a posting. This is the only signal the job search learns from: what he applies
to, compared with what was suggested to him in the same living scenario and the same days.

An application to a posting that was never suggested (found in the catalogue or on the map)
says where the posting stopped in the chain; the Jobs page shows it at the application.

## Subject

One state per application, like the contracts of the application chain. Applications to
postings pasted by hand or assigned by the employment service have no J7.
