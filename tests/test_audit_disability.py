from datetime import datetime, timezone

from scripts.audit_disability import audit


def row(title, duties="", documents=""):
    now = datetime(2026, 12, 7, tzinfo=timezone.utc)
    return {
        "posting_key": title, "workplace": "서울특별시 용산구 원효로 1", "duties": duties,
        "experience": "경력 3년 이상", "education": "학력무관", "company": "회사", "title": title,
        "source_url": "", "closes_at": now, "deadline_raw": "2026.12.31", "last_checked_at": now,
        "posting_version": "1", "remote_possible": False, "salary": "", "employment_type": "정규직",
        "hours": "", "work_pattern": "", "occupation": "개발", "documents": documents,
    }


def test_audit_separates_exclusive_postings_from_strict_only_mentions():
    rows = [
        row("장애인 사무보조원 모집"),
        row("백엔드 개발자", duties="장애인 우대"),
        row("서비스 장애 대응 개발자"),
    ]
    counts, groups = audit(rows)
    assert counts["total"] == 3 and counts["exclusive"] == 1 and counts["strict_only"] == 1
    assert groups["exclusive"] == ["장애인 사무보조원 모집"]
    assert groups["strict_only"] == ["백엔드 개발자"]
