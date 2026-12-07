"""Read eligible collected vacancies from the team's versioned Neon view."""

import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

import psycopg
from psycopg.rows import dict_row

from .errors import ApiError
from .commute_area import district
from .experience_retrieval import words
from .pg_pool import connection_pool

VIEW = "job_catalog.recommendable_jobs_v1"
KST = timezone(timedelta(hours=9))


def read(sql, params):
    url = os.getenv("JOB_CATALOG_READ_URL") or os.getenv("SERVICE03_POSTGRES_URL")
    if not url:
        raise ApiError(
            503, "CATALOG_SETUP", "수집 공고 데이터베이스 연결을 확인해 주세요."
        )
    try:
        with connection_pool(url, dict_row).connection() as db:
            return db.execute(sql, params).fetchall()
    except psycopg.Error:
        raise ApiError(
            503,
            "CATALOG_UNAVAILABLE",
            "수집한 공고를 불러오지 못했습니다. 다시 조회해 주세요.",
        ) from None


def search_terms(documents):
    counts = Counter()
    for doc in documents:
        for term in sorted(words(doc["text"])):
            if 2 <= len(term) <= 32:
                counts[term] += 1
    return [term for term, _ in counts.most_common(24)]


def page(terms, cursor, limit=40, *, seen=(), workplace_prefixes=None):
    # Rank across the entire eligible catalog before paging. The cursor contains only score and public ID.
    score, last = cursor if cursor else (2**31 - 1, "")
    conditions, filters = [], []
    if workplace_prefixes is not None:
        conditions.append("regexp_replace(workplace, '[[:space:]]+', ' ', 'g') LIKE ANY(%s::text[])")
        filters.append(workplace_prefixes)
    if seen:
        conditions.append("posting_key <> ALL(%s::text[])")
        filters.append(sorted(seen))
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    rows = read(
        f"""WITH ranked AS MATERIALIZED (
        SELECT posting_key, coalesce((SELECT sum(
            (strpos(lower(title),t)>0)::int*4 +
            (strpos(lower(occupation),t)>0)::int*5 +
            (strpos(lower(search_text),t)>0)::int)
            FROM unnest(%s::text[]) t),0) AS score FROM {VIEW} {where})
        SELECT posting_key,score FROM ranked WHERE score<%s OR (score=%s AND posting_key>%s)
        ORDER BY score DESC,posting_key LIMIT %s""",
        (terms, *filters, score, score, last, limit + 1),
    )
    visible = rows[:limit]
    cursor = [visible[-1]["score"], visible[-1]["posting_key"]] if visible else None
    return [r["posting_key"] for r in visible], cursor, len(rows) > limit


def report_item(r):
    pk = r["posting_key"]
    address = r["workplace"]
    area = district(address)
    duties = [
        s.strip()
        for s in re.split(r"\s*\n+\s*|(?<=[.!?])\s+", r["duties"] or "")
        if s.strip()
    ]
    qualifications = [s for s in (r["experience"], r["education"]) if s]
    required = [s for s in qualifications if "우대" not in s]
    preferred = [s for s in qualifications if "우대" in s]
    # Collectors expose licence requirements inside free-text duties as well.
    licence = [
        s
        for s in duties
        if re.search(
            r"(자격증|면허|소지자).{0,35}필수|필수.{0,35}(자격증|면허|소지자)", s
        )
    ]
    closes = r["closes_at"]
    return {
        "id": pk,
        "company": r["company"],
        "title": r["title"],
        "url": r["source_url"],
        "start": "",
        "end": r["deadline_raw"][:10].replace(".", "") if closes else "",
        "deadlineLabel": r["deadline_raw"],
        "closesAt": closes.isoformat() if closes else None,
        "checkedAt": r["last_checked_at"].isoformat(),
        "postingVersion": r["posting_version"],
        "remotePossible": r["remote_possible"],
        "workplace": address,
        "postingFacts": {
            "salary": r["salary"],
            "workplace": " ".join(filter(None, ("재택근무 가능" if r["remote_possible"] else None, address))),
            "employmentType": r["employment_type"],
            "hours": r["hours"],
            "workPattern": r["work_pattern"],
            "experience": r["experience"],
            "education": r["education"],
        },
        "conditions": [
            v
            for v in (r["employment_type"], r["salary"], r["hours"], r["work_pattern"])
            if v
        ],
        "stages": [],
        "method": "",
        "roles": [
            {
                "id": pk,
                "label": r["occupation"],
                "duties": duties,
                "requirements": list(dict.fromkeys(required + licence)),
                "preferred": preferred,
                "documents": [r["documents"]] if r["documents"] else [],
                "regions": [area] if area else [],
                "addresses": [address] if address else [],
                "remote": False,
            }
        ],
    }


def details(keys):
    if not keys:
        return []
    return [
        report_item(r)
        for r in read(
            f"SELECT * FROM {VIEW} WHERE posting_key=ANY(%s::text[])", (keys,)
        )
    ]


def confirm(choice, db):
    if "postingVersion" not in choice:
        # Legacy snapshots and existing offline tests retain date-only end fields.
        end = choice.get("end") or ""
        return bool(end and end >= datetime.now(KST).strftime("%Y%m%d"))
    params = (choice["posting"], choice["postingVersion"])
    if os.getenv("SERVICE03_POSTGRES_URL"):
        return (
            db.execute(
                f"SELECT 1 FROM {VIEW} WHERE posting_key=? AND posting_version=?",
                params,
            ).fetchone()
            is not None
        )
    return bool(
        read(
            f"SELECT 1 FROM {VIEW} WHERE posting_key=%s AND posting_version=%s", params
        )
    )
