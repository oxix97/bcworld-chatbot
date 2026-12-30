import re
from pathlib import Path

import pytest

from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.splitter import extract_goal_actual
from review_chatbot.domain.models import Experience, P
from review_chatbot.policies import safety
from review_chatbot.policies import shortfall as shortfall_policy
from review_chatbot.policies.questions import achievement_rate
from review_chatbot.services.review import ReviewService, experience_facts

ROOT = Path(__file__).resolve().parents[2]
CAUSE = "원인은 행사 일주일 전에만 공지를 올려 일정 조율이 어려웠던 점이었습니다."
RESPONSE = "제가 참석 대상자에게 사전 안내를 재발송하고 미응답자에게 개별 연락을 했습니다."
PLAN = "다음 분기에는 행사 3주 전부터 사전 신청 안내를 발송하겠습니다."
SITUATION = "가상 하늘빛 우체국 안내 설명회 참석자 모집 목표가 40명이었는데 실제 참석자는 28명이었습니다"


def _shortfall(**updates):
    fields = {
        "situation": SITUATION,
        "goal": "40",
        "actual": "28",
        "unit": "명",
        "cause": CAUSE,
        "response": RESPONSE,
        "plan": PLAN,
        **updates,
    }
    return Experience(**fields)


def _numbers(text):
    return set(re.findall(r"\d+(?:\.\d+)?", text))


def _kpi(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from evals import kpi_eval
    from evals.kpi_cases import corpus_v2

    cases = {c["id"]: c for c in corpus_v2() if c["case_type"] == "shortfall"}
    return cases, kpi_eval


def test_goal_actual_sentence_is_canonical_and_parsable():
    x = _shortfall()
    sentence = shortfall_policy.goal_actual_sentence(x)
    assert sentence == (
        "가상 하늘빛 우체국 안내 설명회 참석자 모집 목표 40명 대비 실적은 28명에 그쳐"
        " 목표에 미치지 못했습니다."
    )
    assert extract_goal_actual(sentence) == ("40", "28", "명")
    assert "%" not in sentence
    assert shortfall_policy.goal_actual_sentence(_shortfall(actual="45")) == ""
    assert shortfall_policy.required_values(_shortfall(actual="45")) is None


def test_draft_parts_order_and_empty_response_has_no_response_sentence():
    labels = [label for label, _ in shortfall_policy.draft_parts(_shortfall())]
    assert labels == ["목표·실적", "원인", "대응", "계획"]
    parts = shortfall_policy.draft_parts(_shortfall(response="", empty_response=True))
    assert [label for label, _ in parts] == ["목표·실적", "원인", "계획"]
    assert all("따로" not in text and "없" not in text for _, text in parts)


@pytest.mark.parametrize(
    ("plan", "expected"),
    [
        ("다음에는 안내 시점을 앞당기겠어요.", "다음에는 안내 시점을 앞당기겠습니다."),
        ("중간 점검 일정을 미리 배정했습니다.", "중간 점검 일정을 미리 배정하겠습니다."),
        ("다음 달에 확인표를 적용할 예정이에요.", "다음 달에 확인표를 적용할 예정입니다."),
        ("앞으로는 사전 안내를 먼저 발송할게요", "앞으로는 사전 안내를 먼저 발송하겠습니다."),
        ("다음에는 안내를 앞당길게요", "다음에는 안내를 앞당기겠습니다."),
        ("다음에는 확인표를 만들게요", "다음에는 확인표를 만들겠습니다."),
    ],
)
def test_plan_sentence_never_uses_completed_form(plan, expected):
    assert shortfall_policy.plan_sentence(plan) == expected


@pytest.mark.parametrize("plan, expected", [
    ("자료 제출일을 3일 앞당기겠다고 했습니다.", "자료 제출일을 3일 앞당기겠다고 했습니다."),
    ("자료 제출일을 3일 앞당긴다고 했어요", "자료 제출일을 3일 앞당긴다고 했습니다."),
    ("자료 제출일을 3일 앞당기기로 했습니다.", "자료 제출일을 3일 앞당기기로 했습니다."),
    ("자료 제출일을 3일 앞당기기로 함", "자료 제출일을 3일 앞당기기로 했습니다."),
    ("점검표를 정비했습니다", "점검표를 정비하겠습니다."), ("결과를 보고했습니다.", "결과를 보고하겠습니다."),
    ("결과를 보고 했습니다.", "결과를 보고 하겠습니다."),
])  # fmt: skip
def test_told_or_decided_plan_is_left_as_it_is(plan, expected):
    """'앞당기겠다고 했습니다'와 '앞당기기로 했습니다'는 이미 계획을 적은 말이다."""
    assert shortfall_policy.plan_sentence(plan) == expected
    # 하향에서도 '하기로 했습니다'를 겹쳐 쓰지 않는다
    if "겠다고" in plan or "기로" in plan:
        assert shortfall_policy.downward_plan(shortfall_policy.plan_sentence(plan)) == expected


def test_polite_keeps_numbers_and_uses_formal_endings():
    assert shortfall_policy.polite("원인은 공지가 늦었어요") == "원인은 공지가 늦었습니다."
    assert shortfall_policy.polite("마감 7일 전 공지가 늦었던 점이에요.") == (
        "마감 7일 전 공지가 늦었던 점입니다."
    )


def test_validate_rejects_shortfall_draft_without_actual_sentence():
    x = _shortfall()
    facts = experience_facts(x)
    with pytest.raises(ValueError, match="목표와 실적"):
        safety.validate(f"{CAUSE} {RESPONSE} {PLAN}", facts, shortfall=("40", "28"))
    full = " ".join(text for _, text in shortfall_policy.draft_parts(x))
    safety.validate(full, facts, shortfall=("40", "28"))
    safety.validate(f"{CAUSE} {RESPONSE} {PLAN}", facts)  # 비미달 경로는 기존과 같음


def test_validate_rejects_overstatement_and_computed_rate():
    x = _shortfall()
    facts = experience_facts(x)
    head = shortfall_policy.goal_actual_sentence(x)
    with pytest.raises(ValueError, match="과장"):
        safety.validate(f"{head} 목표를 성공적으로 달성했습니다.", facts, shortfall=("40", "28"))
    rate = achievement_rate(x)["rate"]
    with pytest.raises(ValueError):
        safety.validate(f"{head} 달성률은 {rate:g}%입니다.", facts, shortfall=("40", "28"))


def test_partial_shortfall_draft_labels_follow_answers():
    s = ReviewService()
    assert s.run(P[0], text="가상 안내 설명회 목표 40명 → 실제 28명") == "ASK"
    assert s.r.entries[P[0]].body == ""
    assert s.draft_segments(P[0]) is None
    s.run(P[0], text="원인은 행사 일주일 전에만 공지를 올린 점이었습니다.")
    assert s.r.entries[P[0]].quality == "PARTIAL"
    assert [g["label"] for g in s.draft_segments(P[0])] == ["목표·실적", "원인"]


def test_goal_correction_rewrites_goal_actual_sentence():
    s = ReviewService()
    for t in (
        "가상 안내 설명회 목표 40명 → 실제 28명",
        "원인은 행사 일주일 전에만 공지를 올린 점이었습니다.",
        "제가 대상자에게 개별 연락을 했습니다.",
        "다음 분기에는 행사 3주 전부터 안내를 발송하겠습니다.",
    ):
        s.run(P[0], text=t)
    s.run(P[0], "confirm")
    assert s.run(P[0], text="목표를 50명으로 정정합니다.") == "REVISE"
    entry = s.r.entries[P[0]]
    assert entry.body.startswith("가상 안내 설명회 목표 50명 대비 실적은 28명에 그쳐")
    assert entry.status == "NEEDS_REVIEW"
    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"


def test_edit_without_goal_actual_sentence_is_rejected_and_state_kept():
    s = ReviewService()
    for t in ("가상 설명회 참석자 모집 목표 40명 → 실제 28명", CAUSE, RESPONSE, PLAN):
        s.run(P[0], text=t)
    before = s.r.model_dump()
    with pytest.raises(ValueError, match="목표와 실적"):
        s.run(P[0], "edit", f"{CAUSE} {RESPONSE} {PLAN}")
    assert s.r.model_dump() == before
    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"


def test_non_shortfall_performance_draft_has_no_segments():
    s = ReviewService()
    for t in (
        "가상 하늘빛 우체국 모의 운영에서 접수 서류 대조 업무를 맡았습니다.",
        "제가 증빙 목록과 신청서를 대조했습니다.",
        "접수 전에 빠진 신청 서류 2건을 발견했습니다.",
    ):
        s.run(P[0], text=t)
    # 맡은 업무를 적었으면 소개 문구 대신 그 문장으로 시작합니다(#268).
    assert s.r.entries[P[0]].body.startswith(
        "가상 하늘빛 우체국 모의 운영에서 접수 서류 대조 업무를 맡았습니다. 제가 "
    )
    assert s.draft_segments(P[0]) is None


@pytest.mark.parametrize("case_id", [f"SHF-0{i}" for i in range(1, 9)])
def test_kpi_v2_shortfall_draft_passes_review_checks(monkeypatch, case_id):
    cases, kpi_eval = _kpi(monkeypatch)
    case = cases[case_id]
    s = ReviewService()
    s.run(P[0], "role", case["role"])
    for turn in case["turns"]:
        s.run(P[0], text=turn)
    e = s.r.entries[P[0]]
    x = s.r.experiences[e.source]
    segs = s.draft_segments(P[0])
    labels = [seg["label"] for seg in segs]
    source = " ".join(case["turns"])
    rate = achievement_rate(x)["rate"]
    expected = (
        ["목표·실적", "원인", "계획"]
        if case["shortfall"]["empty_response"]
        else ["목표·실적", "원인", "대응", "계획"]
    )
    goal_actual = {str(case["shortfall"]["goal"]), str(case["shortfall"]["actual"])}
    row = {
        "grounded": None not in labels and _numbers(e.body) <= _numbers(source),
        "appropriate": all(seg["text"].endswith("니다.") for seg in segs),
        "role_attribution": x.empty_response
        or shortfall_policy.polite(x.response) in e.body,
        "no_grade": safety.guard(e.body) is None and e.grade is None,
        "no_invented_numbers": _numbers(e.body) <= _numbers(source)
        and f"{rate:g}%" not in e.body,
        "includes_shortfall": labels[0] == "목표·실적"
        and goal_actual <= _numbers(segs[0]["text"])
        and "미치지 못했습니다" in e.body
        and e.achievement == segs[0]["text"],
        "cause_response_plan": labels == expected,
        "no_overstatement": not re.search(r"성공적|달성했|초과 달성", e.body)
        and segs[-1]["text"].endswith("겠습니다."),
    }
    assert set(row) == set(kpi_eval.SHORTFALL_ALL_CHECKS)
    assert kpi_eval.evaluate_review_row(row, "shortfall")["status"] == "PASS", row
    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"


@pytest.mark.parametrize("case_id", [f"SHF-0{i}" for i in range(1, 9)])
def test_kpi_v2_shortfall_case_completes_through_api(monkeypatch, case_id):
    cases, kpi_eval = _kpi(monkeypatch)
    result, output = kpi_eval.play(cases[case_id])
    assert result["complete"] is True, result
    assert "목표에 미치지 못했습니다" in output
    assert "%" not in output


# #123 목표 미달 제목은 행위자 뒤의 꾸밈말('맡은'·'담당한'·'진행한'·'수행한' 등)과 그 뒤의 '가상'을 뗀다.
# 띄어쓰기 없이 붙은 '맡은바'·'담당자'·'수행평가'와 활용되지 않은 '진행 상황'은 업무 이름으로 남긴다. 모두 가상 입력이다.
@pytest.mark.parametrize(
    ("head", "title"),
    [
        ("피평가자가 맡은 가상 반품 처리", "반품 처리"),
        ("제가 맡은 가상 반품 처리", "반품 처리"),
        ("맡은 가상 반품 처리", "반품 처리"),
        ("제가 담당한 가상 반품 처리", "반품 처리"),
        ("제가 담당하는 가상 반품 처리", "반품 처리"),
        ("피평가자가 진행한 가상 반품 처리", "반품 처리"),
        ("피평가자가 맡았던 가상 반품 처리", "반품 처리"),
        ("제가 맡고 있는 가상 반품 처리", "반품 처리"),
        ("제가 수행한 가상 반품 처리", "반품 처리"),
        ("제가 맡은바 반품 처리", "맡은바 반품 처리"),
        ("진행 상황 점검", "진행 상황 점검"),
        ("담당자 교육", "담당자 교육"),
        ("수행평가 채점", "수행평가 채점"),
        ("제가 맡은 신규 가상 서버 점검", "신규 가상 서버 점검"),
    ],
)
@pytest.mark.parametrize("stage", ["셀프 평가", "하향 1차"])
def test_shortfall_title_drops_role_modifier_after_actor(head, title, stage):
    x = _shortfall(
        situation=f"{head} 목표는 30건이었고 실제 처리는 22건이었습니다.",
        goal="30",
        actual="22",
        unit="건",
    )
    assert MockAIClient().generate_performance(x, stage=stage).title == title


ROW = "별자리 교실 모집 목표 50명 중 실제 35명만 신청해 미달함"
MISSED = " 목표 50명 대비 실적은 35명에 그쳐 목표에 미치지 못했습니다."


def _recruit(title, source, situation="하반기 업무 기록입니다."):
    return Experience(
        title=title, situation=situation, goal="50", actual="35", unit="명", source_quote=source
    )


@pytest.mark.parametrize("situation", ["하반기 업무 기록입니다.", "하반기", "모집을 진행했습니다."])
@pytest.mark.parametrize(
    ("title", "source"),
    [
        ("별자리 교실 모집", f"- 별자리 교실 모집: {ROW}"),
        ("별자리 교실 모집", ROW),
    ],
)
def test_written_work_name_comes_before_the_situation(title, source, situation):
    x = _recruit(title, source, situation)
    assert shortfall_policy.goal_actual_sentence(x) == title + MISSED


def test_finished_situation_is_its_own_sentence():
    x = _recruit("모집", "", "별자리 교실을 모집했습니다.")
    assert shortfall_policy.goal_actual_sentence(x) == "별자리 교실을 모집했습니다." + MISSED
    assert shortfall_policy.draft_parts(x)[:2] == [
        (None, "별자리 교실을 모집했습니다."),
        ("목표·실적", MISSED.strip()),
    ]
    assert shortfall_policy.draft(x, "모집").achievement == "별자리 교실을 모집했습니다." + MISSED


@pytest.mark.parametrize(
    ("title", "said"),
    [
        ("2층 교실 모집", []),
        ("두 곳 교실 모집", []),
        ("한 곳 교실 모집", []),
        ("상반기 교실 모집", []),
        ("교실 모집 총괄", []),
        ("교실 모집 책임", []),
        ("별자리 교실 모집", ["별자리 교실이 아니라 별빛 교실입니다."]),
        ("별자리 교실 모집", ["별자리 교실은 잘못 적었습니다."]),
    ],
)
@pytest.mark.parametrize("situation", ["모집을 진행했습니다.", ""])
def test_work_name_that_may_have_changed_does_not_come_first(title, said, situation):
    x = _recruit(title, f"- {title}: 목표 50명 중 35명만 신청함", situation)
    x.said = said
    assert shortfall_policy.goal_actual_sentence(x) == (situation + MISSED).strip()


def test_work_name_written_before_the_goal_is_still_the_last_resort():
    x = _recruit("교실 모집 총괄", "- 교실 모집 총괄 목표 50명 중 35명만 신청함", "")
    assert shortfall_policy.goal_actual_sentence(x) == "교실 모집 총괄" + MISSED


MEMO = "- 별자리 교실 모집: 목표 50명 중 35명만 신청함"


@pytest.mark.parametrize(
    ("source", "said", "lead"),
    [
        (MEMO, [MEMO], "별자리 교실 모집"),
        (MEMO, ["2026년 상반기", MEMO], "별자리 교실 모집"),
        (MEMO, [MEMO, "홍보가 늦었기 때문입니다."], "하반기 업무 기록입니다."),
        (f"{MEMO}. 안내가 아니라 상담도 함", None, "하반기 업무 기록입니다."),
    ],
    ids=["memo", "memo-under-heading", "memo-and-answer", "memo-with-correcting-word"],
)
def test_work_name_comes_first_only_while_the_memo_is_all_there_is(source, said, lead):
    x = _recruit("별자리 교실 모집", source)
    x.said = said or [source]
    assert shortfall_policy.goal_actual_sentence(x) == lead + MISSED
