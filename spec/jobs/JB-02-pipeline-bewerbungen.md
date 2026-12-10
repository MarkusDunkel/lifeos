---
id: JB-02
titel: Pipeline Bewerbungen – Contracts C1 bis C4
status: bereit
---

## Zweck
Die vier festen Übergaben des Bewerbungsprozesses. Jede Bewerbung hinterlässt an jeder Verbindung einen
Contract, an dem sich ablesen lässt, ob die Übergabe geklappt hat.

## Verhalten
- Seit r45 stehen Felder, Fristen, Kriterien und Reparaturen von C1 bis C4 in ihren Dateien im Vault
  (FN-01.09). C1 endet am Actionable „Start writing“, C3 am Actionable „Review and send“ (FN-01.11).
Pipeline: Inserate → (C1) Bewerbung starten → (C2) Bewerbungs-Kreis → (C3) Absenden/Archiv → (C4) Beispiele.

| Contract | Inhalt | Rot, wenn … |
|---|---|---|
| C1 Bewerbung gestartet | Inserat-Snapshot, Firma, Ordner, Ticket in *New* | Ordner oder Snapshot fehlt |
| C2 Auftrag an den Kreis | Ticket in *Active*, nummerierte Kommentare des Betreibers | der Kreis hat nach der Frist nicht begonnen |
| C3 Ergebnis | Lebenslauf und Anschreiben als PDF, Ticket in *In Review* | ein PDF fehlt, oder der Kreis endet rot |
| C4 Archiv | PDFs eingefroren, Brief und Lebenslauf als Beispiele abgelegt | das Einfrieren ist fehlgeschlagen |

- Der Job-Matcher gehört nicht zum Piloten.
- Kommentiert der Betreiber nach dem Review und zieht das Ticket wieder auf *Active*, entsteht ein neuer
  Auftrag (C2) mit seinen Kommentaren.
- Fristen: C1 sofort beim Start der Bewerbung. C2 30 Minuten ab Ticket in *Active*. C3 60 Minuten ab
  Beginn des Kreises. C4 30 Minuten ab Ticket in *Sent*.
- Der Kreis erzeugt Lebenslauf und Anschreiben als PDF am Ende jedes Laufs und legt sie beim Lauf ab
  (außerhalb des Vaults, wie die eingefrorenen PDFs). C3 prüft, dass sie vorliegen, und verweist darauf.
  Die Review-Seite ändert sich dadurch nicht (PG-02).
- Ein rot beendeter Kreis geht trotzdem nach *In Review*, mit Kommentar am Ticket; C3 ist dann rot (JB-04).
- In der Pipeline erscheinen C1 bis C4 als Sammelansicht über alle laufenden Bewerbungen (FN-01.01).
- C1 und C4 gelten unabhängig vom Schalter des Kreises (JB-03); „Bewerbung starten“ und „Absenden/Archiv“
  arbeiten fachlich wie bisher und schreiben zusätzlich ihre Contracts.

## Akzeptanzbeispiele
- AK-1: Angenommen, ich starte auf der Jobs-Seite eine Bewerbung für das Inserat „Data Engineer“ der
  Nordwind Analytics GmbH, wenn ich danach den Kontrollraum v2 öffne, dann ist C1 dieser Bewerbung grün
  und nennt Firma „Nordwind Analytics GmbH“, den Ordner, den Inserat-Snapshot und das Ticket in *New*.
- AK-2: Angenommen, beim Start der Bewerbung für „Alpenblick Software AG“ konnte kein Inserat-Snapshot
  abgelegt werden, wenn ich C1 ansehe, dann ist er rot mit dem Grund „Snapshot fehlt“.
- AK-3: Angenommen, Ticket #412 wird um 10:00 nach *Active* gezogen und trägt zwei Kommentare des
  Betreibers, wenn ich C2 von #412 öffne, dann nennt er das Ticket in *Active* und die Kommentare als Nr. 1 und Nr. 2,
  und die Frist 10:30.
- AK-4: Angenommen wie AK-3 und der Kreis beginnt bis 10:30 nicht, dann ist C2 rot (siehe FN-01.03 AK-1).
- AK-5: Angenommen, der Kreis für #412 endet bestanden, beide PDFs liegen vor und das Ticket steht in
  *In Review*, wenn ich C3 öffne, dann ist er grün und verweist auf Lebenslauf-PDF und Anschreiben-PDF.
- AK-6: Angenommen, der Kreis für #415 endet, weil die Höchstzahl an Runden erreicht ist, wenn ich C3
  ansehe, dann ist er rot mit dem Grund „Kreis endete rot: Höchstzahl an Runden“.
- AK-7: Angenommen, der Kreis für #412 endet bestanden, aber das Lebenslauf-PDF ließ sich nicht erzeugen,
  wenn ich C3 ansehe, dann ist er rot mit dem Grund „Lebenslauf-PDF fehlt“.
- AK-8: Angenommen, #412 wird nach *Sent* gezogen und das Einfrieren gelingt, wenn ich C4 öffne, dann ist
  er grün und nennt die eingefrorenen PDFs sowie Brief und Lebenslauf unter den Beispielen.
- AK-9: Angenommen, #415 wird nach *Sent* gezogen und das Einfrieren schlägt fehl, wenn ich C4 ansehe,
  dann ist er rot mit dem Grund „Einfrieren fehlgeschlagen“.
- AK-10: Angenommen, #412 stand in *In Review* (C2 und C3 grün, Lauf 7), wenn der Betreiber zwei neue
  Kommentare schreibt und das Ticket auf *Active* zieht, dann zeigt C2 den neuen Auftrag mit diesen Kommentaren, C3
  ist nicht mehr grün, bis der neue Lauf endet, und Lauf 7 bleibt mit seinen Contracts abrufbar.
- AK-11: Angenommen, der Kreis für #412 beginnt um 10:05 und hat bis 11:05 kein Ergebnis geliefert, wenn
  ich C3 von #412 um 11:06 ansehe, dann ist er rot mit dem Grund „Frist überschritten“.
- AK-12: Angenommen, #412 wird um 14:00 nach *Sent* gezogen und die PDFs sind bis 14:30 nicht
  eingefroren, wenn ich C4 von #412 um 14:31 ansehe, dann ist er rot mit dem Grund „Frist überschritten“.
- AK-13: Angenommen, der Kreis für #415 endet rot (Höchstzahl an Runden), wenn ich das Ticket und C3
  ansehe, dann steht #415 in *In Review* mit einem Kommentar zum Stoppgrund, beide PDFs des letzten
  Stands liegen beim Lauf, und C3 ist rot.

## Annahmen der KI
- A-65.29 (offen, PR #68): Die Quelle „Inserate“ hat im Piloten keinen eigenen Contract; wie die
  Inserate entstehen (Sammeln, Matcher), bleibt im alten Raum.

## Offene Fragen
- Was zeigen C2 und C3, solange der Schalter des Kreises aus ist? Siehe FN-01.08, A-65.37.
