"""python -m unscaled run | dry-run | check | preview [format] | dashboard"""
import argparse
import os
import sys
import time
import urllib.parse
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import adaptive, config, cost, dashboard, growth, ideas, publish, quality, render, store, trends
from .net import fetch_json


def produce(posts, tr, seed, focus=None):
    """Create one video that passes the gate; rejected ideas are logged and replaced."""
    rejected = []
    for attempt in range(3):
        story = ideas.next_story(posts + rejected, tr, f"{seed}:{attempt}", focus)
        errs = quality.check_story(story)
        out = config.OUT / f"{seed}-{story.format}"
        if not errs:
            t0 = time.time()
            dur = render.render(story.beats, out, growth.hash_int(story.key) % 2**31)
            errs = quality.check_video(out / "video.mp4")
            store.log("rendered", key=story.key, seconds=round(dur, 1), took=round(time.time() - t0, 1))
        if not errs:
            return story, out, dur
        store.log("quality_rejected", key=story.key, errors=errs)
        rejected.append({"key": story.key, "format": story.format, "hook": story.hook, "countries": [], "channels": {}})
    raise RuntimeError("three ideas in a row failed the quality gate")


def clean(metrics, pf, duration):
    """One vocabulary for all platforms. Buffer writes 0 for values the network left out, so its zeros mean unknown."""
    m = {x["type"]: x["value"] for x in metrics}
    if pf != "youtube":
        m = {{"reactions": "likes"}.get(k, k): v for k, v in m.items() if v}
        if "averageTimeWatched" in m and duration:
            m["avgViewPercentage"] = round(100 * m["averageTimeWatched"] / duration, 1)
    if not m.get("avgViewPercentage"):  # nobody watches 0 %: the platform has not calculated it yet
        m.pop("avgViewPercentage", None)
    return m


def is_public(pf, ch):
    """Proof beyond 'the service says sent': YouTube's own privacy status, TikTok's public embed, or counted views."""
    if ch["status"] != "sent":
        return False
    if pf == "youtube" or (ch.get("metrics") or {}).get("views"):
        return True
    if pf == "tiktok" and "tiktok.com/" in (ch.get("url") or ""):
        try:
            return bool(fetch_json("https://www.tiktok.com/oembed?url=" + urllib.parse.quote(ch["url"], safe=""), tries=1).get("author_url"))
        except Exception:
            return False
    return False


def sync(hub, posts, chans=None):
    """Refresh status and metrics. Values at 24, 48, 72 hours and 7 days are kept for fair comparison."""
    now, left = store.now(), hub.limits().get("30d")
    if left is not None and left < 200:
        store.log("metrics_skipped", reason="Buffer requests of the month nearly used", left=left)
        return
    bulk = hub.batch(chans, now - timedelta(days=36)) if chans else {}
    for p in posts:
        for pf, ch in p["channels"].items():
            age = (now - store.parse(ch["due"])).total_seconds() / 86400
            if age < 0 or age > 35 or ch["status"] == "failed":
                continue
            if ch["id"] not in bulk and age > 9 and ch.get("synced") and (now - store.parse(ch["synced"])).days < 5:
                continue
            if pf not in hub.route:  # service unreachable or not connected: keep the last known values
                continue
            d = bulk.get(ch["id"]) or hub.details(pf, ch["id"])
            if d is None:
                ch["status"], ch["error"] = "error", "post no longer exists"
                continue
            ch.update(status=d["status"], url=d["externalLink"], synced=store.iso(now))
            if d["error"]:
                ch["error"] = d["error"]["message"][:200]
            if d["metrics"] and d["metricsUpdatedAt"]:  # without a refresh date zeros only mean "not collected yet"
                if m := clean(d["metrics"], pf, p.get("duration")):
                    ch["metrics"] = m
                    hours = (store.parse(d["metricsUpdatedAt"]) - store.parse(ch["due"])).total_seconds() / 3600
                    for h in (24, 48, 72, 168):  # a value read much too late would not be comparable
                        if h <= hours < h + 30 and str(h) not in ch.setdefault("snaps", {}):
                            ch["snaps"][str(h)] = {**m, "hours": round(hours)}
            if not ch.get("public") and is_public(pf, ch):
                ch["public"] = store.iso(now)
    store.save("posts", posts)


def problem(c):
    return ("Verbindung abgelaufen, in Buffer neu verbinden" if c["isDisconnected"] else
            "Kanal in Buffer gesperrt" if c["isLocked"] else "Warteschlange in Buffer pausiert" if c["isQueuePaused"] else "")


def tripped(posts, pf):
    """Circuit breaker: repeated platform errors pause that platform until they are a week old."""
    since = store.now() - timedelta(days=7)
    bad = [1 for p in posts if (ch := p["channels"].get(pf)) and ch["status"] == "error" and store.parse(ch["due"]) > since]
    return len(bad) >= config.CFG["publishing"]["max_errors_week"]


def run():
    t0, errors = time.time(), []
    st = store.load("status", {})
    st.update(last_run=store.iso(store.now()), paused=publish.paused())
    st.pop("connected", None)
    posts = store.load("posts", [])
    try:
        if not cost.runtime_ok():
            st["result"] = "pausiert: Rechenzeit-Limit des Monats erreicht"
        elif not publish.enabled():
            st.update(result="wartet auf Freischaltung")
        else:
            cycle(st, posts, errors)
            st["result"] = "Fehler" if errors else "ok"
    except publish.RateLimited as e:
        st["result"] = str(e)
    except Exception as e:
        errors.append(f"{type(e).__name__}: {e}"[:300])
        st["result"] = "Fehler"
    st["errors"] = errors
    store.save("status", st)
    if (minutes := (time.time() - t0) / 60) > .05:
        cost.add_runtime(minutes + 2)  # plus checkout and installation
    for e in errors:
        store.log("error", message=e)
    dashboard.build()
    dashboard.report()
    return 1 if errors else 0


def cycle(st, posts, errors):
    hub = publish.Hub.from_env()
    chans = hub.connect()
    errors += hub.errors
    st["channels"] = {pf: {"name": c["name"], "problem": problem(c)} for pf, c in chans.items()}
    st["followers"] = {pf: c["followers"] for pf, c in chans.items() if c.get("followers") is not None}
    if st["followers"]:
        hist = store.load("followers", {})
        hist[store.now().strftime("%Y-%m-%d")] = st["followers"]
        store.save("followers", hist)
    sync(hub, posts, chans)
    for pf, c in st["channels"].items():
        if not c["problem"] and tripped(posts, pf):
            c["problem"] = "nach mehreren Fehlern automatisch pausiert"
    live = [pf for pf in publish.PLATFORMS if pf in chans and pf in config.CFG["publishing"]["live"]]
    ready = {pf: chans[pf] for pf in live if not st["channels"][pf]["problem"]}
    ad = adaptive.load()
    adaptive.decide(ad, posts, {pf: st["channels"][pf]["problem"] for pf in live})
    store.save("adaptive", ad)
    if not ready:
        raise publish.PublishError("no released and working channel")
    try:
        fill(hub, ad, posts, ready, st, errors)
    finally:
        store.save("adaptive", ad)
        st["limits"] = hub.limits()


def fill(hub, ad, posts, ready, st, errors):
    """Produce and schedule what the plan still lacks. The services are asked as well: if saving our state ever
    failed, days are still not filled twice. Nothing is rendered that would not fit into the queue."""
    waiting = hub.scheduled_days(ready)
    last = (store.now() + timedelta(days=config.CFG["publishing"]["queue_days"])).strftime("%Y-%m-%d")
    room = hub.capacity(ready, waiting, last)
    st["queue"] = {pf: {"waiting": len(waiting[pf]), "free": room[pf][0], "per_day": room[pf][1]} for pf in ready}
    todo = gaps(ad, posts, ready, waiting, room)
    if not todo:
        return
    tr = trends.collect(ideas.KNOWN)
    for day, platforms in todo:
        made = produce(posts, tr, f"{day}-{sum(p['day'] == day for p in posts)}")
        schedule(hub, ad, posts, ready, day, platforms, made, errors)
        for pf in platforms:
            st["queue"][pf]["waiting"] += 1
            st["queue"][pf]["free"] -= 1
    if topic := adaptive.trend_topic(ad, posts, tr, ready):
        country, day = topic[0], store.now().strftime("%Y-%m-%d")
        pfs = [pf for pf in topic[1] if st["queue"][pf]["free"] > 0 and free_slot(ad, posts, pf, day)
               and sum(p["day"] == day and pf in p["channels"] for p in posts) < min(config.CFG["adaptive"]["max_per_day"], room[pf][1] or 99)]
        if pfs:
            try:
                made = produce(posts, tr, f"{day}-trend", focus=country)
            except RuntimeError as e:
                store.log("trend_skipped", country=country, reason=str(e))
                return
            store.log("trend_slot", country=country, platforms=",".join(pfs))
            schedule(hub, ad, posts, ready, day, pfs, made, errors, trend=country)


def slot_time(day, slot):
    return datetime.fromisoformat(f"{day}T{slot}:00").replace(tzinfo=ZoneInfo(config.CFG["publishing"]["timezone"]))


def free_slot(ad, posts, pf, day):
    """First planned time of the day that is neither used nor over."""
    used = {store.parse(p["channels"][pf]["due"]) for p in posts if p["day"] == day and pf in p["channels"]}
    soon = store.now() + timedelta(minutes=20)
    return next((t for s in adaptive.plan(ad, pf, day)["slots"] if (t := slot_time(day, s)) not in used and t > soon), None)


def schedule(hub, ad, posts, ready, day, platforms, made, errors, trend=None):
    story, out, dur = made
    post = {"key": story.key, "format": story.format, "hook": story.hook, "title": story.title, "day": day,
            "countries": story.countries, "duration": round(dur, 1), "facts": story.facts,
            "created": store.iso(store.now()), "channels": {}, "tried": [], **({"trend": trend} if trend else {})}
    posts.append(post)
    for pf in platforms:
        due = free_slot(ad, posts, pf, day)
        if not due:
            continue
        try:
            pid = hub.publish(pf, ready[pf]["id"], out / "video.mp4", quality.adapt(story, pf), due)
            post["channels"][pf] = {"id": pid, "due": store.iso(due), "status": "scheduled"}
            store.log("scheduled", platform=pf, key=story.key, due=store.iso(due))
        except publish.RateLimited:
            raise
        except publish.PublishError as e:
            post["tried"].append(pf)  # not repeated: a refused day is lost for this platform
            errors.append(str(e))
        finally:
            store.save("posts", posts)


def gaps(ad, posts, ready, waiting, room):
    """[(day, platforms)], one entry per video still to be made. Platforms that lack one on the same day share it."""
    cfg, now, out = config.CFG["publishing"], store.now(), []
    free = {pf: room[pf][0] for pf in ready}
    for k in range(cfg["queue_days"] + 1):
        day = (now + timedelta(days=k)).strftime("%Y-%m-%d")
        if k == 0 and now.hour >= 15:  # too late for today's first slot
            continue
        need = {}
        for pf in ready:
            want = min(adaptive.plan(ad, pf, day)["n"], room[pf][1] or 99)
            mine = [p for p in posts if p["day"] == day and (pf in p["channels"] or pf in p.get("tried", []))]
            extra = sum(bool(p.get("trend")) for p in mine)
            have = max(len(mine), waiting[pf].count(day)) - extra
            need[pf] = max(min(want - have, free[pf]), 0)
            if want - have > free[pf]:
                store.log("queue_full", platform=pf, day=day)  # stays open, a later run fills it
            free[pf] -= need[pf]
        out += [(day, [pf for pf in ready if need[pf] > i]) for i in range(max(need.values(), default=0))]
    return out[:cfg["max_new_per_run"]]


def preview(fmt):
    """Render locally without touching any account or the published history."""
    if fmt:
        config.CFG["formats"] = {fmt: 1.0}
    tr = trends.collect(ideas.KNOWN)
    story, out, dur = produce(store.load("posts", []), tr, f"preview-{store.now():%Y%m%d%H%M%S}-{fmt or 'auto'}")
    for pf in publish.PLATFORMS:
        v = quality.adapt(story, pf)
        (out / f"{pf}.txt").write_text(f"{v['title']}\n\n{v['text']}\n")
    print(out, f"{dur:.1f}s", *story.facts, sep="\n  ")
    return 0


if __name__ == "__main__":
    from . import selftest
    ap = argparse.ArgumentParser(prog="unscaled")
    ap.add_argument("command", choices=["run", "dry-run", "check", "preview", "dashboard"])
    ap.add_argument("format", nargs="?")
    a = ap.parse_args()
    sys.exit({"run": run, "dry-run": selftest.dry_run, "check": selftest.check, "preview": lambda: preview(a.format), "dashboard": lambda: dashboard.build() or 0}[a.command]())
