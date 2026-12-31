"""Growth engine: Thompson sampling over formats and hooks, from real metrics only. Times and frequency: adaptive.py."""
import math
from statistics import mean, pstdev

import numpy as np

from .config import CFG

MIN_POSTS = 8  # measured posts per platform before anything is learned from it
# What counts as success. A platform that does not report a component is judged on the others.
WEIGHTS = {"follows": .35, "watched": .30, "reach": .20, "engagement": .15}


def components(p, ch):
    """Raw components of one post at an age of 72 h; retention and follows arrive later and are taken as last reported."""
    s, m = (ch.get("snaps") or {}).get("72") or {}, ch.get("metrics") or {}
    if ch.get("status") != "sent" or not s.get("views"):
        return None
    out = {"reach": math.log1p(s["views"])}
    if "avgViewPercentage" in m:
        out["watched"] = min(m["avgViewPercentage"], 150)
    if any(k in s for k in ("likes", "comments", "saves", "shares")):
        # the constants pull posts with few views towards an ordinary rate
        out["engagement"] = (s.get("likes", 0) + 2 * s.get("comments", 0) + 2 * s.get("saves", 0) + 3 * s.get("shares", 0) + 6) / (s["views"] + 200)
    if "follows" in m:
        out["follows"] = (m["follows"] + 1) / (m.get("views", s["views"]) + 500)
    return out


def rewards(posts):
    """[(post, platform, reward)]: weighted z-scores within each platform, limited so that one outlier decides nothing."""
    raw = {}
    for p in posts:
        for pf, ch in p["channels"].items():
            if c := components(p, ch):
                raw.setdefault(pf, []).append((p, c))
    out = []
    for pf, items in raw.items():
        if len(items) < MIN_POSTS:
            continue
        if sum("watched" in c for _, c in items) >= MIN_POSTS:  # longer videos are watched less completely
            w = [(math.log(p.get("duration") or 20), c) for p, c in items if "watched" in c]
            x, y = np.array([a for a, _ in w]), np.array([c["watched"] for _, c in w])
            slope = min(float(np.polyfit(x, y, 1)[0]), 0) if np.ptp(x) > .1 else 0
            for a, c in w:
                c["watched"] -= slope * (a - x.mean())
        z = [{} for _ in items]
        for k in WEIGHTS:
            v = [c[k] for _, c in items if k in c]
            if len(v) < MIN_POSTS or not (sd := pstdev(v)):
                continue
            for d, (_, c) in zip(z, items):
                if k in c:
                    d[k] = max(-2, min(2, (c[k] - mean(v)) / sd))
        out += [(p, pf, sum(WEIGHTS[k] * v for k, v in d.items()) / sum(WEIGHTS[k] for k in d) if d else 0.0)
                for (p, _), d in zip(items, z)]
    return out


def arms(posts, key, platform=None):
    """{arm: (n, posterior mean, posterior sd)} with a N(0,1) prior."""
    acc = {}
    for p, pf, x in rewards(posts):
        if platform in (None, pf):
            acc.setdefault(key(p, pf), []).append(x)
    return {a: (len(x), sum(x) / (len(x) + 1), 1 / math.sqrt(len(x) + 1)) for a, x in acc.items()}


def choose(options, stats, rng, prior=None):
    def draw(o):
        _, m, sd = stats.get(o, (0, 0.0, 1.0))
        return rng.normal(m, sd) + math.log((prior or {}).get(o, 1.0))
    return sorted(options, key=draw, reverse=True)


def format_order(posts, rng):
    return choose(list(CFG["formats"]), arms(posts, lambda p, pf: p["format"]), rng, CFG["formats"])


def pick_hook(fmt, hooks, posts, rng):
    st = arms([p for p in posts if p["format"] == fmt], lambda p, pf: p["hook"])
    return choose(hooks, st, rng)[0]


def rng_for(seed):
    return np.random.default_rng(abs(hash_int(seed)))


def hash_int(s):
    import hashlib
    return int.from_bytes(hashlib.sha256(s.encode()).digest()[:6], "big")
