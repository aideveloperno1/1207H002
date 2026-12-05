"""Nearby individual meals from the verified nationwide good-price snapshot."""
import json
import math
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends

from .accounts import local_action
from .kakao_map import Coordinates

router = APIRouter(prefix="/api/meals")


@lru_cache(maxsize=1)
def catalog():
    path = Path(__file__).resolve().parents[1] / "data" / "national_meals.json"
    return json.loads(path.read_text(encoding="utf-8"))


class Nearby(Coordinates):
    radius: Literal[1000, 3000] = 1000


def distance(lat, lng, place):
    dy = math.radians(place["lat"] - lat)
    dx = math.radians(place["lng"] - lng)
    a = math.sin(dy / 2)**2 + math.cos(math.radians(lat)) * math.cos(math.radians(place["lat"])) * math.sin(dx / 2)**2
    return 12742000 * math.asin(math.sqrt(min(1, a)))


@router.post("/nearby", dependencies=[Depends(local_action)])
def nearby(point: Nearby):
    snapshot = catalog()
    hits = []
    lat_span = math.degrees(point.radius / 6371000)
    for place in snapshot["places"]:
        if abs(place["lat"] - point.lat) > lat_span:
            continue
        meters = distance(point.lat, point.lng, place)
        if meters > point.radius:
            continue
        cheapest = min((m for m in place["menus"] if m["meal"]), key=lambda m: m["price"])
        hits.append((cheapest["price"], meters, {**place, "cheapest": cheapest, "distance": round(meters)}))
    hits.sort(key=lambda hit: (hit[0], hit[1], hit[2]["id"]))
    return {"asOf": snapshot["asOf"], "source": snapshot["source"], "radius": point.radius,
            "items": [hit[2] for hit in hits], "priceRange": [hits[0][0], hits[-1][0]] if hits else []}
