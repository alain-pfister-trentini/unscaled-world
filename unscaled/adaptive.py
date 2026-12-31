"""Adaptive publishing: how many videos per day, and at what time, separately for every platform.
Rules: start with one video a day; change one thing at a time; compare alternating days of the same weeks; act only on
measured results. Missing data can keep or lower the frequency, never raise it. Runs inside the daily job."""
import math
from datetime import date, timedelta

import numpy as np

from . import cost, store
from .config import CFG

cfg = lambda: CFG["adaptive"]
today = lambda: store.now().date()
plus = lambda day, n: (date.fromisoformat(day) + timedelta(days=n)).isoformat()


def load():
    return store.load("adaptive", {"platforms": {}})


def entry(ad, pf):
    return ad["platforms"].setdefault(pf, {
        "freq": 1, "slots": list(CFG["publishing"]["slots"][pf]), "test": None, "plan": {}, "decisions": [],
        "next": "freq", "verify": False, "slot_i": 1})


# --- measurements
def snap(ch, hours="72"):
    """Values at a comparable age. None if the platform has not reported any."""
    return (ch.get("snaps") or {}).get(hours)


def channel_posts(posts, pf):
    return [(p, p["channels"][pf]) for p in posts if pf in p["channels"]]


def age_days(posts, pf):
    """Days since the first post that is confirmed to be public, counted from 1. 0 = none yet."""
    first = min((ch["due"][:10] for _, ch in channel_posts(posts, pf) if ch.get("public")), default=None)
    return (today() - date.fromisoformat(first)).days + 1 if first else 0


def measured(posts, pf):
    return [(p, ch) for p, ch in channel_posts(posts, pf) if (snap(ch) or {}).get("views") is not None]


def recent_errors(posts, pf):
    since = plus(today().isoformat(), -7)
    return sum(p["day"] > since and (pf in p.get("tried", []) and pf not in p["channels"]
               or p["channels"].get(pf, {}).get("status") == "error") for p in posts)


def retention_drop(posts, pf):
    """Share of the video watched: the newest 10 posts against the 10 to 30 before. None = not enough data."""
    v = [m["avgViewPercentage"] for _, ch in sorted(channel_posts(posts, pf), key=lambda x: x[1]["due"])
         if "avgViewPercentage" in (m := ch.get("metrics") or {})]
    return 1 - np.median(v[-10:]) / np.median(v[-40:-10]) if len(v) >= 20 else None


# --- evaluation
def p_value(a, b, n=5000):
    """One-sided permutation test: how often would shuffled days show an advantage of b this large?"""
    x, k = np.array(a + b, float), len(a)
    seen, rng, hits = x[k:].mean() - x[:k].mean(), np.random.default_rng(1), 0
    for _ in range(n):
        y = rng.permutation(x)
        hits += y[k:].mean() - y[:k].mean() >= seen - 1e-12
    return (hits + 1) / (n + 1)


def arms(e, posts, pf):
    """Per arm the daily totals of views and follows, and the retention of each video. Incomplete days are left out."""
    t, out = e["test"], {a: {"views": [], "follows": [], "watched": [], "posts": 0} for a in "AB"}
    for day in t["days"]:
        plan = e["plan"].get(day)
        todays = [ch for p, ch in channel_posts(posts, pf) if p["day"] == day and not p.get("trend")]
        if not plan or plan.get("arm") not in out or len(todays) != plan["n"] or any(c["status"] != "sent" for c in todays):
            continue
        o, snaps = out[plan["arm"]], [snap(c) or {} for c in todays]
        views = [s.get("views") for s in snaps]
        # an unreported view count is a zero for the arm that has to prove itself, and excludes the day for the other one
        if all(v is None for v in views) or None in views and (plan["arm"] == "A" or t["kind"] == "slot"):
            continue
        o["views"].append(sum(v or 0 for v in views))
        o["posts"] += len(todays)
        fol = [(c.get("metrics") or {}).get("follows") for c in todays]
        if None not in fol:
            o["follows"].append(sum(fol))
        o["watched"] += [m["avgViewPercentage"] for c in todays if "avgViewPercentage" in (m := c.get("metrics") or {})]
    return out


def verdict(a, b, kind):
    """('gain' | 'none' | 'quality' | 'insufficient', numbers). b is the arm that has to prove itself."""
    c = cfg()
    s = {"days_a": len(a["views"]), "days_b": len(b["views"]), "views_a": sum(a["views"]), "views_b": sum(b["views"])}
    if min(s["days_a"], s["days_b"]) < c["min_days_per_arm"] or min(s["views_a"], s["views_b"]) < c["min_views_per_arm"]:
        return "insufficient", s
    logs = lambda v: [math.log1p(x) for x in v]
    s["ratio"] = round(float(math.exp(np.mean(logs(b["views"])) - np.mean(logs(a["views"])))), 2)
    s["total_ratio"] = round(float(np.mean(b["views"]) / np.mean(a["views"])), 2)
    s["p"] = round(max(p_value(logs(a["views"]), logs(b["views"])), p_value(a["views"], b["views"])), 4)
    known = all(len(x["watched"]) * 2 >= x["posts"] for x in (a, b))
    if known:
        s["watched_a"], s["watched_b"] = (round(float(np.median(x["watched"])), 1) for x in (a, b))
    fol = len(a["follows"]) >= c["min_days_per_arm"] and len(b["follows"]) >= c["min_days_per_arm"]
    fa, fb = (np.mean(x["follows"]) if fol else None for x in (a, b))
    if fol:
        s["follows_a"], s["follows_b"] = round(float(fa), 2), round(float(fb), 2)
    if known and s["watched_b"] < c["min_retention_ratio"] * s["watched_a"]:
        return "quality", s
    if kind == "freq" and not known:
        return "insufficient", s
    enough = fol and sum(a["follows"]) + sum(b["follows"]) >= c["min_follows"]
    if enough and fb < .8 * fa:  # more views but fewer new followers is not a success
        return "none", s
    # typical day and sum must both rise: two videos even out bad days without necessarily bringing more people
    reach = min(s["ratio"], s["total_ratio"]) >= c["min_gain"] and s["p"] <= c["max_p"]
    growth = enough and fb >= c["min_gain"] * fa and p_value(a["follows"], b["follows"]) <= c["max_p"] and s["ratio"] >= .9
    return ("gain" if reach or growth else "none"), s


# --- decisions
def note(e, pf, action, reason, **numbers):
    e["decisions"] = (e["decisions"] + [{"at": store.iso(store.now()), "action": action, "reason": reason,
                                         "freq": e["freq"], **({"numbers": numbers} if numbers else {})}])[-40:]
    store.log("adaptive", platform=pf, action=action, freq=e["freq"], reason=reason)


def lower(e, pf, to, reason):
    """Stop any test and publish less. Days that are already filled stay as they are."""
    if to >= e["freq"] and not (e["test"] and e["test"]["kind"] == "freq"):
        return
    e["freq"], e["test"] = min(to, e["freq"]), None
    for day, plan in e["plan"].items():
        if day >= today().isoformat():
            plan.update(n=min(plan["n"], e["freq"]), arm=None)
    note(e, pf, "reduziert", reason)


def first_open_day(e):
    day = today().isoformat()
    while day in e["plan"]:
        day = plus(day, 1)
    return day


def start_test(e, pf, posts):
    c, days = cfg(), age_days(posts, pf)
    if days <= c["baseline_days"] or len(measured(posts, pf)) < c["min_measured"]:
        return
    kind, cap = e["next"], c["max_per_day"] if days > 14 else min(2, c["max_per_day"])
    t = {"kind": kind, "round": 1}
    if kind == "freq" and e["freq"] > 1 and (e["verify"] or e["freq"] >= cap):
        t.update(a=e["freq"] - 1, b=e["freq"])  # does the present frequency still earn its last video?
    elif kind == "freq" and e["freq"] < cap:
        t.update(a=e["freq"], b=e["freq"] + 1)
    else:
        others = e["slots"][e["freq"]:]  # only times that are free at the present frequency
        if not others:
            e["next"] = "freq"
            return
        t.update(kind="slot", a=e["slots"][0], b=others[e["slot_i"] % len(others)])
    begin = first_open_day(e)
    t["days"] = [plus(begin, i) for i in range(c["test_days"])]
    e["test"] = t
    what = f"{t['a']} gegen {t['b']} " + ("Videos pro Tag" if t["kind"] == "freq" else "Uhr als Hauptzeit")
    note(e, pf, "Test gestartet", f"{what}, {t['days'][0]} bis {t['days'][-1]}, tageweise abwechselnd")


def finish_test(e, pf, posts):
    c, t = cfg(), e["test"]
    if today() <= date.fromisoformat(t["days"][-1]) + timedelta(days=c["settle_days"]):
        return
    a = arms(e, posts, pf)
    result, s = verdict(a["A"], a["B"], t["kind"])
    if result == "insufficient" and t["round"] < c["max_rounds"]:
        begin = first_open_day(e)
        t["round"] += 1
        t["days"] += [plus(begin, i) for i in range(c["test_days"])]
        return note(e, pf, "Test verlängert", "zu wenige verwertbare Messwerte", **s)
    e["test"] = None
    if t["kind"] == "slot":
        e["next"], e["slot_i"] = "freq", e["slot_i"] + 1
        if result == "gain":
            i = e["slots"].index(t["b"])
            e["slots"][0], e["slots"][i] = e["slots"][i], e["slots"][0]
            return note(e, pf, "Uhrzeit geändert", f"{t['b']} Uhr schlägt {t['a']} Uhr", **s)
        return note(e, pf, "beibehalten", f"kein belegter Vorteil von {t['b']} Uhr", **s)
    e["next"] = "slot"
    if t["b"] > e["freq"]:  # tested an additional video
        e["verify"] = result != "gain" and e["freq"] > 1
        if result == "gain":
            e["freq"] = t["b"]
            return note(e, pf, "erhöht", "zusätzliches Video bringt messbar mehr bei stabiler Bindung", **s)
        why = {"insufficient": "zu wenige Messwerte", "quality": "Zuschauerbindung sinkt", "none": "kein belegter Vorteil"}[result]
        return note(e, pf, "beibehalten", f"{t['b']} Videos pro Tag: {why}", **s)
    e["verify"] = False
    if result == "quality" or result == "none" and s["ratio"] < c["keep_gain"]:
        e["freq"] = t["a"]
        return note(e, pf, "reduziert", "das letzte Video pro Tag bringt keinen messbaren Nutzen", **s)
    note(e, pf, "beibehalten", "Nutzen bestätigt" if result == "gain" else "Ergebnis uneindeutig", **s)


def decide(ad, posts, channels):
    """One decision round. channels = {platform: problem text or ''}."""
    c = cfg()
    for pf, trouble in channels.items():
        e = entry(ad, pf)
        keep = plus(today().isoformat(), -90)
        e["plan"] = {d: p for d, p in e["plan"].items() if d >= keep}
        drop = retention_drop(posts, pf)
        if e["freq"] > c["max_per_day"]:
            lower(e, pf, c["max_per_day"], "Obergrenze in config.toml gesenkt")
        elif trouble:
            lower(e, pf, 1, f"Plattform meldet: {trouble}")
        elif (n := recent_errors(posts, pf)) >= c["max_errors"]:
            lower(e, pf, 1, f"{n} Veröffentlichungsfehler in 7 Tagen")
        elif saving():
            lower(e, pf, 1, "Rechenzeit des Monats wird knapp")
        elif drop is not None and drop > c["max_retention_drop"] and e["freq"] > 1 and not any(
                d["action"] == "reduziert" and d["at"][:10] > plus(today().isoformat(), -14) for d in e["decisions"]):  # one step, then watch
            lower(e, pf, e["freq"] - 1, f"Zuschauerbindung um {drop:.0%} gesunken")
        elif e["test"]:
            finish_test(e, pf, posts)
        else:
            start_test(e, pf, posts)


def saving():
    return cost.runtime_share() >= cfg()["saving_at"]


def plan(ad, pf, day):
    """What this platform gets on this day. Fixed once asked for, so later decisions never rewrite a day."""
    e = entry(ad, pf)
    if day not in e["plan"]:
        t, p = e["test"], {"n": e["freq"], "arm": None, "slots": list(e["slots"])}
        if t and day in t["days"]:
            i = t["days"].index(day)
            # 14 days, alternating: every weekday occurs once in each arm
            p["arm"] = "AB"[i % 2]
            if t["kind"] == "freq":
                p["n"] = t["a"] if p["arm"] == "A" else t["b"]
            elif p["arm"] == "B":
                j = p["slots"].index(t["b"])
                p["slots"][0], p["slots"][j] = p["slots"][j], p["slots"][0]
        e["plan"][day] = p
    return e["plan"][day]


def trend_topic(ad, posts, tr, ready):
    """(country, platforms) for one extra video on a strong, harmless trend. Never during a test, at most weekly."""
    from . import trends
    c, day = cfg(), today().isoformat()
    if saving() or any(p.get("trend") and p["day"] > plus(day, -c["trend_every_days"]) for p in posts):
        return None
    pfs = []
    for pf in ready:
        e = entry(ad, pf)
        busy = e["test"] and any(d in e["test"]["days"] for d in (day, plus(day, 1)))
        if not busy and age_days(posts, pf) > c["baseline_days"] and not recent_errors(posts, pf):
            pfs.append(pf)
    hot = [(x["velocity"], k) for k, x in tr["countries"].items() if x["velocity"] >= c["trend_velocity"]
           and x["popularity"] >= .4 and x.get("in_news") and trends.allowed(k, tr)]
    return (max(hot)[1], pfs) if hot and pfs else None


def outlook(ad, posts, pf):
    """Phase and next step in words, for the dashboard."""
    e, c, days = entry(ad, pf), cfg(), age_days(posts, pf)
    if not days:
        return "Start", "wartet auf den ersten bestätigten öffentlichen Beitrag"
    phase = "1 Basis" if days <= 7 else "2 Test" if days <= 14 else "3 Ausbau" if days <= 21 else "4 dynamisch"
    if e["test"]:
        return phase, f"Entscheid ab {plus(e['test']['days'][-1], c['settle_days'] + 1)}"
    n = len(measured(posts, pf))
    if days <= c["baseline_days"] or n < c["min_measured"]:
        return phase, f"erster Test ab Tag {c['baseline_days'] + 1} und {c['min_measured']} Messungen (heute Tag {days}, {n} Messungen)"
    return phase, "nächster Test startet beim nächsten Lauf"
