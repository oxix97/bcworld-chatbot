"""#120 행동 답변이 동사 종류와 작성 역할에 관계없이 본인(피평가자) 행동으로 기록되는지 API로 확인한다.

웹과 Streamlit은 Mock으로만 동작하므로 Mock 판정을 그대로 본다. 모두 가상 입력이다.
"""

import pytest
from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import STAGES, P

URL = "/api/review"
SITUATION = "가상 종이공방 실습에서 재료 대여 신청서 반려가 반복됐습니다."
# 이슈 #120 재현 표의 3단계 입력과 기록돼야 하는 행동. 마지막 행은 수정 전에도 기록되던 비교 문장이다.
ISSUE_ANSWERS = [
    ("제가 설비를 점검했습니다.", "설비를 점검했습니다."),
    ("제가 대여 장부를 관리했습니다.", "대여 장부를 관리했습니다."),
    ("제가 변경 내용을 전달했습니다.", "변경 내용을 전달했습니다."),
    ("제가 담당자에게 결과를 공유했습니다.", "담당자에게 결과를 공유했습니다."),
    ("제가 인력을 배치했습니다.", "인력을 배치했습니다."),
    ("제가 업무를 배분했습니다.", "업무를 배분했습니다."),
    ("제가 신청서를 분류했습니다.", "신청서를 분류했습니다."),
]
NON_ACTIONS = [
    "제가 결과를 전달받았습니다.",
    "제가 다음 주에 설비를 점검할 예정입니다.",
    "제가 많이 당황했습니다.",
]


def send(client, key, op, text=""):
    res = client.post(URL, json={"key": key, "op": op, "text": text, "source": ""})
    assert res.status_code == 200, res.text
    return res.json()


def answer(stage: str, role: str, *texts: str):
    """상황을 보내 행동 질문을 받은 뒤 답을 차례로 보내고 (응답, 항목, 사례)를 돌려준다."""
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", role)
        send(client, P[0], "stage", stage)
        send(client, P[0], "chat", SITUATION)
        for text in texts:
            data = send(client, P[0], "chat", text)
    entry = data["review"]["entries"][P[0]]
    return data, entry, data["review"]["experiences"][entry["source"]]


@pytest.mark.parametrize("role", ["팀원", "직책자"])
@pytest.mark.parametrize(("text", "action"), ISSUE_ANSWERS)
def test_self_action_answer_records_action_for_every_verb(role, text, action):
    """#120 재현: 셀프 행동 답은 동사와 역할에 관계없이 action으로 기록되고 결과 질문으로 넘어간다."""
    data, entry, x = answer(STAGES[0], role, text)
    assert data["evidence_sources"][P[0]] == {"situation": "answer", "action": "answer"}
    assert x["action"] == action
    assert x["asked"][-1] == "결과"
    assert entry["turns"][-1]["action"] == "ASK"
    assert entry["feedback"]["suggestion"] == "결과 근거 보완 권장"


@pytest.mark.parametrize("stage", STAGES[1:])
@pytest.mark.parametrize(("text", "action"), ISSUE_ANSWERS)
def test_downward_evaluee_answer_records_action_for_every_verb(stage, text, action):
    """#120 하향 1차·2차의 '피평가자가 …' 답도 같은 동사로 피평가자 행동이 된다."""
    data, entry, x = answer(stage, "직책자", text.replace("제가", "피평가자가"))
    assert data["evidence_sources"][P[0]] == {"situation": "answer", "action": "answer"}
    assert (x["action"], x["team_action"]) == (action, "")
    assert entry["turns"][-1]["action"] == "ASK"


@pytest.mark.parametrize("stage", STAGES[1:])
def test_downward_evaluator_sentence_with_new_verb_stays_support(stage):
    """#106 하향의 '제가 …' 문장은 새로 잡히는 동사여도 평가자 지원(팀 행동)으로 옮겨진다."""
    data, _, x = answer(stage, "직책자", "제가 설비를 점검했습니다.")
    assert (x["action"], x["team_action"]) == ("", "평가자는 설비를 점검했습니다.")
    assert data["evidence_sources"][P[0]] == {
        "situation": "answer",
        "team_action": "answer",
    }


@pytest.mark.parametrize("role", ["팀원", "직책자"])
@pytest.mark.parametrize("text", NON_ACTIONS)
def test_self_non_action_answer_stays_partial(role, text):
    """#120 받은 일·계획·감정 문장은 행동으로 넣지 않고 행동 근거 보완을 그대로 권한다."""
    data, entry, x = answer(STAGES[0], role, text)
    assert x["action"] == ""
    assert "action" not in data["evidence_sources"][P[0]]
    assert entry["turns"][-1]["action"] == "PARTIAL"
    assert entry["feedback"]["suggestion"] == "행동 근거 보완 권장"


@pytest.mark.parametrize("role", ["팀원", "직책자"])
def test_self_new_verb_action_reaches_draft(role):
    """#120 새로 기록되는 행동은 결과 답까지 이어져 초안 본문에 들어간다."""
    _, entry, x = answer(
        STAGES[0], role, "제가 설비를 점검했습니다.", "점검 뒤 고장 신고가 줄었습니다."
    )
    assert (x["action"], x["result"]) == (
        "설비를 점검했습니다.",
        "점검 뒤 고장 신고가 줄었습니다.",
    )
    assert entry["turns"][-1]["action"] == "DRAFT"
    assert "설비를 점검했습니다. 점검 뒤 고장 신고가 줄었습니다." in entry["body"]
