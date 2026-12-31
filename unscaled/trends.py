"""Trend intelligence: which countries are people curious about right now, and which must be left alone.
Interest: Wikimedia pageviews and Google Trends RSS. Vetting: GDACS, UN News, Wikipedia "In the news"."""
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import timedelta

import numpy as np

from . import data, store
from .formats import SENSITIVE, name
from .net import fetch, fetch_json

BAD = re.compile(r"\b(war|wars|kill\w*|dead|deaths?|dies|died|attack\w*|bomb\w*|shoot\w*|missile\w*|strikes?|crash\w*|"
                 r"earthquake|flood\w*|cyclone|hurricane|typhoon|tsunami|wildfires?|landslide|massacre|coup|terror\w*|"
                 r"hostage\w*|invasion|famine|outbreak|epidemic|protest\w*|disaster|collaps\w*|sink\w*|injur\w*)\b", re.I)
ARTICLE = {"Georgia": "Georgia_(country)", "Congo": "Republic_of_the_Congo",
           "DR Congo": "Democratic_Republic_of_the_Congo", "Ireland": "Republic_of_Ireland",
           "Gambia": "The_Gambia", "Bahamas": "The_Bahamas"}
PV = "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/{}/daily/{}/{}"


def pageviews(codes, end, cache):
    """{code: [daily views]}, one request at a time. Stops at the first refusal and keeps cached values."""
    a, z = (end - timedelta(days=16)).strftime("%Y%m%d"), end.strftime("%Y%m%d")
    oldest_first = sorted(codes, key=lambda c: cache.get(c, {}).get("day", ""))
    for c in oldest_first[:35]:  # the whole set is refreshed about every three days
        if cache.get(c, {}).get("day") == z:
            continue
        art = ARTICLE.get(name(c), name(c).replace(" ", "_"))
        try:
            v = [i["views"] for i in fetch_json(PV.format(urllib.parse.quote(art, safe=""), a, z), tries=1)["items"]]
        except Exception as e:
            if getattr(e, "code", 0) == 404:
                continue
            store.log("trend_source_limited", source="pageviews", error=str(e)[:80])
            break
        if len(v) > 10:
            cache[c] = {"day": z, "views": v}
        time.sleep(.3)
    return cache


def population(code):
    years = data.series("SP.POP.TOTL").get(code, {})
    return years[max(years)] if years else 0


def signals(cache, end):
    """({code: usual daily views}, {code: growth}). Popularity changes slowly, so measurements up to 90 days old
    still count when Wikimedia refuses requests. Growth is only taken from data of the last 5 days."""
    day = lambda n: (end - timedelta(days=n)).strftime("%Y%m%d")
    usual = {c: float(np.median(x["views"])) for c, x in cache.items() if x["day"] >= day(90)}
    growth = {c: float(np.mean(x["views"][-3:]) / max(np.median(x["views"][:-3]), 1))
              for c, x in cache.items() if x["day"] >= day(5)}
    return usual, growth


def _items(xml, *tags):
    for it in ET.fromstring(xml).iter("item"):
        yield {t: " | ".join(e.text or "" for e in it.iter() if e.tag.split("}")[-1] == t) for t in tags}


def _gdacs():
    """Disaster alerts by the EU and UN. Green alerts have no humanitarian impact;
    droughts are skipped because they flag half a continent for months."""
    return [f"disaster: {i['country']} {i['title']}" for i in _items(fetch("https://www.gdacs.org/xml/rss.xml"), "country", "title", "alertlevel", "eventtype")
            if "DR" not in i["eventtype"] and ("Orange" in i["alertlevel"] or "Red" in i["alertlevel"])]


def _un_news():
    return [f"{i['title']} | {i['description']}" for i in
            _items(fetch("https://news.un.org/feed/subscribe/en/news/all/rss.xml"), "title", "description")]


def _wikipedia_news():
    raw = fetch("https://en.wikipedia.org/w/index.php?title=Template:In_the_news&action=raw").decode()
    raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    return [re.sub(r"[\[\]|']+", " ", ln).strip("* ") for ln in raw.splitlines() if ln.startswith("*")]


VETTING = {"gdacs": _gdacs, "un_news": _un_news, "wikipedia_news": _wikipedia_news}


def headlines():
    """[(source, text)]. Raises unless two of the three vetting sources answer."""
    out, ok = [], 0
    for src, f in VETTING.items():
        try:
            out += [(src, t) for t in f()]
            ok += 1
        except Exception as e:
            store.log("trend_source_limited", source=src, error=str(e)[:80])
    if ok < 2:
        raise RuntimeError("too few news sources reachable")
    for g in ("US", "GB"):
        try:
            xml = fetch(f"https://trends.google.com/trending/rss?geo={g}")
            out += [(f"google_trends_{g}", f"{i['title']} | {i['news_item_title']}") for i in _items(xml, "title", "news_item_title")]
        except Exception as e:
            store.log("trend_source_limited", source=f"google_trends_{g}", error=str(e)[:80])
    return out


def collect(codes):
    end = store.now() - timedelta(days=2)
    old = store.load("trends", {})
    cache = old.get("pageviews", {})
    usual, growth = signals(pageviews(codes, end, cache), end)
    news, vetted = None, old.get("news_at")  # headlines are never stored, only the resulting flags
    try:
        news, vetted = headlines(), store.iso(store.now())
    except RuntimeError as e:
        store.log("trend_source_limited", source="news", error=str(e)[:120])
    # Without news from the last 36 hours nobody can tell whether a country is in the middle of a tragedy.
    checked = bool(vetted) and (store.now() - store.parse(vetted)).total_seconds() < 36 * 3600
    res = {}
    if len(usual) < 20:  # no usable measurements: population is a rough stand-in for how well known a country is
        store.log("trend_fallback", source="population")
        usual = {c: p for c in codes if (p := population(c))}
    base = sorted(usual.values())
    for c in codes:
        pop = float(np.searchsorted(base, usual[c]) / len(base)) if c in usual else 0.3
        vel = growth.get(c, 1.0)
        pat = re.compile(rf"\b{re.escape(name(c))}\b")
        if news is None:  # reuse the last verdict; unknown countries count as unsafe
            last = old.get("countries", {}).get(c, {})
            hits, veto = last.get("in_news", 0), last.get("veto", True)
        else:
            found = [t for _, t in news if pat.search(t)]
            hits, veto = len(found), any(BAD.search(t) for t in found)
        # A large spike without a harmless headline explaining it is treated as unsafe.
        if vel > 2.5 and not hits:
            veto = True
        if not checked:
            veto = True
        res[c] = {"popularity": round(pop, 3), "velocity": round(vel, 3), "in_news": hits, "veto": veto}
    out = {"at": store.iso(store.now()), "countries": res, "news_at": vetted, "pageviews": cache,
           "news_checked": checked}
    store.save("trends", out)
    return out


def allowed(code, trends):
    return code not in SENSITIVE and not trends["countries"].get(code, {}).get("veto", False)
