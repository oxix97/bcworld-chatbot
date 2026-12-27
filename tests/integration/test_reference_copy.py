"""하향 2차에서 1차 의견과 같은 문장을 나누기 전에 거절하는지 확인합니다(#262). 예시는 모두 가상 사례입니다."""

import pytest
from fastapi.testclient import TestClient

from review_chatbot import api
from review_chatbot.domain.models import P
from review_chatbot.policies.safety import REFERENCE_MESSAGE

URL = "/api/review"
# '대조해 ~ 찾았습니다'는 행동과 결과로 나뉘므로 나눈 뒤에는 1차 의견과 같은 문장이 남지 않습니다.
COPIED = "피평가자는 매주 반납 기록을 대여 기준과 대조해 빠진 날짜를 찾았습니다."
REFERENCE = f"가상 1차 의견입니다. {COPIED}"


def post(client, op, text="", status=200):
    res = client.post(URL, json={"key": P[0], "op": op, "text": text, "source": ""})
    assert res.status_code == status, res.text
    return res.json()


def second_stage(reference=REFERENCE):
    client = TestClient(api.app)
    client.get(URL)
    post(client, "role", "직책자")
    post(client, "stage", "하향 2차")
    if reference:
        post(client, "reference", reference)
    return client


@pytest.mark.parametrize(
    "op,text",
    [
        ("chat", COPIED),
        ("chat", COPIED.replace("피평가자는", "피평가자가")),
        ("chat", f"안내 순서도 함께 확인했습니다. {COPIED}"),
        ("import", COPIED),
        ("import", f"- {COPIED}"),
        ("import", f"● {COPIED}"),
        ("import", f"- 반납 기록 점검: {COPIED}"),
        ("import", f"- 반납 기록 점검: {COPIED.replace('찾았습니다.', '찾음')}"),
        ("import", f"가상 업무 기록\n- 피평가자가 안내문을 정비함\n- {COPIED}"),
        ("import", f"· {COPIED}"),
        ("chat", f"{COPIED.rstrip('.')}!"),
        ("import", f"- {COPIED.rstrip('.')}!"),
        ("import", f"- 반납 기록 점검:{COPIED}"),
        ("import", f"- Ver.2 점검표 정비: {COPIED}"),
    ],
)
def test_first_opinion_sentence_is_rejected_before_splitting(op, text):
    client = second_stage()
    before = client.get(URL).json()["review"]
    assert post(client, op, text, status=400)["detail"] == REFERENCE_MESSAGE
    assert client.get(URL).json()["review"] == before


def test_only_the_ending_differs_is_still_a_copy():
    client = second_stage("피평가자는 안내 창구의 접수 혼선이 해소되었습니다.")
    text = "- 피평가자는 안내 창구의 접수 혼선이 해소됨"
    assert post(client, "import", text, status=400)["detail"] == REFERENCE_MESSAGE


@pytest.mark.parametrize(
    "reference,text",
    [
        # 두 평가자가 같게 적을 수밖에 없는 수치와 메모 머리줄은 거절하지 않습니다.
        (
            "반납 안내는 목표 120건, 실적 95건입니다.",
            "- 반납 안내: 목표 120건, 실적 95건. 피평가자가 미회신 대상에게 다시 전화함",
        ),
        (
            "반납 안내에서 목표 40건 중 실제 28건을 처리했습니다.",
            "- 반납 안내: 목표 40건 중 실제 28건을 처리함. 피평가자가 대상자에게 다시 전화함",
        ),
        (
            "2026년 하반기 대여 물품 관리 실적\n피평가자는 물품을 정리했습니다.",
            "2026년 하반기 대여 물품 관리 실적\n- 피평가자가 대여 순서를 새로 정리함",
        ),
        # 1차 의견의 짧은 문장에 직접 확인한 결과를 더한 문장입니다.
        (
            "피평가자는 반납 기록을 대여 기준과 대조함",
            "- 피평가자는 반납 기록을 대여 기준과 대조해 빠진 날짜를 찾았습니다.",
        ),
    ],
)
def test_shared_facts_are_not_treated_as_a_copy(reference, text):
    assert post(second_stage(reference), "import", text)["imports"]


def test_request_that_quotes_the_first_opinion_is_accepted():
    client = second_stage()
    post(client, "chat", "피평가자는 안내 담당자 회의에서 반납 확인 순서를 정리했습니다.")
    text = f"아래 문장과 겹치지 않게 표현을 다시 써 주세요.\n{COPIED}"
    body = post(client, "chat", text)["review"]["entries"][P[0]]["body"]
    assert "빠진 날짜" not in body


@pytest.mark.parametrize("op", ["chat", "import"])
def test_own_observation_is_accepted(op):
    client = second_stage()
    text = "피평가자는 안내 담당자 회의에서 반납 확인 순서를 정리했습니다."
    body = post(client, op, text)["review"]["entries"][P[0]]["body"]
    assert "반납 확인 순서를 정리했습니다" in body


@pytest.mark.parametrize("op", ["chat", "import"])
def test_same_sentence_without_first_opinion_is_accepted(op):
    body = post(second_stage(reference=""), op, COPIED)["review"]["entries"][P[0]]["body"]
    assert "빠진 날짜를 찾았습니다" in body
