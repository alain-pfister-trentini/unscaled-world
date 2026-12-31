"""Static dashboard. Missing data is shown as missing, never estimated."""
from html import escape

from . import cost, growth, publish, store
from .config import CFG, ROOT

NA = '<span class="na">nicht verfügbar</span>'
STATUS = {"scheduled": "geplant", "sending": "wird gesendet", "sent": "veröffentlicht", "error": "Fehler",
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


def owner_actions(status):
    out = []
    if not status.get("connected"):
        out.append("Konten anlegen und mit Buffer verbinden, BUFFER_API_KEY hinterlegen (docs/OPERATIONS.md)")
    for pf in publish.PLATFORMS:
        if status.get("connected") and pf not in status.get("channels", {}):
            out.append(f"{pf}: Kanal in Buffer verbinden")
    for pf, c in status.get("channels", {}).items():
        if c["problem"]:
            out.append(f"{pf}: {c['problem']}")
    if not status.get("publishing_enabled"):
        out.append("Repository-Variable PUBLISH_ENABLED auf true setzen")
    return out


def build():
    posts, status = store.load("posts", []), store.load("status", {})
    tr, led = store.load("trends", {}), cost.ledger()
    chans = [(p, pf, ch) for p in posts for pf, ch in p["channels"].items()]
    sent = [x for x in chans if x[2]["status"] == "sent"]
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
<h2>Plattformen</h2>{table(['Plattform', 'Verbindung', 'Follower', 'Beiträge', 'Views', 'Likes', 'Kommentare', 'Geteilt', 'Neue Follower durch Beiträge'], pf_rows, '')}
<h2>Erfolgreichste Beiträge</h2>{table(['Beitrag', 'Plattform', 'Views'], [[link(p, c), pf, fmt(c['metrics']['views'])] for p, pf, c in top], 'Noch keine Messwerte.')}
<h2>Geplant und zuletzt verarbeitet</h2>{table(['Beitrag', 'Plattform', 'Termin (UTC)', 'Status'], [[link(p, c), pf, c['due'][:16].replace('T', ' '), escape(STATUS.get(c['status'], c['status']) + (': ' + c['error'] if c.get('error') else ''))] for p, pf, c in reversed(chans[-24:])], 'Noch nichts geplant.')}
<h2>Was funktioniert (standardisierte Wirkung, erst ab 48 h Alter)</h2>{table(['Format / Einstieg', 'Messungen', 'Mittel', 'Unsicherheit'], learn, 'Noch keine Messwerte.')}
<h2>Trends</h2>{table(['Land', 'Dynamik', 'Status'], [[escape(growth_name(c)), f"{t['velocity']:.2f}×", 'gesperrt (sensibel)' if t['veto'] else 'frei'] for c, t in hot], 'Noch keine Trenddaten.')}
<h2>Betrieb</h2>{table(['Grösse', 'Wert'], [['Rechenzeit GitHub Actions (Monat)', f"{led['runtime_minutes'].get(month, 0)} von max. {CFG['budget']['max_ci_minutes_month']} min"], ['Veröffentlichung aktiviert', 'ja' if status.get('publishing_enabled') else 'nein'], ['Fehler im letzten Lauf', escape('; '.join(status.get('errors', [])) or 'keine')]], '')}
<p class=mut>* Follower nur für Plattformen mit verfügbarer Schnittstelle. Fehlende Werte werden nicht geschätzt.</p></html>"""
    (ROOT / "dashboard").mkdir(exist_ok=True)
    (ROOT / "dashboard" / "index.html").write_text(html)


def growth_name(c):
    from .formats import name
    return name(c)
