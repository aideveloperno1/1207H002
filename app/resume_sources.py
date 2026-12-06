"""Choose one résumé alongside the user's optional portfolio."""

import time
from uuid import uuid4
from . import accounts, model_consent, storage
from .errors import ApiError
from .resume_layout import evidence

# Use alias d for experience_documents. Accounts predating source selection use their PDF.
ELIGIBLE = """d.status='active' AND (
    d.kind='portfolio' OR d.kind=COALESCE(
      (SELECT CASE source WHEN 'pdf' THEN 'resume' WHEN 'written' THEN 'written_resume' ELSE 'none' END
       FROM resume_source_preferences WHERE uid=d.uid), 'resume'))"""


def source(db, uid):
    row = db.execute(
        "SELECT source FROM resume_source_preferences WHERE uid=?", (uid,)
    ).fetchone()
    return row[0] if row else "pdf"


def select_source(db, uid, value):
    old = source(db, uid)
    if old == value:
        return
    if old == "written":
        clear(db, uid)
    db.execute(
        """INSERT INTO resume_source_preferences(uid,source) VALUES(?,?)
        ON CONFLICT(uid) DO UPDATE SET source=excluded.source""",
        (uid, value),
    )
    db.execute(
        "UPDATE preferences SET profile_version=profile_version+1 WHERE uid=?", (uid,)
    )


def allow_material(db, uid, kind, consent, provider):
    already_allowed = model_consent.allowed(db, uid)
    if not consent:
        if not already_allowed:
            raise ApiError(422, "CONSENT", "추천에 개인정보를 사용하는 데 동의해 주세요.")
        return
    model_consent.update(db, uid, True, provider)
    if not already_allowed:
        # Permission for this material must not also activate other stored documents.
        if kind == "portfolio":
            select_source(db, uid, "none")
        else:
            db.execute(
                "UPDATE experience_documents SET status='paused',version=version+1 WHERE uid=? AND kind='portfolio' AND status='active'",
                (uid,),
            )


def clear(db, uid):
    old = db.execute(
        "SELECT id FROM experience_documents WHERE uid=? AND kind='written_resume'",
        (uid,),
    ).fetchone()
    if old:
        storage.redact(db, uid, document=old[0])
        db.execute(
            "DELETE FROM experience_documents WHERE id=? AND uid=?", (old[0], uid)
        )


def publish(db, uid, body):
    chunks = evidence(body)
    if not chunks:
        return False
    digest = accounts.digest(storage.dump(chunks))
    old = db.execute(
        "SELECT hash FROM experience_documents WHERE uid=? AND kind='written_resume'",
        (uid,),
    ).fetchone()
    if old and old[0] == digest:
        return True
    clear(db, uid)
    doc_id = uuid4().hex
    db.execute(
        """INSERT INTO experience_documents(id,uid,kind,status,version,hash,created,warnings)
        VALUES(?,?,'written_resume','active',1,?,?,'[]')""",
        (doc_id, uid, digest, int(time.time())),
    )
    db.executemany(
        """INSERT INTO experience_chunks(id,document,seq,page,text,kind,enabled)
        VALUES(?,?,?,1,?,?,1)""",
        [(uuid4().hex, doc_id, i, text, kind) for i, (kind, text) in enumerate(chunks)],
    )
    return True


def check_before_model(uid, docs):
    with accounts.database() as db:
        consent = model_consent.allowed(db, uid)
        permitted = {
            tuple(r)
            for r in db.execute(
                f"""SELECT d.id,c.id,c.text FROM experience_documents d
            JOIN experience_chunks c ON c.document=d.id WHERE d.uid=? AND {ELIGIBLE} AND c.enabled=1 AND c.kind!='team'""",
                (uid,),
            )
        }
    if (
        not consent
        or any((d["document"], d["id"], d["text"]) not in permitted for d in docs)
    ):
        raise ApiError(
            409, "STALE", "추천에 사용할 정보가 변경되었습니다. 다시 조회해 주세요."
        )
