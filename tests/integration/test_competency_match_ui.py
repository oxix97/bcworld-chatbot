"""#50 성과 확정 후 역량 일괄 추천 화면(역량 × 경험 표) 계약 검증.

웹에는 별도 테스트 러너가 없어 web/src 소스 문자열과 실제 API 응답으로 계약을 확인한다.
375px 실제 화면 확인은 브라우저 러너가 없어 병합 전에 사람이 한다. 여기서는 표를 카드로 바꾸는
CSS 규칙과, 한 화면의 동작(link_all·new)만으로 활성 역량 전체를 연결할 수 있는지를 고정한다.
입력은 모두 이 파일에서 지은 가상 사례다.
"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import ALL_COMPETENCIES, GRADES, STAGES, C, P
from review_chatbot.services.review import RECOMMENDATION_STATUS

URL = "/api/review"
WEB = Path(__file__).resolve().parents[2] / "web" / "src"
API_TS = (WEB / "api.ts").read_text(encoding="utf-8")
MAIN_TSX = (WEB / "main.tsx").read_text(encoding="utf-8")
STYLE_CSS = (WEB / "style.css").read_text(encoding="utf-8")
# test_competency_link_all_api.py와 같은 가상 사례: 바로 가능 3, 질문 필요 1, 근거 없음 3.
CASES = (
    "가상 공방 재고표에 새 도구를 처음 적용하고 변경 사항을 참여자에게 공유해 정리 시간이 줄었습니다.",
    "가상 동아리 신청서의 반려 사유를 기한 안에 분류해 누락 신청서를 찾았습니다.",
)
GRADE_WORDS = re.compile("등급|grade|" + "|".join(GRADES.values()))


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace('{" "}', " "))


def block(source: str, start: str, end: str) -> str:
    head = source.index(start)
    return source[head : source.index(end, head)]


def component() -> str:
    return block(MAIN_TSX, "function CompetencyMatch(", "function App()")


def app_source() -> str:
    return MAIN_TSX[MAIN_TSX.index("function App()") :]


def send(client, key, op, text="", source=""):
    res = client.post(URL, json={"key": key, "op": op, "text": text, "source": source})
    assert res.status_code == 200, res.text
    return res.json()


def confirm_both(stage):
    client = TestClient(app)
    client.get(URL)
    if stage != STAGES[0]:
        send(client, P[0], "role", "직책자")
        send(client, P[0], "stage", stage)
    actor = "제가 " if stage == STAGES[0] else "피평가자가 "
    for p, case in zip(P, CASES, strict=True):
        send(client, p, "chat", actor + case)
        data = send(client, p, "confirm")
    return client, data


def open_recommendations(plan, entries):
    """main.tsx openRecommendations와 같은 규칙: 근거 없음이 아니고 아직 연결하지 않은 역량."""
    return [
        i["competency"]
        for i in plan["items"]
        if i["status"] != "none" and not entries[i["competency"]]["source"]
    ]


def test_web_types_declare_competency_recommendations():
    status = re.search(r"export type CompetencyStatus =([^;]+);", API_TS)
    assert status is not None
    assert re.findall(r'"([^"]+)"', status.group(1)) == list(RECOMMENDATION_STATUS)
    row = block(API_TS, "export type CompetencyRecommendation = {", "};")
    _, data = confirm_both(STAGES[0])
    item = data["competency_recommendations"]["items"][0]
    assert re.findall(r"^  (\w+):", row, re.MULTILINE) == list(item)
    plan = block(API_TS, "export type CompetencyRecommendations = {", "};")
    assert "items: CompetencyRecommendation[];" in plan
    assert "counts: Record<CompetencyStatus, number>;" in plan
    # 운영 API가 아직 응답에 넣지 않았을 수 있어 선택 필드로 둡니다(undefined).
    data_type = block(API_TS, "export type Data = {", "\n};")
    assert "competency_recommendations?: CompetencyRecommendations | null;" in data_type


def test_labels_and_link_all_key_match_server():
    labels = block(MAIN_TSX, "const MATCH_STATUS_LABELS", "};")
    assert dict(re.findall(r'(\w+): "([^"]+)"', labels)) == RECOMMENDATION_STATUS
    assert f'const ALL_COMPETENCIES = "{ALL_COMPETENCIES}";' in MAIN_TSX
    link_all = flat(block(app_source(), "async function linkAll(", "async function startNewExperience("))
    assert 'act("link_all", competencies.join("\\n"), "", ALL_COMPETENCIES)' in link_all


def test_per_performance_link_card_is_replaced_by_match_screen():
    app_text = app_source()
    assert "이 경험으로 역량 코멘트도 작성할까요?" not in MAIN_TSX
    assert 'className="links"' not in MAIN_TSX and "suggested" not in MAIN_TSX
    assert not re.search(r"^\.links\b", STYLE_CSS, re.MULTILINE)
    assert '| "match"' in block(MAIN_TSX, "export type AppMode =", ";")
    # 값이 없는 응답(undefined)도 null로 보고 화면을 열지 않습니다.
    assert "data.competency_recommendations ?? null" in app_text
    assert 'const matching = mode === "match" && plan !== null;' in app_text
    assert "<CompetencyMatch" in app_text and "matching && plan ? (" in app_text
    # 성과를 확정해 추천 연결이 남으면 표로 이동합니다.
    confirm = flat(block(app_text, 'else if (op === "confirm" || op === "accept") {', 'msg(k + " 확정을 완료했습니다.");'))
    assert "const nextPlan = d.competency_recommendations ?? null;" in confirm
    assert "openRecommendations(nextPlan, after).length > 0 ) openMatch();" in confirm
    # 표는 첫 역량을 기준 항목으로 열어 단계 표시가 '역량 정리'가 됩니다.
    assert 'function openMatch() { go(active[0], "match"); }' in flat(app_text)
    # 확정한 성과와 역량 화면에서 표로 돌아갈 수 있습니다.
    assert app_text.count("onClick={openMatch}") == 2
    assert app_text.count("역량 연결 추천 보기") >= 2


def test_match_component_uses_server_rows_without_fixed_count():
    source = component()
    text = flat(source)
    assert "plan.items.map((item) =>" in text and ".sort(" not in source
    assert "{MATCH_STATUS_LABELS[s]} <b>{plan.counts[s] ?? 0}</b>" in text
    assert "활성 역량 {plan.items.length}개" in text
    assert not re.search(r"\b7\b|일곱", source)
    for label in ("역량", "연결 경험과 근거", "상태"):
        assert f'<th scope="col">{label}</th>' in source
    for button in ("추천대로 역량 초안 만들기", "역량별로 직접 고르기", "새 경험 입력", "질문 답하기"):
        assert button in source, button
    # 근거 없음 행 옆에 바로 새 경험 입력을 둡니다.
    assert 'item.status === "none" ? ( <button type="button" disabled={locked} onClick={() => onNewExperience(k)} > 새 경험 입력' in text
    assert "item.partial &&" in text
    # 등급 추천·판정 표현은 넣지 않습니다.
    assert not GRADE_WORDS.search(source)
    assert not GRADE_WORDS.search(block(app_source(), "<strong>역량 연결 안내</strong>", ") : editing ? ("))


def test_match_component_follows_stage_label_rule():
    source = component()
    assert '{evaluateeLabel("본인 행동", downward)}' in flat(source)
    assert source.count("본인") == 1  # 위 치환 원본 한 곳뿐입니다.
    props = block(MAIN_TSX, "export type CompetencyMatchProps = {", "};")
    assert "downward: boolean;" in props
    assert "downward={downward}" in flat(block(app_source(), "<CompetencyMatch", "/>"))


def test_default_selection_excludes_rows_already_connected():
    helper = flat(block(MAIN_TSX, "const openRecommendations", "export type CompetencyMatchProps"))
    assert '(item) => item.status !== "none" && !entries[item.competency].source' in helper
    text = flat(component())
    assert "const recommended = openRecommendations(plan, entries);" in text
    assert "onClick={() => void submit(recommended)}" in text
    # 직접 고르기는 추천 선택에서 시작하고, 다른 경험으로 작성 중인 역량을 고르면 확인을 받습니다.
    assert "setPicked(recommended); setPicking(true);" in text
    assert "!plan.items.find((item) => item.competency === k)?.linked" in text and "confirm(" in text


def test_match_css_turns_table_into_cards_at_640px():
    assert re.search(r"#layout\.match \{\s*grid-template-columns: 240px minmax\(0, 1fr\) 280px;", STYLE_CSS)
    # 메뉴 접힘 규칙보다 앞이어야 접었을 때 열 수가 맞습니다.
    assert STYLE_CSS.index("#layout.match {") < STYLE_CSS.index("#layout.closed {")
    assert "#layout.match.closed {" in STYLE_CSS
    head = STYLE_CSS.index("/* #50 역량 일괄 추천 화면")
    mobile = STYLE_CSS[STYLE_CSS.index("@media (max-width: 640px) {", head) :]
    cards = block(mobile, ".matchTable,", "}")
    for part in (".matchTable tbody", ".matchTable tr", ".matchTable td", "display: block;", "width: 100%;", "min-width: 0;"):
        assert part in cards, part
    assert re.search(r"\.matchTable thead \{\s*display: none;", mobile)
    assert "content: attr(data-label);" in mobile
    assert re.search(r"\.matchActions \{\s*flex-direction: column;", mobile)
    assert re.search(r"\.matchTable \{[^}]*table-layout: fixed;", STYLE_CSS[head:])
    assert re.search(r"\.matchActions \{[^}]*flex-wrap: wrap;", STYLE_CSS[head:])
    # 카드로 바뀌는 셀은 data-label을 갖습니다.
    for label in ("연결 경험과 근거", "상태"):
        assert f'<td data-label="{label}">' in component()


@pytest.mark.parametrize("stage", STAGES)
def test_two_confirmed_performances_connect_every_competency_from_one_screen(stage):
    """완료 조건: 성과 2건 확정 후 표 한 화면의 동작만으로 활성 역량 전체(7개)의 연결을 끝낸다."""
    assert len(C) == 7
    client, data = confirm_both(stage)
    plan = data["competency_recommendations"]
    entries = data["review"]["entries"]
    assert [i["competency"] for i in plan["items"]] != C  # 상태별로 다시 정렬된 순서
    assert sorted(i["competency"] for i in plan["items"]) == sorted(C)
    chosen = open_recommendations(plan, entries)
    assert len(chosen) == plan["counts"]["ready"] + plan["counts"]["ask"] == 4
    # '추천대로 역량 초안 만들기' 한 번
    data = send(client, ALL_COMPETENCIES, "link_all", "\n".join(chosen))
    # 근거 없음 행마다 '새 경험 입력'
    for item in plan["items"]:
        if item["status"] == "none":
            data = send(client, item["competency"], "new")
    entries = data["review"]["entries"]
    assert all(entries[k]["source"] for k in C)
    performance_sources = {entries[p]["source"] for p in P}
    for item in plan["items"]:
        entry = entries[item["competency"]]
        if item["status"] == "none":
            assert entry["source"] not in performance_sources and entry["quality"] == "EMPTY"
        else:
            assert entry["source"] == entries[item["source"]]["source"]
            assert entry["turns"][-1]["action"] == ("ASK" if item["status"] == "ask" else "DRAFT")
        assert entry["grade"] is None
    after = data["competency_recommendations"]
    assert open_recommendations(after, entries) == []
    assert {i["competency"] for i in after["items"] if i["linked"]} == set(chosen)


def test_default_selection_keeps_competency_written_from_other_experience():
    """다른 경험으로 연결·확정한 역량은 기본 선택에서 빠져 '추천대로'를 눌러도 본문이 바뀌지 않는다."""
    client, data = confirm_both(STAGES[0])
    # 도전성은 성과 1 추천이지만 성과 2 경험으로 직접 연결해 확정합니다.
    send(client, "도전성", "link", "", P[1])
    send(client, "도전성", "chat", "새 도구를 처음 시도했습니다.")
    data = send(client, "도전성", "confirm")
    # 역량 답변으로 성과 2 근거가 바뀌면 성과 2를 다시 확정해야 표가 다시 계산됩니다.
    if data["review"]["entries"][P[1]]["status"] != "CONFIRMED":
        data = send(client, P[1], "confirm")
    before = data["review"]["entries"]["도전성"]
    assert before["status"] == "CONFIRMED" and before["body"]
    chosen = open_recommendations(data["competency_recommendations"], data["review"]["entries"])
    assert "도전성" not in chosen and chosen
    after = send(client, ALL_COMPETENCIES, "link_all", "\n".join(chosen))["review"]["entries"]["도전성"]
    assert after == before
