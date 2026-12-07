# Gestaltung

Stand: nur was Anforderung #65 (Control Room v2) festlegt.

## Zustandsfarben im Kontrollraum v2
| Zustand | Darstellung |
|---|---|
| nicht fällig | grau |
| läuft | pulsierender Rand in neutraler Farbe |
| erfüllt | grün |
| gestört (Prüfung verletzt oder Frist überschritten) | rot |
| ungültig (die Ausgabe des Vorgängers hat sich geändert) | grau mit Vermerk, kein Rot |

- **Rot ist das einzige Störungssignal** und wird für nichts anderes verwendet.
- In der Pipeline trägt jeder Contract Zähler über alle laufenden Bewerbungen, zum Beispiel „C2: 3 grün, 1 rot“
  (FN-01.01).

## Formen
- Feste Pipelines sind Ketten, Agenten-Prozesse Kreise.
- Ein Prozess-Baustein pulsiert, wenn ein Agent darin läuft, und wird rot, wenn ein Contract darin rot ist.
- Im Kreis: Kreispfeile erscheinen erst, wenn sie durchlaufen sind. Speichenpfeile vom Manager zu einem
  Agenten erscheinen, wenn er ihn gezielt anspricht; der zuletzt benutzte ist hervorgehoben, ältere blasser.

## Annahmen der KI
- A-65.6 (offen, PR #68): Im Kontrollraum v2 gibt es kein Gelb (der alte Raum kennt „spät“ als Gelb).
  Was noch in der Frist liegt, ist grau oder läuft; danach ist es rot.
- A-65.25 (offen, PR #68): Die Texte der Oberfläche sind englisch wie in der übrigen App (z. B.
  „written“ / „read“ für die beiden Prüfungen); der Baum nennt die deutschen Begriffe.
