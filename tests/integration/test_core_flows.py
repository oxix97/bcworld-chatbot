"""핵심 기능 F1~F3 통합테스트(#59).

FastAPI 경로(TestClient)로만 흐름을 진행합니다. 세션이나 서비스 상태를 직접 고쳐
확정 값을 미리 넣지 않고, 사용자가 화면에서 보내는 요청 순서 그대로 검증합니다.
가상 메모는 evals.kpi_cases의 합성 사례와 이 파일에서 새로 지은 가상 문구만 씁니다.

기능별 실행: uv run pytest tests/integration/test_core_flows.py -k F1 -q
"""

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.prompts import QUESTIONS
from review_chatbot.api import app
from review_chatbot.domain.models import GRADES, UNUSED_SLOT, C, O, P
from review_chatbot.policies import safety
from review_chatbot.policies.writing import contains_result

URL = "/api/review"
ROOT = Path(__file__).resolve().parents[2]
SHORTFALL_ORDER = ["원인", "대응", "계획"]
SEGMENT_LABELS = ["목표·실적", "원인", "대응", "계획"]
MEMO_FIELDS = {"업무", "행동", "결과"}

# 새로 지은 가상 메모: 업무 2개, 두 번째 import(동시 요청) 확인용
SECOND_MEMO = (
    "가상 노을 수리소 메모\n"
    "- 접수 대장 대조: 수리 접수 대장과 부품 기록을 대조해 누락 2건을 찾음\n"
    "- 공구함 정리: 작업대 공구함 위치를 정리함"
)
# 새로 지은 가상 메모: 목표 미달 업무 1개 + 일반 업무 2개
SHORTFALL_MEMO = (
    "가상 노을 수리소 하반기 기록\n"
    "- 수리 설명회 참석자 모집: 목표 30명 중 22명만 참석해 미달했고 제가 참석 안내문을 작성함\n"
    "- 부품 대장 대조: 부품 대장과 입고 기록 40건을 대조해 누락 2건을 찾음\n"
    "- 작업대 정리: 작업대 공구 위치를 정리함"
)
SHORTFALL_ANSWERS = (
    "원인은 설명회 공지가 행사 사흘 전에야 나간 점이었습니다.",
    "제가 미응답자에게 개별 안내를 다시 보냈습니다.",
    "다음 설명회에는 공지를 2주 전에 올리겠습니다.",
)
# 새로 지은 가상 대화: 첫 메시지에 목표·실적과 원인을 함께 적음
CAUSE_FIRST_TURNS = (
    (
        "가상 노을 수리소 부품 정리 목표는 50건이었는데 실제 처리는 35건이었습니다. "
        "원인은 부품 입고가 늦어져 작업 착수가 밀렸기 때문입니다."
    ),
    "제가 입고된 부품부터 순서를 재배열해 먼저 처리했습니다.",
    "다음 분기에는 작업 전에 재고를 먼저 확인하겠습니다.",
)
CASE_CHANGE = "마감 전에 빠진 신청서를 모두 발견했습니다."
GRADE_WORDS = re.compile("등급|달성률|" + "|".join(GRADES.values()))


@pytest.fixture
def cases(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from evals.kpi_cases import corpus_v2

    return {case["id"]: case for case in corpus_v2()}


def start():
    client = TestClient(app)
    assert client.get(URL).status_code == 200
    return client


def send(client, key, op, text="", source="", expected=200):
    res = client.post(
        URL, json={"key": key, "op": op, "text": text, "source": source}
    )
    assert res.status_code == expected, res.text
    return res.json()


def slots(data):
    return {item["title"]: item["slot"] for item in data["imports"]}


def ids(data):
    return {item["title"]: item["id"] for item in data["imports"]}


def experience(data, key):
    entry = data["review"]["entries"][key]
    return entry, data["review"]["experiences"][entry["source"]]


def statuses(data):
    return {k: e["status"] for k, e in data["review"]["entries"].items()}


def assert_no_rate_or_grade(texts, rate):
    for text in texts:
        assert "%" not in text, text
        assert f"{rate['rate']:g}" not in text, text
        assert safety.guard(text) is None, text
        assert not GRADE_WORDS.search(text), text


def pst01(cases):
    case = cases["PST-01"]
    expected = {
        title: slot
        for slot, titles in case["classification"]["assignments"].items()
        for title in titles
    }
    return case["turns"][0], case["classification"]["task_count"], expected


# F1 경험 입력·자동 분류


def test_F1_import_splits_three_tasks_into_two_slots_and_one_unused(cases):
    memo, task_count, expected = pst01(cases)
    client = start()
    data = send(client, P[0], "import", memo)

    assert len(data["imports"]) == task_count == 3
    assert slots(data) == expected
    entries = data["review"]["entries"]
    for item in data["imports"]:
        assert item["source_quote"] and item["source_quote"] in memo
        assert not item["is_shortfall"]
        if item["slot"] in P:
            entry = entries[item["slot"]]
            assert entry["source"] == item["id"]
            assert entry["title"] == item["title"]
            assert entry["body"] and entry["status"] == "EDITING"
            assert set(data["evidence_sources"][item["slot"]].values()) == {"memo"}
            assert item["expected_questions"] == data["remaining_questions"][item["slot"]]
        else:
            assert all(e["source"] != item["id"] for e in entries.values())
    # 확정 값은 사용자가 confirm하기 전까지 없습니다.
    assert data["count"] == 0
    assert set(statuses(data).values()) == {"EDITING"}
    assert all(not e["body"] for k, e in entries.items() if k not in P)


def test_F1_assign_rebuilds_only_the_target_slot(cases):
    memo, _, expected = pst01(cases)
    first, second, unused = (
        next(t for t, s in expected.items() if s == slot) for slot in (*P, UNUSED_SLOT)
    )
    client = start()
    data = send(client, P[0], "import", memo)
    task = ids(data)
    second_body = data["review"]["entries"][P[1]]["body"]
    data = send(client, P[0], "confirm")
    kept = data["review"]["entries"][P[0]]
    experiences = data["review"]["experiences"]
    assert kept["status"] == "CONFIRMED" and data["count"] == 0

    # 사용 안 함 업무를 성과 2로 옮기면 기존 성과 2 업무는 사용 안 함으로 밀려납니다.
    data = send(client, P[1], "assign", source=task[unused])
    assert slots(data) == {first: P[0], second: UNUSED_SLOT, unused: P[1]}
    assert data["review"]["entries"][P[0]] == kept
    assert data["review"]["experiences"][task[first]] == experiences[task[first]]
    assert data["review"]["experiences"][task[second]] == experiences[task[second]]
    entry, x = experience(data, P[1])
    assert x["id"] == task[unused] and entry["status"] == "EDITING"
    assert entry["body"] and entry["body"] != second_body
    assert "창고 선반 라벨 위치" in entry["body"]  # PST-01 비품 위치 확인 업무의 행동
    assert all(
        part not in entry["body"]
        for part in (experiences[task[second]]["action"], experiences[task[second]]["result"])
    )

    # 제외하면 성과 2만 비고, 원래 업무를 되돌리면 같은 문안이 다시 정리됩니다.
    data = send(client, UNUSED_SLOT, "assign", source=task[unused])
    empty = data["review"]["entries"][P[1]]
    assert (empty["source"], empty["body"], empty["quality"]) == ("", "", "EMPTY")
    assert data["review"]["entries"][P[0]] == kept
    data = send(client, P[1], "assign", source=task[second])
    assert slots(data) == expected
    assert data["review"]["entries"][P[1]]["body"] == second_body
    assert data["review"]["entries"][P[0]] == kept


def test_F1_failed_and_concurrent_requests_keep_previous_state(cases, monkeypatch):
    memo, _, _ = pst01(cases)
    client = TestClient(app)
    expired = client.post(
        URL, json={"key": P[0], "op": "import", "text": memo, "source": ""}
    )
    assert expired.status_code == 409
    assert expired.headers["X-Review-Expired"] == "1"

    assert client.get(URL).status_code == 200
    data = send(client, P[0], "import", memo)
    task = list(ids(data).values())
    before = client.get(URL).json()
    for key, op, text, source in (
        (P[0], "import", "- 정산: [가상계좌-9012] 입금 확인", ""),
        (P[1], "assign", "", "없는-업무"),
        ("성과 3", "assign", "", task[2]),
        (P[0], "merge", task[0], task[0]),
    ):
        send(client, key, op, text, source, expected=400)
    after = client.get(URL).json()
    assert after["review"] == before["review"]
    assert after["imports"] == before["imports"]
    assert start().get(URL).json()["imports"] == []

    started, release = Event(), Event()
    split = MockAIClient.split_memo

    def slow_split(self, text):
        started.set()
        assert release.wait(5)
        return split(self, text)

    monkeypatch.setattr(MockAIClient, "split_memo", slow_split)
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(
            client.post,
            URL,
            json={"key": P[0], "op": "import", "text": SECOND_MEMO, "source": ""},
        )
        try:
            assert started.wait(3)
            send(client, P[1], "assign", source=task[2], expected=409)
            assert client.get(URL).status_code == 409
        finally:
            release.set()
        done = pending.result()
    assert done.status_code == 200, done.text
    data = done.json()
    assert slots(data) == {"접수 대장 대조": P[0], "공구함 정리": P[1]}
    # 처리 중 상태가 풀려 같은 세션의 다음 요청을 받습니다.
    data = send(client, UNUSED_SLOT, "assign", source=ids(data)["공구함 정리"])
    assert slots(data)["공구함 정리"] == UNUSED_SLOT


# F2 질문·초안 생성


@pytest.mark.parametrize("case_id", ["SHF-01", "SHF-03", "SHF-05"])
def test_F2_shortfall_asks_cause_response_plan_then_drafts_segments(cases, case_id):
    case = cases[case_id]
    spec = case["shortfall"]
    client = start()
    if case["role"] == "직책자":
        send(client, P[0], "role", "직책자")
    first, *answers = case["turns"]
    data = send(client, P[0], "chat", first)
    entry, x = experience(data, P[0])
    assert (x["goal"], x["actual"], x["unit"]) == (
        str(spec["goal"]),
        str(spec["actual"]),
        spec["unit"],
    )
    rate = data["achievement_rates"][P[0]]
    assert rate["shortfall"] is True

    for step, answer in enumerate(answers):
        assert x["asked"] == SHORTFALL_ORDER[: step + 1]
        assert entry["turns"][-1]["action"] == "ASK"
        assert entry["turns"][-1]["reply"] == QUESTIONS[SHORTFALL_ORDER[step]]
        assert data["remaining_questions"][P[0]] == 3 - step
        data = send(client, P[0], "chat", answer)
        entry, x = experience(data, P[0])

    assert entry["turns"][-1]["action"] == "DRAFT"
    assert x["asked"] == SHORTFALL_ORDER
    assert data["remaining_questions"][P[0]] == 0
    assert x["empty_response"] is spec["empty_response"]
    segments = data["draft_segments"][P[0]]
    labels = [s["label"] for s in segments]
    expected_labels = [
        label
        for label in SEGMENT_LABELS
        if not (label == "대응" and spec["empty_response"])
    ]
    assert labels == expected_labels
    text = {s["label"]: s["text"] for s in segments}
    assert " ".join(text[label] for label in labels) == entry["body"]
    assert entry["achievement"] == text["목표·실적"]
    assert str(spec["goal"]) in text["목표·실적"]
    assert str(spec["actual"]) in text["목표·실적"]
    assert text["원인"] == x["cause"]
    assert text["계획"] == x["plan"]
    if spec["empty_response"]:
        assert x["response"] == ""
    else:
        assert text["대응"] == x["response"]
    assert_no_rate_or_grade((entry["title"], entry["achievement"], entry["body"]), rate)
    assert entry["grade"] is None
    assert data["draft_segments"][P[1]] is None
    confirmed = send(client, P[0], "confirm")["review"]["entries"][P[0]]
    assert confirmed["status"] == "CONFIRMED"


def test_F2_memo_filled_fields_are_not_asked_again():
    client = start()
    data = send(client, P[0], "import", SHORTFALL_MEMO)
    item = next(i for i in data["imports"] if i["is_shortfall"])
    slot = item["slot"]
    assert slot in P
    assert item["missing_fields"] == SHORTFALL_ORDER
    assert item["expected_questions"] == 3
    assert (item["confirmed_fields"]["goal"], item["confirmed_fields"]["actual"]) == (
        "30",
        "22",
    )
    memo_sources = data["evidence_sources"][slot]
    assert set(memo_sources.values()) == {"memo"}
    _, memo_case = experience(data, slot)

    # 화면이 첫 질문(원인)을 보여 주고 사용자가 차례로 답합니다.
    for answer, next_gap in zip(SHORTFALL_ANSWERS, ["대응", "계획", None], strict=True):
        data = send(client, slot, "chat", answer)
        entry, x = experience(data, slot)
        assert not set(x["asked"]) & MEMO_FIELDS
        if next_gap:
            assert entry["turns"][-1]["action"] == "ASK"
            assert entry["turns"][-1]["reply"] == QUESTIONS[next_gap]
        else:
            assert entry["turns"][-1]["action"] == "DRAFT"
    asks = [t for t in entry["turns"] if t["action"] == "ASK"]
    assert len(asks) <= item["expected_questions"]
    assert all(t["reply"] not in {QUESTIONS[g] for g in MEMO_FIELDS} for t in entry["turns"])
    for field in ("situation", "action", "goal", "actual", "unit"):
        assert x[field] == memo_case[field]
    sources = data["evidence_sources"][slot]
    assert {f: sources[f] for f in memo_sources} == memo_sources
    assert {sources[f] for f in ("cause", "response", "plan")} == {"answer"}
    assert [s["label"] for s in data["draft_segments"][slot]] == SEGMENT_LABELS
    assert data["remaining_questions"][slot] == 0


def test_F2_cause_given_with_goal_is_not_asked_again():
    client = start()
    data = send(client, P[0], "chat", CAUSE_FIRST_TURNS[0])
    entry, x = experience(data, P[0])
    assert x["cause"]
    assert x["asked"] == ["대응"]
    assert entry["turns"][-1]["reply"] == QUESTIONS["대응"]
    assert data["remaining_questions"][P[0]] == 2
    for answer in CAUSE_FIRST_TURNS[1:]:
        data = send(client, P[0], "chat", answer)
    entry, x = experience(data, P[0])
    assert "원인" not in x["asked"]
    assert entry["turns"][-1]["action"] == "DRAFT"
    assert [s["label"] for s in data["draft_segments"][P[0]]] == SEGMENT_LABELS
    assert_no_rate_or_grade((entry["body"],), data["achievement_rates"][P[0]])


# F3 확정·검토


def finish_review(client, cases):
    """성과 1과 추천 역량 하나를 확정하고 종합평가까지 마친 응답을 돌려줍니다."""
    memo, _, _ = pst01(cases)
    send(client, O, "overall", expected=400)
    send(client, P[0], "import", memo)
    data = send(client, P[0], "confirm")
    assert data["review"]["entries"][P[0]]["status"] == "CONFIRMED"
    skill = data["recommendations"][P[0]][0]
    send(client, O, "overall", expected=400)
    data = send(client, skill, "link", source=P[0])
    entries = data["review"]["entries"]
    assert entries[skill]["source"] == entries[P[0]]["source"]
    assert entries[skill]["body"] and entries[skill]["quality"] == "SUFFICIENT"
    send(client, P[0], "grade", "B")
    send(client, skill, "grade", "A")
    data = send(client, skill, "confirm")
    assert data["count"] == 1
    data = send(client, O, "overall")
    overall = data["review"]["entries"][O]
    assert overall["sources"] == [P[0], skill]
    assert (overall["status"], overall["quality"]) == ("EDITING", "PARTIAL")
    assert overall["body"] and safety.guard(overall["body"]) is None
    # 부분 종합은 confirm이 아니라 화면과 같은 accept로 확정합니다.
    assert send(client, O, "confirm", expected=400)["detail"] == "부족한 근거를 확인하세요."
    data = send(client, O, "accept")
    return data, skill


def test_F3_confirm_overall_and_final_review(cases):
    client = start()
    data, skill = finish_review(client, cases)
    final = client.get(URL).json()
    assert final["review"] == data["review"]
    entries = final["review"]["entries"]
    assert statuses(final) == {
        **{k: "EDITING" for k in entries},
        P[0]: "CONFIRMED",
        skill: "CONFIRMED",
        O: "CONFIRMED",
    }
    assert final["count"] == 1
    # 등급은 사용자가 고른 값만 남고 챗봇은 종합평가 등급을 정하지 않습니다.
    assert {k: e["grade"] for k, e in entries.items() if e["grade"]} == {
        P[0]: "B",
        skill: "A",
    }
    overall = entries[O]
    x = final["review"]["experiences"][entries[P[0]]["source"]]
    assert contains_result(overall["body"], x["result"])
    assert not GRADE_WORDS.search(overall["body"])


def test_F3_case_change_turns_linked_items_and_overall_to_needs_review(cases):
    client = start()
    _, skill = finish_review(client, cases)
    data = send(client, P[0], "chat", CASE_CHANGE)
    entry, x = experience(data, P[0])
    assert x["result"] == CASE_CHANGE and x["revision"] == 1
    assert data["evidence_sources"][P[0]]["result"] == "answer"
    assert entry["turns"][-1]["action"] == "REVISE"
    for key in (P[0], skill, O):
        assert data["review"]["entries"][key]["status"] == "NEEDS_REVIEW", key
    assert data["count"] == 0
    assert entry["grade"] == "B"
    for op in ("confirm", "accept"):
        assert send(client, O, op, expected=400)["detail"] == "종합을 다시 생성하세요."
    send(client, P[0], "keep", expected=400)

    send(client, P[0], "confirm")
    send(client, skill, "confirm")
    data = send(client, O, "overall")
    overall = data["review"]["entries"][O]
    assert overall["status"] == "EDITING"
    assert CASE_CHANGE.rstrip(".") in overall["body"]
    data = send(client, O, "accept")
    for key in (P[0], skill, O):
        assert data["review"]["entries"][key]["status"] == "CONFIRMED", key


def test_F3_confirmed_overall_edited_by_user_is_confirmed_again(cases):
    client = start()
    _, skill = finish_review(client, cases)
    before = send(client, O, "accept")["review"]["entries"][O]
    text = before["body"] + " 다음 분기에도 이어서 하겠습니다."

    # 근거는 그대로이므로 다시 만들지 않고 고친 글을 그대로 확정합니다.
    data = send(client, O, "edit", text)
    overall = data["review"]["entries"][O]
    assert (overall["status"], overall["body"], overall["edited"]) == ("EDITING", text, True)
    assert data["overall_scope"]["items"] == [P[0], skill]
    data = send(client, O, "accept")
    overall = data["review"]["entries"][O]
    assert (overall["status"], overall["body"]) == ("CONFIRMED", text)

    # 그 뒤 근거가 바뀌면 전처럼 다시 만들게 하고, 고친 글은 지우지 않고 새 글을 제안합니다.
    data = send(client, P[0], "chat", CASE_CHANGE)
    assert data["review"]["entries"][O]["status"] == "NEEDS_REVIEW"
    for op, sent in (("edit", text), ("accept", "")):
        assert send(client, O, op, sent, expected=400)["detail"] == "종합을 다시 생성하세요."
    send(client, P[0], "confirm")
    send(client, skill, "confirm")
    overall = send(client, O, "overall")["review"]["entries"][O]
    assert (overall["status"], overall["body"]) == ("EDITING", text)
    assert CASE_CHANGE.rstrip(".") in overall["proposal"]
    send(client, O, "apply")
    overall = send(client, O, "accept")["review"]["entries"][O]
    assert overall["status"] == "CONFIRMED" and CASE_CHANGE.rstrip(".") in overall["body"]


def test_F3_edited_overall_waiting_for_confirmation_follows_case_change(cases):
    client = start()
    finish_review(client, cases)
    # 고친 글을 확정하기 전에 근거가 바뀌어도, 옛 근거로 쓴 종합은 확정하지 못합니다.
    data = send(client, O, "edit", "확인된 내용을 정리했습니다.")
    assert data["review"]["entries"][O]["status"] == "EDITING"
    data = send(client, P[0], "chat", CASE_CHANGE)
    assert data["review"]["entries"][O]["status"] == "NEEDS_REVIEW"
    assert send(client, O, "accept", expected=400)["detail"] == "종합을 다시 생성하세요."


def test_F3_unrelated_case_change_keeps_other_confirmations(cases):
    client = start()
    _, skill = finish_review(client, cases)
    data = send(client, P[1], "chat", "오배송 문의가 없어졌습니다.")
    assert data["review"]["entries"][P[1]]["turns"][-1]["action"] == "REVISE"
    assert data["review"]["entries"][P[0]]["status"] == "CONFIRMED"
    assert data["review"]["entries"][skill]["status"] == "CONFIRMED"
    assert data["count"] == 1


def test_F3_overall_scope_marks_partial_until_pending_items_are_reflected(cases):
    client = start()
    assert client.get(URL).json()["overall_scope"] is None
    data, skill = finish_review(client, cases)
    first = [P[0], skill]
    assert data["overall_scope"] == {
        "items": first,
        "pending": [k for k in [*P, *C] if k not in first],
        "partial": True,
    }
    assert data["overall_scope"]["items"] == data["review"]["entries"][O]["sources"]

    # 종합 생성 때 미확정이던 성과 2를 확정하면 종합은 재검토로 돌아갑니다.
    data = send(client, P[1], "accept")
    assert data["review"]["entries"][O]["status"] == "NEEDS_REVIEW"
    assert P[1] in data["overall_scope"]["pending"]

    data = send(client, O, "overall")
    overall = data["review"]["entries"][O]
    second = [P[0], P[1], skill]
    assert data["overall_scope"]["items"] == second
    assert data["overall_scope"]["pending"] == [k for k in C if k != skill]
    # 역량이 2개 이상이므로 추천 역량 하나만 확정한 종합은 여전히 임시입니다.
    assert data["overall_scope"]["partial"] is True
    assert (overall["status"], overall["quality"]) == ("EDITING", "PARTIAL")

    assert client.delete(URL).json()["overall_scope"] is None
