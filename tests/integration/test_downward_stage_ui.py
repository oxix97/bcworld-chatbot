"""#64 하향 평가 단계 선택과 작성 화면 계약 검증.

웹에는 별도 테스트 러너가 없어 소스 문자열과 실제 API 응답으로 계약을 확인한다.
질문·초안 문구 자체는 #63 범위이므로 여기서는 화면 고정 문구와 상태 흐름만 본다.
"""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import STAGES, C, O, P

URL = "/api/review"
WEB = Path(__file__).resolve().parents[2] / "web" / "src"
API_TS = (WEB / "api.ts").read_text(encoding="utf-8")
MAIN_TSX = (WEB / "main.tsx").read_text(encoding="utf-8")
STYLE_CSS = (WEB / "style.css").read_text(encoding="utf-8")
GRADE_NOTE = "등급은 본인이 선택합니다. AI는 추천하지 않습니다."
DOWNWARD_GRADE_NOTE = "등급은 평가자가 선택합니다. AI는 추천하지 않습니다."
DOWNWARD = STAGES[1:]
# 모두 가상 사례입니다. 하향 평가이므로 입력 주체는 피평가자입니다.
CASES = {
    "문제해결능력": "피평가자가 직접 가상 실습 자료의 반복 오류 원인을 분석해 확인 순서를 바꿔 오류가 줄었습니다.",
    "전문성": "피평가자가 직접 가상 비품 대장을 점검 기준과 대조해 누락 항목을 찾았습니다.",
}
NEW_CASE = "피평가자가 직접 가상 자료실 서가 목록을 정리해 찾는 시간이 줄었습니다."
ANSWERS = {
    "커뮤니케이션": "변경 내용을 참여자에게 직접 설명했습니다.",
    "도전성": "새 도구를 처음 시도했습니다.",
    "책임감": "기한 안에 끝까지 마무리했습니다.",
    "조직문화개선": "팀 회고 진행 방식을 제안했습니다.",
    "Integrity": "규정에 따라 사실대로 기록했습니다.",
}
REFERENCE = "가상 1차 의견: 피평가자는 가상 비품 점검표를 정리했습니다."
# 하향 붙여넣기 예시(#107)가 셀프 예시와 같은 업무로 나뉘는지 확인할 제목입니다.
PASTE_TITLES = ["재료 대여 신청서 점검", "실습 안내 설명회 모집", "공방 안내문 보관"]
SELF_VOICE = re.compile(r"(?<![가-힣])(?:제가|저는|저도|저의)(?![가-힣])")


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace('{" "}', " "))


def block(source: str, start: str, end: str) -> str:
    head = source.index(start)
    return source[head : source.index(end, head)]


def app_source() -> str:
    return MAIN_TSX[MAIN_TSX.index("function App()") :]


def send(client, key, op, text="", source=""):
    res = client.post(URL, json={"key": key, "op": op, "text": text, "source": source})
    assert res.status_code == 200, res.text
    return res.json()


def paste_example(name: str) -> str:
    """main.tsx의 붙여넣기 예시 상수를 웹이 채우는 문자열 그대로 읽는다."""
    found = re.search(
        rf"export const {name} = \[(.*?)\]\.join\(\"\\n\"\);", MAIN_TSX, re.DOTALL
    )
    assert found is not None, f"main.tsx에 {name} 상수가 없습니다."
    lines = [
        json.loads(m)
        for m in re.findall(r'^\s*("(?:[^"\\]|\\.)*"),\s*$', found.group(1), re.MULTILINE)
    ]
    assert lines, name
    return "\n".join(lines)


def test_web_types_and_stage_options_match_server_stages():
    declared = re.search(r"export type EvaluationStage =([^;]+);", API_TS)
    assert declared is not None
    assert tuple(re.findall(r'"([^"]+)"', declared.group(1))) == STAGES
    data = block(API_TS, "export type Data = {", "\n};")
    for text in (
        "stage?: EvaluationStage;",
        "evaluation_type?: EvaluationStage",
        "reference?: string;",
    ):
        assert text in data, text
    options = re.search(
        r"const evaluationStages: EvaluationStage\[\] = \[([^\]]+)\];", MAIN_TSX
    )
    assert options is not None
    assert tuple(re.findall(r'"([^"]+)"', options.group(1))) == STAGES


def test_start_screen_offers_stage_choice_and_disables_downward_for_member():
    props = block(MAIN_TSX, "export type StartScreenProps = {", "};")
    for text in (
        "stage: EvaluationStage;",
        "stageDisabled: boolean;",
        "onStageChange: (nextStage: EvaluationStage) => void;",
    ):
        assert text in props, text
    start = flat(block(MAIN_TSX, "function StartScreen", "function PasteScreen"))
    for text in (
        'role="radiogroup" aria-label="평가 단계"',
        "evaluationStages.map",
        "const leadOnly = option !== SELF_STAGE && role !== LEAD_ROLE;",
        "disabled={stageDisabled || leadOnly}",
        "aria-checked={option === stage}",
        "onStageChange(option)",
        "disabled={downward && option !== LEAD_ROLE}",
        "하향 평가는 직책자 역할에서만 고를 수 있습니다.",
        "질문 흐름만 바뀌며 시연의 평가 기준은 동일합니다.",
    ):
        assert text in start, text
    main = flat(app_source())
    assert "stageDisabled={writingPaused || !data.role_change_allowed}" in main
    assert 'onStageChange={(nextStage) => void act("stage", nextStage)}' in main
    # 단계·1차 의견 변경은 화면을 옮기지 않고 시작 화면·대화 화면에 머문다.
    assert 'if (op === "role" || op === "stage" || op === "reference") return d;' in main
    for selector in (".stageBar", ".stageOption.selected", ".stageHint"):
        assert selector in STYLE_CSS, selector


@pytest.mark.parametrize("stage", DOWNWARD)
def test_member_downward_stage_is_rejected_like_disabled_button(stage):
    with TestClient(app) as client:
        client.get(URL)
        res = client.post(URL, json={"key": P[0], "op": "stage", "text": stage, "source": ""})
        assert res.status_code == 400 and "직책자" in res.json()["detail"]
        assert client.get(URL).json()["stage"] == "셀프 평가"


def test_header_history_and_footer_show_current_stage():
    assert "stage === SELF_STAGE ? stage : `${stage} 평가`" in MAIN_TSX
    main = flat(app_source())
    assert "`${stageTitle(evaluationStage)} · 피평가자`" in main
    assert '"작성 역할 · " + role' in main
    status = block(app_source(), "const historyStatus =", ";\n")
    for text in (
        "현재 세션에서 작성 중 · ${total}/${keys.length} 확정",
        "선택한 단계 · 아직 작성 이력이 없습니다.",
        "직책자 역할에서 고를 수 있습니다.",
        "현재 세션에 작성 이력이 없습니다.",
    ):
        assert text in flat(status), text
    nav = flat(block(app_source(), "<nav>", "</nav>"))
    for text in (
        "evaluationStages.map((option) =>",
        "{stageTitle(option)} 작성 이력",
        "historyStatus(option)",
        "{questionStage} · 작성 역할 {role}",
    ):
        assert text in nav, text
    for removed in ("하향 평가는 시연 범위에 포함되지 않습니다.", "셀프 전용"):
        assert removed not in MAIN_TSX, removed


def test_grade_note_switches_to_evaluator_in_downward_stage():
    assert f'const GRADE_NOTE = "{GRADE_NOTE}";' in MAIN_TSX
    assert f'const DOWNWARD_GRADE_NOTE = "{DOWNWARD_GRADE_NOTE}";' in MAIN_TSX
    picker = block(MAIN_TSX, "const gradePicker = (", "</article>")
    assert "{downward ? (" in picker
    assert "{DOWNWARD_GRADE_NOTE}" in picker and "{GRADE_NOTE}" in picker
    assert picker.count('id="grade-note"') == 2
    for forbidden in ("추천 등급", "등급 추천", "예상 등급", "권장 등급", "등급 판정"):
        assert forbidden not in MAIN_TSX, forbidden


def test_second_stage_first_opinion_is_collapsed_reference_material():
    opinion = flat(block(MAIN_TSX, "function FirstOpinion", "function App"))
    assert '<details className="firstOpinion">' in opinion  # open 없이 기본 접힘
    for text in (
        "1차 의견 · 참고 자료",
        "초안의 근거로 쓰지 않습니다.",
        "가상 의견만 입력하세요.",
        "onSubmit(text.trim())",
        'onSubmit("")',
        "maxLength={3000}",
    ):
        assert text in opinion, text
    main = app_source()
    at = main.index("<FirstOpinion")
    assert "{evaluationStage === SECOND_STAGE && (" in main[max(0, at - 120) : at]
    assert "key={reference}" in main[at : at + 200]
    assert 'act("reference", text)' in main
    for selector in (".firstOpinion", ".firstOpinionBody"):
        assert selector in STYLE_CSS, selector


def test_fixed_copy_targets_evaluatee_and_keeps_server_replies():
    main = flat(app_source())
    for text in (
        "역량리뷰 AI · {questionStage} 질문",
        "평가 기간에 관찰한 피평가자의 업무 사례를 들려주세요.",
        "관찰한 피평가자의 업무 사례를 입력해 주세요.",
        "관찰한 피평가자의 업무 사례를 입력하세요. 부족한 내용은 AI가 질문합니다.",
        "`피평가자 · ${questionStage}`",
        '"피평가자 역할 명확성"',
        "하향 평가에서는 평가자가 관찰한 피평가자의 행동과 기여도를 중심으로 정리합니다.",
        'const commentLabel = downward ? "평가자 코멘트" : "셀프 코멘트";',
        '<p className="questionText">{t.reply}</p>',
    ):
        assert text in main, text
    # 셀프 평가 기존 문구는 그대로 남는다.
    for text in (
        "직접 맡은 업무와 경험을 들려주세요. 어떤 상황에서 무엇을 하셨나요?",
        "업무 경험을 자유롭게 입력하세요. 부족한 내용은 AI가 질문합니다.",
        "셀프 평가에서는 본인이 직접 수행한 행동과 기여도를 중심으로 정리합니다.",
    ):
        assert text in main, text
    assert "역량리뷰 AI · 셀프 평가 질문" not in MAIN_TSX


@pytest.mark.parametrize("stage", DOWNWARD)
def test_leader_writes_all_ten_items_in_downward_stage(stage):
    """웹이 보내는 순서(역할 → 단계 → 1차 의견 → 항목 작성)로 10개 항목을 모두 확정한다.

    단언은 질문·초안 문구가 아니라 상태(확정 수, 본문 존재, 등급 비어 있음, 단계 유지)에 둔다.
    """
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", "직책자")
        data = send(client, P[0], "stage", stage)
        assert data["stage"] == stage and data["role_change_allowed"] is True
        if stage == "하향 2차":
            data = send(client, P[0], "reference", REFERENCE)
            assert data["review"]["reference"] == REFERENCE
            assert data["review"]["experiences"] == {}
            assert data["role_change_allowed"] is False
        for p, skill in zip(P, C[:2]):
            send(client, p, "chat", CASES[skill])
            send(client, p, "confirm")
            send(client, skill, "link", "", p)
            send(client, skill, "confirm")
        for skill in C[2:]:
            send(client, skill, "new")
            send(client, skill, "chat", NEW_CASE)
            send(client, skill, "chat", ANSWERS[skill])
            send(client, skill, "confirm")
        assert send(client, O, "overall")["overall_scope"]["partial"] is False
        data = send(client, O, "confirm")
        entries = data["review"]["entries"]
        assert list(entries) == [*P, *C, O] and len(entries) == 10
        assert all(e["status"] == "CONFIRMED" and e["body"] for e in entries.values())
        # 등급은 평가자가 직접 고른다. 챗봇은 등급을 채우지 않는다.
        assert all(e["grade"] is None for e in entries.values())
        assert data["stage"] == stage and data["review"]["user"]["role"] == "직책자"


def test_paste_example_follows_stage_voice():
    """#107 하향 단계의 '예시 불러오기'는 셀프 예시 대신 피평가자 관찰 문체 예시를 채운다."""
    load = flat(block(app_source(), "function loadPasteExample()", "function clearPasteText()"))
    assert "setPasteText(downward ? PASTE_DOWNWARD_DEMO_EXAMPLE : PASTE_DEMO_EXAMPLE);" in load
    # 셀프 예시는 그대로 셀프 문체로 둔다.
    assert SELF_VOICE.search(paste_example("PASTE_DEMO_EXAMPLE"))
    text = paste_example("PASTE_DOWNWARD_DEMO_EXAMPLE")
    lines = text.splitlines()
    assert 0 < len(text) <= 3000
    assert "가상" in lines[0]
    assert not SELF_VOICE.search(text)
    # 평가자 지원 문장('평가자는 ~')은 #106 범위라 넣지 않고, 업무마다 피평가자가 주어다.
    assert "평가자" not in text.replace("피평가자", "")
    assert all(line.startswith("- ") and "피평가자가" in line for line in lines[1:])


@pytest.mark.parametrize("stage", DOWNWARD)
def test_downward_paste_example_imports_without_self_voice(stage):
    """#107 웹이 하향 단계에 채우는 예시를 그대로 보내면 200으로 셀프 예시와 같은 3건으로 나뉜다."""
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", "직책자")
        send(client, P[0], "stage", stage)
        # 서버의 하향 셀프 문체 거절 규칙(#63)은 그대로다. 수정 전 웹은 이 예시를 채웠다.
        self_example = paste_example("PASTE_DEMO_EXAMPLE")
        res = client.post(
            URL, json={"key": P[0], "op": "import", "text": self_example, "source": ""}
        )
        assert res.status_code == 400
        assert "셀프 문체" in res.json()["detail"]
        data = send(client, P[0], "import", paste_example("PASTE_DOWNWARD_DEMO_EXAMPLE"))
        imports = data["imports"]
        assert [item["title"] for item in imports] == PASTE_TITLES
        assert [item["slot"] for item in imports] == [P[0], P[1], "사용 안 함"]
        assert [item["expected_questions"] for item in imports] == [0, 2, 1]
        assert [item["is_shortfall"] for item in imports] == [False, True, False]
        assert data["achievement_rates"][P[1]]["rate"] == 70.0
        assert data["stage"] == stage
        for p in P:
            body = data["review"]["entries"][p]["body"]
            assert "피평가자는" in body and not SELF_VOICE.search(body), body


def classify_fact_labels(kind: str) -> list[str]:
    """main.tsx classifyFactRows의 normal/shortfall 행 라벨을 순서대로 읽는다."""
    rows = block(MAIN_TSX, "const classifyFactRows", "};\n")
    part = rows[rows.index(f"{kind}: [") :]
    # fields 배열의 '"],'에서 자르지 않도록 행 목록을 닫는 줄('\n  ],')까지만 본다.
    return re.findall(r'label: "([^"]+)"', part[: part.index("\n  ],")])


def test_classify_card_fact_labels_follow_stage():
    """#112 하향 단계 분류 카드는 '본인 행동' 행을 질문 화면처럼 '피평가자 행동'으로 표시하고 셀프는 그대로 둔다."""
    # 분류 카드와 질문 화면이 같은 치환 함수를 쓴다.
    assert "const evaluateeLabel = (label: string, downward: boolean) =>" in MAIN_TSX
    helper = flat(block(MAIN_TSX, "const evaluateeLabel", ";\n"))
    assert 'downward ? label.replace("본인", "피평가자") : label' in helper
    assert "const actor = (label: string) => evaluateeLabel(label, downward);" in flat(app_source())
    props = block(MAIN_TSX, "export type ClassifyHandoffProps = {", "};")
    assert "downward: boolean;" in props
    card = flat(block(MAIN_TSX, "function ClassifyHandoff(", "const UNUSED_IMPORT_SLOT"))
    assert "{evaluateeLabel(fact.label, downward)}" in card
    assert not re.search(r'<th scope="row">\s*\{fact\.label\}', card)
    assert "<tr key={fact.label}>" in card  # 키는 원본 라벨 그대로
    handoff = flat(block(app_source(), "<ClassifyHandoff", "/>"))
    assert "downward={downward}" in handoff
    # 데이터 라벨은 셀프 원문 그대로 두고 표시만 바꾼다.
    normal = classify_fact_labels("normal")
    assert normal == ["업무 상황", "본인 행동", "팀 행동", "결과"]
    assert all("본인" not in label for label in classify_fact_labels("shortfall"))

    # JS String.replace(문자열 패턴)는 첫 일치만 바꾸므로 str.replace(..., 1)과 같다.
    def shown(downward: bool) -> list[str]:
        return [label.replace("본인", "피평가자", 1) if downward else label for label in normal]

    assert shown(True) == ["업무 상황", "피평가자 행동", "팀 행동", "결과"]
    assert shown(False) == ["업무 상황", "본인 행동", "팀 행동", "결과"]


@pytest.mark.parametrize("stage", DOWNWARD)
def test_downward_classify_cards_fill_evaluatee_action_row(stage):
    """#112 재현: 하향 예시의 일반 업무 카드는 action이 채워져 '피평가자 행동 | … | 확인됨' 행이 된다."""
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", "직책자")
        send(client, P[0], "stage", stage)
        data = send(client, P[0], "import", paste_example("PASTE_DOWNWARD_DEMO_EXAMPLE"))
    imports = {item["title"]: item for item in data["imports"]}
    assert list(imports) == PASTE_TITLES
    for title in ("재료 대여 신청서 점검", "공방 안내문 보관"):
        item = imports[title]
        assert item["is_shortfall"] is False
        assert item["confirmed_fields"]["action"].startswith("피평가자가"), item
    # 목표 미달 카드는 shortfall 행을 쓰므로 행동 행이 없다.
    assert imports["실습 안내 설명회 모집"]["is_shortfall"] is True
