"""#52 최종 검토 진행 링·남은 항목 바로가기·체크리스트 3개 검증.

웹에는 별도 테스트 러너가 없어 web/src/main.tsx·style.css 소스 문자열과 실제 API 응답을 대조한다.
화면 규칙은 final_view가 흉내 내고, 흉내 내는 소스 문자열을 같은 파일에서 고정한다.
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
CHECKLIST = ["모든 항목 확정", "근거 없는 내용 없음", "등급 직접 선택"]
# (평가 단계, 작성 역할). 하향 단계는 직책자만 고를 수 있다.
COMBOS = [
    (STAGES[0], "팀원"),
    (STAGES[0], "직책자"),
    (STAGES[1], "직책자"),
    (STAGES[2], "직책자"),
]


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace('{" "}', " "))


def app_source() -> str:
    return flat(MAIN_TSX[MAIN_TSX.index("function App()") :])


def final_section() -> str:
    """최종 검토 본문(<section className="finalReview">)의 소스."""
    main = app_source()
    start = main.index('<section className="finalReview">')
    return main[start : main.index("</section>", start)]


def final_aside() -> str:
    """우측 최종 검토 패널(체크리스트)의 소스."""
    main = app_source()
    start = main.index("<strong>완료 조건 체크리스트</strong>")
    return main[start : main.index(") : editing ? (", start)]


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


def settled(entry: dict) -> bool:
    return entry["status"] == "CONFIRMED" and not entry["proposal"]


def final_view(entries: dict, downward: bool) -> dict:
    """main.tsx 최종 검토 규칙: 진행 수, 남은 항목(키 순서), 바로가기 대상, 체크리스트 값."""
    keys = list(entries)
    done, total = sum(settled(e) for e in entries.values()), len(entries)
    pending = [k for k in keys if not settled(entries[k])]
    written = [k for k in keys if entries[k]["body"]]
    unchecked = [k for k in written if not settled(entries[k])]
    graded = sum(bool(entries[k]["grade"]) for k in keys)
    return {
        "progress": (done, total),
        "pending": pending,
        "target": pending[0] if pending else None,
        "checklist": [
            "확인됨" if not pending else f"{total - done}개 남음",
            "작성 전" if not written else f"{len(unchecked)}개 확인 필요" if unchecked else "확인됨",
            f"{'평가자' if downward else '본인'} 선택 {graded}/{total}",
        ],
    }


def finish_target_51(entries: dict) -> str | None:
    """#51 종합평가 화면의 finishTarget 규칙: 성과·역량 중 CONFIRMED가 아닌 첫 항목."""
    return next((k for k in [*P, *C] if entries[k]["status"] != "CONFIRMED"), None)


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


def test_final_ring_reuses_review_progress():
    """진행 링 M/N은 #43 reviewProgress 값을 그대로 쓰고 항목 수를 따로 세지 않는다."""
    main = app_source()
    assert main.count("reviewProgress(entries)") == 1
    section = final_section()
    for text in (
        'className="ring" role="img" aria-label={progressLabel(progress)}',
        "pathLength={progress.total}",
        "strokeDasharray={`${progress.done} ${progress.total}`}",
        "<b> {progress.done}/{progress.total} </b>",
        "<b>{progressLabel(progress)}</b>",
    ):
        assert text in section, text
    for counted in ("keys.length", "Object.values(entries)", "active.length"):
        assert counted not in section, counted
    # 링 크기 외에 항목 수를 숫자로 고정하지 않는다.
    assert not re.search(r"\b10\b|\b(?:성과|역량)\s*\d+개", section)


def test_final_shortcut_goes_to_first_unsettled_item():
    """완료 조건: 미완료 항목 버튼이 해당 항목 작성 화면(go)으로 이동한다."""
    main = app_source()
    for text in (
        "const pending = keys.filter((k) => !settled(k));",
        "const finalTarget = pending[0];",
    ):
        assert text in main, text
    section = final_section()
    assert (
        '{finalTarget && ( <button className="primary" onClick={() => go(finalTarget)}>'
        " {finalTarget} 바로 마무리하기 <ArrowRight /> </button> )}"
    ) in section
    card = main[main.index("const reviewCard = (k: string, left: boolean) =>") :]
    card = card[: card.index("const gradePicker = (")]
    for text in (
        '<article key={k} className={left ? "pendingCard" : undefined}>',
        '{left && ( <button className="primary" onClick={() => go(k)}> 마무리하기 <ArrowRight /> </button> )}',
        "{!left && <button onClick={() => go(k)}>대화로 돌아가기</button>}",
        "{keys.indexOf(k) + 1}. {k}",
        '{item.proposal ? "수정 제안 검토 전" : status(item)}',
    ):
        assert text in card, text
    assert "맨 위 남은 항목의 '마무리하기'를 눌러 작성 화면으로 이동하세요." in main
    assert "해당 항목의 '대화로 돌아가기'에서 마무리하세요." not in MAIN_TSX


def test_pending_items_pinned_above_grouped_items():
    section = final_section()
    pinned = section.index(
        '{pending.length > 0 && ( <div className="group pendingGroup"> <h5>마무리할 항목</h5>'
        " {pending.map((k) => reviewCard(k, true))} </div> )}"
    )
    grouped = section.index("{finalGroups.map(({ label, list }) => {")
    assert pinned < grouped
    main = app_source()
    groups = main[main.index("const finalGroups = [") : main.index("];", main.index("const finalGroups = ["))]
    labels = [text or "종합평가" for text, _ in re.findall(r'label: (?:"([^"]+)"|(overall))', groups)]
    # 묶음 이름은 #43 메뉴 묶음과 같다.
    assert labels == ["성과 정리", "역량 정리", "종합평가"]
    for text in (
        "const rows = list.filter(settled);",
        "if (!rows.length) return null;",
        "const skills = list === active;",
        '{skills && <ChevronDown className="groupToggle" />}',
        (
            '<details key={label} className="group skillGroup" open> <summary>{heading}</summary>'
            " {rows.map((k) => reviewCard(k, false))} </details>"
        ),
    ):
        assert text in section, text
    assert "{keys.map((k, i) => {" not in section


def test_final_checklist_is_three_items_without_grade_judgement():
    main = app_source()
    block = main[main.index("const checklist = [") : main.index("const reviewCard =")]
    assert re.findall(r'label: "([^"]+)"', block) == CHECKLIST
    for text in (
        'value: complete ? "확인됨" : `${progress.total - progress.done}개 남음`',
        "const written = keys.filter((k) => entries[k].body);",
        "const unchecked = written.filter((k) => !settled(k));",
        'value: !written.length ? "작성 전" : unchecked.length ? `${unchecked.length}개 확인 필요` : "확인됨"',
        "const graded = keys.filter((k) => entries[k].grade).length;",
        'value: `${downward ? "평가자" : "본인"} 선택 ${graded}/${progress.total}`',
    ):
        assert text in main, text
    aside = final_aside()
    for text in (
        '<small className="checkScope"> {downward ? `피평가자 · ${questionStage}` : "본인 · 셀프 평가"} </small>',
        "{checklist.map(({ label, value }) => (",
        "총점 미산출 안내",
    ):
        assert text in aside, text
    for removed in (
        "평가 대상·유형 일치",
        "사용자 직접 검토 여부",
        "미확인 정보 포함 여부",
        "시연 역량 2개 작성 여부",
        "누락 표시 없음",
        'count + "/" + active.length',
    ):
        assert removed not in MAIN_TSX, removed
    # 시연 범위 문구는 그대로 둔다.
    assert "작성 완료는 이 화면의 검토 상태이며 실제 평가 제출이 아닙니다." in main
    for forbidden in ("추천 등급", "등급 추천", "예상 등급", "권장 등급", "등급 판정", "적정 등급"):
        assert forbidden not in final_section() + aside, forbidden


def test_final_card_shows_area_specific_d_label():
    """역량 D는 개선필요, 성과·종합 D는 미흡으로 표시하는 gradeLabel을 최종 검토 카드가 쓴다."""
    main = app_source()
    assert re.search(r'code === "D" && active\.includes\(area\)\s*\?\s*"개선필요"', main)
    card = main[main.index("const reviewCard = (k: string, left: boolean) =>") :]
    assert '<small className="right">등급 · {gradeLabel(k, item.grade)}</small>' in card


def test_final_review_mobile_rules_keep_ten_items_inside_375px():
    """완료 조건: 항목 10개에서 375px 레이아웃이 넘치지 않게 하는 CSS. 실제 화면은 브라우저로 따로 확인한다."""
    top = css_rule(".finalTop")
    assert "flex-wrap: wrap;" in top
    assert "min-width: 0;" in css_rule(".finalSummary")
    assert "max-width: 100%;" in css_rule(".finalTop .primary")
    ring = css_rule(".ring")
    for prop in ("flex: none;", "width: 56px;", "height: 56px;"):
        assert prop in ring, prop
    # 전역 svg 16px 규칙을 링 안에서 덮는다.
    assert "width: 100%;" in css_rule(".ring svg")
    assert "flex-wrap: wrap;" in css_rule(".actions")
    narrow = media_blocks("(max-width: 640px)")
    assert "flex: 1 1 100%;" in css_rule(".finalTop .primary", narrow)
    for selector in (".pendingCard", ".pendingCard .actions .primary", ".checkScope"):
        assert selector in STYLE_CSS, selector


@pytest.mark.parametrize(("stage", "role"), COMBOS)
def test_final_view_follows_api_state(stage, role):
    downward = stage != STAGES[0]
    with TestClient(app) as client:
        entries = start(client, stage, role)["review"]["entries"]
        view = final_view(entries, downward)
        assert list(entries) == [*P, *C, O]
        assert view["progress"] == (0, 10)
        assert view["target"] == P[0]
        grader = "평가자" if downward else "본인"
        assert view["checklist"] == ["10개 남음", "작성 전", f"{grader} 선택 0/10"]

        memo = paste_example("PASTE_DOWNWARD_DEMO_EXAMPLE" if downward else "PASTE_DEMO_EXAMPLE")
        send(client, P[0], "import", memo)
        send(client, P[0], "confirm")
        entries = send(client, P[0], "grade", "D")["review"]["entries"]
        view = final_view(entries, downward)
        assert view["progress"] == (1, 10)
        assert view["pending"] == [P[1], *C, O]
        # 바로가기 대상은 #51 종합평가 화면의 '○○ 마무리하기'와 같은 항목이다.
        assert view["target"] == P[1] == finish_target_51(entries)
        # 성과 2는 초안만 있고 확정 전이라 근거 확인이 필요하다.
        assert view["checklist"] == ["9개 남음", "1개 확인 필요", f"{grader} 선택 1/10"]


def test_confirmed_item_with_proposal_stays_pending():
    """확정 뒤 AI 수정 제안이 남은 항목은 진행 링 M에서 빠지고 맨 위 남은 항목으로 돌아온다."""
    with TestClient(app) as client:
        start(client, STAGES[0], "팀원")
        send(client, P[0], "import", paste_example("PASTE_DEMO_EXAMPLE"))
        send(client, P[0], "confirm")
        entries = send(client, P[0], "revise")["review"]["entries"]
        assert entries[P[0]]["status"] == "CONFIRMED" and entries[P[0]]["proposal"]
        view = final_view(entries, False)
        assert view["progress"] == (0, 10)
        assert view["target"] == P[0]
        assert view["checklist"][1] == "2개 확인 필요"
