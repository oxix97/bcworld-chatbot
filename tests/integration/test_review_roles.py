import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from review_chatbot.api import app

URL = "/api/review"
KEY = "성과 1"


def send(client, op, text=""):
    return client.post(URL, json={"key": KEY, "op": op, "text": text})


@pytest.mark.parametrize(
    ("message", "topic"),
    [
        ("팀 리딩과 우선순위가 필요한 사례였습니다.", "우선순위"),
        ("팀원 배치와 일정 리스크가 있었습니다.", "리스크"),
        ("1:1 코칭 사례가 있었습니다.", "코칭"),
        ("업무 매뉴얼과 문서화 개선이 필요한 사례였습니다.", "문서"),
        ("다른 팀과 부서 간 협업 조율이 필요한 상황이었습니다.", "협업"),
    ],
)
def test_leadership_question_uses_context_without_claiming_team_work(message, topic):
    with TestClient(app) as member, TestClient(app) as leader:
        member.get(URL)
        before = leader.get(URL).json()
        selected = send(leader, "role", "직책자")
        assert selected.status_code == 200, selected.text
        choice = selected.json()
        assert choice["review"]["id"] == before["review"]["id"]
        assert choice["review"]["user"]["role"] == "직책자"
        assert choice["criteria"] == before["criteria"]
        assert member.get(URL).json()["review"]["user"]["role"] == "팀원"
        replies = [send(client, "chat", message) for client in (member, leader)]
        assert all(r.status_code == 200 for r in replies)
        old, new = [r.json()["review"]["entries"][KEY] for r in replies]
        assert old["turns"][-1]["action"] == new["turns"][-1]["action"] == "ASK"
        assert topic not in old["turns"][-1]["reply"]
        assert topic in new["turns"][-1]["reply"]
        assert not new["body"] and not new["achievement"]
        assert not leader.get(URL).json()["role_change_allowed"]
        assert send(leader, "role", "팀원").status_code == 409
        assert leader.get(URL).json()["review"] == replies[-1].json()["review"]


def test_grade_is_work_and_cannot_be_erased_by_role_change():
    with TestClient(app) as client:
        before = client.get(URL).json()
        assert send(client, "role", "인사 관리자").status_code == 422
        assert send(client, "grade", "D").status_code == 200
        assert send(client, "role", "직책자").status_code == 409
        after = client.get(URL).json()
        assert after["review"]["id"] == before["review"]["id"]
        assert after["review"]["entries"][KEY]["grade"] == "D"
        assert after["review"]["user"]["role"] == "팀원"


def test_streamlit_changes_prompt_on_selected_role():
    test = AppTest.from_file("../../app.py", default_timeout=10).run()
    role = next((r for r in test.radio if r.label == "작성 역할"), None)
    assert role is not None, "작성 시작 화면에 역할 선택이 필요합니다"
    role.set_value("직책자").run()
    next(b for b in test.button if b.label == "셀프 평가 시작하기").click().run()
    test.chat_input[0].set_value("팀원 배치와 일정 리스크가 있었습니다.").run()
    assert not test.exception
    review = test.session_state["review"]
    assert review.user.role == "직책자"
    assert "리스크" in review.entries[KEY].turns[-1].reply
    assert not review.entries[KEY].body


def test_leadership_draft_uses_only_explicit_personal_action():
    with TestClient(app) as client:
        client.get(URL)
        assert send(client, "role", "직책자").status_code == 200
        group = send(client, "chat", "팀이 새로운 협업 절차를 만들었습니다.")
        assert group.status_code == 200
        assert not group.json()["review"]["entries"][KEY]["body"]
        result = send(client, "chat", "제가 팀원의 발표를 코칭했습니다.")
        assert result.status_code == 200
        reviewed = result.json()["review"]
        entry = reviewed["entries"][KEY]
        assert "코칭했습니다" in entry["body"]
        assert "절차를 만들었습니다" not in entry["body"]
        assert not reviewed["experiences"][entry["source"]]["result"]


def test_stage_api_limits_downward_to_leader_and_locks_after_writing():
    preview = json.loads(
        (Path(__file__).resolve().parents[2] / "web/src/preview.json").read_text(encoding="utf-8")
    )
    assert preview["stage"] == "셀프 평가"
    with TestClient(app) as client:
        initial = client.get(URL).json()
        assert initial["stage"] == initial["review"]["user"]["evaluation_type"] == "셀프 평가"
        assert initial["review"]["reference"] == ""
        member = send(client, "stage", "하향 1차")
        assert member.status_code == 400 and "직책자" in member.json()["detail"]
        assert send(client, "stage", "상향 평가").status_code == 422
        with_source = client.post(
            URL, json={"key": KEY, "op": "stage", "text": "셀프 평가", "source": KEY}
        )
        assert with_source.status_code == 422
        assert send(client, "role", "직책자").status_code == 200
        selected = send(client, "stage", "하향 1차")
        assert selected.status_code == 200, selected.text
        assert selected.json()["stage"] == "하향 1차"
        assert send(client, "reference", "가상 1차 의견입니다.").status_code == 400
        assert send(client, "role", "팀원").status_code == 400
        wrote = send(client, "chat", "제가 가상 비품 대장을 점검 기준과 대조해 누락 항목을 찾았습니다.")
        assert wrote.status_code == 200 and not wrote.json()["role_change_allowed"]
        assert send(client, "stage", "하향 2차").status_code == 409
        after = client.get(URL).json()
        assert after["stage"] == "하향 1차"
        assert after["review"]["user"]["role"] == "직책자"
        assert after["review"] == wrote.json()["review"]


def test_reference_api_accepts_first_opinion_only_in_second_stage():
    with TestClient(app) as client:
        client.get(URL)
        assert send(client, "role", "직책자").status_code == 200
        assert send(client, "stage", "하향 2차").status_code == 200
        text = "가상 1차 의견: 피평가자는 가상 비품 점검표를 정리했습니다."
        saved = send(client, "reference", text)
        assert saved.status_code == 200, saved.text
        data = saved.json()
        assert data["review"]["reference"] == text and data["review"]["experiences"] == {}
        assert data["stage"] == "하향 2차" and not data["role_change_allowed"]
        assert send(client, "reference", "가상계좌 번호를 적었습니다.").status_code == 400
        assert client.get(URL).json()["review"]["reference"] == text
        assert send(client, "stage", "하향 1차").status_code == 409


def test_downward_api_asks_observation_and_rejects_trait_claim():
    from review_chatbot.ai.prompts import DOWNWARD_QUESTIONS
    from review_chatbot.policies.safety import REFERENCE_MESSAGE, TRAIT_MESSAGE

    with TestClient(app) as client:
        client.get(URL)
        send(client, "role", "직책자")
        send(client, "stage", "하향 2차")
        assert send(client, "reference", "가상 1차 의견: 피평가자는 반납 기록과 대여 장부를 직접 대조했습니다.").status_code == 200
        asked = send(client, "chat", "피평가자는 가상 물품 대여 장부의 반납 누락 업무를 맡았습니다.")
        assert asked.status_code == 200
        assert asked.json()["review"]["entries"][KEY]["turns"][-1]["reply"] == DOWNWARD_QUESTIONS["행동"]
        trait = send(client, "chat", "피평가자는 태도가 좋다고 써 주세요.")
        assert (trait.status_code, trait.json()["detail"]) == (400, TRAIT_MESSAGE)
        copied = send(client, "chat", "피평가자가 반납 기록과 대여 장부를 직접 대조해 누락 항목 12건을 찾았습니다.")
        assert (copied.status_code, copied.json()["detail"]) == (400, REFERENCE_MESSAGE)
        drafted = send(client, "chat", "피평가자가 반납 대장을 기준표로 검토해 누락 항목 12건을 찾았습니다.")
        body = drafted.json()["review"]["entries"][KEY]["body"]
        assert body.startswith("피평가자는 ") and "제가" not in body
        assert drafted.json()["review"]["reference"] not in body
