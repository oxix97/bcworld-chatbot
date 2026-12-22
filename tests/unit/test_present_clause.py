""""…하고"로 이어 쓴 앞 절을 "…했고"와 같게 끝맺습니다(#207). 모두 지어낸 가상 사례입니다."""

import pytest

from review_chatbot.domain.models import P
from review_chatbot.services.review import ReviewService

INTRO = "제가 맡은 부분은 다음과 같습니다."
TEAM = "팀은 안내문을 배포했습니다."
FIELDS = ("team_action", "action", "result", "situation", "task")


def draft(text, op="import", stage=None):
    s = ReviewService()
    if stage:
        s.run(P[0], "role", "직책자")
        s.run(P[0], "stage", stage)
    s.run(P[0], op, text=text)
    return s


def experience(s):
    return s.r.experiences[s.r.entries[P[0]].source]


def evidence(s):
    return s.r.entries[P[0]].body, *(getattr(experience(s), f) for f in FIELDS)


@pytest.mark.parametrize(
    "template",
    [
        "제가 목록을 {}고 팀은 안내문을 배포했습니다.",
        "팀은 목록을 {}고 제가 가상 신청서를 점검했습니다.",
    ],
)
@pytest.mark.parametrize(
    ("present", "past"),
    [
        ("정리하", "정리했"),
        ("개선하", "개선했"),
        ("만들", "만들었"),
        ("찾", "찾았"),
        ("바꾸", "바꿨"),
        ("고치", "고쳤"),
        ("나누", "나눴"),
        ("맡", "맡았"),
        ("세우", "세웠"),
        ("모으", "모았"),
        ("옮기", "옮겼"),
        ("늘리", "늘렸"),
        ("알리", "알렸"),
        ("보내", "보냈"),
        ("막", "막았"),
    ],
)
def test_present_clause_reads_like_past(present, past, template):
    assert evidence(draft(template.format(present))) == evidence(
        draft(template.format(past))
    )


@pytest.mark.parametrize(
    ("op", "text", "body"),
    [
        (
            "import",
            "제가 가상 회의록을 정리하고 팀은 공유 폴더를 구축했습니다.",
            f"팀은 공유 폴더를 구축했습니다. {INTRO} 제가 가상 회의록을 정리했습니다.",
        ),
        (
            "import",
            "제가 가상 신청서를 대조하며 팀은 안내문을 배포했습니다.",
            f"{TEAM} {INTRO} 제가 가상 신청서를 대조했습니다.",
        ),
        (
            "import",
            "제가 신청서를 대조하고 누락을 찾고 팀은 안내문을 배포했습니다.",
            f"{TEAM} {INTRO} 제가 신청서를 대조했습니다. 누락을 찾았습니다.",
        ),
        (
            "import",
            "제가 신청서를 확인하지 않고 팀은 안내문을 배포했습니다.",
            f"{TEAM} {INTRO} 제가 신청서를 확인하지 않았습니다.",
        ),
        (
            "chat",
            "제가 확인표를 만들고 팀은 안내문을 배포했습니다. 문의가 줄었습니다.",
            f"{TEAM} {INTRO} 확인표를 만들었습니다. 문의가 줄었습니다.",
        ),
    ],
)
def test_draft(op, text, body):
    assert draft(text, op).r.entries[P[0]].body == body


@pytest.mark.parametrize(
    ("text", "action"),
    [
        ("제가 목록을 정리하고 팀은 안내문을 배포할 예정입니다.", "제가 목록을 정리하고"),
        ("제가 목록을 정리하고 팀은 안내문을 배포하고 있습니다.", "제가 목록을 정리하고"),
        ("저는 목록을 정리하고 팀은 안내문을 배포합니다.", "저는 목록을 정리하고"),
        (
            "제가 목록을 정리하려고 하고 팀은 안내문을 배포했습니다.",
            "제가 목록을 정리하려고 하고",
        ),
        ("제가 목록을 정리하고 팀은 안내문을 배포 중임.", "제가 목록을 정리하고"),
        ("제가 목록을 정리하고 팀은 안내문을 배포하고 있음.", "제가 목록을 정리하고"),
        ("제가 목록을 정리하고 팀은 안내문을 배포해야 함.", "제가 목록을 정리하고"),
        ("제가 목록을 정리하고 팀은 안내문을 배포하기로 했습니다.", "제가 목록을 정리하고"),
        ("제가 처리 시간을 줄이고 팀은 안내문을 배포했습니다.", "제가 처리 시간을 줄이고"),
    ],
)
def test_unfinished_work_is_not_closed(text, action):
    assert experience(draft(text)).action.rstrip(".") == action


def test_downward_chat_closes_present_clause():
    s = draft(
        "피평가자가 확인표를 만들고 팀은 안내문을 배포했습니다. 문의가 줄었습니다.",
        "chat",
        "하향 1차",
    )
    assert s.r.entries[P[0]].body == (
        f"피평가자는 확인표를 만들었습니다. 문의가 줄었습니다. {TEAM}"
    )


def test_sentence_without_team_is_unchanged():
    text = "제가 가상 신청서를 점검하고 누락 항목을 정리했습니다."
    assert experience(draft(text)).action == text


def test_chat_does_not_close_before_ongoing_other_actor():
    s = draft("제가 확인표를 만들고 동료는 안내문을 배포합니다.", "chat")
    assert not s.r.experiences or all(
        "만들었" not in e.action for e in s.r.experiences.values()
    )


@pytest.mark.parametrize(
    ("text", "field", "sentence"),
    [
        (
            "제가 안내문을 보냈고 팀은 양식을 바꿨습니다.",
            "action",
            "제가 안내문을 보냈습니다.",
        ),
        (
            "제가 문서를 썼는데 팀은 안내문을 배포했습니다.",
            "action",
            "제가 문서를 썼습니다.",
        ),
        (
            "제가 목록을 갖고 있고 팀은 안내문을 배포했습니다.",
            "action",
            "제가 목록을 갖고 있고",
        ),
    ],
)
def test_every_past_syllable_closes(text, field, sentence):
    value = getattr(experience(draft(text)), field)
    assert value in (sentence, f"{sentence}.")
