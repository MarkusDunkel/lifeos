---
id: JB-05
titel: Control-Room-Manager
status: bereit
---

## Zweck
Ein allgemeiner Manager für den ganzen Raum, Nachfolger des heutigen LifeOS-Managers. Er sorgt dafür,
dass der Betreiber von Störungen erfährt, ohne selbst in den Raum schauen zu müssen.

## Verhalten
- Seit r45 baut der Raum-Manager sein Ticket aus genau den Angaben, die auch das Panel zeigt: je rotem
  Contract die durchgefallenen Kriterien mit Befund, Wert und Anleitung, die Reparatur mit ihrem Aufruf
  und den Link auf die Definition im Wissens-Hub (FN-01.10).
- Neben den Kreis-Managern gibt es einen allgemeinen Control-Room-Manager (Nachfolger des heutigen
  LifeOS-Managers). Er meldet Störungen, die er im Raum entdeckt, und sieht dasselbe Rot wie der Betreiber.
- Er bewertet keine Inhalte und spricht keine Agenten an.
- Code ändert er nur über die Factory: Er gibt ein `factory-todo`-Issue auf und öffnet keinen Pull Request
  selbst. Seine Meldung verlinkt das Issue und, sobald es ihn gibt, den Pull Request.
- Er liest dieselben Ereignisse und Contracts über dieselbe Schnittstelle wie die Oberfläche (JB-01).
- Meldungen verlinken über den Deep Link direkt auf einen Lauf (FN-01.04).
- Beide Manager arbeiten nebeneinander bis zum Ende des Umzugs: Der LifeOS-Manager bleibt für den alten
  Raum zuständig und behält bis dahin alle seine übrigen Aufgaben; der Control-Room-Manager liest nur v2.
  Für den Bewerbungsprozess meldet ab dann nur noch der Control-Room-Manager.
- Über das Ablösen des LifeOS-Managers entscheidet der Betreiber in einem eigenen Ticket.
- Jede Meldung nennt zusätzlich die Art der Störung (technisch, Qualität, ausgeblieben) und den
  Einstiegspunkt für die Reparatur. Dieselben Einstiegspunkte löst der Betreiber in der
  Contract-Ansicht per Knopf aus; ein überwachender Agent nutzt `POST /api/room/repair`.

## Akzeptanzbeispiele
- AK-1: Angenommen, C2 von #412 ist seit 10:30 rot (Kreis nicht begonnen), wenn der Control-Room-Manager
  das nächste Mal läuft, dann gibt es genau eine Meldung, die Contract, Grund und Bewerbung nennt und auf
  den Kontrollraum v2 an dieser Stelle verlinkt.
- AK-2: Angenommen, Lauf 8 für #415 endete rot (Höchstzahl an Runden), wenn der Control-Room-Manager
  läuft, dann verlinkt seine Meldung direkt auf Lauf 8 im Modal; er stößt keinen Agenten an und ändert
  keinen Contract.
- AK-3: Angenommen, alle Contracts im Raum sind grau, laufend oder grün, wenn der Control-Room-Manager
  läuft, dann entsteht keine Meldung.
- AK-4: Angenommen, zu C2 von #412 gibt es bereits eine offene Meldung, wenn der Control-Room-Manager
  erneut läuft und C2 noch rot ist, dann entsteht keine zweite Meldung.
- AK-5: Angenommen, die Ursache eines Rots liegt im Code, wenn der Control-Room-Manager sie beheben
  lassen will, dann entsteht ein Issue mit dem Label `factory-todo` und kein Pull Request von ihm, und
  seine Meldung verlinkt dieses Issue.
- AK-6: Angenommen wie AK-5 und die Factory hat zu dem Issue einen Pull Request geöffnet, wenn der
  Control-Room-Manager das nächste Mal läuft, dann verlinkt die Meldung zusätzlich diesen Pull Request.
- AK-7: Angenommen, der Umzug ist nicht abgeschlossen und im alten Raum wird der Job-Matcher auffällig,
  dann meldet das wie bisher der LifeOS-Manager und der Control-Room-Manager nicht; ein rotes C2 von #412
  meldet nur der Control-Room-Manager.

## Annahmen der KI
- A-R42.13 (offen, Bau r42 vom 2026-12-07): AK-5 und AK-6 (Ursache im Code → `factory-todo`-Issue)
  sind nicht gebaut. Sie brauchen die Factory und ein Urteil durch ein Modell; beides stand beim Bau
  nicht zur Verfügung.
- A-R42.14 (offen, Bau r42): Der Control-Room-Manager läuft im Worker nach jeder Prüfung des
  Bewerbungs-Boards, nicht im Web-Prozess. Er meldet auch rote Agenten-Contracts des letzten Laufs,
  sobald der Lauf steht. Ein Fehler, eine Meldung: Hat der Kreis-Manager rot gestoppt, meldet er nur
  dessen Contract; fehlt C3, weil der Lauf abgebrochen ist, meldet er nur die Abbruchstelle. Wird
  ein Contract wieder grün, bleibt das Ticket offen, bis der Betreiber es schließt.
- A-65.23 (offen, PR #68): Eine Meldung ist wie heute ein Ticket auf dem Board „LifeOS Tasks“; je
  rotem Contract höchstens eine offene Meldung.
- A-65.32 (offen, PR #68): Der Control-Room-Manager läuft im Takt der heutigen Wache (alle paar
  Minuten, ohne Modell, solange nichts rot ist).
- Das Ticket zur Entscheidung über das Ablösen legt die Planung gleich mit an; es wartet auf den
  Betreiber (wie A-65.38 in JB-03).

## Offene Fragen
- Wo erscheinen Meldungen (A-65.23)?
