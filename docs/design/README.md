# Entwurfsnotizen

Vor jedem Ticket, das das Datenmodell oder die Architektur berührt, schreibt der Agent zuerst eine
Entwurfsnotiz `docs/design/<ticket>-<name>.md` und öffnet sie als eigenen Pull Request (Klasse Lesen).
Er baut sofort mit seiner Empfehlung weiter; entscheidet Markus anders, wird umgebaut.

Aufbau, eine Seite: **Problem** · **Varianten** (zwei bis drei, mit Vor- und Nachteilen) ·
**Empfehlung** · **Diagramm** (Mermaid: erDiagram für Daten, sequenceDiagram für Abläufe) ·
**Folgen** (Migration, Schnittstelle, was später schwerer wird).
