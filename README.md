# Unscaled World

Autonomer Betrieb einer Kurzvideo-Marke über Karten und Weltdaten: *Maps lie. We measure.*

- Strategie, Nischen- und Plattformvergleich: [docs/STRATEGY.md](docs/STRATEGY.md)
- Inbetriebnahme, Betrieb, Notstopp: [docs/OPERATIONS.md](docs/OPERATIONS.md)
- Aktueller Stand: `dashboard/index.html` (wird bei jedem Lauf neu erzeugt)

```
pip install -r requirements.txt            # dazu ffmpeg, libegl1, libgl1
python -m unscaled preview true_size       # ein Video lokal erzeugen, ohne Konto
python -m unscaled run                     # Betriebslauf; ohne Freischaltung passiert nichts
python -m unscaled dry-run                 # kompletter Tageslauf gegen einen simulierten Buffer
python -m unscaled check                   # echter Integrationstest, nichts wird öffentlich
python -m pytest -q
```

| Modul | Aufgabe |
|---|---|
| `trends.py` | Interesse je Land messen, Länder in Krisen sperren |
| `ideas.py` | Ideen bewerten, Wiederholungen vermeiden |
| `formats.py` | sechs Serien als erzählte, animierte Geschichten |
| `render.py`, `audio.py` | Bild (Skia), Stimme (Kokoro, lokal), synthetische Musik |
| `quality.py` | Fakten-, Rechte- und Technikprüfung, Plattformvarianten |
| `publish.py` | Buffer-API für TikTok, Instagram, YouTube; Duplikatschutz |
| `growth.py` | Thompson-Sampling über Format, Einstieg, Sendezeit |
| `cost.py` | Budget- und Rechenzeitgrenze, sperrt im Zweifel |
| `dashboard.py` | Übersicht ohne geschätzte Werte |
