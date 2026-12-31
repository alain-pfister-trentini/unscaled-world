"""YouTube through Google's official Data API with the brand's own OAuth client. Free, own upload quota.
Same interface as publish.Buffer. Scheduling: upload as private, YouTube makes it public at publishAt."""
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from . import store
from .config import CFG, UA
from .publish import PublishError, RateLimited

TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3/"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status"
ANALYTICS = "https://youtubeanalytics.googleapis.com/v2/reports"
SECRETS = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN")
norm = lambda s: " ".join((s or "").split())


def configured():
    return all(os.environ.get(k) for k in SECRETS)


def refresh_token():
    """The token itself, even if quotes or the whole JSON answer were pasted around it."""
    raw = os.environ["YOUTUBE_REFRESH_TOKEN"].strip()
    m = re.search(r"1//[\w-]+", raw)
    return m.group() if m else raw


def token_kind():
    """What was stored as refresh token, described without revealing any of it."""
    t = refresh_token()
    for start, kind in (("1//", "Format eines Refresh Tokens"), ("4/", "ein Authorization Code statt des Refresh Tokens"),
                        ("ya29.", "ein Access Token statt des Refresh Tokens"), ("GOCSPX-", "der Clientschlüssel statt des Refresh Tokens")):
        if t.startswith(start):
            return kind + (", aber auffällig kurz" if start == "1//" and len(t) < 60 else "")
    return "kein bekanntes Token-Format"


class YouTube:
    def __init__(self, opener=urllib.request.urlopen):
        self._open, self._token, self.uploads_list = opener, None, None

    def _call(self, url, data=None, headers=None, method=None, tries=3, timeout=60):
        """Returns (headers, body). Error texts carry Google's reason code only, never request data."""
        for i in range(tries):
            req = urllib.request.Request(url, data, {"User-Agent": UA, **(headers or {})}, method=method)
            try:
                with self._open(req, timeout=timeout) as r:
                    return r.headers, r.read()
            except urllib.error.HTTPError as e:
                detail = ""
                try:
                    res = json.loads(e.read())
                    err, detail = res["error"], str(res.get("error_description", ""))[:80]
                    reason = err if isinstance(err, str) else err.get("errors", [{}])[0].get("reason") or err.get("status", "")
                except (ValueError, KeyError, IndexError, TypeError):
                    reason = ""
                if reason == "invalid_grant":
                    raise PublishError(f"YouTube: Google lehnt YOUTUBE_REFRESH_TOKEN ab ({detail}); gespeichert ist: {token_kind()}") from None
                if reason in ("quotaExceeded", "rateLimitExceeded", "uploadLimitExceeded") or e.code == 429:
                    raise RateLimited(f"YouTube limit reached ({reason}); next run continues") from None
                if e.code < 500 or i == tries - 1:
                    raise PublishError(f"YouTube HTTP {e.code} {reason}") from None
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if i == tries - 1:
                    raise PublishError(f"YouTube unreachable: {type(e).__name__}") from None
            time.sleep(3 * (i + 1))

    def _auth(self):
        if not self._token:
            body = urllib.parse.urlencode({
                "client_id": os.environ["YOUTUBE_CLIENT_ID"].strip(), "client_secret": os.environ["YOUTUBE_CLIENT_SECRET"].strip(),
                "refresh_token": refresh_token(), "grant_type": "refresh_token"}).encode()
            self._token = json.loads(self._call(TOKEN, body)[1])["access_token"]
        return {"Authorization": f"Bearer {self._token}"}

    def get(self, what, **q):
        return json.loads(self._call(API + what + "?" + urllib.parse.urlencode(q), headers=self._auth())[1])

    def connect(self):
        items = self.get("channels", part="snippet,contentDetails,statistics", mine="true").get("items", [])
        want = "@" + CFG["brand"]["handle"]
        if len(items) != 1 or items[0]["snippet"].get("customUrl", "").lower() != want:
            # never touch, or name in the public log, a channel that is not the brand's
            raise PublishError(f"YouTube: the authorised account is not the channel {want}")
        c = items[0]
        self.uploads_list = c["contentDetails"]["relatedPlaylists"]["uploads"]
        st = c["statistics"]
        return {"youtube": {"id": c["id"], "service": "youtube", "name": c["snippet"]["title"], "serviceId": c["id"],
                            "isDisconnected": False, "isLocked": False, "isQueuePaused": False,
                            "followers": None if st.get("hiddenSubscriberCount") else int(st.get("subscriberCount", 0))}}

    def recent(self):
        """The 50 newest videos of the channel, private and scheduled ones included."""
        try:
            pl = self.get("playlistItems", part="contentDetails", playlistId=self.uploads_list, maxResults=50)
        except PublishError as e:
            if "playlistNotFound" in str(e):  # a channel without any video
                return []
            raise
        ids = [i["contentDetails"]["videoId"] for i in pl.get("items", [])]
        return self.get("videos", part="snippet,status", id=",".join(ids), maxResults=50)["items"] if ids else []

    def scheduled_days(self, channel_ids):
        return [v["status"]["publishAt"][:10] for v in self.recent() if v["status"].get("publishAt")]

    def capacity(self, channel_id, waiting, day):
        """No queue limit; the free quota of 100 uploads a day is far above max_per_day."""
        return 100, None

    def find(self, text):
        return next((v["id"] for v in self.recent() if norm(v["snippet"]["description"]) == norm(text)), None)

    def publish(self, platform, channel_id, path, variant, due):
        existing = self.find(variant["text"])
        if existing:
            return existing
        try:
            return self.insert(path, variant, due)
        except RateLimited:
            raise
        except PublishError:
            time.sleep(10)  # outcome unknown: look before giving up, never blindly retry
            existing = self.find(variant["text"])
            if existing:
                return existing
            raise

    def insert(self, path, variant, due=None):
        """Without a due date the video stays private for good."""
        status = {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}
        if due:
            status["publishAt"] = store.iso(due)
        meta = {"snippet": {"title": variant["title"], "description": variant["text"], "categoryId": "27",
                            "defaultLanguage": "en", "defaultAudioLanguage": "en"}, "status": status}
        data = path.read_bytes()
        h, _ = self._call(UPLOAD, json.dumps(meta).encode(), {
            **self._auth(), "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(len(data))}, tries=1)
        _, body = self._call(h["Location"], data, {**self._auth(), "Content-Type": "video/mp4"}, "PUT", tries=1, timeout=300)
        return json.loads(body)["id"]

    def details(self, vid):
        items = self.get("videos", part="status,statistics", id=vid)["items"]
        if not items:
            return None
        s, n = items[0]["status"], items[0].get("statistics", {})
        why = s.get("failureReason") or s.get("rejectionReason")
        if s["uploadStatus"] in ("failed", "rejected", "deleted"):
            state = "error"
        elif s["privacyStatus"] == "public":
            state = "sent"
        elif s.get("publishAt"):
            state = "scheduled"
        else:
            state, why = "error", "video is private and has no release date"
        metrics = [{"type": t, "value": int(n[k])} for k, t in
                   (("viewCount", "views"), ("likeCount", "likes"), ("commentCount", "comments")) if k in n]
        if state == "sent":
            metrics += self.retention(vid)
        return {"status": state, "externalLink": f"https://www.youtube.com/shorts/{vid}", "error": {"message": why} if why else None,
                "metricsUpdatedAt": store.iso(store.now()) if state == "sent" else None, "metrics": metrics,
                "processed": s["uploadStatus"] == "processed", "privacy": s["privacyStatus"]}

    def retention(self, vid):
        """Average share of the video that was watched. Google delivers it with two to three days of delay."""
        now = store.now()
        q = urllib.parse.urlencode({"ids": "channel==MINE", "metrics": "averageViewPercentage,shares,subscribersGained",
                                    "filters": f"video=={vid}", "startDate": (now - timedelta(days=60)).strftime("%Y-%m-%d"),
                                    "endDate": now.strftime("%Y-%m-%d")})
        try:
            rows = json.loads(self._call(f"{ANALYTICS}?{q}", headers=self._auth(), tries=1)[1]).get("rows") or []
        except PublishError as e:
            store.log("analytics_unavailable", error=str(e)[:80])
            return []
        return [{"type": t, "value": v} for t, v in zip(("avgViewPercentage", "shares", "follows"), rows[0])] if rows else []
