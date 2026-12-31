# Betrieb

## Einmalige Inbetriebnahme
**Eigentümer.** Proton, Instagram und YouTube untersagen automatisierte Registrierung bzw. automatisierten Zugriff in ihren Bedingungen.
Google und Buffer verlangen wahre Angaben zur Person. Ein Google-Konto genügt als Anmeldung für alles Weitere:
1. [Google-Konto](https://accounts.google.com/signup) für die Marke anlegen, damit [YouTube-Kanal](https://www.youtube.com/create_channel)
   `Unscaled World` / `@unscaledworld` erstellen. Texte unten, Bilder in `brand/`.
2. [Buffer](https://login.buffer.com/signup) mit „Continue with Google“ öffnen (Gratistarif, keine Zahlungsdaten) und YouTube verbinden.
3. [API-Schlüssel](https://publish.buffer.com/settings/api) mit Rechten für Konto (lesen), Posts (lesen/schreiben), Assets (lesen/schreiben),
   Insights (lesen) erstellen und als [Secret](https://github.com/alain-pfister-trentini/unscaled-world/settings/secrets/actions/new) `BUFFER_API_KEY` speichern
   (nie in Chat oder Dateien).
4. Später: TikTok (ebenfalls „Continue with Google“) und Instagram (professionelles Konto) anlegen und in Buffer verbinden.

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
- Wikimedia drosselt Cloud-Adressen zeitweise. Dann zählt die Beliebtheit aus bis zu 90 Tage alten Messungen, ersatzweise die Einwohnerzahl als grobe Näherung. Nur die Trend-Dynamik fehlt.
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
