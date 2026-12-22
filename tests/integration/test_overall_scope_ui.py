"""#51 종합평가 임시·완성 구분 표시(반영 항목 표, 임시 요약 배너, 주 버튼) 계약 검증.

웹에는 별도 테스트 러너가 없어 web/src 소스 문자열과 실제 API 응답(overall_scope)으로
화면 규칙이 기대는 상태를 확인한다. 사례는 모두 새로 지은 가상 문구다.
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
BANNER = "임시 요약입니다. 미반영 항목을 확정한 뒤 종합을 다시 만들면 모든 항목이 반영됩니다."
REBUILD = "종합 다시 만들기"
CONFIRM = "확정하고 다음으로"
# 단계별 입력 주체: 셀프는 본인, 하향은 피평가자 관찰 문체(가상 사례).
CASES = {
    "셀프 평가": {
        P[0]: "제가 직접 가상 실습 자료의 반복 오류 원인을 분석해 확인 순서를 바꿔 오류가 줄었습니다.",
        P[1]: "제가 직접 가상 비품 대장을 점검 기준과 대조해 누락 항목을 찾았습니다.",
        "new": "제가 직접 가상 자료실 서가 목록을 정리해 찾는 시간이 줄었습니다.",
    },
    "하향": {
        P[0]: "피평가자가 직접 가상 실습 자료의 반복 오류 원인을 분석해 확인 순서를 바꿔 오류가 줄었습니다.",
        P[1]: "피평가자가 직접 가상 비품 대장을 점검 기준과 대조해 누락 항목을 찾았습니다.",
        "new": "피평가자가 직접 가상 자료실 서가 목록을 정리해 찾는 시간이 줄었습니다.",
    },
}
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


def primary(data: dict) -> str:
    """main.tsx 종합평가 초안 패널 주 버튼 규칙(#51)을 응답 값으로 옮긴 것."""
    entries, scope = data["review"]["entries"], data["overall_scope"]
    o = entries[O]
    if o["status"] == "CONFIRMED" and not o["proposal"]:
        return "ready"
    if scope["partial"] or o["status"] == "NEEDS_REVIEW":
        unfinished = [k for k in [*P, *C] if entries[k]["status"] != "CONFIRMED"]
        return f"{unfinished[0]} 마무리하기" if unfinished else REBUILD
    return "현재 내용으로 완료" if o["quality"] == "PARTIAL" else CONFIRM


def test_web_api_types_declare_overall_scope():
    scope = block(API_TS, "export type OverallScope = {", "};")
    for line in ("items: string[];", "pending: string[];", "partial: boolean;"):
        assert line in scope, line
    data = block(API_TS, "export type Data = {", "\n};")
    assert "overall_scope: OverallScope | null;" in data


def test_overall_scope_table_lists_item_evidence_and_reflection():
    table = flat(block(MAIN_TSX, "function OverallScopeTable(", "\nfunction "))
    for text in (
        "<h5>반영 항목</h5>",
        '<table className="factTable">',
        '<th scope="col">항목</th>',
        '<th scope="col">요약에 쓴 근거</th>',
        '<th scope="col">반영 여부</th>',
        '{row.reflected ? row.evidence : "—"}',
        '{row.reflected ? "반영" : "미반영"}',
    ):
        assert text in table, text
    main = flat(app_source())
    for text in (
        "const scopeKeys = [...performances, ...active];",
        "reflected: scope.items.includes(k),",
        'entries[k].title || "제목 없는 사례"',
        'from ? `${from} 경험` : "새 사례"',
        "{drafting && key === overall && scope && ( <OverallScopeTable rows={scopeRows} /> )}",
    ):
        assert text in main, text


def test_banner_and_primary_button_follow_partial():
    """완료 조건: partial 값에 따라 배너와 주 버튼이 바뀐다."""
    main = flat(app_source())
    banner = (
        "{drafting && key === overall && scope?.partial && ( "
        f'<p className="amber" role="status"> {BANNER} </p> )}}'
    )
    assert banner in main
    for text in (
        'key === overall && Boolean(scope?.partial || e.status === "NEEDS_REVIEW");',
        "const finishTarget: string | undefined = overallOpen ? unfinished[0] : undefined;",
        "const rebuild = overallOpen && !finishTarget;",
    ):
        assert text in main, text
    panel = flat(block(MAIN_TSX, '"draftPanel"', "</article>"))
    primary_part = panel.split("<details", 1)[0]
    finish = primary_part.index("onClick={() => go(finishTarget)}")
    rebuild = primary_part.index(f"{REBUILD} <ArrowRight />")
    confirm = primary_part.index(CONFIRM)
    assert finish < rebuild < confirm < primary_part.index("직접 수정")
    assert "{finishTarget} 마무리하기 <ArrowRight />" in primary_part
    # 임시 요약에서도 현재 범위로 끝낼 수 있게 보조 버튼을 남긴다.
    assert '<button onClick={() => act("accept")}> 현재 내용으로 완료 </button>' in primary_part
    # 대화 열의 다시 만들기 버튼은 초안이 생기면 보조 버튼이 된다.
    assert 'className={e.body ? undefined : "primary"}' in main
    assert f'{{e.body ? "{REBUILD}" : "종합 생성"}}' in main
    for old in ("종합 다시 생성", "입력한 사례 범위의 임시 요약입니다.", "'종합 생성'을 다시 눌러"):
        assert old not in MAIN_TSX, old


def test_new_overall_copy_has_no_grade_or_self_words():
    table = block(MAIN_TSX, "function OverallScopeTable(", "\nfunction ")
    new_copy = [BANNER, table, "마무리하기", REBUILD]
    for text in new_copy:
        for word in ("본인", "등급", "추천", "판정"):
            assert word not in text, (word, text[:40])


@pytest.mark.parametrize("stage", STAGES)
def test_overall_primary_moves_from_finish_to_rebuild_to_confirm(stage):
    """임시 요약 → 미확정 첫 항목 마무리 → 모두 확정 뒤 다시 만들기 → 완성본 확정 순서."""
    cases = CASES["셀프 평가" if stage == STAGES[0] else "하향"]
    with TestClient(app) as client:
        client.get(URL)
        if stage != STAGES[0]:
            send(client, P[0], "role", "직책자")
            send(client, P[0], "stage", stage)
            if stage == "하향 2차":
                send(client, P[0], "reference", REFERENCE)
        for p, skill in zip(P, C[:2], strict=True):
            send(client, p, "chat", cases[p])
            send(client, p, "confirm")
            send(client, skill, "link", "", p)
            send(client, skill, "confirm")
        data = send(client, O, "overall")
        scope = data["overall_scope"]
        assert scope["partial"] is True
        assert scope["items"] == [*P, *C[:2]]
        assert primary(data) == f"{C[2]} 마무리하기"

        for i, skill in enumerate(C[2:]):
            send(client, skill, "new")
            send(client, skill, "chat", cases["new"])
            send(client, skill, "chat", ANSWERS[skill])
            data = send(client, skill, "confirm")
            assert data["review"]["entries"][O]["status"] == "NEEDS_REVIEW"
            # 다시 만들기 전까지 반영 범위와 partial은 이전 본문 기준으로 남는다.
            assert data["overall_scope"]["partial"] is True
            rest = C[3 + i :]
            assert primary(data) == (f"{rest[0]} 마무리하기" if rest else REBUILD)

        data = send(client, O, "overall")
        assert data["overall_scope"]["partial"] is False
        assert data["overall_scope"]["pending"] == []
        assert primary(data) == CONFIRM
        data = send(client, O, "confirm")
        assert all(e["status"] == "CONFIRMED" for e in data["review"]["entries"].values())
        assert all(e["grade"] is None for e in data["review"]["entries"].values())
