---
id: JB-03
titel: Bewerbungs-Kreis
status: bereit
---

## Zweck
Der heutige Writer wird in einzelne Agenten mit eigenen Contracts aufgeteilt, damit sichtbar und
prüfbar ist, was jeder beigetragen hat. Er wird dabei grundlegend überarbeitet, nicht nur neu dargestellt.

## Verhalten
- Seit 2026-12-19 schreibt der Kreis jede Bewerbung zweimal, mit zwei Paaren aus Schreiber und Reviewer
  (JB-06): eine Recherche, dann je Paar Schreiber und Reviewer; der Reviewer gibt Punkte, die der Schreiber
  im selben Gespräch abwägt. Der Betreiber wählt blind zwischen den zwei
  Kandidaten (FN-02.03). Ohne zwei gültige Paare gilt das Folgende unverändert für eine Bewerbung.
- Seit r45 liest der Kreis Prompts, Modelle, Aufwand und Grenzen seiner Agenten aus ihren
  Baustein-Dateien im Vault und Revisionen und Budget aus dem Baustein „Application circle“; Wortgrenzen,
  Füllgrad und Mindestnote sind Schwellen der Kriterien in A2, der Maßstab des Reviewers der Abschnitt
  `## Rubric` in A1 und A2 (FN-01.09). Was der Code prüft, meldet er unter dem Namen des Kriteriums
  (FN-01.10).
- Kreis: Recherche → Schreiber, in der Mitte der Prüfer (JB-04). Einstieg: Ticket in *Active*.
  Ausstieg: *In Review*.
- Die Agenten arbeiten im Uhrzeigersinn, die Recherche gibt an den Schreiber weiter. Danach prüft
  der Prüfer den Entwurf.
- Der Kreis läuft im Idealfall einmal durch. Hat der Prüfer Punkte, überarbeitet der Schreiber
  **einmal**; danach entscheidet der Betreiber, es gibt keine zweite Prüfung.
- Jeder Agent hat einen Contract, der Prüfer auch (JB-04):

| Agent | Felder im Contract | Rot, wenn … |
|---|---|---|
| Recherche | Quellen, Zahl der Websuchen, beantwortete Fragen aus den Kommentaren des Betreibers | keine Quelle, oder ein Kommentar, der nach Fakten, Inhalten oder Recherche fragt, wurde nicht beantwortet |
| Schreiber | Lebenslauf, Anschreiben, roter Faden (`plan`), Seiten, Füllung der letzten Lebenslauf-Seite, Wortzahl, gewählte Master-Einträge, vorgeschlagene und abgelehnte Master-Updates | eine feste Prüfung schlägt fehl: nur Master-Einträge, höchstens zwei Seiten Lebenslauf und eine Seite Anschreiben, eine zweite Lebenslauf-Seite mindestens zur Hälfte gefüllt, 350 bis 400 Wörter |

- Dazu steht in jedem Agenten-Contract das Ergebnis des letzten Laufs, die Einschätzung des Prüfers
  und ob Nacharbeit nötig ist.
- **Schreiber:** Er schreibt erst den Lebenslauf, dann das Anschreiben, das auf dem Lebenslauf aufbaut,
  so wie der Writer es bisher tat. Beide Aufrufe lernen aus den versendeten Bewerbungen mit Erstentwurf
  und den Korrekturen des Betreibers. Der rote Faden (`plan`) ist seine eigene Notiz und bindet nicht.
  Muss er nacharbeiten, schreibt er nur das Dokument neu, das die Punkte des Prüfers nennen.
- **Angaben zur Bewerbung:** Die Recherche sucht zuerst drei Angaben, dann erst schreibt sie Notizen zur
  Firma: die Seite dieser Stelle auf der Website der Firma, die Postanschrift und die Ansprechperson.
  Jede Angabe trägt die Seite, von der sie stammt, und wie sicher sie ist: bestätigt, unsicher, nicht
  gefunden oder vom Betreiber. Ohne Quelle oder mit einer Jobbörse als Quelle gilt nichts als bestätigt,
  und eine Jobbörse ist nie die Seite zum Bewerben. Ist die Stelle bei der Firma nicht zu finden, steht
  dort ihre Karriereseite mit „nicht gefunden“. Der Code setzt Anschrift und Anrede in den Brief, kein
  Schreiber ändert sie; was der Betreiber von Hand geändert hat, bleibt.
- **Kommentar am Ticket:** Er ist kurz: die Links, die drei Angaben mit Quelle, höchstens fünf Zeilen
  „Das musst du wissen“. Der ganze Bericht steht bei der Bewerbung und ist verlinkt. Solange der
  Betreiber nicht zwischen zwei Kandidaten gewählt hat, fehlen die Hinweise; sie kommen nach der Wahl
  als eigener Kommentar, nur zum gewählten Kandidaten.
- **Seite „Sent“:** Sie zeigt je Bewerbung den Link zum Bewerben, die Anschrift und die Ansprechperson
  mit Quelle. Weicht der verschickte Brief von der Recherche ab, steht dort keine Quelle als Beleg.
- **Seitenfüllung:** Hat der Lebenslauf zwei Seiten, misst der Code im fertigen PDF, wie weit die
  unterste Textzeile der zweiten Seite reicht. Unter der Hälfte bessert der Schreiber selbst nach: mehr
  passende Einträge oder Punkte aus dem Master wählen, oder auf eine Seite kürzen.
- **Ein neuer Lauf ohne Kommentar schreibt frisch.** Den früheren Entwurf sehen Schreiber und Prüfer nur
  bei einer Überarbeitung mit Kommentaren.
- **Kommentare:** Die Recherche beantwortet nur Kommentare, die nach Fakten fragen, die nachgeschlagen
  werden müssen. Alles andere geht an den Schreiber. Jeder Kommentar wird von genau einem Agenten
  behandelt; der Contract des Prüfers zeigt, welcher Agent welchen Kommentar übernommen hat, und ein
  nicht umgesetzter Kommentar wird ein Punkt für die Überarbeitung (JB-04).
- Ändert sich die Ausgabe der Recherche, wird der Contract des Schreibers ungültig, und der Schreiber
  arbeitet neu.
- „Ungültig“ ist kein Rot: Der Contract fällt auf grau zurück und trägt den Vermerk, seit welchem Schritt
  er ungültig ist.
- Am Ende jedes Laufs erzeugt der Kreis Lebenslauf und Anschreiben als PDF und legt sie beim Lauf ab (JB-02).
- Jeder Agent schreibt Ereignisse in den gemeinsamen Speicher (JB-01).
- **Fortsetzen:** Jeder Agent legt sein Ergebnis beim Lauf ab, bevor der nächste beginnt. Bricht ein
  Lauf technisch ab (Ausnahme, Nutzungslimit, Deploy), ist der Contract des abgebrochenen Agenten rot
  mit der Art „technisch“, dem Fehlertext und dem Einstiegspunkt „Lauf fortsetzen“. Der Lauf setzt
  dann bei diesem Agenten wieder an. Der zweite Einstiegspunkt ist „Kreis neu starten“.
- Der Betreiber steht außerhalb des Kreises. Kommentiert er nach dem Review und zieht das Ticket wieder
  auf *Active*, startet ein neuer Lauf mit seinen Kommentaren als Auftrag.
- **Der neue Kreis ersetzt den heutigen Writer erst, wenn er sich bewährt hat.** Bis dahin läuft er
  hinter einem Schalter, damit echte Bewerbungen nicht von einem halbfertigen Umbau getroffen werden.
- Es gibt einen Schalter für alle Bewerbungen. Nach fünf abgeschickten Bewerbungen aus dem Kreis
  entscheidet der Betreiber in einem eigenen Ticket über das Ablösen des Writers.

## Akzeptanzbeispiele
- AK-1: Angenommen, der Schalter ist an und #412 wird nach *Active* gezogen, wenn der Kreis einmal
  durchläuft und der Prüfer keinen Punkt hat, dann zeigt der Lauf die Schritte „1 Recherche ·
  2 Schreiber · 3 Prüfer ✓“, beide Agenten-Contracts und der Prüfer sind grün und das Ticket steht in
  *In Review*.
- AK-2: Angenommen, der Schalter ist aus und #415 wird nach *Active* gezogen, dann schreibt der heutige
  Writer die Bewerbung wie bisher, im Kontrollraum v2 entsteht kein Lauf des Kreises, und C2 und C3 von
  #415 bleiben grau.
- AK-3: Angenommen, die Recherche findet zu „Nordwind Analytics GmbH“ keine Quelle, wenn ich ihren
  Contract öffne, dann ist er rot mit dem Grund „keine Quelle“ und zeigt „Websuchen: 5“.
- AK-4: Angenommen, #412 trägt die Kommentare Nr. 1 „Wie groß ist das Data-Team?“ und Nr. 2 „Nutzen sie
  dbt?“, und die Recherche beantwortet nur Nr. 1, wenn ich ihren Contract öffne, dann ist Nr. 1 als
  beantwortet mit Quelle aufgeführt, Nr. 2 als offen, und der Contract ist rot mit dem Grund
  „Kommentar 2 nicht beantwortet“.
- AK-5: Angenommen, der Lebenslauf des Schreibers ergibt drei Seiten, wenn ich seinen Contract öffne,
  dann zeigt er die Seiten und ist rot mit dem Grund „CV has 3 pages (max. 2)“.
- AK-6: Angenommen, das Anschreiben hat 342 Wörter, dann ist der Contract des Schreibers rot („unter
  350 Wörter“); mit 412 Wörtern ist er rot („über 400 Wörter“); mit 350 und mit 400 Wörtern ist er wegen
  der Wortzahl nicht rot.
- AK-7: Angenommen, der Lebenslauf hat zwei Seiten und die zweite ist nur zu 19 % gefüllt, dann bessert
  der Schreiber selbst nach; gelingt das nicht, steht im Contract „Last CV page filled: 19%“, der Prüfer
  bekommt den Befund als gemessene Tatsache, und nach der Überarbeitung endet der Lauf rot mit diesem
  Befund im Bericht.
- AK-8: Angenommen, Recherche und Schreiber sind in Lauf 8 grün, wenn der Prüfer eine fehlende
  Firmentatsache nennt und die Recherche in Schritt 4 nacharbeitet, dann ist der Contract des Schreibers
  danach grau mit dem Vermerk „ungültig seit Schritt 4“ – weder grün noch rot.
- AK-9: Angenommen, #412 wird nach dem Review mit „Absatz 2 kürzer“ kommentiert und auf *Active* gezogen,
  dann startet ein neuer Lauf, dessen Auftrag diesen Kommentar als Nr. 1 enthält; der frühere Lauf bleibt
  unverändert auswählbar.
- AK-10: Angenommen, der Schreiber schlägt aus einem Kommentar des Betreibers ein Master-Update
  vor und ein zweites wird abgelehnt, weil es keinen Kommentar nennt, wenn ich seinen Contract öffne,
  dann stehen dort ein vorgeschlagenes und ein abgelehntes Master-Update mit Grund.
- AK-11: Angenommen, #412 trägt die Kommentare Nr. 1 „Nutzen sie dbt?“ und Nr. 2 „Absatz 2 kürzer“, wenn
  der Lauf endet, dann führt der Contract der Recherche nur Nr. 1 als beantwortet mit Quelle und ist
  wegen Nr. 2 nicht rot, und der Manager-Contract zeigt „Nr. 1 → Recherche, Nr. 2 → Schreiber“.
- AK-12: Angenommen, #412 wird mit „Das Wort ‚spannend‘ streichen“ kommentiert und auf *Active*
  gezogen, dann beginnt der neue Lauf beim Schreiber; die Recherche wird aus dem vorigen Lauf
  übernommen und ist so gekennzeichnet.

- AK-13: Angenommen, der Prüfer nennt in Lauf 9 zwei Punkte zum Anschreiben, dann schreibt der
  Schreiber nur das Anschreiben einmal neu, der Prüfer prüft nicht noch einmal, und der Lauf endet
  grün mit „revised once after the review“.
- AK-14: Angenommen, der Prüfer nennt sieben Punkte, dann bekommt der Schreiber nur die ersten fünf,
  und der Contract des Prüfers zeigt fünf.
- AK-15: Angenommen, Lauf 9 bricht beim Prüfer mit „usage limit reached“ ab, wenn ich den Contract des
  Prüfers öffne, dann ist er rot mit der Art „technisch“, dem Fehlertext und dem Einstiegspunkt „Lauf
  fortsetzen“; nach dem Fortsetzen läuft nur der Prüfer, Recherche und Schreiber laufen nicht noch
  einmal.
- AK-16: Angenommen, #412 wurde schon einmal geschrieben und wird ohne Kommentar wieder auf *Active*
  gezogen, dann schreibt der Schreiber frisch und sieht den früheren Entwurf nicht.
- AK-17: Angenommen, die Recherche findet für „Nordwind Analytics GmbH“ die Anschrift im Impressum,
  wenn der Lauf endet, dann steht genau diese Anschrift in beiden Kandidaten, und der Kommentar am Ticket
  nennt sie mit Link zum Impressum und „bestätigt“.

## Annahmen der KI
- A-R59.1 (offen, r59 vom 2026-12-21): Eine Ansprechperson, die nur in der Anzeige einer Jobbörse steht,
  wird angeschrieben, aber als „unsicher“ gekennzeichnet.
- A-R59.2 (offen, r59): Einer Bewerbung von vorher fehlen die Angaben; ihre nächste Überarbeitung beginnt
  deshalb bei der Recherche.
- A-R44.1 (offen, Umbau r44 vom 2026-12-08): Zwei Agenten im Ring (Recherche, Schreiber), in der Mitte
  ein Prüfer statt Lektor, Leser und Manager. Anlass: In der Probe mit r43 (#113) kam fast die ganze
  Qualität aus dem Entwurf des Schreibers. Der Lektor änderte kaum etwas. Der Leser schwankte bei
  fast gleichem Text (4 → 3) und entschied über den besten Entwurf. Der Manager zählte das Bild des
  Anschreibens als Lebenslauf-Seite und ließ deshalb kürzen. Entscheidung des Betreibers vom 08.12.:
  genau dieses Setup bauen.
- A-R44.2 (offen, r44): Eine Überarbeitung, danach keine zweite Prüfung. Ein zweites Urteil desselben
  Modells über fast denselben Text ist vor allem Rauschen; der Betreiber liest ohnehin selbst.
- A-R44.3 (offen, r44): Die Seitenfüllung ist eine feste Prüfung im Code (mindestens 50 % der zweiten
  Seite), kein Urteil eines Modells: Ein Modell hat Seiten auf den Bildern falsch gezählt.
- A-R44.4 (offen, r44): Lücken, die der Master nicht schließt, sind Grenzen für den Bericht und lösen
  keine Nacharbeit aus. In r43 hielten sie die Einladung unter 4 und machten Annehmen unmöglich.
- A-R43.1 (ersetzt am 08.12. durch A-R44.1; Umbau r43 vom 2026-12-08): Drei Agenten im Ring (Recherche, Schreiber, Lektor),
  der Leser aus Firmensicht und der Manager in der Mitte. Anlass: Der Probelauf mit Strategie (#113)
  war deutlich schlechter als der bisherige Writer. Die bindende Strategie mit Absatz-Abdeckung ergab
  einen Checklisten-Brief, und die Lehren aus den versendeten Beispielen kamen nicht an. Entscheidung
  des Betreibers vom 08.12.: Umbau so umsetzen, ein Schreiber für Lebenslauf und Anschreiben.
- A-R43.2 (offen, r43): Der Schreiber nutzt die Prompts des bisherigen Writers unverändert. So ist
  sein Entwurf mindestens so gut wie der Writer. (Gilt in r44 weiter.)
- A-R43.3 (ersetzt am 08.12. durch A-R44.1): Der Leser nutzt standardmäßig ein anderes Modell als der Schreiber
  (`models.reader`), damit sein Blick unabhängig ist.
- A-R43.4 (ersetzt am 08.12. durch A-R44.1): Der Leser liest nicht, solange eine feste Prüfung offen ist oder ein Kommentar
  nicht umgesetzt wurde: Dann schickt der Manager die Arbeit ohne Urteil zurück, und kein Aufruf wird
  verschwendet.
- A-R43.6 (offen, r43; in r44 nur noch Recherche → Schreiber): Der Manager kann nicht mehr überstimmen, dass ein Nachfolger neu arbeitet:
  Bei drei Agenten baut jeder unmittelbar auf dem vorigen auf, und ein Lektor auf einem alten Entwurf
  wäre falsch.
- A-R43.5 (offen, r43): Ein neuer Lauf ohne Kommentar bekommt den früheren Entwurf nicht, damit er sich
  nicht an einen schwachen Entwurf anlehnt.
- A-R42.1 (ersetzt am 08.12. durch A-R43.1; Bau r42 vom 2026-12-07): Vier Agenten statt drei.
  Die Strategie steht zwischen Recherche und Lebenslauf (Entscheidung des Betreibers vom 07.12.). Ihre Felder und festen Prüfungen
  stehen in der Tabelle oben.
- A-R42.2 (ersetzt am 08.12. durch A-R43.1): Die Strategie markiert zwei bis drei Anforderungen für
  das Anschreiben.
  Die feste Prüfung des Anschreibens verlangt nur für diese einen Absatz mit Beleg, nicht für alle
  drei bis fünf. Grund: Fünf Anforderungen in 400 Wörtern ergeben eine Aufzählung, kein Argument.
- A-R42.3 (offen, Bau r42): Kommentare ordnet der Kreis-Manager zu, in einem eigenen kurzen Aufruf
  vor dem ersten Agenten („0 Order“ in der Zeitleiste). Es gibt ihn nur, wenn Kommentare vorliegen.
  Das ersetzt A-65.36 („kein eigener Schritt“): Ohne feste Zuordnung vorab haben im Test zwei Agenten
  denselben Kommentar übernommen oder keiner. Ein Kommentar, der mehrere Agenten betrifft, gehört dem
  ersten im Uhrzeigersinn.
- A-R42.4 (offen, Bau r42): Eine Überarbeitung beginnt beim ersten Agenten, den ein Kommentar
  betrifft. Die Ergebnisse der Agenten davor werden aus dem vorigen Lauf übernommen und sind im
  Contract so gekennzeichnet.
- A-R42.5 (offen, Bau r42): Schlägt eine feste Prüfung fehl, bessert der Agent in seinem Schritt bis
  zu zweimal selbst nach, bevor der Contract rot wird. Der Contract zeigt die Zahl der Versuche.
- A-R42.6 (offen, Bau r42): Läufe sind fortsetzbar (siehe Verhalten). Der Worker setzt einen
  abgebrochenen Lauf nicht von selbst fort; das geschieht über den Einstiegspunkt.
- A-65.16 (offen, PR #68): Der Schalter ist anfangs aus. An: Tickets, die ab dann nach *Active* kommen,
  gehen an den Kreis; ein bereits laufender Writer arbeitet zu Ende. Aus: alles wie heute. Die Oberfläche
  des Kontrollraums v2 ist unabhängig vom Schalter sichtbar. (Dass es ein Schalter für alle ist, ist
  entschieden.)
- A-65.18 (offen, PR #68): Die festen Prüfungen des Lebenslaufs sind die heutigen: nur Einträge und
  Punkte aus dem Master-Lebenslauf, höchstens zwei Seiten. Für das Anschreiben gilt zusätzlich zur
  Wortzahl weiterhin: höchstens eine Seite.
- A-65.30 (offen, PR #68): Die Wortgrenze 350–400 gilt für deutsche und englische Anschreiben gleich
  und zählt den Brieftext ohne Adresse, Betreff und Grußformel.
- A-65.36 (offen, PR #68): Die Agenten übernehmen Kommentare im Uhrzeigersinn: Die Recherche nimmt, was
  nach Fakten, Inhalten oder Recherche fragt; der Lebenslauf, was den Lebenslauf betrifft; das Anschreiben
  den Rest. Der Manager prüft bei seiner Bewertung, dass jeder Kommentar genau einen Agenten hat, und
  stößt bei einem unbehandelten Kommentar den passenden Agenten an. Es gibt dafür keinen eigenen Schritt
  vor der Recherche; die Zeitleiste beginnt weiter mit „1 Recherche“.
- A-65.38 (offen, PR #68): „Abgeschickt aus dem Kreis“ heißt: Ticket in *Sent*, und der letzte Stand
  vor dem Absenden stammt aus einem Lauf des Kreises. Das System zählt nicht selbst mit und schaltet nichts
  um; die Planung legt das Entscheidungs-Ticket gleich mit an, es wartet auf den Betreiber.

## Offene Fragen
- Wer ordnet einen Kommentar einem Agenten zu, und was gilt für einen Kommentar, der Lebenslauf und
  Anschreiben zugleich betrifft, etwa „mehr Gewicht auf Python“ (A-65.36)? Vorschlag: Er gehört dem
  ersten betroffenen Agenten im Uhrzeigersinn; der Manager achtet in der Gesamtsicht darauf, dass der
  Nachfolger dazu passt.
- Wer legt das Ticket zur Entscheidung über den Writer an, und wann (A-65.38)?
- Der Schalter und der alte Raum: siehe FN-01.08, A-65.37.
