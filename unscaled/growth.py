"""Growth engine: Thompson sampling over formats, hooks and posting slots, from real metrics only."""
import math
from statistics import mean, pstdev

import numpy as np

from . import store
from .config import CFG

MIN_AGE_H = 48


def rewards(posts, now=None):
    """[(post, platform, reward)] with reward standardised per platform, so platforms are comparable."""
    now = now or store.now()
    raw = {}
    for p in posts:
        for pf, ch in p["channels"].items():
            m = ch.get("metrics") or {}
            views = m.get("views") or m.get("impressions") or m.get("reach")
            if ch.get("status") != "sent" or not views:
                continue
            if (now - store.parse(ch["due"])).total_seconds() < MIN_AGE_H * 3600:
                continue
            depth = (m.get("shares", 0) * 3 + m.get("saves", 0) * 2 + m.get("comments", 0) * 2 + m.get("likes", 0)
                     + m.get("follows", 0) * 5) / views
            # share of the video watched, the signal feeds reward most; 70 % is a neutral guess until it is reported
            watched = min(m.get("avgViewPercentage", 70), 150) / 100
            raw.setdefault(pf, []).append((p, math.log1p(views) + 4 * min(depth, .5) + 2 * watched))
    out = []
    for pf, items in raw.items():
        mu, sd = mean(x for _, x in items), pstdev([x for _, x in items]) or 1
        out += [(p, pf, (x - mu) / sd) for p, x in items]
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


def pick_slot(platform, posts, rng):
    slots = CFG["publishing"]["slots"][platform]
    st = arms(posts, lambda p, pf: p["channels"][pf]["slot"], platform)
    return choose(slots, st, rng, {slots[0]: 1.3})[0]


def rng_for(seed):
    return np.random.default_rng(abs(hash_int(seed)))


def hash_int(s):
    import hashlib
    return int.from_bytes(hashlib.sha256(s.encode()).digest()[:6], "big")
