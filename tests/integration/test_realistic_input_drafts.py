"""실무 문체 가상 입력에서 빠지거나 거절되던 사실(#156)."""

from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import P

URL = "/api/review"
COLLECT = (
    "장기 미수채권 회수 목표는 12건이었는데 실제 회수는 8건이었습니다. "
    "거래처별 회수 일정을 관리하고 월 1회 영업팀과 회수 회의를 진행했습니다."
)


def _send(client, op, text, key=P[0]):
    res = client.post(URL, json={"key": key, "op": op, "text": text})
    assert res.status_code == 200, res.text
    return res.json()


def _experience(data, key=P[0]):
    review = data["review"]
    return review["experiences"][review["entries"][key]["source"]]


def test_goal_sentence_is_not_cut_into_a_topic():
    client = TestClient(app)
    client.get(URL)
    x = _experience(_send(client, "import", COLLECT))
    assert (x["goal"], x["actual"], x["unit"]) == ("12", "8", "건")
