"""Build registered lodging rates from the ministry CSV and verified official map points."""
import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

import httpx

from scripts.build_goodprice import PROVINCES, SOURCE, coordinate_index, identity, map_points

OUT = Path(__file__).resolve().parents[1] / "data" / "national_lodgings.json"
EXCLUDED = re.compile(r"대실|시간|월세|달방|한달|개월|주일|주간권|추가|연박|식사|조식만|월방|(?:[2-9]|[1-9]\d+)(?:박|일권)")
PERSON = re.compile(r"인당|1인가격|1인당|1베드|인실1인$|도미토리.*1인$")
ROOM = re.compile(r"객실|독채|[0-9]+인[0-9]+실|일반실|특실|싱글룸|더블룸|스탠다드|평형|디럭스|트윈|개인실|[0-9]+호|1인실")
EXPLICIT_NIGHT = re.compile(r"1박|1일숙박|숙박\(1일\)")


def registered_rates(row):
    rates = []
    for i in range(1, 5):
        name = row[f"착한가격메뉴 품목{i}"].strip()
        raw = row[f"착한가격메뉴 가격{i}"].strip().replace(",", "")
        compact = re.sub(r"\s+", "", name)
        if not name or not raw.isdecimal() or int(raw) < 100 or EXCLUDED.search(compact):
            continue
        if PERSON.search(compact):
            unit = "1인"
        elif "도미토리" not in compact and ROOM.search(compact):
            unit = "객실 1실"
        else:
            unit = "단위 확인"
        # Repeated nights use the same stated occupancy and room conditions.
        budget = unit != "단위 확인" and bool(EXPLICIT_NIGHT.search(compact)) and not re.search(
            r"평일|주말|주중|금요일|토요일|일요일|성수기|한정|제외", compact)
        rates.append({"name": name, "price": int(raw), "unit": unit, "nightBudget": budget})
    return sorted(rates, key=lambda r: (r["price"], r["name"]))


def build(rows, points):
    points = [p for p in points if "숙박" in (p.get("indutyNm") or "")]
    coords = coordinate_index(points)
    shop_ids = defaultdict(set)
    for point in points:
        key = identity(point["bsshNm"], point.get("roadNm") or "")
        number = str(point.get("bsshSn") or "")
        if key and number.isdecimal():
            shop_ids[key].add(number)
    coverage = defaultdict(Counter)
    places = {}
    for row in rows:
        if not any("숙박" in row[k] for k in ("업종1(대분류)", "업종2(세분류)")):
            continue
        region = row["광역"].strip()
        stats = coverage[region]
        stats["candidates"] += 1
        rates = registered_rates(row)
        if not rates:
            stats["noRate"] += 1
            continue
        name, address = row["업소명"].strip(), row["주소"].strip()
        key = identity(name, address)
        if not key or key[0] != PROVINCES.get(region) or len(coords[key]) != 1:
            stats["unmatched"] += 1
            continue
        lat, lng = next(iter(coords[key]))
        uid = hashlib.sha256("|".join(key).encode()).hexdigest()[:16]
        if uid in places:
            raise ValueError(f"중복 숙박업소 확인 필요: {name} {address}")
        places[uid] = dict(id=uid, name=name, address=address, region=region, lat=lat, lng=lng, rates=rates)
        if len(shop_ids[key]) == 1:
            number = next(iter(shop_ids[key]))
            places[uid]["url"] = "https://www.goodprice.go.kr/bssh/bsshInfo.do?bsshSn=" + number
        stats["published"] += 1
    return {"places": list(places.values()), "coverage": coverage}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--map-points", type=Path, help="기존 공식 지도 응답 JSON 배열")
    args = parser.parse_args()
    with args.csv.open(encoding="utf-8-sig", newline="") as fp, httpx.Client(timeout=20) as client:
        points = json.loads(args.map_points.read_text(encoding="utf-8")) if args.map_points else map_points(client)
        snapshot = build(csv.DictReader(fp), points)
    if not snapshot["places"]:
        raise SystemExit("공식 좌표와 대조한 숙소가 없어 기존 파일을 유지합니다.")
    snapshot.update(asOf=args.as_of.isoformat(), source=SOURCE, mapSource="https://www.goodprice.go.kr/bssh/bsshList.do")
    temp = OUT.with_suffix(".tmp")
    temp.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    temp.replace(OUT)
    print(len(snapshot["places"]), dict(snapshot["coverage"]))
