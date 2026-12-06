"""Generate a short, source-grounded brief of a public vacancy."""

import re

import httpx
from pydantic import BaseModel

from . import agent, llm, storage
from .errors import ApiError
from .public_cache import cached


class Extract(BaseModel):
    text: str
    evidence: str


class Brief(BaseModel):
    duties: list[str]
    required: list[Extract]
    preferred: list[Extract]
    documents: list[Extract]
    methods: list[Extract]


INSTRUCTION = """채용공고의 직무내용에서 지원자가 바로 읽을 짧은 발췌 요약을 만든다.
duties는 실제 핵심 업무 최대 두 가지. 제목, 채용인원, 임금, 근무조건은 업무가 아니다.
모든 text 및 duty는 직무내용에서 한 글자도 바꾸지 않은 짧고 독립적인 연속 구절이다.
required는 본문에 명시된 필수 자격, preferred는 명시된 우대 자격만. 필수사항 표제 다음의 대체 자격이나 면허도 빠짐없이 포함한다.
자격의 등급·연수·이상/이하·또는·택1·예외를 반드시 포함한다. 대안 자격은 한 구절로 함께 인용한다.
required와 preferred의 evidence는 해당 분류를 입증하는 표제나 '필수', '우대' 등을 포함한 최소 연속 원문이다.
한쪽의 근거를 다른 쪽 근거까지 확장하지 않는다. 접수 시 기재 필수 등 서류 지침을 자격으로 쓰지 않는다.
documents는 본문에서 실제로 제출하라고 한 서류만, methods는 본문에 명시된 접수 경로와 해당 제한만 뽑는다.
서류 전형, 면접, 결과 통보는 접수 수단이 아니다. 서류 및 지원 경로는 없는 내용을 유추하지 않는다.
evidence는 반드시 본문에 있고 text를 포함해야 한다. 판단이 불분명하거나 근거가 없으면 빈 배열을 반환한다."""

PREFERRED = re.compile(r"우대|우선\s*(?:채용|선발)|가점")
REQUIRED = re.compile(r"필수|자격\s*(?:요건|조건)|지원\s*자격|응시\s*자격|必")
NOT_REQUIRED = re.compile(r"무관|불필요|필수.{0,3}(?:아님|아닌|아니)|우대|권장")
SUBMISSION = re.compile(r"제출|구비\s*서류|접수|첨부|지참")
APPLICATION = re.compile(r"지원|접수|제출|송부|신청")
CHANNEL = re.compile(r"이메일|메일|e-?mail|온라인|인터넷|홈페이지|고용\s*24|워크넷|방문|우편|팩스|fax|전화|문자|사이트|채용\s*포털|원서접수시스템", re.I)
ALTERNATIVE = re.compile(r"또는|혹은|택\s*1|중\s*(?:하나|한\s*가지|1개)")
NEGATIVE = re.compile(r"불가|불필요|금지|미접수|받지\s*않|필수.{0,3}(?:아님|아닌|아니)")
QUALIFIER_TAIL = re.compile(r"^\s*[,·]?\s*(?:또는|혹은|이상|이하|미만|초과|우대|권장|불필요|아님|아니|불가|금지)")
REQUIRED_HEADING = re.compile(r"(?:[<\[【]\s*필수\s*(?:사항|자격|요건|조건)?\s*[>\]】]|(?<!\w)필수\s*(?:사항|자격|요건|조건)?\s*[:：])\s*")
NEXT_SECTION = re.compile(r"[<\[【■※•]|\s[-*]\s|\s(?:업무|담당\s*업무|우대\s*(?:사항|조건)?|근무\s*(?:지|조건|시간|요일)|급여|제출\s*서류|접수\s*방법|모집\s*유형)\s*[:：]")
QUALIFICATION = re.compile(r"자격|소지|면허|운전|학위|경력|경험|이수|졸업|[0-9]급|가능자|전공")


def marked_requirements(source):
    # A short explicitly delimited mandatory block must survive model omissions, including alternatives.
    found = []
    for heading in REQUIRED_HEADING.finditer(source):
        tail = source[heading.end():]
        stop = NEXT_SECTION.search(tail)
        value = tail[:stop.start()].strip() if stop else tail.strip()
        if 1 <= len(value) <= 150 and QUALIFICATION.search(value) and not NOT_REQUIRED.search(value):
            found.append(value)
    return list(dict.fromkeys(found))


def compact(value):
    return " ".join(value.split())


def supported(part, kind, source):
    quote, evidence = compact(part.text), compact(part.evidence)
    if not 1 <= len(quote) <= 150 or len(evidence) > 320 or evidence not in source or quote not in evidence:
        return False
    if kind in ("required", "preferred"):
        if ALTERNATIVE.search(evidence) and not ALTERNATIVE.search(quote):
            return False
        if kind == "required" and all(
            QUALIFIER_TAIL.match(source[pos.end():]) for pos in re.finditer(re.escape(evidence), source)
        ):
            return False
        if kind == "required":
            return REQUIRED.search(evidence) and not NOT_REQUIRED.search(evidence)
        return PREFERRED.search(evidence) and not REQUIRED.search(evidence)
    if NEGATIVE.search(evidence) and not NEGATIVE.search(quote):
        return False
    if kind == "documents":
        return SUBMISSION.search(evidence)
    return APPLICATION.search(evidence) and CHANNEL.search(quote) and not NEGATIVE.search(evidence) and any(
        not re.match(r"^\s*(?:불가|금지|받지\s*않|미접수)", source[pos.end():]) for pos in re.finditer(re.escape(evidence), source)
    )


async def generate(body):
    # Only vacancy text is sent. A report also contains private résumé excerpts and a home address.
    source = compact(" ".join(body.get("duties") or []))
    if not source:
        return {"status": "empty"}
    public = {"직무명": body.get("role", ""), "직무내용": source}

    async def load():
        try:
            brief = await agent.generate(public, INSTRUCTION, Brief, timeout=32, max_output_tokens=2800)
        except (llm.ProviderError, httpx.HTTPError, TimeoutError, ValueError, OSError) as exc:
            raise ApiError(503, "SUMMARY_UNAVAILABLE", "AI 요약을 불러오지 못했습니다.") from exc
        duties = list(dict.fromkeys(q for line in brief.duties if (q := compact(line)) and len(q) <= 150 and q in source))[:2]
        groups = {
            kind: list(dict.fromkeys(compact(p.text) for p in getattr(brief, kind) if supported(p, kind, source)))[:limit]
            for kind, limit in (("required", 4), ("preferred", 3), ("documents", 3), ("methods", 3))
        }
        marked = marked_requirements(source)
        groups["required"] = marked + [q for q in groups["required"] if not any(q in value for value in marked)]
        if not duties and not any(groups.values()):
            raise ApiError(422, "NO_VERIFIED_SUMMARY", "공고 본문에서 요약할 내용을 확인하지 못했습니다.")
        return {"status": "ready", "duties": duties, **groups}

    return await cached(("posting-summary-v1", storage.dump(public)), load)
