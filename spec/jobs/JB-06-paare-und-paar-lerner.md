---
id: JB-06
titel: Paare und Paar-Lerner
status: bereit
---

## Zweck
Zwei vollständige Arbeitsweisen schreiben jede Bewerbung nebeneinander. Die Wahl des Betreibers zeigt,
welche besser ist; die schwächere wird schrittweise verbessert, die bessere bleibt als bekannter Stand
stehen.

## Verhalten
- Ein Paar ist ein Schreiber und ein Reviewer mit je eigenem Kontext: eigener Prompt, eigenes Modell, eigene
  Grundsätze. Die vier Kontexte werden nie über Kreuz gemischt.
- Gemeinsam sind: das Wissen über den Betreiber, der Master-Lebenslauf, die Projektblätter.
- Die Paare liegen im Vault (`Career/Applications/Pairs/<Name>/`), mit Versionsnummer und Änderungsprotokoll.
- Seit 2026-12-19 (v4) schreibt der Reviewer nichts um: Er gibt Punkte, und derselbe Schreiber wägt sie im
  selben Gespräch ab, in dem er geschrieben hat, übernimmt oder verwirft jeden mit einem Satz Begründung und
  hat das letzte Wort. Die Punkte und Antworten stehen je Kandidat in `review.md`.
- Die Paare unterscheiden sich darin, was ihr Reviewer weiß: der eine liest als Fremder, der andere kennt
  das Wissen über den Betreiber.
- Das Modell gehört zum Paar.
- Der Kreis (JB-03) recherchiert einmal und lässt dann Schreiber und Reviewer je Paar laufen. Scheitert ein
  Kandidat an den festen Prüfungen auch nach der einen Überarbeitung, wird nur der andere gezeigt.
- Maßstab ist die Wahl des Betreibers zwischen den Endfassungen (FN-02.03). Die Note für den Entwurf des
  Schreibers ist kein Vergleich. Woran eine verlorene Wahl liegt, findet der Lerner selbst heraus.
- Wie eine Bewerbung ausging, sieht der Lerner als Material für seine Begründung, nicht als Maßstab.
- Der Lerner läuft höchstens wöchentlich und nur, wenn seit seinem letzten Lauf mindestens drei neue
  Abstimmungen dazugekommen sind.
- Jede Version beginnt bei null. Ein Paar gilt erst als schwächer, wenn die beiden aktuellen Versionen
  mindestens achtmal gegeneinander standen und es weniger als 35 % davon gewonnen hat.
- Der Lerner ändert nur das schwächere Paar, höchstens eine Sache je Lauf, selbständig. Das Paar bekommt
  eine neue Versionsnummer; der Grund steht im Änderungsprotokoll des Paars. Das andere Paar bleibt
  unberührt.
- Jede Änderung ist ein Commit im Vault und lässt sich dort zurücknehmen.
- AMS-Bewerbungen zählen für den Vergleich der Paare wie alle anderen. In das Wissen über den Betreiber
  und in die Auswahl der Stellen fließt aus ihnen weiterhin nichts ein.
- Der Lern-Agent nach dem Versand (C5) pflegt nur noch das gemeinsame Wissen über den Betreiber und ändert
  kein Paar.

## Akzeptanzbeispiele
- AK-1: Angenommen, Paar 1 v1 und Paar 2 v1 standen fünfmal gegeneinander (3 zu 2), wenn der Lerner läuft,
  dann notiert er nur den Stand und ändert nichts.
- AK-2: Angenommen, sie standen achtmal gegeneinander (7 zu 1), wenn der Lerner läuft, dann ändert er
  genau Paar 2, Paar 2 ist danach v2 mit einer Zeile im Änderungsprotokoll, und Paar 1 ist unverändert.
- AK-3: Angenommen AK-2, wenn der Lerner dabei auch eine Datei außerhalb von Paar 2 geändert hat, dann
  ist diese Änderung zurückgenommen.
- AK-4: Angenommen AK-2, wenn danach zwei neue Abstimmungen dazukommen, dann läuft der Lerner nicht.

## Annahmen der KI
- A-P2.1 (offen, direkt auf main am 2026-12-19): `Knowledge/Lessons.md` (nur was der Betreiber
  ausdrücklich dauerhaft behalten will) bleibt gemeinsam; je Paar eigen ist `Principles.md`.
- A-P2.2 (offen): Macht eine Änderung das Paar unlesbar (Platzhalter fehlt, Version verändert), wird sie
  ganz zurückgenommen und der Lauf als Fehler gemeldet.
- A-P2.3 (offen): Der Lerner darf entscheiden, dass die Abstimmungen noch keine Änderung tragen; dann
  ändert er nichts und notiert das.
- A-P2.4 (offen): Es gibt keinen Knopf zum Zurücknehmen; zurückgenommen wird der Commit im Vault.

## Offene Fragen
- Soll eine Wahl erst zählen, wenn die Bewerbung versendet ist? Heute zählt sie ab der Wahl, mit dem
  jeweils letzten Stand.
