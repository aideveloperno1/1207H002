"""Validate a Seoul collector snapshot and project it into the public catalog."""

import json
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta, timezone
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

VERSION = 1
KST = timezone(timedelta(hours=9))
FIELDS = (
    "company",
    "title",
    "occupation",
    "duties",
    "experience",
    "education",
    "employment_type",
    "salary",
    "hours",
    "work_pattern",
    "workplace",
    "documents",
)
REDACT = re.compile(
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|(?<!\d)(?:\+82[-. ]?\(?0?\)?|0)(?:2|[1-9]\d)[-. )]?\d{3,4}[-. ]?\d{4}(?!\d)|(?<!\d)\d{6}[- ]?[1-8]\d{6}(?!\d)"
)
FIXED = re.compile(
    r"(\d{4}\.\d{2}\.\d{2})(?:\s*\([월화수목금토일]\))?(?:\s+(\d{1,2}):(\d{2}))?"
)
SEARCH = ("occupation", "title", "duties", "experience", "education", "employment_type")


def digest(value):
    return sha256(
        json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode()
    ).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        from hashlib import file_digest

        return file_digest(stream, "sha256").hexdigest()


def deadline(value):
    if value.startswith(("채용시까지", "채용 시까지", "상시")):
        return "until_filled", None
    match = FIXED.fullmatch(value)
    if not match:
        return "unknown", None
    day, hour, minute = match.groups()
    hour, minute = (24, 0) if hour is None else (int(hour), int(minute))
    if hour > 24 or minute > 59 or (hour == 24 and minute):
        raise ValueError("invalid_deadline")
    dt = datetime.strptime(day, "%Y.%m.%d").replace(tzinfo=KST)
    return "fixed", (dt + timedelta(hours=hour, minutes=minute)).astimezone(UTC)


def normalize(pk, raw):
    r = json.loads(raw)
    if (
        r["id"] != pk
        or not pk
        or r["source"] != "work24_general"
        or r["search_region"] != "서울"
    ):
        raise ValueError("record_identity")
    url = urlsplit(r["url"])
    query = parse_qs(url.query)
    if (
        url.scheme != "https"
        or url.netloc != "www.work24.go.kr"
        or url.path != "/wk/a/b/1500/empDetailAuthView.do"
        or query.get("wantedAuthNo") != [pk]
        or query.get("infoTypeCd") != ["VALIDATION"]
        or query.get("infoTypeGroup") != ["tb_workinfoworknet"]
    ):
        raise ValueError("source_url")
    checked = datetime.fromisoformat(r["checked_at"])
    if checked.tzinfo is None:
        raise ValueError("checked_at_timezone")
    values = {
        k: REDACT.sub("[연락처 제외]", (r.get(k) or "").strip()) or None for k in FIELDS
    }
    if not all(values[k] for k in ("company", "title", "occupation")):
        raise ValueError("missing_identity")
    address = values["workplace"] or ""
    values["remote_possible"] = address.startswith("재택근무 가능")
    if values["remote_possible"]:
        values["workplace"] = (
            address.removeprefix("재택근무 가능").strip(" ·:-") or None
        )
    kind, closes = deadline(r["deadline"])
    values.update(source_url=r["url"], deadline_raw=r["deadline"], deadline_kind=kind)
    search = "\n".join(values[k] for k in SEARCH if values[k])
    version = digest([VERSION, values, closes.isoformat() if closes else None])
    return dict(
        source=r["source"],
        source_job_id=pk,
        **values,
        closes_at=closes,
        search_text=search,
        search_text_hash=sha256(search.encode()).hexdigest(),
        posting_version=version,
        last_checked_at=checked.astimezone(UTC),
    )


def read_snapshot(path, expected):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
            raise ValueError("SQLite integrity check failed")
        listed, total = db.execute(
            "SELECT listed,latest_total FROM seoul_scan WHERE id=1"
        ).fetchone()
        statuses = dict(
            db.execute("SELECT status,count(*) FROM seoul_queue GROUP BY status")
        )
        saved = {
            r[0] for r in db.execute("SELECT id FROM seoul_queue WHERE status='saved'")
        }
        details = dict(db.execute("SELECT id,record FROM jobs"))
        if not listed or statuses != {"saved": expected} or saved != details.keys():
            raise ValueError(
                "Collector queue and detail IDs do not match the expected complete batch"
            )
        rows, issues = [], []
        for pk in sorted(saved):
            try:
                rows.append(normalize(pk, details[pk]))
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                issues.append({"id": pk, "error": type(exc).__name__})
        return (
            rows,
            issues,
            {
                "listed_total": total,
                "saved": len(saved),
                "ids_sha256": digest(sorted(saved)),
            },
        )
