---
id: PG-02
titel: Review
status: bestand
---

## Zweck
Der Betreiber prüft, was ein Agent übergibt – vor allem Anschreiben und Lebenslauf einer Bewerbung –,
kommentiert es, ändert kleine Dinge selbst und schickt beides als Feedback an den Agenten zurück.

## Aufbau
- Die Seite liegt unter `/reviews`: links die Liste der Pakete (`review.yaml`), rechts das gewählte Paket
  mit einem Reiter pro Dokument.
- Ein Dokument zeigt den Text, daneben die Ansicht (PDF oder Markdown) und rechts die Spalte mit den
  Kommentaren der Feedback-Runde. Text und Ansicht teilen sich die Breite über einen Trenner (FN-02.01).
- Kommentare entstehen im Feedback-Modus: Text markieren, einen Block wählen oder im PDF einen Bereich
  aufziehen. „Send feedback“ schickt alle offenen Kommentare an das Ticket.
- Texte von Anschreiben und Lebenslauf lassen sich direkt ändern; jede Änderung steht im Feedback
  (FN-02.02).
- Gesendete Pakete sind eingefroren und nur noch lesbar.

## Annahmen der KI
- Keine.

## Offene Fragen
- Kommentieren, Bereiche im PDF und „Send feedback“ gab es vor dem Baum; ihre Knoten fehlen noch.
