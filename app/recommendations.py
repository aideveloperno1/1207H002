import asyncio
import logging
import os
import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel, Field

from . import accounts, eligibility, job_catalog, llm, matching, model_consent, reports, storage, resume_sources
from . import recommendation_trace
from .errors import ApiError

router = APIRouter(prefix="/api")
workers = set()
log = logging.getLogger(__name__)


def state_row(db, uid):
    row = db.execute("SELECT c.* FROM cycles c JOIN preferences p ON p.uid=c.uid WHERE c.uid=?", (uid,)).fetchone()
    if row is None:
        storage.ensure(db, uid)
        return db.execute("SELECT * FROM cycles WHERE uid=?", (uid,)).fetchone()
    return row


def stale_runs(db, uid):
    db.execute(
        "UPDATE runs SET state='failed',result=? WHERE uid=? AND state='running' AND until_time<?",
        (
            storage.dump({"message": "추천이 중단되었습니다. 다시 시도해 주세요."}),
            uid,
            time.time(),
        ),
    )


def run_view(row):
    return {"runId": row["id"], "status": row["state"], **storage.load(row["result"])}


def read_state(db, uid, provider):
    return db.execute(
        f"""SELECT c.cycle,c.version,c.current_id,p.point,
        r.id AS run_id,r.result AS run_result,w.id AS written_id,w.version AS written_version,w.updated_at,
        portfolio.id AS portfolio_id,portfolio.version AS portfolio_version,
        coalesce(s.source,'pdf') AS source,
        EXISTS(SELECT 1 FROM model_consents WHERE uid=c.uid AND provider=?) AS consent,
        EXISTS(SELECT 1 FROM experience_documents d WHERE d.uid=c.uid AND {resume_sources.ELIGIBLE}) AS eligible,
        EXISTS(SELECT 1 FROM experience_documents WHERE uid=c.uid AND kind='resume' AND status='active') AS pdf
        FROM cycles c JOIN preferences p ON p.uid=c.uid
        LEFT JOIN runs r ON r.uid=c.uid AND r.state='running' AND r.until_time>=?
        LEFT JOIN written_resumes w ON w.uid=c.uid
        LEFT JOIN resume_source_preferences s ON s.uid=c.uid
        LEFT JOIN experience_documents portfolio ON portfolio.uid=c.uid
            AND portfolio.kind='portfolio' AND portfolio.status IN ('active','paused')
        WHERE c.uid=?""", (provider, time.time(), uid)
    ).fetchone()


@router.get("/recommendation-state")
def state(user=Depends(accounts.owner), include_report: bool = False):
    uid, provider = user["id"], llm.provider()
    with accounts.database() as db:
        row = read_state(db, uid, provider)
        if row is None:
            storage.ensure(db, uid)
            row = read_state(db, uid, provider)
        extra = {}
        if include_report and row["current_id"]:
            body = storage.load(storage.record(db, uid, row["current_id"])["body"])
            extra["report"] = reports.view(db, uid, body)
    return {**state_view(row, provider), **extra}


def state_view(row, provider):
    return {
        "cycle": row["cycle"], "version": row["version"], "reportId": row["current_id"],
        "run": {"runId": row["run_id"], "status": "running", **storage.load(row["run_result"])} if row["run_id"] else None,
        "consent": bool(row["consent"]), "provider": provider, "providerLabel": llm.LABELS[provider],
        "hasDocument": bool(row["eligible"]), "resumeSource": row["source"],
        "writtenUpdated": row["updated_at"],
        "writtenRevision": {"id": row["written_id"], "version": row["written_version"]} if row["written_id"] else None,
        "hasResumePdf": bool(row["pdf"]),
        "portfolioRevision": {"id": row["portfolio_id"], "version": row["portfolio_version"]} if row["portfolio_id"] else None,
        "originPoint": storage.load(row["point"]) if row["point"] else None,
    }


class Consent(BaseModel):
    enabled: bool
    provider: str | None = None


@router.put("/account/consent")
def consent(data: Consent, user=Depends(accounts.owner)):
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        storage.ensure(db, user["id"])
        if not data.enabled and resume_sources.source(db, user["id"]) == "written":
            resume_sources.select_source(db, user["id"], "none")
        model_consent.update(db, user["id"], data.enabled, data.provider)
    return {"consent": data.enabled}


class Version(BaseModel):
    expectedVersion: int = Field(ge=0)


class Start(Version):
    mode: Literal["first", "next"]


def replay(db, uid, key, action):
    old = db.execute(
        "SELECT action,result FROM commands WHERE uid=? AND token=?", (uid, key)
    ).fetchone()
    if old and old["action"] != action:
        raise ApiError(409, "TOKEN", "요청 식별자가 중복되었습니다.")
    return storage.load(old["result"]) if old else None


def remember(db, uid, key, action, result):
    db.execute(
        "INSERT INTO commands VALUES(?,?,?,?)", (uid, key, action, storage.dump(result))
    )
    return result


def check_version(c, version):
    if c["version"] != version:
        raise ApiError(
            409,
            "STALE",
            "다른 탭에서 추천 상태가 바뀌었습니다. 현재 공고를 불러와 주세요.",
        )


def seen_postings(db, uid, cycle):
    return {r[0] for r in db.execute(
        "SELECT posting FROM reports WHERE uid=? AND cycle=?", (uid, cycle)
    )}


def preferences(user, pref):
    return {
        "origin": user["origin"],
        "connected": user["connected"],
        "originVersion": pref["origin_version"],
        "point": storage.load(pref["point"]) if pref["point"] else None,
    }


async def find_report(uid, prefs, seen, scan):
    # The same click can continue past a batch with no qualified role. Keep a
    # per-run page and time ceiling so retries cannot fan out indefinitely.
    scan["pageBudget"] = 4
    started = time.monotonic()
    for _ in range(3):
        choice, scan = await matching.select(uid, prefs, seen, scan)
        if choice or (not scan["pool"] and not scan["more"]):
            break
        if time.monotonic() - started > 55 or (
            not scan["pool"] and scan.get("pageBudget", 0) == 0
        ):
            break
    scan.pop("pageBudget", None)
    return choice, scan


def finish(db, uid, rid, c, prefs, scan, choice, stamp):
    if choice:
        report_id = uuid4().hex
        choice.update(
            id=report_id,
            createdAt=storage.now(),
            originPoint=prefs["point"],
            originVersion=prefs["originVersion"],
        )
        if "sections" not in choice:
            reports.setup(choice)
        db.execute(
            "INSERT INTO reports VALUES(?,?,?,?,?)",
            (
                report_id,
                uid,
                c["cycle"],
                choice["posting"],
                storage.dump(choice),
            ),
        )
        db.execute(
            "UPDATE cycles SET current_id=? WHERE uid=?", (report_id, uid)
        )
        result = {"reportId": report_id}
        status = "done"
    else:
        status = "continue" if scan["pool"] or scan["more"] else "exhausted"
        result = {
            "message": "다음 후보를 이어서 확인할 수 있습니다."
            if status == "continue"
            else ("출발지 주변에서 현재 조건에 맞는 공고를 모두 확인했어요."
                  if prefs.get("point") else "현재 추천할 공고를 모두 확인했어요.")
        }
        if status == "continue":
            result["nextVersion"] = c["version"] + 1
    scan["profileStamp"] = stamp
    db.execute(
        "UPDATE cycles SET version=version+1,scan=? WHERE uid=?",
        (storage.dump(scan), uid),
    )
    db.execute(
        "UPDATE runs SET state=?,result=? WHERE id=?",
        (status, storage.dump(result), rid),
    )
    return {"status": status, **result}


def attach_report(db, uid, outcome, report):
    provider = llm.provider()
    outcome["state"] = state_view(read_state(db, uid, provider), provider)
    outcome["report"] = reports.view(db, uid, report)


def consume_prepared(db, uid, rid, cycle, prefs, scan, seen, stamp):
    queue = scan.get("prepared", [])
    while queue:
        entry = queue.pop(0)
        report = entry["report"]
        if report["posting"] in seen or eligibility.report_blocked(report):
            continue  # a queue prepared before the rules existed may hold a disability-only posting
        if not job_catalog.confirm(report, db):
            continue
        row = db.execute(
            f"""SELECT c.text FROM experience_chunks c JOIN experience_documents d ON d.id=c.document
                WHERE d.uid=? AND d.id=? AND c.id=? AND c.enabled=1 AND c.kind!='team' AND {resume_sources.ELIGIBLE}""",
            (uid, report["documentId"], entry["chunk"]),
        ).fetchone()
        if row is None:
            continue
        report["intro"] = matching.introduction(row[0], entry["fact"])
        scan["pool"] = [key for key in scan["pool"] if key != report["posting"]]
        outcome = finish(db, uid, rid, cycle, prefs, scan, report, stamp)
        attach_report(db, uid, outcome, report)
        return outcome
    return None


def timed_stages(scan):
    return [stage for entry in scan.get("prepared", []) for stage in entry["report"]["stages"]
            if stage.get("start") and stage.get("end")]


def current_run(db, uid, rid):
    db.execute("BEGIN IMMEDIATE")
    cycle = state_row(db, uid)
    run = db.execute("SELECT * FROM runs WHERE id=? AND uid=?", (rid, uid)).fetchone()
    if not run or run["state"] != "running":
        return cycle, None
    if (cycle["cycle"] != run["cycle"] or cycle["version"] != run["version"]
            or storage.stamp(db, uid) != run["stamp"]):
        raise ApiError(409, "CHANGED", "추천 중 내 정보가 바뀌었습니다. 다시 시도해 주세요.")
    return cycle, run


async def generate(uid, rid, prefs, seen, scan):
    return await recommendation_trace.capture(_generate(uid, rid, prefs, seen, scan))


async def _generate(uid, rid, prefs, seen, scan):
    try:
        if scan.get("prepared"):
            # Only queued postings with dated stages and a connected calendar get here.
            spans = await matching.calendar_for(timed_stages(scan), True, uid)
            if spans is not None and all(
                matching.schedule(entry["report"]["stages"], spans) == entry["report"]["schedule"]
                for entry in scan["prepared"]
            ):
                with accounts.database() as db:
                    cycle, run = current_run(db, uid, rid)
                    if not run:
                        return
                    with matching.measure(prefs.setdefault("timings", {}), "prepared"):
                        outcome = consume_prepared(db, uid, rid, cycle, prefs, scan, seen, run["stamp"])
                    if outcome:
                        return outcome
            scan.pop("prepared", None)
        choice, scan = await asyncio.wait_for(
            find_report(uid, prefs, seen, scan), timeout=190
        )
        with accounts.database() as db:
            c, run = current_run(db, uid, rid)
            if not run:
                return
            if choice and not job_catalog.confirm(choice, db):
                raise ApiError(409, "CLOSED", "조회 중 공고 내용이나 접수 상태가 바뀌었습니다. 다시 시도해 주세요.")
            with recommendation_trace.stage("Save recommendation"):
                outcome = finish(db, uid, rid, c, prefs, scan, choice, run["stamp"])
            if choice:
                recommendation_trace.selected(choice["posting"])
            if choice and os.getenv("VERCEL") == "1":
                attach_report(db, uid, outcome, choice)
        if choice and os.getenv("VERCEL") != "1":
            await reports.resume(uid, choice)
        return outcome
    except Exception as exc:
        log.info("Run unavailable %s %s", rid, type(exc).__name__)
        result = {
            "message": exc.message
            if isinstance(exc, ApiError)
            else "추천 자료를 불러오지 못했습니다. 잠시 뒤 다시 시도해 주세요."
        }
        with accounts.database() as db:
            db.execute(
                "UPDATE runs SET state='failed',result=? WHERE uid=? AND id=? AND state='running'",
                (storage.dump(result), uid, rid),
            )
        return {"status": "failed", **result}


class Reserve(Version):
    reportId: str


@router.post("/recommendation-reserve")
async def reserve(data: Reserve, user=Depends(accounts.owner)):
    # A separate, client-initiated request keeps the function alive on Vercel
    # while the current report is already visible. The lease spans instances.
    uid = user["id"]
    token = uuid4().hex
    day = matching.today().isoformat()
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        c = db.execute("SELECT * FROM cycles WHERE uid=?", (uid,)).fetchone()
        if not c or c["current_id"] != data.reportId or c["version"] != data.expectedVersion:
            return {"status": "stale"}
        scan = storage.load(c["scan"])
        stamp = storage.stamp(db, uid)
        if scan.get("profileStamp") != stamp or scan.get("day") != day or not model_consent.allowed(db, uid):
            return {"status": "stale"}
        queue = scan.get("prepared", [])
        ready = [entry for entry in queue if "sections" in entry["report"]]
        legacy = [entry for entry in queue if "sections" not in entry["report"]]
        finished_here = scan.get("reservedFor") == data.reportId and scan.get("reservePassReport") == data.reportId
        if len(ready) >= 2 or (finished_here and not legacy):
            return {"status": "ready", "count": len(ready)}
        if scan.get("reserveLease", {}).get("until", 0) > time.time() or db.execute(
            "SELECT 1 FROM runs WHERE uid=? AND state='running' AND until_time>=?", (uid, time.time())
        ).fetchone():
            return {"status": "busy"}
        cycle = c["cycle"]
        scan.pop("reservedFor", None)
        scan["prepared"] = ready
        scan["reserveLease"] = {"token": token, "until": time.time() + 165}
        db.execute("UPDATE cycles SET scan=? WHERE uid=?", (storage.dump(scan), uid))
        seen = seen_postings(db, uid, c["cycle"])
        prefs = preferences(user, db.execute("SELECT * FROM preferences WHERE uid=?", (uid,)).fetchone())
        prefs["reserve"] = True
    additions = list(legacy)
    seen.update(entry["report"]["posting"] for entry in queue)
    updated = scan.copy()
    updated.pop("prepared", None)
    try:
        # Hydrate each successful batch immediately. A second selection must
        # not delay a report already selected for the first empty slot.
        if not additions:
            prefs["vacancies"] = 2 - len(ready)
            choice, updated = await asyncio.wait_for(
                find_report(uid, prefs, seen, updated), timeout=55
            )
            batch = updated.pop("prepared", [])
            if choice:
                additions.extend(e for e in batch[:prefs["vacancies"]] if e["report"]["posting"] not in seen)
    except Exception as exc:
        log.info("Reserve selection unavailable: %s", type(exc).__name__)
        updated = None
    def publish(entries, finished):
        return store_reserve(uid, cycle, token, stamp, day, data.reportId, entries,
                             updated if finished else None, finished)

    # Check ownership and consent again after selection, before using the origin.
    if publish([], False)["status"] == "stale":
        return {"status": "stale", "count": 0}
    async with asyncio.TaskGroup() as group:
        tasks = [
            group.create_task(reports.prepare_reserve(
                e["report"], prefs["point"], prefs.get("reserveRoutes", {}).get(e["report"]["posting"])
            )) for e in additions
        ]
        if len(tasks) > 1:
            await tasks[0]
            publish(additions[:1], False)
    return publish(additions, True)


def store_reserve(uid, cycle, token, stamp, day, report_id, additions, updated, finished):
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        c = db.execute("SELECT * FROM cycles WHERE uid=?", (uid,)).fetchone()
        if not c:
            return {"status": "stale"}
        previous = storage.load(c["scan"])
        if c["cycle"] != cycle or previous.get("reserveLease", {}).get("token") != token:
            return {"status": "stale", "count": 0}
        if storage.stamp(db, uid) != stamp or not model_consent.allowed(db, uid) or matching.today().isoformat() != day:
            db.execute("UPDATE cycles SET scan='{}' WHERE uid=?", (uid,))
            return {"status": "stale", "count": 0}
        # Ready entries may have been opened while their replacements were in flight.
        shown = seen_postings(db, uid, cycle)
        merged = list(previous.get("prepared", []))
        occupied = shown | {e["report"]["posting"] for e in merged}
        for entry in additions:
            key = entry["report"]["posting"]
            if len(merged) < 2 and key not in occupied:
                merged.append(entry)
                occupied.add(key)
        final = updated if updated is not None else previous
        final["prepared"] = merged
        final["pool"] = [key for key in final.get("pool", []) if key not in shown]
        final["profileStamp"] = stamp
        status = "ready" if updated is not None or merged else "unavailable"
        if finished:
            final.pop("reserveLease", None)
            passes = previous.get("reservePasses", 0) if previous.get("reservePassReport") == report_id else 0
            final.update(reservePassReport=report_id, reservePasses=passes + 1)
            # A batch with no match can still advance the catalog cursor.
            # Bound speculative work across retries and across browser tabs.
            if (c["current_id"] == report_id and updated is not None and len(merged) < 2
                    and (final["pool"] or final.get("more")) and passes + 1 < 6):
                status = "continue"
            else:
                final["reservedFor"] = report_id
        db.execute("UPDATE cycles SET scan=? WHERE uid=?", (storage.dump(final), uid))
        return {"status": status, "count": len(merged)}



@router.post("/recommendation-runs", status_code=202)
async def start(
    data: Start,
    response: Response,
    user=Depends(accounts.owner),
    key: str = Header(alias="Idempotency-Key", min_length=8, max_length=100),
):
    uid = user["id"]
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        c = state_row(db, uid)
        old = replay(db, uid, key, data.mode)
        if old:
            return old
        check_version(c, data.expectedVersion)
        stale_runs(db, uid)
        existing = db.execute(
            "SELECT * FROM runs WHERE uid=? AND state='running'", (uid,)
        ).fetchone()
        if existing:
            return remember(db, uid, key, data.mode, {"runId": existing["id"]})
        if data.mode == "first" and c["current_id"]:
            return remember(db, uid, key, data.mode, {"reportId": c["current_id"]})
        pref = db.execute("SELECT * FROM preferences WHERE uid=?", (uid,)).fetchone()
        if not model_consent.allowed(db, uid):
            raise ApiError(
                422, "CONSENT", "내 정보에서 현재 AI 제공자의 추천 활용에 동의해 주세요."
            )
        if not db.execute(
            f"SELECT 1 FROM experience_documents d WHERE d.uid=? AND {resume_sources.ELIGIBLE}", (uid,)
        ).fetchone():
            raise ApiError(
                422, "NEEDS_DOCUMENT", "이력서 또는 포트폴리오를 등록해 주세요."
            )
        stamp = storage.stamp(db, uid)
        scan = storage.load(c["scan"])
        if scan.get("profileStamp") != stamp:
            scan = {}
        lease = scan.get("reserveLease", {})
        if (scan.get("day") == matching.today().isoformat() and scan.get("prepared")
                and "sections" not in scan["prepared"][0]["report"]):
            return {"preparing": True, "prepareReport": c["current_id"]}
        if (not scan.get("prepared") and lease.get("until", 0) > time.time()
                and scan.get("day") == matching.today().isoformat()):
            return {"preparing": True}
        if lease and lease.get("until", 0) <= time.time():
            # An expired worker may still finish while this foreground run is active.
            scan.pop("reserveLease", None)
            db.execute("UPDATE cycles SET scan=? WHERE uid=?", (storage.dump(scan), uid))
        rid = uuid4().hex
        db.execute(
            "INSERT INTO runs(id,uid,cycle,version,stamp,state,until_time) VALUES(?,?,?,?,?,'running',?)",
            (rid, uid, c["cycle"], c["version"], stamp, time.time() + 205),
        )
        result = remember(db, uid, key, data.mode, {"runId": rid})
        seen = seen_postings(db, uid, c["cycle"])
        prefs = preferences(user, pref)
        if scan.get("day") != matching.today().isoformat():
            scan.pop("prepared", None)
        if scan.get("prepared") and not (prefs["connected"] and timed_stages(scan)):
            timings = {}
            with matching.measure(timings, "prepared"):
                outcome = consume_prepared(db, uid, rid, c, prefs, scan, seen, stamp)
            if outcome:
                response.headers["Server-Timing"] = f"prepared;dur={timings['prepared']:.1f}"
                return {**result, "outcome": outcome}
    if os.getenv("VERCEL") == "1":
        prefs["timings"] = {}
        outcome = await generate(uid, rid, prefs, seen, scan)
        response.headers["Server-Timing"] = ", ".join(
            f"{name};dur={duration:.1f}" for name, duration in prefs["timings"].items()
        )
        return {**result, "outcome": outcome}
    task = asyncio.create_task(generate(uid, rid, prefs, seen, scan))
    workers.add(task)
    task.add_done_callback(workers.discard)
    return result


@router.get("/recommendation-runs/{rid}")
def get_run(rid: str, user=Depends(accounts.owner)):
    with accounts.database() as db:
        stale_runs(db, user["id"])
        row = db.execute(
            "SELECT * FROM runs WHERE uid=? AND id=?", (user["id"], rid)
        ).fetchone()
        if not row:
            raise ApiError(404, "NOT_FOUND", "추천 요청을 찾지 못했습니다.")
        return run_view(row)


@router.post("/recommendation-cycles/reset")
def reset(
    data: Version,
    user=Depends(accounts.owner),
    key: str = Header(alias="Idempotency-Key", min_length=8, max_length=100),
):
    uid = user["id"]
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        c = state_row(db, uid)
        old = replay(db, uid, key, "reset")
        if old:
            return old
        check_version(c, data.expectedVersion)
        db.execute(
            "UPDATE cycles SET current_id=NULL,version=version+1,cycle=cycle+1,scan='{}' WHERE uid=?",
            (uid,),
        )
        db.execute(
            "UPDATE runs SET state='cancelled' WHERE uid=? AND state='running'", (uid,)
        )
        return remember(db, uid, key, "reset", {"cycle": c["cycle"] + 1})
