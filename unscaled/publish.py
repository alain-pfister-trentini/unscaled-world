"""Publishing through Buffer's official GraphQL API (free plan: 3 channels, 10 scheduled posts each).
Buffer is an approved partner of TikTok, YouTube and Meta, so no platform restriction is bypassed."""
import base64
import json
import os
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
Q_POSTS = """query Posts($org: OrganizationId!, $ch: [ChannelId!], $st: [PostStatus!], $after: String) {
  posts(first: 50, after: $after, input: {organizationId: $org, filter: {channelIds: $ch, status: $st}}) {
    edges { node { id channelId text status dueAt sentAt externalLink error { message } } }
    pageInfo { endCursor hasNextPage } } }"""
Q_METRICS = """query Metrics($id: PostId!) {
  post(input: {id: $id}) { id status sentAt externalLink error { message } metricsUpdatedAt metrics { type value } } }"""
M_CREATE = """mutation Create($input: CreatePostInput!) {
  createPost(input: $input) { __typename ... on PostActionSuccess { post { id status dueAt } } ... on MutationError { message } } }"""


M_DELETE = """mutation Delete($id: PostId!) {
  deletePost(input: {id: $id}) { __typename ... on MutationError { message } } }"""


class PublishError(Exception):
    pass


class RateLimited(PublishError):
    pass


def enabled():
    """Key present, at least one platform released in config.toml, and no owner pause."""
    return bool(os.environ.get("BUFFER_API_KEY")) and bool(CFG["publishing"]["live"]) and not paused()


def paused():
    return os.environ.get("PUBLISH_PAUSED", "").lower() not in ("", "false", "0")


class Buffer:
    def __init__(self, key, opener=urllib.request.urlopen):
        self._auth = {"Authorization": f"Bearer {key}", "User-Agent": UA}
        self._open = opener
        self.org = None

    def gql(self, query, variables=None, tries=3):
        """Only for calls that are safe to repeat; create_post passes tries=1."""
        body = json.dumps({"query": query, "variables": variables or {}}).encode()
        for i in range(tries):
            req = urllib.request.Request(API, body, {**self._auth, "Content-Type": "application/json"})
            try:
                with self._open(req, timeout=60) as r:
                    res = json.loads(r.read())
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

    def posts(self, channel_ids, statuses):
        after, out = None, []
        for _ in range(4):
            d = self.gql(Q_POSTS, {"org": self.org, "ch": channel_ids, "st": statuses, "after": after})["posts"]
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


def youtube_subscribers(channel_id):
    """Optional: free YouTube Data API key. Returns None when not configured or hidden."""
    key = os.environ.get("YOUTUBE_API_KEY")
    if not key or not channel_id:
        return None
    req = urllib.request.Request(
        f"https://www.googleapis.com/youtube/v3/channels?part=statistics&id={channel_id}", headers={"X-Goog-Api-Key": key})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            items = json.loads(r.read()).get("items", [])
        return int(items[0]["statistics"]["subscriberCount"]) if items else None
    except (urllib.error.URLError, KeyError, TimeoutError):
        return None
