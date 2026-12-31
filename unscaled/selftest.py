"""Two rehearsals that never publish anything publicly.
dry-run: the complete daily cycle with real trends, rendering and checks against a simulated Buffer.
check:   the real Buffer account: drafts on every channel, plus one PRIVATE YouTube upload as proof of delivery."""
import io
import json
import os
import time
from datetime import timedelta

from . import __main__ as app
from . import config, formats, publish, quality, render, store


class SimulatedBuffer:
    """Replaces the network layer and remembers posts like the real service."""
    def __init__(self, disconnected=()):
        self.posts, self.uploads, self.lose_reply, self.disconnected = [], 0, False, disconnected

    def __call__(self, req, timeout=0):
        if req.full_url.startswith(publish.UPLOADS):
            self.uploads += 1
            return io.BytesIO(json.dumps({"id": f"asset{self.uploads}", "status": "ready"}).encode())
        b = json.loads(req.data)
        q, v = b["query"], b["variables"]
        if q == publish.Q_ACCOUNT:
            d = {"account": {"organizations": [{"id": "o", "name": "simulated"}]}}
        elif q == publish.Q_CHANNELS:
            d = {"channels": [{"id": pf, "service": pf, "name": pf, "serviceId": None, "isDisconnected": pf in self.disconnected,
                               "isLocked": False, "isQueuePaused": False, "externalLink": None} for pf in publish.PLATFORMS]}
        elif q == publish.Q_POSTS:
            d = {"posts": {"edges": [{"node": p} for p in self.posts if p["channelId"] in v["ch"]],
                           "pageInfo": {"hasNextPage": False, "endCursor": None}}}
        elif q == publish.M_CREATE:
            i = v["input"]
            self.posts.append({"id": f"p{len(self.posts)}", "channelId": i["channelId"], "text": i["text"],
                               "dueAt": i.get("dueAt"), "status": "draft" if i.get("saveToDraft") else "scheduled"})
            if self.lose_reply:
                raise ConnectionError("connection lost after send")
            d = {"createPost": {"__typename": "PostActionSuccess", "post": {"id": self.posts[-1]["id"]}}}
        elif q == publish.M_DELETE:
            self.posts = [p for p in self.posts if p["id"] != v["id"]]
            d = {"deletePost": {"__typename": "DeletePostSuccess"}}
        else:
            d = {"post": {"status": "sent", "externalLink": "https://example.invalid/post", "error": None,
                          "metricsUpdatedAt": None, "metrics": [{"type": "views", "value": 0}]}}
        return io.BytesIO(json.dumps({"data": d}).encode())


def dry_run():
    """Run twice: the second run must not add anything."""
    if config.STATE == config.ROOT / "state":
        config.STATE = config.OUT / "dry-run-state"
    if (config.STATE / "posts.json").exists():
        raise SystemExit("dry-run state already exists; remove it first")
    sim, real = SimulatedBuffer(), publish.Buffer
    publish.Buffer = lambda key: real("simulated", sim)
    os.environ["BUFFER_API_KEY"] = "simulated"
    os.environ.pop("PUBLISH_PAUSED", None)
    config.CFG["publishing"]["live"] = list(publish.PLATFORMS)
    app.dashboard.ROOT = config.OUT
    code = app.run()
    n, days = len(sim.posts), {p["dueAt"][:10] for p in sim.posts}
    code |= app.run()
    ok = code == 0 and n and len(sim.posts) == n and n == len(days) * len(publish.PLATFORMS)
    print(f"DRY RUN {'OK' if ok else 'FAILED'}: {n} simulated posts on {len(days)} days, repeated run added {len(sim.posts) - n}")
    return 0 if ok else 1


def check(client=publish.Buffer, wait=time.sleep):
    """Integration test against the real account. Nothing becomes public."""
    key = os.environ.get("BUFFER_API_KEY")
    if not key:
        print("CHECK SKIPPED: secret BUFFER_API_KEY is not set")
        return 1
    buf = client(key)
    chans = buf.connect()
    story = formats.half_world("SP.POP.TOTL")
    out = config.OUT / "check"
    render.render(story.beats, out, 1)
    errs = quality.check_story(story) + quality.check_video(out / "video.mp4")
    if errs:
        print("CHECK FAILED: test video", errs)
        return 1
    passed = []
    for pf in publish.PLATFORMS:
        c = chans.get(pf)
        if not c or app.problem(c):
            print(f"{pf}: NOT READY ({app.problem(c) if c else 'not connected'})")
            continue
        pid = None
        try:
            v = quality.adapt(story, pf)
            v["title"], v["text"] = "Integration test", f"Integration test {store.iso(store.now())}\n{v['text']}"
            inp = buf.payload(pf, c["id"], buf.upload(out / "video.mp4"), v, store.now() + timedelta(days=30))
            if pf == "youtube":
                inp["metadata"]["youtube"].update(privacy="private", notifySubscribers=False)
                inp["mode"] = "shareNow"
                del inp["dueAt"]
                pid = buf.submit(inp)
                for _ in range(20):
                    wait(15)
                    d = buf.details(pid)
                    if d["status"] in ("sent", "error"):
                        break
                if d["status"] != "sent":
                    raise publish.PublishError(f"status {d['status']}: {(d['error'] or {}).get('message', 'timeout')}")
                print(f"{pf}: OK, private upload confirmed by the platform")
            else:
                inp["saveToDraft"] = True
                pid = buf.submit(inp)
                if buf.details(pid)["status"] != "draft":
                    raise publish.PublishError("post is not a draft")
                print(f"{pf}: OK, upload and draft accepted (delivery itself has no private mode and is unproven)")
                buf.delete(pid)
            passed.append(pf)
        except publish.PublishError as e:
            print(f"{pf}: FAILED ({e})")
    print("CHECK RESULT: passed =", passed)
    return 0 if passed and len(passed) == len(chans) else 1
