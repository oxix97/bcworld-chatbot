"""Supplementary HTTP checks grouped by self-review screen."""

from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import C, O, P
from review_chatbot.examples import EXAMPLES

URL = "/api/review"


def send(client, key, op, text="", source="", expected=200):
    response = client.post(
        URL, json={"key": key, "op": op, "text": text, "source": source}
    )
    assert response.status_code == expected, response.text
    return response.json()


def test_start_and_reset():
    client = TestClient(app)
    send(client, P[0], "chat", "결산", expected=409)
    first = client.get(URL).json()
    assert first["count"] == 0 and not first["review"]["experiences"]
    assert (
        len(first["criteria"]["active"]) == 2
        and len(first["criteria"]["inactive"]) == 5
    )
    send(client, P[1], "chat", EXAMPLES[1][0])
    assert client.get(URL).json()["review"]["experiences"]
    reset = client.delete(URL).json()
    assert (
        reset["review"]["id"] != first["review"]["id"]
        and not reset["review"]["experiences"]
        and reset["count"] == 0
    )


def test_chat_partial():
    client = TestClient(app)
    client.get(URL)
    key = P[0]
    for t, a in zip(EXAMPLES[0], ["ASK", "ASK", "DRAFT", "REVISE"], strict=True):
        item = send(client, key, "chat", t)["review"]["entries"][key]
        assert item["turns"][-1]["action"] == a
    assert "팀이 만든" in item["achievement"] and "분류" in item["body"]
    client.delete(URL)
    send(client, key, "chat", "제가 반려 사유를 분석했어요.")
    assert (
        send(client, key, "skip")["review"]["entries"][key]["turns"][-1]["action"]
        == "PARTIAL"
    )
    send(client, key, "confirm", expected=400)
    assert (
        send(client, key, "accept")["review"]["entries"][key]["status"] == "CONFIRMED"
    )


def test_experience_includes_shortfall_fields_in_api_response():
    client = TestClient(app)
    client.get(URL)
    data = send(client, P[1], "chat", EXAMPLES[1][0])
    source = data["review"]["entries"][P[1]]["source"]
    exp = data["review"]["experiences"][source]
    for field in ("goal", "actual", "unit", "cause", "response", "plan"):
        assert exp[field] == ""
    assert exp["empty_response"] is False


def test_competency():
    client = TestClient(app)
    client.get(URL)
    p, k = P[1], C[1]
    send(client, p, "chat", EXAMPLES[1][0])
    send(client, k, "link", source=p, expected=400)
    send(client, p, "confirm")
    entries = send(client, k, "link", source=p)["review"]["entries"]
    assert entries[p]["source"] == entries[k]["source"]
    assert send(client, k, "grade", "A")["review"]["entries"][k]["grade"] == "A"
    for _ in range(2):
        assert send(client, k, "confirm")["count"] == 1
    result = send(client, k, "new")
    entries = result["review"]["entries"]
    assert (
        result["count"] == 0
        and entries[k]["source"] != entries[p]["source"]
        and not entries[k]["body"]
        and "2건" in entries[p]["body"]
    )


def test_edit():
    client = TestClient(app)
    client.get(URL)
    k = P[1]

    def entry(op, text=""):
        return send(client, k, op, text)["review"]["entries"][k]

    original = entry("chat", EXAMPLES[1][0])["body"]
    assert entry("feedback")["turns"][-1]["action"] == "FEEDBACK"
    proposed = entry("revise")
    assert proposed["proposal"] and proposed["body"] == original
    kept = entry("keep")
    assert kept["body"] == original and not kept["proposal"]
    proposal = entry("revise")["proposal"]
    assert entry("apply")["body"] == proposal
    entry("confirm")
    edited = entry("edit", "전표를 대조했습니다.")
    assert (
        edited["status"] == "NEEDS_REVIEW" and edited["body"] == "전표를 대조했습니다."
    )
    send(client, k, "edit", "중복 99건", expected=400)
    assert client.get(URL).json()["review"]["entries"][k] == edited


def test_final_and_invalid():
    client = TestClient(app)
    client.get(URL)
    send(client, O, "overall", expected=400)
    send(client, P[0], "grade", "Z", expected=400)
    send(client, P[0], "submit", expected=422)
    send(client, P[0], "chat", "가" * 3001, expected=422)
    assert not client.get(URL).json()["review"]["experiences"]


def test_empty_confirmation():
    client = TestClient(app)
    first = client.get(URL).json()
    for k in [*P, *C, O]:
        send(client, k, "confirm", expected=400)
    assert client.get(URL).json()["review"] == first["review"]


def test_expired_review_requires_copy_before_restart():
    client = TestClient(app)
    response = client.post(URL, json={"key": P[0], "op": "chat", "text": "결산"})
    assert response.status_code == 409
    assert response.headers["X-Review-Expired"] == "1"
    assert "복사" in response.json()["detail"]
    assert client.delete(URL).json()["count"] == 0


def test_demo_flow_keeps_same_task_across_title_chat_and_draft():
    client = TestClient(app)
    examples = client.get(URL).json()["examples"]

    for turn in examples[P[0]]:
        p0 = send(client, P[0], "chat", turn)["review"]["entries"][P[0]]
    assert p0["title"] == "재료 대여 신청서 누락 개선"
    assert "종이공방 확인표" in p0["achievement"]
    assert "재료 대여 신청서" in p0["achievement"]
    assert "재료 대여 신청서" in p0["body"]
    assert "반려 사유" in p0["body"]
    for field in (p0["title"], p0["achievement"], p0["body"]):
        assert "결산" not in field
        assert "증빙" not in field

    for turn in examples[P[1]]:
        p1 = send(client, P[1], "chat", turn)["review"]["entries"][P[1]]
    assert p1["title"] == "전표와 연습 주문서 대조"
    assert "연습 주문서" in p1["body"]
    assert "중복 등록 1건" in p1["body"]
    for field in (p1["title"], p1["achievement"], p1["body"]):
        assert "증빙" not in field
        assert "중복 입력" not in field


def test_evidence_sources_and_remaining_questions_api():
    client = TestClient(app)
    initial = client.get(URL).json()
    expected_keys = set(P + C)
    assert set(initial["evidence_sources"]) == expected_keys
    assert set(initial["remaining_questions"]) == expected_keys
    assert all(v == {} for v in initial["evidence_sources"].values())
    assert all(v == 0 for v in initial["remaining_questions"].values())

    turn1 = send(client, P[0], "chat", "가상 결산 서류가 자주 누락됐습니다.")
    assert turn1["review"]["entries"][P[0]]["turns"][-1]["action"] == "ASK"
    assert turn1["evidence_sources"][P[0]] == {"situation": "answer"}
    assert turn1["remaining_questions"][P[0]] == 2

    turn2 = send(
        client,
        P[0],
        "chat",
        "제가 가상 서류의 반려 사유를 분석해 확인표를 만들었습니다.",
    )
    assert turn2["review"]["entries"][P[0]]["turns"][-1]["action"] == "ASK"
    assert turn2["evidence_sources"][P[0]] == {
        "situation": "answer",
        "action": "answer",
    }
    assert turn2["remaining_questions"][P[0]] == 1

    turn3 = send(client, P[0], "chat", "마감 전에 빠진 서류를 발견했습니다.")
    assert turn3["review"]["entries"][P[0]]["turns"][-1]["action"] == "DRAFT"
    assert turn3["evidence_sources"][P[0]] == {
        "situation": "answer",
        "action": "answer",
        "result": "answer",
    }
    assert turn3["remaining_questions"][P[0]] == 0
    exp_id = turn3["review"]["entries"][P[0]]["source"]
    assert (
        turn3["review"]["experiences"][exp_id]["evidence_sources"]
        == turn3["evidence_sources"][P[0]]
    )

    send(client, P[0], "confirm")
    linked = send(client, C[0], "link", source=P[0])
    assert linked["evidence_sources"][C[0]] == linked["evidence_sources"][P[0]]
    assert linked["remaining_questions"][C[0]] == 0
    assert all(t["action"] != "ASK" for t in linked["review"]["entries"][C[0]]["turns"])

    reset = client.delete(URL).json()
    assert all(v == {} for v in reset["evidence_sources"].values())
    assert all(v == 0 for v in reset["remaining_questions"].values())
