from pathlib import Path
from contextlib import asynccontextmanager
import os
from .config import configure
from fastapi import FastAPI, Depends
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import (
    accounts,
    calendar_api,
    experience_documents,
    written_resumes,
    google_login,
    kakao_map,
    nearby_care,
    recommendations,
    reports,
    saved_reports,
)
from .errors import ApiError

ROOT = Path(__file__).resolve().parents[1]
configure()


@asynccontextmanager
async def lifespan(app):
    # Other serverless instances may still be processing these users' runs.
    if os.getenv("VERCEL") == "1" or os.getenv("SERVICE03_POSTGRES_URL"):
        yield
        return
    with accounts.database() as db:
        db.execute("""UPDATE runs SET state='failed', result='{"message":"서버가 재시작되었습니다. 다시 추천받아 주세요."}'
                      WHERE state='running'""")
    yield


app = FastAPI(title="일자리 리포트", lifespan=lifespan)
for module in (
    accounts,
    google_login,
    calendar_api,
    experience_documents,
    written_resumes,
    kakao_map,
    nearby_care,
    recommendations,
    saved_reports,
    reports,
):
    app.include_router(module.router)


@app.exception_handler(ApiError)
async def api_error(request, exc):
    return JSONResponse(
        {"error": exc.code, "message": exc.message}, status_code=exc.status
    )


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse(
        {
            "error": "INVALID_INPUT",
            "message": "입력한 값과 선택한 항목을 확인해 주세요.",
        },
        status_code=422,
    )


@app.middleware("http")
async def cache_policy(request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health():
    if os.getenv("SERVICE03_POSTGRES_URL") or os.getenv("VERCEL") == "1":
        import psycopg

        try:
            with accounts.database() as db:
                ready = db.execute("""SELECT EXISTS(SELECT 1 FROM schema_versions WHERE version=1)
                                     AND EXISTS(SELECT 1 FROM pg_extension WHERE extname='vector')""").fetchone()[0]
        except psycopg.Error:
            ready = False
        if not ready:
            raise ApiError(503, "DB_SETUP", "운영 데이터베이스 연결을 확인하고 있습니다.")
        return {"service": "service03", "status": "ok", "database": "postgresql", "pgvector": True}
    return {"service": "service03", "status": "ok"}


@app.delete("/api/account")
def delete_account(user=Depends(accounts.owner)):
    uid = user["id"]
    with accounts.database() as db:
        db.execute("BEGIN IMMEDIATE")
        for table in ("google_flows", "google_identities", "grants", "sessions"):
            db.execute(f"DELETE FROM {table} WHERE uid=?", (uid,))
        db.execute("DELETE FROM users WHERE id=?", (uid,))
    response = JSONResponse({"deleted": True})
    response.delete_cookie(accounts.COOKIE)
    return response


if (ROOT / "dist").is_dir():
    app.mount("/", StaticFiles(directory=ROOT / "dist", html=True), name="web")
