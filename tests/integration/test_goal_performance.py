"""메모의 목표 하나를 성과 하나로 분석하는 흐름입니다. 외부 요청은 없고 사례는 모두 가상입니다(#289)."""

import json

import httpx
import pytest
from fastapi.encoders import jsonable_encoder
from provider_fakes import OpenAIFake

from review_chatbot import api
from review_chatbot.ai import llm, prompts
from review_chatbot.ai.config import ProviderError, Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.ai.response_format import wire_schema
from review_chatbot.ai.schemas import GoalAnalysis, MemoUnit
from review_chatbot.domain.models import (
    OFF_GOAL,
    SECOND_STAGE,
    STAGES,
    UNUSED_SLOT,
    C,
    Experience,
    O,
    P,
)
from review_chatbot.policies import goal_items, questions
from review_chatbot.policies.ai_grounding import FactError
from review_chatbot.services.review import CONFLICT_REPLY, TITLE_GUIDE, ReviewService

FAKE = OpenAIFake()
GOAL = "가상 전시 물품 구입비 절감"
TEXTS = ("team_action", "action", "result", "achievement", "comment")


@pytest.fixture(autouse=True)
def nothing_is_left_out_of_a_new_draft(monkeypatch):
    """이 파일에서 만드는 초안마다 봅니다. AI가 만든 초안 그대로면 통째로 빠졌다는 원문이 없어야 합니다."""
    draft = goal_items.draft

    def checked(x, **options):
        d = draft(x, **options)
        assert goal_items._left_out(x, goal_items._texts(x, **options), f"{d.achievement}\n{d.body}") == set()
        return d

    monkeypatch.setattr(goal_items, "draft", checked)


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


# 붙여넣기와 배정

HEAD = "가상 물안개 천문관 연간 실적"
RENT, BUY, GUIDE = "대여 기한 준수율 개선", "전시 물품 구입비 절감", "관람 안내 개선"
RENT_LINES = ("반납 안내 시점을 바꿔 연체 [N]건을 줄임", "대여 기준표를 정비함")
MASKED = (
    "공동 구매로 전환해 구입비 [금액]을 절감함",
    "신규 거래처를 확보해 단가를 낮춤",
    "재고를 재사용해 구입비 [금액]을 절감함",
    "구입 요청서와 확인 절차 통합",
)
LINES = (
    MASKED[0].replace("[금액]", "320만원"),
    MASKED[1],
    MASKED[2].replace("[금액]", "150만원"),
    MASKED[3],
)
REST = ("관람 문의 40건에 답변함", "안내문 7부를 교체함")


def memo_of(*goals, rest=()):
    lines = [HEAD]
    for name, quotes in goals:
        lines += [f"목표: {name}", *(f"- {quote}" for quote in quotes)]
    return "\n".join([*lines, *(["기타 업무", *(f"- {quote}" for quote in rest)] if rest else [])])


def split_answer(*quotes, **updates):
    cases = [{"title": q.split()[1], "action": q, "source_quote": q} for q in quotes]
    return {"cases": cases, "reject": False, **updates}


def imported(memo, *answers, **settings):
    s, sent = live(*answers, **settings)
    s.run(P[0], "import", memo)
    return s, sent


def works_of(s, key):
    return [x.title for x in s.works(key)]


def test_each_goal_becomes_one_performance_without_asking_the_ai():
    s, sent = imported(memo_of((RENT, RENT_LINES), (BUY, MASKED)))
    assert sent == []
    assert [works_of(s, p) for p in P] == [[RENT], [BUY]]
    first, second = (s.r.experiences[i] for i in s.r.import_ids)
    assert s.pending_works() == [first.id, second.id]
    assert [u.quote for u in second.memo_units] == list(MASKED)
    assert (first.said, first.goal_name) == ([*RENT_LINES, "연간"], RENT)
    assert first.source_quote == "\n".join(RENT_LINES)
    for p in P:
        entry = s.r.entries[p]
        assert (entry.extras, entry.body, entry.quality) == ([], "", "EMPTY")


def test_one_goal_leaves_the_second_performance():
    s, _ = imported(memo_of((RENT, RENT_LINES), (BUY, LINES)))
    s.run(P[0], "import", memo_of((BUY, LINES)))
    assert [works_of(s, p) for p in P] == [[BUY], []]
    # 대화로 쓴 내용은 남습니다.
    x = Experience(title="신청서 점검", action="신청서를 점검했습니다.")
    s.r.experiences[x.id] = x
    s.r.entries[P[1]].source, s.r.entries[P[1]].body = x.id, x.action
    s.run(P[0], "import", memo_of((RENT, RENT_LINES)))
    assert [works_of(s, p) for p in P] == [[RENT], ["신청서 점검"]]
    assert s.r.entries[P[1]].body == x.action


def test_third_goal_is_not_assigned():
    s, sent = imported(memo_of((RENT, RENT_LINES), (BUY, LINES), (GUIDE, REST)))
    assert [works_of(s, p) for p in P] == [[RENT], [BUY]]
    assert [(i["title"], i["slot"]) for i in s.imports_view()][2] == (GUIDE, UNUSED_SLOT)
    assert sent == []


def test_works_outside_the_goals_fill_the_empty_performance():
    s, sent = imported(memo_of((BUY, LINES), rest=REST), split_answer(*REST))
    # 목표 아래 업무는 보내지 않습니다.
    assert sent[0][0]["input"] == "\n".join([HEAD, *(f"- {quote}" for quote in REST)])
    assert [works_of(s, p) for p in P] == [[BUY], ["문의"]]
    assert [i["title"] for i in s.imports_view()] == [BUY, "문의", "7부를"]
    assert s.imports_view()[2]["slot"] == UNUSED_SLOT
    # 머리말의 기간은 목표 외 업무에도 근거입니다.
    assert s.works(P[1])[0].said == ["연간", REST[0]]


@pytest.mark.parametrize(
    "answer, error", [(503, ProviderError), (split_answer("없는 업무를 함"), ValueError)]
)
def test_failed_split_undoes_the_whole_import(answer, error):
    s, _ = live(answer)
    before = s.r.model_copy(deep=True)
    with pytest.raises(error):
        s.run(P[0], "import", memo_of((BUY, LINES), rest=REST))
    assert s.r == before


NO_WORK = [split_answer(), split_answer(reject=True), split_answer(*REST, reject=True)]


@pytest.mark.parametrize("answer", NO_WORK)
def test_goals_are_kept_when_the_rest_has_no_work(answer):
    s, _ = imported(memo_of((BUY, LINES), rest=REST), answer)
    assert [works_of(s, p) for p in P] == [[BUY], []]
    assert len(s.r.import_ids) == 1 and s.r.entries[P[0]].turns == []


def test_memo_without_goals_still_refuses_or_asks():
    memo = "\n".join(f"- {quote}" for quote in REST)
    for answer in NO_WORK[1:]:
        s, _ = live(answer)
        with pytest.raises(ValueError, match="실제로 수행한 업무를 입력하세요"):
            s.run(P[0], "import", memo)
        assert s.r.import_ids == []
    s, _ = live(NO_WORK[0])
    assert s.run(P[0], "import", memo) == "ASK"
    assert "찾지 못했습니다" in s.r.entries[P[0]].turns[-1].reply


def test_number_only_goal_in_an_unclear_place_is_split_by_the_ai():
    """글머리표 없는 메모의 '목표: 50명'은 어디까지 한 업무인지 몰라 지금 방식으로 나눕니다(#289)."""
    memo = "목표: 안내 개선\n별자리 교실 모집\n목표: 50명\n35명 모집"
    quote = "별자리 교실 모집\n목표: 50명\n35명 모집"
    s, sent = imported(memo, split_answer(quote))
    assert sent[0][0]["input"] == memo
    (x,) = (s.r.experiences[i] for i in s.r.import_ids)
    assert x.memo_units == [] and x.source_quote == quote


# 배정하지 못한 것과 정리하지 못한 줄 알리기


def left(count, names, lead="성과는 2개까지 쓸 수 있어 "):
    return f"{lead}{count}건은 '사용 안 함'에 두었습니다: {names}."


def test_third_goal_is_told():
    s, _ = imported(memo_of((RENT, RENT_LINES), (BUY, LINES), (GUIDE, REST)))
    assert s.notice == left(1, GUIDE)


WORKS = ("신청서 점검: 신청서 40건을 점검함", "안내문 정비: 안내문 7부를 정비함", "문의 답변: 문의 9건에 답변함")
WORK_MEMO = "\n".join(f"- {work}" for work in WORKS)


def split_works(*works):
    """'업무명: 한 일'을 그대로 나눈 답입니다."""
    cases = [{"title": w.split(":")[0], "action": w.split(": ")[1], "source_quote": w} for w in works]
    return {"cases": cases, "reject": False}


@pytest.mark.parametrize("ai", [True, False])
def test_work_without_a_performance_is_told_without_goals(ai):
    s = live(split_works(*WORKS))[0] if ai else ReviewService()
    s.run(P[0], "import", WORK_MEMO)
    assert [works_of(s, p) for p in P] == [["신청서 점검"], ["안내문 정비"]]
    assert s.notice == left(1, "문의 답변")


def test_only_three_names_are_told():
    works = [f"{name}: {name} 자료 {n}건을 점검함" for n, name in enumerate(("하나", "둘째", "가", "나", "다", "라"), 3)]
    s, _ = imported("\n".join(f"- {work}" for work in works), split_works(*works))
    assert s.notice == left(4, "가, 나, 다 외 1건")


def test_works_without_a_title_are_told_by_their_source():
    s = ReviewService()
    s.run(P[0], "import", "- 안내문을 살펴봄\n- 창고를 둘러봄\n- 전시 상자를 옮김\n2. 전시실을 둘러봄")
    assert s.notice == left(2, "전시 상자를 옮김, 전시실을 둘러봄")
    for x in s.r.experiences.values():
        x.source_quote = ""
    assert s._import_notice("", []) == left(2, "업무 수행 내역, 업무 수행 내역")


def test_long_names_are_cut():
    s, _ = imported(memo_of((RENT, RENT_LINES), (BUY, LINES), ("관람 안내 " * 10, REST)))
    assert s.notice == left(1, f"{('관람 안내 ' * 10)[:39]}…")


def test_reason_is_not_given_when_a_performance_is_empty():
    # 내용이 없어 빠진 업무입니다. 성과 2가 비어 있으므로 자리가 없다고 하지 않습니다.
    works = ("신청서 점검: 신청서 40건을 점검함", "안내문 정비: 안내문을 살펴봄")
    answer = split_works(*works)
    for case in answer["cases"]:
        case["goal_name"] = "상반기 접수"
    answer["cases"][1]["action"] = ""
    s, _ = imported("상반기 접수 실적\n" + "\n".join(f"- {work}" for work in works), answer)
    assert [works_of(s, p) for p in P] == [["신청서 점검"], []]
    assert s.notice == left(1, "안내문 정비", lead="")


LOST = "업무로 정리하지 못한 줄 {}건: {}."


def test_line_the_ai_left_out_is_told():
    memo = f"{HEAD}\n- {WORKS[0]}\n- {LINES[1]}\n- 신규 거래처 4곳 확보"
    s, _ = imported(memo, split_works(WORKS[0]))
    assert s.notice == LOST.format(2, f"{LINES[1]}, 신규 거래처 4곳 확보")
    # Mock은 규칙으로 나누므로 알리지 않습니다.
    s = ReviewService()
    s.run(P[0], "import", memo)
    assert "정리하지 못한" not in s.notice


@pytest.mark.parametrize("answer", NO_WORK)
def test_rest_without_work_is_told(answer):
    s, _ = imported(memo_of((BUY, LINES), rest=REST), answer)
    assert s.notice == LOST.format(2, ", ".join(REST))


def test_both_notices_are_told_together():
    s, _ = imported(memo_of((RENT, RENT_LINES), (BUY, LINES), rest=REST), split_answer(REST[0]))
    assert s.notice == f"{left(1, '문의')} {LOST.format(1, REST[1])}"


def test_notices_are_in_order():
    s = ReviewService()
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", STAGES[1])
    memo = (
        "- 신청 접수: 피평가자가 신청서를 접수함\n- 안내문 정비: 피평가자가 안내문을 정비함\n"
        "- 신청 점검: 대리가 신청서를 점검함\n- 담당자 연락처: 010-1234-5678"
    )
    s.run(P[0], "import", memo)
    private, rest = s.notice.split(" 성과는 ")
    assert private.startswith("개인정보는 입력하시면 안 됩니다. 전화번호 1개를")
    assert f"성과는 {rest}" == f"{left(1, '신청 점검')} {TITLE_GUIDE}"


def test_nothing_is_told_when_everything_is_assigned():
    for memo, answers in (
        (memo_of((RENT, RENT_LINES), (BUY, LINES)), ()),
        ("\n".join(f"- {work}" for work in WORKS[:2]), (split_works(*WORKS[:2]),)),
    ):
        s, _ = imported(memo, *answers)
        assert s.notice == ""


# 분석과 한 번 다시 쓰기


def wrote(number, action, result="", **updates):
    return item(number, **{"action": action, "result": result, "achievement": result,
                           "comment": action, **updates})  # fmt: skip


ITEMS = (
    wrote(1, "물품 구입을 공동 구매로 전환했습니다.", "공동 구매로 구입비 320만원을 절감했습니다."),
    wrote(2, "신규 거래처를 확보했습니다.", "신규 거래처에서 단가를 낮췄습니다."),
    wrote(3, "재고를 재사용했습니다.", "재고 재사용으로 구입비 150만원을 절감했습니다."),
    wrote(4, "구입 요청서와 확인 절차를 통합했습니다."),
)


def buying(*skip, **changed):
    """번호를 빼거나(skip) 바꾼(n3=…) 구입비 목표의 답입니다."""
    return goal_answer(
        *(changed.get(f"n{i['number']}", i) for i in ITEMS if i["number"] not in skip)
    )


def moved(number, old, new):
    """그 번호의 문장에서 수치만 바꾼 답입니다."""
    return {k: v.replace(old, new) if isinstance(v, str) else v for k, v in ITEMS[number - 1].items()}


SWAPPED = buying(n1=moved(1, "320만원", "150만원"), n3=moved(3, "150만원", "320만원"))
MIXED = buying(n3=moved(3, "150만원", "320만원"))
TWICE = goal_answer(*ITEMS, wrote(1, "공동 구매를 했습니다."))


def analyzed(*answers, lines=LINES, name=BUY, **settings):
    s, sent = imported(memo_of((name, lines)), *answers, **settings)
    s.run(P[0], "analyze")
    return s, sent


def work_of(s, key=P[0]):
    return s.r.experiences[s.r.entries[key].source]


def missing(s, key=P[0]):
    e = s.r.entries[key]
    return goal_items.missing_items(work_of(s, key), f"{e.achievement}\n{e.body}")


def test_goal_draft_has_every_source():
    s, sent = analyzed(buying())
    e = s.r.entries[P[0]]
    assert e.title == BUY
    assert e.achievement.split("\n") == [i["achievement"] for i in ITEMS[:3]]
    assert e.body == " ".join(i["comment"] for i in ITEMS)
    assert len(sent) == 1 and missing(s) == [] and s.pending_works() == []
    assert s.evidence_sources(P[0]) == {"action": "memo", "result": "memo"}
    s.run(P[0], "confirm")


def test_contribution_written_before_the_analysis_stays_an_answer():
    s, _ = imported(memo_of((BUY, LINES)), buying())
    s.run(P[0], "contribution", "가상 전시 준비에 도움이 됐습니다.")
    s.run(P[0], "analyze")
    assert s.evidence_sources(P[0])["contribution"] == "answer"


EMPTY = "원문 2번의 실적 문장과 코멘트 문장이 모두 비었습니다."


def test_dropped_source_is_asked_again_once():
    s, sent = analyzed(buying(2), buying())
    assert len(sent) == 2 and "rejected" not in sent[0][0]
    assert sent[1][0]["rejected"] == {"reason": EMPTY, "text": ""}
    assert ITEMS[1]["comment"] in s.r.entries[P[0]].body


@pytest.mark.parametrize(
    "second",
    [buying(2), MIXED, 503, buying(2, 3), {**buying(), "reject": True}],
    ids=["same", "mixed", "503", "worse", "refused"],
)
def test_first_answer_is_used_when_the_second_is_not_better(second):
    s, sent = analyzed(buying(2), second)
    assert len(sent) == 2
    e = s.r.entries[P[0]]
    assert e.achievement.split("\n") == [ITEMS[0]["achievement"], ITEMS[2]["achievement"]]
    # 빠진 것은 알릴 수 있게 남습니다.
    assert missing(s) == [LINES[1]]


def without_amounts(*numbers):
    """그 번호의 문장에서 금액만 뺀 답입니다."""
    return buying(**{f"n{n}": moved(n, {1: " 320만원", 3: " 150만원"}[n], "") for n in numbers})


def test_answer_that_drops_a_whole_source_loses_to_missing_values():
    # 이유는 2개와 1개지만 통째로 빠진 실적이 더 큰 문제입니다.
    s, sent = analyzed(without_amounts(1, 3), buying(2))
    assert len(sent) == 2
    assert ITEMS[1]["comment"] in s.r.entries[P[0]].body
    assert missing(s) == [f"320만원 ({LINES[0]})", f"150만원 ({LINES[2]})"]


def test_answer_with_every_source_wins_over_fewer_reasons():
    s, _ = analyzed(buying(2), without_amounts(1, 3))
    assert ITEMS[1]["comment"] in s.r.entries[P[0]].body


@pytest.mark.parametrize("first, second, lost", [(1, 3, LINES[2]), (3, 1, LINES[0])])
def test_second_answer_is_used_when_both_miss_as_much(first, second, lost):
    s, _ = analyzed(without_amounts(first), without_amounts(second))
    assert [m.split("(")[1] for m in missing(s)] == [f"{lost})"]


def test_conflict_in_the_second_answer_does_not_replace_a_usable_first():
    s, sent = analyzed(buying(2), {**buying(), "conflict": True})
    assert len(sent) == 2
    assert not work_of(s).conflict
    assert ITEMS[0]["achievement"] in s.r.entries[P[0]].achievement
    assert missing(s) == [LINES[1]]


def test_conflict_after_a_blocked_first_answer_is_asked():
    s, _ = analyzed(SWAPPED, {**buying(), "conflict": True})
    assert work_of(s).conflict and s.r.entries[P[0]].turns[-1].reply == CONFLICT_REPLY


def test_swapped_amounts_are_rewritten():
    s, sent = analyzed(SWAPPED, buying())
    reason = sent[1][0]["rejected"]["reason"]
    assert reason.startswith("원문 1번 문장: 입력하지 않은 수치입니다")
    assert s.r.entries[P[0]].achievement.split("\n")[0] == ITEMS[0]["achievement"]


def test_reasons_are_sent_together():
    both = {**SWAPPED, "items": [i for i in SWAPPED["items"] if i["number"] != 2]}
    _, sent = analyzed(both, buying())
    first, second = sent[1][0]["rejected"]["reason"].split("\n")
    assert first.startswith("원문 1번 문장: ") and second == EMPTY
    assert "150만원" in sent[1][0]["rejected"]["text"]


def test_amounts_swapped_twice_change_nothing():
    s, _ = imported(memo_of((BUY, LINES)), SWAPPED, SWAPPED)
    before = s.r.model_copy(deep=True)
    with pytest.raises(FactError) as error:
        s.run(P[0], "analyze")
    # 화면에는 번호를 보이지 않습니다.
    assert str(error.value).startswith("입력하지 않은 수치입니다")
    assert s.r == before and s.pending_works() == s.r.import_ids


def test_repeated_number_keeps_the_first():
    s, sent = analyzed(TWICE, TWICE)
    assert "원문 1번이 두 번 나왔습니다." in sent[1][0]["rejected"]["reason"]
    assert s.r.entries[P[0]].body == " ".join(i["comment"] for i in ITEMS)


def test_unfinished_work_is_not_asked_again():
    lines = (LINES[0], "2분기에 거래처 3곳을 더 찾을 예정")
    s, sent = analyzed(goal_answer(ITEMS[0], item(2, action="", unfinished=True)), lines=lines)
    assert len(sent) == 1 and missing(s) == []
    assert [i["status"] for i in goal_items.view(work_of(s))] == ["included", "unfinished"]


def test_no_rewrite_without_time(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(llm, "monotonic", lambda: now[0])
    dropped = buying(n1=moved(1, "구입비 320만원", "구입비"), n3=moved(3, "구입비 150만원", "구입비"))
    s, sent = imported(memo_of((BUY, MASKED)), dropped, buying())
    ask = s.ai.ask

    def slow(*args, **kw):
        result = ask(*args, **kw)
        now[0] += s.ai.config.timeout
        return result

    monkeypatch.setattr(s.ai, "ask", slow)
    s.run(P[0], "analyze")
    assert len(sent) == 1 and ITEMS[3]["comment"] in s.r.entries[P[0]].body
    assert missing(s) == [f"[금액] ({MASKED[0]})", f"[금액] ({MASKED[2]})"]


def test_conflict_is_asked_without_a_rewrite():
    s, sent = analyzed({**buying(2), "conflict": True})
    assert len(sent) == 1
    assert s.r.entries[P[0]].turns[-1].reply == CONFLICT_REPLY
    assert work_of(s).conflict and s.r.entries[P[0]].body == ""


SHORT_LINES = (
    "안내문 7부를 정비함",
    "설명회 모집: 목표 40명 중 실제 28명만 참석해 미달함, 홍보가 부족했음",
)
SHORT_ITEMS = (
    wrote(1, "안내문 7부를 정비했습니다."),
    wrote(2, "", "설명회에 28명이 참석했습니다."),
)
SHORT_FIELDS = {**SHORT, "short_number": 2, "cause": "홍보가 부족했습니다."}


SHORT_LINE = "설명회 모집 목표 40명 대비 실적은 28명에 그쳐 목표에 미치지 못했습니다."


def test_shortfall_reason_from_another_source_is_left_empty():
    mixed = {**SHORT_FIELDS, "cause": "안내문 7부만 정비해 홍보가 부족했습니다."}
    s, sent = analyzed(goal_answer(*SHORT_ITEMS, **mixed), lines=SHORT_LINES)
    assert len(sent) == 1
    e, x = s.r.entries[P[0]], work_of(s)
    assert (x.cause, x.analysis.cause) == ("", "")
    assert e.achievement == SHORT_LINE
    assert e.body == f"{SHORT_LINE} 안내문 7부를 정비했습니다."
    # 비운 칸은 지금의 질문이 다시 묻습니다.
    assert questions.missing(x, None, []) == "원인" and e.quality == "PARTIAL"


def test_reason_found_before_is_kept_when_a_later_answer_mixes_it():
    good = goal_answer(*SHORT_ITEMS, **SHORT_FIELDS)
    mixed = {**good, "cause": "안내문 7부만 정비해 홍보가 부족했습니다.", "response": "안내 문자를 보냈습니다."}
    s, _ = analyzed(good, mixed, lines=SHORT_LINES)
    s.run(P[0], "chat", "안내 문자를 보냈습니다.")
    assert (work_of(s).cause, work_of(s).response) == ("홍보가 부족했습니다.", "안내 문자를 보냈습니다.")


@pytest.mark.parametrize(
    "name, said, wrong, question",
    [
        ("cause", "원인은 홍보 부족이 아니라 행사장이 좁았던 것입니다.",
         "홍보 부족이 아니라 예산이 30% 줄어 행사장이 좁았습니다.", "원인"),
        ("response", "대응은 안내 문자가 아니라 전화였습니다.", "문자 대신 전화를 30통 했습니다.", "대응"),
        ("plan", "계획은 홍보를 앞당기는 것이 아니라 예산을 늘리는 것입니다.", "예산을 30% 늘리겠습니다.", "계획"),
    ],
)  # fmt: skip
def test_corrected_reason_is_not_brought_back(name, said, wrong, question):
    """사용자가 아니라고 한 내용은 AI가 새 내용을 틀리게 써도 초안에 남기지 않고 다시 묻습니다."""
    fields = {**SHORT_FIELDS, "response": "안내 문자를 보냈습니다.", "plan": "홍보를 앞당기겠습니다."}
    memo = f"{SHORT_LINES[1]}, 안내 문자를 보냄, 홍보를 앞당길 계획"
    good = goal_answer(*SHORT_ITEMS, **fields)
    # 같은 답에서 다른 업무의 행동 문장이 바뀌어도 묻습니다.
    items = [wrote(1, "안내문 7부 정비를 마쳤습니다."), SHORT_ITEMS[1]]
    s, sent = analyzed(good, {**good, "items": items, name: wrong}, lines=(SHORT_LINES[0], memo))
    assert fields[name] in s.r.entries[P[0]].body
    s.run(P[0], "chat", said)
    e, x = s.r.entries[P[0]], work_of(s)
    assert len(sent) == 2 and (getattr(x, name), getattr(x.analysis, name)) == ("", "")
    assert fields[name] not in e.body and wrong not in e.body
    assert questions.missing(x, None, []) == question
    assert e.turns[-1].action == "ASK" and x.asked == [question]


def test_correction_kept_for_the_next_answer_still_corrects():
    good = goal_answer(*SHORT_ITEMS, **SHORT_FIELDS)
    wrong = {**good, "cause": "예산이 30% 줄어 행사장이 좁았습니다."}
    blocked = {**wrong, "items": [wrote(1, "안내문 9부를 정비했습니다."), SHORT_ITEMS[1]]}
    s, sent = analyzed(good, blocked, blocked, wrong, lines=SHORT_LINES)
    s.run(P[0], "chat", "원인은 홍보 부족이 아니라 행사장이 좁았던 것입니다.")
    # 답 전체가 막히면 초안은 그대로이고, 답은 다음에 함께 보냅니다.
    assert len(sent) == 3 and work_of(s).cause == SHORT_FIELDS["cause"]
    s.run(P[0], "chat", "행사장은 작은 방이었습니다.")
    assert work_of(s).cause == "" and SHORT_FIELDS["cause"] not in s.r.entries[P[0]].body


def test_reasons_in_the_next_lines_do_not_block_the_draft():
    """미달의 대응과 계획을 다른 줄에 적은 메모입니다. 섞인 칸만 비우고 같은 문장은 한 번만 씁니다."""
    lines = (
        "설명회 모집: 목표 40명 중 실제 28명만 참석해 미달함",
        "안내를 다시 보냄",
        "다음 분기에는 홍보를 2주 앞당길 계획",
    )
    again = "안내를 다시 보냈습니다."
    answer = goal_answer(
        wrote(1, "", "설명회에 28명이 참석했습니다."), wrote(2, again), item(3, action="", unfinished=True),
        **SHORT, short_number=1, response=again, plan="다음 분기에는 홍보를 2주 앞당기겠습니다.",
    )  # fmt: skip
    s, sent = analyzed(answer, lines=lines)
    assert len(sent) == 1 and work_of(s).plan == ""
    assert s.r.entries[P[0]].body == f"{SHORT_LINE} {again}"
    assert missing(s) == []


@pytest.mark.parametrize("field", ["action", "result", "team_action", "achievement", "comment"])
def test_sentences_from_another_source_are_still_blocked(field):
    mixed = {**SHORT_ITEMS[1], field: "안내문 7부를 정비했습니다."}
    fields = {**SHORT_FIELDS, "cause": "안내문 7부만 정비해 홍보가 부족했습니다."}
    s, sent = analyzed(
        goal_answer(SHORT_ITEMS[0], mixed, **fields),
        goal_answer(*SHORT_ITEMS, **SHORT_FIELDS),
        lines=SHORT_LINES,
    )
    assert sent[1][0]["rejected"]["reason"].startswith("원문 2번 문장: 입력하지 않은 수치입니다")
    assert s.r.entries[P[0]].body == f"{SHORT_LINE} 홍보가 부족했습니다. 안내문 7부를 정비했습니다."


def test_wrong_short_number_is_rewritten():
    good = goal_answer(*SHORT_ITEMS, **SHORT_FIELDS)
    s, sent = analyzed({**good, "short_number": 1}, good, lines=SHORT_LINES)
    assert len(sent) == 2 and work_of(s).short_number == 2


def test_draft_that_cannot_be_shown_is_rewritten():
    # 칸마다 보면 맞지만 미달한 성과의 초안에는 쓸 수 없는 말입니다.
    boast = wrote(1, "안내문 7부를 성공적으로 정비했습니다.")
    s, sent = analyzed(
        goal_answer(boast, SHORT_ITEMS[1], **SHORT_FIELDS),
        goal_answer(*SHORT_ITEMS, **SHORT_FIELDS),
        lines=SHORT_LINES,
    )
    assert "과장 표현" in sent[1][0]["rejected"]["reason"]
    assert "성공적" not in s.r.entries[P[0]].body


# 한 줄은 미달이고 다른 줄은 목표를 이룬 성과

SHORT_MEMO = "설명회 모집: 목표 40명 중 실제 28명만 참석해 미달함"
REACHED = (
    ("교육 일정을 조정해 이수율 90% 달성함", "", "교육 일정을 조정해 이수율 90%를 달성했습니다."),
    ("안내문 배포 목표 30부 달성", "안내문 배포 목표 30부를 달성했습니다.", "안내문을 배포했습니다."),
    ("교육 이수 목표를 초과 달성함", "교육 이수 목표를 초과 달성했습니다.", "교육을 진행했습니다."),
    ("시연회를 성공적으로 마침", "", "시연회를 성공적으로 마쳤습니다."),
)


def reached(line, result, comment, *, fields=None, short=SHORT_MEMO, stage="", **updates):
    """1번은 미달, 2번은 line을 적은 성과와 그 답입니다."""
    answer = goal_answer(
        wrote(1, "", "설명회 목표 40명 중 28명이 참석했습니다."), wrote(2, comment, result),
        **({**SHORT, "short_number": 1} if fields is None else fields), **updates,
    )  # fmt: skip
    s, sent = live(answer, answer)
    if stage:
        s.run(P[0], "role", "직책자")
        s.run(P[0], "stage", stage)
    s.run(P[0], "import", memo_of((GUIDE, (short, line))))
    return s, sent


@pytest.mark.parametrize("line, result, comment", REACHED)
@pytest.mark.parametrize("fields", [None, {}], ids=["short", "blank"])
def test_goal_reached_in_another_source_is_written(line, result, comment, fields):
    s, sent = reached(line, result, comment, fields=fields)
    s.run(P[0], "analyze")
    e = s.r.entries[P[0]]
    assert len(sent) == 1 and (result or comment) in f"{e.achievement}\n{e.body}"
    s.run(P[0], "accept")
    assert s.r.entries[P[0]].status == "CONFIRMED"


FALSE_CLAIMS = (
    "설명회 모집 목표 40명을 달성했습니다.",
    "설명회 모집 목표를 달성했습니다.",
    "설명회 목표를 달성했습니다.",
    "모집 목표 40명을 달성했습니다.",
    "목표를 초과 달성했습니다.",
    "설명회를 성공적으로 마쳤습니다.",
)


# 원문에 적은 '달성했습니다'가 다른 업무의 달성까지 뒷받침하지는 않습니다.
CLAIM_LINES = (REACHED[1][0], "안내문 배포 목표 30부를 달성했습니다.")


@pytest.mark.parametrize("line", CLAIM_LINES)
@pytest.mark.parametrize("claim", FALSE_CLAIMS)
def test_false_claim_is_blocked_as_a_sentence_of_another_source(claim, line):
    for result, comment in ((claim, "안내문을 배포했습니다."), ("", claim)):
        s, sent = reached(line, result, comment)
        with pytest.raises(FactError):
            s.run(P[0], "analyze")
        assert len(sent) == 2 and s.r.entries[P[0]].body == ""


@pytest.mark.parametrize("line", CLAIM_LINES)
@pytest.mark.parametrize("claim", [*FALSE_CLAIMS, "설명회 목표 30부를 달성했습니다."])
def test_false_claim_is_blocked_in_an_edit(claim, line):
    s, _ = reached(line, *REACHED[1][1:])
    s.run(P[0], "analyze")
    before = s.r.entries[P[0]].body
    with pytest.raises(FactError):
        s.run(P[0], "edit", f"{before} {claim}")
    assert s.r.entries[P[0]].body == before


@pytest.mark.parametrize("stage", ["", *STAGES[1:]])
@pytest.mark.parametrize(
    "short, line, claim",
    [
        # 업무 이름이 '설명회를 열어'로 읽혀도 미달을 적은 원문의 낱말로 찾습니다.
        ("설명회를 열어 목표 40명 중 28명을 모집함", REACHED[1][0], "설명회 모집 목표를 달성했습니다."),
        (SHORT_MEMO, REACHED[1][0], "참석 인원 목표를 달성했습니다."),
        # 두 업무에 모두 있는 낱말뿐이라 어느 업무인지 알 수 없습니다.
        (SHORT_MEMO, f"설명회 {REACHED[1][0]}", "설명회 목표를 달성했습니다."),
        # 어느 업무인지 적지 않았습니다.
        (SHORT_MEMO, REACHED[1][0], "목표를 모두 달성했습니다."),
        (SHORT_MEMO, f"상반기 {REACHED[1][0]}", "상반기 목표를 모두 달성했습니다."),
        (SHORT_MEMO, "안내문 배포 목표 30부를 모두 채웠음", "목표를 모두 채워 달성했습니다."),
    ],
)
def test_claim_about_the_missed_goal_is_blocked(short, line, claim, stage):
    for result, comment in ((claim, "안내문을 배포했습니다."), ("", claim)):
        s, _ = reached(line, result, comment, short=short, stage=stage)
        with pytest.raises(FactError):
            s.run(P[0], "analyze")
        assert s.r.entries[P[0]].body == ""


@pytest.mark.parametrize(
    "line, claim",
    [
        (REACHED[1][0], "안내문 배포 목표 30부를 달성했고 참석 인원 목표도 달성했습니다."),
        ("안내문 배포 목표 30부 중 30부 배포해 달성함", "참석 목표를 100% 달성했습니다."),
    ],
)
def test_claim_about_the_missed_goal_is_blocked_in_edits_and_revisions(line, claim):
    first = goal_answer(
        SHORT_ITEMS[1] | {"number": 1}, wrote(2, "안내문 30부를 배포했습니다."), **SHORT, short_number=1
    )
    bad = {"body": f"{SHORT_LINE} {claim}", "reason": ""}
    s, _ = imported(memo_of((GUIDE, (SHORT_MEMO, line))), first, bad, bad)
    s.run(P[0], "analyze")
    for args in (("edit", bad["body"]), ("revise", "이어 주세요.")):
        with pytest.raises(FactError):
            s.run(P[0], *args)
    e = s.r.entries[P[0]]
    assert claim not in e.body and e.proposal == ""


@pytest.mark.parametrize("comment", ["설명회 안내문 배포 목표를 달성했습니다.", "설명회 안내문 배포 목표 30부를 달성했습니다."])
def test_reached_goal_that_shares_a_word_with_the_missed_one_passes(comment):
    s, _ = reached(f"설명회 {REACHED[1][0]}", "", comment)
    s.run(P[0], "analyze")
    assert comment in s.r.entries[P[0]].body
    s.run(P[0], "accept")


@pytest.mark.parametrize("line, claim", [(REACHED[1][0], REACHED[1][1]), (REACHED[0][0], REACHED[0][2])])
def test_reached_goal_passes_in_drafts_edits_and_competencies(line, claim):
    note = {"name": C[1], "reason": line, "comment": claim}
    s, sent = reached(line, "", claim, competencies=[note], cause="홍보가 부족했습니다.",
                      response="안내 문자를 보냈습니다.", plan="홍보를 앞당기겠습니다.",
                      short=f"{SHORT_MEMO}, 홍보가 부족해 안내 문자를 보냄, 홍보를 앞당길 계획")  # fmt: skip
    s.run(P[0], "analyze")
    assert len(sent) == 1 and claim in s.r.entries[P[0]].body
    s.run(P[0], "edit", f"{SHORT_LINE} {claim}")
    s.run(P[0], "accept")
    s.run(C[1], "link", source=P[0])
    # 역량 문안도 초안, 확정, 직접 수정, AI 수정에서 같은 기준을 씁니다.
    assert s.r.entries[C[1]].body == claim
    s.run(C[1], "accept")
    assert s.r.entries[C[1]].status == "CONFIRMED"
    s.run(C[1], "edit", f"일정을 확인했습니다. {claim}" if "일정" in line else f"{claim} 배포했습니다.")


@pytest.mark.parametrize(
    "line",
    ["안내문 30부 배포, 목표 달성을 위해 노력함", "안내문 배포 목표 30부 달성 예정이었음",
     "안내문 배포 목표 30부 미달성", "안내문 배포 목표 30부를 달성하지 못함"],
)  # fmt: skip
def test_goal_that_was_only_aimed_at_is_not_reached(line):
    s, _ = reached(line, "안내문 배포 목표 30부를 달성했습니다.", "안내문을 배포했습니다.")
    with pytest.raises(FactError):
        s.run(P[0], "analyze")


def test_new_sentence_about_a_reached_goal_passes_in_edits_and_revisions():
    s, _ = reached(*REACHED[1])
    s.run(P[0], "analyze")
    new = f"{s.r.entries[P[0]].body} 안내문 배포는 목표 30부를 달성했습니다."
    s.run(P[0], "edit", new)
    assert s.r.entries[P[0]].body == new
    # 미달 문장을 지우면 다른 줄의 목표를 이뤘어도 막습니다.
    with pytest.raises(FactError, match="목표와 실적을 함께"):
        s.run(P[0], "edit", new.replace(SHORT_LINE, "").strip())


def test_ai_revision_uses_the_same_rule():
    first = goal_answer(
        wrote(1, "", "설명회에 28명이 참석했습니다."),
        wrote(2, "안내문을 배포했습니다.", REACHED[1][1]), **SHORT, short_number=1,
    )  # fmt: skip
    good = f"{SHORT_LINE} 안내문을 배포해 목표 30부를 달성했습니다."
    bad = f"{SHORT_LINE} 설명회 모집 목표를 달성했습니다."
    s, sent = imported(
        memo_of((GUIDE, (SHORT_MEMO, REACHED[1][0]))),
        first, {"body": bad, "reason": ""}, {"body": good, "reason": ""},
    )  # fmt: skip
    s.run(P[0], "analyze")
    s.run(P[0], "revise", "한 문장으로 이어 주세요.")
    assert "과장 표현" in sent[2][0]["rejected"]["reason"]
    assert s.r.entries[P[0]].proposal == good


@pytest.mark.parametrize(
    "said, claim, written",
    [
        ("안내문 배포는 목표 30부를 달성했어요.", "안내문 배포 목표 30부를 달성했습니다.", True),
        ("안내문 배포는 목표를 달성했습니다.", "안내문 배포 목표를 달성했습니다.", True),
        # 다른 업무를 이뤘다는 답은 미달한 업무의 근거가 아닙니다.
        ("안내문 배포는 목표를 달성했습니다.", "설명회 모집 목표를 달성했습니다.", False),
        ("안내문 배포는 목표를 달성했습니다.", "목표를 모두 달성했습니다.", False),
        ("안내문 배포는 목표를 달성했습니다.", "교육 목표를 달성했습니다.", False),
        ("안내문 배포는 목표를 달성한 게 아닙니다.", "안내문 배포 목표를 달성했습니다.", False),
    ],
)
def test_goal_reached_in_an_answer(said, claim, written):
    works = (SHORT_ITEMS[1] | {"number": 1}, wrote(2, "안내문을 배포했습니다."), wrote(3, "교육을 진행했습니다."))
    first = goal_answer(*works, **SHORT, short_number=1)
    number = 3 if "교육" in claim else 2
    claimed = [w | {"comment": claim} if w["number"] == number else w for w in works]
    second = goal_answer(*claimed, **SHORT, short_number=1)
    s, sent = imported(
        memo_of((GUIDE, (SHORT_MEMO, "안내문을 배포함", "교육을 진행함"))), first, second, second
    )
    s.run(P[0], "analyze")
    s.run(P[0], "chat", said)
    assert (claim in s.r.entries[P[0]].body) == written
    assert len(sent) == (2 if written else 3)


def test_downward_goal_is_written_about_the_evaluatee():
    s, sent = live(goal_answer(*SHORT_ITEMS[1:]), goal_answer(*SHORT_ITEMS, **SHORT_FIELDS))
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", STAGES[1])
    s.run(P[0], "import", memo_of((GUIDE, SHORT_LINES)))
    s.run(P[0], "analyze")
    assert prompts.DOWNWARD_EXTRACT in sent[1][1]
    assert "안내문 7부" in s.r.entries[P[0]].body


def test_other_work_finished_in_the_missed_source_is_written():
    done = "안내 문자 발송을 완료했습니다."
    s, sent = analyzed(
        goal_answer(wrote(1, "", done), **SHORT, short_number=1), lines=(f"{SHORT_MEMO}. 안내 문자 발송을 완료함",)
    )
    assert len(sent) == 1 and s.r.entries[P[0]].body == f"{SHORT_LINE} {done}"


def test_goal_line_period_is_grounded():
    """목표 줄의 기간은 그 아래 모든 원문의 근거입니다(#280)."""
    body = "하반기에 신청서 40건을 점검했습니다."
    s, sent = live(goal_answer(wrote(1, body)))
    s.run(P[0], "import", "하반기 목표: 안내 개선\n- 신청서 40건을 점검함")
    s.run(P[0], "analyze")
    assert s.r.entries[P[0]].body == body and len(sent) == 1


def test_period_of_another_source_is_blocked():
    s, _ = live(*[goal_answer(wrote(1, "2분기에 안내문을 정비했습니다."), wrote(2, "표지판을 교체했습니다."))] * 2)
    s.run(P[0], "import", "목표: 안내 개선\n1분기\n- 안내문을 정비함\n2분기\n- 표지판을 교체함")
    with pytest.raises(FactError, match="입력하지 않은 기간"):
        s.run(P[0], "analyze")


# 답변, 정정, AI 수정


def told(s, key=P[0]):
    return s.missing_items(key)


RENT_MASKED = wrote(1, "반납 안내 시점을 바꿨습니다.", "연체 [N]건을 줄였습니다.")
RENT_ANSWER = goal_answer(RENT_MASKED, wrote(2, "대여 기준표를 정비했습니다."))


def test_answer_goes_to_its_own_source():
    filled = wrote(1, RENT_MASKED["action"], "연체 12건을 줄였습니다.")
    second = {**RENT_ANSWER, "items": [filled, RENT_ANSWER["items"][1]]}
    s, sent = analyzed(RENT_ANSWER, second, lines=RENT_LINES, name=RENT)
    s.run(P[0], "chat", "연체는 12건 줄였습니다.")
    payload = sent[1][0]
    assert [i["text"] for i in payload["sources"]] == list(RENT_LINES)
    assert [i["number"] for i in payload["previous"]["items"]] == [1, 2]
    assert payload["input"] == "연체는 12건 줄였습니다."
    x = work_of(s)
    assert len(sent) == 2 and s.r.entries[P[0]].achievement == filled["result"]
    assert x.said == [*RENT_LINES, "연간", "연체는 12건 줄였습니다."]
    assert told(s) == []


def test_answer_written_as_a_new_number_adds_no_line():
    extra = {**RENT_ANSWER, "items": [*RENT_ANSWER["items"], wrote(9, "연체 12건을 줄였습니다.")]}
    s, sent = analyzed(RENT_ANSWER, extra, extra, lines=RENT_LINES, name=RENT)
    before = s.r.entries[P[0]].body
    s.run(P[0], "chat", "연체는 12건 줄였습니다.")
    # 한 번 다시 쓰게 하고, 그래도 넣지 못하면 알립니다.
    assert "답의 12건이(가) 문장에 없습니다." in sent[2][0]["rejected"]["reason"]
    assert s.r.entries[P[0]].body == before and told(s) == ["12건 (답변)"]


ONE_PRICE = (LINES[0], LINES[1])
FIXED = "구입비는 300만원으로 정정합니다."


def test_correction_changes_only_its_source():
    good = goal_answer(*ITEMS[:2])
    fixed = goal_answer(moved(1, "320만원", "300만원"), ITEMS[1])
    s, sent = analyzed(good, good, fixed, lines=ONE_PRICE)
    s.run(P[0], "chat", FIXED)
    e, x = s.r.entries[P[0]], work_of(s)
    # 옛 수치를 다시 쓴 답은 막힙니다.
    assert len(sent) == 3
    assert x.said[:2] == [LINES[0].replace("320만원", "300만원"), LINES[1]]
    assert "320만원" not in f"{e.achievement}{e.body}" and "300만원" in e.achievement
    assert told(s) == []


def test_correction_that_fits_two_sources_is_not_told_as_missing():
    s, sent = analyzed(buying(), buying(n1=moved(1, "320만원", "300만원")))
    s.run(P[0], "chat", FIXED)
    assert work_of(s).said[:4] == list(LINES)
    assert told(s) == [] and len(sent) == 2


TIDY = ("안내문 7부를 정비함", "공동 구매로 전환함")
TIDIED = (wrote(1, "안내문 7부를 정비했습니다."), wrote(2, "공동 구매로 전환했습니다."))
CUT = "공동 구매로 구입비가 줄었습니다."
TALKED = "거래처와 직접 협의했습니다."
LOWER = buying(n1=moved(1, "320만원", "300만원"))
# (원문, 첫 분석, 정정이나 답, 그 답의 정리, 다음 답, 다음 답의 정리, 다음 초안에 남아야 할 말)
FOLLOWED = {
    "number": (LINES, buying(), FIXED, LOWER, TALKED, LOWER, "300만원"),
    "role": (
        TIDY,
        goal_answer(*TIDIED),
        "안내문은 제가 아니라 팀이 정비했습니다.",
        goal_answer(TEAM := wrote(1, "", "안내문 7부가 정비됐습니다.", team_action="팀은 안내문 7부를 정비했습니다."), TIDIED[1]),
        CUT,
        goal_answer(TEAM, wrote(2, "공동 구매로 전환했습니다.", "구입비가 줄었습니다.")),
        "안내문 7부가 정비됐습니다.",
    ),
    "fact": (
        TIDY,
        goal_answer(*TIDIED),
        "공동 구매가 아니라 개별 구매로 전환했습니다.",
        goal_answer(TIDIED[0], wrote(2, "개별 구매로 전환했습니다.")),
        "구입비가 줄었습니다.",
        goal_answer(TIDIED[0], wrote(2, "개별 구매로 전환했습니다.", "구입비가 줄었습니다.")),
        "개별 구매",
    ),
    "added": (
        TIDY,
        goal_answer(*TIDIED),
        TALKED,
        goal_answer(TIDIED[0], wrote(2, "거래처와 직접 협의해 공동 구매로 전환했습니다.")),
        "확인 시간이 줄었습니다.",
        goal_answer(
            wrote(1, TIDIED[0]["action"], "확인 시간이 줄었습니다."),
            wrote(2, "거래처와 직접 협의해 공동 구매로 전환했습니다."),
        ),
        "거래처와 직접 협의",
    ),
    "finished": (
        (TIDY[0], "신규 거래처와 계약할 예정"),
        goal_answer(TIDIED[0], item(2, action="", unfinished=True)),
        "신규 거래처와 계약했습니다.",
        goal_answer(TIDIED[0], wrote(2, "신규 거래처와 계약했습니다.")),
        "안내문 정비로 문의가 줄었습니다.",
        goal_answer(
            wrote(1, TIDIED[0]["action"], "안내문 정비로 문의가 줄었습니다."),
            wrote(2, "신규 거래처와 계약했습니다."),
        ),
        "신규 거래처와 계약했습니다.",
    ),
    "masked": (
        RENT_LINES,
        RENT_ANSWER,
        "연체는 12건 줄였습니다.",
        goal_answer(
            FILLED := wrote(1, RENT_MASKED["action"], "연체 12건을 줄였습니다."),
            RENT_ANSWER["items"][1],
        ),
        "기준표 정비로 문의가 줄었습니다.",
        goal_answer(FILLED, wrote(2, "대여 기준표를 정비했습니다.", "문의가 줄었습니다.")),
        "12건",
    ),
}


@pytest.mark.parametrize("case", FOLLOWED.values(), ids=FOLLOWED)
def test_earlier_answers_are_sent_with_the_next_answer(case):
    lines, first, told_first, after_first, told_next, after_next, kept = case
    s, sent = analyzed(first, after_first, after_next, lines=lines)
    assert sent[0][0]["answers"] == []
    s.run(P[0], "chat", told_first)
    assert (sent[1][0]["answers"], sent[1][0]["input"]) == ([], told_first)
    s.run(P[0], "chat", told_next)
    assert (sent[2][0]["answers"], sent[2][0]["input"]) == ([told_first], told_next)
    e = s.r.entries[P[0]]
    assert kept in f"{e.achievement}\n{e.body}" and told(s) == [] and len(sent) == 3
    assert "반영하지 못했습니다" not in e.turns[-1].reply


BACK = buying(n2=wrote(2, "거래처와 직접 협의해 신규 거래처를 확보했습니다.", ITEMS[1]["result"]))
KEPT = {**BACK, "items": [LOWER["items"][0], *BACK["items"][1:]]}


def corrected(*answers, **settings):
    """구입비를 300만원으로 정정한 성과입니다."""
    s, sent = analyzed(buying(), LOWER, *answers, **settings)
    s.run(P[0], "chat", FIXED)
    return s, sent


def test_corrected_number_that_comes_back_is_rewritten_once():
    s, sent = corrected(BACK, KEPT)
    s.run(P[0], "chat", TALKED)
    e = s.r.entries[P[0]]
    assert "300만원" in sent[3][0]["rejected"]["reason"] and len(sent) == 4
    assert "300만원" in e.achievement and "320만원" not in e.achievement
    assert "거래처와 직접 협의" in e.body


def test_corrected_number_that_comes_back_twice_is_not_used():
    s, sent = corrected(BACK, BACK, KEPT, KEPT)
    e = s.r.entries[P[0]]
    before = (e.achievement, e.body)
    assert s.run(P[0], "chat", TALKED) == "PARTIAL"
    e = s.r.entries[P[0]]
    assert (e.achievement, e.body) == before and "300만원" in e.achievement
    assert "초안에 반영하지 못했습니다" in e.turns[-1].reply and len(sent) == 4
    # 반영하지 못한 답은 이번 답과 함께 보내고, 반영한 답처럼 보내지 않습니다.
    s.run(P[0], "chat", "확인 절차도 함께 봤습니다.")
    assert sent[4][0]["answers"] == [FIXED]
    assert sent[4][0]["input"] == f"{TALKED}\n확인 절차도 함께 봤습니다."
    s.run(P[0], "chat", "정리한 내용이 전부입니다.")
    assert sent[5][0]["answers"] == [FIXED, TALKED, "확인 절차도 함께 봤습니다."]


@pytest.mark.parametrize(
    "value, way_out",
    [("300만원", "300만원은"), ("30%", "30%는"), ("12회", "12회는"), ("300", "300은")],
)
def test_blocked_correction_tells_how_to_drop_the_number(value, way_out):
    assert goal_items.drop_advice(value) == f"빼려면 ‘{way_out} 뺍니다’처럼 수치를 적어 주세요."


def test_corrected_number_can_be_dropped_as_the_reply_says():
    dropped = buying(
        n1={**ITEMS[0], "result": "", "achievement": "", "comment": ITEMS[0]["action"]}
    )
    s, sent = corrected(dropped, dropped, dropped, dropped)
    advice = "빼려면 ‘300만원은 뺍니다’처럼 수치를 적어 주세요."
    s.run(P[0], "chat", "공동 구매 절감액은 확인되지 않아 빼 주세요.")
    assert s.r.entries[P[0]].turns[-1].reply.endswith(f"앞서 정정한 수치가 빠졌습니다: 300만원. {advice}")
    assert "빼려면" not in json.dumps(sent, ensure_ascii=False) and "rejected" in sent[3][0]
    s.run(P[0], "chat", "300만원은 뺍니다")
    e = s.r.entries[P[0]]
    assert "반영하지 못했습니다" not in e.turns[-1].reply and work_of(s).unread == []
    assert "300만원" not in f"{e.achievement}{e.body}" and "320만원" not in f"{e.achievement}{e.body}"


def test_corrected_number_that_comes_back_beside_a_new_number_is_not_used():
    price = "신규 거래처에서 단가를 20만원 낮췄습니다."
    cut = wrote(2, ITEMS[1]["action"], price)
    back, kept = buying(n2=cut), buying(n1=LOWER["items"][0], n2=cut)
    s, sent = corrected(back, back)
    s.run(P[0], "chat", price)
    e = s.r.entries[P[0]]
    assert "초안에 반영하지 못했습니다" in e.turns[-1].reply and len(sent) == 4
    assert "300만원" in e.achievement and "320만원" not in e.achievement
    s, sent = corrected(kept)
    s.run(P[0], "chat", price)
    e = s.r.entries[P[0]]
    assert "300만원" in e.achievement and "20만원" in e.achievement and len(sent) == 3


def test_number_can_be_corrected_again():
    lowest = buying(n1=moved(1, "320만원", "280만원"))
    s, sent = corrected(lowest, lowest)
    again = "구입비는 280만원으로 정정합니다."
    s.run(P[0], "chat", again)
    assert "280만원" in s.r.entries[P[0]].achievement and len(sent) == 3
    s.run(P[0], "chat", TALKED)
    assert sent[3][0]["answers"] == [FIXED, again] and len(sent) == 4
    assert "280만원" in s.r.entries[P[0]].achievement


def test_answers_after_a_conflict_are_sent_in_order():
    s, sent = corrected({**LOWER, "conflict": True}, KEPT, KEPT)
    s.run(P[0], "chat", "거래처와 협의했습니다. 거래처는 3곳입니다.")
    assert s.r.entries[P[0]].turns[-1].reply == CONFLICT_REPLY
    # 충돌을 묻는 중인 답은 반영한 답으로 보내지 않습니다.
    s.run(P[0], "chat", TALKED)
    assert sent[3][0]["answers"] == [FIXED]
    assert sent[3][0]["input"].split("\n") == ["거래처와 협의했습니다.", TALKED]
    assert not work_of(s).conflict and "300만원" in s.r.entries[P[0]].achievement
    s.run(P[0], "chat", "정리한 내용이 전부입니다.")
    assert sent[4][0]["answers"][0] == FIXED and TALKED in sent[4][0]["answers"][-1]
    assert len(sent) == 5 and "300만원" in s.r.entries[P[0]].achievement


def test_corrected_number_comes_back_in_a_downward_review():
    def about(answer):
        items = [
            {**i, "comment": f"피평가자는 {i['comment']}", "action": f"피평가자는 {i['action']}"}
            for i in answer["items"]
        ]
        return {**answer, "items": items}

    s, sent = live(*map(about, (buying(), LOWER, buying(), LOWER)))
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", STAGES[1])
    s.run(P[0], "import", memo_of((BUY, LINES)))
    s.run(P[0], "analyze")
    s.run(P[0], "chat", FIXED)
    s.run(P[0], "chat", "피평가자가 거래처와 협의했습니다.")
    assert sent[2][0]["answers"] == [FIXED] and "300만원" in sent[3][0]["rejected"]["reason"]
    assert "300만원" in s.r.entries[P[0]].achievement and len(sent) == 4


def test_removed_information_is_not_sent_again_as_an_earlier_answer():
    s, sent = analyzed(buying(), BACK, BACK)
    s.run(P[0], "chat", "김가상 대리와 직접 협의했습니다. 연락처는 010-1234-5678입니다.")
    s.run(P[0], "chat", "메일은 gasang@example.com입니다.")
    assert len(sent) == 2
    s.run(P[0], "chat", TALKED)
    (answer,) = sent[2][0]["answers"]
    assert "협의했습니다" in answer
    everything = json.dumps(sent, ensure_ascii=False)
    assert not [word for word in ("김가상", "1234", "gasang") if word in everything]


def test_blocked_answer_keeps_the_draft_and_the_items():
    s, _ = analyzed(buying(), SWAPPED, SWAPPED)
    body, items = s.r.entries[P[0]].body, work_of(s).items
    assert s.run(P[0], "chat", "거래처와 직접 협의했습니다.") == "PARTIAL"
    assert (s.r.entries[P[0]].body, work_of(s).items) == (body, items)
    assert "초안에 반영하지 못했습니다" in s.r.entries[P[0]].turns[-1].reply


def test_conflict_is_cleared_by_the_right_value():
    s, _ = analyzed({**buying(), "conflict": True}, buying(n1=moved(1, "320만원", "300만원")))
    assert s.r.entries[P[0]].turns[-1].reply == CONFLICT_REPLY and told(s) == []
    s.run(P[0], "chat", "공동 구매 구입비는 300만원으로 정정합니다.")
    assert not work_of(s).conflict and "300만원" in s.r.entries[P[0]].achievement


def test_revision_keeps_the_pairs_and_tells_what_is_missing():
    short = " ".join(i["comment"] for i in ITEMS)
    s, sent = analyzed(buying(n1=wrote(1, LINES[0].replace("절감함", "절감했습니다."))), {"body": short, "reason": ""})
    assert told(s) == []
    s.run(P[0], "revise", "짧게 다듬어 주세요.")
    payload, system = sent[1]
    lines = payload["facts"].split("\n")
    assert [line[:3] for line in lines] == ["1. ", "2. ", "3. ", "4. "]
    assert ITEMS[2]["action"] in lines[2] and ITEMS[2]["result"] in lines[2]
    assert "번호마다 서로 다른 실적" in system
    # 제안을 받아들이기 전에도, 받아들인 뒤에도 빠진 값을 알립니다.
    assert s.r.entries[P[0]].proposal == short
    want = [f"320만원 ({LINES[0]})"]
    assert told(s) == want
    s.run(P[0], "apply")
    assert told(s) == want
    # 직접 고친 글에서는 일부러 지웠을 수 있습니다.
    s.run(P[0], "edit", f"{short} 끝냈습니다.")
    assert told(s) == []


# 수치도 결과도 없는 실적입니다.
REUSED = "재고를 재사용함"
REUSE_LINES = (LINES[0], REUSED, LINES[3])
REUSE = goal_answer(ITEMS[0], wrote(2, "재고를 재사용했습니다."), {**ITEMS[3], "number": 3})


@pytest.mark.parametrize(
    "kept, want",
    [
        ("", [REUSED]),
        ("재고 물품을 다시 활용해 전시를 준비했습니다.", []),
    ],
    ids=["left out", "reworded"],
)
def test_revision_that_leaves_out_a_whole_source_is_told(kept, want):
    body = " ".join(filter(None, (ITEMS[0]["comment"], kept, ITEMS[3]["comment"])))
    s, _ = analyzed(REUSE, {"body": body, "reason": ""}, lines=REUSE_LINES)
    assert told(s) == []
    s.run(P[0], "revise", "짧게 다듬어 주세요.")
    assert s.r.entries[P[0]].proposal == body and told(s) == want
    # 카드는 AI가 정리한 문장을 보여 주므로 그대로입니다.
    assert [i["status"] for i in goal_items.view(work_of(s))] == ["included"] * 3
    s.run(P[0], "apply")
    assert told(s) == want
    s.run(P[0], "edit", f"{body} 끝냈습니다.")
    assert told(s) == []


def test_facts_have_the_shortfall_and_the_answers():
    s, _ = analyzed(goal_answer(*SHORT_ITEMS, **SHORT_FIELDS), lines=SHORT_LINES)
    s.run(P[0], "contribution", "관람 안내에 도움이 됐습니다.")
    assert goal_items.facts(work_of(s)).split("\n") == [
        "1. 안내문 7부를 정비했습니다.",
        "2. 설명회에 28명이 참석했습니다.",
        SHORT_LINE,
        "홍보가 부족했습니다.",
        "관람 안내에 도움이 됐습니다.",
    ]


def test_missing_items_only_for_an_analyzed_goal():
    s, _ = imported(memo_of((BUY, LINES), rest=REST[:1]), split_answer(REST[0]), buying(2), buying(2))
    assert [told(s, key) for key in (*P, C[0])] == [[], [], []]
    s.run(P[0], "analyze")
    assert [told(s, key) for key in P] == [[LINES[1]], []]


def test_same_fields_keep_the_old_items():
    reworded = buying(n2={**ITEMS[1], "comment": "신규 거래처를 확보하였습니다."})
    s, _ = analyzed(buying(), reworded)
    body, items = s.r.entries[P[0]].body, work_of(s).items
    s.run(P[0], "chat", "앞에 적은 내용이 전부입니다.")
    assert (s.r.entries[P[0]].body, work_of(s).items) == (body, items)


def test_same_fields_take_the_new_items_when_they_miss_less():
    # 행동과 결과 칸은 같고 빠졌던 값만 문장에 들어온 답입니다.
    lost = {**ITEMS[0], "achievement": "공동 구매로 구입비를 절감했습니다."}
    s, _ = analyzed(buying(n1=lost), buying(n1=lost), buying())
    assert told(s) == [f"320만원 ({LINES[0]})"]
    s.run(P[0], "chat", "앞에 적은 내용이 전부입니다.")
    assert told(s) == [] and "320만원" in s.r.entries[P[0]].achievement


# 응답


def shown(s):
    """브라우저가 받는 응답 그대로입니다."""
    return json.loads(json.dumps(jsonable_encoder(api.view(s, s.notice)), ensure_ascii=False))


IMPORT_FIELDS = {
    "id", "title", "slot", "confirmed_fields", "missing_fields", "source_quote",
    "expected_questions", "is_shortfall", "items",
}  # fmt: skip


def test_response_shows_the_sources_before_the_analysis():
    s, _ = imported(memo_of((BUY, LINES), rest=REST[:1]), split_answer(REST[0]))
    data = shown(s)
    goal, work = data["imports"]
    assert set(goal) == set(work) == IMPORT_FIELDS
    assert goal["items"] == [
        {"quote": quote, "text": "", "status": "pending", "values": []} for quote in LINES
    ]
    assert (goal["missing_fields"], goal["expected_questions"]) == ([], 0)
    assert work["items"] == [] and work["missing_fields"] and work["expected_questions"]
    assert data["missing_items"] == {P[0]: [], P[1]: []}
    for x in data["review"]["experiences"].values():
        assert not {"memo_units", "items", "short_number"} & x.keys()


def test_response_pairs_each_source_with_its_sentence():
    lines = (*LINES, "2분기에 거래처 3곳을 더 찾을 예정")
    answer = buying(4, n1=moved(1, " 320만원", ""))
    answer["items"].append(item(5, action="", unfinished=True))
    s, _ = analyzed(answer, answer, lines=lines)
    data = shown(s)
    (goal,) = data["imports"]
    assert [(i["quote"], i["status"], i["values"]) for i in goal["items"]] == [
        (lines[0], "missing", ["320만원"]),
        (lines[1], "included", []),
        (lines[2], "included", []),
        (lines[3], "missing", []),
        (lines[4], "unfinished", []),
    ]
    assert goal["items"][1]["text"] == f"{ITEMS[1]['achievement']} {ITEMS[1]['comment']}"
    assert goal["items"][3]["text"] == goal["items"][4]["text"] == ""
    assert data["missing_items"] == {P[0]: [f"320만원 ({lines[0]})", lines[3]], P[1]: []}
    # 정리한 문장은 나중에 초안을 고쳐도 그대로입니다.
    s.run(P[0], "edit", "물품을 샀습니다.")
    after = shown(s)
    assert after["imports"][0]["items"] == goal["items"] and after["missing_items"][P[0]] == []


def test_response_without_goals_has_empty_items():
    s = ReviewService()
    s.run(P[0], "import", WORK_MEMO)
    data = shown(s)
    assert [i["items"] for i in data["imports"]] == [[], [], []]
    assert data["missing_items"] == {P[0]: [], P[1]: []}


# 종합평가


def overall(memo, *answers, bodies):
    """두 성과와 역량 하나를 확인한 뒤 종합평가를 만들 수 있는 상태입니다."""
    s, sent = live(*answers, *({"body": body} if isinstance(body, str) else body for body in bodies))
    s.run(P[0], "import", memo)
    for p in P:
        if s.r.entries[p].source:
            s.run(p, "analyze")
            s.run(p, "accept")
    s.run(C[1], "link", source=P[0])
    s.run(C[1], "accept")
    return s, sent


def noted(answer, text):
    return {**answer, "competencies": [{"name": C[1], "reason": text, "comment": text}]}


def test_two_goals_reach_the_overall():
    memo = memo_of(("대여 기한 준수율 95% 달성", RENT_LINES), (BUY, LINES))
    body = "연체 [N]건을 줄였습니다. 공동 구매로 구입비 320만원을 절감했습니다."
    s, sent = overall(memo, noted(RENT_ANSWER, "대여 기준표를 정비했습니다."), buying(), bodies=[body])
    s.run(O, "overall")
    given = "\n".join(sent[-1][0])
    assert "연체 [N]건" in given and "320만원" in given and "95%" not in given
    assert s.r.entries[O].body == body and s.r.entries[O].sources == [*P, C[1]]
    s.run(O, "accept")


SHORT_ANSWER = goal_answer(
    SHORT_ITEMS[1] | {"number": 1}, wrote(2, "안내문을 배포했습니다.", "안내문 배포 목표 30부를 달성했습니다."),
    **SHORT, short_number=1,
)  # fmt: skip
SHORT_GOAL = (GUIDE, (SHORT_MEMO, REACHED[1][0]))
NOTE = "안내문을 배포했습니다."
TRUE_CLAIM = "안내문 배포는 목표 30부를 달성했습니다."
FALSE_CLAIM = "설명회 모집 목표 40명을 달성했습니다."
TRAINING = ("교육 이수율 개선", ("교육 이수 목표 20명 달성",))
TRAINED = goal_answer(wrote(1, "교육을 진행했습니다.", "교육 이수 목표 20명을 달성했습니다."))
TRAIN_CLAIM = "교육 이수는 목표 20명을 달성했습니다."


@pytest.mark.parametrize(
    "memo, answers, claim",
    [
        (memo_of(SHORT_GOAL), [], TRUE_CLAIM),
        (memo_of(SHORT_GOAL, TRAINING), [TRAINED], TRUE_CLAIM),
        # 미달이 없는 다른 성과에서 이룬 목표입니다.
        (memo_of(SHORT_GOAL, TRAINING), [TRAINED], TRAIN_CLAIM),
    ],
)
def test_reached_goal_passes_in_the_overall(memo, answers, claim):
    revised = f"{claim} 안내문을 배포했습니다."
    s, _ = overall(
        memo, noted(SHORT_ANSWER, NOTE), *answers, bodies=[claim, {"body": revised, "reason": claim}]
    )
    s.run(O, "overall")
    assert s.r.entries[O].body == claim
    s.run(O, "revise", "이어 주세요.")
    assert s.r.entries[O].proposal == revised
    s.run(O, "apply")
    s.run(O, "edit", f"{claim} {SHORT_LINE}")
    s.run(O, "accept")
    with pytest.raises(FactError):
        s.run(O, "edit", f"{claim} {FALSE_CLAIM}")


@pytest.mark.parametrize("claim", [FALSE_CLAIM, "모집 목표 40명을 달성했습니다.", "설명회 목표 20명을 달성했습니다."])
def test_missed_goal_is_still_blocked_in_the_overall(claim):
    s, _ = overall(
        memo_of(SHORT_GOAL, TRAINING), noted(SHORT_ANSWER, NOTE), TRAINED, bodies=[claim, claim]
    )
    with pytest.raises(FactError):
        s.run(O, "overall")
    assert (s.r.entries[O].body, s.r.entries[O].sources) == ("", [])


def plain_answer(action, result, **updates):
    return {
        "situation": "", "task": "", "team_action": "", "action": action, "result": result,
        "conflict": False, "multiple": False, "reject": False, "competencies": [],
        "title": "모집", "achievement": result, "comment": action, "feedback": "", **updates,
    }  # fmt: skip


def test_one_goal_and_one_plain_work_in_the_overall():
    """목표 외 업무가 미달이어도 목표 단위에서 이룬 목표는 쓰고, 미달한 목표는 막습니다."""
    split = {"cases": [{"title": "설명회 모집", "source_quote": SHORT_MEMO, **SHORT}], "reject": False}
    plain = plain_answer("안내 문자를 보냈습니다.", "", **SHORT)
    first = noted(TRAINED, "교육을 진행했습니다.")
    # 답은 나누기, 성과 1, 성과 2 순서로 씁니다.
    quote = f"{SHORT_MEMO}, 안내 문자를 보냄"
    split["cases"][0]["source_quote"] = quote
    for claim, passes in ((TRAIN_CLAIM, True), (FALSE_CLAIM, False)):
        s, _ = overall(memo_of(TRAINING, rest=(quote,)), split, first, plain, bodies=[claim, claim])
        if passes:
            s.run(O, "overall")
            assert s.r.entries[O].body == claim
            s.run(O, "accept")
        else:
            with pytest.raises(FactError):
                s.run(O, "overall")


def test_overall_without_goals_is_unchanged():
    works = (f"설명회: {SHORT_MEMO}, 안내 문자를 보냄", "교육: 교육을 진행함, 이수 목표 20명 달성")
    answers = (
        split_works(*works),
        noted(plain_answer("안내 문자를 보냈습니다.", "", **SHORT), "안내 문자를 보냈습니다."),
        plain_answer("교육을 진행했습니다.", "이수 목표 20명을 달성했습니다."),
    )
    memo = "\n".join(f"- {work}" for work in works)
    s, _ = overall(memo, *answers, bodies=[TRAIN_CLAIM, TRAIN_CLAIM])
    with pytest.raises(FactError, match="목표를 모두 이루지"):
        s.run(O, "overall")


def test_team_sentence_of_one_source_is_added_to_the_overall():
    lines = ("팀이 안내문을 정비하고 문의 15건이 감소함", "팀이 표지판 6곳을 교체함, 문의를 분류함")
    answer = goal_answer(
        wrote(1, "안내문 문구를 썼습니다.", "문의 15건이 감소했습니다.", achievement="",
              team_action="팀은 안내문을 정비했습니다."),
        wrote(2, "문의를 분류했습니다.", team_action="팀은 표지판 6곳을 교체했습니다."),
    )  # fmt: skip
    memo = memo_of((GUIDE, (f"{lines[0]}, 안내문 문구를 씀", lines[1])))
    s, _ = overall(memo, noted(answer, "문의를 분류했습니다."), bodies=["문의를 분류했습니다."])
    s.run(O, "overall")
    assert s.r.entries[O].body == (
        "팀은 안내문을 정비했습니다. 문의 15건이 감소했습니다. 문의를 분류했습니다."
    )


# 제목


def test_goal_name_is_the_title_but_not_a_fact():
    name = "대여 기한 준수율 95% 달성"
    s, _ = analyzed(buying(), name=name)
    assert s.r.entries[P[0]].title == name
    s.run(P[0], "confirm")
    claim = buying(n4=wrote(4, "준수율 95%를 달성하도록 절차를 통합했습니다."))
    s, _ = imported(memo_of((name, LINES)), claim, claim)
    with pytest.raises(FactError, match="95%"):
        s.run(P[0], "analyze")


def test_title_follows_the_goal():
    s, _ = analyzed(buying())
    for args, title in (
        ((GUIDE,), GUIDE),
        (("",), "물품 구입 개선"),
        ((RENT,), RENT),
        (("", OFF_GOAL), "물품 구입 개선"),
    ):
        s.run(P[0], "goal", *args)
        assert (work_of(s).title, s.r.entries[P[0]].title) == (title, title)
    s.run(P[0], "confirm")


def test_goal_removed_before_the_analysis_leaves_the_ai_title():
    s, _ = imported(memo_of((BUY, LINES)), buying())
    s.run(P[0], "goal", "")
    assert (work_of(s).title, s.r.entries[P[0]].title) == ("", "")
    s.run(P[0], "analyze")
    assert s.r.entries[P[0]].title == "물품 구입 개선"


def test_off_goal_keeps_a_line_for_each_source():
    claim = "공동 구매로 구입비 320만원을 절감해 목표를 달성했습니다."
    s, _ = analyzed(buying(n1={**ITEMS[0], "achievement": claim}))
    s.run(P[0], "goal", "", OFF_GOAL)
    assert s.r.entries[P[0]].achievement.split("\n") == [i["achievement"] for i in ITEMS[:3]]


def test_off_goal_keeps_an_applied_revision():
    claim = "공동 구매로 구입비 320만원을 절감해 목표를 달성했습니다."
    revised = " ".join(["여러 부서와 물품을 함께 구입했습니다.", *(i["comment"] for i in ITEMS[1:])])
    for body in (revised, f"{revised} {claim}"):
        s, _ = analyzed(buying(n1={**ITEMS[0], "achievement": claim}), {"body": body, "reason": ""})
        s.run(P[0], "revise", "짧게 다듬어 주세요.")
        s.run(P[0], "apply")
        assert s.r.entries[P[0]].body == body
        s.run(P[0], "goal", "", OFF_GOAL)
        e = s.r.entries[P[0]]
        assert e.body == revised and e.proposal == ""
        assert e.achievement.split("\n") == [i["achievement"] for i in ITEMS[:3]]
        s.run(P[0], "confirm")


def test_off_goal_keeps_a_revision_that_is_not_applied():
    claim = "공동 구매로 구입비 320만원을 절감해 목표를 달성했습니다."
    revised = " ".join(["여러 부서와 물품을 함께 구입했습니다.", *(i["comment"] for i in ITEMS[1:])])
    for proposal, left_over in ((revised, revised), (f"{revised} {claim}", revised), (claim, "")):
        for edited in (False, True):
            s, _ = analyzed(
                buying(n1={**ITEMS[0], "achievement": claim}), {"body": proposal, "reason": ""}
            )
            body = s.r.entries[P[0]].body
            if edited:
                body = body.replace("전환했습니다", "바꿨습니다")
                s.run(P[0], "edit", body)
            s.run(P[0], "revise", "짧게 다듬어 주세요.")
            assert s.r.entries[P[0]].proposal == proposal
            s.run(P[0], "goal", "", OFF_GOAL)
            e = s.r.entries[P[0]]
            assert (e.body, e.proposal) == (body, left_over)
            if left_over:
                s.run(P[0], "apply")
                s.run(P[0], "confirm")


# 합치기와 묶기


def test_goal_work_cannot_be_grouped_or_merged():
    s, _ = imported(memo_of((BUY, LINES), rest=REST), split_answer(*REST))
    goal, first, second = s.r.import_ids
    message = (
        "목표로 정리한 성과에는 다른 업무를 합치거나 묶을 수 없습니다."
        " 메모에서 그 목표 아래로 옮겨 다시 붙여넣어 주세요."
    )
    before = s.r.model_copy(deep=True)
    for args in (
        (P[0], "group", "", second),
        (P[1], "group", "", goal),
        (P[0], "merge", second, goal),
        (P[0], "merge", goal, first),
    ):
        with pytest.raises(ValueError) as error:
            s.run(*args)
        assert str(error.value) == message
    assert s.r == before
    s.run(UNUSED_SLOT, "assign", source=first)
    s.run(P[1], "assign", source=goal)
    assert [works_of(s, p) for p in P] == [[], [BUY]]


BAD_TITLE = {"title": "구입비 999만원 절감"}


def test_unused_ai_title_does_not_block_the_analysis():
    s, sent = analyzed({**buying(), **BAD_TITLE})
    assert len(sent) == 1 and s.r.entries[P[0]].title == BUY
    assert work_of(s).analysis.title == ""
    s.run(P[0], "goal", "")
    assert s.r.entries[P[0]].title == "업무 수행 내역"
    s.run(P[0], "confirm")


def test_ai_title_is_still_checked_without_a_goal_name():
    s, sent = imported(memo_of((BUY, LINES)), {**buying(), **BAD_TITLE}, buying())
    s.run(P[0], "goal", "")
    s.run(P[0], "analyze")
    assert "9,990,000원" in sent[1][0]["rejected"]["reason"]
    assert s.r.entries[P[0]].title == "물품 구입 개선"
