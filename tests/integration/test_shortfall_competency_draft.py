"""붙여넣기 목표 미달 줄을 역량에 연결할 때의 사례 값·역량 추천·역량 초안(#151·#152).

FastAPI 경로(TestClient)와 Mock으로 확인합니다. 예시 메모는 웹 `PASTE_DEMO_EXAMPLE`·`PASTE_DOWNWARD_DEMO_EXAMPLE`을
그대로 읽고, #152 메모와 변형 줄은 이 파일에서 새로 지은 가상 문장입니다.
"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_chatbot.ai.prompts import DOWNWARD_QUESTIONS, QUESTIONS
from review_chatbot.api import app
from review_chatbot.domain.models import C, P

ROOT = Path(__file__).resolve().parents[2]
URL = "/api/review"
MAIN_TSX = (ROOT / "web" / "src" / "main.tsx").read_text(encoding="utf-8")
SELF = ("팀원", None)
DOWN1 = ("직책자", "하향 1차")
DOWN2 = ("직책자", "하향 2차")
CAUSE = "사전 안내 시점이 늦어 참여가 부족했습니다."
NO_RESPONSE = "따로 시도한 일은 없어요."
PLAN = "다음에는 사전 안내 시점을 앞당기겠습니다."
EXPERTISE_CHIP = "업무 기준에 따라 항목과 자료를 대조해 확인했습니다."
FACT = "가상 종이공방 안내 설명회 모집 목표 40명 중 실제 28명만 참석해"
NO_ACTION_MEMO = {
    SELF: (
        "가상 종이공방 하반기 업무 기록\n"
        "- 재료 대여 신청서 점검: 가상 종이공방 실습에서 제가 재료 대여 신청서 반려 사유를 분류하고 누락 항목을 정리해 마감 전에 빠진 신청서 3건을 사전 발견함\n"
        f"- 실습 안내 설명회 모집: {FACT} 미달함"
    ),
    DOWN1: (
        "가상 종이공방 하반기 관찰 메모\n"
        "- 재료 대여 신청서 점검: 피평가자가 가상 종이공방 실습에서 재료 대여 신청서 반려 사유를 분류하고 누락 항목을 정리해 마감 전에 빠진 신청서 3건을 사전 발견함\n"
        f"- 실습 안내 설명회 모집: {FACT} 미달함"
    ),
}
NO_ACTION_MEMO[DOWN2] = NO_ACTION_MEMO[DOWN1]
# 역량 초안에 남으면 안 되는 메모체 종결·끊긴 절(#151)
MEMO_STYLE = re.compile(r"[가-힣]함(?:\s|$)|(?:으나|지만|는데)\.")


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


def demo_memo(downward):
    name = "PASTE_DOWNWARD_DEMO_EXAMPLE" if downward else "PASTE_DEMO_EXAMPLE"
    found = re.search(rf"export const {name} = \[(.*?)\]\.join", MAIN_TSX, re.DOTALL)
    assert found is not None
    return "\n".join(re.findall(r'"([^"]*)"', found.group(1)))


def experience(data, key):
    return data["review"]["experiences"][data["review"]["entries"][key]["source"]]


def sentences(body):
    return [s for s in re.split(r"(?<=[.!?])\s+", body) if s]


def confirmed_demo(who):
    """가이드 6단계 5번 동선: 예시 메모 → 성과 2 원인·계획 칩 → 성과 2·성과 1 확정."""
    client = start(*who)
    send(client, "import", demo_memo(who != SELF))
    send(client, "chat", CAUSE, key=P[1])
    send(client, "chat", PLAN, key=P[1])
    send(client, "confirm", key=P[1])
    return client, send(client, "confirm", key=P[0])


EXPERTISE_BODY = {
    SELF: (
        "전문성 관련 행동입니다. 제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달했습니다. "
        "업무 기준에 따라 항목과 자료를 대조해 확인했습니다. 사전 안내 시점이 늦어 참여가 부족했습니다. "
        "다음에는 사전 안내 시점을 앞당기겠습니다."
    ),
    DOWN1: (
        "전문성 관련 관찰 내용입니다. 피평가자는 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달했습니다. "
        "업무 기준에 따라 항목과 자료를 대조해 확인했습니다."
    ),
}
EXPERTISE_BODY[DOWN2] = EXPERTISE_BODY[DOWN1]


# 이슈 #151 재현 단계 3·4: 전문성 초안의 모든 문장이 존댓말 완결 문장이고 같은 문장이 두 번 나오지 않는다.
@pytest.mark.parametrize("who", [SELF, DOWN1, DOWN2], ids=["self", "down1", "down2"])
def test_demo_shortfall_case_expertise_draft_has_no_memo_clause(who):
    client, _ = confirmed_demo(who)
    send(client, "link", key="전문성", source=P[1])
    data = send(client, "chat", EXPERTISE_CHIP, key="전문성")
    body = data["review"]["entries"]["전문성"]["body"]
    assert body == EXPERTISE_BODY[who]
    assert not MEMO_STYLE.search(body)
    assert "미달했으나" not in body
    assert len(sentences(body)) == len(set(sentences(body)))
    x = experience(data, "전문성")
    assert x["result"] == ""
    actor = "제가" if who == SELF else "피평가자가"
    assert x["action"] == (
        f"{actor} 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달했습니다. {EXPERTISE_CHIP}"
    )


# 가이드 3·6단계 인용 값은 그대로다: 분류 카드 질문 수, 성과 2 초안, 역량 연결 표 상태.
@pytest.mark.parametrize("who", [SELF, DOWN1], ids=["self", "down1"])
def test_demo_guide_values_are_unchanged(who):
    client = start(*who)
    data = send(client, "import", demo_memo(who != SELF))
    cards = {item["title"]: (item["slot"], item["expected_questions"]) for item in data["imports"]}
    assert cards == {
        "재료 대여 신청서 점검": (P[0], 0),
        "실습 안내 설명회 모집": (P[1], 2),
        "공방 안내문 보관": ("사용 안 함", 1),
    }
    _, data = confirmed_demo(who)
    actor = "제가" if who == SELF else "피평가자는"
    plan = PLAN if who == SELF else "피평가자는 다음에는 사전 안내 시점을 앞당기기로 했습니다."
    assert data["review"]["entries"][P[1]]["body"] == (
        "실습 안내 설명회 모집 목표 40명 대비 실적은 28명에 그쳐 목표에 미치지 못했습니다. "
        f"{CAUSE} {actor} 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달했습니다. {plan}"
    )
    status = {i["competency"]: i["label"] for i in data["competency_recommendations"]["items"]}
    assert status == {k: "질문 필요" if k == "문제해결능력" else "근거 없음" for k in C}


def confirmed_no_action(who):
    """이슈 #152 재현 단계 1~3: 본인 행동 없는 미달 줄 → 원인·대응 없음·계획 칩 → 성과 2·성과 1 확정."""
    client = start(*who)
    data = send(client, "import", NO_ACTION_MEMO[who])
    for text in (CAUSE, NO_RESPONSE, PLAN):
        send(client, "chat", text, key=P[1])
    send(client, "confirm", key=P[1])
    return client, data, send(client, "confirm", key=P[0])


# 이슈 #152: 미달 사실 문장은 본인 행동·결과로 저장되지 않고, 행동 없는 성과 2는 역량 근거로 추천되지 않는다.
@pytest.mark.parametrize("who", [SELF, DOWN1, DOWN2], ids=["self", "down1", "down2"])
def test_shortfall_fact_is_not_own_action_or_recommendation_evidence(who):
    client, imported, data = confirmed_no_action(who)
    card = next(i for i in imported["imports"] if i["title"] == "실습 안내 설명회 모집")
    assert (card["slot"], card["expected_questions"], card["is_shortfall"]) == (P[1], 3, True)
    assert "action" not in card["confirmed_fields"] and "result" not in card["confirmed_fields"]
    assert (card["confirmed_fields"]["goal"], card["confirmed_fields"]["actual"]) == ("40", "28")
    x = experience(data, P[1])
    assert (x["action"], x["result"]) == ("", "")
    assert data["recommendations"][P[1]] == []
    rows = {i["competency"]: i for i in data["competency_recommendations"]["items"]}
    assert all(row["source"] != P[1] for row in rows.values())
    assert rows["커뮤니케이션"]["label"] == "근거 없음"
    assert (rows["문제해결능력"]["label"], rows["문제해결능력"]["source"]) == ("질문 필요", P[0])

    data = send(client, "link_all", "\n".join(k for k, r in rows.items() if r["status"] != "none"), key="역량 전체")
    assert data["review"]["entries"]["커뮤니케이션"]["body"] == ""
    assert data["review"]["entries"]["커뮤니케이션"]["source"] == ""


# 근거 없음 역량을 직접 연결해도 행동 없는 초안을 만들지 않고 본인 행동을 묻는다.
@pytest.mark.parametrize("who", [SELF, DOWN1], ids=["self", "down1"])
def test_linking_no_action_shortfall_asks_for_own_action(who):
    client, _, _ = confirmed_no_action(who)
    data = send(client, "link", key="커뮤니케이션", source=P[1])
    entry = data["review"]["entries"]["커뮤니케이션"]
    assert entry["body"] == ""
    question = QUESTIONS["행동"] if who == SELF else DOWNWARD_QUESTIONS["행동"]
    assert entry["turns"][-1]["reply"] == question


# 성과 초안은 바뀌지 않는다: 목표·실적·원인·계획 세 문장(대응 없음).
@pytest.mark.parametrize("who", [SELF, DOWN1], ids=["self", "down1"])
def test_no_action_shortfall_performance_draft_is_unchanged(who):
    _, imported, data = confirmed_no_action(who)
    goal_actual = "실습 안내 설명회 모집 목표 40명 대비 실적은 28명에 그쳐 목표에 미치지 못했습니다."
    assert imported["review"]["entries"][P[1]]["body"] == goal_actual
    plan = PLAN if who == SELF else "피평가자는 다음에는 사전 안내 시점을 앞당기기로 했습니다."
    assert data["review"]["entries"][P[1]]["body"] == f"{goal_actual} {CAUSE} {plan}"
    labels = [s["label"] for s in data["draft_segments"][P[1]]]
    assert labels == ["목표·실적", "원인", "계획"]


# 셋째 줄(결과 없는 일반 업무)이 있어도 본인 행동 없는 미달 업무가 성과 슬롯을 지킨다(#152 전과 같은 배정).
def test_no_action_shortfall_keeps_performance_slot():
    memo = NO_ACTION_MEMO[SELF] + "\n- 공방 안내문 보관: 행사 종료 후 남는 안내문을 보관함에 정리함"
    data = send(start(*SELF), "import", memo)
    assert [(i["title"], i["slot"]) for i in data["imports"]] == [
        ("재료 대여 신청서 점검", P[0]),
        ("실습 안내 설명회 모집", P[1]),
        ("공방 안내문 보관", "사용 안 함"),
    ]


# 본인 행동이 없어도 미달 업무의 첫 답은 활동 목록 재질문이 아니라 원인으로 받는다(#152 전과 같은 질문 순서).
def test_no_action_shortfall_first_short_answer_is_cause():
    client = start(*SELF)
    send(client, "import", NO_ACTION_MEMO[SELF])
    data = send(client, "chat", "안내 일정 검토", key=P[1])
    x = experience(data, P[1])
    assert (x["action"], x["cause"]) == ("", "안내 일정 검토.")
    assert data["review"]["entries"][P[1]]["turns"][-1]["reply"] == QUESTIONS["대응"]
