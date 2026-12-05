"""Public Work24 recruitment rows. Keep role boundaries and exceptions intact."""
import hashlib
import json
import re
from collections import OrderedDict
from datetime import date
from html import unescape
from time import monotonic

from . import opening_store, work24
from .errors import ApiError
from .posting_page import visible_text

cache = OrderedDict()


def cleaned(node, tag):
    return visible_text(unescape(work24.field(node, tag)))


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:24]


def lines(value):
    return [s for line in value.splitlines() if (s := line.strip(" \t-·•"))]


def scoped(value, label, labels, default):
    """Keep explicit role headings in force until another heading starts."""
    kind, applies, group_applies = default, True, True
    for line in lines(value):
        heading = re.fullmatch(r"\[(.+?)\]\s*(.*)", line)
        simple = re.fullmatch(r"(우대사항|지원자격|필수사항|담당업무|제출서류)\s*[:：]?", line)
        if heading or simple:
            title = (heading or simple)[1]
            named = [name for name in labels if name and name in title]
            general = re.search(r"^(?:공통|전\s*직무|지원\s*자격|자격\s*요건|우대|필수|담당\s*업무|제출\s*서류|기타|근무조건|채용유형)", title)
            if named:
                group_applies = label in named
            elif re.match(r"^(?:전\s*직무|전체|공통자격|공통사항)", title):
                group_applies = True
            applies = group_applies and bool(named or general)
            kind = ("preferred" if "우대" in title else "duties" if "업무" in title
                    else "documents" if "제출" in title else "requirements" if re.search("자격|필수", title)
                    else "context")
            line = heading[2].strip() if heading else ""
        if applies and line:
            yield kind, line


def parse_roles(opening_id, root):
    meta = work24.opening(root)
    if meta["id"] != opening_id:
        raise ApiError(502, "PREP_DETAIL", "고용24에서 이 공고의 상세자료를 확인하지 못했습니다.")
    nodes = list(root.iter("empRecrListInfo"))
    labels = [cleaned(node, "empRecrNm") for node in nodes]
    common = cleaned(root, "recrCommCont")
    documents = cleaned(root, "empSubmitDocCont")
    roles = []
    for idx, (node, label) in enumerate(zip(nodes, labels, strict=True)):
        if not label:
            continue
        facts = {key: [] for key in ("duties", "requirements", "preferred", "documents", "context")}
        for tag, default in (("jobCont", "duties"), ("sptCertEtc", "requirements"), ("empRecrMemoCont", "context")):
            for kind, text in scoped(cleaned(node, tag), label, labels, default):
                facts[kind].append(text)
        for kind, line in scoped(common, label, labels, "context"):
            # Do not turn general disqualifiers or sensitive common conditions into personal questions.
            if re.search(r"병역|범죄|결격|괴롭힘|국적", line):
                continue
            facts[kind].append(line)
        facts["documents"].extend(line for kind, line in scoped(documents, label, labels, "documents")
                                  if kind == "documents" and not re.search(r"합격\s*(시|후)|추후|예정|참조|참고", line))
        exceptions = [s for _, s in scoped(common, label, labels, "context") if re.search(r"졸업\s*예정", s)]
        obligations = []
        for text in facts["requirements"]:
            if "우대" in text:
                prefix = re.split(r"[;；]|\s/\s", text, maxsplit=1)
                if len(prefix) == 2 and "우대" not in prefix[0]:
                    obligations.append(prefix[0].strip())
                elif "필수" in text:
                    # Retain the distinction in prose when there is no safe split.
                    obligations.append(text)
                facts["preferred"].append(text)
                continue
            if re.search(r"^(?:학력|경력|전공|성별|나이|연령)\s*[:：]?\s*(?:무관|제한\s*없음)$|참조|참고", text):
                continue
            if re.search(r"학사|대졸|학력|졸업", text) and exceptions:
                text += " (" + " / ".join(exceptions) + ")"
            if obligations and re.match(r"^(?:또는|혹은|단[,， ]|다만|택\s*1)", text):
                obligations[-1] += " " + text
            else:
                obligations.append(text)
        obligations = list(dict.fromkeys(obligations))
        qualification = cleaned(node, "sptCertEtc")
        education = {level for s in obligations
                     if not re.search(r"또는|혹은|전공", s)
                     for level in re.findall(r"(학사|석사|박사)\s*이상", s)}
        unclear = (not qualification or bool(re.search(r"참조|참고|별첨", qualification))
                   or len(education) > 1
                   or not (obligations or facts["preferred"] or re.search(r"무관|제한\s*없", qualification)))
        if len(education) > 1:
            obligations = [s for s in obligations if not re.search(r"(학사|석사|박사)\s*이상", s)]
        facts["requirements"] = obligations
        role_id = digest([opening_id, idx, label])
        distinguish = " · ".join(filter(None, [cleaned(node, "workRegionNm"), next(iter(facts["duties"]), "")[:95]]))
        roles.append({"id": role_id, "label": label, "distinguishingText": distinguish, **facts,
                      "qualificationText": qualification, "needsSourceCheck": unclear})
    revision = digest(["prep-v1", meta, roles])
    return {**meta, "revision": revision, "roles": roles}


async def get_opening(opening_id):
    bundle = opening_store.current(opening_id)
    if bundle:
        return parse_roles(opening_id, bundle.root)
    entry = cache.get(opening_id)
    if entry and monotonic() < entry[0]:
        cache.move_to_end(opening_id)
        return entry[1]

    async def load():
        root = await work24.provider_xml("D21", "dhsOpenEmpInfoDetailRoot", empSeqno=opening_id)
        parsed = parse_roles(opening_id, root)
        cache[opening_id] = (monotonic() + 600, parsed)
        cache.move_to_end(opening_id)
        while len(cache) > 128:
            cache.popitem(last=False)
        return parsed
    return await opening_store.shared(("prep", opening_id), load)


def day(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def availability(opening, today):
    start, end = day(opening["start"]), day(opening["end"])
    if end and end < today:
        return "마감"
    if start and start > today:
        return "접수 전"
    return "접수 중" if end else "마감일 확인 필요"
