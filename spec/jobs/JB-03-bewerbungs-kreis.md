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
| Recherche | Quellen, Zahl der Websuchen, beantwortete Fragen aus den Kommentaren des Betreibers | keine Quelle, oder ein Kommentar, der nach Fakten, Inhalten oder Recherche fragt, wurde nicht beantwortet |
| Lebenslauf | gewählte Master-Einträge, Seitenzahl, vorgeschlagene und abgelehnte Master-Updates | eine feste Prüfung schlägt fehl |
| Anschreiben | Wortzahl, Anforderungen mit Beleg je Absatz, Anrede | unter 350 oder über 400 Wörter, oder eine Anforderung ohne Beleg |

- Dazu steht in jedem Agenten-Contract das Ergebnis des letzten Laufs, die Bewertung durch den Manager
  und ob Nacharbeit nötig ist.
- **Kommentare:** Die Recherche beantwortet nur Kommentare, die nach Fakten, Inhalten oder Recherche
  fragen. Formulierungswünsche gehen an Lebenslauf oder Anschreiben. Jeder Kommentar muss von genau einem
  Agenten behandelt werden; der Contract des Kreis-Managers zeigt, welcher Agent welchen Kommentar
  übernommen hat, und ein unbehandelter Kommentar ist rot (JB-04).
- Ändert sich die Ausgabe eines Agenten, wird der Contract seines Nachfolgers ungültig. Der Manager kann
  das mit Begründung im Contract überstimmen.
- „Ungültig“ ist kein Rot: Der Contract fällt auf grau zurück und trägt den Vermerk, seit welchem Schritt
  er ungültig ist. Überstimmt der Manager, bekommt er seinen vorigen Status zurück und zeigt die Begründung.
- Am Ende jedes Laufs erzeugt der Kreis Lebenslauf und Anschreiben als PDF und legt sie beim Lauf ab (JB-02).
- Jeder Agent schreibt Ereignisse in den gemeinsamen Speicher (JB-01).
- Der Betreiber steht außerhalb des Kreises. Kommentiert er nach dem Review und zieht das Ticket wieder
  auf *Active*, startet ein neuer Lauf mit seinen Kommentaren als Auftrag.
- **Der neue Kreis ersetzt den heutigen Writer erst, wenn er sich bewährt hat.** Bis dahin läuft er
  hinter einem Schalter, damit echte Bewerbungen nicht von einem halbfertigen Umbau getroffen werden.
- Es gibt einen Schalter für alle Bewerbungen. Nach fünf abgeschickten Bewerbungen aus dem Kreis
  entscheidet der Betreiber in einem eigenen Ticket über das Ablösen des Writers.

## Akzeptanzbeispiele
- AK-1: Angenommen, der Schalter ist an und #412 wird nach *Active* gezogen, wenn der Kreis einmal
  durchläuft und der Manager besteht, dann zeigt der Lauf die Schritte „1 Recherche · 2 Lebenslauf ·
  3 Anschreiben · 4 Manager ✓“, alle drei Agenten-Contracts sind grün und das Ticket steht in *In Review*.
- AK-2: Angenommen, der Schalter ist aus und #415 wird nach *Active* gezogen, dann schreibt der heutige
  Writer die Bewerbung wie bisher, im Kontrollraum v2 entsteht kein Lauf des Kreises, und C2 und C3 von
  #415 bleiben grau.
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
  und sein Ergebnis sich ändert, dann ist der Contract des Anschreibens danach grau mit dem Vermerk
  „ungültig seit Schritt 5“ – weder grün noch rot.
- AK-9: Angenommen, #412 wird nach dem Review mit „Absatz 2 kürzer“ kommentiert und auf *Active* gezogen,
  dann startet ein neuer Lauf, dessen Auftrag diesen Kommentar als Nr. 1 enthält; der frühere Lauf bleibt
  unverändert auswählbar.
- AK-10: Angenommen, der Lebenslauf-Agent schlägt aus einem Kommentar des Betreibers ein Master-Update
  vor und ein zweites wird abgelehnt, weil es keinen Kommentar nennt, wenn ich seinen Contract öffne,
  dann stehen dort ein vorgeschlagenes und ein abgelehntes Master-Update mit Grund.
- AK-11: Angenommen, #412 trägt die Kommentare Nr. 1 „Nutzen sie dbt?“ und Nr. 2 „Absatz 2 kürzer“, wenn
  der Lauf endet, dann führt der Contract der Recherche nur Nr. 1 als beantwortet mit Quelle und ist
  wegen Nr. 2 nicht rot, und der Manager-Contract zeigt „Nr. 1 → Recherche, Nr. 2 → Anschreiben“.
- AK-12: Angenommen, der Contract des Anschreibens ist grau mit „ungültig seit Schritt 5“, wenn der
  Manager das überstimmt, dann ist der Contract wieder grün und zeigt die Begründung des Managers.

## Annahmen der KI
- A-65.16 (offen, PR #68): Der Schalter ist anfangs aus. An: Tickets, die ab dann nach *Active* kommen,
  gehen an den Kreis; ein bereits laufender Writer arbeitet zu Ende. Aus: alles wie heute. Die Oberfläche
  des Kontrollraums v2 ist unabhängig vom Schalter sichtbar. (Dass es ein Schalter für alle ist, ist
  entschieden.)
- A-65.18 (offen, PR #68): Die festen Prüfungen des Lebenslaufs sind die heutigen: nur Einträge und
  Punkte aus dem Master-Lebenslauf, höchstens zwei Seiten. Für das Anschreiben gilt zusätzlich zur
  Wortzahl weiterhin: höchstens eine Seite.
- A-65.30 (offen, PR #68): Die Wortgrenze 350–400 gilt für deutsche und englische Anschreiben gleich
  und zählt den Brieftext ohne Adresse, Betreff und Grußformel.
- A-65.36 (offen, PR #68): Die Agenten übernehmen Kommentare im Uhrzeigersinn: Die Recherche nimmt, was
  nach Fakten, Inhalten oder Recherche fragt; der Lebenslauf, was den Lebenslauf betrifft; das Anschreiben
  den Rest. Der Manager prüft bei seiner Bewertung, dass jeder Kommentar genau einen Agenten hat, und
  stößt bei einem unbehandelten Kommentar den passenden Agenten an. Es gibt dafür keinen eigenen Schritt
  vor der Recherche; die Zeitleiste beginnt weiter mit „1 Recherche“.
- A-65.38 (offen, PR #68): „Abgeschickt aus dem Kreis“ heißt: Ticket in *Sent*, und der letzte Stand
  vor dem Absenden stammt aus einem Lauf des Kreises. Das System zählt nicht selbst mit und schaltet nichts
  um; die Planung legt das Entscheidungs-Ticket gleich mit an, es wartet auf den Betreiber.

## Offene Fragen
- Wer ordnet einen Kommentar einem Agenten zu, und was gilt für einen Kommentar, der Lebenslauf und
  Anschreiben zugleich betrifft, etwa „mehr Gewicht auf Python“ (A-65.36)? Vorschlag: Er gehört dem
  ersten betroffenen Agenten im Uhrzeigersinn; der Manager achtet in der Gesamtsicht darauf, dass der
  Nachfolger dazu passt.
- Wer legt das Ticket zur Entscheidung über den Writer an, und wann (A-65.38)?
- Der Schalter und der alte Raum: siehe FN-01.08, A-65.37.
