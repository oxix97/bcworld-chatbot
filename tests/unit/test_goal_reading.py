"""목표 글을 칸으로 읽고, 복사한 글을 그대로 되읽는지 봅니다. 사례는 모두 가상입니다(#306)."""

import pytest
from pydantic import ValidationError

from review_chatbot.ai.goal_reading import (
    checked_goal,
    copied_text,
    goal_lines,
    goal_text,
    parse_copied,
    read_goal,
)
from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.schemas import GoalDraft
from review_chatbot.domain.models import Goal

CASES = [
    ("월 마감 처리 시간 3시간에서 2시간으로 단축", "2", "시간", "이하", True, "도달할 값"),
    ("신입 교육 참여 40명 이상", "40", "명", "이상", False, "도달할 값"),
    ("문의 답변 5일 이내", "5", "일", "이하", False, "도달할 값"),
    ("서류 검토 3영업일 이내", "3", "영업일", "이하", False, "도달할 값"),
    ("재고 보관 4로트 미만", "4", "로트", "미만", False, "도달할 값"),
    ("전표 누락 0건", "0", "건", "이하", True, "도달할 값"),
    ("신입 교육 참여 40명", "40", "명", "이상", True, "도달할 값"),
    ("비용 20% 절감", "20", "%", "이상", True, "줄인 양"),
    ("재방문율 10%p 높이기", "10", "%p", "이상", True, "늘린 양"),
    ("고객 응대 품질 높이기", "", "", "이상", False, "도달할 값"),
]
KEPT = {"name", "baseline", "target", "unit", "direction", "kind", "due", "guessed"}


def kept(goals):
    return [g.model_dump(include=KEPT) for g in goals]


def draft(**cells):
    empty = dict.fromkeys(
        ("name", "baseline", "target", "unit", "quote", "direction", "kind", "due"), ""
    )
    return GoalDraft(number=1, **{**empty, **cells})


def cells(goal):
    return goal.target, goal.unit, goal.direction, goal.guessed, goal.kind


# 목표 한 줄


def test_new_goal_gets_an_id():
    first, second = Goal(id="", name="가"), Goal(name="가")
    assert first.id and second.id and first.id != second.id
    assert Goal(id="g1", name="가").id == "g1"


@pytest.mark.parametrize("too_long", [{"text": "가" * 201, "name": "가"}, {"name": "가" * 101}])
def test_goal_has_length_limits(too_long):
    with pytest.raises(ValidationError):
        Goal(**too_long)


# 규칙으로 읽기


@pytest.mark.parametrize("line, target, unit, direction, guessed, kind", CASES)
def test_read_goal(line, target, unit, direction, guessed, kind):
    g = read_goal(line)
    assert cells(g) == (target, unit, direction, guessed, kind)
    assert g.name == g.text == line


def test_baseline_and_due_are_read():
    g = read_goal("월 마감 처리 시간 3시간에서 2시간으로 단축, 12월까지")
    assert (g.baseline, g.due) == ("3", "12월")


@pytest.mark.parametrize("line, expected", [
    # 적은 방향은 짐작하지 않는다
    ("오류율 3% 미만", ("3", "%", "미만", False, "도달할 값")),
    ("신규 고객 30곳 초과", ("30", "곳", "초과", False, "도달할 값")),
    ("처리 시간 3시간에서 2시간 이하로 단축", ("2", "시간", "이하", False, "도달할 값")),
    ("비용 20% 이상 절감", ("20", "%", "이상", False, "줄인 양")),
    # '으로'와 '까지'는 도달할 값이다
    ("처리 시간 2시간으로 단축", ("2", "시간", "이하", True, "도달할 값")),
    ("처리 시간 2시간까지 단축", ("2", "시간", "이하", True, "도달할 값")),
    ("만족도 70점에서 80점으로 높이기", ("80", "점", "이상", True, "도달할 값")),
    ("처리 시간 1시간 단축", ("1", "시간", "이상", True, "줄인 양")),
    ("재고를 20% 줄인다", ("20", "%", "이상", True, "줄인 양")),
    ("재방문율을 5% 늘린다", ("5", "%", "이상", True, "늘린 양")),
    # 낱말이 수치 앞에 있으면 바꿀 양으로 보지 않는다
    ("신입 교육 참여 늘리기 40명 이상", ("40", "명", "이상", False, "도달할 값")),
])  # fmt: skip
def test_direction_and_kind(line, expected):
    assert cells(read_goal(line)) == expected


@pytest.mark.parametrize("line, target, unit", [
    ("매출 30억원 달성", "30", "억원"), ("소모품비 5만 원 이하", "5", "만원"),
    ("점검 1,200건 이상", "1,200", "건"), ("매출 1억 2천만원 이상", "120,000,000", "원"),
    # '달성'의 '달'은 개월이 아니다
    ("매출 30억 달성", "30", "억"), ("만족도 90 달성", "90", ""), ("수습 교육 3달 이내", "3", "달"),
])  # fmt: skip
def test_target_is_kept_as_written(line, target, unit):
    g = read_goal(line)
    assert (g.target, g.unit) == (target, unit)


@pytest.mark.parametrize("line", ["상반기 12건, 하반기 20건 점검", "3시간에서 90분으로 단축"])
def test_unclear_target_is_left_empty(line):
    g = read_goal(line)
    # 수치가 있는데 못 읽었으므로 확인받는다
    assert (g.baseline, g.target, g.unit, g.guessed) == ("", "", "", True)


@pytest.mark.parametrize("line", ["미수금 0원", "미수금 0원 달성", "미수금 잔액 0원으로"])
def test_zero_is_never_a_floor(line):
    # '0원 이상'이면 실적이 몇이든 이룬 것이 된다. AI가 이상이라고 답해도 같다
    assert cells(read_goal(line)) == ("0", "원", "이하", True, "도달할 값")
    answered = checked_goal(
        draft(target="0", unit="원", quote="0원", direction="이상", kind="늘린 양"), line
    )
    assert answered.direction == "이하" and answered.guessed


def test_written_direction_of_zero_is_kept():
    assert cells(read_goal("미수금 0원 초과")) == ("0", "원", "초과", False, "도달할 값")


@pytest.mark.parametrize("line, target, unit", [
    ("3일 이내 답변율 95%", "3", "일"), ("신입 5명 대상 교육 40시간 이상", "40", "시간"),
])  # fmt: skip
def test_another_number_in_the_line_is_asked_again(line, target, unit):
    g = read_goal(line)
    assert (g.target, g.unit, g.guessed) == (target, unit, True)
    assert checked_goal(draft(target=target, unit=unit, quote=target + unit), line).guessed


def test_baseline_and_due_are_not_other_numbers():
    line = "처리 시간 3시간에서 2시간 이하로 단축, 12월 31일까지"
    assert not read_goal(line).guessed
    answered = draft(baseline="3", target="2", unit="시간", quote="2시간 이하")
    assert not checked_goal(answered, line).guessed


def test_target_is_the_number_with_a_direction_or_a_goal_word():
    assert read_goal("신입 5명 대상 교육 40시간 이상").target == "40"
    assert read_goal("신입 5명 대상 교육 목표 40시간").target == "40"


def test_baseline_of_another_scale_is_left_empty():
    g = read_goal("예산 5천만원에서 1억원으로 증액")
    assert (g.baseline, g.target, g.unit, g.direction) == ("", "1", "억원", "이상")
    # 방향을 적었어도 기준값을 비웠으면 확인받는다
    assert read_goal("예산 5천만원에서 1억원 이하로 조정").guessed


@pytest.mark.parametrize("line, due, target", [
    ("12월 31일까지 신입 교육 40명 이상", "12월 31일", "40"), ("보고서 3건 하반기까지 작성", "하반기", "3"),
    ("2027년 3월 말까지 점검표 5건", "2027년 3월 말", "5"), ("점검표 5건 12/31까지", "12월 31일", "5"),
    ("3월 점검 5건", "", "5"),
])  # fmt: skip
def test_due_is_not_a_target(line, due, target):
    g = read_goal(line)
    assert (g.due, g.target) == (due, target)


def test_long_line_keeps_its_text():
    line = "가" * 150
    g = read_goal(line)
    assert (len(g.name), g.text) == (100, line)


# 붙여넣은 글을 줄로 나누기


def test_pasted_table_keeps_every_goal():
    assert goal_lines("1)\t신입 교육 참여 40명 이상\n\n② 전표 누락 0건\n- 목표: 비용 20% 절감") == [
        "신입 교육 참여 40명 이상", "전표 누락 0건", "비용 20% 절감"]


@pytest.mark.parametrize("line, expected", [
    ("1\t신입 교육\t40명 이상", "신입 교육 40명 이상"), ("(3) 신입 교육", "신입 교육"),
    ("• 목표 2. 신입 교육", "신입 교육"), ("[목표 1] 신입 교육", "신입 교육"), ("1.신입 교육", "신입 교육"),
    ("1)40명 교육", "40명 교육"), ("목표 1)40명 교육", "40명 교육"),
    # 수치와 뜻이 있는 이름표는 떼지 않는다
    ("1.5시간 이내 답변", "1.5시간 이내 답변"), ("40명 교육", "40명 교육"),
    ("목표 20% 절감", "목표 20% 절감"), ("매출 목표: 30억 이상", "매출 목표: 30억 이상"),
])  # fmt: skip
def test_only_marks_are_removed(line, expected):
    assert goal_lines(line) == [expected]


def test_lines_without_a_goal_are_dropped():
    assert goal_lines("[성과 목표]\n---\n목표:\n1.\n신입 교육") == ["신입 교육"]


def test_too_long_line_is_refused():
    with pytest.raises(ValueError, match="200자"):
        goal_lines("가" * 201)


# AI의 답 확인하기


def test_ai_cannot_add_what_the_line_does_not_say():
    d = draft(name="교육 만족도 개선", baseline="30", target="45", unit="명", quote="45명 이상",
              direction="이상", kind="도달할 값", due="6월")  # fmt: skip
    g = checked_goal(d, "신입 교육 참여 40명 이상")
    assert (g.name, g.baseline, g.target, g.due) == ("신입 교육 참여 40명 이상", "", "", "")
    # 비운 것은 말없이 버리지 않고 확인받는다
    assert (g.unit, g.guessed) == ("", True)


def test_ai_cells_from_the_line_are_kept():
    line = "월 마감 처리 시간 3시간에서 2시간으로 단축, 12월까지"
    g = checked_goal(
        draft(name="월 마감 처리 시간 단축", baseline="3", target="2", unit="시간", quote="2시간으로", due="12월"),
        line,
    )
    assert (g.text, g.name) == (line, "월 마감 처리 시간 단축")
    assert (g.baseline, g.due, *cells(g)) == ("3", "12월", "2", "시간", "이하", True, "도달할 값")


@pytest.mark.parametrize("target, unit", [("95", "일"), ("9", "%"), ("95", "건")])
def test_number_with_another_unit_is_asked_again(target, unit):
    g = checked_goal(draft(target=target, unit=unit, quote="95% 이상"), "3일 이내 답변율 95% 이상")
    assert (g.target, g.unit, g.direction, g.guessed) == (target, unit, "이상", True)


@pytest.mark.parametrize("target, unit", [("30", "억원"), ("30억", "원"), ("3000000000", "원")])
def test_ai_number_is_written_as_in_the_line(target, unit):
    g = checked_goal(draft(target=target, unit=unit, quote="30억원 이상"), "매출 30억원 이상")
    assert (g.target, g.unit, g.direction, g.guessed) == ("30", "억원", "이상", False)


@pytest.mark.parametrize("name", ["신입 교육 4", "신입 교육 만족도", "신입 교육 참여 늘리기", "", " "])
def test_ai_name_uses_only_words_of_the_line(name):
    line = "신입 교육 참여 40명 이상"
    assert checked_goal(draft(name=name), line).name == line


def test_ai_due_must_be_the_whole_date():
    line = "점검표 5건 12월까지"
    assert checked_goal(draft(due="2월"), line).due == ""
    assert checked_goal(draft(due="12월"), line).due == "12월"


@pytest.mark.parametrize("line, target, unit, written, answered", [
    ("야근 시간 월 10시간 초과 금지", "10", "시간", "초과", "이하"), ("면접 일정 조율 5일 이상 걸리지 않기", "5", "일", "이상", "미만"),
    ("신입 교육 참여 40명 이상", "40", "명", "이상", "이하"),
])  # fmt: skip
def test_other_direction_of_the_ai_is_shown_and_asked(line, target, unit, written, answered):
    """원문의 낱말과 AI의 답이 다르면 AI가 뜻으로 읽은 방향을 보여 주고 묻는다."""
    read = {"target": target, "unit": unit, "quote": f"{target}{unit} {written}"}
    assert cells(checked_goal(draft(**read, direction=answered), line))[2:4] == (answered, True)
    # AI가 방향을 비웠거나 정해진 네 가지가 아니면 원문의 낱말을 쓴다
    for nothing in ("", "최대"):
        assert checked_goal(draft(**read, direction=nothing), line).direction == written


def test_same_or_missing_direction_is_not_asked():
    line, read = "신입 교육 참여 40명 이상", {"target": "40", "unit": "명", "quote": "40명 이상"}
    for answered in ("이상", ""):
        assert cells(checked_goal(draft(**read, direction=answered), line))[2:4] == ("이상", False)


def test_direction_only_the_ai_read_is_asked_again():
    line = "문의 답변 최대 2시간"
    answered = {"target": "2", "unit": "시간", "quote": "최대 2시간"}
    assert cells(checked_goal(draft(**answered, direction="이하"), line))[2:4] == ("이하", True)
    # 정해진 네 가지가 아니면 앱이 짐작한다
    assert cells(checked_goal(draft(**answered, direction="최대"), line))[2:4] == ("이상", True)


def test_ai_kind_is_used_only_for_an_amount_of_change():
    amount = checked_goal(
        draft(target="20", unit="%", quote="20%", direction="이하", kind="줄인 양"), "비용 절감 20%"
    )
    assert cells(amount) == ("20", "%", "이상", True, "줄인 양")
    # 이하로 적었거나 '으로'가 붙었거나 기준값이 있으면 도달할 값이다
    for line, baseline in [
        ("처리 시간 단축 2시간 이하", ""), ("처리 시간 2시간으로 단축", ""), ("처리 시간 3시간에서 2시간 단축", "3"),
    ]:  # fmt: skip
        g = checked_goal(
            draft(baseline=baseline, target="2", unit="시간", quote="2시간", kind="줄인 양"), line
        )
        assert (g.kind, g.direction) == ("도달할 값", "이하")


def test_mock_reads_goals_with_the_rules():
    lines = [case[0] for case in CASES]
    assert kept(MockAIClient().read_goals(lines)) == kept(map(read_goal, lines))


# 목표 글과 되읽기


@pytest.mark.parametrize("line, expected", [
    ("처리 시간 3시간에서 2시간으로 단축", "2시간 이하 (기준 3시간)"), ("신입 교육 40명", "40명 이상"),
    ("비용 20% 절감", "20% 이상 줄이기"), ("재방문율 10%p 높이기", "10%p 이상 늘리기"),
    ("고객 응대 품질 높이기", ""),
])  # fmt: skip
def test_goal_text(line, expected):
    assert goal_text(read_goal(line)) == expected


def test_copied_text_can_be_read_by_people():
    goals = [
        Goal(name="월 마감 처리 시간 줄이기", baseline="3", target="2", unit="시간", direction="이하", due="12월"),
        Goal(name="고객 응대 품질 높이기"),
    ]
    assert copied_text(goals) == (
        "[성과 목표]\n1. 월 마감 처리 시간 줄이기 | 기준 3시간 | 목표 2시간 이하 | 기한 12월\n2. 고객 응대 품질 높이기"
    )
    assert copied_text([]) == ""


def test_copied_goals_read_back_the_same():
    goals = [read_goal(case[0]) for case in CASES] + [
        read_goal("월 마감 처리 시간 3시간에서 2시간으로 단축, 12월까지"),
        read_goal("매출 1억 2천만원 이상"),
        Goal(name="2. 재고 점검", baseline="1,200", target="1,500.5", unit="만 원", direction="초과"),
        Goal(name="기준만 아는 목표", baseline="3", unit="시간", due="2027년 3월 말"),
        # 목표값을 못 읽어 확인받아야 하는 목표
        read_goal("문의 답변 삼 일 이내"),
        Goal(name="재고 점검", baseline="7", target="5", unit="로트", direction="이하", guessed=True),
        Goal(name="청소 면적", target="300", unit="m2"),
    ]
    text = copied_text(goals)
    assert kept(parse_copied(text)) == kept(goals)
    # 메신저나 메일을 거치며 줄바꿈과 빈칸이 바뀌어도 같다
    assert kept(parse_copied("\n " + text.replace("\n", " \r\n\r\n"))) == kept(goals)


def test_copy_keeps_the_question():
    lines = ["신입 교육 참여 40명", "문의 답변 삼 일 이내", "신입 교육 참여 40명 이상", "고객 응대 품질 높이기"]
    text = copied_text([read_goal(line) for line in lines])
    assert text.splitlines()[1:3] == [
        "1. 신입 교육 참여 40명 | 목표 40명 이상 | 확인 필요", "2. 문의 답변 삼 일 이내 | 확인 필요",
    ]  # fmt: skip
    assert [g.guessed for g in parse_copied(text)] == [True, True, False, False]


def test_older_copy_without_the_mark_is_read():
    [g] = parse_copied("[성과 목표]\n1. 신입 교육 | 기준 30명 | 목표 40명 이상 | 기한 12월")
    assert (g.baseline, g.target, g.unit, g.due, g.guessed) == ("30", "40", "명", "12월", False)


def test_numbers_rewritten_in_the_copy_are_read_as_numbers():
    [g] = parse_copied("[성과 목표]\n1. 월 마감 | 기준 세 시간 | 목표 두 시간 이하")
    assert (g.baseline, g.target, g.unit) == ("3", "2", "시간")


def test_cells_cleared_with_a_space_are_empty():
    goals = [Goal(name=" 신입 교육 ", baseline=" ", target=" ", due=" ")]
    assert kept(parse_copied(copied_text(goals))) == kept([Goal(name="신입 교육")])


def test_read_back_text_has_no_number():
    [g] = parse_copied("[성과 목표]\n1. 신입 교육 | 목표 40명 이상")
    assert g.text == "신입 교육 | 목표 40명 이상"


def test_bar_and_line_break_in_a_name_do_not_break_the_copy():
    text = copied_text([Goal(name="신입|경력\n교육 | 목표 40명", target="30", unit="명")])
    [g] = parse_copied(text)
    assert (g.name, g.target) == ("신입/경력 교육 / 목표 40명", "30")


@pytest.mark.parametrize("text", [
    "", "신입 교육 참여 40명 이상", "[성과 목표]", "[성과 목표]\n신입 교육 40명",
    "1. 신입 교육 | 목표 40명 이상", "[성과 목표]\n1. 신입 교육 | 담당 총무",
    "[성과 목표]\n1. 신입 교육 | 목표 40명", "[성과 목표]\n1. " + "가" * 101,
    # 칸을 수 하나로 읽을 수 없으면 목표 글로 읽는다
    "[성과 목표]\n1. 월 마감 | 목표 두 시간 반 이하", "[성과 목표]\n1. 월 마감 | 목표 2시간 반 이하",
    "[성과 목표]\n1. 월 마감 | 기준 2시간 반 | 목표 2시간 이하", "[성과 목표]\n1. 월 마감 | 기준 90분 | 목표 1시간 이하",
    "[성과 목표]\n1. 월 마감 | 목표 2시간 이하 | 확인 끝",
])  # fmt: skip
def test_other_text_is_not_a_copy(text):
    assert parse_copied(text) is None
