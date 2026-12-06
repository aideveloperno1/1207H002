import asyncio

from fastapi.testclient import TestClient

from app import accounts, job_catalog, posting_summary, storage
from app.main import app


def test_brief_preserves_alternatives_and_rejects_unsupported_claims(monkeypatch):
    text = ("담당업무: 재고 조사 및 발주 ■ <필수사항> 면허 A 또는 면허 B 소지자 "
            "<우대사항> 현장 경험 우대. 접수: 이메일 접수 불가. 전형: 서류 심사.")
    async def mock(payload, instruction, schema, **kwargs):
        assert payload == {"직무명": "물류", "직무내용": text}
        return schema.model_validate({
            "duties": ["재고 조사 및 발주", "전국 지점 관리"],
            "required": [
                {"text": "면허 A", "evidence": "<필수사항> 면허 A 또는 면허 B 소지자"},
                {"text": "현장 경험", "evidence": "현장 경험 우대"},
            ],
            "preferred": [{"text": "현장 경험", "evidence": "현장 경험 우대"}],
            "methods": [{"text": "이메일 접수", "evidence": "이메일 접수"}],
            "documents": [{"text": "이력서", "evidence": "이력서 제출"}],
        })
    monkeypatch.setattr(posting_summary.agent, "generate", mock)
    result = asyncio.run(posting_summary.generate({
        "duties": [text], "role": "물류", "intro": "개인 이력서", "originPoint": "집 주소",
    }))
    assert result == {
        "status": "ready", "duties": ["재고 조사 및 발주"], "required": ["면허 A 또는 면허 B 소지자"],
        "preferred": ["현장 경험"], "methods": [], "documents": [],
    }


def test_saved_summary_uses_owned_snapshot_and_recovers_after_failure(tmp_path, monkeypatch):
    monkeypatch.delenv("SERVICE03_POSTGRES_URL", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    monkeypatch.setenv("SERVICE03_DB", str(tmp_path / "brief.db"))
    monkeypatch.setattr(job_catalog, "details", lambda _: [{"postingVersion": "changed", "postingFacts": {"salary": "다른 급여"}}])
    calls = []
    async def mock(payload, instruction, schema, **kwargs):
        calls.append(payload)
        if len(calls) == 1:
            raise TimeoutError
        return schema(duties=["문서 작성"], required=[], preferred=[], methods=[], documents=[])
    monkeypatch.setattr(posting_summary.agent, "generate", mock)
    with TestClient(app, headers={"X-Service03": "1"}) as client:
        client.post("/api/account/register", json={"name": "briefowner", "password": "sample-password"}).raise_for_status()
        client.headers["X-Account"] = "briefowner"
        body = {"id": "r", "posting": "p", "postingVersion": "original", "role": "서무", "duties": ["문서 작성"],
                "deadlineLabel": "채용시까지", "destination": {"address": "선택한 지도 주소"}}
        with accounts.database() as db:
            uid = db.execute("SELECT id FROM users WHERE name='briefowner'").fetchone()[0]
            db.execute("INSERT INTO reports VALUES('r',?,1,'p',?)", (uid,storage.dump(body)))
            db.execute("INSERT INTO saved_reports VALUES('s',?,'p','r',?,?)", (uid,storage.dump(body),storage.now()))
        assert client.post("/api/reports/r/posting-summary").status_code == 503
        first = client.post("/api/saved/s/posting-summary")
        first.raise_for_status()
        assert first.json()["facts"] is None
        assert first.json()["summary"]["duties"] == ["문서 작성"]
        assert client.post("/api/reports/r/posting-summary").json() == first.json()
        with accounts.database() as db:
            db.execute("DELETE FROM reports WHERE id='r'")
        assert client.post("/api/saved/s/posting-summary").json() == first.json()
        assert len(calls) == 2
        client.post("/api/account/logout").raise_for_status()
        client.headers.pop("X-Account")
        client.post("/api/account/register", json={"name": "briefother", "password": "sample-password"}).raise_for_status()
        client.headers["X-Account"] = "briefother"
        assert client.post("/api/saved/s/posting-summary").status_code == 404
