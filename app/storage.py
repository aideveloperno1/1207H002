import json
from datetime import datetime, timezone
from hashlib import sha256

from .errors import ApiError

SCHEMA = """
CREATE TABLE IF NOT EXISTS preferences (
 uid INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, consent INTEGER NOT NULL DEFAULT 0,
 point TEXT, origin_version INTEGER NOT NULL DEFAULT 0, profile_version INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS cycles (
 uid INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, cycle INTEGER NOT NULL DEFAULT 1,
 version INTEGER NOT NULL DEFAULT 0, current_id TEXT, scan TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS reports (
 id TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 cycle INTEGER NOT NULL, posting TEXT NOT NULL, body TEXT NOT NULL, UNIQUE(uid,cycle,posting)
);
CREATE TABLE IF NOT EXISTS runs (
 id TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 cycle INTEGER NOT NULL, version INTEGER NOT NULL, stamp TEXT NOT NULL, state TEXT NOT NULL,
 until_time REAL NOT NULL, result TEXT NOT NULL DEFAULT '{}'
);
CREATE UNIQUE INDEX IF NOT EXISTS active_run ON runs(uid) WHERE state='running';
CREATE TABLE IF NOT EXISTS commands (
 uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, token TEXT NOT NULL,
 action TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(uid,token)
);
CREATE TABLE IF NOT EXISTS saved_reports (
 id TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 posting TEXT NOT NULL, report_id TEXT NOT NULL, body TEXT NOT NULL, saved_at TEXT NOT NULL, UNIQUE(uid,posting)
);
"""


def now():
    return datetime.now(timezone.utc).isoformat()


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def load(value):
    return json.loads(value)


def ensure(db, uid):
    db.execute("INSERT INTO preferences(uid) VALUES(?) ON CONFLICT(uid) DO NOTHING", (uid,))
    db.execute("INSERT INTO cycles(uid) VALUES(?) ON CONFLICT(uid) DO NOTHING", (uid,))


def stamp(db, uid):
    from .resume_sources import ELIGIBLE
    rows = db.execute(
        f"""SELECT p.profile_version, g.token, d.id, d.version
            FROM preferences p
            LEFT JOIN grants g ON g.uid=p.uid
            LEFT JOIN experience_documents d ON d.uid=p.uid AND {ELIGIBLE}
            WHERE p.uid=? ORDER BY d.id""", (uid,),
    ).fetchall()
    documents = [(row[2], row[3]) for row in rows if row[2] is not None]
    return sha256(repr(("commute-v1", rows[0][0], documents, rows[0][1])).encode()).hexdigest()


def record(db, uid, key, saved=False):
    table = "saved_reports" if saved else "reports"
    row = db.execute(
        f"SELECT * FROM {table} WHERE uid=? AND id=?", (uid, key)
    ).fetchone()
    if not row:
        raise ApiError(404, "NOT_FOUND", "보고서를 찾을 수 없습니다.")
    return row


def redact(db, uid, *, document=None, origin=False):
    db.execute("UPDATE cycles SET scan='{}' WHERE uid=?", (uid,))
    for table in ("reports", "saved_reports"):
        for row in db.execute(
            f"SELECT id,body FROM {table} WHERE uid=?", (uid,)
        ).fetchall():
            body = load(row["body"])
            if document and body.get("documentId") == document:
                body.update(intro="", documentId=None)
            if origin:
                body["sections"]["transit"] = {
                    "status": "needs_input",
                    "message": "출발지를 등록해 주세요.",
                }
                body.pop("originPoint", None)
                body.pop("commuteMatch", None)
                body["routeIndex"] = 0
            db.execute(f"UPDATE {table} SET body=? WHERE id=?", (dump(body), row["id"]))
