"""#46 업무별 분류 결과 확인 화면 계약과 슬롯 배정·합치기 흐름 검증."""

import json
import re
from collections import Counter
from pathlib import Path

from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import UNUSED_SLOT, P

WEB = Path(__file__).resolve().parents[2] / "web/src"
MAIN_TSX = (WEB / "main.tsx").read_text(encoding="utf-8")
STYLE_CSS = (WEB / "style.css").read_text(encoding="utf-8")
URL = "/api/review"


def block(start: str, end: str) -> str:
    match = re.search(rf"{start}.*?{end}", MAIN_TSX, re.DOTALL)
    assert match is not None, start
    return match.group(0)


def paste_demo_text() -> str:
    found = re.search(
        r"export const PASTE_DEMO_EXAMPLE = \[(.*?)\]\.join\(\"\\n\"\);",
        MAIN_TSX,
        re.DOTALL,
    )
    assert found is not None
    lines = [
        json.loads(m.group(1))
        for m in re.finditer(
            r'^\s*("(?:[^"\\]|\\.)*"),\s*$', found.group(1), re.MULTILINE
        )
    ]
    assert lines
    return "\n".join(lines)


def test_classify_screen_renders_cards_summary_and_actions():
    screen = block(r"function ClassifyHandoff\b", r"type EvidenceFieldKey")
    for text in (
        "성과 배정",
        "IMPORT_SLOT_OPTIONS.map",
        "내용 수정",
        "다른 업무와 합치기",
        "이 카드로 합치기",
        "사용 안 함",
        "목표 미달",
        "질문 {item.expected_questions}개",
        "확인됨",
        "추가 확인 필요",
        "원문",
        "item.source_quote",
        "item.missing_fields",
        "item.confirmed_fields",
        "item.is_shortfall",
    ):
        assert text in screen, text
    # 우측 요약
    for text in (
        "배정 결과",
        "이미 확인한 항목",
        "남은 질문",
        "부족한 내용만 답하기 · ${remainingTotal}개",
        "성과 슬롯은 최대 2개",
    ):
        assert text in screen, text
    # 내용 수정은 대화 화면으로 연결하고, 사용 안 함은 assign으로 보냄
    assert "onProceedToChat(item.slot)" in screen
    assert "onAssignImport(item.id, UNUSED_IMPORT_SLOT)" in screen
    # 목표·실적은 서버 achievement_rates의 단위만 붙이고 화면에서 달성률을 계산하지 않음
    assert "rates?.[item.slot]" in screen
    assert "rateInfo.unit" in screen
    for text in ("rateInfo.rate", "달성률", "Math.round", "toFixed"):
        assert text not in screen, text
    assert "achievementRates={data.achievement_rates}" in MAIN_TSX
    # 자리 표시 제거와 경계
    assert "#46" not in screen
    assert "<aside" not in screen
    assert "classifyPreview" not in MAIN_TSX
    for text in ("저장하기", "최종 제출", "평가 제출하기", "등급을 추천"):
        assert text not in screen, text
    for selector in (
        ".classifyScreen",
        ".classifyWorkspace",
        ".classifyCard",
        ".slotPicker",
        ".factTable",
        ".factStatus",
        ".sourceQuote",
        ".mergePanel",
        ".classifySummary",
        ".shortfallBadge",
    ):
        assert selector in STYLE_CSS, selector
    assert ".classifyPreviewList" not in STYLE_CSS
    assert "export type ClassifyHandoffProps = {" in MAIN_TSX


def test_goal_cards_pair_each_source_with_its_sentence():
    screen = block(r"function ClassifyHandoff\b", r"type EvidenceFieldKey")
    for text in (
        "AI가 메모를 업무 {imports.length}건으로 나눴습니다",
        "`메모의 목표 ${goals}개를 성과로 정리했습니다`",
        "`목표 ${goals}개와 업무 ${works}건으로 정리했습니다`",
        "성과마다 원문과 AI가 정리한 문장을 견주어 보고, 필요하면 배정을 바꾸세요.",
        "<GoalLines",
        # 사실 표는 미달일 때만 원문 아래에 둡니다.
        "(!goalCard || item.is_shortfall) && (",
        # 분석 전에는 질문 수를 보이지 않습니다.
        "!unread && (",
        # 목표 단위는 합치기와 묶기의 대상에서도 뺍니다.
        "other.id !== item.id && !isGoalCard(other)",
        "!worksIn(slot).some(isGoalCard)",
    ):
        assert text in screen, text
    assert screen.index("<GoalLines") < screen.index('className="factTable"')
    # 운영 API가 아직 items를 주지 않으면 지금 카드 그대로입니다.
    assert "const isGoalCard = (item: ImportItem) => Boolean(item.items?.length);" in MAIN_TSX
    lines = block(r"function GoalLines\(", r"\n}\n")
    for text in (
        "원문",
        "문장",
        "⚠ 초안에 넣지 못했습니다.",
        "⚠ 초안에 넣지 못한 값: ",
        "아직 끝나지 않은 일이라 넣지 않았습니다.",
        '"pending"',
    ):
        assert text in lines, text
    assert ".goalLines" in STYLE_CSS


def test_new_response_fields_are_optional():
    api = (WEB / "api.ts").read_text(encoding="utf-8")
    assert "items?: ImportLine[];" in api
    assert "missing_items?: Record<string, string[]>;" in api
    assert 'status: "pending" | "included" | "missing" | "unfinished";' in api


def test_paste_screen_says_how_the_memo_is_divided():
    text = " ".join(MAIN_TSX.split())
    assert "메모에 목표가 있으면 목표마다, 없으면 업무마다 나누어 성과 1·2에 배정합니다." in text
    assert "업무 단위로 나누어" not in text


def test_classify_handlers_warn_on_occupied_slot_and_report_result():
    assign = block(r"async function assignImport\(", r"async function mergeImports\(")
    assert "confirm(" in assign
    assert "'사용 안 함'으로 바뀝니다" in assign
    assert 'act("assign", "", importId, slot)' in assign
    assert "이 업무만 다시 정리했습니다" in assign
    assert "사용 안 함으로 옮겼습니다" in assign
    merge = block(r"async function mergeImports\(", r"async function importMemo\(")
    assert "confirm(" in merge
    assert 'act("merge", absorbId, keepId, "성과 1")' in merge
    assert "되돌릴 수 없" in merge
    assert re.search(
        r"async function act\([^)]*\)\s*:\s*Promise<Data \| undefined>", MAIN_TSX
    )


def test_classify_screen_analyzes_pending_tasks():
    analyze = block(r"async function analyzeTasks\(", r"async function analyzeChanged\(")
    for text in ('op: "analyze"', "setAnalyzing(slot)", "SessionExpired", "break"):
        assert text in analyze, text
    assign = block(r"async function assignImport\(", r"async function mergeImports\(")
    assert "await analyzeChanged(d, importId)" in assign
    merge = block(r"async function mergeImports\(", r"async function importMemo\(")
    assert "await analyzeChanged(d, keepId)" in merge
    memo = block(r"async function importMemo\(", r"async function act\(")
    assert memo.index("lock(false)") < memo.index("await analyzeTasks(")
    first_load = block(r"function App\(", r"if \(!data\) return")
    assert "RequestPending" in first_load
    assert "clearTimeout" in first_load
    assert MAIN_TSX.count("<AnalysisStatus") == 2
    for text in (
        "AI가 이 업무를 분석하고 있습니다.",
        "아직 AI가 분석하지 않은 업무입니다.",
        "AI 분석 다시 시도",
        "수치가 서로 맞지 않습니다. 대화에서 맞는 값을 알려 주세요.",
    ):
        assert text in MAIN_TSX, text


def test_reload_after_analysis_conflict_returns_to_classify():
    first_load = block(r"const started = ", r"modeTo\(")
    assert 'item.turns.some((turn) => turn.message !== "업무 분석")' in first_load
    assert "item.turns.length" not in first_load
    # 화면이 대조하는 글자를 서버도 그대로 씁니다.
    service = WEB.parents[1] / "src/review_chatbot/services/review.py"
    assert 'message="업무 분석"' in service.read_text(encoding="utf-8")


def test_conflicted_task_can_be_analyzed_again():
    status = block(r"function AnalysisStatus\(", r"function ClassifyHandoff\(")
    # 분석 중이 아니면 충돌 여부는 문구만 바꾸고 버튼은 항상 나옵니다.
    assert (
        '<> {conflict ? "수치가 서로 맞지 않습니다. 대화에서 맞는 값을 알려 주세요." '
        ': "아직 AI가 분석하지 않은 업무입니다."}{" "} <button'
    ) in " ".join(status.split())


def test_classify_flow_reassign_displaces_merges_and_excludes_via_api():
    client = TestClient(app)
    assert client.get(URL).json()["imports"] == []

    def run(key, op, text="", source=""):
        res = client.post(
            URL, json={"key": key, "op": op, "text": text, "source": source}
        )
        assert res.status_code == 200, res.text
        return res.json()

    def assert_unique_slots(data):
        counts = Counter(item["slot"] for item in data["imports"] if item["slot"] in P)
        assert all(n == 1 for n in counts.values())
        for item in data["imports"]:
            if item["slot"] in P:
                assert data["review"]["entries"][item["slot"]]["source"] == item["id"]
                assert (
                    item["expected_questions"]
                    == data["remaining_questions"][item["slot"]]
                )

    data = run(P[0], "import", paste_demo_text())
    ids = [item["id"] for item in data["imports"]]
    assert [i["slot"] for i in data["imports"]] == [P[0], P[1], UNUSED_SLOT]
    assert_unique_slots(data)
    p0_body = data["review"]["entries"][P[0]]["body"]
    assert p0_body
    # 카드의 목표·실적 단위는 성과 슬롯에 배정된 업무의 서버 achievement_rates에서만 옵니다.
    rates = data["achievement_rates"]
    assert rates[P[0]] is None
    assert rates[P[1]]["unit"] == "명"
    assert rates[P[1]]["shortfall"] is True
    by_id = {i["id"]: i for i in data["imports"]}
    assert by_id[ids[1]]["confirmed_fields"]["goal"] == "40"
    assert by_id[ids[1]]["confirmed_fields"]["actual"] == "28"

    # 이미 배정된 성과 2를 고르면 기존 업무(미달)는 사용 안 함으로 밀려나고, 성과 1은 다시 정리하지 않음
    data = run(P[1], "assign", source=ids[2])
    by_id = {i["id"]: i for i in data["imports"]}
    assert by_id[ids[2]]["slot"] == P[1]
    assert by_id[ids[1]]["slot"] == UNUSED_SLOT
    assert by_id[ids[1]]["is_shortfall"] is True
    assert data["review"]["entries"][P[0]]["body"] == p0_body
    assert_unique_slots(data)

    # 합치기: 미달 업무를 성과 2 업무에 합치면 카드 2개, 합친 업무가 미달 배지·질문을 이어받음
    data = run(P[0], "merge", text=ids[1], source=ids[2])
    by_id = {i["id"]: i for i in data["imports"]}
    assert set(by_id) == {ids[0], ids[2]}
    assert by_id[ids[2]]["slot"] == P[1]
    assert by_id[ids[2]]["is_shortfall"] is True
    assert by_id[ids[2]]["expected_questions"] > 0
    assert data["review"]["entries"][P[0]]["body"] == p0_body
    assert_unique_slots(data)

    # 사용 안 함: 성과 1 슬롯이 비고 다른 슬롯은 그대로
    p1_body = data["review"]["entries"][P[1]]["body"]
    data = run(UNUSED_SLOT, "assign", source=ids[0])
    assert {i["id"]: i["slot"] for i in data["imports"]}[ids[0]] == UNUSED_SLOT
    assert data["review"]["entries"][P[0]]["body"] == ""
    assert data["review"]["entries"][P[1]]["body"] == p1_body
    assert_unique_slots(data)

    # 성과 2 업무를 성과 1로 옮기면 성과 2가 비고 슬롯은 여전히 최대 2개
    data = run(P[0], "assign", source=ids[2])
    assert {i["id"]: i["slot"] for i in data["imports"]}[ids[2]] == P[0]
    assert data["review"]["entries"][P[1]]["body"] == ""
    assert_unique_slots(data)
