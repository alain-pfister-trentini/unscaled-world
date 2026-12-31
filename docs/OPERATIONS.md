# Betrieb

## Einmalige Inbetriebnahme (Eigentümer, ca. 30–45 Minuten)
1. Eine eigene E-Mail-Adresse für die Marke verwenden, die auch als Kooperationskontakt dient.
2. Konten `unscaledworld` auf **TikTok**, **Instagram** (als professionelles Konto) und **YouTube** anlegen. Texte und Bilder: unten und in `brand/`.
3. Gratiskonto bei [Buffer](https://buffer.com) **nur für diese Marke** anlegen und die drei Kanäle verbinden. Kein Abo, keine Zahlungsdaten.
4. In Buffer unter Settings → API einen Schlüssel erstellen, mit Rechten für Konto lesen, Posts lesen/schreiben, Assets lesen/schreiben und Insights lesen.
5. In GitHub unter Settings → Secrets and variables → Actions:
   - Secret `BUFFER_API_KEY` = der Schlüssel (nie in Chat oder Dateien)
   - Variable `PUBLISH_ENABLED` = `true`
   - optional Secret `YOUTUBE_API_KEY` (kostenlos) für die YouTube-Abonnentenzahl
6. Workflow „Operate“ einmal von Hand starten. Danach läuft er täglich.

**Mit Schritt 5 gehen Videos ohne weitere Einzelfreigabe öffentlich.**

## Was täglich passiert (06:23 UTC)
Messwerte holen → Trends und Krisenlage prüfen → fehlende Tage (heute bis übermorgen) füllen → Video erzeugen → Qualitäts-Gate →
in Buffer einplanen → Zustand und Dashboard ins Repo schreiben. Fällt ein Lauf aus, sind die nächsten zwei Tage bereits eingeplant.

## Notstopp
- Neue Beiträge: `PUBLISH_ENABLED` auf `false` setzen oder löschen.
- Bereits geplante Beiträge: in Buffer löschen oder die Warteschlange pausieren. Der Schalter in GitHub hält sie **nicht** auf.

## Schutzmechanismen
- Kein Schlüssel oder keine Freischaltung: keine Veröffentlichung.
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
- Der Themenvorrat reicht für 60 Tage ohne Wiederholung (simuliert). Nach etwa drei Wochen bestehen neue Videos aber überwiegend aus
  Grössenvergleichen und Quiz. Bis dahin braucht es ein bis zwei neue Serien.

## Profiltexte
**TikTok (max. 80 Zeichen):** Maps lie. We measure. 🌍 New map every day.

**Instagram:** Maps lie. We measure. 🌍 / True sizes, world data, map quizzes / Data: open sources · Voice: AI / 📩 *[Kontaktadresse]*

**YouTube:** Your map is wrong about almost everything. Unscaled World shows countries at their true size, turns world data into
short animated stories and tests how well you know the globe. Every number comes from open data. Narration uses an AI voice.
Business: *[Kontaktadresse]*

## Quellen und Lizenzen
Natural Earth (gemeinfrei) · World Bank Open Data (CC BY 4.0) · USGS (gemeinfrei) · Kokoro-82M (Apache 2.0) · Archivo Black, Space Grotesk (OFL).
Musik und Effekte werden synthetisch erzeugt. Grenzen folgen Natural Earth; die Krim ist gemäss UN-Resolution 68/262 der Ukraine zugeordnet.
