"""붙여넣은 한 일을 줄마다 나누고, 줄이 사라지지 않는지 봅니다. 사례는 모두 가상입니다(#306)."""

import random
import re

import pytest

from review_chatbot.ai.goal_sections import goal_key, work_parts
from review_chatbot.domain.models import LINE_TEXT_MAX, OFF_GOAL


def works(*lines, known=()):
    """(목표, 업무 줄) 목록입니다."""
    return [(p.goal, p.text) for p in work_parts("\n".join(lines), known) if p.is_work]


def left_out(*lines):
    return [p.text for p in work_parts("\n".join(lines)) if p.text and not p.is_work]


def test_reason_lines_join_the_line_above():
    parts = work_parts("- 점검표를 만들어 월 마감을 2.5시간에 끝냄\n원인: 전표 입력이 늦음\n- 창고 정리")
    assert [p.text for p in parts] == [
        "점검표를 만들어 월 마감을 2.5시간에 끝냄\n원인: 전표 입력이 늦음",
        "창고 정리",
    ]


@pytest.mark.parametrize("bullet", ["", "- "])
@pytest.mark.parametrize("reason", ["원인", "대응", "계획", "향후 계획"])
def test_reason_joins_whatever_the_result_was(bullet, reason):
    # 지금의 goal_sections는 목표에 못 미친 업무 뒤에서만 붙인다
    lines = (f"{bullet}신입 교육에 43명이 참여함", f"{bullet}{reason}: 홍보를 늘림")
    assert works(*lines) == [("", "\n".join((lines[0].removeprefix("- "), lines[1])))]
    # 붙일 줄이 없으면 그 줄이 업무다
    assert works("목표: 가", lines[1]) == [("가", lines[1].removeprefix("- "))]


def test_following_lines_join_as_before():
    assert works("- 안내문을 정비해", "문의가 줄었음", "- 창고를 정리함", "  - 목록을 대조함") == [
        ("", "안내문을 정비해\n문의가 줄었음"),
        ("", "창고를 정리함\n- 목록을 대조함"),
    ]
    assert works("안내문을 정비함", "창고를 정리함") == [("", "안내문을 정비함"), ("", "창고를 정리함")]


@pytest.mark.parametrize("mark", "①②⑳")
def test_circled_number_starts_a_new_line(mark):
    assert works("- 점검표를 만듦", f"{mark} 창고를 정리함", f"{mark}목록을 대조함") == [
        ("", "점검표를 만듦"), ("", "창고를 정리함"), ("", "목록을 대조함"),
    ]  # fmt: skip


def test_lines_belong_to_the_goal_above():
    assert works(
        "- 회의실을 정리함", "목표: 가", "- 업무 1", "[성과 2] 나", "- 업무 2", "- 업무 3",
        "목표: 가", "- 업무 4", "- 업무 5", "  목표: 다", "- 업무 6",
    ) == [
        ("", "회의실을 정리함"), ("가", "업무 1"), ("나", "업무 2"), ("나", "업무 3"),
        ("가", "업무 4"), ("다", "업무 5"), ("가", "업무 6"),
    ]  # fmt: skip
    # 목표 줄에 이어 적은 업무도 남는다
    assert works("목표: 교육 참여 늘리기. 자료를 새로 씀.") == [("교육 참여 늘리기", "자료를 새로 씀.")]


def test_goal_without_work_is_kept():
    parts = work_parts("목표: 가\n목표: 나\n- 업무 1")
    assert [(p.goal, p.text, p.is_work) for p in parts] == [("가", "", False), ("나", "업무 1", True)]


@pytest.mark.parametrize("lines", [
    ("목표: 가", "1분기", "목표: 나", "- 업무 1"),
    ("- 업무 1", "  목표: 가", "  목표: 나"),
])  # fmt: skip
def test_goal_is_kept_when_another_takes_its_lines(lines):
    assert {p.goal for p in work_parts("\n".join(lines))} >= {"가", "나"}


def test_long_goal_is_not_cut():
    name = " ".join(["가상 안내문"] * 30)
    assert works(f"목표: {name}", "- 업무 1") == [(name, "업무 1")]


@pytest.mark.parametrize("head", ["기타 업무", "- 목표 외 업무:", "그 밖의 일"])
def test_lines_under_other_works_have_no_goal(head):
    assert works("목표: 가", "- 업무 1", head, "- 업무 2") == [("가", "업무 1"), (OFF_GOAL, "업무 2")]
    assert left_out("목표: 가", "- 업무 1", head, "- 업무 2") == [head.removeprefix("- ")]


def test_other_category_without_goals_is_not_off_goal():
    # 목표를 적지 않은 메모의 '기타'는 업무 갈래일 수 있어 목표 외로 정하지 않는다
    assert works("- 업무 1", "기타", "- 업무 2") == [("", "업무 1"), ("", "업무 2")]


# 목록에 있는 목표


KNOWN = {goal_key("월 마감 단축"), goal_key("월 마감 시간 2시간 이하")}


@pytest.mark.parametrize("text", ["월 마감 시간 2시간 이하", " 월 마감  시간 2시간 이하. ", "목표: 월 마감 시간 2시간 이하"])
def test_goal_key_ignores_spaces_and_labels(text):
    assert goal_key(text) in KNOWN


def test_known_goal_is_not_read_as_a_result_of_the_work_above():
    lines = ("목표: 가", "- 업무 1", "목표: 월 마감 시간 2시간 이하", "실적: 2.5시간")
    assert works(*lines, known=KNOWN) == [
        ("가", "업무 1"), ("월 마감 시간 2시간 이하", "실적: 2.5시간"),
    ]  # fmt: skip


@pytest.mark.parametrize("head, bullet", [
    ("월 마감 단축", "- "), ("월 마감 단축:", ""), ("[월 마감 단축]", ""),
])  # fmt: skip
def test_known_goal_name_alone_is_a_heading(head, bullet):
    [(goal, text)] = works(head, f"{bullet}점검표를 만듦", known=KNOWN)
    assert (goal_key(goal), text) == ("월 마감 단축", "점검표를 만듦")


def test_known_goal_name_written_as_work_is_work():
    assert works("- 회의함", "- 월 마감 단축", "- 점검표를 만듦", known=KNOWN) == [
        ("", "회의함"), ("", "월 마감 단축"), ("", "점검표를 만듦"),
    ]  # fmt: skip


@pytest.mark.parametrize("lines", [
    ("- 별자리 교실 모집", "  목표: 50명", "  35명 모집"),
    ("- 별자리 교실 모집", "목표: 50명", "실적: 35명"),
    ("별자리 교실 모집", "목표: 50명", "실적: 35명"),
    ("별자리 교실 모집", "목표: 참여 50명", "실적: 35명"),
])  # fmt: skip
def test_target_written_under_a_work_stays_with_it(lines):
    quote = "\n".join(line.strip() for line in lines).removeprefix("- ")
    assert works("목표: 가", *lines) == [("가", quote)]


# 기간과 머리말


def test_period_heading_is_put_before_its_line():
    assert works("1분기", "안내문 정비", "- 2분기", "- 2분기 교육", "창고 정리") == [
        ("", "1분기 안내문 정비"), ("", "2분기 교육\n창고 정리"),
    ]  # fmt: skip
    assert left_out("1분기", "안내문 정비") == []


def test_period_applies_until_the_next_one():
    assert works("1분기", "목표: 가", "- 업무 1", "- 업무 2", "2분기", "목표: 나", "- 업무 3", "목표: 다", "- 업무 4") == [
        ("가", "1분기 업무 1"), ("가", "1분기 업무 2"), ("나", "2분기 업무 3"), ("다", "2분기 업무 4"),
    ]  # fmt: skip
    # 목표 아래에서 나눈 기간은 그 목표에만 적용한다
    assert works("목표: 가", "3월", "- 업무 1", "목표: 나", "- 업무 2") == [("가", "3월 업무 1"), ("나", "업무 2")]
    # 기간 아래 들여 쓴 줄까지만 적용한다
    assert works("- 3월", "  - 업무 1", "  - 업무 2", "- 업무 3") == [
        ("", "3월 업무 1"), ("", "3월 업무 2"), ("", "업무 3"),
    ]  # fmt: skip


def test_heading_periods_are_kept_apart():
    [head, first, second] = work_parts("가상 천문관 2026년 연간 실적\n- 안내문 정비함\n- 2026년 교육 운영함")
    assert (head.text, head.is_work) == ("가상 천문관 2026년 연간 실적", False)
    assert (first.periods, second.periods) == ("2026년 연간", "연간")
    # 연도는 다음 분기 소제목에도 이어진다
    parts = work_parts("2026년 1분기\n- 업무 1\n2분기\n- 업무 2")
    assert [(p.text, p.periods) for p in parts] == [("2026년 1분기 업무 1", ""), ("2분기 업무 2", "2026년")]
    [work] = work_parts("올해 목표: 가\n- 업무 1")
    assert (work.goal, work.periods) == ("가", "올해")


def test_greetings_and_headings_are_not_work():
    lines = ("안녕하세요", "주요 업무", "- 안내문 정비함", "감사합니다", "원인: 문의가 많았음")
    assert works(*lines) == [("", "안내문 정비함\n원인: 문의가 많았음")]
    assert left_out(*lines) == ["안녕하세요", "주요 업무", "감사합니다"]
    # 한 줄뿐인 글은 머리말로 보지 않는다
    assert works("창고 정리 실적") == [("", "창고 정리 실적")]


def test_broken_line_is_joined_and_not_a_heading():
    assert works("- 월 마감 시간을", "단축하는 방안 마련", "- 창고 정리") == [
        ("", "월 마감 시간을\n단축하는 방안 마련"), ("", "창고 정리"),
    ]  # fmt: skip


def test_joined_line_stays_short_enough():
    lines = ["- 회의 기록", *["가나다라마바사 " * 20] * 12]
    parts = work_parts("\n".join(lines))
    assert len(parts) > 1 and all(len(p.text) <= LINE_TEXT_MAX for p in parts)


def test_period_is_kept_apart_when_the_line_is_already_long():
    line = "가" * (LINE_TEXT_MAX - 2)
    [head, work] = work_parts(f"1분기\n- {line}")
    assert (head.text, work.text, work.periods) == ("1분기", line, "1분기")


# 사라지는 줄


LINES = (
    "가상 물안개 천문관 연간 실적", "안녕하세요.", "감사합니다", "", "   ", "\t- 표지판\t교체함", "① 창고를 정리함",
    "- 점검표를 만듦", "  - 세부 목록 대조함", "이어 적은 설명", "원인: 전표 입력이 늦음", "- 계획: 미리 받기",
    "목표: 월 마감 단축", "  목표: 신청서 점검", "목표: 50명", "모집 목표: 50명", "실적: 35명", "[성과 2] 안내 개선", "성과 1",
    "올해 목표:", "목표 1. 교육 참여 40명 이상", "1분기", "- 2분기", "3월 업무", "2026년 상반기 실적", "기타 업무",
    "- 목표 외 업무:", "점심 회식", "내일 할 일", "주요 업무", "○ 교육 운영", "2) 자료를 새로 씀", "목표: 자료 늘리기. 자료를 새로 씀.",
)  # fmt: skip
MARK = re.compile(r"^\s*(?:[-○①]\s*|\d\)\s+)?(?:(?:목표 1\.|\[성과 2\]|\S*\s?목표)\s*:?)?\s*")


def is_kept(line, kept):
    if re.sub(r"\W", "", line) in kept:
        return True
    # 목표 줄은 이름과 이어 쓴 업무가 따로 남는다
    return all(re.sub(r"\W", "", s) in kept for s in MARK.sub("", line).split(". "))


@pytest.mark.parametrize("seed", range(150))
def test_nothing_disappears(seed):
    lines = random.Random(seed).choices(LINES, k=9)
    kept = re.sub(r"\W", "", " ".join(f"{p.goal} {p.text}" for p in work_parts("\n".join(lines))))
    assert [line for line in lines if re.search(r"\w", line) and not is_kept(line, kept)] == []


def test_text_without_letters_has_no_parts():
    assert work_parts(" \n---\n") == []


# 업무가 아닌 기록(#319)


@pytest.mark.parametrize(
    "line",
    [
        "- 7/10 연차", "- 7월 10일 연차", "- 7/17 팀 회식", "- 오후 반차", "- 8/3~8/5 여름휴가",
        "- 7.10 연차 사용함", "• 병가", "- 7/10 휴가 다녀옴",
    ],
)  # fmt: skip
def test_day_off_and_dinner_are_not_work(line):
    [first, off] = work_parts(f"- 신청서 40건을 점검함\n{line}")
    assert (first.is_work, off.is_work) == (True, False)


def test_day_off_without_a_bullet_is_not_work():
    parts = work_parts("신청서 40건을 점검함\n7월 10일 연차\n안내문을 고침")
    assert [part.is_work for part in parts] == [True, False, True]


@pytest.mark.parametrize(
    "line",
    [
        "- 휴가 신청서 30건을 확인함", "- 연차 관리 양식을 새로 만듦", "- 팀 회식 장소 예약 절차를 정리함",
        "- 7/10 연차 촉진 안내문 발송", "- 휴가자 업무 3건을 대신 처리함",
    ],
)  # fmt: skip
def test_work_about_days_off_is_still_work(line):
    [_, work] = work_parts(f"- 신청서 40건을 점검함\n{line}")
    assert work.is_work
