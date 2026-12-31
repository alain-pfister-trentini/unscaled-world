"""Drawing helpers, design tokens and the parallel frame pipeline (Skia -> ffmpeg)."""
import multiprocessing as mp
import os
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
import skia

from . import audio
from .config import ASSETS, CFG

W, H, FPS = 1080, 1920, 30
SAFE_X = 70             # side margin
MAP_TOP, MAP_BOT = 500, 1330
CAPTION_Y = 1440        # above the platform UI, which covers roughly the bottom 350 px
INK, GRID, LAND, EDGE = 0xFF0E1526, 0xFF1B2744, 0xFF2C3D63, 0xFF0E1526
AMBER, TEAL, CORAL = 0xFFFFB627, 0xFF19C8B4, 0xFFFF5A4E
WHITE, MUTED = 0xFFF7F4EC, 0xFF93A1C0


def ease(u):
    u = min(max(u, 0.0), 1.0)
    return u * u * (3 - 2 * u)


def pop(u):
    """Overshooting entrance scale."""
    u = min(max(u, 0.0), 1.0)
    return 1 + 2.2 * (u - 1) ** 3 + 1.2 * (u - 1) ** 2


def fade(color, a):
    return (int(min(max(a, 0), 1) * (color >> 24)) << 24) | (color & 0xFFFFFF)


def paint(color, stroke=0.0):
    p = skia.Paint(AntiAlias=True, Color=color)
    if stroke:
        p.setStyle(skia.Paint.kStroke_Style)
        p.setStrokeWidth(stroke)
        p.setStrokeJoin(skia.Paint.kRound_Join)
    return p


@lru_cache(None)
def face(head):
    f = "ArchivoBlack-Regular.ttf" if head else "SpaceGrotesk-Bold.ttf"
    return skia.Typeface.MakeFromFile(str(ASSETS / "fonts" / f))


@lru_cache(512)
def font(size, head=True):
    return skia.Font(face(head), size)


def wrap(s, f, maxw):
    lines = []
    for para in s.split("\n"):
        cur = ""
        for w in para.split():
            t = f"{cur} {w}".strip()
            if cur and f.measureText(t) > maxw:
                lines.append(cur)
                cur = w
            else:
                cur = t
        lines.append(cur)
    return lines


def text(cv, s, y, size, color=WHITE, head=True, x=W / 2, maxw=W - 2 * SAFE_X, align=0, max_lines=3, lead=1.1):
    """Draw wrapped text (align: -1 left, 0 centre, 1 right); shrinks to fit. Returns y below."""
    while True:
        f = font(size, head)
        lines = wrap(s, f, maxw)
        if len(lines) <= max_lines and max(map(f.measureText, lines)) <= maxw:
            break
        size = int(size * .92)
        if size < 18:
            raise ValueError(f"text does not fit: {s!r}")
    for ln in lines:
        y += size * lead
        w = f.measureText(ln)
        cv.drawString(ln, x - w * (align + 1) / 2, y - size * .2, f, paint(color))
    return y


def path_of(polys):
    """Skia path from projected polygons (y up -> y down), even-odd so holes stay open."""
    p = skia.Path()
    p.setFillType(skia.PathFillType.kEvenOdd)
    for poly in polys:
        for r in poly:
            p.addPoly([skia.Point(float(x), float(-y)) for x, y in r], True)
    return p


def background(cv, t=0.0):
    cv.clear(INK)
    g = paint(GRID, 2)
    off = (t * 12) % 120
    for x in np.arange(-120 + off, W + 120, 120):
        cv.drawLine(x, 0, x, H, g)
    for y in np.arange(-120 + off, H + 120, 120):
        cv.drawLine(0, y, W, y, g)


def brandmark(cv, x=W / 2, y=190, s=30):
    f = font(s, False)
    label = CFG["brand"]["name"].upper()
    w = f.measureText(label)
    logo(cv, x - w / 2 - s * 1.1, y - s * .36, s * .62)
    cv.drawString(label, x - w / 2, y, f, paint(MUTED))


def logo(cv, cx, cy, r):
    """A globe breaking out of its map frame."""
    cv.save()
    cv.translate(cx, cy)
    cv.drawRect(skia.Rect.MakeXYWH(-r, -r * .72, 2 * r, 1.44 * r), paint(TEAL, r * .2))
    cv.drawCircle(r * .34, -r * .3, r * .74, paint(AMBER))
    e = paint(INK, r * .1)
    cv.drawOval(skia.Rect.MakeXYWH(r * .34 - r * .3, -r * 1.04, r * .6, r * 1.48), e)
    cv.drawLine(-r * .4, -r * .3, r * 1.08, -r * .3, e)
    cv.restore()


@dataclass
class Beat:
    """One narrated moment. draw(canvas, t, d): t seconds into the beat, d its duration."""
    say: str
    draw: callable
    pad: float = .25
    min_dur: float = 0.0
    sfx: list = field(default_factory=list)   # [(seconds, kind)]; negative = from the end
    caption: bool = True
    start: float = 0.0
    dur: float = 0.0


def chunks(say, n=4):
    """Split narration into short caption chunks, breaking at punctuation."""
    out, cur = [], []
    for w in say.split():
        cur.append(w)
        if len(cur) >= n or w[-1] in ".!?:" or (w[-1] == "," and len(cur) > 1):
            out.append(" ".join(cur))
            cur = []
    if cur:
        if out and len(cur) == 1 and out[-1][-1] not in ".!?:,":
            out[-1] += " " + cur[0]
        else:
            out.append(" ".join(cur))
    return out


def draw_caption(cv, beat, t, spoken):
    cs = chunks(beat.say)
    weights = np.cumsum([len(c) + 3 for c in cs])
    k = int(np.searchsorted(weights / weights[-1], min(t / max(spoken, .01), .999)))
    if t > spoken + .35:
        return
    s = cs[min(k, len(cs) - 1)]
    f = font(58)
    w = min(f.measureText(s), W - 2 * SAFE_X)
    cv.drawRoundRect(skia.Rect.MakeXYWH(W / 2 - w / 2 - 26, CAPTION_Y - 8, w + 52, 92), 22, 22, paint(0xE6F7F4EC))
    text(cv, s, CAPTION_Y, 58, INK, max_lines=1)


def frame(beats, spoken, t):
    surf = skia.Surface(W, H)
    cv = surf.getCanvas()
    i = max(k for k, b in enumerate(beats) if b.start <= t + 1e-6)
    b = beats[i]
    background(cv, t)
    b.draw(cv, t - b.start, b.dur)
    brandmark(cv)
    if b.caption and b.say:
        draw_caption(cv, b, t - b.start, spoken[i])
    return surf


def _segment(args):
    beats, spoken, a, z, path = args
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{W}x{H}",
         "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-threads", "1",
         "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
         "-vf", "scale=out_color_matrix=bt709:out_range=tv", str(path)], stdin=subprocess.PIPE)
    for k in range(a, z):
        ff.stdin.write(frame(beats, spoken, k / FPS).makeImageSnapshot()
                       .toarray(colorType=skia.kRGBA_8888_ColorType).tobytes())
    ff.stdin.close()
    if ff.wait():
        raise RuntimeError("ffmpeg segment failed")


def time_beats(beats):
    """Synthesise narration first; its length drives the visual timing."""
    t, spoken, voice, effects = 0.0, [], [], []
    for b in beats:
        a = audio.speak(b.say)
        spoken.append(len(a) / audio.SR)
        b.start, b.dur = t, round(max(spoken[-1] + b.pad, b.min_dur) * FPS) / FPS
        voice.append((t, a))
        effects += [(t + s if s >= 0 else t + b.dur + s, audio.sfx(k)) for s, k in b.sfx]
        t += b.dur
    return t, spoken, voice, effects


def render(beats, out_dir, seed):
    """Render beats to out_dir/video.mp4 and cover.png. Returns the duration in seconds."""
    out_dir.mkdir(parents=True, exist_ok=True)
    total, spoken, voice, effects = time_beats(beats)
    audio.write_wav(out_dir / "audio.wav", audio.mix(voice, effects, total, seed))
    n = round(total * FPS)
    workers = min(os.cpu_count() or 2, 8)
    cuts = np.linspace(0, n, workers + 1).astype(int)
    segs = [out_dir / f"seg{i}.mp4" for i in range(workers)]
    # fork: the beats' draw closures are inherited instead of pickled
    procs = [mp.get_context("fork").Process(target=_segment, args=((beats, spoken, a, z, s),))
             for a, z, s in zip(cuts, cuts[1:], segs)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()
    if any(p.exitcode for p in procs):
        raise RuntimeError("frame rendering failed")
    lst = out_dir / "segs.txt"
    lst.write_text("".join(f"file '{s.name}'\n" for s in segs))
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-i", str(lst), "-i", str(out_dir / "audio.wav"),
         "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "160k",
         "-shortest", "-movflags", "+faststart", str(out_dir / "video.mp4")], check=True)
    for s in [*segs, lst, out_dir / "audio.wav"]:
        s.unlink()
    frame(beats, spoken, min(1.2, beats[0].dur * .7)).makeImageSnapshot().save(str(out_dir / "cover.png"), skia.kPNG)
    return total
