"""충돌 안내, 목표 미달 체크리스트, 검색칸의 화면 코드를 확인합니다(#263)."""

import re
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web/src"
MAIN = re.sub(r"\s+", " ", (WEB / "main.tsx").read_text(encoding="utf-8"))
STYLE = (WEB / "style.css").read_text(encoding="utf-8")


def between(start, end):
    head = MAIN.index(start)
    return MAIN[head : MAIN.index(end, head)]


def test_top_hint_asks_to_fix_conflicting_count_before_confirming():
    hint = between("const hint = final", "// 최종 검토(#52)")
    fix = '"수치가 서로 맞지 않습니다. 아래 입력창에 맞는 값을 적어 먼저 정정하세요."'
    assert f": x?.conflict ? {fix} :" in hint
    # 대화는 대표 업무에만 적히므로, 묶은 다른 업무의 충돌은 대표로 바꾸라고 알립니다.
    lead = '"함께 묶은 업무에 서로 맞지 않는 수치가 있습니다. 그 업무를 대표로 바꿔 먼저 정정하세요."'
    assert f": e.extras?.some((id) => experiences[id]?.conflict) ? {lead} : ready ?" in hint
    # 충돌 안내가 확정하라는 안내보다 먼저 정해집니다.
    assert hint.index(fix) < hint.index("'확정하고 다음으로'를 누르세요. 고칠 점은 아래")


def test_empty_action_and_result_of_shortfall_are_optional_in_checklist():
    row = between("evidenceFields.map(({ field, label, optional })", "</li>")
    assert (
        # 역량은 목표 미달 경험을 연결해도 본인 행동이 있어야 합니다.
        '{optional || (isShortfall && !skill && (field === "action" || field === "result"))'
        ' ? "해당 시 입력" : x ? "추가 확인 필요" : "답변 대기 중"}'
    ) in row


def test_review_search_is_removed():
    for text in ("리뷰 검색", "검색 결과가 없습니다", 'className="search"', "<Search", " Search,"):
        assert text not in MAIN, text
    assert not re.search(r"\.search\b", STYLE)
    assert "{historyStatus(option)}" in MAIN
