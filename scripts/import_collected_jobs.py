"""Snapshot, check, import and independently verify a regional collector batch."""

import argparse
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import psycopg
from dotenv import dotenv_values
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .catalog_records import REGIONS, VERSION, digest, file_hash, read_snapshot

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ROOT / ".private" / "job-catalog"
TABLE = "job_catalog.postings"


def load_url(name, filename):
    value = os.getenv(name) or dotenv_values(SECRETS / filename, interpolate=False).get(
        name
    )
    if not value:
        raise RuntimeError(f"Configure {name}")
    return value


def snapshot(source, batch, expected, region="서울", *, allow_partial=False):
    if not source.is_file():
        raise ValueError("Collector database does not exist")
    batch.mkdir(parents=True, exist_ok=False)
    target = batch / "source.sqlite3"
    with (
        closing(
            sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
        ) as src,
        closing(sqlite3.connect(target)) as dst,
    ):
        src.backup(dst)
    _, issues, counts = read_snapshot(target, expected, region, allow_partial=allow_partial)
    manifest = dict(
        region=region,
        allow_partial=allow_partial,
        format_version=VERSION,
        expected=expected,
        sha256=file_hash(target),
        **counts,
    )
    (batch / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if issues:
        (batch / "issues.json").write_text(json.dumps(issues), encoding="utf-8")
        raise ValueError("Snapshot contains invalid records")
    return manifest


def checked(batch):
    manifest = json.loads((batch / "manifest.json").read_text(encoding="utf-8"))
    src = batch / "source.sqlite3"
    if manifest["format_version"] != VERSION or manifest["sha256"] != file_hash(src):
        raise ValueError("Snapshot or normalization version changed")
    rows, issues, counts = read_snapshot(src, manifest["expected"], manifest["region"],
                                         allow_partial=manifest.get("allow_partial", False))
    if issues or any(manifest[k] != v for k, v in counts.items()):
        raise ValueError("Snapshot counts, normalized rows, or IDs changed")
    return manifest, rows


def apply(db, batch, manifest, rows):
    label = "seoul" if manifest["region"] == "서울" else manifest["region"]
    batch_id = f"{label}-v{VERSION}-{manifest['sha256']}"
    fields = list(rows[0])
    names = ",".join(fields)
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(1207002,5)")
        previous = db.execute(
            "SELECT counts FROM job_catalog.import_runs WHERE batch_id=%s", (batch_id,)
        ).fetchone()
        if previous and previous[0].get("status") == "success":
            return {"batch_id": batch_id, "new": 0, "changed": 0, "replayed": True}
        db.execute(
            f"CREATE TEMP TABLE incoming ON COMMIT DROP AS SELECT {names} FROM {TABLE} WITH NO DATA"
        )
        with db.cursor().copy(f"COPY incoming ({names}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row(tuple(row[k] for k in fields))
        db.execute("CREATE UNIQUE INDEX ON incoming(source,source_job_id)")
        db.execute("""CREATE TEMP TABLE decisions ON COMMIT DROP AS
            SELECT i.source,i.source_job_id,CASE
            WHEN p.source IS NULL THEN 'new'
            WHEN i.last_checked_at < p.last_checked_at THEN 'older'
            WHEN i.last_checked_at=p.last_checked_at AND i.posting_version<>p.posting_version THEN 'conflict'
            WHEN i.posting_version<>p.posting_version THEN 'changed'
            ELSE 'same' END AS action
            FROM incoming i LEFT JOIN job_catalog.postings p USING (source,source_job_id)""")
        counts = dict(
            db.execute(
                "SELECT action,count(*) FROM decisions GROUP BY action"
            ).fetchall()
        )
        if sum(counts.values()) != manifest["expected"]:
            raise ValueError("Staging count mismatch")
        conflicts = counts.get("conflict", 0)
        audit = dict(
            counts,
            status="conflict" if conflicts else "success",
            saved=manifest["saved"],
            ids_sha256=manifest["ids_sha256"],
        )
        db.execute(
            """INSERT INTO job_catalog.import_runs(batch_id,region,snapshot_sha256,format_version,counts)
            VALUES(%s,%s,%s,%s,%s) ON CONFLICT(batch_id) DO UPDATE SET counts=excluded.counts,finished_at=now()""",
            (batch_id, manifest["region"], manifest["sha256"], VERSION, Jsonb(audit)),
        )
        if conflicts:
            db.execute(
                """INSERT INTO job_catalog.import_issues SELECT %s, source_job_id,'conflicting timestamp'
                FROM decisions WHERE action='conflict' ON CONFLICT DO NOTHING""",
                (batch_id,),
            )
        else:
            # Includes previous contents for updated keys and NULL for keys introduced by this batch.
            with (
                batch / (digest(db.info.host or "local")[:12] + "-before.jsonl")
            ).open("w", encoding="utf-8") as out:
                for (
                    pk,
                    old,
                ) in db.execute(f"""SELECT i.source_job_id,to_jsonb(p) FROM incoming i
                        LEFT JOIN {TABLE} p USING(source,source_job_id) ORDER BY i.source_job_id"""):
                    out.write(json.dumps([pk, old], ensure_ascii=False) + "\n")
            assignments = ",".join(
                f"{k}=excluded.{k}"
                for k in fields
                if k not in ("source", "source_job_id")
            )
            db.execute(
                f"""INSERT INTO {TABLE} AS old ({names},first_checked_at,regions,last_batch)
                SELECT {names},last_checked_at,ARRAY[%s]::text[],%s FROM incoming
                ON CONFLICT(source,source_job_id) DO UPDATE SET {assignments},
                first_checked_at=least(old.first_checked_at,excluded.first_checked_at),
                regions=ARRAY(SELECT DISTINCT x FROM unnest(old.regions || excluded.regions) AS x ORDER BY x),
                last_batch=excluded.last_batch
                WHERE excluded.last_checked_at>=old.last_checked_at""",
                (manifest["region"], batch_id),
            )
            # An older observation may add region membership but must never replace newer content.
            db.execute(
                f"""UPDATE {TABLE} p SET regions=array_append(regions,%s),
                 first_checked_at=least(p.first_checked_at,i.last_checked_at),last_batch=%s
                 FROM incoming i WHERE (p.source,p.source_job_id)=(i.source,i.source_job_id)
                 AND i.last_checked_at<p.last_checked_at AND NOT (%s=ANY(p.regions))""",
                (manifest["region"], batch_id, manifest["region"]),
            )
    if conflicts:
        raise ValueError(
            f"Quarantined {conflicts} conflicting records; postings unchanged"
        )
    return dict(batch_id=batch_id, **counts)


def verify(db, manifest, rows):
    fields = list(rows[0])
    # Compare every persisted normalized field and hash against a fresh read of the frozen source.
    expected = {(r["source"], r["source_job_id"]): r for r in rows}
    with db.cursor(row_factory=dict_row) as cur:
        cur.execute(
            f"SELECT {','.join(fields)} FROM {TABLE} WHERE %s=ANY(regions) AND source=%s",
            (manifest["region"], "work24_general"),
        )
        received = [(r["source"], r["source_job_id"], r) for r in cur]
    keys = {(s, k) for s, k, _ in received}
    differences = sum(
        expected[(s, k)] != r for s, k, r in received if (s, k) in expected
    )
    result = {
        "source": len(rows),
        "stored": len(received),
        "missing": len(expected.keys() - keys),
        "extra": len(keys - expected.keys()),
        "duplicates": len(received) - len(keys),
        "field_differences": differences,
    }
    if any(result[k] for k in ("missing", "extra", "duplicates", "field_differences")):
        raise ValueError(f"Regional reconciliation failed: {result}")
    result["eligible_now"] = db.execute(
        "SELECT count(*) FROM job_catalog.recommendable_jobs_v1 WHERE %s=ANY(regions)",
        (manifest["region"],),
    ).fetchone()[0]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["snapshot", "check", "apply", "verify"])
    parser.add_argument("--batch", "--out", type=Path, required=True)
    parser.add_argument("--sqlite", type=Path)
    parser.add_argument("--region", choices=REGIONS, default="서울")
    parser.add_argument("--allow-partial", action="store_true", help="Import saved details from an unfinished scan")
    parser.add_argument("--expected", type=int, default=8448)
    args = parser.parse_args()
    if args.command == "snapshot":
        if not args.sqlite:
            parser.error("--sqlite is required for snapshot")
        result = snapshot(args.sqlite, args.batch, args.expected, args.region, allow_partial=args.allow_partial)
    else:
        manifest, rows = checked(args.batch)
        if args.command == "check":
            result = manifest
        else:
            with psycopg.connect(
                load_url("JOB_CATALOG_IMPORT_URL", "importer.env"),
                autocommit=True,
                connect_timeout=12,
            ) as db:
                result = (
                    apply(db, args.batch, manifest, rows)
                    if args.command == "apply"
                    else verify(db, manifest, rows)
                )
    print(json.dumps(result, ensure_ascii=True, default=str))


if __name__ == "__main__":
    main()
