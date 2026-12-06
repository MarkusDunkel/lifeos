---
board: tasks
title: Aufgaben
project: example-owner/1
inbox: New
ai:
  pickup: Todo
  working: In Progress
  review: Review
  responsible_field: Responsible
columns:
  - {name: New, owner: Owner, description: "Eingang."}
  - {name: Todo, owner: responsible, description: "Freigegeben."}
  - {name: In Progress, owner: responsible, description: "In Arbeit."}
  - {name: Review, owner: Owner, description: "Wartet auf den Besitzer."}
  - {name: Done, owner: Owner, description: "Erledigt."}
fields:
  - {name: Responsible, type: single_select, options: [Owner], options_from: agents}
  - {name: AI, type: single_select, options: [running, blocked]}
---

# Aufgaben-Board (Beispiel)

## README

Aufgaben des Besitzers und der KI-Kollegen. Erfundenes Beispiel.
