"""Check explicit licence requirements against affirmative document excerpts."""

import re

CREDENTIAL = re.compile(
    r"자격증|면허|인증서|[가-힣]{2,}(?:산업기사|기능사|기사)(?=\s*(?:취득|보유|필수|소지))|[가-힣]{2,}(?:기사|기능사|산업기사|사)\s*[1-3]급"
)
HELD = re.compile(r"취득|소지|보유|자격증\s*[:：]|면허\s*[:：]|[가-힣]{2,}사\s*[1-3]급")
UNCERTAIN = re.compile(
    r"미취득|미보유|미소지|준비|계획|예정|목표|없음|취득하지|팀원|동료"
)
REQUIRED = re.compile(r"소지자|보유자|취득자|필수|소지\s*필요|보유\s*필요")
NO_GATE = re.compile(
    r"우대|권장|무관|또는.{0,35}경력|경력.{0,35}또는|불필요|필수\s*아님"
)
GENERIC = {
    "필수",
    "자격",
    "자격증",
    "면허",
    "면허증",
    "인증서",
    "소지자",
    "보유자",
    "취득자",
    "소지",
    "보유",
    "취득",
    "관련",
    "분야",
    "해당",
    "자격요건",
    "필수사항",
    "지원자격",
    "하나",
    "이상",
    "가능",
    "또는",
    "필요",
    "소지해야",
    "합니다",
}


def documented(text):
    return bool(
        CREDENTIAL.search(text) and HELD.search(text) and not UNCERTAIN.search(text)
    )


def supported(requirements, excerpts):
    for requirement in requirements:
        if (
            not CREDENTIAL.search(requirement)
            or not REQUIRED.search(requirement)
            or NO_GATE.search(requirement)
        ):
            continue
        terms = [
            s for s in re.findall(r"[가-힣A-Za-z]{2,}", requirement) if s not in GENERIC
        ]
        if terms and not any(
            documented(row["text"]) and any(t in row["text"] for t in terms)
            for row in excerpts
        ):
            return False
    return True
