"""#49 성과 초안 우측 패널·버튼 정리·문장별 구간 라벨·등급 안내 계약 검증.

웹에는 별도 테스트 러너가 없어 소스 문자열과 실제 API 응답으로 계약을 확인한다.
"""

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import C, P
from review_chatbot.policies import safety
from review_chatbot.policies.shortfall import SEGMENT_LABELS

URL = "/api/review"
ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web" / "src"
API_TS = (WEB / "api.ts").read_text(encoding="utf-8")
MAIN_TSX = (WEB / "main.tsx").read_text(encoding="utf-8")
REVISE_TSX = (WEB / "goal" / "ReviseBox.tsx").read_text(encoding="utf-8")
STYLE_CSS = (WEB / "style.css").read_text(encoding="utf-8")
GRADE_NOTE = "등급은 본인이 선택합니다. AI는 추천하지 않습니다."
SHF_TURNS = (
    "가상 하늘빛 우체국 안내 설명회 참석자 모집 목표가 40명이었는데 실제 참석자는 28명이었습니다.",
    "원인은 행사 일주일 전에만 공지를 올려 일정 조율이 어려웠던 점이었습니다.",
    "제가 참석 대상자에게 사전 안내를 재발송하고 미응답자에게 개별 연락을 했습니다.",
    "다음 분기에는 행사 3주 전부터 사전 신청 안내를 발송하겠습니다.",
)


def block(source: str, start: str, end: str) -> str:
    """start 이후 첫 end까지의 소스 구간을 반환한다."""
    head = source.index(start)
    return source[head : source.index(end, head)]


def send(client, key, op, text="", source=""):
    res = client.post(
        URL, json={"key": key, "op": op, "text": text, "source": source}
    )
    assert res.status_code == 200, res.text
    return res.json()


def aside_source() -> str:
    return MAIN_TSX[MAIN_TSX.index("<aside ref={sidebar}>") :]


def test_web_api_types_declare_draft_segments():
    labels = re.search(r"export type DraftSegmentLabel =([^;]+);", API_TS)
    assert labels is not None
    assert tuple(re.findall(r'"([^"]+)"', labels.group(1))) == SEGMENT_LABELS
    segment = block(API_TS, "export type DraftSegment = {", "};")
    assert "label: DraftSegmentLabel | null;" in segment
    assert "text: string;" in segment
    data = block(API_TS, "export type Data = {", "\n};")
    assert "draft_segments: Record<string, DraftSegment[] | null>;" in data

    preview = json.loads((WEB / "preview.json").read_text(encoding="utf-8"))
    initial = TestClient(app).get(URL).json()
    assert preview["draft_segments"] == initial["draft_segments"]


def test_draft_text_renders_server_labels_without_resplitting():
    draft_text = block(MAIN_TSX, "function DraftText", "function formatted")
    for phrase in (
        "segments.map",
        "segment.label &&",
        "segment.text",
        "data-label={segment.label}",
        'className="segmentLabel"',
        "item.body",
    ):
        assert phrase in draft_text, phrase
    # 화면에서 문장을 다시 나누거나 라벨을 문자열로 추측하지 않는다.
    assert ".split(" not in draft_text
    for label in SEGMENT_LABELS:
        assert f'"{label}"' not in draft_text, label
    for forbidden in ("rateInfo", "achievement_rates", ".rate"):
        assert forbidden not in draft_text, forbidden

    assert "const segments = data.draft_segments?.[key] ?? null;" in MAIN_TSX
    for selector in (
        ".draftSegments",
        ".segmentLabel",
        '.segmentLabel[data-label="목표·실적"]',
        '.segmentLabel[data-label="원인"]',
        '.segmentLabel[data-label="대응"]',
        '.segmentLabel[data-label="계획"]',
    ):
        assert selector in STYLE_CSS, selector


def test_draft_panel_moves_to_aside_with_three_column_layout():
    assert 'const drafting = mode === "chat" && Boolean(e.body);' in MAIN_TSX
    assert re.search(r'drafting\s*\?\s*"chat draft"\s*:\s*"chat"', MAIN_TSX)
    assert re.search(
        r"#layout\.draft\s*\{\s*grid-template-columns:\s*"
        r"240px minmax\(0, 520fr\) minmax\(0, 680fr\);",
        STYLE_CSS,
    )
    # 메뉴 접힘 규칙이 draft 열 너비보다 뒤에 있어야 접었을 때 2단이 된다.
    assert STYLE_CSS.index("#layout.draft {") < STYLE_CSS.index("#layout.closed {")

    aside = aside_source()
    main = MAIN_TSX[MAIN_TSX.index("<main>") : MAIN_TSX.index("<aside ref={sidebar}>")]
    assert "<DraftText item={e} segments={segments} />" in aside
    assert "<DraftText" not in main
    assert "<ReviewText item={e} />" not in MAIN_TSX
    assert "패널에서 확인하세요." in main
    # 기존 화면 계약(#42·#46·#47·#48) 유지
    assert "{!startScreen && (\n        <aside" in MAIN_TSX
    assert '<article className="evidenceChecklist">' in aside
    assert "<ShortfallAside" in aside
    # 성과별 역량 연결 카드는 역량 일괄 추천 화면(#50)으로 바뀌었다.
    assert "<CompetencyMatch" in main and 'className="links"' not in main
    assert "<AchievementCard" in main and "<ShortfallStepper" in main


def test_missing_content_is_told_under_the_draft_and_the_proposal():
    notice = block(REVISE_TSX, "function MissingItems", "\n}\n")
    assert "초안에 넣지 못한 내용 {items.length}건: {items.join(\", \")}" in " ".join(notice.split())
    # 운영 API가 아직 missing_items를 주지 않으면 보여 주지 않습니다.
    assert "if (!items?.length) return null;" in notice
    use = "<MissingItems items={data.missing_items?.[key]} />"
    panel = block(MAIN_TSX, '"draftPanel"', "</article>")
    assert panel.index("<DraftText") < panel.index(use) < panel.index("draftActions")
    request = block(REVISE_TSX, "function ReviseRequest", "\n}\n")
    assert request.index("AI 개선 제안") < request.index("<MissingItems items={missing} />")
    assert "missing={data.missing_items?.[key]}" in block(MAIN_TSX, "<ReviseRequest", "/>")
    # 확정은 막지 않습니다.
    assert "missing_items" not in panel.replace(use, "")


def test_goal_name_note_follows_the_kind_of_work():
    form = " ".join(block(MAIN_TSX, "function GoalContribution", "\n}\n").split())
    assert "연결 목표는 제목으로만 쓰고 본문에는 옮기지 않습니다." in form
    assert "연결 목표는 참고로만 쓰고 초안에 옮기지 않습니다." in form
    assert "기여는 초안 끝에 덧붙입니다. 가상 내용만 입력하세요." in form


def test_draft_panel_has_one_primary_and_secondary_actions_with_more_menu():
    panel = block(MAIN_TSX, '"draftPanel"', "</article>")
    primary, more = panel.split("<details", 1)
    assert primary.index("확정하고 다음으로") < primary.index("직접 수정")
    assert primary.index("직접 수정") < primary.index("AI에게 수정 요청")
    for text in (
        "수정 제안 검토",
        "현재 내용으로 완료",
        'act(e.quality === "PARTIAL" ? "accept" : "confirm")',
        'go(key, "edit")',
    ):
        assert text in primary, text
    assert 'act("revise"' not in panel
    assert "<summary>더보기</summary>" in more
    for text in ("코멘트 복사", "성과 전체 복사", "AI 피드백 받기"):
        assert text in more and text not in primary, text
    for text in ("확정하고 다음으로", "직접 수정", "AI에게 수정 요청"):
        assert text not in more, text
    assert 'className="primary"' not in more
    assert "AI 개선 요청" not in panel
    assert "문안 확정" not in MAIN_TSX


def test_grade_picker_shows_self_selection_note_without_recommendation():
    assert f'const GRADE_NOTE = "{GRADE_NOTE}";' in MAIN_TSX
    picker = block(MAIN_TSX, "const gradePicker = (", "</article>")
    for text in (
        'aria-label="등급"',
        'aria-describedby="grade-note"',
        'id="grade-note"',
        "{GRADE_NOTE}",
        "gradeLabel(key, code)",
    ):
        assert text in picker, text
    aside = aside_source()
    assert "{drafting && gradePicker}" in aside
    assert "{!drafting && gradePicker}" in aside
    assert "　본인 선택" not in MAIN_TSX
    for forbidden in ("추천 등급", "등급 추천", "예상 등급", "권장 등급", "등급 판정"):
        assert forbidden not in MAIN_TSX, forbidden
    # 역량 항목의 D는 화면에서만 '개선필요'로, 저장 코드는 D 그대로다.
    assert re.search(
        r'code === "D" && active\.includes\(area\)\s*\?\s*"개선필요"', MAIN_TSX
    )
    grades = json.loads((ROOT / "data" / "grades.json").read_text(encoding="utf-8"))
    assert grades["D"] == "미흡"
    assert ".gradeNote" in STYLE_CSS


def test_draft_segments_api_drives_labels_only_for_shortfall_drafts():
    normal = TestClient(app)
    examples = normal.get(URL).json()["examples"]
    for turn in examples[P[0]]:
        data = send(normal, P[0], "chat", turn)
    assert data["review"]["entries"][P[0]]["body"]
    # 일반 사례 초안은 라벨 없이 본문 그대로 보여 준다.
    assert data["draft_segments"][P[0]] is None

    shortfall = TestClient(app)
    shortfall.get(URL)
    for text in SHF_TURNS:
        data = send(shortfall, P[0], "chat", text)
    segments = data["draft_segments"][P[0]]
    assert [s["label"] for s in segments] == list(SEGMENT_LABELS)
    body = data["review"]["entries"][P[0]]["body"]
    assert " ".join(s["text"] for s in segments) == body
    assert all(data["draft_segments"][k] is None for k in C)

    data = send(shortfall, C[0], "grade", "D")
    assert data["review"]["entries"][C[0]]["grade"] == "D"
    bad = shortfall.post(
        URL, json={"key": C[0], "op": "grade", "text": "E", "source": ""}
    )
    assert bad.status_code == 400


def test_fixed_requests_pass_the_input_screen():
    table = block(REVISE_TSX, "const reviseOptions", "\n];")
    labels = re.findall(r'label:\s*"([^"]+)"', table)
    requests = re.findall(r'request:\s*"([^"]+)"', table)
    assert labels == ["간결하게", "문장 다듬기", "결과를 앞에"]
    assert len(requests) == len(labels)
    for request in requests:
        assert len(request) <= 200, request
        for downward in (False, True):
            assert tuple(safety.screen(request, downward=downward)) == (request, None, "")


def test_opening_the_edit_screen_does_not_ask_ai():
    assert MAIN_TSX.count('act("revise"') == 1
    assert 'act("revise"' in block(MAIN_TSX, "<ReviseRequest", "/>")
    card = block(MAIN_TSX, "const reviewCard", "const gradePicker")
    assert re.search(r'go\(k, "edit"\)\}>\s*AI 개선 요청\s*</button>', card)


def test_revise_request_copy():
    request = " ".join(block(REVISE_TSX, "function ReviseRequest", "\n}\n").split())
    for text in (
        "AI에게 수정 요청",
        "예) 두 문장으로 줄여 주세요",
        "수정 요청 직접 입력",
        "maxLength={200}",
        "제안 받기",
        "확인된 사실 안에서만 고칩니다. 새 내용은 더하지 않습니다.",
        "적용하지 않은 편집은 제안에 들어가지 않습니다.",
        "요청으로 고치고 있습니다…",
        "직접 입력",
        "기존 코멘트",
        "AI 개선 제안",
        "제안 적용",
        "제안 거절",
        "개선 제안 이유",
    ):
        assert text in request, text
    assert "추가로 제안할 표현이 없습니다" not in MAIN_TSX
    assert "적용하지 않은 편집은 사라집니다. 제안을 적용할까요?" in MAIN_TSX
    assert (
        "고칠 방향을 골라 AI 제안을 받거나, 문안을 직접 고친 뒤 '편집 적용'을 누르세요."
        in MAIN_TSX
    )


def test_typed_request_is_cleared_only_when_the_proposal_changes():
    request = " ".join(block(REVISE_TSX, "function ReviseRequest", "\n}\n").split())
    kept = "if (proposal === undefined || proposal === entry.proposal) return false;"
    assert request.index(kept) < request.index("setProposedBy(label)")
    assert 'if (await ask("직접 입력", text.trim())) setText("");' in request


def test_apply_button_looks_primary_on_the_proposal_card():
    # .actions button이 .primary의 색을 덮으므로 카드에서 다시 줍니다.
    rule = block(STYLE_CSS, ".suggest .primary {", "}")
    assert "background: #11172b;" in rule and "color: white;" in rule
    assert ".suggest .primary:hover:not(:disabled) {" in STYLE_CSS
