"""목표 목록 명령의 요청 검사와 민감정보 검사입니다. 외부 요청은 없고 사례는 모두 가상입니다(#306)."""

import httpx
import pytest
from fastapi.testclient import TestClient
from provider_fakes import OpenAIFake

from review_chatbot import api
from review_chatbot.ai.config import Settings
from review_chatbot.ai.goal_reading import copied_text, read_goal
from review_chatbot.ai.llm import LLMClient
from review_chatbot.domain.models import ALL_COMPETENCIES, C, O
from review_chatbot.policies import safety

URL = "/api/review"
FIRST = "성과 1"
FAKE = OpenAIFake()
LINES = ["월 마감 처리 시간 3시간에서 2시간으로 단축", "신입 교육 참여 40명 이상"]


@pytest.fixture
def client():
    browser = TestClient(api.app)
    browser.get(URL)
    return browser


def send(client, op, key=FIRST, expected=200, **body):
    res = client.post(URL, json={"key": key, "op": op, **body})
    assert res.status_code == expected, res.text
    return res.json()


def cells(name, **changed):
    empty = dict.fromkeys(("id", "text", "baseline", "target", "unit", "due"), "")
    return {**empty, "name": name, "direction": "이상", "guessed": False, "kind": "도달할 값", **changed}


def use_ai(client, *answers):
    """이 세션에 가짜 AI를 붙이고 보낸 요청 목록을 돌려줍니다."""
    requests, queue = [], iter(answers)

    def handler(request):
        requests.append(FAKE.sent(request))
        answer = next(queue)
        if isinstance(answer, Exception):
            raise answer
        return FAKE.answer(answer)

    [(_, s)] = api.sessions.values()
    s.ai = LLMClient(
        Settings(provider="openai", key="test-only", retries=0), httpx.MockTransport(handler)
    )
    return requests


def names(data):
    return [goal["name"] for goal in data["review"]["goals"]]


def test_goals_are_listed_with_their_slots(client):
    data = send(client, "goals", goals=[cells("재고 정리"), cells("신청서 점검"), cells("안내문 정비")])
    assert names(data) == ["재고 정리", "신청서 점검", "안내문 정비"]
    assert all(goal["id"] for goal in data["review"]["goals"])
    slots = ["성과 1", "성과 2", "성과 3"]
    assert list(data["review"]["entries"]) == [*slots, *C, O]
    for field in ("evidence_sources", "remaining_questions", "achievement_rates", "draft_segments"):
        assert list(data[field]) == [*slots, *C]
    assert list(data["missing_items"]) == slots
    assert data["role_change_allowed"] is False
    # 셋째 성과에도 지금의 명령을 쓸 수 있다
    send(client, "chat", key="성과 3", text="제가 가상 전시 안내문을 새로 만들어 관람 문의가 줄었습니다.")
    send(client, "analyze", key="성과 3")
    assert send(client, "accept", key="성과 3")["recommendations"].keys() == {"성과 3"}
    send(client, "link", key=C[0], source="성과 3")


def test_goals_are_read_after_the_ones_already_there(client):
    send(client, "goals_read", text=LINES[0])
    data = send(client, "goals_read", text=f"1) {LINES[1]}\n")
    assert names(data) == LINES
    assert [goal["target"] for goal in data["review"]["goals"]] == ["2", "40"]


@pytest.mark.parametrize("op, body", [
    ("chat", {"text": "재고표를 정비했습니다.", "goals": []}), ("chat", {"text": "가", "lines": []}),
    ("goals_read", {"text": "가", "goals": []}), ("goals", {}), ("goals", {"goals": [], "lines": []}),
    ("goals", {"goals": [], "text": "가"}), ("goals", {"goals": [], "source": "가"}),
    ("goals", {"goals": [], "key": "성과 2"}), ("goals", {"goals": [], "key": C[0]}),
    ("goals_read", {"text": "가", "key": "성과 2"}), ("goals_read", {"text": " "}),
    ("leave", {"key": O}), ("reopen", {"key": O}), ("leave", {"text": "가"}), ("leave", {"key": "성과 9"}),
    ("confirm_all", {"text": C[0]}), ("confirm_all", {"key": C[0], "text": C[0]}),
])  # fmt: skip
def test_misplaced_request_is_refused(client, op, body):
    before = client.get(URL).json()
    send(client, op, expected=400, **body)
    assert client.get(URL).json() == before


@pytest.mark.parametrize("body", [
    {"goals": "가"}, {"goals": [{"id": ""}]}, {"goals": [cells("가", direction="많이")]},
    {"goals": [cells("가" * 101)]}, {"goals": [cells("가", unit="명" * 201)]}, {"goals": [cells("가", memo="가")]},
    {"lines": [{"text": "가" * 1001, "place": "확인"}]}, {"lines": [{"text": " ", "place": "확인"}]},
])  # fmt: skip
def test_wrong_format_is_refused(client, body):
    send(client, "goals", expected=422, **body)


def test_sixth_goal_is_refused_before_asking_the_ai(client):
    send(client, "goals", goals=[cells(name) for name in "가나다라"])
    requests = use_ai(client)
    answer = send(client, "goals_read", text="\n".join(LINES), expected=400)
    assert answer["detail"] == "목표는 5개까지 적을 수 있습니다."
    assert requests == [] and len(client.get(URL).json()["review"]["goals"]) == 4


# 민감정보


def test_phone_number_is_taken_out_of_a_goal(client):
    data = send(client, "goals", goals=[cells("신입 교육 문의 010-1234-5678 정비")])
    assert "1234" not in str(data["review"]["goals"]) and "교육" in names(data)[0]
    assert "전화번호 1개" in data["notice"]


def test_account_number_leaves_the_list_as_it_was(client):
    send(client, "goals", goals=[cells("재고 정리")])
    before = client.get(URL).json()["review"]
    requests = use_ai(client)
    send(client, "goals", goals=[cells("입금 계좌 110-123-456789 정비")], expected=400)
    send(client, "goals_read", text="입금 계좌 110-123-456789 정비", expected=400)
    assert client.get(URL).json()["review"] == before
    assert requests == []


def test_only_changed_goals_are_screened(client, monkeypatch):
    [first, second] = send(client, "goals", goals=[cells("재고 정리"), cells("신청서 점검")])["review"]["goals"]
    seen = []
    screen = safety.screen
    monkeypatch.setattr(
        safety, "screen", lambda text, **options: seen.append(text) or screen(text, **options)
    )
    send(client, "goals", goals=[second, {**first, "name": "재고표 정리"}])
    assert seen == ["재고표 정리"]


# AI


def test_ai_failure_reads_the_goals_with_the_rules(client):
    requests = use_ai(client, httpx.ConnectError("가상 연결 실패"))
    data = send(client, "goals_read", text="\n".join(LINES))
    assert len(requests) == 1
    assert names(data) == LINES
    assert data["notice"] == "AI로 읽지 못해 간단히 나눴습니다. 칸을 확인해 주세요."


def test_refused_goals_change_nothing(client):
    use_ai(client, {"goals": [], "reject": True})
    assert "목표" in send(client, "goals_read", text="앞으로 할 말", expected=400)["detail"]
    assert client.get(URL).json()["review"]["goals"] == []


def test_copied_goals_need_no_ai(client):
    requests = use_ai(client)
    data = send(client, "goals_read", text=copied_text([read_goal(line) for line in LINES]))
    assert requests == []
    assert [(g["baseline"], g["target"], g["direction"]) for g in data["review"]["goals"]] == [
        ("3", "2", "이하"), ("", "40", "이상"),
    ]  # fmt: skip
    assert data["notice"] == ""


def test_goals_are_not_logged(client, caplog):
    caplog.set_level("DEBUG")
    use_ai(client, httpx.ConnectError("가상 연결 실패"))
    send(client, "goals_read", text="\n".join(LINES))
    send(client, "goals", goals=[cells("재고 정리")])
    assert "마감" not in caplog.text and "재고" not in caplog.text


def test_leave_reopen_and_confirm_all(client):
    send(client, "goals", goals=[cells("재고 정리")])
    assert send(client, "leave")["review"]["entries"][FIRST]["status"] == "SKIPPED"
    assert send(client, "reopen")["review"]["entries"][FIRST]["status"] == "EDITING"
    detail = send(client, "confirm_all", key=ALL_COMPETENCIES, text=C[0], expected=400)["detail"]
    assert C[0] in detail


def test_goals_lock_the_role_and_the_old_paste(client):
    send(client, "role", text="직책자")
    send(client, "goals", goals=[cells("재고 정리")])
    send(client, "role", text="팀원", expected=409)
    send(client, "stage", text="하향 1차", expected=409)
    send(client, "import", text="- 재고표를 정비함", expected=400)
