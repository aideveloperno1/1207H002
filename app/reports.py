import asyncio
import logging
import os
from uuid import uuid4

from fastapi import APIRouter, Depends
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field

from . import accounts, commute, domestic_stays, housing, job_catalog, meals, posting_summary, storage
from .errors import ApiError
from .kakao_map import Coordinates

router = APIRouter(prefix="/api/reports")
SECTIONS = ("transit", "meals", "stays", "housing")
tasks = {}
log = logging.getLogger(__name__)


def status_message(status, message):
    return {"status": status, "message": message}


def setup(body):
    body["revision"] = uuid4().hex
    body["routeIndex"] = 0
    body["sections"] = {}
    for section in SECTIONS:
        if body["remote"]:
            value = status_message("not_applicable", "방문 근무지가 없는 공고입니다.")
        elif not body["destination"]:
            value = status_message(
                "needs_input", "조회 기준이 될 근무지를 선택해 주세요."
            )
        elif section == "transit" and not body.get("originPoint"):
            value = status_message("needs_input", "내 정보에서 출발지를 등록해 주세요.")
        else:
            value = {"status": "loading"}
        body["sections"][section] = value
    first = body.pop("initialTransit", None)
    if first and first.get("routes"):
        body["sections"]["transit"] = {
            "status": "ready",
            "data": first,
            "source": "TMAP",
            "at": storage.now(),
        }


async def section_data(body, name):
    p = body["destination"]
    coord = {k: p[k] for k in ("lat", "lng")}
    if name == "transit":
        addr = p["address"]
        route = (await commute.routes(body["originPoint"], [p]))[addr]
        if not route.get("routes"):
            return status_message("unavailable", route["status"])
        data, source = route, "TMAP"
    elif name == "meals":
        data = await asyncio.to_thread(meals.nearby, meals.Nearby(**coord, radius=1000))
        if not data["items"]:
            data = await asyncio.to_thread(
                meals.nearby, meals.Nearby(**coord, radius=3000)
            )
        data = {**data, "items": data["items"][:3]}
        source = "행정안전부 착한가격업소"
    elif name == "stays":
        data = await domestic_stays.domestic(
            domestic_stays.GuideQuery(**coord, radius=body.get("radius", 3000))
        )
        source = "숙박업 인허가·카카오 장소·업체별 예약 링크"
    else:

        async def get(deal):
            try:
                return await housing.prices(housing.HousingQuery(**coord, deal=deal))
            except ApiError as exc:
                return {"error": exc.message}

        values = await asyncio.gather(*(get(k) for k in ("jeonse", "monthly", "sale")))
        data = dict(zip(("jeonse", "monthly", "sale"), values))
        if all("error" in v for v in values):
            return status_message("unavailable", values[0]["error"])
        source = "국토교통부 신고 실거래가"
    return {
        "status": "empty" if data.get("items") == [] else "ready",
        "source": source,
        "at": storage.now(),
        "data": jsonable_encoder(data),
    }


async def resolved_section(body, name):
    try:
        result = await asyncio.wait_for(section_data(body, name), timeout=85)
    except Exception as exc:
        log.info("Section unavailable: %s %s", name, type(exc).__name__)
        result = status_message(
            "unavailable",
            exc.message
            if isinstance(exc, ApiError)
            else "자료를 불러오지 못했습니다. 다시 조회해 주세요.",
        )
    return result


async def prepare_reserve(body, point, route=None):
    # Use the private origin only for this owner's route query. Persist its
    # result with the draft, without copying the profile into the public brief.
    working = {**body, "originPoint": point, "initialTransit": route}
    setup(working)
    sections = working["sections"]
    if route and route.get("status") and not route.get("routes") and sections["transit"]["status"] == "loading":
        sections["transit"] = status_message("unavailable", route["status"])

    async def brief():
        try:
            body["postingSummary"] = await asyncio.wait_for(posting_summary.generate(body), timeout=40)
        except Exception as exc:
            body["summaryError"] = exc.message if isinstance(exc, ApiError) else "AI 요약을 불러오지 못했습니다."

    async def resolve(name):
        sections[name] = await resolved_section(working, name)

    await asyncio.gather(brief(), *(resolve(k) for k in SECTIONS if sections[k]["status"] == "loading"))
    body.update(sections=sections, revision=working["revision"], routeIndex=0)


async def fill(uid, body, name):
    result = await resolved_section(body, name)
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        for table, field in (("reports", "id"), ("saved_reports", "report_id")):
            for row in db.execute(
                f"SELECT id,body FROM {table} WHERE uid=? AND {field}=?",
                (uid, body["id"]),
            ).fetchall():
                current = storage.load(row["body"])
                if (
                    current["revision"] == body["revision"]
                    and current["sections"][name]["status"] == "loading"
                ):
                    current["sections"][name] = result
                    db.execute(
                        f"UPDATE {table} SET body=? WHERE id=?",
                        (storage.dump(current), row["id"]),
                    )


async def resume(uid, body):
    pending = []
    for name in SECTIONS:
        key = (uid, body["id"], body["revision"], name)
        if body["sections"][name]["status"] != "loading":
            continue
        if key not in tasks:
            task = asyncio.create_task(fill(uid, body, name))
            tasks[key] = task
            task.add_done_callback(lambda _, k=key: tasks.pop(k, None))
        pending.append(tasks[key])
    if pending and os.getenv("VERCEL") == "1":
        await asyncio.gather(*pending)
        return True
    return False


def view(db, uid, body):
    saved = db.execute(
        "SELECT id FROM saved_reports WHERE uid=? AND posting=?", (uid, body["posting"])
    ).fetchone()
    return {
        **{k: v for k, v in body.items() if k != "documentId"},
        "savedId": saved[0] if saved else None,
    }


@router.get("/{rid}")
async def read(rid: str, user=Depends(accounts.owner), load_sections: bool = True):
    with accounts.database() as db:
        body = storage.load(storage.record(db, user["id"], rid)["body"])
        result = view(db, user["id"], body)
    if load_sections and await resume(user["id"], body):
        with accounts.database() as db:
            latest = storage.load(storage.record(db, user["id"], rid)["body"])
            return view(db, user["id"], latest)
    return result


async def posting_brief(uid, key, *, saved=False):
    with accounts.database() as db:
        body = storage.load(storage.record(db, uid, key, saved)["body"])
    if "postingSummary" in body:
        return {"summary": body["postingSummary"], "facts": body.get("postingFacts")}
    facts = body.get("postingFacts")
    if facts is None and body.get("postingVersion"):
        # An older saved report may refer to a posting that was edited or closed since.
        try:
            items = await asyncio.to_thread(job_catalog.details, [body["posting"]])
        except ApiError:
            items = []
        if items and items[0]["postingVersion"] == body["postingVersion"]:
            facts = items[0]["postingFacts"]
    summary = await posting_summary.generate(body)
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        latest = storage.load(storage.record(db, uid, key, saved)["body"])
        if "postingSummary" in latest:
            return {"summary": latest["postingSummary"], "facts": latest.get("postingFacts")}
        for table, column in (("reports", "id"), ("saved_reports", "report_id")):
            row = db.execute(
                f"SELECT id,body FROM {table} WHERE uid=? AND {column}=?", (uid, body["id"])
            ).fetchone()
            if row:
                current = storage.load(row["body"])
                current["postingSummary"] = summary
                if facts is not None:
                    current["postingFacts"] = facts
                db.execute(f"UPDATE {table} SET body=? WHERE uid=? AND id=?",
                           (storage.dump(current), uid, row["id"]))
    return {"summary": summary, "facts": facts}


@router.post("/{rid}/posting-summary")
async def summary(rid: str, user=Depends(accounts.owner)):
    return await posting_brief(user["id"], rid)


class Change(BaseModel):
    revision: str


class Point(Coordinates):
    address: str = Field(min_length=1, max_length=150)
    name: str = Field(default="", max_length=150)


class Destination(Change):
    point: Point


class Options(Change):
    routeIndex: int | None = Field(default=None, ge=0, lt=3)
    radius: int | None = None


def persist(db, uid, body):
    db.execute(
        "UPDATE reports SET body=? WHERE id=? AND uid=?",
        (storage.dump(body), body["id"], uid),
    )


def edit(db, uid, rid, revision):
    db.execute("BEGIN IMMEDIATE")
    body = storage.load(storage.record(db, uid, rid)["body"])
    if body["revision"] != revision:
        raise ApiError(409, "STALE", "보고서가 변경되었습니다. 새로고침해 주세요.")
    return body


@router.patch("/{rid}/destination")
async def destination(rid: str, change: Destination, user=Depends(accounts.owner)):
    uid = user["id"]
    with accounts.database() as db:
        body = edit(db, uid, rid, change.revision)
        if body["remote"]:
            raise ApiError(422, "REMOTE", "원격 근무 공고입니다.")
        body["destination"] = change.point.model_dump()
        body.pop("commuteMatch", None)
        setup(body)
        persist(db, uid, body)
        result = view(db, uid, body)
    await resume(uid, body)
    return result


@router.patch("/{rid}/options")
async def options(rid: str, change: Options, user=Depends(accounts.owner)):
    uid = user["id"]
    with accounts.database() as db:
        body = edit(db, uid, rid, change.revision)
        if change.routeIndex is not None:
            routes = body["sections"]["transit"].get("data", {}).get("routes", [])
            if change.routeIndex >= len(routes):
                raise ApiError(422, "ROUTE", "선택할 수 없는 경로입니다.")
            body["routeIndex"] = change.routeIndex
        if change.radius is not None:
            if change.radius not in (3000, 5000, 10000) or not body["destination"]:
                raise ApiError(422, "RADIUS", "반경과 근무지를 확인해 주세요.")
            body.update(radius=change.radius, revision=uuid4().hex)
            body["sections"]["stays"] = {"status": "loading"}
        persist(db, uid, body)
        result = view(db, uid, body)
    await resume(uid, body)
    return result


@router.post("/{rid}/sections/{name}/retry")
async def retry(rid: str, name: str, change: Change, user=Depends(accounts.owner)):
    uid = user["id"]
    with accounts.database() as db:
        body = edit(db, uid, rid, change.revision)
        if name not in SECTIONS or body["sections"][name]["status"] != "unavailable":
            raise ApiError(409, "NOT_RETRYABLE", "다시 조회할 섹션을 확인해 주세요.")
        body["sections"][name] = {"status": "loading"}
        persist(db, uid, body)
        result = view(db, uid, body)
    await resume(uid, body)
    return result
