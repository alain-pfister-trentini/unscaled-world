"""The five recurring series. Each builder turns verified data into a narrated, animated story.
Every number that is spoken must be listed in Story.facts; the quality gate enforces this."""
import re
from dataclasses import dataclass, field

import numpy as np
import skia

from . import data, geo
from . import render as r
from .render import AMBER, CORAL, EDGE, H, INK, LAND, MUTED, TEAL, W, WHITE, Beat, ease, fade, paint, pop, text

MID = (r.MAP_TOP + r.MAP_BOT) / 2
THE = {"United States", "United Kingdom", "Philippines", "Netherlands", "Maldives", "Bahamas", "Gambia",
       "DR Congo", "United Arab Emirates", "Central African Republic", "Dominican Republic", "Solomon Islands"}
# Territorial disputes or active wars: never singled out as a playful subject (they still appear in rankings).
SENSITIVE = {"RUS", "UKR", "ISR", "PSX", "PSE", "TWN", "SYR", "YEM", "SDN", "SDS", "SAH", "MAR", "KOS", "SRB",
             "AFG", "IRN", "IRQ", "LBN", "LBY", "MMR", "PRK", "SOM", "SOL", "CYN", "CYP", "HTI", "KAS", "VEN",
             "CHN", "IND", "PAK"}
# The World Bank reports only the ice-free part; official total from Statistics Greenland.
AREA_REFERENCE = {"GRL": 2166086}


class Unsuitable(Exception):
    """The candidate cannot be told accurately; the planner moves on to the next one."""


@dataclass
class Story:
    format: str
    key: str                 # identity for duplicate protection
    hook: str                # hook variant, an experiment arm
    beats: list
    title: str
    caption: str
    hashtags: list
    facts: list              # human-readable facts, containing every spoken number
    sources: list
    countries: list = field(default_factory=list)


def name(c):
    return geo.countries()[c]["name"]


def the(c):
    return ("the " if name(c) in THE else "") + name(c)


def cap(s):
    return s[0].upper() + s[1:]


def big(x):
    for lim, unit in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if x >= lim:
            v = x / lim
            return f"{v:.0f} {unit}" if v >= 100 else f"{v:.1f}".rstrip("0").rstrip(".") + f" {unit}"
    return f"{x:,.0f}"


def checked_area(c):
    """Area from geometry, accepted only if an independent source agrees within 8%."""
    ref = AREA_REFERENCE.get(c)
    if ref is None:
        s = data.series("AG.SRF.TOTL.K2").get(c)
        if not s:
            raise Unsuitable(f"no reference area for {c}")
        ref = s[max(s)]
    if abs(geo.area(c) / ref - 1) > .08:
        raise Unsuitable(f"area sources disagree for {c}")
    if geo.compact(c)[1] < .97:
        raise Unsuitable(f"{c} is too scattered for a single outline")
    return ref


def visible(c):
    """Mainland outline without specks that would only show up as dots."""
    return [p for p in geo.compact(c)[0] if geo.poly_area(p) > geo.area(c) * 4e-4]


def shape(cv, path, cx, cy, s, color, alpha=1.0, outline=WHITE):
    cv.save()
    cv.translate(cx, cy)
    cv.scale(s, s)
    cv.drawPath(path, paint(fade(color, alpha)))
    if outline:
        cv.drawPath(path, paint(outline, 3 / s))
    cv.restore()


def world_paths(proj, min_px, s):
    """{code: path} of the world in a projection, dropping specks below min_px²."""
    out = {}
    for c, v in geo.countries().items():
        polys = [[proj(q) for q in p] for p in v["polys"]]
        keep = [p for p in polys if geo.planar_area(p) * s * s > min_px] or polys[:1]
        out[c] = r.path_of(keep)
    return out


def draw_world(cv, paths, cx, cy, s, hi=None, base=LAND):
    cv.save()
    cv.translate(cx, cy)
    cv.scale(s, s)
    e = paint(EDGE, 1.2 / s)
    for c, p in paths.items():
        if c != "ATA":
            cv.drawPath(p, paint((hi or {}).get(c, base)))
            cv.drawPath(p, e)
    cv.restore()


def outro(prompt):
    def d(cv, t, dur):
        k = pop(t / .4)
        cv.save()
        cv.translate(W / 2, 760)
        cv.scale(max(k, .01), max(k, .01))
        r.logo(cv, -20, 0, 120)
        cv.restore()
        text(cv, prompt, 960, 74, WHITE)
        text(cv, "Follow for the unscaled version", 1240, 40, AMBER, head=False)
    return d


# ---------------------------------------------------------------- true size
def true_size(a, b, hook="lying"):
    """a looks at least as big as b on Mercator, but is much smaller in reality."""
    for c in (a, b):
        checked_area(c)
    ta, tb = geo.area(a), geo.area(b)
    lie = geo.mercator_area(a) / geo.mercator_area(b)
    n = tb / ta
    if lie < .85 or n < 1.5:
        raise Unsuitable("no surprise in this pair")
    N = f"{n:.1f}".rstrip("0").rstrip(".") if n < 10 else f"{n:.0f}"
    A, B = the(a), the(b)

    def outlines(c):
        polys = visible(c)
        ctr = geo.center(c)
        lon0 = ctr[0]
        m0 = geo.mercator(ctr, lon0)
        return ([[geo.mercator(q, lon0) - m0 for q in p] for p in polys],
                [[geo.laea(q, ctr) for q in p] for p in polys])
    ma, la = outlines(a)
    mb, lb = outlines(b)

    def ext(polys):
        pts = np.concatenate([p[0] for p in polys])
        return pts.min(0), pts.max(0)

    def box(polys):
        lo, hi = ext(polys)
        return (lo + hi) / 2, hi - lo

    def lerp(m, l, k):
        return r.path_of([[qm + (ql - qm) * k for qm, ql in zip(pm, pl)] for pm, pl in zip(m, l)])
    (cma, ema), (cmb, emb), (cla, ela), (clb, elb) = map(box, (ma, mb, la, lb))
    s_look = min(860 / ema[0], 860 / emb[0], 640 / (ema[1] + emb[1]))
    s_true = min(860 / elb[0], 700 / elb[1])
    sw = W / (2 * np.pi * geo.R)
    world = world_paths(geo.mercator, 6, sw * 2)
    y_eq = 1050
    pa, pb = (geo.mercator(geo.center(c)) for c in (a, b))
    ptrue_a, ptrue_b, plook_b = r.path_of(la), r.path_of(lb), r.path_of(mb)
    hooks = {
        "lying": (f"Your map is lying about {A}.", f"YOUR MAP IS LYING ABOUT {A.upper()}"),
        "versus": (f"{cap(A)} or {B}. Which one is bigger?", f"{name(a).upper()} OR {name(b).upper()}?"),
        "real": (f"This is how big {A} really is.", f"HOW BIG IS {A.upper()} REALLY?"),
    }
    say, headline = hooks[hook]

    def d_hook(cv, t, d):
        z = 1 + .35 * ease(t / d)
        mid = (pa + pb) / 2
        s = sw * z
        cx = W / 2 - mid[0] * s * ease(t / d)
        cy = y_eq + (MID + 60 + mid[1] * s - y_eq) * ease(t / d)
        cv.save()
        cv.clipRect(skia.Rect.MakeXYWH(0, r.MAP_TOP + 10, W, r.MAP_BOT - r.MAP_TOP + 60))
        draw_world(cv, world, cx, cy, s, {a: AMBER, b: TEAL})
        cv.restore()
        text(cv, headline, 225, 84)

    # apparent-size stack: a on top, b below
    ya = MID - (emb[1] * s_look) / 2 - 20
    yb = MID + (ema[1] * s_look) / 2 + 20

    def place(cv, path, c, cy, s, color, alpha=1.0, cx=W / 2):
        shape(cv, path, cx - c[0] * s, cy + c[1] * s, s, color, alpha)

    def label(cv, s, y, color):
        text(cv, s, y, 46, color, max_lines=1)

    def d_look(cv, t, d):
        text(cv, "WHAT THE MAP SHOWS", 240, 60, MUTED)
        k = max(pop(t / .5), .01)
        place(cv, lerp(ma, la, 0), cma, ya, s_look * k, AMBER)
        place(cv, plook_b, cmb, yb, s_look * k, TEAL)
        label(cv, name(a).upper(), 330, AMBER)
        label(cv, name(b).upper(), 1340, TEAL)

    def d_shrink(cv, t, d):
        k = ease((t - d * .3) / (d * .55))
        s = s_look * (s_true / s_look) ** k
        cb = cmb + (clb - cmb) * k
        yb2 = yb + (MID - yb) * k
        place(cv, lerp(mb, lb, k), cb, yb2, s, TEAL, 1 - .35 * k)
        # a shrinks where it stood and ends up in the free corner above b
        yb_top = MID - elb[1] * s_true / 2
        ya2 = ya + (max(yb_top - ela[1] * s_true / 2 - 10, 400 + ela[1] * s_true / 2) - ya) * k
        place(cv, lerp(ma, la, k), cma + (cla - cma) * k, ya2, s, AMBER)
        text(cv, "TRUE SCALE" if k > .5 else "MAP SCALE", 240, 60, WHITE if k > .5 else MUTED)

    def d_slide(cv, t, d):
        k = ease(t / (d * .45))
        yb_top = MID - elb[1] * s_true / 2
        y0 = max(yb_top - ela[1] * s_true / 2 - 10, 400 + ela[1] * s_true / 2)
        place(cv, ptrue_b, clb, MID, s_true, TEAL, .65)
        place(cv, ptrue_a, cla, y0 + (MID - y0) * k, s_true, AMBER, .92)
        text(cv, "TRUE SCALE", 240, 60)
        if t > d * .5:
            z = max(pop((t - d * .5) / .4), .01)
            text(cv, f"{N}× AS BIG", 1330, max(int(92 * z), 20), AMBER, max_lines=1)

    cnt = int(np.ceil(n - .05))
    part = n - int(n) if cnt > int(n) else 1
    cols = int(np.ceil(np.sqrt(cnt * 1.3)))
    rows = int(np.ceil(cnt / cols))
    cell = min(860 / cols, 520 / rows)
    s_ic = min(cell * .85 / ela[0], cell * .85 / ela[1])

    def d_count(cv, t, d):
        text(cv, f"1 {name(b).upper()} =", 240, 72, TEAL, max_lines=1)
        for i in range(cnt):
            k = pop((t - .15 - i * min(.12, d * .5 / cnt)) / .3)
            if k <= 0:
                continue
            row, col = divmod(i, cols)
            in_row = min(cols, cnt - row * cols)
            x = W / 2 + (col - (in_row - 1) / 2) * cell
            y = 700 + (row - (rows - 1) / 2) * cell
            if i == cnt - 1 and part < 1:
                shape(cv, ptrue_a, x - cla[0] * s_ic * k, y + cla[1] * s_ic * k, s_ic * k, LAND, 1, None)
                cv.save()
                w = ela[0] * s_ic
                cv.clipRect(skia.Rect.MakeXYWH(x - w / 2 - 3, 0, w * part + 3, H))
                place(cv, ptrue_a, cla, y, s_ic * k, AMBER, 1, x)
                cv.restore()
            else:
                place(cv, ptrue_a, cla, y, s_ic * k, AMBER, 1, x)
        text(cv, f"{N} × {name(a).upper()}", 1060, 78, AMBER, max_lines=2)
        text(cv, f"{big(round(tb, -3))} km²  vs  {big(round(ta, -3))} km²", 1270, 40, MUTED, head=False)

    looks = "about as big as" if lie < 1.25 else "bigger than"
    fits = "less than twice" if n < 2 else f"more than {int(n)} times"
    beats = [
        Beat(say, d_hook, .15, 2.0, [(0, "boom")]),
        Beat(f"On a normal web map, {A} looks {looks} {B}.", d_look, .2, 2.4, [(0, "pop")]),
        Beat("But flat maps stretch everything far from the equator. Take that stretch away.", d_shrink, .4, 4.0,
             [(1.4, "whoosh")]),
        Beat(f"In reality, {B} is {N} times as big.", d_slide, .5, 3.0, [(.1, "whoosh"), (1.5, "ding")]),
        Beat(f"{cap(A)} would fit inside {fits}, by area." if n >= 2 else
             f"By area, {A} would not even fit twice.", d_count, .6, 3.0, [(.15, "pop")]),
        Beat("Which country should we unscale next?", outro("Which country should we unscale next?"), .7, 2.2),
    ]
    return Story(
        "true_size", f"true_size:{a}:{b}", hook, beats,
        {"lying": f"Your map is lying about {A}", "versus": f"{name(a)} or {name(b)}: which is bigger?",
         "real": f"How big {A} really is"}[hook],
        f"{cap(A)} looks {looks} {B} on most web maps. By true area, {B} is {N}× as big.\n"
        "The Mercator projection stretches land more the further it is from the equator.",
        ["maps", "geography", "truesize", name(a).replace(" ", "").lower(), name(b).replace(" ", "").lower()],
        [f"{name(a)}: {ta:,.0f} km²", f"{name(b)}: {tb:,.0f} km²", f"True area ratio {n:.3f} = {N}, whole copies {int(n)}",
         f"Mercator apparent area ratio {lie:.2f}"],
        ["Natural Earth", "World Bank"], [a, b])


# ---------------------------------------------------------------- outline quiz
def shape_quiz(codes, hook="all"):
    pops = data.series("SP.POP.TOTL")
    rounds = []
    for c in codes:
        checked_area(c)
        ctr = geo.center(c)
        polys = [[geo.laea(q, ctr) for q in p] for p in visible(c)]
        pts = np.concatenate([p[0] for p in polys])
        lo, hi = pts.min(0), pts.max(0)
        yr = max(pops[c])
        rounds.append((c, r.path_of(polys), (lo + hi) / 2, min(780 / (hi - lo)[0], 700 / (hi - lo)[1]),
                       pops[c][yr], yr))
    n = len(rounds)
    words = {3: "three", 4: "four", 5: "five"}[n]
    levels = ["EASY", "MEDIUM", "HARD", "EXPERT", "IMPOSSIBLE"]
    hooks = {
        "all": (f"Can you name all {words} countries, just from their shape?", f"NAME ALL {n} COUNTRIES"),
        "last": (f"Four shapes. The last one is the tricky one." if n == 4 else "The last one is the tricky one.",
                 "CAN YOU GET THE LAST ONE?"),
    }
    say, headline = hooks[hook]

    def put(cv, i, k=1.0, color=AMBER, cy=MID):
        _, p, c, s, *_ = rounds[i]
        s = s * k
        shape(cv, p, W / 2 - c[0] * s, cy + c[1] * s, s, color)

    def d_hook(cv, t, d):
        i = int(t / .32) % n
        put(cv, i, .8 + .2 * pop((t % .32) / .2), [AMBER, TEAL, CORAL, WHITE, AMBER][i], MID + 60)
        text(cv, headline, 225, 88)

    def dots(cv, i):
        for j in range(n):
            cv.drawCircle(W / 2 + (j - (n - 1) / 2) * 50, 400, 13, paint(AMBER if j <= i else LAND))

    def guess(i):
        def d(cv, t, dur):
            text(cv, f"{i + 1}. {levels[i]}", 235, 78)
            dots(cv, i)
            put(cv, i, max(pop(t / .45), .01))
            left = 1 - t / dur
            cv.drawRoundRect(skia.Rect.MakeXYWH(170, 1400, 740, 22), 11, 11, paint(LAND))
            cv.drawRoundRect(skia.Rect.MakeXYWH(170, 1400, 740 * left, 22), 11, 11, paint(CORAL if left < .35 else TEAL))
        return d

    def reveal(i):
        c, *_, p, yr = rounds[i]

        def d(cv, t, dur):
            dots(cv, i)
            put(cv, i, 1, TEAL)
            z = max(pop(t / .35), .05)
            text(cv, name(c).upper(), 230, max(int(100 * z), 20), TEAL, max_lines=2)
            text(cv, f"{big(p)} people ({yr})", 1350, 44, WHITE, head=False)
        return d
    beats = [Beat(say, d_hook, .2, 2.0, [(0, "boom")])]
    ordinals = ["Number one.", "Number two.", "Number three.", "Number four.", "Number five."]
    for i, rd in enumerate(rounds):
        beats.append(Beat(ordinals[i], guess(i), .1, 3.6,
                          [(0, "pop")] + [(-x, "tick") for x in (1.5, 1.0, .5)], caption=False))
        beats.append(Beat(f"{cap(the(rd[0]))}!", reveal(i), .5, 1.5, [(0, "ding")], caption=False))
    beats.append(Beat("How many did you get? Be honest.", outro(f"Your score out of {n}?"), .7, 2.2))
    return Story(
        "shape_quiz", "shape_quiz:" + ":".join(sorted(codes)), hook, beats,
        f"Can you name all {n} countries by shape?" if hook == "all" else "Can you get the last country?",
        f"{n} outlines, no borders, no hints. Comment your score out of {n}.\nShapes are drawn in an equal-area projection.",
        ["geography", "quiz", "guessthecountry", "maps", "trivia"],
        [f"{name(c)}: population {p:,.0f} ({yr})" for c, *_, p, yr in rounds] + [f"{n} rounds"],
        ["Natural Earth", "World Bank"], list(codes))


# ---------------------------------------------------------------- half of the world
HALVES = {  # indicator: (spoken noun, headline, verb for a single country)
    "SP.POP.TOTL": ("people", "PEOPLE"),
    "AG.LND.FRST.K2": ("forest", "FOREST"),
    "AG.LND.ARBL.HA": ("farmable land", "FARMABLE LAND"),
    "ER.H2O.INTR.K3": ("renewable fresh water", "FRESH WATER"),
    "NY.GDP.MKTP.CD": ("economic output", "ECONOMY"),
    "AG.PRD.CREL.MT": ("grain", "GRAIN"),
    "SP.POP.65UP.TO": ("people over 65", "PEOPLE OVER 65"),
    "ER.FSH.PROD.MT": ("fish and seafood production", "FISH & SEAFOOD"),
    "IS.AIR.PSGR": ("airline passengers", "AIR PASSENGERS"),
    "AG.SRF.TOTL.K2": ("land area", "LAND"),
}


NOTES = {"IS.AIR.PSGR": "Passengers are counted where the airline is registered, not where people fly.",
         "NY.GDP.MKTP.CD": "Measured as GDP in current US dollars."}


def half_world(ind, hook="guess"):
    s = data.series(ind)
    years = [max(v) for v in s.values()]
    yr = max(set(years), key=years.count)
    vals = {c: v[yr] for c, v in s.items() if yr in v}
    total = data.world_total(ind, yr) or (sum(vals.values()) if len(vals) > 195 else None)
    if not total or not .9 < sum(vals.values()) / total < 1.05:
        raise Unsuitable(f"{ind}: country values do not add up to the world total")
    rank = sorted(vals, key=vals.get, reverse=True)
    cum = np.cumsum([vals[c] for c in rank]) / total
    k = int(np.searchsorted(cum, .5)) + 1
    if not 3 <= k <= 30:
        raise Unsuitable("not a surprising concentration")
    noun, head = HALVES[ind]
    pct = round(cum[k - 1] * 100)
    sw = 1070 / (geo.equal_earth(np.array([180., 0.]))[0] * 2)
    world = world_paths(geo.equal_earth, 3, sw)
    y0 = 930
    pal = [AMBER, 0xFFFFC95A, 0xFFFFD98A]
    hooks = {
        "guess": (f"How few countries hold half of the world's {noun}? Take a guess.", f"HALF THE WORLD'S {head}"),
        "just": (f"Half of the world's {noun} sits in just {k} countries.", f"JUST {k} COUNTRIES"),
    }
    say, headline = hooks[hook]

    def d_hook(cv, t, d):
        draw_world(cv, world, W / 2, y0, sw * (.94 + .06 * ease(t / d)))
        text(cv, headline, 225, 92)
        if hook == "guess":
            text(cv, "? COUNTRIES", 1230, 88, AMBER, max_lines=1)

    base = []

    def state(cv, i, frac):
        """First i countries lit, the last one still counting up."""
        if not base:  # the unlit world never changes: draw it once per process
            surf = skia.Surface(W, H)
            draw_world(surf.getCanvas(), world, W / 2, y0, sw)
            base.append(surf.makeImageSnapshot())
        cv.drawImage(base[0], 0, 0)
        draw_world(cv, {c: world[c] for c in rank[:i]}, W / 2, y0, sw, {c: pal[j % 3] for j, c in enumerate(rank[:i])})
        prev = cum[i - 2] if i > 1 else 0
        v = prev + (cum[i - 1] - prev) * frac if i else 0
        cv.drawRoundRect(skia.Rect.MakeXYWH(120, 480, 840, 44), 22, 22, paint(LAND))
        if v > .02:
            cv.drawRoundRect(skia.Rect.MakeXYWH(120, 480, 840 * v, 44), 22, 22, paint(AMBER))
        cv.drawLine(540, 465, 540, 539, paint(WHITE, 5))
        text(cv, "50%", 535, 34, WHITE, head=False)
        text(cv, f"{v * 100:.0f}%", 1210, 120, WHITE, max_lines=1)

    def top(i):
        def d(cv, t, dur):
            state(cv, i + 1, ease(t / .6))
            text(cv, f"{i + 1}. {name(rank[i]).upper()}", 260, 84, AMBER, max_lines=2)
        return d

    def d_fill(cv, t, d):
        i = 3 + min(int(t / (d * .85) * (k - 3)) + 1, k - 3) if k > 3 else 3
        state(cv, i, 1)
        text(cv, f"{i}. {name(rank[i - 1]).upper()}", 260, 72, AMBER, max_lines=2)

    def d_result(cv, t, d):
        state(cv, k, 1)
        text(cv, f"{k} COUNTRIES", 250, max(int(112 * max(pop(t / .4), .2)), 24), AMBER, max_lines=1)
    share = [round(vals[c] / total * 100, 1) for c in rank[:3]]
    beats = [
        Beat(say, d_hook, .2, 2.4, [(0, "boom")]),
        *[Beat(f"{o} {the(rank[i])}{tail}", top(i), .15, 1.4, [(0, "pop")])
          for i, (o, tail) in enumerate((("Number one:", f", with {share[0]:.0f} percent."), ("Then", "."), ("Then", ".")))],
    ]
    if k > 3:
        beats.append(Beat(f"Keep adding, from big to small." if k > 5 else "Almost there.", d_fill, .2, min(1.2 + .3 * (k - 3), 5.5),
                          [(j * .3, "tick") for j in range(min(k - 3, 16))]))
    beats += [
        Beat(f"Done. {k} countries, {pct} percent." if hook == "guess" else f"That is {pct} percent, in {k} countries.",
             d_result, .7, 2.6, [(0, "ding")]),
        Beat("How close was your guess?" if hook == "guess" else "Which one surprised you?",
             outro("How close was your guess?" if hook == "guess" else "Which one surprised you?"), .7, 2.0),
    ]
    return Story(
        "half_world", f"half_world:{ind}:{yr}", hook, beats,
        f"How few countries hold half the world's {noun}?" if hook == "guess" else f"{k} countries hold half the world's {noun}",
        f"{k} countries account for {pct}% of the world's {noun} ({yr} data).\n"
        "In order: " + ", ".join(name(c) for c in rank[:k]) + "." + (" " + NOTES[ind] if ind in NOTES else ""),
        ["maps", "geography", "data", "worldfacts", "didyouknow"],
        [f"{k} countries = {cum[k-1]*100:.2f}% ≈ {pct}% ({yr})", "\"over 65\" means ages 65 and above"] +
        [f"{name(c)}: {sh}% ≈ {sh:.0f}%" for c, sh in zip(rank, share)],
        ["World Bank", "Natural Earth"], rank[:3])


# ---------------------------------------------------------------- bar race
RACES = {
    "SP.POP.TOTL": ("population", "MOST PEOPLE", 1), "NY.GDP.MKTP.CD": ("economic output", "BIGGEST ECONOMIES", 1),
    "SP.URB.TOTL": ("city population", "MOST CITY DWELLERS", 1), "AG.PRD.CREL.MT": ("grain harvests", "BIGGEST GRAIN HARVESTS", 1),
    "SP.POP.65UP.TO": ("population over 65", "MOST PEOPLE OVER 65", 1),
    "ER.FSH.PROD.MT": ("seafood production", "MOST SEAFOOD", 1), "IS.AIR.PSGR": ("airline passengers", "MOST AIR PASSENGERS", 1),
    "EN.GHG.CO2.MT.CE.AR5": ("carbon dioxide emissions", "MOST CO2 EMISSIONS (Mt)", 1),
}
COLORS = [AMBER, TEAL, CORAL, 0xFF8E7DFF, 0xFF5BB8FF, 0xFFFF8FC7, 0xFF9BD85A, 0xFFF2E2B0]


def race(ind, hook="crown"):
    s = data.series(ind)
    full = data.indicators()["data"][ind]["series"]
    yrs = sorted({int(y) for v in s.values() for y in v})
    # keep the longest recent span in which coverage is nearly complete
    cover = {y: sum(str(y) in v for v in s.values()) for y in yrs}
    best = max(cover.values())
    ok = [y for y in yrs if cover[y] > .72 * best]
    y0, y1 = ok[0], ok[-1]
    span = np.arange(y0, y1 + 1)
    cand = [c for c in s if sum(int(y) >= y0 for y in s[c]) > .9 * len(span)]
    mat = np.array([np.interp(span, [int(y) for y in sorted(s[c])], [s[c][y] for y in sorted(s[c])]) for c in cand])
    # a former top country missing from the data (e.g. dissolved states) would make the race misleading
    lead = [cand[i] for i in mat.argmax(0)]
    if len(span) < 25 or lead[0] == lead[-1]:
        raise Unsuitable("the lead never changes")
    swap = next(i for i in range(len(lead) - 1, 0, -1) if lead[i] != lead[i - 1])
    if lead[0] == lead[swap] or len(lead) - swap < 2 or len(set(lead)) > 3:
        raise Unsuitable("no clean change of the lead")
    noun, head, _ = RACES[ind]
    keep = sorted({i for col in mat.T for i in np.argsort(-col)[:7]})
    ranks = np.argsort(np.argsort(-mat, 0), 0).astype(float)
    color = {i: COLORS[j % len(COLORS)] for j, i in enumerate(sorted(keep, key=lambda i: ranks[i].mean()))}
    old, new, ys = lead[0], lead[swap], int(span[swap])

    def board(cv, pos):
        i = min(int(pos), len(span) - 2)
        f = pos - i
        g = ease((f - .5) / .5)  # overtakes happen quickly, late in the year
        v = mat[:, i] * (1 - f) + mat[:, i + 1] * f
        rk = ranks[:, i] * (1 - g) + ranks[:, i + 1] * g
        mx = v.max()
        for j in keep:
            if rk[j] > 6.6:
                continue
            y = 470 + rk[j] * 122
            a = min(1, (6.6 - rk[j]) / .5)
            w = max(v[j] / mx * 620, 8)
            cv.drawRoundRect(skia.Rect.MakeXYWH(SAFE, y + 34, w, 48), 10, 10, paint(fade(color[j], a)))
            fo = r.font(34, False)
            cv.drawString(name(cand[j]), SAFE + 4, y + 24, fo, paint(fade(WHITE, a)))
            cv.drawString(big(v[j]), SAFE + w + 14, y + 70, fo, paint(fade(MUTED, a)))
        text(cv, str(int(span[min(int(pos + .5), len(span) - 1)])), 1330, 96, AMBER, max_lines=1, x=W - 200, maxw=300)
    SAFE = r.SAFE_X
    last = len(span) - 1

    def seg(p0, p1, headline=None):
        def d(cv, t, dur):
            text(cv, headline or head, 225, 70, max_lines=2)
            board(cv, p0 + (p1 - p0) * min(t / dur, 1))
        return d
    hooks = {"crown": (f"{cap(the(old))} used to be number one. Watch the crown change hands.", "WHO TAKES THE CROWN?"),
             "years": (f"{len(span) - 1} years of {noun}, in a few seconds.", f"{y0} → {y1}")}
    say, headline = hooks[hook]
    a = last * .06
    mid = max(swap - 1, a + 1)
    beats = [
        Beat(say, seg(0, a, headline), .1, 2.4, [(0, "boom")]),
        Beat(f"In {y0}, {the(old)} led the world in {noun}.", seg(a, mid), .2, 5.5),
        Beat(f"In {ys}, {the(new)} moves into first place.", seg(mid, min(swap + 1.5, last)), .4, 3.2, [(1.0, "ding")]),
        Beat(f"By {y1}, {the(new)} is on top.", seg(min(swap + 1.5, last), last), .9, 3.6),
        Beat("Who will lead in twenty years?", outro("Who leads in 20 years?"), .7, 2.0),
    ]
    return Story(
        "race", f"race:{ind}:{y1}", hook, beats,
        f"{name(old)} vs {name(new)}: the race for the top" if hook == "crown" else f"{cap(noun)}: {y0} to {y1}",
        f"{cap(noun)} by country, {y0} to {y1}. {cap(the(new))} took the lead in {ys}.",
        ["geography", "data", "barchartrace", "worldfacts", "history"],
        [f"{y0}: {name(old)} leads", f"{ys}: {name(new)} takes the lead", f"{y1}: {name(new)} leads",
         f"{len(span) - 1} years covered"], ["World Bank"], [old, new])


# ---------------------------------------------------------------- quakes
def quake_week(feed, hook="count"):
    ev = [f for f in feed["features"] if f["properties"]["type"] == "earthquake" and f["properties"]["mag"] >= 4.5]
    if len(ev) < 20:
        raise Unsuitable("too few events")
    if any(f["properties"].get("alert") in ("yellow", "orange", "red") for f in ev):
        raise Unsuitable("an event this week may have casualties")  # never entertain with a disaster
    ev.sort(key=lambda f: f["properties"]["time"])
    n = len(ev)
    top = max(ev, key=lambda f: f["properties"]["mag"])
    mag = f"{top['properties']['mag']:.1f}"
    place = re.sub(r"^\d+ km [NSEW]+ of ", "near ", top["properties"]["place"] or "")
    if not place or not place.isascii():
        raise Unsuitable("unclear location")
    from datetime import datetime, timezone
    end = datetime.fromtimestamp(feed["metadata"]["generated"] / 1000, timezone.utc)
    ll = np.array([f["geometry"]["coordinates"][:2] for f in ev], float)
    qx, qm = geo.to_xyz(ll), np.array([f["properties"]["mag"] for f in ev])
    rings = []
    for c in geo.countries().values():
        for p in c["polys"]:
            if geo.ring_area(p[0]) > 4000:
                q = p[0]
                rings.append(geo.to_xyz(q[::max(1, min(4, len(q) // 40))]))
    cx, cy, R = W / 2, 900, 440
    tlon, tlat = ll[ev.index(top)]
    hooks = {"count": (f"The Earth shook {n} times this week.", f"{n} EARTHQUAKES IN 7 DAYS"),
             "map": ("Watch one week of earthquakes draw a hidden map.", "THE HIDDEN MAP UNDER YOUR FEET")}
    say, headline = hooks[hook]

    def globe(cv, lon, lat, shown, now=0.0):
        cv.drawCircle(cx, cy, R, paint(0xFF16213C))
        path = skia.Path()
        for x in rings:
            v = geo.ortho(x, lon, lat)
            if (v[:, 2] < 0).all():
                continue
            b = v[:, 2] < 0
            h = np.maximum(np.hypot(v[:, 0], v[:, 1]), 1e-9)
            k = np.where(b, 1 / h, 1.0)  # push hidden points to the horizon
            path.addPoly([skia.Point(float(px), float(py)) for px, py in
                          zip(cx + v[:, 0] * k * R, cy - v[:, 1] * k * R)], True)
        cv.drawPath(path, paint(LAND))
        cv.drawCircle(cx, cy, R, paint(TEAL, 4))
        v = geo.ortho(qx, lon, lat)
        for i in range(shown):
            if v[i, 2] > 0:
                x, y = cx + v[i, 0] * R, cy - v[i, 1] * R
                rad = 5 + (qm[i] - 4.5) * 9
                cv.drawCircle(x, y, rad, paint(fade(CORAL, .85)))
                if i >= shown - 3:
                    cv.drawCircle(x, y, rad + 28 * (now % .5) * 2, paint(fade(WHITE, .7), 3))
    lon0 = tlon - 300

    def d_hook(cv, t, d):
        globe(cv, lon0 + 40 * t / d, 15, int(n * .15 * t / d))
        text(cv, headline, 225, 84)

    def d_run(cv, t, d):
        u = t / d
        k = int(n * (.15 + .85 * u))
        globe(cv, lon0 + 40 + 260 * ease(u), 15 + (np.clip(tlat, -45, 45) - 15) * u, k, t)
        text(cv, f"{k}", 230, 130, CORAL)
        text(cv, "magnitude 4.5 or stronger", 375, 38, MUTED, head=False)

    def d_top(cv, t, d):
        lat = np.clip(tlat, -45, 45)
        globe(cv, tlon, lat, n)
        v = geo.ortho(geo.to_xyz(np.array([tlon, tlat])), tlon, lat)
        cv.drawCircle(cx + v[0] * R, cy - v[1] * R, 26 + 60 * (t % .8), paint(fade(AMBER, 1 - (t % .8)), 6))
        text(cv, f"STRONGEST: {mag}", 235, 88, AMBER, max_lines=1)
        text(cv, cap(place), 350, 40, WHITE, head=False)
    beats = [
        Beat(say, d_hook, .2, 2.4, [(0, "boom")]),
        Beat("Every dot is a quake of magnitude 4.5 or more. See the lines? Those are the edges of tectonic plates.",
             d_run, .4, 7.0, [(i * .5, "tick") for i in range(13)]),
        Beat(f"The strongest was a {mag}, {place}.", d_top, .6, 3.4, [(0, "boom")]),
        Beat("Did you feel one?", outro("Did you feel one?"), .7, 2.0),
    ]
    week = end.strftime("%G-W%V")
    return Story(
        "quake_week", f"quake_week:{week}", hook, beats,
        f"{n} earthquakes in one week" if hook == "count" else "One week of earthquakes draws a hidden map",
        f"{n} earthquakes of magnitude 4.5+ in the 7 days to {end:%d %B %Y}. Strongest: {mag}, {place}.",
        ["earthquake", "geology", "maps", "earth", "science"],
        [f"{n} events with magnitude 4.5 or more in 7 days", f"Strongest: {mag}, {place}", "week"],
        ["USGS", "Natural Earth"], [])


# ---------------------------------------------------------------- which city is further north
def further_north(pairs, hook="quiz"):
    """pairs: [(city key, city key)], the first one lies further north although many people guess the other."""
    C = data.cities()
    rounds = []
    for a, b in pairs:
        a, b = C[a], C[b]
        d = a["lat"] - b["lat"]
        if not 1 <= d <= 12:
            raise Unsuitable("latitudes too close or not surprising")
        rounds.append((a, b, d, int(round(d * 111.2, -1))))
    n = len(rounds)
    world = world_paths(geo.mercator, 6, .06)
    a0, b0 = rounds[0][:2]
    hooks = {"quiz": ("Which city is further north? Most maps in our heads get this wrong.", "WHICH IS FURTHER NORTH?"),
             "claim": (f"{a0['name']} is further north than {b0['name']}. Yes, really.",
                       f"{a0['name'].upper()} IS NORTH OF {b0['name'].upper()}")}
    say, headline = hooks[hook]

    def scene(cv, i, reveal, k=1.0):
        a, b, d, km = rounds[i]
        pa, pb = (geo.mercator(np.array([c["lon"], c["lat"]])) for c in (a, b))
        s = min(700 / abs(pa[0] - pb[0]), .14)
        mid = (pa + pb) / 2
        cx, cy = W / 2 - mid[0] * s, 860 + mid[1] * s
        cv.save()
        cv.clipRect(skia.Rect.MakeXYWH(0, 440, W, 880))
        draw_world(cv, world, cx, cy, s)
        xy = [(cx + p[0] * s, cy - p[1] * s) for p in (pa, pb)]
        if reveal > 0:
            for (x, y), col, x1 in ((xy[0], AMBER, W), (xy[1], TEAL, W)):
                cv.drawLine(0, y, x1 * reveal, y, paint(col, 5))
        cv.restore()
        for (x, y), c, col, dy in ((xy[0], a, AMBER, -100), (xy[1], b, TEAL, 24)):
            cv.drawCircle(x, y, 20 * k, paint(INK))
            cv.drawCircle(x, y, 15 * k, paint(col))
            f = r.font(48)
            w = f.measureText(c["name"])
            tx = min(max(x, 60 + w / 2), W - 60 - w / 2)
            cv.drawRoundRect(skia.Rect.MakeXYWH(tx - w / 2 - 14, y + dy, w + 28, 68), 14, 14, paint(0xCC0E1526))
            cv.drawString(c["name"], tx - w / 2, y + dy + 50, f, paint(col))

    outlines = {}
    for c in {c["country"] for rd in rounds for c in rd[:2]}:
        polys = [[geo.laea(q, geo.center(c)) for q in p] for p in visible(c)]
        pts = np.concatenate([p[0] for p in polys])
        outlines[c] = (r.path_of(polys), (pts.min(0) + pts.max(0)) / 2, 260 / np.ptp(pts, 0).max())

    def cards(cv, i, k):
        """Both cities side by side in one colour: the map would give the answer away."""
        a, b = rounds[i][:2]
        for j, c in enumerate((a, b) if i % 2 else (b, a)):
            y = 480 + j * 440
            cv.drawRoundRect(skia.Rect.MakeXYWH(110 - 900 * (1 - k) * (1 - 2 * j), y, 860, 390), 34, 34, paint(0xFF16213C))
            p, m, s = outlines[c["country"]]
            shape(cv, p, 290 - 900 * (1 - k) * (1 - 2 * j) - m[0] * s, y + 195 + m[1] * s, s, LAND, 1, None)
            text(cv, c["name"], y + 145, 72, WHITE, x=680 - 900 * (1 - k) * (1 - 2 * j), maxw=500, max_lines=2)

    def d_hook(cv, t, d):
        text(cv, headline, 225, 80)
        if hook == "quiz":
            cards(cv, 0, 1)
        else:
            scene(cv, 0, ease(t / d), max(pop(t / .4), .01))

    def guess(i):
        def d(cv, t, dur):
            text(cv, "FURTHER NORTH?", 230, 84, max_lines=1)
            text(cv, f"Round {i + 1} of {n}", 345, 44, MUTED, head=False)
            cards(cv, i, ease(t / .35) if i else 1)
            left = 1 - t / dur
            cv.drawRoundRect(skia.Rect.MakeXYWH(170, 1385, 740, 22), 11, 11, paint(LAND))
            cv.drawRoundRect(skia.Rect.MakeXYWH(170, 1385, 740 * left, 22), 11, 11, paint(CORAL if left < .35 else TEAL))
        return d

    def answer(i):
        a, b, diff, km = rounds[i]

        def d(cv, t, dur):
            text(cv, a["name"].upper(), 230, 100, AMBER, max_lines=1)
            scene(cv, i, ease(t / .7))
            text(cv, f"{a['lat']:.1f}° N  vs  {b['lat']:.1f}° N", 1340, 46, WHITE, head=False)
        return d
    beats = [Beat(say, d_hook, .2, 2.4, [(0, "boom")])]
    for i, (a, b, diff, km) in enumerate(rounds):
        if i or hook == "quiz":
            beats.append(Beat(f"{a['name']} or {b['name']}?" if i % 2 else f"{b['name']} or {a['name']}?", guess(i), .1, 3.0,
                              [(0, "pop")] + [(-x, "tick") for x in (1.0, .5)]))
        beats.append(Beat(f"{a['name']}, by about {km} kilometers.", answer(i), .5, 2.4, [(0, "whoosh"), (.6, "ding")]))
    beats.append(Beat("Ocean currents keep western Europe mild, so it feels further south than it is.",
                      outro("How many did you get right?"), .7, 3.0))
    return Story(
        "further_north", "further_north:" + "|".join(sorted(f"{a['name']}>{b['name']}" for a, b, *_ in rounds)), hook, beats,
        "Which city is further north?" if hook == "quiz" else f"{a0['name']} is further north than {b0['name']}",
        "\n".join(f"{a['name']} {a['lat']:.1f}° N, {b['name']} {b['lat']:.1f}° N" for a, b, *_ in rounds)
        + "\nMild ocean currents make western Europe feel further south than it is.",
        ["geography", "maps", "quiz", "cities", "didyouknow"],
        [f"{a['name']} {a['lat']} N, {b['name']} {b['lat']} N, difference {d:.2f} degrees = about {km} km" for a, b, d, km in rounds],
        ["Natural Earth"], sorted({c["country"] for a, b, *_ in rounds for c in (a, b)}))


BUILDERS = {"true_size": true_size, "shape_quiz": shape_quiz, "half_world": half_world, "race": race,
            "quake_week": quake_week, "further_north": further_north}
HOOKS = {"true_size": ["lying", "versus", "real"], "shape_quiz": ["all", "last"], "half_world": ["guess", "just"],
         "race": ["crown", "years"], "quake_week": ["count", "map"],
         "further_north": ["quiz", "claim"]}
