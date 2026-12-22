"""역할을 정정하면 버린 본인 행동 문장이 상황·책임에 남지 않습니다(#205). 모두 지어낸 가상 사례입니다."""

import pytest

from review_chatbot.domain.models import P
from review_chatbot.services.review import ReviewService

A = "제가 반려 사유를 분류하고 확인표를 만들었습니다."
F = "확인표는 팀이 만든 것이고 저는 반려 사유만 분류했습니다."
LIST = "제가 목록을 정리했습니다."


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


@pytest.mark.parametrize(
    "messages",
    [
        (A, f"사실 {F}"),
        (A, "확인표는 팀이 만든 것입니다. 저는 반려 사유만 분류했습니다."),
        (A, "확인표는 동료가 만든 것이고 저는 반려 사유만 분류했습니다."),
        (A, LIST, F),
        (LIST, A, F),
        (A, "누락이 줄었습니다.", F),
        ("제가 반려 확인표를 만들고 점검을 담당했습니다.", F),
    ],
)
def test_role_correction_is_accepted_and_leaves_no_old_claim(messages):
    x = send(service(), *messages)
    assert x.action == "반려 사유만 분류했습니다."
    assert "확인표를 만들" not in x.situation
    assert "확인표를 만들" not in x.task


@pytest.mark.parametrize(
    ("first", "result"),
    [
        ("제가 반려 확인표를 제작해 누락을 줄였습니다.", "누락을 줄였습니다."),
        ("제가 반려 확인표 양식을 바꿔 누락이 줄었습니다.", "누락이 줄었습니다."),
    ],
)
def test_role_correction_clears_claim_with_rewritten_verb(first, result):
    x = send(service(), first, F)
    assert x.action == "반려 사유만 분류했습니다."
    assert x.result == result
    assert x.situation == ""
    assert x.task == ""


def test_team_made_branch_leaves_no_old_claim():
    x = send(service(), A, "확인표는 팀이 만들었고 저는 반려 사유만 분류했습니다.")
    assert x.action == "반려 사유를 분류했습니다."
    assert "확인표를 만들" not in x.situation


def test_downward_role_correction_leaves_no_old_claim():
    x = send(
        service(stage="하향 1차"),
        "피평가자가 반려 사유를 분류하고 확인표를 만들었습니다.",
        "확인표는 팀이 만든 것이고 피평가자는 반려 사유만 분류했습니다.",
    )
    assert x.action == "반려 사유만 분류했습니다."
    assert x.situation == ""


def test_unrelated_situation_is_kept():
    x = send(service(), "가상 접수 반려가 많았습니다. 제가 확인표를 만들었습니다.", F)
    assert x.situation == "가상 접수 반려가 많았습니다."


def test_unrelated_own_duty_is_kept():
    duty = "저는 가상 접수 창구를 담당했습니다."
    x = send(service(), duty, "제가 반려 확인표를 만들었습니다.", F)
    assert "접수 창구를 담당했습니다" in x.task


def test_appended_action_keeps_situation():
    s = service()
    before = send(s, A).situation
    assert send(s, LIST).situation == before


def test_correction_without_own_role_is_still_rejected():
    s = service()
    action = send(s, A).action
    with pytest.raises(ValueError, match="제작 주체를 확인하세요."):
        send(s, "확인표는 팀이 만든 것입니다.")
    assert send(s).action == action
