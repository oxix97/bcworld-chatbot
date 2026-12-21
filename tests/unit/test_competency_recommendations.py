"""성과 확정 후 활성 역량 전체 일괄 추천과 link_all 검증(#39).

역량 목록과 개수는 data/competencies.json의 active(C)에서 읽고 숫자를 고정하지 않습니다.
입력은 모두 이 파일에서 새로 지은 가상 사례입니다.
"""

import pytest

from review_chatbot.ai.mock import MockAIClient
from review_chatbot.domain.models import ALL_COMPETENCIES, C, Experience, P
from review_chatbot.policies.evidence import MAX_QUESTIONS, mark_memo
from review_chatbot.services.review import RECOMMENDATION_STATUS, ReviewService

# 성과 1: 커뮤니케이션(공유)·도전성(새 도구, 처음) 근거. 성과 2: 문제해결능력(반려)·책임감(기한) 근거.
# 성과 2의 본인 행동은 '분류'만 있어 문제해결능력은 질문이 필요합니다.
CASE_1 = "제가 가상 공방 재고표에 새 도구를 처음 적용하고 변경 사항을 참여자에게 공유해 정리 시간이 줄었습니다."
CASE_2 = "제가 가상 동아리 신청서의 반려 사유를 기한 안에 분류해 누락 신청서를 찾았습니다."
EXPECTED = {
    "커뮤니케이션": ("ready", P[0]),
    "도전성": ("ready", P[0]),
    "책임감": ("ready", P[1]),
    "문제해결능력": ("ask", P[1]),
}
ROW_KEYS = {
    "competency",
    "status",
    "label",
    "source",
    "experience_id",
    "title",
    "evidence",
    "evidence_count",
    "gap",
    "partial",
    "remaining_questions",
    "linked",
    "next_op",
}


class AllSkills(MockAIClient):
    """모든 활성 역량을 추천하는 Mock: 한 사례에 여러 역량이 몰릴 때의 질문 한도 공유를 확인합니다."""

    def recommend_competencies(self, x):
        return list(C)


def confirmed(s, p, text):
    assert s.run(p, text=text) == "DRAFT"
    s.run(p, "confirm")
    return s.r.experiences[s.r.entries[p].source]


def confirmed_case(s, p, **fields):
    """질문 이력(asked)과 근거 필드를 정해 둔 확정 성과를 직접 만듭니다."""
    x = mark_memo(Experience(**fields))
    s.r.experiences[x.id] = x
    e = s.r.entries[p]
    e.source, e.title, e.body = x.id, f"{p} 가상 사례", "가상 사례 본문입니다."
    e.status, e.quality = "CONFIRMED", "SUFFICIENT"
    return x


def both_confirmed():
    s = ReviewService()
    confirmed(s, P[0], CASE_1)
    confirmed(s, P[1], CASE_2)
    return s


def rows(s):
    return {item["competency"]: item for item in s.competency_recommendations()["items"]}


def test_none_until_every_performance_is_confirmed():
    s = ReviewService()
    assert s.competency_recommendations() is None
    confirmed(s, P[0], CASE_1)
    assert s.competency_recommendations() is None
    confirmed(s, P[1], CASE_2)
    plan = s.competency_recommendations()
    assert sorted(item["competency"] for item in plan["items"]) == sorted(C)
    assert sum(plan["counts"].values()) == len(C)
    # 성과 하나를 다시 확인 상태로 되돌리면 일괄 추천도 다시 숨깁니다.
    s.run(P[1], text="누락 신청서 3건을 찾았습니다.")
    assert s.r.entries[P[1]].status == "NEEDS_REVIEW"
    assert s.competency_recommendations() is None


def test_one_response_has_status_and_case_for_every_active_competency():
    s = both_confirmed()
    plan = s.competency_recommendations()
    items = plan["items"]
    assert all(set(item) == ROW_KEYS for item in items)
    for item in items:
        status, source = EXPECTED.get(item["competency"], ("none", None))
        assert (item["status"], item["source"]) == (status, source), item
        assert item["label"] == RECOMMENDATION_STATUS[status]
        if status == "none":
            # 근거가 없으면 억지로 연결하지 않고 새 경험 입력으로 안내합니다.
            assert item["experience_id"] is None and item["evidence"] == ""
            assert item["next_op"] == "new" and item["remaining_questions"] == 0
        else:
            x = s.r.experiences[s.r.entries[source].source]
            assert item["experience_id"] == x.id and item["evidence"] == x.action
            assert item["next_op"] == "link" and not item["linked"]
    order = list(RECOMMENDATION_STATUS)
    assert [order.index(i["status"]) for i in items] == sorted(order.index(i["status"]) for i in items)
    assert plan["counts"] == {"ready": 3, "ask": 1, "none": len(C) - len(EXPECTED)}
    assert rows(s)["문제해결능력"]["gap"] == "문제해결능력"
    assert rows(s)["문제해결능력"]["remaining_questions"] == MAX_QUESTIONS - 1


@pytest.mark.parametrize(
    ("first_fields", "expected_source"),
    [(3, P[1]), (6, P[0])],
    ids=["more-evidence-wins", "tie-keeps-performance-order"],
)
def test_picks_case_with_most_evidence_then_performance_order(first_fields, expected_source):
    s = ReviewService()
    base = {"action": "가상 회의록을 정리해 공유했습니다.", "result": "문의가 줄었습니다."}
    extra = {"situation": "가상 행사 일정이 바뀌었습니다.", "task": "변경 안내를 맡았습니다.",
             "team_action": "팀은 안내문을 함께 검토했습니다.", "plan": "다음 행사에도 같은 방식으로 공유하겠습니다."}
    first = dict(base, **dict(list(extra.items())[: first_fields - 2]))
    confirmed_case(s, P[0], **first)
    confirmed_case(s, P[1], **base, **extra)
    assert rows(s)["커뮤니케이션"]["source"] == expected_source


@pytest.mark.parametrize("used", range(MAX_QUESTIONS + 1))
def test_competencies_on_one_case_share_question_limit(used):
    """같은 사례를 고른 역량끼리 질문 한도(사례당 MAX_QUESTIONS번)를 넘지 않습니다."""
    s = ReviewService(client=AllSkills())
    asked = ["업무", "행동", "계획"][:used]
    # 결과가 없어 '결과' 질문이 공통으로 남고, 문제해결능력은 '분류'만 있어 따로 질문이 필요합니다.
    x = confirmed_case(
        s,
        P[0],
        situation="가상 동아리 신청서 반려가 반복됐습니다.",
        task="신청서 정리를 맡았습니다.",
        action="반려 신청서를 사유별로 분류했습니다.",
        asked=asked,
    )
    confirmed_case(s, P[1], action="가상 자료를 정리했습니다.", result="찾는 시간이 줄었습니다.")
    plan = rows(s)
    assert {item["source"] for item in plan.values()} == {P[0]}
    asks = [k for k, item in plan.items() if item["status"] == "ask"]
    assert len(asks) <= MAX_QUESTIONS - used
    assert asks == [k for k in ["문제해결능력", "전문성"] if k in C][: MAX_QUESTIONS - used]
    assert all(item["remaining_questions"] == MAX_QUESTIONS - used - len(asks) for item in plan.values())
    for k, item in plan.items():
        assert item["partial"] == (item["status"] == "ready")

    s.run(ALL_COMPETENCIES, "link_all", "\n".join(C))
    after = s.r.experiences[x.id]
    assert len(after.asked) <= MAX_QUESTIONS and after.asked[:used] == asked
    for k in C:
        e = s.r.entries[k]
        assert e.source == x.id
        # 계산한 상태와 실제 연결 결과가 같습니다: 질문 필요만 질문하고 나머지는 부분 초안입니다.
        assert (e.turns[-1].action == "ASK") == (k in asks), k
        if k not in asks:
            assert e.body and e.quality == "PARTIAL", k


def test_link_all_links_only_chosen_competencies():
    s = both_confirmed()
    plan = rows(s)
    before = s.r.model_copy(deep=True)
    chosen = ["책임감", "문제해결능력", "도전성"]
    s.run(ALL_COMPETENCIES, "link_all", "\n".join(chosen))
    for k in C:
        e = s.r.entries[k]
        if k in chosen:
            assert e.source == plan[k]["experience_id"]
            assert e.turns[-1].action == ("ASK" if plan[k]["status"] == "ask" else "DRAFT")
        else:
            assert e == before.entries[k], k
    after = rows(s)
    assert all(after[k]["linked"] == (k in chosen) for k in C)
    assert after["문제해결능력"]["status"] == "ask"  # 답을 기다리는 질문
    # 같은 선택을 다시 보내도 질문·턴이 늘지 않습니다.
    snapshot = s.r.model_dump()
    s.run(ALL_COMPETENCIES, "link_all", "\n".join(chosen))
    assert s.r.model_dump() == snapshot


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "연결할 역량을 고르세요."),
        ("리더십", "활성 역량 중에서 고르세요."),
        ("도전성\n전문성", "근거가 없는 역량은 새 경험 입력으로 작성하세요."),
    ],
)
def test_link_all_rejects_invalid_choice_without_change(text, message):
    s = both_confirmed()
    snapshot = s.r.model_dump()
    with pytest.raises(ValueError, match=message):
        s.run(ALL_COMPETENCIES, "link_all", text)
    assert s.r.model_dump() == snapshot


def test_link_all_requires_every_performance_confirmed():
    s = ReviewService()
    confirmed(s, P[0], CASE_1)
    snapshot = s.r.model_dump()
    with pytest.raises(ValueError, match="성과를 모두 확정한 뒤"):
        s.run(ALL_COMPETENCIES, "link_all", "도전성")
    assert s.r.model_dump() == snapshot
