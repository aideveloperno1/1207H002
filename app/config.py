"""Local provider configuration. Keep secrets out of the client and project history."""

import os
from pathlib import Path
from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parents[1]
PROVIDER_KEYS = (
    "LLM_PROVIDER",
    "OPENAI_API_KEY",
    "OPENAI_MODEL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_MODEL",
    "TMAP_APP_KEY",
    "MOLIT_API_KEY",
    "KAKAO_REST_KEY",
    "KAKAO_JAVASCRIPT_KEY",
    "GOOGLE_LOGIN_CLIENT_ID",
    "GOOGLE_LOGIN_CLIENT_SECRET",
    "GOOGLE_CALENDAR_CLIENT_ID",
    "GOOGLE_CALENDAR_CLIENT_SECRET",
)


def configure():
    load_dotenv(ROOT / ".env.local")
    if not os.getenv("VERCEL") and not os.getenv("SERVICE03_POSTGRES_URL"):
        load_dotenv(ROOT / ".private" / "job-catalog" / "team-reader.env", override=False)
    shared = os.getenv("SERVICE03_PROVIDER_ENV")
    if shared:
        values = dotenv_values(ROOT / shared, interpolate=False)
        for name in PROVIDER_KEYS:
            if values.get(name) and not os.getenv(name):
                os.environ[name] = values[name]
