"""붙여넣은 업무에 결과만 없을 때의 첫 질문을 확인합니다(#262). 예시는 모두 가상 사례입니다."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_chatbot import api
from review_chatbot.ai.prompts import DOWNWARD_QUESTIONS, QUESTIONS
from review_chatbot.domain.models import P
from review_chatbot.policies.role_questions import role_question

URL = "/api/review"
MAIN = re.sub(
    r"\s+",
    " ",
    (Path(__file__).resolve().parents[2] / "web/src/main.tsx").read_text(encoding="utf-8"),
)
MEMO = "- 빈 상자 보관: 행사 뒤 남은 빈 상자를 보관 선반에 정리함"
UNREAD = "상자는 선반에 있습니다."


def post(client, op, text=""):
    res = client.post(URL, json={"key": P[0], "op": op, "text": text, "source": ""})
    assert res.status_code == 200, res.text
    return res.json()


def screen_questions():
    body = MAIN[MAIN.index("const resultQuestions = {") :]
    return dict(re.findall(r'(\w+): "([^"]+)"', body[: body.index("}")]))


@pytest.mark.parametrize(
    "who,role,stage",
    [
        ("member", "팀원", "셀프 평가"),
        ("lead", "직책자", "셀프 평가"),
        ("downward", "직책자", "하향 1차"),
        ("downward", "직책자", "하향 2차"),
    ],
)
def test_first_question_equals_the_next_server_question(who, role, stage):
    client = TestClient(api.app)
    client.get(URL)
    post(client, "role", role)
    post(client, "stage", stage)
    data = post(client, "import", MEMO)
    # 화면이 결과 질문을 고르는 조건: 행동은 메모에 있고 결과는 메모에 없습니다.
    entry = data["review"]["entries"][P[0]]
    work = data["review"]["experiences"][entry["source"]]
    assert entry["turns"] == [] and data["remaining_questions"][P[0]] == 1
    sources = data["evidence_sources"][P[0]]
    assert sources["action"] == "memo" and "result" not in sources
    assert work["action"] and not work["result"]
    assert data["imports"][0]["missing_fields"] == ["결과"]
    reply = post(client, "chat", UNREAD)["review"]["entries"][P[0]]["turns"][-1]["reply"]
    assert screen_questions()[who] == reply


def test_screen_questions_match_server_prompts():
    assert screen_questions() == {
        "member": QUESTIONS["결과"],
        "lead": role_question("직책자", "결과", "", []),
        "downward": DOWNWARD_QUESTIONS["결과"],
    }


def test_condition_still_holds_after_the_answer():
    """답한 뒤에도 처음에 물은 질문이 화면에 남아야 합니다."""
    client = TestClient(api.app)
    client.get(URL)
    post(client, "role", "팀원")
    post(client, "import", MEMO)
    data = post(client, "chat", "마감 전에 누락이나 오류를 미리 발견했습니다.")
    sources = data["evidence_sources"][P[0]]
    assert (sources["action"], sources["result"]) == ("memo", "answer")


def test_result_question_is_shown_with_result_chips():
    assert (
        "const resultFirst = performances.includes(key) && !isShortfall &&"
        ' entrySources.action === "memo" && entrySources.result !== "memo";'
    ) in MAIN
    assert (
        "const startResultStep = resultFirst && e.turns.length === 0 && remaining > 0;" in MAIN
    )
    assert 'const currentGap = startResultStep ? "결과" : latestAsked || pendingShortfallGap;' in MAIN
    question = MAIN[MAIN.index('<p className="questionText"> {startShortfallStep') :]
    question = question[: question.index("</p>")]
    assert (
        ": resultFirst ? resultQuestions[ downward ? \"downward\" : lead ? \"lead\" : \"member\" ]"
        in question
    )
    assert "{(startShortfallStep || startResultStep) && ( <div" in MAIN
