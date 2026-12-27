"""같은 단위 수치가 둘인 업무의 숫자 정정(#96).

Mock 정정 처리가 정정 문장이 가리킨 수치만 바꾸는지, 근거 대조가 'A이 아니라 B' 정정의
B를 A와 같은 항목으로 허용하는지 확인합니다. 업무 문구는 PST-01 가상 메모의 업무입니다.
"""

import pytest

from review_chatbot.ai.mock import (
    AMBIGUOUS_COUNT_MESSAGE,
    MONEY_UNIT_MESSAGE,
    MockAIClient,
)
from review_chatbot.domain.models import STAGES, Experience, P
from review_chatbot.policies.grounding import require_grounded_numbers
from review_chatbot.services.review import ReviewService

ACTION = "신청서와 증빙 40건을 대조"
RESULT = "누락 3건을 사전에 찾음"
PREVIOUS = f"증빙 목록 대조\n{ACTION}\n{RESULT}"


def corrected(text, action=ACTION, result=RESULT):
    x = Experience(situation="증빙 목록 대조", action=action, result=result)
    return MockAIClient().extract_evidence(x, text)


@pytest.mark.parametrize(
    ("text", "action", "result"),
    [
        ("누락 3건이 아니라 4건으로 정정합니다.", ACTION, "누락 4건을 사전에 찾음"),
        ("3건이 아니라 4건으로 정정합니다.", ACTION, "누락 4건을 사전에 찾음"),
        ("누락 4건으로 정정합니다.", ACTION, "누락 4건을 사전에 찾음"),
        ("40건이 아니라 50건으로 정정합니다.", "신청서와 증빙 50건을 대조", RESULT),
    ],
)
def test_mock_correction_changes_only_the_target_count(text, action, result):
    x = corrected(text)
    assert (x.action, x.result, x.conflict) == (action, result, False)


def test_mock_ambiguous_count_correction_is_rejected_with_guidance():
    with pytest.raises(ValueError) as error:
        corrected("4건으로 정정합니다.")
    assert str(error.value) == AMBIGUOUS_COUNT_MESSAGE.format(unit="건")
    assert "○건이 아니라 △건으로 정정합니다." in str(error.value)


@pytest.mark.parametrize(
    "text", ["3건으로 정정합니다.", "2건이 아니라 3건으로 정정합니다.", "누락 3건으로 정정합니다."]
)
def test_mock_single_count_correction_keeps_previous_behavior(text):
    x = corrected(text, action="수리 접수 대장과 부품 기록을 대조", result="누락 2건을 찾음")
    assert (x.action, x.result) == ("수리 접수 대장과 부품 기록을 대조", "누락 3건을 찾음")


def test_mock_correction_does_not_touch_longer_number_with_same_digits():
    x = corrected("3건이 아니라 4건으로 정정합니다.", action="접수 대장 13건을 대조")
    assert (x.action, x.result) == ("접수 대장 13건을 대조", "누락 4건을 사전에 찾음")


@pytest.mark.parametrize(
    ("correction", "text"),
    [
        ("40건이 아니라 50건으로 정정합니다.", "신청서와 증빙 50건을 대조"),
        ("3건이 아니라 4건으로 정정합니다.", "누락 4건을 사전에 찾음"),
    ],
)
def test_grounding_allows_named_replacement_under_previous_label(correction, text):
    source = f"{PREVIOUS}\n{correction}"
    require_grounded_numbers(text, source, previous=PREVIOUS, correction=correction)
    with pytest.raises(ValueError):
        require_grounded_numbers(text, PREVIOUS, previous=PREVIOUS)


@pytest.mark.parametrize(
    ("correction", "text"),
    [
        # 정정 대상이 아닌 40건까지 4건으로 바꾼 문안(수정 전 Mock 동작)은 계속 거절합니다.
        ("누락 3건이 아니라 4건으로 정정합니다.", "신청서와 증빙 4건을 대조"),
        # 근거에 없는 값(7건)을 고친다고 해도 새 값(50건)을 허용하지 않습니다.
        ("7건이 아니라 50건으로 정정합니다.", "신청서와 증빙 50건을 대조"),
        # 단위가 다르면 허용하지 않습니다.
        ("40건이 아니라 50명으로 정정합니다.", "신청서와 증빙 50명을 대조"),
    ],
)
def test_grounding_still_rejects_counts_the_correction_did_not_name(correction, text):
    source = f"{PREVIOUS}\n{correction}"
    with pytest.raises(ValueError):
        require_grounded_numbers(text, source, previous=PREVIOUS, correction=correction)


# 항목 이름을 줄여 쓴 정정(#209). 모두 지어낸 가상 사례입니다.
A = "제가 가상 신청서 누락 5건을 정리했습니다."


def talked(*texts, stage=""):
    s = ReviewService()
    if stage:
        s.run(P[0], "role", "직책자")
        s.run(P[0], "stage", stage)
    for text in texts:
        s.run(P[0], text=text)
    return s


def experience(s):
    return s.r.experiences[s.r.entries[P[0]].source]


@pytest.mark.parametrize(
    "correction",
    [
        "누락 3건으로 정정합니다.",
        "누락은 3건으로 정정합니다.",
        "누락 건수를 3건으로 정정합니다.",
        "누락 3건으로 수정해 주세요.",
        "누락 3건으로 변경합니다.",
        "누락 3건으로 바꿔 주세요.",
        "누락 3건으로 고쳐 주세요.",
        "3건으로 변경합니다.",
        "5건이 아니라 3건입니다.",
    ],
)
def test_shortened_item_name_is_corrected(correction):
    x = experience(talked(A, correction))
    assert x.action == "가상 신청서 누락 3건을 정리했습니다."
    assert "5건" not in x.facts


@pytest.mark.parametrize(
    ("first", "correction"),
    [
        (A, "오류 3건으로 정정합니다."),
        (A, "락 3건으로 정정합니다."),
        (A, "누락 3건, 오류 2건으로 정정합니다."),
        (A, "오류, 3건으로 정정합니다."),
        ("제가 3월 신청서 누락 5건을 정리했습니다.", "4월 누락 3건으로 정정합니다."),
        ("제가 3월 신청서 누락 5건을 정리했습니다.", "4월 3건으로 정정합니다."),
        (
            "제가 신청서 누락 4건을 정리했습니다. 계약서 누락 5건을 찾았습니다.",
            "누락 3건으로 정정합니다.",
        ),
    ],
)
def test_correction_that_does_not_match_is_rejected(first, correction):
    s = talked(first)
    before = experience(s).model_copy(deep=True)
    with pytest.raises(ValueError):
        s.run(P[0], text=correction)
    x = experience(s)
    assert (x.action, x.result) == (before.action, before.result)


def test_shortened_name_with_the_same_period_is_corrected():
    s = talked("제가 3월 신청서 누락 5건을 정리했습니다.", "3월 누락 3건으로 정정합니다.")
    assert experience(s).action == "3월 신청서 누락 3건을 정리했습니다."


def test_only_the_named_count_among_several_is_corrected():
    first = "제가 가상 신청서 오류 4건을 정리했습니다. 가상 계약서 누락 5건을 찾았습니다."
    s = talked(first)
    action = experience(s).action
    s.run(P[0], text="누락 3건으로 정정합니다.")
    x = experience(s)
    assert (x.action, x.result) == (action, "가상 계약서 누락 3건을 찾았습니다.")


def test_same_value_of_another_item_in_situation_is_kept():
    first = "가상 신청서 반려가 5건 있었습니다. 제가 확인표 5건을 만들었습니다."
    x = experience(talked(first, "확인표 3건으로 정정합니다."))
    assert x.situation == "가상 신청서 반려가 5건 있었습니다."
    assert x.action == "확인표 3건을 만들었습니다."


def test_task_count_of_the_same_item_is_corrected():
    first = "제가 신청서 누락 5건을 담당했습니다. 제가 신청서 누락 5건을 정리했습니다."
    x = experience(talked(first, "누락 3건으로 정정합니다."))
    assert x.task == "신청서 누락 3건을 담당했습니다."


def test_first_downward_review_takes_shortened_name():
    s = talked(
        "피평가자가 가상 신청서 누락 5건을 정리했습니다.",
        "누락 3건으로 정정합니다.",
        stage=STAGES[1],
    )
    assert "피평가자는 가상 신청서 누락 3건을 정리했습니다." in s.r.entries[P[0]].body


def test_shortened_name_without_correction_is_still_rejected():
    with pytest.raises(ValueError):
        require_grounded_numbers("누락 5건", "신청서 누락 5건")


# 건·시간·분이 아닌 단위와 쉼표·소수점 수치의 정정(#213). 모두 지어낸 가상 사례입니다.
B = "제가 가상 신청서를 점검했습니다. "


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("5일로", "3일로"),
        ("5명으로", "3명으로"),
        ("5회로", "3회로"),
        ("50%로", "30%로"),
        ("50만원으로", "30만원으로"),
        ("5개로", "3개로"),
        ("5,000원으로", "3,000원으로"),
        ("1,500건으로", "1,300건으로"),
        ("2.5시간으로", "1.5시간으로"),
        ("5주로", "3주로"),
    ],
)
def test_every_unit_can_be_corrected(before, after):
    x = experience(talked(f"{B}처리 값이 {before} 줄었습니다.", f"처리 값 {after} 정정합니다."))
    assert x.result == f"처리 값이 {after} 줄었습니다."


@pytest.mark.parametrize(
    "correction",
    ["5일이 아니라 3일입니다.", "처리 시간 3일로 변경합니다.", "처리 시간 3일로 바꿔 주세요."],
)
def test_correction_wording(correction):
    x = experience(talked(f"{B}처리 시간이 5일로 줄었습니다.", correction))
    assert x.result == "처리 시간이 3일로 줄었습니다."


@pytest.mark.parametrize(
    "text",
    [
        "제가 양식 3개를 수정했습니다.",
        "결재 단계를 3개로 변경했습니다.",
        "양식 3개를 바꿔 문의가 줄었습니다.",
    ],
)
def test_work_sentence_is_not_a_correction(text):
    x = experience(talked("제가 가상 신청서 5개를 정리했습니다.", text))
    assert "가상 신청서 5개를 정리했습니다" in x.action


def test_longer_unit_with_the_same_digits_is_kept():
    first = "제가 신청서 5개월치를 정리했습니다. 신청서 5개를 고쳤습니다."
    x = experience(talked(first, "5개가 아니라 3개입니다."))
    assert x.action == "신청서 5개월치를 정리했습니다."
    assert x.result == "신청서 3개를 고쳤습니다."


def test_same_unit_of_another_item_is_rejected():
    s = talked("제가 가상 신청서 5개를 정리했습니다.")
    before = experience(s).action
    with pytest.raises(ValueError):
        s.run(P[0], text="양식 3개로 정정합니다.")
    assert experience(s).action == before


def test_ambiguous_days_are_rejected_then_named_value_is_corrected():
    s = talked("제가 가상 신청서를 점검해 처리 시간을 5일에서 4일로 줄였습니다.")
    with pytest.raises(ValueError) as error:
        s.run(P[0], text="처리 시간 3일로 정정합니다.")
    assert "‘○일이 아니라 △일로 정정합니다.’" in str(error.value)
    s.run(P[0], text="4일이 아니라 3일입니다.")
    assert experience(s).result == "처리 시간을 5일에서 3일로 줄였습니다."


@pytest.mark.parametrize(
    ("unit", "guide"),
    [
        ("개", "‘○개가 아니라 △개로 정정합니다.’"),
        ("%", "‘○%가 아니라 △%로 정정합니다.’"),
        ("건", "‘○건이 아니라 △건으로 정정합니다.’"),
    ],
)
def test_ambiguous_guidance_uses_matching_particles(unit, guide):
    with pytest.raises(ValueError) as error:
        corrected(f"3{unit}로 정정합니다.", action=f"5{unit}를 4{unit}로 줄임", result="")
    assert guide in str(error.value)


def test_part_of_a_comma_number_is_not_replaced():
    s = talked("제가 가상 안내문 1,500건을 배포했습니다.")
    before = experience(s).action
    with pytest.raises(ValueError):
        s.run(P[0], text="500건이 아니라 300건입니다.")
    assert experience(s).action == before


def test_comma_number_is_corrected_in_situation_too():
    found = "제가 가상 신청서 40건을 점검해 누락 5건을 찾았습니다."
    x = experience(talked("누락 5건이 발견됐습니다.", found, "누락 1,300건으로 정정합니다."))
    assert "누락 1,300건" in x.result
    assert "누락 1,300건" in x.situation


@pytest.mark.parametrize(
    "text",
    [
        "누락 1,50건으로 정정합니다.",
        "누락 3,5건으로 바꿔 주세요.",
        "누락 1.2.5건으로 정정합니다.",
        "3건이 아니라 1,50건으로 정정합니다.",
    ],
)
def test_unreadable_count_is_rejected(text):
    s = talked(A)
    before = experience(s).action
    with pytest.raises(ValueError) as error:
        s.run(P[0], text=text)
    assert str(error.value) == (
        "정정할 수치를 읽지 못했습니다. ‘3건으로 정정합니다.’처럼 다시 적어 주세요."
    )
    assert experience(s).action == before


# 이슈 #218: 금액 단위가 달라 바꾸지 못한 정정은 말없이 넘기지 않습니다.
@pytest.mark.parametrize(
    "text",
    [
        "비용 30000원으로 정정합니다.",
        "30000원으로 정정합니다.",
        "비용 3천원으로 수정해 주세요.",
        "5만원이 아니라 30000원입니다.",
        "비용을 30000원으로 정정합니다. 수치를 잘못 적었습니다.",
    ],
)
def test_money_correction_in_another_unit_is_rejected_with_guidance(text):
    with pytest.raises(ValueError) as error:
        corrected(text, action="안내문을 배포", result="비용이 5만원으로 줄었습니다.")
    assert str(error.value) == MONEY_UNIT_MESSAGE


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("비용 3만원으로 정정합니다.", "비용이 3만원으로 줄었습니다."),
        # 띄어 쓴 금액도 같은 단위입니다.
        ("비용 3만 원으로 정정합니다.", "비용이 3만 원으로 줄었습니다."),
        # 정정하는 말이 아니면 새 내용입니다.
        ("제가 구매 예산을 30000원으로 변경했습니다.", "비용이 5만원으로 줄었습니다."),
    ],
)
def test_money_guidance_is_only_for_unmatched_corrections(text, result):
    x = corrected(text, action="안내문을 배포", result="비용이 5만원으로 줄었습니다.")
    assert x.result == result


@pytest.mark.parametrize("new", ["3만원", "3만 원"])
def test_spaced_money_is_corrected_in_the_draft(new):
    s = ReviewService()
    s.run(P[0], text="제가 가상 안내문을 배포했습니다. 비용이 5만 원으로 줄었습니다.")
    s.run(P[0], text=f"비용 {new}으로 정정합니다.")
    assert f"비용이 {new}으로 줄었습니다." in s.r.entries[P[0]].body
