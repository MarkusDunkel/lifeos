---
id: JB-04
titel: Prüfer des Bewerbungs-Kreises
status: bereit
---

## Zweck
Einer ist für die Qualität des Bewerbungsprozesses zuständig. Bis r43 war das ein Kreis-Manager mit
Leser und Lektor; seit r44 (08.12.) ist es ein einzelner Prüfer. Hintergrund: Ein allgemeiner Prüfauftrag
hat in der Vergangenheit einen schwachen Brief mit allen Prüfpunkten bestehen lassen, weil er Regeln
prüfte und nicht Überzeugungskraft. Mehrere urteilende Stufen haben in der Probe aber mehr Rauschen als
Qualität gebracht.

## Verhalten
- Seit r45 steht der Prompt des Reviewers in seinem Baustein im Vault, und sein Contract (A3) nennt die
  Stände der Definitionen, nach denen er geurteilt hat (FN-01.09).
- In der Mitte des Kreises sitzt der Prüfer. Er prüft den Entwurf des Schreibers einmal und schreibt
  nicht selbst.
- Er nutzt standardmäßig ein anderes Modell als der Schreiber, damit sein Blick unabhängig ist.
- Er sieht alles: Inserat, Recherche, Master-Lebenslauf, Leitfaden, die versendeten Bewerbungen mit
  Erstentwurf und den Korrekturen des Betreibers, die Maßstäbe, die Kommentare des Betreibers, den roten
  Faden des Schreibers, beide Dokumente als Text und die Seiten als Bilder.
- Neben den Bildern steht als Text, was der Code gemessen hat: die Seiten beider Dokumente, wie weit die
  letzte Lebenslauf-Seite gefüllt ist, die Reihenfolge der Bilder (zuerst das Anschreiben, dann die
  Lebenslauf-Seiten) und welche festen Prüfungen trotz Selbstkorrektur offen sind. Dem Gemessenen
  vertraut er mehr als seinem Eindruck von den Bildern.
- Er liest zweimal: einmal mit dem Maßstab des Betreibers (so gut wie die versendeten?), einmal aus
  Sicht der Person, die einstellt (wo verliert sie das Interesse, wo zweifelt sie?).
- Er liefert:
  - höchstens fünf Punkte für den Schreiber, die wichtigsten zuerst, je mit Dokument, Stelle, Zitat,
    Problem, konkreter Änderung und Blickwinkel (Betreiber oder Firma); mehr kappt der Code;
  - ob jede Aussage verteidigbar ist, und die Aussagen, die es nicht sind;
  - fehlende oder falsche Firmenfakten, die die Recherche vor der Überarbeitung nachschlägt;
  - Grenzen, die keine Änderung der Dokumente beheben kann (Lücken, die der Master nicht schließt,
    Vorlage, Absenderadresse); sie gehen in den Bericht, nicht an den Schreiber;
  - eine Note je Agent nach dessen Maßstab, den Vergleich mit den versendeten Bewerbungen und ob die
    Firma einladen würde, je 1–5, nur zur Information;
  - eine Zusammenfassung für den Betreiber.
- **Entscheidung im Code:** Keine Punkte, alles verteidigbar und keine fehlenden Fakten: angenommen, das
  Ticket geht nach *In Review*. Sonst überarbeitet der Schreiber einmal, vorher die Recherche, wenn
  Fakten fehlen. Neu geschrieben wird nur das Dokument, das die Punkte nennen; nicht verteidigbare
  Aussagen betreffen beide.
- Nach der Überarbeitung prüft niemand noch einmal. Bestehen die festen Prüfungen, endet der Lauf grün
  („revised once after the review“); sonst rot mit den offenen Befunden im Bericht.
- Kann der Entwurf nicht gerendert werden, geht er ohne Prüfung mit den Befunden der festen Prüfungen an
  den Schreiber zurück.
- Harte Grenzen: eine Überarbeitung (`revisions`), Budget je Lauf zum Listenpreis. Das Budget wird vor
  der Überarbeitung geprüft; ist es erreicht, endet der Kreis rot.
- Ein rot beendeter Kreis geht trotzdem nach *In Review*, mit einem Kommentar am Ticket, der Stoppgrund
  und Lauf nennt.
- Jeder Kommentar des Betreibers wird von genau einem Agenten behandelt. Der Prüfer ordnet sie vor dem
  ersten Agenten zu („0 Order“). Sein Contract zeigt, welcher Agent welchen Kommentar übernommen hat;
  ein nicht umgesetzter Kommentar wird ein Punkt für die Überarbeitung.
- Je Lauf bleiben gespeichert: die Noten je Agent, das Urteil, die Punkte, die Zahl der Überarbeitungen
  und ob die Bewerbung abgeschickt wurde.
- Die Maßstäbe je Agent (Recherche, Schreiber) sind Texte, die der Betreiber im Vault pflegt; der
  Contract zeigt, nach welchem Stand bewertet wurde.
- Auch der Prüfer hat einen Contract:

| Felder im Contract | Rot, wenn … |
|---|---|
| Noten je Agent, Punkte für den Schreiber, Urteil (verteidigbar, Vergleich, Einladung, Grenzen) und das Urteil als Dokument, Entscheidung, Grenzen des Laufs (Überarbeitungen, Budget), Kosten, Kommentare mit dem Agenten, der sie übernommen hat | Budget erreicht, oder feste Prüfungen scheitern nach der Überarbeitung |

- Der Prüfer schreibt Ereignisse wie die Agenten und liest Contracts und Ereignisse über dieselbe
  Schnittstelle wie die Oberfläche (JB-01).

## Akzeptanzbeispiele
- AK-1: Angenommen, der Prüfer hat zu Lauf 7 keinen Punkt, alles ist verteidigbar und keine Tatsache
  fehlt, dann ist sein Contract grün mit „accepted: no point for the writer“, und das Ticket geht nach
  *In Review*.
- AK-2: Angenommen, der Prüfer nennt zwei Punkte zum Anschreiben, dann schreibt der Schreiber nur das
  Anschreiben neu, die Recherche läuft nicht, der Prüfer prüft nicht noch einmal, und am Ticket steht
  „revised once after 2 point(s) of the reviewer“ mit beiden Punkten.
- AK-3: Angenommen, der Prüfer nennt einen Punkt zum Lebenslauf und einen zum Anschreiben, dann schreibt
  der Schreiber beide neu, und jeder Aufruf bekommt nur die Punkte seines Dokuments.
- AK-4: Angenommen, der Prüfer nennt eine fehlende Firmentatsache, dann schlägt die Recherche sie nach,
  danach überarbeitet der Schreiber das Anschreiben.
- AK-5: Angenommen, der Prüfer nennt eine Aussage, die der Master nicht trägt, dann überarbeitet der
  Schreiber beide Dokumente, und das Urteil zeigt „verteidigbar: nein“.
- AK-6: Angenommen, die zweite Lebenslauf-Seite bleibt auch nach der Überarbeitung zu leer, dann endet
  der Kreis rot mit „the fixed checks still fail after the revision“, der Prüfer-Contract ist rot, C3 ist
  grün mit dem Vermerk „open findings“, und am Ticket steht der offene Befund.
- AK-7: Angenommen, die Kosten des Laufs erreichen das Budget vor der Überarbeitung, dann endet der Kreis
  rot mit Stoppgrund „budget … reached“, und die Überarbeitung läuft nicht.
- AK-8: Angenommen, der Lebenslauf hat zwei Seiten, wenn der Prüfer urteilt, dann steht in seinem
  Auftrag „Cover letter: 1 page(s). CV: 2 page(s).“, wie weit die zweite Seite gefüllt ist und dass die
  Bilder mit dem Anschreiben beginnen.
- AK-9: Angenommen, der Prüfer nennt „keine Erfahrung mit RAG“ als Grenze, dann steht sie im Bericht am
  Ticket, und der Schreiber bekommt sie nicht.
- AK-10: Angenommen, #412 trägt die Kommentare Nr. 1 „Nutzen sie dbt?“ und Nr. 2 „Absatz 2 kürzer“, wenn
  der Lauf endet und ich den Prüfer-Contract öffne, dann steht dort „Nr. 1 → Recherche, Nr. 2 → Schreiber“.
- AK-11: Angenommen, der Schreiber setzt Kommentar Nr. 1 nicht um, dann sieht der Prüfer das als offene
  feste Prüfung, und der Schreiber bekommt es in der Überarbeitung als Punkt.

## Annahmen der KI
- A-R44.5 (offen, Umbau r44 vom 2026-12-08): Ein Prüfer ersetzt Manager, Lektor und Leser (JB-03,
  A-R44.1). Er nutzt das Standardmodell (Opus), der Schreiber Fable.
- A-R44.6 (offen, r44): Die Entscheidung trifft der Code, nicht das Modell: Punkte, nicht verteidigbare
  Aussagen oder fehlende Fakten führen zur Überarbeitung, sonst wird angenommen. Die Noten (Agenten,
  Vergleich, Einladung) entscheiden nichts. Anlass: In r43 hielten Lücken, die der Master nicht schließt,
  die Einladung unter 4, und Annehmen war unmöglich.
- A-R44.7 (offen, r44): Höchstens fünf Punkte. Mehr Punkte verwässern die Überarbeitung; der Prüfer soll
  wählen.
- A-R43.7 (ersetzt am 08.12. durch A-R44.6; Umbau r43 vom 2026-12-08): Die Annahme-Regel verlangt
  zusätzlich zu A-R42.x den Vergleich mit den versendeten Bewerbungen (mindestens 4 von 5) und die
  Einladung durch den Leser (mindestens 4 von 5).
- A-R43.8 (ersetzt am 08.12. durch A-R44.2): „Keine Verbesserung“ vergleicht je Runde zuerst, ob alles
  verteidigbar ist, dann die Einladung des Lesers, dann den Vergleich mit den versendeten Bewerbungen.
- A-R42.7 (offen, Bau r42 vom 2026-12-07): Das Budget zählt zum Listenpreis der Modelle, auch wenn der
  Lauf über das Abo läuft. Sonst wären die Kosten immer 0 € und die Grenze griffe nie.
- A-R42.8 (ersetzt am 08.12. durch A-R43.8): „Keine Verbesserung“ vergleicht je Runde die Zahl der
  Agenten, die nicht bestehen, und danach die Gesamtsicht.
- A-R42.9 (ersetzt am 08.12. durch A-R44.2): Endet der Kreis rot, geht der am besten bewertete Entwurf
  nach *In Review*, nicht der letzte.
- A-R42.10 (offen, Bau r42): Endet der Kreis rot, liegen aber beide PDFs vor, ist C3 grün mit dem
  Vermerk „open findings“; rot ist der Contract des Prüfers. C3 sagt, ob die Übergabe an den Betreiber
  stattfand, der Prüfer-Contract, ob die Qualität reicht. So zeigt die Pipeline eine Störung an genau
  einer Stelle.
- A-R42.12 (offen, Bau r42): Die „gelesen“-Prüfung eines Agenten-Contracts ist das Urteil des Prüfers
  („Reviewer: score n of 5“ oder sein Befund), die „geschrieben“-Prüfung sind die festen Prüfungen.
- A-65.20, A-65.22, A-65.28, A-65.39 (ersetzt am 08.12. durch A-R44.2 und A-R44.6): Regeln für Runden,
  „keine Verbesserung“ und Nacharbeit ab einem Agenten. Mit einer einzigen Überarbeitung entfallen sie.

## Offene Fragen
- Reicht eine Überarbeitung, oder soll der Betreiber nach einigen Läufen eine zweite erlauben
  (`revisions: 2`)? Die Option ist da; entschieden wird nach den nächsten echten Bewerbungen.
