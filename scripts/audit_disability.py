"""Read-only audit: how the disability rules treat the real catalog.

Needs the team reader URL (JOB_CATALOG_READ_URL or .private/job-catalog/team-reader.env).
Prints counts and posting titles only; it never writes to the database.

    .venv/bin/python -m scripts.audit_disability [--limit 20000] [--samples 40]
"""

import argparse
from collections import Counter

import psycopg
from psycopg.rows import dict_row

from app import eligibility, job_catalog

from .import_collected_jobs import load_url


def audit(rows, samples=40):
    """Return counts and sample titles for postings the rules treat differently."""
    counts = Counter()
    groups = {"exclusive": [], "strict_only": []}
    for row in rows:
        item = job_catalog.report_item(row)
        role = item["roles"][0]
        counts["total"] += 1
        narrow = eligibility.disability_only(item, role)
        strict = eligibility.mentions_disability(item, role)
        if narrow:
            counts["exclusive"] += 1
            groups["exclusive"].append(item["title"])
        elif strict:
            counts["strict_only"] += 1
            groups["strict_only"].append(item["title"])
    counts["strict_total"] = counts["exclusive"] + counts["strict_only"]
    return counts, {k: v[:samples] for k, v in groups.items()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=20000)
    parser.add_argument("--samples", type=int, default=40)
    args = parser.parse_args()
    url = load_url("JOB_CATALOG_READ_URL", "team-reader.env")
    with psycopg.connect(url, connect_timeout=12, row_factory=dict_row) as db:
        with db.transaction():
            db.execute("SET TRANSACTION READ ONLY")
            rows = db.execute(
                f"SELECT * FROM {job_catalog.VIEW} ORDER BY posting_key LIMIT %s", (args.limit,)
            ).fetchall()
    counts, groups = audit(rows, args.samples)
    print(dict(counts))
    for name, titles in groups.items():
        print(f"\n## {name} (first {len(titles)})")
        for title in titles:
            print("-", title)


if __name__ == "__main__":
    main()
