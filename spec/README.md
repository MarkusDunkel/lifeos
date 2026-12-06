# Anforderungsbaum

Der Baum beschreibt, **wie die Anwendung sein soll**. Tickets beschreiben Änderungen an diesem Zustand.
Er liegt im Repo, damit jede Änderung als Diff lesbar ist und sich im selben Pull Request ändert wie der Code.

## Aufbau
| Ort | Inhalt |
|---|---|
| `app.md` | Ziele, Nicht-Ziele, für wen, woran Erfolg erkennbar ist |
| `domain.md` | Begriffe und fachliches Datenmodell (Mermaid-ER-Diagramm) |
| `quality.md` | Querschnitt: Sicherheit, Datenschutz, Tempo, Betrieb |
| `design.md` | Gestaltung: Leitlinien, Farben, Schrift, Bausteine |
| `flows/` | Abläufe über mehrere Seiten |
| `pages/PG-<nn>-<name>/page.md` | Zweck und Aufbau einer Seite |
| `pages/PG-<nn>-<name>/FN-<nn>.<mm>-<name>.md` | eine Funktion |
| `jobs/JB-<nn>-<name>.md` | Hintergrundarbeit ohne Seite |
| `integrations/IN-<nn>-<name>.md` | fremde Dienste |

## Ein Knoten
```markdown
---
id: FN-01.01
titel: Startort anlegen
status: entwurf      # entwurf | bereit | gebaut | bestand | überholt
---

## Zweck
## Verhalten
## Akzeptanzbeispiele
- AK-1: Angenommen …, wenn …, dann …
## Annahmen der KI
- A-<ticket>.<n> (offen, PR #…): …
## Offene Fragen
```

| Status | Bedeutung |
|---|---|
| entwurf | Akzeptanzbeispiele fehlen noch |
| bereit | vollständig, darf gebaut werden |
| gebaut | gebaut, und jedes Beispiel hat einen Abnahmetest `FN-… AK-n` in `e2e/` (die Prüfkette kontrolliert das: `scripts/spec_trace.py`) |
| bestand | gab es schon vor dem Baum, Abnahmetests fehlen noch |
| überholt | gilt nicht mehr; Nummern werden nie neu vergeben |

## Drei Regeln
- **Unter „Verhalten“ steht nur, was Markus entschieden hat.** Was die KI ergänzt, steht unter „Annahmen
  der KI“ mit Nummer. `ok A-…` macht eine Annahme zu Verhalten, `verworfen A-…: …` baut zurück.
- **Jede Funktion hat Akzeptanzbeispiele** – konkret, mit echten Werten, in der App ausprobierbar.
- **Die KI fragt, statt Lücken zu füllen.** Offene Fragen stehen im Knoten.

## Wie er wächst
Markus legt ein Issue mit der Vorlage „Anforderung“ an (frei formuliert). Der Spec-Agent macht daraus
einen Pull Request, der nur `spec/` ändert. Markus kommentiert an den Zeilen; der Agent arbeitet es ein.
Freigabe = Merge. Ohne Antwort nach 48 Stunden gilt der Stand als Annahme. Danach schneidet die
Planung Tickets daraus, und der Bau setzt den Status auf `gebaut`.
