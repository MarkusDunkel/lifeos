---
id: JB-07
titel: Jobsuche – vom Inserat aufs Board
status: bereit
---

## Zweck
Keine passende Stelle bleibt liegen: Jede Stelle wird von einer KI gelesen und bekommt eine faire Chance.
Verliert sie gegen bessere, ist das in Ordnung. Der Betreiber muss dafür nichts tun.

## Verhalten
- **Ort:** Der Code prüft nur, ob ein Inserat in einem Wohn-Szenario liegt. Stichwörter entscheiden nichts.
- **Lesen:** Eine kleine KI liest jedes dieser Inserate ganz, ohne Grenze pro Tag. Im Zweifel lässt sie es
  durch. Neu gelesen wird nur, wenn sich Jobprofile oder Jobwünsche ändern.
- **Einschätzen:** Alles, was übrig bleibt, wird gründlich eingeschätzt, ohne Grenze pro Tag. Dazu kommt
  täglich eine kleine Stichprobe aus dem Aussortierten.
- **Auswahl:** Es zählt die Passung plus die Punkte des Wohn-Szenarios. Auf dem Board warten bis zu sechs
  Stellen in *New*: je Region die beste „bewerben“, dann die besten von allen. Eine Region ohne passende
  Stelle gibt ihren Platz weiter. Reichen die „bewerben“ nicht, füllen gute „vielleicht“ auf, im Titel
  markiert.
- Bei gleicher Punktzahl kommt die neuere Stelle zuerst. Wie lange eine Stelle wartet, zählt nicht.
- **Reihenfolge:** Oben in *New* steht, was als Nächstes geschrieben wird: selbst gestartete Bewerbungen, dann
  die beste Stelle jeder Vorrang-Region, dann der Rest nach Punkten. Der Betreiber darf umsortieren; seine
  Reihenfolge gilt für die nächste Nacht.
- **Schreiben:** Jede Nacht gehen die oberen drei aus *New* von selbst nach *Active*, aber nur so viele, dass in
  *Active* und *In Review* zusammen höchstens drei liegen. Was der Betreiber nach oben gezogen hat und keinen
  Platz fand, bleibt oben. Ein „vielleicht“ wird nur geschrieben, wenn er es hochgezogen hat.
- **Neu antreten:** Was in *New* übrig bleibt, tritt sofort wieder gegen alle anderen Stellen an. Wer gewinnt,
  bleibt mit Nummer und Kommentaren liegen; wer verliert, verlässt das Board und darf jederzeit wiederkommen.
- **Aussortieren:** *Declined* heißt nie wieder. *Not now* heißt, die Stelle darf nach zwei Wochen wieder
  mitspielen; ein gelöschtes Ticket zählt genauso. Ein Kommentar in eigenen Worten genügt auch: Eine KI liest
  ihn und verschiebt die Karte, im Zweifel nach *Not now*.
- Je Firma gibt es höchstens eine automatische Bewerbung in 30 Tagen.
- Aus dem Aussortieren wird nichts gelernt. Maßstab sind Jobprofile und Jobwünsche.

## Akzeptanzbeispiele
- AK-1: Angenommen, das Inserat „AI Software Developer“ der Nordwind Analytics GmbH liegt in einem
  Wohn-Szenario und enthält kein Stichwort der Jobprofile, wenn der Job-Matcher läuft, dann hat die KI es
  gelesen.
- AK-2: Angenommen, sechs Stellen in Region A haben Passung 90 bis 85 und eine in Region B hat 60, wenn die
  nächtliche Auswahl ein leeres Board füllt, dann stehen die aus Region B und die fünf besten aus A in *New*.
- AK-3: Angenommen, sechs Stellen warten in *New* und der Betreiber tut nichts, wenn die Nacht vorbei ist,
  dann stehen die drei besten in *Active* und *New* ist wieder aufgefüllt.
- AK-4: Angenommen, der Betreiber schreibt bei einer Stelle in *New* „diese Stelle bitte nicht mehr“, wenn das
  Board das nächste Mal geprüft wird, dann liegt die Karte in *Declined*.
- AK-5: Angenommen, eine Karte liegt seit 14 Tagen in *Not now* und das Inserat ist noch online, wenn die
  nächtliche Auswahl läuft, dann darf sie wieder nach *New*.

- AK-6: Angenommen, der Betreiber zieht zwei Karten in *New* nach oben, wenn die Nacht vorbei ist, dann sind
  diese beiden und die nächste darunter in *Active*.
- AK-7: Angenommen, in *In Review* liegen drei Bewerbungen, wenn die nächtliche Auswahl läuft, dann wird keine
  neue geschrieben.

## Annahmen der KI
- Nach *Active* und *In Review* zählt jede Bewerbung mit, auch selbst gestartete.

## Offene Fragen
- Keine.
