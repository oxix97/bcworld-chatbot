"""세부 실적으로 초안을 만들고 빠진 것을 찾는지 확인합니다(#289). 예시는 모두 가상 사례입니다."""

import pytest

from review_chatbot.ai.goal_sections import goal_sections
from review_chatbot.ai.schemas import Analysis, SplitCase, WorkItem
from review_chatbot.domain.models import Experience
from review_chatbot.policies import ai_grounding, goal_items
from review_chatbot.policies import shortfall as shortfall_policy
from review_chatbot.policies.writing import closed

SOURCES = (
    "안내문 정비로 문의 15건 감소",
    "설명회 모집: 목표 40명 중 실제 28명만 참석해 미달함",
    "표지판 6곳 교체",
)
SHORT = "설명회 모집 목표 40명 대비 실적은 28명에 그쳐 목표에 미치지 못했습니다."


def item(number, comment="", achievement="", **updates):
    fields = {"action": comment, "result": achievement, "team_action": "", "unfinished": False}
    return WorkItem(
        **{**fields, **updates}, number=number, comment=comment, achievement=achievement
    )


ITEMS = (
    item(1, "안내문을 정비했습니다.", "안내문 정비로 문의가 15건 감소했습니다."),
    item(2, "안내 문자를 다시 보냈습니다.", "설명회에 28명이 참석했습니다."),
    item(3, "표지판 6곳을 교체했습니다.", "표지판 6곳 교체를 마쳤습니다."),
)
# 원문이 둘뿐일 때 쓰는 표지판 실적입니다.
SIGN = ITEMS[2].model_copy(update={"number": 2})


def work(*quotes, items=(), answers=(), **updates):
    """분석이 끝난 목표 단위 성과입니다."""
    memo = goal_sections("\n".join(["목표: 관람 안내 개선", *(f"- {q}" for q in quotes)]))
    texts = {
        name: closed(*(getattr(i, name) for i in items))
        for name in ("team_action", "action", "result")
    }
    return Experience(
        **{
            "title": "관람 안내 개선",
            "goal_name": "관람 안내 개선",
            "memo_units": memo.sections[0].units,
            "source_quote": "\n".join(quotes),
            "said": [*quotes, "", *answers],
            "items": list(items),
            "analysis": Analysis(
                situation="", task="", **texts, conflict=False, multiple=False, reject=False,
                competencies={}, title="안내 정비", achievement="", comment="", feedback="",
            ),
            **texts,
            **updates,
        }
    )  # fmt: skip


def short_work(**updates):
    fields = {
        "items": ITEMS, "goal": "40", "actual": "28", "unit": "명", "short_number": 2,
        "cause": "홍보가 부족했습니다.", "plan": "다음에는 안내를 앞당기겠습니다.",
    }  # fmt: skip
    return work(*SOURCES, **{**fields, **updates})


def text_of(x):
    d = goal_items.draft(x)
    return f"{d.achievement}\n{d.body}"


# 초안


def test_shortfall_comes_first_and_does_not_mix():
    d = goal_items.draft(short_work())
    assert d.title == "관람 안내 개선"
    assert d.achievement.split("\n") == [SHORT, ITEMS[0].achievement, ITEMS[2].achievement]
    assert d.body == (
        f"{SHORT} 안내 문자를 다시 보냈습니다. 홍보가 부족했습니다."
        " 다음에는 안내를 앞당기겠습니다. 안내문을 정비했습니다. 표지판 6곳을 교체했습니다."
    )


def test_downward_shortfall_names_the_evaluatee():
    d = goal_items.draft(short_work(), downward=True)
    assert f"{SHORT} 피평가자는 안내 문자를 다시 보냈습니다. 홍보가" in d.body
    assert d.body.endswith("안내문을 정비했습니다. 표지판 6곳을 교체했습니다.")


def test_shortfall_name_survives_a_number_fix():
    x = short_work(actual="30")
    x.said[1] = SOURCES[1].replace("28명", "30명")
    assert goal_items.draft(x).achievement.startswith(
        "설명회 모집 목표 40명 대비 실적은 30명에 그쳐 "
    )


def test_reached_goal_is_written_from_the_items():
    # 목표를 이룬 원문에도 short_number가 남습니다.
    reached = short_work(actual="45")
    assert shortfall_policy.own_case(reached) is reached
    d = goal_items.draft(reached)
    assert d.achievement.split("\n") == [i.achievement for i in ITEMS]
    assert d.body == " ".join(i.comment for i in ITEMS)


def test_same_achievement_from_two_sources_is_kept():
    same = "구입비 [금액]을 절감했습니다."
    x = work(
        "공동 구매로 전환해 구입비 [금액]을 절감함",
        "재고를 재사용해 구입비 [금액]을 절감함",
        items=(item(1, "공동 구매로 전환했습니다.", same), item(2, "재고를 재사용했습니다.", same)),
    )
    assert goal_items.draft(x).achievement == f"{same}\n{same}"


def test_sentence_in_both_places_is_written_once():
    line = "안내문을 정비해 문의가 15건 감소했습니다."
    x = work(SOURCES[0], SOURCES[2], items=(item(1, line, line), SIGN))
    d = goal_items.draft(x)
    assert d.achievement.split("\n") == [line, SIGN.achievement]
    assert d.body == SIGN.comment


def test_item_without_result_goes_to_the_comment_only():
    x = work(*SOURCES[::2], items=(ITEMS[0], item(2, "표지판 6곳을 교체했습니다.")))
    d = goal_items.draft(x)
    assert d.achievement == ITEMS[0].achievement
    assert d.body.endswith("표지판 6곳을 교체했습니다.")


def test_achievement_without_a_result_is_not_lost():
    # AI가 결과 칸 없이 실적 문장만 쓴 답입니다.
    only = item(1, achievement="안내문을 정비했습니다.", result="")
    for action, body in (("안내문 정비", "안내문 정비."), ("", "안내문을 정비했습니다.")):
        d = goal_items.draft(work("안내문 정비함", items=(only.model_copy(update={"action": action}),)))
        assert (d.achievement, d.body) == ("", body)


@pytest.mark.parametrize(
    "updates, line",
    [
        ({"result": "문의가 15건 감소"}, "문의가 15건 감소."),
        ({"team_action": "팀은 배포를 맡았습니다."}, "팀은 배포를 맡았습니다."),
    ],
)
def test_result_without_an_achievement_is_not_lost(updates, line):
    x = work(SOURCES[0], items=(item(1, "안내문을 정비했습니다.", **updates),))
    d = goal_items.draft(x)
    assert (d.achievement, d.body) == (line, "안내문을 정비했습니다.")


def test_only_results_still_make_a_body():
    x = work(SOURCES[0], items=(item(1, achievement="문의가 15건 감소했습니다."),))
    d = goal_items.draft(x)
    assert d.achievement == d.body == "문의가 15건 감소했습니다."


def test_only_achievements_leave_the_actions_in_the_body():
    x = work(SOURCES[0], items=(ITEMS[0].model_copy(update={"comment": ""}),))
    assert goal_items.draft(x).body == "안내문을 정비했습니다."


def test_title_without_a_goal_name_is_from_the_ai():
    assert goal_items.draft(work(SOURCES[0], items=ITEMS[:1], title="")).title == "안내 정비"


def test_off_goal_claims_are_replaced_inside_each_item():
    claim = "안내문을 정비해 목표를 달성했습니다."
    x = work(
        *SOURCES[::2],
        items=(
            item(1, claim, claim, action="안내문을 정비함", result="문의가 15건 감소함"),
            SIGN,
        ),
        off_goal=True,
    )
    d = goal_items.draft(x)
    assert d.achievement.split("\n") == ["문의가 15건 감소함.", SIGN.achievement]
    assert d.body == "안내문을 정비함. 표지판 6곳을 교체했습니다."


# 빠진 것


def test_problems_are_empty_when_everything_is_written():
    assert goal_items.problems(short_work()) == []


def test_problems_name_the_empty_source():
    empty = "원문 2번의 실적 문장과 코멘트 문장이 모두 비었습니다."
    # 통째로 빠진 원문의 값(6곳)은 따로 적지 않습니다.
    assert goal_items.problems(work(*SOURCES[::2], items=ITEMS[:1])) == [empty]
    assert goal_items.problems(work(*SOURCES[::2], items=(ITEMS[0], item(2)))) == [empty]


def test_problems_ask_for_the_shortfall_source_too():
    x = short_work(items=[ITEMS[0], ITEMS[2]])
    assert goal_items.problems(x) == ["원문 2번의 실적 문장과 코멘트 문장이 모두 비었습니다."]
    # 미달 문장은 초안에 있으므로 빠졌다고 알리지는 않습니다.
    assert goal_items.missing_items(x, text_of(x)) == []


def test_problems_name_the_repeated_number():
    x = work(SOURCES[0], items=(ITEMS[0], ITEMS[0]))
    assert goal_items.problems(x) == ["원문 1번이 두 번 나왔습니다. 번호마다 하나만 씁니다."]


def test_problems_name_the_missing_values():
    x = work(
        *SOURCES[::2],
        "재고를 재사용해 구입비 [금액]을 절감함",
        items=(ITEMS[0], item(2, ITEMS[2].comment), item(3, "재고를 재사용했습니다.")),
        answers=("연체는 12건입니다.",),
    )
    assert goal_items.problems(x) == [
        "원문 3번의 [금액]이(가) 문장에 없습니다.",
        "답의 12건이(가) 문장에 없습니다.",
    ]


def test_contribution_counts_as_written():
    x = work(SOURCES[0], items=ITEMS[:1], answers=("재문의가 12건 줄었습니다.",))
    assert goal_items.problems(x) == ["답의 12건이(가) 문장에 없습니다."]
    x.contribution = "재문의가 12건 줄었습니다."
    assert goal_items.problems(x) == []


def test_conflict_is_not_a_problem():
    assert goal_items.problems(work(*SOURCES, conflict=True)) == []


def test_answer_the_draft_could_not_use_is_not_asked_again():
    # 반영하지 못한 답은 분석에 보내지 않으므로 다시 쓰게 해도 들어가지 않습니다.
    assert goal_items.problems(work(SOURCES[0], items=ITEMS[:1], unread=["연체는 12건입니다."])) == []


@pytest.mark.parametrize(
    "quote",
    [
        "3월에 안내문을 정비함",
        "3월 5일~7일에 안내문을 정비함",
        "2026년 상반기 안내문을 정비함",
        "[목표 A] 안내문을 정비함",
        "안내문을 정비함 [성과 1]",
        "[홍보] 안내문 정비함",
        "1분기 [홍보] 안내문 정비함",
        "안내문을 정비함\n1) 표지를 고침\n2) [홍보] 문구를 고침",
    ],
)
def test_missing_values_ignores_periods_and_labels(quote):
    x = work("안내문을 정비함", items=(item(1, "안내문을 정비했습니다."),))
    x.said[0] = quote
    assert goal_items.missing_values(x, text_of(x)) == {}


def test_missing_values_ignores_unfinished_work():
    x = work(
        "안내문을 정비함",
        "거래처 3곳을 더 찾을 예정",
        items=(item(1, "안내문을 정비했습니다."), item(2, unfinished=True)),
    )
    assert goal_items.missing_values(x, text_of(x)) == {}
    assert goal_items.problems(x) == []
    assert "거래처" not in text_of(x)


def test_same_value_in_other_words_is_not_missing():
    x = work("안내문 세 부를 정비해 1,200건을 배포함", items=(item(1, "안내문 3부를 정비해 1200건을 배포했습니다."),))
    assert goal_items.missing_values(x, text_of(x)) == {}


MASKED = "연체 [N]건을 줄임"


@pytest.mark.parametrize(
    "answers, comment, missing",
    [
        (("연체 건수는 12건입니다.",), "연체 12건을 줄였습니다.", {}),
        ((), "연체 [N]건을 줄였습니다.", {}),
        ((), "연체 12건을 줄였습니다.", {1: ["[N]"]}),
        ((), "연체를 줄였습니다.", {1: ["[N]"]}),
    ],
)
def test_masked_value_filled_by_an_answer_is_not_missing(answers, comment, missing):
    x = work(MASKED, items=(item(1, comment),), answers=answers)
    assert goal_items.missing_values(x, text_of(x)) == missing


def test_one_answer_fills_only_one_masked_value():
    x = work(
        "운영비 [금액]을 아끼고 연체 [N]건을 줄임",
        items=(item(1, "운영비를 아끼고 연체 12건을 줄였습니다."),),
        answers=("연체 건수는 12건입니다.",),
    )
    assert goal_items.missing_values(x, text_of(x)) == {1: ["[금액]"]}


def test_masked_shortfall_value_filled_by_an_answer_is_not_missing():
    x = work(
        "설명회 모집: 목표 [N]명 중 28명만 참석함",
        items=(item(1, "안내 문자를 보냈습니다."),),
        answers=("목표는 40명입니다.",),
        goal="40", actual="28", unit="명", short_number=1,
    )  # fmt: skip
    assert goal_items.missing_values(x, text_of(x)) == {}


SAVED = ("공동 구매로 전환해 구입비 320만원 절감", "재고를 재사용해 구입비 150만원 절감")
FIX = "구입비는 300만원으로 정정합니다."


def saved_items(first, second="구입비 150만원을 절감했습니다."):
    return (
        item(1, "공동 구매로 전환했습니다.", first),
        item(2, "재고를 재사용했습니다.", second),
    )


def fixed(before, items):
    """정정하는 답까지 받은 뒤의 성과입니다. said는 앱이 실제로 고친 글입니다."""
    after = work(*[u.quote for u in before.memo_units], items=items)
    after.said = ai_grounding.said_after(before, after, FIX)
    return after


def test_corrected_old_number_is_not_missing():
    old, new = "구입비 320만원을 절감했습니다.", "구입비 300만원을 절감했습니다."
    x = fixed(work(SAVED[0], items=saved_items(old)[:1]), saved_items(new)[:1])
    assert x.said == ["공동 구매로 전환해 구입비 300만원 절감", ""]
    assert goal_items.missing_values(x, text_of(x)) == {}
    # 구입비가 두 원문에 있으면 앱은 어느 것을 고칠지 정하지 못합니다.
    x = fixed(work(*SAVED, items=saved_items(old)), saved_items(new))
    assert x.said == [*SAVED, "", FIX]
    assert goal_items.missing_values(x, text_of(x)) == {}
    # 정정하지 않은 값이 빠지면 그 원문만 알립니다.
    x.items = list(saved_items(new, "구입비를 절감했습니다."))
    assert goal_items.missing_values(x, text_of(x)) == {2: ["150만원"]}
    # 정정한다는 답이 없으면 바뀐 값도 빠진 값입니다.
    x = work(*SAVED, items=saved_items(new))
    assert goal_items.missing_values(x, text_of(x)) == {1: ["320만원"]}


def test_missing_items_text():
    x = work(
        "신규 거래처 4곳 확보",
        "재고를 재사용해 구입비 [금액]을 절감함",
        "구입 요청서와 확인 절차를 하나로 합치고 요청서를 받는 창구와 답하는 날을 정해 안내문 7부로 알림",
        items=(item(2, "재고를 재사용했습니다."), item(3, "절차를 합쳤습니다.")),
        answers=("연체는 12건입니다.",),
    )
    first, second, third, answer = goal_items.missing_items(x, text_of(x))
    assert first == "신규 거래처 4곳 확보"
    assert second == "[금액] (재고를 재사용해 구입비 [금액]을 절감함)"
    quote = third.removeprefix("7부 (").removesuffix(")")
    assert len(quote) == 40 and quote.startswith("구입 요청서와") and quote.endswith("…")
    assert answer == "12건 (답변)"


# 화면


def test_view_status():
    quotes = (*SOURCES[::2], "[금액] 절감, 물품 재사용", "거래처를 더 찾을 예정", "절차를 통합함")
    x = work(*quotes)
    x.said[2] = "물품을 재사용해 [금액]을 절감함"
    x.analysis = None
    assert goal_items.view(x) == [
        {"quote": q, "text": "", "status": "pending", "values": []} for q in quotes
    ]
    x = work(
        *quotes,
        items=(
            ITEMS[0],
            item(2, "표지판 6곳을 교체함"),
            item(3, "물품을 재사용했습니다."),
            item(4, unfinished=True),
        ),
    )
    x.said[2] = "물품을 재사용해 [금액]을 절감함"
    assert goal_items.view(x) == [
        {
            "quote": quotes[0],
            "text": f"{ITEMS[0].achievement} {ITEMS[0].comment}",
            "status": "included",
            "values": [],
        },
        {
            "quote": quotes[1],
            "text": "표지판 6곳을 교체했습니다.",
            "status": "included",
            "values": [],
        },
        {
            "quote": quotes[2],
            "text": "물품을 재사용했습니다.",
            "status": "missing",
            "values": ["[금액]"],
        },
        {"quote": quotes[3], "text": "", "status": "unfinished", "values": []},
        {"quote": quotes[4], "text": "", "status": "missing", "values": []},
    ]


def test_view_shows_the_shortfall_sentences_once():
    line = goal_items.view(short_work())[1]
    assert line["status"] == "included"
    assert line["text"].count("목표 40명") == 1 and "홍보가 부족" in line["text"]


# 목표 단위가 아닌 업무


def test_works_without_units_are_unchanged():
    fields = {"goal": "40", "actual": "28", "unit": "명"}
    for x in (Experience(**fields, said=["설명회 모집"]), SplitCase(**fields)):
        assert shortfall_policy.own_case(x) is x
