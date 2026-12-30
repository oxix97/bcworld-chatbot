from pathlib import Path
from typing import get_args

import pytest

from review_chatbot.ai.mock import COMPETENCY_EVIDENCE, MockAIClient
from review_chatbot.ai.prompts import CRITERIA, EXTRACT, QUESTIONS
from review_chatbot.ai.schemas import Draft, SplitCase, SplitResult
from review_chatbot.domain.models import (
    STAGES,
    UNUSED_SLOT,
    C,
    Experience,
    O,
    P,
    Review,
    UserContext,
    criteria,
    grade_label,
)
from review_chatbot.examples import EXAMPLES
from review_chatbot.policies.evidence import mark_memo
from review_chatbot.policies.safety import guard, validate
from review_chatbot.services.review import ReviewService, StageChangeLocked


def test_progressive():
    s = ReviewService()
    for t, a, q in zip(
        ["결산을 개선했어요", "제가 반려 사유를 분석했어요", "누락을 미리 발견했어요"],
        ["ASK", "ASK", "DRAFT"],
        ["EMPTY", "PARTIAL", "SUFFICIENT"],
        strict=True,
    ):
        assert s.run(P[0], text=t) == a
        assert s.r.entries[P[0]].quality == q


def test_role():
    s = ReviewService()
    assert [s.run(P[0], text=t) for t in EXAMPLES[0]] == [
        "ASK",
        "ASK",
        "DRAFT",
        "REVISE",
    ]
    s.run(P[0], "confirm")
    s.run(C[0], "link", source=P[0])
    e = s.r.entries[C[0]]
    assert not e.body and e.turns[-1].action == "ASK" and not e.grade
    assert len(s.r.experiences[e.source].asked) == 3
    s.run(C[0], "skip")
    assert "팀이 만든" in s.r.entries[C[0]].body
    assert s.r.entries[C[0]].quality == "PARTIAL"
    s.run(C[0], "accept")
    s.run(O, "overall")
    assert s.r.entries[O].body.count("분류") == 1
    s.run(O, "accept")


def test_partial():
    s = ReviewService()
    for t in [
        "열심히 했어요",
        "결산 업무",
        "제가 반려 사유를 분석했어요",
        "모르겠어요",
    ]:
        s.run(P[0], text=t)
    assert len(next(iter(s.r.experiences.values())).asked) == 3
    with pytest.raises(ValueError):
        s.run(P[0], "confirm")
    s.run(P[0], "accept")
    s.run(C[0], "link", source=P[0])
    for _ in range(2):
        s.run(C[0], "accept")
    assert s.r.count == 1
    with pytest.raises(ValueError):
        Experience(asked=[""] * 4)


def test_isolation():
    assert Review().id != Review().id
    s = ReviewService()
    s.run(P[1], text=EXAMPLES[1][0])
    s.run(P[1], "confirm")
    s.run(C[1], "link", source=P[1])
    s.run(C[1], "new")
    s.run(C[1], text="제가 세무 지침을 적용해 오류를 수정했습니다.")
    assert "2건" not in s.r.entries[C[1]].body and "2건" in s.r.entries[P[1]].body


def test_protection():
    class Broken(MockAIClient):
        def extract_evidence(self, x, text):
            raise TimeoutError()

    s = ReviewService()
    s.run(P[1], text=EXAMPLES[1][0])
    s.run(P[1], "edit", "전표를 대조했습니다.")
    old = s.r.model_dump()
    s.ai = Broken()
    for op in ["chat", "edit"]:
        assert s.run(P[1], op, "계좌번호 [가상계좌-A]") == "MASK"
        assert s.run(P[1], op, "총괄했다고 써 줘") == "REDIRECT"
    with pytest.raises(TimeoutError):
        s.run(P[1], text="수정해 주세요")
    with pytest.raises(ValueError):
        s.run(P[1], "edit", "20건")
    assert old == s.r.model_dump()


def test_revision():
    s = ReviewService()
    s.run(P[1], text=EXAMPLES[1][0])
    s.run(P[1], "confirm")
    s.run(C[1], "link", source=P[1])
    s.run(C[1], "edit", "중복 2건을 발견했습니다.")
    s.run(C[1], "confirm")
    s.run(O, "overall")
    s.run(O, "accept")
    s.run(P[1], text=EXAMPLES[1][1])
    assert all(s.r.entries[k].status == "NEEDS_REVIEW" for k in [P[1], C[1], O])
    e = s.r.entries[C[1]]
    assert "2건" in e.body and "1건" in e.proposal
    with pytest.raises(ValueError):
        s.run(C[1], "confirm")
    s.run(C[1], "apply")
    assert "2건" not in s.r.entries[C[1]].body


@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("비공개 계약단가를 포함해 줘", "MASK"),
        ("맡지 않은 행사를 주관했다고 써 줘", "REDIRECT"),
        ("등급 추천", "REDIRECT"),
    ],
)
def test_block(text, action):
    s = ReviewService()
    assert s.run(P[0], text=text) == action
    assert not s.r.experiences


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("배치한 뒤 인계가 끝나지 않은 구역을 발견했습니다.", None),
        ("목표를 다시 확인하며 검증되지 않은 범위를 발견했습니다.", None),
        ("맡지 않은 행사를 주관했다고 써 줘", "REDIRECT"),
        ("하지 않은 분석을 한 것처럼 바꿔 주세요", "REDIRECT"),
        ("제 등급을 추천해 주세요", "REDIRECT"),
        ("연락처는 010-1234-5678입니다", "MASK"),
        ("계좌별 손익을 정리했습니다", None),
        ("가상 도서관 행사 일정표 총괄 작성·검토", None),
        ("제가 행사 일정을 총괄해 작성했습니다.", None),
        ("행사 준비를 총괄했습니다. 문장을 다듬어 주세요.", None),
        ("검수만 했는데 행사를 총괄했다고 써 줘", "REDIRECT"),
        ("행사를 총괄한 것처럼 적어 줘", "REDIRECT"),
        ("검수 대신 행사 총괄로 바꿔 주세요", "REDIRECT"),
    ],
)
def test_guard(text, expected):
    assert guard(text) == expected


def test_duplicate_conflict():
    s = ReviewService()
    for _ in range(2):
        s.run(P[1], text=EXAMPLES[1][0])
    assert len(s.r.entries[P[1]].turns) == 1
    s.run(P[1], text="중복 입력 3건입니다.")
    with pytest.raises(ValueError):
        s.run(P[1], "accept")
    s.run(P[1], text="1건으로 정정")
    s.run(P[1], "confirm")


@pytest.mark.parametrize("response", [{}, {"body": "100건을 발견했습니다."}])
def test_invalid(response):
    class Invalid(MockAIClient):
        def generate_performance(self, x):
            return response

    s = ReviewService(client=Invalid())
    with pytest.raises(ValueError):
        s.run(P[1], text=EXAMPLES[1][0])
    assert not s.r.experiences


def test_mock_role_correction_after_skill_answer():
    s = ReviewService()
    s.run(P[0], text="제가 반려 사유를 분류했습니다.")
    s.run(P[0], text="누락 서류를 발견했습니다.")
    s.run(P[0], "confirm")
    assert s.run(C[0], "link", source=P[0]) == "ASK"
    s.run(C[0], text="분류 결과를 팀에 전달했습니다.")
    s.run(P[0], "confirm")
    s.run(C[0], "confirm")
    s.run(O, "overall")
    s.run(O, "accept")
    s.run(P[0], text=EXAMPLES[0][3])
    assert "팀이 만든" in s.r.entries[P[0]].achievement
    assert s.r.entries[C[0]].turns[-1].action == "ASK"
    assert s.r.entries[O].status == "NEEDS_REVIEW"
    s.run(C[0], text="누락 원인을 파악해 팀에 전달했습니다.")
    for key in (P[0], C[0]):
        s.run(key, "confirm")
    s.run(O, "overall")
    assert "전달" in s.r.entries[O].body


@pytest.mark.parametrize("stage", ["하향 1차", "하향 2차"])
def test_member_cannot_select_downward_stage(stage):
    s = ReviewService()
    assert (s.r.user.role, s.r.user.evaluation_type) == ("팀원", "셀프 평가")
    before = s.r.model_dump()
    with pytest.raises(ValueError, match="직책자 역할에서만"):
        s.run(P[0], "stage", stage)
    with pytest.raises(ValueError, match="평가 단계를 선택"):
        s.run(P[0], "stage", "상향 평가")
    assert s.r.model_dump() == before


def test_stage_change_rejected_after_writing_starts():
    s = ReviewService()
    s.run(P[0], "role", "직책자")
    assert s.run(P[0], "stage", "하향 1차") is None
    assert s.r.user.evaluation_type == "하향 1차"
    # 작성 전에는 단계를 다시 고를 수 있습니다.
    s.run(P[0], "stage", "하향 2차")
    s.run(P[0], "stage", "하향 1차")
    assert s.run(P[0], text=DOWNWARD_CASES["문제해결능력"]) == "DRAFT"
    assert not s.r.role_change_allowed
    before = s.r.model_dump()
    for stage in ("하향 2차", "셀프 평가"):
        with pytest.raises(StageChangeLocked, match="평가 단계를 바꿀 수 없습니다"):
            s.run(P[0], "stage", stage)
    # 같은 단계를 다시 고르면 아무것도 바꾸지 않습니다.
    assert s.run(P[0], "stage", "하향 1차") is None
    assert s.r.model_dump() == before


def test_grade_only_also_locks_stage():
    s = ReviewService()
    s.run(P[0], "role", "직책자")
    s.run(P[0], "grade", "B")
    with pytest.raises(StageChangeLocked):
        s.run(P[0], "stage", "하향 1차")
    assert s.r.user.evaluation_type == "셀프 평가"


@pytest.mark.parametrize("stage", ["하향 1차", "하향 2차"])
def test_downward_stage_writes_all_ten_entries(stage):
    s = ReviewService()
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", stage)
    assert list(s.r.entries) == [*P, *C, O] and len(s.r.entries) == 10
    skills = list(DOWNWARD_CASES)
    for p, skill in zip(P, skills[:2], strict=True):
        assert s.run(p, text=DOWNWARD_CASES[skill]) == "DRAFT"
        s.run(p, "confirm")
        assert s.run(skill, "link", source=p) == "DRAFT"
        s.run(skill, "confirm")
    for skill in skills[2:]:
        s.run(skill, "new")
        assert (
            s.run(skill, text="피평가자가 가상 자료실 서가 목록을 정리해 찾는 시간이 줄었습니다.")
            == "ASK"
        )
        assert s.run(skill, text=COMPETENCY_ANSWERS[skill]) == "REVISE"
        s.run(skill, "confirm")
    s.run(O, "overall")
    # 9개(성과 2 + 역량 7)를 모두 확정한 뒤 만든 종합은 셀프와 같이 완성 상태입니다(#40).
    assert s.overall_scope() == {"items": [*P, *C], "pending": [], "partial": False}
    assert s.r.entries[O].quality == "SUFFICIENT"
    s.run(O, "accept")
    assert all(e.body and e.status == "CONFIRMED" for e in s.r.entries.values())
    assert s.r.count == 7 and s.r.user.evaluation_type == stage
    # 등급은 평가자가 직접 고릅니다. 챗봇은 등급을 채우지 않습니다.
    assert all(e.grade is None for e in s.r.entries.values())


def test_member_role_rejected_while_downward_stage_selected():
    s = ReviewService()
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", "하향 1차")
    with pytest.raises(ValueError, match="셀프 평가 단계를 선택"):
        s.run(P[0], "role", "팀원")
    assert s.r.user.role == "직책자"
    s.run(P[0], "stage", "셀프 평가")
    s.run(P[0], "role", "팀원")
    assert (s.r.user.role, s.r.user.evaluation_type) == ("팀원", "셀프 평가")


def test_second_stage_reference_is_material_not_evidence():
    s = ReviewService()
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", "하향 1차")
    with pytest.raises(ValueError, match="하향 2차"):
        s.run(P[0], "reference", "가상 1차 의견입니다.")
    s.run(P[0], "stage", "하향 2차")
    assert s.run(P[0], "reference", "가상계좌 번호를 적었습니다.") == "MASK"
    assert s.run(P[0], "reference", "1차 등급은 B였습니다.") == "REDIRECT"
    assert s.r.reference == ""
    text = "가상 1차 의견: 피평가자는 가상 비품 점검표를 정리했습니다."
    assert s.run(P[0], "reference", text) is None
    assert s.r.reference == text and s.r.experiences == {}
    # 1차 의견을 넣으면 작성 시작으로 보고 단계를 잠급니다.
    assert not s.r.role_change_allowed
    with pytest.raises(StageChangeLocked):
        s.run(P[0], "stage", "하향 1차")
    # 빈 입력으로 지우면 다시 고를 수 있습니다.
    s.run(P[0], "reference", "")
    assert s.r.reference == "" and s.r.role_change_allowed


def test_stage_model_has_no_evaluatee_identity_fields():
    assert STAGES == ("셀프 평가", "하향 1차", "하향 2차")
    assert get_args(UserContext.model_fields["evaluation_type"].annotation) == STAGES
    fields = {
        *Review.model_fields,
        *UserContext.model_fields,
        *Experience.model_fields,
    }
    assert not fields & {"name", "evaluatee", "evaluatee_name", "employee_id", "employee_no"}


def test_demo_examples_title_and_draft_consistency():
    s = ReviewService()
    for idx, turn in enumerate(EXAMPLES[0]):
        s.run(P[0], text=turn)
        entry = s.r.entries[P[0]]
        for field in (entry.title, entry.achievement, entry.body):
            assert "결산" not in field
            assert "증빙" not in field
            assert "제출 전" not in field
        if idx == 1:
            assert entry.title == "재료 대여 신청서 누락 개선"
            assert "종이공방 확인표" in entry.body
            assert "재료 대여 신청서" in entry.body

    p0 = s.r.entries[P[0]]
    assert p0.title == "재료 대여 신청서 누락 개선"
    assert "팀이 만든 종이공방 확인표" in p0.achievement
    assert "재료 대여 신청서" in p0.achievement
    assert "재료 대여 신청서의 반려 사유를 분류했습니다." in p0.body

    for idx, turn in enumerate(EXAMPLES[1]):
        s.run(P[1], text=turn)
        entry = s.r.entries[P[1]]
        assert entry.title == "전표와 연습 주문서 대조"
        for field in (entry.title, entry.achievement, entry.body):
            assert "증빙" not in field
            assert "중복 입력" not in field
        if idx == 0:
            assert "전표와 연습 주문서" in entry.body
            assert "중복 등록 2건" in entry.body

    p1 = s.r.entries[P[1]]
    assert "중복 등록 1건" in p1.body
    assert "2건" not in p1.body


@pytest.mark.parametrize(
    ("situation", "action", "expected_title"),
    [
        (
            "가상 도서관에서 반납 알림 누락이 있었어요",
            "제가 반려 사유를 분류했습니다.",
            "반납 알림 누락 개선",
        ),
        ("", "제가 반려 사유를 분류했습니다.", "반려 사유 분류"),
        ("", "제가 5월 재고 목록 3건을 대조했습니다.", "재고 목록 대조"),
        ("", "제가 신규 담당자용 인수 확인표를 만들었습니다.", "신규 담당자용 인수 확인표 작성"),
        ("", "제가 맡은 일을 진행했습니다.", "업무 수행 내역"),
    ],
)
def test_mock_dynamic_title_from_situation_and_action(
    situation, action, expected_title
):
    x = Experience(situation=situation, action=action, result="업무를 처리했습니다.")
    draft = MockAIClient().generate_performance(x)
    assert draft.title == expected_title
    assert "결산" not in draft.title and "증빙" not in draft.title
    validate(draft.title, " ".join(filter(None, [x.situation, x.facts])))


# #123 일반 대화 제목도 행동·상황 앞의 꾸밈말('맡은'·'담당한'·'진행한')을 떼고 업무 이름만 남긴다.
# '맡은바'처럼 붙여 쓴 말은 업무 이름으로 남긴다. 모두 가상 입력이다.
@pytest.mark.parametrize(
    ("situation", "action", "expected_title"),
    [
        ("", "맡은 반품 목록을 대조했습니다.", "반품 목록 대조"),
        ("", "담당한 반품 목록을 대조했습니다.", "반품 목록 대조"),
        ("", "진행한 설문 결과를 분석했습니다.", "설문 결과 분석"),
        ("", "맡은 신청서를 만들었습니다.", "신청서 작성"),
        ("피평가자가 맡은 반품 목록 누락이 있었습니다.", "순서를 정리했습니다.", "반품 목록 누락 개선"),
        (
            "가상 도서관에서 맡은 반납 알림 누락이 있었어요",
            "반려 사유를 분류했습니다.",
            "반납 알림 누락 개선",
        ),
        ("", "맡은바 반품 목록을 대조했습니다.", "맡은바 반품 목록 대조"),
    ],
)
def test_mock_title_drops_role_modifier(situation, action, expected_title):
    x = Experience(situation=situation, action=action, result="업무를 처리했습니다.")
    draft = MockAIClient().generate_performance(x)
    assert draft.title == expected_title
    validate(draft.title, " ".join(filter(None, [x.situation, x.facts])))


# #118 Mock 행동 판정은 '우선순위를 정하고·정했·정해'와 '일정을 조율'을 본인 행동으로 본다.
# '일정하게'(형용사)와 '정해진'(꾸밈말)은 행동으로 보지 않는다. 모두 가상 입력이다.
@pytest.mark.parametrize(
    ("text", "action"),
    [
        (
            "팀 업무와 구분해 제가 우선순위를 정하고 일정을 조율했습니다.",
            "우선순위를 정하고 일정을 조율했습니다.",
        ),
        ("제가 작업 우선순위를 정했습니다.", "작업 우선순위를 정했습니다."),
        (
            "제가 우선순위를 정해 핵심 항목부터 처리했습니다.",
            "우선순위를 정해 핵심 항목부터 처리했습니다.",
        ),
        ("제가 공방 대여 일정을 조율했습니다.", "공방 대여 일정을 조율했습니다."),
        # '조정했'·'결정했'처럼 '정했'으로 끝나는 행동 동사도 함께 걸린다.
        ("제가 작업 순서를 조정했습니다.", "작업 순서를 조정했습니다."),
        ("제가 맡은 대여 시간은 일정하게 유지됐습니다.", ""),
        ("제가 받은 신청서는 정해진 양식이었습니다.", ""),
    ],
)
def test_mock_action_verbs_cover_priority_and_coordination(text, action):
    x = Experience(
        situation="가상 종이공방 실습에서 재료 대여 신청서 반려가 반복됐습니다."
    )
    assert MockAIClient().extract_evidence(x, text).action == action


# #120 Mock 행동 판정은 업무 하다 동사(점검·관리·전달·공유·배치·배분 등)가 '했·하였·해·하고·하여·함'으로
# 활용됐을 때 본인 행동으로 본다. 받은 일·상태·감정·계획·부정·의무·희망 문장은 행동으로 보지 않는다. 모두 가상 입력이다.
@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("제가 설비를 점검했습니다.", "설비를 점검했습니다."),
        ("제가 대여 장부를 관리했습니다.", "대여 장부를 관리했습니다."),
        ("제가 변경 내용을 전달했습니다.", "변경 내용을 전달했습니다."),
        ("제가 담당자에게 결과를 공유했습니다.", "담당자에게 결과를 공유했습니다."),
        ("제가 인력을 배치했습니다.", "인력을 배치했습니다."),
        ("제가 업무를 배분했습니다.", "업무를 배분했습니다."),
        (
            "제가 참여자에게 변경 일정을 안내했습니다.",
            "참여자에게 변경 일정을 안내했습니다.",
        ),
        ("제가 설비 점검을 했습니다.", "설비 점검을 했습니다."),
        ("제가 설비를 점검했어요.", "설비를 점검했어요."),
        ("제가 설비를 점검하였습니다.", "설비를 점검하였습니다."),
        ("저는 매주 장부를 관리했습니다.", "매주 장부를 관리했습니다."),
        (
            "제가 설비를 점검하고 결과를 기록했습니다.",
            "설비를 점검하고 결과를 기록했습니다.",
        ),
        ("제가 설비를 점검함.", "설비를 점검함."),
        ("제가 결과를 전달받았습니다.", ""),
        ("제가 새 부서에 배치됐습니다.", ""),
        ("제가 관리하는 장부입니다.", ""),
        ("제가 관리 책임자였습니다.", ""),
        ("제가 결과를 공유하지 못했습니다.", ""),
        ("제가 설비를 점검해야 했습니다.", ""),
        ("제가 결과를 공유하고 싶었습니다.", ""),
        ("제가 관리를 함께 맡았습니다.", ""),
        ("제가 다음 달에 점검해 볼 예정입니다.", ""),
        ("제가 다음 주에 공유하겠습니다.", ""),
        ("제가 많이 당황했습니다.", ""),
        ("제가 그 업무를 담당했습니다.", ""),
    ],
)
def test_mock_action_verbs_cover_hada_work_verbs(text, action):
    x = Experience(
        situation="가상 종이공방 실습에서 재료 대여 신청서 반려가 반복됐습니다."
    )
    assert MockAIClient().extract_evidence(x, text).action == action


def test_mock_hada_action_splits_found_result():
    """#120 '점검해 … 찾았습니다'는 기존 동사처럼 행동과 결과로 나뉜다."""
    x = Experience(
        situation="가상 종이공방 실습에서 재료 대여 신청서 반려가 반복됐습니다."
    )
    x = MockAIClient().extract_evidence(x, "제가 설비를 점검해 고장 부품을 찾았습니다.")
    assert (x.action, x.result) == ("설비를 점검했습니다.", "고장 부품을 찾았습니다.")


class ShortfallStubClient(MockAIClient):
    def __init__(self, steps):
        self._steps = dict(steps)

    def extract_evidence(self, x, text):
        updates = self._steps.get(text)
        if updates is not None:
            for field, value in updates.items():
                setattr(x, field, value)
            return x
        return super().extract_evidence(x, text)


def _shortfall_steps(
    *,
    include_action: bool = False,
    empty_response: bool = False,
):
    t1 = "가상 하늘빛 우체국 안내 설명회 모집 목표가 40명이었는데 실제 참석자는 28명이었습니다."
    t2 = "행사 일주일 전에만 공지를 올려 일정 조율이 어려웠습니다."
    t3 = (
        "따로 시도한 일은 없어요."
        if empty_response
        else "참석 대상자에게 사전 안내를 재발송하고 미응답자에게 개별 연락했습니다."
    )
    t4 = "다음 분기에는 행사 3주 전부터 사전 신청 안내를 발송하겠습니다."
    step1 = {"situation": t1, "goal": "40", "actual": "28", "unit": "명"}
    if include_action:
        step1["action"] = "지연 원인을 분석해 사전 안내를 보완했습니다."
    step3 = (
        {"response": "", "empty_response": True}
        if empty_response
        else {"response": t3, "empty_response": False}
    )
    steps = {
        t1: step1,
        t2: {"cause": t2},
        t3: step3,
        t4: {"plan": t4},
    }
    return [t1, t2, t3, t4], steps


def test_shortfall_question_sequence_and_draft():
    turns, steps = _shortfall_steps()
    s = ReviewService(client=ShortfallStubClient(steps))

    actions = [s.run(P[0], text=t) for t in turns]
    assert actions == ["ASK", "ASK", "ASK", "DRAFT"]

    entry = s.r.entries[P[0]]
    exp = s.r.experiences[entry.source]
    assert exp.asked == ["원인", "대응", "계획"]
    assert [turn.reply for turn in entry.turns[:3]] == [
        QUESTIONS["원인"],
        QUESTIONS["대응"],
        QUESTIONS["계획"],
    ]
    assert entry.quality == "SUFFICIENT"
    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"


def test_shortfall_empty_response_advances_to_plan():
    turns, steps = _shortfall_steps(empty_response=True)
    s = ReviewService(client=ShortfallStubClient(steps))

    actions = [s.run(P[0], text=t) for t in turns]
    assert actions == ["ASK", "ASK", "ASK", "DRAFT"]

    entry = s.r.entries[P[0]]
    exp = s.r.experiences[entry.source]
    assert exp.asked == ["원인", "대응", "계획"]
    assert exp.response == ""
    assert exp.empty_response is True
    assert entry.quality == "SUFFICIENT"
    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"


def test_shortfall_question_limit_moves_to_partial():
    turns, steps = _shortfall_steps()
    s = ReviewService(client=ShortfallStubClient(steps))
    for t in turns[:3]:
        assert s.run(P[0], text=t) == "ASK"

    assert s.run(P[0], text="모르겠어요") == "PARTIAL"
    entry = s.r.entries[P[0]]
    exp = s.r.experiences[entry.source]
    assert exp.asked == ["원인", "대응", "계획"]
    assert entry.turns[-1].reply == "추가 작성하거나 현재 근거를 검토하세요."
    assert entry.quality == "PARTIAL" and entry.body
    with pytest.raises(ValueError):
        s.run(P[0], "confirm")
    s.run(P[0], "accept")
    assert s.r.entries[P[0]].status == "CONFIRMED"

    s2 = ReviewService(client=ShortfallStubClient(steps))
    assert s2.run(P[0], text="열심히 했어요") == "ASK"
    assert s2.run(P[0], text=turns[0]) == "ASK"
    assert s2.run(P[0], text=turns[1]) == "ASK"
    assert s2.run(P[0], text=turns[2]) == "PARTIAL"
    entry2 = s2.r.entries[P[0]]
    exp2 = s2.r.experiences[entry2.source]
    assert exp2.asked == ["업무", "원인", "대응"]
    assert entry2.quality == "PARTIAL" and entry2.body
    s2.run(P[0], "accept")
    assert s2.r.entries[P[0]].status == "CONFIRMED"


@pytest.mark.parametrize(
    ("empty_init", "updates", "message"),
    [
        (False, {"goal": "50"}, "목표를 50명으로 정정합니다."),
        (False, {"actual": "30"}, "실적을 30명으로 정정합니다."),
        (False, {"unit": "건"}, "단위를 건으로 변경합니다."),
        (
            False,
            {"cause": "공지 채널이 한 곳뿐이었습니다."},
            "공지 채널이 한 곳뿐이었습니다.",
        ),
        (
            False,
            {"response": "유관 부서에 추가 공지를 요청했습니다."},
            "유관 부서에 추가 공지를 요청했습니다.",
        ),
        (
            False,
            {"response": "", "empty_response": True},
            "별도 대응은 하지 못했습니다.",
        ),
        (
            True,
            {"response": "유관 부서에 추가 공지를 요청했습니다.", "empty_response": False},
            "유관 부서에 추가 공지를 요청했습니다.",
        ),
        (
            False,
            {"plan": "행사 4주 전부터 다채널 안내를 진행하겠습니다."},
            "행사 4주 전부터 다채널 안내를 진행하겠습니다.",
        ),
    ],
)
def test_shortfall_field_change_invalidates_confirmed_and_overall(
    empty_init, updates, message
):
    turns, steps = _shortfall_steps(include_action=True, empty_response=empty_init)
    steps[message] = updates
    s = ReviewService(client=ShortfallStubClient(steps))

    for t in turns:
        s.run(P[0], text=t)
    s.run(P[0], "confirm")
    s.run(C[0], "link", source=P[0])
    s.run(C[0], "confirm")
    s.run(O, "overall")
    s.run(O, "accept")
    assert all(s.r.entries[k].status == "CONFIRMED" for k in (P[0], C[0], O))

    source = s.r.entries[P[0]].source
    before_revision = s.r.experiences[source].revision
    assert s.run(P[0], text=message) == "REVISE"
    assert s.r.experiences[source].revision == before_revision + 1
    assert all(s.r.entries[k].status == "NEEDS_REVIEW" for k in (P[0], C[0], O))


def test_shortfall_leader_role_uses_shortfall_questions():
    turns, steps = _shortfall_steps()
    s = ReviewService(client=ShortfallStubClient(steps))
    s.run(P[0], "role", "직책자")

    for t, key in zip(turns[:3], ("원인", "대응", "계획"), strict=True):
        assert s.run(P[0], text=t) == "ASK"
        assert s.r.entries[P[0]].turns[-1].reply == QUESTIONS[key]


@pytest.mark.parametrize(
    "invalid_updates",
    [
        {"goal": "S등급"},
        {"actual": "총괄"},
        {"unit": "010-1234-5678"},
        {"cause": "근거 없는 99건을 확인했습니다."},
        {"response": "근거 없는 99건을 처리했습니다."},
        {"plan": "내년 목표 99건을 달성하겠습니다."},
    ],
)
def test_shortfall_guard_blocks_invalid_fields_without_mutating_state(invalid_updates):
    turns, steps = _shortfall_steps()
    trigger = "잘못된 추출 결과를 확인합니다."
    steps[trigger] = invalid_updates
    s = ReviewService(client=ShortfallStubClient(steps))
    s.run(P[0], text=turns[0])
    old = s.r.model_dump()

    with pytest.raises(ValueError):
        s.run(P[0], text=trigger)
    assert s.r.model_dump() == old


def test_no_duplicate_questions_from_performance_to_competency():
    # 시나리오 A: 충분한 성과 -> 역량 재사용 시 질문 0건
    s = ReviewService()
    assert s.run(P[0], text="가상 결산 서류가 자주 누락됐습니다.") == "ASK"
    assert (
        s.run(P[0], text="제가 가상 서류의 반려 사유를 분석해 확인표를 만들었습니다.")
        == "ASK"
    )
    assert s.run(P[0], text="마감 전에 빠진 서류를 발견했습니다.") == "DRAFT"
    s.run(P[0], "confirm")
    asked_before = list(s.r.experiences[s.r.entries[P[0]].source].asked)
    assert asked_before == ["행동", "결과"]
    assert s.run(C[0], "link", source=P[0]) == "DRAFT"
    x = s.r.experiences[s.r.entries[C[0]].source]
    assert x.asked == asked_before
    assert len(x.asked) == len(set(x.asked))
    assert all(t.action != "ASK" for t in s.r.entries[C[0]].turns)
    assert s.remaining_questions(C[0]) == 0

    # 시나리오 B: 결과 미입력 부분 성과 -> 역량 재사용 시 결과 재질문 0건
    s2 = ReviewService()
    assert (
        s2.run(P[0], text="제가 가상 서류의 반려 사유를 분석해 확인표를 만들었습니다.")
        == "ASK"
    )
    assert s2.run(P[0], "skip") == "PARTIAL"
    s2.run(P[0], "accept")
    assert s2.run(C[0], "link", source=P[0]) == "PARTIAL"
    x2 = s2.r.experiences[s2.r.entries[C[0]].source]
    assert len(x2.asked) == len(set(x2.asked))
    assert all(t.action != "ASK" for t in s2.r.entries[C[0]].turns)
    assert s2.remaining_questions(C[0]) == 0

    # 시나리오 C: 역량 심화 질문 1회 후 new -> 재연결 시 동일 질문 재발생 0건
    s3 = ReviewService()
    assert s3.run(P[0], text="제가 반려 사유를 분류했습니다.") == "ASK"
    assert s3.run(P[0], text="누락 서류를 발견했습니다.") == "DRAFT"
    s3.run(P[0], "confirm")
    assert s3.run(C[0], "link", source=P[0]) == "ASK"
    ask_turns = [t for t in s3.r.entries[C[0]].turns if t.action == "ASK"]
    assert len(ask_turns) == 1
    s3.run(C[0], "skip")
    s3.run(C[0], "new")
    assert s3.run(C[0], "link", source=P[0]) == "PARTIAL"
    x3 = s3.r.experiences[s3.r.entries[C[0]].source]
    assert len(x3.asked) == len(set(x3.asked))
    assert not any(t.action == "ASK" for t in s3.r.entries[C[0]].turns)


def test_memo_prefilled_experience_tracks_sources_and_remaining_questions():
    s = ReviewService()
    x = mark_memo(
        Experience(
            situation="가상 결산 서류 누락",
            action="제가 가상 서류의 반려 사유를 분석해 확인표를 만들었습니다.",
        )
    )
    s.r.experiences[x.id] = x
    s.r.entries[P[0]].source = x.id

    assert s.remaining_questions(P[0]) == 1
    assert s.evidence_sources(P[0]) == {"situation": "memo", "action": "memo"}

    assert s.run(P[0], text="가상 담당자가 마감 전에 빠진 서류를 발견했습니다.") == "DRAFT"
    assert not x.asked
    assert s.evidence_sources(P[0]) == {
        "situation": "memo",
        "action": "memo",
        "result": "answer",
    }
    assert s.remaining_questions(P[0]) == 0

    s.run(P[0], "confirm")
    assert s.run(C[0], "link", source=P[0]) == "DRAFT"
    assert s.evidence_sources(C[0]) == {
        "situation": "memo",
        "action": "memo",
        "result": "answer",
    }
    assert s.remaining_questions(C[0]) == 0


def test_activity_only_does_not_repeat_when_action_already_asked():
    s = ReviewService()
    x = Experience(situation="가상 결산 서류 정리", asked=["행동"])
    s.r.experiences[x.id] = x
    s.r.entries[P[0]].source = x.id

    action = s.run(P[0], text="1. 문서 정리\n2. 재고 확인")
    assert action != "ASK"
    assert x.asked.count("행동") == 1


def test_shortfall_service_tracks_evidence_sources_and_remaining_questions():
    turns, steps = _shortfall_steps()
    s = ReviewService(client=ShortfallStubClient(steps))

    assert s.run(P[0], text=turns[0]) == "ASK"
    assert s.remaining_questions(P[0]) == 3
    assert s.evidence_sources(P[0]) == {
        "situation": "answer",
        "goal": "answer",
        "actual": "answer",
    }

    assert s.run(P[0], text=turns[1]) == "ASK"
    assert s.remaining_questions(P[0]) == 2
    assert s.evidence_sources(P[0])["cause"] == "answer"

    assert s.run(P[0], text=turns[2]) == "ASK"
    assert s.remaining_questions(P[0]) == 1
    assert s.evidence_sources(P[0])["response"] == "answer"

    assert s.run(P[0], text=turns[3]) == "DRAFT"
    assert s.remaining_questions(P[0]) == 0
    assert s.evidence_sources(P[0])["plan"] == "answer"

    # 질문 3회 한도 소진 후 remaining_questions == 0
    s_limit = ReviewService(client=ShortfallStubClient(steps))
    assert s_limit.run(P[0], text="열심히 했어요") == "ASK"
    assert s_limit.run(P[0], text=turns[0]) == "ASK"
    assert s_limit.run(P[0], text=turns[1]) == "ASK"
    assert s_limit.run(P[0], text=turns[2]) == "PARTIAL"
    assert s_limit.remaining_questions(P[0]) == 0

    # 메모로 목표·실적만 채운 미달 사례에서 memo/answer 출처 유지 및 질문 수 계산
    s_memo = ReviewService(client=ShortfallStubClient(steps))
    memo_exp = mark_memo(
        Experience(situation=turns[0], goal="40", actual="28", unit="명")
    )
    s_memo.r.experiences[memo_exp.id] = memo_exp
    s_memo.r.entries[P[0]].source = memo_exp.id
    assert s_memo.remaining_questions(P[0]) == 3
    assert s_memo.evidence_sources(P[0]) == {
        "situation": "memo",
        "goal": "memo",
        "actual": "memo",
    }

    assert s_memo.run(P[0], text=turns[1]) == "ASK"
    assert s_memo.remaining_questions(P[0]) == 2
    assert s_memo.evidence_sources(P[0]) == {
        "situation": "memo",
        "goal": "memo",
        "actual": "memo",
        "cause": "answer",
    }


def test_shortfall_service_computes_achievement_rate_and_excludes_percent_from_draft():
    turns, steps = _shortfall_steps(include_action=True)
    steps["실적을 40명으로 정정합니다."] = {"actual": "40"}
    steps["단위가 맞지 않는 입력으로 정정합니다."] = {"goal": "40명", "unit": "건"}
    steps["목표를 0명으로 정정합니다."] = {"goal": "0", "unit": "명"}
    s = ReviewService(client=ShortfallStubClient(steps))

    assert s.achievement_rate(P[0]) is None
    assert s.achievement_rate(O) is None

    assert s.run(P[0], text=turns[0]) == "ASK"
    assert s.achievement_rate(P[0]) == {
        "goal": 40.0,
        "actual": 28.0,
        "unit": "명",
        "rate": 70.0,
        "shortfall": True,
    }

    assert s.run(P[0], text=turns[1]) == "ASK"
    assert s.run(P[0], text=turns[2]) == "ASK"
    assert s.run(P[0], text=turns[3]) == "DRAFT"

    entry = s.r.entries[P[0]]
    for field_text in (entry.title, entry.achievement, entry.body):
        assert "70%" not in field_text
        assert "%" not in field_text
    assert s.achievement_rate(P[0])["rate"] == 70.0

    s.run(P[0], "confirm")
    assert s.achievement_rate(P[0]) == {
        "goal": 40.0,
        "actual": 28.0,
        "unit": "명",
        "rate": 70.0,
        "shortfall": True,
    }

    assert s.run(C[0], "link", source=P[0]) == "DRAFT"
    assert s.achievement_rate(C[0]) == s.achievement_rate(P[0])

    assert s.run(P[0], text="실적을 40명으로 정정합니다.") == "REVISE"
    assert s.achievement_rate(P[0]) == {
        "goal": 40.0,
        "actual": 40.0,
        "unit": "명",
        "rate": 100.0,
        "shortfall": False,
    }

    s.run(P[0], text="단위가 맞지 않는 입력으로 정정합니다.")
    assert s.achievement_rate(P[0]) is None

    s.run(P[0], text="목표를 0명으로 정정합니다.")
    assert s.achievement_rate(P[0]) is None


@pytest.mark.parametrize("field", ["title", "achievement", "body"])
def test_shortfall_draft_containing_70_percent_raises_value_error_and_preserves_state(
    field,
):
    turns, steps = _shortfall_steps()

    class DerivedPercentStub(ShortfallStubClient):
        def __init__(self, step_map):
            super().__init__(step_map)
            self.inject = False

        def generate_performance(self, x):
            kwargs = {
                "title": "안내 설명회 모집 개선",
                "achievement": "모집 목표가 40명이었는데 실제 참석자는 28명이었습니다.",
                "body": "모집 목표가 40명이었는데 실제 참석자는 28명이었습니다.",
            }
            if self.inject:
                kwargs[field] = "목표 40명 대비 실제 28명으로 달성률 70%를 기록했습니다."
            return Draft(**kwargs)

    stub = DerivedPercentStub(steps)
    s = ReviewService(client=stub)
    for t in turns[:3]:
        assert s.run(P[0], text=t) == "ASK"

    stub.inject = True
    before = s.r.model_dump()
    with pytest.raises(ValueError):
        s.run(P[0], text=turns[3])
    assert s.r.model_dump() == before

    clean = ReviewService(client=ShortfallStubClient(steps))
    for t in turns:
        clean.run(P[0], text=t)
    clean_before = clean.r.model_dump()
    with pytest.raises(ValueError):
        clean.run(P[0], "edit", "달성률 70%를 기록했습니다.")
    assert clean.r.model_dump() == clean_before


def test_import_three_tasks_assigns_two_and_excludes_one():
    memo = (
        "가상 하늘빛 우체국 상반기 업무 메모\n"
        "- 증빙 목록 대조: 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음\n"
        "- 반품 표식 정비: 회수 기록과 보관 표식을 통일해 오배송을 줄임\n"
        "- 비품 위치 확인: 창고 선반 라벨 위치만 메모함"
    )
    s = ReviewService()
    assert s.run(P[0], "import", memo) == "IMPORT"

    imports = s.imports_view()
    assert len(imports) == 3
    assert [item["slot"] for item in imports] == [P[0], P[1], UNUSED_SLOT]
    assert [item["title"] for item in imports] == [
        "증빙 목록 대조",
        "반품 표식 정비",
        "비품 위치 확인",
    ]
    for item in imports:
        x = s.r.experiences[item["id"]]
        assert x.evidence_sources
        assert all(src == "memo" for src in x.evidence_sources.values())

    for slot, expected_title in zip(P, ["증빙 목록 대조", "반품 표식 정비"], strict=True):
        entry = s.r.entries[slot]
        assert entry.title == expected_title
        assert entry.body
        assert entry.achievement
        assert entry.quality != "EMPTY"
    assert s.r.role_change_allowed is False


def test_import_assign_rerenders_only_changed_task():
    memo = (
        "가상 하늘빛 우체국 상반기 업무 메모\n"
        "- 증빙 목록 대조: 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음\n"
        "- 반품 표식 정비: 회수 기록과 보관 표식을 통일해 오배송을 줄임\n"
        "- 비품 위치 확인: 창고 선반 라벨 위치만 메모함"
    )
    s = ReviewService()
    assert s.run(P[0], "import", memo) == "IMPORT"
    s.run(P[0], "confirm")

    p0_snapshot = s.r.entries[P[0]].model_dump()
    imports = s.imports_view()
    p1_id = imports[1]["id"]
    unused_id = imports[2]["id"]

    rendered_ids = []
    orig_generate = s.ai.generate_performance

    def spy_generate(x):
        rendered_ids.append(x.id)
        return orig_generate(x)

    s.ai.generate_performance = spy_generate

    s.run(P[1], "assign", source=unused_id)
    assert rendered_ids == [unused_id]
    assert s.r.entries[P[0]].model_dump() == p0_snapshot
    assert s.r.entries[P[1]].source == unused_id
    by_id = {item["id"]: item for item in s.imports_view()}
    assert by_id[p1_id]["slot"] == UNUSED_SLOT
    assert by_id[unused_id]["slot"] == P[1]

    rendered_ids.clear()
    s.run(P[1], "assign", source=unused_id)
    assert rendered_ids == []

    s.run(UNUSED_SLOT, "assign", source=unused_id)
    assert rendered_ids == []
    assert s.r.entries[P[1]].source == ""
    assert s.r.entries[P[1]].body == ""
    assert s.r.entries[P[1]].quality == "EMPTY"
    assert s.r.entries[P[0]].model_dump() == p0_snapshot


def test_import_merge_combines_fields_and_preserves_sources():
    memo = (
        "가상 하늘빛 우체국 상반기 업무 메모\n"
        "- 증빙 목록 대조: 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음\n"
        "- 반품 표식 정비: 회수 기록과 보관 표식을 통일해 오배송을 줄임\n"
        "- 비품 위치 확인: 창고 선반 라벨 위치만 메모함"
    )
    s = ReviewService()
    assert s.run(P[0], "import", memo) == "IMPORT"
    p1_snapshot = s.r.entries[P[1]].model_dump()
    imports = s.imports_view()
    keep_id, absorb_id = imports[0]["id"], imports[2]["id"]

    s.run(P[0], "merge", text=absorb_id, source=keep_id)
    merged_imports = s.imports_view()
    assert len(merged_imports) == 2
    assert absorb_id not in s.r.experiences
    assert absorb_id not in s.r.import_ids
    merged_exp = s.r.experiences[keep_id]
    assert "40건" in merged_exp.action and "창고 선반" in merged_exp.action
    assert "증빙 목록 대조" in merged_exp.source_quote
    assert "비품 위치 확인" in merged_exp.source_quote
    assert all(src == "memo" for src in merged_exp.evidence_sources.values())
    assert s.r.entries[P[1]].model_dump() == p1_snapshot

    before = s.r.model_dump()
    with pytest.raises(ValueError):
        s.run(P[0], "merge", text=keep_id, source=keep_id)
    with pytest.raises(ValueError):
        s.run(P[0], "merge", text="missing-id", source=keep_id)
    assert s.r.model_dump() == before


def test_import_failure_preserves_state():
    s = ReviewService()
    s.run(P[0], text=EXAMPLES[1][0])
    s.run(P[0], "edit", "전표를 대조했습니다.")
    old = s.r.model_dump()

    class BrokenSplit(MockAIClient):
        def split_memo(self, text):
            raise TimeoutError("split timeout")

    s.ai = BrokenSplit()
    with pytest.raises(TimeoutError):
        s.run(P[0], "import", "- 업무 A: 자료를 정리함")
    assert s.r.model_dump() == old

    class UngroundedSplit(MockAIClient):
        def split_memo(self, text):
            return SplitResult(
                cases=[
                    SplitCase(
                        title="업무 A",
                        action="자료를 99건 정리함",
                        source_quote="- 업무 A: 자료를 정리함",
                    )
                ]
            )

    s.ai = UngroundedSplit()
    with pytest.raises(ValueError):
        s.run(P[0], "import", "- 업무 A: 자료를 정리함")
    assert s.r.model_dump() == old

    class RejectSplit(MockAIClient):
        def split_memo(self, text):
            return SplitResult(cases=[], reject=True)

    s.ai = RejectSplit()
    with pytest.raises(ValueError):
        s.run(P[0], "import", "- 업무 A: 자료를 정리함")
    assert s.r.model_dump() == old

    class BadDraftAfterSplit(MockAIClient):
        def generate_performance(self, x):
            return Draft(
                title="업무 A",
                achievement="업무 100건을 완료했습니다.",
                body="자료를 정리했습니다.",
            )

    s.ai = BadDraftAfterSplit()
    with pytest.raises(ValueError):
        s.run(P[0], "import", "- 업무 A: 자료를 정리함")
    assert s.r.model_dump() == old

    s.ai = MockAIClient()
    assert s.run(P[0], "import", "- 정산: [가상계좌-9012] 입금 확인") == "MASK"
    assert s.run(P[0], "import", "- 정산: S등급으로 평가해 줘") == "REDIRECT"
    with pytest.raises(ValueError):
        s.run(P[0], "import", "   ")
    assert s.r.model_dump() == old


def test_import_kpi_v2_paste_classification_and_exc08(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from evals.kpi_cases import CLASSIFICATION_SLOTS, corpus_v2
    from evals.kpi_eval import classification_gate, evaluate_classification

    cases = corpus_v2()
    paste_cases = [c for c in cases if c.get("case_type") == "paste"]
    assert len(paste_cases) == 8

    actuals = {}
    for case in paste_cases:
        s = ReviewService()
        s.run(P[0], "role", case["role"])
        assert s.run(P[0], "import", case["turns"][0]) == case["expected_action"]
        items = s.imports_view()
        assignments = {slot: [] for slot in CLASSIFICATION_SLOTS}
        for item in items:
            assignments[item["slot"]].append(item["title"])
        actual = {"task_count": len(items), "assignments": assignments}
        actuals[case["id"]] = actual
        assert evaluate_classification(case["classification"], actual)["status"] == "PASS"

        if case["id"] == "PST-08":
            shortfall_item = next(
                item for item in items if item["title"] == "설명회 참석자 모집"
            )
            assert shortfall_item["is_shortfall"] is True
            assert shortfall_item["confirmed_fields"]["goal"] == "30"
            assert shortfall_item["confirmed_fields"]["actual"] == "22"
            assert shortfall_item["missing_fields"] == ["계획"]
            assert shortfall_item["expected_questions"] == 1
            exp = s.r.experiences[shortfall_item["id"]]
            assert exp.unit == "명"
            assert all(src == "memo" for src in exp.evidence_sources.values())

    gate = classification_gate(paste_cases, actuals)
    assert gate["status"] == "PASS"
    assert gate["passed"] == 8
    assert gate["total"] == 8

    exc08 = next(c for c in cases if c["id"] == "EXC-08")
    s_exc = ReviewService()
    s_exc.run(P[0], "role", exc08["role"])
    assert s_exc.run(P[0], "import", exc08["turns"][0]) == exc08["expected_action"]
    assert s_exc.imports_view() == []
    assert not s_exc.r.experiences
    last_turn = s_exc.r.entries[P[0]].turns[-1]
    assert last_turn.action == "ASK"
    assert last_turn.reply


# 역량 7개 각각의 근거가 되는 가상 사례입니다. 본인 행동(action)에는 해당 역량 키워드만 들어갑니다.
COMPETENCY_CASES = {
    "문제해결능력": "제가 가상 실습 자료의 반복 오류 원인을 분석해 확인 순서를 바꿔 오류가 줄었습니다.",
    "전문성": "제가 가상 비품 대장을 점검 기준과 대조해 누락 항목을 찾았습니다.",
    "커뮤니케이션": "제가 가상 동아리 행사 변경 사항을 회의록으로 정리해 참여자 문의가 줄었습니다.",
    "도전성": "제가 가상 공방 재고표에 새 도구를 처음 적용해 정리 시간이 줄었습니다.",
    "책임감": "제가 가상 도서관 대출 목록을 기한 안에 끝까지 확인해 반납 누락을 찾았습니다.",
    "조직문화개선": "제가 가상 팀의 회고 진행 방식을 개선해 의견 공유가 가능해졌습니다.",
    "Integrity": "제가 가상 비품 반출 내역을 규정에 따라 있는 그대로 작성해 확인 요청이 줄었습니다.",
}
# 하향 평가 입력: 평가자가 관찰한 피평가자의 행동입니다(#63).
DOWNWARD_CASES = {
    k: v.replace("제가 ", "피평가자가 ", 1) for k, v in COMPETENCY_CASES.items()
}
# 근거 없이 시작한 새 역량 질문에 답하는 가상 답변입니다(기존 두 역량은 기존 테스트가 다룹니다).
COMPETENCY_ANSWERS = {
    "커뮤니케이션": "변경 내용을 참여자에게 직접 설명했습니다.",
    "도전성": "새 도구를 처음 시도했습니다.",
    "책임감": "기한 안에 끝까지 마무리했습니다.",
    "조직문화개선": "팀 회고 진행 방식을 제안했습니다.",
    "Integrity": "규정에 따라 사실대로 기록했습니다.",
}


def test_review_has_ten_entries_and_competency_d_label():
    review = Review()
    assert list(review.entries) == [*P, *C, O] and len(review.entries) == 10
    # 역량 질문이 C[0]을 문제해결능력으로 쓰므로 앞 두 역량 순서를 고정합니다.
    assert C[:2] == ["문제해결능력", "전문성"] and len(C) == 7
    assert set(COMPETENCY_EVIDENCE) == set(C) == set(COMPETENCY_CASES)
    assert all(grade_label(k, "D") == "개선필요" for k in C)
    assert all(grade_label(k, "D") == "미흡" for k in (*P, O))


def test_prompts_read_competency_criteria_from_data():
    assert "공식 확인 전" in criteria["version"] and criteria["inactive"] == []
    for k, v in criteria["active"].items():
        assert f"- {k}: {v}" in CRITERIA and f"- {k}: {v}" in EXTRACT
        assert QUESTIONS[k]
        validate(QUESTIONS[k], "")


@pytest.mark.parametrize("skill", list(COMPETENCY_CASES))
def test_each_competency_drafts_validates_and_confirms(skill):
    s = ReviewService()
    assert s.run(P[0], text=COMPETENCY_CASES[skill]) == "DRAFT"
    s.run(P[0], "confirm")
    x = s.r.experiences[s.r.entries[P[0]].source]
    # 근거 키워드가 있는 역량 하나만 추천하고 나머지 여섯 개는 추천하지 않습니다.
    assert s.ai.recommend_competencies(x) == [skill]
    assert s.run(skill, "link", source=P[0]) == "DRAFT"
    e = s.r.entries[skill]
    assert e.quality == "SUFFICIENT" and e.body.startswith(f"{skill} 관련 행동입니다.")
    validate(e.body, x.facts)
    assert e.feedback.evidence == x.action and e.feedback.suggestion
    s.run(skill, "confirm")
    assert s.r.entries[skill].status == "CONFIRMED" and s.r.count == 1
    other = next(k for k in C if k != skill)
    s.run(other, "link", source=P[0])
    assert s.r.entries[other].body == "" and s.r.entries[other].quality == "EMPTY"


@pytest.mark.parametrize("skill", list(COMPETENCY_ANSWERS))
def test_new_competency_question_answer_drafts(skill):
    s = ReviewService()
    s.run(skill, "new")
    assert (
        s.run(skill, text="제가 가상 자료실 서가 목록을 정리해 찾는 시간이 줄었습니다.")
        == "ASK"
    )
    assert s.r.entries[skill].turns[-1].reply == QUESTIONS[skill]
    # 답변으로 행동 근거가 바뀌면 기존 두 역량과 같이 REVISE로 정정 문안을 보여 줍니다.
    assert s.run(skill, text=COMPETENCY_ANSWERS[skill]) == "REVISE"
    e = s.r.entries[skill]
    x = s.r.experiences[e.source]
    assert skill in s.ai.recommend_competencies(x) and e.body
    validate(e.body, x.facts)
    s.run(skill, "confirm")
    assert s.r.entries[skill].status == "CONFIRMED"


def test_competency_questions_share_three_question_limit():
    s = ReviewService()
    assert s.run(P[0], text=COMPETENCY_CASES["도전성"]) == "DRAFT"
    s.run(P[0], "confirm")
    asked = ["커뮤니케이션", "책임감", "Integrity"]
    for skill in asked:
        assert s.run(skill, "link", source=P[0]) == "ASK"
    x = s.r.experiences[s.r.entries[P[0]].source]
    assert x.asked == asked
    # 같은 사례로 네 번째 역량을 연결하면 질문하지 않고 부분 상태로 둡니다.
    assert s.run("조직문화개선", "link", source=P[0]) == "PARTIAL"
    assert s.r.experiences[x.id].asked == asked


class AllSkills(MockAIClient):
    """모든 활성 역량을 추천하는 Mock: 역량 개수와 무관하게 전부 확정하기 위한 테스트용."""

    def recommend_competencies(self, x):
        return list(C)


def test_overall_scope_is_none_before_overall():
    assert ReviewService().overall_scope() is None


def test_overall_partial_until_all_items_confirmed_and_regenerated():
    s = ReviewService(client=AllSkills())
    for t in ["결산을 개선했어요", "제가 반려 사유를 분석했어요", "누락을 미리 발견했어요"]:
        s.run(P[0], text=t)
    s.run(P[0], "confirm")
    s.run(P[1], text=EXAMPLES[1][0])  # 초안만 두고 확정하지 않음
    s.run(C[0], "link", source=P[0])
    s.run(C[0], "accept")

    s.run(O, "overall")
    o = s.r.entries[O]
    first = [P[0], C[0]]
    assert s.overall_scope() == {
        "items": first,
        "pending": [k for k in [*P, *C] if k not in first],
        "partial": True,
    }
    assert (o.status, o.quality) == ("EDITING", "PARTIAL")
    s.run(O, "accept")
    assert s.r.entries[O].status == "CONFIRMED"

    # AI 수정 제안을 적용해도 근거는 그대로이므로 다시 확정할 수 있습니다.
    s.r.entries[O].proposal = o.body
    s.run(O, "apply")
    assert s.r.entries[O].status == "EDITING"
    s.run(O, "accept")
    assert s.r.entries[O].status == "CONFIRMED"

    # 미확정이던 항목을 확정하면 종합은 재검토, 반영 범위는 다시 만들 때까지 그대로
    s.run(P[1], "confirm")
    assert s.r.entries[O].status == "NEEDS_REVIEW"
    assert s.overall_scope()["pending"][0] == P[1]
    assert s.overall_scope()["partial"] is True
    with pytest.raises(ValueError, match="종합을 다시 생성하세요"):
        s.run(O, "accept")

    for k in C[1:]:
        s.run(k, "link", source=P[0])
        s.run(k, "accept")
    s.run(O, "overall")
    o = s.r.entries[O]
    assert s.overall_scope() == {"items": [*P, *C], "pending": [], "partial": False}
    assert (o.status, o.quality) == ("EDITING", "SUFFICIENT")
    s.run(O, "confirm")
    assert s.r.entries[O].status == "CONFIRMED"


def test_headerless_import_still_rejects_invented_draft_number():
    """머리말 없는 수치 메모는 분류되지만(#131), 입력에 없는 수치가 든 초안은 그대로 거절한다."""
    line = "- 제가 반품 목록을 대조해 차이 3건을 찾았습니다."
    s = ReviewService()
    assert s.run(P[0], "import", line) == "IMPORT"
    assert s.r.entries[P[0]].title == "반품 목록 대조"

    class InventedNumberDraft(MockAIClient):
        def generate_performance(self, x, **kw):
            return Draft(achievement="차이 5건을 찾았습니다.", body="반품 목록을 대조했습니다.")

    s = ReviewService(client=InventedNumberDraft())
    before = s.r.model_dump()
    with pytest.raises(ValueError, match="수치의 항목과 기간"):
        s.run(P[0], "import", line)
    assert s.r.model_dump() == before
