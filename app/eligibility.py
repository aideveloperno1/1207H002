"""Rule checks that the model must not decide: disability-only postings and required career years."""

import html
import re
from datetime import datetime, timedelta, timezone

# Tier lines such as "중급: 경력 5년 이상". The model is also shown these, so keep one definition.
TIER_EXPERIENCE = re.compile(
    r"(?:초급|중급|고급|특급|주니어|시니어)"
    r"\s*(?:\([^)\n]{1,30}\))?\s*[:：]?\s*"
    r"(?:실무\s*)?경력\s*\d+\s*년\s*이상"
)

# A posting that only a person with a disability can apply to. "비장애인" and preference wording
# ("장애인 우대") are not exclusive, and workplaces that serve people with disabilities
# ("장애인복지관 사회복지사") are ordinary jobs.
_NOT_AFTER_NON = r"(?<!비)장애[인우]"
_TITLE_EXCLUSIVE = re.compile(
    rf"{_NOT_AFTER_NON}\s*(?:전용|특별\s*(?:채용|전형)|전형|(?:공개\s*)?채용|구분\s*모집|인턴|공채|대상)"
    r"|[\[(【<]\s*장애인\s*[\])】>]"
    rf"|{_NOT_AFTER_NON}\s*(?:직원|사원|근로자|인력)\s*(?:채용|모집)"
)
_TEXT_EXCLUSIVE = re.compile(
    rf"지원\s*자격\s*[:：]?\s*{_NOT_AFTER_NON}"
    rf"|{_NOT_AFTER_NON}(?:\s*으로)?\s*만\s*지원"
    rf"|{_NOT_AFTER_NON}\s*(?:복지법|등록증|복지카드|증명서)[^\n.]{{0,20}}(?:소지자|해당자|등록자|대상)"
    rf"|{_NOT_AFTER_NON}\s*등록\s*(?:자|대상)"
    rf"|{_NOT_AFTER_NON}\s*(?:전용|제한\s*경쟁|구분\s*모집|특별\s*(?:채용|전형)|전형)"
    r"|비\s*장애인(?:은|은\s*)?\s*(?:지원|응시)\s*(?:할\s*수\s*없|불가|제한)"
    rf"|{_NOT_AFTER_NON}\s*대상\s*(?:으로\s*)?(?:채용|모집|공고)"
    rf"|(?:모집|지원|응시|채용)\s*(?:대상|자격)\s*[:：]?\s*(?:[^\n.;]{{0,15}}[,·/]\s*)?{_NOT_AFTER_NON}"
)
# "…장애인에 한함" is also how public postings *define* the term for a preference or bonus
# ("장애인: 「장애인복지법」에 따라 등록한 장애인에 한함"). Count it only when the same sentence is
# about who may apply and does not read as a definition or bonus.
# A title that is about people with disabilities as the applicants ("장애인 사무보조원 모집",
# "중증장애인 생산직 채용") rather than a workplace or service for them. Wording that continues
# into an institution or a service ("장애인복지관", "장애인 활동지원사", "장애인고용공단") is excluded.
_TITLE_ABOUT = re.compile(
    rf"{_NOT_AFTER_NON}(?!\s*(?:복지|활동|지원|재활|시설|센터|공단|단체|협회|고용|인식|교육|돌봄|보호|자립|"
    r"도우미|일자리|직업|체육|거주|학교|특수|상담|부모|가족|사업|인권|정책|관련))"
)
_LIMITED = re.compile(rf"{_NOT_AFTER_NON}(?:\s*으로)?\s*(?:에\s*한(?:함|하여|정)|한정|제한)")
_REGISTERED = re.compile(r"등록\s*장애인")
_APPLY_CONTEXT = re.compile(r"지원|응시|채용|모집|자격")
_DEFINITION = re.compile(r"^\W*장애인\s*[:：(]|가점|가산|인정|우대")
_SENTENCE = re.compile(r"[.\n;]+")


def _texts(item, role):
    facts = item.get("postingFacts") or {}
    yield from (role.get("requirements") or [])
    yield from (role.get("duties") or [])
    yield from (item.get("conditions") or [])
    yield from (facts.get("experience"), facts.get("education"))


def _plain(value):
    """Text as a person reads it: no HTML tags or entities, no spaces inside 장 애 인."""
    value = re.sub(r"</?[A-Za-z][^>]{0,60}>", " ", html.unescape(value or ""))
    return re.sub(r"장\s+애\s+(인|우)", r"장애\1", value.replace("\xa0", " "))


def title_blocked(value):
    """True when a posting title alone says only applicants with a disability may apply."""
    value = _plain(value)
    if _TITLE_EXCLUSIVE.search(value) or _TEXT_EXCLUSIVE.search(value):
        return True
    return "우대" not in value and bool(_TITLE_ABOUT.search(value))


# Required documents that prove a disability. Preferred-treatment wording ("해당자", "우대") and
# "if applicable" phrasing mean the document is optional.
_PROOF_DOCUMENT = re.compile(
    r"장애인\s*(?:등록증|증명서|확인서|복지카드)|장애\s*(?:진단서|증명서|확인서)|복지카드\s*사본"
)
_OPTIONAL_DOCUMENT = re.compile(r"우대|가점|가산|해당|경우|희망|인정|시\s*제출|시에|해당자")


def disability_only(item, role):
    """True when the posting is restricted to applicants with a disability."""
    if any(title_blocked(value) for value in (item.get("title"), role.get("label"))):
        return True
    for text in role.get("documents") or []:
        for sentence in _SENTENCE.split(_plain(text)):
            if _PROOF_DOCUMENT.search(sentence) and not _OPTIONAL_DOCUMENT.search(sentence):
                return True
    for text in _texts(item, role):
        for sentence in _SENTENCE.split(_plain(text)):
            if "우대" in sentence:
                continue
            if _TEXT_EXCLUSIVE.search(sentence):
                return True
            if (
                (_LIMITED.search(sentence) or _REGISTERED.search(sentence))
                and _APPLY_CONTEXT.search(sentence)
                and not _DEFINITION.search(sentence)
            ):
                return True
    return False


# Until real postings have been checked, any posting that mentions people with disabilities is not
# offered, whatever the wording. Set to False to go back to the narrower disability_only() rules.
# IT "장애 대응/복구" and the like never match: the word must name a person or a status.
STRICT_DISABILITY_WORDING = True
_MENTION = re.compile(
    r"장애(?:[인우자]|\s*(?:등급|유형|정도|등록|증명|복지|수당|청년|학생|당사자))|복지\s*카드|안마사|헬스키퍼"
)


def mentions_disability(item, role):
    """True when any field of the posting talks about people with disabilities."""
    facts = item.get("postingFacts") or {}
    values = [item.get("title"), item.get("company"), role.get("label"), facts.get("experience"),
              facts.get("education"), facts.get("employmentType")]
    for key in ("duties", "requirements", "preferred", "documents"):
        values.extend(role.get(key) or [])
    values.extend(item.get("conditions") or [])
    return any(_MENTION.search(_plain(v)) for v in values if v)


def report_blocked(report):
    """The same checks for a report that was prepared earlier and is about to be shown."""
    item = {
        "title": report.get("title"),
        "company": report.get("company"),
        "conditions": report.get("conditions"),
        "postingFacts": report.get("postingFacts"),
    }
    role = {
        "label": report.get("role"),
        "duties": report.get("duties"),
        "requirements": report.get("requirements"),
        "preferred": report.get("preferred"),
        "documents": report.get("documents"),
    }
    return disability_only(item, role) or (STRICT_DISABILITY_WORDING and mentions_disability(item, role))


def title_mentions(value):
    return bool(_MENTION.search(_plain(value)))


def _floor(text):
    """Minimum years a free-text experience requirement allows, or None when it states none."""
    text = text or ""
    # Only wording about *career* means "no requirement". "학력무관" or "성별무관" next to
    # "경력 5년 이상" says nothing about career, and "신입 제외" or "신입 불가" excludes beginners.
    if (
        re.search(r"신입\s*(?:[·/,~]|또는|및|가능|환영)|경력\s*(?:무관|불문|관계\s*없)", text)
        or re.fullmatch(r"\W*(?:신입|무관|관계\s*없음)\W*", text)
    ):
        return 0
    over = re.search(r"(\d{1,2})\s*년\s*(?:이상|↑|부터|\+)", text)
    if over:
        return int(over[1])
    spans = re.search(r"(\d{1,2})\s*[~\-–]\s*\d{1,2}\s*년", text)
    if spans:
        return int(spans[1])
    plain = re.search(r"경력\s*(\d{1,2})\s*년", text)
    return int(plain[1]) if plain else None


def required_years(item, role):
    """Lowest career requirement among the posting's stated levels, or None if none is stated."""
    facts = item.get("postingFacts") or {}
    values = [_floor(facts.get("experience"))]
    for tier in TIER_EXPERIENCE.findall(" ".join(role.get("duties") or [])):
        values.append(_floor(tier))
    values = [v for v in values if v is not None]
    return min(values) if values else None


_YEAR_MONTH = re.compile(r"(\d{1,2})\s*년(?:\s*(\d{1,2})\s*개월)?")
_STATED = re.compile(
    r"(?:총\s*)?경력\s*(\d{1,2})\s*년(?:\s*(\d{1,2})\s*개월)?"
    r"|(?<!\d)(\d{1,2})\s*년\s*차"
    r"|(?<!\d)(\d{1,2})\s*년\s*(?:간|동안)?\s*(?:근무|재직|실무)"
)
_RANGE = re.compile(
    r"((?:19|20)\d{2})\s*[.\-/년]\s*(\d{1,2})\s*월?\s*[~\-–]\s*"
    r"(?:((?:19|20)\d{2})\s*[.\-/년]\s*(\d{1,2})|현재|재직\s*중)"
)
_WORK = re.compile(r"근무|재직|입사|퇴사|회사|경력|인턴|개발자|엔지니어|사원|대리")
_NOT_WORK = re.compile(r"교육|훈련|수료|학교|대학|과정|부트캠프|학원|졸업|재학|프로젝트")


def candidate_years(rows, today=None):
    """Career years the resume states or dates show, or None when it says nothing."""
    now = today or datetime.now(timezone(timedelta(hours=9)))
    this_month = now.year * 12 + now.month - 1
    stated = []
    months = set()
    for row in rows:
        text = row.get("text") or ""
        for m in _STATED.finditer(text):
            years = m[1] or m[3] or m[4]
            extra = m[2] if m[1] else None
            stated.append(int(years) + (int(extra) / 12 if extra else 0))
        if _WORK.search(text) and not _NOT_WORK.search(text):
            for m in _RANGE.finditer(text):
                start = int(m[1]) * 12 + int(m[2]) - 1
                end = (int(m[3]) * 12 + int(m[4]) - 1) if m[3] else this_month
                months.update(range(start, end))  # "2021.03 ~ 2024.03" is 36 months
    ranged = len(months) / 12 if months else None
    values = [v for v in (max(stated, default=None), ranged) if v is not None]
    return max(values) if values else None


# Without a stated career length, a posting that clearly asks for several years is not a fit.
UNKNOWN_YEARS_LIMIT = 3


def experience_ok(item, role, years):
    need = required_years(item, role)
    if need is None or need <= 0:
        return True
    if years is None:
        return need < UNKNOWN_YEARS_LIMIT
    return need <= years


def allowed(item, role, years):
    """Whether the role may be offered to this applicant at all."""
    if STRICT_DISABILITY_WORDING and mentions_disability(item, role):
        return False
    return not disability_only(item, role) and experience_ok(item, role, years)
