"""메모 분할·대화 입력·제목·수치 근거 검증이 같은 단위를 읽는지 확인하는 단위 테스트(#158·#160)."""

import re

import pytest

from review_chatbot.ai import mock, splitter, titles
from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.splitter import split_memo_text, validate_split_result
from review_chatbot.ai.titles import clean_title_target
from review_chatbot.domain.models import Experience
from review_chatbot.policies import grounding, shortfall
from review_chatbot.policies.grounding import bindings, require_grounded_numbers
from review_chatbot.policies.questions import achievement_rate

UNITS = (
    "퍼센트", "%p", "%", "만원", "억원", "시간", "개월", "원", "건",
    "분", "초", "명", "회", "개", "일", "곳", "권", "주",
)
SENTENCES = (
    "설비 운영 목표 20{unit} 대비 실제 13{unit}.",
    "설비 운영 목표는 20{unit}이었는데 실제 운영은 13{unit}이었습니다.",
)


def test_four_readers_share_one_unit_list():
    assert set(grounding.UNITS) == set(UNITS)
    for pattern in (
        grounding._NUMBER.pattern,
        titles.NUM_OR_PERIOD.pattern,
        splitter._QTY,
        mock._QTY_RE,
    ):
        assert grounding.UNIT_PATTERN in pattern
    assert re.compile(grounding.UNIT_PATTERN).groups == 0


@pytest.mark.parametrize("sentence", SENTENCES)
@pytest.mark.parametrize("unit", UNITS)
def test_every_unit_is_split_and_grounded(unit, sentence):
    """분할이 읽는 단위가 잘리거나 검증에서 거절되면 실패한다."""
    memo = sentence.format(unit=unit)
    case = validate_split_result(split_memo_text(memo), memo).cases[0]
    assert (case.goal, case.actual, case.unit) == ("20", "13", unit)


@pytest.mark.parametrize("sentence", SENTENCES)
def test_percent_word_is_kept_in_case_and_written_as_sign_in_draft(sentence):
    """사례 단위는 원문 그대로 '퍼센트', 계산과 초안은 '%'입니다."""
    memo = sentence.format(unit="퍼센트")
    case = split_memo_text(memo).cases[0]
    x = Experience(
        source_quote=memo,
        situation=case.situation,
        goal=case.goal,
        actual=case.actual,
        unit=case.unit,
    )
    rate = achievement_rate(x)
    assert (rate["unit"], rate["rate"], rate["shortfall"]) == ("%", 65.0, True)
    text = shortfall.goal_actual_sentence(x)
    assert "목표 20% 대비 실적은 13%" in text
    assert {v for v, _, _ in bindings(text)[0]} == {v for v, _, _ in bindings(memo)[0]}


def _units_read(text):
    """네 곳이 첫 수치에서 읽은 단위입니다."""
    return [
        grounding.unit(grounding.token(grounding._NUMBER.search(text).group())),
        grounding.unit(grounding.token(titles.NUM_OR_PERIOD.search(text).group())),
        re.search(splitter._QTY, text)[2] or "",
        re.search(mock._QTY_RE, text)[2] or "",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "20 초과", "13 초반", "20 초안", "20초과", "13초반", "20초안",
        "20 초급 과정", "13 초대장", "20 초기", "20 초등 과정", "13 초보 과정",
    ],
)
def test_second_unit_does_not_take_first_letter_of_other_words(text):
    assert _units_read(text) == ["", "", "", ""]


@pytest.mark.parametrize(
    ("text", "unit"),
    [
        ("20초보다", "초"),
        ("13초대", "초"),
        ("20초기준", "초"),
        ("20초", "초"),
        ("20초였는데", "초"),
        ("20개 월간 점검", "개"),
    ],
)
def test_unit_followed_by_other_words(text, unit):
    assert _units_read(text) == [unit] * 4


@pytest.mark.parametrize("field, word", [("goal", "목표를"), ("actual", "실적을")])
@pytest.mark.parametrize("unit", ["개월", "초", "퍼센트"])
def test_chat_correction_reads_whole_unit(unit, field, word):
    x = Experience(goal="20", actual="13")
    MockAIClient().extract_evidence(x, f"{word} 17{unit}로 정정합니다.")
    assert (getattr(x, field), x.unit) == ("17", unit)


@pytest.mark.parametrize("unit", ["곳", "권", "주"])
def test_split_result_with_number_or_unit_not_in_source_is_rejected(unit):
    memo = f"신규 거래처 발굴 목표 20{unit} 대비 실제 13{unit}."
    result = split_memo_text(memo)
    assert validate_split_result(result, memo).cases[0].unit == unit
    for change in ({"actual": "14"}, {"unit": "건"}):
        case = result.cases[0].model_copy(update=change)
        with pytest.raises(ValueError, match="수치의 항목과 기간"):
            validate_split_result(result.model_copy(update={"cases": [case]}), memo)


def test_draft_cannot_swap_counting_unit():
    source = "가상 매뉴얼 5권을 만들었습니다."
    require_grounded_numbers(source, source)
    for draft in ("가상 매뉴얼 5곳을 만들었습니다.", "가상 매뉴얼 6권을 만들었습니다."):
        with pytest.raises(ValueError, match="수치의 항목과 기간"):
            require_grounded_numbers(draft, source)


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("가상 과제 20 주요 항목", "20"),
        ("가상 가게 5주문", "5"),
        ("가상 공방 10주년 행사", "10"),
        ("가상 과정 4주간 운영", "4주"),
    ],
)
def test_week_unit_does_not_take_first_letter_of_other_words(text, number):
    values, _ = bindings(text)
    assert {value for value, _, _ in values} == {number}


@pytest.mark.parametrize("unit", ["곳", "권", "주"])
def test_title_target_drops_unit_with_its_number(unit):
    assert clean_title_target(f"거래처 20{unit} 방문") == "거래처 방문"
