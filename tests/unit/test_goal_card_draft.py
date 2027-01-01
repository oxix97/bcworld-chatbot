"""목표와 견준 카드의 문장과, 달성했다는 말을 쓸 수 있는지 봅니다. 사례는 모두 가상입니다(#306)."""

import hashlib

import pytest

from review_chatbot.ai import prompts
from review_chatbot.ai.goal_sections import memo_unit
from review_chatbot.ai.schemas import ActualValue, Analysis, WorkItem
from review_chatbot.domain.models import OFF_GOAL, Experience
from review_chatbot.policies import goal_items
from review_chatbot.policies.ai_grounding import FactError, user_text, written_text
from review_chatbot.policies.questions import outcome
from review_chatbot.policies.shortfall import goal_actual_sentence
from review_chatbot.policies.writing import closed


def item(number, comment="", achievement="", **cells):
    empty = {"action": comment, "result": achievement, "team_action": "", "unfinished": False}
    return WorkItem(**{**empty, **cells}, number=number, comment=comment, achievement=achievement)


ANALYSIS = Analysis(
    situation="", task="", action="", result="", conflict=False, multiple=False, reject=False,
    competencies={}, title="", achievement="", comment="", feedback="",
)  # fmt: skip


def card(*lines, items=(), answers=(), **cells):
    """분석이 끝난 카드입니다."""
    return Experience(**{
        "goal_id": "g", "goal_name": "월 마감 처리 시간", "title": "월 마감 처리 시간",
        "goal": "2", "unit": "시간", "direction": "이하", "analysis": ANALYSIS,
        "memo_units": [memo_unit(line) for line in lines], "source_quote": "\n".join(lines),
        "said": [*lines, "", *answers], "items": list(items),
        "action": closed(*(i.action for i in items)), "result": closed(*(i.result for i in items)),
        **cells,
    })  # fmt: skip


def training(*lines, **cells):
    return card(*lines, **{
        "goal_name": "신입 교육 참여", "title": "신입 교육 참여", "goal": "40", "unit": "명", "direction": "이상",
        **cells,
    })  # fmt: skip


MISSED = "목표 2시간 이하 대비 실적은 2.5시간으로 목표에 미치지 못했습니다."
SHORT_LINES = ("월 마감을 2.5시간에 끝냄", "전표 점검표를 새로 만듦")
SHORT_ITEMS = (item(1, achievement="월 마감을 2.5시간에 끝냈습니다."), item(2, "전표 점검표를 새로 만들었습니다."))


def missed_card(**cells):
    return card(*SHORT_LINES, **{
        "items": SHORT_ITEMS, "actual": "2.5", "short_number": 1,
        "answers": ["전표 입력이 늦었습니다.", "다음에는 입력 마감일을 앞당기겠습니다."],
        "cause": "전표 입력이 늦었습니다.", "plan": "다음에는 입력 마감일을 앞당기겠습니다.", **cells,
    })  # fmt: skip


def reached_card(**cells):
    return training("신입 교육에 43명이 참여함", "교육 자료를 고침", **{
        "items": (item(1, achievement="신입 교육에 43명이 참여했습니다."), item(2, "교육 자료를 고쳤습니다.")),
        "actual": "43", "short_number": 1, **cells,
    })  # fmt: skip


# 초안


def test_missed_card_draft():
    d = goal_items.draft(missed_card())
    assert d.achievement.splitlines()[0] == MISSED
    places = [d.body.index(t) for t in ("미치지 못했습니다.", "점검표", "전표 입력이 늦", "앞당기겠습니다.")]
    assert places == sorted(places)
    assert d.achievement.count("2.5시간") == 1
    assert d.title == "월 마감 처리 시간"


def test_reached_card_draft():
    d = goal_items.draft(reached_card(cause="홍보가 늦었습니다."))
    assert "목표 40명 이상 대비 실적은 43명으로 목표를 달성했습니다." in d.achievement
    assert d.achievement.count("43명") == 1
    # 이유는 미달일 때만 쓴다
    assert "교육 자료를 고쳤습니다." in d.body and "홍보" not in d.body


def test_change_goal_draft():
    x = card("자재비를 25% 절감함", items=[item(1, achievement="자재비를 25% 절감했습니다.")], goal_name="자재비",
             goal="20", unit="%", direction="이상", goal_kind="줄인 양", actual="25", short_number=1)  # fmt: skip
    assert "목표 20% 이상 줄이기 대비 실적은 25%로 목표를 달성했습니다." in goal_items.draft(x).achievement


def test_no_actual_no_goal_sentence():
    d = goal_items.draft(missed_card(actual="", short_number=0))
    assert "목표" not in f"{d.achievement}{d.body}"
    assert "2.5시간에 끝냈습니다." in d.achievement and "점검표" in d.body


def test_lines_stay_in_order_after_the_app_sentence():
    x = training(
        "안내문을 고침", "신입 교육에 28명이 참여함", "강의 3회를 진행함", actual="28", short_number=2,
        items=[item(1, "안내문을 고쳤습니다."), item(2, achievement="신입 교육에 28명이 참여했습니다."),
               item(3, achievement="강의 3회를 진행했습니다.")],
    )  # fmt: skip
    d = goal_items.draft(x)
    assert d.achievement.splitlines() == [
        "목표 40명 이상 대비 실적은 28명으로 목표에 미치지 못했습니다.", "강의 3회를 진행했습니다.",
    ]  # fmt: skip


def test_other_facts_in_the_line_of_the_actual_stay():
    sentence = "강사 3명을 초빙한 신입 교육에 28명이 참여했습니다."
    x = training("강사 3명을 초빙한 신입 교육에 28명이 참여함", items=[item(1, achievement=sentence)],
                 actual="28", short_number=1)  # fmt: skip
    assert sentence in goal_items.draft(x).achievement


def test_reason_already_written_in_a_line_is_not_repeated():
    cause = "전표 입력이 늦었습니다."
    items = (SHORT_ITEMS[0], item(2, f"전표 점검표를 새로 만들었습니다. {cause}"))
    assert goal_items.draft(missed_card(items=items)).body.count(cause) == 1


def test_line_replaced_by_the_app_sentence_is_included():
    x = card(SHORT_LINES[0], items=SHORT_ITEMS[:1], actual="2.5", short_number=1, cause="늦었습니다.")
    d = goal_items.draft(x)
    assert goal_items.problems(x) == [] and goal_items.dropped_count(x) == 0
    assert goal_items.missing_items(x, f"{d.achievement}\n{d.body}") == []
    [line] = goal_items.view(x)
    assert (line["status"], line["values"], line["text"]) == ("included", [], MISSED)


def test_line_the_ai_left_out_is_still_missing():
    x = missed_card(items=SHORT_ITEMS[:1])
    assert [line["status"] for line in goal_items.view(x)] == ["included", "missing"]
    assert goal_items.missing_items(x, goal_items.draft(x).body) == [SHORT_LINES[1]]
    assert len(goal_items.problems(x)) == 1


def test_revision_that_loses_the_actual_is_noted():
    x = reached_card()
    assert goal_items.missing_items(x, "신입 교육을 열고 교육 자료를 고쳤습니다.") == ["43명 (신입 교육에 43명이 참여함)"]


def test_app_sentence_is_not_what_the_user_wrote():
    x = missed_card()
    assert MISSED in user_text(x) and MISSED not in written_text(x)
    assert "목표" not in written_text(x)


@pytest.mark.parametrize("unsure", ["goal_guessed", "actual_guessed"])
def test_nothing_is_judged_while_a_value_waits(unsure):
    x = missed_card(**{unsure: True})
    d = goal_items.draft(x)
    assert outcome(x) == "" and "목표" not in f"{d.achievement}{d.body}{user_text(x)}"


# 목표 이야기


def said(*works):
    return "\n".join(map(written_text, works))


def check(text, *works):
    """직접 고친 글로 받아들입니다."""
    goal_items.check_goal_talk(text, list(works), said(*works))


def told(text, *works, app=""):
    return goal_items.goal_talk_notice(text, "", list(works), said(*works), app)


@pytest.mark.parametrize("sentence, direction, claims", [
    ("교육 참여 목표를 달성했습니다.", "이상", True), ("목표를 달성함", "이상", True), ("신입 교육에 28명이 참여해 목표 달성", "이상", True),
    ("목표 40명 이상을 달성했습니다.", "이상", True), ("목표 2.5시간 이하를 달성함", "이하", True), ("목표 40명 이상을 충족했습니다.", "이상", True),
    ("맡은 목표를 완수했습니다.", "이상", True), ("목표를 초과 달성했습니다.", "이상", True), ("인원이 부족했지만 목표를 달성함", "이상", True),
    ("목표를 모두 이뤘습니다.", "이하", True), ("목표 인원을 채웠습니다.", "이상", True), ("목표를 넘겼습니다.", "이상", True),
    ("목표 시간을 넘겼습니다.", "이하", False), ("목표 시간을 넘겼습니다.", "미만", False),
    # 분명하지 않으면 사용자의 글을 그대로 둔다
    ("모집 인원을 초과 달성했습니다.", "이상", False), ("목표를 달성할 수 있었습니다.", "이상", False),
    ("목표를 웃도는 결과였습니다.", "이상", False), ("목표 달성에 성공했습니다.", "이상", False),
    ("목표에 미치지 못했습니다.", "이상", False), ("목표를 달성하지 못했습니다.", "이상", False), ("목표 달성에 실패했습니다.", "이상", False),
    ("홍보가 늦어 목표 달성에 이르지 못했습니다.", "이상", False), ("목표를 달성했다고 보기 어렵습니다.", "이상", False),
    ("목표를 80%만 달성했음", "이상", False), ("목표를 절반만 달성함", "이상", False), ("목표 미달", "이상", False),
    ("다음에는 목표를 달성하겠습니다.", "이상", False), ("목표 달성 예정", "이상", False), ("목표 달성 여부를 확인했습니다.", "이상", False),
    ("목표를 달성했는지 확인함", "이상", False), ("목표를 달성함으로써 신뢰를 얻음", "이상", False),
    ("목표 달성을 위해 안내문을 보냈습니다.", "이상", False), ("팀 목표 달성에 도움이 됐습니다.", "이상", False),
    ("목표 달성률을 점검했습니다.", "이상", False), ("목표 40명 중 28명이 참여해 달성률은 70%입니다.", "이상", False),
    ("교육에 43명이 참여했습니다.", "이상", False), ("목표를 정리해 공유했습니다.", "이상", False), ("신청서 작성을 완료했습니다.", "이상", False),
])  # fmt: skip
def test_claims_goal(sentence, direction, claims):
    assert goal_items.clearly_claims(sentence, direction) is claims


CLAIM = "신입 교육 참여 목표를 달성했습니다."


@pytest.mark.parametrize("work, allowed", [
    (lambda: reached_card(), True), (lambda: training("28명이 참여함", actual="28"), False),
    (lambda: reached_card(goal_guessed=True), False), (lambda: reached_card(actual_guessed=True), False),
    (lambda: training("신입 교육 목표 달성", goal="", unit=""), True), (lambda: training("신입 교육을 엶", goal="", unit=""), False),
    (lambda: training("신입 교육 목표 달성", actual="28"), False), (lambda: training("신입 교육 목표 달성"), True),
    (lambda: training("신입 교육 목표 달성", goal_guessed=True), False),
    (lambda: training("전시 안내문을 만듦", goal="", unit="", goal_id=OFF_GOAL, off_goal=True), False),
])  # fmt: skip
def test_who_may_claim(work, allowed):
    assert goal_items.may_claim(work()) is allowed
    if allowed:
        check(CLAIM, work())
    else:
        with pytest.raises(FactError, match="목표를 이뤘는지 확인되지 않았습니다"):
            check(CLAIM, work())


def test_mixed_works_name_the_right_goal():
    """하나라도 이뤘으면 막지 않고, 어느 목표인지는 사용자에게 확인해 달라고 알린다."""
    works = [reached_card(), missed_card()]
    for text in (CLAIM, "월 마감 목표를 달성했습니다.", "목표를 모두 달성했습니다."):
        check(text, *works)
        assert "수치로는 이룸 1건, 미달 1건입니다" in told(text, *works)
    # 앱 문장은 막지도 알리지도 않는다
    app = "수치 목표 2건 가운데 1건을 달성했습니다(신입 교육 참여 43명)."
    for text in (goal_actual_sentence(works[0]), goal_actual_sentence(works[1]), app):
        check(text, *works)
        assert told(text, *works, app=app) == ""


def test_over_a_limit_is_not_a_claim():
    for text in ("목표 2시간 이하를 넘겼습니다.", "목표를 넘는 성과를 냈습니다."):
        check(text, missed_card())
        assert "수치로는 미달입니다" in told(text, missed_card())
    with pytest.raises(FactError):
        check("목표를 넘겼습니다.", training("28명이 참여함", actual="28"))


BOTH_LINES = pytest.mark.parametrize("line", ["신입 교육에 28명이 참여함", "신입 교육 목표 40명 중 28명 참여"])


@pytest.mark.parametrize("text", [
    "목표 40명 이상 대비 실적은 28명입니다.", "목표 40명보다 12명 적었습니다.", "목표 40명에 미치지 못했습니다.", "목표는 40명이었습니다.",
    "목표를 40명으로 정하고 안내했습니다.", "목표 40명 중 28명이 참여했습니다.", "목표 40명, 실적 28명으로 미달했습니다.",
    "목표 40명 이상을 채우지 못했습니다.", "40명을 목표로 안내했으나 28명이 참여했습니다.", "28명이 참여했습니다.",
    "목표를 40명으로 높게 잡아 홍보 시간이 부족했습니다.", "목표가 40명으로 작년보다 늘었습니다.", "40명 목표에는 미치지 못했습니다.",
    # '목표'라는 말 없이 실적과 견준 문장도 받는다
    "당초 40명을 계획했으나 28명이 참여했습니다.",
])  # fmt: skip
@BOTH_LINES
def test_target_may_be_named_as_a_target(text, line):
    check(text, training(line, actual="28", short_number=1))


@pytest.mark.parametrize("text", [
    "교육에 40명이 참여했습니다.", "목표 기준 40명이 참여했습니다.", "목표에 맞춰 40명을 모집했습니다.", "목표 40명이 참여했습니다.",
    "목표 40명으로 교육을 마쳤습니다.", "목표를 40명으로 채웠습니다.", "목표를 위해 40명으로 교육을 마쳤습니다.", "교육을 40명으로 마쳤습니다.",
])  # fmt: skip
@BOTH_LINES
def test_target_is_not_an_actual(text, line):
    """AI는 쓸 수 없다. 사용자가 직접 적으면 분명히 틀린 말만 막고 나머지는 맞는지 묻는다."""
    x = training(line, actual="28", short_number=1)
    assert goal_items.is_goal_talk(text, written_text(x), [x])
    if "목표" in text and "채웠" not in text:
        check(text, x)
        assert "수치로는 미달입니다" in told(text, x)
    else:
        with pytest.raises(FactError):
            check(text, x)


def test_same_number_of_another_thing_may_be_written():
    x = training("신입 교육에 28명이 참여함", "안내 문자를 40명에게 보냄", actual="28", short_number=1)
    check("안내 문자를 40명에게 보냈습니다.", x)
    check("신입 교육에 40명이 참여했습니다.", training("신입 교육에 40명이 참여함", actual="40"))


@pytest.mark.parametrize("line", ["목표 40명 28명 참여", "40명 모집이 목표였고 28명 참여"])
def test_line_written_by_the_user_is_never_blocked(line):
    x = training(line, actual="28", short_number=1)
    text = goal_items.own_words(x, 1).comment
    check(text, x)
    assert told(text, x) == "" and not goal_items.is_goal_talk(text, written_text(x), [x])


def test_works_without_goal_cards_are_not_checked():
    text = "목표를 달성했습니다. 2시간에 끝냈습니다."
    x = card("월 마감을 2.5시간에 끝냄", goal_id="", actual="2.5")
    check(text, x)
    assert told(text, x) == ""


def test_team_goal_in_the_contribution():
    """AI는 사용자가 적지 않은 도움을 쓸 수 없다. 사용자가 직접 적으면 받고 알린다."""
    sentence = "팀 목표 달성에 도움이 됐습니다."
    x = missed_card(contribution=sentence)
    check(sentence, x)
    assert told(sentence, x) == "" and not goal_items.is_goal_talk(sentence, written_text(x), [x])
    x = missed_card()
    check(sentence, x)
    assert told(sentence, x) and goal_items.is_goal_talk(sentence, written_text(x), [x])


# 원문을 그대로 쓰는 정리


def test_own_words():
    x = training("신입 교육에 28명이 참여함", "강의 3회를 진행함", "교육 자료를 수정함", actual="28", short_number=1)
    first, second, third = (goal_items.own_words(x, n) for n in (1, 2, 3))
    assert (first.comment, first.achievement, first.action) == ("", "신입 교육에 28명이 참여했습니다.", "")
    assert (second.comment, second.achievement, second.result) == ("", "강의 3회를 진행했습니다.", "강의 3회를 진행했습니다.")
    assert (third.comment, third.achievement, third.action) == ("교육 자료를 수정했습니다.", "", "교육 자료를 수정했습니다.")


@pytest.mark.parametrize(("line", "actual", "result", "rest"), [
    # 실적이 아닌 수치를 적은 문장은 결과가 아니다
    ("2.5시간에 마감을 끝냄. 전산 교체로 2주 동안 멈춤. 제가 점검표를 만듦", "2.5",
     "2.5시간에 마감을 끝냈습니다.", "전산 교체로 2주 동안 멈췄습니다. 제가 점검표를 만들었습니다."),
    # 앱이 수치를 읽지 못해도 실적을 적은 줄이다
    ("월 마감을 두 시간 반에 끝냄", "2.5", "월 마감을 두 시간 반에 끝냈습니다.", ""),
])  # fmt: skip
def test_own_words_of_the_line_with_the_actual(line, actual, result, rest):
    """앱 문장이 없을 때도 실적을 적은 문장은 주요 실적에 남는다(#338)."""
    x = card(line, actual=actual, short_number=1)
    own = goal_items.own_words(x, 1)
    assert (own.achievement, own.comment, own.action) == (result, rest, rest)


def test_other_lines_with_a_number_stay_whole():
    line = "제가 자료 35종을 모아 제출함. 추가 요청 없이 감사가 끝났음"
    own = goal_items.own_words(card("월 마감을 2.5시간에 끝냄", line, actual="2.5", short_number=1), 2)
    whole = "제가 자료 35종을 모아 제출했습니다. 추가 요청 없이 감사가 끝났습니다."
    assert (own.achievement, own.comment, own.action) == (whole, "", whole)


def test_own_words_of_an_evaluator():
    x = training("제가 교육 일정을 조정함")
    assert goal_items.own_words(x, 1, downward=True).comment == "평가자는 교육 일정을 조정했습니다."


# 실적 채우기


def actual(number, value, unit, quote, kind="도달할 값", of="이룬 값"):
    return ActualValue(number=number, value=value, unit=unit, kind=kind, of=of, quote=quote)


def filled(x, *actuals, before=None, heard=""):
    x.actuals = list(actuals)
    goal_items.fill_actual(before or x.model_copy(deep=True), x, heard)
    return x.actual, x.actual_guessed, x.short_number


def test_one_actual_is_filled_several_are_not():
    assert filled(card("월 마감을 2.5시간에 끝냄"), actual(1, "2.5", "시간", "2.5시간")) == ("2.5", False, 1)
    halves = ("상반기 12건", "하반기 20건")
    x = card(*halves, goal="30", unit="건", direction="이상")
    assert filled(x, actual(1, "12", "건", "12건"), actual(2, "20", "건", "20건")) == ("", False, 0)
    assert outcome(x) == "" and len(x.actuals) == 2


HALVES = ("상반기 12건 계약함", "하반기 20건 계약함")
SECOND_HALF = actual(2, "20", "건", "20건")


@pytest.mark.parametrize("lines, answers, expected", [
    (HALVES, [SECOND_HALF], ("20", True, 2)),
    (HALVES, [actual(1, "12", "건", "12건")], ("12", True, 1)),
    # AI가 둘 다 답하면 사용자가 고른다
    (HALVES, [actual(1, "12", "건", "12건"), SECOND_HALF], ("", False, 0)),
    # 목표와 단위가 다른 수와, 목표로 적은 수는 묻지 않는다
    (("재고표 3종을 만듦", HALVES[1]), [SECOND_HALF], ("20", False, 2)),
    (("올해 목표 30건으로 잡음", HALVES[1]), [SECOND_HALF], ("20", False, 2)),
    # AI가 다른 종류라고 답한 수는 빠뜨린 것이 아니다
    (("반려를 5건 줄임", HALVES[1]), [actual(1, "5", "건", "5건", kind="줄인 양"), SECOND_HALF], ("20", False, 2)),
    # 답에서 읽은 실적도 줄에 남은 수를 본다
    ((HALVES[0], "계약서를 정리함"), [actual(0, "20", "건", "20건")], ("20", True, 0)),
])  # fmt: skip
def test_same_unit_in_another_line_is_asked(lines, answers, expected):
    x = card(*lines, goal="30", unit="건", direction="이상", answers=["하반기에는 20건 계약했습니다."])
    assert filled(x, *answers) == expected
    assert outcome(x) == ("미달" if expected[0] and not expected[1] else "")


def test_same_number_in_two_lines_is_not_one_actual():
    x = card("상반기 12건", "하반기 12건", goal="20", unit="건", direction="이상")
    assert filled(x, actual(1, "12", "건", "12건"), actual(2, "12", "건", "12건"))[0] == ""


def test_repeated_answer_is_one_actual():
    x = card("월 마감을 2.5시간에 끝냄", answers=["2.5시간 걸렸습니다."])
    same = [actual(1, "2.5", "시간", "2.5시간"), actual(1, "2.5", "시간", "2.5시간에"), actual(0, "2.5", "시간", "2.5시간")]
    assert filled(x, *same) == ("2.5", False, 1)


def test_actual_must_be_in_its_line():
    lines = ("월 마감을 2.5시간에 끝냄", "점검표를 1시간 만에 만듦")
    wrong = actual(1, "1", "시간", "1시간")
    assert filled(card(*lines), wrong) == ("", False, 0)
    x = card(*lines)
    assert filled(x, actual(1, "2.5", "시간", "2.5시간"), wrong) == ("2.5", True, 1)
    assert [a.value for a in x.actuals] == ["2.5"]


@pytest.mark.parametrize("line, value, unit", [
    ("두 시간 반에 끝냄", "2.5", "시간"), ("한 시간 반에 끝냄", "1.5", "시간"), ("2.5시간에 끝냄", "3.5", "시간"),
])  # fmt: skip
def test_unread_actual_is_kept_and_asked(line, value, unit):
    x = card(line)
    assert filled(x, actual(1, value, unit, line.removesuffix("에 끝냄"))) == (value, True, 1)
    assert outcome(x) == ""


@pytest.mark.parametrize("goal, unit, direction, line, answer, expected", [
    ("3", "일", "이하", "이틀 만에 끝냄", ("2", "일", "이틀"), ("2", "이룸")),
    ("1", "일", "이하", "이틀 만에 끝냄", ("2", "일", "이틀"), ("2", "미달")),
    ("1", "억원", "이상", "매출 1억 1천만원", ("1.1", "억원", "1억 1천만원"), ("1.1", "이룸")),
    ("1", "억원", "이상", "매출 1억 1천만원", ("11,000", "만원", "1억 1천만원"), ("1.1", "이룸")),
    ("1", "억원", "이상", "매출 1억 1천만원", ("110,000,000", "원", "1억 1천만원"), ("1.1", "이룸")),
    ("1", "억원", "이상", "매출 1억 1천만원", ("1억 1천만", "원", "1억 1천만원"), ("1.1", "이룸")),
    ("120,000,000", "원", "이상", "매출 1억 1천만원", ("1.1", "억원", "1억 1천만원"), ("110,000,000", "미달")),
    ("3", "천만원", "이상", "매출 2,800만원", ("2,800", "만원", "2,800만원"), ("2.8", "미달")),
    ("3", "천만원", "이상", "매출 32,000,000원", ("32,000,000", "", "32,000,000원"), ("3.2", "이룸")),
    ("3", "영업일", "이하", "4영업일 걸림", ("4", "영업일", "4영업일"), ("4", "미달")),
    ("90", "", "이상", "만족도 92점", ("92", "점", "92점"), ("92", "이룸")),
])  # fmt: skip
def test_actual_is_compared_in_the_unit_of_the_goal(goal, unit, direction, line, answer, expected):
    x = card(line, goal=goal, unit=unit, direction=direction)
    assert filled(x, actual(1, *answer))[:2] == (expected[0], False)
    assert outcome(x) == expected[1]


@pytest.mark.parametrize("answer", [("1", "억원"), ("1.2", "억원"), ("1,100", "만원")])
def test_wrong_reading_of_money_is_not_judged(answer):
    x = card("매출 1억 1천만원", goal="1", unit="억원", direction="이상")
    assert filled(x, actual(1, *answer, "1억 1천만원"))[1] is True
    assert outcome(x) == ""


@pytest.mark.parametrize("line, value, unit", [("90분에 끝냄", "90", "분"), ("3건 처리함", "3", "건"), ("4영업일 걸림", "4", "영업일")])
def test_other_units_are_not_the_actual(line, value, unit):
    x = card(line)
    assert filled(x, actual(1, value, unit, f"{value}{unit}")) == ("", False, 0)
    assert len(x.actuals) == 1


def test_actual_of_another_kind_is_not_filled():
    x = card("월 마감을 2시간에 끝냄", goal="1", direction="이상", goal_kind="줄인 양")
    assert filled(x, actual(1, "2", "시간", "2시간"))[0] == "" and len(x.actuals) == 1
    # AI가 종류를 틀리게 답해도 이룬 것으로 보지 않는다
    assert filled(x, actual(1, "2", "시간", "2시간", kind="줄인 양")) == ("2", True, 1)
    assert outcome(x) == ""


def test_amount_of_change_is_filled_for_a_change_goal():
    x = card("처리 시간을 1.5시간 단축함", goal="1", direction="이상", goal_kind="줄인 양")
    assert filled(x, actual(1, "1.5", "시간", "1.5시간", kind="줄인 양")) == ("1.5", False, 1)
    assert outcome(x) == "이룸"


def test_written_target_stays_a_line():
    line = "A 직무 10명 중 8명 채용"
    x = card(line, goal="8", unit="명", direction="이상")
    # 목표값과 같은 실적은 늘 확인한다
    assert filled(x, actual(1, "8", "명", "8명")) == ("8", True, 1)
    assert filled(x, actual(1, "10", "명", "10명"), actual(1, "8", "명", "8명"))[0] == ""
    assert filled(x, actual(1, "10", "명", "10명"))[1] is True
    x = card("목표 10명, 실제 8명 채용", goal="8", unit="명", direction="이상")
    assert filled(x, actual(1, "10", "명", "10명"), actual(1, "8", "명", "8명")) == ("8", True, 1)


# 답을 받은 뒤의 실적


def answered(*actuals, said, heard, **cells):
    before = missed_card(answers=[], **cells)
    x = before.model_copy(deep=True)
    x.said = said
    return filled(x, *actuals, before=before, heard=heard)


LINE_ACTUAL = actual(1, "2.5", "시간", "2.5시간")
LATE = "입력 단계가 1시간 늦었습니다."


@pytest.mark.parametrize("actuals", [
    [], [LINE_ACTUAL], [LINE_ACTUAL, actual(0, "1", "시간", "1시간")], [actual(0, "1", "시간", "1시간")],
])  # fmt: skip
def test_later_answer_does_not_clear_the_actual(actuals):
    assert answered(*actuals, said=[*SHORT_LINES, "", LATE], heard=LATE) == ("2.5", False, 1)


def test_corrected_actual_replaces_the_old_one():
    heard = "2.5시간이 아니라 1.5시간입니다."
    said = ["월 마감을 1.5시간에 끝냄", SHORT_LINES[1], ""]
    for number in (0, 1):
        assert answered(actual(number, "1.5", "시간", "1.5시간"), said=said, heard=heard)[:2] == ("1.5", False)


def test_correction_of_something_else_is_asked():
    """줄의 2.5시간이 그대로인데 AI가 다른 값을 실적으로 골랐다."""
    heard = "입력 단계는 1시간이 아니라 2시간 늦었습니다."
    said = [*SHORT_LINES, "", heard]
    assert answered(actual(0, "2", "시간", "2시간"), said=said, heard=heard)[:2] == ("2", True)


def test_actual_from_an_answer():
    x = training("신입 교육을 엶", answers=["28명이 참여했습니다."])
    first = actual(0, "28", "명", "28명")
    assert filled(x, first, heard="28명이 참여했습니다.") == ("28", False, 0)
    before = x.model_copy(deep=True)
    x.said = [*x.said, "안내가 3명에게 늦게 갔습니다."]
    assert filled(x, first, actual(0, "3", "명", "3명"), before=before, heard=x.said[-1])[:2] == ("28", False)


def test_actual_written_by_the_user_is_never_replaced():
    x = missed_card(actual="1.5", actual_by_user=True, short_number=0)
    # 다시 읽은 줄의 수치와 다르면 값은 두고 맞는지 묻는다(#306)
    assert filled(x, LINE_ACTUAL) == ("1.5", True, 0)
    same = missed_card(actual="2.5", actual_by_user=True, short_number=0)
    assert filled(same, LINE_ACTUAL)[:2] == ("2.5", False)


# AI에 보내는 지침


def test_old_goal_prompt_is_unchanged():
    digest = hashlib.sha256(prompts.EXTRACT_GOAL.encode()).hexdigest()
    assert digest == "7e7842f86a855dc3f8308b469b042d62164640c80485840f9b006e484d3d1147"
    assert prompts.EXTRACT_ITEMS in prompts.EXTRACT_GOAL and prompts.EXTRACT_ACTUALS not in prompts.EXTRACT_GOAL


# 달마다 같은 일(#319)


def monthly(*comments):
    lines = [comment.removesuffix("했습니다.") + "함" for comment in comments]
    return card(*lines, items=[item(n, comment) for n, comment in enumerate(comments, 1)], goal="")


def test_same_work_in_several_months_is_one_sentence():
    x = monthly(
        "1월 재고 현황표를 작성했습니다.", "2월 재고 현황표를 작성했습니다.",
        "창고 위치 코드를 정리했습니다.", "3월 재고 현황표를 작성했습니다.",
    )  # fmt: skip
    body = goal_items.draft(x).body
    assert body == "1월, 2월, 3월 재고 현황표를 작성했습니다. 창고 위치 코드를 정리했습니다."
    assert goal_items.problems(x) == []


def test_quarters_keep_their_particle():
    x = monthly("1분기에 안내문을 작성했습니다.", "2분기에 안내문을 작성했습니다.")
    assert goal_items.draft(x).body == "1분기, 2분기에 안내문을 작성했습니다."


@pytest.mark.parametrize(
    "comments",
    [
        ("1월 재고 현황표를 작성했습니다.", "2월 구매 현황표를 작성했습니다."),
        # 수치가 있으면 합친 것인지 달마다인지 알 수 없습니다.
        ("1월 신청서 40건을 점검했습니다.", "2월 신청서 40건을 점검했습니다."),
        ("1월부터 3월까지 표를 작성했습니다.", "2월부터 3월까지 표를 작성했습니다."),
        ("1월 표를 작성했습니다. 팀에 공유했습니다.", "2월 표를 작성했습니다. 팀에 공유했습니다."),
    ],
)
def test_other_monthly_sentences_are_left_as_written(comments):
    body = goal_items.draft(monthly(*comments)).body
    assert "1월, 2월" not in body
    assert "1월" in body and "2월" in body
