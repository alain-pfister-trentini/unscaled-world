"""Tiny JSON state store with atomic writes (state is committed to git by the workflow)."""
import json
import os
from datetime import datetime, timezone

from . import config


def now():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def load(name, default):
    p = config.STATE / f"{name}.json"
    # A corrupt file raises on purpose: silently starting empty would re-publish old content.
    return json.loads(p.read_text()) if p.exists() else default


def save(name, obj):
    config.STATE.mkdir(parents=True, exist_ok=True)
    p = config.STATE / f"{name}.json"
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(tmp, p)


def log(kind, **fields):
    """Append-only decision/event log."""
    config.STATE.mkdir(parents=True, exist_ok=True)
    with open(config.STATE / "events.jsonl", "a") as f:
        f.write(json.dumps({"at": iso(now()), "kind": kind, **fields}, ensure_ascii=False) + "\n")
    print(f"[{kind}]", " ".join(f"{k}={v}" for k, v in fields.items()))
