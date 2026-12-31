"""python -m unscaled run | dry-run | check | preview [format] | dashboard"""
import argparse
import os
import sys
import time
from datetime import datetime, timedelta, timezone

from . import config, cost, dashboard, growth, ideas, publish, quality, render, store, trends


def produce(posts, tr, seed):
    """Create one video that passes the gate; rejected ideas are logged and replaced."""
    rejected = []
    for attempt in range(3):
        story = ideas.next_story(posts + rejected, tr, f"{seed}:{attempt}")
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


def sync(hub, posts):
    """Refresh status and metrics. Old posts are polled less often to stay within the free API limits."""
    now = store.now()
    for p in posts:
        for pf, ch in p["channels"].items():
            age = (now - store.parse(ch["due"])).total_seconds() / 86400
            if age < 0 or age > 35 or ch["status"] == "failed":
                continue
            if age > 7 and ch.get("synced") and (now - store.parse(ch["synced"])).days < 5:
                continue
            if pf not in hub.route:  # service unreachable or not connected: keep the last known values
                continue
            d = hub.details(pf, ch["id"])
            if d is None:
                ch["status"], ch["error"] = "error", "post no longer exists"
                continue
            ch.update(status=d["status"], url=d["externalLink"], synced=store.iso(now))
            if d["error"]:
                ch["error"] = d["error"]["message"][:200]
            if d["metrics"] and d["metricsUpdatedAt"]:  # without a refresh date zeros only mean "not collected yet"
                ch["metrics"] = {m["type"]: m["value"] for m in d["metrics"]}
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
    sync(hub, posts)
    for pf, c in st["channels"].items():
        if not c["problem"] and tripped(posts, pf):
            c["problem"] = "nach mehreren Fehlern automatisch pausiert"
    ready = {pf: c for pf, c in chans.items() if not st["channels"][pf]["problem"] and pf in config.CFG["publishing"]["live"]}
    if not ready:
        raise publish.PublishError("no released and working channel")
    # The services are asked as well: if saving our state ever failed, days are still not filled twice.
    taken = hub.scheduled_days(ready)
    todo = [(day, free) for day, pfs in missing_days(posts, ready) if (free := [pf for pf in pfs if day not in taken[pf]])]
    if not todo:
        return
    tr = trends.collect(ideas.KNOWN)
    for day, platforms in todo:
        story, out, dur = produce(posts, tr, day)
        post = {"key": story.key, "format": story.format, "hook": story.hook, "title": story.title, "day": day,
                "countries": story.countries, "duration": round(dur, 1), "facts": story.facts,
                "created": store.iso(store.now()), "channels": {}}
        posts.append(post)
        for pf in platforms:
            slot = growth.pick_slot(pf, posts[:-1], growth.rng_for(f"{day}:{pf}"))
            due = datetime.fromisoformat(f"{day}T{slot}:00").replace(tzinfo=timezone.utc)
            due = max(due, store.now() + timedelta(minutes=20))
            try:
                pid = hub.publish(pf, ready[pf]["id"], out / "video.mp4", quality.adapt(story, pf), due)
                post["channels"][pf] = {"id": pid, "due": store.iso(due), "slot": slot, "status": "scheduled"}
                store.log("scheduled", platform=pf, key=story.key, due=store.iso(due))
            except publish.RateLimited:
                raise
            except publish.PublishError as e:
                errors.append(str(e))
            finally:
                store.save("posts", posts)


def missing_days(posts, ready):
    """Days in the horizon without a post. A partly failed day is not re-rendered, it just loses a channel.
    A platform that has never had a post gets its own videos for days the others already filled."""
    cfg, now = config.CFG["publishing"], store.now()
    have = {p["day"] for p in posts if p["channels"]}
    new = set(ready) - {pf for p in posts for pf in p["channels"]}
    out = []
    for k in range(cfg["queue_days"] + 1):
        day = (now + timedelta(days=k)).strftime("%Y-%m-%d")
        if k == 0 and now.hour >= 15:  # too late for today's first slot
            continue
        pfs = [pf for pf in publish.PLATFORMS if pf in (new if day in have else ready)]
        if pfs:
            out.append((day, pfs))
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
