"""AI를 켠 경로에서 목표의 방향을 읽는지 봅니다. 외부 요청은 없고 사례는 모두 가상입니다(#305)."""

import httpx
import pytest
from provider_fakes import OpenAIFake

from review_chatbot.ai.config import Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.ai.schemas import MemoUnit
from review_chatbot.domain.models import Experience, P
from review_chatbot.policies import questions
from review_chatbot.services.review import ReviewService

FAKE = OpenAIFake()
MEMO = "월 마감 처리 시간 단축: 목표 2시간 이하, 실적 2.5시간. 제가 점검표를 만들어 적용했습니다."
MISSED = "목표 2시간 이하 대비 실적은 2.5시간으로 목표에 미치지 못했습니다."


def work(s):
    return s.r.experiences[s.r.entries[P[0]].source]


def live(*answers):
    queue = iter(answers)

    def handler(_):
        return FAKE.answer(next(queue))

    config = Settings(provider="openai", key="test-only", retries=0)
    return ReviewService(client=LLMClient(config, httpx.MockTransport(handler)))


FIELDS = {
    "situation": "", "cause": "", "response": "", "empty_response": False, "plan": "",
    "contribution": "", "title": "월 마감 처리", "competencies": [], "feedback": "",
    "conflict": False, "reject": False, "goal": "2", "actual": "2.5", "unit": "시간",
}  # fmt: skip


def test_ai_chat_reads_the_direction_from_the_answer():
    one = {
        **FIELDS, "task": "", "team_action": "", "action": "점검표를 만들었습니다.", "result": "",
        "multiple": False, "achievement": "", "comment": "점검표를 만들었습니다.",
    }  # fmt: skip
    s = live(one, {**one, "cause": "담당자가 부족했습니다."})
    s.run(P[0], text="월 마감 처리 목표 2시간 이하, 실적 2.5시간입니다. 제가 점검표를 만들었습니다.")
    assert questions.is_shortfall(work(s)) and work(s).asked == ["원인"]
    s.run(P[0], text="담당자가 부족했습니다.")
    assert work(s).direction == "이하" and work(s).cause
    assert MISSED in s.r.entries[P[0]].body


def test_ai_goal_work_reads_the_direction_from_its_source():
    item = {
        "number": 2, "action": "점검표를 만들었습니다.", "result": "", "team_action": "",
        "achievement": "", "comment": "점검표를 만들었습니다.", "unfinished": False,
    }  # fmt: skip
    s = live({**FIELDS, "items": [item], "short_number": 2})
    quotes = ["안내문 2시간 이상 정비함", MEMO]
    x = s.ai.analyze_case(Experience(
        goal_name="마감", memo_units=[MemoUnit(quote=q) for q in quotes], said=[*quotes, ""],
    ))  # fmt: skip
    assert x.direction == "이하" and questions.is_shortfall(x)


def told(goal, actual, unit, **updates):
    return {
        **FIELDS, "task": "", "team_action": "", "action": "점검표를 만들었습니다.", "result": "",
        "multiple": False, "achievement": "", "comment": "점검표를 만들었습니다.",
        "goal": goal, "actual": actual, "unit": unit, **updates,
    }  # fmt: skip


def split(*cases):
    return {
        "cases": [
            {"title": title, "source_quote": quote, "goal": goal, "actual": actual, "unit": unit,
             "action": "점검표를 만들었습니다."}
            for title, quote, goal, actual, unit in cases
        ],
        "reject": False,
    }  # fmt: skip


TWO_GOALS = "전표 처리: 오류 목표 3건 이하, 실적 2건. 처리 목표 40건, 실적 28건. 제가 점검표를 만들었습니다."


def test_analysis_that_picks_another_goal_does_not_take_the_direction():
    s = live(split(("전표 처리", TWO_GOALS, "3", "2", "건")), told("40", "28", "건"))
    s.run(P[0], "import", TWO_GOALS)
    assert work(s).direction == "이하"
    s.run(P[0], "analyze")
    assert work(s).direction == "" and questions.is_shortfall(work(s))


def test_merged_work_reads_the_direction_of_the_goal_it_picks():
    first = "마감: 목표 2시간 이하, 실적 1.5시간. 제가 점검표를 만들었습니다."
    second = "교육: 목표 10시간, 실적 8시간. 제가 점검표를 만들었습니다."
    s = live(
        split(("마감", first, "2", "1.5", "시간"), ("교육", second, "10", "8", "시간")),
        told("10", "8", "시간"),
    )
    s.run(P[0], "import", f"- {first}\n- {second}")
    keep, other = s.r.import_ids
    s.run(P[0], "merge", text=other, source=keep)
    s.run(P[0], "analyze")
    assert (work(s).goal, work(s).direction) == ("10", "") and questions.is_shortfall(work(s))


def test_chat_correction_to_another_goal_does_not_take_the_direction():
    s = live(told("3", "2", "건"), told("40", "28", "건"))
    s.run(P[0], text="오류 목표 3건 이하, 실적 2건입니다. 제가 점검표를 만들었습니다.")
    s.run(P[0], text="처리 목표 40건, 실적 28건으로 정정합니다.")
    assert (work(s).goal, work(s).direction) == ("40", "") and questions.is_shortfall(work(s))


def test_goal_work_that_picks_another_source_does_not_take_the_direction():
    items = [
        {"number": n, "action": "점검표를 만들었습니다.", "result": "", "team_action": "",
         "achievement": "", "comment": "점검표를 만들었습니다.", "unfinished": False}
        for n in (1, 2)
    ]  # fmt: skip
    one = {**FIELDS, "items": items, "goal": "3", "actual": "5", "unit": "건", "short_number": 1}
    s = live(one, {**one, "goal": "40", "actual": "28", "short_number": 2})
    quotes = ["오류 목표 3건 이하, 실적 5건", "처리 목표 40건, 실적 28건"]
    x = s.ai.analyze_case(Experience(
        goal_name="전표", memo_units=[MemoUnit(quote=q) for q in quotes], said=[*quotes, ""],
    ))  # fmt: skip
    assert x.direction == "이하"
    x = s.ai.extract_evidence(x, "담당자가 부족했습니다.")
    assert (x.goal, x.direction) == ("40", "") and questions.is_shortfall(x)


CHAT = "월 마감 처리 목표 2시간 이하, 실적 2.5시간입니다. 제가 점검표를 만들었습니다."


def test_direction_turned_back_stays_after_the_next_answer():
    s = live(told("2", "2.5", "시간"), told("2", "2.5", "시간"),
             told("2", "2.5", "시간", situation="담당자가 부족했습니다."))  # fmt: skip
    for text in (CHAT, "목표를 2시간 이상으로 정정합니다.", "담당자가 부족했습니다."):
        s.run(P[0], text=text)
    assert work(s).direction == "" and "미치지" not in s.r.entries[P[0]].body


@pytest.mark.parametrize("fix", [
    "목표를 3시간 이하로 정정합니다.", "목표를 3시간 이내로 수정합니다.", "목표를 3시간 미만으로 정정합니다.",
    "목표는 3시간으로 정정합니다.",
])  # fmt: skip
def test_corrected_limit_replaces_the_old_goal_in_the_facts(fix):
    s = live(told("2", "2.5", "시간"), told("3", "2.5", "시간"))
    s.run(P[0], text=CHAT)
    s.run(P[0], text=fix)
    x = work(s)
    assert questions.outcome(x) == "이룸" and "2시간" not in " ".join(x.said)
    s.run(P[0], "edit", f"{s.r.entries[P[0]].body} 월 마감 처리 목표 3시간을 달성했습니다.")


def test_exceeding_another_goal_is_still_blocked():
    s = live(told("3", "2", "회"))
    s.run(P[0], text="교육 목표 3회, 실적 2회입니다. 불량 목표 3건 이하, 실적 1건입니다. 제가 점검표를 만들었습니다.")
    with pytest.raises(ValueError, match="과장"):
        s.run(P[0], "edit", f"{s.r.entries[P[0]].body} 교육 목표를 넘겼습니다.")


@pytest.mark.parametrize("said, cause", [
    ("담당자가 부족해서 목표 2시간을 넘겨 버렸어요.", "담당자가 부족해 목표 2시간을 넘겨 마쳤습니다."),
    ("목표 2시간을 넘긴 까닭은 담당자 부족이에요.", "목표 2시간을 넘긴 원인은 담당자 부족입니다."),
    ("담당자가 부족해 목표 2시간을 넘겼지만 마쳤어요.", "담당자가 부족해 목표 2시간을 넘겼지만 마쳤습니다."),
    ("담당자가 부족해 목표 2시간을 달성하지 못했어요.", "담당자가 부족해 목표 2시간을 달성하지 못했습니다."),
])  # fmt: skip
def test_answer_that_says_the_limit_was_exceeded_fills_the_cause(said, cause):
    s = live(told("2", "2.5", "시간"), told("2", "2.5", "시간", cause=cause))
    s.run(P[0], text=CHAT)
    s.run(P[0], text=said)
    assert work(s).cause == cause
    assert "초안에 반영하지 못했습니다" not in s.r.entries[P[0]].turns[-1].reply


@pytest.mark.parametrize("goal, actual, unit", [("2", "10", "주"), ("2주", "10", ""), ("2주", "10영업일", "")])
def test_ai_cannot_give_the_actual_the_unit_of_the_goal(goal, actual, unit):
    s = live(told(goal, actual, unit), told(goal, actual, unit, situation="담당자가 부족했습니다."))
    for text in ("마감 목표 2주 이내, 실적 10영업일입니다. 제가 점검표를 만들었습니다.", "담당자가 부족했습니다."):
        s.run(P[0], text=text)
        assert (work(s).actual, questions.outcome(work(s))) == ("10영업일", "")
    assert "미치지" not in s.r.entries[P[0]].body


def test_goal_work_cannot_give_the_actual_the_unit_of_the_goal():
    item = {"number": 1, "action": "점검표를 만들었습니다.", "result": "", "team_action": "",
            "achievement": "", "comment": "점검표를 만들었습니다.", "unfinished": False}  # fmt: skip
    s = live({**FIELDS, "items": [item], "goal": "2", "actual": "10", "unit": "주", "short_number": 1})
    quote = "마감 목표 2주 이내, 실적 10영업일"
    x = s.ai.analyze_case(Experience(
        goal_name="마감", memo_units=[MemoUnit(quote=quote)], said=[quote, ""],
    ))  # fmt: skip
    assert (x.actual, questions.outcome(x)) == ("10영업일", "")
