import asyncio
from unittest.mock import AsyncMock

from app import matching
from app.errors import ApiError


def test_profile_calendar_and_commute_enter_the_model_choice(monkeypatch):
    docs = [
        {
            "id": "chunk1",
            "document": "doc1",
            "source": "resume",
            "kind": "personal",
            "text": "I developed Python SQL reporting tools.",
            "vector": None,
        },
        {
            "id": "chunk2",
            "document": "doc2",
            "source": "portfolio",
            "kind": "personal",
            "text": "I designed SQL dashboards for data analysis.",
            "vector": None,
        },
    ]
    monkeypatch.setattr(matching, "excerpts", lambda uid: docs)
    monkeypatch.setattr(matching.resume_sources, "check_before_model", lambda uid, selected: None)
    monkeypatch.setattr(matching, "encode", lambda texts, mode: [None] * len(texts))

    async def no_cache(key, fn):
        return await fn()

    monkeypatch.setattr(matching, "cached", no_cache)

    def opening(k):
        return {
            "id": k,
            "start": "20200101",
            "end": "20991231",
            "title": "SQL 분석",
            "url": "https://example.org/" + k,
            "company": "공개 기관",
        }

    def page(terms, cursor, *, seen, workplace_prefixes):
        assert seen == {"shown"}
        assert workplace_prefixes
        return list("ABCD"), None, False

    monkeypatch.setattr(matching.job_catalog, "page", page)

    def detail(k):
        stage = {
            "start": "2026-12-09T10:00",
            "end": "2026-12-09T11:00",
            "required": True,
            "name": "필기",
            "role": "",
        }
        role = {
            "id": k,
            "label": "SQL 분석",
            "duties": ["Python SQL reporting"],
            "requirements": ["사회복지사 자격증 소지자 필수"] if k == "D" else [],
            "preferred": [],
            "documents": [],
            "regions": ["서울"],
            "remote": False,
        }
        return {
            **opening(k),
            "roles": [role],
            "stages": [stage] if k == "A" else [],
            "method": "온라인",
        }

    monkeypatch.setattr(matching.job_catalog, "details", lambda keys: [detail(k) for k in keys])
    monkeypatch.setattr(
        matching,
        "calendar_for",
        AsyncMock(
            return_value=[{"start": "2026-12-09T10:15", "end": "2026-12-09T10:30"}]
        ),
    )

    async def places(item, role):
        return [{"address": item["id"], "lat": 37, "lng": 127, "confirmed": True}]

    monkeypatch.setattr(matching, "locations", places)

    async def routes(origin, places):
        return {
            p["address"]: {"minutes": 10 if p["address"] == origin["closest"] else 30}
            for p in places
        }

    monkeypatch.setattr(matching.commute, "routes", routes)
    payloads = []

    async def model(payload, *args, **kwargs):
        payloads.append(payload)
        return matching.RankedPicks(picks=[
            matching.Pick(option=job["option"], excerpt=1, duty=0)
            for job in sorted(payload["jobs"], key=lambda j: j["minutes"])
        ])

    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setattr(matching.agent, "generate", model)

    async def exercise(closest, reserve=False):
        report, scan = await matching.select(
            1,
            {
                "origin": "private origin",
                "reserve": reserve,
                "point": {"closest": closest, "address": "서울 중구", "lat": 37, "lng": 127},
                "connected": True,
            },
            {"shown"},
            {},
        )
        assert report["posting"] == closest and report["documentId"] == "doc2"
        # D failed a mandatory licence check. The other qualified job and
        # the job with a changeable calendar conflict remain available.
        if reserve:
            assert set(scan["pool"]) == set("ABC")
            queued = scan["prepared"]
            assert [q["report"]["posting"] for q in queued] == [closest, (set("BC") - {closest}).pop()]
            assert all(q["chunk"] == "chunk2" and "intro" not in q["report"] for q in queued)
            assert "initialTransit" not in str(queued) and "private origin" not in str(queued)
        else:
            assert set(scan["pool"]) == set("ABC") - {closest}
            assert not scan.get("prepared")
        jobs = payloads[-1]["jobs"]
        assert len(jobs) == 2 and "private origin" not in str(payloads[-1])
        assert "2026-12-09" not in str(payloads[-1])

    asyncio.run(exercise("B"))
    asyncio.run(exercise("C", reserve=True))


def test_invalid_model_output_is_never_published(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    call = AsyncMock(return_value=matching.RankedPicks(picks=[matching.Pick(option=42, excerpt=0, duty=0)]))
    monkeypatch.setattr(matching.agent, "generate", call)
    try:
        asyncio.run(
            matching.decide(
                [
                    {
                        "role": {"label": "SQL", "requirements": []},
                        "item": {"id": "test", "title": "SQL 분석가"},
                        "duties": ["분석"],
                        "minutes": None,
                        "schedule": "미확인",
                    }
                ],
                [{"text": "I analyzed SQL data.", "kind": "personal"}],
            )
        )
    except ApiError as e:
        assert e.code == "MODEL_OUTPUT"
    else:
        raise AssertionError("invalid candidate should not be published")
    assert call.await_count == 2


def test_general_role_never_overrides_required_licence():
    from app.credentials import supported

    requirement = ["사회복지, 상담, 특수교육 관련 자격증 소지자"]
    assert not supported(
        requirement, [{"text": "반도체 제조 실적 시스템을 개발했습니다."}]
    )
    assert not supported(requirement, [{"text": "사회복지사 2급 취득 예정"}])
    assert supported(requirement, [{"text": "사회복지사 2급 취득"}])
    assert supported(["사회복지사 자격증 소지자 우대"], [])
    assert matching.role_facts(
        {"title": "사회복지사 모집"}, {"label": "제조 - 생산", "duties": []}
    ) == ["사회복지사 모집 · 제조 - 생산"]


def test_one_click_continues_past_an_unsuitable_batch(monkeypatch):
    from app.recommendations import find_report

    scans = []

    async def batch(uid, prefs, seen, scan):
        scans.append(scan["pageBudget"])
        if len(scans) == 1:
            return None, {"pool": ["candidate"], "more": True, "pageBudget": 0}
        return {"posting": "candidate"}, {"pool": [], "more": True, "pageBudget": 0}

    monkeypatch.setattr(matching, "select", batch)
    picked, scan = asyncio.run(find_report(1, {}, set(), {}))
    assert (
        picked["posting"] == "candidate"
        and scans == [4, 0]
        and "pageBudget" not in scan
    )

def test_same_batch_reuses_ranking_without_skipping_remaining_roles(monkeypatch):
    calls = []
    batches = []
    keys = list("ABCDEFGHIJKL")
    rows = [{"id": "r", "source": "resume", "text": "Python", "document": "d"}]

    def details(ids):
        calls.append(tuple(ids))
        return [{"id": k, "title": k, "stages": []} for k in ids]

    def ranked(items, evidence):
        assert evidence == rows
        return [(1, item, {"id": item["id"], "label": "Developer", "requirements": [],
                           "duties": ["Python"]}, []) for item in items]

    async def reject(options, docs, **kwargs):
        batches.append([c["role"]["id"] for c in options])
        return []

    monkeypatch.setattr(matching, "excerpts", lambda uid: rows)
    monkeypatch.setattr(matching.job_catalog, "page", lambda *args, **kwargs: (keys, None, False))
    monkeypatch.setattr(matching.job_catalog, "details", details)
    monkeypatch.setattr(matching, "rank", ranked)
    monkeypatch.setattr(matching, "decide", reject)
    prefs = {"point": None, "connected": False}
    _, scan = asyncio.run(matching.select(1, prefs, set(), {}))
    assert scan["pool"] == keys[8:] and scan["window"] == keys[8:]
    _, scan = asyncio.run(matching.select(1, prefs, set(), scan))
    assert batches == [keys[:8], keys[8:]]
    assert calls == [tuple(keys)]
    assert not scan["pool"]


def test_disability_only_and_over_experienced_postings_never_reach_the_model(monkeypatch):
    rows = [
        {"id": "c1", "document": "d1", "source": "resume", "kind": "personal",
         "text": "백엔드 3년차 개발자. Python SQL reporting tools를 개발했다.", "vector": None},
    ]
    monkeypatch.setattr(matching, "excerpts", lambda uid: rows)
    monkeypatch.setattr(matching.resume_sources, "check_before_model", lambda uid, selected: None)
    monkeypatch.setattr(matching, "encode", lambda texts, mode: [None] * len(texts))

    async def no_cache(key, fn):
        return await fn()

    monkeypatch.setattr(matching, "cached", no_cache)
    monkeypatch.setattr(matching.job_catalog, "page", lambda terms, cursor, *, seen, workplace_prefixes: (list("FMSD"), None, False))

    def detail(key):
        title, experience = {
            "F": ("백엔드 개발자", "경력 3년 이상"),
            "M": ("백엔드 개발자 (중급)", "경력 5년 이상"),
            "S": ("백엔드 개발자 (특급)", "경력 10년 이상"),
            "D": ("[장애인] 백엔드 개발자", "신입"),
        }[key]
        role = {
            "id": key, "label": "백엔드", "duties": ["Python SQL reporting"], "requirements": [experience],
            "preferred": [], "documents": [], "regions": ["서울"], "addresses": [], "remote": False,
        }
        return {
            "id": key, "start": "20200101", "end": "20991231", "title": title,
            "url": "https://example.org/" + key, "company": "공개 기관", "roles": [role],
            "stages": [], "method": "", "postingFacts": {"experience": experience}, "conditions": [],
        }

    monkeypatch.setattr(matching.job_catalog, "details", lambda keys: [detail(k) for k in keys])
    monkeypatch.setattr(matching, "calendar_for", AsyncMock(return_value=[]))

    async def places(item, role):
        return []

    monkeypatch.setattr(matching, "locations", places)
    monkeypatch.setattr(matching.commute, "routes", AsyncMock(return_value={}))
    payloads = []

    async def model(payload, *args, **kwargs):
        payloads.append(payload)
        return matching.RankedPicks(picks=[matching.Pick(option=0, excerpt=0, duty=0)])

    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    monkeypatch.setattr(matching.agent, "generate", model)
    report, scan = asyncio.run(
        matching.select(1, {"origin": None, "reserve": False, "point": None, "connected": False}, set(), {})
    )
    assert report["posting"] == "F"
    shown = payloads[-1]
    assert [j["posting"] for j in shown["jobs"]] == ["F"]
    assert shown["jobs"][0]["min_years"] == 3 and shown["candidate_years"] == 3
    # The rejected postings leave the pool instead of being offered again later.
    assert not {"M", "S", "D"} & set(scan["pool"])


def _decide_with(monkeypatch, picks):
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture")
    call = AsyncMock(return_value=matching.RankedPicks(picks=picks))
    monkeypatch.setattr(matching.agent, "generate", call)
    option = {
        "role": {"label": "SQL", "requirements": []},
        "item": {"id": "test", "title": "SQL 분석가"},
        "duties": ["분석"],
        "minutes": None,
        "schedule": "미확인",
    }
    docs = [{"text": "I analyzed SQL data.", "kind": "personal"}]
    return asyncio.run(matching.decide([option], docs)), call


def test_no_suitable_posting_as_empty_list_or_minus_one_is_not_an_error(monkeypatch):
    choices, call = _decide_with(monkeypatch, [])
    assert choices == [] and call.await_count == 1
    choices, call = _decide_with(monkeypatch, [matching.Pick(option=-1, excerpt=-1, duty=-1)])
    assert choices == [] and call.await_count == 1  # no retry, no MODEL_OUTPUT error


def test_a_real_pick_survives_next_to_a_minus_one_pick(monkeypatch):
    choices, _ = _decide_with(
        monkeypatch,
        [matching.Pick(option=-1, excerpt=-1, duty=-1), matching.Pick(option=0, excerpt=0, duty=0)],
    )
    assert len(choices) == 1 and choices[0][2] == 0
