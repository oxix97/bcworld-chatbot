import pytest

from review_chatbot.policies.grounding import require_grounded_numbers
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
