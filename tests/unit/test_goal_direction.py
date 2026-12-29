"""낮을수록 좋은 목표('2시간 이하')의 판정과 문장입니다. 사례는 모두 가상입니다(#305)."""

import pytest

from review_chatbot.ai.goal_sections import _is_short, _Work
from review_chatbot.ai.schemas import MemoUnit, WorkItem
from review_chatbot.domain.models import Experience, P
from review_chatbot.policies import ai_grounding, goal_items, questions, shortfall
from review_chatbot.policies.ai_grounding import FactError, validate
from review_chatbot.services.review import ReviewService

MEMO = "월 마감 처리 시간 단축: 목표 2시간 이하, 실적 {}시간. 제가 점검표를 만들어 적용했습니다."
MISSED = "목표 2시간 이하 대비 실적은 2.5시간으로 목표에 미치지 못했습니다."


def work(s):
    return s.r.experiences[s.r.entries[P[0]].source]


def imported(actual):
    s = ReviewService()
    s.run(P[0], "import", MEMO.format(actual))
    return s, work(s)


@pytest.mark.parametrize("goal, actual, direction, expected", [
    ("2", "2.5", "이하", "미달"), ("2", "1.5", "이하", "이룸"), ("2", "2", "이하", "이룸"),
    ("2", "2", "미만", "미달"), ("0", "2", "이하", "미달"), ("0", "0", "이하", "이룸"),
    ("40", "28", "", "미달"), ("40", "40", "이상", "이룸"), ("40", "40", "초과", "미달"), ("0", "2", "", ""),
])  # fmt: skip
def test_compare(goal, actual, direction, expected):
    assert questions.compare(goal, actual, "건", direction) == expected


@pytest.mark.parametrize("goal, actual, unit", [("2시간", "3건", ""), ("빠르게", "3", "건"), ("2", "", "건")])
def test_compare_needs_two_values_of_one_unit(goal, actual, unit):
    assert questions.compare(goal, actual, unit, "이하") == ""


@pytest.mark.parametrize("text, expected", [
    ("목표 2시간 이하, 실적 2.5시간", "이하"), ("목표 2시간 이내", "이하"), ("목표 2시간 미만", "미만"),
    ("목표 2시간 이상", ""), ("목표 2시간, 5건 이하", ""),
    ("목표 12시간 이하", ""), ("목표 1.2시간 이하", ""), ("목표 2건 이하", ""), ("목표 2 시간이내", "이하"),
])  # fmt: skip
def test_read_direction(text, expected):
    assert questions.read_direction(text, "2", "시간") == expected


def test_read_direction_with_thousands_and_no_unit():
    assert questions.read_direction("목표 1,000건 이하", "1000", "건") == "이하"
    assert questions.read_direction("목표 2시간 이하", "2", "") == "이하"
    assert questions.read_direction("목표 2시간 이하", "", "시간") == ""
    assert questions.read_direction("목표 5퍼센트 이하", "5", "%") == "이하"


@pytest.mark.parametrize("text, expected", [
    ("목표는 2시간 이하", "이하"), ("2시간 이하 목표에 실적 3시간", "이하"), ("2시간 이내를 목표로 함", "이하"),
    ("목표 2시간, 실적 1시간. 2시간 이하 문의를 처리함", ""), ("목표 대비 2시간 이하 지연", ""),
])  # fmt: skip
def test_direction_is_read_only_from_the_goal(text, expected):
    assert questions.read_direction(text, "2", "시간") == expected


@pytest.mark.parametrize("stage", ["셀프 평가", "하향 1차"])
def test_same_number_elsewhere_does_not_change_the_goal(stage):
    s = ReviewService()
    s.r.user.role, s.r.user.evaluation_type = "직책자", stage
    s.run(P[0], "import", "모집: 목표 40명, 실적 28명으로 미달했습니다. 제가 40명 이하 소그룹 교육을 지원했습니다.")
    assert work(s).direction == "" and questions.is_shortfall(work(s))


def test_memo_over_the_limit_asks_why():
    s, x = imported("2.5")
    assert questions.is_shortfall(x) and questions.missing(x, None, []) == "원인"
    assert MISSED in s.r.entries[P[0]].body


def test_memo_under_the_limit_is_not_a_shortfall():
    s, x = imported("1.5")
    assert x.direction == "이하" and not questions.is_shortfall(x)
    assert "미치지" not in s.r.entries[P[0]].body


def test_zero_goal_has_no_rate():
    x = Experience(goal="0", actual="2", unit="건", direction="이하")
    rate = questions.achievement_rate(x)
    assert rate["rate"] == 0.0 and rate["shortfall"] is True and rate["direction"] == "이하"
    assert ai_grounding.goal_results("목표 0건 이하, 실적 2건") == [(None, True)]


def test_goal_without_direction_keeps_the_old_response():
    assert "direction" not in questions.achievement_rate(Experience(goal="40", actual="28", unit="명"))
    assert ai_grounding.goal_results("목표 0건, 실적 2건") == []


def test_goal_results_know_the_direction():
    assert [r.missed for r in ai_grounding.goal_results("목표 2시간 이하, 실적 2.5시간")] == [True]
    assert [r.missed for r in ai_grounding.goal_results("목표 5건 미만, 실적 2건")] == [False]
    assert [r.missed for r in ai_grounding.goal_results("목표 40명, 실적 28명")] == [True]


@pytest.mark.parametrize("unit, josa", [("시간", "으로"), ("%", "로"), ("일", "로"), ("회", "로"), ("", "으로")])
def test_sentence_particle_follows_the_unit(unit, josa):
    x = Experience(goal="2", actual="3", unit=unit, direction="미만")
    assert shortfall.goal_actual_sentence(x) == (
        f"목표 2{unit} 미만 대비 실적은 3{unit}{josa} 목표에 미치지 못했습니다."
    )


# 대화


def test_chat_reads_the_direction_and_a_correction_keeps_it():
    s = ReviewService()
    s.run(P[0], text="월 마감 처리 목표 2시간 이하, 실적 2.5시간입니다. 담당자가 부족했습니다.")
    x = work(s)
    assert x.direction == "이하" and x.cause == "담당자가 부족했습니다." and x.asked == ["대응"]
    s.run(P[0], text="목표는 3시간으로 정정합니다.")
    assert work(s).direction == "이하" and not questions.is_shortfall(work(s))
    s.run(P[0], text="목표는 2시간 미만으로 정정합니다.")
    assert work(s).direction == "미만" and questions.is_shortfall(work(s))


def test_chat_can_turn_the_direction_back():
    s, _ = imported("2.5")
    s.run(P[0], text="목표는 2시간 이상으로 정정합니다.")
    assert work(s).direction == "" and not questions.is_shortfall(work(s))


def test_new_goal_with_another_unit_drops_the_direction():
    s, _ = imported("2.5")
    s.run(P[0], text="설명회 모집 목표 40명, 실적 28명입니다.")
    assert (work(s).goal, work(s).direction) == ("40", "")
    assert questions.is_shortfall(work(s))


def test_merge_brings_the_direction_with_the_goal():
    s = ReviewService()
    s.run(P[0], "import", "- 제가 안내문을 정비했습니다.\n- " + MEMO.format("2.5"))
    keep, other = sorted(s.r.import_ids, key=lambda i: bool(s.r.experiences[i].goal))
    s.run(P[0], "merge", text=other, source=keep)
    x = s.r.experiences[keep]
    assert x.direction == "이하" and questions.is_shortfall(x)


# AI가 쓴 글의 검사


def test_missed_limit_blocks_reached_but_not_exceeded():
    source = "월 마감 처리 시간 목표 2시간 이하, 실적 2.5시간"
    with pytest.raises(FactError):
        validate("월 마감 처리 시간 목표 2시간을 달성했습니다.", source)
    validate("월 마감 처리 시간 목표 2시간을 넘겼습니다.", source)
    with pytest.raises(FactError):
        validate("모집 목표 40명을 넘겼습니다.", "모집 목표 40명, 실적 28명")


def test_edit_may_say_the_limit_was_exceeded():
    s, _ = imported("2.5")
    body = s.r.entries[P[0]].body
    s.run(P[0], "edit", f"{body} 처리 시간이 목표를 넘겼습니다.")
    with pytest.raises(ValueError, match="과장"):
        s.run(P[0], "edit", f"{body} 목표를 달성했습니다.")


@pytest.mark.parametrize("line, short", [
    ("마감 목표 2시간 이하, 실적 2.5시간", True), ("마감 목표 2시간 이하, 실적 1.5시간", False),
    ("마감 목표 2시간 이하, 실적 1.5시간. 모집 목표 40명, 실적 28명", True),
])  # fmt: skip
def test_section_is_short_when_any_goal_is_missed(line, short):
    assert _is_short(_Work(0, [line], [line])) is short


def goal_work(quote, goal, actual, unit):
    return Experience(
        goal=goal, actual=actual, unit=unit, direction="이하", short_number=1,
        memo_units=[MemoUnit(quote=quote)], said=[quote, ""],
        items=[WorkItem(number=1, action="점검표를 만들었습니다.", result=quote, team_action="",
                        achievement="", comment="", unfinished=False)],
    )  # fmt: skip


def test_calculated_difference_of_a_limit_is_not_missing():
    x = goal_work("마감 목표 2시간 이하, 실적 2.5시간으로 0.5시간 초과", "2", "2.5", "시간")
    assert goal_items.missing_values(x, goal_items.draft(x).body) == {}


def test_zero_limit_does_not_divide():
    x = goal_work("누락 목표 0건 이하, 실적 2건, 달성률 50%", "0", "2", "건")
    assert "50%" in goal_items.missing_values(x, goal_items.draft(x).body)[1]


# 리뷰에서 나온 경우: 다른 목표로 옮겨 가지 않기


def chat(*texts):
    s = ReviewService()
    for text in texts:
        s.run(P[0], text=text)
    return s, work(s)


LIMIT = "마감 목표 2시간 이하, 실적 2.5시간입니다. 담당자가 부족했습니다."


def test_new_goal_of_the_same_unit_does_not_take_the_direction():
    _, x = chat(LIMIT, "교육 이수 목표 10시간, 실적 8시간입니다.")
    assert (x.goal, x.direction) == ("10", "") and questions.is_shortfall(x)


@pytest.mark.parametrize("answer, direction", [
    ("목표는 3시간으로 정정합니다.", "이하"), ("목표는 2시간이 아니라 3시간입니다.", "이하"),
    ("3시간이 맞습니다.", "이하"), ("목표는 3시간 미만으로 정정합니다.", "미만"),
    ("목표는 3시간 이상으로 정정합니다.", ""), ("목표는 3시간 초과로 정정합니다.", ""),
    ("교육 목표 3시간, 실적 2시간입니다.", ""),
])  # fmt: skip
def test_only_a_number_correction_keeps_the_direction(answer, direction):
    before = Experience(goal="2", actual="2.5", unit="시간", direction="이하")
    x = before.model_copy(update={"goal": "3"})
    assert questions.updated_direction(before, x, answer) == direction


def test_answer_that_mentions_the_same_goal_keeps_the_direction():
    x = Experience(goal="2", actual="2.5", unit="시간", direction="이하")
    assert questions.updated_direction(x, x, "목표 2시간을 넘긴 까닭은 담당자 부족입니다.") == "이하"
    assert questions.updated_direction(x, x, "목표는 2시간 이상으로 정정합니다.") == ""
    y = x.model_copy(update={"direction": ""})
    assert questions.updated_direction(y, y, "담당자가 부족했습니다.", "목표 2시간 이하") == ""


def test_correction_to_another_unit_drops_the_direction():
    _, x = chat(LIMIT, "목표는 40건으로 정정합니다.")
    assert (x.goal, x.direction) == ("40", "")


# 단위


@pytest.mark.parametrize("line", [
    "목표 2시간 이하, 실적 90분", "목표 120분 이하, 실적 2.5시간", "목표 2시간 이하 40건, 실적 28건",
])  # fmt: skip
def test_different_units_are_not_judged(line):
    s = ReviewService()
    s.run(P[0], "import", f"마감: {line}. 제가 점검표를 만들었습니다.")
    for x in (work(s), chat(f"마감 {line}입니다.")[1]):
        assert questions.outcome(x) == "" and x.direction == "이하"
    assert "미치지" not in s.r.entries[P[0]].body


def test_facts_do_not_compare_an_unlisted_unit_with_another():
    assert ai_grounding.goal_results("목표 3영업일 이내, 실적 5건") == []


def test_other_work_corrected_in_the_first_answer_is_not_the_goal():
    _, x = chat("모집 목표 40명, 실적 28명입니다. 제가 조를 40명 이하로 수정했습니다.")
    assert x.direction == "" and questions.is_shortfall(x)


def test_number_correction_with_an_unlisted_unit_keeps_the_direction():
    _, x = chat("마감 목표 3영업일 이내, 실적 5영업일입니다.", "목표는 6영업일로 정정합니다.")
    assert (x.goal, x.direction) == ("6영업일", "이하") and questions.outcome(x) == "이룸"


def test_corrected_actual_of_another_unit_is_not_judged():
    _, x = chat(LIMIT, "실적은 90분으로 정정합니다.")
    assert questions.outcome(x) == ""


@pytest.mark.parametrize("goal, over, under", [
    ("3영업일 이내", "5영업일", "2영업일"), ("5점 이하", "6점", "3점"), ("3 영업일 미만", "3영업일", "2영업일"),
])  # fmt: skip
def test_unlisted_unit_before_the_direction(goal, over, under):
    for actual, missed in ((over, True), (under, False)):
        memo = f"마감: 목표 {goal}, 실적 {actual}. 제가 점검표를 만들었습니다."
        s = ReviewService()
        s.run(P[0], "import", memo)
        assert questions.is_shortfall(work(s)) is missed
        assert [r.missed for r in ai_grounding.goal_results(memo)] == [missed]


# 근거 글에서 읽는 실적과 정정


@pytest.mark.parametrize("text, missed", [
    ("목표 2시간 이하, 기존 4시간에서 1.5시간으로 줄였습니다.", [False]),
    ("목표 2시간 이하, 4시간 → 2.5시간", [True]),
    ("오류 목표 3건 이하, 전표 120건 가운데 오류 2건입니다.", [False]),
    ("오류 목표 3건 이하, 전표 120건을 점검해 실적 2건입니다.", [False]),
    ("오류 목표 3건 이하, 2건 발생, 처리 목표 40건, 실적 28건", [False, True]),
])  # fmt: skip
def test_actual_of_a_limit_is_not_the_starting_value(text, missed):
    assert [r.missed for r in ai_grounding.goal_results(text)] == missed


@pytest.mark.parametrize("text", [
    "목표 2시간 이하를 달성했습니다.", "목표 2시간을 넘는 성과를 냈습니다.", "달성률은 125%입니다.",
])  # fmt: skip
def test_missed_limit_blocks_claims(text):
    with pytest.raises(FactError):
        validate(f"월 마감 처리 {text}", "월 마감 처리 목표 2시간 이하, 실적 2.5시간")


def test_exceeded_is_allowed_only_for_the_limit_itself():
    source = "마감 목표 2시간 이하, 실적 2.5시간. 교육 목표 2회, 실적 1회"
    validate("마감 목표 2시간을 넘겼습니다.", source)
    with pytest.raises(FactError):
        validate("교육 목표 2회를 넘겼습니다.", source)


def test_edit_cannot_say_exceeded_after_the_direction_is_turned_back():
    s, _ = imported("1.5")
    s.run(P[0], text="목표는 2시간 이상으로 정정합니다.")
    assert questions.is_shortfall(work(s))
    with pytest.raises(ValueError, match="과장"):
        s.run(P[0], "edit", f"{s.r.entries[P[0]].body} 목표를 넘겼습니다.")


# 읽지 못한 실적 단위에 목표의 단위를 붙이지 않기


@pytest.mark.parametrize("line", [
    "목표 1억원 이하, 실적 8천만원", "목표 2주 이내, 실적 10영업일", "목표 3개월 이내, 실적 80 영업일",
    "목표 2주 이내, 실적 10워킹데이", "목표 5시간 이하, 실적 90min", "목표 2건 이하, 실적 3로트",
    "목표 2주 이내, 실적 10영업일이 걸림",
])  # fmt: skip
def test_unlisted_unit_of_the_actual_is_not_read_as_the_unit_of_the_goal(line):
    s = ReviewService()
    s.run(P[0], "import", f"구매: {line}. 제가 점검표를 만들었습니다.")
    for x in (work(s), chat(f"구매 {line}. 제가 점검표를 만들었습니다.")[1]):
        assert x.direction == "이하" and questions.outcome(x) == ""
    assert "미치지" not in s.r.entries[P[0]].body


@pytest.mark.parametrize("actual", ["3", "3입니다", "3이었습니다", "3으로 마침", "3을 기록"])
def test_actual_without_a_unit_still_uses_the_unit_of_the_goal(actual):
    s = ReviewService()
    s.run(P[0], "import", f"마감: 목표 2시간 이하, 실적 {actual}. 제가 점검표를 만들었습니다.")
    assert questions.is_shortfall(work(s))


@pytest.mark.parametrize("actual", ["5영업일입니다", "5영업일이 걸림", "5영업일 만에 마침", "5영업일만에 마침"])
def test_same_unlisted_unit_is_still_compared(actual):
    s = ReviewService()
    s.run(P[0], "import", f"마감: 목표 3영업일 이내, 실적 {actual}. 제가 점검표를 만들었습니다.")
    assert questions.is_shortfall(work(s))


@pytest.mark.parametrize("fix", [
    "실적은 8천만원으로 정정합니다.", "실적은 10영업일로 정정합니다.", "목표는 9천만원으로 정정합니다.",
])  # fmt: skip
def test_correction_with_an_unlisted_unit_is_not_judged(fix):
    _, x = chat("구매 목표 1억원 이하, 실적 2억원입니다.", fix)
    assert questions.outcome(x) == ""


def test_facts_do_not_compare_an_unlisted_unit_of_the_actual():
    assert ai_grounding.goal_results("목표 2주 이내, 실적 10영업일") == []
    assert [r.missed for r in ai_grounding.goal_results("목표 1억원 이하, 실적 8천만원")] == [False]


# 이루지 못한 '이하' 목표를 사실대로 쓴 말

MISSED_LIMIT = "월 마감 처리 목표 2시간 이하 대비 실적은 2.5시간으로 목표에 미치지 못했습니다."


def written(text):
    validate(f"{MISSED_LIMIT} {text}", "월 마감 처리 목표 2시간 이하, 실적 2.5시간",
             shortfall=("2", "2.5", "이하"))  # fmt: skip


@pytest.mark.parametrize("text", [
    "목표 2시간을 넘겨 2.5시간이 걸렸습니다.", "목표 2시간을 넘긴 원인을 살폈습니다.",
    "목표 2시간을 넘겼지만 점검표를 만들었습니다.", "목표 2시간을 달성하지 못했습니다.",
    "목표를 넘겼지만 점검표를 만들었습니다.", "목표 2시간을 넘겨 목표를 달성하지 못했습니다.",
    "목표를 넘겼습니다. 성과를 정리했습니다.",
])  # fmt: skip
def test_honest_words_about_a_missed_limit_pass(text):
    written(text)


@pytest.mark.parametrize("text", [
    "목표 2시간을 넘는 성과를 냈습니다.", "목표 2시간을 넘겨 달성했습니다.",
    "목표를 넘겼고 좋은 성과를 냈습니다.", "목표 2시간을 달성했습니다.",
])  # fmt: skip
def test_boast_about_a_missed_limit_is_blocked(text):
    with pytest.raises(ValueError):
        written(text)


def test_goal_without_direction_still_blocks_exceeded():
    for text in ("목표 40명을 넘겨 모집했습니다.", "목표 40명을 달성하지 못했습니다."):
        with pytest.raises(FactError):
            validate(f"모집 {text}", "모집 목표 40명, 실적 28명")


def test_chat_fills_the_cause_that_says_the_limit_was_exceeded():
    _, x = chat("마감 목표 2시간 이하, 실적 2.5시간입니다.", "담당자가 부족해서 목표 2시간을 넘겨 버렸어요.")
    assert "부족" in x.cause
