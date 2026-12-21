import pytest

from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.prompts import QUESTIONS
from review_chatbot.ai.schemas import Draft
from review_chatbot.domain.models import C, Experience, O, P
from review_chatbot.policies.evidence import mark_memo
from review_chatbot.policies.safety import guard, validate
from review_chatbot.services.review import ReviewService
from review_chatbot.storage.session import SessionRepository
from review_chatbot.ui.chat import EXAMPLES


def test_progressive():
    s = ReviewService()
    for t, a, q in zip(
        ["결산을 개선했어요", "제가 반려 사유를 분석했어요", "누락을 미리 발견했어요"],
        ["ASK", "ASK", "DRAFT"],
        ["EMPTY", "PARTIAL", "SUFFICIENT"],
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
    a, b = SessionRepository({}), SessionRepository({})
    assert a.read().id != b.read().id
    s = ReviewService(a.read())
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
