---
id: JB-05
titel: Control-Room-Manager
status: entwurf
---

## Zweck
Ein allgemeiner Manager für den ganzen Raum, Nachfolger des heutigen LifeOS-Managers. Er sorgt dafür,
dass Markus von Störungen erfährt, ohne selbst in den Raum schauen zu müssen.

## Verhalten
- Neben den Kreis-Managern gibt es einen allgemeinen Control-Room-Manager (Nachfolger des heutigen
  LifeOS-Managers). Er meldet Störungen, die er im Raum entdeckt, und sieht dasselbe Rot wie Markus.
- Er bewertet keine Inhalte und spricht keine Agenten an.
- Er darf weiterhin Code ändern und deployen, und zwar über die Factory (Pull Request mit Merge-Gate).
  Seine Meldung verlinkt auf diesen Pull Request.
- Er liest dieselben Ereignisse und Contracts über dieselbe Schnittstelle wie die Oberfläche (JB-01).
- Meldungen verlinken über den Deep Link direkt auf einen Lauf (FN-01.04).

## Akzeptanzbeispiele
- AK-1: Angenommen, C2 von #412 ist seit 10:30 rot (Kreis nicht begonnen), wenn der Control-Room-Manager
  das nächste Mal läuft, dann gibt es genau eine Meldung für Markus, die Contract, Grund und Bewerbung
  nennt und auf den Kontrollraum v2 an dieser Stelle verlinkt.
- AK-2: Angenommen, Lauf 8 für #415 endete rot (Höchstzahl an Runden), wenn der Control-Room-Manager
  läuft, dann verlinkt seine Meldung direkt auf Lauf 8 im Modal; er stößt keinen Agenten an und ändert
  keinen Contract.
- AK-3: Angenommen, alle Contracts im Raum sind grau, laufend oder grün, wenn der Control-Room-Manager
  läuft, dann entsteht keine Meldung.
- AK-4: Angenommen, zu C2 von #412 gibt es bereits eine offene Meldung, wenn der Control-Room-Manager
  erneut läuft und C2 noch rot ist, dann entsteht keine zweite Meldung.
- AK-5: Angenommen, der Control-Room-Manager behebt die Ursache eines Rots durch eine Code-Änderung, dann
  läuft diese über einen Pull Request der Factory mit Merge-Gate, und seine Meldung enthält den Link auf
  diesen Pull Request.

## Annahmen der KI
- A-65.23 (offen, PR #PRNUM): Eine Meldung ist wie heute ein Ticket auf dem Board „LifeOS Tasks“; je
  rotem Contract höchstens eine offene Meldung.
- A-65.24 (offen, PR #PRNUM): Bis alle Prozesse umgezogen sind, bleibt der heutige LifeOS-Manager für den
  alten Raum zuständig (samt seinen Reparaturen an Vault und Zustand); der Control-Room-Manager liest nur
  v2. Für den Bewerbungsprozess meldet ab dann nur noch der Control-Room-Manager.
- A-65.32 (offen, PR #PRNUM): Der Control-Room-Manager läuft im Takt der heutigen Wache (alle paar
  Minuten, ohne Modell, solange nichts rot ist).

## Offene Fragen
- Nach den Regeln der Factory (seit 06.12.2026) ändert der LifeOS-Manager App-Code nicht mehr selbst,
  sondern öffnet ein Issue mit dem Label `factory-todo`. Öffnet der Control-Room-Manager den Pull Request
  selbst, oder gibt er ein `factory-todo`-Issue auf, aus dem die Factory den Pull Request macht, und die
  Meldung verlinkt erst das Issue und dann den Pull Request? Vorschlag: das Zweite.
- Löst der Control-Room-Manager den LifeOS-Manager sofort ab oder erst am Ende des Umzugs (A-65.24)?
  Was wird aus dessen übrigen Aufgaben (Vault und Zustand reparieren, Blockaden lösen, Jobs anstoßen,
  tägliche Vorschläge)?
- Wo erscheinen Meldungen (A-65.23)?
- Dieser Knoten bleibt `entwurf`, bis die ersten beiden Fragen beantwortet sind.
