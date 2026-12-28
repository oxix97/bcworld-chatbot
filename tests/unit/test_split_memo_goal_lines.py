"""붙여넣은 메모의 목표 줄과 ● 글머리표를 확인합니다(#260). 예시는 모두 가상 사례입니다."""

import pytest

from review_chatbot.ai.splitter import linked_goal, split_memo_text

GOAL = "가상 안내원 채용 100명"
WORK = "제가 가상 지원서 40건을 대조해 누락 3건을 찾음"


def cases(*lines, downward=False):
    return split_memo_text("\n".join(lines), downward=downward).cases


def goals(*lines):
    """업무마다 (업무 글, 연결 목표)를 돌려줍니다."""
    return [(case.source_quote.lstrip("- "), case.goal_name) for case in cases(*lines)]


@pytest.mark.parametrize(
    "line",
    [
        f"올해 목표: {GOAL}",
        f"[목표 A] {GOAL}",
        f"목표: {GOAL}",
        f"목표 1: {GOAL}",
        f"[2026년 목표]: {GOAL}",
        f"- 목표: {GOAL}",
        f"● [목표 A] {GOAL}",
    ],
)
@pytest.mark.parametrize("bullet", ["", "- "])
def test_goal_line_links_to_work_below(line, bullet):
    (case,) = cases(line, bullet + WORK)
    assert case.goal_name == GOAL
    assert case.source_quote == bullet + WORK
    plain = cases(bullet + WORK)[0]
    assert case == plain.model_copy(update={"goal_name": GOAL})


@pytest.mark.parametrize(
    "goal",
    [
        "가상 안내원 채용 100명 달성",
        "가상 안내문 10종 제작 완료",
        "가상 문의 30건을 20건으로 줄이기",
        "판매 실적 100건",
        "가상 별 관측 모임",
        "100명 채용",
        "1. 가상 안내원 채용 확대",
        "가상 문의 처리 기간 8일 → 5일",
        "가상 매출 500만 원",
        "가상 매출 3천만 원",
        "가상 안내원 채용을 확대한다. 연말까지 100명을 뽑는다",
        "2025년보다 가상 문의 20% 줄이기",
    ],
)
def test_goal_wording_is_not_read_as_work(goal):
    (case,) = cases(f"목표: {goal}", f"- {WORK}")
    assert case.goal_name == goal


@pytest.mark.parametrize("goal", ["별자리 교실 모집 목표: 50명", "채용 목표: 10~20명"])
def test_number_only_goal_keeps_what_it_counts(goal):
    (case,) = cases(goal, f"- {WORK}")
    assert case.goal_name == goal


def test_each_goal_line_applies_until_the_next_one():
    assert goals(
        "- 가상 명찰 정리함",
        "[목표 A] 채용 확대",
        "- 가상 지원서를 분류함",
        "- 가상 면접 일정을 조율함",
        "[목표 B] 안내 개선",
        "- 가상 안내문을 정비함",
    ) == [
        ("가상 명찰 정리함", ""),
        ("가상 지원서를 분류함", "채용 확대"),
        ("가상 면접 일정을 조율함", "채용 확대"),
        ("가상 안내문을 정비함", "안내 개선"),
    ]


def test_goal_line_written_under_a_work_belongs_to_it():
    assert goals(
        "- 가상 지원서를 분류함", "  목표: 채용 확대", "- 가상 안내문을 정비함"
    ) == [("가상 지원서를 분류함", "채용 확대"), ("가상 안내문을 정비함", "")]


def test_line_after_goal_is_not_joined_to_previous_work():
    assert goals(
        "- 가상 지원서를 분류함", "목표: 안내 개선", "가상 안내문을 정비함"
    ) == [("가상 지원서를 분류함", ""), ("가상 안내문을 정비함", "안내 개선")]


def test_work_sentence_after_goal_on_the_same_line_is_kept():
    (case,) = cases(f"올해 목표: {GOAL}. {WORK}")
    assert case.goal_name == GOAL
    assert case.source_quote == WORK


def test_memo_header_is_dropped_around_goal_line():
    header = "가상 천문관 하반기 업무 기록"
    goal = f"목표: {GOAL}"
    for lines in ((header, goal), (goal, header)):
        (case,) = cases(*lines, f"- {WORK}")
        assert (case.source_quote, case.goal_name) == (f"- {WORK}", GOAL)
    assert cases(header, goal) == []
    # 목표 줄 아래의 한 줄뿐인 업무는 머리말로 보고 지우지 않습니다.
    (case,) = cases(goal, "가상 안내문 목록 정리")
    assert case.source_quote == "가상 안내문 목록 정리"


def test_goal_only_memo_has_no_work():
    assert cases(f"올해 목표: {GOAL}", "[목표 B] 안내 개선") == []


def test_goal_name_is_cut_at_the_limit():
    (case,) = cases("목표: " + "가" * 101, f"- {WORK}")
    assert case.goal_name == "가" * 100


def test_label_only_goal_line_is_not_a_goal_name():
    (case,) = cases("[올해 목표]", f"- {WORK}")
    assert case.goal_name == ""


def test_indented_goal_with_its_own_work_does_not_go_to_the_work_above():
    assert goals("- 가상 명찰을 정리함", "  목표: 안내 개선. 제가 가상 안내문을 배포함")[0] == (
        "가상 명찰을 정리함",
        "",
    )


@pytest.mark.parametrize(
    "line,expected",
    [
        ("- 별자리 교실 모집: 모집 목표 50명 중 실제 35명만 신청해 미달함", ("50", "35", "명")),
        ("모집 목표 50명 중 실제 35명", ("50", "35", "명")),
        ("[목표 A] 별자리 교실 모집 목표 50명 중 실제 35명만 신청해 미달함", ("50", "35", "명")),
    ],
)
def test_goal_with_actual_on_one_line_stays_shortfall_work(line, expected):
    (case,) = cases(line)
    assert (case.goal, case.actual, case.unit) == expected
    assert case.goal_name == ""


@pytest.mark.parametrize(
    "line",
    [
        "모집 목표: 50명 중 실제 35명 신청",
        "모집 목표: 50명, 실적: 35명",
        "모집 목표: 가상 교실 신청이 적어 미달함",
        "모집 목표: 가상 안내문을 보완해 50명을 모집했습니다.",
        "모집 목표: 제가 가상 안내문을 보완함",
        # 끝맺음이 달라도 이미 한 일이면 업무로 남깁니다.
        "목표: 가상 회원 120명 모집함",
        "목표: 가상 응답 시간을 20% 줄임",
        "목표: 가상 누락 3건 찾음",
        "목표: 가상 접수 절차 개선됨",
        "목표: 가상 안내문을 새 양식으로 바꿈",
        "모집 목표: 가상 안내문을 보완해 50명을 모집했습니다!",
        "모집 목표: 가상 안내문을 보완해 50명을 모집했습니다 (3월)",
        "모집 목표: 가상 안내문을 보완했고 신청 120명 접수",
        "목표: 직접 가상 안내문 5종 배포",
        # 실적이 함께 있으면 업무로 남깁니다.
        "판매 목표: 100건 / 달성: 120건",
        "모집 목표: 50명, 35명만 신청",
        "모집 목표: 50명 중 35명 신청",
        "실적/목표: 35/50명",
        "목표: 가상 회원 100명 모집, 결과: 120명 모집",
        "목표: 가상 회원 100명 모집 (달성률 120%)",
        # '[목표 A]'를 업무 앞 꼬리표로 쓴 줄입니다.
        "[목표 A] 지원서 점검: 가상 지원서 40건 대조, 누락 3건 발견",
        "[목표 A] 가상 안내문 5종 배포함",
    ],
)
def test_goal_label_with_done_work_stays_a_work(line):
    (case,) = cases(line)
    assert case.source_quote == line
    assert case.goal_name == ""


@pytest.mark.parametrize("downward", [False, True])
@pytest.mark.parametrize(
    "body",
    [
        "망원경 반납 기록 점검: 제가 반납 기록을 대조해 누락 7건을 찾음",
        "가상 안내문을 정비함",
        "별자리 교실 모집 목표 50명 중 실제 35명만 신청해 미달함. 홍보 시작이 늦었음",
        "3건의 문의를 정리함",
    ],
)
def test_round_bullet_reads_like_dash(body, downward):
    lines = ("가상 천문관 업무 기록", "{}" + body, "{}가상 비품 위치를 정리함")
    dash, dot = (
        [
            case.model_copy(update={"source_quote": ""})
            for case in cases(*(line.format(mark) for line in lines), downward=downward)
        ]
        for mark in ("- ", "● ")
    )
    assert dash and dot == dash


def test_goal_and_actual_on_following_lines_stay_together():
    (case,) = cases("- 별자리 교실 모집", "  목표: 50명", "  실제 35명만 신청해 미달함")
    assert "목표: 50명" in case.source_quote and "35명" in case.source_quote
    assert case.goal_name == ""


@pytest.mark.parametrize("above", ["가상 천문관 하반기 업무 기록", "- 가상 명찰을 정리함"])
def test_goal_above_a_separate_shortfall_work_is_still_a_goal(above):
    work = "- 별자리 교실 모집 목표 50명 중 실제 35명만 신청해 미달함"
    case = cases(above, "목표: 안내 개선", work)[-1]
    assert (case.source_quote, case.goal_name) == (work, "안내 개선")


def test_bracketed_goal_with_amount_is_a_goal():
    (case,) = cases("[목표 A] 가상 안내원 채용: 100명", f"- {WORK}")
    assert case.goal_name == "가상 안내원 채용: 100명"


MEMO = """\
가상 천문관 하반기 업무 기록
올해 목표: 관람 안내 개선
- 반납 기록 점검: 제가 반납 기록을 대조함
  날짜가 빠진 기록 7건을 찾음
- 안내문 정비: 제가 안내문을 새로 작성함
[목표 B] 행사 운영
- 상자 보관: 제가 빈 상자를 정리함
- 별자리 교실: 제가 별자리 교실을 안내함
  목표: 교실 만족도 개선
"""


@pytest.mark.parametrize(
    ("quote", "goal"),
    [
        ("- 반납 기록 점검: 제가 반납 기록을 대조함", "관람 안내 개선"),
        ("반납 기록 점검: 제가 반납 기록을 대조함\n날짜가 빠진 기록 7건을 찾음", "관람 안내 개선"),
        ("제가 안내문을 새로 작성함", "관람 안내 개선"),
        ("- 상자 보관: 제가 빈 상자를 정리함", "행사 운영"),
        ("- 별자리 교실: 제가 별자리 교실을 안내함", "교실 만족도 개선"),
        # 목표가 다른 두 업무를 한 번에 옮긴 답은 어느 목표인지 정할 수 없습니다.
        ("제가 안내문을 새로 작성함\n- 상자 보관: 제가 빈 상자를 정리함", ""),
        ("메모에 없는 문장", ""),
    ],
)
def test_linked_goal_follows_the_goal_line(quote, goal):
    assert linked_goal(MEMO, quote) == goal


def test_linked_goal_is_empty_without_a_goal_line():
    assert linked_goal(f"가상 업무 기록\n- {WORK}", f"- {WORK}") == ""


def test_linked_goal_collapses_spaces_like_the_ai_goal():
    assert linked_goal(f"목표: 관람  안내 개선\n- {WORK}", f"- {WORK}") == "관람 안내 개선"


@pytest.mark.parametrize(
    ("lines", "goal"),
    [
        # 업무 아래 들여 쓴 목표와 다음 목표 줄은 이어 적은 목표가 아닙니다.
        (("- 가상 점검", "  목표: 교실 만족도 개선", "목표: 행사 운영", f"- {WORK}"), "행사 운영"),
        (("올해 목표:", "목표: 행사 운영", f"- {WORK}"), "행사 운영"),
        # '기타'로 시작해도 업무를 적은 줄은 제목이 아닙니다.
        (("목표: 행사 운영", "- 기타 문의 40건을 처리함", f"- {WORK}"), "행사 운영"),
        (("목표: 행사 운영", "- 기타 업무", f"- {WORK}"), ""),
        (("목표: 행사 운영", "그 외 업무 (지원)", f"- {WORK}"), ""),
        # 목표 외 제목 뒤에 새 목표 줄이 나오면 그 목표를 씁니다.
        (("기타 업무", "- 가상 점검", "목표: 행사 운영", f"- {WORK}"), "행사 운영"),
    ],
    ids=["indented", "header", "work-line", "bulleted-heading", "note", "next-goal"],
)
def test_linked_goal_only_when_it_is_certain(lines, goal):
    assert linked_goal("\n".join(lines), f"- {WORK}") == goal
