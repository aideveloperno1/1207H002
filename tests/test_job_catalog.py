import json
from datetime import UTC, datetime

import pytest

from app import job_catalog
from scripts.catalog_records import deadline, normalize


def test_korean_deadlines_preserve_exact_cutoff():
    assert deadline("2026.12.17 (목) 24:00") == (
        "fixed",
        datetime(2026, 12, 17, 15, tzinfo=UTC),
    )
    assert deadline("2026.12.17") == deadline("2026.12.17 (목) 24:00")
    assert deadline("2026.12.17 (목) 17:00")[1].hour == 8
    assert deadline("채용시까지 (마감시간 : 24시)") == ("until_filled", None)
    assert deadline("추후 공지") == ("unknown", None)


def test_collected_detail_and_reader_projection():
    job = {
        "id": "TEST01",
        "source": "work24_general",
        "search_region": "서울",
        "company": "가상 회사",
        "title": "상담원 모집",
        "occupation": "상담원",
        "duties": "전화상담\n문의 hire@example.com 02-1234-5678",
        "checked_at": "2026-12-06T16:00:00+09:00",
        "deadline": "채용시까지",
        "salary": "월급 215만원 이상",
        "workplace": "재택근무 가능 서울특별시 마포구 성암로 189",
        "url": "https://www.work24.go.kr/wk/a/b/1500/empDetailAuthView.do?wantedAuthNo=TEST01&infoTypeCd=VALIDATION&infoTypeGroup=tb_workinfoworknet",
    }
    row = normalize(job["id"], json.dumps(job))
    assert row["remote_possible"] and row["workplace"].startswith("서울특별시")
    assert row["documents"] is None
    assert "@" not in row["search_text"] and "02-1234" not in row["duties"]
    item = job_catalog.report_item(dict(row, posting_key="work24_general:TEST01"))
    assert item["remotePossible"] and not item["roles"][0]["remote"]
    assert item["roles"][0]["addresses"] == [row["workplace"]]
    assert item["postingFacts"]["workplace"] == job["workplace"]
    assert item["postingFacts"]["salary"] == job["salary"]
    assert item["deadlineLabel"] == job["deadline"] and item["url"] == job["url"]
    assert not item["end"] and item["deadlineLabel"] == "채용시까지"
    assert item["stages"] == []
    job["workplace"] = ""
    assert normalize(job["id"], json.dumps(job))["workplace"] is None
    job["url"] = job["url"].replace("wantedAuthNo=TEST01", "wantedAuthNo=TEST02")
    with pytest.raises(ValueError, match="source_url"):
        normalize(job["id"], json.dumps(job))
