"""Turns datasets and trends into ranked, non-repeating content ideas."""
import math
from functools import lru_cache

from . import formats as F
from . import geo, growth, store
from .net import fetch_json

USGS = "https://earthquake.usgs.gov/earthquakes/feed/v1.0/summary/4.5_week.geojson"
# Countries most viewers can place on a map; pairs and quizzes draw from these.
KNOWN = ("USA CAN MEX BRA ARG CHL PER COL BOL ECU PRY URY CUB GRL ISL GBR IRL FRA ESP PRT DEU ITA CHE AUT BEL NLD DNK "
         "NOR SWE FIN POL CZE HUN ROU GRC TUR EGY DZA TUN NGA ETH KEN TZA ZAF MDG COD AGO NAM MOZ GHA CMR TCD NER MLI "
         "SAU OMN IND PAK NPL LKA BGD CHN MNG JPN KOR THA VNM LAO KHM MYS IDN PHL PNG AUS NZL KAZ UZB BWA ZMB ZWE "
         "CRI PAN GTM NIC HND EST LVA LTU BLR BGR HRV").split()
# score weights and per-format editorial estimates (assumptions, not measurements): competition, relevance, effort, money
WEIGHTS = {"popularity": .20, "velocity": .15, "competition": .10, "relevance": .15, "virality": .25, "effort": .05,
           "monetisation": .10}
EST = {"true_size": (.5, .95, .8, .7), "shape_quiz": (.4, .85, .9, .6), "half_world": (.7, .9, .8, .8),
       "race": (.5, .7, .8, .7), "quake_week": (.7, .7, .8, .5), "further_north": (.6, .9, .9, .7)}


# Western European cities look further south than North American ones because their winters are mild.
EUROPE = ("Rome/ITA Milan/ITA Naples/ITA Paris/FRA Marseille/FRA Lyon/FRA London/GBR Edinburgh/GBR Dublin/IRL Madrid/ESP "
          "Barcelona/ESP Berlin/DEU Munich/DEU Hamburg/DEU Amsterdam/NLD Brussels/BEL Vienna/AUT Zurich/CHE Geneva/CHE "
          "Oslo/NOR Stockholm/SWE").split()
AMERICA = ("New York/USA|Chicago/USA|Boston/USA|Washington, D.C./USA|Los Angeles/USA|Denver/USA|Seattle/USA|Detroit/USA|"
           "Philadelphia/USA|Minneapolis/USA|San Francisco/USA|Toronto/CAN|Montreal/CAN|Ottawa/CAN|Vancouver/CAN|Calgary/CAN|"
           "Winnipeg/CAN|Edmonton/CAN|Halifax/CAN").split("|")


@lru_cache(1)
def city_pairs():
    from .data import cities
    C = cities()
    return [(a, b) for a in EUROPE for b in AMERICA if a in C and b in C and 1 <= C[a]["lat"] - C[b]["lat"] <= 12]


@lru_cache(1)
def size_pairs():
    ok = []
    for c in KNOWN:
        try:
            F.checked_area(c)
            ok.append(c)
        except F.Unsuitable:
            pass
    out = []
    for a in ok:
        for b in ok:
            lie = geo.mercator_area(a) / geo.mercator_area(b)
            n = geo.area(b) / geo.area(a)
            if a != b and .85 <= lie < 6 and 1.5 <= n < 12:
                out.append((a, b, min(math.log(lie * n) / math.log(8), 1)))
    return out


def score(fmt, countries, virality, trends):
    t = [trends["countries"].get(c, {}) for c in countries]
    comp, rel, eff, mon = EST[fmt]
    f = {"popularity": sum(x.get("popularity", .3) for x in t) / len(t) if t else .5,
         "velocity": min(max(x.get("velocity", 1) - .8 for x in t), 1) if t else .2,
         "competition": comp, "relevance": rel, "virality": virality, "effort": eff, "monetisation": mon}
    return round(sum(WEIGHTS[k] * v for k, v in f.items()), 4), {k: round(v, 3) for k, v in f.items()}


def candidates(fmt, trends, rng):
    """[(args, countries, virality)]"""
    from . import trends as T
    ok = lambda cs: all(T.allowed(c, trends) for c in cs)
    if fmt == "true_size":
        return [((a, b), [a, b], v) for a, b, v in size_pairs() if ok([a, b])]
    if fmt == "shape_quiz":
        pop = lambda c: trends["countries"].get(c, {}).get("popularity", .3)
        pool = sorted((c for c in {x for p in size_pairs() for x in p[:2]} if ok([c])), key=pop, reverse=True)
        q = len(pool) // 4
        if q < 3:
            return []
        out = []
        for _ in range(12):  # one country per difficulty tier, easy to hard
            cs = [pool[i * q + int(rng.integers(q))] for i in range(4)]
            out.append(((tuple(cs),), cs, .7))
        return out
    if fmt == "further_north":
        pool = [p for p in city_pairs() if ok([k.split("/")[1] for k in p])]
        out = []
        for _ in range(12):
            pick, seen = [], set()
            for j in rng.permutation(len(pool)):
                if not seen & set(pool[j]) and len(pick) < 3:
                    pick.append(pool[j])
                    seen |= set(pool[j])
            if len(pick) == 3:
                out.append(((tuple(pick),), sorted({k.split("/")[1] for p in pick for k in p}), .75))
        return out
    if fmt == "half_world":
        return [((i,), [], .75) for i in F.HALVES]
    if fmt == "race":
        return [((i,), [], .6) for i in F.RACES]
    if fmt == "quake_week":
        return [((fetch_json(USGS),), [], .65)]
    raise ValueError(fmt)


def next_story(posts, trends, seed, focus=None):
    """Best allowed idea, with focus one about that country; decisions are logged so every choice can be traced."""
    rng = growth.rng_for(seed)
    used = {p["key"] for p in posts}
    recent = posts[-6:]
    recent_countries = {c for p in recent for c in p.get("countries", [])}
    last = [p["format"] for p in posts[-2:]]
    order = growth.format_order(posts, rng)
    order = [f for f in order if f not in last] + [f for f in order if f in last]
    for fmt in ["true_size"] if focus else order:
        try:
            cands = [c for c in candidates(fmt, trends, rng) if not focus or focus in c[1]]
        except Exception as e:
            store.log("idea_source_failed", format=fmt, error=str(e)[:200])
            continue
        ranked = []
        for args, cs, vir in cands:
            s, factors = score(fmt, cs, vir, trends)
            s -= .3 * len(recent_countries & set(cs))
            ranked.append((s + rng.normal(0, .02), args, factors))
        ranked.sort(key=lambda x: -x[0])
        hook = growth.pick_hook(fmt, F.HOOKS[fmt], posts, rng)
        for s, args, factors in ranked[:40]:
            try:
                story = F.BUILDERS[fmt](*args, hook=hook)
            except F.Unsuitable:
                continue
            if story.key in used:
                continue
            store.log("idea_chosen", key=story.key, hook=hook, score=round(float(s), 3), factors=factors)
            return story
    raise RuntimeError("no suitable idea left")
