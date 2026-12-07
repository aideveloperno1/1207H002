import pytest

from app import eligibility as e


def posting(title="백엔드 개발자", experience="", duties=(), requirements=(), conditions=()):
    role = {
        "label": "개발",
        "duties": list(duties),
        "requirements": list(requirements),
    }
    item = {
        "title": title,
        "conditions": list(conditions),
        "postingFacts": {"experience": experience, "education": ""},
    }
    return item, role


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": "[장애인] 전산 사무직 채용"},
        {"title": "2026 장애인 특별채용 (정규직)"},
        {"title": "백엔드 개발자 (장애인 전용)"},
        {"title": "경력 개발자 장애인 구분모집"},
        {"requirements": ["지원자격: 장애인복지법상 등록 장애인"]},
        {"requirements": ["지원자격: 「장애인복지법」에 따라 등록한 장애인에 한함"]},
        {"requirements": ["응시자격 : 장애인복지법상 등록 장애인에 한하여 응시 가능"]},
        {"title": "행정 9급 장애인 구분모집"},
        {"requirements": ["장애인 등록자에 한함"]},
        {"duties": ["장애인 대상 채용입니다. 복지카드 소지자"]},
        {"title": "장애인 사무보조원 모집"},
        {"title": "중증장애인 생산직 채용"},
        {"title": "장애인 정규직 채용"},
        {"title": "장애인 개발자 채용"},
        {"title": "장애인만 지원 가능한 사무직"},
        {"requirements": ["모집대상: 장애인"]},
        {"requirements": ["지원자격 : 학력무관, 장애인"]},
        {"requirements": ["등록장애인에 한하여 지원 가능"]},
    ],
)
def test_disability_only_postings_are_detected(kwargs):
    assert e.disability_only(*posting(**kwargs))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": "장애인복지관 사회복지사 채용"},
        {"title": "장애인 활동지원사 모집"},
        {"title": "장애인 직업재활 교사"},
        {"requirements": ["장애인 우대", "보훈 취업지원 대상자 우대"]},
        {"requirements": ["비장애인과 동일한 기준으로 평가"]},
        {"conditions": ["장애인 의무고용 사업장"]},
        {"title": "백엔드 개발자", "duties": ["API 설계", "DB 설계"]},
        # Public postings define the term for a bonus; that does not restrict who may apply.
        {"title": "연구원 2차 공개채용", "duties": ["장애인 : 「장애인복지법」 제2조에 따라 등록한 장애인에 한함"]},
        {"title": "연구원 채용", "duties": ["장애인 가점 : 장애인복지법에 따라 등록한 장애인에 한함"]},
        {"title": "서울특별시장애인일자리센터 직원 채용 공고"},
        {"title": "한국장애인고용공단 개발자"},
        {"title": "장애인 지원사업 담당자"},
        {"title": "중증장애인 우대 개발자"},
        {"requirements": ["지원자격: 학력무관, 장애인 우대"]},
        {"requirements": ["우대사항: 장애인"]},
    ],
)
def test_ordinary_postings_are_not_flagged(kwargs):
    assert not e.disability_only(*posting(**kwargs))


@pytest.mark.parametrize(
    "experience,duties,expected",
    [
        ("신입", (), 0),
        ("경력무관", (), 0),
        ("신입·경력", (), 0),
        ("신입 또는 경력 3년 이상", (), 0),
        ("경력 3년 이상", (), 3),
        ("경력 5년 이상 (학력무관)", (), 5),
        ("경력 5년 이상 / 성별무관", (), 5),
        ("신입 제외 경력 3년 이상", (), 3),
        ("경력 3년 이상 신입 불가", (), 3),
        ("경력 5년 이상 (신입사원 지도)", (), 5),
        ("학력무관", (), None),
        ("관계없음", (), 0),
        ("경력 5년↑", (), 5),
        ("경력 3~5년", (), 3),
        ("경력 3년", (), 3),
        ("", (), None),
        ("경력 10년 이상", ("초급: 경력 3년 이상 / 중급: 경력 5년 이상 / 특급: 경력 10년 이상",), 3),
        ("", ("중급 경력 5년 이상", "특급(책임) 경력 10년 이상"), 5),
    ],
)
def test_required_years_uses_the_lowest_stated_level(experience, duties, expected):
    assert e.required_years(*posting(experience=experience, duties=duties)) == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("백엔드 3년차 개발자", 3),
        ("총 경력 4년 6개월", 4.5),
        ("경력 2년", 2),
        ("2021.03 ~ 2024.03 ㈜가나 백엔드 개발자 근무", 3),
        ("2021.03 ~ 2022.03 ㈜가나 근무, 2021.09 ~ 2022.09 ㈜다라 근무", 1.5),
        ("2023.03 ~ 2023.08 부트캠프 교육 과정 수료", None),
        ("SQL 보고서를 설계했다", None),
    ],
)
def test_candidate_years(text, expected):
    years = e.candidate_years([{"text": text}])
    assert years == pytest.approx(expected) if expected is not None else years is None


def test_three_year_backend_developer_does_not_get_mid_and_senior_only_postings():
    """중급 5년·특급 10년 이상만 모집하는 공고는 3년차에게 제안하지 않는다."""
    mid = posting(experience="경력 5년 이상")
    senior = posting(experience="경력 10년 이상")
    open_to_three = posting(experience="경력 3년 이상")
    entry = posting(experience="신입·경력")
    tiers = posting(experience="", duties=["초급 경력 3년 이상", "중급 경력 5년 이상", "특급 경력 10년 이상"])
    assert not e.allowed(*mid, 3)
    assert not e.allowed(*senior, 3)
    assert e.allowed(*open_to_three, 3)
    assert e.allowed(*entry, 3)
    assert e.allowed(*tiers, 3)  # the 초급 level is within reach
    assert not e.allowed(*tiers, 2)


def test_without_a_stated_career_length_only_clearly_junior_postings_pass():
    assert e.allowed(*posting(experience="경력무관"), None)
    assert e.allowed(*posting(experience="경력 1년 이상"), None)
    assert not e.allowed(*posting(experience="경력 5년 이상"), None)


def test_disability_only_postings_are_never_allowed():
    assert not e.allowed(*posting(title="[장애인] 개발자", experience="신입"), 10)


def with_documents(documents):
    item, role = posting()
    role["documents"] = documents
    return item, role


@pytest.mark.parametrize(
    "documents",
    [
        ["이력서, 자기소개서, 장애인증명서 사본"],
        ["입사지원서, 복지카드 사본 1부"],
        ["장애인등록증 사본, 주민등록등본"],
    ],
)
def test_required_disability_proof_documents_mark_a_disability_only_posting(documents):
    assert e.disability_only(*with_documents(documents))


@pytest.mark.parametrize(
    "documents",
    [
        ["이력서, 자기소개서"],
        ["우대사항 해당자는 장애인증명서 제출"],
        ["장애인 우대 시 증빙서류 제출 (장애인증명서)"],
        ["해당하는 경우 장애인증명서 사본"],
    ],
)
def test_optional_proof_documents_do_not_exclude(documents):
    assert not e.disability_only(*with_documents(documents))


def test_title_blocked_catches_a_queued_report_title():
    assert e.title_blocked("장애인 사무보조원 모집")
    assert not e.title_blocked("백엔드 개발자")
    assert not e.title_blocked(None)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": "장 애 인 전용 채용"},
        {"title": "장애인&nbsp;전용 채용"},
        {"requirements": ["<p>지원자격: 장애인</p>"]},
        {"requirements": ["장애인 제한경쟁 채용"]},
        {"requirements": ["장애인 전형이며 비장애인은 지원할 수 없습니다"]},
        {"title": "장애우 채용"},
    ],
)
def test_spaced_html_and_alternate_wordings_are_detected(kwargs):
    assert e.disability_only(*posting(**kwargs))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": "서비스 장애 대응 및 복구 담당 엔지니어"},
        {"requirements": ["장기 근속자 우대, 애견 동반 가능"]},
        {"requirements": ["장애인·비장애인 구분 없이 지원 가능"]},
    ],
)
def test_ordinary_wording_with_similar_words_is_kept(kwargs):
    assert not e.disability_only(*posting(**kwargs))


def mention(company="", **kw):
    item, role = posting(**kw)
    item["company"] = company
    return item, role


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": "장애인복지관 사회복지사"},
        {"requirements": ["장애인 우대"]},
        {"duties": ["보훈 및 장애인 의무고용 사업장"]},
        {"company": "㈜가나 장애인표준사업장"},
        {"requirements": ["장 애 인 우대"]},
        {"title": "안마사 모집"},
    ],
)
def test_strict_mode_drops_any_posting_that_mentions_disability(kwargs):
    assert e.mentions_disability(*mention(**kwargs))
    assert not e.allowed(*mention(**kwargs), 5)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"title": "서비스 장애 대응 및 복구 담당 백엔드 개발자"},
        {"duties": ["장애 발생 시 원인 분석과 장애 복구", "장애 모니터링 체계 구축"]},
        {"title": "백엔드 개발자", "requirements": ["경력 3년 이상"]},
    ],
)
def test_strict_mode_keeps_operational_incident_wording(kwargs):
    assert not e.mentions_disability(*mention(**kwargs))
    assert e.allowed(*mention(experience="경력 3년 이상", **{k: v for k, v in kwargs.items() if k != "requirements"}), 5)


def test_strict_mode_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(e, "STRICT_DISABILITY_WORDING", False)
    assert e.allowed(*mention(title="장애인복지관 사회복지사", experience="경력 3년 이상"), 5)


def test_a_queued_report_is_checked_with_the_full_rules():
    report = {"title": "사무지원 직원 채용", "role": "사무", "documents": ["이력서, 장애인증명서 사본"], "duties": [], "requirements": []}
    assert e.report_blocked(report)
    assert not e.report_blocked({**report, "documents": ["이력서, 자기소개서"]})


def test_angle_brackets_are_kept_and_only_html_tags_are_removed():
    assert e.disability_only(*posting(title="<장애인 전용> 사무보조 채용"))
    assert not e.disability_only(*posting(requirements=["<p>경력무관</p>"]))


@pytest.mark.parametrize("text", ["장애 인지 및 대응 경험 보유자", "장애 인시던트 대응 SRE"])
def test_incident_wording_with_a_space_is_not_disability(text):
    assert not e.mentions_disability(*mention(title=text))


@pytest.mark.parametrize("text", ["장애청년 인턴 모집", "헬스키퍼(안마사 자격증 소지자)"])
def test_more_strict_wordings(text):
    assert e.mentions_disability(*mention(title=text))


def test_a_year_is_not_read_as_years_of_experience():
    assert e.candidate_years([{"text": "2024년 차세대 시스템 구축에 참여"}]) is None
    assert e.candidate_years([{"text": "2023년 근무"}]) is None
    assert e.candidate_years([{"text": "백엔드 3년차 개발자"}]) == 3
