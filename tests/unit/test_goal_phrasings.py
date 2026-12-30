"""같은 뜻의 목표 표현 160가지에서 목표값이 말없이 비거나 틀리지 않는지 봅니다. 사례는 모두 가상입니다(#306).

새 표현을 만나면 읽는 규칙을 늘리지 않고 여기에 더합니다."""

from decimal import Decimal
from itertools import product

import pytest

from review_chatbot.ai.goal_reading import checked_goal, confirmed, read_goal
from review_chatbot.ai.schemas import GoalDraft
from review_chatbot.policies.ai_grounding import quantities
from review_chatbot.policies.questions import compare

# (값, 단위, 같은 뜻의 표현)
AMOUNTS = [
    ("2", "시간", ("2시간", "2 시간", "두 시간", "두시간", "２시간")),
    ("3", "일", ("3일", "사흘", "삼 일")),
    ("30", "건", ("30건", "서른 건", "삼십 건")),
    ("1.5", "시간", ("1.5시간", "한 시간 반", "1시간 30분")),
    ("12000", "만원", ("12,000만원", "1억 2천만원", "1.2억원")),
    ("5", "%", ("5%", "5퍼센트", "5 프로")),
]
# 낮을수록 좋다는 표현과 그 뜻
LOW = {
    " 이하": "이하", " 이내": "이하", " 미만": "미만", "을 넘지 않기": "이하", " 보다 적게": "미만",
    " 안쪽으로": "이하", " 까지만": "이하", " 이하로 줄이기": "이하",
}  # fmt: skip
WRITTEN = (" 이하", " 이내", " 미만", " 이하로 줄이기")
CASES = [
    (value, unit, form, low)
    for (value, unit, forms), low in product(AMOUNTS, LOW)
    for form in forms
]
every_phrase = pytest.mark.parametrize("value, unit, form, low", CASES)


def line_of(form, low):
    return f"업무 처리: {form}{low}"


def answer(value, unit, direction, quote, **cells):
    empty = {"number": 1, "name": "업무 처리", "baseline": "", "kind": "도달할 값", "due": ""}
    return GoalDraft(
        **{**empty, "target": value, "unit": unit, "direction": direction, "quote": quote, **cells}
    )


def amount(value, unit):
    """풀어 쓴 같은 양(12,000만원 = 1억 2천만원)은 같은 값입니다."""
    [q] = quantities(value + unit)
    return q.value, q.unit


def is_right(goal, value, unit):
    return bool(goal.target) and amount(goal.target, goal.unit) == amount(value, unit)


def test_there_are_160_phrases():
    assert len({line_of(form, low) for _, _, form, low in CASES}) == 160


@every_phrase
def test_right_answer_is_never_dropped_silently(value, unit, form, low):
    # AI가 표현을 끝까지 옮겼든 수와 단위만 잘라 옮겼든 같다
    for quote in (form + low, form):
        g = checked_goal(answer(value, unit, LOW[low], quote), line_of(form, low))
        assert is_right(g, value, unit) and g.direction == LOW[low]


@every_phrase
def test_wrong_answer_asks(value, unit, form, low):
    tripled = str(Decimal(value) * 3)
    for quote in (form + low, form):
        g = checked_goal(answer(tripled, unit, LOW[low], quote), line_of(form, low))
        assert g.guessed or is_right(g, value, unit)


@every_phrase
def test_opposite_direction_asks(value, unit, form, low):
    """AI가 방향을 거꾸로 답하면 그 방향을 보여 주더라도 늘 묻는다."""
    for wrong in {"이상", "초과", "이하", "미만"} - {LOW[low]}:
        g = checked_goal(answer(value, unit, wrong, form + low), line_of(form, low))
        assert g.guessed and g.direction == wrong
    # AI가 비웠으면 원문에 적은 방향이다
    if low in WRITTEN:
        assert checked_goal(answer(value, unit, "", form + low), line_of(form, low)).direction == LOW[low]


# 숫자도 방향 말도 없어 AI 없이는 수치 없는 목표로 보이는 표현입니다. 화면은 AI 없이 읽었다고만 알립니다.
UNSEEN = {
    line_of(form, low)
    for form in ("삼 일", "삼십 건", "한 시간 반")
    for low in ("을 넘지 않기", " 보다 적게", " 안쪽으로", " 까지만")
}


def test_rules_alone_never_reverse_silently():
    silent = set()
    for value, unit, form, low in CASES:
        g = read_goal(line_of(form, low))
        read = is_right(g, value, unit) or (g.target, g.unit) == ("5", "프로")
        if not (g.guessed or (read and g.direction == LOW[low])):
            silent.add(g.text)
    assert silent == UNSEEN


# 답이 비었을 때


@pytest.mark.parametrize("line, asked", [
    ("신입 교육 참여 40명", True), ("처리 시간을 삼 일 이내로", True), ("상반기 12건, 하반기 20건 점검", True),
    ("고객 응대 품질 높이기", False), ("12월까지 매뉴얼 정비", False), ("12월 31일 이내 매뉴얼 정비", False),
    # 방향 말이 아니라 일의 이름이다
    ("초과 근무 줄이기", False), ("설비 이상 징후 점검표 만들기", False),
])  # fmt: skip
def test_missing_answer_asks(line, asked):
    g = checked_goal(answer("", "", "", ""), line)
    assert (g.target, g.guessed) == ("", asked)


# 판정


def outcomes(goal):
    """확인을 마친 목표를 목표값의 절반, 같은 값, 두 배의 실적과 견준 결과입니다."""
    target = Decimal(goal.target.replace(",", ""))
    return [
        compare(goal.target, f"{target * times:f}", goal.unit, goal.direction)
        for times in (Decimal("0.5"), 1, 2)
    ]


@every_phrase
def test_same_meaning_same_outcome(value, unit, form, low):
    g = checked_goal(answer(value, unit, LOW[low], form + low), line_of(form, low))
    assert outcomes(g) == ["이룸", "이룸" if LOW[low] == "이하" else "미달", "미달"]


@pytest.mark.parametrize("value, unit, form", [
    (value, unit, form) for value, unit, forms in AMOUNTS for form in forms
])  # fmt: skip
def test_opposite_word_flips_the_outcome(value, unit, form):
    goals = [
        checked_goal(answer(value, unit, word, f"{form} {word}"), line_of(form, f" {word}"))
        for word in ("이하", "이상")
    ]
    assert [outcomes(g) for g in goals] == [["이룸", "이룸", "미달"], ["미달", "이룸", "이룸"]]


# 표현을 원문과 견주기


@pytest.mark.parametrize("quote", ["네 시간 이하", "", " ", "두 시간 이상"])
def test_quote_must_be_in_the_line(quote):
    g = checked_goal(answer("2", "시간", "이하", quote), "월 마감 두 시간 이하")
    assert (g.target, g.unit, g.guessed) == ("", "", True)


@pytest.mark.parametrize("value", ["많이", "약 2", "2~3", "두 시간 반"])
def test_answer_must_be_a_number(value):
    g = checked_goal(answer(value, "시간", "이하", "두 시간 이하"), "월 마감 두 시간 이하")
    assert (g.target, g.guessed) == ("", True)


@pytest.mark.parametrize("line, value, unit, quotes", [
    ("월 마감 두 시간 반 이하", "2", "시간", ("두 시간 반 이하", "두 시간", "시간 반 이하")),
    ("월 마감 2시간 반 이하", "2", "시간", ("2시간 반 이하", "2시간")),
    ("월 마감 두시간반 이하", "2", "시간", ("두시간반 이하", "두시간")),
    ("월 마감 1시간 30분 이하", "30", "분", ("1시간 30분 이하", "30분 이하")),
    ("월 마감 1시간 30분 이하", "1", "시간", ("1시간",)),
    ("월 마감 한 시간 30분 이하", "30", "분", ("30분 이하",)),
    ("월 마감 1시간 삼십 분 이하", "1", "시간", ("1시간", "1시간 삼십 분 이하")),
    ("신청서 백 스무 건 이하", "20", "건", ("스무 건 이하", "백 스무 건 이하")),
    ("신청서 스물 두 건 이하", "2", "건", ("두 건 이하",)),
    ("비용 1억 이천만원 이하", "1", "억원", ("1억", "1억 이천만원 이하")),
    ("비용 1억 2천 5백만원 이하", "105,002,000", "원", ("1억 2천 5백만원 이하",)),
])  # fmt: skip
def test_half_is_never_lost(line, value, unit, quotes):
    """앱과 AI가 똑같이 일부만 읽어도 확인을 요청합니다."""
    for quote in quotes:
        assert confirmed(value, unit, quote, line) is False
        assert checked_goal(answer(value, unit, "이하", quote), line).guessed
    g = read_goal(line)
    assert (g.target, g.guessed) == ("", True)


@pytest.mark.parametrize("value, unit, quote, source, expected", [
    ("2.5", "시간", "2.5시간", "월 마감을 2.5시간에 끝냄", True),
    ("2.5", "시간", "두 시간 반", "월 마감을 두 시간 반에 끝냄", False),
    ("2", "시간", "두 시간", "월 마감을 두 시간 반에 끝냄", False),
    ("2", "시간", "두 시간", "월 마감을 두 시간에 끝냄", True),
    ("43", "명", "43명", "교육에 43명만 참여", True),
    ("2", "시간", "2시간", "교육 12시간 진행", False),
    ("3", "로트", "3로트", "재고 3로트 정리", True),
    ("3", "건", "3로트", "재고 3로트 정리", False),
    ("5", "%", "5 프로", "오류를 5 프로 줄임", False),
    ("30", "건", "30여 건", "신청서 30여 건 처리", False),
    ("30", "분", "30분", "처리 시간 30분 걸림", True),
    ("3", "일", "3일", "3일 만에 처리", True),
    ("12", "건", "12건", "반품 12건 반려", True),
    # 같은 표현이 두 번 나오고 한쪽만 온전하면 어느 쪽인지 모른다
    ("2", "시간", "2시간", "기존 2시간 반에서 2시간으로 줄임", False),
    ("2", "시간", "3시간", "월 마감을 2시간에 끝냄", None),
    ("많이", "시간", "2시간", "월 마감을 2시간에 끝냄", None),
])  # fmt: skip
def test_app_checks_the_expression(value, unit, quote, source, expected):
    assert confirmed(value, unit, quote, source) is expected


def test_answer_that_differs_from_the_word_in_the_quote_is_asked():
    """AI의 방향을 보여 주고 묻는다. AI의 답이 없으면 원문의 말을 따른다."""
    for answered, shown in (("이상", "이상"), ("", "이하")):
        g = checked_goal(answer("2", "시간", answered, "두 시간 이하"), "월 마감 두 시간 이하")
        assert (g.target, g.direction, g.guessed) == ("2", shown, bool(answered))
        # 표현에서 방향 말을 빠뜨렸어도 원문의 말과 견준다
        g = checked_goal(answer("2", "시간", answered, "두 시간"), "월 마감 두 시간 이하")
        assert (g.direction, g.guessed) == (shown, bool(answered))
        # 앱이 못 읽은 수여도 같다
        g = checked_goal(answer("3", "일", answered, "삼 일 이내"), "문의 답변 삼 일 이내")
        assert (g.target, g.unit, g.direction, g.guessed) == ("3", "일", shown, True)


def test_answer_the_app_reads_the_same_is_not_asked():
    for quote in ("두 시간 이하", "두 시간", "월 마감 두 시간 이하"):
        g = checked_goal(answer("2", "시간", "이하", quote), "월 마감 두 시간 이하")
        assert (g.target, g.unit, g.direction, g.guessed) == ("2", "시간", "이하", False)


def test_unit_the_app_does_not_know_is_kept():
    g = checked_goal(answer("5", "로트", "이상", "5로트 이상"), "재고 5로트 이상")
    assert (g.target, g.unit, g.direction) == ("5", "로트", "이상")
    g = checked_goal(answer("3", "영업일", "이하", "3영업일 이내"), "서류 검토 3영업일 이내")
    assert (g.target, g.unit, g.direction, g.guessed) == ("3", "영업일", "이하", False)


@pytest.mark.parametrize("line, baseline, kept, asked", [
    ("월 마감 3시간에서 2시간 이하로 단축", "3", "3", False),
    ("월 마감 세 시간 반에서 2시간 이하로 단축", "3.5", "", True),
    ("월 마감 세 시간 반에서 2시간 이하로 단축", "3", "", True),
    ("월 마감 2시간 이하로 단축", "4", "", True),
])  # fmt: skip
def test_dropped_baseline_is_asked(line, baseline, kept, asked):
    g = checked_goal(answer("2", "시간", "이하", "2시간 이하로", baseline=baseline), line)
    assert (g.baseline, g.target, g.guessed) == (kept, "2", asked)
