import os

import httpx
from fastapi import APIRouter, Depends, Query
from pydantic import Field

from . import accounts, transit, work24
from .errors import ApiError
from .schedule import Input

router = APIRouter(prefix="/api/map")


class PlaceSearch(Input):
    query: str = Field(min_length=1, max_length=150)
    eventVenue: bool = False


def map_points(docs):
    points = []
    for doc in docs:
        if doc.get("address_type") in {"REGION", "ROAD"}:
            continue
        address = (doc.get("road_address") or {}).get("address_name") or doc.get("road_address_name") or doc.get("address_name")
        lat, lng = float(doc["y"]), float(doc["x"])
        if address and -90 <= lat <= 90 and -180 <= lng <= 180:
            points.append({"name":doc.get("place_name") or address, "address":address,
                           "lat":lat, "lng":lng})
    return points


@router.get("/config")
def map_config():
    key = os.getenv("KAKAO_JAVASCRIPT_KEY", "").strip()
    return {"javascriptKey":key if key != os.getenv("KAKAO_REST_KEY", "").strip() else ""}


class Coordinates(Input):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


@router.post("/address", dependencies=[Depends(accounts.local_action)])
async def address_at(point: Coordinates):
    key = os.getenv("KAKAO_REST_KEY", "").strip()
    if not key:
        raise ApiError(503, "MAP_SETUP", "카카오 주소 조회를 사용할 수 없습니다.")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            response = await client.get("https://dapi.kakao.com/v2/local/geo/coord2address.json",
                params={"x":point.lng,"y":point.lat},headers={"Authorization":"KakaoAK "+key})
            response.raise_for_status()
            documents = response.json()["documents"]
            doc = documents[0] if documents else {}
            road = doc.get("road_address") or {}
            address = road.get("address_name") or (doc.get("address") or {}).get("address_name")
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise ApiError(502, "MAP_PROVIDER", "주소를 불러오지 못했습니다. 지점을 다시 선택하세요.") from None
    if not address:
        raise ApiError(404, "NO_ADDRESS", "주소가 없는 지점입니다. 가까운 건물이나 도로를 선택하세요.")
    return {"name":road.get("building_name") or address, "address":address, "lat":point.lat, "lng":point.lng}


@router.post("/places", dependencies=[Depends(accounts.local_action)])
async def places(body: PlaceSearch):
    query = body.query.strip()
    if not query:
        raise ApiError(400, "EMPTY_PLACE", "장소명이나 주소를 입력하세요.")
    rest_key = os.getenv("KAKAO_REST_KEY", "").strip()
    if not rest_key:
        raise ApiError(503, "MAP_SETUP", "카카오 장소 검색을 사용할 수 없습니다.")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            docs = await transit.location_documents(client, query, rest_key)
        if body.eventVenue:
            docs = transit.venue_candidates(query, docs)
        points = map_points(docs)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        raise ApiError(502, "MAP_PROVIDER", "카카오 장소 검색에 실패했습니다. 다시 시도하세요.") from None
    return {"places":points, **map_config()}
