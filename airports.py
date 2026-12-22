"""SimBrief route and local OurAirports index. No network I/O on the UI thread."""
import csv
import json
import math
from pathlib import Path
import re
import time
from urllib.parse import urlencode
from urllib.request import urlopen

from simulator import frequency

BASE = "https://davidmegginson.github.io/ourairports-data/"
TYPES = {"GND": "Ground", "TWR": "Tower", "ATIS": "ATIS", "DEL": "Delivery",
         "CLD": "Delivery", "DEP": "Departure", "APP": "Approach", "CTR": "Center",
         "RMP": "Apron", "RDO": "Radio", "AFIS": "Info", "ATF": "Traffic"}


def flight(account):
    key = "userid" if account.isascii() and account.isdecimal() else "username"
    query = urlencode({key: account, "json": 1})
    with urlopen("https://www.simbrief.com/api/xml.fetcher.php?" + query, timeout=14) as res:
        data = json.load(res)
    def code(k):
        obj = data.get(k)
        if isinstance(obj, list):
            obj = obj[0] if obj else None
        name = str(obj.get("icao_code", "")).upper() if isinstance(obj, dict) else ""
        return name if re.fullmatch("[A-Z0-9]{3,5}", name) else ""
    route = [code(k) for k in ("origin", "destination", "alternate")]
    if not all(route[:2]):
        raise ValueError("SimBrief-Konto oder Flugplan prüfen.")
    reg = (data.get("aircraft") or {}).get("reg") or ""
    return route, str(reg)[:12]


def cached_file(folder: Path, name, headers):
    path = folder / name
    if path.exists() and time.time() - path.stat().st_mtime < 7*86400:
        return path, False
    try:
        tmp = path.with_suffix(".part")
        with urlopen(BASE + name, timeout=20) as res, tmp.open("wb") as out:
            while chunk := res.read(131072):
                out.write(chunk)
                if out.tell() > 40000000:
                    raise ValueError("CSV zu groß")
        with tmp.open(encoding="utf-8-sig", newline="") as src:
            rows = csv.DictReader(src)
            if not headers.issubset(rows.fieldnames or []) or not next(rows, None):
                raise ValueError("CSV-Format")
        tmp.replace(path)
        return path, False
    except Exception:
        if path.is_file():
            return path, True
        raise


def index(folder):
    path, old = cached_file(folder, "airport-frequencies.csv", {"airport_ident","type","frequency_mhz"})
    channels = {}
    with path.open(encoding="utf-8-sig", newline="") as src:
        for row in csv.DictReader(src):
            try:
                hz = frequency(row["frequency_mhz"] or "")
            except ValueError:
                continue
            kind = row["type"].strip().upper()
            item = (TYPES.get(kind, kind or "COM"), hz, (row.get("description") or "")[:64])
            channels.setdefault(row["airport_ident"], set()).add(item)
    result = {k: {"code": k, "name": "", "rows": sorted(v)} for k,v in channels.items()}
    try:
        path, old2 = cached_file(folder, "airports.csv", {"ident","name","latitude_deg","longitude_deg"})
        old |= old2
        with path.open(encoding="utf-8-sig", newline="") as src:
            for row in csv.DictReader(src):
                k = row["ident"]
                if k not in result or row.get("type") == "closed":
                    continue
                try:
                    result[k].update(name=row["name"][:64], lat=float(row["latitude_deg"]),
                                     lon=float(row["longitude_deg"]))
                except ValueError:
                    continue
    except Exception:
        return result, "Ortsdaten fehlen"
    return result, "Älterer Datenstand" if old else ""


def distance(lat, lon, item):
    a, b = math.radians(lat), math.radians(item["lat"])
    h = math.sin((b-a)/2)**2 + math.cos(a)*math.cos(b)*math.sin(math.radians(item["lon"]-lon)/2)**2
    return 6880.13 * math.asin(math.sqrt(min(1, max(0, h))))


def nearby(db, lat, lon):
    candidates = [(distance(lat, lon, item), k) for k, item in db.items() if "lat" in item]
    return [dict(db[k], nm=round(d,1)) for d,k in sorted(candidates)[:10]]


def demo():
    def airport(code, name, lat, lon, values):
        return dict(code=code, name=name, lat=lat, lon=lon,
                    rows=[(label, f*1000, "") for label,f in zip(
                        ["ATIS","Delivery","Ground","Tower","Departure","Approach"], values)])
    return {a["code"]: a for a in [
        airport("EDDM","München",48.354,11.786,[123125,121725,121975,118700,127950]),
        airport("EDDB","Berlin Brandenburg",52.366,13.503,[123775,121600,121850,120025,120625,119625]),
        airport("EDDP","Leipzig/Halle",51.424,12.236,[123950,121675,121800,121100,126175,125950]),
        airport("ETSI","Ingolstadt / Manching",48.716,11.534,[123000,121825,121900,129850]),
        airport("EDMA","Augsburg",48.425,10.932,[124975,121700,121825,118100])]}
