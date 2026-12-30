"""붙여넣은 한 일을 목표에 나누고 옮기는 흐름입니다. 외부 요청은 없고 사례는 모두 가상입니다(#306)."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from provider_fakes import OpenAIFake

from review_chatbot import api
from review_chatbot.ai.config import Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.prompts import READ_GOALS, SORT_LINES
from review_chatbot.domain.models import (
    ASK_PLACE,
    LEAD_ROLE,
    OFF_GOAL,
    UNUSED_SLOT,
    C,
    Goal,
    O,
    WorkLine,
)
from review_chatbot.policies.questions import outcome
from review_chatbot.policies.safety import REFERENCE_MESSAGE, TRAIT_MESSAGE
from review_chatbot.services.goal_cards import READ_WITHOUT_AI
from review_chatbot.services.review import TITLE_GUIDE, ReviewService

FIRST, SECOND, THIRD = "성과 1", "성과 2", "성과 3"
SHARING = "커뮤니케이션"
FAKE = OpenAIFake()
MEMO = "- 재고표를 정비함\n- 반려 사유를 분류함\n- 안내문을 새로 만듦"


def goals_of(*names):
    return [Goal(text=name, name=name) for name in names]


def live(*answers):
    """(가짜 AI를 붙인 리뷰, 보낸 요청)입니다."""
    sent, queue = [], iter(answers)

    def handler(request):
        got = FAKE.sent(request)
        sent.append((json.loads(got.text), got.system))
        answer = next(queue)
        if isinstance(answer, Exception):
            raise answer
        return FAKE.answer(answer)

    config = Settings(provider="openai", key="test-only", retries=0)
    return ReviewService(client=LLMClient(config, httpx.MockTransport(handler))), sent


def places(*pairs):
    return {"places": [{"number": number, "goal": goal} for number, goal in pairs]}


def drafts(*goals):
    """목표 줄마다 (이름, 목표값, 단위, 방향, 읽은 표현)으로 답한 것입니다."""
    empty = {"baseline": "", "kind": "도달할 값", "due": ""}
    keys = ("name", "target", "unit", "direction", "quote")
    return {
        "goals": [
            {"number": n, **empty, **dict(zip(keys, cells, strict=True))}
            for n, cells in enumerate(goals, 1)
        ],
        "reject": False,
    }


def analysis(*actions, **cells):
    """줄마다 한 일을 정리한 답입니다."""
    items = [
        {"number": n, "action": action, "result": "", "team_action": "", "achievement": "",
         "comment": action, "unfinished": False}
        for n, action in enumerate(actions, 1)
    ]  # fmt: skip
    return {
        "items": items, "actuals": [], "situation": "",
        "cause": "", "response": "", "empty_response": False, "plan": "", "contribution": "",
        "title": "가상 업무", "competencies": [], "feedback": "", "conflict": False, "reject": False,
        **cells,
    }  # fmt: skip


def with_goals(s, *goals):
    s.run(FIRST, "goals", goals=list(goals))
    return s


def placed(s):
    names = {goal.id: goal.name for goal in s.r.goals}
    return [(line.text, names.get(line.place, line.place)) for line in s.r.lines]


def work(s, key):
    return s.r.experiences[s.r.entries[key].source]


def quotes(s, key):
    return [unit.quote for unit in work(s, key).memo_units]


def snapshot(s):
    return s.r.model_dump()


def moved(s, text, place):
    """화면처럼 마지막 응답의 목록에서 한 줄만 바꿔 보냅니다."""
    lines = [WorkLine(**line.model_dump()) for line in s.r.lines]
    next(line for line in lines if line.text == text).place = place
    s.run(FIRST, "lines", lines=lines)


# 나누기


def test_lines_go_to_the_goals_the_ai_picked():
    s, sent = live(places((1, 1), (2, 2), (3, 0)))
    with_goals(s, *goals_of("재고 정리", "신청서 점검"))
    s.run(FIRST, "sort", MEMO)
    assert placed(s) == [
        ("재고표를 정비함", "재고 정리"), ("반려 사유를 분류함", "신청서 점검"), ("안내문을 새로 만듦", OFF_GOAL),
    ]  # fmt: skip
    [(payload, system)] = sent
    assert payload == {
        "goals": [{"number": 1, "name": "재고 정리"}, {"number": 2, "name": "신청서 점검"}],
        "lines": [
            {"number": 1, "text": "재고표를 정비함"},
            {"number": 2, "text": "반려 사유를 분류함"},
            {"number": 3, "text": "안내문을 새로 만듦"},
        ],
    }
    assert SORT_LINES in system
    assert s.pending_analysis() == [FIRST, SECOND, THIRD]


@pytest.mark.parametrize("answer, waiting", [
    ([(1, 1)], {2, 3}),
    ([(1, 1), (1, 2), (2, 1), (3, 1)], {1}),
    ([(1, 9), (2, 1), (3, 1)], {1}),
    ([(1, -1), (2, 1), (3, 1)], {1}),
    ([(1, 1), (2, 1), (3, 1), (4, 1), (0, 2)], set()),
])  # fmt: skip
def test_unsure_lines_wait_for_the_user(answer, waiting):
    s, _ = live(places(*answer))
    with_goals(s, *goals_of("재고 정리", "신청서 점검"))
    s.run(FIRST, "sort", MEMO)
    assert len(s.r.lines) == 3
    assert {n for n, line in enumerate(s.r.lines, 1) if line.place == ASK_PLACE} == waiting


def test_named_goals_need_no_ai():
    s, sent = live()
    training = Goal(text="신입 교육 참여 40명 이상", name="신입 교육")
    with_goals(s, *goals_of("재고 정리"), training)
    s.run(FIRST, "sort", "안녕하세요\n목표: 재고 정리\n- 재고표를 정비함\n목표: 신입 교육 참여 40명 이상\n- 자료를 만듦\n"
          "신입 교육\n- 강의를 함\n기타 업무\n- 회의실을 정리함")
    assert sent == []
    assert placed(s) == [
        ("안녕하세요", UNUSED_SLOT), ("재고표를 정비함", "재고 정리"), ("자료를 만듦", "신입 교육"),
        ("강의를 함", "신입 교육"), ("기타 업무", UNUSED_SLOT), ("회의실을 정리함", OFF_GOAL),
    ]  # fmt: skip
    assert len(s.r.goals) == 2


def test_only_lines_without_a_goal_are_sent():
    s, sent = live(places((1, 2)))
    with_goals(s, *goals_of("재고 정리", "신청서 점검"))
    s.run(FIRST, "sort", "- 반려 사유를 분류함\n목표: 재고 정리\n- 재고표를 정비함")
    assert [line["text"] for line in sent[0][0]["lines"]] == ["반려 사유를 분류함"]
    assert placed(s) == [("반려 사유를 분류함", "신청서 점검"), ("재고표를 정비함", "재고 정리")]


def test_goals_in_the_memo_are_added():
    s, _ = live(drafts(("교육 참여", "40", "명", "이상", "40명 이상")))
    with_goals(s, *goals_of("가", "나", "다", "라"))
    s.run(FIRST, "sort", "목표: 교육 참여 40명 이상\n- 자료를 만듦\n목표: 문의 줄이기\n- 안내문을 고침\n목표: 가\n- 점검함")
    added = s.r.goals[-1]
    assert len(s.r.goals) == 5
    assert (added.text, added.target, added.unit, added.direction) == ("교육 참여 40명 이상", "40", "명", "이상")
    assert [line.place for line in s.r.lines] == [added.id, ASK_PLACE, s.r.goals[0].id]
    assert "5개" in s.notice and "문의 줄이기" in s.notice


def test_goal_inside_the_memo_is_read_by_ai():
    memo = "목표: 월 마감 한 시간 반 이하\n- 점검표를 만듦\n목표: 교육 참여 40명 이상\n- 자료를 만듦"
    s, sent = live(drafts(
        ("월 마감", "1.5", "시간", "이하", "한 시간 반 이하"), ("교육 참여", "40", "명", "이상", "40명 이상"),
    ))  # fmt: skip
    s.run(FIRST, "sort", memo)
    [(payload, system)] = sent
    assert READ_GOALS in system
    assert payload == {"goals": [
        {"number": 1, "text": "월 마감 한 시간 반 이하"}, {"number": 2, "text": "교육 참여 40명 이상"},
    ]}  # fmt: skip
    assert [(g.name, g.target, g.unit, g.direction, g.guessed) for g in s.r.goals] == [
        ("월 마감", "1.5", "시간", "이하", True), ("교육 참여", "40", "명", "이상", False),
    ]  # fmt: skip
    assert placed(s) == [("점검표를 만듦", "월 마감"), ("자료를 만듦", "교육 참여")]

    # 같은 메모를 다시 붙여넣으면 이미 있는 목표라 묻지 않는다
    s.run(FIRST, "sort", memo)
    assert len(sent) == 1 and len(s.r.goals) == 2


def test_goal_inside_the_memo_survives_an_ai_failure():
    s, sent = live(httpx.ConnectError("가상 연결 실패"))
    s.run(FIRST, "sort", "목표: 월 마감 한 시간 반 이하\n- 점검표를 만듦\n목표: 교육 참여 40명 이상\n- 자료를 만듦")
    assert len(sent) == 1 and READ_WITHOUT_AI in s.notice
    assert [(g.target, g.guessed) for g in s.r.goals] == [("", True), ("40", False)]
    assert [line.text for line in s.r.lines] == ["점검표를 만듦", "자료를 만듦"]
    assert [line.place for line in s.r.lines] == [goal.id for goal in s.r.goals]


def test_first_goals_can_come_from_the_memo():
    s, _ = live(drafts(("재고 정리", "", "", "", ""), ("신청서 점검", "", "", "", "")))
    s.run(FIRST, "sort", "목표: 재고 정리\n- 재고표를 정비함\n목표: 신청서 점검")
    assert [goal.name for goal in s.r.goals] == ["재고 정리", "신청서 점검"]
    assert s.r.slots == [FIRST, SECOND] and quotes(s, FIRST) == ["재고표를 정비함"]


@pytest.mark.parametrize("name", ["(1)", "[]", "①", "1."])
def test_goal_line_without_a_name_does_not_break(name):
    s, _ = live(drafts(("", "", "", "", "")))
    s.run(FIRST, "sort", f"목표: {name}\n- 재고표를 정비함")
    assert [line.text for line in s.r.lines if "재고표" in line.text] == ["재고표를 정비함"]


def test_memo_without_any_goal_waits_for_the_user():
    s, sent = live()
    s.run(FIRST, "sort", MEMO)
    assert {line.place for line in s.r.lines} == {ASK_PLACE} and sent == []


def test_ai_failure_keeps_the_lines():
    s, _ = live(httpx.ConnectError("가상 연결 실패"))
    with_goals(s, *goals_of("재고 정리", "신청서 점검"))
    s.run(FIRST, "sort", MEMO)
    assert [line.place for line in s.r.lines] == [ASK_PLACE] * 3
    assert "AI" in s.notice
    assert s.pending_analysis() == []


@pytest.mark.parametrize("line, goal", [
    ("재고표를 정비함", 1), ("신청서 양식을 고침", 2), ("회의에 참석함", -1), ("재고 신청서를 고침", -1),
])  # fmt: skip
def test_mock_matches_words(line, goal):
    [found] = MockAIClient().sort_lines(goals_of("재고 정리", "신청서 점검"), [line])
    assert (found.number, found.goal) == (1, goal)


# 카드


def test_card_works_from_its_lines():
    s, _ = live(places((1, 1), (2, 1), (3, 2)), analysis("재고표를 정비했습니다.", "반려 사유를 분류했습니다."))
    with_goals(s, *goals_of("재고 정리", "안내문 정비"))
    s.run(FIRST, "sort", f"가상 공방 상반기 실적\n{MEMO}")
    x = work(s, FIRST)
    assert (x.goal_name, x.said) == ("재고 정리", ["재고표를 정비함", "반려 사유를 분류함", "상반기"])
    s.run(FIRST, "analyze")
    assert "재고표를 정비했습니다." in s.r.entries[FIRST].body
    assert s.pending_analysis() == [SECOND]


def test_off_goal_lines_make_one_card():
    s, _ = live(places((1, 0), (2, 1), (3, 0)))
    with_goals(s, *goals_of("재고 정리", "신청서 점검"))
    s.run(FIRST, "sort", MEMO)
    assert s.r.slots == [FIRST, SECOND, THIRD]
    assert s.r.entries[THIRD].goal_id == OFF_GOAL
    assert quotes(s, THIRD) == ["재고표를 정비함", "안내문을 새로 만듦"]


def written(*, answers=(), names=("재고 정리", "신청서 점검", "안내문 정비")):
    """목표마다 한 줄씩 두고 셋 다 확정한 리뷰입니다."""
    s, sent = live(
        places((1, 1), (2, 2), (3, 3)),
        analysis("재고표를 정비했습니다."), analysis("반려 사유를 분류했습니다."), analysis("안내문을 새로 만들었습니다."),
        *answers,
    )  # fmt: skip
    with_goals(s, *goals_of(*names))
    s.run(FIRST, "sort", MEMO)
    for key in s.r.slots:
        s.run(key, "analyze")
        s.run(key, "accept")
    return s, sent


def test_moving_a_line_resets_only_two_cards():
    s, _ = written(answers=[
        analysis("재고표를 정비했습니다.", result="문의가 줄었습니다."),
        analysis("반려 사유를 분류했습니다.", "재고표를 정비했습니다."),
    ])  # fmt: skip
    third = work(s, THIRD).model_copy(deep=True)
    s.run(FIRST, text="문의가 줄었습니다.")

    moved(s, "재고표를 정비함", s.r.goals[1].id)

    assert (quotes(s, FIRST), quotes(s, SECOND)) == ([], ["재고표를 정비함", "반려 사유를 분류함"])
    assert s.pending_analysis() == [SECOND]
    assert work(s, THIRD) == third and s.r.entries[THIRD].status == "CONFIRMED"
    # 옮긴 줄로 쓴 문장은 남지 않고, 답은 남는다
    assert s.r.entries[FIRST].body == s.r.entries[SECOND].body == ""
    assert s.r.entries[SECOND].status == "NEEDS_REVIEW"
    assert work(s, FIRST).said == ["문의가 줄었습니다."] and work(s, FIRST).action == ""


def test_both_cards_with_lines_are_analyzed_again():
    s, _ = live(
        places((1, 1), (2, 1), (3, 2)),
        analysis("재고표를 정비했습니다.", "반려 사유를 분류했습니다."), analysis("안내문을 새로 만들었습니다."),
    )  # fmt: skip
    with_goals(s, *goals_of("재고 정리", "신청서 점검"))
    s.run(FIRST, "sort", MEMO)
    for key in s.r.slots:
        s.run(key, "analyze")
    assert s.pending_analysis() == []
    moved(s, "반려 사유를 분류함", s.r.goals[1].id)
    assert s.pending_analysis() == [FIRST, SECOND]


def test_answers_are_sent_again_after_a_move():
    s, sent = written(answers=[analysis("재고표를 정비했습니다."), analysis("재고표를 정비했습니다.", "안내문을 새로 만들었습니다.")])
    s.run(FIRST, text="제가 재고표 양식도 정했습니다.")
    moved(s, "안내문을 새로 만듦", s.r.goals[0].id)
    s.run(FIRST, "analyze")
    payload = sent[-1][0]
    assert [source["text"] for source in payload["sources"]] == ["재고표를 정비함", "안내문을 새로 만듦"]
    assert payload["answers"] == ["제가 재고표 양식도 정했습니다."]


def test_reading_the_actual_follows_its_line():
    goals = [Goal(text="교육 참여 40명 이상", name="교육 참여", target="40", unit="명"), *goals_of("신청서 점검")]
    memo = "- 안내문을 고침\n- 교육에 목표 40명 중 28명이 참여함"
    s, _ = live(
        places((1, 1), (2, 1)),
        analysis("안내문을 고쳤습니다.", "교육에 28명이 참여했습니다.", actuals=[
            {"number": 2, "value": "28", "unit": "명", "kind": "도달할 값", "of": "이룬 값", "quote": "28명"},
        ]),
    )
    with_goals(s, *goals)
    s.run(FIRST, "sort", memo)
    s.run(FIRST, "analyze")
    assert (work(s, FIRST).actual, work(s, FIRST).short_number) == ("28", 2)

    moved(s, "안내문을 고침", goals[1].id)
    assert (work(s, FIRST).actual, work(s, FIRST).short_number) == ("28", 1)

    moved(s, "교육에 목표 40명 중 28명이 참여함", goals[1].id)
    x = work(s, FIRST)
    assert (x.goal, x.unit, x.actual, x.short_number) == ("40", "명", "", 0)


def test_actual_goes_with_its_lines():
    """합계를 고른 줄이나 카드의 마지막 줄이 빠지면 실적도 없다. 상관없는 줄이 빠지면 남는다."""
    halves, made = ("상반기 12건 계약함", "하반기 20건 계약함"), "안내문을 새로 만듦"
    contract = {"text": "신규 계약 30건 이상", "name": "신규 계약", "target": "30", "unit": "건"}
    first = {
        **analysis("안내문을 새로 만들었습니다."),
        "items": [
            {"number": n, "action": "", "result": text, "team_action": "", "achievement": text, "comment": "", "unfinished": False}
            for n, text in enumerate(("상반기에 12건을 계약했습니다.", "하반기에 20건을 계약했습니다.", "안내문을 새로 만들었습니다."), 1)
        ],
        "actuals": [
            {"number": n, "value": v, "unit": "건", "kind": "도달할 값", "of": "이룬 값", "quote": f"{v}건"} for n, v in ((1, "12"), (2, "20"))
        ],
    }  # fmt: skip

    def chosen(value):
        s, _ = live(first)
        goals = [Goal(**contract), Goal(text="안내 자료 품질", name="안내 자료 품질")]
        s.run(FIRST, "goals", goals=goals)
        s.run(FIRST, "lines", lines=[WorkLine(text=t, place=s.r.goals[0].id) for t in (*halves, made)])
        if value == "32":
            s.run(FIRST, "analyze")
        s.run(FIRST, "actual", value)
        assert outcome(work(s, FIRST)) == "이룸"
        return s, s.r.goals[1].id

    s, other = chosen("32")
    moved(s, made, other)
    assert (work(s, FIRST).actual, outcome(work(s, FIRST))) == ("32", "이룸")
    # 다시 분석하기 전에 줄이 또 빠지면 합계에 든 줄인지 모르므로 맞는지 묻는다
    moved(s, halves[0], other)
    assert (work(s, FIRST).actual, work(s, FIRST).actual_guessed) == ("32", True)

    s, other = chosen("32")
    moved(s, halves[0], other)
    assert (work(s, FIRST).actual, outcome(work(s, FIRST))) == ("", "")

    # 후보에 없는 값을 직접 적었으면 후보가 적힌 줄이 빠져도 남는다
    s, other = chosen("32")
    s.run(FIRST, "actual", "50")
    moved(s, halves[0], other)
    assert (work(s, FIRST).actual, work(s, FIRST).actual_by_user) == ("50", True)

    # 분석하기 전에 직접 적은 실적
    s, other = chosen("35")
    for text in (*halves, made):
        moved(s, text, other)
    assert (work(s, FIRST).actual, work(s, FIRST).actual_by_user) == ("", False)


@pytest.mark.parametrize("mock", [True, False])
@pytest.mark.parametrize("text", ["모르겠습니다", "잘 모르겠어요.", "없음", "해당 없습니다."])
def test_unknown_answer_is_not_a_line(text, mock):
    s, sent = (ReviewService(), []) if mock else live()
    s.run(FIRST, "goals", goals=goals_of("재고 정리"))
    s.run(FIRST, text=text)
    assert s.r.lines == [] and s.pending_analysis() == [] and sent == []
    turn = s.r.entries[FIRST].turns[-1]
    assert (turn.message, turn.action) == (text, "PARTIAL")


@pytest.mark.parametrize("text", ["모르는 고객에게 안내함", "누락이 없음을 확인함", "모르겠습니다\n안내문을 만듦"])
def test_answer_with_an_unknown_word_is_a_line(text):
    s, _ = live()
    s.run(FIRST, "goals", goals=goals_of("재고 정리"))
    s.run(FIRST, text=text)
    assert [line.text for line in s.r.lines] == text.split("\n")


def test_linked_competency_is_checked_again():
    note = {"name": SHARING, "reason": "정비", "comment": "재고표를 정비했습니다."}
    s, _ = live(
        places((1, 1), (2, 2), (3, 2)),
        analysis("재고표를 정비했습니다.", competencies=[note]), analysis("분류했습니다.", "만들었습니다."),
    )  # fmt: skip
    with_goals(s, *goals_of("재고 정리", "신청서 점검"))
    s.run(FIRST, "sort", MEMO)
    for key in s.r.slots:
        s.run(key, "analyze")
        s.run(key, "accept")
    s.run(SHARING, "link", source=FIRST)
    s.run(SHARING, "accept")
    moved(s, "재고표를 정비함", s.r.goals[1].id)
    assert s.r.entries[SHARING].status == "NEEDS_REVIEW"
    assert s.r.entries[SHARING].source in s.r.experiences


def test_pasting_again_starts_the_cards_over():
    s, _ = written(answers=[analysis("재고표를 정비했습니다."), places((1, 1))])
    s.run(FIRST, text="제가 재고표 양식도 정했습니다.")
    s.run(FIRST, "grade", "A")
    s.run(SECOND, "edit", "반려 사유를 분류했습니다. 직접 고쳤습니다.")
    s.run(THIRD, "leave")
    goals = list(s.r.goals)

    s.run(FIRST, "sort", "- 선반을 정리함")

    assert s.r.goals == goals and placed(s) == [("선반을 정리함", "재고 정리")]
    for key in s.r.slots:
        entry, x = s.r.entries[key], work(s, key)
        assert (entry.body, entry.turns, entry.grade, entry.status, entry.edited) == ("", [], None, "EDITING", False)
        assert (x.action, x.actual, x.analysis, x.items, x.unread) == ("", "", None, [], [])
    assert work(s, FIRST).said == ["선반을 정리함", ""] and work(s, SECOND).said == []
    assert s.pending_analysis() == [FIRST]


def test_pasting_again_keeps_competencies_whole():
    s = with_goals(ReviewService(), *goals_of("재고 정리", "신청서 점검"))
    s.run(FIRST, text="제가 가상 공방 재고표에 새 도구를 처음 적용하고 변경 사항을 참여자에게 공유해 정리 시간이 줄었습니다.")
    s.run(FIRST, "analyze")
    s.run(FIRST, "accept")
    s.run(SECOND, "leave")
    s.run(SHARING, "link", source=FIRST)
    s.run(SHARING, "accept")
    s.run(O, "overall")
    s.run(FIRST, "sort", "- 재고표를 정비함")
    entries = s.r.entries
    assert entries[SHARING].source == entries[FIRST].source
    assert entries[SHARING].status == entries[O].status == "NEEDS_REVIEW"


@pytest.mark.parametrize("change", ["더하기", "옮겨 오기", "고치기"])
def test_new_line_opens_a_skipped_card(change):
    s, _ = written()
    s.run(FIRST, "leave")
    if change == "더하기":
        added = WorkLine(text="창고를 정리함", place=s.r.goals[0].id)
        s.run(FIRST, "lines", lines=[*s.r.lines, added])
    elif change == "옮겨 오기":
        moved(s, s.r.lines[1].text, s.r.goals[0].id)
    else:
        lines = [WorkLine(**line.model_dump()) for line in s.r.lines]
        lines[0].text = "재고표를 새로 만듦"
        s.run(FIRST, "lines", lines=lines)
    assert s.r.entries[FIRST].status == "EDITING"
    assert FIRST in s.pending_analysis()


def test_skipped_card_stays_when_nothing_is_added():
    s, _ = written()
    s.run(FIRST, "leave")
    s.run(FIRST, "lines", lines=[WorkLine(**line.model_dump()) for line in s.r.lines])
    moved(s, s.r.lines[1].text, s.r.goals[2].id)
    assert s.r.entries[FIRST].status == "SKIPPED"
    moved(s, s.r.lines[0].text, UNUSED_SLOT)
    assert s.r.entries[FIRST].status == "SKIPPED" and FIRST not in s.pending_analysis()


def test_restored_goal_keeps_one_work():
    """역량이 쓰는 목표를 지웠다가 옛 목록으로 되살립니다."""
    s, _ = written(answers=[analysis("재고표를 정비했습니다.")])
    goals = [Goal(**goal.model_dump()) for goal in s.r.goals]
    s.run(SHARING, "link", source=FIRST)
    linked = work(s, FIRST).id
    s.run(FIRST, "goals", goals=goals[1:])
    assert linked in s.r.experiences
    s.run(FIRST, "goals", goals=goals)
    assert work(s, FIRST).id == linked
    assert [x.id for x in s.r.experiences.values() if x.goal_id == goals[0].id] == [linked]
    # 줄은 '확인'에 있으므로 옛 글이 남지 않고, 다시 옮기면 다시 분석한다
    assert s.r.entries[FIRST].body == "" and quotes(s, FIRST) == []
    moved(s, "재고표를 정비함", goals[0].id)
    assert s.pending_analysis() == [FIRST]
    s.run(FIRST, "analyze")
    assert "재고표를 정비했습니다." in s.r.entries[FIRST].body


def test_left_out_card_is_not_analyzed():
    s, _ = live(places((1, 1), (2, 2), (3, 2)))
    with_goals(s, *goals_of("재고 정리", "신청서 점검"))
    s.run(FIRST, "sort", MEMO)
    s.run(FIRST, "leave")
    assert s.pending_analysis() == [SECOND]
    s.run(FIRST, "reopen")
    assert s.pending_analysis() == [FIRST, SECOND]


def test_mock_keeps_the_conversation_after_lines_change():
    training = Goal(text="교육 참여 40명 이상", name="교육 참여", target="40", unit="명")
    s = with_goals(ReviewService(), training)
    s.run(FIRST, "sort", "- 교육 자료를 만듦")
    assert quotes(s, FIRST) == ["교육 자료를 만듦"]
    s.run(FIRST, text="제가 가상 교육 자료를 만들었고 목표 40명 중 28명이 참여했습니다.")
    s.run(FIRST, text="원인은 홍보가 늦은 것이고, 대응으로 안내문을 보냈고, 앞으로 한 달 전에 알리겠습니다.")
    cells = ("actual", "cause")
    told = work(s, FIRST).model_dump(include=cells)
    assert told["actual"] == "28" and "홍보가 늦은" in told["cause"]
    s.run(FIRST, "lines", lines=[*s.r.lines, WorkLine(text="강의를 함", place=training.id)])
    assert work(s, FIRST).model_dump(include=cells) == told
    s.run(FIRST, "analyze")
    assert all(text in s.r.entries[FIRST].body for text in ("28명", "홍보가 늦은", "안내문을 보냈고", "강의를 했습니다"))


@pytest.mark.parametrize("reason", ["홍보가 늦었습니다.", "홍보가 2주 늦었습니다."])
@pytest.mark.parametrize("first", ["28명이 참여했습니다.", "제가 가상 교육 자료를 만들었고 목표 40명 중 28명이 참여했습니다."])
def test_mock_answer_before_the_analysis_is_not_lost(first, reason):
    training = Goal(text="교육 참여 40명 이상", name="교육 참여", target="40", unit="명")
    s = with_goals(ReviewService(), training)
    s.run(FIRST, "sort", "- 교육 자료를 만듦")
    # 화면은 분석을 기다리는 동안 적은 답을 분석보다 먼저 보낸다
    s.run(FIRST, text=first)
    s.run(FIRST, text=reason)
    s.run(FIRST, "analyze")
    assert s.pending_analysis() == [] and work(s, FIRST).actual == "28"
    assert reason in s.r.entries[FIRST].body and "28명" in s.r.entries[FIRST].body


# 줄 바꾸기


def test_lines_are_added_changed_and_removed():
    s, _ = written()
    first, _, third = s.r.lines
    s.run(FIRST, "lines", lines=[
        WorkLine(id=first.id, text="재고표를 두 번 정비함", place=first.place, periods="1분기"),
        WorkLine(text="선반을 정리함", place=first.place, periods="올해"),
        third.model_copy(),
    ])  # fmt: skip
    assert quotes(s, FIRST) == ["재고표를 두 번 정비함", "선반을 정리함"]
    assert quotes(s, SECOND) == []
    # 기간은 서버가 읽은 값만 쓴다
    assert [line.periods for line in s.r.lines] == ["", "", ""]
    assert s.r.lines[0].id == first.id and all(line.id for line in s.r.lines)
    assert s.r.entries[THIRD].status == "CONFIRMED"


def test_same_list_changes_nothing():
    s, _ = written()
    before = snapshot(s)
    s.run(FIRST, "lines", lines=[line.model_copy() for line in s.r.lines])
    assert snapshot(s) == before


@pytest.mark.parametrize("bad", [
    [WorkLine(text="가", place="없는 목표")], [WorkLine(id="a", text="가", place=ASK_PLACE)] * 2,
    [WorkLine(text="계좌 110-1234-567890 정리", place=ASK_PLACE)],
    [WorkLine(text="가" * 1000, place=ASK_PLACE) for _ in range(11)],
])  # fmt: skip
def test_bad_lines_change_nothing(bad):
    s, _ = written()
    before = snapshot(s)
    with pytest.raises(ValueError):
        s.run(FIRST, "lines", lines=bad)
    assert snapshot(s) == before


def test_corrected_line_stays_corrected():
    s, _ = written()
    x = work(s, FIRST)
    x.said = ["재고표를 6번 정비함", "", "6번으로 정정합니다."]
    s.run(FIRST, "lines", lines=[*s.r.lines, WorkLine(text="선반을 정리함", place=s.r.goals[0].id)])
    assert work(s, FIRST).said == ["재고표를 6번 정비함", "선반을 정리함", "", "6번으로 정정합니다."]


# 민감정보와 하향 평가


def test_personal_information_never_reaches_the_ai():
    s, sent = live(places((1, 1)))
    with_goals(s, *goals_of("재고 정리"))
    s.run(FIRST, "sort", "- 재고표를 정비함 010-1234-5678")
    assert "1234" not in json.dumps(sent[0][0]) and "전화번호 1개" in s.notice
    before = snapshot(s)
    with pytest.raises(ValueError):
        s.run(FIRST, "sort", "- 계좌 110-1234-567890을 정리함")
    assert snapshot(s) == before and len(sent) == 1


@pytest.mark.parametrize("text", ["", " \n", "---"])
def test_empty_memo_is_refused(text):
    s, sent = live()
    with pytest.raises(ValueError, match="메모"):
        s.run(FIRST, "sort", text)
    assert sent == []


def test_too_long_line_is_refused():
    s, _ = live()
    with pytest.raises(ValueError, match="1,000자"):
        s.run(FIRST, "sort", f"목표: 가\n- {'가나 ' * 400}")


def downward(stage="하향 2차"):
    s, sent = live(places((1, 1)), places((1, 1)))
    s.run(FIRST, "role", LEAD_ROLE)
    s.run(FIRST, "stage", stage)
    return s, sent


OPINION = "피평가자가 재고표를 정비해 누락을 줄였습니다."


def test_reference_text_is_refused_in_second_stage():
    s, sent = downward()
    s.run(FIRST, "reference", OPINION)
    with_goals(s, *goals_of("재고 정리"))
    with pytest.raises(ValueError, match=REFERENCE_MESSAGE):
        s.run(FIRST, "sort", f"- 안내문을 고침\n- {OPINION}")
    with pytest.raises(ValueError, match=REFERENCE_MESSAGE):
        s.run(FIRST, "lines", lines=[WorkLine(text=OPINION, place=s.r.goals[0].id)])
    assert s.r.lines == [] and sent == []


def test_downward_memo_is_checked_like_the_old_paste():
    s, _ = downward("하향 1차")
    with_goals(s, *goals_of("재고 정리"))
    with pytest.raises(ValueError, match=TRAIT_MESSAGE):
        s.run(FIRST, "sort", "- 피평가자는 성실한 성격입니다.")
    s.run(FIRST, "sort", "- 대리가 재고표를 정비했습니다.")
    assert TITLE_GUIDE in s.notice


# API


@pytest.fixture
def client():
    browser = TestClient(api.app)
    browser.get("/api/review")
    return browser


def send(client, op, key=FIRST, expected=200, **body):
    res = client.post("/api/review", json={"key": key, "op": op, **body})
    assert res.status_code == expected, res.text
    return res.json()


def test_commands_over_the_api(client):
    send(client, "goals_read", text="재고 정리\n신청서 점검")
    lines = send(client, "sort", text="- 재고표를 정비함\n- 회의에 참석함")["review"]["lines"]
    assert [line["place"] == ASK_PLACE for line in lines] == [False, True]
    lines[1]["place"] = OFF_GOAL
    data = send(client, "lines", lines=[*lines, {"id": "", "text": "선반을 정리함", "place": UNUSED_SLOT}])
    assert list(data["review"]["entries"])[:3] == [FIRST, SECOND, THIRD]
    assert len({line["id"] for line in data["review"]["lines"]}) == 3
    assert data["pending_analysis"] == [FIRST, THIRD]


@pytest.mark.parametrize("op, body, expected", [
    ("sort", {"key": SECOND, "text": "가"}, 400), ("sort", {"text": "가", "lines": []}, 400),
    ("sort", {"text": "가", "source": "나"}, 400), ("lines", {}, 400), ("lines", {"lines": [], "text": "가"}, 400),
    ("lines", {"lines": [], "key": C[0]}, 400), ("lines", {"lines": [], "goals": []}, 400),
    ("goals", {"goals": [], "lines": []}, 400), ("chat", {"text": "가", "lines": []}, 400),
    ("lines", {"lines": [{"text": "", "place": ASK_PLACE}]}, 422), ("lines", {"lines": [{"text": "가"}]}, 422),
    ("lines", {"lines": [{"text": "가" * 1001, "place": ASK_PLACE}]}, 422),
])  # fmt: skip
def test_wrong_requests(client, op, body, expected):
    send(client, "goals_read", text="재고 정리\n신청서 점검")
    send(client, op, expected=expected, **body)


@pytest.mark.parametrize("op, body", [
    ("sort", {"text": "- 재고표를 정비함"}), ("lines", {"lines": [{"text": "가", "place": ASK_PLACE}]}),
])  # fmt: skip
def test_old_reviews_are_not_mixed(client, op, body):
    send(client, "import", text="- 제가 가상 재고표를 정비해 누락을 찾았습니다.")
    assert "새 리뷰" in send(client, op, expected=400, **body)["detail"]


def test_lines_are_not_logged(caplog):
    caplog.set_level("DEBUG")
    s, _ = live(places((1, 1)))
    with_goals(s, *goals_of("재고 정리"))
    s.run(FIRST, "sort", "- 재고표를 정비함")
    assert "purpose=sort" in caplog.text and "재고" not in caplog.text
