# Betrieb

## Einmalige Inbetriebnahme
**Eigentümer** (Identität, Telefonnummer und Zustimmung zu den Bedingungen lassen sich nicht automatisieren):
1. Eigene E-Mail-Adresse für die Marke anlegen, zugleich Kooperationskontakt.
2. `unscaledworld` auf TikTok, Instagram (professionelles Konto, Creator) und YouTube anlegen. Texte unten, Bilder in `brand/`.
3. Gratiskonto bei [Buffer](https://buffer.com) **nur für diese Marke** anlegen und die Kanäle verbinden. Keine Zahlungsdaten.
4. Buffer → Settings → API: Schlüssel mit Rechten für Konto (lesen), Posts (lesen/schreiben), Assets (lesen/schreiben), Insights (lesen).
   In GitHub als Actions-Secret `BUFFER_API_KEY` speichern (nie in Chat oder Dateien).

**Danach ohne Eigentümer:**
5. Workflow „Rehearsal“ mit `check`: lädt ein Testvideo hoch, legt auf TikTok und Instagram einen Entwurf an und löscht ihn wieder,
   und veröffentlicht auf YouTube ein **privates** Testvideo als Zustellnachweis.
6. Bestandene Plattformen in `config.toml` unter `live` eintragen. Ab dann gehen Videos ohne Einzelfreigabe öffentlich.
7. Workflow „Operate“ einmal starten und die ersten echten Beiträge auf der Plattform kontrollieren.

TikTok und Instagram haben über Buffer keinen privaten Modus. Dort ist erst der erste öffentliche Beitrag der Zustellnachweis.

## Was täglich passiert (06:23 UTC)
Messwerte holen → Trends und Krisenlage prüfen → fehlende Tage (heute bis übermorgen) füllen → Video erzeugen → Qualitäts-Gate →
in Buffer einplanen → Zustand und Dashboard ins Repo schreiben. Fällt ein Lauf aus, sind die nächsten zwei Tage bereits eingeplant.

## Notstopp
- Neue Beiträge: Repository-Variable `PUBLISH_PAUSED` auf `true` setzen (oder `live = []`).
- Bereits geplante Beiträge: in Buffer löschen oder die Warteschlange pausieren. Der Schalter in GitHub hält sie **nicht** auf.

## Schutzmechanismen
- Kein Schlüssel oder keine freigegebene Plattform: keine Veröffentlichung.
- Drei fehlgeschlagene Beiträge innert 7 Tagen pausieren die betroffene Plattform automatisch.
- Jede gesprochene Zahl muss in der Faktenliste stehen; Flächen brauchen zwei übereinstimmende Quellen.
- Länder in Kriegen, Territorialkonflikten oder aktuellen Katastrophen sind gesperrt. Ohne aktuelle Nachrichtenlage laufen nur länderneutrale Formate.
- Vor jedem Einplanen wird Buffer nach demselben Text und demselben Tag gefragt, damit nichts doppelt erscheint.
- KI-Kennzeichnung ist auf allen drei Plattformen gesetzt und steht im Text.

## Kosten
CHF 0. Ausgaben sind technisch nur nach einem Eintrag des Eigentümers in `state/approvals.json` möglich und bei CHF 50 gedeckelt.
Das gilt für Ausgaben durch diese Engine. Das Repository ist öffentlich, damit GitHub Actions auf Standard-Runnern gratis läuft. Die Engine pausiert
trotzdem bei 1'500 Minuten im Monat.

## Öffentliches Repository
Code, Strategie, Dashboard, Messwerte und geplante Beiträge sind für alle lesbar; erzeugte Videos sind 7 Tage als Artefakt abrufbar.
Schlüssel gehören ausschliesslich in GitHub-Secrets. Vertrauliches (Angebote, Verträge, Kontaktdaten von Partnern) gehört nicht hierher.
Ohne Lizenzdatei bleiben die Rechte am Code vorbehalten.

## Bekannte Lücken
- Follower von TikTok und Instagram liefert Buffer nicht; das Dashboard zeigt sie als nicht verfügbar.
- Kommentare werden gezählt, aber weder gelesen noch beantwortet.
- Wikimedia drosselt Cloud-Adressen zeitweise. Dann fehlt die Trend-Dynamik, der Betrieb läuft weiter.
- Media Kit ist noch nicht gebaut (sinnvoll erst mit echten Zahlen).

- Einnahmen erfasst nur, was in `state/revenue.json` eingetragen wird (`[{"amount": 100, "source": "…"}]`).
## Profiltexte
**TikTok (max. 80 Zeichen):** Maps lie. We measure. 🌍 New map every day.

**Instagram:** Maps lie. We measure. 🌍 / True sizes, world data, map quizzes / Data: open sources · Voice: AI / 📩 *[Kontaktadresse]*

**YouTube:** Your map is wrong about almost everything. Unscaled World shows countries at their true size, turns world data into
short animated stories and tests how well you know the globe. Every number comes from open data. Narration uses an AI voice.
Business: *[Kontaktadresse]*

## Quellen und Lizenzen
Natural Earth (gemeinfrei) · World Bank Open Data (CC BY 4.0) · USGS (gemeinfrei) · Kokoro-82M (Apache 2.0) · Archivo Black, Space Grotesk (OFL).
Musik und Effekte werden synthetisch erzeugt. Grenzen folgen Natural Earth; die Krim ist gemäss UN-Resolution 68/262 der Ukraine zugeordnet.
