# Kontrollraum v2: Contracts, Läufe und Einstiegspunkte

Anforderungen: `spec/jobs/JB-01…05`, `spec/pages/PG-01-kontrollraum-v2/`. Pilot ist der Prozess Bewerbungen.

## Problem

Der alte Kontrollraum zeigt je Baustein eine Ampel aus Laufzeiten. Er beantwortet nicht, **wo** eine einzelne
Bewerbung hängt, **warum** und **wo man wieder ansetzt**. Beim Schreiben der Bewerbung gibt es nur „Lauf ok“
oder „Lauf fehlgeschlagen“.

## Varianten

1. **Ampeln verfeinern** (mehr Prüfungen je Baustein). Wenig Arbeit, aber weiter ohne Bezug zur einzelnen
   Bewerbung und ohne Verlauf.
2. **Contracts als Dateien im Vault.** Lesbar und versioniert über git, aber jede Statusänderung wäre ein Commit,
   und Fristen bräuchten trotzdem einen zweiten Speicher.
3. **Contracts als Zeilen in `lifeos.db`, nur anhängend** (gewählt). Jede Übergabe zwischen zwei Prozessen ist ein
   Contract je Bewerbung; jede Änderung ist eine neue Version.

## Empfehlung

Variante 3, Modul `lifeos.modules.room`:

- **Contract** = Übergabe von einem Prozess an den nächsten, je Bewerbung. Er enthält nie Texte, nur Fakten und
  Verweise auf Dokumente (Pfad, Speicher, Stand als Hash). Zwei Prüfungen: „geschrieben“ (Absender) und
  „gelesen“ (Empfänger).
- **Status** ergibt sich aus den Daten: grau (noch nicht), läuft (übergeben, Frist offen), grün, rot.
- **Rot hat immer eine Art:** technisch (Ausnahme, Limit, Timeout), Qualität (Prüfung nicht bestanden) oder
  ausgeblieben (Frist überschritten). Dazu der Fehlertext und **ein Einstiegspunkt** aus einer festen Liste
  (`recreate-snapshot`, `retry-freeze`, `restart-circle`, `resume-run`).
- **Reparaturen** sind Zeilen in `room_repairs`. Wer sie anfordert (Betreiber per Knopf, überwachender Agent per
  `POST /api/room/repair`), ist gleich. Der Prozess, der die Aktion ausführen kann, nimmt sie auf.
- **Fristen** prüft der Web-Prozess im Minutentakt. Der Worker ist dafür ungeeignet: Ein Agentenlauf blockiert ihn
  viele Minuten.
- **Schalter** `LIFEOS_APPLICATION_CIRCLE`: aus = der bisherige Writer arbeitet, C2/C3 bleiben grau mit Vermerk.

```mermaid
erDiagram
    room_subjects ||--o{ room_contracts : "hat Versionen von"
    room_subjects ||--o{ room_runs : "hat"
    room_runs ||--o{ room_events : "besteht aus"
    room_runs ||--o{ room_contracts : "schreibt (Agenten-Contracts)"
    room_subjects ||--o{ room_repairs : "wird repariert durch"
    room_subjects { int ticket PK
                    text process
                    text status
                    text closed }
    room_contracts { int seq PK
                     text contract
                     int ticket
                     int run
                     int step
                     text status
                     text fault
                     text repair
                     text deadline
                     json fields }
    room_runs { int number PK
                int ticket
                text outcome
                text stop_reason
                float cost_eur }
    room_events { int seq PK
                  int run
                  int step
                  text agent
                  text kind
                  json detail }
    room_repairs { int id PK
                   text action
                   int ticket
                   text state
                   text result }
```

```mermaid
sequenceDiagram
    participant J as Jobs-Seite
    participant B as Board
    participant W as Worker
    participant R as Raum (lifeos.db)
    participant Web as Web-Prozess
    J->>R: Apply: C1 (Snapshot, Ordner, Ticket)
    B->>W: Ticket in Active
    W->>R: C2 mit Frist 30 min
    W->>R: Kreis: Lauf, Ereignisse, Agenten-Contracts, C3
    B->>W: Ticket in Sent
    W->>R: C4 mit Frist 30 min, nach dem Einfrieren grün
    Web->>R: jede Minute: abgelaufene Fristen werden rot
```

## Folgen

- **Migration:** fünf neue Tabellen (`room_*`) über `Database.migrate("room", …)`. Bestehende Tabellen bleiben
  unberührt. Bewerbungen von vor dem Umbau werden beim nächsten Board-Durchgang aus dem Index nachgetragen.
- **Schnittstelle:** `/api/room/…` (Pipeline, Liste je Contract, ein Contract, Reparatur). Die Seite fragt ab;
  es gibt weder SSE noch WebSockets.
- **Alter Raum:** Umgezogene Bausteine zeigen dort keine Ampel mehr, sondern den Verweis auf den neuen Raum.
- **Später schwerer:** Web-Prozess und Worker schreiben beide in den Raum. Das trägt SQLite mit WAL; ein dritter
  schreibender Prozess auf einer anderen Maschine ginge so nicht.

## Der Kreis, wie er gebaut ist

- **Vier Agenten:** Recherche, Strategie, Lebenslauf, Anschreiben (`modules/applications/circle.py`). Die
  Strategie legt Anforderungen, Belege, Kernbotschaft und Umgang mit Lücken fest, bevor Text entsteht.
- **Der Manager** ordnet zuerst die Kommentare des Betreibers je einem Agenten zu (Schritt 0), prüft am Ende
  jeder Runde fest im Code und bewertet dann je Agent nach dessen Maßstab und das Ganze nach einem Ziel:
  Führt diese Bewerbung zu einem Gespräch, und ist jede Aussage verteidigbar?
- **Der Stand eines Laufs** liegt in `room_runs.data`. Ein abgebrochener Lauf setzt über den Einstiegspunkt
  „Lauf fortsetzen“ beim abgebrochenen Agenten wieder an.
- **Grenzen:** 3 Runden, 5 € zum Listenpreis, keine Verbesserung. Sie stehen in der Agentendatei unter `circle`.
- **Der Control-Room-Manager** (`modules/room/manager.py`) ist Code ohne Modell. Er legt je rotem Contract
  höchstens ein offenes Ticket an, mit Grund, Art der Störung, Einstiegspunkt und Link.
- Was vom Anforderungsbaum abweicht, steht dort als Annahme A-R42.1 bis A-R42.16.

## Umbau nach dem Probelauf (8.12.)

Der erste echte Lauf (#113) wurde vom eigenen Manager angenommen und war trotzdem deutlich schlechter als der
bisherige Writer: schwache Sprache, ein Checklisten-Argument, ein gestreckter Lebenslauf. Die Ursachen:

- **Die Strategie band zu stark.** Sie legte vor dem Schreiben Anforderungen fest, und eine feste Prüfung verlangte für jede
  einen Absatz mit Beleg. So entstand eine Aufzählung statt eines Arguments.
- **Die Lehren aus den versendeten Bewerbungen kamen nicht an.** Strategie und Manager sahen die Beispiele mit den
  Korrekturen des Betreibers nicht, und die Strategie überstimmte, was die Schreiber daraus gelernt hätten.
- **Der Manager ließ Sprache und Layout aus.** Seine Maßstäbe gewichteten Verteidigbarkeit über alles.
- **Ein kurzer Lebenslauf wurde fast auf das Dreifache gestreckt.**

Der neue Kreis:

```
Active → Recherche → Schreiber (Lebenslauf, dann Anschreiben) → Lektor → In Review
                 Mitte: Leser aus Firmensicht → Manager
```

- **Der Schreiber** nutzt die Prompts des bisherigen Writers unverändert, mit den versendeten Beispielen. Sein Entwurf ist
  der Ausgangspunkt; alles danach soll ihn verbessern. Der rote Faden (`plan`) ist seine Notiz, keine Vorgabe.
- **Der Lektor** verbessert nur die Sprache: Absätze, Headline, Profil, Wortlaut der Punkte. Der Code übernimmt nur diese
  Texte (`apply_edit`); Auswahl, Belege, Betreff und Anrede kann er nicht ändern.
- **Der Leser** liest wie die Person, die einstellt: ohne Master-Lebenslauf, Leitfaden und Beispiele, mit den Seitenbildern.
  Er nutzt standardmäßig ein anderes Modell als der Schreiber.
- **Der Manager** sieht alles, auch die Beispiele mit den Korrekturen des Betreibers, und vergleicht mit ihnen. Er sagt zu
  jedem Punkt des Lesers, ob er ihm folgt. Angenommen wird nur, wenn alles verteidigbar ist, jeder Agent mindestens 4 von 5
  hat, der Vergleich mit den versendeten Bewerbungen mindestens 4 von 5 ergibt und der Leser mit mindestens 4 einladen
  würde.
- **Der Lebenslauf** wird höchstens auf das 1,5-Fache der normalen Abstände gestreckt (`render.MAX_SPREAD`).
- **Läufe des ersten Kreises** bleiben ansehbar: Der Lauf speichert seinen Ring, und die alten Contract-Typen sind weiter
  registriert.

Die Annahmen dazu stehen im Baum als A-R43.1 bis A-R43.9.

## Ein Prüfer statt Lektor und Leser (8.12.)

Die Probe mit dem Kreis aus r43 an derselben Bewerbung (#113) zeigte: Fast die ganze Qualität kam aus dem Entwurf des
Schreibers. Die Stufen danach brachten wenig und schadeten mehrmals.

- **Der Lektor** änderte kaum etwas.
- **Der Leser** schwankte bei fast gleichem Text (4 → 3 → 4) und entschied damit, welcher Entwurf als „bester“ blieb.
- **Der Manager** zählte das Bild des Anschreibens als dritte Lebenslauf-Seite und ließ deshalb einen Punkt streichen und
  die Schrift verkleinern.
- **Annehmen war unmöglich:** Lücken, die der Master nicht schließt, hielten die Einladung unter 4, egal wie gut der Text
  wurde.
- **Seite 2 des Lebenslaufs** blieb in allen Läufen fast leer (18–22 %). Kein Modell hat das bemerkt.
- Ein Lauf kostete rund 10 € zum Listenpreis und 26 Minuten.

Der neue Kreis:

```
Active → Recherche → Schreiber → feste Prüfungen → Prüfer → [eine Überarbeitung] → In Review
```

- **Der Schreiber** bleibt, wie er war: die Prompts des bisherigen Writers mit den versendeten Beispielen.
- **Feste Prüfungen im Code:** Wortzahl, Seiten, Master-Einträge, nicht umgesetzte Kommentare und neu die Seitenfüllung.
  Hat der Lebenslauf zwei Seiten, misst `render.last_page_fill` im PDF die unterste Textzeile der letzten Seite. Unter 50 %
  korrigiert sich der Schreiber selbst.
- **Der Prüfer** (Contract `manager`, Standardmodell Opus) sieht alles, was der Schreiber sah, dazu die Seitenbilder und als
  Text, was der Code gemessen hat, mit der Reihenfolge der Bilder. Er liest einmal mit dem Maßstab des Betreibers und einmal
  aus Firmensicht. Er gibt höchstens fünf Punkte mit Zitat und konkreter Änderung, nennt nicht verteidigbare Aussagen,
  fehlende Firmenfakten und Grenzen.
- **Die Entscheidung trifft der Code:** ohne Punkte, nicht verteidigbare Aussagen und fehlende Fakten angenommen, sonst eine
  Überarbeitung. Danach prüft niemand noch einmal; die festen Prüfungen entscheiden über grün oder rot. Noten informieren
  nur. Grenzen gehen in den Bericht.
- **Läufe aus r42 und r43** bleiben ansehbar: Der Lauf speichert Ring und Mitte. In alten Läufen heißt die Mitte weiter
  „Manager“.

Die Annahmen dazu stehen im Baum als A-R44.1 bis A-R44.8.
