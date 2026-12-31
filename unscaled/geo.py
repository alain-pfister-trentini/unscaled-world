"""Geometry: country shapes, spherical areas and the projections used on screen."""
import gzip
import json
from functools import lru_cache

import numpy as np

from .config import DATA

R = 6371.0072  # authalic Earth radius in km: areas on this sphere match the ellipsoid


@lru_cache(1)
def countries():
    raw = json.loads(gzip.decompress((DATA / "countries.json.gz").read_bytes()))
    for c in raw.values():
        c["polys"] = [[np.array(r, float) for r in poly] for poly in c["polys"]]
    return raw


def ring_area(ring):
    """Absolute spherical area (km²) of a lon/lat ring."""
    lon, lat = np.radians(ring[:, 0]), np.radians(ring[:, 1])
    dlon = np.diff(lon, append=lon[:1])
    s = np.sin(lat)
    return abs(np.sum(dlon * (s + np.roll(s, -1))) / 2) * R * R


def poly_area(poly):
    return ring_area(poly[0]) - sum(ring_area(h) for h in poly[1:])


@lru_cache(None)
def area(code):
    return sum(poly_area(p) for p in countries()[code]["polys"])


def to_xyz(ll):
    lon, lat = np.radians(ll[..., 0]), np.radians(ll[..., 1])
    return np.stack([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)], -1)


@lru_cache(None)
def center(code):
    """Centre (lon, lat) of the country's largest polygon, robust near the antimeridian."""
    big = max(countries()[code]["polys"], key=poly_area)
    v = laea_mean(big[0])
    return v


def laea_mean(ring):
    m = to_xyz(ring).mean(0)
    c = np.array([np.degrees(np.arctan2(m[1], m[0])), np.degrees(np.arcsin(m[2] / np.linalg.norm(m)))])
    for _ in range(3):  # refine: area centroid in the local equal-area plane
        p = laea(ring, c)
        x, y = p[:, 0], p[:, 1]
        k = x * np.roll(y, -1) - np.roll(x, -1) * y
        a = k.sum() / 2
        cx = ((x + np.roll(x, -1)) * k).sum() / (6 * a)
        cy = ((y + np.roll(y, -1)) * k).sum() / (6 * a)
        c = inv_laea(np.array([cx, cy]), c)
    return c


def laea(ll, c):
    """Lambert azimuthal equal-area, km, y up."""
    lon, lat = np.radians(ll[..., 0]), np.radians(ll[..., 1])
    l0, p0 = np.radians(c)
    cosc = np.sin(p0) * np.sin(lat) + np.cos(p0) * np.cos(lat) * np.cos(lon - l0)
    k = np.sqrt(2 / np.maximum(1 + cosc, 1e-9))
    return R * np.stack([
        k * np.cos(lat) * np.sin(lon - l0),
        k * (np.cos(p0) * np.sin(lat) - np.sin(p0) * np.cos(lat) * np.cos(lon - l0))], -1)


def inv_laea(p, c):
    l0, p0 = np.radians(c)
    x, y = p / R
    rho = np.hypot(x, y)
    if rho < 1e-12:
        return np.array(c, float)
    a = 2 * np.arcsin(min(rho / 2, 1))
    lat = np.arcsin(np.cos(a) * np.sin(p0) + y * np.sin(a) * np.cos(p0) / rho)
    lon = l0 + np.arctan2(x * np.sin(a), rho * np.cos(p0) * np.cos(a) - y * np.sin(p0) * np.sin(a))
    return np.array([(np.degrees(lon) + 180) % 360 - 180, np.degrees(lat)])


def mercator(ll, lon0=0.0):
    """Web-Mercator in km at the equator, y up."""
    lat = np.radians(np.clip(ll[..., 1], -84.5, 84.5))
    dl = (ll[..., 0] - lon0 + 180) % 360 - 180 if lon0 else ll[..., 0]
    return R * np.stack([np.radians(dl), np.log(np.tan(np.pi / 4 + lat / 2))], -1)


def equal_earth(ll):
    """Equal Earth projection (equal-area world map), km, y up."""
    a = (1.340264, -0.081106, 0.000893, 0.003796)
    lon, lat = np.radians(ll[..., 0]), np.radians(ll[..., 1])
    t = np.arcsin(np.sqrt(3) / 2 * np.sin(lat))
    d = np.sqrt(3) / 2 * (a[0] + 3 * a[1] * t**2 + t**6 * (7 * a[2] + 9 * a[3] * t**2))
    return R * np.stack([lon * np.cos(t) / (d / 1.0) * 1.0,
                         a[0] * t + a[1] * t**3 + a[2] * t**7 + a[3] * t**9], -1)


def ortho(xyz, lon0, lat0):
    """Rotate unit vectors for a globe view. Returns x (right), y (up), z (towards viewer)."""
    l0, p0 = np.radians(lon0), np.radians(lat0)
    x, y, z = xyz[..., 0], xyz[..., 1], xyz[..., 2]
    x1 = np.cos(l0) * x + np.sin(l0) * y
    y1 = -np.sin(l0) * x + np.cos(l0) * y
    return np.stack([y1, np.cos(p0) * z - np.sin(p0) * x1, np.sin(p0) * z + np.cos(p0) * x1], -1)


def planar_area(rings):
    """Area of projected outer ring minus holes."""
    def a(p):
        x, y = p[:, 0], p[:, 1]
        return abs((x * np.roll(y, -1) - np.roll(x, -1) * y).sum()) / 2
    return a(rings[0]) - sum(a(h) for h in rings[1:])


@lru_cache(None)
def mercator_area(code):
    """How large the country LOOKS on a Mercator map (km² at equator scale)."""
    return sum(planar_area([mercator(r) for r in p]) for p in countries()[code]["polys"])


@lru_cache(None)
def compact(code):
    """Polygons close to the mainland and the share of total area they cover."""
    c = center(code)
    polys = countries()[code]["polys"]
    main = max(polys, key=poly_area)
    rad = np.linalg.norm(laea(main[0], c), axis=1).max()
    keep = [p for p in polys if np.linalg.norm(laea(p[0], c), axis=1).min() < rad * 1.35 + 150]
    return keep, sum(map(poly_area, keep)) / area(code)
