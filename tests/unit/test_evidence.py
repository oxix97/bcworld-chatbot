import pytest
from pydantic import ValidationError

from review_chatbot.domain.models import Experience
from review_chatbot.policies.evidence import (
    mark_memo,
    missing_gaps,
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


def test_shortfall_missing_gaps_and_remaining_questions():
    goal_actual = Experience(
        situation="가상 하늘빛 우체국 안내 설명회 모집 목표가 40명이었는데 실제 참석자는 28명이었습니다.",
        goal="40",
        actual="28",
        unit="명",
    )
    assert missing_gaps(goal_actual, None, []) == ["원인", "대응", "계획"]
    assert remaining_questions(goal_actual, None, []) == 3

    with_cause = goal_actual.model_copy(
        update={"cause": "행사 일주일 전에만 공지를 올려 일정 조율이 어려웠습니다."}
    )
    assert missing_gaps(with_cause, None, []) == ["대응", "계획"]
    assert remaining_questions(with_cause, None, []) == 2

    with_empty_response = with_cause.model_copy(update={"empty_response": True})
    assert missing_gaps(with_empty_response, None, []) == ["계획"]
    assert remaining_questions(with_empty_response, None, []) == 1

    with_plan = with_empty_response.model_copy(
        update={"plan": "다음 분기에는 행사 3주 전부터 사전 신청 안내를 발송하겠습니다."}
    )
    assert missing_gaps(with_plan, None, []) == []
    assert remaining_questions(with_plan, None, []) == 0

    competency_full = with_plan.model_copy(
        update={"action": "지연 원인을 분석해 사전 안내를 보완했습니다."}
    )
    assert missing_gaps(competency_full, "문제해결능력", ["문제해결능력"]) == []
    assert remaining_questions(competency_full, "문제해결능력", ["문제해결능력"]) == 0

    exhausted = with_cause.model_copy(update={"asked": ["업무", "원인", "대응"]})
    assert remaining_questions(exhausted, None, [], active_ask=False) == 0


def test_shortfall_evidence_sources_tracks_and_excludes_meta_fields():
    memo = mark_memo(
        Experience(
            situation="가상 안내 설명회 목표 미달",
            goal="40",
            actual="28",
            unit="명",
            empty_response=True,
        )
    )
    assert memo.evidence_sources == {
        "situation": "memo",
        "goal": "memo",
        "actual": "memo",
    }

    added = memo.model_copy(deep=True)
    added.cause = "공지 시점이 늦었습니다."
    added.response = "미응답자에게 개별 연락했습니다."
    added.plan = "사전 안내를 3주 전에 발송하겠습니다."
    added.empty_response = False
    added.evidence_sources = sync_sources(memo, added, "answer")
    assert added.evidence_sources == {
        "situation": "memo",
        "goal": "memo",
        "actual": "memo",
        "cause": "answer",
        "response": "answer",
        "plan": "answer",
    }

    cleared = added.model_copy(deep=True)
    cleared.response = ""
    cleared.empty_response = True
    cleared.evidence_sources = sync_sources(added, cleared, "answer")
    assert cleared.evidence_sources == {
        "situation": "memo",
        "goal": "memo",
        "actual": "memo",
        "cause": "answer",
        "plan": "answer",
    }
