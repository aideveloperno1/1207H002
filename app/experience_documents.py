import hashlib
import io
import json
import time
from collections import Counter
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from starlette.datastructures import UploadFile
from pydantic import Field
from pypdf import PdfReader
from starlette.concurrency import run_in_threadpool

from . import accounts, storage, credentials, model_consent, resume_sources
from .errors import ApiError
from .experience_organization import organize
from .experience_retrieval import MODEL, clean, encode
from .schedule import Input

router = APIRouter(prefix="/api/account/experience-documents")
LIMIT = 5 * 1024 * 1024


def chunks_from_pdf(data):
    if not data.startswith(b"%PDF-"):
        raise ApiError(422, "BAD_PDF", "텍스트 PDF 파일을 선택하세요.")
    try:
        pdf = PdfReader(io.BytesIO(data))
        if pdf.is_encrypted or not 1 <= len(pdf.pages) <= 30:
            raise ApiError(
                422, "BAD_PDF", "암호를 해제한 30페이지 이하 PDF를 올려 주세요."
            )
        pages = []
        for page in pdf.pages:
            text = page.extract_text() or ""
            pages.append([line.strip() for line in text.splitlines()])
            if sum(sum(map(len, lines)) for lines in pages) > 90000:
                raise ApiError(
                    422, "PDF_LENGTH", "경험 부분을 추려 더 짧은 PDF로 올려 주세요."
                )
    except ApiError:
        raise
    except Exception:
        raise ApiError(
            422,
            "BAD_PDF",
            "PDF를 읽지 못했습니다. 다시 내보내거나 경험을 직접 입력하세요.",
        ) from None
    edges = Counter()
    for lines in pages:
        if lines:
            edges.update(set([lines[0], lines[-1]]))
    chunks, missing = [], []
    for page_no, lines in enumerate(pages, 1):
        content = []
        paragraph = ""
        for i, line in enumerate(lines):
            if (
                i in (0, len(lines) - 1)
                and len(pages) > 1
                and edges[line] >= max(2, len(pages) * 0.7)
            ):
                continue
            stripped = clean(line)
            boundary = (
                not stripped
                or stripped.startswith(("-", "•", "▪", "●", "■"))
                or stripped.endswith((":", "："))
            )
            if paragraph and (
                boundary
                or len(paragraph) + len(stripped) > 400
                or paragraph.endswith((".", "다", "습니다"))
            ):
                content.append(paragraph)
                paragraph = ""
            if stripped:
                paragraph = (paragraph + " " + stripped).strip()
        if paragraph:
            content.append(paragraph)
        if not content:
            missing.append(page_no)
        for line in content:
            # Each source line remains editable, including bullet items in multi-column PDFs.
            while line:
                cut = 480
                if len(line) > cut:
                    cut = (
                        max(line.rfind(" ", 240, 480), line.rfind(".", 240, 480)) + 1
                        or cut
                    )
                chunks.append((page_no, line[:cut].strip()))
                line = line[cut:].strip()
    if not chunks:
        raise ApiError(
            422,
            "NO_TEXT",
            "읽을 수 있는 텍스트가 없습니다. 경험을 붙여 넣거나 텍스트 PDF를 올려 주세요.",
        )
    if len(chunks) > 240:
        raise ApiError(
            422, "PDF_LENGTH", "문단이 너무 많습니다. 경험 부분만 골라 올려 주세요."
        )
    return chunks, missing


def expire(db, uid):
    db.execute(
        "DELETE FROM experience_documents WHERE uid=? AND status='draft' AND created<?",
        (uid, time.time() - 86400),
    )


def get_doc(db, uid, doc_id):
    row = db.execute(
        "SELECT id,kind,status,version,warnings FROM experience_documents WHERE uid=? AND id=? AND kind IN ('resume','portfolio')",
        (uid, doc_id),
    ).fetchone()
    if not row:
        raise ApiError(404, "NO_DOCUMENT", "문서를 찾을 수 없습니다.")
    return {**dict(row), "warnings": json.loads(row["warnings"])}


def detail(db, uid, doc_id):
    doc = get_doc(db, uid, doc_id)
    doc["chunks"] = [
        dict(r)
        for r in db.execute(
            "SELECT id,page,text,kind,enabled,edited FROM experience_chunks WHERE document=? ORDER BY seq",
            (doc_id,),
        )
    ]
    return doc


@router.get("")
def list_docs(user=Depends(accounts.owner)):
    with accounts.database() as db:
        expire(db, user["id"])
        return {
            "documents": [
                dict(r)
                for r in db.execute(
                    "SELECT id,kind,status,version FROM experience_documents WHERE uid=? AND kind IN ('resume','portfolio') ORDER BY kind,status",
                    (user["id"],),
                )
            ]
        }


@router.get("/{doc_id}")
def read_doc(doc_id: str, user=Depends(accounts.owner)):
    with accounts.database() as db:
        expire(db, user["id"])
        return detail(db, user["id"], doc_id)


@router.post("")
async def upload(request: Request, user=Depends(accounts.owner)):
    # Bound the complete multipart body before allowing the parser to spool any file.
    payload = bytearray()
    async for block in request.stream():
        if len(payload) + len(block) > LIMIT + 16384:
            raise ApiError(413, "PDF_SIZE", "5 MiB 이하 PDF를 올려 주세요.")
        payload.extend(block)

    async def receive():
        return {"type": "http.request", "body": bytes(payload), "more_body": False}

    async with Request(request.scope, receive).form(
        max_files=1, max_fields=1, max_part_size=LIMIT
    ) as form:
        kind, file = form.get("kind"), form.get("file")
        if kind not in ("resume", "portfolio") or not isinstance(file, UploadFile):
            raise ApiError(422, "BAD_UPLOAD", "문서 종류와 PDF를 선택하세요.")
        data = await file.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise ApiError(413, "PDF_SIZE", "5 MiB 이하 PDF를 올려 주세요.")
    digest = hashlib.sha256(data).hexdigest()
    chunks, missing = await run_in_threadpool(chunks_from_pdf, data)
    uid = user["id"]
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        expire(db, uid)
        existing = db.execute(
            "SELECT id FROM experience_documents WHERE uid=? AND kind=? AND hash=?",
            (uid, kind, digest),
        ).fetchone()
        if existing:
            return detail(db, uid, existing["id"])
        db.execute(
            "DELETE FROM experience_documents WHERE uid=? AND kind=? AND status='draft'",
            (uid, kind),
        )
        doc_id = uuid4().hex
        db.execute(
            "INSERT INTO experience_documents VALUES(?,?,?,'draft',1,?,?,?)",
            (doc_id, uid, kind, digest, int(time.time()), json.dumps(missing)),
        )
        db.executemany(
            "INSERT INTO experience_chunks(id,document,seq,page,text,kind,enabled) VALUES(?,?,?,?,?,'team',0)",
            [
                (uuid4().hex, doc_id, i, page, text)
                for i, (page, text) in enumerate(chunks)
            ],
        )
        return detail(db, uid, doc_id)


class Edit(Input):
    id: str
    text: str = Field(max_length=1000)
    kind: Literal["personal", "team", "course"]
    enabled: bool


class Review(Input):
    version: int
    chunks: list[Edit] = Field(min_length=1, max_length=240)
    registerOnly: bool = False


class OrganizeRequest(Input):
    version: int
    useAI: bool


def changed():
    return ApiError(409, "DOCUMENT_CHANGED", "문서가 변경되었습니다. 다시 열어 주세요.")


@router.post("/{doc_id}/organize")
async def organize_draft(doc_id: str, body: OrganizeRequest, user=Depends(accounts.owner)):
    uid = user["id"]
    with accounts.database() as db:
        expire(db, uid)
        doc = detail(db, uid, doc_id)
        if doc["status"] != "draft" or doc["version"] != body.version:
            raise changed()
    def check_consent():
        with accounts.database() as db:
            if not model_consent.allowed(db, uid):
                raise ApiError(409, "CONSENT", "내 정보에서 현재 AI 제공자의 문서 활용에 동의해 주세요.")

    if body.useAI:
        check_consent()
    kinds, mode = await organize(doc["chunks"], body.useAI, check_consent)
    kinds = ["personal" if credentials.documented(c["text"]) else kind
             for c,kind in zip(doc["chunks"],kinds,strict=True)]
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        updated = db.execute(
            "UPDATE experience_documents SET version=version+1 WHERE uid=? AND id=? AND version=? AND status='draft'",
            (uid, doc_id, body.version),
        )
        if not updated.rowcount:
            raise changed()
        db.executemany(
            "UPDATE experience_chunks SET kind=?,enabled=? WHERE document=? AND id=?",
            [(kind, kind != "team", doc_id, c["id"]) for c, kind in zip(doc["chunks"], kinds, strict=True)],
        )
        return {**detail(db, uid, doc_id), "organization": mode}


@router.put("/{doc_id}")
def activate(doc_id: str, body: Review, user=Depends(accounts.owner)):
    uid = user["id"]
    with accounts.database() as db:
        expire(db, uid)
        doc = detail(db, uid, doc_id)
    edits = {c.id: c for c in body.chunks}
    if (
        doc["version"] != body.version
        or len(edits) != len(body.chunks)
        or set(edits) != {c["id"] for c in doc["chunks"]}
    ):
        raise changed()
    active = [c for c in body.chunks if c.enabled]
    if not active or any(not clean(c.text) for c in active):
        raise ApiError(
            422, "EMPTY_REVIEW", "사용할 경험 문단을 선택하고 내용을 확인하세요."
        )
    vectors = dict(
        zip(
            [c.id for c in active],
            encode([clean(c.text) for c in active], "passage"),
            strict=True,
        )
    )
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        if get_doc(db, uid, doc_id)["version"] != body.version:
            raise changed()
        previous = db.execute(
            "SELECT id,status FROM experience_documents WHERE uid=? AND kind=? AND status IN ('active','paused')",
            (uid, doc["kind"]),
        ).fetchone()
        status = previous["status"] if previous else "active"
        if not previous and body.registerOnly:
            if doc["kind"] == "portfolio":
                status = "paused"
            elif resume_sources.source(db, uid) == "pdf":
                resume_sources.select_source(db, uid, "none")
        if previous and previous["id"] != doc_id:
            storage.redact(db, uid, document=previous["id"])
            db.execute("DELETE FROM experience_documents WHERE uid=? AND id=?", (uid, previous["id"]))
        db.execute(
            "UPDATE experience_documents SET status=?,version=version+1 WHERE id=?",
            (status, doc_id),
        )
        for old in doc["chunks"]:
            edit = edits[old["id"]]
            text = clean(edit.text)
            v = vectors.get(edit.id)
            db.execute(
                "UPDATE experience_chunks SET text=?,kind=?,enabled=?,edited=?,vector=?,model=? WHERE id=? AND document=?",
                (
                    text,
                    edit.kind,
                    edit.enabled,
                    old["edited"] or old["text"] != text,
                    v,
                    MODEL if v else None,
                    edit.id,
                    doc_id,
                ),
            )
        return detail(db, uid, doc_id)


class PortfolioUse(Input):
    version: int
    enabled: bool
    consent: bool = False
    provider: str | None = None


@router.put("/{doc_id}/recommendation-use")
def select_portfolio(doc_id: str, body: PortfolioUse, user=Depends(accounts.owner)):
    uid = user["id"]
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        doc = get_doc(db, uid, doc_id)
        if doc["kind"] != "portfolio" or doc["status"] == "draft" or doc["version"] != body.version:
            raise changed()
        storage.ensure(db, uid)
        if body.enabled:
            resume_sources.allow_material(db, uid, "portfolio", body.consent, body.provider)
        status = "active" if body.enabled else "paused"
        if status != doc["status"]:
            db.execute(
                "UPDATE experience_documents SET status=?,version=version+1 WHERE uid=? AND id=?",
                (status, uid, doc_id),
            )
            db.execute("UPDATE preferences SET profile_version=profile_version+1 WHERE uid=?", (uid,))
        return get_doc(db, uid, doc_id)


@router.delete("/{doc_id}")
def remove(doc_id: str, version: int, user=Depends(accounts.owner)):
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        if get_doc(db, user["id"], doc_id)["version"] != version:
            raise changed()
        storage.redact(db,user["id"],document=doc_id)
        db.execute(
            "DELETE FROM experience_documents WHERE id=? AND uid=?",
            (doc_id, user["id"]),
        )
    return {"deleted": True}
