"""같은 단위 수치가 둘인 업무의 숫자 정정 API 흐름(#96).

이슈 #96 재현 단계를 FastAPI 경로(TestClient)로 그대로 따라갑니다. 메모는 evals.kpi_cases의
PST-01 가상 메모와 test_core_flows.py의 가상 노을 수리소 메모 문구를 씁니다.
"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_chatbot.ai.mock import AMBIGUOUS_COUNT_MESSAGE, MISSING_COUNT_MESSAGE
from review_chatbot.api import app
from review_chatbot.domain.models import P

URL = "/api/review"
ROOT = Path(__file__).resolve().parents[2]
GROUNDING_DETAIL = "수치의 항목과 기간을 입력한 근거 그대로 확인해 주세요."
CONFLICT_REPLY = "수치가 충돌합니다. 맞는 값을 ‘누락은 9건으로 정정합니다.’처럼 입력하세요."
ACTION = "신청서와 증빙 40건을 대조했습니다."
RESULT = "누락 3건을 사전에 찾음"
SINGLE_COUNT_MEMO = (
    "가상 노을 수리소 메모\n"
    "- 접수 대장 대조: 수리 접수 대장과 부품 기록을 대조해 누락 2건을 찾음\n"
    "- 공구함 정리: 작업대 공구함 위치를 정리함"
)
EDITED = "신청서와 증빙 40건을 대조했습니다. 누락 4건을 사전에 찾았습니다."


@pytest.fixture
def memo(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from evals.kpi_cases import corpus_v2

    return next(c for c in corpus_v2() if c["id"] == "PST-01")["turns"][0]


def send(client, op, text="", expected=200):
    res = client.post(URL, json={"key": P[0], "op": op, "text": text})
    assert res.status_code == expected, res.text
    return res.json()


def imported(memo):
    client = TestClient(app)
    assert client.get(URL).status_code == 200
    send(client, "role", "팀원")
    return client, send(client, "import", memo)


def first(data):
    entry = data["review"]["entries"][P[0]]
    return entry, data["review"]["experiences"][entry["source"]]


def test_import_keeps_two_counts_in_separate_fields(memo):
    _, data = imported(memo)
    entry, x = first(data)
    assert (x["action"], x["result"]) == (ACTION, RESULT)
    assert "40건" in entry["body"] and "누락 3건" in entry["body"]


@pytest.mark.parametrize(
    "text",
    [
        "누락 3건이 아니라 4건으로 정정합니다.",
        "3건이 아니라 4건으로 정정합니다.",
        "누락 4건으로 정정합니다.",
    ],
)
def test_missing_count_correction_keeps_the_other_count(memo, text):
    client, _ = imported(memo)
    data = send(client, "chat", text)
    entry, x = first(data)
    assert (x["action"], x["result"]) == (ACTION, "누락 4건을 사전에 찾음")
    assert "40건" in entry["body"] and "누락 4건" in entry["body"]
    assert "누락 3건" not in entry["body"]
    assert entry["turns"][-1]["action"] == "REVISE"
    assert send(client, "confirm")["review"]["entries"][P[0]]["status"] == "CONFIRMED"


def test_compared_count_correction_keeps_the_missing_count(memo):
    client, _ = imported(memo)
    entry, x = first(send(client, "chat", "40건이 아니라 50건으로 정정합니다."))
    assert (x["action"], x["result"]) == ("신청서와 증빙 50건을 대조했습니다.", RESULT)
    assert "50건" in entry["body"] and "40건" not in entry["body"]


def test_ambiguous_count_correction_asks_for_the_target_and_keeps_state(memo):
    client, _ = imported(memo)
    before = client.get(URL).json()
    detail = send(client, "chat", "4건으로 정정합니다.", expected=400)["detail"]
    assert detail == AMBIGUOUS_COUNT_MESSAGE.format(unit="건")
    assert client.get(URL).json() == before


def test_single_count_memo_correction_still_works():
    client, _ = imported(SINGLE_COUNT_MEMO)
    _, x = first(send(client, "chat", "누락 2건이 아니라 3건으로 정정합니다."))
    assert x["result"] == "누락 3건을 찾음"


def test_statement_without_correction_word_stays_a_conflict(memo):
    client, _ = imported(memo)
    entry, x = first(send(client, "chat", "누락 건수는 4건입니다."))
    assert x["result"] == RESULT and x["conflict"]
    assert (entry["turns"][-1]["action"], entry["turns"][-1]["reply"]) == (
        "PARTIAL",
        CONFLICT_REPLY,
    )


def test_example_in_conflict_reply_can_be_sent_as_written(memo):
    """안내에 적힌 예시를 그대로 보내면 충돌이 풀립니다(#263)."""
    client, _ = imported(memo)
    entry, _ = first(send(client, "chat", "누락 건수는 9건입니다."))
    example = re.search("‘(.+)’", entry["turns"][-1]["reply"])[1]
    entry, x = first(send(client, "chat", example))
    assert (x["action"], x["result"]) == (ACTION, "누락 9건을 사전에 찾음")
    assert not x["conflict"] and "충돌" not in entry["turns"][-1]["reply"]


def test_correction_of_another_unit_does_not_clear_the_conflict():
    """시간이 충돌했는데 건수 예시를 그대로 보내면, 고친 수치가 없으므로 충돌을 풀지 않습니다(#263)."""
    client = TestClient(app)
    assert client.get(URL).status_code == 200
    send(client, "chat", "제가 가상 정산표를 고쳐 처리 시간을 3시간으로 줄였습니다.")
    _, x = first(send(client, "chat", "처리 시간은 2시간입니다."))
    assert x["conflict"]
    before = client.get(URL).json()
    detail = send(client, "chat", "누락은 9건으로 정정합니다.", expected=400)["detail"]
    assert detail == MISSING_COUNT_MESSAGE.format(unit="건")
    assert client.get(URL).json() == before
    entry, x = first(send(client, "chat", "처리 시간은 2시간으로 정정합니다."))
    assert not x["conflict"] and "2시간" in entry["body"] and "3시간" not in entry["body"]


def test_conflicting_count_in_shortfall_response_is_corrected():
    """충돌한 수치가 행동·결과가 아니라 대응에 있어도 정정한 값으로 바꿉니다(#263)."""
    client = TestClient(app)
    assert client.get(URL).status_code == 200
    for text in (
        "가상 신청 처리 목표 120건, 실적 98건으로 미달했습니다.",
        "담당 인력이 줄었기 때문입니다.",
        "제가 신청서 70건을 다시 대조했습니다.",
        "다음 분기에는 접수 순서를 정하겠습니다.",
    ):
        send(client, "chat", text)
    _, x = first(send(client, "chat", "신청서는 50건입니다."))
    assert x["conflict"] and "70건" in x["response"]
    entry, x = first(send(client, "chat", "신청서는 50건으로 정정합니다."))
    assert not x["conflict"] and "50건" in x["response"]
    assert "50건" in entry["body"] and "70건" not in entry["body"]


def test_direct_edit_needs_the_count_in_evidence_first(memo):
    client, _ = imported(memo)
    before = client.get(URL).json()
    # 직접 편집은 근거에 없는 수치를 넣을 수 없습니다(기존 정책 유지).
    assert send(client, "edit", EDITED, expected=400)["detail"] == GROUNDING_DETAIL
    assert client.get(URL).json() == before
    # 대화로 근거를 정정한 뒤에는 같은 편집이 통과합니다.
    send(client, "chat", "누락 3건이 아니라 4건으로 정정합니다.")
    entry = send(client, "edit", EDITED)["review"]["entries"][P[0]]
    assert entry["body"] == EDITED and entry["edited"]


def test_shortened_item_name_correction_through_api():
    client = TestClient(app)
    assert client.get(URL).status_code == 200
    send(client, "chat", "제가 가상 신청서 누락 5건을 정리했습니다.")
    entry, _ = first(send(client, "chat", "누락 3건으로 정정합니다."))
    assert "누락 3건" in entry["body"]


def test_joined_action_and_count_through_api():
    client = TestClient(app)
    assert client.get(URL).status_code == 200
    data = send(client, "chat", "제가 가상 신청서 40건을 점검해 누락 5건을 찾았습니다.")
    entry, _ = first(data)
    assert "누락 5건을 찾았습니다" in entry["body"]


def test_day_correction_through_api():
    client = TestClient(app)
    assert client.get(URL).status_code == 200
    send(client, "role", "팀원")
    send(client, "chat", "제가 가상 신청서를 점검했습니다. 처리 시간이 5일로 줄었습니다.")
    data = send(client, "chat", "처리 시간 3일로 정정합니다.")
    body = data["review"]["entries"][P[0]]["body"]
    assert "3일" in body and "5일" not in body


def test_unreadable_count_is_a_client_error():
    client = TestClient(app)
    assert client.get(URL).status_code == 200
    send(client, "role", "팀원")
    first = send(client, "chat", "제가 가상 신청서 누락 5건을 정리했습니다.")
    send(client, "chat", "누락 1,50건으로 정정합니다.", expected=400)
    after = client.get(URL).json()
    assert after["review"]["entries"][P[0]]["body"] == first["review"]["entries"][P[0]]["body"]
