"""성과 2건 확정 후 역량 일괄 추천 응답과 link_all 요청 검증(#39, API 경로).

FastAPI 경로(TestClient)로만 진행합니다. 입력은 모두 이 파일에서 새로 지은 가상 사례이며,
하향 단계의 피평가자는 "피평가자"로만 부릅니다.
"""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_chatbot.ai.prompts import DOWNWARD_FOLLOWUPS
from review_chatbot.api import app
from review_chatbot.domain.models import ALL_COMPETENCIES, GRADES, STAGES, C, P

URL = "/api/review"
ROOT = Path(__file__).resolve().parents[2]
GRADE_WORDS = re.compile("등급|달성률|" + "|".join(GRADES.values()))
CASES = (
    "가상 공방 재고표에 새 도구를 처음 적용하고 변경 사항을 참여자에게 공유해 정리 시간이 줄었습니다.",
    "가상 동아리 신청서의 반려 사유를 기한 안에 분류해 누락 신청서를 찾았습니다.",
)
EXPECTED = {
    "커뮤니케이션": ("ready", P[0]),
    "도전성": ("ready", P[0]),
    "책임감": ("ready", P[1]),
    "문제해결능력": ("ask", P[1]),
}
ORDER = ["ready", "ask", "none"]


def send(client, key, op, text="", source="", expected=200):
    res = client.post(URL, json={"key": key, "op": op, "text": text, "source": source})
    assert res.status_code == expected, res.text
    return res.json()


def start(stage):
    client = TestClient(app)
    assert client.get(URL).json()["competency_recommendations"] is None
    if stage != STAGES[0]:
        send(client, P[0], "role", "직책자")
        send(client, P[0], "stage", stage)
    return client


def confirm_both(client, stage):
    actor = "제가 " if stage == STAGES[0] else "피평가자가 "
    for p, case in zip(P, CASES, strict=True):
        data = send(client, p, "chat", actor + case)
        assert data["review"]["entries"][p]["turns"][-1]["action"] == "DRAFT"
        data = send(client, p, "confirm")
        if p != P[-1]:
            assert data["competency_recommendations"] is None
    return data


@pytest.mark.parametrize("stage", STAGES)
def test_one_response_returns_every_active_competency_after_both_confirmed(stage):
    client = start(stage)
    data = confirm_both(client, stage)
    plan = data["competency_recommendations"]
    items = plan["items"]
    assert len(items) == len(C) and {i["competency"] for i in items} == set(C)
    assert [i["status"] for i in items] == sorted((i["status"] for i in items), key=ORDER.index)
    assert plan["counts"] == {"ready": 3, "ask": 1, "none": len(C) - len(EXPECTED)}
    for item in items:
        assert (item["status"], item["source"]) == EXPECTED.get(item["competency"], ("none", None))
        assert item["next_op"] == ("new" if item["status"] == "none" else "link")
        # 근거 연결만 다루고 등급 추천·판정 표현은 넣지 않습니다.
        assert not GRADE_WORDS.search(json.dumps(item, ensure_ascii=False)), item
    # 기존 성과별 추천 응답은 그대로 둡니다.
    assert data["recommendations"] == {
        P[0]: ["커뮤니케이션", "도전성"],
        P[1]: ["문제해결능력", "책임감"],
    }

    data = send(client, ALL_COMPETENCIES, "link_all", "문제해결능력\n도전성\n책임감")
    entries = data["review"]["entries"]
    assert entries["커뮤니케이션"]["source"] == ""  # 고르지 않은 역량은 그대로
    assert entries["도전성"]["source"] == entries[P[0]]["source"]
    assert entries["책임감"]["source"] == entries["문제해결능력"]["source"] == entries[P[1]]["source"]
    ask = entries["문제해결능력"]["turns"][-1]
    assert ask["action"] == "ASK"
    if stage != STAGES[0]:
        assert ask["reply"] == DOWNWARD_FOLLOWUPS["분류"]
        assert entries["도전성"]["body"].startswith("도전성 관련 관찰 내용입니다. 피평가자는 ")
    for k in ("도전성", "책임감"):
        assert entries[k]["turns"][-1]["action"] == "DRAFT" and entries[k]["quality"] == "SUFFICIENT"
        assert entries[k]["grade"] is None
    linked = {i["competency"]: i["linked"] for i in data["competency_recommendations"]["items"]}
    assert linked == {k: k in ("문제해결능력", "도전성", "책임감") for k in C}


def test_link_all_rejects_invalid_requests_without_change():
    client = start(STAGES[0])
    send(client, P[0], "chat", "제가 " + CASES[0])
    send(client, P[0], "confirm")
    detail = send(client, ALL_COMPETENCIES, "link_all", "도전성", expected=400)["detail"]
    assert detail == "성과를 모두 확정한 뒤 역량을 한 번에 연결하세요."
    send(client, P[1], "chat", "제가 " + CASES[1])
    send(client, P[1], "confirm")
    before = client.get(URL).json()
    for key, text, source, message in (
        (C[0], "도전성", "", "평가 항목을 확인하세요."),
        ("성과 1", "도전성", "", "평가 항목을 확인하세요."),
        (ALL_COMPETENCIES, "도전성", P[0], "평가 항목을 확인하세요."),
        (ALL_COMPETENCIES, "", "", "연결할 역량을 고르세요."),
        (ALL_COMPETENCIES, "리더십", "", "활성 역량 중에서 고르세요."),
        (ALL_COMPETENCIES, "도전성\n전문성", "", "근거가 없는 역량은 새 경험 입력으로 작성하세요."),
    ):
        assert send(client, key, "link_all", text, source, expected=400)["detail"] == message
    assert client.get(URL).json()["review"] == before["review"]


def test_preview_json_has_null_competency_recommendations():
    preview = json.loads((ROOT / "web/src/preview.json").read_text(encoding="utf-8"))
    initial = TestClient(app).get(URL).json()
    assert preview["competency_recommendations"] is None
    assert initial["competency_recommendations"] is None
