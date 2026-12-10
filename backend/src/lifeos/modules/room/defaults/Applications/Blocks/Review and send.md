---
room: block
id: review-and-send
label: Review and send
kind: actionable
process: applications
order: 5
summary: Waits for the owner. He reads the application, corrects it and sends it himself.
---
# Review and send

## What it is

A step of the owner. The finished application waits in the column **In Review**.

## What the owner does

He reads CV and cover letter on the review page. Then one of two things:

- He comments and moves the ticket back to Active. The circle runs again with his comments
  ([[Start writing]]).
- He sends the application himself and moves the ticket to **Sent**. LifeOS never sends.

## Hands over

When the ticket arrives in Sent, the code moves the application to `Sent/` and freezes the
documents: the contract [[C4 Archive]]. Sending is also the owner's verdict that the
application is good: [[Learning]] then works out what it teaches.
