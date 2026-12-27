"""#64 하향 평가 단계 선택과 작성 화면 계약 검증.

웹에는 별도 테스트 러너가 없어 소스 문자열과 실제 API 응답으로 계약을 확인한다.
질문·초안 문구 자체는 #63 범위이므로 여기서는 화면 고정 문구와 상태 흐름만 본다.
"""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_chatbot.ai.prompts import DOWNWARD_QUESTIONS, QUESTIONS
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
        "현재 세션에서 작성 중 · ${progressLabel(progress)}",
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
        for p, skill in zip(P, C[:2], strict=True):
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


# #114 답변 칩 회귀 검증에 쓰는 가상 입력입니다. 칩 문장의 '…' 자리는 라벨별로 순서대로 채웁니다.
CHIP_FILLS = {
    "담당 배경·과제": ("가상 종이공방 재료 대여 신청서 점검", "반복되는 반려를 줄이는 것"),
    "협업 상황·역할": ("가상 실습 신청서 반려가 반복되던 때", "신청서 확인 기준 정리"),
    "확인된 결과 적기": ("참여자 문의가 줄어든 것",),
    "직접 수행한 행동 적기": ("변경 내용을 참여자에게 설명하고 회의록으로 공유한 것",),
}
CHIP_SITUATION = "가상 종이공방 실습에서 재료 대여 신청서 반려가 반복됐습니다."
CHIP_SHORTFALL = "가상 실습 안내 설명회 참여 목표는 20명이었고 실적은 14명이었습니다."
CHIP_CAUSE = "일정이 겹쳐 작업 시간을 확보하기 어려웠습니다."
# answerChips에 그룹이 없는 역량 질문은 default 칩을 쓴다.
DEFAULT_CHIP_SKILL = "커뮤니케이션"
# 하향 단계에서 문장을 바꾼 칩입니다. 나머지 칩은 셀프와 같은 문장을 씁니다.
CHANGED_CHIPS = (
    ("업무", "협업 상황·역할"),
    ("행동", "원인 파악·기준 정리"),
    ("행동", "항목 대조·공유"),
    ("행동", "우선순위·일정 조율"),
    ("default", "직접 수행한 행동 적기"),
)


def answer_chips(name: str) -> dict[str, list[tuple[str, str]]]:
    """main.tsx 답변 칩 상수를 그룹별 (라벨, 문장) 목록으로 읽는다. '...answerChips' 펼침은 합친다."""
    head = MAIN_TSX.index(f"const {name}:")
    tail = re.compile(r"^(?:export )?(?:function|const|type) ", re.MULTILINE).search(
        MAIN_TSX, head + 1
    )
    source = MAIN_TSX[head : tail.start()]
    groups = dict(answer_chips("answerChips")) if "...answerChips," in source else {}
    for key, body in re.findall(r"^\s+(\S+): \[\n(.*?)^\s+\],$", source, re.MULTILINE | re.DOTALL):
        groups[key] = re.findall(r'label: "([^"]+)",\s*text: "([^"]+)"', body)
    return groups


def fill_chip(label: str, text: str) -> str:
    for part in CHIP_FILLS.get(label, ()):
        text = text.replace("…", part, 1)
    assert "…" not in text, label
    return text


def reach_chip_question(client, group: str, downward: bool) -> str:
    """칩 그룹이 나오는 질문까지 웹과 같은 순서로 대화하고 항목 키를 돌려준다."""
    actor = "피평가자가" if downward else "제가"
    performance = {
        # 셀프는 "…업무를 맡았습니다"를 맡은 업무로 읽고 다시 묻지 않습니다(#268).
        "업무": (P[0], ["가상 공방에서 일했습니다."]),
        "행동": (P[0], [CHIP_SITUATION]),
        "결과": (P[0], [CHIP_SITUATION, f"{actor} 직접 반려 사유를 분류해 확인 기준을 정리했습니다."]),
        "원인": (P[1], [CHIP_SHORTFALL]),
        "대응": (P[1], [CHIP_SHORTFALL, CHIP_CAUSE]),
        "계획": (P[1], [CHIP_SHORTFALL, CHIP_CAUSE, "따로 시도한 일은 없어요."]),
    }
    if group in performance:
        key, turns = performance[group]
        expected = group
    else:
        key = expected = DEFAULT_CHIP_SKILL if group == "default" else group
        send(client, key, "new")
        turns = [f"{actor} 직접 가상 자료실 서가 목록을 정리해 찾는 시간이 줄었습니다."]
    for text in turns:
        data = send(client, key, "chat", text)
    asked = data["review"]["experiences"][data["review"]["entries"][key]["source"]]["asked"]
    assert asked[-1] == expected, (group, asked)
    return key


def chip_sources(stage: str, group: str, label: str, text: str, role: str = "직책자") -> dict:
    """칩 문장을 그대로 보낸 뒤 그 항목의 근거 출처(evidence_sources)를 돌려준다."""
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", role)
        send(client, P[0], "stage", stage)
        key = reach_chip_question(client, group, stage != STAGES[0])
        data = send(client, key, "chat", fill_chip(label, text))
    return data["evidence_sources"][key]


def test_downward_answer_chips_use_evaluatee_voice():
    """#114 하향 단계는 '제가 …' 칩 대신 피평가자 관찰 문체 칩을 고르고, 셀프 칩은 그대로 둔다."""
    chip_select = flat(block(app_source(), "const currentGap", "function pickChip"))
    assert "const chipSet = downward ? downwardAnswerChips : answerChips;" in chip_select
    assert "const chips = chipSet[currentGap] ?? chipSet.default;" in chip_select
    self_chips = answer_chips("answerChips")
    down_chips = answer_chips("downwardAnswerChips")
    # 셀프 칩 문장은 #114 이전 그대로다.
    assert [text for _, text in self_chips["행동"]] == [
        "제가 직접 원인을 파악해 확인 기준과 절차를 정리했습니다.",
        "제가 항목을 대조해 오류를 확인하고 담당자에게 공유했습니다.",
        "팀 업무와 구분해 제가 우선순위를 정하고 일정을 조율했습니다.",
    ]
    assert self_chips["업무"][1][1] == "당시 상황은 …였고, 제가 맡은 역할은 …입니다."
    assert self_chips["default"][0][1] == "제가 직접 수행한 구체적인 행동은 …입니다."
    # 하향 칩은 같은 그룹·라벨을 쓰고, 어느 칩에도 셀프 문체가 없다.
    assert list(down_chips) == list(self_chips)
    changed = set()
    for group, chips in down_chips.items():
        assert [label for label, _ in chips] == [label for label, _ in self_chips[group]], group
        for (label, text), (_, self_text) in zip(chips, self_chips[group], strict=True):
            assert not SELF_VOICE.search(text), (group, label, text)
            if text != self_text:
                changed.add((group, label))
    assert changed == set(CHANGED_CHIPS)
    # 바뀐 칩은 주어만 다르다: 셀프 문장의 '제가'를 '피평가자가'로 바꾼 문장이다(#118).
    for group, label in CHANGED_CHIPS:
        self_text = dict(self_chips[group])[label]
        assert dict(down_chips[group])[label] == self_text.replace(
            "제가", "피평가자가"
        ), label


@pytest.mark.parametrize("stage", DOWNWARD)
@pytest.mark.parametrize(("group", "label"), CHANGED_CHIPS)
def test_downward_answer_chips_record_evaluatee_action(stage, group, label):
    """#114 재현: 하향 칩을 그대로 보내면 피평가자 행동(action)으로 기록되고 팀 행동으로 옮겨지지 않는다."""
    text = dict(answer_chips("downwardAnswerChips")[group])[label]
    sources = chip_sources(stage, group, label, text)
    assert "action" in sources and "team_action" not in sources, sources


@pytest.mark.parametrize("stage", DOWNWARD)
def test_self_chip_in_downward_still_moves_to_evaluator_support(stage):
    """#106 서버 규칙은 그대로다: 셀프 칩 '제가 …'를 하향에 보내면 평가자 지원(팀 행동)으로 옮겨진다."""
    text = dict(answer_chips("answerChips")["행동"])["원인 파악·기준 정리"]
    sources = chip_sources(stage, "행동", "원인 파악·기준 정리", text)
    assert sources == {"situation": "answer", "team_action": "answer"}


@pytest.mark.parametrize("role", ["팀원", "직책자"])
@pytest.mark.parametrize(("group", "label"), CHANGED_CHIPS)
def test_self_answer_chips_still_record_action(role, group, label):
    """#114 셀프 단계 칩은 그대로 '제가 …' 문장이고, 보내면 본인 행동(action)으로 기록된다."""
    text = dict(answer_chips("answerChips")[group])[label]
    assert SELF_VOICE.search(text), text
    sources = chip_sources(STAGES[0], group, label, text, role=role)
    assert "action" in sources and "team_action" not in sources, sources


@pytest.mark.parametrize("stage", DOWNWARD)
@pytest.mark.parametrize(
    ("group", "label"),
    [
        (group, label)
        for group, chips in answer_chips("answerChips").items()
        for label, _ in chips
        if (group, label) not in CHANGED_CHIPS
    ],
)
def test_unchanged_answer_chips_record_same_evidence_as_self(stage, group, label):
    """#114 '제가'가 없는 칩(결과·원인·대응·계획·역량 등)은 하향에서도 셀프와 같은 근거 항목으로 기록된다."""
    text = dict(answer_chips("answerChips")[group])[label]
    assert dict(answer_chips("downwardAnswerChips")[group])[label] == text
    assert chip_sources(stage, group, label, text) == chip_sources(STAGES[0], group, label, text)


# #118 칩을 보낸 질문에서 새로 채워져야 하는 사례 필드입니다. 역량 질문(문제해결능력·전문성·default)
# 답변은 설계상 본인 행동(action)에 덧붙습니다(Mock 역량 답변 분기).
CHIP_FIELDS = {
    "업무": {"situation"},
    "행동": {"action"},
    "결과": {"result"},
    "문제해결능력": {"action"},
    "전문성": {"action"},
    "원인": {"cause"},
    "대응": {"response"},
    "계획": {"plan"},
    "default": {"action"},
}
CHIP_FIELD_OVERRIDES = {
    "협업 상황·역할": {"situation", "action"},
    "따로 시도한 일 없음": {"empty_response"},
}
EXPERIENCE_FIELDS = (
    "situation",
    "task",
    "action",
    "result",
    "team_action",
    "goal",
    "actual",
    "cause",
    "response",
    "plan",
    "empty_response",
)
CHIP_RUNS = [
    (STAGES[0], "팀원"),
    (STAGES[0], "직책자"),
    *((stage, "직책자") for stage in DOWNWARD),
]


def experience(data: dict, key: str) -> dict:
    review = data["review"]
    return review["experiences"][review["entries"][key]["source"]]


def chip_changes(stage: str, group: str, label: str, text: str, role: str) -> set[str]:
    """칩 문장을 그대로 보내기 전후의 사례를 비교해 새로 바뀐 필드를 돌려준다."""
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", role)
        send(client, P[0], "stage", stage)
        key = reach_chip_question(client, group, stage != STAGES[0])
        before = experience(client.get(URL).json(), key)
        after = experience(send(client, key, "chat", fill_chip(label, text)), key)
    return {field for field in EXPERIENCE_FIELDS if before[field] != after[field]}


@pytest.mark.parametrize("role", ["팀원", "직책자"])
def test_self_priority_chip_records_action_and_asks_result(role):
    """#118 재현: 셀프 '우선순위·일정 조율' 칩을 그대로 보내면 본인 행동으로 기록되고 결과 질문으로 넘어간다."""
    text = dict(answer_chips("answerChips")["행동"])["우선순위·일정 조율"]
    assert text == "팀 업무와 구분해 제가 우선순위를 정하고 일정을 조율했습니다."
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", role)
        send(client, P[0], "stage", STAGES[0])
        key = reach_chip_question(client, "행동", downward=False)
        data = send(client, key, "chat", text)
    entry = data["review"]["entries"][key]
    assert data["evidence_sources"][key] == {"situation": "answer", "action": "answer"}
    assert experience(data, key)["action"] == "우선순위를 정하고 일정을 조율했습니다."
    assert experience(data, key)["asked"][-1] == "결과"
    assert entry["turns"][-1]["action"] == "ASK"
    assert entry["feedback"]["suggestion"] == "결과 근거 보완 권장"


@pytest.mark.parametrize(("stage", "role"), CHIP_RUNS)
@pytest.mark.parametrize(
    ("group", "label"),
    [
        (group, label)
        for group, chips in answer_chips("answerChips").items()
        for label, _ in chips
    ],
)
def test_every_answer_chip_records_intended_field(stage, role, group, label):
    """#118 모든 답변 칩은 칩이 나오는 질문에서 그대로 보내면 의도한 사례 필드를 채운다(셀프·하향)."""
    name = "answerChips" if stage == STAGES[0] else "downwardAnswerChips"
    text = dict(answer_chips(name)[group])[label]
    expected = CHIP_FIELD_OVERRIDES.get(label, CHIP_FIELDS[group])
    assert chip_changes(stage, group, label, text, role) == expected, text


# 붙여넣기 화면 안내 문구(#115): (셀프 기존 문구, 하향 문구). main.tsx 원문 그대로이므로 '\n'은 두 글자다.
PASTE_GUIDE_COPY = [
    (
        "업무마다 줄을 나누거나 글머리표(-)로 구분해 붙여넣으세요.\\n예) - 업무명: 내가 직접 한 일과 결과",
        "업무마다 줄을 나누거나 글머리표(-)로 구분해 붙여넣으세요.\\n예) - 업무명: 피평가자가 직접 한 일과 결과",
    ),
    (
        "팀이 한 일과 본인이 직접 수행한 행동을 구분해 적기",
        "팀이 한 일과 피평가자가 직접 수행한 행동을 구분해 적기",
    ),
    (
        "생성된 초안을 직접 검토·수정하고 본인이 등급을 선택해 확정합니다.",
        "생성된 초안을 직접 검토·수정하고 평가자가 등급을 선택해 확정합니다.",
    ),
]


def test_paste_screen_guide_copy_follows_stage():
    """#115 하향 단계 붙여넣기 화면은 입력 예시·작성법·다음 단계를 피평가자·평가자 기준으로 안내하고 셀프는 그대로 둔다."""
    props = block(MAIN_TSX, "export type PasteScreenProps = {", "};")
    assert "downward: boolean;" in props
    params = block(MAIN_TSX, "function PasteScreen(", "}: PasteScreenProps")
    assert "downward," in params
    screen = flat(block(MAIN_TSX, "function PasteScreen(", "function ClassifyHandoff("))
    for self_copy, downward_copy in PASTE_GUIDE_COPY:
        assert f'downward ? "{downward_copy}" : "{self_copy}"' in screen, downward_copy
        # 셀프 문구는 하향 분기 밖에 고정 문자열로 따로 남지 않는다.
        assert screen.count(self_copy) == 1, self_copy
        assert "본인" not in downward_copy and "내가" not in downward_copy
    # 등급 안내는 하향 단계의 다른 화면(DOWNWARD_GRADE_NOTE)과 같이 평가자가 선택한다고 쓴다.
    assert "평가자가 선택" in DOWNWARD_GRADE_NOTE
    # '본인'→'피평가자' 단순 치환(evaluateeLabel)은 조사가 어긋나므로 문장 전체를 단계별로 둔다.
    assert "피평가자이" not in screen
    # 가이드 대조표가 대조하는 카드 제목은 그대로다.
    for title in ("질문을 줄이는 작성법", "개인정보 입력 주의", "다음 단계"):
        assert title in screen, title
    paste = flat(block(app_source(), "<PasteScreen", "/>"))
    assert "downward={downward}" in paste


def test_paste_import_fallback_message_follows_stage():
    """#115 서버 안내가 비었을 때의 붙여넣기 오류 안내도 서버(_import_memo)처럼 하향 단계에서 피평가자를 주어로 쓴다."""
    memo = flat(block(app_source(), "async function importMemo()", "async function act("))
    assert (
        'reply || (downward ? "메모에서 피평가자가 직접 수행한 업무를 찾지 못했습니다. 내용을 보완해 다시 시도해 주세요."'
        ' : "메모에서 직접 수행한 업무를 찾지 못했습니다. 내용을 보완해 다시 시도해 주세요.")'
    ) in memo


def test_downward_chat_examples_api_and_web_match_stage():
    """#143 하향 단계 대화 예시(가상 예시 · 순서대로 클릭)는 API·웹 모두 피평가자 관찰 문체를 반환한다."""
    api_flat = flat(API_TS)
    for snippet in (
        "const downwardDemoExamples: Record<string, string[]> =",
        'turn.replace(/제가/g, "피평가자가")',
        "export function demoExamplesFor(",
        "stage && stage !== SELF_STAGE ? downwardDemoExamples : demoExamples",
        "examples: demoExamplesFor(previewStage)",
        "data.stage ?? data.review.user?.evaluation_type",
        "examples: demoExamplesFor(stage)",
    ):
        assert snippet in api_flat, snippet
    assert "return { ...data, examples: demoExamples };" not in api_flat

    fixture = json.loads(
        (Path(__file__).resolve().parents[2] / "data" / "demo_examples.json").read_text(
            encoding="utf-8"
        )
    )
    expected_downward = {
        key: [turn.replace("제가", "피평가자가") for turn in turns]
        for key, turns in fixture.items()
    }
    with TestClient(app) as client:
        assert client.get(URL).json()["examples"] == fixture
        send(client, P[0], "role", "직책자")
        for stage in DOWNWARD:
            changed = send(client, P[0], "stage", stage)
            assert changed["examples"] == expected_downward
            fetched = client.get(URL).json()
            assert fetched["examples"] == expected_downward
            assert list(fetched["examples"]) == list(P)
            for turns in fetched["examples"].values():
                assert "가상" in turns[0]
                assert not any(SELF_VOICE.search(turn) for turn in turns)
        restored = send(client, P[0], "stage", STAGES[0])
        assert restored["examples"] == fixture


@pytest.mark.parametrize("stage", DOWNWARD)
def test_downward_chat_examples_complete_both_performances_without_self_voice(stage):
    """#143 재현: 하향 단계에서 API가 주는 예시 문장을 순서대로 보내면 중복·400 없이 두 성과 초안이 확정된다."""
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", "직책자")
        examples = send(client, P[0], "stage", stage)["examples"]

        actions_p0 = []
        for turn in examples[P[0]]:
            data = send(client, P[0], "chat", turn)
            actions_p0.append(data["review"]["entries"][P[0]]["turns"][-1]["action"])
            assert experience(data, P[0])["team_action"] == ""
        assert actions_p0 == ["ASK", "ASK", "DRAFT", "REVISE"]
        p0_body = data["review"]["entries"][P[0]]["body"]
        assert p0_body.startswith("피평가자는")
        assert "반려 사유를 분류" in p0_body and "팀이 만든 종이공방 확인표" in p0_body
        assert not SELF_VOICE.search(p0_body)
        confirmed_p0 = send(client, P[0], "confirm")["review"]["entries"][P[0]]
        assert confirmed_p0["status"] == "CONFIRMED" and confirmed_p0["grade"] is None

        actions_p1 = []
        for turn in examples[P[1]]:
            data = send(client, P[1], "chat", turn)
            actions_p1.append(data["review"]["entries"][P[1]]["turns"][-1]["action"])
            assert experience(data, P[1])["team_action"] == ""
        assert actions_p1 == ["DRAFT", "REVISE"]
        p1_body = data["review"]["entries"][P[1]]["body"]
        assert p1_body.startswith("피평가자는")
        assert "중복 등록 1건" in p1_body and "2건" not in p1_body
        assert not SELF_VOICE.search(p1_body)
        confirmed_p1 = send(client, P[1], "confirm")["review"]["entries"][P[1]]
        assert confirmed_p1["status"] == "CONFIRMED" and confirmed_p1["grade"] is None


@pytest.mark.parametrize("stage", DOWNWARD)
def test_self_chat_examples_in_downward_still_move_to_evaluator_support(stage):
    """#106 서버 규칙 회귀: 하향 단계에 셀프 예시 '제가 …'를 직접 보내면 기존처럼 평가자 지원으로 옮겨진다."""
    fixture = json.loads(
        (Path(__file__).resolve().parents[2] / "data" / "demo_examples.json").read_text(
            encoding="utf-8"
        )
    )
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", "직책자")
        send(client, P[0], "stage", stage)
        send(client, P[0], "chat", fixture[P[0]][0])
        data = send(client, P[0], "chat", fixture[P[0]][1])
    exp = experience(data, P[0])
    assert exp["action"] == "" and exp["team_action"].startswith("평가자는")
    assert data["review"]["entries"][P[0]]["turns"][-1]["action"] == "PARTIAL"


@pytest.mark.parametrize("role", ["팀원", "직책자"])
def test_self_chat_examples_unchanged_for_member_and_leader(role):
    """#143 셀프 평가 단계의 대화 예시는 팀원·직책자 모두 기존 셀프 문체를 유지하고 정상 동작한다."""
    fixture = json.loads(
        (Path(__file__).resolve().parents[2] / "data" / "demo_examples.json").read_text(
            encoding="utf-8"
        )
    )
    with TestClient(app) as client:
        client.get(URL)
        if role != "팀원":
            send(client, P[0], "role", role)
        examples = client.get(URL).json()["examples"]
        assert examples == fixture
        p0_actions = [
            send(client, P[0], "chat", turn)["review"]["entries"][P[0]]["turns"][-1]["action"]
            for turn in examples[P[0]]
        ]
        p1_actions = [
            send(client, P[1], "chat", turn)["review"]["entries"][P[1]]["turns"][-1]["action"]
            for turn in examples[P[1]]
        ]
    assert p0_actions == ["ASK", "ASK", "DRAFT", "REVISE"]
    assert p1_actions == ["DRAFT", "REVISE"]


# 하향 평가 첫 미달 질문(#144): 대화 기록이 없는 미달 항목에서 대응·계획이 첫 질문인 가상 메모.
DOWNWARD_SHORTFALL_FIRST_MEMOS = [
    (
        "대응",
        "- 체험 신청자 모집: 가상 종이공방 체험 신청자 모집 목표 30명 중 22명만 신청해 미달했으나, 피평가자가 홍보 일정이 늦은 원인을 파악하고 다음 행사부터 사전 신청을 받을 예정",
        "대상자에게 개별 안내를 재발송했습니다.",
    ),
    (
        "계획",
        "- 설명회 참석자 모집: 가상 종이공방 설명회 참석자 모집 목표 30명 중 22명만 참석해 미달했으나, 피평가자가 일정 공지가 늦은 원인을 파악하고 사전 리마인드를 적용해 차기 회차 준비를 보완함",
        "다음에는 사전 안내 시점을 앞당기겠습니다.",
    ),
]


def shortfall_step_questions() -> dict[str, tuple[str, str]]:
    """main.tsx shortfallSteps의 gap별 (셀프 질문, 하향 질문)을 읽는다.

    하향 질문 필드가 없으면 기존처럼 셀프 질문을 돌려줘 수정 전 동작을 그대로 드러낸다.
    """
    steps = block(MAIN_TSX, "const shortfallSteps:", "];\n")
    result: dict[str, tuple[str, str]] = {}
    for entry in re.findall(r"\{[^{}]+\}", steps):
        gap = re.search(r'gap:\s*"([^"]+)"', entry)
        question = re.search(r'question:\s*"([^"]+)"', entry)
        downward = re.search(r'downwardQuestion:\s*"([^"]+)"', entry)
        if gap and question:
            result[gap.group(1)] = (
                question.group(1),
                downward.group(1) if downward else question.group(1),
            )
    return result


def test_first_shortfall_question_matches_server_prompts_by_stage():
    """#144 shortfallSteps의 셀프·하향 첫 미달 질문은 서버 QUESTIONS·DOWNWARD_QUESTIONS와 일치하고 단계별로 분기한다."""
    questions = shortfall_step_questions()
    assert list(questions) == ["원인", "대응", "계획"]
    for gap, (self_q, downward_q) in questions.items():
        assert self_q == QUESTIONS[gap], gap
        assert downward_q == DOWNWARD_QUESTIONS[gap], gap
        assert downward_q != self_q, gap
    # startShortfallStep 조회와 질문 표시 분기가 downward를 따른다.
    assert "shortfallSteps.find((s) => s.gap === pendingShortfallGap)" in flat(app_source())
    question_box = flat(block(app_source(), '<p className="questionText">', "</p>"))
    assert (
        "{startShortfallStep ? downward ? startShortfallStep.downwardQuestion : startShortfallStep.question"
        in question_box
    )
    assert "{startShortfallStep ? startShortfallStep.question" not in question_box


@pytest.mark.parametrize("stage", DOWNWARD)
def test_downward_first_shortfall_question_matches_next_server_question(stage):
    """#144 재현: 하향 붙여넣기 뒤 미달 항목(성과 2) 첫 질문과 이어지는 서버 질문이 모두 DOWNWARD_QUESTIONS다."""
    questions = shortfall_step_questions()
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", "직책자")
        send(client, P[0], "stage", stage)
        data = send(client, P[0], "import", paste_example("PASTE_DOWNWARD_DEMO_EXAMPLE"))
        imp = next(item for item in data["imports"] if item["slot"] == P[1])
        assert imp["is_shortfall"] is True
        assert imp["missing_fields"] == ["원인", "계획"]
        assert data["review"]["entries"][P[1]]["turns"] == []
        assert data["remaining_questions"][P[1]] == 2
        assert questions["원인"][1] == DOWNWARD_QUESTIONS["원인"]
        chip = dict(answer_chips("downwardAnswerChips")["원인"])["사전 안내 지연"]
        after = send(client, P[1], "chat", chip)
    last_turn = after["review"]["entries"][P[1]]["turns"][-1]
    assert last_turn["action"] == "ASK"
    assert last_turn["reply"] == DOWNWARD_QUESTIONS["계획"]


@pytest.mark.parametrize("stage", DOWNWARD)
@pytest.mark.parametrize(("first_gap", "memo", "chip_text"), DOWNWARD_SHORTFALL_FIRST_MEMOS)
def test_downward_first_shortfall_question_covers_response_and_plan_first(
    stage, first_gap, memo, chip_text
):
    """#144 하향 붙여넣기에서 대응 또는 계획이 첫 미달 질문일 때도 DOWNWARD_QUESTIONS와 일치한다."""
    questions = shortfall_step_questions()
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", "직책자")
        send(client, P[0], "stage", stage)
        data = send(client, P[0], "import", memo)
        imp = data["imports"][0]
        assert imp["slot"] == P[0] and imp["is_shortfall"] is True
        assert imp["missing_fields"] == [first_gap]
        assert data["review"]["entries"][P[0]]["turns"] == []
        assert data["remaining_questions"][P[0]] == 1
        assert questions[first_gap][1] == DOWNWARD_QUESTIONS[first_gap]
        after = send(client, P[0], "chat", chip_text)
    assert after["review"]["entries"][P[0]]["turns"][-1]["action"] == "DRAFT"


@pytest.mark.parametrize("role", ["팀원", "직책자"])
def test_self_first_shortfall_question_stays_self_voice(role):
    """#144 회귀: 셀프 평가 첫 미달 질문과 이어지는 서버 질문은 기존 QUESTIONS 문구를 유지한다."""
    questions = shortfall_step_questions()
    with TestClient(app) as client:
        client.get(URL)
        send(client, P[0], "role", role)
        send(client, P[0], "stage", STAGES[0])
        data = send(client, P[0], "import", paste_example("PASTE_DEMO_EXAMPLE"))
        imp = next(item for item in data["imports"] if item["slot"] == P[1])
        assert imp["is_shortfall"] is True and imp["missing_fields"] == ["원인", "계획"]
        assert data["review"]["entries"][P[1]]["turns"] == []
        assert questions["원인"][0] == QUESTIONS["원인"]
        chip = dict(answer_chips("answerChips")["원인"])["사전 안내 지연"]
        after = send(client, P[1], "chat", chip)
    last_turn = after["review"]["entries"][P[1]]["turns"][-1]
    assert last_turn["action"] == "ASK"
    assert last_turn["reply"] == QUESTIONS["계획"]
