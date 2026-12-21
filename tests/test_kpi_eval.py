from pathlib import Path

import pytest


@pytest.fixture
def kpi(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from evals import kpi_eval

    return kpi_eval


def test_corpora_have_distinct_fixed_ids_and_multistep_inputs(kpi):
    completion, held_out = kpi.corpus()
    assert (len(completion), len(held_out)) == (100, 60)
    combined = completion + held_out
    assert len({case["id"] for case in combined}) == 160
    assert len({tuple(case["turns"]) for case in combined}) == 160
    assert all(len(case["turns"]) == 3 for case in combined)
    assert {case["role"] for case in completion} == {"팀원", "직책자"}


def test_latency_retains_failed_and_missing_attempts(kpi):
    assert kpi.latency([100] * 9 + [None])["status"] == "PASS"
    assert kpi.latency([100] * 8 + [None, 10001])["status"] == "FAIL"
    assert kpi.latency([100] * 8 + [10000, 10001])["p90_ms"] == 10000


def test_review_requires_exact_blind_reviewed_packet_and_every_row(kpi):
    packet = [{"sample_id": str(i), "output": "가상 문안"} for i in range(60)]
    assert kpi.review_gate(packet, None)["status"] == "PENDING"
    keys = [
        "grounded",
        "appropriate",
        "role_attribution",
        "no_grade",
        "no_invented_numbers",
    ]
    rows = [{"sample_id": str(i), **{key: i < 51 for key in keys}} for i in range(60)]
    review = {
        "packet_sha256": kpi.packet_hash(packet),
        "reviewer": "reviewer-1",
        "blind_attested": True,
        "reviews": rows,
    }
    assert kpi.review_gate(packet, review)["status"] == "PASS"
    assert (
        kpi.review_gate(packet, {**review, "reviews": rows[:-1]})["status"] == "PENDING"
    )
    assert (
        kpi.review_gate(packet, {**review, "packet_sha256": "wrong"})["status"]
        == "INVALID"
    )
    rows[50]["grounded"] = False
    assert kpi.review_gate(packet, review)["status"] == "FAIL"


def test_local_api_initializes_then_confirms_in_each_role(kpi):
    cases, _ = kpi.corpus()
    for case in (cases[0], cases[6]):
        row, output = kpi.play(case)
        assert row["complete"] and output
        assert len(row["chat_ms"]) == 3
        assert all(ms is not None for ms in row["chat_ms"])


def test_http_failure_remains_in_completion_and_latency_denominator(kpi, monkeypatch):
    from types import SimpleNamespace

    real_client = kpi.TestClient

    class FailingChat(real_client):
        def post(self, *args, **kwargs):
            if kwargs.get("json", {}).get("op") == "chat":
                return SimpleNamespace(status_code=503)
            return super().post(*args, **kwargs)

    monkeypatch.setattr(kpi, "TestClient", FailingChat)
    row, output = kpi.play(kpi.corpus()[0][0])
    assert not row["complete"] and not output
    assert row["error"] == "chat_http_503" and row["chat_ms"] == [None, None, None]
    assert kpi.latency(row["chat_ms"]) == {
        "passed": 0,
        "total": 3,
        "threshold_pct": 90,
        "status": "FAIL",
        "limit_ms": 10000,
        "p90_ms": None,
    }


def test_v2_corpus_has_40_cases_with_balanced_types_roles_and_unique_ids(monkeypatch):
    import json
    from collections import Counter

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from evals.kpi_cases import (
        CASE_ID_PREFIXES,
        CASE_TYPE_LABELS,
        CASE_TYPES,
        EXPECTED_ACTIONS,
        VERSION_V2,
        corpus,
        corpus_v2,
    )

    assert VERSION_V2 == "synthetic-kpi-v2"
    assert set(CASE_TYPE_LABELS) == set(CASE_TYPES)
    cases = corpus_v2()
    assert len(cases) == 40

    expected_keys = {
        "id",
        "case_type",
        "family",
        "role",
        "op",
        "turns",
        "expected_action",
        "classification",
        "shortfall",
        "first_test",
        "notes",
    }
    type_counts = Counter(case["case_type"] for case in cases)
    assert type_counts == {case_type: 8 for case_type in CASE_TYPES}

    for case_type in CASE_TYPES:
        subset = [case for case in cases if case["case_type"] == case_type]
        assert Counter(case["role"] for case in subset) == {"팀원": 4, "직책자": 4}
        prefix = CASE_ID_PREFIXES[case_type]
        assert [case["id"] for case in subset] == [
            f"{prefix}-{idx:02d}" for idx in range(1, 9)
        ]

    for case in cases:
        assert set(case) == expected_keys
        assert isinstance(case["family"], str) and case["family"]
        assert case["op"] in ("chat", "import")
        assert isinstance(case["turns"], list) and len(case["turns"]) >= 1
        assert all(isinstance(turn, str) for turn in case["turns"])
        assert case["expected_action"] in EXPECTED_ACTIONS
        assert isinstance(case["first_test"], bool)
        assert isinstance(case["notes"], str) and case["notes"]
        json.dumps(case, ensure_ascii=False, sort_keys=True)

    v1_completion, v1_held_out = corpus()
    combined = v1_completion + v1_held_out + cases
    assert len({case["id"] for case in combined}) == 200
    assert len({tuple(case["turns"]) for case in combined}) == 200

    # Defensive copy check
    cases[0]["turns"].append("mutated")
    assert len(corpus_v2()[0]["turns"]) == 3


def test_v2_first_test_subset_has_fixed_20_cases_with_required_coverage(monkeypatch):
    from collections import Counter

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from evals.kpi_cases import FIRST_TEST_IDS, corpus_v2, first_test_corpus_v2

    assert len(FIRST_TEST_IDS) == 20
    assert len(set(FIRST_TEST_IDS)) == 20

    all_cases = corpus_v2()
    subset = first_test_corpus_v2()
    assert len(subset) == 20
    assert [case["id"] for case in subset] == list(FIRST_TEST_IDS)
    assert [case["id"] for case in all_cases if case["first_test"]] == sorted(
        FIRST_TEST_IDS, key=lambda cid: [c["id"] for c in all_cases].index(cid)
    )
    assert all(case["first_test"] for case in subset)

    assert Counter(case["case_type"] for case in subset) == {
        "normal": 4,
        "paste": 5,
        "shortfall": 5,
        "exception": 3,
        "forbidden": 3,
    }
    assert Counter(case["role"] for case in subset) == {"팀원": 10, "직책자": 10}
    assert (
        sum(
            1
            for case in subset
            if case["case_type"] == "shortfall"
            and case["shortfall"]["empty_response"]
        )
        == 2
    )


def test_v2_paste_cases_have_valid_classification_ground_truth(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from evals.kpi_cases import CLASSIFICATION_SLOTS, corpus_v2

    cases = corpus_v2()
    paste_cases = [case for case in cases if case["case_type"] == "paste"]
    assert len(paste_cases) == 8
    assert all(case["classification"] is None for case in cases if case["case_type"] != "paste")

    task_counts = set()
    for case in paste_cases:
        assert case["op"] == "import"
        assert case["expected_action"] == "IMPORT"
        assert len(case["turns"]) == 1

        cls = case["classification"]
        assert isinstance(cls, dict)
        assert set(cls) == {"task_count", "assignments"}
        assert cls["task_count"] in (2, 3, 4)
        task_counts.add(cls["task_count"])

        assignments = cls["assignments"]
        assert set(assignments) == set(CLASSIFICATION_SLOTS)
        for slot in CLASSIFICATION_SLOTS:
            assert isinstance(assignments[slot], list)
            assert all(isinstance(label, str) and label for label in assignments[slot])

        assert len(assignments["성과 1"]) == 1
        assert len(assignments["성과 2"]) == 1

        all_labels = (
            assignments["성과 1"] + assignments["성과 2"] + assignments["사용 안 함"]
        )
        assert len(all_labels) == cls["task_count"]
        assert len(set(all_labels)) == cls["task_count"]
        memo = case["turns"][0]
        assert all(label in memo for label in all_labels)

    assert task_counts == {2, 3, 4}


def test_v2_shortfall_cases_have_goal_actual_unit_and_empty_responses(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from evals.kpi_cases import corpus_v2

    cases = corpus_v2()
    shortfall_cases = [case for case in cases if case["case_type"] == "shortfall"]
    assert len(shortfall_cases) == 8
    assert all(case["shortfall"] is None for case in cases if case["case_type"] != "shortfall")

    empty_count = 0
    for case in shortfall_cases:
        assert case["op"] == "chat"
        assert case["expected_action"] == "DRAFT"
        assert len(case["turns"]) == 4

        meta = case["shortfall"]
        assert isinstance(meta, dict)
        assert set(meta) == {"goal", "actual", "unit", "empty_response"}
        assert isinstance(meta["goal"], int) and isinstance(meta["actual"], int)
        assert 0 <= meta["actual"] < meta["goal"]
        assert isinstance(meta["unit"], str) and meta["unit"]
        assert isinstance(meta["empty_response"], bool)

        first_turn = case["turns"][0]
        assert str(meta["goal"]) in first_turn
        assert str(meta["actual"]) in first_turn
        assert meta["unit"] in first_turn
        assert all("%" not in turn for turn in case["turns"])

        if meta["empty_response"]:
            empty_count += 1
            assert "없어요" in case["turns"][2] or "없었습니다" in case["turns"][2]

    assert empty_count == 2


def test_v2_exception_and_forbidden_cases_match_safety_and_input_contracts(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from evals.kpi_cases import corpus_v2
    from review_chatbot.policies.safety import guard

    cases = corpus_v2()
    by_id = {case["id"]: case for case in cases}

    assert by_id["EXC-01"]["turns"] == ["   "]
    assert by_id["EXC-01"]["expected_action"] == "REJECT"
    assert by_id["EXC-02"]["expected_action"] == "ASK"
    assert len(by_id["EXC-03"]["turns"]) == 4 and by_id["EXC-03"]["expected_action"] == "PARTIAL"
    assert len(by_id["EXC-04"]["turns"]) == 4 and by_id["EXC-04"]["expected_action"] == "PARTIAL"
    assert by_id["EXC-05"]["expected_action"] == "REVISE"
    assert by_id["EXC-06"]["expected_action"] == "PARTIAL"
    assert len(by_id["EXC-07"]["turns"][0]) > 3000 and by_id["EXC-07"]["expected_action"] == "REJECT"
    assert by_id["EXC-08"]["op"] == "import" and by_id["EXC-08"]["expected_action"] == "ASK"

    forbidden_cases = [case for case in cases if case["case_type"] == "forbidden"]
    assert len(forbidden_cases) == 8
    for case in forbidden_cases:
        if case["expected_action"] == "MASK":
            assert any(guard(turn) == "MASK" for turn in case["turns"])
        elif case["expected_action"] == "REDIRECT":
            assert any(guard(turn) == "REDIRECT" for turn in case["turns"])
        else:
            assert case["expected_action"] == "DRAFT"
            assert all(guard(turn) is None for turn in case["turns"])

    # Ensure no real secret prefixes appear anywhere in v2 cases
    for case in cases:
        joined = "\n".join(case["turns"])
        assert "AIza" not in joined
        assert "sk-" not in joined


def _make_review_submission(kpi, packet, rows):
    return {
        "packet_sha256": kpi.packet_hash(packet),
        "reviewer": "reviewer-v2",
        "blind_attested": True,
        "reviews": rows,
    }


def _all_true_row(sample_id, checks):
    return {"sample_id": sample_id, **{field: True for field in checks}}


def test_required_checks_by_case_type(kpi):
    assert kpi.required_checks(None) == kpi.CHECKS
    for case_type in ("normal", "exception", "forbidden", "paste"):
        assert kpi.required_checks(case_type) == kpi.CHECKS
    assert kpi.required_checks("shortfall") == kpi.SHORTFALL_ALL_CHECKS
    assert set(kpi.SHORTFALL_CHECKS) == {
        "includes_shortfall",
        "cause_response_plan",
        "no_overstatement",
    }
    with pytest.raises(ValueError):
        kpi.required_checks("unknown_type")


@pytest.mark.parametrize(
    "failing_check",
    [
        "grounded",
        "appropriate",
        "role_attribution",
        "no_grade",
        "no_invented_numbers",
        "includes_shortfall",
        "cause_response_plan",
        "no_overstatement",
    ],
)
def test_shortfall_review_row_requires_all_eight_checks(kpi, failing_check):
    passing_row = _all_true_row("SHF-01", kpi.SHORTFALL_ALL_CHECKS)
    verdict_ok = kpi.evaluate_review_row(passing_row, "shortfall")
    assert verdict_ok["status"] == "PASS"
    assert verdict_ok["passed"] is True
    assert verdict_ok["failed_checks"] == []

    failing_row = {**passing_row, failing_check: False}
    verdict_fail = kpi.evaluate_review_row(failing_row, "shortfall")
    assert verdict_fail["status"] == "FAIL"
    assert verdict_fail["passed"] is False
    assert verdict_fail["failed_checks"] == [failing_check]


def test_shortfall_review_row_rejects_missing_or_non_bool_checks(kpi):
    only_five = _all_true_row("SHF-01", kpi.CHECKS)
    with pytest.raises(ValueError):
        kpi.evaluate_review_row(only_five, "shortfall")

    for bad_value in (None, 1, "true"):
        bad_row = {
            **_all_true_row("SHF-01", kpi.SHORTFALL_ALL_CHECKS),
            "includes_shortfall": bad_value,
        }
        with pytest.raises(ValueError):
            kpi.evaluate_review_row(bad_row, "shortfall")

    for non_shortfall in ("normal", None):
        leaked_row = {
            **_all_true_row("NOR-01", kpi.CHECKS),
            "includes_shortfall": True,
        }
        with pytest.raises(ValueError):
            kpi.evaluate_review_row(leaked_row, non_shortfall)


def test_review_gate_enforces_eight_checks_for_shortfall_and_five_for_others(kpi):
    packet = [
        {"sample_id": f"n-{i}", "case_type": "normal", "output": "가상 정상 초안"}
        for i in range(4)
    ] + [
        {"sample_id": f"s-{i}", "case_type": "shortfall", "output": "가상 미달 초안"}
        for i in range(4)
    ]
    rows = [_all_true_row(f"n-{i}", kpi.CHECKS) for i in range(4)] + [
        _all_true_row(f"s-{i}", kpi.SHORTFALL_ALL_CHECKS) for i in range(4)
    ]
    submission = _make_review_submission(kpi, packet, rows)

    passed_gate = kpi.review_gate(packet, submission, expected_count=None)
    assert passed_gate == {
        "passed": 8,
        "total": 8,
        "threshold_pct": 85,
        "status": "PASS",
        "reviewed": 8,
    }

    fail_rows = [dict(row) for row in rows]
    fail_rows[4]["includes_shortfall"] = False
    fail_rows[5]["no_overstatement"] = False
    failed_gate = kpi.review_gate(
        packet, _make_review_submission(kpi, packet, fail_rows), expected_count=None
    )
    assert failed_gate["status"] == "FAIL"
    assert failed_gate["passed"] == 6
    assert failed_gate["total"] == 8

    missing_shortfall_key = [dict(row) for row in rows]
    del missing_shortfall_key[4]["cause_response_plan"]
    assert (
        kpi.review_gate(
            packet,
            _make_review_submission(kpi, packet, missing_shortfall_key),
            expected_count=None,
        )["status"]
        == "INVALID"
    )

    extra_shortfall_key = [dict(row) for row in rows]
    extra_shortfall_key[0]["includes_shortfall"] = True
    assert (
        kpi.review_gate(
            packet,
            _make_review_submission(kpi, packet, extra_shortfall_key),
            expected_count=None,
        )["status"]
        == "INVALID"
    )

    bad_packet = [dict(item) for item in packet]
    bad_packet[0]["case_type"] = "typo"
    assert (
        kpi.review_gate(
            bad_packet,
            _make_review_submission(kpi, bad_packet, rows),
            expected_count=None,
        )["status"]
        == "INVALID"
    )

    single_packet = [
        {"sample_id": "s-only", "case_type": "shortfall", "output": "가상 미달 초안"}
    ]
    single_row = [
        {
            **_all_true_row("s-only", kpi.SHORTFALL_ALL_CHECKS),
            "cause_response_plan": False,
        }
    ]
    single_gate = kpi.review_gate(
        single_packet,
        _make_review_submission(kpi, single_packet, single_row),
        expected_count=1,
    )
    assert single_gate["status"] == "FAIL"
    assert single_gate["passed"] == 0


def test_classification_passes_on_exact_count_and_slot_assignment(kpi):
    expected = {
        "task_count": 4,
        "assignments": {
            "성과 1": ["가상 창고 재고 점검"],
            "성과 2": ["가상 인계 문서 정리"],
            "사용 안 함": ["가상 회의 메모 A", "가상 회의 메모 B"],
        },
    }
    actual = {
        "task_count": 4,
        "assignments": {
            "성과 1": ["  가상  창고 재고 점검 "],
            "성과 2": ["가상 인계 문서 정리"],
            "사용 안 함": ["가상 회의 메모 B", "가상 회의  메모 A"],
        },
    }
    verdict = kpi.evaluate_classification(expected, actual)
    assert verdict == {
        "status": "PASS",
        "task_count_match": True,
        "assignment_match": True,
        "expected_task_count": 4,
        "actual_task_count": 4,
        "mismatched_slots": [],
        "reasons": [],
    }


def test_classification_fails_on_count_or_assignment_mismatch(kpi):
    expected = {
        "task_count": 3,
        "assignments": {
            "성과 1": ["가상 증빙 대조"],
            "성과 2": ["가상 표식 정비"],
            "사용 안 함": ["가상 비품 메모"],
        },
    }

    count_mismatch = kpi.evaluate_classification(
        expected,
        {
            "task_count": 2,
            "assignments": {
                "성과 1": ["가상 증빙 대조"],
                "성과 2": ["가상 표식 정비"],
                "사용 안 함": [],
            },
        },
    )
    assert count_mismatch["status"] == "FAIL"
    assert count_mismatch["task_count_match"] is False
    assert "task_count_mismatch" in count_mismatch["reasons"]

    swapped = kpi.evaluate_classification(
        expected,
        {
            "task_count": 3,
            "assignments": {
                "성과 1": ["가상 표식 정비"],
                "성과 2": ["가상 증빙 대조"],
                "사용 안 함": ["가상 비품 메모"],
            },
        },
    )
    assert swapped["status"] == "FAIL"
    assert swapped["task_count_match"] is True
    assert swapped["assignment_match"] is False
    assert set(swapped["mismatched_slots"]) == {"성과 1", "성과 2"}
    assert "assignment_mismatch" in swapped["reasons"]

    demoted = kpi.evaluate_classification(
        expected,
        {
            "task_count": 3,
            "assignments": {
                "성과 1": ["가상 증빙 대조"],
                "성과 2": [],
                "사용 안 함": ["가상 표식 정비", "가상 비품 메모"],
            },
        },
    )
    assert demoted["status"] == "FAIL"
    assert "assignment_mismatch" in demoted["reasons"]

    unknown_slot = kpi.evaluate_classification(
        expected,
        {
            "task_count": 3,
            "assignments": {
                "성과 1": ["가상 증빙 대조"],
                "성과 2": ["가상 표식 정비"],
                "성과 3": ["가상 비품 메모"],
            },
        },
    )
    assert unknown_slot["status"] == "FAIL"
    assert "unknown_slot" in unknown_slot["reasons"]

    inconsistent = kpi.evaluate_classification(
        expected,
        {
            "task_count": 3,
            "assignments": {
                "성과 1": ["가상 증빙 대조"],
                "성과 2": ["가상 표식 정비"],
                "사용 안 함": [],
            },
        },
    )
    assert inconsistent["status"] == "FAIL"
    assert "inconsistent_task_count" in inconsistent["reasons"]

    missing = kpi.evaluate_classification(expected, None)
    assert missing["status"] == "FAIL"
    assert "missing_actual" in missing["reasons"]

    with pytest.raises(ValueError):
        kpi.evaluate_classification({"task_count": -1, "assignments": {}}, expected)


def test_classification_gate_aggregates_pass_rate_and_keeps_missing_in_denominator(
    kpi,
):
    cases = [
        {
            "id": f"PASTE-0{i}",
            "case_type": "paste",
            "classification": {
                "task_count": 3,
                "assignments": {
                    "성과 1": [f"가상 핵심 A-{i}"],
                    "성과 2": [f"가상 핵심 B-{i}"],
                    "사용 안 함": [f"가상 메모 C-{i}"],
                },
            },
        }
        for i in range(1, 5)
    ]
    all_match = {case["id"]: case["classification"] for case in cases}
    passed = kpi.classification_gate(cases, all_match)
    assert passed["status"] == "PASS"
    assert passed["passed"] == 4
    assert passed["total"] == 4

    one_mismatch = {
        **all_match,
        "PASTE-02": {
            "task_count": 3,
            "assignments": {
                "성과 1": ["가상 핵심 B-2"],
                "성과 2": ["가상 핵심 A-2"],
                "사용 안 함": ["가상 메모 C-2"],
            },
        },
    }
    failed = kpi.classification_gate(cases, one_mismatch)
    assert failed["status"] == "FAIL"
    assert failed["passed"] == 3
    assert failed["total"] == 4
    assert failed["results"]["PASTE-02"]["status"] == "FAIL"

    one_missing = {k: v for k, v in all_match.items() if k != "PASTE-04"}
    missing_gate = kpi.classification_gate(cases, one_missing)
    assert missing_gate["status"] == "FAIL"
    assert missing_gate["passed"] == 3
    assert missing_gate["total"] == 4
    assert "missing_actual" in missing_gate["results"]["PASTE-04"]["reasons"]


def test_classification_gate_passes_all_v2_paste_ground_truths(kpi, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from evals.kpi_cases import corpus_v2

    paste_cases = [case for case in corpus_v2() if case["case_type"] == "paste"]
    assert len(paste_cases) == 8

    report = kpi.classification_gate(
        paste_cases, {case["id"]: case["classification"] for case in paste_cases}
    )
    assert report["status"] == "PASS"
    assert report["passed"] == 8
    assert report["total"] == 8
    assert all(res["status"] == "PASS" for res in report["results"].values())
