"""셀프 성과 초안에 맡은 업무를 넣고 코멘트와 실적을 나눕니다(#268). 모두 지어낸 가상 사례입니다."""

import pytest

from review_chatbot.domain.models import C, O, P
from review_chatbot.policies.evidence import missing_gaps
from review_chatbot.services.review import ReviewService

INTRO = "제가 맡은 부분은 다음과 같습니다."
ASK_DUTY = "어떤 업무를 맡으셨나요?"
ASK_ACTION = "직접 어떤 일을 하셨나요?"
DUTY = "가상 달무리 도서관에서 반납 도서 분류 업무를 맡았습니다."
ACTION = "분류 기준표를 정리했습니다."
RESULT = "잘못 꽂힌 책 4권을 발견했습니다."
CHECKLIST = "제가 반려 사유를 분류하고 확인표를 만들었습니다."
CORRECTION = "사실 확인표는 팀이 만들었고 저는 분류만 했습니다."


def talk(*texts, op="chat", stage=""):
    s = ReviewService()
    if stage:
        s.run(P[0], "role", "직책자")
        s.run(P[0], "stage", stage)
    for text in texts:
        s.run(P[0], op, text)
    return s


def entry(s):
    return s.r.entries[P[0]]


def experience(s):
    return s.r.experiences[entry(s).source]


# 1. 업무 판독


@pytest.mark.parametrize(
    "duty",
    [
        DUTY,
        "제가 가상 은하수 식물원의 온실 열쇠 관리를 맡았습니다.",
        "가상 은하수 식물원에서 화분 이름표를 확인하는 업무였습니다.",
        "가상 은하수 식물원의 관람 일정을 살피는 업무였습니다.",
        "올해는 가상 신입 평가 업무를 맡았습니다.",
        "가상 휴가 신청서를 확인하는 업무를 맡았어요.",
        "가상 온실 안내는 제가 맡았습니다.",
        "제가 맡은 일은 가상 화분을 살피는 업무였습니다.",
        "가상 온실 만족도 조사 업무를 맡았습니다.",
        "가상 온실 안내 업무를 맡게 되었습니다.",
        "가상 온실 안내 업무도 맡았습니다!",
    ],
)
def test_duty_is_read_and_not_asked_again(duty):
    s = talk(duty)
    assert experience(s).task
    assert entry(s).turns[-1].reply == ASK_ACTION


def test_duty_followed_by_a_greeting_is_not_asked_again():
    s = talk("제가 가상 온실 안내 업무를 맡았습니다. 감사합니다.")
    assert entry(s).turns[-1].reply == ASK_ACTION


@pytest.mark.parametrize(
    "other",
    [
        "안내문 인쇄는 팀이 맡았습니다.",
        "팀은 안내문 인쇄를 담당했습니다.",
        "동료가 안내문 인쇄를 맡았습니다.",
        "지수가 안내문 인쇄를 맡았습니다.",
        "지수는 안내문 인쇄를 맡았습니다.",
        "협력사에서 안내문 인쇄를 맡았습니다.",
        "제가 아니라 지수가 안내문 인쇄를 맡았습니다.",
        "윤하는 안내문 인쇄를 맡았습니다.",
        "지수도 안내문 인쇄를 맡았습니다.",
        "안내문 인쇄 업무는 민지 담당이었습니다.",
        "원래 민지 담당이었습니다.",
        "다른 부서에서 처리하는 업무였습니다.",
    ],
)
@pytest.mark.parametrize("together", [True, False])
def test_duty_of_someone_else_is_not_the_own_duty(other, together):
    own = "제가 가상 신청서를 점검했습니다."
    s = talk(f"{other} {own}") if together else talk(other, own)
    assert "제가 안내문 인쇄" not in entry(s).body
    assert not entry(s).body.startswith("안내문 인쇄를 맡았습니다")
    assert entry(s).body.endswith(f"{INTRO} 가상 신청서를 점검했습니다.")


def test_duty_of_the_team_after_the_own_subject_is_not_written_as_own():
    s = talk("제가 요청해서 팀이 안내문 인쇄를 맡았습니다. 제가 가상 신청서를 점검했습니다.")
    assert entry(s).body == f"{INTRO} 가상 신청서를 점검했습니다."


def test_sentences_after_the_duty_are_own_action_and_result():
    x = experience(talk(f"{DUTY} {ACTION} {RESULT}"))
    assert (x.situation, x.task, x.action, x.result) == (DUTY, DUTY, ACTION, RESULT)
    x = experience(talk(DUTY, f"{ACTION} {RESULT}"))
    assert (x.task, x.action, x.result) == (DUTY, ACTION, RESULT)


def test_background_after_the_duty_stays_in_situation():
    x = experience(talk(f"{DUTY} 가상 문의가 많았습니다. 제가 {ACTION} 문의가 줄었습니다."))
    assert x.situation == f"{DUTY} 가상 문의가 많았습니다."
    assert (x.action, x.result) == (ACTION, "문의가 줄었습니다.")


@pytest.mark.parametrize("name", ["지수가", "지수도", "윤하는"])
def test_unknown_subject_after_the_duty_is_not_own_action(name):
    x = experience(talk(f"{DUTY} {name} 확인표를 만들었습니다."))
    assert x.action == ""


@pytest.mark.parametrize("other", ["윤하는 안내문 인쇄를 맡았습니다.", "안내문 인쇄는 민지 담당이었습니다."])
def test_sentence_after_the_duty_of_someone_else_is_not_own_action(other):
    s = talk(f"{other} 시안 3종을 만들었습니다. 저는 배포를 도왔습니다.")
    assert entry(s).body == f"{INTRO} 배포를 도왔습니다."


def test_pasted_duty_is_not_asked_again():
    s = talk("- 가상 온실 열쇠 관리를 맡았습니다.", op="import")
    s.run(P[0], "chat", "감사합니다.")
    assert entry(s).turns[-1].reply == ASK_ACTION


def test_remaining_gaps_do_not_include_the_duty():
    x = experience(talk(DUTY))
    assert missing_gaps(x, None, []) == ["행동", "결과"]


# 2. 업무 자리


@pytest.mark.parametrize(
    "text",
    [
        "제가 가상 창고 재고 목록을 정리했습니다.",
        "제가 가상 신청서를 대조해 누락 3건을 찾았습니다.",
        "제가 담당 구역의 누락 목록을 정리했습니다.",
    ],
)
def test_own_action_is_not_kept_as_situation(text):
    x = experience(talk(text))
    assert x.action and x.situation == ""


@pytest.mark.parametrize(
    "texts",
    [
        ("누락 3건을 찾았습니다.",),
        ("제가 누락 3건을 찾았습니다.",),
        ("누락 3건을 찾았습니다. 제가 가상 신청서를 대조했습니다.",),
        ("제가 가상 신청서를 대조했습니다.", "누락 3건을 찾았습니다."),
    ],
)
def test_own_finding_is_a_result_not_a_situation(texts):
    x = experience(talk(*texts))
    assert (x.situation, x.result) == ("", "누락 3건을 찾았습니다.")


@pytest.mark.parametrize(
    ("text", "situation", "action"),
    [
        (
            "가상 신청서 누락이 반복돼 제가 확인표를 만들었습니다.",
            "가상 신청서 누락이 반복돼 제가 확인표를 만들었습니다",
            "확인표를 만들었습니다.",
        ),
        ("올해 제가 가상 재고 목록을 정리했습니다.", "", "가상 재고 목록을 정리했습니다."),
    ],
)
def test_background_before_the_own_subject_is_still_a_situation(text, situation, action):
    x = experience(talk(text))
    assert (x.situation, x.action) == (situation, action)


@pytest.mark.parametrize(
    "background",
    [
        "가상 접수 반려가 많았습니다.",
        "가상 신청서 누락이 발견됐습니다.",
        "협력사에서 누락 3건을 찾았습니다.",
        "지수가 누락 3건을 찾았습니다.",
        "민지도 누락 3건을 찾았습니다.",
    ],
)
def test_background_is_still_a_situation(background):
    x = experience(talk(f"{background} 제가 확인표를 만들었습니다."))
    assert (x.situation, x.result) == (background, "")


# 3. 코멘트


@pytest.mark.parametrize(
    "texts",
    [(DUTY, f"제가 {ACTION}", RESULT), (f"{DUTY} 제가 {ACTION} {RESULT}",)],
    ids=["split", "together"],
)
def test_comment_starts_with_the_duty(texts):
    e = entry(talk(*texts))
    assert e.body == f"{DUTY} 제가 {ACTION} {RESULT}"
    assert e.achievement == RESULT


@pytest.mark.parametrize(
    ("texts", "body"),
    [
        (
            ("저는 가상 접수 창구를 담당했습니다.", "제가 안내문을 만들었습니다."),
            "가상 접수 창구를 담당했습니다. 제가 안내문을 만들었습니다.",
        ),
        (
            ("가상 온실 안내는 제가 맡았습니다.", "제가 안내판을 정리했습니다."),
            "가상 온실 안내는 제가 맡았습니다. 제가 안내판을 정리했습니다.",
        ),
        (
            ("가상 온실에서 화분을 살피는 업무였어요.", "제가 이름표를 정리했습니다."),
            "가상 온실에서 화분을 살피는 업무였습니다. 제가 이름표를 정리했습니다.",
        ),
        (
            (
                "가상 온실 급수 업무를 맡았습니다.",
                "저는 온실 안내 업무도 맡았습니다.",
                "제가 급수 시간표를 정리했습니다.",
            ),
            (
                "가상 온실 급수 업무를 맡았습니다. 온실 안내 업무도 맡았습니다. "
                "제가 급수 시간표를 정리했습니다."
            ),
        ),
        (
            ("가상 온실 급수 업무를 맡았습니다.", "사실 급수가 아니라 안내 업무를 맡았습니다.",
             "제가 안내판을 정리했습니다."),
            "안내 업무를 맡았습니다. 제가 안내판을 정리했습니다.",
        ),
        # 꾸미는 말('확인하는')은 다른 사람의 주어가 아닙니다.
        (
            ("가상 온실 안내 업무를 맡았습니다.", "제가 관람 시간을 확인하는 양식을 만들었습니다."),
            "가상 온실 안내 업무를 맡았습니다. 제가 관람 시간을 확인하는 양식을 만들었습니다.",
        ),
        # 업무 문장이 행동 낱말('분류')을 담아 행동 칸에도 들어가도 한 번만 씁니다.
        (
            ("제가 가상 반납 도서 분류 업무를 맡았습니다.",),
            "제가 가상 반납 도서 분류 업무를 맡았습니다.",
        ),
        (
            ("제가 가상 반납 도서 분류 업무를 맡았습니다.", "제가 기준표를 정리했습니다."),
            "가상 반납 도서 분류 업무를 맡았습니다. 제가 기준표를 정리했습니다.",
        ),
        # 목표만 적은 문장이 뒤에 와도 맡은 업무는 남습니다.
        (
            ("가상 온실 안내 업무를 맡았습니다.", "온실 안내 목표는 30건이었습니다.",
             "제가 안내판을 정리했습니다."),
            "가상 온실 안내 업무를 맡았습니다. 제가 안내판을 정리했습니다.",
        ),
    ],
)
def test_comment_joins_duty_and_own_action(texts, body):
    e = entry(talk(*texts))
    assert e.body == body
    assert INTRO not in e.body


def test_comment_keeps_the_team_apart_from_the_own_part():
    s = talk(
        "가상 온실 안내 업무를 맡았습니다. 팀은 안내판을 설치했습니다. "
        "제가 관람 순서를 정리했습니다. 문의가 줄었습니다."
    )
    assert entry(s).body == (
        "가상 온실 안내 업무를 맡았습니다. 제가 관람 순서를 정리했습니다. "
        "문의가 줄었습니다. 팀은 안내판을 설치했습니다."
    )
    assert entry(s).achievement == "문의가 줄었습니다."


def test_pasted_duty_comes_first():
    s = talk(
        "- 온실 열쇠 관리: 제가 가상 온실 열쇠 관리를 맡았습니다. 제가 열쇠 대장을 정리했습니다. "
        "빠진 열쇠 2개를 찾았습니다.",
        op="import",
    )
    assert entry(s).body == (
        "가상 온실 열쇠 관리를 맡았습니다. 제가 열쇠 대장을 정리했습니다. 빠진 열쇠 2개를 찾았습니다."
    )
    assert entry(s).achievement == "빠진 열쇠 2개를 찾았습니다."


def test_duty_written_as_a_noun_has_no_added_subject():
    s = talk("- 온실 열쇠: 가상 온실 열쇠를 살피는 업무였습니다.", op="import")
    assert entry(s).body == "가상 온실 열쇠를 살피는 업무였습니다."


def test_pasted_duty_without_a_subject_comes_first():
    s = talk(
        "- 온실 열쇠 관리: 가상 온실 열쇠 관리를 맡음. 제가 열쇠 대장을 정리함",
        op="import",
    )
    assert entry(s).body == "가상 온실 열쇠 관리를 맡았습니다. 제가 열쇠 대장을 정리했습니다."
    assert entry(s).achievement == "열쇠 대장을 정리했습니다."


def test_comment_without_a_duty_is_unchanged():
    assert entry(talk(f"제가 {ACTION} {RESULT}")).body == f"{INTRO} {ACTION} {RESULT}"


def test_duty_with_a_number_can_be_confirmed():
    s = talk("가상 전시실 3곳 관리를 맡았습니다.", "제가 점검표를 정리했습니다. 문의가 줄었습니다.")
    s.run(P[0], "confirm")
    assert entry(s).status == "CONFIRMED"
    assert entry(s).body.startswith("가상 전시실 3곳 관리를 맡았습니다. 제가 ")


@pytest.mark.parametrize(
    "answers",
    [
        ("40건이 아니라 30건입니다.",),
        ("제가 점검표를 정리했습니다.", "40건이 아니라 30건입니다."),
        ("제가 점검표를 정리했습니다.", "정정합니다. 40건이 아니라 30건입니다."),
        ("제가 안내문 5건을 만들었습니다.", "신청서는 40건이 아니라 30건입니다."),
        ("제가 점검표를 정리했습니다.", "30건으로 정정합니다."),
        ("신청서는 40건이 아니라 30건입니다. 제가 점검표를 정리했습니다. 문의가 줄었습니다.",),
    ],
)
def test_number_in_the_duty_can_be_corrected(answers):
    s = talk("가상 신청서 40건 확인 업무를 맡았습니다.", *answers)
    duty = "가상 신청서 30건 확인 업무를 맡았습니다."
    assert experience(s).task == duty
    assert "40건" not in experience(s).situation
    if "제가" in " ".join(answers):
        assert entry(s).body.startswith(f"{duty} 제가 ")
        assert entry(s).body.count("30건") == 1


def test_number_in_the_duty_does_not_block_a_correction():
    s = talk(
        "가상 신청서 40건 확인 업무를 맡았습니다.",
        "제가 점검표를 정리했습니다. 누락 5건을 찾았습니다.",
        "6건으로 정정합니다.",
    )
    assert entry(s).achievement == "누락 6건을 찾았습니다."
    assert "신청서 40건" in entry(s).body


def test_own_action_with_a_corrected_number_is_kept():
    s = talk("가상 신청서 40건 확인 업무를 맡았습니다.", "제가 40건이 아니라 30건을 점검했습니다.")
    assert "30건을 점검했습니다." in experience(s).action


def test_number_of_another_item_is_not_corrected_in_the_duty():
    s = talk("가상 신청서 40건 확인 업무를 맡았습니다.", "제가 점검표를 정리했습니다.", "누락은 30건으로 정정합니다.")
    assert "신청서 40건" in experience(s).task


def test_new_number_is_not_a_correction_of_the_duty():
    s = talk(
        "가상 신청서 40건 확인 업무를 맡았습니다.",
        "제가 점검표를 정리했습니다.",
        "제가 순서를 바꿔 신청서 10건을 먼저 점검했습니다.",
    )
    assert "신청서 40건" in experience(s).task


@pytest.mark.parametrize(
    ("correction", "duty"),
    [
        ("사실은 온실 안내 업무를 맡았습니다.", "온실 안내 업무를 맡았습니다."),
        ("정확히는 온실 안내 업무를 맡았습니다.", "온실 안내 업무를 맡았습니다."),
        ("정정합니다. 온실 안내 업무를 맡았습니다.", "온실 안내 업무를 맡았습니다."),
        ("급수가 아니고 온실 안내 업무를 맡았습니다.", "온실 안내 업무를 맡았습니다."),
        ("급수 업무가 아니라 온실 안내 업무였습니다.", "온실 안내 업무를 맡았습니다."),
        ("저는 화분 정리가 아니라 화분 배치를 맡았습니다.", "화분 배치를 맡았습니다."),
        # 더한 업무와 담당자를 밝힌 말은 앞 업무를 지우지 않습니다.
        (
            "급수뿐만 아니라 온실 안내 업무도 맡았습니다.",
            "가상 급수 업무를 맡았습니다. 급수뿐만 아니라 온실 안내 업무도 맡았습니다.",
        ),
        (
            "온실 안내는 지수가 아니라 제가 맡았습니다.",
            "가상 급수 업무를 맡았습니다. 온실 안내는 지수가 아니라 제가 맡았습니다.",
        ),
    ],
)
def test_duty_can_be_corrected(correction, duty):
    s = talk("가상 급수 업무를 맡았습니다.", "제가 시간표를 만들었습니다.", correction)
    assert entry(s).body.startswith(duty)
    assert entry(s).body.count("맡았습니다") == duty.count("맡았습니다")


@pytest.mark.parametrize("denial", ["급수 업무는 맡지 않았습니다.", "저는 급수 업무를 담당하지 않았습니다."])
def test_denied_duty_is_dropped(denial):
    s = talk("가상 급수 업무를 맡았습니다.", "제가 시간표를 만들었습니다.", denial)
    assert experience(s).task == ""
    assert "급수" not in entry(s).body


def test_title_does_not_use_the_corrected_duty():
    s = talk(
        "가상 재고 누락 점검 업무를 맡았습니다.",
        "재고 누락 점검이 아니라 급수 업무를 맡았습니다.",
        "제가 물통 목록을 정리했습니다.",
    )
    assert "누락" not in entry(s).title


@pytest.mark.parametrize(
    "given",
    [
        "급수 업무는 지수가 맡았습니다.",
        "급수 업무는 팀이 맡았습니다.",
        "급수 업무는 지수 담당이었습니다.",
        "급수 업무는 안 맡았습니다.",
        "급수를 맡은 사람은 지수였습니다.",
    ],
)
def test_duty_given_to_someone_else_is_dropped(given):
    s = talk("가상 온실 급수 업무를 맡았습니다.", "제가 시간표를 만들었습니다.", given)
    assert entry(s).body == f"{INTRO} 시간표를 만들었습니다."


@pytest.mark.parametrize(
    "correction",
    [
        "급수는 지수가 맡았고 저는 안내 업무를 맡았습니다.",
        "급수 업무는 맡지 않았고 안내 업무를 맡았습니다.",
        "급수 업무 말고 안내 업무를 맡았습니다.",
    ],
)
def test_duty_can_be_swapped_in_one_sentence(correction):
    s = talk("가상 온실 급수 업무를 맡았습니다.", "제가 시간표를 만들었습니다.", correction)
    assert entry(s).body == "안내 업무를 맡았습니다. 제가 시간표를 만들었습니다."


@pytest.mark.parametrize(
    "denial",
    ["급수 업무는 맡지 않았고 안내 업무를 맡았습니다.", "인쇄 업무는 맡지 않았습니다. 제가 안내를 진행했습니다."],
)
def test_denial_of_another_duty_keeps_the_duty(denial):
    s = talk("가상 온실 안내 업무를 맡았습니다. 제가 시간표를 만들었습니다.", denial)
    assert experience(s).task == "가상 온실 안내 업무를 맡았습니다."


def test_duty_named_correction_work_is_not_a_correction():
    s = talk("가상 온실 열쇠 관리를 맡았습니다.", "가상 전표 정정 업무를 맡았습니다. 제가 시간표를 만들었습니다.")
    assert entry(s).body.startswith("가상 온실 열쇠 관리를 맡았습니다. 가상 전표 정정 업무를 맡았습니다.")


@pytest.mark.parametrize("op", ["chat", "import"])
def test_only_the_denied_duty_is_dropped(op):
    s = talk("가상 온실 열쇠 관리를 맡았습니다. 가상 화분 관리를 맡았습니다.", op=op)
    s.run(P[0], "chat", "열쇠 관리는 맡지 않았습니다.")
    assert experience(s).task == "가상 화분 관리를 맡았습니다."
    assert list(experience(s).duties) == ["가상 화분 관리를 맡았습니다."]


def test_team_work_on_the_same_item_keeps_the_duty():
    duty = "가상 안내문 배포 업무를 맡았습니다."
    s = talk(duty, "안내문은 팀이 만들었습니다. 제가 배포 순서를 정했습니다. 제가 배포표를 정리했습니다.")
    assert experience(s).task == duty


def test_role_correction_keeps_the_unrelated_duty():
    duty = "가상 새싹 문구점에서 반려 서류 접수 업무를 맡았습니다."
    e = entry(talk(duty, CHECKLIST, CORRECTION))
    assert e.body == f"{duty} 제가 분류만 했습니다. 사실 확인표는 팀이 만들었습니다."
    assert e.achievement == "분류만 했습니다."


@pytest.mark.parametrize(
    "correction",
    [
        CORRECTION,
        "확인표는 팀이 만든 것이고 저는 반려 사유만 분류했습니다.",
        "사실 확인표는 팀이 만들었고 저는 반려 사유만 분류했습니다.",
        "확인표는 지수가 만들었고 저는 반려 사유만 분류했습니다.",
        "확인표 만든 건 팀이고 저는 반려 사유만 분류했습니다.",
        "확인표를 만든 사람은 지수이고 저는 반려 사유만 분류했습니다.",
        "팀이 확인표를 만들었고 저는 반려 사유만 분류했습니다.",
    ],
)
def test_role_correction_drops_the_duty_given_to_the_team(correction):
    s = talk("가상 새싹 문구점에서 확인표 제작 업무를 맡았습니다.", CHECKLIST, correction)
    assert "확인표 제작 업무" not in entry(s).body
    assert "확인표 제작 업무" not in experience(s).task


# 4. 실적


@pytest.mark.parametrize(
    ("text", "achievement"),
    [
        (f"제가 {ACTION} {RESULT}", RESULT),
        (f"제가 {ACTION}", ACTION),
        (f"제가 {ACTION} 팀은 안내문을 배포했습니다. {RESULT}", RESULT),
        (f"제가 {ACTION} 팀은 안내문을 배포했습니다.", ACTION),
        # 다른 사람이 낸 결과는 본인 실적으로 쓰지 않습니다.
        (f"제가 {ACTION} 지수가 누락 3건을 찾았습니다.", ACTION),
        (f"제가 {ACTION} 협력사에서 누락 3건을 찾았습니다.", ACTION),
        (f"제가 {ACTION} 누락 3건은 지수가 찾았습니다.", ACTION),
        (f"제가 {ACTION} 윤하는 누락 3건을 찾았습니다.", ACTION),
        (f"제가 {ACTION} 지수는 급수를 도왔습니다.", ACTION),
        (f"제가 {ACTION} 급수 업무는 지수 담당이었습니다.", ACTION),
        (f"제가 {ACTION} 급수 업무는 맡지 않았습니다.", ACTION),
        (f"제가 {ACTION} 잘못 적었습니다.", ACTION),
        # 주어가 사람이 아니거나 꾸미는 말이면 본인이 낸 결과입니다.
        (f"제가 {ACTION} 인계가 끝나지 않은 구역을 발견했습니다.", "인계가 끝나지 않은 구역을 발견했습니다."),
        (f"제가 {ACTION} 거래처에서 온 문의가 줄었습니다.", "거래처에서 온 문의가 줄었습니다."),
        (f"제가 {ACTION} 누락도 없앴고 시간을 줄였습니다.", "누락도 없앴고 시간을 줄였습니다."),
        (f"제가 {ACTION} 확인하는 시간을 줄였습니다.", "확인하는 시간을 줄였습니다."),
        (f"제가 {ACTION} 기다리는 시간을 줄였습니다.", "기다리는 시간을 줄였습니다."),
    ],
)
def test_achievement_is_the_result_or_the_own_action(text, achievement):
    e = entry(talk(text))
    assert e.achievement == achievement
    assert e.achievement != e.body


@pytest.mark.parametrize(
    ("memo", "achievement"),
    [
        ("- 열쇠 대장: 제가 가상 열쇠 대장을 정리함", "가상 열쇠 대장을 정리했습니다."),
        ("- 열쇠 대장: 제가 가상 열쇠 대장을 정리했습니다. 빠진 열쇠 2개를 찾음", "빠진 열쇠 2개를 찾았습니다."),
    ],
)
def test_pasted_achievement_does_not_repeat_the_comment(memo, achievement):
    e = entry(talk(memo, op="import"))
    assert e.achievement == achievement
    assert e.achievement != e.body


@pytest.mark.parametrize(
    ("memo", "body", "achievement"),
    [
        (
            "피평가자가 자료 12건을 제출함. 제가 자료를 분석함",
            f"{INTRO} 피평가자가 자료 12건을 제출했습니다. 제가 자료를 분석했습니다.",
            "피평가자가 자료 12건을 제출했습니다. 제가 자료를 분석했습니다.",
        ),
        (
            "가상 자료 검토 업무를 맡음. 피평가자가 자료 12건을 제출함. 제가 자료를 분석함",
            "가상 자료 검토 업무를 맡았습니다. 피평가자가 자료 12건을 제출했습니다. 제가 자료를 분석했습니다.",
            "피평가자가 자료 12건을 제출했습니다. 제가 자료를 분석했습니다.",
        ),
    ],
)
def test_actions_of_someone_else_keep_their_subject(memo, body, achievement):
    e = entry(talk(f"- 자료 검토: {memo}", op="import"))
    assert (e.body, e.achievement) == (body, achievement)


@pytest.mark.parametrize(
    "text", ["피평가자가 누락 3건을 찾았습니다.", "피평가자가 누락 3건을 찾았습니다. 제가 확인표를 만들었습니다."]
)
def test_finding_of_the_evaluatee_is_not_an_own_result(text):
    assert experience(talk(text)).result == ""


def overall(s):
    s.run(P[0], "accept")
    s.run(C[0], "link", source=P[0])
    s.run(C[0], "accept")
    s.run(O, "overall")
    return s.r.entries[O].body


@pytest.mark.parametrize(
    ("texts", "op", "body"),
    [
        (
            (DUTY, "제가 반려 확인표를 만들었습니다."),
            "chat",
            f"{DUTY} 제가 반려 확인표를 만들었습니다.",
        ),
        (
            ("- 반려 확인표: 제가 가상 반려 확인표를 정리함",),
            "import",
            "제가 가상 반려 확인표를 정리했습니다.",
        ),
    ],
)
def test_overall_does_not_repeat_the_action(texts, op, body):
    assert overall(talk(*texts, op=op)) == body


# 바뀌지 않아야 하는 문장입니다. 기대값은 고치기 전(develop fced056) 출력입니다.


@pytest.mark.parametrize(
    ("texts", "title", "body"),
    [
        (
            (
                "가상 온실 안내 업무를 맡았습니다.",
                "목표는 30건이었고 실제 처리는 21건이었습니다.",
                "원인은 비가 잦았기 때문입니다.",
                "제가 안내 시간을 옮겼습니다.",
                "다음 달에는 실내 안내를 늘리겠습니다.",
            ),
            "업무 수행 내역",
            (
                "목표 30건 대비 실적은 21건에 그쳐 목표에 미치지 못했습니다. "
                "원인은 비가 잦았기 때문입니다. 제가 안내 시간을 옮겼습니다. "
                "다음 달에는 실내 안내를 늘리겠습니다."
            ),
        ),
        (
            (
                "가상 온실 안내 업무를 맡았습니다.",
                "온실 안내 목표는 30건이었고 실제 처리는 21건이었습니다.",
                "원인은 비가 잦았기 때문입니다.",
            ),
            "온실 안내",
            (
                "온실 안내 목표 30건 대비 실적은 21건에 그쳐 목표에 미치지 못했습니다. "
                "원인은 비가 잦았기 때문입니다."
            ),
        ),
    ],
)
def test_shortfall_draft_after_a_duty_is_unchanged(texts, title, body):
    e = entry(talk(*texts))
    assert (e.title, e.body) == (title, body)


@pytest.mark.parametrize(
    ("texts", "stage"),
    [
        (("가상 온실 안내 업무를 맡았습니다.",), ""),
        (("제가 가상 온실 안내 업무를 맡았습니다. 제가 안내판을 정리했습니다.",), ""),
        (("피평가자가 가상 온실 안내 업무를 맡았습니다. 피평가자가 안내판을 정리했습니다.",), "하향 1차"),
    ],
)
def test_shortfall_name_from_the_goal_sentence_is_unchanged(texts, stage):
    s = talk(
        *texts,
        "온실 관람 목표는 30건이었습니다.",
        "목표는 30건이었고 실제 처리는 21건이었습니다.",
        "원인은 비가 잦았기 때문입니다.",
        stage=stage,
    )
    assert entry(s).body.startswith("온실 관람 목표 30건 대비 실적은 21건에 그쳐")


def test_repeated_duty_still_names_the_shortfall():
    duty = "가상 온실 안내 업무를 맡았습니다."
    s = talk(f"제가 {duty} 제가 안내판을 정리했습니다.", duty, "목표는 30건이었고 실제 처리는 21건이었습니다.")
    assert entry(s).body.startswith("가상 온실 안내 업무를 맡았습니다. 목표 30건 대비 실적은 21건에 그쳐")


def test_only_the_named_duty_names_the_shortfall():
    s = talk(
        "저는 시간표를 정리했습니다.",
        "가상 온실 급수 업무를 맡았습니다. 저는 화분 이름표 관리를 맡았습니다.",
        "목표는 30건이었고 실제 처리는 21건이었습니다.",
    )
    assert entry(s).body.startswith("화분 이름표 관리를 맡았습니다. 목표 30건 대비")


def test_downward_duty_is_not_dropped_by_a_denial():
    s = talk(
        "피평가자가 가상 온실 안내 업무를 담당했습니다.",
        "피평가자가 시간표를 정리했습니다.",
        "급수 업무는 맡지 않았고 안내 업무를 맡았습니다.",
        "목표는 30건이었고 실제 처리는 21건이었습니다.",
        stage="하향 1차",
    )
    assert entry(s).body.startswith("피평가자가 가상 온실 안내 업무를 담당했습니다. 목표 30건 대비")


def test_downward_edit_still_needs_evidence():
    s = talk(
        "피평가자는 가상 전시실 3곳 관리를 담당했습니다.",
        "피평가자가 점검표를 만들었습니다. 문의가 줄었습니다.",
        stage="하향 1차",
    )
    with pytest.raises(ValueError):
        s.run(P[0], "edit", "피평가자는 가상 전시실 3곳을 점검했습니다.")


def test_goal_corrected_to_a_shortfall_after_a_duty_is_unchanged():
    s = talk(
        "가상 온실 안내 업무를 맡았습니다.",
        "온실 안내 목표는 30건이었고 실제 처리는 35건이었습니다.",
        "실제는 21건으로 정정합니다.",
        "원인은 비가 잦았기 때문입니다.",
    )
    assert entry(s).body.startswith("온실 안내 목표 30건 대비 실적은 21건에 그쳐")


@pytest.mark.parametrize(
    ("texts", "body", "achievement"),
    [
        (
            (
                "피평가자는 가상 솔방울 창고의 인계 업무를 맡았습니다.",
                "피평가자가 인계 목록을 정리했습니다.",
                "빠진 상자 2개를 찾았습니다.",
            ),
            "피평가자는 인계 목록을 정리했습니다. 빠진 상자 2개를 찾았습니다.",
            "빠진 상자 2개를 찾았습니다.",
        ),
        (
            ("빠진 상자 2개를 찾았습니다. 피평가자가 인계 목록을 정리했습니다.",),
            "피평가자는 인계 목록을 정리했습니다.",
            "피평가자는 인계 목록을 정리했습니다.",
        ),
    ],
)
def test_downward_draft_is_unchanged(texts, body, achievement):
    e = entry(talk(*texts, stage="하향 1차"))
    assert (e.body, e.achievement) == (body, achievement)


def test_competency_draft_has_no_duty():
    s = talk(DUTY, "제가 반려 사유를 분석했습니다.", RESULT)
    s.run(P[0], "confirm")
    s.run(C[0], "link", source=P[0])
    assert s.r.entries[C[0]].body == (
        f"{C[0]} 관련 행동입니다. 반려 사유를 분석했습니다. {RESULT}"
    )
