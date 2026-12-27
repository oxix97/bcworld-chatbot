"""본인 행동을 여러 메시지로 나누어 보내면 이어 씁니다(#201). 모두 지어낸 가상 사례입니다."""

import pytest

from review_chatbot.domain.models import P
from review_chatbot.services.review import ReviewService

CHECK = "제가 가상 신청서를 점검했습니다."
CHECKED = "가상 신청서를 점검했습니다."
ROLE = "제가 반려 사유를 분류하고 확인표를 만들었습니다."
APPENDED_REPLY = "앞에 적은 행동에 이어 적었습니다. 앞 내용을 바꾸려면 ‘저는 …만 했습니다’처럼 입력하세요."
REPLACED_REPLY = "정정된 근거와 연결 문안을 확인하세요."


def service(*, stage=""):
    s = ReviewService()
    if stage:
        s.run(P[0], "role", "직책자")
        s.run(P[0], "stage", stage)
    return s


def send(s, *texts):
    for text in texts:
        s.run(P[0], text=text)
    return s.r.experiences[s.r.entries[P[0]].source]


def last_turn(s):
    return s.r.entries[P[0]].turns[-1]


@pytest.mark.parametrize(
    ("text", "added"),
    [
        ("제가 누락 항목을 정리했습니다.", "누락 항목을 정리했습니다."),
        ("제가 안내문을 수정했습니다.", "안내문을 수정했습니다."),
        ("제가 잘못 입력된 항목을 정리했습니다.", "잘못 입력된 항목을 정리했습니다."),
        ("제가 사실 관계를 확인했습니다.", "사실 관계를 확인했습니다."),
        ("하지만 제가 목록도 정리했습니다.", "목록도 정리했습니다."),
        ("문의가 많아서 제가 답변 예시를 정리했습니다.", "답변 예시를 정리했습니다."),
        ("문의가 늘었습니다. 제가 답변 예시를 정리했습니다.", "답변 예시를 정리했습니다."),
        ("확인이 필요했고 제가 목록을 정리했습니다.", "목록을 정리했습니다."),
        ("누락이 확인되어 제가 목록을 정리했습니다.", "목록을 정리했습니다."),
        ("제가 오류가 있는 목록을 정리했습니다.", "오류가 있는 목록을 정리했습니다."),
        ("제가 동료와 함께 목록을 정리했습니다.", "동료와 함께 목록을 정리했습니다."),
    ],
)
def test_later_action_is_appended(text, added):
    s = service()
    x = send(s, CHECK, text)
    assert x.action == f"{CHECKED} {added}"
    body = s.r.entries[P[0]].body
    assert CHECKED.rstrip(".") in body
    assert added.rstrip(".") in body
    assert (last_turn(s).action, last_turn(s).reply) == ("REVISE", APPENDED_REPLY)


@pytest.mark.parametrize(
    "text",
    [
        "저는 반려 사유만 분류했습니다.",
        "확인표는 동료가 만들었고 저는 반려 사유를 분류했습니다.",
        "확인표는 지수가 만들었고 저는 반려 사유를 분류했습니다.",
        "확인표는 지수가 만들었습니다. 저는 반려 사유를 분류했습니다.",
        "확인표는 지수가 만든 것이고 저는 반려 사유를 분류했습니다.",
        "확인표 제작은 지수가 했고 저는 반려 사유를 분류했습니다.",
        "저는 반려 사유를 분류했고 확인표는 지수가 만들었습니다.",
        "사실은 제가 반려 사유를 분류했습니다.",
        "실제로는 제가 반려 사유를 분류했습니다.",
        "제가 한 일은 반려 사유를 분류한 것입니다.",
        "앞 내용을 정정합니다. 제가 반려 사유를 분류했습니다.",
        "잘못 적었습니다. 제가 반려 사유를 분류했습니다.",
        "확인표는 빼 주세요. 제가 반려 사유를 분류했습니다.",
        "제가 확인표를 만든 것이 아니라 반려 사유를 분류했습니다.",
    ],
)
def test_correcting_message_replaces_earlier_action(text):
    s = service()
    x = send(s, ROLE, text)
    assert "분류하고 확인표를 만들었습니다" not in x.action
    assert last_turn(s).reply == REPLACED_REPLY


def test_three_messages_keep_every_action():
    x = send(service(), CHECK, "제가 누락을 정리했습니다.", "제가 확인표를 만들었습니다.")
    assert x.action == f"{CHECKED} 누락을 정리했습니다. 확인표를 만들었습니다."


def test_later_result_is_appended_too():
    x = send(
        service(),
        CHECK,
        "문의가 줄었습니다.",
        "제가 확인표를 만들었습니다. 오류도 줄었습니다.",
    )
    assert x.action == f"{CHECKED} 확인표를 만들었습니다."
    assert x.result == "문의가 줄었습니다. 오류도 줄었습니다."


def test_more_detailed_sentence_replaces_the_earlier_one():
    s = service()
    x = send(s, CHECK, "제가 가상 신청서 40건을 점검했습니다.")
    assert x.action == "가상 신청서 40건을 점검했습니다."
    assert last_turn(s).reply == REPLACED_REPLY


def test_reply_guide_format_replaces_every_earlier_action():
    x = send(service(), CHECK, "제가 누락을 정리했습니다.", "저는 신청서만 점검했습니다.")
    assert x.action == "신청서만 점검했습니다."


def test_action_after_pasted_memo_is_appended():
    s = service()
    s.run(P[0], "import", text="가상 신청서 점검: 제가 신청서를 대조")
    x = send(s, "제가 확인표를 만들었습니다.")
    assert x.action.endswith("대조했습니다. 확인표를 만들었습니다.")


def test_downward_appends_evaluee_action():
    s = service(stage="하향 1차")
    x = send(
        s,
        "피평가자가 가상 신청서를 점검했습니다.",
        "제가 기준표를 공유했습니다. 피평가자가 누락 항목을 정리했습니다.",
    )
    assert x.action == f"{CHECKED} 누락 항목을 정리했습니다."
    assert x.team_action == "평가자는 기준표를 공유했습니다."
    assert "‘피평가자는 …만 했습니다’" in last_turn(s).reply


def test_downward_correction_replaces_evaluee_action():
    x = send(
        service(stage="하향 1차"),
        "피평가자가 가상 신청서를 점검했습니다.",
        "확인표는 지수가 만들었고 피평가자는 목록을 정리했습니다.",
    )
    assert x.action == "목록을 정리했습니다."


MADE = "제가 확인표를 만들고 목록을 정리했습니다."


@pytest.mark.parametrize(
    "text",
    [
        "확인표는 제 사수 작품이고 저는 목록을 정리했습니다.",
        "확인표는 지수 담당이었고 저는 목록을 정리했습니다.",
        "확인표도 지수 담당이었고 저는 목록을 정리했습니다.",
        "확인표 쪽 담당이 지수였고 저는 목록을 정리했습니다.",
        "그건 지수 담당이었고 저는 목록을 정리했습니다.",
        "그건 지수 몫이었고 제가 목록을 정리했습니다.",
        "지수 담당이던 확인표를 빼면 저는 목록을 정리했습니다.",
        "확인표는 지수 담당이었고 제가 목록을 정리했습니다.",
        "확인표는 지수 담당이었습니다. 제가 목록을 정리했습니다.",
        "저는 목록을 정리했고 확인표는 지수 담당이었습니다.",
        "확인표는 제가 검토했습니다.",
    ],
)
def test_earlier_word_raised_again_as_topic_replaces_action(text):
    s = service()
    x = send(s, MADE, text)
    assert not x.action.startswith("확인표를 만들고")
    assert last_turn(s).reply == REPLACED_REPLY


@pytest.mark.parametrize(
    ("text", "added"),
    [
        ("이번에는 제가 안내문을 배포했습니다.", "안내문을 배포했습니다."),
        ("문의가 늘었고 저는 답변 예시를 정리했습니다.", "답변 예시를 정리했습니다."),
        ("저는 안내문도 배포했습니다.", "안내문도 배포했습니다."),
        ("제가 확인표를 팀에 공유했습니다.", "확인표를 팀에 공유했습니다."),
    ],
)
def test_message_without_earlier_topic_is_appended(text, added):
    s = service()
    x = send(s, MADE, text)
    assert x.action.startswith("확인표를 만들고 목록을 정리했습니다.")
    assert x.action.endswith(added)
    assert last_turn(s).reply == APPENDED_REPLY
