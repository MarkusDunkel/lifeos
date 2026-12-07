---
id: JB-04
titel: Kreis-Manager Bewerbungen
status: bereit
---

## Zweck
Einer ist für die Qualität des Bewerbungsprozesses zuständig. Der heutige Prüfer des Writers wird der
Kreis-Manager. Hintergrund: Ein allgemeiner Prüfauftrag für alle Agenten hat in der Vergangenheit einen
schwachen Brief mit allen Prüfpunkten bestehen lassen, weil er Regeln prüfte und nicht Überzeugungskraft.

## Verhalten
- In der Mitte des Kreises sitzt ein Kreis-Manager. Er ist für die Qualität seines einen Prozesses
  zuständig und bewertet die Ergebnisse der Agenten im Kreis.
- Nach jeder Runde entscheidet er nur, **ab welchem Agenten** es weitergeht: keiner (fertig), ab einem
  betroffenen Agenten, oder ab dem ersten (ganze Runde neu). Er darf jeden Agenten ansprechen, auch die
  Recherche und alle zusammen.
- Die Reihenfolge ergibt sich immer aus dem Uhrzeigersinn. Der Manager wählt aus, wer nacharbeitet; die
  Reihenfolge legt das System fest.
- Ändert sich die Ausgabe eines Agenten, wird der Contract seines Nachfolgers ungültig. Der Manager kann
  das mit Begründung im Contract überstimmen.
- Harte Grenzen: Höchstzahl an Runden, Budget, „keine Verbesserung, Stopp“. Greift eine, endet der Kreis
  rot und das Ergebnis geht an den Betreiber.
- Werte der Grenzen: höchstens 3 Runden, 5,00 € je Lauf, „keine Verbesserung“ wie heute.
- Ein rot beendeter Kreis geht trotzdem nach *In Review*, mit dem besten vorliegenden Stand und einem
  Kommentar am Ticket, der Stoppgrund und Lauf nennt; C3 ist dann rot (JB-02).
- Er verfolgt ein Ziel, keine Liste: „Würde diese Bewerbung zu einem Gespräch führen, und kann der
  Bewerber jede Aussage darin verteidigen?“ Er nimmt an, wenn jeder Agent mindestens 4 von 5 erreicht
  und jede Aussage verteidigbar ist. Die Chance auf ein Gespräch nennt er mit 1 bis 5; sie ist keine
  Bedingung, weil Lücken im Profil sich durch Umschreiben nicht schließen lassen.
- Je Lauf bleiben gespeichert: die Bewertungen je Agent, die Gesamtsicht, die Zahl der Runden, die
  Zahl der Kommentare des Betreibers nach dem Review und ob die Bewerbung abgeschickt wurde.
- Bewertung in drei Schichten: (1) feste Prüfungen im Code (Wortzahl, Seitenzahl, Pflichtfelder);
  (2) ein eigener Maßstab pro Agent, gespeichert in dessen Contract, je Agent einzeln bewertet;
  (3) die Gesamtsicht, ob die Ergebnisse zusammenpassen.
- Die Maßstäbe je Agent (Schicht 2) sind Texte, die der Betreiber im Vault pflegt; sie liegen beim
  Agenten, und der Contract zeigt, nach welchem Stand des Maßstabs bewertet wurde. Den ersten Entwurf
  leitet die Factory aus der heutigen Prüfliste und dem Bewerbungs-Leitfaden ab.
- Jeder Kommentar des Betreibers muss von genau einem Agenten behandelt werden. Der Contract des Managers
  zeigt, welcher Agent welchen Kommentar übernommen hat; ein unbehandelter Kommentar ist rot (JB-03).
- Auch der Manager hat einen Contract:

| Felder im Contract | Rot, wenn … |
|---|---|
| Prüfpunkte (bestanden oder nicht), Nacharbeiten mit Begründung (wen er warum neu angestoßen hat), Kosten, Stoppgrund, Kommentare mit dem Agenten, der sie übernommen hat | Stopp ohne Bestehen, Budget erreicht, oder ein Kommentar ist unbehandelt |

- Der Manager schreibt Ereignisse wie die Agenten und liest Contracts und Ereignisse über dieselbe
  Schnittstelle wie die Oberfläche (JB-01).

## Akzeptanzbeispiele
- AK-1: Angenommen, alle Prüfpunkte der ersten Runde von Lauf 7 sind bestanden, dann entscheidet der
  Manager „keiner“, sein Contract ist grün mit Stoppgrund „bestanden“, und das Ticket geht nach *In Review*.
- AK-2: Angenommen, in Runde 1 besteht nur das Anschreiben den Maßstab nicht, wenn der Manager „ab
  Anschreiben“ entscheidet, dann läuft als Nächstes nur das Anschreiben und danach wieder der Manager
  („5 Manager → 6 Anschreiben · 7 Manager“), und sein Contract nennt die Nacharbeit „Anschreiben“ mit
  Begründung.
- AK-3: Angenommen, der Manager entscheidet in Runde 1 „ab Lebenslauf“, dann laufen danach Lebenslauf
  und Anschreiben in dieser Reihenfolge, Recherche und Strategie nicht; bei „ab Strategie“ laufen
  Strategie, Lebenslauf und Anschreiben, die Recherche nicht.
- AK-4: Angenommen, der Manager entscheidet „ab dem ersten“, dann laufen Recherche, Strategie, Lebenslauf und
  Anschreiben in dieser Reihenfolge noch einmal, und an jedem Agenten steht der Zähler 2.
- AK-5: Angenommen, der Lebenslauf hat nachgearbeitet und nur einen Tippfehler korrigiert, wenn der
  Manager die Ungültigkeit des Anschreiben-Contracts überstimmt, dann läuft das Anschreiben nicht noch
  einmal, und sein Contract zeigt „überstimmt“ mit der Begründung des Managers.
- AK-6: Angenommen, nach Runde 3 besteht das Anschreiben immer noch nicht, dann endet der Kreis rot mit
  Stoppgrund „Höchstzahl an Runden“, der Manager-Contract ist rot („Stopp ohne Bestehen“), C3 ist rot,
  das Ticket steht in *In Review*, und am Ticket steht ein Kommentar mit dem Stoppgrund und dem Link auf
  den Lauf.
- AK-7: Angenommen, die Kosten des Laufs erreichen 5,00 € vor dem Bestehen, dann endet der Kreis rot mit
  Stoppgrund „Budget“, und der Manager-Contract zeigt die Kosten.
- AK-8: Angenommen, Runde 2 endet mit zwei nicht bestandenen Prüfpunkten wie schon Runde 1, dann endet
  der Kreis rot mit Stoppgrund „keine Verbesserung“.
- AK-9: Angenommen, das Anschreiben hat 378 Wörter, eine Seite und jede Anforderung belegt (Schicht 1
  bestanden), überzeugt nach dem Maßstab des Anschreibens aber nicht, dann ist der Prüfpunkt des
  Maßstabs im Manager-Contract „nicht bestanden“, im Contract des Anschreibens steht die Bewertung mit
  „Nacharbeit: ja“, und der Manager stößt das Anschreiben an.
- AK-10: Angenommen, Lebenslauf und Anschreiben bestehen je ihren Maßstab, das Anschreiben stützt sich
  aber auf eine Station, die der Lebenslauf nicht enthält, dann ist der Prüfpunkt „Gesamtsicht“ nicht
  bestanden, und der Manager nennt in seinem Contract, wen er deshalb anstößt.
- AK-11: Angenommen, Lauf 7 ist beendet, wenn ich den Manager-Contract öffne, dann sehe ich jeden
  Prüfpunkt mit „bestanden“ oder „nicht bestanden“, getrennt nach den drei Schichten und je Agent, die
  Nacharbeiten mit Begründung, die Kosten in Euro und den Stoppgrund.
- AK-12: Angenommen, #412 trägt die Kommentare Nr. 1 „Nutzen sie dbt?“, Nr. 2 „Station bei der
  Hafenlogistik weglassen“ und Nr. 3 „Absatz 2 kürzer“, wenn der Lauf bestanden endet und ich den
  Manager-Contract öffne, dann steht dort „Nr. 1 → Recherche, Nr. 2 → Lebenslauf, Nr. 3 → Anschreiben“
  und kein Kommentar ist rot; „mehr Gewicht auf Python“ ginge an die Strategie.
- AK-13: Angenommen wie AK-12, aber kein Agent hat Nr. 3 übernommen, wenn ich den Manager-Contract
  öffne, dann ist Nr. 3 als „unbehandelt“ rot markiert und der Manager-Contract ist rot.
- AK-14: Angenommen, die Kosten von Lauf 8 stehen nach Runde 2 bei 4,20 € und es sind noch Prüfpunkte
  offen, dann läuft Runde 3; der Kreis endet nicht wegen des Budgets.

## Annahmen der KI
- A-R42.7 (offen, Bau r42 vom 2026-12-07): Das Budget von 5,00 € zählt zum Listenpreis der Modelle,
  auch wenn der Lauf über das Abo läuft. Sonst wären die Kosten immer 0 € und die Grenze griffe nie.
- A-R42.8 (offen, Bau r42): „Keine Verbesserung“ vergleicht je Runde die Zahl der Agenten, die nicht
  bestehen, und danach die Gesamtsicht. Ist beides nicht besser als in der Runde davor, endet der
  Kreis. Das verfeinert A-65.20.
- A-R42.9 (offen, Bau r42): Endet der Kreis rot, geht der am besten bewertete Entwurf nach
  *In Review*, nicht der letzte.
- A-R42.10 (offen, Bau r42): Endet der Kreis rot, liegen aber beide PDFs vor, ist C3 grün mit dem
  Vermerk „Kreis rot beendet“; rot ist der Manager-Contract. Das weicht von „C3 ist dann rot“ ab:
  C3 sagt, ob die Übergabe an den Betreiber stattfand, der Manager-Contract sagt, ob die Qualität
  reicht. So zeigt die Pipeline eine Störung an genau einer Stelle.
- A-R42.11 (offen, Bau r42): Schlägt bei der Bewertung eine feste Prüfung fehl, geht die Arbeit ohne
  Modellaufruf des Managers zurück an den Agenten (ergänzt A-65.22).
- A-R42.12 (offen, Bau r42): Die „gelesen“-Prüfung eines Agenten-Contracts ist das Urteil des
  Managers („Manager: Bewertung n von 5“ oder sein Befund), die „geschrieben“-Prüfung sind die festen
  Prüfungen.
- A-65.20 (offen, PR #68): „Keine Verbesserung“ greift, wenn eine Runde mit gleich vielen oder mehr
  nicht bestandenen Prüfpunkten endet als die vorige (AK-8). Die Entscheidung lautet „wie heute“; der
  heutige Writer kennt aber keinen solchen Stopp (nur Rundenzahl und Budget). Ich lese „wie heute“ als
  „wie im Vorschlag“. (3 Runden und 5,00 € sind entschieden und stehen unter Verhalten.)
- A-65.39 (offen, PR #68): Ein unbehandelter Kommentar zählt als nicht bestandener Prüfpunkt der
  Gesamtsicht: Der Manager stößt den passenden Agenten an, solange keine harte Grenze greift. Der
  Manager-Contract ist rot, solange ein Kommentar unbehandelt ist; endet der Lauf so, endet er rot.
- A-65.22 (offen, PR #68): Schlägt bei einem Agenten eine feste Prüfung (Schicht 1) fehl, wird er in
  dieser Runde nicht nach Maßstab (Schicht 2) bewertet, sondern direkt zur Nacharbeit vorgesehen; die
  Gesamtsicht (Schicht 3) wird erst bewertet, wenn alle Agenten Schicht 1 und 2 bestehen.
- A-65.28 (offen, PR #68): „Alle zusammen ansprechen“ ist dasselbe wie „ab dem ersten“ (ganze Runde neu).

## Offene Fragen
- Was heißt „keine Verbesserung“ genau (A-65.20)? Der heutige Writer hat diese Grenze nicht.
- Führt ein unbehandelter Kommentar zu Nacharbeit, bevor er den Lauf rot enden lässt (A-65.39)?
- Wer ordnet Kommentare zu: siehe JB-03, A-65.36.
