"""Publishing. TikTok and Instagram go through Buffer's official GraphQL API (free plan: 10 scheduled posts per channel),
YouTube through Google's own API (youtube.py). No platform restriction is bypassed."""
import base64
import json
import os
import re
import time
import urllib.error
import urllib.request

from . import store
from .config import CFG, UA

API, UPLOADS = "https://api.buffer.com", "https://uploads.buffer.com/uploads"
PLATFORMS = ("tiktok", "instagram", "youtube")

Q_ACCOUNT = "query Account { account { organizations { id name } } }"
Q_CHANNELS = """query Channels($org: OrganizationId!) {
  channels(input: {organizationId: $org}) { id service name serviceId isDisconnected isLocked isQueuePaused externalLink } }"""
Q_POSTS = """query Posts($org: OrganizationId!, $ch: [ChannelId!], $st: [PostStatus!], $after: String, $due: DateTimeComparator) {
  posts(first: 50, after: $after, input: {organizationId: $org, sort: [{field: dueAt, direction: desc}],
                                          filter: {channelIds: $ch, status: $st, dueAt: $due}}) {
    edges { node { id channelId text status dueAt sentAt externalLink error { message } metricsUpdatedAt metrics { type value } } }
    pageInfo { endCursor hasNextPage } } }"""
Q_METRICS = """query Metrics($id: PostId!) {
  post(input: {id: $id}) { id status sentAt externalLink error { message } metricsUpdatedAt metrics { type value } } }"""
Q_LIMITS = """query Limits($ch: [ChannelId!]!, $date: DateTime) {
  dailyPostingLimits(input: {channelIds: $ch, date: $date}) { channelId limit } }"""
M_CREATE = """mutation Create($input: CreatePostInput!) {
  createPost(input: $input) { __typename ... on PostActionSuccess { post { id status dueAt } } ... on MutationError { message } } }"""


M_DELETE = """mutation Delete($id: PostId!) {
  deletePost(input: {id: $id}) { __typename ... on MutationError { message } } }"""


class PublishError(Exception):
    pass


class RateLimited(PublishError):
    pass


def enabled():
    """Credentials present, at least one platform released in config.toml, and no owner pause."""
    from . import youtube
    return (bool(os.environ.get("BUFFER_API_KEY")) or youtube.configured()) and bool(CFG["publishing"]["live"]) and not paused()


def paused():
    return os.environ.get("PUBLISH_PAUSED", "").lower() not in ("", "false", "0")


class Buffer:
    def __init__(self, key, opener=urllib.request.urlopen):
        self._auth = {"Authorization": f"Bearer {key}", "User-Agent": UA}
        self._open = opener
        self.org, self._assets, self.left = None, {}, {}  # left: requests remaining, as reported by Buffer

    def gql(self, query, variables=None, tries=3):
        """Only for calls that are safe to repeat; create_post passes tries=1."""
        body = json.dumps({"query": query, "variables": variables or {}}).encode()
        for i in range(tries):
            req = urllib.request.Request(API, body, {**self._auth, "Content-Type": "application/json"})
            try:
                with self._open(req, timeout=60) as r:
                    res = json.loads(r.read())
                    if h := getattr(r, "headers", None):
                        self.left.update({k: int(n) for k, n in re.findall(r'"(\w+)";\s*r=(-?\d+)', ", ".join(h.get_all("RateLimit") or []))})
                break
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    raise RateLimited("Buffer rate limit reached; next run continues") from None
                if e.code < 500 or i == tries - 1:
                    raise PublishError(f"Buffer HTTP {e.code}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if i == tries - 1:
                    raise PublishError(f"Buffer unreachable: {type(e).__name__}") from None
            time.sleep(3 * (i + 1))
        if res.get("errors"):
            raise PublishError("; ".join(e.get("message", "?") for e in res["errors"])[:300])
        return res["data"]

    def connect(self):
        orgs = self.gql(Q_ACCOUNT)["account"]["organizations"]
        want = os.environ.get("BUFFER_ORG_ID")
        orgs = [o for o in orgs if not want or o["id"] == want]
        if len(orgs) != 1:
            raise PublishError(f"expected exactly one Buffer organisation, found {len(orgs)}; set BUFFER_ORG_ID")
        self.org = orgs[0]["id"]
        out = {}
        for c in self.gql(Q_CHANNELS, {"org": self.org})["channels"]:
            if c["service"] in PLATFORMS:
                if c["service"] in out:
                    raise PublishError(f"two {c['service']} channels connected; use a Buffer account for this brand only")
                out[c["service"]] = c
        return out

    def upload(self, path):
        b64 = lambda s: base64.b64encode(s.encode()).decode()
        data = path.read_bytes()
        req = urllib.request.Request(UPLOADS, data, {
            **self._auth, "Tus-Resumable": "1.0.0", "Content-Type": "application/offset+octet-stream",
            "Upload-Metadata": f"filename {b64(path.name)},organizationId {b64(self.org)}",
            "Upload-Length": str(len(data))}, method="POST")
        try:
            with self._open(req, timeout=300) as r:
                a = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise PublishError(f"upload HTTP {e.code}") from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            raise PublishError(f"upload failed: {type(e).__name__}") from None
        if a.get("status") != "ready":
            raise PublishError(f"asset not ready: {a.get('status')}")
        return a["id"]

    def posts(self, channel_ids, statuses, since=None):
        after, out, due = None, [], {"start": store.iso(since)} if since else None
        for _ in range(6):
            d = self.gql(Q_POSTS, {"org": self.org, "ch": channel_ids, "st": statuses, "after": after, "due": due})["posts"]
            out += [e["node"] for e in d["edges"]]
            if not d["pageInfo"]["hasNextPage"]:
                break
            after = d["pageInfo"]["endCursor"]
        return out

    def find(self, channel_id, text):
        """Duplicate protection: does this exact post already exist on the channel?"""
        norm = lambda s: " ".join((s or "").split())
        for p in self.posts([channel_id], ["scheduled", "sending", "sent"]):
            if norm(p["text"]) == norm(text):
                return p["id"]
        return None

    def payload(self, platform, channel_id, asset_id, variant, due):
        meta = {
            "tiktok": {"tiktok": {"isAiGenerated": True}},  # titles exist only for photo posts
            "instagram": {"instagram": {"type": "reel", "shouldShareToFeed": True, "isAiGenerated": True}},
            "youtube": {"youtube": {"title": variant["title"], "categoryId": "27", "privacy": "public",
                                    "madeForKids": False, "isAiGenerated": True, "type": "short"}},
        }[platform]
        video = {"id": asset_id}
        if platform != "youtube":
            video["metadata"] = {"thumbnailOffset": 1200}
        return {"channelId": channel_id, "text": variant["text"], "schedulingType": "automatic", "mode": "customScheduled",
               "dueAt": store.iso(due), "assets": [{"video": video}], "metadata": meta, "needsApproval": False}

    def scheduled_days(self, channel_ids):
        """One entry per waiting post, so the length is the used queue."""
        return [p["dueAt"][:10] for p in self.posts(channel_ids, ["scheduled", "sending"]) if p["dueAt"]]

    def capacity(self, channel_id, waiting, day):
        """How many more posts fit into the queue. The network's own daily limit is respected as well."""
        limits = self.gql(Q_LIMITS, {"ch": [channel_id], "date": day + "T12:00:00Z"})["dailyPostingLimits"]
        per_day = next((x["limit"] for x in limits if x["channelId"] == channel_id), None)
        return max(CFG["publishing"]["queue_limit"] - len(waiting), 0), per_day

    def batch(self, channel_ids, since):
        """Status and metrics of all recent posts in very few requests: {post id: details}."""
        return {p["id"]: p for p in self.posts(channel_ids, ["scheduled", "sending", "sent", "error"], since)}

    def publish(self, platform, channel_id, path, variant, due):
        if path not in self._assets:
            self._assets[path] = self.upload(path)
        return self.create(platform, channel_id, self._assets[path], variant, due)

    def create(self, platform, channel_id, asset_id, variant, due):
        inp = self.payload(platform, channel_id, asset_id, variant, due)
        existing = self.find(channel_id, variant["text"])
        if existing:
            return existing
        try:
            return self.submit(inp)
        except RateLimited:
            raise
        except PublishError:
            time.sleep(5)  # outcome unknown: look before giving up, never blindly retry
            existing = self.find(channel_id, variant["text"])
            if existing:
                return existing
            raise

    def submit(self, inp):
        res = self.gql(M_CREATE, {"input": inp}, tries=1)["createPost"]
        if "post" not in res:
            raise PublishError(f"rejected by Buffer: {res.get('message', res['__typename'])}")
        return res["post"]["id"]

    def delete(self, post_id):
        res = self.gql(M_DELETE, {"id": post_id}, tries=1)["deletePost"]
        if "message" in res:
            raise PublishError(f"delete failed: {res['message']}")

    def details(self, post_id):
        return self.gql(Q_METRICS, {"id": post_id})["post"]


class Hub:
    """One front for all services: YouTube directly through Google, everything else through Buffer.
    A service that is down is reported and does not stop the others."""
    def __init__(self, clients):
        self.clients, self.route, self.errors = clients, {}, []

    @classmethod
    def from_env(cls):
        from . import youtube
        clients = [Buffer(os.environ["BUFFER_API_KEY"])] if os.environ.get("BUFFER_API_KEY") else []
        return cls(clients + ([youtube.YouTube()] if youtube.configured() else []))

    def connect(self):
        chans = {}
        for c in self.clients:
            try:
                found = c.connect()
            except PublishError as e:
                self.errors.append(str(e))
                continue
            if isinstance(c, Buffer):  # Buffer's free plan refuses automatic YouTube posts
                found.pop("youtube", None)
            chans.update(found)
            self.route.update({pf: c for pf in found})
        return chans

    def scheduled_days(self, ready):
        return {pf: self.route[pf].scheduled_days([c["id"]]) for pf, c in ready.items()}

    def capacity(self, ready, waiting, day):
        return {pf: self.route[pf].capacity(c["id"], waiting[pf], day) for pf, c in ready.items()}

    def batch(self, chans, since):
        """Buffer posts by id. Services without a bulk query are asked post by post."""
        out = {}
        for c in self.clients:
            ids = [chans[pf]["id"] for pf, r in self.route.items() if r is c]
            if hasattr(c, "batch") and ids:
                out.update(c.batch(ids, since))
        return out

    def limits(self):
        return next((c.left for c in self.clients if isinstance(c, Buffer)), {})

    def publish(self, pf, *args):
        return self.route[pf].publish(pf, *args)

    def details(self, pf, post_id):
        return self.route[pf].details(post_id)
