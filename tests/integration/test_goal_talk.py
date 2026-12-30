"""목표를 이뤘는지는 앱만 말하는지 봅니다. 외부 요청은 없고 사례는 모두 가상입니다(#306)."""

import json

import pytest
from test_ai_fact_check import answer as plain_answer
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
    line_views,
    missed,
    note,
    placed,
    written,
)
from test_goal_card_flow import CLAIMED, asked, edited_goal, judged
from test_goal_card_flow import card as shown_card
from test_goal_sort import FIRST, SECOND, SHARING, THIRD, live, work
from test_goal_sort import places as line_places

from review_chatbot import api
from review_chatbot.ai.goal_reading import read_goal
from review_chatbot.domain.models import (
    LEAD_ROLE,
    OFF_GOAL,
    SELF_STAGE,
    STAGES,
    Goal,
    O,
    WorkLine,
)
from review_chatbot.policies import goal_items, shortfall
from review_chatbot.policies.writing import polite_sentence
from review_chatbot.services.review import ReviewService

GUIDE = "안내문을 새로 만들었습니다."
KEPT = "목표가 든 문장은 바꾸지 않았습니다."
COST = {"text": "비용 20% 절감", "name": "비용", "target": "20", "unit": "%", "kind": "줄인 양"}
COST_ANSWER = answer(
    item(1, achievement="비용을 25% 절감했습니다."), actuals=[actual(1, "25", "%", "25%", "줄인 양")],
)  # fmt: skip
CLOSED_ANSWER = answer(
    item(1, achievement="월 마감을 2.5시간에 끝냈습니다."), actuals=[actual(1, "2.5", "시간", "2.5시간")],
)  # fmt: skip


def sentences(text):
    return [s for line in text.split("\n") for s in line.replace(". ", ".\n").split("\n") if s]


def on_screen(s):
    """화면에 나오는 글의 문장입니다: 초안, 제안, 역량, 종합, 피드백, 줄."""
    texts = [written(s, key) for key in s.r.entries]
    texts += [e.feedback.suggestion for e in s.r.entries.values()]
    # 질문은 앱이 만든 글이다
    texts += [turn.reply for e in s.r.entries.values() for turn in e.turns if turn.action != "ASK"]
    texts += [line["text"] for c in api.view(s)["cards"].values() for line in c["lines"]]
    return sentences("\n".join(texts))


def staged(stage, mock, *answers):
    s, sent = (ReviewService(), []) if mock else live(*answers)
    if stage != SELF_STAGE:
        s.run(FIRST, "role", LEAD_ROLE)
        s.run(FIRST, "stage", stage)
    return s, sent


def finished(s, *keys):
    """성과를 분석해 확정하고 첫 성과로 역량 하나를 확정합니다."""
    for key in keys:
        s.run(key, "analyze")
        s.run(key, "accept")
    s.run(SHARING, "link", source=keys[0])
    s.run(SHARING, "accept")


# AI가 쓴 글


@pytest.mark.parametrize("text", [
    "목표를 달성했습니다.", "목표를 지켰습니다.", "목표 시간 안에 끝냈습니다.", "목표에 미치지 못했습니다.", "주요 목표를 달성했습니다.",
    "교육에 40명이 참여했습니다.", "28명이 신청하고 40명이 참여했습니다.",
])  # fmt: skip
@pytest.mark.parametrize("where", ["줄", "역량", "피드백", "AI 수정", "종합"])
@pytest.mark.parametrize("state", ["이룸", "미달", "확인 전"])
def test_ai_never_talks_about_the_goal(text, where, state):
    lines, good = (REACHED_LINES, REACHED_ANSWER) if state == "이룸" else (MISSED_LINES, MISSED_ANSWER)
    first = {
        "줄": {**good, "items": [item(1, achievement=text), item(2, f"{GUIDE} {text}")]},
        "역량": {**good, "competencies": [note(f"{GUIDE} {text}")]},
        "피드백": {**good, "feedback": f"안내문의 내용을 더 적어 주세요. {text}"},
    }.get(where, good)
    later = {"피드백": {"body": text}, "AI 수정": {"body": f"제가 {GUIDE} {text}", "reason": text}, "종합": {"body": f"{GUIDE} {text}"}}
    s, sent = cards([TRAINING | {"guessed": state == "확인 전"}], [lines], first, *filter(None, [later.get(where)]))
    finished(s, FIRST)
    if where == "피드백":
        s.run(FIRST, text="피드백해 주세요")
    if where == "AI 수정":
        s.run(FIRST, "revise", "다듬어 주세요")
        assert s.r.entries[FIRST].proposal
        s.run(FIRST, "apply")
        s.run(FIRST, "accept")
    if where == "종합":
        s.run(O, "overall")
        s.run(O, "accept")
    # 버린 문장 때문에 다시 묻지 않는다
    assert len(sent) == 1 + (where in later)
    assert text not in on_screen(s)
    for key in (FIRST, SHARING, *([O] if where == "종합" else [])):
        assert s.r.entries[key].body and s.r.entries[key].status == "CONFIRMED"
    # 결과는 앱 문장으로만 나온다
    judged_text = {"이룸": REACHED, "미달": MISSED, "확인 전": ""}[state]
    goal_talk = {t for t in on_screen(s) if "목표" in t and t != KEPT}
    assert {t for t in goal_talk if not t.startswith("수치 목표")} == {judged_text} - {""}


def test_ai_may_write_the_target_as_the_actual_once_confirmed():
    """40명을 실적으로 확인한 이룬 카드에서만 40명이 든 문장이 남는다."""
    lines = ("신입 교육에 40명이 참여함", "안내문을 새로 만듦")
    first = answer(
        item(1, achievement="신입 교육에 40명이 참여했습니다."), item(2, GUIDE),
        actuals=[actual(1, "40", "명", "40명")], competencies=[note("40명이 참여한 교육의 안내문을 새로 만들었습니다.")],
    )  # fmt: skip
    s, _ = cards([TRAINING], [lines], first, {"body": "40명이 참여한 교육의 안내문을 새로 만들었습니다."})
    s.run(FIRST, "analyze")
    s.run(FIRST, "actual", "40")
    assert judged(s)[:2] == ("40", "이룸")
    s.run(FIRST, "accept")
    s.run(SHARING, "link", source=FIRST)
    s.run(SHARING, "accept")
    s.run(O, "overall")
    assert "40명이 참여한 교육의" in s.r.entries[SHARING].body and "40명이 참여한 교육의" in s.r.entries[O].body


def test_ai_may_not_write_the_target_before_it_is_confirmed():
    """'목표 40명을 채움'에서 읽은 40명은 확인할 때까지 AI가 실적처럼 쓰지 못한다."""
    lines = ("신입 교육 목표 40명을 채움", "교육 안내문을 새로 정비함")
    wrote = "40명이 참여한 교육 안내문을 새로 정비했습니다."
    first = answer(
        item(1, achievement="신입 교육 목표 40명을 채웠습니다."), item(2, "교육 안내문을 새로 정비했습니다."),
        actuals=[actual(1, "40", "명", "40명")], competencies=[note(wrote)],
    )  # fmt: skip
    s, _ = cards([TRAINING], [lines], first)
    finished(s, FIRST)
    assert judged(s)[:2] == ("40", "") and s.r.entries[SHARING].body == "교육 안내문을 새로 정비했습니다."


def test_competency_and_its_reason_have_no_goal_talk():
    """역량을 고른 이유에서도 AI의 목표 이야기를 빼고, 사용자의 달성 문장은 미달이면 쓰지 않는다."""
    claim = "신입 교육에 28명이 참여해 목표를 달성했습니다."
    lines = ("신입 교육에 28명이 참여해 목표를 달성함", "안내문을 새로 만듦")
    first = {**MISSED_ANSWER, "items": [item(1, claim), item(2, GUIDE)],
             "competencies": [note(f"{claim} {GUIDE}", "목표를 이루려고 안내문을 만들었습니다. 안내문을 나눴습니다.")]}
    s, _ = cards([TRAINING], [lines], first)
    finished(s, FIRST)
    [shown] = work(s, FIRST).analysis.competencies.values()
    assert s.r.entries[SHARING].body == shown.comment == GUIDE and "목표" not in shown.reason


def test_old_target_in_the_name_is_not_an_actual():
    """목표값 칸만 고치면 이름에는 옛 목표값이 남는다. 그 수도 실적처럼 쓰지 못한다."""
    named = TRAINING | {"name": "신입 교육 참여 40명 이상"}
    revision = {"body": f"{GUIDE} 교육에 40명이 참여했습니다.", "reason": "표현을 다듬었습니다."}
    s, _ = cards([named], [REACHED_LINES], REACHED_ANSWER, revision, revision)
    finished(s, FIRST)
    edited_goal(s, target="20")
    for key in (FIRST, SHARING):
        s.run(key, "revise", "다듬어 주세요")
        assert "교육에 40명이 참여했습니다." not in on_screen(s)


def test_number_in_the_name_stays_in_the_users_edit():
    """이름에는 목표값이 아닌 수도 있다. 직접 고친 글은 목표값 칸의 수만 막는다."""
    shops = {"text": "2개 지역 신규 매장 10개 이상", "name": "2개 지역 신규 매장", "target": "10",
             "unit": "개", "direction": "이상", "kind": "도달할 값"}
    s = ReviewService()
    placed(s, [shops], [["신규 매장 12개를 열었음", "안내문을 작성함"]])
    s.run(FIRST, "analyze")
    s.run(FIRST, "edit", "2개 지역에 매장을 열었습니다.")
    assert "2개 지역에 매장을 열었습니다." in on_screen(s)
    with pytest.raises(ValueError, match="목표값을 실적처럼 적었습니다"):
        s.run(FIRST, "edit", "매장 10개를 열었습니다.")


def test_verdict_words_need_the_same_word_from_the_user():
    """'목표'가 없어도 달성, 미달, 충족은 사용자가 적었을 때만 둔다."""
    first = answer(item(1, "요건 충족 여부를 확인했습니다. 인원 미달을 막았습니다."), item(2, "기준을 충족했습니다."))
    s, _ = cards([QUALITY], [("요건 충족 여부를 확인함", "신청서를 점검함")], first)
    s.run(FIRST, "analyze")
    # 한 문장이라도 걸리면 그 줄은 사용자의 문장으로 쓴다
    assert [i.comment for i in work(s, FIRST).items] == ["요건 충족 여부를 확인했습니다.", "신청서를 점검했습니다."]


def test_line_with_the_word_goal_keeps_its_content():
    wrote = "영업 목표 관리 대장을 체계적으로 정비했습니다."
    s, _ = cards([QUALITY], [["영업 목표 관리 대장을 정비함"]], answer(item(1, wrote), competencies=[note(wrote)]))
    finished(s, FIRST)
    for key in (FIRST, SHARING):
        assert s.r.entries[key].body == "영업 목표 관리 대장을 정비했습니다."
        assert s.r.entries[key].status == "CONFIRMED"


def test_competency_uses_only_what_the_person_did():
    """겹치는 본인 행동 줄이 없으면 그 문장만 뺀다. 팀이 한 줄은 고르지 않는다."""
    lines = ("팀이 부서별 목표 배분 회의를 3회 진행함", "제가 회의 안건을 정리함")
    first = answer(
        item(1, team_action="팀이 부서별 목표 배분 회의를 3회 진행했습니다."), item(2, "제가 회의 안건을 정리했습니다."),
        competencies=[note("부서별 목표 배분 회의를 3회 진행했습니다. 회의 안건을 정리했습니다.")],
    )  # fmt: skip
    s, _ = cards([QUALITY], [lines], first)
    finished(s, FIRST)
    assert s.r.entries[SHARING].body == "회의 안건을 정리했습니다."


def test_downward_competency_keeps_its_subject():
    wrote = "피평가자는 영업 목표 관리 대장을 체계적으로 정비했습니다."
    s, _ = live(answer(item(1, wrote), competencies=[note(wrote)]))
    s.run(FIRST, "role", LEAD_ROLE)
    s.run(FIRST, "stage", STAGES[1])
    placed(s, [QUALITY], [["피평가자가 영업 목표 관리 대장을 정비함"]])
    finished(s, FIRST)
    assert s.r.entries[SHARING].body == "피평가자는 영업 목표 관리 대장을 정비했습니다."


def test_reason_uses_the_users_own_sentence():
    told = "홍보가 1주 늦었고 담당자도 바뀌었습니다. 그래서 목표를 달성하지 못했습니다."
    wrote = "홍보와 담당자 문제로 신입 교육 참여 목표를 달성하지 못했습니다."
    # 낱말이 더 많이 겹치는 줄이 있어도 그 질문의 답에서 고른다
    first = {**MISSED_ANSWER, "items": [*MISSED_ANSWER["items"], item(3, "홍보와 담당자 문제 목록을 정리했습니다.")]}
    s, _ = cards([TRAINING], [(*MISSED_LINES, "홍보와 담당자 문제 목록을 정리함")], first, {**first, "cause": wrote})
    s.run(FIRST, "analyze")
    s.run(FIRST, text=told)
    assert work(s, FIRST).cause == "홍보가 1주 늦었고 담당자도 바뀌었습니다."
    assert "담당자도 바뀌었습니다." in s.r.entries[FIRST].body and asked(s) == ["원인", "대응"]


def test_contribution_the_ai_wrote_is_not_the_users():
    """AI가 채운 기여 칸은 사용자의 글이 아니다. 같은 답에 두 번 적어도 근거가 되지 않는다."""
    talk = "성과는 목표를 넘었습니다."
    s, sent = missed({**MISSED_ANSWER, "contribution": talk}, contribution=talk, feedback=talk)
    s.run(FIRST, "analyze")
    s.run(FIRST, text="홍보가 늦었습니다.")
    assert work(s, FIRST).contribution == "" and talk not in on_screen(s) and len(sent) == 2


@pytest.mark.parametrize("stage", STAGES)
@pytest.mark.parametrize("mock", [True, False])
def test_reason_told_in_one_sentence_is_used_as_it_is(stage, mock):
    """AI가 목표 이야기로만 정리해도 한 문장으로 답한 이유는 초안에 남고 다시 묻지 않는다."""
    s, _ = staged(stage, mock, MISSED_ANSWER, {**MISSED_ANSWER, "cause": "목표에 크게 미치지 못했습니다."})
    placed(s, [TRAINING], [MISSED_LINES])
    s.run(FIRST, "analyze")
    s.run(FIRST, text="홍보가 늦었습니다.")
    assert work(s, FIRST).cause == "홍보가 늦었습니다." and "홍보가 늦었습니다." in s.r.entries[FIRST].body
    assert asked(s) == ["원인", "대응"]


@pytest.mark.parametrize("said", ["모르겠습니다.", "잘 모르겠어요", "없습니다"])
def test_answer_without_a_reason_is_not_the_reason(said):
    s, _ = missed({**MISSED_ANSWER, "cause": "목표에 크게 미치지 못했습니다."})
    s.run(FIRST, "analyze")
    s.run(FIRST, text=said)
    assert work(s, FIRST).cause == "" and s.r.entries[FIRST].body == f"{MISSED} {GUIDE}"


def test_reason_without_a_matching_sentence_is_asked_again():
    """답이 여러 문장이면 어느 문장이 이유인지 모른다."""
    s, _ = missed({**MISSED_ANSWER, "cause": "예산 목표가 줄었습니다."})
    s.run(FIRST, "analyze")
    s.run(FIRST, text="여러 사정이 있었습니다. 담당자도 바뀌었습니다.")
    turn = s.r.entries[FIRST].turns[-1]
    assert work(s, FIRST).cause == "" and (turn.action, turn.gap) == ("ASK", "원인")
    assert "예산" not in written(s)


def test_reason_split_by_the_ai_is_written_once():
    """AI가 한 문장을 둘로 나눠 적어도 사용자의 문장은 한 번만 쓴다."""
    s, _ = missed({**MISSED_ANSWER, "cause": "홍보 목표가 늦었습니다. 홍보가 늦어 목표에 미치지 못했습니다."})
    s.run(FIRST, "analyze")
    s.run(FIRST, text="홍보가 늦었습니다. 담당자도 바뀌었습니다.")
    assert work(s, FIRST).cause == "홍보가 늦었습니다."


def test_one_line_is_not_an_answer():
    """묻기 전에 AI가 지어낸 이유는 줄이 하나뿐이어도 그 줄로 바꾸지 않는다."""
    s, _ = cards([TRAINING | {"guessed": True}], [["안내문을 새로 만듦"]], answer(item(1, GUIDE), cause="예산 목표가 줄었습니다."))
    s.run(FIRST, "analyze")
    assert work(s, FIRST).cause == ""


def test_reason_in_a_line_is_found():
    """묻기 전에 줄에서 읽은 원인도 사용자의 문장으로 쓴다. 이름만 같은 줄은 고르지 않는다."""
    lines = (*MISSED_LINES, "홍보 문자를 늦게 보냈음")
    first = {
        **MISSED_ANSWER, "items": [*MISSED_ANSWER["items"], item(3, "홍보 문자를 늦게 보냈습니다.")],
        "cause": "홍보 문제로 신입 교육 참여 목표에 이르지 못했습니다.",
    }  # fmt: skip
    s, _ = cards([TRAINING], [lines], first)
    s.run(FIRST, "analyze")
    assert work(s, FIRST).cause == "홍보 문자를 늦게 보냈습니다."


SECRETS = ("2시간", "대비", "미치지", "달성", "미달", "이룸", "삼십")


@pytest.mark.parametrize("purpose", ["분석", "답", "나누기", "다시 쓰기", "피드백", "수정", "종합"])
def test_goal_values_never_reach_the_ai(purpose):
    """이름에 값이 남은 목표다. 앱 문장, 목표 칸의 값, 판정이 보낸 글에 없다."""
    closing = CLOSING | {"name": "월 마감 처리 시간 2시간 이하"}
    lines = ["월 마감을 2.5시간에 끝냄", "전표 점검표를 새로 만듦"]
    first = {**CLOSED_ANSWER, "items": [*CLOSED_ANSWER["items"], item(2, "전표 점검표를 새로 만들었습니다.")],
             "competencies": [note("전표 점검표를 새로 만들었습니다.")]}  # fmt: skip
    good, bad = "전표 점검표를 만들었습니다.", "전표 점검표 7종을 만들었습니다."
    later = {
        "답": [{**first, "cause": "전표 입력이 늦었습니다."}],
        "나누기": [line_places((1, 1))],
        "다시 쓰기": [{"body": bad, "reason": ""}, {"body": good, "reason": ""}],
        "피드백": [{"body": "점검표의 쓰임을 더 적어 주세요."}],
        "수정": [{"body": good, "reason": ""}],
        "종합": [{"body": bad}, {"body": good}],
    }.get(purpose, [])
    s, sent = cards([closing], [lines], first, *later)
    finished(s, FIRST)
    assert "목표 2시간 이하 대비" in written(s)
    if purpose == "답":
        s.run(FIRST, text="전표 입력이 늦었습니다.")
    if purpose == "나누기":
        s.r.goals.append(Goal(text="월 마감 삼십 건", name="월 마감 삼십 건", target="30", unit="건"))
        s.run(FIRST, "sort", "전표를 정리함")
    if purpose == "피드백":
        s.run(FIRST, text="피드백해 주세요")
    if purpose in ("다시 쓰기", "수정"):
        s.run(FIRST, "revise", "짧게 써 주세요")
    if purpose == "종합":
        s.run(O, "overall")
    assert len(sent) == 1 + len(later)
    for payload, _ in sent:
        text = json.dumps(payload, ensure_ascii=False)
        assert not [secret for secret in SECRETS if secret in text]


# AI 수정


REASONS = {"cause": "홍보가 늦어 목표를 달성하지 못했습니다.", "response": "이에 문자를 다시 보냈습니다."}


def with_reasons(*later):
    told = " ".join(REASONS.values())
    s, sent = missed({**MISSED_ANSWER, **REASONS}, *later)
    s.run(FIRST, "analyze")
    s.run(FIRST, text=told)
    assert s.r.entries[FIRST].body == f"{MISSED} {GUIDE} {told}"
    return s, sent


@pytest.mark.parametrize("wrote, expected", [
    # 문장을 합쳤다
    ("새 안내문을 만들고 문자를 다시 보냈습니다.", f"{MISSED} {REASONS['cause']} 새 안내문을 만들고 문자를 다시 보냈습니다."),
    # 문장이 그대로 있다. AI가 쓴 목표 문장은 버린다
    ("새 안내문을 만들었습니다. 목표 인원이 모자랐습니다. 이에 문자를 한 번 더 보냈습니다.",
     f"{MISSED} 새 안내문을 만들었습니다. {REASONS['cause']} 이에 문자를 한 번 더 보냈습니다."),
    # 바로 뒤에 있던 문장이 없어졌다
    ("새 안내문을 만들었습니다.", f"{MISSED} 새 안내문을 만들었습니다. {REASONS['cause']}"),
])  # fmt: skip
def test_revision_keeps_goal_sentences_in_place(wrote, expected):
    s, sent = with_reasons({"body": wrote, "reason": "표현을 줄였습니다. 목표를 분명히 했습니다."})
    s.run(FIRST, "revise", "짧게 써 주세요")
    e = s.r.entries[FIRST]
    assert sent[-1][0]["draft"] == f"{GUIDE} {REASONS['response']}" and "목표" not in str(sent[-1][0])
    assert e.proposal == expected and e.feedback.suggestion == f"표현을 줄였습니다. {KEPT}"
    s.run(FIRST, "apply")
    s.run(FIRST, "accept")
    assert s.r.entries[FIRST].status == "CONFIRMED"


def test_revision_without_goal_sentences_has_no_note():
    s, _ = cards([QUALITY], [["안내문을 새로 만듦"]], answer(item(1, GUIDE)), {"body": "새 안내문을 만들었습니다.", "reason": "표현을 줄였습니다."})
    s.run(FIRST, "analyze")
    s.run(FIRST, "revise", "짧게 써 주세요")
    assert s.r.entries[FIRST].feedback.suggestion == "표현을 줄였습니다."

    # 앱 문장만 빼 두었을 때도 알릴 것이 없다
    s, _ = missed({"body": "새 안내문을 만들었습니다.", "reason": "표현을 줄였습니다."})
    s.run(FIRST, "analyze")
    s.run(FIRST, "revise", "짧게 써 주세요")
    e = s.r.entries[FIRST]
    assert (e.proposal, e.feedback.suggestion) == (f"{MISSED} 새 안내문을 만들었습니다.", "표현을 줄였습니다.")


def test_revision_that_only_talks_about_the_goal_changes_nothing():
    s, _ = missed({"body": "목표를 달성했습니다.", "reason": ""})
    s.run(FIRST, "analyze")
    s.run(FIRST, "revise", "다듬어 주세요")
    assert s.r.entries[FIRST].proposal == "" and "바꿀 내용을 찾지 못했습니다" in s.notice


def test_revision_without_other_sentences_is_not_sent():
    s, sent = cards([TRAINING], [[MISSED_LINES[0]]], {**MISSED_ANSWER, "items": MISSED_ANSWER["items"][:1], "competencies": []})
    s.run(FIRST, "analyze")
    assert s.r.entries[FIRST].body == MISSED
    s.run(FIRST, "revise", "짧게 써 주세요")
    assert len(sent) == 1 and s.r.entries[FIRST].proposal == "" and "고칠 문장이 없습니다" in s.notice


# 종합


def overall(goals, lines, answers, keys, body=GUIDE):
    s, sent = cards(goals, lines, *answers, {"body": body})
    for key in s.r.slots:
        s.run(key, "analyze")
    for key in keys:
        s.run(key, "accept")
    s.run(SHARING, "link", source=keys[0])
    s.run(SHARING, "accept")
    s.run(O, "overall")
    return s, sent


CLOSED_LINES = ["월 마감을 2.5시간에 끝냄"]
COST_LINES = ["비용을 25% 절감함"]


@pytest.mark.parametrize("goals, keys, expected", [
    ([(TRAINING, REACHED_LINES, REACHED_ANSWER), (COST, COST_LINES, COST_ANSWER), (CLOSING, CLOSED_LINES, CLOSED_ANSWER)],
     (FIRST, SECOND, THIRD),
     "수치 목표 3건 가운데 2건을 달성했습니다(신입 교육 참여 43명, 비용 25% 절감). 1건은 이루지 못했습니다(월 마감 처리 시간 2.5시간)."),
    ([(TRAINING, REACHED_LINES, REACHED_ANSWER), (COST | {"name": "비용 20% 절감"}, COST_LINES, COST_ANSWER)], (FIRST, SECOND),
     "수치 목표 2건을 모두 달성했습니다(신입 교육 참여 43명, 비용 25% 절감)."),
    ([(TRAINING, MISSED_LINES, MISSED_ANSWER), (CLOSING, CLOSED_LINES, CLOSED_ANSWER)], (FIRST, SECOND),
     "수치 목표 2건을 이루지 못했습니다(신입 교육 참여 28명, 월 마감 처리 시간 2.5시간)."),
    # 확정하지 않은 목표가 남았다
    ([(TRAINING, REACHED_LINES, REACHED_ANSWER), (COST, COST_LINES, COST_ANSWER), (CLOSING, CLOSED_LINES, CLOSED_ANSWER)],
     (FIRST, SECOND), "수치 목표 2건을 달성했습니다(신입 교육 참여 43명, 비용 25% 절감)."),
    # 확정했지만 판정하지 않은 목표가 있다
    ([(TRAINING, REACHED_LINES, REACHED_ANSWER), (COST, COST_LINES, COST_ANSWER),
      (CLOSING | {"guessed": True}, CLOSED_LINES, CLOSED_ANSWER)],
     (FIRST, SECOND, THIRD), "수치 목표 2건을 달성했습니다(신입 교육 참여 43명, 비용 25% 절감)."),
    # 수치 없는 목표는 세지 않는다
    ([(TRAINING, REACHED_LINES, REACHED_ANSWER), (QUALITY, ["안내 자료를 고침"], answer(item(1, "안내 자료를 고쳤습니다.")))],
     (FIRST, SECOND), "수치 목표 1건을 달성했습니다(신입 교육 참여 43명)."),
    ([(QUALITY, ["안내문을 새로 만듦"], answer(item(1, GUIDE), competencies=[note(GUIDE)]))], (FIRST,), ""),
])  # fmt: skip
def test_overall_starts_with_the_goal_results(goals, keys, expected):
    s, _ = overall(*map(list, zip(*goals, strict=True)), keys)
    assert s.r.entries[O].body == f"{expected} {GUIDE}".strip()


def test_overall_request_has_no_app_sentence():
    """주요 실적이 따로 있는 카드는 앱 문장이 주요 실적과 본문에 모두 있다. 둘 다 보내지 않는다."""
    closed = {**CLOSED_ANSWER, "items": [*CLOSED_ANSWER["items"], item(2, achievement="전표 7종을 정리했습니다.")]}
    s, sent = overall([TRAINING, CLOSING], [REACHED_LINES, [*CLOSED_LINES, "전표 7종을 정리함"]],
                      [REACHED_ANSWER, closed], [FIRST, SECOND])  # fmt: skip
    assert "대비 실적은" in s.r.entries[SECOND].achievement and "대비 실적은" in s.r.entries[SECOND].body
    assert "대비" not in str(sent[-1][0]) and "전표 7종" in str(sent[-1][0])
    # 목표 이야기는 앱이 쓴다고 알린다
    assert "앱이 쓴다" in sent[-1][1]


@pytest.mark.parametrize("stage", STAGES)
def test_overall_can_be_confirmed_edited_and_revised(stage):
    s, sent = live(REACHED_ANSWER, CLOSED_ANSWER, {"body": GUIDE}, {"body": "새 안내문을 만들었습니다.", "reason": "표현을 줄였습니다."})
    if stage != SELF_STAGE:
        s.run(FIRST, "role", LEAD_ROLE)
        s.run(FIRST, "stage", stage)
    placed(s, [TRAINING, CLOSING], [REACHED_LINES, CLOSED_LINES])
    finished(s, FIRST, SECOND)
    s.run(O, "overall")
    result = (
        "수치 목표 2건 가운데 1건을 달성했습니다(신입 교육 참여 43명)."
        " 1건은 이루지 못했습니다(월 마감 처리 시간 2.5시간)."
    )
    assert s.r.entries[O].body == f"{result} {GUIDE}"
    s.run(O, "edit", f"{result} {GUIDE} 신입 교육에 43명이 참여했습니다.")
    s.run(O, "revise", "짧게 써 주세요")
    assert sent[-1][0]["draft"] == f"{GUIDE} 신입 교육에 43명이 참여했습니다."
    assert "수치 목표" not in str(sent[-1][0]) and "이루지" not in str(sent[-1][0])
    assert s.r.entries[O].proposal == f"{result} 새 안내문을 만들었습니다."
    s.run(O, "apply")
    s.run(O, "accept")
    assert s.r.entries[O].status == "CONFIRMED"


def test_empty_overall_answer_leaves_the_goal_results():
    result = "수치 목표 1건을 이루지 못했습니다(신입 교육 참여 28명)."
    s, _ = overall([TRAINING], [MISSED_LINES], [MISSED_ANSWER], [FIRST], body="주요 목표를 달성했습니다.")
    assert s.r.entries[O].body == result
    s.run(O, "accept")

    # 확정한 글이 앱 문장뿐이면 보낼 글이 없다
    s, sent = missed()
    finished(s, FIRST)
    for key in (FIRST, SHARING):
        s.run(key, "edit", MISSED)
        s.run(key, "accept")
    s.r.entries[FIRST].achievement = MISSED
    s.run(O, "overall")
    assert len(sent) == 1 and s.r.entries[O].body == result


def test_empty_overall_answer_without_results_is_told():
    with pytest.raises(ValueError, match="종합 글을 만들지 못했습니다"):
        overall([QUALITY], [["안내문을 새로 만듦"]], [answer(item(1, GUIDE), competencies=[note(GUIDE)])], [FIRST],
                body="목표를 달성했습니다.")  # fmt: skip


def test_overall_keeps_a_goal_sentence_the_user_confirmed():
    """'영업 목표 관리 대장'은 종합에 보내고, 똑같이 돌아온 문장만 둔다."""
    line, said = "영업 목표 관리 대장을 정비함", "영업 목표 관리 대장을 정비했습니다."
    s, sent = overall([QUALITY], [[line]], [answer(item(1, said), competencies=[note(said)])], [FIRST],
                      body=f"{said} 영업 목표 관리에 힘썼습니다.")  # fmt: skip
    assert said in str(sent[-1][0]) and s.r.entries[O].body == said


def test_overall_keeps_a_goal_sentence_of_a_competency():
    """역량 문안에만 있는 문장도 사용자가 확정한 글이다."""
    said = "영업 목표 관리 대장을 정비했습니다."
    first = answer(item(1, GUIDE), item(2, said), competencies=[note(said)])
    s, _ = cards([QUALITY], [["안내문을 새로 만듦", "영업 목표 관리 대장을 정비함"]], first, {"body": said})
    s.run(FIRST, "analyze")
    s.run(FIRST, "edit", GUIDE)
    s.run(FIRST, "accept")
    s.run(SHARING, "link", source=FIRST)
    s.run(SHARING, "accept")
    s.r.entries[FIRST].achievement = ""
    s.run(O, "overall")
    assert s.r.entries[O].body == said


def test_overall_follows_a_renamed_goal():
    """이름만 고치거나 목표를 더해도 종합의 앱 문장이 맞고 확정된다. AI는 다시 부르지 않는다."""
    s, sent = overall([TRAINING, COST], [REACHED_LINES, COST_LINES], [REACHED_ANSWER, COST_ANSWER], [FIRST, SECOND])
    goals = [s.r.goals[0].model_copy(update={"name": "신규 입사자 교육"}), s.r.goals[1]]
    s.run(FIRST, "goals", goals=goals)
    assert s.r.entries[O].body == f"수치 목표 2건을 모두 달성했습니다(신규 입사자 교육 43명, 비용 25% 절감). {GUIDE}"
    s.run(FIRST, "goals", goals=[*goals, Goal(**CLOSING)])
    assert s.r.entries[O].body == f"수치 목표 2건을 달성했습니다(신규 입사자 교육 43명, 비용 25% 절감). {GUIDE}"
    s.run(O, "accept")
    assert s.r.entries[O].status == "CONFIRMED" and len(sent) == 3


def test_overall_proposal_follows_a_renamed_goal():
    s, _ = cards([TRAINING], [REACHED_LINES], REACHED_ANSWER, {"body": GUIDE},
                 {"body": "새 안내문을 만들었습니다.", "reason": "표현을 줄였습니다."})  # fmt: skip
    finished(s, FIRST)
    s.run(O, "overall")
    s.run(O, "revise", "짧게 써 주세요")
    s.run(FIRST, "goals", goals=[s.r.goals[0].model_copy(update={"name": "신규 입사자 교육"})])
    result = "수치 목표 1건을 달성했습니다(신규 입사자 교육 43명)."
    e = s.r.entries[O]
    assert (e.body, e.proposal) == (f"{result} {GUIDE}", f"{result} 새 안내문을 만들었습니다.")
    s.run(O, "apply")
    s.run(O, "accept")
    assert s.r.entries[O].status == "CONFIRMED"


@pytest.mark.parametrize("stage", STAGES)
def test_mock_overall_starts_with_the_goal_results(stage):
    s = ReviewService()
    if stage != SELF_STAGE:
        s.run(FIRST, "role", LEAD_ROLE)
        s.run(FIRST, "stage", stage)
    placed(s, [TRAINING], [("신입 교육에 43명이 참여함", "피평가자가 전표를 분류하고 담당자에게 공유함" if s.downward else "제가 전표를 분류하고 담당자에게 공유함")])
    s.run(FIRST, "analyze")
    s.run(FIRST, "accept")
    [name, *_] = [row["competency"] for row in s.competency_recommendations()["items"] if row["status"] != "none"]
    s.run(name, "link", source=FIRST)
    s.run(name, "accept")
    s.run(O, "overall")
    body = s.r.entries[O].body
    assert body.startswith("수치 목표 1건을 달성했습니다(신입 교육 참여 43명).") and body.count("목표") == 1
    s.run(O, "accept")


# 사용자의 글


@pytest.mark.parametrize("text", [
    "홍보가 늦어 목표 달성에 이르지 못했습니다.", "목표 달성을 위하여 안내문을 3회 보냄", "팀 목표 달성에 도움이 됐습니다.", "목표를 80%만 달성했음",
    "목표의 70%를 달성함",
])  # fmt: skip
@pytest.mark.parametrize("where", ["한 일", "답", "기여"])
@pytest.mark.parametrize("mock", [True, False])
def test_users_words_stay(text, where, mock):
    said = polite_sentence(text)
    lines = (MISSED_LINES[0], text) if where == "한 일" else MISSED_LINES
    first = {**MISSED_ANSWER, "items": [MISSED_ANSWER["items"][0], item(2, said if where == "한 일" else GUIDE)]}
    s = ReviewService() if mock else live(first, {**first, "cause": said})[0]
    placed(s, [TRAINING], [lines])
    s.run(FIRST, "analyze")
    if where == "답":
        s.run(FIRST, text=text)
    if where == "기여":
        s.run(FIRST, "contribution", text)
    missing = [line["quote"] for line in shown_card(s)["lines"] if line["status"] == "missing"]
    # Mock은 답을 원인, 대응, 계획으로 나눠 끝맺음을 바꿀 수 있다
    assert said in written(s) or text in missing or (mock and where == "답" and "목표" in work(s, FIRST).facts)
    assert MISSED in written(s) and CLAIMED not in shown_card(s)["notes"]
    s.run(FIRST, "accept")


@pytest.mark.parametrize("where", ["한 일", "답", "기여"])
@pytest.mark.parametrize("mock", [True, False])
def test_clear_claim_is_dropped_and_told(where, mock):
    text, said = "목표를 달성함", "목표를 달성했습니다."

    def write(goal, first):
        lines = (first["items"][0]["achievement"].replace("했습니다.", "함") or "안내 자료를 정비함", *([text] if where == "한 일" else []))
        first = {**first, "items": [*first["items"], *([item(2, said)] if where == "한 일" else [])]}
        s = ReviewService() if mock else live(first, {**first, "cause": said})[0]
        placed(s, [goal], [lines])
        s.run(FIRST, "analyze")
        if where == "답":
            s.run(FIRST, text=text)
        if where == "기여":
            s.run(FIRST, "contribution", text)
        return s

    one = {**MISSED_ANSWER, "items": MISSED_ANSWER["items"][:1], "competencies": []}
    s = write(TRAINING, one)
    assert said not in sentences(written(s)) and MISSED in written(s)
    assert shown_card(s)["notes"] == [CLAIMED]
    if where == "한 일":
        assert [line["status"] for line in shown_card(s)["lines"]] == ["included", "missing"]
    # 확인을 기다리는 동안에도 빼고 알린다
    edited_goal(s, guessed=True)
    assert said not in sentences(written(s))
    assert shown_card(s)["notes"] == ["'목표 달성'이라고 적으신 말은 목표와 실적을 확인할 때까지 초안에서 뺍니다."]
    # 이룬 것으로 바뀌면 사용자의 말을 다시 쓴다
    edited_goal(s, guessed=False, target="20")
    assert shown_card(s)["notes"] == [] and "목표를 달성했습니다." in written(s)

    if where != "답":
        # 수치 없는 목표는 사용자의 말을 그대로 쓴다
        s = write(QUALITY, answer(item(1, "안내 자료를 정비했습니다.")))
        assert said in sentences(written(s)) and shown_card(s)["notes"] == []


PLACED = "고친 글에 목표 이야기가 있습니다. "


@pytest.mark.parametrize("state, text, result", [
    ("미달", "목표를 달성했습니다.", "목표를 이뤘는지 확인되지 않았습니다"), ("미달", "교육에 40명이 참여했습니다.", "앞에 '목표'를 적어 주세요"),
    ("확인 전", "목표를 달성했습니다.", "목표를 이뤘는지 확인되지 않았습니다"),
    ("미달", "목표를 지켰습니다.", f"{PLACED}수치로는 미달입니다. 맞는지 확인해 주세요."),
    ("이룸", "목표에 미치지 못했습니다.", f"{PLACED}수치로는 이룸입니다. 맞는지 확인해 주세요."),
    ("이룸", "목표를 달성했습니다.", f"{PLACED}수치로는 이룸입니다. 맞는지 확인해 주세요."),
    ("미달", "목표 기준 40명이 참여했습니다.", f"{PLACED}수치로는 미달입니다. 맞는지 확인해 주세요."),
    ("확인 전", "목표에 미치지 못했습니다.", f"{PLACED}맞는지 확인해 주세요."),
    ("미달", "40명을 계획했으나 28명이 참여했습니다.", ""), ("미달", "당초 40명을 계획했으나 28명이 참여했습니다.", ""),
    ("이룸", "40명을 넘는 43명이 참여했습니다.", ""), ("같음", "교육에 40명이 참여했습니다.", ""),
])  # fmt: skip
@pytest.mark.parametrize("where", ["성과", "역량"])
def test_hand_edit(state, text, result, where):
    number = {"이룸": "43", "같음": "40"}.get(state, "28")
    line = f"신입 교육에 {number}명이 참여함"
    first = answer(
        item(1, achievement=line.replace("함", "했습니다.")), item(2, GUIDE),
        actuals=[actual(1, number, "명", f"{number}명")], competencies=[note(GUIDE)],
    )  # fmt: skip
    s, _ = cards([TRAINING | {"guessed": state == "확인 전"}], [(line, "안내문을 새로 만듦")], first)
    s.run(FIRST, "analyze")
    if state == "같음":
        s.run(FIRST, "actual", "40")
    s.run(FIRST, "accept")
    s.run(SHARING, "link", source=FIRST)
    key = FIRST if where == "성과" else SHARING
    body = f"{s.r.entries[key].body} {text}"
    if result and PLACED not in result:
        with pytest.raises(ValueError, match=result):
            s.run(key, "edit", body)
        return
    s.run(key, "edit", body)
    assert s.r.entries[key].body == body and s.notice == result
    # 받아들인 문장은 다음에 고칠 때 다시 알리지 않는다
    s.run(key, "edit", body.replace(GUIDE, f"제가 {GUIDE}"))
    assert s.notice == ""
    s.run(key, "accept")
    assert s.r.entries[key].status == "CONFIRMED"


def test_accepted_claim_is_blocked_after_the_goal_changes():
    """이룬 카드에 직접 적은 '목표를 달성했습니다'는 이룬 것이 아니게 되면 확정할 수 없다. 글은 지우지 않는다."""
    s, _ = cards([TRAINING], [REACHED_LINES], REACHED_ANSWER)
    s.run(FIRST, "analyze")
    s.run(FIRST, "accept")
    s.run(SHARING, "link", source=FIRST)
    s.run(SHARING, "edit", f"{GUIDE} 목표를 달성했습니다.")
    s.run(SHARING, "accept")
    edited_goal(s, guessed=True)
    e = s.r.entries[SHARING]
    assert (e.body, e.proposal, e.status) == (f"{GUIDE} 목표를 달성했습니다.", "", "NEEDS_REVIEW")
    with pytest.raises(ValueError, match="목표를 이뤘는지 확인되지 않았습니다"):
        s.run(SHARING, "accept")
    # 미달로 뒤집히면 그 문장을 뺀 글을 제안한다
    edited_goal(s, guessed=False)
    edited_goal(s, target="50")
    e = s.r.entries[SHARING]
    assert (e.body, e.proposal) == (f"{GUIDE} 목표를 달성했습니다.", GUIDE)


def test_mixed_overall_edit_is_told_not_blocked():
    """이룬 목표와 이루지 못한 목표가 섞이면 누구의 말인지 가리지 않고 알린다."""
    s, _ = overall([TRAINING, CLOSING], [REACHED_LINES, CLOSED_LINES], [REACHED_ANSWER, CLOSED_ANSWER], [FIRST, SECOND])
    body = s.r.entries[O].body
    s.run(O, "edit", f"{body} 주요 목표를 달성했습니다.")
    assert s.notice == f"{PLACED}수치로는 이룸 1건, 미달 1건입니다. 맞는지 확인해 주세요."
    s.run(O, "accept")

    s, _ = overall([TRAINING, CLOSING], [MISSED_LINES, CLOSED_LINES], [MISSED_ANSWER, CLOSED_ANSWER], [FIRST, SECOND])
    body = s.r.entries[O].body
    # 방향이 달라 이뤘다는 말인지 분명하지 않으면 막지 않는다
    s.run(O, "edit", f"{body} 월 마감은 목표 시간을 넘겼습니다.")
    assert "수치로는 미달입니다" in s.notice
    with pytest.raises(ValueError, match="목표를 이뤘는지 확인되지 않았습니다"):
        s.run(O, "edit", f"{body} 주요 목표를 달성했습니다.")


@pytest.mark.parametrize("mock", [True, False])
def test_old_goal_sentence_is_dropped_and_told(mock):
    old = "목표 40명 대비 실적 28명으로 미달했습니다"
    more = "목표 40명 대비 28명으로 미달해 홍보 문자를 다시 보냄"
    note40 = "메모에는 목표가 40명으로 적혀 있습니다"
    for line, told in ((old, f"{note40}. 초안에는 고친 목표만 썼습니다"), (more, note40)):
        first = answer(
            item(1, achievement=polite_sentence(line)), item(2, GUIDE), actuals=[actual(1, "28", "명", "28명")],
        )  # fmt: skip
        s = ReviewService() if mock else live(first)[0]
        placed(s, [TRAINING], [(line, "안내문을 새로 만듦")])
        s.run(FIRST, "analyze")
        if judged(s)[0] != "28":
            s.run(FIRST, "actual", "28")
        edited_goal(s, target="50")
        assert "목표 50명 이상 대비 실적은 28명" in written(s)
        assert ("40명" in written(s)) is (line == more)
        assert shown_card(s)["notes"] == [told]
        assert line_views(s) == [("included", [])] * 2 and s.missing_items(FIRST) == []


# 읽기와 확인


@pytest.mark.parametrize("line", ["정원 40명 규모의 강의실을 예약함", "40명 모집을 목표로 안내문을 발송함", "신입 교육에 40명이 참여함"])
@pytest.mark.parametrize("mock", [True, False])
def test_actual_equal_to_the_target_is_asked(line, mock):
    s = ReviewService() if mock else live(answer(item(1, polite_sentence(line)), actuals=[actual(1, "40", "명", "40명")]))[0]
    placed(s, [TRAINING], [[line]])
    s.run(FIRST, "analyze")
    assert shown_card(s)["actual_guessed"] and judged(s)[:2] == ("40", "") and "대비" not in written(s)
    s.run(FIRST, "accept")
    s.run(FIRST, "actual", "40")
    assert judged(s)[:2] == ("40", "이룸") and s.r.entries[FIRST].status == "NEEDS_REVIEW"


def test_goal_changed_to_the_actual_is_asked():
    s, _ = missed()
    s.run(FIRST, "analyze")
    edited_goal(s, target="28")
    assert shown_card(s)["actual_guessed"] and judged(s)[1] == ""


@pytest.mark.parametrize("of", ["목표나 계획", "대상이나 정원", "다른 기간", "다른 사람이나 팀"])
def test_actual_of_something_else_is_asked(of):
    line = "안내 메일을 52명에게 보냄"
    other = actual(1, "52", "명", "52명", of=of)
    s, _ = cards([TRAINING], [[line]], answer(item(1, "안내 메일을 52명에게 보냈습니다."), actuals=[other]))
    s.run(FIRST, "analyze")
    assert shown_card(s)["actual_guessed"] and judged(s)[:2] == ("52", "")

    # 이룬 값이 있으면 그것만 쓰고 묻지 않는다
    items = [item(1, "안내 메일을 52명에게 보냈습니다."), item(2, achievement="신입 교육에 28명이 참여했습니다.")]
    s, _ = cards([TRAINING], [[line, MISSED_LINES[0]]], answer(*items, actuals=[other, actual(2, "28", "명", "28명")]))
    s.run(FIRST, "analyze")
    assert not shown_card(s)["actual_guessed"] and judged(s)[:2] == ("28", "미달") and shown_card(s)["choices"] == []


@pytest.mark.parametrize("stage", STAGES)
def test_result_of_another_team_is_asked(stage):
    """다른 팀이 이룬 수로 이룸이라고 판정하지 않는다."""
    contracts = {"text": "신규 계약 30건 이상", "name": "신규 계약", "target": "30", "unit": "건"}
    s, sent = staged(stage, False, answer(
        item(1, team_action="다른 팀이 31건을 계약했습니다."), item(2, GUIDE), actuals=[actual(1, "31", "건", "31건", of="다른 사람이나 팀")],
    ))  # fmt: skip
    placed(s, [contracts], [("다른 팀이 31건을 계약함", "안내문을 새로 만듦")])
    s.run(FIRST, "analyze")
    assert shown_card(s)["actual_guessed"] and judged(s)[:2] == ("31", "")
    assert results_in(written(s)) == []
    # 고를 말과 그 뜻을 함께 보낸다
    assert "'다른 사람이나 팀'" in sent[0][1]


def test_unfinished_line_is_asked():
    line = "현재까지 43명이 참여했고 계속 모집 중"
    s, _ = cards([TRAINING], [[line, REACHED_LINES[1]]], answer(
        item(1, achievement="현재까지 43명이 참여했습니다.", unfinished=True), item(2, GUIDE), actuals=[actual(1, "43", "명", "43명")],
    ))  # fmt: skip
    s.run(FIRST, "analyze")
    assert shown_card(s)["actual_guessed"] and judged(s)[:2] == ("43", "")


@pytest.mark.parametrize("mock", [True, False])
def test_actual_with_a_direction_word_is_asked(mock):
    line = "신입 교육에 43명 미만이 참여함"
    s = ReviewService() if mock else live(answer(item(1, polite_sentence(line)), actuals=[actual(1, "43", "명", "43명")]))[0]
    placed(s, [TRAINING], [[line]])
    s.run(FIRST, "analyze")
    assert shown_card(s)["actual_guessed"] and judged(s)[:2] == ("43", "")


def test_turned_direction_is_asked():
    for line in ("월 마감 2시간 초과하지 않기", "예산 1억원 초과 금지", "오류 5건 이상 나오지 않게 하기", "지연 2건 이상 없애기"):
        assert read_goal(line).guessed, line
    for line in ("신입 교육 참여 40명 이상, 연말까지", "월 마감 2시간 이내(월말 기준)", "오류 2건 이하, 누락 없이 처리", "응답 24시간 이내, 주말 제외"):
        assert not read_goal(line).guessed, line


# 목표를 고쳤을 때


@pytest.mark.parametrize("how", ["AI 수정", "직접 고치기"])
def test_confirming_keeps_an_applied_revision(how):
    mine = "새 안내문을 제가 만들었습니다."
    s, sent = cards([TRAINING | {"guessed": True}], [REACHED_LINES], REACHED_ANSWER, {"body": mine, "reason": ""})
    s.run(FIRST, "analyze")
    if how == "AI 수정":
        s.run(FIRST, "revise", "다듬어 주세요")
        s.run(FIRST, "apply")
    else:
        s.run(FIRST, "edit", mine)
    s.run(FIRST, "accept")
    calls = len(sent)

    def body():
        e = s.r.entries[FIRST]
        return e.body, e.proposal

    edited_goal(s, guessed=False)
    assert body() == (f"{REACHED} {mine}", "") and s.r.entries[FIRST].status == "NEEDS_REVIEW"
    s.run(FIRST, "accept")
    # 판정이 같으면 앱 문장만 바뀐다
    edited_goal(s, target="42")
    second = REACHED.replace("40명", "42명")
    assert body() == (f"{second} {mine}", "")
    # 뒤집히면 앞뒤를 보여 주고 고르게 한다
    edited_goal(s, target="50")
    third = "목표 50명 이상 대비 실적은 43명으로 목표에 미치지 못했습니다."
    assert body() == (f"{second} {mine}", f"{third} {mine}")
    with pytest.raises(ValueError, match="수정 제안을 먼저 검토"):
        s.run(FIRST, "accept")
    s.run(FIRST, "apply")
    s.run(FIRST, "accept")
    # 다시 확인을 기다리면 앱 문장이 빠진다
    edited_goal(s, guessed=True)
    assert body() == (mine, "") and len(sent) == calls


def test_draft_that_was_not_revised_is_written_again():
    """고치지 않은 초안은 지금처럼 새 판정으로 다시 만든다. 제안으로 묻지 않는다."""
    s, _ = cards([TRAINING], [REACHED_LINES], {**REACHED_ANSWER, "cause": "홍보가 늦었습니다."})
    s.run(FIRST, "analyze")
    edited_goal(s, target="50")
    e = s.r.entries[FIRST]
    third = "목표 50명 이상 대비 실적은 43명으로 목표에 미치지 못했습니다."
    assert e.body == f"{third} {GUIDE} 홍보가 늦었습니다." and e.proposal == ""


def test_flipped_edit_does_not_carry_a_false_claim():
    """이룬 카드에 직접 적은 달성 문장은 미달이 된 제안에 넣지 않는다."""
    s, _ = cards([TRAINING], [REACHED_LINES], REACHED_ANSWER)
    s.run(FIRST, "analyze")
    s.run(FIRST, "edit", f"{REACHED} {GUIDE} 목표를 달성했습니다.")
    edited_goal(s, target="50")
    e = s.r.entries[FIRST]
    assert "목표를 달성했습니다." in sentences(e.body) and "목표를 달성했습니다." not in sentences(e.proposal)
    assert e.proposal.endswith(GUIDE)
    # 아직 미달인 채로 목표를 또 고쳐도 되살아나지 않는다
    edited_goal(s, target="60")
    assert "목표를 달성했습니다." not in sentences(s.r.entries[FIRST].proposal)
    edited_goal(s, target="40")
    e = s.r.entries[FIRST]
    assert (e.body, e.proposal) == (f"{REACHED} {GUIDE} 목표를 달성했습니다.", "")


def test_goal_changed_again_before_choosing():
    """바뀐 글을 고르기 전에 목표를 또 고쳐도 앱 문장은 하나이고, 되돌리면 고를 것도 없다."""
    s, _ = cards([TRAINING], [REACHED_LINES], REACHED_ANSWER)
    s.run(FIRST, "analyze")
    by_hand = f"{REACHED} {GUIDE} 제가 직접 썼습니다."
    s.run(FIRST, "edit", by_hand)
    for target in ("50", "60"):
        edited_goal(s, target=target)
        e = s.r.entries[FIRST]
        missed_text = f"목표 {target}명 이상 대비 실적은 43명으로 목표에 미치지 못했습니다."
        assert (e.body, e.proposal) == (by_hand, f"{missed_text} {GUIDE} 제가 직접 썼습니다.")
    edited_goal(s, target="40")
    e = s.r.entries[FIRST]
    assert (e.body, e.proposal) == (by_hand, "")
    s.run(FIRST, "accept")


def test_goal_changed_while_the_card_waits():
    """줄을 더해 다시 분석해야 하는 카드도 직접 고친 글과 역량 문안이 남고 앱 문장만 바뀐다."""
    s, _ = cards([TRAINING], [REACHED_LINES], REACHED_ANSWER)
    finished(s, FIRST)
    s.run(FIRST, "edit", f"{REACHED} {GUIDE}")
    line = WorkLine(text="강의 자료를 고침", place=s.r.goals[0].id)
    s.run(FIRST, "lines", lines=[*s.r.lines, line])
    assert s.pending_analysis() == [FIRST] and s.r.entries[SHARING].body
    edited_goal(s, target="30")
    assert s.r.entries[FIRST].body == f"목표 30명 이상 대비 실적은 43명으로 목표를 달성했습니다. {GUIDE}"
    assert s.r.entries[SHARING].body == GUIDE



def test_revision_does_not_bring_back_a_deleted_app_sentence():
    s, _ = cards([TRAINING], [REACHED_LINES], REACHED_ANSWER, {"body": "새 안내문을 만들었습니다.", "reason": ""})
    s.run(FIRST, "analyze")
    s.run(FIRST, "edit", GUIDE)
    s.run(FIRST, "revise", "짧게 써 주세요")
    assert s.r.entries[FIRST].proposal == "새 안내문을 만들었습니다."


# 다시 분석한 뒤의 직접 고친 글


both = pytest.mark.parametrize("mock", [True, False])
stages = pytest.mark.parametrize("stage", STAGES)
CHECKED = "점검표를 만들었습니다."
FULL = "목표 40명 이상 대비 실적은 40명으로 목표를 달성했습니다."


def results_in(text):
    return [s for s in sentences(text) if "대비 실적은" in s]


def with_line(s, text):
    s.run(FIRST, "lines", lines=[*s.r.lines, WorkLine(text=text, place=s.r.goals[0].id)])


@both
@stages
def test_proposal_survives_confirming_the_actual(stage, mock):
    """직접 고친 뒤 더한 줄은 제안에만 있다. 실적을 확인해도 제안이 남고 앱 문장은 하나씩이다."""
    line = item(1, achievement="신입 교육에 40명이 참여했습니다.")
    read = {"actuals": [actual(1, "40", "명", "40명")]}
    s, _ = staged(stage, mock, answer(line, item(2, GUIDE), **read), answer(line, item(2, GUIDE), item(3, CHECKED), **read))
    placed(s, [TRAINING], [("신입 교육에 40명이 참여함", "안내문을 새로 만듦")])
    s.run(FIRST, "analyze")
    mine = f"{s.r.entries[FIRST].body} 자료를 정리했습니다."
    s.run(FIRST, "edit", mine)
    with_line(s, "점검표를 만듦")
    s.run(FIRST, "analyze")
    assert CHECKED in s.r.entries[FIRST].proposal and judged(s)[1] == ""

    s.run(FIRST, "actual", "40")
    e = s.r.entries[FIRST]
    assert e.body.startswith(f"{FULL} ") and e.body.endswith("자료를 정리했습니다.") and CHECKED not in e.body
    assert e.proposal.startswith(f"{FULL} ") and e.proposal.endswith(CHECKED)
    assert results_in(e.body) == results_in(e.proposal) == [FULL]
    with pytest.raises(ValueError, match="수정 제안을 먼저 검토"):
        s.run(FIRST, "accept")
    s.run(FIRST, "apply")
    s.run(FIRST, "accept")
    assert s.r.entries[FIRST].status == "CONFIRMED" and CHECKED in s.r.entries[FIRST].body


@both
@stages
@pytest.mark.parametrize("how", ["합계", "고친 줄"])
@pytest.mark.parametrize("then", ["keep", "apply"])
def test_old_app_sentence_gives_way_to_the_new_one(then, how, stage, mock):
    more = item(3, achievement="추가 교육에 12명이 참여했습니다.")
    second = {
        "합계": {**MISSED_ANSWER, "items": [*MISSED_ANSWER["items"], more],
               "actuals": [actual(1, "28", "명", "28명"), actual(3, "12", "명", "12명")]},
        "고친 줄": {**MISSED_ANSWER, "items": [item(1, achievement="신입 교육에 40명이 참여했습니다."), item(2, GUIDE)],
                 "actuals": [actual(1, "40", "명", "40명")]},
    }[how]  # fmt: skip
    s, _ = staged(stage, mock, MISSED_ANSWER, second)
    placed(s, [TRAINING], [MISSED_LINES])
    s.run(FIRST, "analyze")
    s.run(FIRST, "edit", f"{s.r.entries[FIRST].body} 자료를 정리했습니다.")
    if how == "합계":
        with_line(s, "추가 교육에 12명이 참여함")
    else:
        lines = [WorkLine(**line.model_dump()) for line in s.r.lines]
        lines[0].text = "신입 교육에 40명이 참여함"
        s.run(FIRST, "lines", lines=lines)
    s.run(FIRST, "analyze")
    s.run(FIRST, "actual", "40")
    e = s.r.entries[FIRST]
    assert results_in(e.body) == results_in(e.proposal) == [FULL]
    assert "자료를 정리했습니다." in e.body and "자료를 정리했습니다." not in e.proposal
    s.run(FIRST, then)
    s.run(FIRST, "accept")
    assert s.r.entries[FIRST].status == "CONFIRMED" and results_in(written(s)) == [FULL, FULL]


@both
def test_waiting_draft_survives_another_change(mock):
    """다시 분석한 제안을 고르기 전에 목표를 또 고쳐도 제안에만 있는 줄이 사라지지 않는다."""
    more = {**REACHED_ANSWER, "items": [*REACHED_ANSWER["items"], item(3, CHECKED)]}
    s, _ = staged(SELF_STAGE, mock, REACHED_ANSWER, more)
    placed(s, [TRAINING], [REACHED_LINES])
    s.run(FIRST, "analyze")
    s.run(FIRST, "edit", f"{s.r.entries[FIRST].body} 자료를 정리했습니다.")
    with_line(s, "점검표를 만듦")
    s.run(FIRST, "analyze")
    for target, app in (("42", REACHED.replace("40명", "42명")), ("50", "목표 50명 이상 대비 실적은 43명으로 목표에 미치지 못했습니다."), ("40", REACHED)):
        edited_goal(s, target=target)
        e = s.r.entries[FIRST]
        assert e.body == f"{app} {GUIDE} 자료를 정리했습니다." and e.proposal == f"{app} {GUIDE} {CHECKED}"


@both
def test_waiting_draft_does_not_keep_a_false_claim(mock):
    """다시 분석한 제안에 사용자의 달성 문장이 있어도 미달이 되면 뺀다. 남은 차이가 없으면 제안도 없다."""
    claim = "교육 목표를 달성했습니다."
    first = {**REACHED_ANSWER, "items": [*REACHED_ANSWER["items"], item(3, claim)]}
    s, _ = staged(SELF_STAGE, mock, first, first)
    placed(s, [TRAINING], [(*REACHED_LINES, "교육 목표를 달성함")])
    s.run(FIRST, "analyze")
    s.run(FIRST, "edit", f"{REACHED} {GUIDE}")
    lines = [WorkLine(**line.model_dump()) for line in s.r.lines]
    lines[1].text = "안내문을 새로 만듦."
    s.run(FIRST, "lines", lines=lines)
    s.run(FIRST, "analyze")
    assert s.r.entries[FIRST].proposal == f"{REACHED} {GUIDE} {claim}"
    edited_goal(s, target="50")
    e = s.r.entries[FIRST]
    assert (e.body, e.proposal) == (f"목표 50명 이상 대비 실적은 43명으로 목표에 미치지 못했습니다. {GUIDE}", "")


def test_waiting_revision_survives_confirming():
    """직접 고친 글을 AI가 다듬은 제안도 실적을 확인할 때 남는다."""
    s, _ = cards([TRAINING | {"guessed": True}], [REACHED_LINES], REACHED_ANSWER, {"body": "새 안내문을 제가 만들었습니다.", "reason": ""})
    s.run(FIRST, "analyze")
    s.run(FIRST, "edit", f"{GUIDE} 자료를 정리했습니다.")
    s.run(FIRST, "revise", "다듬어 주세요")
    edited_goal(s, guessed=False)
    e = s.r.entries[FIRST]
    assert (e.body, e.proposal) == (f"{REACHED} {GUIDE} 자료를 정리했습니다.", f"{REACHED} 새 안내문을 제가 만들었습니다.")


@both
@pytest.mark.parametrize("how", ["keep", "edit", "lines"])
@pytest.mark.parametrize("target, lines", [("50", REACHED_LINES), ("20", MISSED_LINES)])
def test_old_judgement_is_never_confirmed(target, lines, how, mock):
    """이룸과 미달이 뒤집힌 뒤 제안을 고르지 않고 본문을 지켜도 본문의 앱 문장은 지금 판정이다."""
    s, _ = staged(SELF_STAGE, mock, REACHED_ANSWER if lines == REACHED_LINES else MISSED_ANSWER)
    placed(s, [TRAINING], [lines])
    s.run(FIRST, "analyze")
    # 사용자가 앱 문장의 자리를 옮겼다
    s.run(FIRST, "edit", f"{GUIDE} {s.r.entries[FIRST].body.removesuffix(GUIDE)}자료를 정리했습니다.")
    edited_goal(s, target=target)
    app = shortfall.goal_actual_sentence(work(s, FIRST))
    before = s.r.entries[FIRST].body
    assert app not in before and s.r.entries[FIRST].proposal
    if how == "lines":
        with_line(s, "점검표를 만듦")
    else:
        s.run(FIRST, how, f"{before} 회의록을 공유했습니다." if how == "edit" else "")
    e = s.r.entries[FIRST]
    assert e.body == f"{GUIDE} {app} 자료를 정리했습니다." + (" 회의록을 공유했습니다." if how == "edit" else "")
    s.run(FIRST, "accept")
    assert e.proposal == "" and s.r.entries[FIRST].status == "CONFIRMED"


@both
@pytest.mark.parametrize("how", ["keep", "edit"])
def test_unjudged_card_keeps_no_old_result(how, mock):
    """다시 분석하니 실적을 골라야 하는 카드는 고르지 않고도 확정할 수 있다. 앱이 쓴 옛 결과가 막지 않는다."""
    more = {**MISSED_ANSWER, "items": [*MISSED_ANSWER["items"], item(3, achievement="추가 교육에 12명이 참여했습니다.")],
            "actuals": [actual(1, "28", "명", "28명"), actual(3, "12", "명", "12명")]}  # fmt: skip
    s, _ = staged(SELF_STAGE, mock, MISSED_ANSWER, more)
    placed(s, [TRAINING], [MISSED_LINES])
    s.run(FIRST, "analyze")
    s.run(FIRST, "edit", f"{s.r.entries[FIRST].body} 자료를 정리했습니다.")
    with_line(s, "추가 교육에 12명이 참여함")
    # 다시 분석하는 동안은 앱 문장의 자리를 남긴다
    assert results_in(s.r.entries[FIRST].body) == [MISSED]
    s.run(FIRST, "analyze")
    assert judged(s)[1] == ""
    s.run(FIRST, how, f"{s.r.entries[FIRST].body} 회의록을 공유했습니다." if how == "edit" else "")
    assert results_in(s.r.entries[FIRST].body) == [] and "자료를 정리했습니다." in s.r.entries[FIRST].body
    s.run(FIRST, "accept")
    assert s.r.entries[FIRST].status == "CONFIRMED"


@both
def test_app_sentence_keeps_its_place_while_reading_again(mock):
    """실적의 줄을 고쳐 다시 분석하는 동안에는 앱 문장의 자리를 남기고, 판정이 나오면 그 자리에서 바꾼다."""
    later = {**REACHED_ANSWER, "items": [REACHED_ANSWER["items"][0], item(2, GUIDE)]}
    s, _ = staged(SELF_STAGE, mock, MISSED_ANSWER, later)
    placed(s, [TRAINING], [MISSED_LINES])
    s.run(FIRST, "analyze")
    s.run(FIRST, "edit", f"{GUIDE} {MISSED} 자료를 정리했습니다.")
    lines = [WorkLine(**line.model_dump()) for line in s.r.lines]
    lines[0].text = REACHED_LINES[0]
    s.run(FIRST, "lines", lines=lines)
    assert judged(s)[0] == "" and s.r.entries[FIRST].body == f"{GUIDE} {MISSED} 자료를 정리했습니다."
    s.run(FIRST, "analyze")
    s.run(FIRST, "keep")
    assert s.r.entries[FIRST].body == f"{GUIDE} {REACHED} 자료를 정리했습니다."


def test_number_typed_into_the_app_sentence_is_not_undone():
    """앱 문장의 수를 손으로 바꾸면 말없이 되돌리지 않고 막는다."""
    s, _ = missed()
    s.run(FIRST, "analyze")
    with pytest.raises(ValueError, match="35"):
        s.run(FIRST, "edit", f"{MISSED.replace('28명', '35명')} {GUIDE}")


HELD = "올해 목표 관리 회의를 열었습니다."


@pytest.mark.parametrize("old", [
    MISSED, REACHED, "목표 2시간 이하 대비 실적은 2.5시간으로 목표에 미치지 못했습니다.", "목표 20% 이상 줄이기 대비 실적은 25%로 목표를 달성했습니다.",
])  # fmt: skip
def test_only_a_whole_app_sentence_is_replaced(old):
    """앞 문장의 '목표'부터 지우지 않는다. '2.5시간'의 점은 문장의 끝이 아니다."""
    text = f"{HELD} {old} 안내문을 만들었습니다."
    assert goal_items.with_card_result(text, FULL) == f"{HELD} {FULL} 안내문을 만들었습니다."
    assert goal_items.with_card_result(text, "") == f"{HELD} 안내문을 만들었습니다."
    # 사용자가 앱 문장에 말을 더하거나 다르게 적은 문장은 사용자의 글이다
    for mine in (f"정리하면 {old}", "목표 40명 대비 실적은 28명으로 목표에 미치지 못했습니다."):
        assert goal_items.with_card_result(f"{mine} {HELD}", FULL) == f"{FULL} {mine} {HELD}"


@both
@stages
@pytest.mark.parametrize("told", [
    "28명인데 홍보 지연으로", "28명이고 모집 기간 부족으로", "28명으로, 홍보가 늦어진 것으로", "28명(온라인 참여 포함)으로",
])  # fmt: skip
def test_words_added_to_the_app_sentence_stay(told, stage, mock):
    """앱 문장에 까닭을 더해 저장하면 앱 문장으로 되돌리지 않는다."""
    s, _ = staged(stage, mock, MISSED_ANSWER)
    placed(s, [TRAINING], [MISSED_LINES])
    s.run(FIRST, "analyze")
    s.run(FIRST, "actual", "28")
    mine = MISSED.replace("28명으로", told)
    s.run(FIRST, "edit", f"{mine} {GUIDE}")
    assert s.r.entries[FIRST].body == f"{mine} {GUIDE}"
    # 다음 명령도 되돌리지 않는다
    s.run(FIRST, "accept")
    assert s.r.entries[FIRST].body == f"{mine} {GUIDE}"


@pytest.mark.parametrize("unit", [
    "만 원", "억 원", "근무 시간", "건(누적)", "건 (누적)", "%p", "만원", "점/5점", "m²", "",
])  # fmt: skip
@pytest.mark.parametrize("kind", ["도달할 값", "줄인 양", "늘린 양"])
def test_card_sentence_is_known_in_any_unit(unit, kind):
    """단위 칸에는 빈칸이나 괄호가 든 말도 적을 수 있다. 실적을 고치면 앱 문장이 하나만 남는다."""
    s = ReviewService()
    placed(s, [{"text": "가상 목표", "name": "가상 목표", "target": "1,200", "unit": unit, "kind": kind}], [["안내문을 새로 만듦"]])
    s.run(FIRST, "analyze")
    for value in ("1100", "1300.5"):
        s.run(FIRST, "actual", value)
        app = shortfall.goal_actual_sentence(work(s, FIRST))
        assert goal_items.is_card_result(app), app
        assert results_in(s.r.entries[FIRST].body) == [app]


def test_every_card_sentence_is_known_as_the_apps():
    for goal, value in ((TRAINING, "28"), (TRAINING | {"direction": "초과"}, "43"), (COST, "25"), (COST | {"kind": "늘린 양"}, "3"),
                        (CLOSING, "2.5"), (CLOSING | {"direction": "미만"}, "1.5"), (TRAINING | {"target": "1,200"}, "1100")):  # fmt: skip
        s = ReviewService()
        placed(s, [goal], [["안내문을 새로 만듦"]])
        s.run(FIRST, "analyze")
        s.run(FIRST, "actual", value)
        app = shortfall.goal_actual_sentence(work(s, FIRST))
        assert app and goal_items.with_card_result(f"{app} {GUIDE}", "") == GUIDE, app


@both
@stages
@pytest.mark.parametrize("purpose", ["피드백", "피드백 뒤집힘", "수정", "수정 뒤집힘", "종합"])
def test_old_app_sentence_never_reaches_the_ai(purpose, stage, mock):
    """줄을 고쳐 다시 분석할 카드의 글에 남은 앞의 앱 문장도 보내지 않고, 되돌리지도 않는다."""
    later = {"피드백": {"body": "내용을 더 적어 주세요."}, "수정": {"body": "새 안내문을 만들었습니다.", "reason": ""},
             "종합": {"body": GUIDE}}[purpose.split()[0]]  # fmt: skip
    s, sent = staged(stage, mock, MISSED_ANSWER, later)
    placed(s, [TRAINING], [MISSED_LINES])
    if purpose == "종합":
        finished(s, FIRST) if not mock else s.run(FIRST, "analyze")
    else:
        s.run(FIRST, "analyze")
    mine = "영업 목표 관리 회의를 열었습니다."
    s.run(FIRST, "edit", f"{MISSED} {mine} {GUIDE}")
    if purpose == "종합":
        if mock:
            s.run(FIRST, "accept")
            s.run(SHARING, "link", source=FIRST)
        # 확인을 기다리는 동안 앞의 앱 문장이 남은 채로 확정한 글이다
        work(s, FIRST).actual_guessed = True
        s.r.entries[FIRST].status = s.r.entries[SHARING].status = "CONFIRMED"
        s.r.entries[SHARING].body = f"{MISSED} {GUIDE}"
        s.run(O, "overall")
    else:
        app = ""
        if purpose.endswith("뒤집힘"):
            edited_goal(s, target="20")
            app = "목표 20명 이상 대비 실적은 28명으로 목표를 달성했습니다."
            assert results_in(s.r.entries[FIRST].body) == [MISSED]
        else:
            lines = [WorkLine(**line.model_dump()) for line in s.r.lines]
            lines[0].text = "신입 교육에 35명이 참여함"
            s.run(FIRST, "lines", lines=lines)
        if purpose.startswith("피드백"):
            s.run(FIRST, text="피드백해 주세요")
        else:
            s.run(FIRST, "revise", "다듬어 주세요")
            assert results_in(s.r.entries[FIRST].proposal) == [t for t in [app] if t]
            assert mock or s.r.entries[FIRST].proposal == f"{app} {mine} 새 안내문을 만들었습니다.".strip()
    if not mock:
        assert len(sent) == 2 and "대비 실적은" not in str(sent[-1][0]) and "안내문" in str(sent[-1][0])


@both
@stages
@pytest.mark.parametrize("line, kept", [
    ("신입 교육에 28명이 온라인으로 참여함", "신입 교육에 28명이 온라인으로 참여했습니다."), ("신입 교육에 28명이 강남에서 참여함", "신입 교육에 28명이 강남에서 참여했습니다."),
    ("신입 교육에 28명이 참여함", ""), ("신입 교육에 28명 참여", ""),
])  # fmt: skip
def test_line_of_the_actual_keeps_its_other_words(line, kept, stage, mock):
    first = {**MISSED_ANSWER, "items": [item(1, achievement=polite_sentence(line)), item(2, GUIDE)]}
    s, _ = staged(stage, mock, first)
    placed(s, [TRAINING], [(line, MISSED_LINES[1])])
    s.run(FIRST, "analyze")
    assert judged(s)[:2] == ("28", "미달")
    # Mock은 줄을 본문에만 쓴다
    assert {t for t in sentences(written(s)) if "신입 교육에" in t} == {kept} - {""}
    assert [status for status, _ in line_views(s)] == ["included", "included"]


@both
@stages
@pytest.mark.parametrize("line", [
    "신입 교육에 28명이 참여해 목표까지 12명이 부족함", "신입 교육에 28명이 참여해 목표에 12명 미달함",
])  # fmt: skip
def test_missing_amount_is_not_an_old_goal(line, stage, mock):
    first = {**MISSED_ANSWER, "items": [item(1, achievement=polite_sentence(line)), item(2, GUIDE)]}
    s, _ = staged(stage, mock, first)
    placed(s, [TRAINING | {"guessed": True}], [(line, MISSED_LINES[1])])
    s.run(FIRST, "analyze")
    # 실적을 확인하기 전에도, 확인한 뒤에도 같다
    for confirm in (False, True):
        if confirm:
            edited_goal(s, guessed=False)
            s.run(FIRST, "actual", "28")
        assert not [n for n in shown_card(s)["notes"] if "메모에는 목표가" in n]


@pytest.mark.parametrize("target, short, told", [
    ("50", "목표 40명에 미달함", True), ("50", "목표 40명 미달함", True), ("40", "목표 12명 미달함", False),
])  # fmt: skip
def test_old_goal_that_was_missed_is_still_told(target, short, told):
    """'목표 40명에 미달함'의 40명은 모자란 양이 아니라 고치기 전의 목표값이다. 계산한 차이와 같으면 모자란 양이다."""
    s = ReviewService()
    placed(s, [TRAINING | {"target": target}], [(f"신입 교육에 28명이 참여해 {short}", MISSED_LINES[1])])
    s.run(FIRST, "analyze")
    s.run(FIRST, "actual", "28")
    assert bool([n for n in shown_card(s)["notes"] if "메모에는 목표가" in n]) == told


@pytest.mark.parametrize("sent_back", [
    f"{REASONS['cause']} {GUIDE}", f"제가 {REASONS['cause']} {GUIDE}", f"{GUIDE} {REASONS['cause']}",
])  # fmt: skip
@stages
def test_goal_sentence_the_ai_wrote_back_is_not_added_again(sent_back, stage):
    """요청에 적은 목표 문장을 AI가 옮겨 적었으면 그 자리에 둔다."""
    if stage != SELF_STAGE:
        sent_back = sent_back.removeprefix("제가 ")
    s, _ = staged(stage, False, {**MISSED_ANSWER, **REASONS}, {**MISSED_ANSWER, **REASONS}, {"body": sent_back, "reason": ""})
    placed(s, [TRAINING], [MISSED_LINES])
    s.run(FIRST, "analyze")
    s.run(FIRST, text=" ".join(REASONS.values()))
    assert s.r.entries[FIRST].body.count("홍보가 늦어") == 1
    s.run(FIRST, "revise", f"'{REASONS['cause']}'를 맨 앞에 써 주세요")
    e = s.r.entries[FIRST]
    assert e.proposal == f"{MISSED} {sent_back}"


def test_part_of_a_longer_sentence_is_not_the_goal_sentence():
    """되돌릴 문장이 다른 문장의 일부로만 있으면 빠진 것이다."""
    kept = "목표를 정했습니다."
    assert goal_items.put_back(f"새로 {kept} {GUIDE}", [("", kept)]) == f"새로 {kept} {GUIDE} {kept}"
    assert goal_items.put_back(f"{kept} {GUIDE}", [("", kept)]) == f"{kept} {GUIDE}"


# 목표를 적지 않은 리뷰와 목표 외 업무


def test_review_without_goals_is_unchanged():
    """목표 문장도 그대로 두고, 그대로 보내고, 앱 문장을 넣지 않는다."""
    said = "영업 목표 관리 대장을 정비했습니다."
    reworded = "영업 목표 관리 대장을 새로 정비했습니다."
    first = plain_answer(said, action=said, result="", achievement="", title="대장 정비", competencies=[note(said)])
    s, sent = live(first, {"body": f"{said} 영업 목표 관리에 썼습니다.", "reason": "목표를 분명히 했습니다."}, {"body": reworded})
    s.run(FIRST, text="영업 목표 관리 대장을 새로 정비해 영업 목표 관리에 썼습니다.")
    s.run(FIRST, "revise", "다듬어 주세요")
    e = s.r.entries[FIRST]
    assert sent[-1][0]["draft"] == said and e.proposal == f"{said} 영업 목표 관리에 썼습니다."
    assert e.feedback.suggestion == "목표를 분명히 했습니다."
    s.run(FIRST, "apply")
    s.run(FIRST, "accept")
    s.run(SHARING, "link", source=FIRST)
    s.run(SHARING, "accept")
    s.run(O, "overall")
    assert s.r.entries[O].body == reworded
    assert all("앱이 쓴다" not in system for _, system in sent)


@pytest.mark.parametrize("title", ["예약 목표 달성", "예약 목표 관리"])
def test_off_goal_card_never_claims_the_goal(title):
    s, _ = live(answer(item(1, "회의실 예약 기준을 만들어 목표를 달성했습니다."), title=title))
    s.run(FIRST, "goals", goals=[Goal(**TRAINING)])
    s.run(FIRST, "lines", lines=[WorkLine(text="회의실 예약 기준을 정비함", place=OFF_GOAL)])
    s.run(SECOND, "analyze")
    assert s.r.entries[SECOND].body == "회의실 예약 기준을 정비했습니다." and "목표" not in s.r.entries[SECOND].title
    assert api.view(s)["cards"][SECOND]["notes"] == []
    # 사용자가 적은 말도 쓰지 않고, 뺐다고 알린다
    s.run(SECOND, "contribution", "팀이 목표를 달성했습니다.")
    assert "달성" not in s.r.entries[SECOND].body
    assert api.view(s)["cards"][SECOND]["notes"] == ["'목표 달성'이라고 적으신 말은 목표 외 업무라 초안에서 뺍니다."]
