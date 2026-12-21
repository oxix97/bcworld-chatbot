"""#64 하향 평가 단계 선택과 작성 화면 계약 검증.

웹에는 별도 테스트 러너가 없어 소스 문자열과 실제 API 응답으로 계약을 확인한다.
질문·초안 문구 자체는 #63 범위이므로 여기서는 화면 고정 문구와 상태 흐름만 본다.
"""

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
