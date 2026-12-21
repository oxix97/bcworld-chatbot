"""메모 분할의 미달 원인·대응·계획 추출(#95) 단위 테스트."""

import pytest

from review_chatbot.ai import mock, prompts
from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.schemas import SplitCase, SplitResult
from review_chatbot.ai.splitter import validate_split_result
from review_chatbot.domain.models import Experience
from review_chatbot.policies import shortfall


@pytest.mark.parametrize(
    ("memo", "cause", "response", "plan"),
    [
        (
            "- 설명회 참석자 모집: 목표 30명 중 22명만 참석해 미달했으나, 일정 공지가 늦은 원인을 파악하고 사전 리마인드를 적용해 차기 회차 준비를 보완함",
            "일정 공지가 늦은 원인을 파악함",
            "사전 리마인드를 적용해 차기 회차 준비를 보완함",
            "",
        ),
        (
            "- 실습 안내 설명회 모집: 가상 종이공방 안내 설명회 모집 목표 40명 중 실제 28명만 참석해 미달했으나, 제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
            "",
            "제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
            "",
        ),
        (
            "- 체험 신청자 모집: 목표 30명 중 22명만 신청해 미달했으나, 홍보 일정이 늦은 원인을 파악하고 다음 행사부터 사전 신청을 받을 예정",
            "홍보 일정이 늦은 원인을 파악함",
            "",
            "다음 행사부터 사전 신청을 받을 예정",
        ),
        (
            "- 체험 신청자 모집: 목표 30명 중 22명만 신청해 미달했으나, 제가 신청률을 높이기 위해 안내 문안을 수정함",
            "",
            "제가 신청률을 높이기 위해 안내 문안을 수정함",
            "",
        ),
        (
            "- 설명회 참석자 모집: 목표 30명 중 32명이 참석해 초과했으나, 제가 후기 설문을 정리함",
            "",
            "",
            "",
        ),
    ],
    ids=[
        "pst08-cause-then-response-completed-not-plan",
        "paste-demo-response-only",
        "cause-then-plan",
        "wihae-is-not-a-connective",
        "goal-exceeded-not-shortfall",
    ],
)
def test_split_memo_extracts_shortfall_cause_response_plan(memo, cause, response, plan):
    result = MockAIClient().split_memo(memo)
    validate_split_result(result, memo)
    case = result.cases[0]
    assert (case.cause, case.response, case.plan) == (cause, response, plan)


def test_shortfall_split_keeps_action_and_result_for_ranking():
    """목표·실적 절('…미달했으나')은 결과에 넣지 않고 goal·actual로만 둡니다(#151)."""
    memo = "- 설명회 참석자 모집: 목표 30명 중 22명만 참석해 미달했으나, 일정 공지가 늦은 원인을 파악하고 사전 리마인드를 적용해 차기 회차 준비를 보완함"
    case = MockAIClient().split_memo(memo).cases[0]
    assert case.action == "일정 공지가 늦은 원인을 파악하고 사전 리마인드를 적용했습니다."
    assert case.result == "차기 회차 준비를 보완함"


FACT = "- 실습 안내 설명회 모집: 가상 종이공방 안내 설명회 모집 목표 40명 중 실제 28명만 참석해 "


# #151·#152: 목표 미달 줄의 목표·실적 절은 본인 행동·결과에 넣지 않고, 행위자·행동 동사가 있는 대응 절만 행동으로 둡니다.
@pytest.mark.parametrize(
    ("stage", "tail", "action", "cause", "response"),
    [
        (
            "셀프 평가",
            "미달했으나, 제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
            "제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
            "",
            "제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
        ),
        ("셀프 평가", "미달함", "", "", ""),
        (
            "셀프 평가",
            "목표에 미치지 못했습니다. 제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달했습니다.",
            "제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달했습니다.",
            "",
            "제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달했습니다",
        ),
        ("셀프 평가", "목표에 미치지 못했습니다.", "", "", ""),
        ("셀프 평가", "미달함. 원인은 사전 안내 지연이었습니다.", "", "원인은 사전 안내 지연이었습니다", ""),
        (
            "셀프 평가",
            "미달했으나, 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
            "미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
            "",
            "",
        ),
        (
            "하향 1차",
            "미달했으나, 피평가자가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
            "피평가자가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
            "",
            "피평가자가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
        ),
        ("하향 2차", "미달함", "", "", ""),
        ("셀프 평가", "참석함. 미달했습니다.", "", "", ""),
        ("셀프 평가", "참석함. 목표에 미치지 못했습니다.", "", "", ""),
    ],
    ids=[
        "comma-response",
        "fact-only",
        "polite-two-sentences",
        "polite-fact-only",
        "fact-and-cause",
        "no-actor-response",
        "down1-comma",
        "down2-fact-only",
        "separate-shortfall-sentence",
        "separate-polite-shortfall-sentence",
    ],
)
def test_shortfall_fact_clause_is_not_action_or_result(stage, tail, action, cause, response):
    memo = FACT + tail
    result = MockAIClient().split_memo(memo, stage=stage)
    validate_split_result(result, memo, downward=stage != "셀프 평가")
    case = result.cases[0]
    assert (case.goal, case.actual, case.unit) == ("40", "28", "명")
    assert (case.action, case.result) == (action, "")
    assert (case.cause, case.response) == (cause, response)
    recs = MockAIClient().recommend_competencies(case)
    assert "커뮤니케이션" not in recs
    if not action:
        assert recs == []


def test_exceeded_goal_line_keeps_prefix_result():
    """목표를 넘긴 줄은 미달 사례가 아니라 지금처럼 앞 절을 결과로 둡니다."""
    memo = "- 설명회 참석자 모집: 목표 30명 중 32명이 참석해 초과했으나, 제가 후기 설문을 정리함"
    case = MockAIClient().split_memo(memo).cases[0]
    assert case.result == "목표 30명 중 32명이 참석해 초과했으나"
    assert case.action == "제가 후기 설문을 정리함"


@pytest.mark.parametrize(
    "bad_fields",
    [
        {"cause": "비용 절감 원인을 파악함"},
        {"response": "참석자 99명에게 안내함"},
        {"plan": "A등급으로 평가됨"},
    ],
    ids=["forbidden-claim", "ungrounded-number", "grade-claim"],
)
def test_validate_split_result_checks_shortfall_fields(bad_fields):
    source = "- 설명회 참석자 모집: 목표 30명 중 22명만 참석해 미달했으나, 사전 리마인드를 적용함"
    case = SplitCase(
        title="설명회 참석자 모집",
        goal="30",
        actual="22",
        unit="명",
        source_quote=source,
        **bad_fields,
    )
    with pytest.raises(ValueError):
        validate_split_result(SplitResult(cases=[case]), source)


def test_shortfall_keywords_are_shared_by_chat_and_split():
    assert mock._SHORTFALL_CAUSE_RE is shortfall.CAUSE_RE
    assert mock._SHORTFALL_PLAN_RE is shortfall.PLAN_RE
    assert mock._SHORTFALL_RESPONSE_RE is shortfall.RESPONSE_RE


def test_split_prompt_names_shortfall_fields():
    for keyword in ("cause", "response", "plan"):
        assert keyword in prompts.SPLIT


def test_downward_split_keeps_evaluator_support_out_of_shortfall_fields():
    """하향 붙여넣기에서 평가자 지원 문장은 원인·대응·계획이 아니라 팀 행동으로 갑니다(#106, #95 분할과 함께)."""
    memo = (
        "- 반납 점검: 목표 10건 중 실제 7건 점검. 제가 점검표 양식을 공유함. "
        "장비 고장으로 일정이 밀려 피평가자가 주말 점검을 추가함"
    )
    # 셀프 분할은 기존 그대로입니다('제가 ~'를 본인 대응으로 봅니다).
    assert MockAIClient().split_memo(memo).cases[0].response == "제가 점검표 양식을 공유함"
    case = MockAIClient().split_memo(memo, stage="하향 1차").cases[0]
    assert case.team_action == "평가자는 점검표 양식을 공유했습니다."
    assert (case.goal, case.actual, case.unit) == ("10", "7", "건")
    assert case.response == "장비 고장으로 일정이 밀려 피평가자가 주말 점검을 추가함"
    assert not any("제가" in v for v in (case.action, case.cause, case.response, case.plan))


def test_downward_split_keeps_named_evaluator_out_of_shortfall_fields():
    """하향 붙여넣기의 '평가자는 ~' 문장도 원인·대응·계획이 아니라 팀 행동으로 갑니다(#109)."""
    memo = (
        "- 반납 점검: 목표 10건 중 실제 7건 점검. 평가자는 점검표 양식을 공유함. "
        "장비 고장으로 일정이 밀려 피평가자가 주말 점검을 추가함"
    )
    # 셀프 분할은 기존 그대로입니다(평가자 문장이 본인 행동에 남고 팀 행동은 비어 있습니다).
    self_case = MockAIClient().split_memo(memo).cases[0]
    assert self_case.team_action == "" and "평가자는 점검표 양식을 공유함" in self_case.action
    case = MockAIClient().split_memo(memo, stage="하향 1차").cases[0]
    assert case.team_action == "평가자는 점검표 양식을 공유했습니다."
    assert (case.goal, case.actual, case.unit) == ("10", "7", "건")
    assert case.response == "장비 고장으로 일정이 밀려 피평가자가 주말 점검을 추가함"
    assert not any("평가자는" in v for v in (case.action, case.cause, case.response, case.plan))


def _memo_shortfall_case():
    return Experience(
        situation="실습 안내 설명회 모집",
        action="제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
        goal="40",
        actual="28",
        unit="명",
        cause="사전 안내 시점이 늦어 참여가 부족했습니다.",
        response="제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
        plan="다음에는 사전 안내 시점을 앞당기겠습니다.",
    )


# #151: 메모체로 끝난 행동 절 뒤에 역량 답변을 붙일 때 먼저 문장으로 끝맺는다.
def test_skill_answer_closes_memo_style_action_first():
    x = _memo_shortfall_case()
    x.asked = ["전문성"]
    x = MockAIClient().extract_evidence(x, "업무 기준에 따라 항목과 자료를 대조해 확인했습니다.")
    assert x.action == (
        "제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달했습니다. "
        "업무 기준에 따라 항목과 자료를 대조해 확인했습니다."
    )


# #151: 셀프 역량 초안은 본인 행동과 대응에 함께 있는 문장을 한 번만 쓴다.
def test_self_competency_draft_writes_shared_action_response_once():
    x = _memo_shortfall_case()
    body = MockAIClient().generate_competency(x, "전문성").body
    assert body == (
        "전문성 관련 행동입니다. 제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함. "
        "사전 안내 시점이 늦어 참여가 부족했습니다. 다음에는 사전 안내 시점을 앞당기겠습니다."
    )
