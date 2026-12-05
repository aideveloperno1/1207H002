"""Google Calendar consent and primary-calendar free/busy import."""
import base64
import hashlib
import html
import os
import secrets
import time
from datetime import date, datetime, time as wall_time, timedelta, timezone
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from .accounts import current, database, digest, owner, session_id
from .errors import ApiError

router = APIRouter(prefix="/api/calendar")
SCOPE = "https://www.googleapis.com/auth/calendar.freebusy"
TOKEN_URL = "https://oauth2.googleapis.com/token"
KST = timezone(timedelta(hours=9))


def config():
    cid = os.getenv("GOOGLE_CALENDAR_CLIENT_ID")
    secret = os.getenv("GOOGLE_CALENDAR_CLIENT_SECRET")
    if not cid or not secret:
        raise ApiError(503, "CALENDAR_SETUP", "Google Calendar 연결 설정이 필요합니다. 일정 비교는 연결 후 사용할 수 있습니다.")
    return {"client_id": cid, "client_secret": secret,
            "redirect_uri": os.getenv("GOOGLE_CALENDAR_REDIRECT_URI") or
            "http://127.0.0.1:8003/api/calendar/callback"}


def vault():
    key = hashlib.sha256(("service03/calendar/v1:" + config()["client_secret"]).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


@router.post("/connect")
def connect(request: Request, user=Depends(owner)):
    cfg = config()
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    with database() as db:
        db.execute("DELETE FROM oauth WHERE expires<=? OR sid=?", (time.time(), session_id(request)))
        db.execute("INSERT INTO oauth VALUES(?,?,?,?)",
                   (digest(state), session_id(request), verifier, int(time.time())+600))
    params = {"client_id": cfg["client_id"], "redirect_uri": cfg["redirect_uri"], "scope": SCOPE,
              "response_type": "code", "state": state, "code_challenge_method": "S256",
              "code_challenge": challenge, "prompt": "consent select_account", "access_type": "offline"}
    return {"url": "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)}


async def google_post(url, **kwargs):
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.post(url, **kwargs)
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError()
        return response.status_code, data
    except (httpx.HTTPError, ValueError):
        raise ApiError(502, "CALENDAR_PROVIDER", "Google 응답을 확인할 수 없습니다. 다시 시도하세요.") from None


def finish(message, status=200):
    return HTMLResponse("<!doctype html><html lang='ko'><meta charset='utf-8'><title>Google 캘린더 연결</title>"
                        "<p>" + html.escape(message) + "</p><p>창을 닫고 공고 화면으로 돌아가세요.</p>"
                        "<button onclick='window.close()'>닫기</button></html>", status_code=status,
                        headers={"Referrer-Policy": "no-referrer"})


@router.get("/callback")
async def callback(request: Request, state: str = "", code: str = "", error: str = ""):
    sid, hashed = session_id(request), digest(state)
    with database() as db:
        user = current(request, db)
        flow = db.execute("""SELECT verifier FROM oauth WHERE state=? AND sid=? AND expires>?""",
                          (hashed, sid, time.time())).fetchone()
        if not user or not flow or not flow["verifier"]:
            return finish("연결 요청이 만료되었습니다. 다시 연결하세요.", 400)
        claimed = db.execute("UPDATE oauth SET verifier='' WHERE state=? AND verifier=?",
                             (hashed, flow["verifier"])).rowcount
        if not claimed:
            return finish("이미 처리된 연결 요청입니다.", 400)
    if error or not code:
        return finish("캘린더 접근이 승인되지 않았습니다.")
    try:
        status, token = await google_post(TOKEN_URL, data={**config(), "code": code,
            "code_verifier": flow["verifier"], "grant_type": "authorization_code"})
        if status != 200 or SCOPE not in token.get("scope", "").split() or not token.get("refresh_token"):
            return finish("캘린더 권한을 확인하지 못했습니다. 다시 연결하세요.", 400)
        encrypted = vault().encrypt(token["refresh_token"].encode())
    except ApiError as exc:
        return finish(exc.message, exc.status)
    with database() as db:
        claimed = db.execute("DELETE FROM oauth WHERE state=? AND sid=? AND expires>?",
                             (hashed, sid, time.time())).rowcount
        if not claimed or not current(request, db):
            return finish("연결 요청이 종료되었습니다.", 400)
        db.execute("INSERT INTO grants VALUES(?,?) ON CONFLICT(uid) DO UPDATE SET token=excluded.token",
                   (user["id"], encrypted))
    return finish("Google 캘린더가 연결되었습니다.")


@router.delete("/connection")
def disconnect(user=Depends(owner)):
    with database() as db:
        db.execute("DELETE FROM grants WHERE uid=?", (user["id"],))
        db.execute("DELETE FROM oauth WHERE sid IN (SELECT sid FROM sessions WHERE uid=?)", (user["id"],))
    return {"calendarConnected": False}


class Period(BaseModel):
    start: date
    end: date


def local_iso(value):
    return value.astimezone(KST).replace(tzinfo=None).isoformat(timespec="milliseconds")


@router.post("/busy")
async def busy(period: Period, request: Request, user=Depends(owner)):
    return await freebusy(period, user["id"], request)


async def freebusy(period, uid, request=None):
    if period.end < period.start or (period.end-period.start).days >= 366 or period.end == date.max:
        raise ApiError(400, "BAD_RANGE", "조회 기간은 시작일부터 최대 366일까지 선택하세요.")
    start = datetime.combine(period.start, wall_time.min, KST)
    end = datetime.combine(period.end + timedelta(days=1), wall_time.min, KST)
    cfg = config()
    with database() as db:
        grant = db.execute("SELECT token FROM grants WHERE uid=?", (uid,)).fetchone()
    if not grant:
        raise ApiError(409, "RECONNECT", "먼저 Google 캘린더를 연결하세요.")
    try:
        refresh = vault().decrypt(grant["token"]).decode()
    except InvalidToken:
        with database() as db:
            db.execute("DELETE FROM grants WHERE uid=? AND token=?", (uid, grant["token"]))
        raise ApiError(409, "RECONNECT", "Google 캘린더를 다시 연결하세요.") from None
    status, data = await google_post(TOKEN_URL, data={"client_id": cfg["client_id"],
        "client_secret": cfg["client_secret"], "refresh_token": refresh, "grant_type": "refresh_token"})
    if data.get("error") == "invalid_grant":
        with database() as db:
            db.execute("DELETE FROM grants WHERE uid=? AND token=?", (uid, grant["token"]))
        raise ApiError(409, "RECONNECT", "캘린더 권한이 만료되었습니다. 다시 연결하세요.")
    if status != 200 or not data.get("access_token"):
        raise ApiError(502, "CALENDAR_PROVIDER", "캘린더에 접근할 수 없습니다. 다시 시도하세요.")
    status, data = await google_post("https://www.googleapis.com/calendar/v3/freeBusy",
        headers={"Authorization": "Bearer "+data["access_token"]},
        json={"timeMin":start.isoformat(), "timeMax":end.isoformat(), "timeZone":"Asia/Seoul",
              "items":[{"id":"primary"}]})
    try:
        calendar = data["calendars"]["primary"]
        if status != 200 or calendar.get("errors") or not isinstance(calendar["busy"], list):
            raise ValueError()
        spans = []
        for entry in calendar["busy"]:
            left, right = (datetime.fromisoformat(entry[key]) for key in ("start", "end"))
            if left.tzinfo is None or right.tzinfo is None or left >= right:
                raise ValueError()
            left, right = max(start,left), min(end,right)
            if left < right:
                spans.append({"start":local_iso(left), "end":local_iso(right)})
    except (KeyError, TypeError, ValueError, OverflowError):
        raise ApiError(502, "CALENDAR_PROVIDER", "캘린더를 비교할 수 없습니다. 연결 상태를 확인하고 다시 조회해 주세요.") from None
    with database() as db:
        if (request is not None and not current(request, db)) or not db.execute("SELECT 1 FROM grants WHERE uid=? AND token=?",
                                                      (uid,grant["token"])).fetchone():
            raise ApiError(409, "RECONNECT", "캘린더 연결이 변경되었습니다. 다시 확인하세요.")
    return {"range":{"start":local_iso(start),"end":local_iso(end)}, "busy":spans}
