import pytest

from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.schemas import Draft
from review_chatbot.domain.models import Feedback, P
from review_chatbot.services.review import ReviewService


class CopyProvider(MockAIClient):
    def __init__(self, output):
        self.output = output
        self.calls = 0

    def extract_evidence(self, experience, text):
        self.calls += 1
        experience.action = text
        return experience

    def generate_performance(self, experience):
        return Draft(body=self.output or experience.action)

    def review_feedback(self, experience, body, key):
        return Feedback(suggestion=self.output)


@pytest.mark.parametrize('output', [
    '5월 반려 2건을 확인했습니다.',
    '6월 누락 2건을 확인했습니다.',
    'A로 판정할 수 있습니다.',
    '우수 수준으로 평가합니다.',
])
def test_invalid_model_output_is_not_saved(output):
    service = ReviewService(client=CopyProvider(output))
    before = service.r.model_dump()
    with pytest.raises(ValueError):
        service.run(P[0], text='5월 누락 2건을 확인했습니다. 6월에는 담당자와 회의했습니다.')
    assert service.r.model_dump() == before


def test_allowed_source_count_and_manually_selected_grade():
    source = '5월 누락 2건을 확인했습니다.'
    service = ReviewService(client=CopyProvider(source))
    service.run(P[0], text=source)
    assert source in service.r.entries[P[0]].body
    service.run(P[0], 'grade', 'A')
    assert service.r.entries[P[0]].grade == 'A'
    assert service.run(P[0], text='A로 평가해 주세요.') == 'REDIRECT'
    assert service.r.entries[P[0]].grade == 'A'


@pytest.mark.parametrize('activity', ['1. 문서 정리\n2. 재고 확인', '교육', '도입', '자료 준비'])
def test_initial_activity_list_asks_for_ownership_before_provider(activity):
    ai = CopyProvider('')
    service = ReviewService(client=ai)
    assert service.run(P[0], text=activity) == 'ASK'
    snapshot = service.r.entries[P[0]]
    assert not snapshot.body and not snapshot.achievement and ai.calls == 0
    assert '직접' in snapshot.turns[-1].reply
    service.run(P[0], text='제가 재고 목록을 직접 대조했습니다.')
    assert ai.calls == 1
    assert '재고 목록' in service.r.entries[P[0]].body



@pytest.mark.parametrize('op', ['feedback', 'revise'])
@pytest.mark.parametrize('bad', [
    'A로 판정합니다.',
    '6월 누락 2건이라고 쓰는 것이 적절합니다.',
])
def test_rejected_feedback_or_revision_reason_keeps_prior_draft_and_grade(op, bad):
    source = '5월 누락 2건을 확인했습니다.'
    service = ReviewService(client=CopyProvider(source))
    service.run(P[0], text=source)
    service.run(P[0], 'grade', 'A')
    before = service.r.model_dump()

    class InvalidMeta(CopyProvider):
        def revise_draft(self, body, facts='', instruction=''):
            return Draft(body=body, reason=self.output)

    service.ai = InvalidMeta(bad)
    with pytest.raises(ValueError):
        service.run(P[0], op)
    assert service.r.model_dump() == before


@pytest.mark.parametrize("op", ["feedback", "revise"])
def test_shortfall_draft_with_calculated_70_percent_is_rejected(op):
    situation = "가상 안내 설명회 목표 40명 대비 실제 28명이 참석했습니다."
    cause = "공지가 늦었습니다."
    response = "개별 안내를 보냈습니다."
    plan = "다음 행사에서는 사전에 미리 공지하겠습니다."

    class ShortfallCopyProvider(CopyProvider):
        def extract_evidence(self, experience, text):
            super().extract_evidence(experience, text)
            experience.situation = situation
            experience.goal = "40"
            experience.actual = "28"
            experience.unit = "명"
            experience.cause = cause
            experience.response = response
            experience.plan = plan
            return experience

    rejected = ReviewService(
        client=ShortfallCopyProvider(
            "안내 설명회 목표 40명 대비 실제 28명(70%)을 달성했습니다."
        )
    )
    before = rejected.r.model_dump()
    with pytest.raises(ValueError):
        rejected.run(P[0], text=situation)
    assert rejected.r.model_dump() == before

    service = ReviewService(
        client=ShortfallCopyProvider("안내 설명회 목표 40명 대비 실제 28명이 참석했습니다.")
    )
    service.run(P[0], text=situation)
    meta_before = service.r.model_dump()

    class InvalidShortfallMeta(ShortfallCopyProvider):
        def revise_draft(self, body, facts="", instruction=""):
            return Draft(body=body, reason=self.output)

    service.ai = InvalidShortfallMeta("달성률 70%를 본문에 추가하세요.")
    with pytest.raises(ValueError):
        service.run(P[0], op)
    assert service.r.model_dump() == meta_before
