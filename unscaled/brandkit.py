"""Generates the profile assets in brand/ from the same drawing code as the videos."""
import skia

from . import render as r
from .config import CFG, ROOT


def save(surf, name):
    (ROOT / "brand").mkdir(exist_ok=True)
    surf.makeImageSnapshot().save(str(ROOT / "brand" / name), skia.kPNG)


def main():
    s = skia.Surface(1080, 1080)
    s.getCanvas().clear(r.INK)
    r.logo(s.getCanvas(), 510, 580, 270)
    save(s, "avatar.png")
    s = skia.Surface(2560, 1440)  # YouTube banner; text stays in the 1546x423 safe area
    cv = s.getCanvas()
    cv.clear(r.INK)
    for i in range(0, 2560, 120):
        cv.drawLine(i, 0, i, 1440, r.paint(r.GRID, 2))
        cv.drawLine(0, i, 2560, i, r.paint(r.GRID, 2))
    r.logo(cv, 700, 735, 95)
    r.text(cv, CFG["brand"]["name"].upper(), 600, 104, x=880, maxw=1140, align=-1, max_lines=1)
    r.text(cv, CFG["brand"]["tagline"], 730, 54, r.AMBER, head=False, x=880, maxw=1100, align=-1)
    save(s, "youtube_banner.png")


if __name__ == "__main__":
    main()
