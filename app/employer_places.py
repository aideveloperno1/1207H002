"""Look up employer sites within the recruitment notice's published locality."""
import asyncio
import os
import re

import httpx

from .opening_facts import REGIONS


def locality_parts(value):
    parts = value.split()
    if not 1 <= len(parts) <= 5:
        return []
    first = re.sub(r"(?:통합특별시|특별자치시|특별자치도|특별시|광역시|도)$", "", parts[0])
    if first in REGIONS:
        parts[0] = REGIONS[first]
        rest = parts[1:]
    else:
        rest = parts
    if not all(re.fullmatch(r"[가-힣0-9·]{1,15}(?:시|군|구|읍|면|동|리)", p) for p in rest):
        return []
    return parts


def employer_name(value):
    return re.sub(r"\s+|\(주\)|㈜|주식회사", "", value).casefold()


def matching_places(company, region, docs):
    required = set(locality_parts(region))
    matches = {}
    org = employer_name(company)
    for doc in docs:
        road = doc.get("road_address_name") or doc.get("address_name")
        if not road or not org or not required:
            continue
        tokens = set()
        for address in (road,doc.get("address_name") or ""):
            parts = address.split()
            if parts:
                tokens.update((locality_parts(parts[0]) or [parts[0]]) + parts[1:])
        if not required.issubset(tokens):
            continue
        name = doc.get("place_name") or ""
        normalized = employer_name(name)
        if normalized == org:
            rank = 0
        elif normalized.startswith(org) and re.fullmatch(
                r"본사|본점|본관|본교|본원|사옥|빌딩|[가-힣0-9]{0,12}캠퍼스|[가-힣0-9]{1,8}(?:분원|지원|지부|지사|지점|공장|사업장)", normalized[len(org):]):
            rank = 1
        else:
            continue
        if road not in matches or rank < matches[road][0]:
            matches[road] = (rank, {"name":name,"address":road,"region":region})
    return [item for _,item in sorted(matches.values(),key=lambda pair:pair[0])]


def lookup_regions(detail):
    areas = []
    covered = []
    for place in detail["workplaces"]:
        for name in re.split(r"[,/·|]",place["name"]):
            name = name.strip()
            parts = locality_parts(name)
            if not place["destination"] and parts:
                areas.append(name)
                covered.append(parts)
            elif place["destination"]:
                words = place["destination"].split()
                if words:
                    covered.append((locality_parts(words[0]) or [words[0]]) + words[1:])
    for region in detail["regions"]:
        parts = locality_parts(region)
        if parts and not any(existing[:len(parts)] == parts for existing in covered):
            areas.append(region)
    return list(dict.fromkeys(areas))


async def employer_candidates(company, detail, branch=""):
    regions = lookup_regions(detail)
    if not regions:
        return [], "unused", []
    key = os.getenv("KAKAO_REST_KEY")
    if not key or not company:
        return [], "unavailable", [{"region":r,"status":"unavailable"} for r in regions]
    gate = asyncio.Semaphore(3)
    async with httpx.AsyncClient(timeout=5) as client:
        async def lookup(region):
            query = " ".join([*locality_parts(region), company, branch]).strip()
            async with gate:
                try:
                    response = await client.get("https://dapi.kakao.com/v2/local/search/keyword.json",
                        params={"query":query,"size":15},headers={"Authorization":"KakaoAK "+key})
                    response.raise_for_status()
                    return matching_places(company,region,response.json()["documents"])
                except (httpx.HTTPError,KeyError,ValueError):
                    return None
        groups = await asyncio.gather(*(lookup(region) for region in regions))
    places = {p["address"]:p for group in groups if group for p in group}
    states = [{"region":r, "status":("unavailable" if group is None else "found" if group else "missing")}
              for r,group in zip(regions,groups,strict=True)]
    return list(places.values()), "unavailable" if None in groups else "searched", states
