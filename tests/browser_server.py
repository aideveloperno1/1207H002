"""Isolated UI test server. The production app never imports this module."""

import os
import tempfile
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import matching, reports
from app.main import app
import uvicorn


async def select(uid, prefs, seen, scan):
    # The next suitable posting may be beyond the first server request's three batches.
    if seen == {"A", "B"} and scan.get("skipped", 0) < 3:
        return None, {**scan, "skipped": scan.get("skipped", 0) + 1, "pool": ["C"], "more": True}
    for key in "ABC":
        if key in seen:
            continue
        doc = matching.excerpts(uid)[0]
        return {
            "posting": key,
            "title": key + " 채용",
            "company": "시험 기관",
            "role": "분석",
            "intro": doc["text"],
            "documentId": doc["document"],
            "start": "20200101",
            "end": "20991231",
            "url": "https://example.org",
            "duties": ["데이터 분석"],
            "requirements": [],
            "documents": [],
            "preferred": [],
            "method": "온라인 접수",
            "regions": ["서울"],
            "stages": [],
            "schedule": "일정 확인 필요",
            "places": [],
            "destination": {
                "name": "근무지",
                "address": "서울 마포구 성암로 189",
                "lat": 37.5,
                "lng": 126.9,
            },
            "remote": False,
            "initialTransit": None,
        }, {"pool": [], "more": True}
    return None, {"pool": [], "more": False}


async def local_section(body, name):
    if name == "stays":
        items = [
            {"id": "h1", "name": "가까운 호텔", "stayType": "호텔", "distance": 100},
            {"id": "g1", "name": "거리 게스트하우스", "stayType": "게스트하우스·호스텔", "distance": 200},
            {"id": "h2", "name": "공원 호텔", "stayType": "호텔", "distance": 300},
        ]
        for item in items:
            item.update(lat=37.5, lng=126.9, searchUrl="https://example.org/" + item["id"])
        return {"status": "ready", "data": {"items": items}}
    if name == "meals":
        return {
            "status": "ready",
            "source": "시험 자료",
            "data": {
                "radius": 1000,
                "asOf": "2026-12-01",
                "items": [
                    {
                        "id": "d1",
                        "name": "예시식당",
                        "cheapest": {"name": "백반", "price": 6000},
                        "distance": 100,
                    }
                ],
            },
        }
    return {"status": "unavailable", "message": "시험 공급자 조회 실패"}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        os.environ["SERVICE03_DB"] = str(Path(folder) / "test.db")
        os.environ.pop("OPENAI_API_KEY", None)
        os.environ.pop("ANTHROPIC_API_KEY", None)
        matching.select = select
        reports.section_data = local_section
        uvicorn.run(app, host="127.0.0.1", port=18033, access_log=False)
