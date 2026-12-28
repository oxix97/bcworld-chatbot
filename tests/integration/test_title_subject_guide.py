"""하향 평가에서 직급이 주어인 글에 고쳐 적는 방법을 알리는지 확인합니다(#271). 입력은 모두 가상 사례입니다."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from provider_fakes import OpenAIFake

from review_chatbot.ai.config import Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.api import app
from review_chatbot.domain.models import DOWNWARD_STAGES, LEAD_ROLE, P
from review_chatbot.services.review import ReviewService

URL, KEY = "/api/review", P[0]
GUIDE = (
    "피평가자가 한 일이면 ‘피평가자가’로 적어 주세요."
    " 직급으로 적으면 다른 사람이 한 일로 읽을 수 있습니다."
)
OTHERS = "다른 사람이 한 일의 수치입니다: 40건"
BY_TITLE = [
    "대리가 안내문을 새로 만들었습니다.",
    "대리님은 발주서를 정리해 공유했습니다.",
    "허준 과장이 확인표를 만들었습니다.",
    "‘대리가 안내문을 만들었습니다’라고 확인했습니다.",
    "선임께서 반납 기록을 대조했습니다.",
    "팀원이 신청서 40건을 점검했습니다.",
    "신청서 점검: 대리가 신청서 40건을 점검해 누락 3건을 찾음",
    "제가 기준을 정했고 대리가 신청서를 점검했습니다.",
    "대리가 밀린 전표를 정리했습니다.",
    "대리가 필요한 자료를 모아 공유했습니다.",
    "대리가, 신청서를 점검했습니다.",
    "구매팀장이 발주서를 정리했습니다.",
    "신입사원이 안내문을 만들었습니다.",
    "부서장이 일정을 조정했습니다.",
    "담당 직원이 안내문을 만들었습니다.",
    "대리 혼자 안내문을 만들었습니다.",
    "대리 본인이 안내문을 만들었습니다.",
    "피평가자인 대리가 안내문을 만들었습니다.",
    "피평가자는 신청 업무를 맡고 있습니다. 대리가 안내문을 새로 만들었습니다.",
    # 위의 '대리가 밀린 전표를'과 가릴 수 없어 함께 알립니다.
    "대리가 작성한 전표를 검토했습니다.",
]
CLEAR = [
    "피평가자가 안내문을 새로 만들었습니다.",
    "피평가자가 신청서를 접수하고 과장이 40건을 점검했습니다.",
    "대리와 같이 신청 화면을 고친 것을 확인했습니다.",
    "신청서를 점검해 대리에게 전달했습니다.",
    "동료가 신청서를 점검했습니다.",
    "업무 책임이 명확해졌습니다.",
    "팀원들이 신청서를 점검했습니다.",
    "제약사가 요청 자료를 보냈습니다.",
    "주차장이 좁아 안내 동선을 바꿨습니다.",
]


def reviewer(stage=None):
    client = TestClient(app)
    client.get(URL)
    if stage:
        send(client, "role", LEAD_ROLE)
        send(client, "stage", stage)
    return client


def send(client, op, text):
    response = client.post(URL, json={"key": KEY, "op": op, "text": text})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("stage", DOWNWARD_STAGES)
@pytest.mark.parametrize("op", ["chat", "import"])
@pytest.mark.parametrize("text", BY_TITLE)
def test_title_as_the_subject_gets_the_guide(stage, op, text):
    assert send(reviewer(stage), op, text)["notice"] == GUIDE


@pytest.mark.parametrize("op", ["chat", "import"])
@pytest.mark.parametrize("text", CLEAR)
def test_clear_actor_gets_no_guide(op, text):
    assert send(reviewer(DOWNWARD_STAGES[0]), op, text)["notice"] == ""


@pytest.mark.parametrize("op", ["chat", "import"])
@pytest.mark.parametrize("text", BY_TITLE)
def test_self_review_gets_no_guide(op, text):
    assert send(reviewer(), op, text)["notice"] == ""


def test_guide_follows_the_removed_name_and_belongs_to_one_request():
    client = reviewer(DOWNWARD_STAGES[0])
    notice = send(client, "chat", "이가상 대리가 안내문을 새로 만들었습니다.")["notice"]
    assert notice.startswith("개인정보는 입력하시면 안 됩니다. 이름 1개를 빼고 읽었습니다.")
    assert notice.endswith(f"확인한 일만 적어 주세요. {GUIDE}")
    assert client.get(URL).json()["notice"] == ""
    data = send(client, "chat", "피평가자가 안내문을 새로 만들었습니다.")
    assert data["notice"] == ""
    assert data["review"]["entries"][KEY]["body"] == "피평가자는 안내문을 새로 만들었습니다."


def test_one_unclear_line_in_a_memo_is_enough():
    memo = "- 신청 접수: 피평가자가 신청서를 접수함\n- 신청 점검: 대리가 신청서를 점검함"
    assert send(reviewer(DOWNWARD_STAGES[0]), "import", memo)["notice"] == GUIDE


@pytest.mark.parametrize("op", ["chat", "import"])
def test_work_of_a_named_other_person_stays_out(op):
    data = send(reviewer(DOWNWARD_STAGES[0]), op, CLEAR[1])
    (x,) = data["review"]["experiences"].values()
    assert "과장이 40건" in x["team_action"] and "40건" not in x["action"]
    assert "과장이 40건을 점검했습니다." in data["review"]["entries"][KEY]["body"]


def test_memo_rejected_for_another_reason_still_gets_the_guide():
    """같은 글을 '피평가자가'로 적으면 받으므로 거절할 때도 알립니다."""
    client, memo = reviewer(DOWNWARD_STAGES[0]), "{} 신청서 40건을 점검했습니다. 누락 3건을 찾았습니다."
    body = {"key": KEY, "op": "import", "text": memo.format("대리가")}
    response = client.post(URL, json=body)
    assert response.status_code == 400
    assert response.json()["detail"] == f"수치의 항목과 기간을 입력한 근거 그대로 확인해 주세요. {GUIDE}"
    assert send(client, "import", memo.format("피평가자가"))["notice"] == ""


def test_revision_request_gets_no_guide():
    client = reviewer(DOWNWARD_STAGES[0])
    send(client, "chat", "피평가자가 안내문을 새로 만들었습니다.")
    data = send(client, "chat", "대리가 읽기 쉽게 더 짧게 다시 써 줘")
    assert GUIDE not in data["notice"]


# 실제 AI 경로입니다. 제공자의 답은 모두 가짜입니다.

SAID = "대리가 신청서 40건을 점검해 누락 3건을 찾았습니다."
WRONG = "피평가자는 신청서 40건을 점검했습니다."


def answer(action):
    return {
        "situation": "", "task": "", "team_action": "", "action": action, "result": "",
        "conflict": False, "multiple": False, "reject": False, "competencies": [],
        "title": "신청서 점검", "achievement": "", "comment": action, "feedback": "",
    }


def split(action, quote=SAID):
    case = {"title": "신청서 점검", "action": action, "result": "", "source_quote": quote}
    return {"cases": [case], "reject": False}


def live(*answers, downward=True):
    sent, queue = [], iter(answers)

    def handler(request):
        sent.append(json.dumps(json.loads(request.content), ensure_ascii=False))
        return OpenAIFake().answer(next(queue))

    config = Settings(provider="openai", key="test-only", retries=0)
    service = ReviewService(client=LLMClient(config, httpx.MockTransport(handler)))
    if downward:
        service.run(KEY, "role", LEAD_ROLE)
        service.run(KEY, "stage", DOWNWARD_STAGES[1])
    return service, sent


def rejected(service, *args):
    with pytest.raises(ValueError) as error:
        service.run(KEY, *args)
    return str(error.value)


def test_rejected_memo_tells_how_to_write_it():
    service, sent = live(split(WRONG))
    assert rejected(service, "import", SAID) == f"{OTHERS}. {GUIDE}"
    assert len(sent) == 1 and not service.r.experiences


def test_rejected_analysis_tells_the_user_but_not_the_model():
    service, sent = live(split("피평가자는 신청서를 점검했습니다."), answer(WRONG), answer(WRONG))
    service.run(KEY, "import", SAID)
    assert service.notice == GUIDE
    assert rejected(service, "analyze") == f"{OTHERS}. {GUIDE}"
    # 다시 쓰라는 요청에 안내가 있으면 모델이 남의 일을 피평가자의 일로 고칠 수 있습니다.
    assert len(sent) == 3 and OTHERS in sent[2]
    assert not any("‘피평가자가’로 적어" in body for body in sent)


def test_rejected_chat_can_be_answered_again():
    service, sent = live(answer(WRONG), answer(WRONG), answer(WRONG))
    assert service.run(KEY, text=SAID) == "PARTIAL"
    assert service.notice == GUIDE
    assert service.r.entries[KEY].turns[-1].reply.endswith(OTHERS)
    service.run(KEY, text="피평가자가 신청서 40건을 점검했습니다.")
    assert service.notice == "" and len(sent) == 3
    assert "40건" in service.r.entries[KEY].body


def test_chat_rejected_as_the_work_of_others_gets_the_guide():
    service, _ = live(answer(WRONG), answer(WRONG))
    assert service.run(KEY, text="사원들이 신청서 40건을 점검했습니다.") == "PARTIAL"
    assert service.r.entries[KEY].turns[-1].reply.endswith(OTHERS)
    assert service.notice == GUIDE


def test_other_rejections_and_self_review_keep_their_reason():
    said = "피평가자가 신청서 40건을 점검했습니다."
    service, _ = live(split("피평가자는 신청서 45건을 점검했습니다.", said))
    assert GUIDE not in rejected(service, "import", said)
    said = "동료가 신청서 40건을 점검했습니다."
    service, _ = live(split("신청서 40건을 점검했습니다.", said), downward=False)
    assert rejected(service, "import", said) == OTHERS
