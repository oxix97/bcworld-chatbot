"""메모의 목표 하나를 성과 하나로 분석하는 흐름입니다. 외부 요청은 없고 사례는 모두 가상입니다(#289)."""

import json

import httpx
import pytest
from provider_fakes import OpenAIFake

from review_chatbot.ai import prompts
from review_chatbot.ai.config import Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.ai.response_format import wire_schema
from review_chatbot.ai.schemas import GoalAnalysis, MemoUnit
from review_chatbot.domain.models import SECOND_STAGE, C, Experience
from review_chatbot.policies import goal_items
from review_chatbot.policies.ai_grounding import FactError
from review_chatbot.services.review import ReviewService

FAKE = OpenAIFake()
GOAL = "가상 전시 물품 구입비 절감"
TEXTS = ("team_action", "action", "result", "achievement", "comment")


def goal_work(*quotes, name=GOAL, periods=""):
    """목표 단위 성과입니다. said는 원문 단위, 기간, 답 순서입니다."""
    return Experience(
        title=name,
        goal_name=name,
        memo_units=[MemoUnit(quote=quote) for quote in quotes],
        source_quote="\n".join(quotes),
        said=[*quotes, periods],
    )


def item(number, **updates):
    return {
        "number": number,
        "action": f"{number}번 행동",
        "result": "",
        "team_action": "",
        "achievement": "",
        "comment": "",
        "unfinished": False,
        **updates,
    }


def goal_answer(*items, **updates):
    return {
        "items": list(items),
        "situation": "",
        "short_number": 0,
        "goal": "", "actual": "", "unit": "",
        "cause": "", "response": "", "empty_response": False, "plan": "",
        "contribution": "",
        "title": "물품 구입 개선",
        "competencies": [],
        "feedback": "",
        "conflict": False,
        "reject": False,
        **updates,
    }  # fmt: skip


def live(*answers, **settings):
    sent, queue = [], iter(answers)

    def handler(request):
        got = FAKE.sent(request)
        sent.append((json.loads(got.text), got.system))
        answer = next(queue)
        return httpx.Response(answer) if isinstance(answer, int) else FAKE.answer(answer)

    config = Settings(**{"provider": "openai", "key": "test-only", "retries": 0, **settings})
    return ReviewService(client=LLMClient(config, httpx.MockTransport(handler))), sent


@pytest.mark.parametrize("stage", ["셀프 평가", SECOND_STAGE])
def test_goal_analysis_sends_numbered_sources(stage):
    s, sent = live(goal_answer(item(1), item(2)))
    s.ai.analyze_case(goal_work("안내문 정비함", "표지판 교체함", periods="상반기"), stage=stage)
    ((payload, system),) = sent
    assert payload["sources"] == [
        {"number": 1, "text": "안내문 정비함"},
        {"number": 2, "text": "표지판 교체함"},
    ]
    assert payload["period"] == "상반기"
    assert payload["input"] == ""
    assert payload["linked_goal"] == {"name": GOAL, "off_goal": False}
    assert payload["previous"]["items"] == []
    assert system.endswith(prompts.EXTRACT_GOAL)
    assert (prompts.DOWNWARD_EXTRACT in system) == (stage == SECOND_STAGE)


def test_answer_is_sent_with_corrected_sources_and_items():
    first, second = goal_answer(item(1)), goal_answer(item(1, result="오류 감소"))
    s, sent = live(first, second)
    x = s.ai.analyze_case(goal_work("안내문 5부 정비함"))
    x.said = ["안내문 6부 정비함", "", "안내문은 6부로 정정합니다."]
    x = s.ai.extract_evidence(x, "오류가 감소했습니다.")
    payload = sent[1][0]
    assert payload["input"] == "오류가 감소했습니다."
    assert payload["sources"] == [{"number": 1, "text": "안내문 6부 정비함"}]
    assert [i["number"] for i in payload["previous"]["items"]] == [1]
    assert x.result == "오류 감소."


def test_goal_fields_are_joined_from_items():
    note = {"name": C[1], "reason": "점검", "comment": "점검했습니다."}
    s, _ = live(
        goal_answer(
            item(2, result="2번 결과!", team_action="팀은 2번을 도왔습니다."),
            item(1),
            competencies=[note],
        )
    )
    x = s.ai.analyze_case(goal_work("안내문 정비함", "표지판 교체함"))
    assert x.action == "1번 행동. 2번 행동."
    assert x.result == "2번 결과!"
    assert x.team_action == "팀은 2번을 도왔습니다."
    assert x.analysis.action == x.action
    assert (x.analysis.achievement, x.analysis.comment) == ("", "")
    assert s.ai.recommend_competencies(x) == [C[1]]
    # 문장이 둘 다 빈 번호만 앱이 채웁니다.
    one, two = goal_items.used(x)
    assert (one.achievement, one.comment) == ("", "1번 행동.")
    assert (two.achievement, two.comment) == ("팀은 2번을 도왔습니다. 2번 결과!", "2번 행동.")


def test_written_sentence_is_not_filled():
    s, _ = live(goal_answer(item(1, result="오류 감소", comment="정비했습니다.")))
    (only,) = s.ai.analyze_case(goal_work("안내문 정비함")).items
    assert (only.achievement, only.comment) == ("", "정비했습니다.")


@pytest.mark.parametrize("name, title", [(GOAL, GOAL), ("", "물품 구입 개선")])
def test_title_is_the_goal_name_when_there_is_one(name, title):
    s, _ = live(goal_answer(item(1)))
    assert s.ai.analyze_case(goal_work("안내문 정비함", name=name)).title == title


def test_unfinished_item_has_no_text():
    s, _ = live(
        goal_answer(item(1), item(2, **dict.fromkeys(TEXTS, "거래처를 찾음"), unfinished=True))
    )
    x = s.ai.analyze_case(goal_work("안내문 정비함", "거래처를 더 찾을 예정"))
    last = goal_items.used(x)[1]
    assert last.unfinished
    assert [getattr(last, name) for name in TEXTS] == [""] * 5
    assert x.action == "1번 행동."


def test_used_drops_repeated_and_unknown_numbers():
    s, _ = live(goal_answer(item(1, action="처음"), item(1, action="다시"), item(9)))
    x = s.ai.analyze_case(goal_work("안내문 정비함", "표지판 교체함"))
    assert [(i.number, i.action) for i in goal_items.used(x)] == [(1, "처음")]
    assert [i.number for i in x.items] == [1, 1, 9]
    assert x.action == "처음."


SHORT = {"goal": "40", "actual": "28", "unit": "명"}


def analyze_short(*answers, **updates):
    s, _ = live(goal_answer(item(1), item(2), **{**SHORT, **updates}))
    x = goal_work("안내문 정비함", "설명회 모집: 목표 40명 중 실제 28명만 참석해 미달함")
    x.said = [*x.said, *answers]
    return s.ai.analyze_case(x)


@pytest.mark.parametrize("number", [1, 9])
def test_short_number_is_checked_against_its_own_source(number):
    with pytest.raises(FactError):
        analyze_short(short_number=number)


@pytest.mark.parametrize("number", [0, 2])
def test_short_number_is_found_from_the_sources(number):
    x = analyze_short(short_number=number)
    assert (x.short_number, x.goal, x.actual, x.unit) == (2, "40", "28", "명")
    assert (x.analysis.goal, x.analysis.actual) == ("40", "28")


def test_short_number_accepts_values_from_the_answer():
    x = analyze_short("안내문은 목표 9건 중 7건만 정비했습니다.", short_number=1,
                      goal="9", actual="7", unit="건")
    assert (x.short_number, x.goal, x.actual) == (1, "9", "7")


def test_short_number_is_kept_when_the_answer_changes_the_value():
    s, _ = live(
        goal_answer(item(1), item(2), **SHORT, short_number=2),
        goal_answer(item(1), item(2), **{**SHORT, "actual": "30"}, short_number=0),
    )
    x = s.ai.analyze_case(goal_work("안내문 정비함", "설명회 모집: 목표 40명 중 실제 28명"))
    x = s.ai.extract_evidence(x, "실제 참석은 30명으로 정정합니다.")
    assert (x.short_number, x.goal, x.actual) == (2, "40", "30")


def test_goal_values_without_a_source_are_dropped():
    x = analyze_short(goal="50", actual="30")
    assert (x.short_number, x.goal, x.actual, x.unit) == (0, "", "", "")
    assert (x.analysis.goal, x.analysis.actual, x.analysis.unit) == ("", "", "")


def test_no_shortfall_has_no_short_number():
    assert analyze_short(goal="", actual="", unit="", short_number=2).short_number == 0


def test_rejected_and_conflicting_answers():
    s, _ = live(goal_answer(item(1), reject=True), goal_answer(item(1), conflict=True))
    with pytest.raises(ValueError, match="실제로 수행한 업무"):
        s.ai.analyze_case(goal_work("안내문 정비함"))
    x = s.ai.analyze_case(goal_work("안내문 정비함"))
    assert x.conflict and x.items == [] and x.analysis is None


def test_source_of_has_its_own_source_and_shared_text():
    x = goal_work("안내문 정비함", "표지판 교체함", periods="상반기")
    x.said = [*x.said, "직접 했습니다."]
    x.unread = ["아직 반영하지 못한 답"]
    x.contribution = "문의가 줄었습니다."
    shared = "상반기\n직접 했습니다.\n아직 반영하지 못한 답\n문의가 줄었습니다."
    assert goal_items.shared_text(x) == shared
    assert goal_items.source_of(x, 2) == f"표지판 교체함\n{shared}"


def test_goal_schema_is_strict():
    work = wire_schema(GoalAnalysis)["$defs"]["WorkItem"]
    assert len(work["required"]) == 7
    assert work["additionalProperties"] is False


def test_goal_fields_stay_out_of_responses():
    assert not {"memo_units", "items", "short_number"} & goal_work("안내문 정비함").model_dump().keys()
