from uuid import uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from . import accounts, reports, storage
from .errors import ApiError

router = APIRouter(prefix="/api")


@router.put("/reports/{rid}/bookmark")
async def save(rid: str, user=Depends(accounts.owner)):
    uid = user["id"]
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = storage.record(db, uid, rid)
        body = storage.load(row["body"])
        db.execute(
            "INSERT INTO saved_reports VALUES(?,?,?,?,?,?) ON CONFLICT(uid,posting) DO NOTHING",
            (uuid4().hex, uid, body["posting"], rid, row["body"], storage.now()),
        )
        saved = db.execute(
            "SELECT * FROM saved_reports WHERE uid=? AND posting=?",
            (uid, body["posting"]),
        ).fetchone()
    await reports.resume(uid, storage.load(saved["body"]))
    return {"savedId": saved["id"]}


@router.get("/saved")
def listing(user=Depends(accounts.owner)):
    with accounts.database() as db:
        items = []
        for row in db.execute(
            "SELECT * FROM saved_reports WHERE uid=? ORDER BY saved_at DESC",
            (user["id"],),
        ):
            b = storage.load(row["body"])
            items.append(
                {k: b[k] for k in ("title", "company", "role", "end", "deadlineLabel", "closesAt") if k in b}
                | {"id": row["id"], "savedAt": row["saved_at"]}
            )
        return {"items": items}


def snapshot(row):
    body = storage.load(row["body"])
    body.pop("documentId", None)
    return {**body, "savedId": row["id"], "savedAt": row["saved_at"]}


@router.get("/saved/{sid}")
async def detail(sid: str, user=Depends(accounts.owner)):
    with accounts.database() as db:
        row = storage.record(db, user["id"], sid, True)
    body = snapshot(row)
    await reports.resume(user["id"], body)
    return body


@router.delete("/saved/{sid}")
def remove(sid: str, user=Depends(accounts.owner)):
    with accounts.database() as db:
        storage.record(db, user["id"], sid, True)
        db.execute("DELETE FROM saved_reports WHERE id=? AND uid=?", (sid, user["id"]))
    return {"removed": True}


@router.post("/saved/{sid}/posting-summary")
async def summary(sid: str, user=Depends(accounts.owner)):
    return await reports.posting_brief(user["id"], sid, saved=True)


class Compare(BaseModel):
    ids: list[str] = Field(min_length=2, max_length=3)


@router.post("/saved/compare")
async def compare(data: Compare, user=Depends(accounts.owner)):
    if len(set(data.ids)) != len(data.ids):
        raise ApiError(422, "DUPLICATE", "서로 다른 공고를 선택해 주세요.")
    with accounts.database() as db:
        items = [
            snapshot(storage.record(db, user["id"], sid, True)) for sid in data.ids
        ]
    for b in items:
        await reports.resume(user["id"], b)
    return {"items": items}
