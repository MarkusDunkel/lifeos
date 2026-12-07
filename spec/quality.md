# Querschnitt

Stand: nur was Anforderung #65 (Control Room v2) festlegt.

## Nachvollziehbarkeit
- **Rot kommt aus den Daten.** Der Status eines Contracts wird gespeichert. Die Oberfläche entscheidet
  keine Farbe, sie zeigt den gespeicherten Status. Die Manager lesen genau diesen Status.
- **Eine Schnittstelle für alle.** Oberfläche, Kreis-Manager und Control-Room-Manager lesen dieselben
  Ereignisse und Contracts über dieselbe Schnittstelle. Es gibt keinen zweiten Weg, auf dem eine KI mehr
  oder anderes sieht als der Betreiber im Kontrollraum.
- **Alle Läufe bleiben erhalten.** Live-Ansicht, Zeitleiste und Schieberegler spielen dieselben Ereignisse ab.

## Datenschutz
- Contracts und Ereignisse speichern keine Texte. Recherche, Lebenslauf und Anschreiben liegen im Vault;
  der Contract verweist auf ihren Stand.

## Betrieb
- Umbauten an laufenden Prozessen liegen hinter einem Schalter, bis sie sich bewährt haben; echte
  Bewerbungen dürfen nicht von einem halbfertigen Umbau getroffen werden.

## Annahmen der KI
- A-65.15 (offen, PR #68): Die Schnittstelle ist wie der Rest der App nur angemeldet lesbar. In der
  Vorschau (ohne fremde Dienste) zeigt der Raum eine erfundene Bewerbung mit gespeicherten Läufen aus
  `seed/vault/`, damit jedes Akzeptanzbeispiel ohne echte Daten prüfbar ist (siehe A-65.3).
