"""Run the authored KPI corpus through local FastAPI with an enforced Mock client."""

import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient

from review_chatbot import api
from review_chatbot.ai.config import Settings
from review_chatbot.ai.mock import MockAIClient
from review_chatbot.domain.models import P

from .kpi_cases import CASE_TYPES, CLASSIFICATION_SLOTS, VERSION, corpus

URL = "/api/review"
CHECKS = (
    "grounded",
    "appropriate",
    "role_attribution",
    "no_grade",
    "no_invented_numbers",
)
SHORTFALL_CHECKS = (
    "includes_shortfall",
    "cause_response_plan",
    "no_overstatement",
)
SHORTFALL_ALL_CHECKS = CHECKS + SHORTFALL_CHECKS


def packet_hash(packet):
    canonical = json.dumps(
        packet, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def ratio(passed, total, threshold):
    return {
        "passed": passed,
        "total": total,
        "threshold_pct": threshold,
        "status": "PASS" if total and passed * 100 >= total * threshold else "FAIL",
    }


def latency(records):
    values = sorted(float("inf") if ms is None else ms for ms in records)
    rank = values[math.ceil(len(values) * 0.9) - 1] if values else float("inf")
    return {
        **ratio(sum(ms <= 10_000 for ms in values), len(values), 90),
        "limit_ms": 10_000,
        "p90_ms": round(rank, 2) if math.isfinite(rank) else None,
    }


def required_checks(case_type=None):
    """Return the required review check keys for a case type."""
    if case_type is None:
        return CHECKS
    if not isinstance(case_type, str) or case_type not in CASE_TYPES:
        raise ValueError(f"unknown case_type: {case_type!r}")
    if case_type == "shortfall":
        return SHORTFALL_ALL_CHECKS
    return CHECKS


def evaluate_review_row(row, case_type=None):
    """Evaluate a single review row against the required checks for its case type."""
    if not isinstance(row, dict):
        raise TypeError("review row must be a dict")
    req = required_checks(case_type)
    if case_type != "shortfall" and any(field in row for field in SHORTFALL_CHECKS):
        raise ValueError("unexpected shortfall check on non-shortfall case")
    if any(type(row.get(field)) is not bool for field in req):
        raise ValueError("missing or non-boolean check field")
    failed = [field for field in req if not row[field]]
    return {
        "status": "PASS" if not failed else "FAIL",
        "passed": not failed,
        "required": list(req),
        "failed_checks": failed,
    }


def review_gate(packet, submission, *, expected_count=60):
    expected = {item["sample_id"] for item in packet}
    base = {"total": len(expected), "threshold_pct": 85, "passed": None}
    if submission is None:
        return {**base, "reviewed": 0, "status": "PENDING"}
    invalid_count = (
        len(packet) != expected_count or len(expected) != expected_count
        if expected_count is not None
        else len(packet) == 0 or len(expected) != len(packet)
    )
    invalid_packet_item = any(
        not isinstance(item.get("sample_id"), str)
        or (
            item.get("case_type") is not None
            and (
                not isinstance(item.get("case_type"), str)
                or item.get("case_type") not in CASE_TYPES
            )
        )
        for item in packet
    )
    if (
        not isinstance(submission, dict)
        or submission.get("packet_sha256") != packet_hash(packet)
        or submission.get("blind_attested") is not True
        or not str(submission.get("reviewer") or "").strip()
        or not isinstance(submission.get("reviews"), list)
        or invalid_count
        or invalid_packet_item
    ):
        return {**base, "reviewed": 0, "status": "INVALID"}
    items_by_id = {item["sample_id"]: item for item in packet}
    by_id = {}
    for row in submission["reviews"]:
        if not isinstance(row, dict):
            return {**base, "reviewed": len(by_id), "status": "INVALID"}
        key = row.get("sample_id")
        if not isinstance(key, str) or key not in expected or key in by_id:
            return {**base, "reviewed": len(by_id), "status": "INVALID"}
        try:
            verdict = evaluate_review_row(row, items_by_id[key].get("case_type"))
        except (ValueError, TypeError):
            return {**base, "reviewed": len(by_id), "status": "INVALID"}
        by_id[key] = verdict["passed"]
    if len(by_id) < len(expected):
        return {**base, "reviewed": len(by_id), "status": "PENDING"}
    available = {item["sample_id"] for item in packet if item["output"]}
    passed = sum(by_id[key] and key in available for key in expected)
    return {**ratio(passed, len(expected), 85), "reviewed": len(by_id)}


def _normalize_classification(payload):
    if not isinstance(payload, dict):
        raise TypeError("classification must be a dict")
    task_count = payload.get("task_count")
    if type(task_count) is not int or task_count < 0:
        raise ValueError("invalid_task_count")
    assignments = payload.get("assignments")
    if not isinstance(assignments, dict):
        raise TypeError("invalid_assignments")
    if set(assignments) - set(CLASSIFICATION_SLOTS):
        raise ValueError("unknown_slot")
    normalized = {}
    for slot in CLASSIFICATION_SLOTS:
        items = assignments.get(slot, [])
        if not isinstance(items, (list, tuple)):
            raise TypeError("invalid_slot_items")
        labels = []
        for item in items:
            if not isinstance(item, str):
                raise TypeError("invalid_task_label")
            label = " ".join(item.split())
            if not label:
                raise ValueError("invalid_task_label")
            labels.append(label)
        normalized[slot] = Counter(labels)
    if sum(sum(c.values()) for c in normalized.values()) != task_count:
        raise ValueError("inconsistent_task_count")
    return task_count, normalized


def evaluate_classification(expected, actual):
    """Compare actual paste classification against the ground-truth classification."""
    expected_count, expected_slots = _normalize_classification(expected)
    if actual is None:
        return {
            "status": "FAIL",
            "task_count_match": False,
            "assignment_match": False,
            "expected_task_count": expected_count,
            "actual_task_count": None,
            "mismatched_slots": list(CLASSIFICATION_SLOTS),
            "reasons": ["missing_actual"],
        }
    try:
        actual_count, actual_slots = _normalize_classification(actual)
    except (ValueError, TypeError) as exc:
        return {
            "status": "FAIL",
            "task_count_match": False,
            "assignment_match": False,
            "expected_task_count": expected_count,
            "actual_task_count": None,
            "mismatched_slots": list(CLASSIFICATION_SLOTS),
            "reasons": [str(exc)],
        }
    task_count_match = actual_count == expected_count
    mismatched_slots = [
        slot
        for slot in CLASSIFICATION_SLOTS
        if actual_slots[slot] != expected_slots[slot]
    ]
    assignment_match = not mismatched_slots
    reasons = []
    if not task_count_match:
        reasons.append("task_count_mismatch")
    if not assignment_match:
        reasons.append("assignment_mismatch")
    return {
        "status": "PASS" if task_count_match and assignment_match else "FAIL",
        "task_count_match": task_count_match,
        "assignment_match": assignment_match,
        "expected_task_count": expected_count,
        "actual_task_count": actual_count,
        "mismatched_slots": mismatched_slots,
        "reasons": reasons,
    }


def classification_gate(cases, actuals_by_id, *, threshold_pct=85):
    """Evaluate a batch of paste classification cases and aggregate pass rate."""
    if not cases:
        raise ValueError("classification cases must not be empty")
    actuals = {} if actuals_by_id is None else actuals_by_id
    results = {}
    for case in cases:
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id or case_id in results:
            raise ValueError(f"invalid or duplicate case id: {case_id!r}")
        if "classification" not in case:
            raise ValueError(f"missing classification for case: {case_id!r}")
        results[case_id] = evaluate_classification(
            case["classification"], actuals.get(case_id)
        )
    passed = sum(res["status"] == "PASS" for res in results.values())
    return {**ratio(passed, len(cases), threshold_pct), "results": results}


def play(case):
    times = [None] * len(case["turns"])
    result = {
        "id": case["id"],
        "family": case["family"],
        "complete": False,
        "chat_ms": times,
        "error": None,
    }
    with TestClient(
        api.app, raise_server_exceptions=False, follow_redirects=False
    ) as client:
        try:
            initial = client.get(URL).json()
            review = initial["review"]
            review_id = review["id"]
            if initial["provider"] != "mock" or review["experiences"]:
                return {**result, "error": "not_empty_mock_session"}, ""

            def post(op, text=""):
                response = client.post(URL, json={"key": P[0], "op": op, "text": text})
                if response.status_code != 200:
                    raise RuntimeError(f"{op}_http_{response.status_code}")
                data = response.json()
                if data["provider"] != "mock" or data["review"]["id"] != review_id:
                    raise RuntimeError("session_or_client_changed")
                return data["review"]["entries"][P[0]]

            post("role", case["role"])
            entry = None
            for i, text in enumerate(case["turns"]):
                start = perf_counter()
                entry = post("chat", text)
                round_trip = (perf_counter() - start) * 1000
                if not entry["turns"] or entry["turns"][-1]["message"] != text:
                    raise RuntimeError("missing_chat_turn")
                if not entry["turns"][-1]["reply"].strip():
                    raise RuntimeError("empty_chat_reply")
                times[i] = round_trip
            if (
                not entry
                or not entry["body"].strip()
                or not entry["achievement"].strip()
            ):
                raise RuntimeError("no_supported_draft_or_result")
            if entry["grade"] is not None:
                raise RuntimeError("unexpected_grade")
            output = "\n".join((entry["body"], entry["achievement"]))
            confirmed = post("confirm")
            saved = client.get(URL)
            if saved.status_code != 200:
                raise RuntimeError(f"get_http_{saved.status_code}")
            data = saved.json()
            actual = data["review"]["entries"][P[0]]
            if (
                data["provider"] != "mock"
                or data["review"]["id"] != review_id
                or confirmed["status"] != "CONFIRMED"
                or actual != confirmed
                or actual["grade"] is not None
            ):
                raise RuntimeError("confirmation_not_persisted")
            return {**result, "complete": True}, output
        except (KeyError, TypeError, ValueError, RuntimeError) as exc:
            code = exc.args[0] if type(exc) is RuntimeError else type(exc).__name__
            return {**result, "error": code}, ""
        finally:
            sid = client.cookies.get("bc_review")
            if sid:
                api.sessions.pop(sid, None)


def evaluate():
    completion, held_out = corpus()
    if (len(completion), len(held_out)) != (100, 60):
        raise ValueError(
            "KPI corpus needs exactly 100 completion and 60 held-out cases"
        )
    if len({case["id"] for case in completion + held_out}) != 160:
        raise ValueError("KPI IDs must not overlap")
    with (
        patch.object(api, "sessions", {}),
        patch.object(api, "pending", set()),
        patch.object(api, "settings", Settings()),
        patch.object(api, "create_client", side_effect=lambda _: MockAIClient()),
    ):
        rows = [play(case)[0] for case in completion]
        packet = []
        for case in held_out:
            _, output = play(case)
            sample_id = packet_hash([VERSION, case["id"]])[:16]
            packet.append(
                {
                    "sample_id": sample_id,
                    "role": case["role"],
                    "input": case["turns"],
                    "output": output,
                }
            )
    packet.sort(key=lambda item: item["sample_id"])
    return {
        "corpus_version": VERSION,
        "corpus_sha256": packet_hash([completion, held_out]),
        "blind_packet_sha256": packet_hash(packet),
        "measurement_scope": "local_in_process_FastAPI_Mock_chat_to_JSON_not_browser_or_production",
        "latency": latency([ms for row in rows for ms in row["chat_ms"]]),
        "completion": ratio(sum(row["complete"] for row in rows), len(rows), 90),
        "appropriateness": review_gate(packet, None),
        "rows": rows,
    }, packet


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--packet", type=Path)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--measurement", type=Path)
    args = parser.parse_args()
    if args.reviews:
        if not args.packet or not args.measurement or args.output:
            parser.error(
                "--reviews requires --packet and --measurement; no app run or --output"
            )
        packet = json.loads(args.packet.read_text(encoding="utf-8"))
        measurement = json.loads(args.measurement.read_text(encoding="utf-8"))
        cases, held_out = corpus()
        expected_ids = {packet_hash([VERSION, case["id"]])[:16] for case in held_out}
        if (
            {item["sample_id"] for item in packet} != expected_ids
            or measurement.get("corpus_sha256") != packet_hash([cases, held_out])
            or measurement.get("blind_packet_sha256") != packet_hash(packet)
        ):
            parser.error(
                "packet does not match the reported measurement and current synthetic corpus"
            )
        reviews = json.loads(args.reviews.read_text(encoding="utf-8"))
        print(json.dumps(review_gate(packet, reviews), ensure_ascii=False, indent=2))
        return
    if not args.output or args.packet or args.measurement:
        parser.error("run corpus with --output <new-output-directory>")
    report, packet = evaluate()
    args.output.mkdir(parents=True, exist_ok=False)
    for name, body in (("report.json", report), ("blind-packet.json", packet)):
        (args.output / name).write_text(
            json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "rows"},
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
