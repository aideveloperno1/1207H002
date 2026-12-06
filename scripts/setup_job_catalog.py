"""Provision scoped logins and the public catalog using the Neon migration connection."""

import os
import secrets
from urllib.parse import quote, urlsplit, urlunsplit

import psycopg
from dotenv import dotenv_values
from psycopg import sql

from .import_collected_jobs import ROOT, SECRETS
from .migrate_accounts import admin_url

DDL = ROOT / "migrations" / "005_job_catalog.sql"
READER = "service03_catalog_reader"
IMPORTER = "service03_catalog_importer"


def role_url(base, role, password):
    u = urlsplit(base)
    if u.scheme not in {"postgres", "postgresql"} or not u.hostname:
        raise ValueError("Expected PostgreSQL connection URI")
    host = u.netloc.rsplit("@", 1)[-1]
    return urlunsplit(
        (
            u.scheme,
            role + ":" + quote(password, safe="") + "@" + host,
            u.path,
            u.query,
            "",
        )
    )


def main():
    direct = admin_url()
    pooled = os.getenv("DATABASE_URL") or direct
    SECRETS.mkdir(parents=True, exist_ok=True)
    with psycopg.connect(direct, connect_timeout=12) as db:
        db.execute("SELECT pg_advisory_xact_lock(1207002,5)")
        for role, filename, key, base in [
            (READER, "team-reader.env", "JOB_CATALOG_READ_URL", pooled),
            (IMPORTER, "importer.env", "JOB_CATALOG_IMPORT_URL", direct),
        ]:
            path = SECRETS / filename
            exists = db.execute(
                "SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)
            ).fetchone()
            if path.exists():
                url = dotenv_values(path, interpolate=False)[key]
                password = urlsplit(url).password
                if not password or url != role_url(base, role, password):
                    raise RuntimeError(
                        "Credential file belongs to a different database or role"
                    )
            else:
                if exists:
                    raise RuntimeError(
                        f"Existing role {role}: restore the credential file before setup"
                    )
                password = secrets.token_urlsafe(36)
                with path.open("x", encoding="utf-8") as f:
                    f.write(key + "=" + role_url(base, role, password) + "\n")
            if not exists:
                db.execute(
                    sql.SQL("CREATE ROLE {} LOGIN NOINHERIT PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(password)
                    )
                )
        db.execute(
            sql.SQL("ALTER ROLE {} SET default_transaction_read_only=on").format(
                sql.Identifier(READER)
            )
        )
        db.execute(
            sql.SQL("GRANT TEMPORARY ON DATABASE {} TO {}").format(
                sql.Identifier(db.info.dbname), sql.Identifier(IMPORTER)
            )
        )
        db.execute(DDL.read_text(encoding="utf-8"), prepare=False)
    print("Catalog schema and scoped login roles ready")


if __name__ == "__main__":
    main()
