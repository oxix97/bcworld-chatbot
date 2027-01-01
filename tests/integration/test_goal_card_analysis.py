"""목표 카드를 분석하고 판정해 초안, 역량, 종합까지 가는 흐름입니다. 외부 요청은 없고 사례는 모두 가상입니다(#306)."""

import httpx
import pytest
from test_goal_sort import (
    FIRST,
    SECOND,
    SHARING,
    analysis,
    goals_of,
    live,
    work,
)

from review_chatbot.ai.prompts import EXTRACT_ACTUALS, EXTRACT_GOAL, EXTRACT_ITEMS
from review_chatbot.domain.models import (
    LEAD_ROLE,
    OFF_GOAL,
    SELF_STAGE,
    STAGES,
    UNUSED_SLOT,
    Goal,
    O,
    WorkLine,
)
from review_chatbot.policies import goal_items
from review_chatbot.policies.questions import outcome
from review_chatbot.services.review import ReviewService

TRAINING = {"text": "신입 교육 참여 40명 이상", "name": "신입 교육 참여", "target": "40", "unit": "명"}
CLOSING = {"text": "월 마감 처리 시간 2시간 이하", "name": "월 마감 처리 시간", "target": "2", "unit": "시간",
           "direction": "이하"}  # fmt: skip
QUALITY = {"text": "안내 자료 품질 높이기", "name": "안내 자료 품질"}
MISSED = "목표 40명 이상 대비 실적은 28명으로 목표에 미치지 못했습니다."
REACHED = "목표 40명 이상 대비 실적은 43명으로 목표를 달성했습니다."


def item(number, comment="", achievement="", **cells):
    """줄 하나를 정리한 답입니다. 실적 문장은 결과로, 코멘트는 행동으로 적습니다."""
    return {
        "number": number, "action": comment, "result": achievement, "team_action": "",
        "achievement": achievement, "comment": comment, "unfinished": False, **cells,
    }  # fmt: skip


def actual(number, value, unit, quote, kind="도달할 값", of="이룬 값"):
    return {"number": number, "value": value, "unit": unit, "kind": kind, "of": of, "quote": quote}


def answer(*items, **cells):
    return analysis(**{"items": list(items), **cells})


def note(comment, reason="안내"):
    return {"name": SHARING, "reason": reason, "comment": comment}


def cards(goals, lines, *answers):
    """목표마다 줄을 적은 (리뷰, 보낸 요청)입니다. lines는 목표와 같은 순서의 줄 묶음입니다."""
    s, sent = live(*answers)
    placed(s, goals, lines)
    return s, sent


def placed(s, goals, lines):
    goals = [Goal(**goal) for goal in goals]
    s.run(FIRST, "goals", goals=goals)
    s.run(FIRST, "lines", lines=[
        WorkLine(text=text, place=goal.id)
        for goal, texts in zip(goals, lines, strict=True) for text in texts
    ])  # fmt: skip


def written(s, key=FIRST):
    e = s.r.entries[key]
    return "\n".join(filter(None, (getattr(e, "achievement", ""), e.body, e.proposal)))


def judged(s, key=FIRST):
    x = work(s, key)
    return x.actual, x.actual_guessed, outcome(x)


def line_views(s, key=FIRST):
    """화면이 받는 줄마다의 (상태, 빠진 값)입니다."""
    return [(v["status"], v["values"]) for v in goal_items.view(work(s, key), downward=s.downward)]


MISSED_LINES = ("신입 교육에 28명이 참여함", "안내문을 새로 만듦")
MISSED_ANSWER = answer(
    item(1, achievement="신입 교육에 28명이 참여했습니다."), item(2, "안내문을 새로 만들었습니다."),
    actuals=[actual(1, "28", "명", "28명")], competencies=[note("안내문을 새로 만들었습니다.")],
)  # fmt: skip
REACHED_LINES = ("신입 교육에 43명이 참여함", "안내문을 새로 만듦")
REACHED_ANSWER = answer(
    item(1, achievement="신입 교육에 43명이 참여했습니다."), item(2, "안내문을 새로 만들었습니다."),
    actuals=[actual(1, "43", "명", "43명")], competencies=[note("안내문을 새로 만들었습니다.")],
)  # fmt: skip


def missed(*answers, **cells):
    return cards([TRAINING], [MISSED_LINES], {**MISSED_ANSWER, **cells}, *answers)


# AI에 보내는 것


@pytest.mark.parametrize("name", ["월 마감 처리 시간", "월 마감 처리 시간 2시간 이하", "월 마감 처리 시간을 3시간에서 2시간 이하로 단축"])
def test_request_does_not_carry_the_target(name):
    """규칙으로 읽은 목표는 이름이 줄 그대로다. 답을 보낸 두 번째 요청에도 목표값과 판정이 없다."""
    lines = ("월 마감을 2.5시간에 끝냄", "점검표를 만듦")
    first = answer(
        item(1, achievement="월 마감을 2.5시간에 끝냈습니다."), item(2, "점검표를 만들었습니다."),
        actuals=[actual(1, "2.5", "시간", "2.5시간")],
    )  # fmt: skip
    s, sent = cards([CLOSING | {"name": name}], [lines], first, {**first, "cause": "전표 입력이 늦었습니다."})
    s.run(FIRST, "analyze")
    assert outcome(work(s, FIRST)) == "미달"
    s.run(FIRST, text="전표 입력이 늦었습니다.")
    assert len(sent) == 2
    for payload, system in sent:
        goal = payload["linked_goal"]
        assert "월 마감 처리 시간" in goal["name"] and goal["direction"] == "이하"
        assert EXTRACT_ITEMS in system and EXTRACT_ACTUALS in system and EXTRACT_GOAL not in system
        text = str(payload)
        for secret in ("2시간", "3시간", "미치지", "달성", "미달", "이룸", "'goal'"):
            assert secret not in text, secret


# 초안


def test_app_sentence_can_be_confirmed_and_revised():
    """앱 문장에는 목표값이 들어 있다. 그 값 때문에 확정, 직접 고치기, AI 수정이 막히지 않는다."""
    for sentence, lines, first in (
        (MISSED, MISSED_LINES, MISSED_ANSWER), (REACHED, REACHED_LINES, REACHED_ANSWER),
    ):  # fmt: skip
        revised = f"{sentence} 새 안내문을 만들었습니다."
        s, sent = cards([TRAINING], [lines], first, {"body": revised, "reason": ""})
        s.run(FIRST, "analyze")
        e = s.r.entries[FIRST]
        assert sentence in e.achievement and e.body.startswith(sentence)
        s.run(FIRST, "revise", "짧게 써 주세요")
        assert e != s.r.entries[FIRST] and s.r.entries[FIRST].proposal == revised
        s.run(FIRST, "apply")
        s.run(FIRST, "edit", f"{revised} 제가 직접 썼습니다.")
        s.run(FIRST, "accept")
        assert s.r.entries[FIRST].status == "CONFIRMED" and len(sent) == 2


@pytest.mark.parametrize("text", [
    "교육에 40명이 참여했습니다.", "목표 기준 40명이 참여했습니다.", "교육 참여 목표를 달성했습니다.", "목표 40명 이상을 달성했습니다.",
])  # fmt: skip
@pytest.mark.parametrize("line", ["신입 교육에 28명이 참여함", "신입 교육 목표 40명 중 28명 참여"])
@pytest.mark.parametrize("where", ["세부 실적", "역량 문안", "AI 수정", "직접 고치기", "종합"])
def test_false_results_are_blocked(where, line, text):
    """목표 40명 이상, 실적 28명이다. 틀린 말이 어디로 들어와도 화면의 글에 남지 않는다."""
    good = answer(
        item(1, achievement="신입 교육에 28명이 참여했습니다."), item(2, "안내문을 새로 만들었습니다."),
        actuals=[actual(1, "28", "명", "28명")], competencies=[note("안내문을 새로 만들었습니다.")],
    )  # fmt: skip
    wrong = {
        "세부 실적": {**good, "items": [item(1, achievement=text), good["items"][1]]},
        "역량 문안": {**good, "competencies": [note(text)]},
    }.get(where, good)
    false = f"{MISSED} {text}"
    # 틀린 문장만 버리므로 다시 쓰게 하지 않는다
    later = {"AI 수정": [{"body": false, "reason": ""}], "종합": [{"body": false}]}.get(where, [])
    s, _ = cards([TRAINING], [(line, MISSED_LINES[1])], wrong, *later)

    def attempt(key, op, text="", source=""):
        try:
            s.run(key, op, text, source)
        except ValueError:
            return False
        return True

    assert attempt(FIRST, "analyze") and s.pending_analysis() == []
    if where == "AI 수정":
        assert attempt(FIRST, "revise", "다듬어 주세요")
    if where == "직접 고치기" and "기준" in text:
        # 사용자가 '목표'라고 적은 수치는 막지 않고 맞는지 묻는다
        assert attempt(FIRST, "edit", false) and "수치로는 미달입니다" in s.notice
        return
    if where == "직접 고치기":
        assert not attempt(FIRST, "edit", false)
    if where == "역량 문안":
        # 틀린 문안만 비우고 카드는 그대로 쓴다.
        assert attempt(FIRST, "accept") and attempt(SHARING, "link", source=FIRST)
    if where == "종합":
        for key, op, source in ((FIRST, "accept", ""), (SHARING, "link", FIRST), (SHARING, "accept", "")):
            assert attempt(key, op, source=source)
        assert attempt(O, "overall")
        assert written(s, O) == "수치 목표 1건을 이루지 못했습니다(신입 교육 참여 28명)."
    if where == "세부 실적":
        # 틀린 줄은 원문으로 바꿔 쓰고 카드는 그대로 쓴다.
        assert "28명" in written(s)
    texts = [written(s, key) for key in s.r.entries]
    texts += [i.achievement + i.comment for i in work(s, FIRST).items]
    assert not any(text in found for found in texts)


def test_ai_text_is_checked_against_the_user_only():
    """앱 문장의 목표와 실적으로 계산한 비율은 사용자가 적은 말이 아니다."""
    rate = "안내문을 새로 만들어 참여율 70%를 기록했습니다."
    first = {**MISSED_ANSWER, "items": [MISSED_ANSWER["items"][0], item(2, rate)], "competencies": [note(rate)]}
    s, sent = cards([TRAINING], [MISSED_LINES], first, first)
    s.run(FIRST, "analyze")
    s.run(FIRST, "accept")
    s.run(SHARING, "link", source=FIRST)
    assert len(sent) == 2 and MISSED in written(s) and "안내문을 새로 만들었습니다." in written(s)
    assert not any("70%" in written(s, key) for key in s.r.entries)


def test_claims_that_are_true_pass():
    """맞는 말이어도 AI의 문장은 쓰지 않는다. 이뤘다는 말은 앱 문장으로 한 번만 나온다."""
    claim = "신입 교육 참여 목표를 달성했습니다."
    s, _ = cards(
        [TRAINING], [REACHED_LINES], REACHED_ANSWER,
        {"body": f"{REACHED} {claim} 안내문도 새로 만들었습니다.", "reason": ""}, {"body": f"{claim} 안내문을 새로 만들었습니다."},
    )  # fmt: skip
    s.run(FIRST, "analyze")
    s.run(FIRST, "revise", "자연스럽게 써 주세요")
    s.run(FIRST, "apply")
    s.run(FIRST, "accept")
    s.run(SHARING, "link", source=FIRST)
    s.run(SHARING, "accept")
    s.run(O, "overall")
    assert s.r.entries[FIRST].body == f"{REACHED} 안내문도 새로 만들었습니다."
    assert s.r.entries[O].body == "수치 목표 1건을 달성했습니다(신입 교육 참여 43명). 안내문을 새로 만들었습니다."


@pytest.mark.parametrize("line, passes", [("안내 자료를 고쳐 목표 달성", True), ("안내 자료를 고침", False)])
def test_goal_without_a_number_follows_the_user(line, passes):
    s, _ = cards([QUALITY], [[line]], answer(item(1, "안내 자료를 고쳤습니다.")))
    s.run(FIRST, "analyze")
    text = "안내 자료를 고쳐 목표를 달성했습니다."
    if passes:
        s.run(FIRST, "edit", text)
        assert s.r.entries[FIRST].body == text
    else:
        with pytest.raises(ValueError, match="목표를 이뤘는지 확인되지 않았습니다"):
            s.run(FIRST, "edit", text)


def test_mixed_overall_names_the_right_goal():
    """교육 목표는 이뤘고 마감 목표는 이루지 못했다."""
    closing = answer(
        item(1, achievement="월 마감을 2.5시간에 끝냈습니다."), actuals=[actual(1, "2.5", "시간", "2.5시간")],
    )  # fmt: skip
    s, _ = cards(
        [TRAINING, CLOSING], [REACHED_LINES, ["월 마감을 2.5시간에 끝냄"]], REACHED_ANSWER, closing,
        {"body": "신입 교육 참여 목표를 달성했습니다."}, {"body": "월 마감 처리 시간 목표를 달성했습니다."},
    )  # fmt: skip
    for key in (FIRST, SECOND):
        s.run(key, "analyze")
        s.run(key, "accept")
    s.run(SHARING, "link", source=FIRST)
    s.run(SHARING, "accept")
    for _ in range(2):
        s.run(O, "overall")
        assert s.r.entries[O].body == (
            "수치 목표 2건 가운데 1건을 달성했습니다(신입 교육 참여 43명)."
            " 1건은 이루지 못했습니다(월 마감 처리 시간 2.5시간)."
        )


def test_written_claim_on_a_missed_goal_is_noted():
    line = "신입 교육에 28명이 참여해 목표 달성"
    wrong = answer(
        item(1, achievement="신입 교육에 28명이 참여해 목표를 달성했습니다."), item(2, "안내문을 새로 만들었습니다."),
        actuals=[actual(1, "28", "명", "28명")],
    )  # fmt: skip
    s, sent = cards([TRAINING], [(line, MISSED_LINES[1])], wrong, wrong)
    s.run(FIRST, "analyze")
    assert goal_items.claim_dropped(work(s, FIRST)) and judged(s) == ("28", False, "미달")
    assert MISSED in written(s) and "목표를 달성했습니다" not in written(s)
    assert "안내문을 새로 만들었습니다." in written(s) and len(sent) == 1
    s.run(FIRST, "accept")


# 실적


def test_unread_actual_is_kept_and_asked():
    """앱은 '두 시간 반'을 2시간으로 읽는다. AI가 읽은 2.5를 버리지 않고 묻는다."""
    for line, value, quote in (
        ("월 마감을 두 시간 반에 끝냄", "2.5", "두 시간 반"), ("월 마감을 한 시간 반에 끝냄", "1.5", "한 시간 반"),
    ):  # fmt: skip
        s, _ = cards([CLOSING], [[line]], answer(
            item(1, f"월 마감을 {quote}에 끝냈습니다."), actuals=[actual(1, value, "시간", quote)],
        ))  # fmt: skip
        s.run(FIRST, "analyze")
        assert judged(s) == (value, True, "")
        assert quote in written(s) and "목표" not in written(s)


@pytest.mark.parametrize("goal, line, found, expected", [
    ({"target": "3", "unit": "일", "direction": "이하"}, "점검을 이틀 만에 끝냄", ("2", "일", "이틀"), "이룸"),
    ({"target": "1", "unit": "일", "direction": "이하"}, "점검을 이틀 만에 끝냄", ("2", "일", "이틀"), "미달"),
    ({"target": "1", "unit": "억원"}, "매출 1억 1천만원", ("1억 1천만", "원", "1억 1천만원"), "이룸"),
    ({"target": "120,000,000", "unit": "원"}, "매출 1억 1천만원", ("1억 1천만", "원", "1억 1천만원"), "미달"),
    ({"target": "2", "unit": "억원"}, "매출 1억 1천만원", ("110000000", "원", "1억 1천만원"), "미달"),
])  # fmt: skip
def test_actual_written_in_words_is_never_judged_backwards(goal, line, found, expected):
    value, unit, quote = found
    s, _ = cards([{"text": "가상 목표", "name": "가상 목표", **goal}], [[line]], answer(
        item(1, f"{line}했습니다." if "매출" in line else "점검을 이틀 만에 끝냈습니다."), actuals=[actual(1, value, unit, quote)],
    ))  # fmt: skip
    s.run(FIRST, "analyze")
    assert work(s, FIRST).actual
    assert outcome(work(s, FIRST)) in ("", expected)


def test_wrong_unit_of_money_is_asked():
    """'1억 1천만원'을 '1천만원'만 읽은 답이다. 틀린 미달을 만들지 않고 묻는다."""
    s, _ = cards([{"text": "매출", "name": "매출", "target": "1", "unit": "억원"}], [["매출 1억 1천만원"]], answer(
        item(1, achievement="매출은 1억 1천만원입니다."), actuals=[actual(1, "1", "천만원", "1천만원")],
    ))  # fmt: skip
    s.run(FIRST, "analyze")
    assert outcome(work(s, FIRST)) == "" and "미치지" not in written(s)


@pytest.mark.parametrize("unsure", ["목표", "실적"])
@pytest.mark.parametrize("line, sentence", [
    ("신입 교육에 43명이 참여함", "신입 교육에 43명이 참여했습니다."),
    ("신입 교육에 43명이 참여해 목표 달성", "신입 교육에 43명이 참여해 목표를 달성했습니다."),
])  # fmt: skip
def test_nothing_is_claimed_before_confirmation(unsure, line, sentence):
    """줄에 '목표 달성'이라고 적혀 있어도, 확인하기 전에는 이뤘다거나 못 이뤘다고 쓰지 않는다."""
    quote = "43명" if unsure == "목표" else "43명이나"
    first = answer(
        item(1, achievement=sentence), item(2, "안내문을 새로 만들었습니다."),
        actuals=[actual(1, "43", "명", "43명"), *([] if unsure == "목표" else [actual(2, "43", "명", quote)])],
        competencies=[note("안내문을 새로 만들었습니다.")],
    )  # fmt: skip
    claim = {"body": "신입 교육 참여 목표를 달성했습니다."}
    s, _ = cards(
        [TRAINING | {"guessed": unsure == "목표"}], [(line, REACHED_LINES[1])], first, claim | {"reason": ""}, claim,
    )  # fmt: skip
    s.run(FIRST, "analyze")
    assert judged(s) == ("43", unsure == "실적", "")
    before = written(s)
    s.run(FIRST, "revise", "다듬어 주세요")
    assert (s.r.entries[FIRST].proposal, written(s)) == ("", before)
    s.run(FIRST, "accept")
    s.run(SHARING, "link", source=FIRST)
    s.run(SHARING, "accept")
    with pytest.raises(ValueError, match="종합 글을 만들지 못했습니다"):
        s.run(O, "overall")
    assert [s.r.entries[k].status for k in (FIRST, SHARING)] == ["CONFIRMED"] * 2
    for key in s.r.entries:
        assert "달성" not in written(s, key) and "미치지" not in written(s, key)


@pytest.mark.parametrize("change", ["확인", "목표값", "방향"])
def test_confirming_the_goal_judges_without_ai(change):
    s, sent = cards([TRAINING | {"guessed": change == "확인"}], [REACHED_LINES], REACHED_ANSWER)
    s.run(FIRST, "analyze")
    s.run(FIRST, "accept")
    assert (REACHED in written(s)) is (change != "확인")
    [goal] = [goal.model_copy() for goal in s.r.goals]
    if change == "확인":
        goal.guessed = False
    elif change == "목표값":
        goal.target = "50"
    else:
        goal.direction = "미만"
    s.run(FIRST, "goals", goals=[goal])
    expected = {"확인": REACHED, "목표값": "목표 50명 이상 대비 실적은 43명으로 목표에 미치지 못했습니다.",
                "방향": "목표 40명 미만 대비 실적은 43명으로 목표에 미치지 못했습니다."}[change]  # fmt: skip
    assert s.r.entries[FIRST].body.startswith(expected)
    assert s.r.entries[FIRST].status == "NEEDS_REVIEW" and len(sent) == 1


def test_claim_returns_when_the_goal_is_confirmed():
    """확인하기 전에는 빠진 줄로 알리고, 확인한 뒤에는 앱 문장으로 들어간 줄로 센다."""
    first = answer(
        item(1, achievement="신입 교육에 43명이 참여해 목표를 달성했습니다."), item(2, "안내문을 새로 만들었습니다."),
        actuals=[actual(1, "43", "명", "43명")],
    )  # fmt: skip
    lines = ("신입 교육에 43명이 참여해 목표 달성", REACHED_LINES[1])
    s, _ = cards([TRAINING | {"guessed": True}], [lines], first, first)
    s.run(FIRST, "analyze")
    assert "달성" not in written(s) and line_views(s) == [("missing", []), ("included", [])]
    [goal] = s.r.goals
    s.run(FIRST, "goals", goals=[goal.model_copy(update={"guessed": False})])
    assert REACHED in written(s) and line_views(s) == [("included", [])] * 2


def test_changing_the_unit_reads_the_actual_again():
    """AI를 부르지 않고 저장해 둔 실적 후보에서 다시 고른다."""
    s, sent = cards([CLOSING], [["월 마감을 90분에 끝냄"]], answer(
        item(1, achievement="월 마감을 90분에 끝냈습니다."), actuals=[actual(1, "90", "분", "90분")],
    ))  # fmt: skip
    s.run(FIRST, "analyze")
    assert judged(s) == ("", False, "")
    [goal] = s.r.goals
    s.run(FIRST, "goals", goals=[goal.model_copy(update={"target": "120", "unit": "분"})])
    assert judged(s) == ("90", False, "이룸") and len(sent) == 1


def test_several_actuals_wait_for_the_user():
    s, _ = cards([{"text": "점검", "name": "가상 점검", "target": "30", "unit": "건"}], [["상반기 12건 점검", "하반기 20건 점검"]], answer(
        item(1, achievement="상반기에 12건을 점검했습니다."), item(2, achievement="하반기에 20건을 점검했습니다."),
        actuals=[actual(1, "12", "건", "12건"), actual(2, "20", "건", "20건")],
    ))  # fmt: skip
    s.run(FIRST, "analyze")
    assert judged(s) == ("", False, "") and [a.value for a in work(s, FIRST).actuals] == ["12", "20"]
    assert "12건" in written(s) and "20건" in written(s) and "목표" not in written(s)


def test_same_unit_in_another_line_is_asked():
    """AI가 두 줄 가운데 하나만 실적으로 답했다. 틀린 미달을 쓰지 않고 확인을 기다린다."""
    goal = {"text": "신규 계약 30건 이상", "name": "신규 계약", "target": "30", "unit": "건"}
    s, _ = cards([goal], [["상반기 12건 계약함", "하반기 20건 계약함"]], answer(
        item(1, achievement="상반기에 12건을 계약했습니다."), item(2, achievement="하반기에 20건을 계약했습니다."),
        actuals=[actual(2, "20", "건", "20건")],
    ))  # fmt: skip
    s.run(FIRST, "analyze")
    assert judged(s) == ("20", True, "")
    assert "12건" in written(s) and "20건" in written(s) and "목표" not in written(s)


# 답을 더한 뒤의 역량 근거

SOLVING = "문제해결능력"
CLOSED = ("월 마감을 2.4시간에 끝냄", "마감 점검표를 만들어 팀원들과 함께 씀")
CLOSED_ANSWER = answer(
    item(1, achievement="월 마감을 2.4시간에 끝냈습니다."), item(2, "마감 점검표를 만들어 팀원들과 함께 썼습니다."),
    actuals=[actual(1, "2.4", "시간", "2.4시간")],
)  # fmt: skip


def solved(comment, reason="제출일 조정"):
    return [{"name": SOLVING, "reason": reason, "comment": comment}]


PLAN = "다음 달에는 자료를 미리 받겠습니다."


def answered(stage, first, *later):
    """원인과 대응까지 답한 리뷰입니다. first는 대응에 답한 분석의 역량, later는 그다음 분석들의 역량입니다."""
    who = "피평가자가 " if stage != SELF_STAGE else ""
    cells = {"cause": "자료 제출이 늦었습니다.", "response": f"{who}자료 제출일을 다시 정해 안내했습니다."}
    s, _ = live(CLOSED_ANSWER, {**CLOSED_ANSWER, "cause": cells["cause"]}, {**CLOSED_ANSWER, **cells, "competencies": first}, *(
        {**CLOSED_ANSWER, **cells, "plan": PLAN, "competencies": found} for found in later
    ))  # fmt: skip
    if stage != SELF_STAGE:
        s.run(FIRST, "role", LEAD_ROLE)
        s.run(FIRST, "stage", stage)
    placed(s, [CLOSING], [CLOSED])
    s.run(FIRST, "analyze")
    for said in cells.values():
        s.run(FIRST, text=said)
    return s


@pytest.mark.parametrize("stage", STAGES)
def test_later_answer_keeps_the_competency(stage):
    """계획에 답한 분석에서 AI가 역량을 빠뜨려도 앞에서 찾은 근거로 역량을 쓴다."""
    comment = f"{'피평가자는 ' if stage != SELF_STAGE else ''}자료 제출일을 다시 정해 안내했습니다."
    s = answered(stage, solved(comment), [])
    assert s.ai.recommend_competencies(work(s, FIRST)) == [SOLVING]
    s.run(FIRST, text=PLAN)
    assert s.ai.recommend_competencies(work(s, FIRST)) == [SOLVING]
    s.run(FIRST, "accept")
    s.run(SOLVING, "link", source=FIRST)
    assert s.r.entries[SOLVING].body == comment
    s.run(SOLVING, "accept")
    assert s.confirmed([SOLVING]) == [SOLVING]


@pytest.mark.parametrize("found", ["새 문안", "이유 없음", "막힌 문안"])
def test_newer_competency_is_used(found):
    """같은 역량을 다시 답했으면 새것을 쓴다. 비웠거나 두 번 다 막혔으면 앞의 것이 남는다."""
    old, new = "자료 제출일을 다시 정해 안내했습니다.", "자료 제출일을 다시 정했습니다."
    second = {"새 문안": solved(new), "이유 없음": solved("", ""), "막힌 문안": solved("점검표 99건을 정리했습니다.")}[found]
    s = answered(SELF_STAGE, solved(old), *([second] * 2))
    s.run(FIRST, text=PLAN)
    note = work(s, FIRST).analysis.competencies[SOLVING]
    assert note.comment == (new if found == "새 문안" else old)


def test_competency_of_a_changed_line_is_dropped():
    s = answered(SELF_STAGE, solved("마감 점검표를 만들어 팀원들과 함께 썼습니다."), [])
    lines = [WorkLine(**line.model_dump()) for line in s.r.lines][:1]
    s.run(FIRST, "lines", lines=lines)
    s.run(FIRST, "analyze")
    assert s.ai.recommend_competencies(work(s, FIRST)) == []


@pytest.mark.parametrize("said", [
    "2.4시간은 2.3시간으로 정정합니다.", "제출일을 다시 정한 것이 아니라 그대로 두고 안내만 했습니다.",
])  # fmt: skip
def test_correcting_answer_does_not_keep_the_competency(said):
    fixed = {**CLOSED_ANSWER, "items": [item(1, achievement="월 마감을 2.3시간에 끝냈습니다."), CLOSED_ANSWER["items"][1]],
             "actuals": [actual(1, "2.3", "시간", "2.3시간")]} if "2.3" in said else CLOSED_ANSWER  # fmt: skip
    first = {**CLOSED_ANSWER, "competencies": solved("월 마감을 2.4시간에 끝냈습니다.")}
    s, _ = cards([CLOSING], [CLOSED], first, fixed, fixed)
    s.run(FIRST, "analyze")
    assert s.ai.recommend_competencies(work(s, FIRST)) == [SOLVING]
    s.run(FIRST, text=said)
    assert s.ai.recommend_competencies(work(s, FIRST)) == []


def test_competency_that_no_longer_fits_the_words_is_dropped():
    """정정이라는 말 없이 역할을 물렀다. 앞의 문안은 지금의 글로 사실 검사를 통과하지 못한다."""
    lines = ("월 마감을 2.4시간에 끝냄", "제출 안내를 총괄함")
    first = answer(CLOSED_ANSWER["items"][0], item(2, "제출 안내를 총괄했습니다."), actuals=CLOSED_ANSWER["actuals"], competencies=solved("제출 안내를 총괄했습니다."))
    later = answer(CLOSED_ANSWER["items"][0], item(2, "제출 안내를 했습니다."), actuals=CLOSED_ANSWER["actuals"], cause="자료 제출이 늦었습니다.")
    s, sent = cards([CLOSING], [lines], first, later)
    s.run(FIRST, "analyze")
    assert s.ai.recommend_competencies(work(s, FIRST)) == [SOLVING]
    s.run(FIRST, text="총괄했다기보다는 제출 안내만 맡았습니다. 자료 제출이 늦었습니다.")
    assert len(sent) == 2 and "총괄" not in written(s)
    assert s.ai.recommend_competencies(work(s, FIRST)) == []


@pytest.mark.parametrize("said, kept", [
    ("안내문은 실제로는 총무팀이 만들었고 배포가 늦었습니다.", []), ("홍보가 늦었습니다.", [SHARING]),
])  # fmt: skip
@pytest.mark.parametrize("stage", STAGES)
def test_competency_of_work_another_team_did_is_dropped(stage, said, kept):
    """새 답으로 다른 팀이 한 일이 된 줄이 있으면 앞의 역량을 남기지 않는다. 처음부터 팀이 한 줄은 상관없다."""
    lines = ("신입 교육에 28명이 참여함", "안내문을 새로 만듦", "총무팀이 교재를 인쇄함", "점검표를 새로 만듦")
    who = "피평가자는 " if stage != SELF_STAGE else ""
    came = item(1, achievement="신입 교육에 28명이 참여했습니다.")
    others = item(3, team_action="총무팀이 교재를 인쇄했습니다."), item(4, "점검표를 새로 만들었습니다.")
    guide, cells = item(2, "안내문을 새로 만들었습니다."), {"actuals": [actual(1, "28", "명", "28명")]}
    moved = guide if kept else item(2, team_action="총무팀이 안내문을 만들었습니다.")
    found = [{"name": SHARING, "reason": "안내문 작성", "comment": f"{who}안내문을 새로 만들었습니다."}]
    s, sent = live(answer(came, guide, *others, **cells, competencies=found),
                   answer(came, moved, *others, **cells, cause="홍보가 늦었습니다." if kept else "배포가 늦었습니다."))  # fmt: skip
    if stage != SELF_STAGE:
        s.run(FIRST, "role", LEAD_ROLE)
        s.run(FIRST, "stage", stage)
    placed(s, [TRAINING], [lines])
    s.run(FIRST, "analyze")
    assert s.ai.recommend_competencies(work(s, FIRST)) == [SHARING]
    s.run(FIRST, text=said)
    assert len(sent) == 2 and s.ai.recommend_competencies(work(s, FIRST)) == kept


def test_kept_competency_loses_a_claim_the_answer_disproves():
    """앞의 문안에 든 달성 문장은 새 판정과 맞지 않으면 남기지 않는다."""
    claim = "교육 목표를 달성했습니다."
    first = answer(item(1, claim), competencies=solved(claim))
    later = {**first, "competencies": [], "actuals": [actual(0, "28", "명", "28명")]}
    s, _ = cards([TRAINING], [["교육 목표를 달성함"]], first, later, later)
    s.run(FIRST, "analyze")
    s.run(FIRST, text="28명이 참여했습니다.")
    assert outcome(work(s, FIRST)) == "미달" and s.ai.recommend_competencies(work(s, FIRST)) == []


# 막힌 칸

NOT_WRITTEN = {
    "없는 말": "비용 절감의 원인을 적어 주세요.", "없는 수": "점검표 99건을 정리했습니다.", "성격": "성실한 성격입니다.",
}  # fmt: skip


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("cell", ["feedback", "situation", "contribution", "title"])
@pytest.mark.parametrize("why", NOT_WRITTEN)
def test_blocked_cell_does_not_fail_the_analysis(why, cell, stage):
    """초안에 없어도 되는 칸이 막히면 그 칸만 비운다. AI를 다시 부르지 않는다."""
    cost = {"text": "비용 20% 절감", "name": "비용 절감", "target": "20", "unit": "%", "kind": "줄인 양"}
    read = answer(
        item(1, achievement="비용 12% 절감에 그쳤습니다."), item(2, "안내문을 새로 만들었습니다."),
        actuals=[actual(1, "12", "%", "12% 절감", "줄인 양")], competencies=[note("안내문을 새로 만들었습니다.")],
        **{"feedback": "안내문을 새로 만든 점이 좋습니다.", cell: NOT_WRITTEN[why]},
    )  # fmt: skip
    s, sent = live(read)
    if stage != SELF_STAGE:
        s.run(FIRST, "role", LEAD_ROLE)
        s.run(FIRST, "stage", stage)
    placed(s, [cost], [("비용 12% 절감에 그침", "안내문을 새로 만듦")])
    s.run(FIRST, "analyze")
    e, x = s.r.entries[FIRST], work(s, FIRST)
    assert len(sent) == 1 and outcome(x) == "미달" and "안내문을 새로 만들었습니다." in e.body
    # 하향이 아니면 성격을 적은 말은 막지 않는다
    if why != "성격" or stage != SELF_STAGE:
        assert NOT_WRITTEN[why] not in str(s.r.model_dump())
    assert (e.feedback.suggestion != "") == (cell != "feedback" or (why == "성격" and stage == SELF_STAGE))


def test_blocked_contribution_keeps_what_the_user_told():
    """AI가 바꿔 쓴 기여가 막히면 앞서 적은 기여로 되돌린다."""
    s, _ = missed({**MISSED_ANSWER, "contribution": "점검표 99건을 정리했습니다."})
    s.run(FIRST, "analyze")
    s.run(FIRST, "contribution", "신규 인력이 빨리 적응했습니다.")
    s.run(FIRST, text="홍보가 늦었습니다.")
    assert work(s, FIRST).contribution == "신규 인력이 빨리 적응했습니다."
    assert "홍보가 늦었습니다." in work(s, FIRST).said


def test_blocked_line_falls_back_to_its_own_words():
    """문장을 두 번 다 '2.5시간'으로 바꿔 썼다. 그 줄만 원문으로 쓰고 다른 줄과 카드는 그대로 쓴다."""
    lines = ("월 마감을 두 시간 반에 끝냄", "전표 점검표를 새로 만듦")
    wrong = answer(
        item(1, achievement="월 마감을 2.5시간에 끝냈습니다."), item(2, "전표 점검표를 새로 만들었습니다."),
        actuals=[actual(1, "2.5", "시간", "두 시간 반")],
    )  # fmt: skip
    s, sent = cards([CLOSING], [lines], wrong, wrong)
    s.run(FIRST, "analyze")
    assert len(sent) == 2 and s.pending_analysis() == []
    text = written(s)
    assert "월 마감을 두 시간 반에 끝냈습니다." in text and "2.5시간" not in text and "점검표를 새로 만들었습니다." in text
    assert line_views(s) == [("included", [])] * 2 and judged(s) == ("2.5", True, "")


FILES = {"text": "증빙 파일 80건 정비", "name": "증빙 파일 정비", "target": "80", "unit": "건"}
FILES_MISSED = "목표 80건 이상 대비 실적은 62건으로 목표에 미치지 못했습니다."


def own_words_card(of):
    """AI가 목표 이야기를 써서 실적을 적은 줄이 사용자의 문장으로 바뀐 카드입니다(#338)."""
    line = "증빙 파일 목표 80건 중 실제 62건만 정비해 미달함. 제가 자주 쓰는 파일부터 정비하도록 순서를 바꿈"
    s, _ = cards([FILES], [[line]], answer(
        item(1, "자주 쓰는 파일부터 정비하도록 순서를 바꿨습니다.", "증빙 파일 목표 80건 중 62건을 정비했습니다."),
        actuals=[actual(1, "62", "건", "실제 62건", of=of)],
    ))  # fmt: skip
    s.run(FIRST, "analyze")
    return s


def test_result_is_shown_until_the_actual_is_confirmed():
    """확인 전에는 앱 문장이 없어 적은 결과를 보여 주고, 확인하면 앱 문장이 대신한다."""
    s = own_words_card(of="목표나 계획")
    e = s.r.entries[FIRST]
    assert judged(s) == ("62", True, "")
    assert e.achievement == "증빙 파일 목표 80건 중 실제 62건만 정비해 미달했습니다."
    assert e.body == "제가 자주 쓰는 파일부터 정비하도록 순서를 바꿨습니다."
    s.run(FIRST, "actual", "62")
    e = s.r.entries[FIRST]
    assert e.achievement == FILES_MISSED
    assert e.body == f"{FILES_MISSED} 제가 자주 쓰는 파일부터 정비하도록 순서를 바꿨습니다."


def test_written_action_is_not_asked_again():
    s = own_words_card(of="목표나 계획")
    assert "순서를 바꿨습니다." in work(s, FIRST).action
    assert "행동" not in work(s, FIRST).asked


def test_result_comes_back_when_the_judgement_is_withdrawn():
    """목표의 단위를 바꾸면 판정과 앱 문장이 사라진다."""
    s = own_words_card(of="이룬 값")
    assert s.r.entries[FIRST].achievement == FILES_MISSED
    s.run(FIRST, "goals", goals=[s.r.goals[0].model_copy(update={"unit": "개"})])
    assert outcome(work(s, FIRST)) == ""
    assert "62건만 정비해" in s.r.entries[FIRST].achievement


def test_line_replaced_by_the_app_sentence_is_included():
    s, sent = cards([TRAINING], [[MISSED_LINES[0]]], answer(
        item(1, achievement="신입 교육에 28명이 참여했습니다."), actuals=[actual(1, "28", "명", "28명")],
    ))  # fmt: skip
    s.run(FIRST, "analyze")
    assert len(sent) == 1 and s.missing_items(FIRST) == [] and line_views(s) == [("included", [])]
    assert written(s).count("28명") == 2  # 주요 실적과 본문에 한 번씩


def test_written_target_stays_a_line():
    """'A 직무 10명 중 8명'의 10은 카드의 목표가 아니다."""
    line = "A 직무 10명 중 8명 채용"
    s, _ = cards([{"text": "채용", "name": "가상 채용", "target": "20", "unit": "명"}], [[line]], answer(
        item(1, achievement="A 직무는 10명 중 8명을 채용했습니다."), actuals=[actual(1, "8", "명", "8명")],
    ))  # fmt: skip
    s.run(FIRST, "analyze")
    assert judged(s) == ("8", False, "미달") and work(s, FIRST).goal == "20"
    assert "목표 20명 이상 대비 실적은 8명" in written(s) and "10명 중 8명" in written(s)


# 답


def test_later_answer_does_not_clear_the_actual():
    said = "입력 단계가 1시간 늦어졌습니다."
    first = answer(
        item(1, achievement="월 마감을 2.5시간에 끝냈습니다."), actuals=[actual(1, "2.5", "시간", "2.5시간")],
    )  # fmt: skip
    for found in ([], [actual(0, "1", "시간", "1시간")], [*first["actuals"], actual(0, "1", "시간", "1시간")]):
        s, _ = cards([CLOSING], [["월 마감을 2.5시간에 끝냄"]], first, {**first, "actuals": found, "cause": said})
        s.run(FIRST, "analyze")
        s.run(FIRST, text=said)
        assert judged(s) == ("2.5", False, "미달")
        assert said in s.r.entries[FIRST].body


@pytest.mark.parametrize("mock", [True, False])
def test_claim_in_the_contribution_does_not_block_the_card(mock):
    """칸에 직접 적은 '목표 달성'은 미달 초안에서 빼고, 그 때문에 답이나 목표 고치기가 막히지 않는다."""
    s, _ = live(MISSED_ANSWER, {**MISSED_ANSWER, "cause": "홍보가 1주 늦었습니다."})
    s = ReviewService() if mock else s
    placed(s, [TRAINING], [MISSED_LINES])
    s.run(FIRST, "analyze")
    s.run(FIRST, "contribution", "팀이 목표를 달성했습니다.")
    assert goal_items.claim_dropped(work(s, FIRST))
    s.run(FIRST, text="원인은 홍보가 1주 늦은 것입니다.")
    assert MISSED in written(s) and "1주" in written(s) and "달성" not in written(s)
    # 목표를 이룬 것으로 바뀌면 사용자가 적은 말을 다시 쓴다
    s.run(FIRST, "goals", goals=[s.r.goals[0].model_copy(update={"target": "20"})])
    assert "팀이 목표를 달성했습니다." in written(s) and not goal_items.claim_dropped(work(s, FIRST))


def test_editing_a_goal_never_fails_on_the_ai_text():
    """AI 문장이 새 판정과 맞지 않아 막히면, AI를 부르지 않는 길이므로 사용자의 문장으로 바꿔 쓴다."""
    lines = ("월 마감 2.5시간, 목표 달성", "안내 문자를 40명에게 보냄")
    s, sent = cards([CLOSING], [lines], answer(
        item(1, achievement="월 마감을 2.5시간에 끝냈습니다. 목표 3시간 이하를 달성했습니다."),
        item(2, achievement="안내 문자를 40명에게 보냈습니다. 목표 40명 이상을 달성했습니다."),
        actuals=[actual(1, "2.5", "시간", "2.5시간")], competencies=[note("안내 문자를 40명에게 보냈습니다.")],
    ))  # fmt: skip
    s.run(FIRST, "analyze")
    s.run(FIRST, "accept")
    s.run(SHARING, "link", source=FIRST)
    for unit in ("분", "시간", "명"):
        s.run(FIRST, "goals", goals=[s.r.goals[0].model_copy(update={"unit": unit})])
        assert "2.5시간" in written(s) and "40명에게" in written(s)
        assert "3시간" not in written(s) and "40명 이상" not in written(s)
    assert len(sent) == 1


def test_answer_cannot_change_the_goal():
    """답에 다른 목표가 나와도 목록의 목표로 판정한다."""
    s, _ = missed({**MISSED_ANSWER, "cause": "목표를 30명으로 잘못 안내했습니다."})
    s.run(FIRST, "analyze")
    s.run(FIRST, text="목표를 30명으로 잘못 안내했습니다.")
    x = work(s, FIRST)
    assert (x.goal, x.unit, x.direction, x.actual) == ("40", "명", "이상", "28")


# AI가 실패했을 때


def test_failed_analysis_can_still_be_written_by_hand():
    s, _ = cards([TRAINING], [MISSED_LINES], httpx.ConnectError("끊김"))
    with pytest.raises(RuntimeError):
        s.run(FIRST, "analyze")
    assert s.pending_analysis() == [FIRST]
    for text in ("신입 교육에 40명이 참여했습니다.", "신입 교육 참여 목표를 달성했습니다."):
        with pytest.raises(ValueError):
            s.run(FIRST, "edit", text)
    s.run(FIRST, "edit", "신입 교육에 28명이 참여했습니다. 안내문을 새로 만들었습니다.")
    e = s.r.entries[FIRST]
    assert e.quality == "PARTIAL"
    s.run(FIRST, "accept")
    assert s.r.entries[FIRST].status == "CONFIRMED"


def test_card_without_lines_cannot_be_written_by_hand():
    s, _ = cards([TRAINING], [()])
    with pytest.raises(ValueError):
        s.run(FIRST, "edit", "신입 교육에 28명이 참여했습니다.")


# AI가 꺼진 서버


MOCK_LINES = {
    SELF_STAGE: (("신입 교육에 28명이 참여함", "안내문 3종을 작성함", "강의 자료를 수정함"), "월 마감을 1.5시간에 끝냄"),
    "하향": (("신입 교육에 28명이 참여함", "피평가자가 안내문 3종을 작성함", "강의 자료를 수정함"), "월 마감을 1.5시간에 끝냄"),
}  # fmt: skip


@pytest.mark.parametrize("stage", STAGES)
def test_mock_goes_from_goals_to_draft(stage):
    s = ReviewService()
    if stage != SELF_STAGE:
        s.run(FIRST, "role", LEAD_ROLE)
        s.run(FIRST, "stage", stage)
    training, closing = MOCK_LINES.get(stage, MOCK_LINES["하향"])
    s.run(FIRST, "goals", goals=[Goal(**TRAINING), Goal(**CLOSING)])
    memo = [f"목표: {TRAINING['name']}", *(f"- {line}" for line in training), f"목표: {CLOSING['name']}", f"- {closing}"]
    s.run(FIRST, "sort", "\n".join(memo))
    assert s.pending_analysis() == [FIRST, SECOND]
    for key in (FIRST, SECOND):
        s.run(key, "analyze")
    assert s.pending_analysis() == []
    assert (judged(s), judged(s, SECOND)) == (("28", False, "미달"), ("1.5", False, "이룸"))
    assert line_views(s) == [("included", [])] * 3 and line_views(s, SECOND) == [("included", [])]
    text = written(s)
    assert text.startswith(MISSED) and "3종" in text and "강의 자료를 수정했습니다." in text
    assert "목표 2시간 이하 대비 실적은 1.5시간으로 목표를 달성했습니다." in written(s, SECOND)
    for key in (FIRST, SECOND):
        s.run(key, "accept")
        assert s.r.entries[key].status == "CONFIRMED"


def test_mock_takes_the_reasons_as_answers():
    s = ReviewService()
    placed(s, [TRAINING], [(MISSED_LINES[0], "안내문을 작성함")])
    s.run(FIRST, "analyze")
    s.run(FIRST, text="원인은 홍보가 늦은 것이고, 대응으로 안내문을 다시 보냈고, 앞으로 한 달 전에 알리겠습니다.")
    x, body = work(s, FIRST), s.r.entries[FIRST].body
    assert (x.goal, x.actual) == ("40", "28") and "홍보" in x.cause
    places = [body.index(text) for text in (MISSED, "안내문을 작성했습니다.", "홍보", "한 달 전")]
    assert places == sorted(places)


def test_mock_puts_other_answers_in_the_draft():
    s = ReviewService()
    placed(s, [QUALITY], [["안내 자료를 수정함"]])
    s.run(FIRST, "analyze")
    s.run(FIRST, text="제가 가상 사례 5건을 더했습니다.")
    assert "안내 자료를 수정했습니다." in written(s) and "5건" in written(s)


def test_mock_takes_an_answer_after_the_unit_changed():
    """단위가 달라져 실적이 아니게 된 줄은 다른 줄처럼 쓴다. 그 뒤의 답이 막히지 않는다."""
    s = ReviewService()
    placed(s, [TRAINING], [("신입 교육에 43명이 참여함", "강의 3회를 진행함")])
    s.run(FIRST, "analyze")
    s.run(FIRST, "goals", goals=[s.r.goals[0].model_copy(update={"unit": "시간"})])
    s.run(FIRST, text="제가 안내문 2종을 작성했습니다.")
    assert "2종" in written(s) and "43명" in written(s) and "대비" not in written(s)


@pytest.mark.parametrize("mock", [True, False])
@pytest.mark.parametrize("place", [OFF_GOAL, UNUSED_SLOT])
def test_moved_line_leaves_the_card(mock, place):
    """분석한 줄을 다른 곳으로 옮기면 그 줄의 문장과 실적도 카드에서 빠진다. 남은 줄은 다시 분석할 수 있다."""
    lines = ("월 마감 1.5시간, 목표 달성", "신청서 12건을 처리함", "강의 3회를 진행함")
    first = answer(
        item(1, achievement="월 마감을 1.5시간에 끝내 목표를 달성했습니다."), item(2, achievement="신청서 12건을 처리했습니다."),
        item(3, achievement="강의 3회를 진행했습니다."), actuals=[actual(1, "1.5", "시간", "1.5시간")],
    )  # fmt: skip
    rest = answer(item(1, achievement="강의 3회를 진행했습니다."))
    s = ReviewService() if mock else live(first, rest)[0]
    placed(s, [CLOSING], [lines])
    s.run(FIRST, "analyze")
    assert judged(s) == ("1.5", False, "이룸")
    moved = [line.model_copy(update={"place": place} if n < 2 else {}) for n, line in enumerate(s.r.lines)]
    s.run(FIRST, "lines", lines=moved)
    assert "1.5" not in written(s) and "12건" not in written(s)
    s.run(FIRST, "analyze")
    assert "3회" in written(s) and judged(s) == ("", False, "")
    assert not any(word in written(s) for word in ("1.5", "12건", "달성"))


@pytest.mark.parametrize("mock", [True, False])
def test_reason_survives_a_new_line(mock):
    """답으로 받은 원인은 줄을 더해 다시 분석해도 남는다."""
    cause = "홍보가 1주 늦었습니다."
    added = {**MISSED_ANSWER, "items": [*MISSED_ANSWER["items"], item(3, "안내 문자를 보냈습니다.")]}
    s = ReviewService() if mock else live(
        MISSED_ANSWER, {**MISSED_ANSWER, "cause": cause}, {**added, "cause": cause}
    )[0]  # fmt: skip
    placed(s, [TRAINING], [MISSED_LINES])
    s.run(FIRST, "analyze")
    s.run(FIRST, text=cause)
    s.run(FIRST, "lines", lines=[*s.r.lines, WorkLine(text="안내 문자를 보냄", place=s.r.goals[0].id)])
    s.run(FIRST, "analyze")
    assert MISSED in written(s) and "1주" in written(s) and "안내 문자를" in written(s)


@pytest.mark.parametrize("mock", [True, False])
def test_unconfirming_a_goal_takes_the_claim_back(mock):
    """실적 후보가 둘이라 판정이 없고, 사용자가 '목표 달성'이라고 적었다. 확인 요청이 켜지면 그 말도 뺀다."""
    lines = ("월 마감 2.5시간, 목표 달성", "월 마감을 2시간에 처리함")
    s, _ = live(answer(
        item(1, achievement="월 마감을 2.5시간에 끝내 목표를 달성했습니다."), item(2, achievement="월 마감을 2시간에 처리했습니다."),
        actuals=[actual(1, "2.5", "시간", "2.5시간"), actual(2, "2", "시간", "2시간")],
    ))  # fmt: skip
    s = ReviewService() if mock else s
    placed(s, [CLOSING], [lines])
    s.run(FIRST, "analyze")
    assert "달성" in written(s)
    s.run(FIRST, "goals", goals=[s.r.goals[0].model_copy(update={"guessed": True})])
    assert "달성" not in written(s) and "2시간에 처리했습니다." in written(s)


def test_mock_off_goal_card_never_claims_a_goal():
    s = ReviewService()
    s.run(FIRST, "goals", goals=goals_of("재고 정리"))
    s.run(FIRST, "lines", lines=[WorkLine(text="회의실을 정리해 목표 달성", place=OFF_GOAL), WorkLine(text="안내문을 수정함", place=OFF_GOAL)])
    s.run(SECOND, "analyze")
    assert "안내문을 수정했습니다." in written(s, SECOND) and "달성" not in written(s, SECOND)
