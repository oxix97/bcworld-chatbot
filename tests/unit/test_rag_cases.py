"""사람이 승인한 가상 사례만 쓰이는지 확인합니다(#233)."""

import json
from unicodedata import normalize

import pytest

from review_chatbot.rag.cases import CaseError, approved, fingerprint, load_cases

TEXT = "가상 공방의 접수 기록을 다시 살피고 빠진 항목을 채웠습니다."


def case(**changed):
    return {
        "id": "PS-SELF-M-01",
        "role": "팀원",
        "stage": "셀프 평가",
        "competency": "문제해결능력",
        "content": TEXT,
        "review": {"status": "미승인"},
        **changed,
    }


def seal(**changed):
    """사람이 승인할 때 적는 값입니다."""
    row = {k: v for k, v in case(**changed).items() if k != "review"}
    return fingerprint(**row)


def review(status="승인", **changed):
    return {
        "status": status,
        "reviewer": "사용자",
        "date": "2026-12-24",
        "sha256": seal() if status == "승인" else None,
        **changed,
    }


def load(tmp_path, *rows):
    file = tmp_path / "cases.jsonl"
    lines = [r if isinstance(r, str) else json.dumps(r, ensure_ascii=False) for r in rows]
    file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return load_cases(file)


def test_only_approved_cases_are_used(tmp_path):
    rows = [
        case(),
        case(id="PS-SELF-M-02", content=TEXT + " 둘", review=review("반려")),
        case(
            id="PS-SELF-M-03",
            content=TEXT + " 셋",
            review=review(sha256=seal(id="PS-SELF-M-03", content=TEXT + " 셋")),
        ),
    ]
    cases = load(tmp_path, *rows)
    assert len(cases) == 3
    assert [c.id for c in approved(cases)] == ["PS-SELF-M-03"]


@pytest.mark.parametrize(
    "changed",
    [
        {"role": "MEMBER"},
        {"stage": "하향 2차"},
        {"stage": "하향 1차"},
        {"competency": "없는 역량"},
        {"content": "  "},
        {"note": "모르는 칸"},
        {"id": "이름"},
        {"review": {}},
        {"review": {"status": "보류"}},
        {"review": {"status": "승인"}},
        {"review": review(reviewer="홍길동")},
        {"review": review(reviewer=None)},
        {"review": review(date=None)},
        {"review": review(date="언젠가")},
        {"review": review(date=0)},
        {"review": review(date="2999-01-01")},
        {"content": "..."},
        {"홍길동": "모르는 칸"},
        {"review": review(sha256=None)},
        {"review": review(sha256=seal(content="승인할 때의 다른 글"))},
        {"review": review("반려", reviewer=None)},
        {"review": review("미승인")},
    ],
)
def test_bad_case_stops_the_whole_file(tmp_path, changed):
    good = case(id="PS-SELF-M-09", content="다른 가상 사례입니다.")
    with pytest.raises(CaseError, match="2번째 줄") as caught:
        load(tmp_path, good, case(**changed))
    assert TEXT not in str(caught.value) and "홍길동" not in str(caught.value)


@pytest.mark.parametrize(
    "changed",
    [
        {"id": "PS-SELF-M-02"},
        {"competency": "Integrity"},
        {"role": "직책자"},
        {"role": "직책자", "stage": "하향 1차"},
        {"content": TEXT + " 고침"},
    ],
)
def test_change_after_approval_needs_a_new_review(tmp_path, changed):
    assert approved(load(tmp_path, case(review=review())))
    with pytest.raises(CaseError, match="1번째 줄의 내용: 승인한 뒤"):
        load(tmp_path, case(review=review(), **changed))


@pytest.mark.parametrize("line", ["", "{", "[]", '"글"', "null"])
def test_broken_line_is_refused(tmp_path, line):
    with pytest.raises(CaseError, match="1번째 줄"):
        load(tmp_path, line, case())


@pytest.mark.parametrize(
    "changed",
    [
        {"content": "다른 글입니다."},
        {"id": "PS-SELF-M-02"},
        {"id": "PS-SELF-M-02", "content": TEXT.replace(" ", "  ").replace(".", "!")},
        {"id": "PS-SELF-M-02", "content": normalize("NFD", TEXT)},
    ],
    ids=["같은 ID", "같은 본문", "띄어쓰기만 다름", "글자 조합만 다름"],
)
def test_duplicates_are_refused(tmp_path, changed):
    with pytest.raises(CaseError, match="2번째 줄.*겹칩니다"):
        load(tmp_path, case(), case(**changed))
