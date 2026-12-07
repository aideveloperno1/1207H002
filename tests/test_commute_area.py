import asyncio
from unittest.mock import AsyncMock

import pytest

from app import commute_area, matching
from app.errors import ApiError


GURO = {"address": "서울특별시 구로구", "lat": 37.4955, "lng": 126.8875}


def test_search_can_cross_a_nearby_province_border():
    prefixes = commute_area.search_prefixes(GURO)
    assert {"서울특별시 구로구 %", "경기도 광명시 %", "경기 광명시 %"} <= set(prefixes)
    assert "부산광역시 연제구 %" not in prefixes


def test_workplace_aliases_keep_street_and_building_number():
    address = "부산광역시 연제구 중앙대로 1001 (연산동)"
    assert commute_area.street_address(address) == "부산 연제구 중앙대로 1001"
    assert commute_area.street_address(address) != commute_area.street_address("부산 연제구 중앙대로 1001-1")
    assert commute_area.district("강원특별자치도 원주시 시청로 1") == "강원 원주시"


@pytest.mark.parametrize("scoped", [True, False])
def test_only_eligible_commutes_reach_the_model_and_unchecked_jobs_survive(monkeypatch, scoped):
    ids = ["far", "slow", "unknown", "boundary", "unconfirmed"]
    role = lambda key: {"id": key, "label": "사무", "duties": ["사무"], "requirements": []}
    items = {key: {"id": key, "stages": [], "title": key} for key in ids}
    def page(terms, cursor, *, seen, workplace_prefixes):
        assert bool(workplace_prefixes) == scoped
        return ids, None, False
    monkeypatch.setattr(matching.job_catalog, "page", page)
    monkeypatch.setattr(matching.job_catalog, "details", lambda keys: [items[k] for k in keys])
    monkeypatch.setattr(matching, "rank", lambda batch, rows: [(0, item, role(item["id"]), []) for item in batch])
    monkeypatch.setattr(matching.eligibility, "allowed", lambda *args: True)
    async def locations(item, _role):
        key = item["id"]
        return [{**GURO, "address": key, "lat": 35.18 if key == "far" else GURO["lat"],
                 "confirmed": key != "unconfirmed"}]
    monkeypatch.setattr(matching, "locations", locations)
    async def routes(origin, places):
        assert all(p["address"] not in {"far", "unconfirmed"} for p in places)
        durations = {"slow": 61, "boundary": 60}
        return {p["address"]: {"minutes": durations[p["address"]]} if p["address"] in durations
                else {"status": "TMAP 교통비 조회 한도 소진"} for p in places}
    monkeypatch.setattr(matching.commute, "routes", routes)
    reviewed = []
    async def decide(viable, docs, **kwargs):
        reviewed.extend(c["item"]["id"] for c in viable)
        return []
    monkeypatch.setattr(matching, "decide", decide)
    prefs = {"evidenceRows": [{"id": 1, "source": "resume", "text": "사무 경력"}],
             "point": GURO if scoped else None, "connected": False}
    async def run():
        _, scan = await matching.select(1, prefs, set(), {})
        if scoped:
            assert reviewed == ["unknown"]
            assert scan["pool"] == ["boundary", "unconfirmed"]
            _, scan = await matching.select(1, prefs, set(), scan)
        assert not scan["pool"]
    asyncio.run(run())
    assert reviewed == (["unknown", "boundary"] if scoped else ids)


def test_geocoding_outage_is_retryable(monkeypatch):
    provider = AsyncMock(side_effect=ApiError(502, "MAP_PROVIDER", "주소 조회 실패"))
    monkeypatch.setattr(matching.kakao_map, "places", provider)
    with pytest.raises(ApiError, match="주소 조회 실패"):
        asyncio.run(matching.point_for("서울 구로구 가마산로 245"))
