"""Run with SERVICE03_TEST_PG_URL pointing at an empty disposable PostgreSQL DB."""

import os
import sqlite3
from contextlib import closing
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import accounts, storage
from app.main import app
from scripts.check_live import sample_pdf
from scripts.migrate_accounts import freeze, setup, transfer


def test_migrated_session_documents_and_bookmarks(tmp_path, monkeypatch):
    url = os.getenv("SERVICE03_TEST_PG_URL")
    if not url:
        pytest.skip("Requires a fresh disposable PostgreSQL database")
    path = str(tmp_path / "source.sqlite3")
    monkeypatch.delenv("SERVICE03_POSTGRES_URL", raising=False)
    monkeypatch.setenv("SERVICE03_DB", path)
    monkeypatch.delenv("VERCEL", raising=False)
    with psycopg.connect(url) as pg:
        if pg.execute("SELECT to_regnamespace('service03')").fetchone()[0]:
            pytest.fail("Use a fresh test database")
        setup(pg)
        pg.execute("SET LOCAL search_path TO service03, pg_catalog")
        from scripts.migrate_accounts import DDL
        for migration in ("003_written_resumes.sql", "004_model_consent.sql"):
            pg.execute(DDL.with_name(migration).read_text(encoding="utf-8"), prepare=False)
    credentials = {"name": "migration-" + uuid4().hex[:8], "password": uuid4().hex}
    with TestClient(app, headers={"X-Service03": "1"}) as client:
        assert client.post("/api/account/register", json=credentials).status_code == 200
        client.headers["X-Account"] = credentials["name"]
        doc = client.post("/api/account/experience-documents", data={"kind": "resume"},
                          files={"file": ("fixture.pdf", sample_pdf("Built a Python service."), "application/pdf")}).json()
        body = {"id": "r", "posting": "p", "title": "Migration fixture", "company": "Fixture",
                "role": "Tester", "end": "20991231", "revision": "one",
                "sections": {s: {"status": "not_applicable"} for s in ("transit","housing","stays","meals")}}
        with accounts.database() as src:
            uid = src.execute("SELECT id FROM users WHERE name=?", (credentials["name"],)).fetchone()[0]
            src.execute("INSERT INTO reports VALUES(?,?,?,?,?)", ("r", uid, 1, "p", storage.dump(body)))
        mark = client.put("/api/reports/r/bookmark")
        assert mark.status_code == 200
        saved_id = mark.json()["savedId"]
        before = client.get("/api/saved/" + saved_id).json()
        with closing(sqlite3.connect(path)) as src:
            src.row_factory = sqlite3.Row
            with src:
                # The migration source in production was the original fifteen-table Turso schema.
                for table in ("written_resumes", "resume_source_preferences", "model_consents"):
                    assert src.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
                    src.execute(f"DROP TABLE {table}")
                # Mirror the column spelling reported by the hosted libSQL source.
                src.execute("ALTER TABLE commands RENAME COLUMN action TO legacy_action")
                src.execute("ALTER TABLE commands RENAME COLUMN legacy_action TO ACTION")
                freeze(src, True)
            with pytest.raises(sqlite3.IntegrityError), src:
                src.execute("UPDATE users SET origin='blocked'")
            with psycopg.connect(url) as pg, src:
                transfer(src, pg, True)
            with psycopg.connect(url) as pg, src:
                transfer(src, pg, False)
        monkeypatch.setenv("SERVICE03_POSTGRES_URL", url)
        assert client.get("/api/account").json()["user"] == credentials["name"]
        assert client.get("/api/account/experience-documents/" + doc["id"]).json() == doc
        assert client.get("/api/saved/" + saved_id).json() == before
        assert client.post("/api/account/logout").status_code == 200
        assert client.post("/api/account/login", json=credentials).status_code == 200
        assert client.get("/api/saved").json()["items"][0]["id"] == saved_id
        assert client.put("/api/reports/r/bookmark").json()["savedId"] == saved_id
        assert client.delete("/api/account").status_code == 200
