"""AI의 답이 사실 검사에 막혔을 때의 흐름입니다. 외부 요청은 없고 사례는 모두 가상입니다(#231)."""

import json

import httpx
import pytest
from provider_fakes import OpenAIFake

from review_chatbot.ai import llm
from review_chatbot.ai.config import Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.ai.schemas import SplitCase
from review_chatbot.domain.models import SECOND_STAGE, STAGES, C, O, P
from review_chatbot.services.review import ReviewService

FAKE = OpenAIFake()
SAID = "제가 가상 신청서 40건을 점검해 누락 3건을 발견했습니다."


def answer(comment="총 40건의 신청서를 점검했습니다.", **updates):
    return {
        "situation": "", "task": "", "team_action": "",
        "action": "신청서 40건을 점검했습니다.",
        "result": "누락 3건을 발견했습니다.",
        "conflict": False, "multiple": False, "reject": False,
        "competencies": [{"name": C[1], "reason": "점검", "comment": comment}],
        "title": "신청서 점검",
        "achievement": "누락 3건을 발견했습니다.",
        "comment": comment,
        "feedback": "점검한 양을 밝혔습니다.",
        **updates,
    }


BAD = answer("신청서 45건을 점검했습니다.")


def live(*answers, **settings):
    sent, queue = [], iter(answers)

    def handler(request):
        got = FAKE.sent(request)
        sent.append((json.loads(got.text), got.system))
        item = next(queue)
        return httpx.Response(item) if isinstance(item, int) else FAKE.answer(item)

    config = Settings(**{"provider": "openai", "key": "test-only", "retries": 0, **settings})
    return ReviewService(client=LLMClient(config, httpx.MockTransport(handler))), sent


def test_reworded_draft_is_accepted_at_once():
    s, sent = live(answer())
    s.run(P[0], text=SAID)
    assert "총 40건의 신청서" in s.r.entries[P[0]].body
    assert len(sent) == 1
    s.run(P[0], "confirm")


def test_blocked_answer_is_rewritten_once_with_the_reason():
    s, sent = live(BAD, answer())
    s.run(P[0], text=SAID)
    assert "총 40건" in s.r.entries[P[0]].body
    first, second = sent
    assert "rejected" not in first[0]
    assert "45건" in second[0]["rejected"]["reason"]
    assert "45건" in second[0]["rejected"]["text"]
    assert second[0]["input"] == first[0]["input"]
    assert "rejected" in second[1] and "rejected" not in first[1]
    assert s.ai.usage["attempts"] == 2


def test_twice_blocked_chat_keeps_the_answer_and_draft():
    both = "신청서 40건을 점검하고 명단 6부를 정리했습니다."
    s, sent = live(answer(), BAD, BAD, answer(both, action=both))
    s.run(P[0], text=SAID)
    s.run(P[0], "confirm")
    before = s.r.model_copy(deep=True)
    more = "제가 가상 명단 6부도 정리했습니다."
    assert s.run(P[0], text=more) == "PARTIAL"
    entry = s.r.entries[P[0]]
    assert (entry.body, entry.status) == (
        before.entries[P[0]].body,
        before.entries[P[0]].status,
    )
    turn = entry.turns[-1]
    assert turn.message == more
    assert "초안에 반영하지 못했습니다" in turn.reply and "45건" in turn.reply
    # 같은 답을 다시 보내도 AI에 다시 묻고, 저장한 답을 두 번 보내지 않습니다.
    s.run(P[0], text=more)
    assert sent[-1][0]["input"] == more
    assert "명단 6부" in s.r.entries[P[0]].body


def test_saved_answer_is_sent_with_the_next_one():
    s, sent = live(BAD, BAD, answer())
    s.run(P[0], text=SAID)
    assert s.r.entries[P[0]].body == ""
    s.run(P[0], text="점검은 직접 했습니다.")
    assert sent[-1][0]["input"] == f"{SAID}\n점검은 직접 했습니다."
    assert "40건" in s.r.entries[P[0]].body


def test_no_rewrite_without_time(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(llm, "monotonic", lambda: now[0])
    s, sent = live(BAD, answer())
    ask = s.ai.ask

    def slow(*args, **kw):
        result = ask(*args, **kw)
        now[0] += s.ai.config.timeout
        return result

    monkeypatch.setattr(s.ai, "ask", slow)
    assert s.run(P[0], text=SAID) == "PARTIAL"
    assert len(sent) == 1


def test_no_rewrite_over_the_call_limit():
    s, sent = live(BAD, answer(), session_limit=1)
    assert s.run(P[0], text=SAID) == "PARTIAL"
    assert len(sent) == 1
    assert s.r.entries[P[0]].turns[-1].message == SAID


@pytest.mark.parametrize("second", [400, 503])
def test_failed_rewrite_still_keeps_the_answer(second):
    s, _ = live(BAD, second)
    assert s.run(P[0], text=SAID) == "PARTIAL"
    assert "45건" in s.r.entries[P[0]].turns[-1].reply


def test_correction_of_a_saved_answer_drops_its_old_number():
    fixed = answer(result="누락 4건을 발견했습니다.", achievement="누락 4건을 발견했습니다.")
    s, sent = live(BAD, BAD, answer(), fixed)
    s.run(P[0], text=SAID)
    s.run(P[0], text="누락은 3건이 아니라 4건입니다.")
    assert len(sent) == 4
    assert "4건" in s.r.entries[P[0]].achievement


def test_input_refused_on_rewrite_is_not_saved():
    s, _ = live(BAD, answer(reject=True))
    before = s.r.model_copy(deep=True)
    with pytest.raises(ValueError):
        s.run(P[0], text=SAID)
    assert s.r == before


@pytest.mark.parametrize("updates", [{"reject": True}, {"multiple": True}])
def test_refused_input_is_not_retried_or_saved(updates):
    s, sent = live(answer(**updates))
    before = s.r.model_copy(deep=True)
    with pytest.raises(ValueError):
        s.run(P[0], text=SAID)
    assert len(sent) == 1 and s.r == before


def test_correction_drops_the_old_number():
    fixed = answer(result="누락 4건을 발견했습니다.", achievement="누락 4건을 발견했습니다.")
    stale = answer(result="누락 4건을 발견했습니다.")
    s, sent = live(answer(), stale, fixed)
    s.run(P[0], text=SAID)
    s.run(P[0], text="누락은 3건이 아니라 4건입니다.")
    assert len(sent) == 3
    entry = s.r.entries[P[0]]
    assert "4건" in entry.achievement and "3건" not in entry.achievement
    with pytest.raises(ValueError):
        s.run(P[0], "edit", "신청서 40건을 점검해 누락 3건을 발견했습니다.")
    s.run(P[0], "edit", "신청서를 모두 40건 점검했고 누락 4건을 찾았습니다.")


def test_revision_is_rewritten_once_then_refused():
    bad = {"body": "신청서 45건을 점검했습니다.", "reason": ""}
    good = {"body": "40건의 신청서를 점검했습니다.", "reason": ""}
    s, sent = live(answer(), bad, good, bad, bad)
    s.run(P[0], text=SAID)
    s.run(P[0], "revise", "간결하게")
    assert s.r.entries[P[0]].proposal == good["body"]
    before = s.r.model_copy(deep=True)
    with pytest.raises(ValueError, match="45건"):
        s.run(P[0], text="간결하게 다듬어 주세요")
    assert s.r == before and len(sent) == 5


def test_feedback_and_overall_are_rewritten_once():
    s, sent = live(
        answer(),
        {"body": "5월 기록을 보완하세요."}, {"body": "점검 방법을 보완하세요."},
        {"body": "신청서 45건을 점검했습니다."}, {"body": "신청서 40건을 점검했습니다."},
    )
    s.run(P[0], text=SAID)
    s.run(P[0], "feedback")
    assert s.r.entries[P[0]].feedback.suggestion == "점검 방법을 보완하세요."
    s.run(P[0], "confirm")
    s.run(C[1], "link", source=P[0])
    s.run(C[1], "confirm")
    s.run(O, "overall")
    assert "40건" in s.r.entries[O].body and "45건" not in s.r.entries[O].body
    assert len(sent) == 5


def imported(*answers):
    quote = "신청서 점검: 제가 가상 신청서 40건을 점검해 누락 3건을 발견함"
    case = {
        "title": "신청서 점검", "action": "신청서 40건을 점검",
        "result": "누락 3건을 발견함", "source_quote": quote,
    }
    s, sent = live({"cases": [case], "reject": False}, *answers)
    s.run(P[0], "import", "- " + quote)
    return s, sent


def test_imported_work_is_checked_against_the_memo():
    s, sent = imported(BAD, answer())
    s.run(P[0], "analyze")
    assert "총 40건" in s.r.entries[P[0]].body and len(sent) == 3


def test_saved_answer_survives_the_analysis():
    more = "제가 가상 명단 6부도 정리했습니다."
    s, sent = imported(BAD, BAD, answer(), answer())
    assert s.run(P[0], text=more) == "PARTIAL"
    s.run(P[0], "analyze")
    s.run(P[0], text="점검은 직접 했습니다.")
    assert more in sent[-1][0]["input"]


def test_twice_blocked_import_analysis_changes_nothing():
    s, _ = imported(BAD, BAD)
    before = s.r.model_copy(deep=True)
    with pytest.raises(ValueError, match="45건"):
        s.run(P[0], "analyze")
    assert s.r == before


def test_number_only_result_fields_pass():
    s, _ = live(
        answer(
            action="모집 안내를 보냈습니다.", result="설명회 실적은 28명입니다.",
            goal="40", actual="28", unit="명",
            comment="모집 안내를 보냈습니다.", achievement="설명회 실적은 28명입니다.",
            competencies=[], title="설명회 모집",
        )
    )
    s.run(P[0], text="가상 설명회 모집 목표 40, 실적 28명입니다. 제가 모집 안내를 보냈습니다.")
    x = s.r.experiences[s.r.entries[P[0]].source]
    assert (x.goal, x.actual, x.unit) == ("40", "28", "명")


def test_downward_copy_of_first_opinion_is_rewritten():
    copied = "피평가자는 신청서 40건을 점검하며 절차를 빠짐없이 확인했습니다."
    own = "피평가자는 총 40건의 신청서를 점검했습니다."
    s, sent = live(answer(copied, competencies=[]), answer(own, competencies=[]))
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", SECOND_STAGE)
    s.run(P[0], "reference", copied)
    s.run(P[0], text=SAID.replace("제가", "피평가자가"))
    assert own in s.r.entries[P[0]].body and len(sent) == 2


def test_saved_answer_survives_a_conflict():
    more = "제가 가상 명단 6부도 정리했습니다."
    s, sent = live(answer(), BAD, BAD, answer(conflict=True), answer())
    s.run(P[0], text=SAID)
    s.run(P[0], text=more)
    s.run(P[0], text="누락은 3건인지 4건인지 모르겠습니다.")
    s.run(P[0], text="누락 3건이 맞습니다.")
    assert more in sent[-1][0]["input"]


def test_blocked_first_answer_can_be_written_by_hand():
    s, _ = live(BAD, BAD)
    s.run(P[0], text=SAID)
    s.run(P[0], "contribution", "가상 접수 업무에 도움이 됐습니다.")
    s.run(P[0], "edit", "신청서 40건을 점검했습니다.")
    assert s.r.entries[P[0]].body == "신청서 40건을 점검했습니다."


def test_long_wrong_number_is_not_sent_back_as_personal_data():
    s, sent = live(answer("신청서 1,234,567,890원을 점검했습니다."), answer())
    s.run(P[0], text=SAID)
    assert len(sent) == 2 and "40건" in s.r.entries[P[0]].body


def test_numbers_in_an_activity_list_count_as_what_the_user_wrote():
    s, sent = live(answer())
    assert s.run(P[0], text="- 가상 신청서 40건 점검\n- 누락 3건 확인") == "ASK"
    assert not sent
    s.run(P[0], text="제가 신청서를 점검해 누락을 발견했습니다.")
    assert "40건" in s.r.entries[P[0]].body


# 실제 AI가 가상 메모를 맞게 나눈 답인데 예전 검사가 거절한 모양입니다(#230).
@pytest.mark.parametrize(
    ("stage", "quote", "fields"),
    [
        (
            STAGES[0],
            "신입 사원 대상 응대 교육 자료 1부를 만들어 3회 진행했고 18명이 참석했습니다.",
            {"action": "응대 교육 자료 1부를 만들어 3회 진행했습니다.", "result": "18명이 참석했습니다."},
        ),
        (
            STAGES[1],
            "피평가자가 가상 협력사 점검 목표 20곳 중 16곳을 점검했습니다. 저는 기준 2개를 정해 주었습니다.",
            {
                "action": "피평가자는 가상 협력사 16곳을 점검했습니다.",
                "team_action": "평가자는 기준 2개를 정해 주었습니다.",
                "goal": "20", "actual": "16", "unit": "곳",
            },
        ),
    ],
)
def test_reworded_split_is_accepted(stage, quote, fields):
    case = {"title": "가상 업무", "source_quote": quote, **fields}
    s, _ = live({"cases": [case], "reject": False})
    if stage != STAGES[0]:
        s.run(P[0], "role", "직책자")
        s.run(P[0], "stage", stage)
    s.run(P[0], "import", "- " + quote)
    x = s.r.experiences[s.r.import_ids[0]]
    assert x.action == fields["action"]


@pytest.mark.parametrize(
    "fields",
    [
        {"action": "신청서 45건을 점검했습니다."},
        {"action": "신청서 점검을 주도했습니다."},
        {"action": "5월에 신청서 40건을 점검했습니다."},
        {"action": "신청서 40건을 점검했습니다.", "result": "오류가 줄었습니다."},
    ],
)
def test_split_with_invented_fact_is_refused(fields):
    quote = "제가 가상 신청서 40건을 점검했습니다."
    s, sent = live({"cases": [{"title": "신청서 점검", "source_quote": quote, **fields}], "reject": False})
    before = s.r.model_copy(deep=True)
    with pytest.raises(ValueError):
        s.run(P[0], "import", "- " + quote)
    assert s.r == before and len(sent) == 1


@pytest.mark.parametrize(
    "fields",
    [{"actual": "2, 3, 2", "unit": "회"}, {"goal": "50", "actual": "7", "unit": "회"}],
)
def test_wrong_goal_cells_are_emptied_without_losing_the_memo(fields):
    quote = "4월 가상 재고 실사 2회, 5월 재고 실사 3회, 6월 재고 실사 2회를 직접 했습니다."
    case = {"title": "재고 실사", "action": quote, "source_quote": quote, **fields}
    s, _ = live({"cases": [case], "reject": False})
    s.run(P[0], "import", "- " + quote)
    x = s.r.experiences[s.r.import_ids[0]]
    assert (x.goal, x.actual, x.unit) == ("", "", "")
    assert x.action == quote


COUNTED = "제가 가상 반납 기록을 대조해 누락 7건을 찾았습니다."
CONFLICT = "수치가 충돌합니다. 맞는 값을 ‘누락은 9건으로 정정합니다.’처럼 입력하세요."


def counted(n, **updates):
    own, found = "반납 기록을 대조했습니다.", f"누락 {n}건을 찾았습니다."
    fields = {"action": own, "result": found, "achievement": found, "competencies": []}
    return answer(own, **(fields | updates))


def work(s):
    return s.r.experiences[s.r.entries[P[0]].source]


@pytest.mark.parametrize(
    "fixes",
    [
        ("5건으로 정정합니다.", "4건으로 정정합니다."),
        ("5건으로 정정합니다.", "누락은 4건으로 정정합니다."),
        ("누락은 5건이 맞습니다.", "4건으로 정정합니다."),
        ("7건이 아니라 5건입니다.", "5건이 아니라 4건입니다."),
    ],
)
def test_second_correction_is_applied(fixes):
    s, sent = live(counted(7), counted(5), counted(4))
    for text in (COUNTED, *fixes):
        s.run(P[0], text=text)
    assert s.r.entries[P[0]].achievement == "누락 4건을 찾았습니다."
    assert work(s).said == [COUNTED.replace("7건", "4건")]
    assert len(sent) == 3


def test_corrected_number_is_no_longer_evidence():
    s, _ = live(counted(7), counted(5), counted(5), counted(4))
    for text in (COUNTED, "5건으로 정정합니다.", "누락은 4건으로 정정합니다."):
        s.run(P[0], text=text)
    assert s.r.entries[P[0]].achievement == "누락 4건을 찾았습니다."


def test_second_correction_of_amount_is_applied():
    def cost(amount):
        text = f"안내판 제작 비용 {amount}을 정리했습니다."
        return answer(text, action=text, result="", achievement="", competencies=[])

    s, _ = live(cost("5만원"), cost("3만원"), cost("20,000원"))
    for text in (
        "제가 안내판 제작 비용 5만원을 정리했습니다.",
        "3만원으로 정정합니다.",
        "20,000원으로 정정합니다.",
    ):
        s.run(P[0], text=text)
    assert work(s).said == ["제가 안내판 제작 비용 20,000원을 정리했습니다."]


def test_other_fact_next_to_a_correction_is_kept():
    both = "반납 기록을 대조했습니다. 안내문도 새로 만들었습니다."
    s, _ = live(counted(7), counted(5, action=both), counted(4, action=both))
    for text in (COUNTED, "5건으로 정정하고 안내문도 새로 만들었습니다.", "4건으로 정정합니다."):
        s.run(P[0], text=text)
    assert [t.strip() for t in work(s).said] == [
        COUNTED.replace("7건", "4건"),
        "안내문도 새로 만들었습니다.",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "누락은 9건이었습니다.",
        "9건이었습니다.",
        "다시 세어 보니 누락은 9건이었습니다.",
        "7건 말고 9건입니다.",
    ],
)
def test_changed_number_without_correction_is_asked(text):
    s, sent = live(counted(7), counted(9))
    s.run(P[0], text=COUNTED)
    s.run(P[0], text=text)
    entry = s.r.entries[P[0]]
    assert work(s).conflict and entry.turns[-1].reply == CONFLICT
    assert entry.achievement == "누락 7건을 찾았습니다."
    assert work(s).said == [COUNTED]
    assert len(sent) == 2
    with pytest.raises(ValueError):
        s.run(P[0], "confirm")


@pytest.mark.parametrize(
    ("text", "n"),
    [
        ("9건입니다.", 9),
        ("누락은 9건이에요.", 9),
        ("누락은 9건으로 정정합니다.", 9),
        ("누락은 7건이 맞습니다.", 7),
    ],
)
def test_answer_to_the_conflict_question_is_applied(text, n):
    s, _ = live(counted(7), counted(9), counted(n))
    for t in (COUNTED, "누락은 9건이었습니다.", text):
        s.run(P[0], text=t)
    assert not work(s).conflict
    assert s.r.entries[P[0]].achievement == f"누락 {n}건을 찾았습니다."


@pytest.mark.parametrize(
    ("text", "result"),
    [
        ("제가 안내문 9건을 만들었습니다.", "누락 7건을 찾았습니다. 안내문 9건을 만들었습니다."),
        ("제가 안내문 9건을 만들었습니다.", "안내문 9건을 만들었습니다."),
        ("누락 5건을 더 찾았습니다.", "누락 7건을 찾고 5건을 더 찾았습니다."),
        ("그 뒤 누락이 2건으로 줄었습니다.", "누락이 2건으로 줄었습니다."),
        ("누락은 일곱 건이었습니다.", "누락 7건을 찾았습니다."),
    ],
)
def test_new_fact_with_a_number_is_not_a_conflict(text, result):
    s, _ = live(counted(7), counted(7, result=result, achievement=result))
    s.run(P[0], text=COUNTED)
    s.run(P[0], text=text)
    assert not work(s).conflict
    assert s.r.entries[P[0]].achievement == result


@pytest.mark.parametrize(
    ("text", "changed"),
    [("실제 신청은 40명이었습니다.", {"actual": "40"}), ("목표는 60명이었습니다.", {"goal": "60"})],
)
def test_changed_goal_or_actual_without_correction_is_asked(text, changed):
    own = "별자리 교실을 모집했습니다."
    base = {"action": own, "result": "", "achievement": "", "competencies": []}
    base |= {"goal": "50", "actual": "35", "unit": "명"}
    s, _ = live(answer(own, **base), answer(own, **(base | changed)))
    s.run(P[0], text=f"제가 {own} 목표 50명 중 실제 35명만 신청했습니다.")
    s.run(P[0], text=text)
    assert work(s).conflict
    assert (work(s).goal, work(s).actual) == ("50", "35")


def test_answer_without_a_number_keeps_the_first_number():
    s, _ = live(counted(7), counted(9), counted(7))
    for t in (COUNTED, "누락은 9건이었습니다.", "잘 모르겠습니다."):
        s.run(P[0], text=t)
    assert s.r.entries[P[0]].achievement == "누락 7건을 찾았습니다."


def test_imported_work_is_corrected_twice_and_asked_once():
    split = dict.fromkeys(SplitCase.model_fields, "") | {
        "title": "반납 기록 점검",
        "action": "반납 기록을 대조했습니다.",
        "result": "누락 7건을 찾았습니다.",
        "source_quote": COUNTED,
    }
    s, _ = live(
        {"cases": [split], "reject": False}, counted(7), counted(5), counted(4), counted(9)
    )
    s.run(P[0], "import", COUNTED)
    s.run(P[0], "analyze")
    for t in ("5건으로 정정합니다.", "4건으로 정정합니다."):
        s.run(P[0], text=t)
    assert s.r.entries[P[0]].achievement == "누락 4건을 찾았습니다."
    s.run(P[0], text="누락은 9건이었습니다.")
    assert work(s).conflict and "4건" in s.r.entries[P[0]].achievement


def test_downward_change_without_correction_is_asked():
    def observed(n):
        own = "피평가자는 반납 기록을 대조했습니다."
        found = f"누락 {n}건을 찾았습니다."
        return answer(own, action=own, result=found, achievement=found, competencies=[])

    s, _ = live(observed(7), observed(9), observed(9))
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", "하향 1차")
    s.run(P[0], text="피평가자가 가상 반납 기록을 대조해 누락 7건을 찾았습니다.")
    s.run(P[0], text="누락은 9건이었습니다.")
    assert work(s).conflict
    s.run(P[0], text="누락은 9건으로 정정합니다.")
    assert not work(s).conflict and "9건" in s.r.entries[P[0]].achievement


# 충돌을 묻고 답하는 동안 함께 적은 사실은 지키고, 달라지지 않은 수치는 묻지 않습니다.
MISSED = "제가 별자리 교실을 모집했습니다. 목표 50명 중 실제 35명만 신청했습니다."
LED = {"action": "반납 기록 대조를 총괄했습니다."}


def recruit(goal="50", actual="35", unit="명", own="별자리 교실을 모집했습니다.", **updates):
    fields = {"action": own, "result": "", "achievement": "", "competencies": []}
    fields |= {"goal": goal, "actual": actual, "unit": unit}
    return answer(own, **(fields | updates))


@pytest.mark.parametrize(
    ("text", "result", "extra", "kept"),
    [
        ("5건으로 정정하고 안내문은 3부입니다.", "누락 5건을 찾았습니다. 안내문은 3부입니다.", {}, "3부"),
        ("6월 누락은 5건으로 정정합니다.", "6월 누락 5건을 찾았습니다.", {}, "6월"),
        ("7월이고 5건으로 정정합니다.", "7월에 누락 5건을 찾았습니다.", {}, "7월"),
        ("5건으로 정정하고 제가 총괄했습니다.", "누락 5건을 찾았습니다.", LED, "총괄"),
        # 수치 앞의 말이 항목 이름이 아니면 정정 구절과 함께 빼지 않습니다.
        ("제가 총괄했고 7건이 아니라 5건입니다.", "누락 5건을 찾았습니다.", LED, "총괄"),
    ],
)
def test_short_fact_next_to_a_correction_is_kept(text, result, extra, kept):
    s, _ = live(counted(7), counted(5, result=result, achievement=result, **extra))
    s.run(P[0], text=COUNTED)
    s.run(P[0], text=text)
    assert s.r.entries[P[0]].achievement == result
    assert any(kept in t for t in work(s).said)


def test_change_told_as_a_trend_is_not_a_conflict():
    cause, response = "홍보가 늦었습니다.", "추가 안내를 보냈습니다."
    s, _ = live(recruit(), recruit(cause=cause), recruit(actual="40", cause=cause, response=response))
    for t in (MISSED, "홍보가 늦었기 때문입니다.", "추가 안내를 보내 신청이 40명으로 늘었습니다."):
        s.run(P[0], text=t)
    x = work(s)
    assert not x.conflict and (x.actual, x.response) == ("40", response)


def test_number_moved_to_the_goal_is_not_a_conflict():
    s, _ = live(recruit(goal="", actual="50"), recruit())
    s.run(P[0], text="제가 별자리 교실을 50명 모집했습니다.")
    s.run(P[0], text="50명은 목표이고 실제 신청은 35명입니다.")
    x = work(s)
    assert not x.conflict and (x.goal, x.actual) == ("50", "35")


def test_same_amount_in_another_unit_is_not_a_conflict():
    own = "안내판을 만들었습니다."
    s, _ = live(recruit("5", "3", "만원", own), recruit("50000", "30000", "원", own))
    s.run(P[0], text=f"제가 {own} 비용 목표 5만원 중 실제 3만원을 썼습니다.")
    s.run(P[0], text="목표 5만원, 실제 3만원입니다.")
    assert not work(s).conflict and work(s).actual == "30000"


@pytest.mark.parametrize("text", ["9건입니다.", "누락은 9건이었습니다."])
def test_same_reply_to_the_conflict_question_is_applied(text):
    s, sent = live(counted(7), counted(9), counted(9))
    for t in (COUNTED, text, text):
        s.run(P[0], text=t)
    assert len(sent) == 3 and not work(s).conflict
    assert s.r.entries[P[0]].achievement == "누락 9건을 찾았습니다."


def test_other_fact_in_a_questioned_answer_is_kept():
    both = "반납 기록을 대조했습니다. 안내문도 만들었습니다."
    s, sent = live(counted(7), counted(9, action=both), counted(9, action=both))
    for t in (COUNTED, "누락은 9건이었습니다. 안내문도 만들었습니다.", "9건으로 정정합니다."):
        s.run(P[0], text=t)
    said = "\n".join(work(s).said)
    assert "안내문도 만들었습니다." in said and "9건이었습니다" not in said
    assert "안내문도 만들었습니다." in sent[-1][0]["input"]


def test_bare_reply_to_the_question_drops_the_old_number():
    s, _ = live(counted(7), counted(9), counted(9))
    for t in (COUNTED, "누락은 9건이었습니다.", "9건입니다."):
        s.run(P[0], text=t)
    assert "7건" not in " ".join(work(s).said)


def test_item_name_does_not_stick_to_the_next_number():
    def returned(n):
        found = f"누락 {n}건을 찾았습니다. 2건은 반려했습니다."
        return counted(n, result=found, achievement=found)

    s, _ = live(counted(7), returned(5), returned(4))
    for t in (COUNTED, "누락은 5건으로 정정하고 2건은 반려했습니다.", "누락은 4건으로 정정합니다."):
        s.run(P[0], text=t)
    said = " ".join(work(s).said)
    assert "5건" not in said and "2건" in said


@pytest.mark.parametrize(
    "text",
    [
        "제가 찾은 것은 모두 9건이었습니다.",
        "제가 9건을 찾았습니다.",
        "누락은 9건이었습니다. 표기도 정정했습니다.",
        "네 맞습니다. 누락은 9건이었습니다.",
    ],
    ids=["own-total", "own-count", "other-correction", "agreed"],
)
def test_changed_number_is_asked_whatever_surrounds_it(text):
    s, _ = live(counted(7), counted(9))
    s.run(P[0], text=COUNTED)
    s.run(P[0], text=text)
    assert work(s).conflict and s.r.entries[P[0]].turns[-1].reply == CONFLICT


def test_number_given_as_a_correction_is_not_asked_again():
    s, _ = live(counted(7), counted(9))
    s.run(P[0], text=COUNTED)
    s.run(P[0], text="누락은 9건으로 정정합니다. 다시 세어도 9건이었습니다.")
    assert not work(s).conflict


# 정정이나 변화를 설명한 수치는 다시 묻지 않고, 물은 수치만 바꿉니다.
CHECKED = "제가 신청서 40건을 점검해 누락 7건을 찾았습니다."


def checked(forms, missed):
    action = f"신청서 {forms}건을 점검했습니다."
    return counted(missed, action=action)


@pytest.mark.parametrize(
    ("text", "result"),
    [
        (
            "누락은 5건으로 정정합니다. 그중 3건은 바로잡았습니다.",
            "누락 5건을 찾았습니다. 3건은 바로잡았습니다.",
        ),
        (
            "7건이 아니라 5건입니다. 안내문 3건도 만들었습니다.",
            "누락 5건을 찾았습니다. 안내문 3건을 만들었습니다.",
        ),
        (
            "5건으로 정정합니다. 3건은 처리하고 2건은 반려했습니다.",
            "누락 5건을 찾았습니다. 3건은 처리하고 2건은 반려했습니다.",
        ),
        (
            "그 뒤 누락이 2건으로 줄었습니다. 2건은 모두 담당자에게 알렸습니다.",
            "누락이 2건으로 줄었습니다. 2건은 담당자에게 알렸습니다.",
        ),
    ],
    ids=["corrected", "not-but", "two-more", "trend"],
)
def test_number_next_to_an_explained_change_is_not_asked(text, result):
    s, _ = live(counted(7), counted(5, result=result, achievement=result))
    s.run(P[0], text=COUNTED)
    s.run(P[0], text=text)
    assert not work(s).conflict
    assert s.r.entries[P[0]].achievement == result


def test_repeated_number_after_a_trend_is_not_asked():
    response = "추가 안내를 보냈습니다."
    s, _ = live(recruit(), recruit(actual="40", response=response))
    s.run(P[0], text=MISSED)
    s.run(P[0], text="추가 안내를 보내 신청이 40명으로 늘었습니다. 40명 모두 참석했습니다.")
    assert not work(s).conflict and work(s).actual == "40"


def test_another_item_changed_next_to_a_correction_is_still_asked():
    s, _ = live(checked(40, 7), checked(45, 4))
    s.run(P[0], text=CHECKED)
    s.run(P[0], text="신청서는 45건으로 정정합니다. 누락은 4건이었습니다.")
    assert work(s).conflict


@pytest.mark.parametrize(
    ("first", "reply", "answers", "other"),
    [
        (COUNTED, "2건을 더 찾아서 모두 9건입니다.", (counted(7), counted(9), counted(9)), "2건"),
        (
            COUNTED,
            "2건은 중복이었습니다. 9건입니다.",
            (
                counted(7),
                counted(9),
                counted(9, result="누락 9건을 찾았습니다. 2건은 중복이었습니다."),
            ),
            "2건",
        ),
        (CHECKED, "40건 중 9건입니다.", (checked(40, 7), checked(40, 9), checked(40, 9)), "40건"),
        (
            COUNTED,
            "안내문은 모두 3건이고 누락은 9건입니다.",
            (
                counted(7),
                counted(9),
                counted(9, result="누락 9건을 찾았습니다. 안내문은 3건입니다."),
            ),
            "3건",
        ),
    ],
    ids=["more", "duplicate", "out-of", "other-item"],
)
def test_only_the_asked_number_changes(first, reply, answers, other):
    s, _ = live(*answers)
    for t in (first, "누락은 9건이었습니다.", reply):
        s.run(P[0], text=t)
    said = " ".join(work(s).said)
    assert "9건" in s.r.entries[P[0]].achievement
    assert "7건" not in said and other in said
    assert "누락 2건" not in said and "누락 40건" not in said


@pytest.mark.parametrize(
    ("stage", "first", "fix", "old"),
    [
        (
            STAGES[0],
            "제가 반납 기록 대조를 주도해 누락 7건을 찾았습니다.",
            "주도한 게 아니라 지원했습니다.",
            "주도",
        ),
        (
            STAGES[0],
            "제가 6월에 반납 기록을 대조해 누락 7건을 찾았습니다.",
            "6월이 아니라 7월에 했습니다.",
            "6월",
        ),
        (
            STAGES[1],
            "피평가자가 반납 기록 대조를 주도해 누락 7건을 찾았습니다.",
            "주도한 게 아니라 지원했습니다.",
            "주도",
        ),
    ],
    ids=["role", "period", "downward-role"],
)
def test_fix_written_with_a_questioned_number_is_applied(stage, first, fix, old):
    who = "피평가자는 " if stage != STAGES[0] else ""
    before = f"{who}반납 기록 대조를 {'주도' if old == '주도' else '담당'}했습니다."
    after = f"{who}반납 기록 대조를 {'지원' if old == '주도' else '담당'}했습니다."
    s, _ = live(counted(7, action=before), counted(9, action=after), counted(9, action=after))
    if stage != STAGES[0]:
        s.run(P[0], "role", "직책자")
        s.run(P[0], "stage", stage)
    for t in (first, f"{fix} 누락은 9건이었습니다.", "9건입니다."):
        s.run(P[0], text=t)
    said = " ".join(work(s).said)
    assert not work(s).conflict and old not in said
    assert "9건" in s.r.entries[P[0]].achievement


def test_old_number_without_an_item_name_is_not_replaced_by_the_first_of_two():
    def unnamed(n, extra=""):
        found = f"{n}건을 찾았습니다.{extra}"
        return counted(n, result=found, achievement=found)

    # 어느 수치가 7건 자리인지 알 수 없어 답은 반영하지 못합니다(다시 쓰기까지 거절).
    both = unnamed(9, " 2건은 중복이었습니다.")
    s, _ = live(unnamed(7), unnamed(9), both, both, both)
    for t in ("제가 7건을 찾았습니다.", "누락은 9건이었습니다.", "2건은 중복이었습니다. 9건입니다."):
        s.run(P[0], text=t)
    assert work(s).said == ["제가 7건을 찾았습니다."]
    s.run(P[0], text="9건으로 정정합니다.")
    said = " ".join(work(s).said)
    assert not work(s).conflict and "제가 9건" in said and "제가 2건" not in said


# 정정한 메모와 물은 뒤의 답에서 수치를 반영하고, 본인의 역할과 다른 항목의 사실은 남깁니다.
def told(action):
    return answer(action, action=action, result="", achievement="", competencies=[], title="업무 정리")


@pytest.mark.parametrize(
    ("memo", "kept"),
    [
        ("제가 교육을 주도했습니다. 안내문 작성은 주도한 게 아니라 지원했습니다.", "제가 교육을 주도했습니다."),
        ("반납 기록 대조는 팀장이 주도한 게 아니라 제가 주도했습니다.", "제가 주도했습니다."),
        ("제가 3월이 아니라 4월에 신청을 받았습니다. 3월에는 안내문을 만들었습니다.", "3월에는"),
    ],
    ids=["role-in-two", "role-own", "period"],
)
def test_memo_that_says_not_this_but_that_keeps_its_facts(memo, kept):
    split = dict.fromkeys(SplitCase.model_fields, "") | {
        "title": "업무 정리", "action": memo, "source_quote": memo,
    }
    s, _ = live({"cases": [split], "reject": False}, told(memo), told(memo), told(memo))
    s.run(P[0], "import", memo)
    s.run(P[0], "analyze")
    for t in ("참가자가 만족했습니다.", "준비물도 챙겼습니다."):
        s.run(P[0], text=t)
    assert not work(s).unread
    assert kept in " ".join(work(s).said)


def test_fix_in_a_questioned_answer_keeps_the_own_role():
    led = "반납 기록 대조를 주도했습니다."
    s, _ = live(counted(7), *[counted(9, action=led)] * 3)
    for t in (
        COUNTED,
        "팀장이 주도한 게 아니라 제가 주도했습니다. 누락은 9건이었습니다.",
        "9건입니다.",
        "기록 정리도 직접 했습니다.",
    ):
        s.run(P[0], text=t)
    assert not work(s).unread and not work(s).conflict
    assert "제가 주도했습니다." in " ".join(work(s).said)
    assert s.r.entries[P[0]].achievement == "누락 9건을 찾았습니다."


@pytest.mark.parametrize(
    ("stage", "text"),
    [
        (STAGES[0], "맞는 값은 9건입니다."),
        (STAGES[1], "맞는 값은 9건입니다."),
        (STAGES[0], "다시 세어 보니 9건입니다."),
        (STAGES[0], "확인해 보니 9건이었습니다."),
        (STAGES[0], "정확히 9건입니다."),
        (STAGES[0], "아까 것은 틀렸고 9건입니다."),
    ],
    ids=["right-value", "right-value-downward", "recount", "checked", "exactly", "wrong-before"],
)
def test_words_before_the_number_still_answer_the_question(stage, text):
    s, _ = live(counted(7), counted(9), counted(9))
    if stage != STAGES[0]:
        s.run(P[0], "role", "직책자")
        s.run(P[0], "stage", stage)
    first = COUNTED if stage == STAGES[0] else COUNTED.replace("제가", "피평가자가")
    for t in (first, "누락은 9건이었습니다.", text):
        s.run(P[0], text=t)
    assert not work(s).unread and not work(s).conflict
    assert "7건" not in " ".join(work(s).said)
    assert s.r.entries[P[0]].achievement == "누락 9건을 찾았습니다."


@pytest.mark.parametrize(
    ("reply", "kept"),
    [
        ("안내문 9건도 만들었고 누락은 9건입니다.", "안내문 9건"),
        ("안내문은 9건이고 누락도 9건입니다.", "안내문은 9건"),
        ("누락은 9건이고 안내문 9건도 만들었습니다.", "안내문 9건"),
    ],
    ids=["other-first", "other-first-too", "other-last"],
)
def test_another_item_with_the_answered_number_keeps_it(reply, kept):
    found = "누락 9건을 찾았습니다. 안내문 9건을 만들었습니다."
    both = counted(9, result=found, achievement=found)
    s, _ = live(counted(7), counted(9), both, both)
    for t in (COUNTED, "누락은 9건이었습니다.", reply):
        s.run(P[0], text=t)
    said = " ".join(work(s).said)
    assert kept in said and "7건" not in said


@pytest.mark.parametrize(
    ("reply", "found"),
    [
        ("9건입니다.", "누락 9건을 찾았습니다. 9건을 바로잡았습니다."),
        ("9건입니다. 9건 모두 바로잡았습니다.", "누락 9건을 찾았습니다. 9건을 모두 바로잡았습니다."),
    ],
    ids=["bare", "repeated"],
)
def test_unnamed_answer_drops_the_old_number_when_the_ai_repeats_it(reply, found):
    both = counted(9, result=found, achievement=found)
    s, _ = live(counted(7), counted(9), both, both)
    for t in (COUNTED, "누락은 9건이었습니다.", reply):
        s.run(P[0], text=t)
    assert not work(s).unread and "7건" not in " ".join(work(s).said)


# 줄 끝의 감소 말은 다음 줄이 '목표', '계획'으로 시작해도 근거입니다.
CUT = "제가 신청 양식을 바꿔 접수 시간을 줄임"
BELOW = "목표 50명 중 실제 35명만 신청해 미달함"


def shortened(**updates):
    own, found = "신청 양식을 바꿨습니다.", "접수 시간을 줄였습니다."
    fields = {"action": own, "result": found, "achievement": found, "competencies": []}
    return answer(own, **(fields | updates))


@pytest.mark.parametrize(
    ("ending", "below"),
    [("줄임", BELOW), ("줄임", "계획 단계부터 참여함"), ("줄어듦", BELOW)],
    ids=["goal-line", "plan-line", "another-ending"],
)
def test_memo_line_ending_in_a_reduction_is_evidence(ending, below):
    memo = f"- 교실 모집: {CUT.removesuffix('줄임')}{ending}\n  {below}"
    numbers = {"goal": "50", "actual": "35", "unit": "명"} if below == BELOW else {}
    split = dict.fromkeys(SplitCase.model_fields, "") | {
        "title": "교실 모집",
        "action": "신청 양식을 바꿨습니다.",
        "result": "접수 시간을 줄였습니다.",
        "source_quote": memo,
        **numbers,
    }
    s, _ = live({"cases": [split], "reject": False})
    s.run(P[0], "import", memo)
    assert work(s).result == "접수 시간을 줄였습니다."


def test_goal_answer_after_a_reduction_is_applied():
    numbers = {"goal": "50", "actual": "35", "unit": "명"}
    late = shortened(cause="홍보가 늦었습니다.", **numbers)
    s, _ = live(shortened(), shortened(**numbers), *[late] * 4)
    for t in (CUT, "목표 50명 중 실제 35명만 신청함", "홍보가 늦었기 때문입니다."):
        s.run(P[0], text=t)
    x = work(s)
    assert not x.unread and (x.actual, x.cause) == ("35", "홍보가 늦었습니다.")


# 나중에 정정할 수 있는 말이 든 업무명은 초안 첫 문장에 쓰지 않습니다.
REASONS = {
    "cause": "홍보가 늦었습니다.",
    "response": "추가 안내를 보냈습니다.",
    "plan": "일찍 알리겠습니다.",
}


def titled(title, own, **updates):
    fields = {"action": own, "result": "", "achievement": "", "competencies": [], "title": title}
    fields |= {"goal": "50", "actual": "35", "unit": "명", **REASONS}
    return answer(own, **(fields | updates))


def analyzed_work(title, own, *answers, stage=STAGES[0]):
    """'업무명: 목표 미달' 메모를 가져와 분석한 뒤의 서비스입니다."""
    who = "제가" if stage == STAGES[0] else "피평가자가"
    memo = f"- {title}: 목표 50명 중 실제 35명만 신청해 미달함. {who} {own} " + " ".join(
        REASONS.values()
    )
    split = dict.fromkeys(SplitCase.model_fields, "") | {
        "title": title, "action": own, "source_quote": memo,
        "goal": "50", "actual": "35", "unit": "명", **REASONS,
    }
    s, _ = live({"cases": [split], "reject": False}, titled(title, own), *answers)
    if stage != STAGES[0]:
        s.run(P[0], "role", "직책자")
        s.run(P[0], "stage", stage)
    s.run(P[0], "import", memo)
    s.run(P[0], "analyze")
    return s


MONTH = "6월 별자리 교실 모집"
MOVED = ("7월 별자리 교실 모집", "7월에 별자리 교실을 모집했습니다.")
COUNT = "교실 3회 운영"
RECOUNTED = ("교실 4회 운영", "교실을 4회 운영했습니다.")
ROLE = "교실 모집 총괄"
HELPED = ("교실 모집 지원", "교실 모집을 지원했습니다.")


@pytest.mark.parametrize(
    ("stage", "title", "fix", "fixed", "old", "held"),
    [
        (STAGES[0], MONTH, "6월이 아니라 7월에 모집했습니다.", MOVED, "6월", True),
        (STAGES[0], MONTH, "7월로 정정합니다.", MOVED, "6월", False),
        (STAGES[1], MONTH, "7월로 정정합니다.", MOVED, "6월", False),
        (STAGES[0], MONTH, "7월에 모집했습니다.", MOVED, "6월", False),
        (STAGES[0], MONTH, "모집은 7월이었습니다.", MOVED, "6월", False),
        (STAGES[0], MONTH, "6월 말고 7월입니다.", MOVED, "6월", False),
        (STAGES[0], MONTH, "6월은 잘못 적었고 7월입니다.", MOVED, "6월", False),
        (STAGES[0], COUNT, "3회가 아니라 4회입니다.", RECOUNTED, "3회", True),
        (STAGES[0], COUNT, "4회 운영했습니다.", RECOUNTED, "3회", False),
        (STAGES[0], COUNT, "교실은 4회였습니다.", RECOUNTED, "3회", False),
        (STAGES[0], COUNT, "4회로 정정합니다.", RECOUNTED, "3회", True),
        (STAGES[0], ROLE, "총괄한 게 아니라 지원했습니다.", HELPED, "총괄", True),
        (STAGES[0], ROLE, "총괄하지 않고 지원했습니다.", HELPED, "총괄", False),
        (STAGES[0], ROLE, "총괄은 팀장이 했고 저는 지원했습니다.", HELPED, "총괄", False),
        (STAGES[0], ROLE, "제가 총괄한 것은 아닙니다.", HELPED, "총괄", False),
        (
            STAGES[0],
            "별자리 교실 모집",
            "별자리 교실이 아니라 별빛 교실입니다.",
            ("별빛 교실 모집", "별빛 교실을 모집했습니다."),
            "별자리",
            False,
        ),
    ],
)
def test_corrected_value_is_not_left_in_the_draft(stage, title, fix, fixed, old, held):
    own = "안내문을 보냈습니다."
    name, situation = fixed
    s = analyzed_work(title, own, *[titled(name, own, situation=situation)] * 8, stage=stage)
    # 수치를 물으면 같은 말을 한 번 더 답합니다.
    s.run(P[0], text=fix)
    if work(s).conflict:
        s.run(P[0], text=fix)
    entry = s.r.entries[P[0]]
    # 업무명은 정정해도 바뀌지 않아, 옛 값을 함께 적은 답은 develop처럼 반영을 보류하기도 합니다.
    assert bool(work(s).unread) is held
    assert old not in entry.achievement and old not in entry.body
    s.run(P[0], "confirm")


FIX_OTHER = "안내문은 6월이 아니라 7월에 만들었습니다."


@pytest.mark.parametrize(
    "own", ["안내문을 6월에 만들었습니다.", "안내문을 보냈습니다."], ids=["two-places", "one-place"]
)
@pytest.mark.parametrize(
    ("name", "situation"),
    [(MONTH, "6월에 별자리 교실을 모집했습니다."), ("별자리 교실 모집", "")],
    ids=["ai-keeps-month", "ai-drops-month"],
)
def test_fix_about_another_work_does_not_move_the_work_name(own, name, situation):
    later = titled(name, "7월에 안내문을 만들었습니다.", situation=situation)
    s = analyzed_work(MONTH, own, *[later] * 8)
    for t in (FIX_OTHER, "홍보가 늦었기 때문입니다.", "추가 안내를 두 번 보냈습니다."):
        s.run(P[0], text=t)
    entry = s.r.entries[P[0]]
    assert not work(s).unread
    assert "7월 별자리" not in entry.achievement + entry.body
    s.run(P[0], "confirm")


def test_role_fix_about_another_work_keeps_the_role_in_the_work_name():
    later = titled("교실 모집 주도", "안내문 작성을 지원했습니다.", situation="교실 모집을 주도했습니다.")
    s = analyzed_work("교실 모집 주도", "안내문 작성을 주도했습니다.", *[later] * 8)
    for t in ("안내문 작성은 주도한 게 아니라 지원했습니다.", "홍보가 늦었기 때문입니다."):
        s.run(P[0], text=t)
    entry = s.r.entries[P[0]]
    assert not work(s).unread
    assert "모집 담당" not in entry.achievement + entry.body
    s.run(P[0], "confirm")


def test_after_an_answer_the_situation_comes_first():
    title, own = "별자리 교실 모집", "안내문을 보냈습니다."
    s = analyzed_work(title, own, titled(title, own, situation="모집을 진행했습니다."))
    s.run(P[0], text="홍보가 늦었기 때문입니다.")
    assert not work(s).unread
    assert s.r.entries[P[0]].achievement.startswith("모집을 진행했습니다. 목표 50명")


LEADER = ("교실 모집 리더", "리더는 팀장이었고 저는 지원했습니다.", HELPED, "리더")
NAMED = ("별빛 교실 모집", "별빛 교실을 모집했습니다.")


@pytest.mark.parametrize(
    ("stage", "title", "fix", "fixed", "old"),
    [
        (STAGES[0], *LEADER),
        (STAGES[1], *LEADER),
        (STAGES[0], "별자리 교실 모집", "별빛 교실이었습니다.", NAMED, "별자리"),
        (STAGES[0], "별자리 교실 모집", "별자리 교실이 아닌 별빛 교실입니다.", NAMED, "별자리"),
        (STAGES[0], "별자리 교실 모집", "별빛 교실로 바꿔 주세요.", NAMED, "별자리"),
    ],
)
def test_answer_without_correcting_words_leaves_no_old_name(stage, title, fix, fixed, old):
    own = "안내문을 보냈습니다."
    name, situation = fixed
    s = analyzed_work(title, own, titled(name, own, situation=situation), stage=stage)
    s.run(P[0], text=fix)
    entry = s.r.entries[P[0]]
    assert not work(s).unread
    assert old not in entry.achievement and old not in entry.body
    s.run(P[0], "confirm")
