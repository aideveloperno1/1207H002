"""Coarse district selection followed by a check against the actual workplace pin."""
import math
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from .meals import distance

RADIUS_METERS = 30_000
MAX_MINUTES = 60
DIRECTORY = Path(__file__).resolve().parents[1] / "data" / "lodging_directory.sqlite"
PROVINCES = {
    "서울": ("서울특별시",), "부산": ("부산광역시",), "인천": ("인천광역시",),
    "대구": ("대구광역시",), "대전": ("대전광역시",), "울산": ("울산광역시",),
    "광주": ("광주광역시",), "세종": ("세종특별자치시",), "경기": ("경기도",),
    "강원": ("강원도", "강원특별자치도"), "충북": ("충청북도",), "충남": ("충청남도",),
    "전북": ("전라북도", "전북특별자치도"), "전남": ("전라남도",),
    "경북": ("경상북도",), "경남": ("경상남도",), "제주": ("제주특별자치도", "제주도"),
}
SHORT = {name: short for short, names in PROVINCES.items() for name in (short, *names)}
MERGED = "전남광주통합특별시"


def address_parts(address):
    words = (address or "").split()
    if not words:
        return []
    if words[0] == MERGED and len(words) > 1:
        words[0] = "광주" if words[1] in {"동구", "서구", "남구", "북구", "광산구"} else "전남"
    else:
        words[0] = SHORT.get(words[0], words[0])
    return words


def district(address):
    words = address_parts(address)
    if not words or words[0] not in PROVINCES:
        return ""
    if words[0] == "세종":
        return "세종"
    if len(words) < 2 or not re.fullmatch(r"[가-힣]+[시군구]", words[1]):
        return ""
    return " ".join(words[:2])


def street_address(address):
    value = " ".join(address_parts(address))
    street = re.match(r"^(.+?(?:로|길)\s+\d+(?:-\d+)?)(?=\s|[,.(]|$)", value)
    return street[1] if street else value


def search_prefixes(point):
    # The bundled geocoded directory's spatial index identifies nearby districts
    # across provincial borders. These reference points never stand in for job pins.
    lat, lng = point["lat"], point["lng"]
    dy = math.degrees(RADIUS_METERS / 6371000)
    dx = dy / math.cos(math.radians(min(89, abs(lat) + dy)))
    areas = {district(point.get("address"))}
    with closing(sqlite3.connect(DIRECTORY.as_uri() + "?mode=ro", uri=True)) as db:
        for (addr,) in db.execute("""
            SELECT p.address FROM area a JOIN places p ON p.rowid=a.rowid
            WHERE a.south<=? AND a.north>=? AND a.west<=? AND a.east>=?
        """, (lat+dy, lat-dy, lng+dx, lng-dx)):
            areas.add(district(addr))
    prefixes = set()
    for area in areas - {""}:
        short, _, city = area.partition(" ")
        names = [short, *PROVINCES[short]]
        if short in {"전남", "광주"}:
            names.append(MERGED)
        prefixes.update(" ".join(filter(None, (name, city))) + " %" for name in names)
    return sorted(prefixes)


def nearby_places(point, places):
    nearby = []
    for place in places:
        if place.get("confirmed"):
            meters = distance(point["lat"], point["lng"], place)
            if meters <= RADIUS_METERS:
                nearby.append(dict(place, distanceMeters=round(meters)))
    return sorted(nearby, key=lambda place: place["distanceMeters"])
