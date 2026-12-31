"""Automatic gate. Content is published only if every check passes."""
import json
import re
import subprocess


ALLOWED_SOURCES = {"Natural Earth": "public domain", "World Bank": "CC BY 4.0", "USGS": "public domain"}
BANNED = re.compile(r"\b(shocking truth|you won't believe|guaranteed|cure|free money|giveaway)\b", re.I)
LIMITS = {"tiktok": 2200, "instagram": 2200, "youtube": 4900}
NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def spoken_numbers(story):
    return {n.replace(",", "").rstrip(".") for b in story.beats for n in NUM.findall(b.say)}


def check_story(story):
    errs = []
    facts = {n.replace(",", "") for f in story.facts for n in NUM.findall(f)}
    missing = spoken_numbers(story) - facts
    if missing:
        errs.append(f"numbers without a fact: {sorted(missing)}")
    if not story.sources or set(story.sources) - set(ALLOWED_SOURCES):
        errs.append("source missing or not licensed")
    everything = " ".join([story.title, story.caption, *[b.say for b in story.beats]])
    if BANNED.search(everything):
        errs.append("banned phrase")
    if re.search(r"https?://|@\w", everything):
        errs.append("links or mentions are not allowed")
    if not 10 <= len(story.title) <= 90:
        errs.append("title length")
    if not 3 <= len(story.hashtags) <= 8 or not all(re.fullmatch(r"[a-z0-9]+", h) for h in story.hashtags):
        errs.append("hashtags")
    return errs


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         check=True, capture_output=True, text=True).stdout
    return json.loads(out)


def check_video(path):
    errs = []
    info = probe(path)
    st = {s["codec_type"]: s for s in info["streams"]}
    if "video" not in st or "audio" not in st:
        return ["video or audio stream missing"]
    v, dur, size = st["video"], float(info["format"]["duration"]), int(info["format"]["size"])
    if (v["width"], v["height"]) != (1080, 1920) or v["codec_name"] != "h264" or v["pix_fmt"] != "yuv420p":
        errs.append("wrong video format")
    if not 10 <= dur <= 60:
        errs.append(f"duration {dur:.1f}s")
    if abs(dur - float(st["audio"]["duration"])) > .3:
        errs.append("audio and video lengths differ")
    if size > 95 * 1024 * 1024:
        errs.append("file too large")
    log = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path), "-vf", "blackdetect=d=0.3:pix_th=0.02,freezedetect=n=0.0003:d=2.5",
                          "-af", "ebur128,silencedetect=n=-45dB:d=1.5", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stderr
    if "black_start" in log:
        errs.append("black frames")
    if "freeze_start" in log:
        errs.append("frozen picture")
    if "silence_start" in log:
        errs.append("silent passage")
    lufs = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", log)[-1])
    if not -17 <= lufs <= -11:
        errs.append(f"loudness {lufs} LUFS")
    return errs


def adapt(story, platform):
    """Platform variants of title, text and hashtags, always with sources and AI disclosure."""
    src = "Data: " + ", ".join(f"{s} ({ALLOWED_SOURCES[s]})" for s in story.sources)
    ai = "Narration: AI voice. Animation generated from open data."
    tags = lambda n: " ".join("#" + h for h in story.hashtags[:n])
    if platform == "tiktok":
        txt = f"{story.title}\n{story.caption}\n{src}. {ai}\n{tags(5)}"
    elif platform == "instagram":
        txt = f"{story.caption}\n\nSave this for your next geography argument.\n\n{src}\n{ai}\n\n{tags(5)}"
    elif platform == "youtube":
        txt = f"{story.caption}\n\n{src}\n{ai}\n\n{tags(3)} #shorts"
    else:
        raise ValueError(platform)
    if len(txt) > LIMITS[platform]:
        raise ValueError("caption too long")
    return {"title": story.title, "text": txt}


