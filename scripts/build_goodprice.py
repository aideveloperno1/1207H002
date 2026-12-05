"""Build a nationwide good-price meal index from the ministry CSV and public shop map."""
import argparse
import csv
import hashlib
import json
import math
import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import httpx

MAP_URL = "https://www.goodprice.go.kr/bssh/selectMapData.json"
SOURCE = "https://www.data.go.kr/data/15172358/fileData.do"
OUT = Path(__file__).resolve().parents[1] / "data" / "national_meals.json"
BOUNDS = (32.9, 124.4, 38.75, 132.1)  # includes offshore islands
# Keys follow the source CSV. Older public map addresses still use former names.
PROVINCES = {}
for names in (
    "서울특별시 서울시 서울", "부산광역시 부산시 부산", "인천광역시 인천시 인천",
    "대구광역시 대구시 대구", "대전광역시 대전시 대전", "울산광역시 울산시 울산",
    "세종특별자치시 세종시 세종", "경기도 경기", "강원특별자치도 강원도 강원",
    "충청북도 충북", "충청남도 충남", "경상북도 경북", "경상남도 경남",
    "전북특별자치도 전라북도 전북", "제주특별자치도 제주도 제주",
    "전남광주통합특별시 광주광역시 광주 전라남도 전남 전남광주",
):
    canonical, *aliases = names.split()
    PROVINCES.update(dict.fromkeys([canonical, *aliases], canonical))

# Single-meal categories; preserve portion and ordering conditions in display names.
MEAL = re.compile(r"국밥|백반|정식|김밥|비빔밥|덮밥|보리밥|볶음밥|콩나물밥|쌈밥|돌솥밥|곤드레밥|"
                  r"국수|밀면|냉면|라면|쫄면|짜장|자장면|짬뽕|짬짜면|수제비|"
                  r"만둣?국|해장국|우거지국|선짓국|올갱이국|찌개|청국장|콩비지장|육개장|닭계장|"
                  r"갈비탕|곰탕|설렁탕|삼계탕|추어탕|황태탕|대구탕|대구지리|우거지탕|시래기탕|내장탕|"
                  r"돈까스|가스$|까스|카츠|가츠동|떡볶이|샌드위치|부리또|햄버거|파스타|샐러드|뷔페|제육볶음|"
                  r"초밥|국시|순대국|순댓국|우동|소바|모밀|칼제비|장터국|몸국|"
                  r"주먹밥|오므라이스|오무라이스|카레라이스|도시락|매운탕")
EXCLUDE = re.compile(r"추가|(?<!고)사리|공기밥|곱빼기만|[2-9]\s*인|[0-9]\s*[~～]\s*[0-9]\s*인|"
                     r"\d+\s*(?:g|그램)|어린이|유아|~\s*\d+세|초등학생용|사이드|소스만|"
                     r"후식|세트로\s*변경|주문\s*(?:시|후)|반\s*줄", re.I)


def menus(row):
    result = []
    for i in range(1, 5):
        name = row[f"착한가격메뉴 품목{i}"].strip()
        amount = row[f"착한가격메뉴 가격{i}"].strip().replace(",", "")
        # 1–2 digit amounts in this won column have ambiguous units. Never rescale them.
        if name and amount.isdecimal() and int(amount) >= 100:
            result.append({"name": name, "price": int(amount),
                           "meal": bool(MEAL.search(name)) and not EXCLUDE.search(name)})
    return sorted(result, key=lambda m: (m["price"], m["name"]))


def identity(name, address):
    address = " ".join(unicodedata.normalize("NFKC", address).split())
    street = re.search(r"(?:^|\s)([\w·.ㆍ-]+(?:로|길))\s+(\d+(?:-\d+)?)(?![\d-])", address)
    if not street:
        return None
    parts = address[:street.start()].split()
    province = PROVINCES.get(parts[0]) if parts else None
    shop = re.sub(r"[\W_]", "", unicodedata.normalize("NFKC", name)).casefold()
    if not shop or not province or (len(parts) == 1 and province != "세종특별자치시"):
        return None
    return (province, *parts[1:], street[1], street[2], shop)


def map_points(client, bounds=BOUNDS, depth=0):
    south, west, north, east = bounds
    params = {"swLat": south, "swLng": west, "neLat": north, "neLng": east, "level": 3}
    for attempt in range(3):
        try:
            response = client.post(MAP_URL, data=params)
            response.raise_for_status()
            break
        except (httpx.TransportError, httpx.HTTPStatusError) as error:
            if attempt == 2 or (isinstance(error, httpx.HTTPStatusError) and error.response.status_code < 500):
                raise
            time.sleep(2 ** attempt)
    data = response.json()
    if data["mode"] == "point":
        yield from data["items"]
        return
    if data["mode"] != "cluster" or depth >= 24:
        raise ValueError(f"공식 지도에서 업소 목록을 확인하지 못했습니다: {bounds}")
    if not data["clusters"]:
        return
    if north - south >= east - west:
        mid = (south + north) / 2
        halves = [(south, west, mid, east), (mid, west, north, east)]
    else:
        mid = (east + west) / 2
        halves = [(south, west, north, mid), (south, mid, north, east)]
    for half in halves:
        yield from map_points(client, half, depth + 1)


def coordinate_index(points):
    coords = defaultdict(set)
    for p in points:
        key = identity(p["bsshNm"], p.get("roadNm") or "")
        if key:
            try:
                pos = (float(p["lat"]), float(p["lot"]))
            except (TypeError, ValueError):
                continue
            south, west, north, east = BOUNDS
            if all(map(math.isfinite, pos)) and south <= pos[0] <= north and west <= pos[1] <= east:
                coords[key].add(pos)
    return coords


def build(rows, points):
    coords = coordinate_index(points)
    places = {}
    eligible = 0
    for row in rows:
        if row["구분"].strip() != "외식업":
            continue
        items = menus(row)
        if not any(m["meal"] for m in items):
            continue
        eligible += 1
        name, address = row["업소명"].strip(), row["주소"].strip()
        key = identity(name, address)
        if not key or key[0] != PROVINCES.get(row["광역"].strip()) or len(coords.get(key, ())) != 1:
            continue
        lat, lng = next(iter(coords[key]))
        uid = hashlib.sha256("|".join(key).encode()).hexdigest()[:16]
        places[uid] = dict(id=uid, name=name, address=address, region=key[0], lat=lat, lng=lng, menus=items)
    return eligible, list(places.values())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    with args.csv.open(encoding="utf-8-sig", newline="") as fp, httpx.Client(timeout=20) as client:
        rows = list(csv.DictReader(fp))
        eligible, places = build(rows, map_points(client))
    coverage = Counter(p["region"] for p in places)
    source_regions = {r["광역"].strip() for r in rows if r["구분"].strip() == "외식업"}
    missing = set(PROVINCES.values()) - coverage.keys()
    unknown = source_regions - PROVINCES.keys()
    if missing or unknown:
        raise SystemExit(f"누락 지역: {sorted(missing)}, 미등록 지역명: {sorted(unknown)}")
    output = {"asOf": args.as_of.isoformat(), "source": SOURCE,
              "mapSource": "https://www.goodprice.go.kr/bssh/bsshList.do", "places": places}
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(output, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    tmp.replace(OUT)
    print(f"전국 식사 메뉴 후보 {eligible}행, 주소·상호 일치 {len(places)}곳")
    print(dict(sorted(coverage.items())))
