"""Migrate service03 application tables, keeping the legacy database recoverable.

Run as python -m scripts.migrate_accounts {schema,freeze,copy,verify,thaw}.
Never print connection strings, row values or database exception details.
"""

import argparse
import base64
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import os
import time

import psycopg
from psycopg import sql

from app.turso import Database

TABLES = (
    "users", "sessions", "oauth", "grants", "google_identities", "google_flows",
    "attempts", "experience_documents", "experience_chunks", "preferences",
    "cycles", "reports", "runs", "commands", "saved_reports",
)
DDL = Path(__file__).resolve().parents[1] / "migrations" / "001_postgres.sql"


def admin_url():
    for name in ("SERVICE03_MIGRATION_URL", "DATABASE_URL_UNPOOLED", "POSTGRES_URL_NON_POOLING"):
        if os.getenv(name):
            return os.environ[name]
    raise RuntimeError("A dedicated direct PostgreSQL migration connection is required.")


def source():
    token = os.getenv("TURSO_AUTH_TOKEN") or os.environ["TURSO_DATABASE_AUTH_TOKEN"]
    return Database(os.environ["TURSO_DATABASE_URL"], token)


def setup(pg):
    pg.execute("SELECT pg_advisory_xact_lock(1207002, 4)")
    if not pg.execute("SELECT to_regclass('service03.schema_versions')").fetchone()[0]:
        pg.execute(DDL.read_text(encoding="utf-8"), prepare=False)
    if pg.execute("SELECT version FROM service03.schema_versions").fetchall() != [(1,)]:
        raise RuntimeError("Unexpected target schema version.")
    ext = pg.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()
    distance = pg.execute(
        "SELECT '[1,2]'::public.vector OPERATOR(public.<->) '[1,2]'::public.vector"
    ).fetchone()[0]
    if not ext or distance != 0:
        raise RuntimeError("pgvector verification failed.")
    print("pgvector", ext[0], "distance check OK", flush=True)


def check_tables(src):
    names = {r[0] for r in src.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    )}
    if names != set(TABLES):
        raise RuntimeError("Unexpected source tables. Review the migration manifest.")


def trigger_names():
    return {f"s03_frozen_{table}_{op}" for table in TABLES for op in ("insert", "update", "delete")}


def freeze(src, enabled):
    src.execute("BEGIN IMMEDIATE")
    check_tables(src)
    if enabled and src.execute(
        "SELECT count(*) FROM runs WHERE state='running' AND until_time>?", (time.time(),)
    ).fetchone()[0]:
        raise RuntimeError("Active recommendation runs. Wait for completion before freezing.")
    for table in TABLES:
        for op in ("insert", "update", "delete"):
            name = f"s03_frozen_{table}_{op}"
            if enabled:
                src.execute(f"""CREATE TRIGGER IF NOT EXISTS {name} BEFORE {op} ON {table}
                             BEGIN SELECT RAISE(ABORT,'service03 migration: legacy store is read only'); END""")
            else:
                src.execute(f"DROP TRIGGER IF EXISTS {name}")


def rows_digest(rows):
    hashes = []
    for row in rows:
        data = [
            {"bytes": base64.b64encode(value).decode("ascii")} if isinstance(value, bytes) else value
            for value in row
        ]
        payload = json.dumps(data, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        hashes.append(sha256(payload.encode("ascii")).digest())
    return len(hashes), sha256(b"".join(sorted(hashes))).digest()


def transfer(src, pg, copying):
    # The write fence also covers old Vercel URLs that still use the legacy code.
    check_tables(src)
    active = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    if not trigger_names().issubset(active):
        raise RuntimeError("Freeze source writes before copying or verifying.")
    pg.execute("SET LOCAL search_path TO service03, pg_catalog")
    pg.execute("SELECT pg_advisory_xact_lock(1207002, 3)")
    for table in TABLES:
        target = sql.Identifier(table)
        # SQLite identifiers are case-insensitive. Hosted libSQL reports e.g. ACTION
        # in uppercase even when the original unquoted DDL used lowercase.
        fields = [r["name"].lower() for r in src.execute(f"PRAGMA table_info({table})")]
        target_fields = [col.name for col in pg.execute(
            sql.SQL("SELECT * FROM {} LIMIT 0").format(target)
        ).description]
        if fields != target_fields:
            raise RuntimeError(f"{table}: column mismatch.")
        if copying:
            if pg.execute(sql.SQL("SELECT EXISTS(SELECT 1 FROM {})").format(target)).fetchone()[0]:
                raise RuntimeError(f"{table}: target contains rows. Use verify on an existing copy.")
            with pg.cursor() as cur, cur.copy(sql.SQL("COPY {} FROM STDIN").format(target)) as copy:
                for row in src.execute(f"SELECT * FROM {table}"):
                    copy.write_row(tuple(row))
        expected = rows_digest(src.execute(f"SELECT * FROM {table}"))
        actual = rows_digest(pg.execute(sql.SQL("SELECT * FROM {}").format(target)))
        if expected != actual:
            raise RuntimeError(f"{table}: row count or content mismatch.")
        print(f"{table}: {actual[0]} rows, verified", flush=True)
    active_after = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
    if not trigger_names().issubset(active_after):
        raise RuntimeError("Source write fence changed during the transfer.")
    if copying:
        pg.execute("""SELECT setval(pg_get_serial_sequence('service03.users','id'),
                      COALESCE(MAX(id),1), MAX(id) IS NOT NULL) FROM users""")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("schema", "freeze", "copy", "verify", "thaw"))
    action = parser.parse_args().action
    if action in ("freeze", "thaw"):
        with closing(source()) as src, src:
            freeze(src, action == "freeze")
        print("Legacy write fence:", "enabled" if action == "freeze" else "disabled")
        return
    with psycopg.connect(admin_url(), connect_timeout=15) as pg:
        setup(pg)
        if action != "schema":
            with closing(source()) as src, src:
                transfer(src, pg, action == "copy")
    print(action, "committed")


if __name__ == "__main__":
    try:
        main()
    except (psycopg.Error, ValueError) as exc:
        # SQL detail may contain a user's email, token, hash or document contents.
        raise SystemExit(f"Database operation failed: {type(exc).__name__} ({getattr(exc, 'sqlstate', '')})") from None
