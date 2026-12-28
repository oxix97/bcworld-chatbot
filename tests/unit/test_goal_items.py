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
    text = f"{d.achievement}\n{d.body}"
    # AI가 만든 초안 그대로면 통째로 빠졌다는 원문이 없어야 합니다.
    assert goal_items._left_out(x, goal_items._texts(x), text) == set()
    return text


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
    for action, body in (
        ("안내문 정비", "안내문 정비."),
        ("", "안내문을 정비했습니다."),
        ("신규 거래처 확보", "신규 거래처 확보. 안내문을 정비했습니다."),
    ):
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


def test_action_is_written_when_the_comment_is_empty():
    x = work(
        "신규 거래처를 확보해 단가를 낮춤",
        SOURCES[2],
        items=(
            item(1, "", "신규 거래처에서 단가를 낮췄습니다.", action="신규 거래처를 확보했습니다."),
            SIGN,
        ),
    )
    assert goal_items.draft(x).body == f"신규 거래처를 확보했습니다. {SIGN.comment}"


def test_action_already_in_the_achievement_is_not_repeated():
    line = "신규 거래처를 확보했습니다."
    x = work("신규 거래처 확보", SOURCES[2], items=(item(1, "", line, action=line), SIGN))
    assert goal_items.draft(x).body == SIGN.comment


def test_achievement_without_a_result_follows_the_comment():
    line, comment = "신규 거래처에서 단가를 낮췄습니다.", "신규 거래처를 확보했습니다."
    x = work("신규 거래처를 확보해 단가를 낮춤", items=(item(1, comment, line, result=""),))
    assert (goal_items.draft(x).achievement, goal_items.draft(x).body) == ("", f"{comment} {line}")
    x.items = [item(1, comment, comment, result="")]
    assert goal_items.draft(x).body == comment


@pytest.mark.parametrize(
    "updates, kept",
    [
        ({"result": "참석자 만족도가 높아졌습니다."}, "참석자 만족도가 높아졌습니다."),
        ({"result": "온라인 신청 9건을 받았습니다."}, "온라인 신청 9건을 받았습니다."),
        ({"team_action": "팀은 참석자를 모집했습니다."}, "팀은 참석자를 모집했습니다."),
        (
            {"team_action": "팀은 참석자를 모집함", "result": "만족도가 높아짐"},
            "팀은 참석자를 모집함. 만족도가 높아짐.",
        ),
        # 미달을 다시 말하는 문장입니다.
        ({"result": "설명회에 28명이 참석했습니다."}, ""),
        ({"result": "목표 40명 가운데 28명이 참석했습니다."}, ""),
        ({"result": "목표 40명 가운데 신청한 28명이 참석했습니다."}, ""),
        ({"result": "목표에 12명이 부족했습니다."}, ""),
        ({"result": "목표에 미달했습니다."}, ""),
        ({"result": "모집 목표에 못 미쳤습니다."}, ""),
        ({"result": "모집 목표에 미치지 못했습니다."}, ""),
        ({"result": "설명회 참석이 목표에 미치지 못했습니다."}, ""),
        # 미달 말고 다른 내용이 있는 문장입니다.
        ({"result": "참석이 적은 수에 그쳐 아쉬웠습니다."}, "참석이 적은 수에 그쳐 아쉬웠습니다."),
        ({"result": "참석한 28명의 만족도가 높아졌습니다."}, "참석한 28명의 만족도가 높아졌습니다."),
        ({"team_action": "미달 원인을 정리해 팀에 공유했습니다."}, "미달 원인을 정리해 팀에 공유했습니다."),
        # '완료'는 목표나 목표 수치와 함께 적었을 때만 목표를 이뤘다는 말입니다.
        ({"result": "안내 문자 발송을 완료했습니다."}, "안내 문자 발송을 완료했습니다."),
        ({"result": "안내 문자 40건 발송을 완료했습니다."}, "안내 문자 40건 발송을 완료했습니다."),
        ({"result": "모집 목표를 완료했습니다."}, ""),
        ({"result": "온라인 신청으로 참석자 40명 모집을 완료했습니다."}, ""),
        # 미달한 목표를 이뤘다는 문장입니다.
        ({"result": "설명회 목표를 채웠습니다."}, ""),
        ({"result": "설명회 참석자 목표를 채웠습니다."}, ""),
        ({"result": "목표 인원을 모두 모집했습니다."}, ""),
        ({"result": "설명회에서 받은 신청으로 참석자를 모두 모집했습니다."}, ""),
    ],
)
def test_other_results_follow_the_shortfall_sentence(updates, kept):
    short = item(2, "", "", action="안내 문자를 다시 보냈습니다.", **{"result": "", **updates})
    d = goal_items.draft(short_work(items=[ITEMS[0], short, ITEMS[2]]))
    rest = "안내 문자를 다시 보냈습니다. 홍보가 부족했습니다."
    assert d.body.startswith(" ".join(filter(None, (SHORT, kept, rest))))
    assert d.achievement.split("\n")[0] == SHORT


def test_shortfall_outside_a_goal_is_unchanged():
    # 목표 단위가 아닌 미달 초안에는 다른 결과를 잇지 않습니다.
    x = Experience(
        title="설명회 모집", goal="40", actual="28", unit="명", action="안내 문자를 보냈습니다.",
        result="참석자 만족도가 높아졌습니다.", source_quote=SOURCES[1],
    )  # fmt: skip
    assert "만족도" not in shortfall_policy.draft(x, "").body


def test_same_sentence_from_two_sources_is_written_once_in_the_body():
    again = "안내 문자를 다시 보냈습니다."
    x = short_work(response=again)
    x.items = [ITEMS[0], ITEMS[1].model_copy(update={"action": ""}), item(3, again)]
    d = goal_items.draft(x)
    assert d.body.count(again) == 1
    # 화면의 원문별 문장은 그대로입니다.
    assert again in goal_items.view(x)[2]["text"]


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


# 다른 원문에서 이룬 목표


def test_shortfall_goal_value_from_an_answer_is_not_a_reached_goal():
    # 답은 모든 번호의 근거라 번호별 대조로는 미달한 목표의 수치를 가려내지 못합니다.
    right, wrong = "신청 35명을 달성했습니다.", "신청 40명을 달성했습니다."
    x = short_work(
        items=[ITEMS[1], item(3, right), item(1, wrong)],
        answers=("설명회 목표는 40명입니다.", "신청은 35명입니다."),
    )
    x.said[0] = x.said[2] = "신청 [N]명 달성"
    assert goal_items.reached(x, f"{right} {wrong}") == {right}


def test_number_in_the_action_does_not_hide_the_achievement():
    only = item(1, achievement="안내문 7부를 정비했습니다.", result="", action="안내문 정비")
    assert goal_items.draft(work("안내문 7부 정비함", items=(only,))).body == "안내문 정비. 안내문 7부를 정비했습니다."


def test_answer_about_the_missed_goal_does_not_prove_another_source():
    claim = "설명회 신청 목표 50명을 달성했습니다."
    x = short_work(items=[*ITEMS[:2], item(3, claim)], answers=(claim,))
    assert goal_items.reached(x, claim) == set()


def test_number_of_a_reached_goal_needs_no_name():
    x = short_work()
    x.said[2] = "표지판 교체 목표 6곳 달성"
    assert goal_items.reached(x, "목표 6곳을 달성했습니다.") == {"목표 6곳을 달성했습니다."}


def test_missed_goal_value_from_an_answer_without_a_name_is_not_reached():
    # 업무 이름 없이 목표만 답하면 미달한 목표의 수치일 수 있습니다.
    x = short_work(answers=("목표는 40명입니다.",))
    x.said[2] = "표지판 교체 목표 6곳 달성"
    assert goal_items.reached(x, "교체 목표 40명을 달성했습니다.") == set()


def test_new_sentence_without_a_number_is_not_a_reached_goal():
    x = short_work()
    x.said[2] = "표지판 교체 목표 6곳 달성"
    named, bare = "표지판 교체 목표 6곳을 달성했습니다.", "표지판 교체 목표를 달성했습니다."
    assert goal_items.reached(x, f"{named} {bare}") == {named}
    # 번호별로 대조한 문장이면 수치가 없어도 됩니다.
    x.items = [item(3, bare)]
    assert goal_items.reached(x, bare) == {bare}


def test_nothing_is_reached_without_a_shortfall():
    assert goal_items.reached(work("이수율 90% 달성"), "이수율 90%를 달성했습니다.") == set()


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


@pytest.mark.parametrize(
    "quote",
    [
        "10:30 회의에서 안내문을 정비함",
        "3.5. 안내문을 정비함",
        "26.3.5 안내문을 정비함",
        "2026.3.5. 안내문을 정비함",
        "2026. 3. 5. 안내문을 정비함",
        "3.5.부터 안내문을 정비함",
        "3.5.~3.7. 안내문을 정비함",
        "'26년 안내문을 정비함",
        "‘26년 안내문을 정비함",
        "1Q 안내문을 정비함",
        "2~3분기 안내문을 정비함",
        "안내문을 정비함\n① 표지를 고침\n② 문구를 고침",
        "B2B 안내문을 정비함",
        "A4 안내문을 정비함",
        "[홍보]안내문 정비함",
        "[홍보][상반기] 안내문 정비함",
        "[홍보] [상반기]안내문 정비함",
    ],
)
def test_missing_values_ignores_dates_names_and_tags(quote):
    x = work("안내문을 정비함", items=(item(1, "안내문을 정비했습니다."),))
    x.said[0] = quote
    assert goal_items.missing_values(x, text_of(x)) == {}


@pytest.mark.parametrize(
    "quote, missing",
    [
        ("[N]건을 줄임", ["[N]"]),
        ("[홍보][N]건을 줄임", ["[N]"]),
        ("[금액]을 줄임", ["[금액]"]),
        ("[인원]명에게 안내함", ["[인원]"]),
        ("[이수율]% 달성", ["[이수율]"]),
        ("[금액]절감함", ["[금액]"]),
        ("[거래처 A]와 단가를 협의함", ["[거래처 A]"]),
        ("A4 용지 50장을 아낌", ["50장"]),
        ("B2B 거래처 3곳을 찾음", ["3곳"]),
        ("만족도 4.5. 안내문을 정비함", ["4.5"]),
        ("이수율 95.5. 만족도 3.2점", ["95.5", "3.2점"]),
        ("이수율 95.5. 3.2점 상승", ["95.5", "3.2점"]),
        ("점검 시간을 10:30에서 20분 줄임", ["20분"]),
        ("1Q 문의 15건을 줄임", ["15건"]),
        # 이름에 든 숫자는 다른 수치를 대신하지 못합니다.
        ("문의 4건을 줄임", ["4건"]),
    ],
)
def test_real_values_next_to_dates_and_names_are_still_missing(quote, missing):
    x = work("안내문을 정비함", items=(item(1, "A4 안내문을 정비했습니다."),))
    x.said[0] = quote
    assert goal_items.missing_values(x, text_of(x)) == {1: missing}


def test_same_number_with_another_unit_is_missing():
    x = work(
        "안내문 5부 정비", "표지판 5곳 교체",
        items=(item(1, "안내문 5부를 정비했습니다."), item(2, "표지판을 교체했습니다.")),
    )  # fmt: skip
    assert goal_items.missing_values(x, text_of(x)) == {2: ["5곳"]}


@pytest.mark.parametrize("quote, text", [("3%p", "3%포인트"), ("3%포인트", "3%p")])
def test_percent_point_is_one_unit(quote, text):
    x = work(f"만족도 {quote} 상승", items=(item(1, f"만족도가 {text} 올랐습니다."),))
    assert goal_items.missing_values(x, text_of(x)) == {}
    x.items = [item(1, "만족도가 3% 올랐습니다.")]
    assert goal_items.missing_values(x, text_of(x)) == {1: ["3%p"]}


@pytest.mark.parametrize(
    "tail, missing",
    [
        ("달성률 70%", {}),
        ("달성률은 70.0%", {}),
        ("70% 달성", {}),
        ("12명 부족", {}),
        ("12명이 모자람", {}),
        ("목표와 차이 12명", {}),
        # 틀리게 계산했거나 다른 수치입니다.
        ("달성률 75%", {1: ["75%"]}),
        ("13명 부족", {1: ["13명"]}),
        ("만족도 70%", {1: ["70%"]}),
        ("대기자 12명에게 안내함", {1: ["12명"]}),
    ],
)
def test_values_calculated_from_the_goal_are_not_missing(tail, missing):
    x = work(
        f"설명회 모집: 목표 40명 중 실제 28명만 참석함, {tail}", SOURCES[2],
        items=(item(1, "안내 문자를 보냈습니다."), SIGN),
        goal="40", actual="28", unit="명", short_number=1,
    )  # fmt: skip
    assert goal_items.missing_values(x, text_of(x)) == missing


def test_calculated_values_count_only_in_the_shortfall_source():
    x = short_work()
    x.said[2] = "표지판 6곳 교체, 12명 부족"
    assert goal_items.missing_values(x, text_of(x)) == {3: ["12명"]}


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


def test_source_left_out_of_the_text_is_missing():
    signs = item(3, "표지판 6곳을 교체했습니다.")
    x = short_work(items=(*ITEMS[:2], signs))
    text = text_of(x)
    assert goal_items.missing_items(x, text) == []
    # 값이 함께 빠져도 원문만 한 번 알립니다.
    without = text.replace(signs.comment, "")
    assert goal_items.missing_items(x, without) == [SOURCES[2]]
    # 다시 쓰게 할 이유와 카드는 그대로입니다.
    assert goal_items.problems(x) == []
    assert goal_items.view(x)[2]["status"] == "included"
    # 미달한 업무도 말만 바꾸면 알리지 않습니다.
    reworded = f"{ITEMS[0].achievement} 설명회는 목표 40명 가운데 28명이 왔습니다. {signs.comment}"
    assert goal_items.missing_items(x, reworded) == []


def test_source_that_cannot_be_told_apart_is_not_missing():
    # 견줄 낱말이 다른 원문에도 있거나, 기간과 '실적' 같은 말뿐입니다.
    x = work(
        "안내문 정비",
        "안내문 정비, 표지판 교체",
        "상반기 실적 달성",
        items=(
            item(1, "안내문을 정비했습니다."),
            item(2, "안내문을 정비하고 표지판을 교체했습니다."),
            item(3, "상반기 실적을 달성했습니다."),
        ),
    )
    assert goal_items.missing_items(x, "표지판을 교체했습니다.") == []
    # 초안의 문장에는 없고 원문에만 있는 낱말로는 판단하지 않습니다.
    x = work("확인표 도입", "창구 정비", items=(item(1, "정비했습니다."), item(2, "창구를 정비했습니다.")))
    assert goal_items.missing_items(x, text_of(x)) == []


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
