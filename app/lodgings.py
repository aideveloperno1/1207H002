"""Find accommodation around a selected workplace or venue."""
import math
import os
import re
import unicodedata
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, Depends
from pydantic import Field
from starlette.concurrency import run_in_threadpool

from .public_cache import cached
from .accounts import local_action
from .errors import ApiError
from .kakao_map import Coordinates, map_points
from .meals import distance

router = APIRouter(prefix="/api/lodgings")
DATA = Path(__file__).resolve().parents[1] / "data"
DIRECTORY = DATA / "lodging_directory.sqlite"
PAGE_SIZE = 15
StayType = Literal["전체", "게스트하우스·호스텔", "호텔", "모텔·여관", "펜션·민박", "기타 숙소"]

TYPE_NAMES = (
    ("게스트하우스·호스텔", re.compile(r"게스트\s*하우스|게하$|호스텔|유스호스텔|\bguest[\s-]*house\b|\bhostel\b", re.I)),
    ("모텔·여관", re.compile(r"모텔|모탤|여관|여인숙|\bmotel\b", re.I)),
    ("펜션·민박", re.compile(r"펜션|팬션|민박|\bpension\b|\bhomestay\b", re.I)),
    ("호텔", re.compile(r"호텔|\bhotel\b", re.I)),
)


def stay_type(name, category=""):
    # A rural homestay or inn licence can cover a property marketed as a guesthouse.
    for source in (category if category not in {"농어촌민박업", "여관업"} else "", name, category):
        for label, pattern in TYPE_NAMES:
            if pattern.search(source or ""):
                return label
    return "기타 숙소"


class Nearby(Coordinates):
    radius: Literal[3000, 5000, 10000] = 3000
    page: int = Field(default=1, ge=1, le=10000)
    stayType: StayType = "전체"


def directory_hits(point):
    lat_span = math.degrees(point.radius / 6371000)
    lng_span = lat_span / max(0.001, math.cos(math.radians(abs(point.lat) + lat_span)))
    with closing(sqlite3.connect(DIRECTORY.as_uri()+"?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        query = """
            SELECT p.id,name,address,category,phone,lat,lng FROM area a
            JOIN places p ON p.rowid=a.rowid
            WHERE a.south<=? AND a.north>=? AND a.west<=? AND a.east>=?
        """
        rows = db.execute(query,(point.lat+lat_span,point.lat-lat_span,point.lng+lng_span,point.lng-lng_span))
        hits = []
        for row in rows:
            meters = distance(point.lat,point.lng,row)
            if meters <= point.radius:
                hits.append((meters,row["id"],row))
    return hits


def normalized_name(value):
    for numeral in "ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ":
        value = value.replace(numeral, str(int(unicodedata.numeric(numeral))))
    value = unicodedata.normalize("NFKC", value).casefold()
    value = re.sub(r"주식회사|㈜|\(주\)", "", value).replace("관광호텔", "호텔")
    return re.sub(r"[^0-9a-z가-힣]", "", value)


def unique_hits(hits):
    seen = set()
    for meters, uid, row in sorted(hits, key=lambda hit:hit[:2]):
        street = re.split(r"[,（(]", row["address"], maxsplit=1)[0].strip()
        identity = (normalized_name(row["name"]), street, row["lat"], row["lng"])
        if identity not in seen:
            seen.add(identity)
            yield meters, uid, row


def directory_nearby(point, include_unknown=False):
    hits = []
    for meters, _, row in unique_hits(directory_hits(point)):
        kind = stay_type(row["name"], row["category"])
        if point.stayType in ("전체", kind) or (include_unknown and kind == "기타 숙소"):
            hits.append((meters, row, kind))
    start = (point.page-1)*PAGE_SIZE
    items = []
    for meters, record, kind in hits[start:start+PAGE_SIZE]:
        item = dict(record)
        items.append({**item, "distance": round(meters), "stayType":kind})
    return {"items":items, "page":point.page, "hasMore":start+PAGE_SIZE<len(hits),
            "total":len(hits), "kind":"directory"}


async def general_lodgings(point):
    if point.page > 3:
        raise ApiError(422, "PAGE_LIMIT", "카카오 숙소 검색은 최대 3페이지까지 제공합니다.")
    key = os.getenv("KAKAO_REST_KEY", "").strip()
    if not key:
        raise ApiError(503, "MAP_SETUP", "카카오 숙소 검색을 위한 키가 설정되지 않았습니다.")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get("https://dapi.kakao.com/v2/local/search/category.json",
                headers={"Authorization": "KakaoAK " + key},
                params={"category_group_code": "AD5", "x": point.lng, "y": point.lat,
                        "radius": point.radius, "sort": "distance", "size": PAGE_SIZE, "page":point.page})
            response.raise_for_status()
            payload = response.json()
        items = []
        for doc in payload["documents"]:
            places = map_points([doc])
            uid = str(doc["id"])
            if places and uid.isdecimal():
                items.append({**places[0], "id": uid, "distance": int(doc["distance"]),
                              "url": "https://place.map.kakao.com/" + uid,
                              "phone": doc.get("phone"),
                              "stayType":stay_type(places[0]["name"], doc.get("category_name", "").split(">")[-1].strip())})
        return {"items":items, "radius":point.radius, "kind":"general", "page":point.page,
                "hasMore":point.page<3 and payload.get("meta",{}).get("is_end") is False}
    except (httpx.HTTPError, TypeError, ValueError, KeyError):
        raise ApiError(502, "LODGINGS_PROVIDER", "카카오 숙소를 불러오지 못했습니다. 다시 조회하세요.") from None


async def search_nearby(point: Nearby, include_unknown=False):
    try:
        result = await run_in_threadpool(directory_nearby, point, include_unknown)
    except sqlite3.Error:
        raise ApiError(503, "DIRECTORY_UNAVAILABLE", "전국 숙소 목록을 열 수 없습니다.") from None
    if result["total"] or not os.getenv("KAKAO_REST_KEY", "").strip() or point.page > 3:
        return result
    if point.stayType == "전체":
        return await general_lodgings(point)
    matches = {}
    for page in range(1, 4):
        part = point.model_copy(update={"page":page, "stayType":"전체"})
        batch = await cached(("kakao-stays",part.lat,part.lng,part.radius,page), lambda: general_lodgings(part))
        matches.update((item["id"],item) for item in batch["items"] if item["stayType"] == point.stayType
                       or (include_unknown and item["stayType"] == "기타 숙소"))
        if not batch["hasMore"]:
            break
    start = (point.page-1)*PAGE_SIZE
    return {"items":list(matches.values())[start:start+PAGE_SIZE], "hasMore":start+PAGE_SIZE<len(matches)}


async def page_of_places(point, include_unknown=False):
    shard, offset = divmod(point.page - 1, 3)
    nearby = Nearby(lat=point.lat, lng=point.lng, radius=point.radius, page=shard+1, stayType=point.stayType)
    result = await cached(("domestic-places", nearby.lat, nearby.lng, nearby.radius, nearby.page, nearby.stayType, include_unknown),
                          lambda: search_nearby(nearby, include_unknown))
    start = offset * 5
    return {"items":result["items"][start:start+5],
            "hasMore":start+5 < len(result["items"]) or result["hasMore"]}


@router.post("/places", dependencies=[Depends(local_action)])
async def places(point: Nearby):
    return await page_of_places(point)
