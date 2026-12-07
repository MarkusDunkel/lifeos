---
id: PG-01
titel: Kontrollraum v2
status: bereit
---

## Zweck
Der neue Kontrollraum: Markus sieht von außen, was passiert ist, was nicht passiert ist und wo Störungen
aufgetreten sind – und zwar dasselbe, was die KI sieht. Er steht als eigene Seite neben dem alten
Kontrollraum (`/control`); beide sind über die App erreichbar.

## Aufbau
- Oberste Ebene: die Pipeline-Ansicht (FN-01.01) mit Quellen, Prozessen und Datenbeständen als Kette
  und genau einem Contract pro Verbindung (FN-01.02, FN-01.03).
- Ein Klick auf einen Prozess öffnet ein großes Modal-Fenster mit dem Agenten-Kreis (FN-01.04), darin
  Live-Ansicht (FN-01.05), Zeitleiste mit Schieberegler (FN-01.06) und Laufauswahl (FN-01.07).
- Erster und bisher einziger Prozess: Bewerbungen (JB-02, JB-03, JB-04).
- Der Umzug aus dem alten Raum: FN-01.08.

## Annahmen der KI
- A-65.1 (offen, PR #PRNUM): Die Seite liegt unter `/control-room` und steht in der Navigation als
  „Control Room v2“ direkt unter dem alten Eintrag „Control room“.

## Offene Fragen
- Adresse und Name der Seite (A-65.1): passt `/control-room` / „Control Room v2“?
