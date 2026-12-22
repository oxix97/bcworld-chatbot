"""행동과 수치 결과를 한 문장으로 이어 씁니다(#212). 모두 지어낸 가상 사례입니다."""

import pytest

from review_chatbot.domain.models import P
from review_chatbot.services.review import ReviewService

FIRST = "제가 가상 신청서 40건을 점검해 누락 5건을 찾았습니다."


def send(s, text):
    s.run(P[0], text=text)
    return s.r.experiences[s.r.entries[P[0]].source]


@pytest.mark.parametrize(
    ("text", "action", "result"),
    [
        (FIRST, "가상 신청서 40건을 점검했습니다.", "누락 5건을 찾았습니다."),
        (
            "제가 신청서 40건을 점검했고 누락 5건을 찾았습니다.",
            "신청서 40건을 점검했습니다.",
            "누락 5건을 찾았습니다.",
        ),
        ("제가 신청서를 점검해 누락 5건을 찾았습니다.", "신청서를 점검했습니다.", "누락 5건을 찾았습니다."),
        ("제가 신청서를 대조해 오류를 5건 줄였습니다.", "신청서를 대조했습니다.", "오류를 5건 줄였습니다."),
        (
            "제가 3월 신청서 40건을 점검해 누락 5건을 찾았습니다.",
            "3월 신청서 40건을 점검했습니다.",
            "누락 5건을 찾았습니다.",
        ),
        (
            "제가 신청서 40건을 점검해 누락 5건과 오류 2건을 찾았습니다.",
            "신청서 40건을 점검했습니다.",
            "누락 5건과 오류 2건을 찾았습니다.",
        ),
        (
            "제가 안내문을 고쳐 처리 시간을 40분에서 30분으로 줄였습니다.",
            "안내문을 고쳤습니다.",
            "처리 시간을 40분에서 30분으로 줄였습니다.",
        ),
    ],
)
def test_joined_sentence_is_recorded(text, action, result):
    x = send(ReviewService(), text)
    assert (x.action, x.result) == (action, result)


@pytest.mark.parametrize("first", [FIRST, "제가 3월 신청서 40건을 점검해 누락 5건을 찾았습니다."])
@pytest.mark.parametrize("correction", ["누락 3건으로 정정합니다.", "5건이 아니라 3건으로 정정합니다."])
def test_joined_sentence_then_correction(first, correction):
    s = ReviewService()
    send(s, first)
    x = send(s, correction)
    assert x.result == "누락 3건을 찾았습니다."
    assert "5건" not in x.facts
