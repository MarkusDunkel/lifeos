---
id: JB-02
titel: Pipeline Bewerbungen – Contracts C1 bis C4
status: bereit
---

## Zweck
Die vier festen Übergaben des Bewerbungsprozesses. Jede Bewerbung hinterlässt an jeder Verbindung einen
Contract, an dem sich ablesen lässt, ob die Übergabe geklappt hat.

## Verhalten
Pipeline: Inserate → (C1) Bewerbung starten → (C2) Bewerbungs-Kreis → (C3) Absenden/Archiv → (C4) Beispiele.

| Contract | Inhalt | Rot, wenn … |
|---|---|---|
| C1 Bewerbung gestartet | Inserat-Snapshot, Firma, Ordner, Ticket in *New* | Ordner oder Snapshot fehlt |
| C2 Auftrag an den Kreis | Ticket in *Active*, nummerierte Kommentare von Markus | der Kreis hat nach der Frist nicht begonnen |
| C3 Ergebnis | Lebenslauf und Anschreiben als PDF, Ticket in *In Review* | ein PDF fehlt, oder der Kreis endet rot |
| C4 Archiv | PDFs eingefroren, Brief und Lebenslauf als Beispiele abgelegt | das Einfrieren ist fehlgeschlagen |

- Der Job-Matcher gehört nicht zum Piloten.
- Kommentiert Markus nach dem Review und zieht das Ticket wieder auf *Active*, entsteht ein neuer Auftrag
  (C2) mit seinen Kommentaren.
- C1 und C4 gelten unabhängig vom Schalter des Kreises (JB-03); „Bewerbung starten“ und „Absenden/Archiv“
  arbeiten fachlich wie bisher und schreiben zusätzlich ihre Contracts.

## Akzeptanzbeispiele
- AK-1: Angenommen, ich starte auf der Jobs-Seite eine Bewerbung für das Inserat „Data Engineer“ der
  Nordwind Analytics GmbH, wenn ich danach den Kontrollraum v2 öffne, dann ist C1 dieser Bewerbung grün
  und nennt Firma „Nordwind Analytics GmbH“, den Ordner, den Inserat-Snapshot und das Ticket in *New*.
- AK-2: Angenommen, beim Start der Bewerbung für „Alpenblick Software AG“ konnte kein Inserat-Snapshot
  abgelegt werden, wenn ich C1 ansehe, dann ist er rot mit dem Grund „Snapshot fehlt“.
- AK-3: Angenommen, Markus zieht Ticket #412 um 10:00 nach *Active* und es trägt zwei Kommentare von
  ihm, wenn ich C2 öffne, dann nennt er das Ticket in *Active* und die Kommentare als Nr. 1 und Nr. 2,
  und die Frist 10:30.
- AK-4: Angenommen wie AK-3 und der Kreis beginnt bis 10:30 nicht, dann ist C2 rot (siehe FN-01.03 AK-1).
- AK-5: Angenommen, der Kreis für #412 endet bestanden, beide PDFs liegen vor und das Ticket steht in
  *In Review*, wenn ich C3 öffne, dann ist er grün und verweist auf Lebenslauf-PDF und Anschreiben-PDF.
- AK-6: Angenommen, der Kreis für #415 endet, weil die Höchstzahl an Runden erreicht ist, wenn ich C3
  ansehe, dann ist er rot mit dem Grund „Kreis endete rot: Höchstzahl an Runden“.
- AK-7: Angenommen, der Kreis für #412 endet bestanden, aber das Lebenslauf-PDF ließ sich nicht erzeugen,
  wenn ich C3 ansehe, dann ist er rot mit dem Grund „Lebenslauf-PDF fehlt“.
- AK-8: Angenommen, Markus zieht #412 nach *Sent* und das Einfrieren gelingt, wenn ich C4 öffne, dann ist
  er grün und nennt die eingefrorenen PDFs sowie Brief und Lebenslauf unter den Beispielen.
- AK-9: Angenommen, Markus zieht #415 nach *Sent* und das Einfrieren schlägt fehl, wenn ich C4 ansehe,
  dann ist er rot mit dem Grund „Einfrieren fehlgeschlagen“.
- AK-10: Angenommen, #412 stand in *In Review* (C2 und C3 grün, Lauf 7), wenn Markus zwei neue Kommentare
  schreibt und das Ticket auf *Active* zieht, dann zeigt C2 den neuen Auftrag mit diesen Kommentaren, C3
  ist nicht mehr grün, bis der neue Lauf endet, und Lauf 7 bleibt mit seinen Contracts abrufbar.

## Annahmen der KI
- A-65.8 (offen, PR #PRNUM): Fristen. C1: sofort beim Start der Bewerbung. C2: 30 Minuten ab Ticket in
  *Active* (aus dem Beispiel der Anforderung). C3: 60 Minuten ab Beginn des Kreises. C4: 30 Minuten ab
  Ticket in *Sent*.
- A-65.27 (offen, PR #PRNUM): „Lebenslauf und Anschreiben als PDF“ in C3 heißt: Der Kreis erzeugt am
  Ende beide PDFs und legt sie beim Lauf ab (außerhalb des Vaults, wie die eingefrorenen PDFs); C3
  verweist darauf. Heute entstehen die PDFs erst auf der Review-Seite und werden erst bei *Sent*
  gespeichert. Die Review-Seite bleibt, wie sie ist.
- A-65.29 (offen, PR #PRNUM): Die Quelle „Inserate“ hat im Piloten keinen eigenen Contract; wie die
  Inserate entstehen (Sammeln, Matcher), bleibt im alten Raum.

## Offene Fragen
- Welche Fristen gelten für C1, C3 und C4 (A-65.8)?
- Wo liegt das PDF, auf das C3 verweist (A-65.27)? Alternative: C3 prüft nur, dass sich beide Dokumente
  mit zulässiger Seitenzahl erzeugen lassen, ohne sie zu speichern.
