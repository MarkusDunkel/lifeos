# Begriffe und Datenmodell

Stand: nur die Begriffe aus Anforderung #65 (Control Room v2). Bezeichnungen wie *Active* oder
*In Review* sind die Spalten des Bewerbungs-Boards.

## Begriffe
| Begriff | Bedeutung |
|---|---|
| Quelle | Woher Daten in eine Pipeline kommen (im Piloten: Inserate). |
| Prozess | Ein Baustein der Pipeline, der Daten verarbeitet. KI-Arbeit gibt es nur innerhalb eines Prozesses. |
| Datenbestand | Was LifeOS aufbewahrt (im Piloten: Archiv, Beispiele). |
| Pipeline | Quellen, Prozesse und Datenbestände als Kette. Feste Pipelines sind Ketten, Agenten-Prozesse Kreise. |
| Verbindung | Der Übergang zwischen zwei Gliedern der Kette. Jede Verbindung hat genau einen Contract. |
| Contract | Feste Vereinbarung an einer Verbindung oder im Zentrum eines Agenten: festes Schema mit Pflichtfeldern, eine Frist, ein gespeicherter Status. Speichert keine Texte, sondern verweist auf den Stand der Dateien im Vault. |
| Prüfung | Teil eines Contracts. An einer Verbindung gibt es zwei: „geschrieben“ (Sender) und „gelesen“ (Empfänger). |
| Frist | Zeitpunkt, bis zu dem ein Contract erfüllt sein muss. Über sie wird auch ein ausgebliebener Lauf rot. |
| Status | Der gespeicherte Zustand eines Contracts: nicht fällig (grau), läuft, erfüllt (grün), gestört (rot). |
| Ungültig | Ein Agenten-Contract, dessen Vorgänger seine Ausgabe geändert hat: grau mit Vermerk, bis der Agent neu läuft. |
| Sammelansicht | Die Pipeline zeigt je Contract Zähler über alle laufenden Bewerbungen; ein Klick listet die Bewerbungen. |
| Agenten-Kreis | Darstellung und Arbeitsweise eines Agenten-Prozesses: Einstieg, Agenten im Uhrzeigersinn, Ausstieg, Kreis-Manager in der Mitte. |
| Agent | Ein Glied des Kreises mit eigenem Contract (im Piloten: Recherche, Schreiber, Lektor; bis 07.12. Recherche, Strategie, Lebenslauf, Anschreiben). |
| Kreis-Manager | Sitzt in der Mitte eines Kreises, bewertet die Ergebnisse der Agenten und entscheidet, ab welchem Agenten es weitergeht. Hat selbst einen Contract. |
| Leser | Sitzt bei Bewerbungen neben dem Kreis-Manager: liest das Ergebnis wie die Person, die bei der Firma einstellt, und urteilt nur. Hat einen eigenen Contract. |
| Control-Room-Manager | Allgemeiner Manager des Raums (Nachfolger des LifeOS-Managers). Meldet Störungen, bewertet keine Inhalte. |
| Lauf | Ein vollständiger Durchgang eines Kreises für einen Auftrag, vom Einstieg bis zum Ausstieg oder Stopp. Alle Läufe bleiben erhalten. |
| Runde | Ein Durchgang im Uhrzeigersinn innerhalb eines Laufs, gefolgt von der Bewertung des Managers. |
| Schritt | Eine Arbeit eines Agenten oder des Managers innerhalb eines Laufs; Schritte sind je Lauf fortlaufend nummeriert. |
| Ereignis | Eintrag im gemeinsamen Ereignis-Speicher: gestartet, Tokens verbraucht, Schritt, fertig, Contract erfüllt, Contract gestört. |
| Nacharbeit | Der Manager lässt ab einem bestimmten Agenten noch einmal arbeiten. |
| Stoppgrund | Warum ein Kreis endete: bestanden oder eine harte Grenze (3 Runden, 5,00 € je Lauf, keine Verbesserung). |
| Kommentar | Nummerierte Anmerkung des Betreibers am Ticket; Auftrag an den Kreis. Jeder Kommentar wird von genau einem Agenten behandelt. |
| Maßstab | Text je Agent, nach dem der Kreis-Manager dessen Ergebnis bewertet; der Betreiber pflegt ihn im Vault. |

## Datenmodell
```mermaid
erDiagram
    PIPELINE ||--|{ GLIED : "besteht aus"
    GLIED ||--o{ VERBINDUNG : "sendet"
    GLIED ||--o{ VERBINDUNG : "empfängt"
    VERBINDUNG ||--|| CONTRACT_SCHEMA : "hat genau eines"
    AGENT ||--|| CONTRACT_SCHEMA : "hat im Zentrum"
    GLIED ||--o{ AGENT : "Prozess enthält (Kreis)"
    CONTRACT_SCHEMA ||--o{ CONTRACT : "je Auftrag"
    AUFTRAG ||--o{ CONTRACT : "betrifft"
    AUFTRAG ||--o{ LAUF : "hat"
    LAUF ||--|{ SCHRITT : "besteht aus"
    SCHRITT ||--o{ EREIGNIS : "erzeugt"
    SCHRITT ||--o{ CONTRACT_STAND : "hinterlässt"
    CONTRACT ||--|{ CONTRACT_STAND : "Verlauf"

    GLIED { string art "Quelle | Prozess | Datenbestand" }
    CONTRACT_SCHEMA { string pflichtfelder  string frist }
    CONTRACT { string status "nicht fällig | läuft | erfüllt | gestört"  string pruefungen  string felder  string verweise_auf_vault_stand }
    AUFTRAG { string ticket "im Piloten: eine Bewerbung" }
    LAUF { int nummer  string stoppgrund  float kosten }
    SCHRITT { int nummer  string wer "Agent, Leser oder Manager"  int runde }
    EREIGNIS { string art  datetime zeit  int tokens }
```
