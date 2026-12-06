"""Discover domestic booking pages for nearby, geocoded accommodation."""
import asyncio
from collections import defaultdict
from html.parser import HTMLParser
import re
from urllib.parse import urlencode, urlsplit

import httpx
from fastapi import APIRouter, Depends
from bs4 import BeautifulSoup

from . import stay_guide
from .accounts import local_action
from .public_cache import cached
from .lodgings import Nearby, normalized_name, page_of_places
from .posting_page import read_public_page, visible_text

router = APIRouter(prefix="/api/lodgings", dependencies=[Depends(local_action)])
PLATFORMS = {
    "네이버 예약": ("booking.naver.com", "네이버 예약"),
    "여기어때": ("www.yeogi.com", "site:yeogi.com"),
    "NOL(야놀자)": ("nol.yanolja.com", "site:nol.yanolja.com"),
}

def detail_url(url, platform):
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.username or parts.password or parts.port:
            return None
        host, path = parts.hostname, parts.path.rstrip("/")
    except (TypeError, ValueError):
        return None
    if platform == "네이버 예약":
        if host in {"booking.naver.com", "m.booking.naver.com"} and re.fullmatch(r"/booking/(?:3|5)/biz/\d+", path):
            return "https://" + host + path
        if host in {"m.place.naver.com", "pcmap.place.naver.com"} and re.fullmatch(r"/accommodation/\d+/(?:room|booking)", path):
            return "https://" + host + path
    elif host == PLATFORMS[platform][0] or (platform == "여기어때" and host == "yeogi.com"):
        pattern = r"/domestic-accommodations/\d+" if platform == "여기어때" else r"/stay/domestic/\d+"
        if re.fullmatch(pattern, path):
            return "https://" + PLATFORMS[platform][0] + path
    return None


class ResultLinks(HTMLParser):
    """Keep evidence attached to the result URL, never text from adjacent properties."""
    def __init__(self, platform):
        super().__init__()
        self.platform = platform
        self.labels = defaultdict(list)
        self.url = None
        self.words = []

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.url = detail_url(dict(attrs).get("href") or "", self.platform)
            self.words = []

    def handle_data(self, text):
        if self.url:
            self.words.append(text)

    def handle_endtag(self, tag):
        if tag == "a" and self.url:
            self.labels[self.url].append("".join(self.words))
            self.url = None


def street_match(address, text):
    street = re.search(r"([가-힣A-Za-z0-9·]+(?:로|길|동|리)\s*\d+(?:-\d+)?)", address)
    return bool(street and re.search(re.escape(re.sub(r"\s+", "", street[1])) + r"(?![\d-])",
                                     re.sub(r"\s+", "", text)))


def name_match(name, title):
    needle = normalized_name(name)
    if len(needle) < 2:
        return False
    pattern = re.escape(needle) + (r"(?![0-9])" if needle[-1].isdigit() else "")
    return bool(re.search(pattern, normalized_name(title)))


def select_result(row, labels):
    region = row["address"].split()[0].replace("특별자치도", "").replace("광역시", "").replace("특별시", "")
    exact, possible = [], []
    for url, texts in labels.items():
        if not any(name_match(row["name"], text) for text in texts):
            continue
        if street_match(row["address"], " ".join(texts)):
            exact.append(url)
        elif any(region in text and name_match(row["name"], text) for text in texts):
            possible.append(url)
    candidates = exact or possible
    return candidates[0] if len(candidates) == 1 else None


def search_term(platform, row):
    region = row["address"].split()[0].replace("광역시", "").replace("특별시", "")
    return f'{region} {row["name"]} {PLATFORMS[platform][1]}'


async def indexed_links(client, platform, row):
    query = search_term(platform, row)
    labels = defaultdict(list)
    queries = [query]
    if platform == "네이버 예약":
        queries.append(query + " site:booking.naver.com")
    for term in queries:
        response = await client.get("https://search.naver.com/search.naver", params={"query":term})
        response.raise_for_status()
        parser = ResultLinks(platform)
        parser.feed(response.text)
        for url, titles in parser.labels.items():
            labels[url].extend(titles)
        if select_result(row, labels):
            break
    return labels


def page_matches(html, row):
    soup = BeautifulSoup(html, "html.parser")
    headings = [node.get_text(" ", strip=True) for node in soup.select("title,h1")]
    text = visible_text(html)
    region = row["address"].split()[0][:2]
    return (any(name_match(row["name"], heading) for heading in headings)
            and region in text and street_match(row["address"], text))


async def lookup_booking(row, sources):
    async with httpx.AsyncClient(timeout=4) as client:
        indexed = await asyncio.gather(*(indexed_links(client, p, row) for p in PLATFORMS), return_exceptions=True)
    for platform, labels in zip(PLATFORMS, indexed):
        candidates = [detail_url(url, platform) for url in sources]
        if isinstance(labels, dict):
            candidate = select_result(row, labels)
            if candidate:
                candidates.append(candidate)
        for url in dict.fromkeys(filter(None, candidates)):
            html = await read_public_page(url, mode="booking")
            if html and page_matches(html, row):
                return {"platform":platform,"url":url}
    return None


class GuideQuery(Nearby):
    registryOnly: bool = False


@router.post("/domestic")
async def domestic(body: GuideQuery):
    slots = asyncio.Semaphore(3)

    async def enrich(row, guides):
        guide = guides.get(row["id"], {})
        kind = row["stayType"]
        if kind == "기타 숙소":
            kind = guide.get("kind") or kind
        if body.stayType not in {"전체", kind}:
            return None
        async def find():
            async with slots:
                return await lookup_booking(row, guide.get("sources", []))
        booking = await cached(("booking-link", row["id"], row["address"], tuple(guide.get("sources", []))), find)
        source = next(iter(guide.get("sources", [])), None) if kind != row["stayType"] else None
        return {**row, "stayType":kind, "typeSource":source, "booking":booking, "searchUrl":"https://search.naver.com/search.naver?" +
                urlencode({"query":row["name"]+" "+row["address"]+" 숙소 예약"})}

    # Keep the cursor on the distance-ordered candidate stream when AI reclassifies
    # a place. Skip sparse batches before asking the user to load more.
    registry_only = body.registryOnly or (body.page == 1 and not stay_guide.available())
    for page in range(body.page, min(body.page+3, 10001)):
        query = body.model_copy(update={"page":page})
        catalog = await page_of_places(query, include_unknown=not registry_only)
        rows = catalog["items"]
        if registry_only:
            guides, status = {}, "등록 정보 기준"
        else:
            guides, status = await stay_guide.nearby_guide(rows, query)
            if body.page == page == 1 and not guides and not stay_guide.available():
                registry_only = True
                catalog = await page_of_places(query, include_unknown=False)
                rows = catalog["items"]
        batch = await asyncio.gather(*(enrich(row, guides) for row in rows))
        items = sorted((r for r in batch if r),key=lambda r:(r["distance"], r["id"]))
        if items or not catalog["hasMore"]:
            break
    has_more = catalog["hasMore"] and page < 10000
    return {"items":items, "hasMore":has_more, "nextPage":page+1 if has_more else None,
            "guideStatus":status, "registryOnly":registry_only}
