"""Workplace neighbourhood housing costs from reported MOLIT contracts."""
import asyncio
import os
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from statistics import median
from typing import Literal
from urllib.parse import unquote
from xml.etree import ElementTree as ET

import httpx
from fastapi import APIRouter, Depends

from . import accounts
from .calendar_api import KST
from .public_cache import cached
from .errors import ApiError
from .kakao_map import Coordinates

router = APIRouter(prefix="/api/housing")
TYPES = {"apartment": "Apt", "officetel": "Offi", "villa": "RH", "house": "SH"}
AREAS = [30, 60, 85]
DEPOSITS = [500, 1000, 3000, 5000, 10000, 20000]


class HousingQuery(Coordinates):
    deal: Literal["monthly", "jeonse", "sale"]


def months_ending(today):
    first = today.replace(day=1)
    months = []
    for _ in range(3):
        months.append(first.strftime("%Y%m"))
        first = (first - timedelta(days=1)).replace(day=1)
    return months


async def neighbourhood(client, point):
    key = os.getenv("KAKAO_REST_KEY", "").strip()
    if not key:
        raise ApiError(503, "MAP_SETUP", "목적지 동네를 확인할 지도 설정이 필요합니다.")
    res = await client.get("https://dapi.kakao.com/v2/local/geo/coord2regioncode.json",
                           headers={"Authorization": "KakaoAK " + key}, params={"x": point.lng, "y": point.lat})
    res.raise_for_status()
    for doc in res.json()["documents"]:
        code = doc.get("code", "")
        name = doc.get("region_3depth_name")
        if doc.get("region_type") == "B" and name and len(code) == 10 and code.isdigit():
            label = " ".join(filter(None, [doc["region_1depth_name"], doc["region_2depth_name"], name]))
            return code[:5], name, label
    raise ApiError(422, "HOUSING_LOCATION", "목적지의 법정동을 확인하지 못했습니다.")


def amount(node, tag):
    try:
        value = Decimal((node.findtext(tag) or "").strip().replace(",", ""))
        return value if value.is_finite() and value >= 0 else None
    except InvalidOperation:
        return None


def contract(item, home, series, town):
    name = (item.findtext("umdNm") or "").strip()
    if name != town and not name.startswith(town + " "):
        return None
    if (item.findtext("cdealType") or "").strip() in {"O", "Y"} or (item.findtext("cdealDay") or "").strip():
        return None
    area = amount(item, "totalFloorAr" if home == "house" else "excluUseAr")
    if not area:
        return None
    deposit_band = None
    if series == "sale":
        deal = "sale"
        price = amount(item, "dealAmount")
    else:
        rent, deposit = amount(item, "monthlyRent"), amount(item, "deposit")
        if rent is None or deposit is None:
            return None
        deal = "monthly" if rent else "jeonse"
        price = rent if deal == "monthly" else deposit
        if deal == "monthly":
            deposit_band = bisect_right(DEPOSITS, deposit)
    if not price:
        return None
    return deal, bisect_right(AREAS, area), deposit_band, price


_gate = asyncio.Semaphore(3)

async def month_contracts(key, code, town, home, deal, month):
    async with _gate:
        return await _load_contracts(key,code,town,home,deal,month)

async def _load_contracts(key, code, town, home, deal, month):
    suffix = TYPES[home] + ("Trade" if deal == "sale" else "Rent")
    if suffix == "RHTrade":
        suffix = "RHTrade2"
    service = "RTMSDataSvc" + suffix
    url = f"https://apis.data.go.kr/1613000/{service}/get{service}"
    params = {"serviceKey": key, "LAWD_CD": code, "DEAL_YMD": month, "numOfRows": 1000, "pageNo": 1}
    result, received = [], 0
    async with httpx.AsyncClient(timeout=12) as client:
        while True:
            res = await client.get(url, params=params)
            if res.status_code in {401, 403}:
                raise ApiError(503, "HOUSING_AUTH", "국토부 실거래가 인증키와 해당 자료의 활용 승인을 확인해 주세요.")
            res.raise_for_status()
            root = ET.fromstring(res.content)
            status = (root.findtext(".//resultCode") or "").strip()
            if status in {"03", "003"}:
                return result
            if status not in {"00", "000"}:
                raise ApiError(502, "HOUSING_PROVIDER", "국토부에서 거래 자료를 제공하지 않았습니다. 활용 승인 및 조회 한도를 확인해 주세요.")
            total = int(root.findtext(".//totalCount", ""))
            items = root.findall("./body/items/item")
            result.extend(row for item in items if (row := contract(item, home, deal, town)) is not None)
            received += len(items)
            if received >= total:
                return result
            if not items:
                raise ValueError("Incomplete MOLIT response")
            params["pageNo"] += 1


def summarize(rows, deal):
    prices = defaultdict(list)
    for kind, area, deposit, price in rows:
        if kind == deal:
            prices[area, deposit].append(price)
    return [dict(area=area, deposit=deposit, count=len(values), low=min(values),
                 middle=median(values), high=max(values))
            for (area, deposit), values in sorted(prices.items())]


@router.post("/prices", dependencies=[Depends(accounts.local_action)])
async def prices(query: HousingQuery):
    key = unquote(os.getenv("MOLIT_API_KEY", "").strip())
    if not key:
        raise ApiError(503, "HOUSING_SETUP", "국토부 실거래가 API 연결을 준비 중입니다.")
    months = months_ending(datetime.now(KST).date())
    try:
        async with httpx.AsyncClient(timeout=6) as client:
            code, town, label = await neighbourhood(client, query)
    except (httpx.HTTPError, ValueError, KeyError):
        raise ApiError(502, "HOUSING_REGION", "목적지 동네를 불러오지 못했습니다. 다시 조회해 주세요.") from None
    series = "sale" if query.deal == "sale" else "rent"

    async def load_home(home):
        rows = []
        try:
            for month in months:
                args = (code, town, home, series, month)
                rows.extend(await cached(("housing", *args), lambda args=args: month_contracts(key, *args)))
        except (httpx.HTTPError, ET.ParseError, ValueError, ApiError):
            # Never present a partial three-month range as a complete sample.
            return {"home": home, "unavailable": True, "groups": []}
        return {"home": home, "unavailable": False, "groups": summarize(rows, query.deal)}

    homes = await asyncio.gather(*(load_home(home) for home in TYPES))
    return {"region": label, "fromMonth": months[-1], "toMonth": months[0],
            "areaLimits": AREAS, "depositLimits": DEPOSITS, "homes": homes}
