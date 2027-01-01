# Betrieb

## Einmalige Inbetriebnahme
**Eigentümer.** Proton, Instagram und YouTube untersagen automatisierte Registrierung bzw. automatisierten Zugriff in ihren Bedingungen.
Google und Buffer verlangen wahre Angaben zur Person. Ein Google-Konto genügt als Anmeldung für alles Weitere:
1. [Google-Konto](https://accounts.google.com/signup) für die Marke anlegen, damit [YouTube-Kanal](https://www.youtube.com/create_channel)
   `Unscaled World` / `@unscaledworld` erstellen. Texte unten, Bilder in `brand/`.
2. YouTube-Zugang (Buffer Free erlaubt keine automatischen YouTube-Beiträge, darum direkt über Google; kostenlos, ohne Zahlungsdaten).
   Alles mit dem Google-Konto der Marke:
   1. [Projekt anlegen und Schnittstellen aktivieren](https://console.cloud.google.com/flows/enableapi?apiid=youtube.googleapis.com,youtubeanalytics.googleapis.com).
   2. [Zustimmungsbildschirm](https://console.cloud.google.com/auth/overview/create): App-Name `Unscaled World`, Zielgruppe **Extern**.
      Danach unter [Zielgruppe](https://console.cloud.google.com/auth/audience) **App veröffentlichen**, sonst läuft der Zugang nach 7 Tagen ab.
   3. [Client erstellen](https://console.cloud.google.com/auth/clients/create): Typ **Webanwendung**,
      Weiterleitungs-URI `https://developers.google.com/oauthplayground`. Client-ID und Clientschlüssel kopieren.
   4. [OAuth Playground](https://developers.google.com/oauthplayground/#step1&scopes=https%3A%2F%2Fwww.googleapis.com%2Fauth%2Fyoutube.upload%20https%3A%2F%2Fwww.googleapis.com%2Fauth%2Fyoutube.readonly%20https%3A%2F%2Fwww.googleapis.com%2Fauth%2Fyt-analytics.readonly&useDefaultOauthCred=unchecked&oauthEndpointSelect=Google&accessType=offline&prompt=consent&response_type=code)
      (Rechte sind vorausgefüllt): Zahnrad → „Use your own OAuth credentials“ → ID und Schlüssel eintragen → „Authorize APIs“ →
      Kanal wählen → Warnung „nicht überprüft“ bestätigen (es ist die eigene App) → „Exchange authorization code for tokens“ → Refresh Token kopieren.
   5. Drei [Secrets](https://github.com/alain-pfister-trentini/unscaled-world/settings/secrets/actions/new) speichern, nie in Chat oder Dateien:
      `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, `YOUTUBE_REFRESH_TOKEN`.
3. TikTok und Instagram: Konten anlegen, in [Buffer](https://login.buffer.com/signup) (Gratistarif) verbinden,
   [API-Schlüssel](https://publish.buffer.com/settings/api) mit Rechten für Konto, Posts, Assets und Insights als Secret `BUFFER_API_KEY` speichern.

**Danach ohne Eigentümer:**
5. Workflow „Rehearsal“ mit `check`: lädt ein Testvideo hoch, legt auf TikTok und Instagram einen Entwurf an und löscht ihn wieder,
   und lädt auf YouTube ein **privates** Testvideo hoch, das privat bleibt.
6. Bestandene Plattformen in `config.toml` unter `live` eintragen. Ab dann gehen Videos ohne Einzelfreigabe öffentlich.
7. Workflow „Operate“ einmal starten und die ersten echten Beiträge auf der Plattform kontrollieren.

TikTok und Instagram haben über Buffer keinen privaten Modus. Dort ist erst der erste öffentliche Beitrag der Zustellnachweis.

## Was täglich passiert (06:23 UTC, Sicherheitslauf 18:41 UTC)
GitHub startet geplante Läufe teils Stunden später (am 1.1.2027 fast 9 Stunden). Der zweite Lauf füllt nur, was noch fehlt.

Messwerte holen → Frequenz und Zeiten entscheiden ([ADAPTIVE.md](ADAPTIVE.md)) → Trends und Krisenlage prüfen → fehlende Tage (heute bis übermorgen) füllen → Video erzeugen → Qualitäts-Gate →
in Buffer einplanen → Zustand und Dashboard ins Repo schreiben. Fällt ein Lauf aus, sind die nächsten zwei Tage bereits eingeplant.

## Notstopp
- Neue Beiträge: Repository-Variable `PUBLISH_PAUSED` auf `true` setzen (oder `live = []`).
- Bereits geplante Beiträge: in Buffer bzw. YouTube Studio löschen. Der Schalter in GitHub hält sie **nicht** auf.

## Schutzmechanismen
- Kein Schlüssel oder keine freigegebene Plattform: keine Veröffentlichung.
- Drei fehlgeschlagene Beiträge innert 7 Tagen pausieren die betroffene Plattform automatisch.
- Jede gesprochene Zahl muss in der Faktenliste stehen; Flächen brauchen zwei übereinstimmende Quellen.
- Länder in Kriegen, Territorialkonflikten oder aktuellen Katastrophen sind gesperrt. Ohne aktuelle Nachrichtenlage laufen nur länderneutrale Formate.
- Vor jedem Einplanen werden Buffer und YouTube nach demselben Text und demselben Tag gefragt, damit nichts doppelt erscheint.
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
