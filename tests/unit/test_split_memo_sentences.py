"""붙여넣기 한 줄의 행동 절·결과 절 나누기와 문장 순서(#136). 모두 이 파일에서 새로 지은 가상 문장이다.

연결 어미('대조해 ~')에서 떼어 낸 행동 절은 '대조했습니다.'로 끝맺고, 결과 바로 뒤에서 결과를 이어 설명하는
문장(행위자·행동 동사 없음)은 결과에 이어 붙여 입력한 순서를 지킨다.
"""

import pytest

from review_chatbot.ai.splitter import split_memo_text


def only_case(line, *, downward=False):
    cases = split_memo_text(line, downward=downward).cases
    assert len(cases) == 1
    return cases[0]


# 이슈 #136 재현 표 1~4행과 같은 계열(셀프 '제가 ~', 하향 '피평가자가 ~'). (줄, 행동, 결과)
@pytest.mark.parametrize(
    ("line", "action", "result"),
    [
        (
            "- 재고 대조: 제가 재고 목록을 대조해 차이를 찾았습니다. 차이는 입력 누락이었습니다.",
            "제가 재고 목록을 대조했습니다.",
            "차이를 찾았습니다. 차이는 입력 누락이었습니다.",
        ),
        (
            "- 출력물 점검: 제가 출력물을 점검해 원인을 찾음. 원인은 인쇄 결함",
            "제가 출력물을 점검했습니다.",
            "원인을 찾음. 원인은 인쇄 결함",
        ),
        (
            "- 출력물 점검: 제가 출력물을 점검했습니다. 원인을 찾았습니다. 원인은 인쇄 결함이었습니다.",
            "제가 출력물을 점검했습니다.",
            "원인을 찾았습니다. 원인은 인쇄 결함이었습니다.",
        ),
        (
            (
                "- 입고 점검: 제가 입고 일지를 점검해 누락 2건을 찾았습니다. "
                "누락은 서식 오류 때문이었습니다. 서식 오류는 지난 분기부터 있었습니다."
            ),
            "제가 입고 일지를 점검했습니다.",
            "누락 2건을 찾았습니다. 누락은 서식 오류 때문이었습니다. 서식 오류는 지난 분기부터 있었습니다.",
        ),
        (
            "- 재고 대조: 제가 재고 120건을 대조해 차이 7건을 찾았습니다. 차이 7건 중 5건은 입력 누락이었습니다.",
            "제가 재고 120건을 대조했습니다.",
            "차이 7건을 찾았습니다. 차이 7건 중 5건은 입력 누락이었습니다.",
        ),
        (
            "- 제가 재고 목록을 대조해 차이를 찾았습니다. 차이는 입력 누락이었습니다.",
            "제가 재고 목록을 대조했습니다.",
            "차이를 찾았습니다. 차이는 입력 누락이었습니다.",
        ),
    ],
)
@pytest.mark.parametrize("downward", [False, True])
def test_two_sentence_line_keeps_order_and_closes_action(line, action, result, downward):
    if downward:
        line, action = (s.replace("제가 ", "피평가자가 ") for s in (line, action))
    case = only_case(line, downward=downward)
    assert (case.action, case.result) == (action, result)


# 연결 어미마다 떼어 낸 행동 절을 과거 정중형 문장으로 끝맺는다(관찰 1: 셀프 초안의 '대조.' 조각).
@pytest.mark.parametrize(
    ("line", "action", "result"),
    [
        ("- 반품 목록 대조: 제가 반품 목록을 대조해 차이 3건을 찾았습니다.", "제가 반품 목록을 대조했습니다.", "차이 3건을 찾았습니다."),
        ("- 대장 정리: 제가 비품 대장을 정리해 중복 4건을 찾음", "제가 비품 대장을 정리했습니다.", "중복 4건을 찾음"),
        ("- 문의 응대: 제가 문의 내역을 분류하고 답변 지연 3건을 찾았습니다.", "제가 문의 내역을 분류했습니다.", "답변 지연 3건을 찾았습니다."),
        ("- 문서 정비: 제가 보관 문서를 정비하여 중복 문서 6건을 찾았습니다.", "제가 보관 문서를 정비했습니다.", "중복 문서 6건을 찾았습니다."),
        (
            "- 신청서 점검: 제가 신청서 반려 사유를 분류하고 누락 항목을 정리해 빠진 신청서 3건을 발견함",
            "제가 신청서 반려 사유를 분류하고 누락 항목을 정리했습니다.",
            "빠진 신청서 3건을 발견함",
        ),
    ],
)
def test_action_clause_split_from_result_ends_as_sentence(line, action, result):
    case = only_case(line)
    assert (case.action, case.result) == (action, result)


# 결과 뒤 문장이라도 행위자나 행동 동사가 있으면 본인 행동으로 둔다(행동 → 결과 순서, 남는 한계).
@pytest.mark.parametrize(
    ("line", "action", "result"),
    [
        (
            "- 재고 대조: 제가 재고 목록을 대조해 차이를 찾았습니다. 제가 차이 목록을 정리했습니다.",
            "제가 재고 목록을 대조했습니다. 제가 차이 목록을 정리했습니다.",
            "차이를 찾았습니다.",
        ),
        (
            (
                "- 입고 점검: 제가 입고 일지를 점검해 누락 2건을 찾았습니다. "
                "누락은 서식 오류 때문이었습니다. 이후 담당자에게 결과를 전달했습니다."
            ),
            "제가 입고 일지를 점검했습니다. 이후 담당자에게 결과를 전달했습니다.",
            "누락 2건을 찾았습니다. 누락은 서식 오류 때문이었습니다.",
        ),
    ],
)
def test_action_sentence_after_result_stays_action(line, action, result):
    case = only_case(line)
    assert (case.action, case.result) == (action, result)


# 연결 어미가 없거나 결과 신호가 없는 줄은 #136 전과 같다.
@pytest.mark.parametrize(
    ("line", "action", "result"),
    [
        ("- 입고 일지 정리: 제가 입고 일지 12건을 정리했습니다.", "제가 입고 일지 12건을 정리했습니다.", ""),
        (
            "- 서식 통일: 제가 신청 서식을 통일했습니다. 제가 안내문도 정리했습니다.",
            "제가 신청 서식을 통일했습니다. 제가 안내문도 정리했습니다.",
            "",
        ),
        (
            "- 재고 대조: 제가 재고 목록을 대조했습니다. 차이는 입력 누락이었습니다.",
            "제가 재고 목록을 대조했습니다. 차이는 입력 누락이었습니다.",
            "",
        ),
        (
            "- 안내문 정비: 제가 안내 문안을 보완해 다시 전달함",
            "제가 안내 문안을 보완해 다시 전달함",
            "",
        ),
    ],
)
def test_lines_without_split_result_are_unchanged(line, action, result):
    case = only_case(line)
    assert (case.action, case.result) == (action, result)


# '위해·통해·대해·관해·인해'와 '피해·손해·올해·매해·새해'는 연결 어미가 아니라 그 자리에서 나누지 않는다
# ('통했습니다'·'피했습니다' 같은 없는 말 방지). 앞에 진짜 연결 어미가 있으면 그 자리에서 나눈다.
@pytest.mark.parametrize(
    ("line", "action", "result"),
    [
        ("- 누락 점검: 제가 확인표를 통해 누락 3건을 찾았습니다.", "제가 확인표를 통해 누락 3건을 찾았습니다.", ""),
        (
            "- 누락 점검: 제가 신청서를 대조해 확인표를 통해 누락 3건을 찾았습니다.",
            "제가 신청서를 대조했습니다.",
            "확인표를 통해 누락 3건을 찾았습니다.",
        ),
        ("- 침수 점검: 제가 침수 피해 3건을 찾았습니다.", "제가 침수 피해 3건을 찾았습니다.", ""),
        ("- 누락 점검: 제가 재고 대장에서 올해 누락 3건을 찾았습니다.", "제가 재고 대장에서 올해 누락 3건을 찾았습니다.", ""),
        (
            "- 하자 점검: 제가 창고를 점검해 침수 피해 3건을 찾았습니다.",
            "제가 창고를 점검했습니다.",
            "침수 피해 3건을 찾았습니다.",
        ),
        (
            "- 재고 확인: 제가 재고 목록을 확인해 차이 2건을 찾았습니다.",
            "제가 재고 목록을 확인했습니다.",
            "차이 2건을 찾았습니다.",
        ),
    ],
)
def test_non_connective_hae_is_not_split(line, action, result):
    case = only_case(line)
    assert (case.action, case.result) == (action, result)


# 목표 미달 줄: 미달 문장은 결과, 떼어 낸 행동은 문장으로 끝맺고 원인 설명은 결과 뒤에 둔다.
# 원인·대응·계획 칸은 나누기 전 문장(shortfall_texts)에서 채우므로 #136 전과 같다.
def test_shortfall_line_closes_action_and_keeps_cause_fields():
    case = only_case(
        "- 반품 처리: 반품 처리 목표 30건 중 실제 22건만 처리해 미달했으나, "
        "제가 지연 건을 분류해 원인을 찾았습니다. 원인은 서류 누락이었습니다."
    )
    assert case.action == "제가 지연 건을 분류했습니다."
    assert case.result == (
        "반품 처리 목표 30건 중 실제 22건만 처리해 미달했으나 원인을 찾았습니다. 원인은 서류 누락이었습니다."
    )
    assert (case.goal, case.actual, case.unit) == ("30", "22", "건")
    assert (case.cause, case.response, case.plan) == ("제가 지연 건을 분류해 원인을 찾았습니다", "", "")
