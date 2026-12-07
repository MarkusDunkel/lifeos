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
  rot und das Ergebnis geht an Markus.
- Bewertung in drei Schichten: (1) feste Prüfungen im Code (Wortzahl, Seitenzahl, Pflichtfelder);
  (2) ein eigener Maßstab pro Agent, gespeichert in dessen Contract, je Agent einzeln bewertet;
  (3) die Gesamtsicht, ob die Ergebnisse zusammenpassen.
- Auch der Manager hat einen Contract:

| Felder im Contract | Rot, wenn … |
|---|---|
| Prüfpunkte (bestanden oder nicht), Nacharbeiten mit Begründung (wen er warum neu angestoßen hat), Kosten, Stoppgrund | Stopp ohne Bestehen, oder Budget erreicht |

- Der Manager schreibt Ereignisse wie die Agenten und liest Contracts und Ereignisse über dieselbe
  Schnittstelle wie die Oberfläche (JB-01).

## Akzeptanzbeispiele
- AK-1: Angenommen, alle Prüfpunkte der ersten Runde von Lauf 7 sind bestanden, dann entscheidet der
  Manager „keiner“, sein Contract ist grün mit Stoppgrund „bestanden“, und das Ticket geht nach *In Review*.
- AK-2: Angenommen, in Runde 1 besteht nur das Anschreiben den Maßstab nicht, wenn der Manager „ab
  Anschreiben“ entscheidet, dann läuft als Nächstes nur das Anschreiben und danach wieder der Manager
  („4 Manager → 5 Anschreiben · 6 Manager“), und sein Contract nennt die Nacharbeit „Anschreiben“ mit
  Begründung.
- AK-3: Angenommen, der Manager entscheidet in Runde 1 „ab Lebenslauf“, dann laufen danach Lebenslauf
  und Anschreiben in dieser Reihenfolge, die Recherche nicht.
- AK-4: Angenommen, der Manager entscheidet „ab dem ersten“, dann laufen Recherche, Lebenslauf und
  Anschreiben in dieser Reihenfolge noch einmal, und an jedem Agenten steht der Zähler 2.
- AK-5: Angenommen, der Lebenslauf hat nachgearbeitet und nur einen Tippfehler korrigiert, wenn der
  Manager die Ungültigkeit des Anschreiben-Contracts überstimmt, dann läuft das Anschreiben nicht noch
  einmal, und sein Contract zeigt „überstimmt“ mit der Begründung des Managers.
- AK-6: Angenommen, nach Runde 3 besteht das Anschreiben immer noch nicht, dann endet der Kreis rot mit
  Stoppgrund „Höchstzahl an Runden“, der Manager-Contract ist rot („Stopp ohne Bestehen“), C3 ist rot,
  und Markus findet am Ticket einen Kommentar mit dem Stoppgrund und dem Link auf den Lauf.
- AK-7: Angenommen, die Kosten des Laufs erreichen 1,00 € vor dem Bestehen, dann endet der Kreis rot mit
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

## Annahmen der KI
- A-65.20 (offen, PR #PRNUM): Die Grenzen übernehmen die heutigen Werte des Writers: höchstens 3 Runden
  (heute: ein Entwurf plus zwei Überarbeitungen), Budget 1,00 € je Lauf. „Keine Verbesserung“ greift,
  wenn eine Runde mit gleich vielen oder mehr nicht bestandenen Prüfpunkten endet als die vorige.
- A-65.21 (offen, PR #PRNUM): „Das Ergebnis geht an Markus“ heißt: Das Ticket geht auch bei rotem Ende
  nach *In Review*, mit dem besten vorliegenden Stand und einem Kommentar, der Stoppgrund und Lauf nennt.
- A-65.22 (offen, PR #PRNUM): Schlägt bei einem Agenten eine feste Prüfung (Schicht 1) fehl, wird er in
  dieser Runde nicht nach Maßstab (Schicht 2) bewertet, sondern direkt zur Nacharbeit vorgesehen; die
  Gesamtsicht (Schicht 3) wird erst bewertet, wenn alle Agenten Schicht 1 und 2 bestehen.
- A-65.28 (offen, PR #PRNUM): „Alle zusammen ansprechen“ ist dasselbe wie „ab dem ersten“ (ganze Runde neu).
- A-65.31 (offen, PR #PRNUM): Die Maßstäbe je Agent (Schicht 2) sind Texte, die Markus pflegt; sie liegen
  beim Agenten im Vault, und der Contract zeigt, nach welchem Stand des Maßstabs bewertet wurde. Den
  ersten Entwurf leitet die Factory aus der heutigen Prüfliste und dem Bewerbungs-Leitfaden ab.

## Offene Fragen
- Welche Werte haben die harten Grenzen, und was heißt „keine Verbesserung“ (A-65.20)?
- Geht ein rot beendeter Kreis nach *In Review* (A-65.21), oder bleibt das Ticket in *Active* mit einer
  Meldung?
- Wer schreibt die Maßstäbe je Agent, und wo pflegt Markus sie (A-65.31)?
