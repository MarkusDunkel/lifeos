# LifeOS – Ziele

Dieser Rahmen wächst mit den Anforderungen. Bisher ist nur beschrieben, was Anforderung #65
(Control Room v2) braucht; alles Übrige der Anwendung ist noch nicht in den Baum zurückgeholt.

## Für wen
Für einen einzigen Nutzer, den Betreiber. Er betreibt LifeOS und will sehen, was seine Prozesse und Agenten tun.

## Ziele des Kontrollraums v2
1. Von außen nachvollziehen, was passiert ist, was nicht passiert ist und wo Störungen aufgetreten sind.
2. Feste Contracts zwischen den Prozessen, viel festgegossener als im alten Kontrollraum.
3. Alles, was die KI verarbeitet, ist im Kontrollraum sichtbar. Wer ihn betritt, sieht dasselbe wie die KI.
4. Die Arbeit der Agenten live verfolgen und im Nachhinein jeden Lauf nachvollziehen.

## Weg dorthin
- Der Kontrollraum v2 ist eine eigene Seite neben dem alten Kontrollraum (`/control`). Beide sind über die App erreichbar.
- Die Prozesse ziehen einzeln vom alten in den neuen Raum um und werden dabei grundlegend überarbeitet,
  nicht nur neu dargestellt. Der alte Raum bleibt, bis alle umgezogen sind.
- Erster Prozess (Pilot): das Schreiben von Bewerbungen.

## Nicht-Ziele (Stand #65)
- Der Job-Matcher gehört nicht zum Piloten.
- Ein Vergleich zwischen Läufen kommt erst nach dem Grundgerüst.
- Ein Tokenzähler, der während eines Modellaufrufs mitläuft, kann später kommen (FN-01.05).
- Ob der Control-Room-Manager den LifeOS-Manager ablöst und ob der Kreis den Writer ablöst, entscheidet der
  Betreiber jeweils in einem eigenen Ticket (JB-05, JB-03).

## Woran Erfolg erkennbar ist
- Jede Störung im Bewerbungsprozess ist als Rot an genau einem Contract sichtbar, auch ein ausgebliebener Lauf.
- Jeder Lauf des Bewerbungs-Kreises lässt sich Schritt für Schritt nachspielen.
- Der neue Bewerbungs-Kreis ersetzt den heutigen Writer erst, wenn er sich bewährt hat.
