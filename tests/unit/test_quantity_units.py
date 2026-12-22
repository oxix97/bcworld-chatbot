"""메모 분할과 수치 근거 검증이 같은 단위를 읽는지 확인하는 단위 테스트(#158)."""

import re

import pytest

from review_chatbot.ai import splitter
from review_chatbot.ai.splitter import split_memo_text, validate_split_result
from review_chatbot.ai.titles import clean_title_target
from review_chatbot.policies.grounding import bindings, require_grounded_numbers

UNITS = re.fullmatch(r"\(\?:(.+)\)", splitter._UNIT).group(1).split("|")


@pytest.mark.parametrize("unit", UNITS)
def test_every_unit_read_by_splitter_passes_grounding(unit):
    """분할이 읽는 단위가 검증 단위 목록에서 빠지면 실패한다."""
    memo = f"신규 거래처 발굴 목표 20{unit} 대비 실제 13{unit}."
    case = validate_split_result(split_memo_text(memo), memo).cases[0]
    assert (case.goal, case.actual) == ("20", "13")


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
