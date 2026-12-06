"""Log in as the team reader and verify catalog access and permission boundaries."""

from datetime import timedelta, timezone

import psycopg
from psycopg.errors import InsufficientPrivilege

from .import_collected_jobs import load_url
from .setup_job_catalog import READER


def verify_reader(url):
    with psycopg.connect(url, connect_timeout=12) as db:
        with db.transaction():
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            who, as_of, total = db.execute(
                "SELECT current_user,now(),count(*) FROM job_catalog.recommendable_jobs_v1"
            ).fetchone()
            if who != READER:
                raise RuntimeError("Wrong role for reader verification")
            last, seen = "", 0
            while True:
                keys = [
                    r[0]
                    for r in db.execute(
                        """SELECT posting_key FROM job_catalog.recommendable_jobs_v1
                    WHERE posting_key>%s ORDER BY posting_key LIMIT 500""",
                        (last,),
                    )
                ]
                if not keys:
                    break
                if len(set(keys)) != len(keys) or keys[0] <= last:
                    raise RuntimeError("Catalog paging returned repeated keys")
                last, seen = keys[-1], seen + len(keys)
            if seen != total or not seen:
                raise RuntimeError("Catalog does not match paginated reader output")
        denied = []
        for table in (
            "job_catalog.postings",
            "job_catalog.import_runs",
            "service03.users",
            "service03.sessions",
            "service03.experience_documents",
            "service03.written_resumes",
            "service03.saved_reports",
        ):
            try:
                with db.transaction():
                    db.execute("SELECT 1 FROM " + table + " LIMIT 0")
            except InsufficientPrivilege:
                denied.append(table)
            else:
                raise RuntimeError("Unexpected reader access to " + table)
        for table in ("job_catalog.postings", "job_catalog.recommendable_jobs_v1"):
            try:
                with db.transaction():
                    db.execute("SET TRANSACTION READ WRITE")
                    db.execute("UPDATE " + table + " SET title=title WHERE FALSE")
            except InsufficientPrivilege:
                denied.append("write:" + table)
            else:
                raise RuntimeError("Unexpected reader write access")
    return {
        "user": who,
        "as_of_kst": as_of.astimezone(timezone(timedelta(hours=9))).isoformat(
            timespec="seconds"
        ),
        "paged_unique": seen,
        "denied_checks": len(denied),
    }


if __name__ == "__main__":
    print(verify_reader(load_url("JOB_CATALOG_READ_URL", "team-reader.env")))
