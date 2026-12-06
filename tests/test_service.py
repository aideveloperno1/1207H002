import asyncio
from uuid import uuid4
from unittest.mock import AsyncMock

import httpx
from app import accounts, matching, reports, storage
from app.main import app
from scripts.check_live import sample_pdf


def test_full_account_flow(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVICE03_DB", str(tmp_path / "service.db"))
    entered, released = asyncio.Event(), asyncio.Event()

    reserve_entered, reserve_release = asyncio.Event(), asyncio.Event()
    scanned_empty_batches = []
    model_batches = []
    monkeypatch.setattr(reports.posting_summary, "generate", AsyncMock(return_value={"status": "ready", "duties": ["개발"]}))


    async def provider(uid, prefs, seen, scan):
        if prefs.get("reserve") and len(scanned_empty_batches) < 3:
            assert scan.get("cursor", 0) == len(scanned_empty_batches)
            scanned_empty_batches.append(1)
            return None, {**scan, "cursor": len(scanned_empty_batches), "more": True}
        model_batches.append(set(seen))
        entered.set()
        await released.wait()
        key = next((s for s in "ABCD" if s not in seen), None)
        if not key:
            return None, {"pool": [], "more": False}
        doc = matching.excerpts(uid)[0]
        report = {
            "posting": key,
            "title": key,
            "role": "개발",
            "company": "검증용 기관",
            "start": "20200101",
            "end": "20991231",
            "url": "https://example.org",
            "intro": doc["text"],
            "documentId": doc["document"],
            "remote": False,
            "places": [],
            "destination": None,
            "stages": [],
            "schedule": "일정 확인 필요",
            "regions": [],
            "documents": [],
            "duties": ["개발"],
            "requirements": [],
            "preferred": [],
            "method": "",
            "initialTransit": None,
        }
        queue = []
        if prefs.get("reserve"):
            reserve_entered.set()
            await reserve_release.wait()
            for posting in [k for k in "BCD" if k not in seen][:prefs["vacancies"]]:
                end = "20991231"
                draft = {**report, "posting": posting, "end": end, "title": posting}
                draft.pop("intro")
                queue.append({"report": draft, "chunk": doc["id"], "fact": "개발"})
        return report, {"pool": ["B", "C"], "more": True, "day": matching.today().isoformat(), "prepared": queue}

    monkeypatch.setattr(matching, "select", provider)

    async def live():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-Service03": "1"},
        ) as c:

            async def register(name):
                c.cookies.clear()
                c.headers.pop("X-Account", None)
                assert (
                    await c.post(
                        "/api/account/register",
                        json={"name": name, "password": "test-password"},
                    )
                ).status_code == 200
                c.headers["X-Account"] = name

            async def state():
                return (await c.get("/api/recommendation-state")).json()

            async def run(v, mode, key=None):
                return await c.post(
                    "/api/recommendation-runs",
                    json={"expectedVersion": v, "mode": mode},
                    headers={"Idempotency-Key": key or uuid4().hex},
                )

            async def poll(rid):
                for _ in range(60):
                    x = (await c.get("/api/recommendation-runs/" + rid)).json()
                    if x["status"] != "running":
                        return x
                    await asyncio.sleep(0.01)
                raise AssertionError("run not finished")

            async def next_report():
                s = await state()
                r = await run(s["version"], "first" if not s["reportId"] else "next")
                result = await poll(r.json()["runId"])
                assert result["status"] == "done", result
                latest = (await c.get("/api/recommendation-state?include_report=true")).json()
                assert latest["report"]["id"] == latest["reportId"] == result["reportId"]
                assert "documentId" not in latest["report"]
                return (await c.get("/api/reports/" + result["reportId"])).json()

            await register("applicant")
            assert (await run(0, "first")).status_code == 422
            recipient = (await state())["provider"]
            (await c.put("/api/account/consent", json={"enabled": True, "provider": recipient})).raise_for_status()
            data = (
                await c.post(
                    "/api/account/experience-documents",
                    data={"kind": "resume"},
                    files={
                        "file": (
                            "a.pdf",
                            sample_pdf("I developed Python SQL reports."),
                            "application/pdf",
                        )
                    },
                )
            ).json()
            doc = "/api/account/experience-documents/" + data["id"]
            data = (
                await c.post(
                    doc + "/organize", json={"version": data["version"], "useAI": False}
                )
            ).json()
            active = (
                await c.put(
                    doc,
                    json={
                        "version": data["version"],
                        "chunks": [
                            {k: r[k] for k in ("id", "text", "kind", "enabled")}
                            for r in data["chunks"]
                        ],
                    },
                )
            ).json()
            assert active["status"] == "active"
            await c.put(
                "/api/account/origin",
                json={"origin": "서울시청", "lat": 37.56, "lng": 126.97},
            )
            key = uuid4().hex
            req = (await run(0, "first", key)).json()
            await entered.wait()
            assert (await run(0, "first")).json() == req
            released.set()
            a = await poll(req["runId"])
            assert a["status"] == "done", a
            assert (await run(0, "first", key)).json() == req
            assert (await run(0, "next")).status_code == 409
            assert (await state())["reportId"] == a["reportId"]
            sa = (await c.put("/api/reports/" + a["reportId"] + "/bookmark")).json()[
                "savedId"
            ]
            assert (await c.put("/api/reports/" + a["reportId"] + "/bookmark")).json()[
                "savedId"
            ] == sa
            async def prepare():
                current = await state()
                return await c.post("/api/recommendation-reserve", json={
                    "expectedVersion": current["version"], "reportId": current["reportId"],
                })

            assert (await prepare()).json() == {"status": "continue", "count": 0}
            worker = asyncio.create_task(prepare())
            await asyncio.wait_for(reserve_entered.wait(), 5)
            visible = await state()
            assert visible["reportId"] == a["reportId"] and not visible["run"]
            assert (await prepare()).json()["status"] == "busy"
            assert (await run(visible["version"], "next")).json() == {"preparing": True}
            reserve_release.set()
            assert (await worker).json() == {"status": "ready", "count": 2}
            assert (await state())["version"] == visible["version"]
            b = await next_report()
            assert b["posting"] == "B" and len(model_batches) == 2
            assert b["postingSummary"]["status"] == "ready"
            reserve_entered.clear()
            reserve_release.clear()
            refill = asyncio.create_task(prepare())
            await asyncio.wait_for(reserve_entered.wait(), 5)
            assert model_batches[-1] == {"A", "B", "C"}
            cc = await next_report()
            # C opens while the refill for D is still in flight.
            assert not refill.done() and cc["postingSummary"]["status"] == "ready"
            reserve_release.set()
            assert (await refill).json() == {"status": "ready", "count": 1}
            assert (
                cc["posting"] == "C"
                and cc["sections"]["housing"]["status"] == "needs_input"
            )
            sc = (await c.put("/api/reports/" + cc["id"] + "/bookmark")).json()[
                "savedId"
            ]
            res = (await c.post("/api/saved/compare", json={"ids": [sc, sa]})).json()
            assert [r["posting"] for r in res["items"]] == ["C", "A"]
            await next_report()
            s = await state()
            e = await poll((await run(s["version"], "next")).json()["runId"])
            assert (
                e["status"] == "exhausted"
                and (await state())["reportId"] == s["reportId"]
            )
            s = await state()
            reset_key = uuid4().hex
            for _ in range(2):
                x = await c.post(
                    "/api/recommendation-cycles/reset",
                    json={"expectedVersion": s["version"]},
                    headers={"Idempotency-Key": reset_key},
                )
                assert x.json()["cycle"] == 2
            assert len((await c.get("/api/saved")).json()["items"]) == 2
            new = await next_report()
            assert new["posting"] == "A" and new["savedId"] == sa
            reserve_entered.clear()
            reserve_release.clear()
            stale_worker = asyncio.create_task(prepare())
            await asyncio.wait_for(reserve_entered.wait(), 5)
            batch_count = len(model_batches)
            (await c.put("/api/account/origin", json={
                "origin": "다른 출발지", "lat": 37.55, "lng": 126.95,
            })).raise_for_status()
            reserve_release.set()
            assert (await stale_worker).json()["count"] == 0
            changed = await next_report()
            assert changed["posting"] == "B" and len(model_batches) == batch_count + 1
            await c.delete(doc + "?version=" + str(active["version"]))
            await c.delete("/api/account/origin")
            old = (await c.get("/api/saved/" + sa)).json()
            assert not old["intro"] and "originPoint" not in old
            await register("another")
            for path in (
                "saved/" + sa,
                "reports/" + a["reportId"],
                "recommendation-runs/" + req["runId"],
            ):
                assert (await c.get("/api/" + path)).status_code == 404
            assert (
                await c.post("/api/saved/compare", json={"ids": [sc, sa]})
            ).status_code == 404

    asyncio.run(live())


def test_matching_calendar_and_location():
    uncertain = {"start": None, "end": None, "required": True}
    stage = {"start": "2026-12-08T10:00", "end": "2026-12-08T11:00", "required": False}
    conflict = [{"start": "2026-12-08T10:30", "end": "2026-12-08T11:30"}]
    assert (
        matching.schedule([stage, {**stage, "required": True}], conflict)
        == "필수 일정 겹침"
    )
    assert matching.schedule([stage], None) == "일정 확인 필요"
    assert matching.schedule([uncertain], []) == "일정 확인 필요"
    assert matching.schedule([stage], []) == "확인된 전형 시간과 겹치지 않음"
    assert matching.street_address("서울특별시 마포구 성암로 189 (상암동)") == "서울 마포구 성암로 189"
    assert matching.street_address("서울특별시 종로구 종로 10-2, 3층") == "서울 종로구 종로 10-2"


def test_section_failure_and_snapshot(tmp_path, monkeypatch):
    monkeypatch.setenv("SERVICE03_DB", str(tmp_path / "sec.db"))
    old = {
        "id": "r",
        "revision": "before",
        "sections": {"stays": {"status": "loading"}},
    }
    new = {**old, "revision": "after"}
    with accounts.database() as db:
        db.execute(
            "INSERT INTO users(name,salt,password_hash) VALUES('demo',x'00',x'00')"
        )
        db.execute("INSERT INTO reports VALUES('r',1,1,'p',?)", (storage.dump(new),))
        db.execute(
            "INSERT INTO saved_reports VALUES('s',1,'p','r',?,'now')",
            (storage.dump(old),),
        )
    monkeypatch.setattr(reports, "section_data", AsyncMock(side_effect=TimeoutError()))
    asyncio.run(reports.fill(1, old, "stays"))
    with accounts.database() as db:
        assert (
            storage.load(storage.record(db, 1, "r")["body"])["sections"]["stays"][
                "status"
            ]
            == "loading"
        )
        assert (
            storage.load(storage.record(db, 1, "s", True)["body"])["sections"]["stays"][
                "status"
            ]
            == "unavailable"
        )

def test_closed_reserve_cannot_be_opened():
    from app.recommendations import consume_prepared
    scan = {"prepared": [{"report": {"posting": "closed", "end": "20000101"}}]}
    assert consume_prepared(None, 1, "run", {}, {}, scan, set(), "") is None
    assert scan["prepared"] == []


def test_warm_report_keeps_other_sections_on_provider_failure(monkeypatch):
    calls = []
    async def section(body, name):
        calls.append(name)
        assert body["originPoint"]["lat"] == 37
        if name == "stays":
            raise TimeoutError()
        return {"status": "ready", "data": {"sample": name}}

    monkeypatch.setattr(reports, "section_data", section)
    monkeypatch.setattr(reports.posting_summary, "generate", AsyncMock(side_effect=TimeoutError()))
    report = {"remote": False, "destination": {"lat": 37, "lng": 127}}
    asyncio.run(reports.prepare_reserve(report, {"lat": 37, "lng": 126}))
    assert set(calls) == set(reports.SECTIONS)
    assert report["sections"]["stays"]["status"] == "unavailable" and report["summaryError"]
    assert all(report["sections"][k]["status"] == "ready" for k in ("transit", "meals", "housing"))
    assert "originPoint" not in report
