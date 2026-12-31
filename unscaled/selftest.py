"""Two rehearsals that never publish anything publicly.
dry-run: the complete daily cycle with real trends, rendering and checks against simulated services.
check:   the real accounts: drafts in Buffer, plus one PRIVATE YouTube upload as proof of delivery."""
import io
import json
import os
import time
import urllib.parse
from datetime import timedelta

from . import __main__ as app
from . import config, formats, publish, quality, render, store, youtube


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
        elif q == publish.Q_LIMITS:
            d = {"dailyPostingLimits": [{"channelId": c, "limit": 25} for c in v["ch"]]}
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


class SimulatedYouTube:
    """Google's token, channel, playlist, video and upload endpoints."""
    def __init__(self, handle=None):
        self.videos, self.lose_reply, self.meta = {}, False, None
        self.handle = handle or "@" + config.CFG["brand"]["handle"]

    def __call__(self, req, timeout=0):
        u, d, headers = req.full_url, {}, {}
        if u == youtube.TOKEN:
            d = {"access_token": "simulated"}
        elif u == youtube.UPLOAD:
            self.meta, headers = json.loads(req.data), {"Location": "https://upload.invalid/session"}
        elif u.startswith("https://upload.invalid"):
            vid = f"v{len(self.videos)}"
            self.videos[vid] = {"id": vid, "snippet": self.meta["snippet"], "statistics": {"viewCount": "0"},
                                "status": {**self.meta["status"], "uploadStatus": "processed"}}
            if self.lose_reply:
                raise ConnectionError("connection lost after send")
            d = {"id": vid}
        elif "/channels?" in u:
            d = {"items": [{"id": "UC", "snippet": {"title": "simulated", "customUrl": self.handle},
                            "contentDetails": {"relatedPlaylists": {"uploads": "UU"}}, "statistics": {"subscriberCount": "0"}}]}
        elif "/playlistItems?" in u:
            d = {"items": [{"contentDetails": {"videoId": v}} for v in self.videos]}
        elif "/videos?" in u:
            ids = urllib.parse.parse_qs(urllib.parse.urlparse(u).query)["id"][0].split(",")
            d = {"items": [self.videos[i] for i in ids if i in self.videos]}
        r = io.BytesIO(json.dumps(d).encode())
        r.headers = headers
        return r


def dry_run():
    """Run twice: the second run must not add anything."""
    if config.STATE == config.ROOT / "state":
        config.STATE = config.OUT / "dry-run-state"
    if (config.STATE / "posts.json").exists():
        raise SystemExit("dry-run state already exists; remove it first")
    sim, yt = SimulatedBuffer(), SimulatedYouTube()
    for k in youtube.SECRETS:
        os.environ[k] = "simulated"
    publish.Hub.from_env = classmethod(lambda cls: cls([publish.Buffer("simulated", sim), youtube.YouTube(yt)]))
    count = lambda: len(sim.posts) + len(yt.videos)
    os.environ["BUFFER_API_KEY"] = "simulated"
    os.environ.pop("PUBLISH_PAUSED", None)
    config.CFG["publishing"]["live"] = list(publish.PLATFORMS)
    app.dashboard.ROOT = config.OUT
    code = app.run()
    n, days = count(), {p["dueAt"][:10] for p in sim.posts}
    code |= app.run()
    ok = code == 0 and n and count() == n and n == len(days) * len(publish.PLATFORMS)
    print(f"DRY RUN {'OK' if ok else 'FAILED'}: {n} simulated posts on {len(days)} days, repeated run added {count() - n}")
    return 0 if ok else 1


def check(hub=None, wait=time.sleep):
    """Integration test against the real accounts. Nothing becomes public."""
    hub = hub or publish.Hub.from_env()
    if not hub.clients:
        print("CHECK SKIPPED: neither BUFFER_API_KEY nor the YouTube secrets are set")
        return 1
    chans = hub.connect()
    for e in hub.errors:
        print("CONNECTION FAILED:", e)
    story = formats.half_world("SP.POP.TOTL")
    out = config.OUT / "check"
    if chans:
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
        client, v = hub.route[pf], quality.adapt(story, pf)
        v["title"], v["text"] = "Integration test", f"Integration test {store.iso(store.now())}\n{v['text']}"
        try:
            if pf == "youtube":
                pid = client.insert(out / "video.mp4", v)
                for _ in range(20):
                    wait(15)
                    d = client.details(pid)
                    if d and d["processed"]:
                        break
                if not d or not d["processed"] or d["privacy"] != "private":
                    raise publish.PublishError("private video was not processed")
                if client.find(v["text"]) != pid:
                    raise publish.PublishError("duplicate protection does not see the uploaded video")
                print(f"{pf}: OK, private video processed by YouTube, duplicate protection works")
            else:
                inp = client.payload(pf, c["id"], client.upload(out / "video.mp4"), v, store.now() + timedelta(days=30))
                inp["saveToDraft"] = True
                pid = client.submit(inp)
                if client.details(pid)["status"] != "draft":
                    raise publish.PublishError("post is not a draft")
                client.delete(pid)
                print(f"{pf}: OK, upload and draft accepted (delivery itself has no private mode and is unproven)")
            passed.append(pf)
        except publish.PublishError as e:
            print(f"{pf}: FAILED ({e})")
    print("CHECK RESULT: passed =", passed)
    return 0 if passed and len(passed) == len(chans) and not hub.errors else 1
