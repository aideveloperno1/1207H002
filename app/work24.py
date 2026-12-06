"""고용24 채용정보목록. The authentication key stays on the server."""
import os
import logging
import re
from typing import Literal
from urllib.parse import urlparse
from xml.etree import ElementTree

import httpx
from fastapi import APIRouter, Query
from .errors import ApiError

router = APIRouter(prefix="/api/jobs")
LIST_URL = "https://www.work24.go.kr/cm/openApi/call/wk/callOpenApiSvcInfo210L01.do"
PAGE_SIZE = 12


def parse_list(payload):
    root = ElementTree.fromstring(payload)
    message = (root.findtext("error") or "").strip()
    if "개인회원은 사용할 수 없는" in message:
        raise ApiError(403,"WORK24_ACCOUNT_TYPE",
                       "고용24에서 개인회원 키의 채용정보 API 이용을 제한했습니다. 기업회원으로 승인된 채용정보 인증키가 필요합니다.")
    if root.tag != "wantedRoot" or root.findtext("total") is None or root.findtext("error"):
        raise ValueError("Unexpected Work24 response")
    total = int(root.findtext("total"))
    jobs = []
    for row in root.findall("wanted"):
        def field(key):
            return (row.findtext(key) or "").strip()
        url = field("wantedInfoUrl")
        parsed = urlparse(url)
        official = parsed.hostname in {"www.work24.go.kr","work24.go.kr","m.work24.go.kr",
                                      "www.work.go.kr","work.go.kr"}
        address = field("basicAddr") or field("strtnmCd")
        if address.isdecimal():
            address = ""
        jobs.append({"id":field("wantedAuthNo"),"title":field("title"),"company":field("company"),
                     "region":field("region"),"address":address,"deadline":field("closeDt"),
                     "url":url if official and parsed.scheme in {"https","http"} else None})
    return total, jobs


@router.get("")
async def search(keyword: str = Query("", max_length=100), page: int = Query(1, ge=1, le=1000)):
    key = os.getenv("WORK24_AUTH_KEY","").strip()
    if not key:
        raise ApiError(503,"WORK24_SETUP","고용24 인증키 연결을 기다리고 있습니다.")
    params = {"authKey":key,"callTp":"L","returnType":"XML","startPage":page,"display":PAGE_SIZE}
    if keyword.strip():
        params["keyword"] = keyword.strip()
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            res = await client.get(LIST_URL,params=params)
            res.raise_for_status()
            total, items = parse_list(res.content)
    except (httpx.HTTPError,ElementTree.ParseError,ValueError):
        raise ApiError(502,"WORK24_UPSTREAM","고용24 조회에 실패했습니다. 인증키 승인 상태를 확인하거나 잠시 후 다시 조회하세요.") from None
    return {"source":"고용24 채용정보 API","items":items,"total":total,"page":page,
            "hasNext":page<1000 and page*PAGE_SIZE<total}


async def provider_xml(code, expected_root, **params):
    key = os.getenv("WORK24_AUTH_KEY", "").strip()
    if not key:
        raise ApiError(503, "WORK24_SETUP", "고용24 인증키 연결을 기다리고 있습니다.")
    url = f"https://www.work24.go.kr/cm/openApi/call/wk/callOpenApiSvcInfo210{code}.do"
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(url, params={
                "authKey": key, "returnType": "XML", "callTp": code[0], **params,
            })
            response.raise_for_status()
            root = ElementTree.fromstring(response.content)
    except (httpx.HTTPError, ElementTree.ParseError) as exc:
        upstream = getattr(exc, "response", None)
        logging.getLogger(__name__).warning(
            "Work24 %s failed: %s, status=%s", code, type(exc).__name__,
            upstream.status_code if upstream is not None else None,
        )
        raise ApiError(502, "WORK24_UPSTREAM", "고용24 응답을 받지 못했습니다. 잠시 후 다시 조회하세요.") from None
    if root.tag != expected_root or root.find("error") is not None:
        raise ApiError(502, "WORK24_UPSTREAM", "고용24에서 요청한 자료를 제공하지 않았습니다.")
    return root


def field(row, name):
    return (row.findtext(name) or "").strip()


def opening(row):
    link = field(row, "empWantedHomepgDetail")
    return {
        "id": field(row, "empSeqno"), "title": field(row, "empWantedTitle"),
        "company": field(row, "empBusiNm"), "type": field(row, "empWantedTypeNm"),
        "start": field(row, "empWantedStdt"), "end": field(row, "empWantedEndt"),
        "url": link if link.startswith(("https://", "http://")) else None,
    }


def event(row):
    return {
        "id": field(row, "eventNo"), "title": field(row, "eventNm"),
        "areaCode": field(row, "areaCd"), "region": field(row, "area"),
        "period": field(row, "eventTerm"),
    }


@router.get("/{feed}")
async def feed_list(feed: Literal["openings", "events"], keyword: str = Query("", max_length=100),
                    page: int = Query(1, ge=1, le=1000)):
    if feed == "openings":
        code, root_name, row_name, search_key = "L21", "dhsOpenEmpInfoList", "dhsOpenEmpInfo", "empWantedTitle"
        mapper = opening
    else:
        code, root_name, row_name, search_key = "L11", "empEvList", "empEvent", "keyword"
        mapper = event
    params = {"startPage": page, "display": PAGE_SIZE}
    if keyword.strip():
        params[search_key] = keyword.strip()
    root = await provider_xml(code, root_name, **params)
    count = field(root, "total")
    if not count.isdecimal():
        raise ApiError(502, "WORK24_UPSTREAM", "고용24에서 조회 건수를 확인하지 못했습니다.")
    total = int(count)
    return {"total": total, "items": [mapper(row) for row in root.findall(row_name)],
            "page": page, "hasNext": page < 1000 and page * PAGE_SIZE < total}


def venue(place):
    lines = [line.strip() for line in place.splitlines() if line.strip()]
    if not lines or re.search(r"온라인|비대면", place):
        return ""
    marked = re.search(r"(?:면접장소|행사장소|장소)\s*[:：]\s*([^\n\r]+)", place)
    line = marked[1].strip() if marked else lines[0]
    if len(line)>120 or re.search(r"일시|사전접수|홈페이지|https?://", line) and not marked:
        return ""
    address = re.search(r"\(([^()]*(?:로|길)\s*\d+[^()]*)\)", line)
    if address:
        return address[1].strip()
    return re.split(r"\s+(?:지하\s*)?\d+층", line)[0].rstrip(" ,")


@router.get("/events/{event_id}")
async def event_detail(event_id: str, area: str = Query(min_length=1, max_length=20)):
    root = await provider_xml("D11", "empEventDtl", eventNo=event_id, areaCd=area)
    return {"period": field(root, "eventTerm"), "place": field(root, "eventPlc"), "destination": venue(field(root, "eventPlc")),
            "directions": field(root, "visitPath"), "contact": field(root, "inqTelNo")}
