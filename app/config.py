"""Local provider configuration. Keep secrets out of the client and project history."""

import os
from pathlib import Path
from dotenv import dotenv_values, load_dotenv

ROOT = Path(__file__).resolve().parents[1]
PROVIDER_KEYS = (
    "WORK24_AUTH_KEY",
    "GEMINI_API_KEY",
    "GEMINI_MODEL",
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
    shared = os.getenv("SERVICE03_PROVIDER_ENV")
    if shared:
        values = dotenv_values(shared, interpolate=False)
        for name in PROVIDER_KEYS:
            if values.get(name):
                os.environ.setdefault(name, values[name])
