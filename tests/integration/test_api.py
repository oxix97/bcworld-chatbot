from concurrent.futures import ThreadPoolExecutor
from threading import Event

from fastapi.testclient import TestClient

from review_chatbot import api
from review_chatbot.domain.models import UNUSED_SLOT, C, O, P
from review_chatbot.examples import EXAMPLES
from review_chatbot.policies.questions import MULTIPLE_TASKS_MESSAGE

app = api.app


def test_web():
    client = TestClient(app)
    url = "/api/review"
    initial = client.get(url).json()["review"]["id"]

    def run(key, op="chat", text="", source="", expected=200):
        result = client.post(
            url, json={"key": key, "op": op, "text": text, "source": source}
        )
        assert result.status_code == expected, result.text
        return result.json()

    run(P[0], text="가상계좌", expected=400)
    assert not client.get(url).json()["review"]["experiences"]
    for i in range(2):
        for text in EXAMPLES[i][: 4 if not i else 1]:
            run(P[i], text=text)
        run(P[i], "confirm")
        linked = run(C[i], "link", source=P[i])
        if not i:
            assert linked["review"]["entries"][C[i]]["turns"][-1]["action"] == "ASK"
            run(C[i], text="분류 결과를 분석해 누락 원인을 파악했습니다.")
            run(P[i], "confirm")
        run(C[i], "grade", "A")
        run(C[i], "confirm")
    # 성과 2개와 역량 2개만 확정했으므로 종합은 임시(PARTIAL)이고 '확정'은 거절됩니다.
    overall = run(O, "overall")["review"]["entries"][O]
    assert overall["quality"] == "PARTIAL"
    run(O, "confirm", expected=400)
    assert run(O, "accept")["count"] == 2
    result = run(P[1], text=EXAMPLES[1][1])
    assert result["count"] == 1
    assert result["review"]["entries"][O]["status"] == "NEEDS_REVIEW"
    run(P[1], "confirm")
    run(C[1], "confirm")
    assert "1건" in run(O, "overall")["review"]["entries"][O]["body"]
    assert not TestClient(app).get(url).json()["review"]["experiences"]
    assert client.delete(url).json()["review"]["id"] != initial


def test_import_response_structure_assign_merge_and_exc08():
    client = TestClient(app)
    url = "/api/review"
    init_data = client.get(url).json()
    assert init_data["imports"] == []

    def run(key, op="chat", text="", source="", expected=200):
        result = client.post(
            url, json={"key": key, "op": op, "text": text, "source": source}
        )
        assert result.status_code == expected, result.text
        return result.json()

    memo = (
        "가상 이슬 온실 하반기 기록\n"
        "- 설명회 참석자 모집: 목표 30명 중 22명만 참석해 미달했으나, 일정 공지가 늦은 원인을 파악하고 사전 리마인드를 적용해 차기 회차 준비를 보완함\n"
        "- 장비 안전 점검: 온실 센서 15곳을 전수 점검해 노후 배선 2건을 사전 교체함\n"
        "- 안내 포스터 보관: 행사 종료 후 남는 포스터를 보관함에 정리"
    )
    data = run(P[0], "import", text=memo)
    imports = data["imports"]
    assert len(imports) == 3

    expected_keys = {
        "id",
        "title",
        "slot",
        "confirmed_fields",
        "missing_fields",
        "source_quote",
        "expected_questions",
        "is_shortfall",
        "items",
    }
    for item in imports:
        assert set(item.keys()) == expected_keys
        assert isinstance(item["id"], str) and item["id"]
        assert isinstance(item["title"], str) and item["title"]
        assert isinstance(item["slot"], str)
        assert isinstance(item["confirmed_fields"], dict)
        assert isinstance(item["missing_fields"], list)
        assert isinstance(item["source_quote"], str) and item["source_quote"]
        assert isinstance(item["expected_questions"], int)
        assert isinstance(item["is_shortfall"], bool)

    assert data["evidence_sources"][P[0]]
    assert all(v == "memo" for v in data["evidence_sources"][P[0]].values())
    assert data["remaining_questions"][P[0]] == imports[0]["expected_questions"]

    p0_body_before = data["review"]["entries"][P[0]]["body"]
    id0 = imports[0]["id"]
    unused_id = imports[2]["id"]

    reassigned = run(P[1], "assign", source=unused_id)
    assert reassigned["review"]["entries"][P[0]]["body"] == p0_body_before
    by_id = {item["id"]: item for item in reassigned["imports"]}
    assert by_id[unused_id]["slot"] == P[1]

    excluded = run(UNUSED_SLOT, "assign", source=unused_id)
    assert excluded["review"]["entries"][P[1]]["body"] == ""

    merged = run(P[0], "merge", text=unused_id, source=id0)
    assert len(merged["imports"]) == 2

    run(P[0], "import", text="- 정산: [가상계좌-9012] 입금 확인", expected=400)
    run(P[0], "import", text="   ", expected=400)
    run(P[0], "import", text="가" * 3001, expected=422)
    run(C[0], "import", text="- 업무: 테스트", expected=400)

    exc_client = TestClient(app)
    exc_client.get(url)
    exc_resp = exc_client.post(
        url,
        json={
            "key": P[0],
            "op": "import",
            "text": "2026년 가상 메모\n회의실 예약 확인 필요\n점심 식사 장소 공유",
            "source": "",
        },
    )
    assert exc_resp.status_code == 200
    exc_data = exc_resp.json()
    assert exc_data["imports"] == []
    assert exc_data["review"]["entries"][P[0]]["turns"][-1]["action"] == "ASK"

    cleared = client.delete(url).json()
    assert cleared["imports"] == []


def test_import_concurrent_request_returns_409():
    client = TestClient(app)
    url = "/api/review"
    client.get(url)
    sid = client.cookies["bc_review"]
    service = api.sessions[sid][1]

    started, release = Event(), Event()
    orig_split = service.ai.split_memo

    def slow_split(text):
        started.set()
        assert release.wait(5)
        return orig_split(text)

    service.ai.split_memo = slow_split
    memo = "- 증빙 목록 대조: 신청서 40건을 대조해 누락 3건을 사전에 찾음"

    with ThreadPoolExecutor() as pool:
        first = pool.submit(
            client.post,
            url,
            json={"key": P[0], "op": "import", "text": memo, "source": ""},
        )
        try:
            assert started.wait(3)
            second = client.post(
                url,
                json={"key": P[0], "op": "import", "text": memo, "source": ""},
            )
            assert second.status_code == 409
        finally:
            release.set()
        first_resp = first.result()
        assert first_resp.status_code == 200
        assert len(first_resp.json()["imports"]) == 1
    assert sid not in api.pending


def test_chat_rejects_multiple_tasks_and_keeps_state():
    client = TestClient(app)
    url = "/api/review"
    client.get(url)

    def run(key, op="chat", text="", source="", expected=200):
        result = client.post(
            url, json={"key": key, "op": op, "text": text, "source": source}
        )
        assert result.status_code == expected, result.text
        return result.json()

    mixed = "제가 재료 대여 신청서를 점검했습니다. 또 다른 업무로 제가 설명회 참석자를 모집했습니다."
    run(P[0], text="제가 가상 신청서를 점검했습니다.")
    before = client.get(url).json()["review"]
    assert before["entries"][P[0]]["body"]
    assert next(iter(before["experiences"].values()))["asked"]
    assert run(P[0], text=mixed, expected=400)["detail"] == MULTIPLE_TASKS_MESSAGE
    assert client.get(url).json()["review"] == before

    client.delete(url)
    run(P[0], "role", "직책자")
    run(P[0], "stage", "하향 1차")
    downward = "피평가자가 신청서를 점검했습니다. 또 다른 업무로 피평가자가 참석자를 모집했습니다."
    assert run(P[0], text=downward, expected=400)["detail"] == MULTIPLE_TASKS_MESSAGE


def test_competency_answer_mentioning_other_work_is_accepted():
    client = TestClient(app)
    url = "/api/review"
    client.get(url)

    def run(key, op="chat", text="", source=""):
        result = client.post(
            url, json={"key": key, "op": op, "text": text, "source": source}
        )
        assert result.status_code == 200, result.text
        return result.json()

    for text in EXAMPLES[0][:4]:
        run(P[0], text=text)
    run(P[0], "confirm")
    run(C[0], "link", source=P[0])
    run(
        C[0],
        text="분류 결과를 분석해 누락 원인을 파악했습니다. 다른 업무에서도 같은 기준을 썼습니다.",
    )


def test_shortfall_cause_mentioning_other_work_is_recorded():
    client = TestClient(app)
    url = "/api/review"
    client.get(url)

    def run(text):
        result = client.post(
            url, json={"key": P[0], "op": "chat", "text": text, "source": ""}
        )
        assert result.status_code == 200, result.text
        return result.json()["review"]

    run("가상 신청서 점검 목표는 40건이었는데 실제 처리는 30건이었습니다.")
    review = run("신청이 몰렸습니다. 다른 업무로 인력이 빠져 착수가 늦었습니다.")
    source = review["entries"][P[0]]["source"]
    assert "인력이 빠져" in review["experiences"][source]["cause"]


def test_chat_records_every_sentence_of_one_message():
    client = TestClient(app)
    url = "/api/review"
    client.get(url)
    text = "제가 가상 신청서를 점검했습니다. 누락이 5건에서 2건으로 줄었습니다."
    response = client.post(url, json={"key": P[0], "op": "chat", "text": text})
    assert response.status_code == 200, response.text
    review = response.json()["review"]
    entry = review["entries"][P[0]]
    assert "가상 신청서를 점검했습니다" in entry["body"]
    assert "누락이 5건에서 2건으로 줄었습니다" in entry["body"]
    assert next(iter(review["experiences"].values()))["result"]
    assert entry["turns"][-1]["reply"] != "그 뒤 어떤 변화가 있었나요?"


def test_chat_keeps_action_sent_in_an_earlier_message():
    client = TestClient(app)
    url = "/api/review"
    client.get(url)
    for text in ("제가 가상 신청서를 점검했습니다.", "제가 누락 항목을 정리했습니다."):
        response = client.post(url, json={"key": P[0], "op": "chat", "text": text})
        assert response.status_code == 200, response.text
    body = response.json()["review"]["entries"][P[0]]["body"]
    assert "가상 신청서를 점검했습니다" in body
    assert "누락 항목을 정리했습니다" in body


def test_chat_role_correction_drops_the_old_claim():
    client = TestClient(app)
    url = "/api/review"
    client.get(url)
    for text in (
        "제가 반려 사유를 분류하고 확인표를 만들었습니다.",
        "사실 확인표는 팀이 만든 것이고 저는 반려 사유만 분류했습니다.",
    ):
        response = client.post(url, json={"key": P[0], "op": "chat", "text": text})
        assert response.status_code == 200, response.text
    body = response.json()["review"]["entries"][P[0]]["body"]
    assert "확인표를 만들었습니다" not in body


def test_chat_keeps_team_work_in_one_sentence_out_of_own_action():
    client = TestClient(app)
    url = "/api/review"
    client.get(url)
    text = "제가 가상 회의록을 정리하고 팀은 공유 폴더를 구축했습니다."
    response = client.post(url, json={"key": P[0], "op": "chat", "text": text})
    assert response.status_code == 200, response.text
    body = response.json()["review"]["entries"][P[0]]["body"]
    assert body == (
        "팀은 공유 폴더를 구축했습니다. 제가 맡은 부분은 다음과 같습니다. 가상 회의록을 정리했습니다."
    )


def test_analyze_changes_nothing_in_mock():
    client = TestClient(app)
    url = "/api/review"
    client.get(url)

    def send(key, op, text="", source=""):
        return client.post(url, json={"key": key, "op": op, "text": text, "source": source})

    before = send(P[0], "import", "- 신청서 점검: 제가 신청서 40건을 점검했습니다.").json()
    assert before["pending_analysis"] == []
    response = send(P[0], "analyze")
    assert response.status_code == 200, response.text
    assert response.json()["review"] == before["review"]
    for key, text, source in ((C[0], "", ""), (P[0], "내용", ""), (P[0], "", P[1])):
        assert send(key, "analyze", text, source).status_code == 400
