from pathlib import Path

import pytest

from review_chatbot.ai.prompts import QUESTIONS, SHORTFALL_CHIPS
from review_chatbot.ai.splitter import extract_goal_actual
from review_chatbot.domain.models import Experience, P, Performance, Review
from review_chatbot.policies import safety
from review_chatbot.policies.evidence import mark_memo
from review_chatbot.policies.grounding import bindings
from review_chatbot.policies.questions import SHORTFALL_GAPS, is_shortfall
from review_chatbot.services.review import ReviewService

ROOT = Path(__file__).resolve().parents[2]


def _load_v2_cases(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from evals.kpi_cases import corpus_v2

    return {case["id"]: case for case in corpus_v2()}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("목표 40명 → 28명으로 미달", ("40", "28", "명")),
        ("목표 40명 → 실제 28명", ("40", "28", "명")),
        ("40명 목표, 28명 달성", ("40", "28", "명")),
        ("40명 목표, 28명 미달", ("40", "28", "명")),
        ("40명 목표, 28명만 참석", ("40", "28", "명")),
        ("40명 목표, 실제 28명", ("40", "28", "명")),
        ("목표 40명, 실적 28명", ("40", "28", "명")),
        ("목표는 40명이었고 실적은 28명이었습니다.", ("40", "28", "명")),
        ("목표 1,200건 대비 실제 950건", ("1,200", "950", "건")),
        ("목표 95.5% 대비 실제 82.3%", ("95.5", "82.3", "%")),
        ("목표 30명 중 22건 처리", ("30", "22", "")),
        ("40명 목표, 2026년 5월 진행", ("", "", "")),
    ],
)
def test_extract_goal_actual_conversation_variants(text, expected):
    assert extract_goal_actual(text) == expected


def test_shortfall_sentence_does_not_overwrite_task():
    s = ReviewService()
    assert s.run(P[0], text="목표 40명 → 28명으로 미달") == "ASK"
    entry = s.r.entries[P[0]]
    exp = s.r.experiences[entry.source]
    assert (exp.goal, exp.actual, exp.unit) == ("40", "28", "명")
    assert exp.task == ""
    assert exp.result == ""
    assert entry.turns[-1].reply == QUESTIONS["원인"]

    r = Review()
    existing = Experience(situation="가상 설명회 운영", task="설명회 참석자 모집 담당")
    r.experiences[existing.id] = existing
    r.entries[P[0]] = Performance(source=existing.id)
    s2 = ReviewService(r)
    assert s2.run(P[0], text="목표 40명 → 28명으로 미달") == "ASK"
    assert s2.r.experiences[existing.id].task == "설명회 참석자 모집 담당"


def test_shortfall_chips_policy_and_roundtrip():
    assert tuple(SHORTFALL_CHIPS) == SHORTFALL_GAPS
    assert "따로 시도한 일은 없어요." in SHORTFALL_CHIPS["대응"]
    for chips in SHORTFALL_CHIPS.values():
        assert len(chips) == 3
        for chip in chips:
            assert safety.guard(chip) is None
            assert bindings(chip) == (set(), set())

    for response_chip in (SHORTFALL_CHIPS["대응"][0], "따로 시도한 일은 없어요."):
        s = ReviewService()
        turns = [
            "가상 안내 설명회 참석자 모집 목표 40명 → 실제 28명",
            SHORTFALL_CHIPS["원인"][0],
            response_chip,
            SHORTFALL_CHIPS["계획"][0],
        ]
        actions = [s.run(P[0], text=t) for t in turns]
        assert actions == ["ASK", "ASK", "ASK", "DRAFT"]
        entry = s.r.entries[P[0]]
        exp = s.r.experiences[entry.source]
        assert entry.quality == "SUFFICIENT"
        assert exp.cause == SHORTFALL_CHIPS["원인"][0]
        assert exp.plan == SHORTFALL_CHIPS["계획"][0]
        if response_chip == "따로 시도한 일은 없어요.":
            assert exp.empty_response is True
            assert exp.response == ""
            assert "따로 시도한" not in entry.body
            assert "따로 시도한" not in entry.achievement
        else:
            assert exp.empty_response is False
            assert exp.response == response_chip


@pytest.mark.parametrize(
    "empty_text",
    [
        "따로 시도한 일은 없어요.",
        "따로 시도한 대응은 없었습니다.",
        "별도 대응은 하지 못했습니다.",
        "없어요.",
    ],
)
def test_shortfall_empty_response_variants_and_no_fabrication(empty_text):
    s = ReviewService()
    assert s.run(P[0], text="가상 전시장 점검 목표 20회 → 실제 14회") == "ASK"
    assert s.run(P[0], text="원인은 교대 일정이 잦아 점검 시간 확보가 어려웠기 때문입니다.") == "ASK"
    assert s.run(P[0], text=empty_text) == "ASK"

    entry = s.r.entries[P[0]]
    exp = s.r.experiences[entry.source]
    assert exp.response == ""
    assert exp.empty_response is True
    assert entry.turns[-1].reply == QUESTIONS["계획"]

    assert (
        s.run(P[0], text="다음 달부터는 교대 직후 10분 점검 시간을 고정으로 배정하겠습니다.")
        == "DRAFT"
    )
    assert exp.empty_response is True
    assert exp.response == ""
    for text in (entry.body, entry.achievement):
        assert "따로 시도한" not in text
        assert "별도 대응" not in text
        assert "없어요" not in text


def test_shortfall_unknown_answer_transitions_to_partial():
    s = ReviewService()
    assert s.run(P[0], text="가상 설명회 목표 40명 → 실제 28명") == "ASK"
    assert s.run(P[0], text="원인은 공지가 늦었던 점이었습니다.") == "ASK"
    assert s.run(P[0], text="제가 미응답자에게 개별 연락을 했습니다.") == "ASK"
    assert s.run(P[0], text="모르겠어요") == "PARTIAL"

    entry = s.r.entries[P[0]]
    exp = s.r.experiences[entry.source]
    assert exp.plan == ""
    assert entry.quality == "PARTIAL"
    assert entry.turns[-1].reply == "추가 작성하거나 현재 근거를 검토하세요."


def test_shortfall_numbers_in_cause_response_plan_do_not_trigger_conflict():
    s = ReviewService()
    turns = [
        "가상 자료실 서류 검수 목표 30건 → 실제 21건",
        "원인은 마감 7일 전 공지가 늦었던 점이었습니다.",
        "제가 미응답자 10건에 대해 개별 연락을 했습니다.",
        "앞으로는 마감 5일 전 2건씩 중간 점검하겠습니다.",
    ]
    actions = [s.run(P[0], text=t) for t in turns]
    assert actions == ["ASK", "ASK", "ASK", "DRAFT"]
    entry = s.r.entries[P[0]]
    exp = s.r.experiences[entry.source]
    assert exp.conflict is False
    assert entry.quality == "SUFFICIENT"
    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"


def test_shortfall_memo_prefilled_accepts_direct_cause_and_keeps_sources():
    r = Review()
    exp = mark_memo(
        Experience(
            situation="가상 안내 설명회 참석자 모집",
            goal="40",
            actual="28",
            unit="명",
        )
    )
    r.experiences[exp.id] = exp
    r.entries[P[0]] = Performance(source=exp.id)
    s = ReviewService(r)

    action = s.run(P[0], text="행사 일주일 전에만 공지를 올려 일정 조율이 어려웠습니다.")
    assert action == "ASK"
    entry = s.r.entries[P[0]]
    updated_exp = s.r.experiences[entry.source]
    assert entry.turns[-1].reply == QUESTIONS["대응"]
    assert updated_exp.cause == "행사 일주일 전에만 공지를 올려 일정 조율이 어려웠습니다."
    assert s.evidence_sources(P[0]) == {
        "situation": "memo",
        "goal": "memo",
        "actual": "memo",
        "cause": "answer",
    }


def test_shortfall_goal_actual_correction_triggers_revise_and_invalidate():
    s = ReviewService()
    turns = [
        "가상 안내 설명회 목표 40명 → 실제 28명",
        "원인은 행사 일주일 전에만 공지를 올린 점이었습니다.",
        "제가 대상자에게 개별 연락을 했습니다.",
        "다음 분기에는 행사 3주 전부터 안내를 발송하겠습니다.",
    ]
    for t in turns:
        s.run(P[0], text=t)
    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"

    assert s.run(P[0], text="목표를 50명으로 정정합니다.") == "REVISE"
    entry = s.r.entries[P[0]]
    assert s.r.experiences[entry.source].goal == "50"
    assert entry.status == "NEEDS_REVIEW"

    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"

    assert s.run(P[0], text="실적을 30명으로 정정합니다.") == "REVISE"
    entry2 = s.r.entries[P[0]]
    assert s.r.experiences[entry2.source].actual == "30"
    assert entry2.status == "NEEDS_REVIEW"


def test_achieved_goal_does_not_trigger_shortfall_questions():
    s = ReviewService()
    action = s.run(P[0], text="목표 40명 → 실제 45명 달성")
    entry = s.r.entries[P[0]]
    exp = s.r.experiences[entry.source]
    assert (exp.goal, exp.actual, exp.unit) == ("40", "45", "명")
    assert is_shortfall(exp) is False
    assert exp.task == ""
    assert action == "ASK"
    assert entry.turns[-1].reply != QUESTIONS["원인"]


@pytest.mark.parametrize(
    "case_id",
    [f"SHF-0{i}" for i in range(1, 9)],
)
def test_kpi_v2_shf_cases_end_to_end_with_mock_client(monkeypatch, case_id):
    cases = _load_v2_cases(monkeypatch)
    sample = cases[case_id]
    shortfall = sample["shortfall"]

    s = ReviewService()
    s.run(P[0], "role", sample["role"])
    actions = [s.run(P[0], text=turn) for turn in sample["turns"]]

    entry = s.r.entries[P[0]]
    exp = s.r.experiences[entry.source]
    assert actions == ["ASK", "ASK", "ASK", "DRAFT"]
    assert exp.asked == ["원인", "대응", "계획"]
    assert [turn.reply for turn in entry.turns[:3]] == [
        QUESTIONS["원인"],
        QUESTIONS["대응"],
        QUESTIONS["계획"],
    ]
    assert exp.goal == str(shortfall["goal"])
    assert exp.actual == str(shortfall["actual"])
    assert exp.unit == shortfall["unit"]
    assert exp.task == ""
    assert exp.cause != ""
    assert exp.plan != ""
    assert exp.empty_response is shortfall["empty_response"]
    if shortfall["empty_response"]:
        assert exp.response == ""
        assert "따로 시도한" not in entry.body
        assert "따로 시도한" not in entry.achievement
    else:
        assert exp.response != ""

    assert entry.quality == "SUFFICIENT"
    assert s.remaining_questions(P[0]) == 0
    s.run(P[0], "confirm")
    confirmed_entry = s.r.entries[P[0]]
    assert confirmed_entry.status == "CONFIRMED"
    assert confirmed_entry.grade is None
    assert "%" not in confirmed_entry.body
    assert "%" not in confirmed_entry.achievement
