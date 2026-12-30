"""실적을 고치고, 목표를 짚어 묻고, 카드로 응답하는 흐름입니다. 외부 요청은 없고 사례는 모두 가상입니다(#306)."""

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from test_goal_card_analysis import (
    CLOSING,
    MISSED,
    MISSED_ANSWER,
    MISSED_LINES,
    QUALITY,
    REACHED,
    REACHED_ANSWER,
    REACHED_LINES,
    TRAINING,
    actual,
    answer,
    cards,
    item,
    missed,
    placed,
    written,
)
from test_goal_sort import FIRST, SECOND, SHARING, live, send, snapshot, work

from review_chatbot import api
from review_chatbot.domain.models import (
    ALL_COMPETENCIES,
    LEAD_ROLE,
    OFF_GOAL,
    SELF_STAGE,
    STAGES,
    C,
    Goal,
    O,
    WorkLine,
)
from review_chatbot.policies.ai_grounding import written_text
from review_chatbot.services.review import CONFLICT_REPLY, ReviewService

CLOSED = ("월 마감을 2.5시간에 끝냄", "전표 점검표를 만듦")
CLOSED_ANSWER = answer(
    item(1, achievement="월 마감을 2.5시간에 끝냈습니다."), item(2, "전표 점검표를 만들었습니다."),
    actuals=[actual(1, "2.5", "시간", "2.5시간")],
)  # fmt: skip
CONTRACT = {"text": "신규 계약 30건 이상", "name": "신규 계약", "target": "30", "unit": "건"}
HALVES = ("상반기 12건 계약함", "하반기 20건 계약함")
HALVES_ANSWER = answer(
    item(1, achievement="상반기에 12건을 계약했습니다."), item(2, achievement="하반기에 20건을 계약했습니다."),
    actuals=[actual(1, "12", "건", "12건"), actual(2, "20", "건", "20건")],
)  # fmt: skip
SHORTENED = {"text": "처리 시간 1시간 단축", "name": "처리 시간", "target": "1", "unit": "시간", "kind": "줄인 양"}
# 실적이 없는 줄입니다.
MADE = ("안내문을 새로 만듦",)
MADE_ANSWER = answer(item(1, "안내문을 새로 만들었습니다."))
WHY = "목표는 40명 이상인데 실적은 28명입니다. 목표보다 12명 적었던 이유는 무엇인가요?"
CLAIMED = "'목표 달성'이라고 적으셨는데 수치로는 미달입니다. 목표나 실적이 맞는지 확인해 주세요."


def card(s, key=FIRST):
    """화면이 받는 카드입니다."""
    return api.view(s)["cards"][key]


def judged(s, key=FIRST):
    c = card(s, key)
    return c["actual"], c["outcome"], c["gap_text"], c["rate_text"]


def shown(s, key=FIRST):
    """화면이 지금 묻는 질문입니다."""
    turns = s.r.entries[key].turns
    return turns[-1].reply if turns and turns[-1].action == "ASK" else ""


def asked(s, key=FIRST):
    return work(s, key).asked


def analyzed(goal, lines, *answers):
    s, sent = cards([goal], [lines], *answers)
    s.run(FIRST, "analyze")
    return s, sent


def edited_goal(s, **cells):
    s.run(FIRST, "goals", goals=[s.r.goals[0].model_copy(update=cells)])


# 질문


def test_first_question_points_at_the_gap():
    s, sent = analyzed(CLOSING, CLOSED, CLOSED_ANSWER)
    turn = s.r.entries[FIRST].turns[-1]
    assert turn.action == "ASK" and turn.reply == (
        "목표는 2시간 이하인데 실적은 2.5시간입니다. 목표보다 0.5시간 많았던 이유는 무엇인가요?"
    )
    assert asked(s) == ["원인"] and len(sent) == 1 and s.remaining_questions(FIRST) == 3


def test_questions_after_the_reason():
    reasons = {"cause": "전표 입력이 늦었습니다."}
    tried = reasons | {"response": "입력 순서를 바꿨습니다."}
    planned = tried | {"plan": "입력 마감을 하루 당기겠습니다."}
    s, _ = analyzed(CLOSING, CLOSED, CLOSED_ANSWER, *({**CLOSED_ANSWER, **cells} for cells in (reasons, tried, planned)))
    s.run(FIRST, text=reasons["cause"])
    assert "대응" in shown(s) and asked(s) == ["원인", "대응"]
    s.run(FIRST, text=tried["response"])
    assert shown(s) == "다음에 2시간 이하를 맞추려면 무엇을 바꾸실 계획인가요?"
    s.run(FIRST, text=planned["plan"])
    assert not shown(s) and asked(s) == ["원인", "대응", "계획"] and s.remaining_questions(FIRST) == 0
    for text in planned.values():
        assert text in s.r.entries[FIRST].body


@pytest.mark.parametrize("goal, plan", [
    (TRAINING, "다음에 40명 이상을 맞추려면 무엇을 바꾸실 계획인가요?"),
    (TRAINING | {"direction": "초과"}, "다음에 40명 초과를 맞추려면 무엇을 바꾸실 계획인가요?"),
    (TRAINING | {"kind": "늘린 양"}, "다음에 40명 이상 늘리기를 맞추려면 무엇을 바꾸실 계획인가요?"),
])  # fmt: skip
def test_plan_question_reads_naturally(goal, plan):
    kind = goal.get("kind", "도달할 값")
    s, _ = analyzed(goal, MISSED_LINES, {
        **MISSED_ANSWER, "cause": "홍보가 늦었습니다.", "response": "안내문을 새로 만들었습니다.",
        "actuals": [actual(1, "28", "명", "28명", kind)],
    })  # fmt: skip
    if card(s)["actual_guessed"]:
        s.run(FIRST, "actual", "28")
    assert shown(s) == plan


@pytest.mark.parametrize("direction, text", [("초과", "40명 초과"), ("미만", "40명 미만")])
def test_result_equal_to_the_target_has_no_zero_gap(direction, text):
    """'초과'나 '미만' 목표와 같은 실적은 미달이지만 차이가 0이다."""
    line = "신입 교육에 40명이 참여함"
    s, _ = analyzed(TRAINING | {"direction": direction}, [line], answer(
        item(1, achievement="신입 교육에 40명이 참여했습니다."), actuals=[actual(1, "40", "명", "40명")],
    ))  # fmt: skip
    # 목표값과 같은 실적은 먼저 확인한다
    assert judged(s) == ("40", "", "", "") and card(s)["actual_guessed"]
    s.run(FIRST, "actual", "40")
    assert card(s)["outcome"] == "미달" and card(s)["gap_text"] == "목표값과 같아 목표를 이루지 못했습니다"
    assert shown(s) == f"목표는 {text}인데 실적은 40명입니다. 목표를 이루지 못한 이유는 무엇인가요?"


def test_reached_card_does_not_ask_for_a_reason():
    s, _ = analyzed(TRAINING, REACHED_LINES, REACHED_ANSWER)
    assert judged(s) == ("43", "이룸", "목표를 이뤘습니다", "달성률 107.5%")
    assert not shown(s) and asked(s) == []
    # 행동이 없으면 업무가 아니라 행동부터 묻는다. 무슨 업무인지는 목표에 있다
    s, _ = analyzed(TRAINING, [REACHED_LINES[0]], {**REACHED_ANSWER, "items": REACHED_ANSWER["items"][:1], "competencies": []})
    assert shown(s) == "직접 어떤 일을 하셨나요?" and asked(s) == ["행동"]


@pytest.mark.parametrize("stage", STAGES[1:])
def test_downward_question_is_about_the_evaluatee(stage):
    s, _ = live(CLOSED_ANSWER, {**CLOSED_ANSWER, "cause": "전표 입력이 늦었습니다.", "response": "입력 순서를 바꿨습니다."})
    s.run(FIRST, "role", LEAD_ROLE)
    s.run(FIRST, "stage", stage)
    placed(s, [CLOSING], [CLOSED])
    s.run(FIRST, "analyze")
    why = shown(s)
    s.run(FIRST, text="전표 입력이 늦었습니다. 피평가자가 입력 순서를 바꿨습니다.")
    plan = shown(s)
    assert "2.5시간" in why and "0.5시간 많았던" in why and "2시간 이하" in plan and asked(s) == ["원인", "계획"]
    for text in (why, plan):
        assert "피평가자" in text and "하실" not in text and "바꾸실" not in text


def test_missing_actual_is_not_a_question():
    s, _ = analyzed(TRAINING, MADE, MADE_ANSWER)
    c = card(s)
    assert (c["needs_actual"], c["actual"], c["choices"], c["outcome"]) == (True, "", [], "")
    assert shown(s) == "그 뒤 어떤 변화가 있었나요?" and asked(s) == ["결과"]


def test_question_follows_the_judgement():
    """답하지 않은 이유 질문만 거두고, 이미 한 답은 남긴다. 거둔 질문은 세 번 한도에 세지 않는다."""
    cause = {**MISSED_ANSWER, "cause": "홍보가 1주 늦었습니다."}
    s, _ = missed(cause)
    s.run(FIRST, "analyze")
    assert shown(s) == WHY
    s.run(FIRST, "actual", "43")
    assert not shown(s) and asked(s) == []

    s, _ = missed(cause, {**REACHED_ANSWER, "cause": cause["cause"]})
    s.run(FIRST, "analyze")
    s.run(FIRST, text=cause["cause"])
    assert "대응" in shown(s)
    s.run(FIRST, "actual", "43")
    assert not shown(s) and asked(s) == ["원인"]
    assert cause["cause"] in [turn.message for turn in s.r.entries[FIRST].turns]
    s.run(FIRST, "analyze")
    # 다시 미달이 되면 답한 이유 다음부터 묻는다
    edited_goal(s, target="50")
    assert "대응" in shown(s) and asked(s) == ["원인", "대응"]


def test_skipped_question_is_not_asked_again():
    s, _ = missed()
    s.run(FIRST, "analyze")
    s.run(FIRST, "skip")
    edited_goal(s, target="50")
    assert not shown(s) and asked(s) == ["원인"]


def test_question_shows_the_new_target():
    s, sent = analyzed(TRAINING, REACHED_LINES, REACHED_ANSWER)
    edited_goal(s, target="50")
    assert shown(s) == "목표는 50명 이상인데 실적은 43명입니다. 목표보다 7명 적었던 이유는 무엇인가요?"
    edited_goal(s, target="60")
    assert "60명 이상" in shown(s) and "17명" in shown(s) and asked(s) == ["원인"]
    edited_goal(s, target="40")
    assert not shown(s) and asked(s) == [] and len(sent) == 1


def test_asked_ends_with_the_shown_question():
    """화면은 asked의 마지막 값으로 답 예시를 고른다."""
    s, _ = analyzed(
        CLOSING, CLOSED, CLOSED_ANSWER, {**CLOSED_ANSWER, "cause": "전표 입력이 늦었습니다."},
    )  # fmt: skip
    words = {"원인": "이유는 무엇", "대응": "대응이나 보완", "계획": "무엇을 바꾸실", "행동": "직접 어떤 일", "결과": "어떤 변화"}

    def check():
        assert not shown(s) or words[asked(s)[-1]] in shown(s)
        return shown(s)

    assert check()
    edited_goal(s, target="3")
    assert not check()
    edited_goal(s, target="1")
    assert "1.5시간" in check()
    s.run(FIRST, text="전표 입력이 늦었습니다.")
    assert "대응이나 보완" in check()
    edited_goal(s, target="3")
    assert not check()


@pytest.mark.parametrize("when", ["분석", "답"])
def test_conflict_is_shown_as_the_last_turn(when):
    conflict = {**MISSED_ANSWER, "conflict": True}
    s, _ = missed(conflict) if when == "답" else cards([TRAINING], [MISSED_LINES], conflict)
    s.run(FIRST, "analyze")
    if when == "답":
        s.run(FIRST, text="참여한 사람은 35명이었습니다.")
    assert api.view(s)["review"].experiences[s.r.entries[FIRST].source].conflict
    turn = s.r.entries[FIRST].turns[-1]
    assert (turn.action, turn.reply) == ("PARTIAL", CONFLICT_REPLY)


@pytest.mark.parametrize("typed, again, outcome", [("43", REACHED_ANSWER, "이룸"), ("28", MISSED_ANSWER, "미달")])
def test_typed_actual_settles_a_conflict(typed, again, outcome):
    s, sent = missed({**MISSED_ANSWER, "conflict": True}, again)
    s.run(FIRST, "analyze")
    s.run(FIRST, text="참여한 사람은 35명이었습니다.")
    s.run(FIRST, "actual", typed)
    assert not work(s, FIRST).conflict and s.pending_analysis() == [FIRST] and judged(s)[:2] == (typed, outcome)
    s.run(FIRST, "analyze")
    assert len(sent) == 3 and s.pending_analysis() == [] and f"실적은 {typed}명" in written(s)


def test_confirmed_actual_ends_the_conflict():
    """적은 실적은 AI에 보내지 않아 AI가 또 충돌이라고 답할 수 있다. 새 답이 없으면 적은 실적으로 쓴다."""
    conflict = {**MISSED_ANSWER, "conflict": True}
    s, sent = cards([TRAINING], [MISSED_LINES], conflict, conflict, conflict)
    s.run(FIRST, "analyze")
    s.run(FIRST, "actual", "28")
    s.run(FIRST, "analyze")
    assert len(sent) == 2 and s.pending_analysis() == [] and not work(s, FIRST).conflict
    assert judged(s)[:2] == ("28", "미달") and MISSED in written(s) and "안내문을 새로 만들었습니다." in written(s)
    # 새 답을 보낸 요청의 충돌은 알린다
    s.run(FIRST, text="참여한 사람은 35명이었습니다.")
    assert work(s, FIRST).conflict and s.r.entries[FIRST].turns[-1].reply == CONFLICT_REPLY


def test_answers_of_a_card_keep_the_questions_going():
    """AI가 답마다 한 일을 다시 써도 다음 질문을 묻는다."""
    again = {
        **MISSED_ANSWER, "cause": "홍보가 늦었습니다.",
        "items": [MISSED_ANSWER["items"][0], item(2, "새 안내문을 만들었습니다.")],
    }  # fmt: skip
    s, _ = missed(again)
    s.run(FIRST, "analyze")
    s.run(FIRST, text="홍보가 늦었습니다.")
    assert "대응" in shown(s) and asked(s) == ["원인", "대응"]


# 판정


@pytest.mark.parametrize("goal, line, value, unit, rate", [
    (TRAINING, "신입 교육에 28명이 참여함", "28", "명", "달성률 70%"),
    (CLOSING, "월 마감을 2.5시간에 끝냄", "2.5", "시간", ""),
    ({"text": "누락 0건", "name": "누락", "target": "0", "unit": "건", "direction": "이하"}, "누락 2건 발생함", "2", "건", ""),
    # 반올림하면 100%이지만 이루지 못했다
    ({"text": "처리 10,000건", "name": "처리", "target": "10,000", "unit": "건"}, "신청서 9,996건 처리함", "9,996", "건", "달성률 99.9%"),
])  # fmt: skip
def test_rate_is_shown_only_when_higher_is_better(goal, line, value, unit, rate):
    s, _ = analyzed(goal, [line], answer(item(1, achievement=line), actuals=[actual(1, value, unit, value + unit)]))
    assert card(s)["outcome"] == "미달" and card(s)["rate_text"] == rate


@pytest.mark.parametrize("goal, value, unit, gap", [
    (TRAINING | {"target": "1,200"}, "1,000.5", "명", "목표보다 199.5명 적습니다"),
    ({"text": "이수율 90%", "name": "이수율", "target": "90", "unit": "%"}, "85", "%", "목표보다 5%p 적습니다"),
    ({"text": "오류율 0.3% 이하", "name": "오류율", "target": "0.3", "unit": "%", "direction": "이하"}, "0.4", "%",
     "목표보다 0.1%p 많습니다"),
])  # fmt: skip
def test_gap_is_exact(goal, value, unit, gap):
    line = f"실제 값은 {value}{unit}"
    s, _ = analyzed(goal, [line], answer(item(1, achievement=f"{line}입니다."), actuals=[actual(1, value, unit, value + unit)]))
    assert card(s)["gap_text"] == gap


def test_unconfirmed_card_asks_in_the_cell():
    goal, line = CLOSING, "월 마감을 두 시간 반에 끝냄"
    s, sent = analyzed(goal, [line, CLOSED[1]], answer(
        item(1, achievement="월 마감을 두 시간 반에 끝냈습니다."), item(2, "전표 점검표를 만들었습니다."),
        actuals=[actual(1, "2.5", "시간", "두 시간 반")],
    ))  # fmt: skip
    assert card(s)["actual_guessed"] and judged(s) == ("2.5", "", "", "")
    assert "이유" not in shown(s) and "원인" not in asked(s) and not card(s)["needs_actual"]
    s.run(FIRST, "actual", "2.5")
    assert judged(s) == ("2.5", "미달", "목표보다 0.5시간 많습니다", "") and not card(s)["actual_guessed"]
    assert "0.5시간 많았던 이유" in shown(s) and len(sent) == 1 and s.pending_analysis() == []
    assert "목표 2시간 이하 대비 실적은 2.5시간" in written(s)


def test_confirming_the_goal_in_the_cell_needs_no_ai():
    """화면은 목표의 '맞습니다'에 본 값을 그대로 guessed만 끄고 보낸다."""
    s, sent = analyzed(TRAINING | {"guessed": True}, MISSED_LINES, MISSED_ANSWER)
    assert judged(s) == ("28", "", "", "") and "이유" not in shown(s)
    edited_goal(s, guessed=False)
    assert judged(s) == ("28", "미달", "목표보다 12명 적습니다", "달성률 70%")
    assert shown(s) == WHY and len(sent) == 1


def test_missed_note_waits_for_confirmation():
    line = "월 마감을 두 시간 반에 끝내 목표 달성"
    first = answer(item(1, "월 마감을 두 시간 반에 끝냈습니다."), actuals=[actual(1, "2.5", "시간", "두 시간 반")])
    s, _ = analyzed(CLOSING, [line], first, first)
    waiting = "'목표 달성'이라고 적으신 말은 목표와 실적을 확인할 때까지 초안에서 뺍니다."
    assert card(s)["actual_guessed"] and card(s)["notes"] == [waiting] and "달성" not in written(s)
    s.run(FIRST, "actual", "2.5")
    assert card(s)["notes"] == [CLAIMED] and "달성" not in written(s)
    # 이룬 값으로 고치면 안내도 사라진다
    edited_goal(s, target="3")
    assert card(s)["notes"] == [] and card(s)["outcome"] == "이룸"


# 실적 고치기


def test_actual_cell_takes_a_plain_number():
    s, _ = analyzed(CLOSING, MADE, MADE_ANSWER)
    s.run(FIRST, "actual", "2.5시간")
    assert card(s)["actual"] == "2.5" and card(s)["outcome"] == "미달"
    before = snapshot(s)
    for text in ("두 시간 반", "약 2", "90분", "2~3", "빠름", "010-1234-5678"):
        with pytest.raises(ValueError) as error:
            s.run(FIRST, "actual", text)
        assert "숫자만" in str(error.value) or "민감정보" in str(error.value) or "전화번호" in str(error.value), text
        assert snapshot(s) == before


def test_actual_is_kept_in_the_unit_of_the_goal():
    s, _ = analyzed({"text": "매출 1억원", "name": "매출", "target": "100,000,000", "unit": "원"}, MADE, MADE_ANSWER)
    s.run(FIRST, "actual", "1.2억")
    assert judged(s)[:2] == ("120,000,000", "이룸")


def test_actual_needs_a_target_and_work():
    s, _ = cards([QUALITY, TRAINING], [MADE, ()], MADE_ANSWER)
    s.run(FIRST, "analyze")
    for key in (FIRST, SECOND, SHARING, O):
        with pytest.raises(ValueError):
            s.run(key, "actual", "3")
    c = card(s)
    assert (c["goal_text"], c["actual"], c["choices"], c["needs_actual"], c["outcome"]) == ("", "", [], False, "")


def test_typed_actual_without_an_old_number_needs_no_ai():
    """줄에 바꿀 수치가 없으면 문장도 그대로다."""
    s, sent = analyzed(TRAINING, MADE, MADE_ANSWER)
    s.run(FIRST, "actual", "28")
    assert judged(s)[:2] == ("28", "미달") and s.pending_analysis() == [] and len(sent) == 1
    assert written(s).count(MISSED) == 2 and "안내문을 새로 만들었습니다." in written(s)
    assert shown(s) == WHY and asked(s) == ["원인"]
    s.run(FIRST, "actual", "")
    assert card(s)["needs_actual"] and judged(s) == ("", "", "", "") and "28" not in written(s)
    assert "실적은" not in written_text(work(s, FIRST)) and shown(s) == "그 뒤 어떤 변화가 있었나요?"


@pytest.mark.parametrize("value, outcome, sentence", [
    ("31", "미달", "목표 40명 이상 대비 실적은 31명으로 목표에 미치지 못했습니다."), ("43명", "이룸", REACHED),
])  # fmt: skip
@pytest.mark.parametrize("stubborn", [True, False])
@pytest.mark.parametrize("mock", [True, False])
def test_typed_actual_replaces_the_old_number(value, outcome, sentence, stubborn, mock):
    number = value.removesuffix("명")
    line = f"신입 교육에 {number}명이 참여했습니다."
    fresh = answer(item(1, achievement=line), item(2, "안내문을 새로 만들었습니다."), actuals=[actual(1, "28", "명", "28명")])
    # 앞의 답을 되풀이하는 AI다
    again = [MISSED_ANSWER, MISSED_ANSWER] if stubborn else [fresh]
    s = ReviewService() if mock else live(MISSED_ANSWER, *again)[0]
    placed(s, [TRAINING], [(MISSED_LINES[0], "안내문을 작성함")] if mock else [MISSED_LINES])
    s.run(FIRST, "analyze")
    s.run(FIRST, "accept")
    s.run(FIRST, "actual", value)
    assert judged(s)[:2] == (number, outcome) and s.pending_analysis() == [FIRST]
    assert s.r.entries[FIRST].status == "NEEDS_REVIEW"
    assert s.r.lines[0].text == card(s)["lines"][0]["quote"] == f"신입 교육에 {number}명이 참여함"
    for op in ("confirm", "accept"):
        with pytest.raises(ValueError, match="분석이 끝난 뒤 확정하세요."):
            s.run(FIRST, op)
    s.run(FIRST, "analyze")
    assert judged(s)[:2] == (number, outcome) and not card(s)["actual_guessed"]
    assert written(s).startswith(sentence)
    lines = [line["quote"] + line["text"] for line in card(s)["lines"]]
    for text in (written(s), str(lines), str([line.text for line in s.r.lines]), written_text(work(s, FIRST))):
        assert "28" not in text
    s.run(FIRST, "accept")


def test_typing_twice_keeps_only_the_last_number():
    s, _ = missed(REACHED_ANSWER)
    s.run(FIRST, "analyze")
    for value in ("31", "35"):
        s.run(FIRST, "actual", value)
    assert s.r.lines[0].text == "신입 교육에 35명이 참여함"
    assert [text for text in written_text(work(s, FIRST)).split("\n") if "실적은" in text] == ["실적은 35명입니다."]


def test_number_that_cannot_be_replaced_is_told():
    """'두 시간 반'은 앱이 2.5로 읽지 못해 줄에서 바꿀 수 없다. 줄은 그대로 두고 알린다."""
    line = "월 마감을 두 시간 반에 끝냄"
    s, sent = analyzed(CLOSING, [line], answer(
        item(1, achievement="월 마감을 두 시간 반에 끝냈습니다."), actuals=[actual(1, "2.5", "시간", "두 시간 반")],
    ))  # fmt: skip
    s.run(FIRST, "actual", "1.5")
    assert judged(s)[:2] == ("1.5", "이룸") and s.r.lines[0].text == line and len(sent) == 1
    assert "옛 수치가 남아 있습니다" in s.notice


@pytest.mark.parametrize("second, texts", [
    ("28명에게만 안내 메일이 갔습니다.", ["신입 교육에 28명이 참여했습니다.", "28명에게만 안내 메일이 갔습니다."]),
    ("안내 메일이 늦게 갔습니다.", ["신입 교육에 31명이 참여했습니다.", "안내 메일이 늦게 갔습니다."]),
])  # fmt: skip
def test_only_one_text_is_renumbered(second, texts):
    """실적을 답에서 읽었고 같은 수가 답 둘에 있으면 어느 것이 실적인지 몰라 둘 다 둔다."""
    read = MADE_ANSWER | {"actuals": [actual(0, "28", "명", "28명")]}
    s, _ = analyzed(TRAINING, MADE, MADE_ANSWER, read, read)
    s.run(FIRST, text="신입 교육에 28명이 참여했습니다.")
    s.run(FIRST, text=second)
    assert judged(s)[:2] == ("28", "미달")
    s.run(FIRST, "actual", "31")
    assert work(s, FIRST).said[-2:] == texts and judged(s)[:2] == ("31", "미달")
    assert ("옛 수치가 남아 있습니다" in s.notice) == ("28" in str(texts))


@pytest.mark.parametrize("mock", [True, False])
def test_old_actual_left_in_a_text_is_told(mock):
    why = "홍보가 늦어 28명만 참여했습니다."
    again = {**MISSED_ANSWER, "cause": why}
    s = ReviewService() if mock else live(MISSED_ANSWER, again, again)[0]
    placed(s, [TRAINING], [(MISSED_LINES[0], "안내문을 작성함")] if mock else [MISSED_LINES])
    s.run(FIRST, "analyze")
    s.run(FIRST, text=why)
    s.run(FIRST, "actual", "31")
    # 실적을 읽은 줄만 바꾸고, 이유에 남은 28명은 알린다
    assert s.r.lines[0].text == "신입 교육에 31명이 참여함" and why in str(work(s, FIRST)) and "옛 수치가 남아 있습니다" in s.notice


@pytest.mark.parametrize("when", ["분석 전", "분석 뒤"])
def test_line_that_says_another_actual_is_noted(when):
    """줄에 다른 실적이 적혀 있으면 다시 분석하고 맞다고 확인한 뒤에도 카드에서 알린다."""
    line = "신입 교육에 28명 신청, 28명 참여"
    first = answer(item(1, achievement="신입 교육에 28명이 신청하고 28명이 참여했습니다."), actuals=[actual(1, "28", "명", "28명 참여")])
    again = {**first, "items": [*first["items"], item(2, "안내문을 새로 만들었습니다.")]}
    s, _ = cards([TRAINING], [[line]], *([first] if when == "분석 뒤" else []), again)
    if when == "분석 뒤":
        s.run(FIRST, "analyze")
    s.run(FIRST, "actual", "31")
    # 분석하기 전에는 줄의 실적을 아직 읽지 않았다
    assert ("옛 수치가 남아 있습니다" in s.notice) == (when == "분석 뒤") and s.r.lines[0].text == line
    note = "한 일에는 실적이 28명으로 적혀 있습니다"
    s.run(FIRST, "lines", lines=[*s.r.lines, WorkLine(text="안내문을 새로 만듦", place=s.r.goals[0].id)])
    s.run(FIRST, "analyze")
    assert note in card(s)["notes"] and card(s)["actual"] == "31"
    s.run(FIRST, "actual", "31")
    assert note in card(s)["notes"] and judged(s)[:2] == ("31", "미달")
    # 줄의 값으로 되돌리면 알릴 것이 없다
    s.run(FIRST, "actual", "28")
    assert card(s)["notes"] == []


def test_place_that_is_not_the_actual_is_not_noted():
    """AI가 정원이라고 답한 40명은 한 일에 적은 실적이 아니다."""
    s, _ = analyzed(TRAINING, ["정원 40명 강의실을 예약함"], answer(
        item(1, "정원 40명 강의실을 예약했습니다."), actuals=[actual(1, "40", "명", "40명", of="대상이나 정원")],
    ))  # fmt: skip
    s.run(FIRST, "actual", "28")
    assert card(s)["notes"] == []


def test_doubtful_reading_never_rewrites_the_line():
    """확인 요청이 붙은 값은 실적인지 모르므로, 다른 값을 적어도 한 일의 수치를 바꾸지 않는다."""
    s, sent = analyzed(CONTRACT, HALVES, HALVES_ANSWER | {"actuals": HALVES_ANSWER["actuals"][1:]})
    assert card(s)["actual_guessed"] and card(s)["actual"] == "20"
    s.run(FIRST, "actual", "32")
    assert [line.text for line in s.r.lines] == [*HALVES] and work(s, FIRST).said[:2] == [*HALVES]
    assert judged(s)[:2] == ("32", "이룸") and "옛 수치가 남아 있습니다" in s.notice
    assert s.pending_analysis() == [] and len(sent) == 1
    assert "12건" in written(s) and "20건" in written(s)
    # 확인을 마친 값을 다시 고치는 것은 정정이 아니라 새로 적는 것이다
    s.run(FIRST, "actual", "33")
    assert [line.text for line in s.r.lines] == [*HALVES]

    # 목표값과 같아 확인을 요청한 정원도 그대로 둔다
    room = ("정원 40명 강의실을 예약함", "안내문을 새로 만듦")
    s, _ = analyzed(TRAINING, room, answer(
        item(1, "정원 40명 강의실을 예약했습니다."), item(2, "안내문을 새로 만들었습니다."), actuals=[actual(1, "40", "명", "40명")],
    ))  # fmt: skip
    assert card(s)["actual_guessed"] and card(s)["actual"] == "40"
    s.run(FIRST, "actual", "28")
    assert [line.text for line in s.r.lines] == [*room] and "정원 40명" in written(s) and judged(s)[1] == "미달"


def test_typed_actual_leaves_with_its_line():
    """고친 실적은 그 줄의 것이다. 줄을 다시 고치면 새 줄에서 읽는다."""
    s, _ = missed(REACHED_ANSWER)
    s.run(FIRST, "analyze")
    s.run(FIRST, "actual", "31")
    first, second = s.r.lines
    s.run(FIRST, "lines", lines=[first.model_copy(update={"text": REACHED_LINES[0]}), second])
    s.run(FIRST, "analyze")
    assert judged(s)[:2] == ("43", "이룸") and "31" not in str(work(s, FIRST).said) + written(s)


def test_typed_actual_that_differs_from_new_lines_is_asked():
    """줄에 없던 실적을 적은 뒤, 다른 수치가 든 줄을 더했다. 적은 값을 남기고 맞는지 묻는다."""
    added = answer(
        MADE_ANSWER["items"][0], item(2, achievement="하반기에 35명이 참여했습니다."), actuals=[actual(2, "35", "명", "35명")],
    )  # fmt: skip
    s, _ = analyzed(TRAINING, MADE, MADE_ANSWER, added)
    s.run(FIRST, "actual", "28")
    s.run(FIRST, "lines", lines=[*s.r.lines, WorkLine(text="하반기 35명 참여함", place=s.r.goals[0].id)])
    s.run(FIRST, "analyze")
    assert card(s)["actual_guessed"] and judged(s) == ("28", "", "", "")


def test_typed_actual_can_be_corrected_in_an_answer():
    fixed = answer(
        item(1, achievement="신입 교육에 35명이 참여했습니다."), item(2, "안내문을 새로 만들었습니다."),
        actuals=[actual(1, "35", "명", "35명")], cause="홍보가 늦었습니다.",
    )  # fmt: skip
    kept = {**fixed, "items": [item(1, achievement="신입 교육에 31명이 참여했습니다."), fixed["items"][1]]}
    s, _ = missed({**kept, "actuals": [actual(1, "31", "명", "31명")]}, fixed)
    s.run(FIRST, "analyze")
    s.run(FIRST, "actual", "31")
    s.run(FIRST, "analyze")
    assert judged(s)[:2] == ("31", "미달")
    s.run(FIRST, text="참여한 사람은 31명이 아니라 35명입니다. 홍보가 늦었습니다.")
    assert judged(s)[:2] == ("35", "미달") and "35명" in written(s) and "31명" not in written(s)


def test_choices_and_sum():
    s, _ = analyzed(CONTRACT, HALVES, HALVES_ANSWER)
    c = card(s)
    assert c["choices"] == [
        {"value": "12", "label": "12건"}, {"value": "20", "label": "20건"}, {"value": "32", "label": "합계 32건"},
    ]  # fmt: skip
    assert (c["actual"], c["needs_actual"], c["outcome"], c["actual_hint"]) == ("", True, "", "")


def test_same_choice_is_shown_once():
    lines = ("상반기 12건 계약함", "하반기 12건 계약함")
    s, _ = analyzed(CONTRACT, lines, answer(
        *(item(n, achievement=f"{half}에 12건을 계약했습니다.") for n, half in ((1, "상반기"), (2, "하반기"))),
        actuals=[actual(n, "12", "건", "12건") for n in (1, 2)],
    ))  # fmt: skip
    assert [choice["label"] for choice in card(s)["choices"]] == ["12건", "합계 24건"]


def test_percentages_have_no_sum():
    goal = {"text": "이수율 90%", "name": "이수율", "target": "90", "unit": "%"}
    s, _ = analyzed(goal, ("상반기 이수율 80%", "하반기 이수율 95%"), answer(
        item(1, achievement="상반기 이수율은 80%입니다."), item(2, achievement="하반기 이수율은 95%입니다."),
        actuals=[actual(1, "80", "%", "80%"), actual(2, "95", "%", "95%")],
    ))  # fmt: skip
    assert [choice["label"] for choice in card(s)["choices"]] == ["80%", "95%"]


def test_choosing_one_of_equal_values_keeps_the_other_line():
    lines = ["상반기 12건 계약함", "하반기 12건 계약함"]
    first = answer(item(1, "상반기 12건 계약했습니다."), item(2, "하반기 12건 계약했습니다."),
                   actuals=[actual(1, "12", "건", "12건"), actual(2, "12", "건", "12건")])  # fmt: skip
    s, sent = analyzed(CONTRACT, lines, first)
    s.run(FIRST, "actual", "12")
    assert "실적은 12건" in written(s) and "하반기 12건 계약했습니다." in written(s)
    s.run(FIRST, "actual", "24")
    assert "실적은 24건" in written(s) and all(f"{half}기 12건 계약했습니다." in written(s) for half in ("상반", "하반"))
    assert len(sent) == 1


def test_choosing_a_choice_needs_no_ai():
    added = {**HALVES_ANSWER, "items": [*HALVES_ANSWER["items"], item(3, "계약서 양식을 고쳤습니다.")],
             "actuals": [*HALVES_ANSWER["actuals"], actual(0, "32", "건", "32건")]}  # fmt: skip
    s, sent = analyzed(CONTRACT, HALVES, HALVES_ANSWER, added)
    before = card(s)["choices"]
    s.run(FIRST, "actual", "32")
    assert judged(s) == ("32", "이룸", "목표를 이뤘습니다", "달성률 106.7%")
    assert "실적은 32건" in s.r.entries[FIRST].body and s.pending_analysis() == [] and len(sent) == 1
    # 고른 뒤에도 바꿔 고를 수 있다. 고르는 것은 고치는 것이 아니라 알리지 않는다
    s.run(FIRST, "actual", "12")
    s.run(FIRST, "actual", "20")
    assert s.notice == ""
    s.run(FIRST, "actual", "12")
    assert card(s)["choices"] == before and judged(s)[:2] == ("12", "미달") and "18건 적었던" in shown(s)
    s.run(FIRST, "actual", "32")
    s.run(FIRST, "accept")
    assert s.r.entries[FIRST].status == "CONFIRMED" and len(sent) == 1
    # 줄을 더해 다시 분석해도 고른 값과 후보가 그대로다. 고른 값은 후보로 다시 세지 않는다
    s.run(FIRST, "lines", lines=[*s.r.lines, WorkLine(text="계약서 양식을 고침", place=s.r.goals[0].id)])
    s.run(FIRST, "analyze")
    assert card(s)["choices"] == before and card(s)["actual"] == "32" and not card(s)["actual_guessed"]


def test_typing_beside_choices_leaves_the_lines():
    """후보가 여럿이면 적은 값이 어느 줄의 정정인지 모른다."""
    s, sent = analyzed(CONTRACT, HALVES, HALVES_ANSWER)
    s.run(FIRST, "actual", "12")
    s.run(FIRST, "actual", "35")
    assert [line.text for line in s.r.lines] == [*HALVES] and judged(s)[:2] == ("35", "이룸") and len(sent) == 1


def test_hand_written_card_can_be_accepted_after_a_typed_actual():
    """분석이 계속 실패해도 직접 써서 끝낼 수 있다."""
    s, _ = cards([TRAINING], [MISSED_LINES], *[httpx.ConnectError("끊김")] * 3)

    def fail():
        with pytest.raises(RuntimeError):
            s.run(FIRST, "analyze")
        assert s.pending_analysis() == [FIRST]

    fail()
    s.run(FIRST, "edit", "신입 교육에 28명이 참여했습니다. 안내문을 새로 만들었습니다.")
    s.run(FIRST, "actual", "31")
    assert judged(s)[:2] == ("31", "미달")
    fail()
    s.run(FIRST, "edit", "목표 40명 이상 대비 실적은 31명으로 목표에 미치지 못했습니다. 안내문을 새로 만들었습니다.")
    fail()
    s.run(FIRST, "accept")
    assert s.r.entries[FIRST].status == "CONFIRMED"


def test_hand_written_text_stays_until_it_is_replaced():
    """직접 고친 글은 실적을 고쳐도 앱 문장만 바뀌고, 새 초안은 제안으로 나온다."""
    s, _ = missed(REACHED_ANSWER)
    s.run(FIRST, "analyze")
    s.run(FIRST, "edit", f"{MISSED} 제가 안내문을 새로 만들었습니다.")
    s.run(FIRST, "actual", "43")
    mine = f"{REACHED} 제가 안내문을 새로 만들었습니다."
    assert (s.r.entries[FIRST].body, s.r.entries[FIRST].proposal) == (mine, "")
    s.run(FIRST, "analyze")
    assert s.r.entries[FIRST].body == mine and s.r.entries[FIRST].proposal.startswith(REACHED)


# 실적 칸의 안내


def test_actual_of_another_kind():
    s, _ = analyzed(SHORTENED, ["처리를 2시간에 끝냄"], answer(
        item(1, achievement="처리를 2시간에 끝냈습니다."), actuals=[actual(1, "2", "시간", "2시간")],
    ))  # fmt: skip
    c = card(s)
    assert (c["outcome"], c["actual"], c["needs_actual"]) == ("", "", True)
    assert c["actual_hint"] == "줄인 양을 적어 주세요"
    s.run(FIRST, "actual", "1.5")
    assert card(s)["actual_hint"] == "" and "목표 1시간 이상 줄이기 대비 실적은 1.5시간" in written(s)

    s, _ = analyzed(CLOSING, ["월 마감을 1시간 단축함"], answer(
        item(1, achievement="월 마감을 1시간 단축했습니다."), actuals=[actual(1, "1", "시간", "1시간", "줄인 양")],
    ))  # fmt: skip
    assert card(s)["actual_hint"] == "바뀐 양 말고 실제 값을 적어 주세요" and card(s)["outcome"] == ""


def test_actual_in_another_unit_is_explained():
    """앱이 바꿔 계산하지 않는다."""
    s, _ = analyzed(CLOSING, ["월 마감을 90분에 끝냄"], answer(
        item(1, achievement="월 마감을 90분에 끝냈습니다."), actuals=[actual(1, "90", "분", "90분")],
    ))  # fmt: skip
    c = card(s)
    assert (c["actual"], c["needs_actual"], c["outcome"]) == ("", True, "")
    assert c["actual_hint"] == "한 일에는 90분으로 적혀 있습니다. 시간으로 적어 주세요."
    s.run(FIRST, "actual", "1.5")
    assert card(s)["actual_hint"] == "" and card(s)["outcome"] == "이룸"


def test_cleared_actual_in_the_same_unit_has_no_hint():
    """단위가 같은 수를 지웠으면 '28명으로 적혀 있습니다. 명으로 적어 주세요.'라고 하지 않는다."""
    s, _ = analyzed(TRAINING, MISSED_LINES, MISSED_ANSWER)
    s.run(FIRST, "actual", "")
    assert (card(s)["actual"], card(s)["needs_actual"], card(s)["actual_hint"]) == ("", True, "")


def test_goal_without_a_unit_has_no_unit_hint():
    """단위 칸이 빈 목표에서 실적을 지워도 카드가 나온다."""
    s, _ = analyzed(TRAINING | {"unit": ""}, MISSED_LINES, MISSED_ANSWER)
    s.run(FIRST, "actual", "")
    assert (card(s)["actual"], card(s)["actual_hint"]) == ("", "")


@pytest.mark.parametrize("change", [{"unit": "시간"}, {"kind": "늘린 양"}])
@pytest.mark.parametrize("typed", ["31", "28"])
def test_unit_change_drops_the_typed_actual(change, typed):
    """옛 단위로 적은 실적으로 판정하지 않는다. 값은 남기고 맞는지 묻는다."""
    s, _ = missed(MISSED_ANSWER)
    s.run(FIRST, "analyze")
    s.run(FIRST, "actual", typed)
    edited_goal(s, **change)
    assert card(s)["actual_guessed"] and judged(s) == (typed, "", "", "") and "대비" not in written(s)
    s.run(FIRST, "actual", typed)
    unit = change.get("unit", "명")
    assert judged(s)[:3] == (typed, "미달", f"목표보다 {40 - int(typed)}{unit} 적습니다")
    assert f"실적은 {typed}{unit}입니다." in written_text(work(s, FIRST))


def test_unit_change_before_the_analysis_drops_the_actual():
    """다시 분석하기 전이라 새 단위로 읽은 실적이 없다."""
    s, _ = missed()
    s.run(FIRST, "analyze")
    s.run(FIRST, "lines", lines=[*s.r.lines, WorkLine(text="강의를 진행함", place=s.r.goals[0].id)])
    assert card(s)["actual"] == "28"
    edited_goal(s, unit="시간")
    assert judged(s) == ("", "", "", "")


@pytest.mark.parametrize("mock", [True, False])
def test_actual_only_card_is_not_asked_for_a_result(mock):
    line, said = "월 마감을 1.5시간에 끝냄", "제가 전표 점검표를 작성했습니다."
    first = answer(item(1, "월 마감을 1.5시간에 끝냈습니다.", action=""), actuals=[actual(1, "1.5", "시간", "1.5시간")])
    s = ReviewService() if mock else live(first, {**first, "items": [item(1, said)]})[0]
    placed(s, [CLOSING], [[line]])
    s.run(FIRST, "analyze")
    assert asked(s) == ["행동"]
    s.run(FIRST, text=said)
    assert "결과" not in asked(s) and "변화" not in shown(s) and s.r.entries[FIRST].quality == "SUFFICIENT"


# 줄이 없는 카드


@pytest.mark.parametrize("mock", [True, False])
def test_actual_is_read_from_an_answer_in_an_empty_card(mock):
    """줄이 없는 카드에 답한 말은 한 일 줄이 된다."""
    s = ReviewService() if mock else live(answer(
        item(1, achievement="신입 교육에 28명이 참여했습니다."), actuals=[actual(1, "28", "명", "28명")],
    ))[0]  # fmt: skip
    placed(s, [TRAINING], [()])
    s.run(FIRST, text="신입 교육에 28명이 참여함")
    assert [(line.text, line.place) for line in s.r.lines] == [("신입 교육에 28명이 참여함", s.r.goals[0].id)]
    assert s.pending_analysis() == [FIRST]
    s.run(FIRST, "analyze")
    assert judged(s)[:2] == ("28", "미달") and written(s).startswith(MISSED)


def test_long_answer_in_an_empty_card_is_refused_kindly():
    s, _ = cards([TRAINING], [()])
    with pytest.raises(ValueError, match="한 줄은 1,000자까지"):
        s.run(FIRST, text="가" * 1001)


def test_work_typed_in_an_empty_card():
    """줄 없는 목표에 한 줄을 적어 역량 추천까지 간다."""
    s, _ = cards([TRAINING], [()], MISSED_ANSWER | {"items": MISSED_ANSWER["items"][:1], "competencies": []}, {
        **MISSED_ANSWER, "cause": "홍보가 늦었습니다.",
    })  # fmt: skip
    assert card(s)["lines"] == [] and s.pending_analysis() == []
    s.run(FIRST, "lines", lines=[WorkLine(text=MISSED_LINES[0], place=s.r.goals[0].id)])
    assert s.pending_analysis() == [FIRST]
    s.run(FIRST, "analyze")
    assert written(s).startswith(MISSED)
    s.run(FIRST, "lines", lines=[*s.r.lines, WorkLine(text=MISSED_LINES[1], place=s.r.goals[0].id)])
    s.run(FIRST, "analyze")
    s.run(FIRST, "accept")
    found = api.view(s)["competency_recommendations"]["items"]
    assert SHARING in [row["competency"] for row in found if row["status"] != "none"]


# 카드 응답


def test_card_notes():
    line = "신입 교육 목표 30명 대비 28명이 참여해 목표 달성"
    first = answer(
        item(1, achievement="신입 교육에 28명이 참여했습니다."), item(2, "안내문을 새로 만들었습니다."),
        actuals=[actual(1, "28", "명", "28명이")],
    )  # fmt: skip
    s, _ = analyzed(TRAINING, [line, MISSED_LINES[1]], first, first)
    if card(s)["actual_guessed"]:
        s.run(FIRST, "actual", "28")
    only_new = "메모에는 목표가 30명으로 적혀 있습니다. 초안에는 고친 목표만 썼습니다"
    assert card(s)["notes"] == [only_new, CLAIMED] and "30명" not in written(s)
    # 목록의 목표와 같거나 단위가 다른 목표는 알리지 않는다
    s, _ = analyzed(TRAINING, ["신입 교육 목표 40명 중 28명 참여", "목표 3회 강의를 진행함"], first, first)
    assert card(s)["notes"] == []


def test_card_carries_its_lines():
    s, _ = analyzed(TRAINING, MISSED_LINES, MISSED_ANSWER)
    c = card(s)
    assert (c["goal_id"], c["goal_text"], c["unit"]) == (s.r.goals[0].id, "40명 이상", "명")
    assert [(line["id"], line["quote"], line["status"]) for line in c["lines"]] == [
        (line.id, line.text, "included") for line in s.r.lines
    ]
    assert set(c["lines"][0]) == {"id", "quote", "text", "status", "values"}


def test_card_has_the_cells_the_screen_reads():
    """web/src/api.ts의 Card와 같은 칸이다."""
    source = (Path(__file__).resolve().parents[2] / "web/src/api.ts").read_text(encoding="utf-8")
    body = source.split("export type Card = {")[1].split("\n};")[0]
    cells = {line.split(":")[0].strip().rstrip("?") for line in body.splitlines() if line.startswith("  ") and "//" not in line and ":" in line}
    s, _ = cards([TRAINING], [()])
    assert set(card(s)) == cells
    s.run(FIRST, "lines", lines=[WorkLine(text="회의실을 정리함", place=OFF_GOAL)])
    c = card(s, SECOND)
    assert set(c) == cells and (c["goal_id"], c["goal_text"], c["needs_actual"]) == (OFF_GOAL, "", False)


def test_review_without_goals_has_no_cards():
    data = api.view(ReviewService())
    assert data["cards"] == {} and data["goals_text"] == ""


def test_changing_the_target_rejudges_without_ai():
    s, sent = analyzed(TRAINING, REACHED_LINES, REACHED_ANSWER)
    s.run(FIRST, "accept")
    edited_goal(s, target="50")
    assert s.r.entries[FIRST].status == "NEEDS_REVIEW" and len(sent) == 1
    assert "목표 50명 이상 대비 실적은 43명" in s.r.entries[FIRST].body
    assert judged(s) == ("43", "미달", "목표보다 7명 적습니다", "달성률 86%") and card(s)["goal_text"] == "50명 이상"


# API


@pytest.fixture
def client():
    browser = TestClient(api.app)
    browser.get("/api/review")
    return browser


def test_private_fields_stay_out(client, caplog):
    caplog.set_level("DEBUG")
    send(client, "goals_read", text="신입 교육 참여 40명 이상")
    send(client, "sort", text="목표: 신입 교육 참여 40명 이상\n- 신입 교육에 28명이 참여해 목표 달성\n- 안내문을 작성함")
    send(client, "analyze")
    data = send(client, "actual", text="31")
    data = send(client, "analyze")
    text = json.dumps(data, ensure_ascii=False)
    for name in ("actuals", "said", "claim_dropped", "actual_by_user", "memo_units", '"gap"'):
        assert name not in text, name
    assert data["cards"][FIRST]["actual"] == "31" and data["goals_text"]
    for word in ("교육", "안내문", "31", "목표 달성"):
        assert word not in caplog.text


def test_actual_over_the_api(client):
    send(client, "goals_read", text="월 마감 처리 시간 2시간 이하")
    send(client, "sort", text="목표: 월 마감 처리 시간 2시간 이하\n- 전표 점검표를 작성함")
    send(client, "analyze")
    assert "숫자만" in send(client, "actual", expected=400, text="두 시간 반")["detail"]
    assert send(client, "actual", text="1.5시간")["cards"][FIRST]["outcome"] == "이룸"
    assert send(client, "actual", text="")["cards"][FIRST]["needs_actual"]
    send(client, "actual", key=SHARING, expected=400, text="3")


GOALS = [
    "월 마감 처리 시간 2시간 이하", "신입 교육 참여 40명 이상", "안내 자료 품질 높이기", "신규 계약 30건 이상", "문의 누락 0건 이하",
]  # fmt: skip
WORK = [
    ["월 마감을 2.5시간에 끝냄", "전표 점검표를 새로 만들어 팀에 공유함"], ["신입 교육에 43명이 참여함", "강의 자료를 작성함"],
    ["안내 자료의 오류 원인을 분석함"], ["상반기 12건 계약함", "하반기 20건 계약함"], ["문의 접수 절차를 정리함"],
]  # fmt: skip


@pytest.mark.parametrize("goals", [1, 3, 5])
@pytest.mark.parametrize("stage", STAGES)
def test_whole_review_with_mock(goals, stage):
    """목표를 적는 것부터 종합까지 끝까지 간다. 넣은 줄은 하나도 사라지지 않는다."""
    s = ReviewService()
    if stage != SELF_STAGE:
        s.run(FIRST, "role", LEAD_ROLE)
        s.run(FIRST, "stage", stage)
    s.run(FIRST, "goals_read", "\n".join(GOALS[:goals]))
    memo = [text for goal, lines in zip(GOALS[:goals], WORK, strict=False) for text in (f"목표: {goal}", *(f"- {line}" for line in lines))]
    memo += ["목표 외 업무", "- 회의실 예약 기준을 만들어 공유함"]
    s.run(FIRST, "sort", "\n".join(memo))
    # 제목 줄은 '사용 안 함'에 남는다
    pasted = [*(line for lines in WORK[:goals] for line in lines), "목표 외 업무", "회의실 예약 기준을 만들어 공유함"]
    assert [line.text for line in s.r.lines] == pasted
    assert s.r.slots == s.pending_analysis() == [f"성과 {n}" for n in range(1, goals + 2)]
    for key in s.pending_analysis():
        s.run(key, "analyze")
    assert "0.5시간 많았던" in shown(s)
    s.run(FIRST, text="원인은 전표 입력이 늦은 것입니다.")
    assert "원인" in asked(s) and "전표 입력이 늦" in s.r.entries[FIRST].body
    s.run(FIRST, "actual", "1.5")
    s.run(FIRST, "analyze")
    assert judged(s)[:2] == ("1.5", "이룸") and "2.5" not in written(s)
    if goals == 5:
        s.run("성과 4", "actual", "32")
        s.run("성과 5", "actual", "0")
        assert {judged(s, key)[1] for key in s.r.slots if card(s, key)["unit"]} == {"이룸"}
    for key in s.r.slots:
        assert all(line["text"] for line in card(s, key)["lines"])
        s.run(key, "accept")
    found = [row["competency"] for row in s.competency_recommendations()["items"] if row["status"] != "none"]
    assert found
    s.run(ALL_COMPETENCIES, "link_all", "\n".join(found))
    drafted = [name for name in C if s.r.entries[name].body]
    s.run(ALL_COMPETENCIES, "confirm_all", "\n".join(drafted))
    s.run(O, "overall")
    s.run(O, "accept")
    assert s.r.entries[O].status == "CONFIRMED" and set(s.r.entries[O].sources) == {*s.r.slots, *drafted}
    assert len(s.r.lines) == len(pasted)
    assert [goal.name for goal in s.r.goals] and len(api.view(s)["goals_text"].splitlines()) == goals + 1


def test_restored_goals_keep_their_cards():
    s, _ = analyzed(TRAINING, MISSED_LINES, MISSED_ANSWER)
    copied = api.view(s)["goals_text"]
    fresh = ReviewService()
    fresh.run(FIRST, "goals_read", copied)
    [goal] = fresh.r.goals
    assert isinstance(goal, Goal) and (goal.target, goal.unit, goal.direction) == ("40", "명", "이상")
