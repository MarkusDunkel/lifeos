---
id: PG-01
titel: Kontrollraum v2
status: bereit
---

## Zweck
Der neue Kontrollraum: Der Betreiber sieht von außen, was passiert ist, was nicht passiert ist und wo
Störungen aufgetreten sind – und zwar dasselbe, was die KI sieht. Er steht als eigene Seite neben dem alten
Kontrollraum (`/control`); beide sind über die App erreichbar.

## Aufbau
- Seit r45: Alles, was die Seite zeigt, steht im Vault (FN-01.09). Es gibt vier Arten von Bausteinen
  und genau einen Contract zwischen zwei Bausteinen, in der Kette wie im Inneren eines Prozesses
  (FN-01.11). Jeder Contract zeigt seine Kriterien und bei Rot die Anleitung (FN-01.10).
- Die Seite liegt unter `/control-room` und steht in der Navigation als „Control Room v2“ direkt unter dem
  alten Eintrag „Control room“.
- Oberste Ebene: die Pipeline-Ansicht (FN-01.01) mit Quellen, Prozessen und Datenbeständen als Kette
  und genau einem Contract pro Verbindung (FN-01.02, FN-01.03). Sie ist eine Sammelansicht über alle
  laufenden Bewerbungen.
- Ein Klick auf einen Prozess öffnet ein großes Modal-Fenster mit dem Agenten-Kreis (FN-01.04), darin
  Live-Ansicht (FN-01.05), Zeitleiste mit Schieberegler (FN-01.06) und Laufauswahl (FN-01.07).
- Erster und bisher einziger Prozess: Bewerbungen (JB-02, JB-03, JB-04).
- Der Umzug aus dem alten Raum: FN-01.08.

## Annahmen der KI
- Keine.

## Offene Fragen
- Keine.
