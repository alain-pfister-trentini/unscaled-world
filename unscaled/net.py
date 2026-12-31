import json
import time
import urllib.error
import urllib.request

from .config import UA


def fetch(url, timeout=40, tries=3):
    """GET with backoff for temporary failures. Rate limits are respected, not retried."""
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            code = getattr(e, "code", 0)
            if i == tries - 1 or (400 <= code < 500):
                raise
            time.sleep(2 ** (i + 1))


def fetch_json(url, **kw):
    return json.loads(fetch(url, **kw))
