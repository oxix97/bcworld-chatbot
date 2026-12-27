"""대화 한 번에 적은 여러 문장을 나누어 기록합니다(#193). 모두 지어낸 가상 사례입니다."""

import pytest

from review_chatbot.domain.models import C, P
from review_chatbot.services.review import ReviewService

CHECK = "제가 가상 신청서를 점검했습니다."
CHECKED = "가상 신청서를 점검했습니다."


def service(*, role="", stage=""):
    s = ReviewService()
    if role:
        s.run(P[0], "role", role)
    if stage:
        s.run(P[0], "stage", stage)
    return s


def send(s, *texts, key=P[0]):
    for text in texts:
        s.run(key, text=text)
    return s.r.experiences[s.r.entries[key].source]


@pytest.mark.parametrize(
    ("stage", "text", "action", "result"),
    [
        ("", f"{CHECK} 누락이 5건에서 2건으로 줄었습니다.", CHECKED, "누락이 5건에서 2건으로 줄었습니다."),
        ("", f"{CHECK} 그리고 누락 항목을 정리했습니다.", f"{CHECKED} 누락 항목을 정리했습니다.", ""),
        (
            "",
            f"{CHECK} 제가 확인표를 만들었습니다. 문의가 줄었습니다.",
            f"{CHECKED} 확인표를 만들었습니다.",
            "문의가 줄었습니다.",
        ),
        (
            "",
            "가상 신청서 접수가 몰렸습니다. 제가 접수 순서를 정리했습니다. 대기 시간이 줄었습니다.",
            "접수 순서를 정리했습니다.",
            "대기 시간이 줄었습니다.",
        ),
        ("", f"{CHECK}\n누락이 5건에서 2건으로 줄었습니다.", CHECKED, "누락이 5건에서 2건으로 줄었습니다."),
        ("", "제가 가상 신청서를 점검했어요. 누락도 줄었어요.", CHECKED, "누락도 줄었습니다."),
        (
            "",
            "제가 가상 신청서 40건을 점검했습니다. 제가 누락 5건을 정리했습니다. 문의가 9건 줄었습니다.",
            "가상 신청서 40건을 점검했습니다. 누락 5건을 정리했습니다.",
            "문의가 9건 줄었습니다.",
        ),
        ("", f"{CHECK} 처리가 1.5배 빨라졌습니다.", CHECKED, "처리가 1.5배 빨라졌습니다."),
        (
            "",
            "제가 가상 신청서를 대조해 차이를 찾았습니다. 차이는 입력 누락이었습니다.",
            "가상 신청서를 대조했습니다.",
            "차이를 찾았습니다. 차이는 입력 누락이었습니다.",
        ),
        ("", f"{CHECK} 눈에 띄는 변화는 없었습니다.", CHECKED, "눈에 띄는 변화는 없었습니다."),
        (
            "하향 1차",
            "피평가자가 가상 신청서를 점검했습니다. 누락이 5건에서 2건으로 줄었습니다.",
            CHECKED,
            "누락이 5건에서 2건으로 줄었습니다.",
        ),
        (
            "하향 1차",
            "피평가자가 가상 신청서를 점검했습니다. 제가 기준표를 공유해 주었습니다. 누락이 줄었습니다.",
            CHECKED,
            "누락이 줄었습니다.",
        ),
    ],
)
def test_sentences_in_one_message_are_all_recorded(stage, text, action, result):
    s = service(role="직책자" if stage else "", stage=stage)
    x = send(s, text)
    assert (x.action, x.result) == (action, result)
    body = s.r.entries[P[0]].body
    for sentence in f"{action} {result}".split(". "):
        assert sentence.rstrip(".") in body
    if result:
        assert s.r.entries[P[0]].turns[-1].action == "DRAFT"


@pytest.mark.parametrize(
    "extra",
    [
        "감사합니다.",
        "초안을 작성해 주세요.",
        "다음에는 확인표를 만들겠습니다.",
        "결과는 잘 모르겠습니다.",
        "이렇게 써도 되나요?",
    ],
)
def test_sentences_that_are_not_evidence_are_left_out(extra):
    x = send(service(), f"{CHECK} {extra}")
    assert (x.action, x.result) == (CHECKED, "")


def test_situation_before_action():
    x = send(service(), "가상 신청서 반려가 많았습니다. 제가 반려 사유를 분석했습니다.")
    assert "반려가 많았습니다" in x.situation
    assert x.action == "반려 사유를 분석했습니다."


def test_responsibility_before_action():
    x = send(service(), "제가 가상 신청서 점검을 담당했습니다. 누락 항목을 정리했습니다.")
    assert "점검을 담당했습니다" in x.task
    assert x.action == "누락 항목을 정리했습니다."


def test_team_sentence_is_not_own_action():
    x = send(service(), f"{CHECK} 팀은 안내문을 배포했습니다.")
    assert x.team_action == "팀은 안내문을 배포했습니다."
    assert "안내문" not in x.action


@pytest.mark.parametrize(
    "other",
    [
        "팀원들은 안내문을 배포했습니다.",
        "우리 팀에서는 안내문을 배포했습니다.",
        "동료가 안내문을 배포했습니다.",
        "팀장님께서 안내문을 배포했습니다.",
        "김 대리가 안내문을 배포했습니다.",
        "담당 부서에서 안내문을 배포했습니다.",
    ],
)
def test_other_actor_without_team_particle_is_not_own_action(other):
    x = send(service(), f"{CHECK} {other}")
    assert x.action == CHECKED
    # 성은 빼고 직급만 남깁니다(#240).
    assert x.team_action == other.removeprefix("김 ")


def test_team_clause_split_from_own_clause():
    x = send(service(), "제가 신청서를 점검했고 팀은 안내문을 배포했습니다. 누락이 줄었습니다.")
    assert x.action == "신청서를 점검했습니다."
    assert x.team_action == "팀은 안내문을 배포했습니다."


def test_passive_sentence_without_actor_is_result():
    x = send(service(), f"{CHECK} 밀린 서류가 모두 정리됐습니다.")
    assert (x.action, x.result) == (CHECKED, "밀린 서류가 모두 정리됐습니다.")


def test_plan_noun_in_past_action_is_kept():
    x = send(service(), "제가 주간 계획을 수립했습니다. 제가 예정표를 배포했습니다.")
    assert x.action == "주간 계획을 수립했습니다. 예정표를 배포했습니다."


def test_two_sentence_role_correction():
    x = send(
        service(),
        "제가 반려 사유를 분류하고 확인표를 만들었습니다.",
        "사실 확인표는 팀이 만들었습니다. 저는 반려 사유만 분류했습니다.",
    )
    assert x.action == "반려 사유만 분류했습니다."
    assert "확인표는 팀이 만들었습니다" in x.team_action


def test_count_correction_in_second_sentence():
    x = send(
        service(),
        "제가 가상 신청서 누락 5건을 정리했습니다.",
        "수치를 잘못 적었습니다. 누락은 5건이 아니라 3건으로 정정합니다.",
    )
    assert x.action == "가상 신청서 누락 3건을 정리했습니다."
    assert not x.conflict


def test_conflicting_count_in_any_sentence_is_held():
    x = send(
        service(),
        "제가 가상 신청서 누락 5건을 정리했습니다.",
        "제가 확인표를 만들었습니다. 누락 7건을 찾았습니다.",
    )
    assert x.conflict
    assert x.action == "가상 신청서 누락 5건을 정리했습니다."
    assert not x.result


def test_two_sentence_competency_answer_is_appended():
    s = service()
    send(s, f"{CHECK} 누락이 5건에서 2건으로 줄었습니다.")
    s.run(P[0], "confirm")
    s.run(C[0], "link", source=P[0])
    send(s, "누락 원인을 분석했습니다. 제가 확인 순서를 바꿔 팀에 공유했습니다.", key=C[0])
    body = s.r.entries[C[0]].body
    for sentence in (CHECKED, "누락 원인을 분석했습니다", "확인 순서를 바꿔 팀에 공유했습니다"):
        assert sentence.rstrip(".") in body


def test_lead_self_review_records_only_the_action():
    x = send(service(role="직책자"), "가상 신청서 접수가 몰렸습니다. 제가 접수 순서를 정리했습니다.")
    assert x.action == "접수 순서를 정리했습니다."


def test_sentences_without_own_subject_ask_for_the_action():
    s = service()
    x = send(s, "가상 신청서를 점검했습니다. 누락이 줄었습니다.")
    assert (x.action, x.result) == ("", "")
    assert s.r.entries[P[0]].turns[-1].reply == "직접 어떤 일을 하셨나요?"


def test_later_message_is_appended_to_earlier_action():
    x = send(service(), CHECK, "제가 확인표도 만들었습니다. 문의가 줄었습니다.")
    assert x.action == f"{CHECKED} 확인표도 만들었습니다."


@pytest.mark.parametrize(
    "other",
    [
        "동료 두 명이 번역본을 검토했습니다.",
        "신규 인원이 혼자 처리했습니다.",
        "협력 업체에서 자료를 배포했습니다.",
        "지수가 확인표를 만들었습니다.",
    ],
)
def test_sentence_that_may_have_another_subject_is_not_own_action(other):
    x = send(service(), f"{CHECK} {other}")
    assert x.action == CHECKED


@pytest.mark.parametrize(
    "other",
    [
        "팀원 모두 안내문을 배포했습니다.",
        "팀 전체가 안내문을 배포했습니다.",
        "동료들 전원이 안내문을 배포했습니다.",
    ],
)
def test_whole_team_sentence_is_team_action(other):
    x = send(service(), f"{CHECK} {other}")
    assert (x.action, x.team_action) == (CHECKED, other)


def test_other_actor_clause_after_own_clause_is_split():
    x = send(service(), "제가 가상 신청서를 점검했고 동료가 안내문을 배포했습니다. 누락이 줄었습니다.")
    assert x.action == CHECKED
    assert x.team_action == "동료가 안내문을 배포했습니다."


COUNTED = "제가 가상 신청서 40건을 점검했습니다. 누락 5건을 찾았습니다."


# 이슈 #218: 다른 항목의 건수가 든 새 행동은 앞 수치와 충돌하지 않습니다.
@pytest.mark.parametrize(
    ("text", "action", "result"),
    [
        (
            "제가 안내문 3건을 만들었습니다.",
            "가상 신청서 40건을 점검했습니다. 안내문 3건을 만들었습니다.",
            "누락 5건을 찾았습니다.",
        ),
        (
            "제가 안내문 3건을 만들었습니다. 문의 2건이 줄었습니다.",
            "가상 신청서 40건을 점검했습니다. 안내문 3건을 만들었습니다.",
            "누락 5건을 찾았습니다. 문의 2건이 줄었습니다.",
        ),
    ],
)
def test_new_action_with_another_item_count_is_added(text, action, result):
    x = send(service(), COUNTED, text)
    assert (x.action, x.result, x.conflict) == (action, result, False)


@pytest.mark.parametrize(
    "text",
    [
        "제가 신청서 38건을 점검했습니다.",
        "제가 확인한 신청서 38건을 정리했습니다.",
        "누락은 3건이었습니다.",
        "제가 3건을 만들었습니다.",
        "안내문은 3건이었습니다.",
        "제가 안내문 3건을 만들었습니다. 누락 7건을 찾았습니다.",
    ],
)
def test_same_or_unclear_item_count_is_still_a_conflict(text):
    x = send(service(), COUNTED, text)
    assert x.conflict
    assert (x.action, x.result) == ("가상 신청서 40건을 점검했습니다.", "누락 5건을 찾았습니다.")
