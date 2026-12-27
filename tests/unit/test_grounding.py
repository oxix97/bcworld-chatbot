import pytest

from review_chatbot.policies.grounding import (
    bindings,
    evaluator_voice,
    require_grounded_numbers,
    source_bindings,
)
from review_chatbot.policies.safety import validate

_SHORTFALL_FACTS = (
    "가상 하늘빛 우체국 안내 설명회 모집 목표가 40명이었는데 실제 참석자는 28명이었습니다. "
    "행사 일주일 전에만 공지를 올려 일정 조율이 어려웠습니다."
)


@pytest.mark.parametrize(
    "draft",
    [
        "모집 목표 40명 대비 실제 28명으로 70%를 달성했습니다.",
        "목표 40명 중 28명(달성률 70%)이 참석했습니다.",
        "달성률 70.0%로 목표에 미치지 못했습니다.",
        "달성률 70퍼센트를 기록했습니다.",
        "달성률 70 %를 기록했습니다.",
        "달성률 ７０％를 기록했습니다.",
    ],
)
def test_shortfall_draft_with_derived_percentage_raises_value_error(draft):
    with pytest.raises(ValueError):
        require_grounded_numbers(draft, _SHORTFALL_FACTS)
    with pytest.raises(ValueError):
        validate(draft, _SHORTFALL_FACTS)


def test_derived_percentage_rejected_even_when_actual_number_matches_or_unit_is_percent():
    headcount_facts = "가상 교육 모집 목표 100명 중 실제 70명이 참석했습니다."
    with pytest.raises(ValueError):
        require_grounded_numbers("70%를 달성했습니다.", headcount_facts)
    with pytest.raises(ValueError):
        validate("70%를 달성했습니다.", headcount_facts)

    percent_facts = "가상 목표 95.5% 대비 실제 82.3%를 기록했습니다."
    require_grounded_numbers("목표 95.5% 대비 실제 82.3%였습니다.", percent_facts)
    validate("목표 95.5% 대비 실제 82.3%였습니다.", percent_facts)
    with pytest.raises(ValueError):
        require_grounded_numbers("달성률 86.2%였습니다.", percent_facts)
    with pytest.raises(ValueError):
        validate("달성률 86.2%였습니다.", percent_facts)


def test_explicitly_stated_percentage_in_facts_remains_allowed():
    facts = "가상 응답률 70%를 확인했습니다."
    require_grounded_numbers("응답률 70%를 확인했습니다.", facts)
    validate("응답률 70%를 확인했습니다.", facts)


def test_evaluator_voice_reads_evaluator_first_person_as_named_evaluator():
    """하향 평가의 '제가'·'저는'을 '평가자는'으로 읽고, 피평가자 주어와 낱말 안의 글자는 바꾸지 않는다(#139)."""
    assert evaluator_voice("- 반품 처리: 제가 반품 3건을 처리했습니다.") == (
        "- 반품 처리: 평가자는 반품 3건을 처리했습니다."
    )
    assert evaluator_voice("저는 고객 2명에게 안내했습니다.") == "평가자는 고객 2명에게 안내했습니다."
    unchanged = "피평가자가 반품 3건을 처리했습니다. 그저는 아닙니다."
    assert evaluator_voice(unchanged) == unchanged


def test_downward_validate_grounds_evaluator_numbers_only_in_evaluator_sentences():
    """하향 평가는 평가자가 입력한 수치를 '평가자는 ~' 문장의 근거로 인정하되, 피평가자 문장으로 옮기거나
    입력에 없는 수치·기간을 쓰면 계속 거절한다. 셀프 평가 검증은 그대로다(#139)."""
    facts = "피평가자가 반품 목록을 대조했습니다. 제가 반품 3건을 처리했습니다."
    validate("평가자는 반품 3건을 처리했습니다.", facts, downward=True)
    validate("평가자는 고객 2명에게 반품 3건을 안내했습니다.", "저는 고객 2명에게 반품 3건을 안내했습니다.", downward=True)
    for bad, source in (
        ("피평가자는 반품 3건을 처리했습니다.", facts),
        ("평가자는 반품 4건을 처리했습니다.", facts),
        ("평가자는 3월에 반품 3건을 처리했습니다.", facts),
        ("평가자는 반품 3건을 처리했습니다.", "피평가자가 반품 3건을 처리했습니다."),
    ):
        with pytest.raises(ValueError, match="수치의 항목과 기간"):
            validate(bad, source, downward=True)
    with pytest.raises(ValueError, match="수치의 항목과 기간"):
        validate("평가자는 반품 3건을 처리했습니다.", facts)


_JOINED = "제가 3월 신청서 40건을 점검해 누락 5건을 찾았습니다."


@pytest.mark.parametrize("draft", ["3월 신청서 40건을 점검했습니다. 누락 5건을 찾았습니다.", _JOINED])
def test_joined_source_grounds_split_draft(draft):
    require_grounded_numbers(draft, _JOINED)


@pytest.mark.parametrize(
    "draft",
    [
        "신청서 5건을 점검했습니다.",
        "누락 40건을 찾았습니다.",
        "오류 5건을 찾았습니다.",
        "누락 6건을 찾았습니다.",
        "4월 누락 5건을 찾았습니다.",
    ],
)
def test_joined_source_rejects_other_numbers(draft):
    with pytest.raises(ValueError):
        require_grounded_numbers(draft, _JOINED)


def test_purpose_word_does_not_split_source():
    text = "개선을 위해 5건을 모았습니다."
    assert source_bindings(text) == bindings(text)


@pytest.mark.parametrize(
    ("previous", "correction"),
    [
        ("3월 누락 5건을 찾았습니다. 4월 누락 5건을 찾았습니다.", "3월 누락 3건으로 정정합니다."),
        ("4월 신청서를 점검해 누락 5건을 찾았습니다.", "3월 누락 3건으로 정정합니다."),
    ],
)
def test_correction_does_not_spread_to_another_period(previous, correction):
    with pytest.raises(ValueError):
        require_grounded_numbers(
            "4월 누락 3건을 찾았습니다.",
            f"{previous} {correction}",
            previous=previous,
            correction=correction,
        )


def test_correction_with_period_reaches_joined_source():
    previous = _JOINED
    require_grounded_numbers(
        "누락 3건을 찾았습니다.",
        previous,
        previous=previous,
        correction="3월 누락 3건으로 정정합니다.",
    )


def test_correction_of_noun_ending_like_connective_still_works():
    previous = "재해 5건을 정리했습니다."
    require_grounded_numbers(
        "재해 3건을 정리했습니다.",
        previous,
        previous=previous,
        correction="재해 3건으로 정정합니다.",
    )
