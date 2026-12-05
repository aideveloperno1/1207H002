import asyncio
import math
import os
import re
import unicodedata
from datetime import datetime, timezone

import httpx
from . import agent


LONG_DISTANCE = {"EXPRESSBUS":"고속·시외버스","TRAIN":"열차","AIRPLANE":"항공","FERRY":"선박"}
QUOTA = "TMAP 교통비 조회 한도 소진"
NO_ROUTE = {11:"출발지와 도착지가 가까워 대중교통 경로 없음",12:"출발지 주변 정류장 미확인",
            13:"도착지 주변 정류장 미확인",14:"TMAP에서 해당 구간의 대중교통 경로를 찾지 못함",
            23:"TMAP 서비스 지역 밖",31:"TMAP 경로 탐색 시간 초과"}


class LocationChoice(ValueError):
    def __init__(self, choices):
        super().__init__("출발지가 여러 곳입니다. 주소를 선택하세요.")
        self.choices=choices


def route_fare(route):
    regular = (route.get("fare") or {}).get("regular") or {}
    fare = regular.get("totalFare")
    currency = (regular.get("currency") or {}).get("currencyCode", "KRW")
    if (type(fare) in (int, float) and math.isfinite(fare) and fare > 0
            and fare == int(fare) and currency == "KRW"):
        return int(fare)
    return None


def map_point(lon, lat):
    try:
        lng, lat = float(lon), float(lat)
    except (TypeError, ValueError, OverflowError):
        return None
    # Domestic TMAP routes, including offshore islands. Reject flipped or empty coordinates.
    if 32 <= lat <= 39 and 124 <= lng <= 132.5:
        return [lat, lng]
    return None


def leg_geometry(leg):
    geometry = {}
    for source, key in (("start", "startPoint"), ("end", "endPoint")):
        stop = leg.get(source) or {}
        point = map_point(stop.get("lon"), stop.get("lat"))
        if point:
            geometry[key] = point
    shapes = [leg.get("passShape")]
    if leg.get("mode") == "WALK" and leg.get("steps"):
        shapes = leg["steps"]
    paths = []
    for shape in shapes:
        line = shape.get("linestring") if isinstance(shape, dict) else None
        if not isinstance(line, str):
            continue
        path = []
        for pair in line.split():
            values = pair.split(",")
            point = map_point(*values) if len(values) == 2 else None
            if point is None:
                if len(path) >= 2:
                    paths.append(path)
                path = []
            elif not path or path[-1] != point:
                path.append(point)
        if len(path) >= 2:
            paths.append(path)
    if paths:
        geometry["paths"] = paths
    return geometry


def route_legs(route, *, compare):
    steps, segments = [], []
    for leg in route.get("legs") or []:
        if not isinstance(leg, dict):
            continue
        mode = leg.get("mode")
        name = leg.get("route")
        # The provider uses both 'lane' and 'Lane' for interchangeable lines.
        lanes = leg.get("lane") or leg.get("Lane") or []
        alternatives = [lane["route"] for lane in lanes if isinstance(lane, dict)
                        and lane.get("service") != 0 and isinstance(lane.get("route"), str)]
        if compare and mode != "WALK" and leg.get("service") == 0:
            if not alternatives:
                return None, []
            name = alternatives[0]
        lines = list(dict.fromkeys(line for line in [name, *alternatives] if line))
        steps.append({
            "mode": mode, "lines": lines,
            "from": (leg.get("start") or {}).get("name"),
            "to": (leg.get("end") or {}).get("name"),
            **(leg_geometry(leg) if compare else {}),
        })
        price = leg.get("routePayment")
        if mode in LONG_DISTANCE and type(price) is int and price > 0:
            segments.append({"name": name or LONG_DISTANCE[mode], "fare": price})
    return steps, segments


def fastest(itineraries, *, compare=False):
    candidates = []
    for route in itineraries:
        if not isinstance(route, dict):
            continue
        seconds = route.get("totalTime")
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds <= 0:
            continue
        fare = route_fare(route)
        transfers = route.get("transferCount")
        walk = route.get("totalWalkTime")
        steps, segments = route_legs(route, compare=compare)
        if steps is None:
            continue
        candidates.append({
            "seconds": seconds, "minutes": math.ceil(seconds / 60), "oneWay": fare,
            "roundTrip": fare * 2 if fare is not None else None, "segmentFares": segments,
            "transfers": transfers if type(transfers) is int and transfers >= 0 else None,
            "walkMinutes": math.ceil(walk / 60) if type(walk) is int and walk >= 0 else None,
            "legs": steps,
        })
    if not candidates:
        return {"status": "대중교통 경로 미확인"}

    # Stable tie breaks also make coinciding recommendations refer to one itinerary.
    candidates.sort(key=lambda r: (r["seconds"], r["oneWay"] or math.inf,
                                    r["transfers"] if r["transfers"] is not None else math.inf))
    first = candidates[0]
    result = {key: first[key] for key in ("minutes", "oneWay", "roundTrip", "segmentFares")}
    result.update(status="조회 완료" if first["oneWay"] else "전체 운임 미제공",
                  source="TMAP", at=datetime.now(timezone.utc).isoformat())
    if compare:
        options = [first]
        first["labels"] = ["빠른 경로"]
        for metric, label in (("oneWay", "저렴한 경로"), ("transfers", "환승 적은 경로")):
            known = [r for r in candidates if r[metric] is not None]
            if known:
                best = min(known, key=lambda r: r[metric])
                if first[metric] is None or best[metric] < first[metric]:
                    if best not in options:
                        options.append(best)
                    best.setdefault("labels", []).append(label)
        result["routes"] = options
    return result


def route_response(response, *, compare=False):
    if response.status_code in (401,403):
        return {"status":"TMAP 인증 또는 이용 권한 확인 필요"}
    if response.status_code==429:
        try:
            exhausted=response.json().get("error",{}).get("code")=="QUOTA_EXCEEDED"
        except (ValueError,AttributeError):
            exhausted=False
        return {"status":QUOTA if exhausted else "TMAP 요청이 많아 일시적으로 조회 제한","rateLimited":True}
    data=response.json()
    code=str((data.get("result") or {}).get("status",""))
    if code.isdecimal() and int(code) in NO_ROUTE:
        return {"status":NO_ROUTE[int(code)]}
    response.raise_for_status()
    return fastest(data["metaData"]["plan"]["itineraries"], compare=compare)


async def location_documents(client, text, key):
    for method in ("address","keyword"):
        response=await client.get(f"https://dapi.kakao.com/v2/local/search/{method}.json",
            params={"query":text,"size":5},headers={"Authorization":"KakaoAK "+key})
        response.raise_for_status()
        docs=response.json()["documents"]
        if docs:
            return docs
    return []


def venue_candidates(query, docs):
    name = "".join(query.split()).casefold()
    return [doc for doc in docs if doc.get("address_type") in {"REGION_ADDR","ROAD_ADDR"}
            or (doc.get("place_name") and "".join(doc["place_name"].split()).casefold()==name)]


def institution_name(text):
    name = "".join(unicodedata.normalize("NFKC", text).casefold().split())
    # Only institution-type synonyms are interchangeable. Keep the locality and branch.
    name = re.sub(r"고용복지(?:플러스|\+)?센터", "고용센터", name)
    return re.sub(r"대학교$", "대", name)


async def public_venue_candidates(client, text, key):
    docs = await location_documents(client,text,key)
    identity = institution_name(text)
    metro = re.match(r"^(서울|대전|부산|울산|인천|대구|광주|세종)(?:동부|서부|남부|북부)?고용센터$",identity)
    def city_matches(doc):
        if not metro:
            return True
        address = doc.get("road_address_name") or doc.get("address_name") or ""
        if metro[1] == "광주":
            return bool(re.match(r"^(?:전남광주통합특별시|광주광역시|광주)\s+(?:동구|서구|남구|북구|광산구)\s", address))
        return address.startswith(metro[1])
    exact = [doc for doc in venue_candidates(text,docs) if city_matches(doc)]
    if exact:
        return exact, "exact"
    if not text or len(text)>100 or re.search(r"\d|https?://",text):
        return [], "unresolved"
    proposed = await agent.venue_search_name(text)
    def corroborated(doc):
        address = doc.get("road_address_name") or doc.get("address_name") or ""
        return (doc.get("id") and address and city_matches(doc)
                and identity==institution_name(doc.get("place_name") or ""))
    matches = {doc["id"]:doc for doc in docs if corroborated(doc)}
    verified_proposal = bool(proposed and institution_name(proposed)==identity)
    if verified_proposal and not any(
            "".join(doc["place_name"].split()).casefold()=="".join(proposed.split()).casefold()
            for doc in matches.values()):
        extra = await location_documents(client,proposed,key)
        matches.update({doc["id"]:doc for doc in extra if corroborated(doc)})
    if len(matches)!=1:
        return list(matches.values()), "ambiguous" if matches else "unresolved"
    return list(matches.values()), "ai_alias" if verified_proposal else "alias"


async def geocode(client, text, key, origin=False, event_venue=False):
    if event_venue:
        docs,_=await public_venue_candidates(client,text,key)
        if len(docs)!=1:
            return None
    else:
        docs=await location_documents(client,text,key)
    if not docs:
        return None
    choices=list(dict.fromkeys(d.get("road_address_name") or d.get("address_name") for d in docs))
    if len(choices)>1:
        if origin:
            raise LocationChoice([c for c in choices if c])
        return None
    doc=docs[0]
    return {"x":doc["x"],"y":doc["y"],"address":doc.get("address_name") or doc.get("road_address_name") or ""}


async def origin_address(text):
    key=os.getenv("KAKAO_REST_KEY")
    if not key:
        return ""
    try:
        async with httpx.AsyncClient(timeout=4) as client:
            place=await geocode(client,text,key,origin=True)
            return place["address"] if place else ""
    except LocationChoice:
        raise
    except (httpx.HTTPError,KeyError,ValueError,TypeError):
        return ""


async def lookup_many(origin, destinations, *, event_venue=False, compare=False):
    if not destinations:
        return {}
    def unavailable(message):
        return {address:{"status":message} for address in destinations}
    kakao,tmap=os.getenv("KAKAO_REST_KEY"),os.getenv("TMAP_APP_KEY")
    if not kakao or not tmap:
        return unavailable("지도 API 미설정")
    async with httpx.AsyncClient(timeout=4) as client:
        try:
            src=await geocode(client,origin,kakao,origin=True)
        except LocationChoice:
            raise
        except (httpx.HTTPError,KeyError,ValueError,TypeError):
            return unavailable("출발지 조회 실패")
        if not src:
            return unavailable("출발지를 찾지 못함")
        gate=asyncio.Semaphore(4)
        limit_result=None
        async def one(address):
            nonlocal limit_result
            try:
                async with gate:
                    if limit_result is not None:
                        return address,limit_result
                    dst=await geocode(client,address,kakao,event_venue=event_venue)
                    if dst is None:
                        return address,{"status":"도착지 확인 필요"}
                    if limit_result is not None:
                        return address,limit_result
                    response=await client.post("https://apis.openapi.sk.com/transit/routes",
                        headers={"appKey":tmap},json={"startX":src["x"],"startY":src["y"],
                        "endX":dst["x"],"endY":dst["y"],"count":5,"lang":0,"format":"json"},timeout=12)
                    result=route_response(response, compare=compare)
                    if result.get("rateLimited"):
                        limit_result=result
                    return address,result
            except httpx.TimeoutException:
                return address,{"status":"지도·대중교통 API 응답 시간 초과"}
            except (httpx.HTTPError,ValueError,TypeError,KeyError,TimeoutError,AttributeError):
                return address,{"status":"대중교통 경로 조회 실패"}
        return dict(await asyncio.gather(*(one(d) for d in sorted(set(destinations)))))
