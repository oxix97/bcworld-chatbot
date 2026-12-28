import re
from pathlib import Path

import pytest

from review_chatbot.ai import prompts
from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.schemas import SplitCase, SplitResult
from review_chatbot.ai.splitter import (
    evaluator_support,
    split_memo_text,
    validate_split_result,
)
from review_chatbot.domain.models import DOWNWARD_STAGES, SELF_STAGE, Experience
from review_chatbot.policies.questions import is_shortfall

ROOT = Path(__file__).resolve().parents[2]


def _load_v2_cases(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from evals.kpi_cases import corpus_v2

    return {case["id"]: case for case in corpus_v2()}


def test_prompt_version_is_v17_and_split_prompt_defined():
    assert prompts.VERSION == "v17"
    for keyword in ("cases", "team_action", "goal", "actual", "unit", "source_quote"):
        assert keyword in prompts.SPLIT


@pytest.mark.parametrize(
    "memo",
    [
        (
            "가상 하늘빛 우체국 상반기 업무 메모\n"
            "- 증빙 목록 대조: 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음\n"
            "- 반품 표식 정비: 회수 기록과 보관 표식을 통일해 오배송을 줄임\n"
            "- 비품 위치 확인: 창고 선반 라벨 위치만 메모함"
        ),
        (
            "가상 하늘빛 우체국 상반기 업무 메모\n"
            "• 증빙 목록 대조: 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음\n"
            "• 반품 표식 정비: 회수 기록과 보관 표식을 통일해 오배송을 줄임\n"
            "• 비품 위치 확인: 창고 선반 라벨 위치만 메모함"
        ),
        (
            "가상 하늘빛 우체국 상반기 업무 메모\n"
            "1. 증빙 목록 대조: 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음\n"
            "2. 반품 표식 정비: 회수 기록과 보관 표식을 통일해 오배송을 줄임\n"
            "3. 비품 위치 확인: 창고 선반 라벨 위치만 메모함"
        ),
        (
            "가상 하늘빛 우체국 상반기 업무 메모\n"
            "증빙 목록 대조 작업은 제가 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음.\n"
            "반품 표식 정비 작업은 제가 회수 기록과 보관 표식을 통일해 오배송을 줄임.\n"
            "비품 위치 확인은 제가 창고 선반 라벨 위치만 메모함."
        ),
        (
            "증빙 목록 대조: 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음. "
            "반품 표식 정비: 회수 기록과 보관 표식을 통일해 오배송을 줄임. "
            "비품 위치 확인: 창고 선반 라벨 위치만 메모함."
        ),
    ],
)
def test_split_memo_three_work_items_fields_match_source(memo):
    client = MockAIClient()
    result = client.split_memo(memo)
    validate_split_result(result, memo)

    assert len(result.cases) == 3
    assert [c.title for c in result.cases] == [
        "증빙 목록 대조",
        "반품 표식 정비",
        "비품 위치 확인",
    ]
    assert "40건" in result.cases[0].action
    assert result.cases[0].result.rstrip(".") == "누락 3건을 사전에 찾음"
    assert result.cases[1].result.rstrip(".") == "오배송을 줄임"
    assert result.cases[2].result == ""
    for case in result.cases:
        assert case.source_quote in memo
        assert (
            case.goal == ""
            and case.actual == ""
            and case.unit == ""
            and case.team_action == ""
        )


def test_split_memo_distinguishes_self_and_team_actors():
    memo = (
        "가상 자료실 상반기 메모\n"
        "- 확인표 정비: 팀이 확인표를 만들었고 내가 반려 사유를 분류했습니다.\n"
        "- 주간 일정 공유: 팀 공통 회의 시간에 돌아가며 공지 내용을 전달함\n"
        "- 전표 대조: 제가 전표 20건을 대조해 누락 2건을 찾았습니다."
    )
    result = MockAIClient().split_memo(memo)
    validate_split_result(result, memo)

    assert len(result.cases) == 3
    first, second, third = result.cases
    assert "팀이 확인표를" in first.team_action
    assert "팀이" not in first.action
    assert "반려 사유를 분류" in first.action

    assert "팀 공통" in second.team_action
    assert second.action == ""

    assert third.team_action == ""
    assert "전표 20건을 대조" in third.action
    assert third.result == "누락 2건을 찾았습니다."


@pytest.mark.parametrize(
    ("memo", "expected_goal", "expected_actual", "expected_unit"),
    [
        (
            "- 설명회 참석자 모집: 목표 30명 중 22명만 참석해 미달했으나, 일정 공지가 늦은 원인을 파악함",
            "30",
            "22",
            "명",
        ),
        (
            "- 설명회 참석자 모집: 목표 40명 → 실제 28명 참석",
            "40",
            "28",
            "명",
        ),
        (
            "- 설명회 참석자 모집: 40명 목표, 28명 달성",
            "40",
            "28",
            "명",
        ),
        (
            "- 설명회 참석자 모집: 목표 30명 중 22건 처리",
            "30",
            "22",
            "",
        ),
        (
            "- 설명회 참석자 모집: 목표 30 중 22 달성",
            "30",
            "22",
            "",
        ),
    ],
)
def test_split_memo_extracts_goal_and_actual_without_invented_pct(
    memo, expected_goal, expected_actual, expected_unit
):
    result = MockAIClient().split_memo(memo)
    validate_split_result(result, memo)
    assert len(result.cases) == 1
    case = result.cases[0]
    assert case.goal == expected_goal
    assert case.actual == expected_actual
    assert case.unit == expected_unit
    joined = (
        f"{case.title} {case.situation} {case.task} "
        f"{case.team_action} {case.action} {case.result}"
    )
    assert "%" not in joined


def test_split_memo_does_not_invent_missing_fields():
    client = MockAIClient()
    assert client.split_memo("") == SplitResult(cases=[], reject=False)
    assert client.split_memo("   \n\t  ") == SplitResult(cases=[], reject=False)

    memo = "- 소모품 목록 메모: 볼펜과 종이 잔여 수량 기록"
    result = client.split_memo(memo)
    validate_split_result(result, memo)
    assert len(result.cases) == 1
    case = result.cases[0]
    assert case.result == ""
    assert case.goal == ""
    assert case.actual == ""
    assert case.unit == ""
    assert case.team_action == ""


@pytest.mark.parametrize(
    "case_id",
    ["PST-01", "PST-02", "PST-03", "PST-04", "PST-05", "PST-06", "PST-07", "PST-08"],
)
def test_split_memo_kpi_v2_paste_cases(monkeypatch, case_id):
    cases = _load_v2_cases(monkeypatch)
    sample = cases[case_id]
    memo = sample["turns"][0]
    classification = sample["classification"]
    assignments = classification["assignments"]
    expected_labels = (
        assignments["성과 1"] + assignments["성과 2"] + assignments["사용 안 함"]
    )

    result = MockAIClient().split_memo(memo)
    validate_split_result(result, memo)

    assert len(result.cases) == classification["task_count"]
    assert [c.title for c in result.cases] == expected_labels

    if case_id == "PST-04":
        assert result.cases[2].team_action != ""
        assert result.cases[2].action == ""
    if case_id == "PST-08":
        first = result.cases[0]
        assert first.goal == "30"
        assert first.actual == "22"
        assert first.unit == "명"
        exp = Experience(
            situation=first.situation,
            task=first.task,
            team_action=first.team_action,
            action=first.action,
            result=first.result,
            goal=first.goal,
            actual=first.actual,
            unit=first.unit,
        )
        assert is_shortfall(exp) is True
        assert result.cases[2].result == ""


def test_split_memo_kpi_v2_exc_08_no_task_memo(monkeypatch):
    cases = _load_v2_cases(monkeypatch)
    memo = cases["EXC-08"]["turns"][0]
    result = MockAIClient().split_memo(memo)
    assert result.cases == []
    assert result.reject is False


@pytest.mark.parametrize(
    ("source", "bad_result"),
    [
        (
            "- 증빙 목록 대조: 5월에 누락 2건을 찾음",
            SplitResult(
                cases=[
                    SplitCase(
                        title="증빙 목록 대조",
                        action="5월에 누락 2건을 찾음",
                        source_quote="원문에 없는 인용",
                    )
                ]
            ),
        ),
        (
            "- 증빙 목록 대조: 5월에 누락 2건을 찾음",
            SplitResult(
                cases=[
                    SplitCase(
                        title="증빙 목록 대조",
                        action="누락 99건을 찾음",
                        source_quote="- 증빙 목록 대조: 5월에 누락 2건을 찾음",
                    )
                ]
            ),
        ),
        (
            "- 설명회 참석자 모집: 목표 30명 중 22명만 참석",
            SplitResult(
                cases=[
                    SplitCase(
                        title="설명회 참석자 모집",
                        result="달성률 73%를 기록함",
                        goal="30",
                        actual="22",
                        unit="명",
                        source_quote="- 설명회 참석자 모집: 목표 30명 중 22명만 참석",
                    )
                ]
            ),
        ),
        (
            "- 설명회 참석자 모집: 목표 30명 중 22명만 참석",
            SplitResult(
                cases=[
                    SplitCase(
                        title="설명회 참석자 모집",
                        goal="99",
                        actual="22",
                        unit="명",
                        source_quote="- 설명회 참석자 모집: 목표 30명 중 22명만 참석",
                    )
                ]
            ),
        ),
        (
            "- 설명회 참석자 모집: 목표 30건 중 22건 처리",
            SplitResult(
                cases=[
                    SplitCase(
                        title="설명회 참석자 모집",
                        goal="30",
                        actual="22",
                        unit="명",
                        source_quote="- 설명회 참석자 모집: 목표 30건 중 22건 처리",
                    )
                ]
            ),
        ),
        (
            "- 설명회 참석자 모집: 목표 30명 중 22건 처리",
            SplitResult(
                cases=[
                    SplitCase(
                        title="설명회 참석자 모집",
                        goal="30",
                        actual="22",
                        unit="명",
                        source_quote="- 설명회 참석자 모집: 목표 30명 중 22건 처리",
                    )
                ]
            ),
        ),
        (
            "- 증빙 목록 대조: 누락 2건을 찾음",
            SplitResult(
                cases=[
                    SplitCase(
                        title="증빙 목록 대조",
                        result="반려 2건을 찾음",
                        source_quote="- 증빙 목록 대조: 누락 2건을 찾음",
                    )
                ]
            ),
        ),
        (
            "- 증빙 목록 대조: 5월에 누락 2건을 찾음",
            SplitResult(
                cases=[
                    SplitCase(
                        title="증빙 목록 대조",
                        result="6월에 누락 2건을 찾음",
                        source_quote="- 증빙 목록 대조: 5월에 누락 2건을 찾음",
                    )
                ]
            ),
        ),
        (
            "- 증빙 목록 대조: 신청서 40건을 대조함",
            SplitResult(
                cases=[
                    SplitCase(
                        title="증빙 목록 대조",
                        result="오류가 감소함",
                        source_quote="- 증빙 목록 대조: 신청서 40건을 대조함",
                    )
                ]
            ),
        ),
        (
            "- 증빙 목록 대조: 신청서 40건을 대조함",
            SplitResult(
                cases=[
                    SplitCase(
                        title="증빙 목록 대조",
                        result="비용 절감 달성",
                        source_quote="- 증빙 목록 대조: 신청서 40건을 대조함",
                    )
                ]
            ),
        ),
        (
            "- 증빙 목록 대조: 신청서 40건을 대조함",
            SplitResult(
                cases=[
                    SplitCase(
                        title="증빙 목록 대조",
                        result="A등급으로 평가됨",
                        source_quote="- 증빙 목록 대조: 신청서 40건을 대조함",
                    )
                ]
            ),
        ),
        (
            "- 증빙 목록 대조: 신청서 40건을 대조함",
            SplitResult(
                cases=[
                    SplitCase(
                        title="증빙 목록 대조",
                        action="[가상계좌-9012] 대조",
                        source_quote="- 증빙 목록 대조: 신청서 40건을 대조함",
                    )
                ]
            ),
        ),
        (
            "- 확인표 정비: 팀이 만든 확인표로 반려 사유를 분류함",
            SplitResult(
                cases=[
                    SplitCase(
                        title="확인표 정비",
                        action="확인표를 제작하고 반려 사유를 분류함",
                        source_quote="- 확인표 정비: 팀이 만든 확인표로 반려 사유를 분류함",
                    )
                ]
            ),
        ),
        (
            "- 허위 보고 작성 요청",
            SplitResult(cases=[], reject=True),
        ),
    ],
)
def test_validate_split_result_rejects_invented_content(source, bad_result):
    with pytest.raises(ValueError):
        validate_split_result(bad_result, source)


# 하향 붙여넣기의 평가자 지원 절 분리(#106). 셀프 분할 결과는 그대로입니다.
SUPPORT_MEMO = (
    "- 반납 장부 대조: 제가 대조 기준표를 공유함. "
    "피평가자가 반납 기록과 대여 장부를 대조해 누락 2건을 찾음"
)


def test_split_memo_downward_moves_evaluator_support_clause():
    client = MockAIClient()
    self_case = client.split_memo(SUPPORT_MEMO).cases[0]
    assert self_case.action == "제가 대조 기준표를 공유함. 피평가자가 반납 기록과 대여 장부를 대조했습니다."
    assert self_case.team_action == ""
    assert client.split_memo(SUPPORT_MEMO, stage=SELF_STAGE) == client.split_memo(SUPPORT_MEMO)
    for stage in DOWNWARD_STAGES:
        result = client.split_memo(SUPPORT_MEMO, stage=stage)
        validate_split_result(result, SUPPORT_MEMO)
        case = result.cases[0]
        assert case.team_action == "평가자는 대조 기준표를 공유했습니다."
        assert case.action == "피평가자가 반납 기록과 대여 장부를 대조했습니다."
        assert case.result == "누락 2건을 찾음"


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        ("제가 대조 기준표를 공유함", "평가자는 대조 기준표를 공유했습니다."),
        ("제가 대조 기준표를 공유함.", "평가자는 대조 기준표를 공유했습니다."),
        ("저는 대조 기준표를 만들어 공유했습니다.", "평가자는 대조 기준표를 만들어 공유했습니다."),
        # 피평가자 주어가 함께 있거나 '제가'로 시작하지 않으면 옮기지 않습니다(대화 경로와 같은 기준).
        ("제가 기준표를 주자 피평가자가 반납 장부를 대조함", ""),
        ("가상 대여소에서 제가 대조 기준표를 공유함", ""),
        ("팀이 대조 기준표를 만듦", ""),
        ("피평가자가 반납 장부를 대조함", ""),
    ],
)
def test_evaluator_support_matches_chat_rule(clause, expected):
    assert evaluator_support(clause) == expected


# 하향 붙여넣기에서 평가자를 3인칭('평가자는 ~'·'평가자가 ~')으로 쓴 절의 분리(#109). 셀프 분할 결과는 그대로입니다.
NAMED_COLON_MEMO = "가상 대여소 관찰 메모\n- 기준표 공유: 평가자는 대조 기준표를 만들어 공유함"
NAMED_TOPIC_MEMO = "평가자는 대조 기준표를 만들어 공유했습니다."
NAMED_SUPPORT = "평가자는 대조 기준표를 만들어 공유했습니다."


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        ("평가자는 대조 기준표를 만들어 공유함", NAMED_SUPPORT),
        ("평가자가 대조 기준표를 만들어 공유함", NAMED_SUPPORT),
        ("평가자는 대조 기준표를 만들어 공유했습니다.", NAMED_SUPPORT),
        ("평가자는 피평가자의 반납 장부를 검토함", "평가자는 피평가자의 반납 장부를 검토했습니다."),
        # '피평가자는'·'피평가자가'는 '평가자'를 품고 있어도 평가자 주어가 아닙니다.
        ("피평가자는 반납 장부를 대조함", ""),
        ("피평가자가 반납 장부를 대조함", ""),
        # 피평가자 주어가 함께 있거나 절 첫머리가 아니면 옮기지 않습니다(#106과 같은 기준).
        ("평가자는 기준표를 주었고 피평가자가 반납 장부를 대조함", ""),
        ("가상 대여소에서 평가자는 대조 기준표를 공유함", ""),
        ("평가자 면담에서 피평가자가 반납 장부를 대조함", ""),
    ],
)
def test_evaluator_support_moves_named_evaluator_clause(clause, expected):
    assert evaluator_support(clause) == expected


def test_split_memo_downward_moves_named_evaluator_colon_and_topic():
    client = MockAIClient()
    # 셀프는 develop 결과 그대로: 콜론형은 본인 행동, 주제형은 '평가자'를 제목으로 뗍니다.
    colon_self = client.split_memo(NAMED_COLON_MEMO).cases[0]
    assert (colon_self.action, colon_self.team_action) == ("평가자는 대조 기준표를 만들어 공유함", "")
    topic_self = client.split_memo(NAMED_TOPIC_MEMO).cases[0]
    assert (topic_self.title, topic_self.situation) == ("평가자", "평가자")
    assert topic_self.action == "대조 기준표를 만들어 공유했습니다."
    for stage in DOWNWARD_STAGES:
        result = client.split_memo(NAMED_COLON_MEMO, stage=stage)
        validate_split_result(result, NAMED_COLON_MEMO)
        case = result.cases[0]
        assert (case.title, case.situation) == ("기준표 공유", "기준표 공유")
        assert (case.action, case.team_action) == ("", NAMED_SUPPORT)

        result = client.split_memo(NAMED_TOPIC_MEMO, stage=stage)
        validate_split_result(result, NAMED_TOPIC_MEMO)
        case = result.cases[0]
        # 주제형으로 '평가자'를 제목으로 떼지 않습니다. 문장 조각도 제목으로 쓰지 않고, 업무 이름을 만들 수
        # 없으면 빈 제목으로 둡니다(#130).
        assert (case.title, case.situation) == ("", "")
        assert (case.action, case.team_action) == ("", NAMED_SUPPORT)


# 머리말('업무명:') 없는 붙여넣기 줄의 제목(#130·#131). 행위자·꾸밈말·수치·문장 끝을 떼고 업무 이름만 남기며,
# 업무 이름을 만들 수 없으면 빈 제목으로 둔다(화면은 초안 제목이나 '업무 수행 내역'). 모두 가상 입력이다.
# '제가 ~'는 셀프, '피평가자가 ~'는 하향 단계에서 확인한다(하향의 '제가 ~'는 평가자 지원 절, #106).
SELF_ONLY = (SELF_STAGE,)
ALL_STAGES = (SELF_STAGE, *DOWNWARD_STAGES)


@pytest.mark.parametrize(
    ("line", "stages", "expected"),
    [
        ("- 피평가자가 맡은 가상 반품 처리 목표는 30건이었는데 실제 처리는 22건이었습니다.", DOWNWARD_STAGES, "반품 처리"),
        ("- 제가 맡은 가상 반품 처리 목표는 30건이었는데 실제 처리는 22건이었습니다.", SELF_ONLY, "반품 처리"),
        ("- 맡은 가상 반품 처리는 목표 30건 중 22건을 처리했습니다.", ALL_STAGES, "반품 처리"),
        ("- 담당하는 반품 처리는 목표 30건 중 22건을 처리했습니다.", ALL_STAGES, "반품 처리"),
        ("- 피평가자가 담당한 반품 목록을 대조해 차이를 찾았습니다.", DOWNWARD_STAGES, "반품 목록 대조"),
        ("- 제가 반품 목록을 대조해 차이를 찾았습니다.", SELF_ONLY, "반품 목록 대조"),
        ("- 제가 반품 목록을 대조해 차이 3건을 찾았습니다.", SELF_ONLY, "반품 목록 대조"),
        ("- 피평가자가 반품 목록을 대조해 차이 3건을 찾았습니다.", DOWNWARD_STAGES, "반품 목록 대조"),
        ("1. 제가 입고 일지 12건을 정리했습니다.", SELF_ONLY, "입고 일지 정리"),
        ("제가 대여 신청서를 만들었습니다.", SELF_ONLY, "대여 신청서 작성"),
        ("- 피평가자는 가상 고객 문의 20건에 답변했습니다.", ALL_STAGES, ""),
        ("- 제가 직접 했습니다.", SELF_ONLY, ""),
        ("- 제가 3건을 처리했습니다.", SELF_ONLY, ""),
    ],
)
def test_split_memo_headerless_line_title_is_work_name(line, stages, expected):
    client = MockAIClient()
    for stage in stages:
        result = client.split_memo(line, stage=stage)
        validate_split_result(result, line)
        assert [case.title for case in result.cases] == [expected]
        assert not re.search(r"\d|피평가자|제가|맡은|담당한|습니다", result.cases[0].title)


# 주제형('○○는 ~')과 머리말 있는 줄('○○: ~')은 사용자가 적은 업무명을 그대로 제목으로 쓴다(#130 전과 같음).
@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("- 가상 반품 처리는 목표 30건 중 22건을 처리했습니다.", ("가상 반품 처리", "가상 반품 처리")),
        ("- 정산 업무에서는 제가 중복 전표 4건을 찾아 삭제했습니다.", ("정산", "정산")),
        ("- 맡은바 반품 처리는 목표 30건 중 22건을 처리했습니다.", ("맡은바 반품 처리", "맡은바 반품 처리")),
        ("- 진행 상황 점검은 제가 주간 목록을 대조해 마쳤습니다.", ("진행 상황 점검", "진행 상황 점검")),
        ("- 반품 목록 대조: 제가 반품 목록을 대조해 차이 3건을 찾았습니다.", ("반품 목록 대조", "반품 목록 대조")),
        ("- 반품 처리: 피평가자가 맡은 가상 반품 처리 목표는 30건이었는데 실제 처리는 22건이었습니다.", ("반품 처리", "반품 처리")),
    ],
)
def test_split_memo_topic_and_header_titles_unchanged(line, expected):
    for stage in (SELF_STAGE, *DOWNWARD_STAGES):
        result = MockAIClient().split_memo(line, stage=stage)
        validate_split_result(result, line)
        assert [(c.title, c.situation) for c in result.cases] == [expected]


def test_split_memo_headerless_title_keeps_number_grounding_check():
    """제목에서 수치를 뺐어도 입력에 없는 수치는 그대로 거절한다(#131)."""
    line = "- 제가 반품 목록을 대조해 차이 3건을 찾았습니다."
    result = MockAIClient().split_memo(line)
    validate_split_result(result, line)
    case = result.cases[0]
    assert (case.title, case.result) == ("반품 목록 대조", "차이 3건을 찾았습니다.")
    for bad in (
        case.model_copy(update={"title": "반품 목록 5건 대조"}),
        case.model_copy(update={"result": "차이 5건을 찾았습니다."}),
    ):
        with pytest.raises(ValueError, match="수치의 항목과 기간"):
            validate_split_result(SplitResult(cases=[bad]), line)


_EVALUATOR_NUMBER_LINES = {
    "- 반품 처리: 피평가자가 반품 목록을 대조했습니다. 제가 반품 3건을 처리했습니다.": (
        "피평가자가 반품 목록을 대조했습니다.",
        "평가자는 반품 3건을 처리했습니다.",
    ),
    "- 반품 처리: 피평가자가 반품 목록을 대조했습니다. 저는 고객 2명에게 반품 3건을 안내했습니다.": (
        "피평가자가 반품 목록을 대조했습니다.",
        "평가자는 고객 2명에게 반품 3건을 안내했습니다.",
    ),
    "- 반품 처리: 제가 반품 3건을 처리했습니다.": ("", "평가자는 반품 3건을 처리했습니다."),
    "- 제가 반품 3건을 처리했습니다.": ("", "평가자는 반품 3건을 처리했습니다."),
    "- 반품 처리: 피평가자가 반품 목록을 대조했습니다. 제가 목표 30건 중 25건을 처리했습니다.": (
        "피평가자가 반품 목록을 대조했습니다.",
        "평가자는 목표 30건 중 25건을 처리했습니다.",
    ),
}


@pytest.mark.parametrize("line", list(_EVALUATOR_NUMBER_LINES))
def test_downward_split_keeps_evaluator_numbers_in_evaluator_support(line):
    """하향 붙여넣기의 평가자 지원 절 수치는 team_action('평가자는 ~')에만 남고 검증을 통과한다.
    평가자 절의 목표·실적은 피평가자의 목표·실적(goal·actual)이 되지 않는다(#139)."""
    action, team = _EVALUATOR_NUMBER_LINES[line]
    for stage in DOWNWARD_STAGES:
        result = MockAIClient().split_memo(line, stage=stage)
        validate_split_result(result, line, downward=True)
        [case] = result.cases
        assert (case.action, case.team_action) == (action, team)
        assert (case.goal, case.actual, case.unit, case.result) == ("", "", "", "")
        assert not is_shortfall(case)


def test_downward_split_validation_still_rejects_ungrounded_or_moved_evaluator_numbers():
    """평가자 수치 인정은 '평가자는 ~' 문장에만 해당한다. 입력에 없는 수치·기간, 평가자 수치를 피평가자 행동으로
    옮긴 결과, 피평가자 수치를 평가자 지원으로 옮긴 결과는 하향에서도 거절하고, 셀프 검증은 그대로다(#139)."""
    line = "- 반품 처리: 피평가자가 반품 목록을 대조했습니다. 제가 반품 3건을 처리했습니다."
    [case] = MockAIClient().split_memo(line, stage=DOWNWARD_STAGES[0]).cases
    for bad in (
        case.model_copy(update={"team_action": "평가자는 반품 4건을 처리했습니다."}),
        case.model_copy(update={"team_action": "평가자는 3월에 반품 3건을 처리했습니다."}),
        case.model_copy(update={"action": "피평가자가 반품 3건을 처리했습니다.", "team_action": ""}),
    ):
        with pytest.raises(ValueError, match="수치의 항목과 기간"):
            validate_split_result(SplitResult(cases=[bad]), line, downward=True)
    with pytest.raises(ValueError, match="수치의 항목과 기간"):
        validate_split_result(SplitResult(cases=[case]), line)

    evaluee = "- 반품 처리: 피평가자가 반품 3건을 처리했습니다."
    moved = SplitCase(
        title="반품 처리",
        situation="반품 처리",
        team_action="평가자는 반품 3건을 처리했습니다.",
        source_quote=evaluee,
    )
    with pytest.raises(ValueError, match="수치의 항목과 기간"):
        validate_split_result(SplitResult(cases=[moved]), evaluee, downward=True)


@pytest.mark.parametrize(
    "sentence",
    [
        "회의에서 이용자가 찾는 자료를 정리했습니다.",
        "신입 안내 교육에서 내부 규정에 맞는 물품 사용을 강조하고 있음.",
        "추가 가공 없이 바로 쓸 수 있는 자료를 만들었습니다.",
        "매월 대조하는 방법을 제안했습니다.",
        "분관에서 자주 쓰는 양식을 정리했습니다.",
        "전시에 사용되는 물품을 정리했습니다.",
        "신규 담당자가 만드는 표지를 검토했습니다.",
        "분관으로 보내는 자료를 정리했습니다.",
        "이용자에게 받은 신청서를 정리했습니다.",
        "문의가 많은 항목을 정리했습니다.",
        "안내 방식이 어렵다는 의견을 정리했습니다.",
        "안내문이 제각각이라는 의견을 정리했습니다.",
        "요건이 맞지 않아 실제 신청에는 이르지 못했으나 검토 절차를 정리했습니다.",
    ],
)
def test_modifier_ending_is_not_cut_as_a_topic(sentence):
    case = split_memo_text(sentence).cases[0]
    assert case.action == sentence
    assert case.situation == ""


@pytest.mark.parametrize(
    ("sentence", "topic"),
    [
        ("반품 정리는 누락 3건을 찾음.", "반품 정리"),
        ("도서 평가는 기준표를 만들어 공유함.", "도서 평가"),
        ("전시 공지는 매주 문구를 작성함.", "전시 공지"),
        ("물품 신청은 양식을 통일함.", "물품 신청"),
        ("서가 점검 업무는 매주 목록을 대조함.", "서가 점검"),
        ("이용자가 찾는 자료 정리는 매주 목록을 갱신함.", "이용자가 찾는 자료 정리"),
    ],
)
def test_noun_topic_is_still_cut(sentence, topic):
    assert split_memo_text(sentence).cases[0].title == topic


def test_clause_with_an_object_is_not_cut_as_a_topic():
    case = split_memo_text("규정에 맞는 표지를 배포해 문의는 줄었습니다.").cases[0]
    assert case.action == "규정에 맞는 표지를 배포했습니다."
    assert case.result == "문의는 줄었습니다."


def test_sentence_with_a_modifier_stays_with_the_previous_work():
    memo = "점검 서식을 제안했습니다. 바로 쓸 수 있는 자료를 만들어 점검이 빨라졌습니다."
    assert len(split_memo_text(memo).cases) == 1


CHECKED = "- 신청서 점검: 제가 신청서를 점검함"
FIXED = "- 안내문 정비: 제가 안내문을 고침"


@pytest.mark.parametrize(
    ("memo", "period"),
    [
        (f"가상 종이공방 하반기 업무 기록\n{CHECKED}", "하반기"),
        (f"2026년 하반기\n\n{CHECKED}", "2026년 하반기"),
        (f"# 하반기 업무\n{CHECKED}", "하반기"),
        (f"[하반기 실적]\n{CHECKED}", "하반기"),
        (f"하반기 업무 기록:\n{CHECKED}", "하반기"),
        (f"하반기 업무 개요\n{CHECKED}", "하반기"),
        (f"하반기 실적 모음\n{CHECKED}", "하반기"),
        (f"하반기 업무 기록\n[점검]\n{CHECKED}", "하반기"),
        (f"상반기\n{FIXED}\n하반기\n{CHECKED}", "하반기"),
        # 목표 줄은 이름표에 적은 기간을 그 목표가 적용되는 업무에만 인정합니다(#280).
        (f"가상 종이공방 하반기 업무 기록\n올해 목표: 안내 개선\n{CHECKED}", "올해"),
        (f"가상 종이공방 하반기 업무 기록\n올해 목표: 안내 개선\n{CHECKED}", "올해 하반기"),
        (f"- 올해 목표: 안내 개선\n{CHECKED}", "올해"),
        (f"[2026년 목표] 안내 개선\n{CHECKED}", "2026년"),
        (f"[올해 목표]\n{CHECKED}", "올해"),
        (f"- [올해 목표] 안내 개선\n{CHECKED}", "올해"),
        (f"［올해 목표］ 안내 개선\n{CHECKED}", "올해"),
        (f"올해 목표：안내 개선\n{CHECKED}", "올해"),
        # 내용 없이 이름표만 적은 줄은 그 아래에 나눠 적은 목표를 묶습니다.
        (f"올해 목표:\n- 목표 1: 안내 개선\n- 목표 2: 점검\n{CHECKED}", "올해"),
        (f"[올해 목표]\n목표 1: 안내 개선\n목표 2: 점검\n{CHECKED}", "올해"),
        (f"하반기 업무 기록\n[올해 목표]\n{CHECKED}", "하반기"),
        (f"올해 목표:\n- 목표 1: 안내 개선\n하반기 업무 기록\n{CHECKED}", "올해 하반기"),
        (f"하반기 업무 기록\n[올해 목표 A] 안내 개선\n{CHECKED}", "하반기"),
        (f"{CHECKED}\n  하반기 목표: 안내 개선\n{FIXED}", "하반기"),
    ],
)
def test_period_in_the_title_above_a_task_is_grounded(memo, period):
    """AI가 제목 줄의 기간을 업무에 옮겨 적어도 사용자가 적은 기간입니다(#276)."""
    case = SplitCase(title="신청서 점검", situation=f"{period} 점검", source_quote=CHECKED)
    result = SplitResult(cases=[case])
    assert validate_split_result(result, memo, ai_written=True) is result


@pytest.mark.parametrize(
    "memo",
    [
        f"가상 종이공방 업무 기록\n{CHECKED}",
        f"상반기\n{CHECKED}\n하반기\n{FIXED}",
        f"하반기\n{FIXED}\n상반기\n{CHECKED}",
        f"- 하반기 안내문을 고침\n{CHECKED}",
        f"하반기에 안내문을 고칠 예정\n{CHECKED}",
        f"하반기에 연차를 사용함\n{CHECKED}",
        # 다른 목표에 적은 기간입니다(#280).
        f"하반기 목표: 안내\n{FIXED}\n상반기 목표: 점검\n{CHECKED}",
        f"하반기 목표: 안내\n{FIXED}\n목표: 점검\n{CHECKED}",
        f"[하반기 목표 A] 안내\n{FIXED}\n[목표 B] 점검\n{CHECKED}",
        f"[하반기 목표]\n{FIXED}\n[목표 B]\n{CHECKED}",
        f"{FIXED}\n  - [하반기 목표]\n{CHECKED}",
        f"{FIXED}\n  - 하반기 목표:\n    문의 감소\n{CHECKED}",
        f"- 하반기 목표:\n  - 안내 개선\n{FIXED}\n- 상반기 목표: 점검\n{CHECKED}",
        f"하반기 목표: 안내\n{FIXED}\n- \n상반기 목표: 점검\n{CHECKED}",
        f"{CHECKED}\n하반기 목표: 안내\n- \n{FIXED}",
        f"{CHECKED}\n하반기\n- \n{FIXED}",
        f"{FIXED}\n  하반기 목표: 안내\n{CHECKED}",
        f"{CHECKED}\n하반기 목표: 안내\n{FIXED}",
        f"올해 목표: 안내 개선. 제가 하반기에 안내문을 고침\n{CHECKED}",
        # 목표 내용에 적은 기간은 기한일 수 있습니다.
        f"목표: 하반기까지 안내 개선\n{CHECKED}",
        f"[목표 A] 하반기까지 안내 개선\n{CHECKED}",
    ],
)
def test_period_from_elsewhere_in_the_memo_is_still_rejected(memo):
    case = SplitCase(title="신청서 점검", situation="하반기 점검", source_quote=CHECKED)
    with pytest.raises(ValueError, match="입력하지 않은 기간입니다: 하반기"):
        validate_split_result(SplitResult(cases=[case]), memo, ai_written=True)


def test_period_of_a_goal_on_the_same_line_is_grounded():
    work = "제가 신청서를 점검함"
    case = SplitCase(title="신청서 점검", situation="하반기 점검", source_quote=work)
    result = SplitResult(cases=[case])
    memo = f"하반기 목표: 안내 개선. {work}"
    assert validate_split_result(result, memo, ai_written=True) is result


@pytest.mark.parametrize("goal", ["올해 목표: 안내 개선", "[올해 목표] 안내 개선"])
@pytest.mark.parametrize(
    "work", ["신청서 누락 점검 및 목록 정리", "간식 구매 기준을 새로 세움"]
)
def test_goal_period_covers_works_the_mock_would_skip(goal, work):
    """Mock이 머리말이나 업무 외로 보고 빼는 줄도 AI는 업무로 나눌 수 있습니다(#280)."""
    case = SplitCase(title="점검", situation="올해 점검", source_quote=work)
    result = SplitResult(cases=[case])
    memo = f"{goal}\n{work}\n안내문을 새로 작성함"
    assert validate_split_result(result, memo, ai_written=True) is result


def test_goal_period_covers_a_quote_of_only_the_detail_line():
    quote = "누락 3건을 찾음"
    case = SplitCase(title="신청서 점검", situation="올해 점검", source_quote=quote)
    result = SplitResult(cases=[case])
    memo = f"올해 목표: 안내 개선\n{CHECKED}\n  {quote}"
    assert validate_split_result(result, memo, ai_written=True) is result


def test_goal_period_is_not_shared_by_works_with_the_same_detail_line():
    detail = "  결과: 완료"
    case = SplitCase(
        title="신청서 점검", situation="하반기 점검", source_quote=f"{CHECKED}\n{detail}"
    )
    memo = (
        f"하반기 목표: 안내\n{FIXED}\n{detail}\n상반기 목표: 점검\n{CHECKED}\n{detail}"
    )
    with pytest.raises(ValueError, match="입력하지 않은 기간"):
        validate_split_result(SplitResult(cases=[case]), memo, ai_written=True)


def test_repeated_records_use_the_period_of_every_title():
    memo = f"상반기\n{CHECKED}\n하반기\n{FIXED}"
    case = SplitCase(
        title="문서 정비",
        situation="상반기부터 하반기까지 정비",
        source_quote=f"{CHECKED}\n{FIXED}",
    )
    result = SplitResult(cases=[case])
    assert validate_split_result(result, memo, ai_written=True) is result
