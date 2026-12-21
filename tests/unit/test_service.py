import pytest

from review_chatbot.ai.mock import MockAIClient
from review_chatbot.domain.models import C, Experience, O, P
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
