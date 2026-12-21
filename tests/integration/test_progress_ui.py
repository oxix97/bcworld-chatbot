"""#43 5단계 진행 표시와 평가 항목 진행 문구 검증.

웹에는 별도 테스트 러너가 없어 web/src/main.tsx·style.css 소스 문자열과 실제 API 응답을 대조한다.
실제 375px 화면 확인은 병합 전에 브라우저로 따로 한다.
"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import STAGES, C, O, P

URL = "/api/review"
WEB = Path(__file__).resolve().parents[2] / "web" / "src"
MAIN_TSX = (WEB / "main.tsx").read_text(encoding="utf-8")
STYLE_CSS = (WEB / "style.css").read_text(encoding="utf-8")
STAGE_LABELS = ["경험 입력", "성과 정리", "역량 정리", "종합평가", "최종 검토"]
# (평가 단계, 작성 역할). 하향 단계는 직책자만 고를 수 있다.
COMBOS = [
    (STAGES[0], "팀원"),
    (STAGES[0], "직책자"),
    (STAGES[1], "직책자"),
    (STAGES[2], "직책자"),
]
# 모두 가상 사례입니다. 하향 단계는 피평가자 관찰 문체로 입력합니다.
FIRST_CASE = {
    True: "피평가자가 직접 가상 실습 자료의 반복 오류 원인을 분석해 확인 순서를 바꿔 오류가 줄었습니다.",
    False: "제가 직접 가상 실습 자료의 반복 오류 원인을 분석해 확인 순서를 바꿔 오류가 줄었습니다.",
}


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace('{" "}', " "))


def top_level(name: str) -> str:
    """main.tsx 최상위 선언 하나의 소스 구간."""
    head = re.search(
        rf"^(?:export )?(?:function|const|type) {re.escape(name)}\b", MAIN_TSX, re.MULTILINE
    )
    assert head is not None, name
    tail = re.compile(r"^(?:export )?(?:function|const|type) ", re.MULTILINE).search(
        MAIN_TSX, head.end()
    )
    return MAIN_TSX[head.start() : tail.start() if tail else len(MAIN_TSX)]


def app_source() -> str:
    return flat(MAIN_TSX[MAIN_TSX.index("function App()") :])


def css_rule(selector: str, css: str = STYLE_CSS) -> str:
    found = re.search(rf"(?:^|\n)\s*{re.escape(selector)} \{{([^}}]*)\}}", css)
    assert found is not None, selector
    return found.group(1)


def media_blocks(query: str) -> str:
    """같은 미디어 쿼리 블록을 모두 이어 붙인 본문."""
    bodies = []
    for head in re.finditer(rf"@media {re.escape(query)} \{{", STYLE_CSS):
        depth, i = 1, head.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(STYLE_CSS[i], 0)
            i += 1
        bodies.append(STYLE_CSS[head.end() : i - 1])
    assert bodies, query
    return "\n".join(bodies)


def label_templates() -> tuple[str, str]:
    """progressLabel의 (시작 전, 진행 중) 문구 템플릿."""
    found = re.findall(r"`([^`]+)`", top_level("progressLabel"))
    assert len(found) == 2, found
    return found[0], found[1]


def progress_label(done: int, total: int) -> str:
    """main.tsx progressLabel과 같은 규칙으로 문구를 만든다(템플릿은 소스에서 읽는다)."""
    before, during = label_templates()
    text = before if done == 0 else during
    return text.replace("${total}", str(total)).replace("${done}", str(done))


def progress(entries: dict) -> tuple[int, int]:
    """main.tsx reviewProgress와 같은 규칙: 확정했고 수정 제안이 없는 항목 수 / 전체 항목 수."""
    done = sum(e["status"] == "CONFIRMED" and not e["proposal"] for e in entries.values())
    return done, len(entries)


def stage_targets(entries: dict) -> list[str]:
    """main.tsx 단계 버튼 규칙: 단계 목록에서 첫 미완료 항목, 모두 끝났으면 첫 항목."""
    keys = list(entries)
    performances = [k for k in keys if k != O and k not in C]
    skills = [k for k in keys if k in C]

    def settled(k):
        return entries[k]["status"] == "CONFIRMED" and not entries[k]["proposal"]

    def entered(k):
        return bool(entries[k]["source"])

    lists = [(performances, entered), (performances, settled), (skills, settled), ([O], settled)]
    return [next((k for k in items if not done(k)), items[0]) for items, done in lists]


def send(client, key, op, text="", source=""):
    res = client.post(URL, json={"key": key, "op": op, "text": text, "source": source})
    assert res.status_code == 200, res.text
    return res.json()


def start(client, stage: str, role: str) -> dict:
    data = client.get(URL).json()
    if role != data["review"]["user"]["role"]:
        data = send(client, P[0], "role", role)
    if stage != data["stage"]:
        data = send(client, P[0], "stage", stage)
    assert data["stage"] == stage and data["review"]["user"]["role"] == role
    return data


def paste_example(name: str) -> str:
    found = re.search(rf"export const {name} = \[(.*?)\]\.join", MAIN_TSX, re.DOTALL)
    assert found is not None, name
    return "\n".join(re.findall(r'"([^"]*)"', found.group(1)))


def test_stages_are_five_in_order():
    main = app_source()
    stages = main[main.index("const stages = [") : main.index("];", main.index("const stages = ["))]
    # 종합평가 단계는 overall 상수("종합평가")를 그대로 쓴다.
    labels = [text or "종합평가" for text, _ in re.findall(r'label: (?:"([^"]+)"|(overall))', stages)]
    assert labels == STAGE_LABELS
    assert 'const overall = "종합평가";' in MAIN_TSX
    for removed in ("성과 작성", "역량 작성", "종합 작성", "전체 작성 현황", "성과평가", "역량평가"):
        assert removed not in MAIN_TSX, removed


def test_stage_rule_matches_source():
    """stage_targets가 흉내 내는 규칙이 main.tsx와 같은지 소스로 고정한다."""
    main = app_source()
    for text in (
        "const settled = (k: string) => isSettled(entries[k]);",
        "const entered = (k: string) => Boolean(entries[k].source);",
        '{ label: "경험 입력", list: performances, isDone: entered }',
        '{ label: "성과 정리", list: performances, isDone: settled }',
        '{ label: "역량 정리", list: active, isDone: settled }',
        "{ label: overall, list: [overall], isDone: settled }",
        '{ label: "최종 검토", list: [] as string[], isDone: settled }',
        "const reviewStage = stages.length - 1;",
        "const stage = final ? reviewStage : pasting || classifying || (performances.includes(key) && !entered(key)) ? 0 : stages.findIndex(({ list }, i) => i > 0 && list.includes(key));",
        "const target = list.find((k) => !isDone(k)) ?? list[0];",
        'i === reviewStage ? go(key, "final") : i === 0 && (pasting || classifying) ? undefined : go(target)',
        '<span className="stepLabel">{label}</span>',
    ):
        assert text in main, text
    # 단계 표시는 시작 화면(home)만 빼고 붙여넣기·분류 화면부터 보인다.
    assert '{!home && ( <div className="guide">' in main
    assert '{!startScreen && ( <div className="guide">' not in main
    # 고정 번호(i === 3)로 최종 검토를 고르지 않는다.
    assert "i === 3" not in main


def test_progress_is_computed_from_entry_keys():
    source = flat(top_level("reviewProgress"))
    assert "const items = Object.values(entries);" in source
    assert "return { done: items.filter(isSettled).length, total: items.length };" in source
    assert flat(top_level("isSettled")).strip().endswith(
        'item.status === "CONFIRMED" && !item.proposal;'
    )
    assert "export type ReviewProgress = { done: number; total: number };" in MAIN_TSX
    # 항목 수를 숫자로 고정하지 않는다('시작 전' 판정의 0만 쓴다).
    for name in ("reviewProgress", "progressLabel", "isSettled"):
        assert not re.search(r"\b(?!0\b)\d+\b", top_level(name).split("\n", 1)[1]), name
    assert label_templates() == (
        "작성할 평가 항목 ${total}개",
        "평가 항목 ${total}개 중 ${done}개 완료",
    )
    main = app_source()
    assert "const progress = reviewProgress(entries);" in main
    assert "<b>{progressLabel(progress)}</b>" in main
    assert "max={progress.total} value={progress.done} aria-label={progressLabel(progress)}" in main
    assert "`현재 세션에서 작성 중 · ${progressLabel(progress)}`" in main
    assert "${total}/${keys.length}" not in main


@pytest.mark.parametrize("total", [10, 6, 13])
def test_progress_label_follows_item_count(total):
    assert progress_label(0, total) == f"작성할 평가 항목 {total}개"
    assert progress_label(1, total) == f"평가 항목 {total}개 중 1개 완료"
    assert progress_label(total, total) == f"평가 항목 {total}개 중 {total}개 완료"


@pytest.mark.parametrize(("stage", "role"), COMBOS)
def test_paste_flow_progress_and_stage_targets(stage, role):
    downward = stage != STAGES[0]
    with TestClient(app) as client:
        entries = start(client, stage, role)["review"]["entries"]
        assert list(entries) == [*P, *C, O]
        assert progress_label(*progress(entries)) == f"작성할 평가 항목 {len(P) + len(C) + 1}개"
        assert stage_targets(entries) == [P[0], P[0], C[0], O]

        memo = paste_example("PASTE_DOWNWARD_DEMO_EXAMPLE" if downward else "PASTE_DEMO_EXAMPLE")
        entries = send(client, P[0], "import", memo)["review"]["entries"]
        # 붙여넣기로 두 성과 슬롯에 경험이 들어가 경험 입력은 끝나고 첫 항목으로 돌아간다.
        assert all(entries[p]["source"] for p in P)
        assert all(entries[p]["title"] for p in P)
        assert stage_targets(entries) == [P[0], P[0], C[0], O]

        entries = send(client, P[0], "confirm")["review"]["entries"]
        assert progress(entries) == (1, 10)
        assert progress_label(*progress(entries)) == "평가 항목 10개 중 1개 완료"
        assert stage_targets(entries)[1] == P[1]


@pytest.mark.parametrize(("stage", "role"), COMBOS)
def test_chat_flow_experience_stage_targets_empty_slot(stage, role):
    downward = stage != STAGES[0]
    with TestClient(app) as client:
        start(client, stage, role)
        entries = send(client, P[0], "chat", FIRST_CASE[downward])["review"]["entries"]
        # 대화로 시작하면 첫 답을 보낸 성과만 경험이 생긴다. 경험 입력 단계는 비어 있는 성과 2로 간다.
        assert entries[P[0]]["source"] and not entries[P[1]]["source"]
        assert stage_targets(entries)[0] == P[1]


def test_competency_group_collapses_and_lists_all_active():
    main = app_source()
    for text in (
        '{ label: "역량 정리", list: active }',
        "const skills = list === active;",
        '{skills && <ChevronDown className="groupToggle" />}',
        "{list.filter(settled).length}/{list.length}",
        '<details key={label} className="group skillGroup" open> <summary>{heading}</summary> {rows} </details>',
    ):
        assert text in main, text
    # 시연 제외 역량을 따로 숨기거나 표시하지 않는다.
    assert "criteria.inactive" not in MAIN_TSX
    assert "시연 제외" not in MAIN_TSX
    for selector in (".skillGroup > summary", ".skillGroup:not([open]) .groupToggle"):
        assert selector in STYLE_CSS, selector


def test_performance_row_shows_work_title_on_one_line():
    main = app_source()
    assert '"itemNote" + (performances.includes(k) ? " workTitle" : "")' in main
    assert "title={note}" in main
    rule = css_rule(".workTitle")
    for prop in ("white-space: nowrap;", "overflow: hidden;", "text-overflow: ellipsis;"):
        assert prop in rule, prop
    # 긴 제목이 1fr 칸을 밀어내지 않게 최소 폭을 0으로 둔다.
    assert "grid-template-columns: minmax(0, 1fr) auto;" in css_rule("nav .entry")
    assert "min-width: 0;" in css_rule("nav .entry > span")


def test_mobile_steps_wrap_instead_of_overflowing():
    """375px에서 단계 5개가 넘치지 않게 하는 규칙. 실제 화면 확인은 브라우저로 따로 한다."""
    assert "min-width: 0;" in css_rule(".steps li")
    narrow = media_blocks("(max-width: 640px)")
    rule = css_rule(".steps button", narrow)
    for prop in (
        "flex-direction: column;",
        "white-space: normal;",
        "word-break: keep-all;",
        "overflow-wrap: anywhere;",
        "font-size: 11px;",
    ):
        assert prop in rule, prop
    assert "padding: 8px 12px 10px;" in css_rule(".guide", narrow)
