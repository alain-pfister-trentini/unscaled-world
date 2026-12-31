"""Builds and loads the factual datasets. All sources are open:
Natural Earth (public domain), World Bank Open Data (CC BY 4.0), USGS (public domain)."""
import gzip
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import numpy as np

from .config import DATA
from .net import fetch_json
from .store import iso, now

NE_URL = ("https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
          "v5.1.2/geojson/ne_50m_admin_0_countries.geojson")
WB = "https://api.worldbank.org/v2/country/all/indicator/{}?format=json&per_page=20000&date={}"
SERIES = {  # indicator: first year kept
    "SP.POP.TOTL": 1960, "NY.GDP.MKTP.CD": 1970, "EN.GHG.CO2.MT.CE.AR5": 1970,
    "SP.URB.TOTL": 1960, "IT.NET.USER.ZS": 2000,
    "SP.DYN.TFRT.IN": 1960, "AG.LND.FRST.K2": 2018, "AG.LND.ARBL.HA": 2018,
    "ER.H2O.INTR.K3": 2018, "AG.PRD.CREL.MT": 1970, "AG.SRF.TOTL.K2": 2018,
    "SP.POP.65UP.TO": 1960, "ER.FSH.PROD.MT": 1970, "IS.AIR.PSGR": 1970,
}
RENAME = {"United States of America": "United States", "People's Republic of China": "China",
          "Democratic Republic of the Congo": "DR Congo", "Czech Republic": "Czechia",
          "Republic of the Congo": "Congo", "The Bahamas": "Bahamas", "The Gambia": "Gambia"}
CRIMEA = (32, 37, 44, 47)  # assigned to Ukraine, following UN General Assembly res. 68/262


CITIES_URL = NE_URL.replace("admin_0_countries", "populated_places_simple")


def build_cities():
    out = {}
    for f in fetch_json(CITIES_URL, timeout=90)["features"]:
        p = f["properties"]
        k = f"{p['nameascii']}/{p['adm0_a3']}"
        if k not in out or p["pop_max"] > out[k]["pop"]:
            out[k] = {"name": p["name"], "country": p["adm0_a3"], "lat": round(p["latitude"], 2),
                      "lon": round(p["longitude"], 2), "pop": p["pop_max"]}
    _write("cities.json.gz", out)


@lru_cache(1)
def cities():
    return json.loads(gzip.decompress((DATA / "cities.json.gz").read_bytes()))


def _write(name, obj):
    DATA.mkdir(exist_ok=True)
    raw = json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode()
    (DATA / name).write_bytes(gzip.compress(raw, 9, mtime=0))


def build_countries():
    out = {}
    for f in fetch_json(NE_URL, timeout=90)["features"]:
        p, g = f["properties"], f["geometry"]
        polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
        code = p["ADM0_A3"]
        iso3 = p["ISO_A3_EH"] if p["ISO_A3_EH"] != "-99" else p["WB_A3"]
        out[code] = {"name": RENAME.get(p["NAME_EN"], p["NAME_EN"]), "wb": iso3,
                     "continent": p["CONTINENT"], "sovereign": p["TYPE"] in ("Sovereign country", "Country"),
                     "pop": p["POP_EST"], "polys": polys}

    def in_crimea(poly):
        a = np.array(poly[0])
        return (CRIMEA[0] < a[:, 0].min() and a[:, 0].max() < CRIMEA[1]
                and CRIMEA[2] < a[:, 1].min() and a[:, 1].max() < CRIMEA[3])
    moved = [p for p in out["RUS"]["polys"] if in_crimea(p)]
    out["RUS"]["polys"] = [p for p in out["RUS"]["polys"] if not in_crimea(p)]
    out["UKR"]["polys"] += moved
    for c in out.values():
        c["polys"] = [[[[round(x, 3), round(y, 3)] for x, y in r] for r in p] for p in c["polys"]]
    _write("countries.json.gz", out)


def build_indicators():
    def one(item):
        code, start = item
        meta, rows = fetch_json(WB.format(code, f"{start}:{now().year}"), timeout=90)
        if meta["pages"] != 1 or not rows:
            raise RuntimeError(f"unexpected World Bank paging for {code}")
        series = {}
        for r in rows:
            if r["value"] is not None:
                series.setdefault(r["countryiso3code"], {})[r["date"]] = float(f"{r['value']:.6g}")
        return code, {"name": rows[0]["indicator"]["value"], "series": series}
    with ThreadPoolExecutor(5) as ex:
        data = dict(ex.map(one, SERIES.items()))
    _write("indicators.json.gz", {"fetched": iso(now()), "data": data})


@lru_cache(1)
def indicators():
    return json.loads(gzip.decompress((DATA / "indicators.json.gz").read_bytes()))


def series(ind):
    """{country code: {year: value}} restricted to real countries (no aggregates)."""
    from .geo import countries
    s = indicators()["data"][ind]["series"]
    # small dependencies can share their parent's code: only the entry named like the code counts
    codes = countries()
    return {c: s[v["wb"]] for c, v in codes.items() if v["wb"] in s and (c == v["wb"] or v["wb"] not in codes)}


def world_total(ind, year):
    return indicators()["data"][ind]["series"].get("WLD", {}).get(str(year))


if __name__ == "__main__":
    if "indicators" not in sys.argv:
        build_countries()
        build_cities()
    build_indicators()
