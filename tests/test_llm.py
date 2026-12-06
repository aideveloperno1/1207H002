import asyncio
import json
import sqlite3

import httpx
import pytest

from app import agent, llm, model_consent, stay_guide
from app.errors import ApiError
from app.matching import Pick
from app.config import ROOT


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_structured_choice_uses_only_selected_provider(monkeypatch, provider):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    for name in ("openai", "anthropic"):
        monkeypatch.setenv(name.upper() + "_API_KEY", "test-" + name)
    def reply(req):
        body = json.loads(req.content)
        text = '{"option":1,"excerpt":0,"duty":0}'
        if provider == "openai":
            assert req.url.host == "api.openai.com" and req.headers["Authorization"] == "Bearer test-openai"
            schema = body["text"]["format"]["schema"]
            result = {"status":"completed","output":[{"type":"message","content":[{"type":"output_text","text":text}]}]}
        else:
            assert req.url.host == "api.anthropic.com" and req.headers["x-api-key"] == "test-anthropic"
            schema = body["output_config"]["format"]["schema"]
            result = {"stop_reason":"end_turn","content":[{"type":"text","text":text}]}
        assert schema["additionalProperties"] is False and "tools" not in body
        return httpx.Response(200, json=result)
    client = httpx.AsyncClient
    monkeypatch.setattr(llm.httpx, "AsyncClient",
                        lambda **kw: client(transport=httpx.MockTransport(reply), **kw))
    assert asyncio.run(agent.generate({"example": True}, "choose", Pick)).option == 1


def test_consent_is_specific_to_displayed_recipient(monkeypatch):
    db = sqlite3.connect(":memory:")
    db.executescript("CREATE TABLE users(id INTEGER PRIMARY KEY); INSERT INTO users VALUES(1);"
                     "CREATE TABLE preferences(uid INTEGER PRIMARY KEY,consent INTEGER,profile_version INTEGER);"
                     "CREATE TABLE cycles(uid INTEGER PRIMARY KEY,scan TEXT);"
                     "INSERT INTO preferences VALUES(1,1,0);")
    db.executescript((ROOT / "migrations/004_model_consent.sql").read_text(encoding="utf-8"))
    monkeypatch.setenv("LLM_PROVIDER","openai")
    assert not model_consent.allowed(db,1)
    for stale in (None, "anthropic"):
        with pytest.raises(ApiError):
            model_consent.update(db,1,True,stale)
    model_consent.update(db,1,True,"openai")
    assert model_consent.allowed(db,1)
    monkeypatch.setenv("LLM_PROVIDER","anthropic")
    assert not model_consent.allowed(db,1)
    model_consent.update(db,1,True,"anthropic")
    assert model_consent.allowed(db,1)
    model_consent.update(db,1,False,None)
    assert not model_consent.allowed(db,1)
    db.close()


def test_stays_bind_sources_to_their_own_row():
    rows = [{"id":"a","name":"첫집","address":"서울 1"}, {"id":"b","name":"둘집","address":"서울 2"}]
    a = "1 | 첫집 | 서울 1 | 호텔"
    b = "2 | 둘집 | 서울 2 | 모텔·여관"
    url = "https://example.org/b"
    blocks = [{"text":a+"\n"+b+" [1]", "annotations":[{"type":"url_citation","url":url,"start_index":len(a+"\n"+b+" ")}]}]
    assert stay_guide.cited_rows(blocks, rows) == {"b":{"kind":"모텔·여관","sources":[url]}}
    citation = {"type":"web_search_result_location","url":url}
    assert stay_guide.cited_rows([{"text":b,"citations":[citation]}],rows)["b"]["sources"] == [url]
    assert not stay_guide.cited_rows([{"text":a+"\n"+b,"citations":[citation]}],rows)
