---
id: JB-01
titel: Contract- und Ereignis-Speicher
status: bereit
---

## Zweck
Die gemeinsame Grundlage des Kontrollraums v2: ein Ort für Contracts und Ereignisse, den Oberfläche und
Manager auf demselben Weg lesen. Daraus folgt, dass der Betreiber dasselbe sieht wie die KI.

## Verhalten
- Seit r45 speichert jede Version eines Contracts zusätzlich ihre Kriterien mit den gefundenen Werten,
  die vom Code gemeldeten Befunde und Pfad und Stand der Definition, die galt (FN-01.09, FN-01.10). Die
  Typen der Contracts stehen nicht mehr im Code, sondern im Vault.
- Ein Contract hat ein festes Schema mit Pflichtfeldern, eine Frist und einen gespeicherten Status.
- Ein gemeinsamer Ereignis-Speicher: Jeder Agent schreibt Ereignisse (gestartet, Tokens verbraucht,
  Schritt, fertig, Contract erfüllt oder gestört).
- Der Kontrollraum zeigt die Ereignisse live; Zeitleiste und Schieberegler spielen dieselben Ereignisse ab.
- Beide Manager lesen dieselben Ereignisse und Contracts über dieselbe Schnittstelle wie die Oberfläche.
- Contracts speichern keine Texte. Recherche, Lebenslauf und Anschreiben liegen im Vault; der Contract
  verweist auf ihren Stand.
- Alle Läufe bleiben erhalten.
- „Tokens verbraucht“ wird je Modellaufruf geschrieben; das reicht für die Live-Ansicht (FN-01.05).

## Akzeptanzbeispiele
- AK-1: Angenommen, ein Agent trägt in einen Contract nur drei von vier Pflichtfeldern ein, wenn der
  Contract gespeichert wird, dann ist sein Status „gestört“ mit dem Namen des fehlenden Feldes als Grund –
  ohne dass die Oberfläche geöffnet war.
- AK-2: Angenommen, Lauf 7 ist abgeschlossen (sieben Schritte), wenn ich die Ereignisse von Lauf 7 über
  die Schnittstelle abrufe, dann erhalte ich sie in zeitlicher Reihenfolge, beginnend mit „gestartet“
  (Recherche) und endend mit „fertig“ (Manager), jedes mit Zeit, Schritt-Nummer und Agent.
- AK-3: Angenommen, Lauf 7 wie in AK-2, wenn ich den Contract des Anschreibens „nach Schritt 4“ und
  „nach Schritt 6“ abrufe, dann erhalte ich zwei verschiedene Stände (412 Wörter, gestört; 378 Wörter,
  erfüllt).
- AK-4: Angenommen, der Contract des Anschreibens von Lauf 7 ist gespeichert, wenn ich ihn über die
  Schnittstelle abrufe, dann enthält er keinen Satz aus dem Anschreiben, sondern einen Verweis auf die
  Datei im Vault und ihren Stand.
- AK-5: Angenommen, die Seite zeigt für #412 C3 rot mit einem Grund, wenn der Kreis-Manager oder der
  Control-Room-Manager denselben Contract liest, dann erhält er denselben Status und denselben Grund.
- AK-6: Angenommen, für #412 gab es Lauf 7 und danach Lauf 9, wenn ich Lauf 7 abrufe, dann sind seine
  Ereignisse und Contract-Stände vollständig und unverändert vorhanden.

## Annahmen der KI
- A-65.26 (offen, PR #68): Ereignisse und Contract-Stände werden nie überschrieben oder gelöscht;
  es gibt vorerst keine Aufbewahrungsgrenze. Auch der Beginn eines Modellaufrufs ist ein Ereignis, weil
  das Pulsieren mit dem Start des Aufrufs beginnt (FN-01.05).
- Weil hier ein neuer Speicher entsteht, beginnt der Bau mit einer Entwurfsnotiz (`docs/design/`).

## Offene Fragen
- Keine über A-65.26 hinaus.
