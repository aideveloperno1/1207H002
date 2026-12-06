"""Google OpenID Connect sign-in and explicit linking to an existing account."""
import base64
import hashlib
import html
import os
import secrets
import time
from functools import partial
from typing import Literal
from urllib.parse import quote, urlencode

import httpx
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from google.auth import exceptions
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2 import id_token
from pydantic import BaseModel, Field

from .accounts import current, database, digest, issue_session, local_action, session_id
from .errors import ApiError

router = APIRouter(prefix="/api/account/google")
FLOW_COOKIE = "service03_google_flow"
CALLBACK_PATH = "/api/account/google/callback"
TTL = 600


def config():
    cid = os.getenv("GOOGLE_LOGIN_CLIENT_ID")
    secret = os.getenv("GOOGLE_LOGIN_CLIENT_SECRET")
    if not cid and not secret:
        cid = os.getenv("GOOGLE_CALENDAR_CLIENT_ID")
        secret = os.getenv("GOOGLE_CALENDAR_CLIENT_SECRET")
    if not cid or not secret:
        raise ApiError(503, "GOOGLE_LOGIN_SETUP", "Google 로그인 설정이 필요합니다. 아이디 로그인을 이용할 수 있습니다.")
    return {"client_id": cid, "client_secret": secret,
            "redirect_uri": os.getenv("GOOGLE_LOGIN_REDIRECT_URI") or
                            "http://127.0.0.1:8003" + CALLBACK_PATH}


class Start(BaseModel):
    intent: Literal["login", "link"]
    return_hash: str = Field(default="#home", max_length=2000)


@router.post("/start", dependencies=[Depends(local_action)])
def start(data: Start, request: Request, response: Response):
    cfg = config()
    browser, state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(4))
    back = data.return_hash if data.return_hash.startswith("#") else "#home"
    with database() as db:
        user = current(request, db)
        if data.intent == "link":
            if not user or request.headers.get("X-Account") != quote(user["name"], safe=""):
                raise ApiError(409, "ACCOUNT_CHANGED", "연결할 기존 계정으로 먼저 로그인하세요.")
        elif user:
            raise ApiError(409, "ACCOUNT_CHANGED", "로그인 상태입니다. 내 계정에서 Google 계정을 연결하세요.")
        db.execute("DELETE FROM google_flows WHERE expires<=? OR browser=?",
                   (time.time(), digest(request.cookies.get(FLOW_COOKIE, ""))))
        db.execute("INSERT INTO google_flows VALUES(?,?,?,?,?,?,?,?)",
                   (digest(state), digest(browser), session_id(request), user["id"] if user else None,
                    nonce, verifier, back, int(time.time()) + TTL))
    response.set_cookie(FLOW_COOKIE, browser, max_age=TTL, httponly=True, samesite="lax", path=CALLBACK_PATH,
                        secure=request.url.scheme=="https" or os.getenv("SERVICE03_SECURE_COOKIE")=="1")
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    params = {"client_id": cfg["client_id"], "redirect_uri": cfg["redirect_uri"], "response_type":"code",
              "scope":"openid", "nonce":nonce, "state":state, "code_challenge":challenge,
              "code_challenge_method":"S256", "prompt":"select_account"}
    return {"url":"https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params)}


def verified_subject(code, flow, cfg):
    try:
        token = httpx.post("https://oauth2.googleapis.com/token", timeout=10,
                           data={**cfg, "code":code, "grant_type":"authorization_code",
                                 "code_verifier":flow["verifier"]})
        token.raise_for_status()
        claims = id_token.verify_oauth2_token(token.json()["id_token"],
                                              partial(GoogleRequest(), timeout=10), cfg["client_id"])
        sub = claims["sub"]
        if (not isinstance(sub, str) or not 0 < len(sub) <= 255 or claims.get("nonce") != flow["nonce"]
                or claims.get("azp", cfg["client_id"]) != cfg["client_id"]):
            raise ValueError()
        return sub
    except (exceptions.GoogleAuthError, httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        raise ApiError(400, "GOOGLE_IDENTITY", "Google 본인 확인을 완료하지 못했습니다. 다시 시도하세요.") from exc


def failure(message, back="#home", status=400):
    return HTMLResponse("<!doctype html><html lang='ko'><meta charset='utf-8'>"
                        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                        "<title>Google 로그인</title><main><h1>Google 로그인</h1><p>"
                        + html.escape(message) + "</p><a href='/" + html.escape(back, quote=True)
                        + "'>서비스로 돌아가기</a></main></html>", status_code=status,
                        headers={"Referrer-Policy":"no-referrer"})


@router.get("/callback")
def callback(request: Request, state: str="", code: str="", error: str=""):
    sid = session_id(request)
    with database() as db:
        flow = db.execute("""DELETE FROM google_flows WHERE state=? AND browser=? AND sid=? AND expires>?
                             RETURNING *""", (digest(state), digest(request.cookies.get(FLOW_COOKIE,"")),
                                              sid, time.time())).fetchone()
    if not flow:
        return failure("로그인 요청이 만료되었거나 계정이 변경되었습니다. 다시 시작하세요.")
    back = flow["return_hash"]
    if error or not code:
        return failure("Google 로그인이 완료되지 않았습니다.", back)
    try:
        sub = verified_subject(code, flow, config())
    except ApiError as exc:
        return failure(exc.message, back, exc.status)
    target = "/?google=linked" if flow["uid"] is not None else "/"
    response = RedirectResponse(target+back, status_code=303, headers={"Referrer-Policy":"no-referrer"})
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        user = current(request, db)
        uid = flow["uid"]
        if (user["id"] if user else None) != uid:
            return failure("로그인 상태가 변경되었습니다. 다시 시작하세요.", back, 409)
        identity = db.execute("SELECT uid FROM google_identities WHERE subject=?", (sub,)).fetchone()
        if uid is not None:
            existing = db.execute("SELECT subject FROM google_identities WHERE uid=?", (uid,)).fetchone()
            if (identity and identity["uid"] != uid) or (existing and existing["subject"] != sub):
                return failure("이미 다른 계정에 연결되어 있습니다. 연결하려던 Google 계정을 확인하세요.", back, 409)
        elif identity:
            uid = identity["uid"]
        else:
            # Reserved name is outside the password-login username alphabet.
            uid = db.execute("INSERT INTO users(name,salt,password_hash) VALUES(?,?,?) RETURNING id",
                             ("google:"+secrets.token_hex(12), b"", b"")).fetchone()[0]
        if not identity:
            db.execute("INSERT INTO google_identities(subject,uid) VALUES(?,?)", (sub,uid))
        issue_session(db, request, response, uid)
    response.delete_cookie(FLOW_COOKIE, path=CALLBACK_PATH)
    return response
