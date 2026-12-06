"""Install provider-specific consent storage before deploying the service."""
from pathlib import Path

import psycopg
from .migrate_accounts import admin_url


def main():
    ddl = Path(__file__).resolve().parents[1] / "migrations" / "004_model_consent.sql"
    with psycopg.connect(admin_url(), connect_timeout=15) as db:
        db.execute("SET LOCAL search_path TO service03,pg_catalog")
        db.execute(ddl.read_text(encoding="utf-8"))
        db.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON model_consents TO service03_app")
    print("Model consent table ready")


if __name__ == "__main__":
    main()
