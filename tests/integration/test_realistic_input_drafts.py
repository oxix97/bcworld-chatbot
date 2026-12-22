"""실무 문체 가상 입력에서 빠지거나 거절되던 사실(#156)."""

import pytest
from fastapi.testclient import TestClient

from review_chatbot.ai.mock import MockAIClient
from review_chatbot.api import app
from review_chatbot.domain.models import Experience, P
from review_chatbot.policies import shortfall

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


ACTION = "거래처별 회수 일정을 관리하고 월 1회 영업팀과 회수 회의를 진행했습니다."
CAUSE = "원인은 거래처의 자금 사정으로 입금이 지연된 것이었습니다."
RESPONSE = "제가 거래처에 분할 입금을 다시 연락했습니다."
PLAN = "다음 분기에는 월초에 일정을 확정하겠습니다."


def _body(data):
    return data["review"]["entries"][P[0]]["body"]


def _chat(client, *turns):
    for text in turns:
        data = _send(client, "chat", text)
    return data


def test_chat_keeps_activity_sentence_once():
    client = TestClient(app)
    client.get(URL)
    data = _chat(client, COLLECT + " 미달했습니다. 팀은 회수 현황표를 공유했습니다.", CAUSE, RESPONSE, PLAN)
    body = _body(data)
    assert body.count(ACTION) == 1
    assert "팀은" not in body and "미달했습니다." not in body
    labels = [(s["label"], s["text"]) for s in data["draft_segments"][P[0]]]
    assert labels[1] == (None, ACTION)
    assert [label for label, _ in labels] == ["목표·실적", None, "원인", "대응", "계획"]


def test_paste_shortfall_keeps_activity_without_calling_it_response():
    client = TestClient(app)
    client.get(URL)
    _send(client, "import", COLLECT)
    data = _chat(client, CAUSE, "따로 시도한 일 없음", PLAN)
    assert _body(data).count(ACTION) == 1
    segments = data["draft_segments"][P[0]]
    assert [s["label"] for s in segments] == ["목표·실적", None, "원인", "계획"]


def test_paste_response_sentence_is_not_repeated_as_activity():
    client = TestClient(app)
    client.get(URL)
    data = _send(
        client,
        "import",
        "- 안내 설명회 모집: 목표 40명 중 실제 28명만 참석해 미달했으나, "
        "제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
    )
    assert _body(data).count("다시 전달했습니다") == 1


def test_activity_sharing_a_sentence_with_the_cause_is_kept_once():
    client = TestClient(app)
    client.get(URL)
    data = _send(
        client,
        "import",
        "- 안내 설명회 모집: 목표 40명 중 실제 28명만 참석했으며, 공지 인력이 부족해 안내 메일을 두 차례 전달함",
    )
    body = _body(data)
    assert body.count("안내 메일을 두 차례 전달했습니다.") == 1
    assert body.count("부족") == 1


def test_downward_activity_follows_observed_style():
    x_turns = (
        "피평가자의 안내 설명회 모집 목표는 40명이었는데 실제 참석은 28명이었습니다. "
        "참석 대상 명단을 정리했습니다. 제가 안내 문안을 검토했습니다."
    )
    ai = MockAIClient()
    x = Experience()
    ai.extract_evidence(x, x_turns, stage="하향 1차")
    body = ai.generate_performance(x, stage="하향 1차").body
    assert "피평가자는 참석 대상 명단을 정리했습니다." in body
    assert "검토" not in body


CLOSING = (
    "1. 월 결산 마감 익월 8영업일 → 5영업일로 3영업일 단축\n"
    "2. 부서별 증빙 제출 일정표를 운영하고 미제출 부서를 주 1회 확인하여 증빙 누락 월평균 14건 → 3건으로 감소\n"
    "3. 결산 점검표를 새로 작성하여 팀 내 공유"
)


def test_before_after_line_is_a_result_and_gets_a_performance_slot():
    client = TestClient(app)
    client.get(URL)
    data = _send(client, "import", CLOSING)
    assert [item["slot"] for item in data["imports"]] == ["성과 1", "성과 2", "사용 안 함"]
    first = _experience(data)
    assert first["action"] == ""
    assert "5영업일" in first["result"]


CARD = "법인카드 증빙 기한 내 제출률 목표 95%, 실적 88%로 목표 미달. 제출 안내 메일을 월 2회 발송함."


def test_paste_shortfall_draft_names_the_work():
    client = TestClient(app)
    client.get(URL)
    body = _body(_send(client, "import", CARD))
    assert body.startswith("법인카드 증빙 기한 내 제출률 목표 95% 대비 ")
    assert "제출 안내 메일을 월 2회 발송했습니다." in body


@pytest.mark.parametrize("title", ["실적이 부진해", "3분기 모집", ""])
def test_title_fragment_or_number_is_not_used_as_work_name(title):
    x = Experience(title=title, goal="10", actual="7", unit="건")
    assert shortfall.goal_actual_sentence(x).startswith("목표 10건 대비 ")


@pytest.mark.parametrize(
    ("action", "cause"),
    [
        ("확인함.", "원인은 거래처 확인 지연이었습니다."),
        ("결과를 공유했습니다.", "원인은 결과를 공유하는 절차의 부족이었습니다."),
        ("회수 일정을 확인해 안내함.", "원인은 회수 일정을 확인하지 못한 것이었습니다."),
        ("함.", "원인은 인력 부족이었습니다."),
    ],
)
def test_short_activity_is_not_treated_as_part_of_another_sentence(action, cause):
    x = Experience(goal="10", actual="7", unit="건", action=action, cause=cause)
    labels = [label for label, _ in shortfall.draft_parts(x)]
    assert labels == ["목표·실적", None, "원인"]


def test_clause_rewritten_by_the_splitter_is_not_repeated():
    x = Experience(
        goal="10",
        actual="7",
        unit="건",
        action="제가 안내 문구를 바꿨습니다.",
        response="제가 안내 문구를 바꿔 문의를 줄임",
    )
    labels = [label for label, _ in shortfall.draft_parts(x)]
    assert labels == ["목표·실적", "대응"]


def test_downward_activities_name_the_evaluee_once():
    x = Experience(
        goal="10",
        actual="7",
        unit="건",
        action="제가 일정을 관리함. 회의를 진행했습니다.",
        empty_response=True,
    )
    parts = shortfall.draft_parts(x, downward=True)
    assert parts[1:] == [
        (None, "피평가자는 일정을 관리했습니다."),
        (None, "회의를 진행했습니다."),
    ]
