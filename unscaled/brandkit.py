"""Generates the profile assets in brand/ from the same drawing code as the videos."""
import numpy as np
import skia

from . import geo
from . import render as r
from .config import CFG, ROOT
from .formats import world_paths


def crop(draw, w=2000, h=1200):
    """Draw on a transparent canvas and return only the painted part, so it can be centred exactly."""
    s = skia.Surface(w, h)
    draw(s.getCanvas())
    img = s.makeImageSnapshot()
    ys, xs = np.nonzero(img.toarray()[..., 3])
    return img.makeSubset(skia.IRect.MakeLTRB(int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))


def place(cv, img, cx, cy, w):
    h = w * img.height() / img.width()
    cv.drawImageRect(img, skia.Rect.MakeXYWH(cx - w / 2, cy - h / 2, w, h), skia.SamplingOptions(skia.CubicResampler.Mitchell()))


def save(surf, name):
    (ROOT / "brand").mkdir(exist_ok=True)
    surf.makeImageSnapshot().save(str(ROOT / "brand" / name), skia.kPNG)


def main():
    logo = crop(lambda cv: r.logo(cv, 900, 600, 400))
    s = skia.Surface(1080, 1080)  # shown as a circle everywhere: the logo's corners must stay inside it
    s.getCanvas().clear(r.INK)
    place(s.getCanvas(), logo, 540, 540, 640)
    save(s, "avatar.png")

    # YouTube banner: phones show only the central 1235x338 px, so logo and text fill exactly that area
    s = skia.Surface(2048, 1152)
    cv = s.getCanvas()
    cv.clear(r.INK)
    k = 2048 / 2 / geo.mercator(np.array([180.0, 0.0]))[0]
    cv.save()
    cv.translate(1024, 576 + 60)
    cv.scale(k, k)
    for p in world_paths(geo.mercator, 6, .06).values():
        cv.drawPath(p, r.paint(0xFF16213C))
    cv.restore()
    white = crop(lambda c: r.text(c, CFG["brand"]["name"].upper(), 300, 150, x=1000, maxw=1900, max_lines=1))
    amber = crop(lambda c: r.text(c, CFG["brand"]["tagline"], 300, 110, r.AMBER, head=False, x=1000, maxw=1900, max_lines=1))
    place(cv, logo, 540, 576, 206)
    place(cv, white, 1150, 541, 870)
    place(cv, amber, 1015, 648, 600)
    save(s, "youtube_banner.png")


if __name__ == "__main__":
    main()
