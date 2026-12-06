from typing import Literal
from uuid import UUID
from urllib.parse import quote

from fastapi import APIRouter, Depends, Response
from pydantic import Field

from . import accounts, resume_sources, storage
from .errors import ApiError
from .resume_layout import SECTIONS, normalize, presentation
from .schedule import Input

router = APIRouter(prefix="/api/account")


class Revision(Input):
    id: UUID
    version: int = Field(ge=0)


class Draft(Revision):
    body: dict


class Visibility(Input):
    school: bool = True
    phone: bool = True
    email: bool = True
    links: bool = True


class Export(Revision):
    visibility: Visibility = Field(default_factory=Visibility)


class Selection(Input):
    source: Literal["pdf", "written", "none"]
    id: UUID | None = None
    version: int | None = None
    consent: bool = False


def read(db, uid):
    return db.execute("SELECT * FROM written_resumes WHERE uid=?", (uid,)).fetchone()


def view(row):
    if row is None:
        return None
    return {
        "id": row["id"],
        "version": row["version"],
        "updatedAt": row["updated_at"],
        "body": storage.load(row["body"]),
    }


def check(row, identifier, version):
    if not row or row["id"] != str(identifier) or row["version"] != version:
        raise ApiError(
            409,
            "RESUME_CHANGED",
            "다른 화면에서 이력서가 변경되었습니다. 최신 내용을 다시 불러와 주세요.",
        )


@router.get("/written-resume")
def get_resume(user=Depends(accounts.owner)):
    with accounts.database() as db:
        return {
            "resume": view(read(db, user["id"])),
            "schema": SECTIONS,
            "source": resume_sources.source(db, user["id"]),
        }


@router.put("/written-resume")
def save_resume(data: Draft, user=Depends(accounts.owner)):
    uid = user["id"]
    body = normalize(data.body)
    encoded = storage.dump(body)
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = read(db, uid)
        if (
            row
            and row["id"] == str(data.id)
            and row["body"] == encoded
            and row["version"] in (data.version, data.version + 1)
        ):
            return view(row)
        if row or data.version:
            check(row, data.id, data.version)
        db.execute(
            """INSERT INTO written_resumes(uid,id,version,body,updated_at) VALUES(?,?,1,?,?)
            ON CONFLICT(uid) DO UPDATE SET version=written_resumes.version+1,body=excluded.body,updated_at=excluded.updated_at""",
            (uid, str(data.id), encoded, storage.now()),
        )
        if resume_sources.source(db, uid) == "written":
            if not resume_sources.publish(db, uid, body):
                resume_sources.select_source(db, uid, "none")
        return view(read(db, uid))


@router.delete("/written-resume")
def delete_resume(id: UUID, version: int, user=Depends(accounts.owner)):
    uid = user["id"]
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        check(read(db, uid), id, version)
        if resume_sources.source(db, uid) == "written":
            resume_sources.select_source(db, uid, "none")
        db.execute("DELETE FROM written_resumes WHERE uid=?", (uid,))
    return {"deleted": True}


@router.put("/resume-source")
def choose(data: Selection, user=Depends(accounts.owner)):
    uid = user["id"]
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        storage.ensure(db, uid)
        if data.source != "none":
            if data.consent:
                db.execute(
                    "UPDATE preferences SET consent=1,profile_version=profile_version+1 WHERE uid=? AND consent=0",
                    (uid,),
                )
            if not db.execute(
                "SELECT consent FROM preferences WHERE uid=?", (uid,)
            ).fetchone()[0]:
                raise ApiError(
                    422, "CONSENT", "추천에 개인정보를 사용하는 데 동의해 주세요."
                )
        if data.source == "written":
            row = read(db, uid)
            check(row, data.id, data.version)
            if not resume_sources.publish(db, uid, storage.load(row["body"])):
                raise ApiError(
                    422,
                    "NO_EXPERIENCE",
                    "교육·경력·프로젝트에서 직접 수행한 일 등 경험을 한 가지 입력해 주세요.",
                )
        if (
            data.source == "pdf"
            and not db.execute(
                "SELECT id FROM experience_documents WHERE uid=? AND kind='resume' AND status='active'",
                (uid,),
            ).fetchone()
        ):
            raise ApiError(422, "NO_PDF", "먼저 이력서 PDF를 등록해 주세요.")
        resume_sources.select_source(db, uid, data.source)
    return {"source": data.source}


def for_output(data, uid):
    with accounts.database() as db:
        row = read(db, uid)
        check(row, data.id, data.version)
        return presentation(storage.load(row["body"]), data.visibility.model_dump())


@router.post("/written-resume/preview")
def preview(data: Export, user=Depends(accounts.owner)):
    return for_output(data, user["id"])


@router.post("/written-resume/docx")
def download(data: Export, user=Depends(accounts.owner)):
    from .resume_word import create_docx

    content = create_docx(for_output(data, user["id"]))
    return Response(
        content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": "attachment; filename=resume.docx; filename*=UTF-8''"
            + quote("이력서.docx")
        },
    )
