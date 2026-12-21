"""붙여넣기 한 줄에 문장이 여럿일 때 초안의 문장 순서와 행동 절 끝맺음(#136).

FastAPI 경로(TestClient)와 Mock으로 확인합니다. 모두 가상 문장이며, 예시 메모는 웹 `PASTE_DEMO_EXAMPLE`·
`PASTE_DOWNWARD_DEMO_EXAMPLE`과 같은 문장입니다(#60 관찰 4).
"""

import pytest
from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import P

URL = "/api/review"
SELF = ("팀원", None)
DOWN1 = ("직책자", "하향 1차")
DOWN2 = ("직책자", "하향 2차")
INTRO = "제가 맡은 부분은 다음과 같습니다. "


def send(client, op, text="", key=P[0], source="", expected=200):
    res = client.post(URL, json={"key": key, "op": op, "text": text, "source": source})
    assert res.status_code == expected, res.text
    return res.json()


def start(role, stage):
    client = TestClient(app)
    client.get(URL)
    send(client, "role", role)
    if stage:
        send(client, "stage", stage)
    return client


def entry(data, key=P[0]):
    return data["review"]["entries"][key]


# 이슈 #136 실제 결과 표 4행: 입력한 문장 순서와 뜻이 그대로이고, 행동 절이 어미 없이 잘리거나 다른 문장과 붙지 않는다.
@pytest.mark.parametrize(
    ("who", "line", "body"),
    [
        (
            SELF,
            "- 재고 대조: 제가 재고 목록을 대조해 차이를 찾았습니다. 차이는 입력 누락이었습니다.",
            INTRO + "제가 재고 목록을 대조했습니다. 차이를 찾았습니다. 차이는 입력 누락이었습니다.",
        ),
        (
            DOWN1,
            "- 재고 대조: 피평가자가 재고 목록을 대조해 차이를 찾았습니다. 차이는 입력 누락이었습니다.",
            "피평가자는 재고 목록을 대조했습니다. 차이를 찾았습니다. 차이는 입력 누락이었습니다.",
        ),
        (
            DOWN2,
            "- 재고 대조: 피평가자가 재고 목록을 대조해 차이를 찾았습니다. 차이는 입력 누락이었습니다.",
            "피평가자는 재고 목록을 대조했습니다. 차이를 찾았습니다. 차이는 입력 누락이었습니다.",
        ),
        (
            DOWN1,
            "- 출력물 점검: 피평가자가 출력물을 점검해 원인을 찾음. 원인은 인쇄 결함",
            "피평가자는 출력물을 점검했습니다. 원인을 찾았습니다. 원인은 인쇄 결함.",
        ),
        (
            DOWN1,
            "- 출력물 점검: 피평가자가 출력물을 점검했습니다. 원인을 찾았습니다. 원인은 인쇄 결함이었습니다.",
            "피평가자는 출력물을 점검했습니다. 원인을 찾았습니다. 원인은 인쇄 결함이었습니다.",
        ),
    ],
)
def test_paste_line_with_two_sentences_keeps_order_through_api(who, line, body):
    data = send(start(*who), "import", line)
    assert entry(data)["body"] == body


# 확인된 근거 체크리스트(분류 카드 confirmed_fields): 행동은 끝맺은 한 문장, 결과 설명은 결과 칸에 이어 붙고 질문은 늘지 않는다.
def test_paste_line_with_two_sentences_fills_action_and_result_fields():
    data = send(start(*SELF), "import", "- 재고 대조: 제가 재고 목록을 대조해 차이를 찾았습니다. 차이는 입력 누락이었습니다.")
    card = data["imports"][0]
    assert card["confirmed_fields"]["action"] == "제가 재고 목록을 대조했습니다."
    assert card["confirmed_fields"]["result"] == "차이를 찾았습니다. 차이는 입력 누락이었습니다."
    assert card["missing_fields"] == []
    assert data["remaining_questions"][P[0]] == 0


# 관찰 1: 문장 하나여도 셀프 초안에 '대조.' 조각이 남지 않는다. 하향은 #122 전처럼 같은 문장이다.
@pytest.mark.parametrize(
    ("who", "line", "body"),
    [
        (
            SELF,
            "- 반품 목록 대조: 제가 반품 목록을 대조해 차이 3건을 찾았습니다.",
            INTRO + "제가 반품 목록을 대조했습니다. 차이 3건을 찾았습니다.",
        ),
        (
            DOWN1,
            "- 반품 목록 대조: 피평가자가 반품 목록을 대조해 차이 3건을 찾았습니다.",
            "피평가자는 반품 목록을 대조했습니다. 차이 3건을 찾았습니다.",
        ),
        (
            SELF,
            "- 문의 응대: 제가 문의 내역을 분류하고 답변 지연 3건을 찾았습니다.",
            INTRO + "제가 문의 내역을 분류했습니다. 답변 지연 3건을 찾았습니다.",
        ),
    ],
)
def test_single_sentence_paste_draft_has_no_bare_stem(who, line, body):
    data = send(start(*who), "import", line)
    assert entry(data)["body"] == body


# 수치가 든 두 문장 줄: 행동 조각과 다음 문장이 붙어 수치 항목 이름이 원문과 달라지던 400이 없어진다.
@pytest.mark.parametrize(
    ("who", "line", "body"),
    [
        (
            SELF,
            "- 재고 대조: 제가 재고 120건을 대조해 차이 7건을 찾았습니다. 차이 7건 중 5건은 입력 누락이었습니다.",
            INTRO + "제가 재고 120건을 대조했습니다. 차이 7건을 찾았습니다. 차이 7건 중 5건은 입력 누락이었습니다.",
        ),
        (
            DOWN1,
            "- 재고 대조: 피평가자가 재고 120건을 대조해 차이 7건을 찾았습니다. 차이 7건 중 5건은 입력 누락이었습니다.",
            "피평가자는 재고 120건을 대조했습니다. 차이 7건을 찾았습니다. 차이 7건 중 5건은 입력 누락이었습니다.",
        ),
    ],
)
def test_numeric_two_sentence_paste_line_is_classified(who, line, body):
    data = send(start(*who), "import", line)
    assert entry(data)["body"] == body


# 역량 추천 근거(본인 행동)는 끝맺음만 바뀌고 같은 역량을 추천한다.
def test_paste_two_sentence_line_keeps_competency_recommendation():
    client = start(*SELF)
    send(client, "import", "- 재고 대조: 제가 재고 목록을 대조해 차이를 찾았습니다. 차이는 입력 누락이었습니다.")
    data = send(client, "confirm")
    assert data["recommendations"][P[0]] == ["전문성"]


DEMO = {
    SELF: (
        "가상 종이공방 하반기 업무 기록\n"
        "- 재료 대여 신청서 점검: 가상 종이공방 실습에서 제가 재료 대여 신청서 반려 사유를 분류하고 누락 항목을 정리해 마감 전에 빠진 신청서 3건을 사전 발견함\n"
        "- 실습 안내 설명회 모집: 가상 종이공방 안내 설명회 모집 목표 40명 중 실제 28명만 참석해 미달했으나, 제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함\n"
        "- 공방 안내문 보관: 행사 종료 후 남는 안내문을 보관함에 정리함"
    ),
    DOWN1: (
        "가상 종이공방 하반기 관찰 메모\n"
        "- 재료 대여 신청서 점검: 피평가자가 가상 종이공방 실습에서 재료 대여 신청서 반려 사유를 분류하고 누락 항목을 정리해 마감 전에 빠진 신청서 3건을 사전 발견함\n"
        "- 실습 안내 설명회 모집: 가상 종이공방 안내 설명회 모집 목표 40명 중 실제 28명만 참석해 미달했으나, 피평가자가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함\n"
        "- 공방 안내문 보관: 피평가자가 행사 종료 후 남는 안내문을 보관함에 정리함"
    ),
}


# #60 관찰 4: 예시 메모 성과 1을 문제해결능력에 연결하고 답변 칩을 보내도 역량 초안에 끊긴 구절이 없다.
@pytest.mark.parametrize(
    ("who", "answer", "body"),
    [
        (
            SELF,
            "반복 발생한 사유를 항목별로 분석해 핵심 원인을 파악했습니다.",
            (
                "문제해결능력 관련 행동입니다. 가상 종이공방 실습에서 제가 재료 대여 신청서 반려 사유를 분류하고 "
                "누락 항목을 정리했습니다. 반복 발생한 사유를 항목별로 분석해 핵심 원인을 파악했습니다. "
                "마감 전에 빠진 신청서 3건을 사전 발견했습니다."
            ),
        ),
        (
            DOWN1,
            "피평가자가 반복 발생한 사유를 항목별로 분석해 핵심 원인을 파악했습니다.",
            (
                "문제해결능력 관련 관찰 내용입니다. 피평가자는 가상 종이공방 실습에서 재료 대여 신청서 반려 사유를 분류하고 "
                "누락 항목을 정리했습니다. 반복 발생한 사유를 항목별로 분석해 핵심 원인을 파악했습니다. "
                "마감 전에 빠진 신청서 3건을 사전 발견했습니다."
            ),
        ),
    ],
)
def test_demo_competency_draft_has_no_cut_phrase(who, answer, body):
    client = start(*who)
    send(client, "import", DEMO[who])
    send(client, "confirm")
    send(client, "link", key="문제해결능력", source=P[0])
    data = send(client, "chat", answer, key="문제해결능력")
    assert entry(data, "문제해결능력")["body"] == body
    assert "정리 반복" not in entry(data, "문제해결능력")["body"]
