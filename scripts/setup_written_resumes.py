"""Install additive written-résumé tables in the service03 PostgreSQL schema."""

from pathlib import Path
import psycopg
from .migrate_accounts import admin_url


def main():
    ddl = Path(__file__).resolve().parents[1] / "migrations" / "003_written_resumes.sql"
    with psycopg.connect(admin_url(), connect_timeout=15) as pg:
        pg.execute("SELECT pg_advisory_xact_lock(1207002,4)")
        pg.execute("SET LOCAL search_path TO service03,pg_catalog")
        pg.execute(ddl.read_text(encoding="utf-8"), prepare=False)
        pg.execute(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON written_resumes,resume_source_preferences TO service03_app"
        )
        for table in ("written_resumes", "resume_source_preferences"):
            assert pg.execute(
                "SELECT has_table_privilege('service03_app',%s,'INSERT')", (table,)
            ).fetchone()[0]
    print("Written resume tables and application permissions ready")


if __name__ == "__main__":
    main()
