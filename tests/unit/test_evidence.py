import pytest
from pydantic import ValidationError

from review_chatbot.domain.models import Experience
from review_chatbot.policies.evidence import (
    mark_memo,
    remaining_questions,
    sync_sources,
)
from review_chatbot.policies.questions import missing


@pytest.mark.parametrize(
    ("fields", "skill", "recs", "expected"),
    [
        ({}, None, [], "업무"),
        ({"situation": "가상 결산 서류 누락"}, None, [], "행동"),
        ({"action": "제가 가상 전표를 대조했습니다."}, None, [], "결과"),
        (
            {
                "situation": "가상 결산 서류 누락",
                "action": "제가 가상 전표를 대조했습니다.",
                "result": "오류를 발견했습니다.",
            },
            None,
            [],
            None,
        ),
        (
            {
                "situation": "가상 결산 서류 누락",
                "action": "제가 반려 사유를 분석해 확인표를 만들었습니다.",
                "result": "누락을 발견했습니다.",
            },
            "문제해결능력",
            ["문제해결능력"],
            None,
        ),
        (
            {
                "situation": "가상 전표 대조",
                "action": "전표와 증빙을 대조했습니다.",
                "result": "중복 1건을 찾았습니다.",
            },
            "전문성",
            ["전문성"],
            None,
        ),
        (
            {
                "situation": "가상 서류 확인",
                "action": "반려 사유를 분류했습니다.",
                "result": "누락을 발견했습니다.",
            },
            "문제해결능력",
            ["문제해결능력"],
            "문제해결능력",
        ),
        (
            {
                "situation": "가상 전표 확인",
                "action": "전표를 검토했습니다.",
                "result": "오류를 찾았습니다.",
            },
            "전문성",
            ["전문성"],
            "전문성",
        ),
    ],
)
def test_missing_skips_filled_fields(fields, skill, recs, expected):
    assert missing(Experience(**fields), skill, recs) == expected


def test_sync_sources_preserves_memo_and_marks_answer():
    memo = mark_memo(
        Experience(
            situation="가상 결산",
            team_action="확인표를 만들었습니다.",
            action="제가 반려 사유를 분석했습니다.",
        )
    )
    assert memo.evidence_sources == {
        "situation": "memo",
        "team_action": "memo",
        "action": "memo",
    }

    added = memo.model_copy(deep=True)
    added.result = "누락을 발견했습니다."
    added.evidence_sources = sync_sources(memo, added, "answer")
    assert added.evidence_sources == {
        "situation": "memo",
        "team_action": "memo",
        "action": "memo",
        "result": "answer",
    }

    revised = added.model_copy(deep=True)
    revised.action = "제가 원인을 분석해 확인표를 만들었습니다."
    revised.team_action = ""
    revised.evidence_sources = sync_sources(added, revised, "answer")
    assert revised.evidence_sources == {
        "situation": "memo",
        "action": "answer",
        "result": "answer",
    }


@pytest.mark.parametrize(
    ("fields", "asked", "active_ask", "expected"),
    [
        (
            {
                "situation": "가상 결산",
                "action": "원인을 분석했습니다.",
                "result": "누락을 발견했습니다.",
            },
            [],
            False,
            0,
        ),
        (
            {"situation": "가상 결산", "action": "원인을 분석했습니다."},
            [],
            False,
            1,
        ),
        (
            {"situation": "가상 결산"},
            ["행동"],
            True,
            2,
        ),
        (
            {"situation": "가상 결산", "action": "원인을 분석했습니다."},
            ["행동", "결과"],
            True,
            1,
        ),
        (
            {"situation": "가상 결산", "action": "원인을 분석했습니다."},
            ["행동", "결과"],
            False,
            0,
        ),
        (
            {},
            ["업무", "행동", "결과"],
            False,
            0,
        ),
        (
            {},
            ["업무", "행동", "결과"],
            True,
            1,
        ),
        (
            {"situation": "가상 결산", "conflict": True},
            ["행동"],
            True,
            0,
        ),
    ],
)
def test_remaining_questions_counts_and_caps(fields, asked, active_ask, expected):
    x = Experience(**fields, asked=asked)
    assert remaining_questions(x, None, [], active_ask=active_ask) == expected


def test_experience_rejects_invalid_evidence_source():
    with pytest.raises(ValidationError):
        Experience(evidence_sources={"action": "unknown"})
