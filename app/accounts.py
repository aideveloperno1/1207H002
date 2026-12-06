"""Local accounts and server-side sessions for the applicant tools."""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .errors import ApiError
from . import storage

router = APIRouter(prefix="/api/account")
COOKIE = "service03_session"
LIFETIME = 14 * 86400
ROOT = Path(__file__).resolve().parents[1]
SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, salt BLOB NOT NULL,
    password_hash BLOB NOT NULL, origin TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS sessions (
    sid TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users(id), expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth (
    state TEXT PRIMARY KEY, sid TEXT UNIQUE NOT NULL REFERENCES sessions(sid) ON DELETE CASCADE,
    verifier TEXT NOT NULL, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS grants (
    uid INTEGER PRIMARY KEY REFERENCES users(id), token BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS google_identities (
    subject TEXT PRIMARY KEY, uid INTEGER UNIQUE NOT NULL REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS google_flows (
    state TEXT PRIMARY KEY, browser TEXT NOT NULL, sid TEXT NOT NULL, uid INTEGER REFERENCES users(id),
    nonce TEXT NOT NULL, verifier TEXT NOT NULL, return_hash TEXT NOT NULL, expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (bucket TEXT PRIMARY KEY, hits INTEGER NOT NULL, until INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS experience_documents (
    id TEXT PRIMARY KEY, uid INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, status TEXT NOT NULL, version INTEGER NOT NULL,
    hash TEXT NOT NULL, created INTEGER NOT NULL, warnings TEXT NOT NULL,
    UNIQUE(uid,kind,status)
);
CREATE TABLE IF NOT EXISTS experience_chunks (
    id TEXT PRIMARY KEY, document TEXT NOT NULL REFERENCES experience_documents(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL, page INTEGER NOT NULL, text TEXT NOT NULL, kind TEXT NOT NULL,
    enabled INTEGER NOT NULL, edited INTEGER NOT NULL DEFAULT 0, vector BLOB, model TEXT
);
CREATE INDEX IF NOT EXISTS chunks_document ON experience_chunks(document,seq);
"""


_schema_lock = threading.Lock()
_initialized_urls = set()


@contextmanager
def database():
    url = os.getenv("TURSO_DATABASE_URL")
    if url:
        from .turso import Database

        token = os.getenv("TURSO_AUTH_TOKEN") or os.getenv("TURSO_DATABASE_AUTH_TOKEN")
        if not token:
            raise ApiError(503, "DB_SETUP", "운영 저장소 연결을 준비하고 있습니다.")
        conn = Database(url, token)
    else:
        if os.getenv("VERCEL") == "1":
            raise ApiError(503, "DB_SETUP", "운영 저장소 연결을 준비하고 있습니다.")
        path = Path(os.getenv("SERVICE03_DB") or ROOT / ".private" / "accounts.sqlite3")
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
        conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        if url:
            with _schema_lock:
                if url not in _initialized_urls:
                    conn.executescript(SCHEMA + storage.SCHEMA)
                    _initialized_urls.add(url)
        else:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA + storage.SCHEMA)
        with conn:
            yield conn
    finally:
        conn.close()


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def session_id(request):
    return digest(request.cookies.get(COOKIE, ""))


def current(request, db):
    return db.execute("""SELECT u.id,u.name,u.origin,
        EXISTS(SELECT 1 FROM google_identities WHERE uid=u.id) AS google_linked,
        EXISTS(SELECT 1 FROM grants WHERE uid=u.id) AS connected
        FROM sessions s JOIN users u ON u.id=s.uid WHERE s.sid=? AND s.expires>?""",
        (session_id(request), time.time())).fetchone()


def signed_in(request: Request):
    with database() as db:
        user = current(request, db)
    if not user:
        raise ApiError(401, "LOGIN_REQUIRED", "로그인이 필요합니다.")
    return user


def local_action(request: Request):
    # Cross-origin HTML forms cannot supply this header. No cross-origin CORS is enabled.
    if request.headers.get("X-Service03") != "1" or request.headers.get("Sec-Fetch-Site") == "cross-site":
        raise ApiError(403, "INVALID_REQUEST", "서비스 화면에서 다시 시도하세요.")


def owner(request: Request, user=Depends(signed_in), _=Depends(local_action)):
    if request.headers.get("X-Account") != quote(user["name"], safe=""):
        raise ApiError(409, "ACCOUNT_CHANGED", "로그인 계정이 바뀌었습니다. 화면을 새로고침하세요.")
    return user


def profile(user):
    return {"user": user["name"] if user else None, "origin": user["origin"] if user else "",
            "googleLinked": bool(user and user["google_linked"]),
            "calendarConnected": bool(user and user["connected"]),
            "calendarConfigured": bool(os.getenv("GOOGLE_CALENDAR_CLIENT_ID") and
                                       os.getenv("GOOGLE_CALENDAR_CLIENT_SECRET"))}


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=40,
                                          pattern=r"^[a-zA-Z0-9가-힣_-]+$")]
    password: Annotated[str, StringConstraints(min_length=8, max_length=128)]


class Origin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origin: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
    lat: float = Field(ge=-90,le=90)
    lng: float = Field(ge=-180,le=180)


@router.get("")
def get_profile(request: Request):
    if COOKIE not in request.cookies:
        return profile(None)
    with database() as db:
        return profile(current(request, db))


def issue_session(db, request, response, uid):
    now = int(time.time())
    db.execute("DELETE FROM sessions WHERE expires<=? OR sid=?", (now, session_id(request)))
    raw = secrets.token_urlsafe(32)
    db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(raw), uid, now+LIFETIME))
    secure = request.url.scheme == "https" or os.getenv("SERVICE03_SECURE_COOKIE") == "1"
    response.set_cookie(COOKIE, raw, httponly=True, secure=secure, samesite="lax", max_age=LIFETIME)


def authenticate(request, response, credentials, register):
    name = credentials.name.lower()
    now = int(time.time())
    bucket = digest((request.client.host if request.client else "local") + ("-new" if register else "-login"))
    with database() as db:
        db.execute("DELETE FROM attempts WHERE until<=?", (now,))
        db.execute("""INSERT INTO attempts VALUES (?,1,?) ON CONFLICT(bucket)
                      DO UPDATE SET hits=hits+1""", (bucket, now+300))
        hits = db.execute("SELECT hits FROM attempts WHERE bucket=?", (bucket,)).fetchone()[0]
    if hits > 25:
        raise ApiError(429, "TRY_LATER", "잠시 뒤 다시 시도하세요.")
    with database() as db:
        user = db.execute("SELECT * FROM users WHERE name=?", (name,)).fetchone()
        salt = secrets.token_bytes(16) if register or not user else user["salt"]
        calculated = hashlib.scrypt(credentials.password.encode(), salt=salt, n=2**15, r=8, p=1,
                                    maxmem=64*1024*1024, dklen=32)
        if register:
            created = db.execute(
                "INSERT INTO users(name,salt,password_hash) VALUES(?,?,?) "
                "ON CONFLICT(name) DO NOTHING RETURNING id", (name, salt, calculated)
            ).fetchone()
            if created is None:
                raise ApiError(409, "NAME_TAKEN", "이미 사용 중인 아이디입니다.")
            uid = created[0]
        else:
            if not user or not hmac.compare_digest(calculated, user["password_hash"]):
                raise ApiError(401, "INVALID_LOGIN", "아이디 또는 비밀번호를 확인하세요.")
            uid = user["id"]
            db.execute("UPDATE attempts SET hits=max(0,hits-1) WHERE bucket=?", (bucket,))
        issue_session(db, request, response, uid)
        row = db.execute("""SELECT name,origin,EXISTS(SELECT 1 FROM grants WHERE uid=u.id) AS connected,
                            EXISTS(SELECT 1 FROM google_identities WHERE uid=u.id) AS google_linked
                            FROM users u WHERE id=?""", (uid,)).fetchone()
    return profile(row)


@router.post("/register", dependencies=[Depends(local_action)])
def register(data: Credentials, request: Request, response: Response):
    return authenticate(request, response, data, True)


@router.post("/login", dependencies=[Depends(local_action)])
def login(data: Credentials, request: Request, response: Response):
    return authenticate(request, response, data, False)


@router.post("/logout")
def logout(request: Request, response: Response, user=Depends(owner)):
    with database() as db:
        db.execute("DELETE FROM sessions WHERE sid=?", (session_id(request),))
    response.delete_cookie(COOKIE)
    return profile(None)


@router.put("/origin")
def save_origin(data: Origin, user=Depends(owner)):
    with database() as db:
        storage.ensure(db,user["id"])
        db.execute("UPDATE preferences SET point=?,origin_version=origin_version+1,profile_version=profile_version+1 WHERE uid=?",(storage.dump({"address":data.origin,"lat":data.lat,"lng":data.lng}),user["id"]))
        db.execute("UPDATE users SET origin=? WHERE id=?", (data.origin, user["id"]))
    return {"origin": data.origin}


@router.delete("/origin")
def delete_origin(user=Depends(owner)):
    with database() as db:
        storage.ensure(db,user["id"])
        db.execute("UPDATE preferences SET point=NULL,origin_version=origin_version+1,profile_version=profile_version+1 WHERE uid=?",(user["id"],))
        storage.redact(db,user["id"],origin=True)
        db.execute("UPDATE users SET origin='' WHERE id=?", (user["id"],))
    return {"origin": ""}
