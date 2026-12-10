# Kontrollraum v2: Definitionen im Vault, ein Baustein-Modell

Anforderungen: `spec/pages/PG-01-kontrollraum-v2/FN-01.09…11`. Baut auf `r42-kontrollraum-v2.md` auf.

## Problem

Was ein Contract bedeutet, welche Kriterien ihn grün oder rot machen, wie man ihn repariert, welche
Bausteine es gibt und sogar die Prompts der Agenten standen im Python-Code. Der Vault wusste davon nichts,
die Seite zeigte nur „C1“ und Zähler. Im Kreis galt ein anderes Modell als in der Kette.

## Varianten

1. **Erklärtexte in die Oberfläche schreiben.** Schnell, aber die KI sieht sie nicht, und es bleiben zwei
   Wahrheiten.
2. **Aus dem Code eine Doku in den Vault erzeugen.** Auffindbar, aber nur Abbild; ändern heißt weiter Code
   ändern und ausliefern.
3. **Der Vault steuert** (gewählt). Je Baustein und je Contract eine Markdown-Datei; der Code lädt sie und
   kennt nur noch benannte Prüfungen und Reparatur-Aktionen.

## Empfehlung

- **Zwei Dinge:** Baustein (Quelle, Prozess, Daten, Actionable) und Contract (genau einer zwischen zwei
  Bausteinen). Ein Prozess kann ein Inneres haben, das wieder nur aus beidem besteht; ein Agent ist ein
  Prozess-Baustein im Inneren.
- **Dateien** unter `ready/knowledge/Projects/LifeOS/Control Room/`, gefunden über `room:` und `id:` im
  Frontmatter. Baustein: Art, Elternprozess, Reihenfolge, bei Agenten Modell, Aufwand, Grenzen und der Prompt
  als Abschnitt `## Prompt`. Contract: Sender, Empfänger, Frist, Felder, Kriterien (`check`, `params`, `text`,
  `fault`, `fix`, `repair`), bei A1/A2 der Maßstab des Reviewers als `## Rubric`.
- **Startfassung** aller Dateien im Paket (`room/defaults/`). Sie gilt je Datei, wenn die Datei im Vault fehlt
  oder ungültig ist; der Grund wird angezeigt. `lifeos room definitions --write` legt Fehlendes an.
- **Kriterien je Version:** `room/checks.py` wertet beim Schreiben jedes Kriterium aus (erfüllt,
  durchgefallen, offen) und speichert das Ergebnis mit dem gefundenen Wert. Ein Prozess meldet seine Befunde
  unter der Kennung des Kriteriums (`State.facts`). Die Auswertung erklärt den Status; sie ändert ihn nicht.
- **Eine Quelle für Rot:** `Room.reds()` liefert je rotem Contract Kriterium, Befund, Anleitung, Reparatur mit
  Aufruf und Definition. Panel, `GET /api/room/reds` und das Ticket des Raum-Managers nutzen genau das.
- **Oberfläche:** `Block`, `ContractChip`, `Graph` (Reihe, Ring) und ein Panel; die Seite hat keine eigenen
  Erklärtexte, auch Farb- und Fehlernamen kommen aus `Vocabulary.md`.

```mermaid
flowchart LR
  V[Vault: Blocks, Contracts, Vocabulary] --> D[Definitions]
  S[Starter version in the package] -. per missing or broken file .-> D
  D --> R[Room: settle, evaluate criteria, store]
  D --> C[Circle: prompts, models, limits, rubric]
  R --> DB[(lifeos.db: versions with criteria)]
  R --> API[/api/room/…/]
  API --> UI[Page] & AI[Agents, room manager]
```

## Folgen

- **Migration:** drei neue Spalten an `room_contracts` (`criteria`, `facts`, `definition`), jeweils mit
  Standardwert; ein Rollback auf den Stand davor bleibt möglich. Alte Versionen bekommen ihre Kriterien beim
  Ansehen berechnet.
- **Schnittstelle:** neu `GET /api/room/definitions`; `pipeline`, `contracts/…` und `runs/…` tragen
  zusätzliche Felder (`code`, `inside`, `waiting`, `criteria`, `definition`).
- **Vault:** eine Änderung an einer Datei wirkt sofort, auch eine falsche. Schutz: Prüfung beim Laden mit
  Rückfall auf die Startfassung, Hinweis auf der Seite, und git als Verlauf.
- **Später schwerer:** eine Prüfung umzubenennen (die Dateien im Vault nennen sie beim Namen); eine neue
  Prüfung braucht weiter Code.
