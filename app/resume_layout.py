"""Validate editable résumé rows and build the shared print/Word representation."""

import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .errors import ApiError
from .experience_retrieval import clean

SECTIONS = json.loads(
    Path(__file__).with_name("resume_fields.json").read_text(encoding="utf-8")
)
BASIC = {"name", "phone", "email", "role", "intro"}


def invalid(message):
    raise ApiError(422, "RESUME_FIELD", message)


def strings(values, keys, label):
    if not isinstance(values, dict) or set(values) - keys:
        invalid(label + " 항목을 확인해 주세요.")
    result = {}
    for key, value in values.items():
        if (
            not isinstance(value, str)
            or len(value) > 3000
            or re.search(
                r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", value
            )
        ):
            invalid(label + "에 입력한 문자를 확인해 주세요 (항목당 최대 3,000자).")
        if value.strip():
            result[key] = value.strip()
    return result


def normalize(body):
    if set(body) - {"basic", "sections", "manualOrder"}:
        invalid("이력서 양식을 확인해 주세요.")
    basic = strings(body.get("basic", {}), BASIC, "기본정보")
    if basic.get("email") and not re.fullmatch(
        r"[^\s@]+@[^\s@]+\.[^\s@]+", basic["email"]
    ):
        invalid("기본정보의 이메일을 확인해 주세요.")
    groups = body.get("sections", {})
    manual = body.get("manualOrder", [])
    if not isinstance(manual, list) or any(
        not isinstance(k, str) or k not in {s["key"] for s in SECTIONS} for k in manual
    ):
        invalid("항목 순서를 확인해 주세요.")
    if not isinstance(groups, dict) or set(groups) - {s["key"] for s in SECTIONS}:
        invalid("이력서 섹션을 확인해 주세요.")
    result = {}
    total = 0
    for section in SECTIONS:
        key, fields = section["key"], section["fields"]
        rows = groups.get(key, [])
        if not isinstance(rows, list) or len(rows) > 50:
            invalid(section["label"] + "은 50개까지 입력할 수 있습니다.")
        ids = set()
        for index, item in enumerate(rows, 1):
            label = f"{section['label']} {index}번째 행"
            row = strings(item, {"id"} | {f["key"] for f in fields}, label)
            if not set(row) - {"id"}:
                continue
            if (
                not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", row.get("id", ""))
                or row["id"] in ids
            ):
                invalid(label + "의 행 식별자를 확인해 주세요.")
            ids.add(row["id"])
            for field in fields:
                val = row.get(field["key"])
                if not val:
                    continue
                kind = field["type"]
                if (kind == "text" and len(val) > 180) or (
                    kind == "url" and len(val) > 2048
                ):
                    invalid(f"{label}의 {field['label']} 입력 길이를 줄여 주세요.")
                try:
                    if kind == "month":
                        date.fromisoformat(val + "-01")
                        if not re.fullmatch(r"\d{4}-\d{2}", val):
                            raise ValueError()
                    elif kind == "date":
                        if date.fromisoformat(val).isoformat() != val:
                            raise ValueError()
                    elif kind == "url":
                        url = urlsplit(val)
                        if (
                            url.scheme not in ("http", "https")
                            or not url.hostname
                            or url.username
                            or re.search(r"\s", val)
                        ):
                            raise ValueError()
                    elif kind == "select" and val not in field["options"]:
                        raise ValueError()
                except ValueError:
                    invalid(f"{label}의 {field['label']} 형식을 확인해 주세요.")
            for start, end in (("start", "end"), ("date", "expires")):
                if row.get(start) and row.get(end) and row[end] < row[start]:
                    invalid(label + "의 종료일이 시작일보다 빠릅니다.")
            result.setdefault(key, []).append(row)
            total += sum(map(len, row.values()))
        if key in result and key not in manual:
            result[key].sort(
                key=lambda r: r.get("start") or r.get("date") or "", reverse=True
            )
    if total > 100000:
        invalid("전체 경험 내용을 10만 자 이내로 작성해 주세요.")
    output = {"basic": basic, "sections": result}
    if manual:
        output["manualOrder"] = sorted(set(manual).intersection(result))
    return output


def join(*parts):
    return " · ".join(x for x in parts if x)


TABLES = {
    "education": (("date", "재학 기간"), ("title", "학교 및 전공"), ("state", "학적 상태")),
    "certificates": (("date", "취득·응시일"), ("title", "자격·시험명"), ("org", "발급기관"), ("state", "등급·점수"), ("expires", "유효기간")),
}
NOTE_LABELS = {"contribution": "", "duties": "", "summary": "", "usage": "", "result": "성과"}


def presentation(body, visibility):
    basic = body["basic"].copy()
    hidden = {
        basic[k] for k in ("phone", "email") if basic.get(k) and not visibility[k]
    }
    if not visibility["school"]:
        hidden.update(
            r["school"]
            for r in body["sections"].get("education", [])
            if r.get("school")
        )

    def displayed(text):
        for value in sorted(hidden, key=len, reverse=True):
            text = text.replace(value, "")
        return text.strip(" ·")

    for field in ("phone", "email"):
        if not visibility[field]:
            basic.pop(field, None)
    basic = {k: displayed(v) for k, v in basic.items()}
    sections = []
    for spec in SECTIONS:
        key = spec["key"]
        rows = []
        for raw in body["sections"].get(key, []):
            row = {
                k: displayed(v) if k not in ("id", "url") else v for k, v in raw.items()
            }
            if not visibility["school"]:
                row.pop("school", None)
            if not visibility["links"]:
                row.pop("url", None)
                if key == "links":
                    continue
            when = " – ".join(
                x for x in (row.get("start"), row.get("end")) if x
            ) or row.get("date", "")
            summary = join(
                *(
                    row.get(k)
                    for k in ("title", "school", "major", "org", "role", "type")
                )
            )
            state = join(*(row.get(k) for k in ("status", "score")))
            notes = []
            for f in spec["fields"]:
                k = f["key"]
                if row.get(k) and (k == "hours" or f["type"] == "long" and k != "tools"):
                    notes.append({"key": k, "label": NOTE_LABELS.get(k, f["label"]), "text": row[k]})
            link = row.get("url", "")
            if when or summary or state or notes or link or row.get("tools") or row.get("expires"):
                title = summary
                meta = ""
                if key == "projects":
                    title = row.get("title", "")
                    meta = join(row.get("type"), state, row.get("tools"))
                elif key == "certificates":
                    title = row.get("title", "")
                else:
                    meta = state
                rows.append(
                    {
                        "date": when,
                        "title": title,
                        "meta": meta,
                        "org": row.get("org", ""),
                        "expires": row.get("expires", ""),
                        "state": state,
                        "notes": notes,
                        "url": link,
                    }
                )
        if rows:
            columns = [(k, label) for k, label in TABLES.get(key, ()) if any(r[k] for r in rows)]
            sections.append({"key": key, "label": spec["label"], "rows": rows, "columns": columns})
    has_job = any(s["key"] == "employment" for s in sections)
    order = ["employment", "projects", "skills", "training"] if has_job else ["projects", "training", "skills"]
    order += ["education", "certificates", "awards", "links"]
    sections.sort(key=lambda section: order.index(section["key"]))
    intro = basic.get("intro", "")
    # A full-length introduction belongs below experience even when pasted into the short bio field.
    trailing_intro = basic.pop("intro") if sections and (len(intro) > 240 or len(intro.splitlines()) > 3) else ""
    return {"basic": basic, "sections": sections, "trailingIntro": trailing_intro}


EVIDENCE = {
    "education": ("course", ("major",)),
    "training": ("course", ("title", "learning")),
    "employment": ("personal", ("role", "duties", "result")),
    "projects": ("personal", ("contribution", "tools")),
    "skills": ("personal", ("title", "usage")),
    "certificates": ("personal", ("title", "score")),
    "awards": ("personal", ("title", "summary")),
}


def evidence(body):
    hidden = [body["basic"].get(k) for k in ("name", "phone", "email")]
    hidden.extend(r.get("school") for r in body["sections"].get("education", []))
    result = []
    for key, (kind, fields) in EVIDENCE.items():
        for row in body["sections"].get(key, []):
            if key == "projects" and not row.get("contribution"):
                continue
            text = join(*(row.get(k) for k in fields))
            for private in filter(None, hidden):
                text = text.replace(private, "")
            text = clean(re.sub(r"https?://\S+", "", text)).strip(" ·")
            if text and text != "[삭제]":
                for offset in range(0, len(text), 480):
                    result.append((kind, text[offset : offset + 480]))
    return result
