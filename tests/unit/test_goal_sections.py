"""메모를 목표별 구간과 원문 단위로 나누는지 확인합니다(#289). 예시는 모두 가상 사례입니다."""

import pytest

from review_chatbot.ai.goal_sections import goal_sections, unused_lines


def split(*lines):
    memo = goal_sections("\n".join(lines))
    assert memo is not None
    found = [(s.name, [u.quote for u in s.units], s.periods) for s in memo.sections]
    return found, memo.rest


def test_goal_lines_make_sections_with_numbered_sources():
    assert split(
        "가상 물안개 천문관 연간 실적",
        "목표: 대여 기한 준수율 개선",
        "- 반납 안내 시점을 바꿔 연체 [N]건을 줄임",
        "- 대여 기준표를 정비함",
        "목표: 전시 물품 구입비 절감",
        "- 신규 거래처를 확보해 단가를 낮춤",
    ) == (
        [
            (
                "대여 기한 준수율 개선",
                ["반납 안내 시점을 바꿔 연체 [N]건을 줄임", "대여 기준표를 정비함"],
                "연간",
            ),
            ("전시 물품 구입비 절감", ["신규 거래처를 확보해 단가를 낮춤"], "연간"),
        ],
        "",
    )


@pytest.mark.parametrize(
    "first, second",
    [
        ("성과 1. 가", "성과 2: 나"),
        ("[성과 1] 가", "[성과 2] 나"),
        ("목표 1. 가", "목표 2. 나"),
        ("[성과 1] 목표: 가", "성과 2. 목표: 나"),
    ],
)
def test_numbered_titles_start_a_section(first, second):
    assert split(first, "- 업무 1", second, "- 업무 2") == (
        [("가", ["업무 1"], ""), ("나", ["업무 2"], "")],
        "",
    )


@pytest.mark.parametrize(
    "lines, sections, rest",
    [
        pytest.param(
            ("성과 1", "목표: 가", "- 업무 1", "성과 2. 구입비", "- 목표: 나", "- 업무 2"),
            [("가", ["업무 1"], ""), ("나", ["업무 2"], "")],
            "",
            id="성과 제목 바로 아래의 목표 줄",
        ),
        pytest.param(
            ("성과 1", "- 업무 1", "성과 2", "- 업무 2"),
            [("", ["업무 1"], ""), ("", ["업무 2"], "")],
            "",
            id="이름 없는 성과",
        ),
        pytest.param(
            ("목표: 가", "- 업무 1", "목표: 나", "- 업무 2", "목표: 가", "- 업무 3"),
            [("가", ["업무 1", "업무 3"], ""), ("나", ["업무 2"], "")],
            "",
            id="같은 목표 합치기",
        ),
        pytest.param(
            ("- 업무 1", "  목표: 가", "- 업무 2", "  목표: 나", "- 업무 3", "  목표: 가"),
            [("가", ["업무 1", "업무 3"], ""), ("나", ["업무 2"], "")],
            "",
            id="업무 아래 들여 쓴 목표",
        ),
        pytest.param(
            ("올해 목표: 가", "- 업무 1"),
            [("가", ["업무 1"], "올해")],
            "",
            id="목표 줄의 기간",
        ),
        pytest.param(
            ("올해 목표:", "1. 목표: 가", "- 업무 1", "2. 목표: 나", "- 업무 2"),
            [("가", ["업무 1"], "올해"), ("나", ["업무 2"], "올해")],
            "",
            id="묶음 줄의 기간",
        ),
        pytest.param(
            (
                "가상 천문관 상반기 실적", "- 빈 상자 정리함", "목표: 가", "- 업무 1",
                "기타 업무", "- 문의 답변함",
            ),
            [("가", ["업무 1"], "상반기")],
            "가상 천문관 상반기 실적\n- 빈 상자 정리함\n- 문의 답변함",
            id="목표 위 업무와 목표 외 업무",
        ),
        pytest.param(
            ("가상 물안개 천문관", "2026년 상반기 실적", "목표: 가", "- 업무 1"),
            [("가", ["업무 1"], "2026년 상반기")],
            "",
            id="두 줄 머리말",
        ),
        pytest.param(
            ("목표: 가", "거래처 단가 비교표 정리", "공동 구매로 전환해 구입비 320만원 절감"),
            [("가", ["거래처 단가 비교표 정리", "공동 구매로 전환해 구입비 320만원 절감"], "")],
            "",
            id="머리말처럼 보이는 첫 줄",
        ),
        pytest.param(
            (
                "목표: 가", "- 안내문 정비", "  - 표지 교체", "  - 오타 3건 수정",
                "- 표지판 교체", "이어 적은 줄",
            ),
            [
                (
                    "가",
                    ["안내문 정비\n- 표지 교체\n- 오타 3건 수정", "표지판 교체\n이어 적은 줄"],
                    "",
                )
            ],
            "",
            id="세부 줄과 이어 적은 줄",
        ),
        pytest.param(
            ("목표: 가", "1분기", "- 안내문 정비함", "2분기", "- 표지판 교체함"),
            [("가", ["1분기 안내문 정비함", "2분기 표지판 교체함"], "")],
            "",
            id="기간만 적은 줄",
        ),
        pytest.param(
            ("목표: 가", "- 1분기", "  - 안내문 정비함", "  - 오타 수정함", "- 표지판 교체함"),
            [("가", ["1분기 안내문 정비함", "1분기 오타 수정함", "표지판 교체함"], "")],
            "",
            id="기간은 그 아래 업무에만 붙음",
        ),
        pytest.param(
            ("안녕하세요", "목표: 가", "- 업무 1"),
            [("가", ["업무 1"], "")],
            "",
            id="인사말은 업무가 아님",
        ),
        pytest.param(
            ("- 업무 1", "  세부 설명", "  목표: 가"),
            [("가", ["업무 1\n세부 설명"], "")],
            "",
            id="업무 아래 설명과 목표",
        ),
    ],
)
def test_sections(lines, sections, rest):
    assert split(*lines) == (sections, rest)


def test_goal_and_actual_under_a_work_stay_in_its_source():
    memo = goal_sections(
        "목표: 가\n- 별자리 교실 모집: 안내 문자를 보냄\n목표: 50명\n실적: 35명\n- 업무 2"
    )
    assert memo is not None and memo.rest == ""
    (section,) = memo.sections
    assert section.name == "가"
    assert [u.quote for u in section.units] == [
        "별자리 교실 모집: 안내 문자를 보냄\n목표: 50명\n실적: 35명",
        "업무 2",
    ]
    assert section.units[0].name == "별자리 교실 모집"


@pytest.mark.parametrize(
    "lines",
    [
        ("목표: 가", "목표: 나", "- 업무 1", "- 업무 2"),
        ("- 업무 1", "목표: 가", "- 업무 2", "목표: 나"),
        ("- 별자리 교실 모집: 안내 문자를 보냄", "목표: 50명", "실적: 35명"),
        ("- 별자리 교실 모집", "  - 목표: 50명", "  - 실적: 35명"),
        ("별자리 교실 모집 안내 문자를 보냄", "목표: 50명", "실적: 35명"),
        ("- 업무 1", "- 업무 2"),
        (
            "성과 1: 신청서 40건을 점검해 누락 3건을 찾음",
            "성과 2: 안내문 7부를 확인해 오타 2건을 찾음",
        ),
        ("", " "),
    ],
)
def test_memo_without_certain_goals_is_left_alone(lines):
    assert goal_sections("\n".join(lines)) is None


@pytest.mark.parametrize(
    "lines, quotes, unused",
    [
        (
            ("가상 천문관 실적", "안녕하세요", "- 안내문 정비함", "- 신규 거래처 4곳 확보"),
            ["안내문 정비함"],
            ["신규 거래처 4곳 확보"],
        ),
        (
            (
                "목표: 가", "성과 2. 나", "운영 업무", "- 안내문 정비함", "1분기",
                "목표 외 업무", "저녁 회식", "- 표지판 6곳 교체",
            ),
            ["안내문 정비함"],
            ["표지판 6곳 교체"],
        ),
        (("- 안내문 정비함", "- 표지 교체"), ["안내문 정비함 표지 교체"], []),
    ],
)
def test_unused_lines(lines, quotes, unused):
    assert unused_lines("\n".join(lines), quotes) == unused


@pytest.mark.parametrize("greeting", ["감사합니다", "안녕하세요.", "- 수고하셨습니다!"])
@pytest.mark.parametrize("bullet", ["", "- "])
def test_greeting_is_never_a_source(greeting, bullet):
    work = f"{bullet}안내문 정비함"
    assert split("목표: 가", work, greeting) == ([("가", ["안내문 정비함"], "")], "")
    assert split("목표: 가", work, "기타 업무", f"{bullet}문의 답변함", greeting) == (
        [("가", ["안내문 정비함"], "")],
        f"{bullet}문의 답변함",
    )
    assert unused_lines(f"{work}\n{greeting}", []) == ["안내문 정비함"]


@pytest.mark.parametrize(
    "line",
    [
        "상반기 문의 답변 정리",
        "재고 목록 정리",
        "상반기 안내문 개편",
        "상반기 전시 안내판 교체",
        # 아래는 제목인지 업무인지 정하기 어려워 업무로 봅니다.
        "상반기 우편 발송 업무",
        "상반기 판매 실적 정리",
        "전시 안내판 교체 상반기",
    ],
)
@pytest.mark.parametrize("above", [(), ("가상 천문관 연간 실적",)])
def test_work_above_the_goal_is_kept_without_bullets(line, above):
    lines = (*above, line, "목표: 가", "안내문 정비함")
    assert split(*lines)[1] == "\n".join([*above, line])
    assert line in unused_lines("\n".join(lines), ["안내문 정비함"])


@pytest.mark.parametrize(
    "line, periods",
    [
        ("하반기 업무 정리", "하반기"),
        ("가상 물안개 천문관 연간 실적", "연간"),
        ("2026년 연간 성과", "2026년 연간"),
        ("가상 천문관 2026년 상반기", "2026년 상반기"),
        ("상반기 업무 기록", "상반기"),
        ("상반기 실적 보고", "상반기"),
        ("상반기 주요 업무", "상반기"),
        ("연간 운영 성과", "연간"),
        ("상반기", "상반기"),
        ("가상 천문관 실적", ""),
    ],
)
def test_title_above_the_goal_is_a_header_without_bullets(line, periods):
    lines = (line, "목표: 가", "안내문 정비함")
    assert split(*lines) == ([("가", ["안내문 정비함"], periods)], "")
    assert unused_lines("\n".join(lines), ["안내문 정비함"]) == []
