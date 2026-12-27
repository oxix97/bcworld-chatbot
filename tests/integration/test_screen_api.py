"""Supplementary HTTP checks grouped by self-review screen."""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_chatbot import api
from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.schemas import Draft
from review_chatbot.api import app
from review_chatbot.domain.models import C, Experience, O, P
from review_chatbot.examples import EXAMPLES
from review_chatbot.policies.evidence import mark_memo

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
    assert list(first["criteria"]["active"]) == C and len(C) == 7
    assert first["criteria"]["inactive"] == []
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


def test_achievement_rates_api_response_and_grounding_rejection():
    client = TestClient(app)
    initial = client.get(URL).json()
    expected_keys = set(P + C)
    assert set(initial["achievement_rates"]) == expected_keys
    assert all(v is None for v in initial["achievement_rates"].values())

    t1 = "가상 하늘빛 우체국 안내 설명회 모집 목표가 40명이었는데 실제 참석자는 28명이었습니다."
    t2 = "행사 일주일 전에만 공지를 올려 일정 조율이 어려웠습니다."
    t3 = "참석 대상자에게 사전 안내를 재발송하고 미응답자에게 개별 연락했습니다."
    t4 = "다음 분기에는 행사 3주 전부터 사전 신청 안내를 발송하겠습니다."
    t5 = "실적을 45명으로 정정합니다."
    t6 = "목표를 0명으로 정정합니다."

    class ApiShortfallStub(MockAIClient):
        def __init__(self):
            self.inject_percent = False
            self.steps = {
                t1: {
                    "situation": t1,
                    "action": "지연 원인을 분석해 사전 안내를 보완했습니다.",
                    "goal": "40",
                    "actual": "28",
                    "unit": "명",
                },
                t2: {"cause": t2},
                t3: {"response": t3, "empty_response": False},
                t4: {"plan": t4},
                t5: {"actual": "45"},
                t6: {"goal": "0"},
            }

        def extract_evidence(self, x, text):
            if updates := self.steps.get(text):
                for field, value in updates.items():
                    setattr(x, field, value)
                return x
            return super().extract_evidence(x, text)

        def generate_performance(self, x):
            if self.inject_percent:
                return Draft(
                    title="안내 설명회 모집 개선",
                    achievement="목표 40명 대비 실제 28명이 참석했습니다.",
                    body="목표 40명 대비 실제 28명으로 달성률 70%를 기록했습니다.",
                )
            return super().generate_performance(x)

    stub = ApiShortfallStub()
    api.sessions[client.cookies["bc_review"]][1].ai = stub

    turn1 = send(client, P[0], "chat", t1)
    assert turn1["achievement_rates"][P[0]] == {
        "goal": 40.0,
        "actual": 28.0,
        "unit": "명",
        "rate": 70.0,
        "shortfall": True,
    }
    assert all(
        turn1["achievement_rates"][k] is None for k in expected_keys - {P[0]}
    )

    send(client, P[0], "chat", t2)
    send(client, P[0], "chat", t3)
    draft_res = send(client, P[0], "chat", t4)
    draft_entry = draft_res["review"]["entries"][P[0]]
    assert draft_entry["turns"][-1]["action"] == "DRAFT"
    for field_text in (
        draft_entry["title"],
        draft_entry["achievement"],
        draft_entry["body"],
    ):
        assert "70%" not in field_text
        assert "%" not in field_text

    confirmed = send(client, P[0], "confirm")
    assert confirmed["achievement_rates"][P[0]] == {
        "goal": 40.0,
        "actual": 28.0,
        "unit": "명",
        "rate": 70.0,
        "shortfall": True,
    }

    linked = send(client, C[0], "link", source=P[0])
    assert linked["achievement_rates"][C[0]] == linked["achievement_rates"][P[0]]

    revised = send(client, P[0], "chat", t5)
    expected_exceeded = {
        "goal": 40.0,
        "actual": 45.0,
        "unit": "명",
        "rate": 112.5,
        "shortfall": False,
    }
    assert revised["achievement_rates"][P[0]] == expected_exceeded
    assert revised["achievement_rates"][C[0]] == expected_exceeded

    stub.inject_percent = True
    send(client, P[0], "chat", t6, expected=400)
    assert client.get(URL).json()["achievement_rates"][P[0]] == expected_exceeded

    stub.inject_percent = False
    zero_goal = send(client, P[0], "chat", t6)
    assert zero_goal["achievement_rates"][P[0]] is None

    reset = client.delete(URL).json()
    assert all(v is None for v in reset["achievement_rates"].values())


def test_preview_json_matches_api_contract():
    preview_path = Path(__file__).resolve().parents[2] / "web/src/preview.json"
    preview = json.loads(preview_path.read_text(encoding="utf-8"))
    initial = TestClient(app).get(URL).json()

    assert set(preview) == set(initial)
    assert preview["evidence_sources"] == initial["evidence_sources"]
    assert preview["remaining_questions"] == initial["remaining_questions"]
    assert preview["achievement_rates"] == initial["achievement_rates"]
    assert preview["draft_segments"] == initial["draft_segments"]
    assert preview["examples"] == {}


def test_preview_json_overall_scope_matches_initial_api():
    preview_path = Path(__file__).resolve().parents[2] / "web/src/preview.json"
    preview = json.loads(preview_path.read_text(encoding="utf-8"))
    initial = TestClient(app).get(URL).json()
    assert preview["overall_scope"] is None
    assert initial["overall_scope"] is None


def test_memo_filled_experience_returns_memo_sources_and_zero_remaining_questions():
    client = TestClient(app)
    client.get(URL)
    _, s = next(iter(api.sessions.values()))

    exp_full = mark_memo(
        Experience(
            situation="가상 종이공방 재료 대여 신청서가 반복 누락됐습니다.",
            team_action="팀이 안내 문안을 공유했습니다.",
            action="제가 반려 사유를 분석해 확인표를 만들었습니다.",
            result="마감 전에 빠진 서류를 발견했습니다.",
        )
    )
    s.r.experiences[exp_full.id] = exp_full
    s.r.entries[P[0]].source = exp_full.id
    s.render(P[0], exp_full)

    full = client.get(URL).json()
    assert full["remaining_questions"][P[0]] == 0
    assert full["review"]["entries"][P[0]]["turns"] == []
    assert full["evidence_sources"][P[0]] == {
        "situation": "memo",
        "team_action": "memo",
        "action": "memo",
        "result": "memo",
    }
    assert (
        full["review"]["experiences"][exp_full.id]["evidence_sources"]
        == full["evidence_sources"][P[0]]
    )

    exp_partial = mark_memo(
        Experience(
            situation="가상 연습 주문서와 전표 금액이 자주 어긋났습니다.",
            action="제가 전표와 연습 주문서 항목을 대조해 확인했습니다.",
        )
    )
    s.r.experiences[exp_partial.id] = exp_partial
    s.r.entries[P[1]].source = exp_partial.id
    s.render(P[1], exp_partial)

    partial = client.get(URL).json()
    assert partial["remaining_questions"][P[1]] == 1
    assert partial["evidence_sources"][P[1]] == {
        "situation": "memo",
        "action": "memo",
    }

    answered = send(client, P[1], "chat", "마감 전에 누락 건을 미리 발견했습니다.")
    assert answered["evidence_sources"][P[1]] == {
        "situation": "memo",
        "action": "memo",
        "result": "answer",
    }
    assert answered["remaining_questions"][P[1]] == 0


def test_shortfall_conversation_api_flow_and_empty_response():
    client = TestClient(app)

    # 1. 일반 미달 4턴 흐름
    client.get(URL)
    turns = [
        "가상 하늘빛 우체국 안내 설명회 참석자 모집 목표가 40명이었는데 실제 참석자는 28명이었습니다.",
        "원인은 행사 일주일 전에만 공지를 올려 일정 조율이 어려웠던 점이었습니다.",
        "제가 참석 대상자에게 사전 안내를 재발송하고 미응답자에게 개별 연락을 했습니다.",
        "다음 분기에는 행사 3주 전부터 사전 신청 안내를 발송하겠습니다.",
    ]
    for idx, (text, expected_remaining) in enumerate(
        zip(turns, [3, 2, 1, 0], strict=True)
    ):
        res = send(client, P[0], "chat", text)
        entry = res["review"]["entries"][P[0]]
        exp = res["review"]["experiences"][entry["source"]]
        expected_action = "DRAFT" if idx == 3 else "ASK"
        assert entry["turns"][-1]["action"] == expected_action
        assert res["remaining_questions"][P[0]] == expected_remaining
        assert (exp["goal"], exp["actual"], exp["unit"]) == ("40", "28", "명")
        assert exp["task"] == ""
        assert res["evidence_sources"][P[0]]["goal"] == "answer"
        assert res["evidence_sources"][P[0]]["actual"] == "answer"

    assert exp["cause"] == turns[1]
    assert exp["response"] == turns[2]
    assert exp["empty_response"] is False
    assert exp["plan"] == turns[3]
    assert res["evidence_sources"][P[0]]["cause"] == "answer"
    assert res["evidence_sources"][P[0]]["response"] == "answer"
    assert res["evidence_sources"][P[0]]["plan"] == "answer"
    confirmed = send(client, P[0], "confirm")
    assert confirmed["review"]["entries"][P[0]]["status"] == "CONFIRMED"

    # 2. 빈 대응 미달 4턴 흐름
    client.delete(URL)
    empty_turns = [
        "가상 솔바람 전시장 점검 체크리스트 완료 목표는 20회였는데 실제 완료는 14회였습니다.",
        "원인은 전시 교대 일정이 잦아 점검 시간 확보가 어려웠기 때문입니다.",
        "따로 시도한 일은 없어요.",
        "다음 달부터는 교대 직후 10분 점검 시간을 고정으로 배정하겠습니다.",
    ]
    for idx, text in enumerate(empty_turns):
        res = send(client, P[0], "chat", text)
        entry = res["review"]["entries"][P[0]]
        assert entry["turns"][-1]["action"] == ("DRAFT" if idx == 3 else "ASK")

    exp2 = res["review"]["experiences"][entry["source"]]
    assert (exp2["goal"], exp2["actual"], exp2["unit"]) == ("20", "14", "회")
    assert exp2["empty_response"] is True
    assert exp2["response"] == ""
    assert "response" not in res["evidence_sources"][P[0]]
    assert "따로 시도한" not in entry["body"]
    assert send(client, P[0], "confirm")["review"]["entries"][P[0]]["status"] == "CONFIRMED"


# #123 이슈 재현 입력: '맡은 가상 …'으로 시작한 목표 미달 대화의 성과 제목은 업무 이름만 남는다. 가상 입력이다.
@pytest.mark.parametrize(
    ("role", "stage", "actor", "topic"),
    [
        ("직책자", "하향 1차", "피평가자가", "피평가자는"),
        ("직책자", "하향 2차", "피평가자가", "피평가자는"),
        ("팀원", "셀프 평가", "제가", "저는"),
    ],
)
def test_shortfall_title_drops_role_modifier_through_api(role, stage, actor, topic):
    client = TestClient(app)
    client.get(URL)
    send(client, P[0], "role", role)
    send(client, P[0], "stage", stage)
    turns = [
        f"{actor} 맡은 가상 반품 처리 목표는 30건이었고 실제 처리는 22건이었습니다.",
        "원인은 접수가 월말에 몰렸기 때문입니다.",
        f"{actor} 순서를 재배열했습니다.",
        f"{topic} 다음 달부터 나눠 처리하겠다고 밝혔습니다.",
    ]
    for text in turns:
        res = send(client, P[0], "chat", text)
    entry = res["review"]["entries"][P[0]]
    assert entry["turns"][-1]["action"] == "DRAFT"
    assert entry["title"] == "반품 처리"
    assert "30건" in entry["body"] and "22건" in entry["body"]


WEB = Path(__file__).resolve().parents[2] / "web/src"


def paste_demo_text() -> str:
    main_tsx = (WEB / "main.tsx").read_text(encoding="utf-8")
    block = re.search(
        r"export const PASTE_DEMO_EXAMPLE = \[(.*?)\]\.join\(\"\\n\"\);",
        main_tsx,
        re.DOTALL,
    )
    assert block is not None
    lines = [
        json.loads(m.group(1))
        for m in re.finditer(
            r'^\s*("(?:[^"\\]|\\.)*"),\s*$', block.group(1), re.MULTILINE
        )
    ]
    assert lines
    return "\n".join(lines)


def test_paste_screen_contract_and_handoff_interface():
    api_ts = (WEB / "api.ts").read_text(encoding="utf-8")
    main_tsx = (WEB / "main.tsx").read_text(encoding="utf-8")
    style_css = (WEB / "style.css").read_text(encoding="utf-8")

    assert 'export type ImportSlot = "성과 1" | "성과 2" | "사용 안 함";' in api_ts
    assert "export type ImportItem = {" in api_ts
    assert "imports: ImportItem[];" in api_ts

    assert "export const PASTE_MAX_LENGTH = 3000;" in main_tsx
    assert "export const PASTE_DEMO_EXAMPLE = [" in main_tsx
    assert "export type PasteScreenProps = {" in main_tsx
    assert "export type ClassifyHandoffProps = {" in main_tsx
    assert '| "paste"' in main_tsx and '| "classify"' in main_tsx
    assert "PasteHandoff" not in main_tsx
    assert "<PasteScreen" in main_tsx and "<ClassifyHandoff" in main_tsx

    for label in (
        "예시 불러오기",
        "지우기",
        "AI로 업무별 정리하기",
        "질문을 줄이는 작성법",
        "개인정보 입력 주의",
        "다음 단계",
    ):
        assert label in main_tsx

    paste_screen = re.search(
        r"function PasteScreen\b.*?function ClassifyHandoff\b",
        main_tsx,
        re.DOTALL,
    )
    assert paste_screen is not None
    screen = paste_screen.group(0)
    # 글자가 조용히 잘리지 않도록 HTML maxLength 대신 초과 시 버튼을 막습니다.
    assert "maxLength={" not in screen
    assert "const overLimit = text.length > maxLength;" in screen
    assert "const isEmpty = !text.trim();" in screen
    assert "disabled || busy || isEmpty || overLimit" in screen
    # 개인정보 카드는 실제 동작(감지 시 차단)대로 쓰고 자동 가림을 약속하지 않습니다.
    assert "막고" in screen
    assert "자동으로 가" not in screen
    assert "자동 가림" not in main_tsx

    assert 'op: "import"' in main_tsx and 'key: "성과 1"' in main_tsx
    assert "submittingRef.current" in main_tsx
    for name in (
        "onAssignImport",
        "onMergeImports",
        "onProceedToChat",
        "onBackToPaste",
    ):
        assert name in main_tsx

    # 실패한 요청에서는 입력한 메모를 지우지 않습니다.
    import_memo = re.search(
        r"async function importMemo\(\).*?\n  async function act",
        main_tsx,
        re.DOTALL,
    )
    assert import_memo is not None
    assert "setPasteText" not in import_memo.group(0)

    assert "{!startScreen && (\n        <aside" in main_tsx
    for rule in (".pasteWorkspace", ".pasteGuides", "#layout.classify"):
        assert rule in style_css

    preview = json.loads((WEB / "preview.json").read_text(encoding="utf-8"))
    assert preview["examples"] == {}
    assert preview["imports"] == []


def test_paste_demo_example_imports_cleanly_via_api():
    text = paste_demo_text()
    assert 0 < len(text) <= 3000
    assert "가상" in text.splitlines()[0]

    client = TestClient(app)
    first = client.get(URL).json()
    assert first["imports"] == []

    data = send(client, P[0], "import", text)
    imports = data["imports"]
    assert [item["slot"] for item in imports] == [P[0], P[1], "사용 안 함"]
    assert [item["title"] for item in imports] == [
        "재료 대여 신청서 점검",
        "실습 안내 설명회 모집",
        "공방 안내문 보관",
    ]
    assert [item["expected_questions"] for item in imports] == [0, 2, 1]
    assert [item["is_shortfall"] for item in imports] == [False, True, False]
    assert data["role_change_allowed"] is False

    entries = data["review"]["entries"]
    shortfall = data["review"]["experiences"][entries[P[1]]["source"]]
    assert (shortfall["goal"], shortfall["actual"]) == ("40", "28")
    for p in P:
        sources = data["evidence_sources"][p]
        assert sources and set(sources.values()) == {"memo"}

    before = client.get(URL).json()
    sensitive = client.post(
        URL,
        json={
            "key": P[0],
            "op": "import",
            "text": "- 가상 업무: sample@virtual.invalid로 안내함",
            "source": "",
        },
    )
    assert sensitive.status_code == 400
    too_long = client.post(
        URL,
        json={"key": P[0], "op": "import", "text": "가" * 3001, "source": ""},
    )
    assert too_long.status_code == 422
    after = client.get(URL).json()
    assert after["imports"] == before["imports"]
    assert after["review"] == before["review"]


SHF_TURNS = (
    "가상 하늘빛 우체국 안내 설명회 참석자 모집 목표가 40명이었는데 실제 참석자는 28명이었습니다.",
    "원인은 행사 일주일 전에만 공지를 올려 일정 조율이 어려웠던 점이었습니다.",
    "제가 참석 대상자에게 사전 안내를 재발송하고 미응답자에게 개별 연락을 했습니다.",
    "다음 분기에는 행사 3주 전부터 사전 신청 안내를 발송하겠습니다.",
)


def test_api_returns_shortfall_draft_segments_in_order():
    client = TestClient(app)
    initial = client.get(URL).json()
    assert initial["draft_segments"] == {k: None for k in P + C}
    for text in SHF_TURNS:
        data = client.post(URL, json={"key": P[0], "op": "chat", "text": text}).json()
    segments = data["draft_segments"][P[0]]
    assert [s["label"] for s in segments] == ["목표·실적", "원인", "대응", "계획"]
    body = data["review"]["entries"][P[0]]["body"]
    assert " ".join(s["text"] for s in segments) == body
    assert data["draft_segments"][P[1]] is None
    assert all(data["draft_segments"][k] is None for k in C)
    assert data["achievement_rates"][P[0]]["rate"] == 70.0
    assert "70" not in body


def test_api_segments_mark_user_sentence_unlabeled_after_edit():
    client = TestClient(app)
    client.get(URL)
    for text in SHF_TURNS:
        data = client.post(URL, json={"key": P[0], "op": "chat", "text": text}).json()
    body = data["review"]["entries"][P[0]]["body"]
    edited = body + " 참여 현황을 매주 공유했습니다."
    data = client.post(URL, json={"key": P[0], "op": "edit", "text": edited}).json()
    labels = [s["label"] for s in data["draft_segments"][P[0]]]
    assert labels == ["목표·실적", "원인", "대응", "계획", None]


def test_api_rejects_shortfall_edit_without_goal_actual_sentence():
    client = TestClient(app)
    client.get(URL)
    for text in SHF_TURNS:
        client.post(URL, json={"key": P[0], "op": "chat", "text": text})
    res = client.post(
        URL, json={"key": P[0], "op": "edit", "text": " ".join(SHF_TURNS[1:])}
    )
    assert res.status_code == 400
    assert "목표와 실적" in res.json()["detail"]
