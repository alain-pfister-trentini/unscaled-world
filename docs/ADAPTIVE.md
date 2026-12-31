# Adaptive Veröffentlichung

Code: `unscaled/adaptive.py`, Schwellen: `[adaptive]` in `config.toml`, Zustand und Begründungen: `state/adaptive.json`.
Läuft im täglichen Workflow „Operate“, ohne Claude-Sitzung. Jede Plattform wird für sich entschieden.

## Ablauf je Plattform
1. **Basis:** 7 Tage ab dem ersten bestätigt öffentlichen Beitrag, ein Video pro Tag, keine Optimierung.
2. **Frequenztest:** 14 Tage, abwechselnd heutige Frequenz und ein Video mehr. So kommt jeder Wochentag in beiden Gruppen vor.
   Vier Tage nach Testende liegen alle 72-Stunden-Werte vor, dann fällt der Entscheid.
3. **Zeittest:** gleich aufgebaut, Hauptzeit gegen Alternative bei fester Frequenz. Danach folgt wieder ein Frequenztest.

Der erste Entscheid ist damit frühestens rund vier Wochen nach dem Start möglich. Ein Test mit zu wenigen Daten wird einmal verlängert.
Während eines Tests ändert sich nur der getestete Faktor. Formate und Einstiege werden in beiden Gruppen gleich zufällig gewählt.

## Regeln
| Entscheid | Bedingung |
|---|---|
| Erhöhen um 1 | Tagessumme mindestens 25 % höher (typischer Tag und Summe), p ≤ 0,05, mindestens 6 Tage und 300 Views je Gruppe, Wiedergabe mindestens 90 % der Vergleichsgruppe, Follower nicht schlechter. Alternativ belegt mehr neue Follower |
| Beibehalten | uneindeutig, zu wenige Daten oder unbekannte Wiedergabe |
| Senken um 1 | Kontrolltest zeigt weniger als 10 % Nutzen des letzten Videos, oder Wiedergabe fällt um mehr als 20 % |
| Sofort auf 1 | Plattformproblem, zwei Fehler in 7 Tagen, 70 % der monatlichen Rechenzeit verbraucht |

Obergrenze: 3 pro Tag, in den ersten 14 Tagen 2. Fehlende Werte können nie zu einer Erhöhung führen.
In einer Simulation mit erfundenen, stark schwankenden Zuschauerzahlen erhöhte ein Test ohne echten Nutzen in 7–10 % der Fälle.
Eine echte Verdopplung der Tagessumme erkannte er je nach Schwankung in 32–96 % der Fälle, ein Plus von 50 % in 26–71 %.
Deshalb muss jede Erhöhung später einen Kontrolltest gegen die tiefere Frequenz bestehen.
Der Test ist bewusst vorsichtig: Kleine Vorteile bleiben oft unerkannt, dafür steigt die Frequenz selten grundlos.

## Bewertung einzelner Videos (`growth.py`)
Neue Follower pro View 35 %, Wiedergabe 30 %, Reichweite 20 %, Engagement 15 %, jeweils mit der eigenen Plattform verglichen und
bei ±2 Standardabweichungen gekappt. Nicht gelieferte Bestandteile entfallen. Gelernt wird erst ab 8 gemessenen Beiträgen pro Plattform.
Die Gewichte sind eine redaktionelle Festlegung, keine Messung. Kosten zählen nicht mit, solange jedes Video gleich viel kostet (CHF 0).

## Trend-Platz
Höchstens einmal pro Woche ein zusätzliches Video zu einem Land mit mindestens doppeltem Interesse, das harmlos in den Nachrichten ist.
Nur nach der Basisphase, nie während eines Tests, nur bei freiem Platz. Es zählt nicht zur Tagesfrequenz und verdrängt nichts.

## Verfügbare Messwerte
| | YouTube | TikTok (Buffer) | Instagram (Buffer) |
|---|---|---|---|
| Views, Likes, Kommentare, Geteilt | ja | ja | ja |
| Wiedergabe in % | ja, 2–3 Tage verzögert | aus Ø Wiedergabezeit berechnet | aus Ø Wiedergabezeit berechnet |
| Erreichte Konten | nein | ja, lückenhaft | ja |
| Speicherungen | nein | nein | ja |
| Neue Follower pro Beitrag | ja | nein | nein (Buffer liefert sie für Reels nicht) |
| Abschlussrate, Wiederholungen, Profilbesuche, wiederkehrende Zuschauer | nein | nein | nein |

Buffer schreibt 0, wenn eine Plattform einen Wert auslässt. Nullen von TikTok und Instagram gelten deshalb als unbekannt.

## Limits
- **Buffer Free:** 10 geplante Beiträge pro Kanal; 150 Abfragen in 15 Minuten, 600 am Tag, 1000 pro Kanal in 30 Tagen (bei drei verbundenen Kanälen 3000). Zusätzliche Abfragen kosten nur, wenn jemand Guthaben kauft; die Engine kann das nicht.
- **YouTube:** 100 Uploads pro Tag im kostenlosen Kontingent.
- **TikTok, Instagram:** Das Tageslimit fragt die Engine bei Buffer ab und hält es ein.
- Bei voller Warteschlange wird gar nicht erst gerendert. Der Tag bleibt offen und wird später gefüllt.

## Von Hand eingreifen
`max_per_day = 1` in `config.toml` hält neue Tests bei einem Video. `PUBLISH_PAUSED=true` stoppt alles Neue.
