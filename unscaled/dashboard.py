"""Static dashboard. Missing data is shown as missing, never estimated."""
from datetime import timedelta
from html import escape

from statistics import mean, median

from . import adaptive, cost, growth, publish, store
from .config import CFG, ROOT

NA = '<span class="na">nicht verfügbar</span>'
STATUS = {"scheduled": "geplant", "sending": "wird gesendet", "sent": "von der Plattform angenommen", "error": "Fehler",
          "draft": "Entwurf", "needs_approval": "wartet auf Freigabe"}


def fmt(x):
    return NA if x is None else f"{x:,.0f}".replace(",", "'")


def total(posts, metric, platform=None):
    v = [ch["metrics"][metric] for p in posts for pf, ch in p["channels"].items()
         if platform in (None, pf) and metric in (ch.get("metrics") or {})]
    return sum(v) if v else None


def table(head, rows, empty):
    if not rows:
        return f'<p class="na">{empty}</p>'
    return ("<div class=scroll><table><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table></div>")


def per_platform(posts, pf):
    """Averages from measured values only; None where the platform reports nothing."""
    ms = [ch["metrics"] for p in posts if (ch := p["channels"].get(pf)) and ch.get("metrics")]
    views = [m["views"] for m in ms if m.get("views")]
    watched = [m["avgViewPercentage"] for m in ms if "avgViewPercentage" in m]
    act = [sum(m.get(k, 0) for k in ("likes", "comments", "shares", "saves")) / m["views"] for m in ms
           if m.get("views") and "likes" in m]
    return mean(views) if views else None, median(watched) if watched else None, mean(act) if act else None


def pct(x, digits=0):
    return NA if x is None else f"{x:.{digits}f} %"


def pipeline(posts):
    ch = [c for p in posts for c in p["channels"].values()]
    return [("Erzeugt und qualitätsgeprüft (Videos)", len(posts)), ("An Buffer oder YouTube übergeben (Beiträge)", len(ch)),
            ("Davon noch eingeplant", sum(c["status"] in ("scheduled", "sending") for c in ch)),
            ("Von der Plattform angenommen", sum(c["status"] == "sent" for c in ch)),
            ("Öffentlich sichtbar bestätigt", sum(bool(c.get("public")) for c in ch))]


def numbers(n):
    if not n:
        return "–"
    out = [f"{n['days_a']} gegen {n['days_b']} Tage", f"{fmt(n['views_a'])} gegen {fmt(n['views_b'])} Views"]
    if "ratio" in n:
        out.append(f"Tageswert {n['ratio']:.2f}×, p = {n['p']:.3f}")
    if "watched_a" in n:
        out.append(f"Wiedergabe {n['watched_a']:.0f} % gegen {n['watched_b']:.0f} %")
    return ", ".join(out)


def adaptive_section(posts, status):
    ad, freq, tests = adaptive.load(), [], []
    day = store.now().strftime("%Y-%m-%d")
    for pf in publish.PLATFORMS:
        e = ad["platforms"].get(pf)
        if not e:
            continue
        phase, step = adaptive.outlook(ad, posts, pf)
        last = e["decisions"][-1] if e["decisions"] else None
        now = e["plan"].get(day, {}).get("n", e["freq"])
        freq.append([pf, f"{now} pro Tag", f"{e['freq']} pro Tag", phase, escape(step), ", ".join(e["slots"]),
                     escape(f"{last['at'][:10]}: {last['action']} – {last['reason']}") if last else "Startwert, noch keine Messdaten"])
        if t := e["test"]:
            tests.append([pf, f"{t['a']} gegen {t['b']}", f"{t['days'][0]} bis {t['days'][-1]}", "läuft", "offen"])
        tests += [[pf, escape(d["reason"]), d["at"][:10], numbers(d["numbers"]), escape(d["action"])]
                  for d in reversed(e["decisions"]) if d.get("numbers")][:4]
    perf = []
    for pf in publish.PLATFORMS:
        v, w, a = per_platform(posts, pf)
        best = max(growth.arms(posts, lambda p, _: p["format"], pf).items(), key=lambda x: x[1][1], default=None)
        gain = total(posts, "follows", pf)
        perf.append([pf, fmt(v), pct(w), pct(None if a is None else a * 100, 1), fmt(gain), escape(best[0]) if best else NA])
    q, lim = status.get("queue", {}), status.get("limits", {})
    ops = [[f"Warteschlange {pf}", f"{x['waiting']} geplant" + ("" if pf == "youtube" else f", {max(x['free'], 0)} Plätze frei")
            + (f", Plattformlimit {x['per_day']} pro Tag" if x["per_day"] else "")] for pf, x in q.items()]
    ops += [["Buffer-Abfragen übrig (30 Tage)", fmt(lim.get("30d"))]]
    return f"""<h2>Weg der Beiträge</h2>{table(['Stufe', 'Anzahl'], [[k, str(v)] for k, v in pipeline(posts)], '')}
<h2>Adaptive Veröffentlichung</h2>{table(['Plattform', 'Heute', 'Empfohlen', 'Phase', 'Nächste Anpassung', 'Zeiten (Schweiz)', 'Letzte Entscheidung'], freq, 'Startet mit dem nächsten Lauf.')}
<h2>Experimente</h2>{table(['Plattform', 'Test', 'Zeitraum', 'Ergebnis', 'Entscheidung'], tests, 'Kein aktiver Test. In der Basisphase werden nur Daten gesammelt.')}
<h2>Leistung pro Video</h2>{table(['Plattform', 'Ø Views', 'Wiedergabe (Median)', 'Engagement', 'Neue Follower', 'Bestes Format'], perf, '')}
<h2>Kapazität</h2>{table(['Grösse', 'Wert'], ops, '')}"""


def report():
    """Monthly summary of the month that just ended, written once."""
    month = (store.now().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    posts = [p for p in store.load("posts", []) if p["day"].startswith(month)]
    path = ROOT / "dashboard" / "reports" / f"{month}.md"
    if not posts or path.exists() or store.now().day < 5:  # the last posts of the month need their 72 h values
        return
    plain = lambda x: x.replace(NA, "nicht verfügbar")
    hist, led = store.load("followers", {}), cost.ledger()
    lines = [f"# Monatsbericht {month}", "", "| Plattform | Öffentlich bestätigt | Views | Ø Views | Wiedergabe | Engagement | Neue Follower | Frequenz |", "|---|---|---|---|---|---|---|---|"]
    ad = adaptive.load()["platforms"]
    for pf in publish.PLATFORMS:
        v, w, a = per_platform(posts, pf)
        n = sum(bool(p["channels"].get(pf, {}).get("public")) for p in posts)
        lines.append(plain(f"| {pf} | {n} | {fmt(total(posts, 'views', pf))} | {fmt(v)} | {pct(w)} | {pct(None if a is None else a * 100, 1)} | "
                           f"{fmt(total(posts, 'follows', pf))} | {ad.get(pf, {}).get('freq', 1)} pro Tag |"))
    days = sorted(d for d in hist if d.startswith(month))
    minutes = led["runtime_minutes"].get(month, 0)
    earned = sum(e["amount"] for e in store.load("revenue", []) if e.get("at", "").startswith(month))
    lines += ["", f"- Follower YouTube: {hist[days[0]].get('youtube', '?')} → {hist[days[-1]].get('youtube', '?')}" if days else "- Follower: nicht verfügbar",
              f"- Ausgaben bisher: CHF {cost.spent():.2f}, Einnahmen im Monat: CHF {earned:.2f}",
              f"- Rechenzeit: {minutes:.0f} Minuten, {minutes / len(posts):.1f} pro Video", "", "## Entscheidungen", ""]
    lines += [f"- {d['at'][:10]} {pf}: {d['action']} – {d['reason']}" for pf, e in ad.items() for d in e["decisions"] if d["at"].startswith(month)] or ["- keine"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n")


def owner_actions(status):
    out = []
    for pf in publish.PLATFORMS:
        if pf not in status.get("channels", {}):
            out.append(f"{pf}: " + ("Google-Zugang einrichten" if pf == "youtube" else "Konto anlegen und in Buffer verbinden") + " (docs/OPERATIONS.md)")
    for pf, c in status.get("channels", {}).items():
        if c["problem"]:
            out.append(f"{pf}: {c['problem']}")
    if status.get("paused"):
        out.append("Betrieb ist über die Variable PUBLISH_PAUSED angehalten")
    return out


def build():
    posts, status = store.load("posts", []), store.load("status", {})
    tr, led = store.load("trends", {}), cost.ledger()
    chans = [(p, pf, ch) for p in posts for pf, ch in p["channels"].items()]
    sent = [x for x in chans if x[2].get("public")]  # only what is confirmed to be publicly visible
    month = store.now().strftime("%Y-%m")
    fol = status.get("followers", {})
    known = [v for v in fol.values() if v is not None]
    tiles = [("Follower", fmt(sum(known)) + (" *" if known and len(known) < 3 else "") if known else NA),
             ("Views gesamt", fmt(total(posts, "views"))), ("Veröffentlicht", str(len(sent))),
             ("Geplant", str(sum(c["status"] == "scheduled" for *_, c in chans))),
             ("Kosten in CHF", f"{cost.spent():.2f} / {CFG['budget']['total_limit']:.0f}"),
             ("Einnahmen (erfasst)", f"CHF {sum(e['amount'] for e in store.load('revenue', [])):.2f}")]
    acts = owner_actions(status)
    pf_rows = []
    for pf in publish.PLATFORMS:
        c = status.get("channels", {}).get(pf)
        n = sum(x[1] == pf for x in sent)
        pf_rows.append([pf, "verbunden" if c and not c["problem"] else escape(c["problem"]) if c else "nicht verbunden",
                        fmt(fol.get(pf)), str(n), *[fmt(total(posts, m, pf)) for m in ("views", "likes", "comments", "shares", "follows")]])
    top = sorted((x for x in sent if (x[2].get("metrics") or {}).get("views")), key=lambda x: -x[2]["metrics"]["views"])[:10]
    link = lambda p, ch: f'<a href="{escape(ch["url"])}">{escape(p["title"])}</a>' if ch.get("url") else escape(p["title"])
    learn = [[escape(a), str(n), f"{m:+.2f}", f"±{s:.2f}"] for a, (n, m, s) in
             sorted(growth.arms(posts, lambda p, pf: f"{p['format']} / {p['hook']}").items(), key=lambda x: -x[1][1])]
    hot = sorted(tr.get("countries", {}).items(), key=lambda x: -x[1]["velocity"])[:8]
    html = f"""<!doctype html><html lang=de><meta charset=utf-8><meta name=viewport content="width=device-width">
<title>Unscaled World – Betrieb</title><style>
:root{{--bg:#f7f4ec;--card:#fff;--ink:#0e1526;--mut:#5b6680;--line:#dcd8cc;--acc:#0b7d70}}
@media(prefers-color-scheme:dark){{:root{{--bg:#0e1526;--card:#16213c;--ink:#f7f4ec;--mut:#a3b0cc;--line:#2c3d63;--acc:#19c8b4}}}}
body{{background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,sans-serif;max-width:1080px;margin:auto;padding:24px 16px}}
h1{{font-size:26px;margin:0}}h2{{font-size:17px;margin:32px 0 8px}}.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px;margin:20px 0}}
.tile{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px}}.tile b{{display:block;font-size:22px}}.tile span,.mut{{color:var(--mut);font-size:13px}}
.tile b .na{{font-size:14px;font-weight:400}}.na{{color:var(--mut)}}.scroll{{overflow-x:auto}}table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:7px 10px 7px 0;border-bottom:1px solid var(--line)}}
th{{color:var(--mut);font-weight:500;font-size:13px}}a{{color:var(--acc)}}</style>
<h1>Unscaled World</h1><div class=mut>Stand {store.iso(store.now())} · letzter Lauf: {escape(status.get('last_run', 'noch keiner'))} · {escape(status.get('result', '–'))}</div>
<div class=tiles>{''.join(f'<div class=tile><span>{k}</span><b>{v}</b></div>' for k, v in tiles)}</div>
<h2>Erforderliche Eigentümeraktionen</h2>{'<ul>' + ''.join(f'<li>{escape(a)}</li>' for a in acts) + '</ul>' if acts else '<p>Keine.</p>'}
<h2>Plattformen</h2>{table(['Plattform', 'Verbindung', 'Follower', 'Öffentlich', 'Views', 'Likes', 'Kommentare', 'Geteilt', 'Neue Follower durch Beiträge'], pf_rows, '')}
{adaptive_section(posts, status)}
<h2>Erfolgreichste Beiträge</h2>{table(['Beitrag', 'Plattform', 'Views'], [[link(p, c), pf, fmt(c['metrics']['views'])] for p, pf, c in top], 'Noch keine Messwerte.')}
<h2>Geplant und zuletzt verarbeitet</h2>{table(['Beitrag', 'Plattform', 'Termin (UTC)', 'Status'], [[link(p, c), pf, c['due'][:16].replace('T', ' '), escape(STATUS.get(c['status'], c['status']) + (': ' + c['error'] if c.get('error') else ''))] for p, pf, c in reversed(chans[-24:])], 'Noch nichts geplant.')}
<h2>Was funktioniert (standardisierte Wirkung, Werte nach 72 h, ab 8 Messungen pro Plattform)</h2>{table(['Format / Einstieg', 'Messungen', 'Mittel', 'Unsicherheit'], learn, 'Noch keine Messwerte.')}
<h2>Trends</h2>{table(['Land', 'Dynamik', 'Status'], [[escape(growth_name(c)), f"{t['velocity']:.2f}×", 'gesperrt (sensibel)' if t['veto'] else 'frei'] for c, t in hot], 'Noch keine Trenddaten.')}
<h2>Betrieb</h2>{table(['Grösse', 'Wert'], [['Rechenzeit GitHub Actions (Monat)', f"{led['runtime_minutes'].get(month, 0)} von max. {CFG['budget']['max_ci_minutes_month']} min"], ['Rechenzeit pro Video', f"{sum(led['runtime_minutes'].values()) / len(posts):.1f} min" if posts else NA], ['Kosten pro Video', f"CHF {cost.spent() / len(posts):.2f}" if posts else NA], ['Freigegebene Plattformen', escape(', '.join(CFG['publishing']['live']) or 'keine')], ['Fehler im letzten Lauf', escape('; '.join(status.get('errors', [])) or 'keine')]], '')}
<p class=mut>* Follower nur für Plattformen mit verfügbarer Schnittstelle. Fehlende Werte werden nicht geschätzt.</p></html>"""
    (ROOT / "dashboard").mkdir(exist_ok=True)
    (ROOT / "dashboard" / "index.html").write_text(html)


def growth_name(c):
    from .formats import name
    return name(c)
