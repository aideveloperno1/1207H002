from io import BytesIO
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from app import accounts, matching, resume_sources, storage
from app.errors import ApiError
from app.main import app
from scripts.check_live import sample_pdf

BASE = "/api/account/written-resume"


def test_written_resume_lifecycle_and_pdf_coexistence(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVICE03_DB", str(tmp_path / "resume.sqlite3"))
    monkeypatch.delenv("SERVICE03_POSTGRES_URL", raising=False)
    monkeypatch.setattr(matching, "encode", lambda texts, mode: [None] * len(texts))
    with TestClient(app, headers={"X-Service03": "1"}) as c:
        assert c.get(BASE).status_code == 401
        name = "testresume"
        creds = {"name": name, "password": "test-password"}
        c.post("/api/account/register", json=creds).raise_for_status()
        c.headers["X-Account"] = name
        body = {
            "basic": {"name": "시험지원자", "email": "private@example.org"},
            "sections": {
                "education": [
                    {"id": "school", "school": "비공개학교", "major": "통계학"}
                ],
                "projects": [
                    {
                        "id": "project",
                        "title": "분석",
                        "contribution": "SQL 지표를 분석했습니다. private@example.org",
                        "result": "팀 전체의 성과",
                        "url": "https://example.org/private",
                    }
                ],
            },
        }
        draft = {"id": str(uuid4()), "version": 0, "body": body}
        c.put(BASE, json=draft).raise_for_status()
        assert c.put(BASE, json=draft).json()["version"] == 1
        draft["version"] = 1
        revision = {k: draft[k] for k in ("id", "version")}
        assert c.post("/api/account/logout").is_success
        c.post("/api/account/login", json=creds).raise_for_status()
        assert c.get(BASE).json()["resume"]["body"] == body
        assert not c.get("/api/recommendation-state").json()["hasDocument"]
        hidden = dict(
            revision, visibility={"school": False, "email": False, "links": False}
        )
        view = c.post(BASE + "/preview", json=hidden)
        assert view.is_success and "비공개학교" not in view.text
        with ZipFile(BytesIO(c.post(BASE + "/docx", json=hidden).content)) as z:
            xml = z.read("word/document.xml").decode()
            assert "통계학" in xml and "<w:tbl>" in xml and "시험지원자" in xml
            assert "private@example.org" not in xml
            assert "비공개학교" not in xml and b"example.org/private" not in z.read(
                "word/_rels/document.xml.rels"
            )
        selection = dict(revision, source="written")
        assert c.put("/api/account/resume-source", json=selection).status_code == 422
        c.put(
            "/api/account/resume-source", json=dict(selection, consent=True, provider=c.get("/api/recommendation-state").json()["provider"])
        ).raise_for_status()
        with accounts.database() as db:
            uid = db.execute("SELECT id FROM users WHERE name=?", (name,)).fetchone()[0]
        docs = matching.excerpts(uid)
        assert docs and all(d["source"] == "resume" for d in docs)
        assert any("SQL" in d["text"] for d in docs)
        assert all(
            all(
                t not in d["text"]
                for t in ("시험지원자", "private@example.org", "비공개학교", "팀 전체")
            )
            for d in docs
        )
        resume_sources.check_before_model(uid, docs)
        derived = docs[0]["document"]
        assert c.get("/api/account/experience-documents/" + derived).status_code == 404
        with accounts.database() as db:
            db.execute(
                "INSERT INTO reports VALUES(?,?,?,?,?)",
                (
                    "written-report",
                    uid,
                    1,
                    "fixture",
                    storage.dump({"documentId": derived, "intro": "인용"}),
                ),
            )
        pdf = c.post(
            "/api/account/experience-documents",
            data={"kind": "resume"},
            files={
                "file": (
                    "test.pdf",
                    sample_pdf("Analyzed survey data in SQL."),
                    "application/pdf",
                )
            },
        ).json()
        c.put(
            "/api/account/experience-documents/" + pdf["id"],
            json={
                "version": pdf["version"],
                "chunks": [
                    {
                        "id": t["id"],
                        "text": t["text"],
                        "kind": "personal",
                        "enabled": True,
                    }
                    for t in pdf["chunks"]
                ],
            },
        ).raise_for_status()
        assert {d["document"] for d in matching.excerpts(uid)} == {derived}
        body["basic"]["name"] = "변경이름"
        assert c.put(BASE, json=draft).json()["version"] == 2
        assert matching.excerpts(uid)[0]["document"] == derived
        assert c.post(BASE + "/docx", json=revision).status_code == 409
        c.put("/api/account/resume-source", json={"source": "pdf"}).raise_for_status()
        assert {d["document"] for d in matching.excerpts(uid)} == {pdf["id"]}
        with pytest.raises(ApiError):
            resume_sources.check_before_model(uid, docs)
        with accounts.database() as db:
            assert (
                storage.load(storage.record(db, uid, "written-report")["body"])["intro"]
                == ""
            )
        selection["version"] = 2
        c.put("/api/account/resume-source", json=selection).raise_for_status()
        c.put("/api/account/consent", json={"enabled": False}).raise_for_status()
        assert (
            not matching.excerpts(uid) and c.get(BASE).json()["resume"]["version"] == 2
        )
        assert c.post(BASE + "/docx", json=dict(revision, version=2)).is_success
        with TestClient(app, headers={"X-Service03": "1"}) as other:
            other.post(
                "/api/account/register",
                json={"name": "anotheruser", "password": "test-password"},
            ).raise_for_status()
            other.headers["X-Account"] = "anotheruser"
            assert other.get(BASE).json()["resume"] is None
            assert (
                other.post(BASE + "/docx", json=dict(revision, version=2)).status_code
                == 409
            )
        c.delete(BASE, params={"id": draft["id"], "version": 2}).raise_for_status()
        assert c.get(BASE).json()["resume"] is None
        assert c.get("/api/account/experience-documents/" + pdf["id"]).is_success


def test_export_prioritizes_experience_and_keeps_project_heading_with_tools():
    from docx import Document
    from app.resume_layout import presentation
    from app.resume_word import create_docx

    body = {"basic": {"name": "가상 지원자", "role": "데이터 분석", "intro": "소개" * 125},
            "sections": {
                "projects": [{"title": "분석 프로젝트", "tools": "SQL", "contribution": "데이터 검증"}],
                "employment": [{"org": "가상 기관", "duties": "지표 산출"}],
                "certificates": [{"title": "분석 자격", "org": "발급 기관", "expires": "2028-01-01"}],
            }}
    view = presentation(body, dict(phone=False, email=False, school=False, links=False))
    document = Document(BytesIO(create_docx(view)))
    paragraphs = [p.text for p in document.paragraphs]
    assert paragraphs[:2] == ["가상 지원자", "데이터 분석"]
    assert paragraphs.index("가상 기관") < paragraphs.index("분석 프로젝트")
    assert paragraphs[-1] == body["basic"]["intro"]
    start = paragraphs.index("분석 프로젝트")
    assert paragraphs[start:start + 3] == ["분석 프로젝트", "SQL", "데이터 검증"]
    assert all(p.paragraph_format.keep_with_next for p in document.paragraphs[start:start + 2])
    assert [c.text for c in document.tables[0].rows[1].cells] == ["분석 자격", "발급 기관", "2028-01-01"]
