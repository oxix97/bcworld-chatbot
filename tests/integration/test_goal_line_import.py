"""붙여넣은 목표 줄이 업무 카드와 초안에 들어가지 않는지 API로 확인합니다(#260)."""

import pytest
from fastapi.testclient import TestClient

from review_chatbot import api
from review_chatbot.domain.models import P

URL = "/api/review"


def post(client, op, text="", key=P[0], source=""):
    res = client.post(URL, json={"key": key, "op": op, "text": text, "source": source})
    assert res.status_code == 200, res.text
    return res.json()


@pytest.fixture
def client():
    client = TestClient(api.app)
    client.get(URL)
    return client


@pytest.mark.parametrize(
    "goal_line",
    [
        "올해 목표: 가상 안내원 채용 100명",
        "[목표 A] 가상 안내원 채용 100명",
        "목표: 가상 안내원 채용 100명",
    ],
)
def test_goal_line_is_linked_goal_not_card_or_draft(client, goal_line):
    data = post(
        client,
        "import",
        f"{goal_line}\n"
        "- 지원서 점검: 제가 가상 지원서 40건을 대조해 누락 3건을 찾음\n"
        "- 면접 일정 조율: 제가 가상 면접 일정을 조율해 겹친 시간 2건을 찾음",
    )
    assert [i["title"] for i in data["imports"]] == ["지원서 점검", "면접 일정 조율"]
    review = data["review"]
    # 연결 목표가 같아도 Mock은 업무를 자동으로 묶지 않습니다(docs/api.md).
    for entry in (review["entries"][p] for p in P):
        assert entry["extras"] == []
        work = review["experiences"][entry["source"]]
        assert work["goal_name"] == "가상 안내원 채용 100명"
        assert "채용" not in entry["body"] and "100명" not in entry["body"]


def test_goal_only_memo_asks_for_work(client):
    data = post(client, "import", "올해 목표: 가상 안내원 채용 100명")
    assert data["imports"] == []
    turn = data["review"]["entries"][P[0]]["turns"][-1]
    assert turn["action"] == "ASK"


@pytest.mark.parametrize(
    "memo",
    [
        "별자리 교실 모집 목표 50명 중 실제 35명만 신청해 미달함",
        "별자리 교실 모집: 모집 목표 50명 중 실제 35명만 신청해 미달함",
        "반납 기록 점검: 제가 반납 기록을 대조해 누락 7건을 찾음",
    ],
)
def test_round_bullet_draft_matches_dash(client, memo):
    dash, dot = (
        post(client, "import", mark + memo)["review"]["entries"][P[0]]["body"]
        for mark in ("- ", "● ")
    )
    assert dash and dot == dash
