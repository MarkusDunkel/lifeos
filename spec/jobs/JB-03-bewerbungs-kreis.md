---
id: JB-03
titel: Bewerbungs-Kreis
status: bereit
---

## Zweck
Der heutige Writer wird in einzelne Agenten mit eigenen Contracts aufgeteilt, damit sichtbar und
prüfbar ist, was jeder beigetragen hat. Er wird dabei grundlegend überarbeitet, nicht nur neu dargestellt.

## Verhalten
- Kreis: Recherche → Lebenslauf → Anschreiben, Kreis-Manager (JB-04) in der Mitte. Einstieg: Ticket in
  *Active*. Ausstieg: *In Review*.
- Die Agenten arbeiten im Uhrzeigersinn, jeder gibt an seinen Nachbarn weiter.
- Der Kreis bedeutet Wiederholung: Im Idealfall läuft er einmal durch. Reicht die Qualität nicht,
  arbeiten einzelne Agenten nach oder der ganze Kreis läuft noch einmal.
- Jeder Agent hat einen Contract:

| Agent | Felder im Contract | Rot, wenn … |
|---|---|---|
| Recherche | Quellen, Zahl der Websuchen, beantwortete Fragen aus Markus' Kommentaren | keine Quelle, oder ein Kommentar wurde nicht beantwortet |
| Lebenslauf | gewählte Master-Einträge, Seitenzahl, vorgeschlagene und abgelehnte Master-Updates | eine feste Prüfung schlägt fehl |
| Anschreiben | Wortzahl, Anforderungen mit Beleg je Absatz, Anrede | unter 350 oder über 400 Wörter, oder eine Anforderung ohne Beleg |

- Dazu steht in jedem Agenten-Contract das Ergebnis des letzten Laufs, die Bewertung durch den Manager
  und ob Nacharbeit nötig ist.
- Ändert sich die Ausgabe eines Agenten, wird der Contract seines Nachfolgers ungültig. Der Manager kann
  das mit Begründung im Contract überstimmen.
- Jeder Agent schreibt Ereignisse in den gemeinsamen Speicher (JB-01).
- Markus steht außerhalb des Kreises. Kommentiert er nach dem Review und zieht das Ticket wieder auf
  *Active*, startet ein neuer Lauf mit seinen Kommentaren als Auftrag.
- **Der neue Kreis ersetzt den heutigen Writer erst, wenn er sich bewährt hat.** Bis dahin läuft er
  hinter einem Schalter, damit echte Bewerbungen nicht von einem halbfertigen Umbau getroffen werden.

## Akzeptanzbeispiele
- AK-1: Angenommen, der Schalter ist an und Markus zieht #412 nach *Active*, wenn der Kreis einmal
  durchläuft und der Manager besteht, dann zeigt der Lauf die Schritte „1 Recherche · 2 Lebenslauf ·
  3 Anschreiben · 4 Manager ✓“, alle drei Agenten-Contracts sind grün und das Ticket steht in *In Review*.
- AK-2: Angenommen, der Schalter ist aus und Markus zieht #415 nach *Active*, dann schreibt der heutige
  Writer die Bewerbung wie bisher, und im Kontrollraum v2 entsteht kein Lauf des Kreises.
- AK-3: Angenommen, die Recherche findet zu „Nordwind Analytics GmbH“ keine Quelle, wenn ich ihren
  Contract öffne, dann ist er rot mit dem Grund „keine Quelle“ und zeigt „Websuchen: 5“.
- AK-4: Angenommen, #412 trägt die Kommentare Nr. 1 „Wie groß ist das Data-Team?“ und Nr. 2 „Nutzen sie
  dbt?“, und die Recherche beantwortet nur Nr. 1, wenn ich ihren Contract öffne, dann ist Nr. 1 als
  beantwortet mit Quelle aufgeführt, Nr. 2 als offen, und der Contract ist rot mit dem Grund
  „Kommentar 2 nicht beantwortet“.
- AK-5: Angenommen, der Lebenslauf ergibt drei Seiten, wenn ich seinen Contract öffne, dann zeigt er
  Seitenzahl „3“ und ist rot mit dem Grund „feste Prüfung: höchstens 2 Seiten“.
- AK-6: Angenommen, das Anschreiben hat 342 Wörter, dann ist sein Contract rot („unter 350 Wörter“); mit
  412 Wörtern ist er rot („über 400 Wörter“); mit 350 und mit 400 Wörtern ist er wegen der Wortzahl
  nicht rot.
- AK-7: Angenommen, das Anschreiben nennt die Anforderung „Erfahrung mit Airflow“ ohne Beleg in einem
  Absatz, wenn ich seinen Contract öffne, dann ist diese Anforderung als „ohne Beleg“ markiert und der
  Contract ist rot.
- AK-8: Angenommen, Lebenslauf und Anschreiben sind in Lauf 8 grün, wenn der Lebenslauf nacharbeitet
  und sein Ergebnis sich ändert, dann ist der Contract des Anschreibens danach als ungültig
  gekennzeichnet („ungültig seit Schritt 5“) und nicht mehr grün.
- AK-9: Angenommen, Markus kommentiert #412 nach dem Review mit „Absatz 2 kürzer“ und zieht das Ticket
  auf *Active*, dann startet ein neuer Lauf, dessen Auftrag diesen Kommentar als Nr. 1 enthält; der
  frühere Lauf bleibt unverändert auswählbar.
- AK-10: Angenommen, der Lebenslauf-Agent schlägt aus Markus' Kommentar ein Master-Update vor und ein
  zweites wird abgelehnt, weil es keinen Kommentar nennt, wenn ich seinen Contract öffne, dann stehen
  dort ein vorgeschlagenes und ein abgelehntes Master-Update mit Grund.

## Annahmen der KI
- A-65.16 (offen, PR #PRNUM): Der Schalter ist eine einzige Einstellung für alle Bewerbungen, anfangs
  aus. An: Tickets, die ab dann nach *Active* kommen, gehen an den Kreis; ein bereits laufender Writer
  arbeitet zu Ende. Aus: alles wie heute. Die Oberfläche des Kontrollraums v2 ist unabhängig vom Schalter
  sichtbar.
- A-65.17 (offen, PR #PRNUM): Jeder nummerierte Kommentar von Markus bekommt im Recherche-Contract einen
  Eintrag: „beantwortet“ (mit Quelle) oder „betrifft die Recherche nicht“ (mit Grund, z. B. reiner
  Formulierungswunsch). Rot ist der Contract nur, wenn ein Kommentar keinen Eintrag hat oder eine Frage
  offen bleibt.
- A-65.18 (offen, PR #PRNUM): Die festen Prüfungen des Lebenslaufs sind die heutigen: nur Einträge und
  Punkte aus dem Master-Lebenslauf, höchstens zwei Seiten. Für das Anschreiben gilt zusätzlich zur
  Wortzahl weiterhin: höchstens eine Seite.
- A-65.19 (offen, PR #PRNUM): „Ungültig“ ist kein Rot (Rot heißt nur Prüfung verletzt oder Frist
  überschritten). Ein ungültiger Contract fällt auf grau zurück und trägt den Vermerk, seit welchem
  Schritt er ungültig ist; überstimmt der Manager, bekommt er seinen vorigen Status zurück und zeigt die
  Begründung.
- A-65.30 (offen, PR #PRNUM): Die Wortgrenze 350–400 gilt für deutsche und englische Anschreiben gleich
  und zählt den Brieftext ohne Adresse, Betreff und Grußformel.

## Offene Fragen
- Woran zeigt sich, dass sich der Kreis „bewährt hat“, und gilt der Schalter für alle Bewerbungen oder
  je Ticket (A-65.16)? Vorschlag: ein Schalter für alle; nach fünf Bewerbungen, die Markus aus dem Kreis
  ohne Rückgriff auf den alten Writer abgeschickt hat, entscheidet er in einem eigenen Ticket über das
  Ablösen des Writers.
- Muss die Recherche jeden Kommentar beantworten, auch reine Formulierungswünsche (A-65.17)?
- Wie sieht ein ungültiger Contract aus (A-65.19)?
