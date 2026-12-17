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
