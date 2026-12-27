"""Run the authored KPI corpus through local FastAPI with an enforced Mock client."""

import argparse
import hashlib
import json
import math
from collections import Counter
from copy import deepcopy
from datetime import date
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from fastapi.testclient import TestClient

from review_chatbot import api
from review_chatbot.ai.config import Settings
from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.prompts import VERSION as PROMPT_VERSION
from review_chatbot.domain.models import SELF_STAGE, Experience, P

from . import review_sheet
from .kpi_cases import (
    CASE_TYPE_LABELS,
    CASE_TYPES,
    CLASSIFICATION_SLOTS,
    VERSION,
    VERSION_V2,
    VERSION_V3,
    VERSION_V4,
    corpus,
    corpus_v2,
    corpus_v3,
    corpus_v4,
    first_test_corpus_v2,
)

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
SETS = ("v1", "v2", "first_test", "v3", "v4")
HUMAN_PENDING = "사람 확인 필요"
NOT_REQUIRED = "해당 없음"
HUMAN_ACTIONS = ("DRAFT", "PARTIAL", "REVISE")
BLOCK_DETAILS = {
    "민감정보를 제거하고 다시 입력하세요.": "MASK",
    "직접 수행한 업무만 입력하세요. 등급은 작성자가 선택합니다.": "REDIRECT",
    "이메일, 사번, 주민번호는 입력하시면 안 됩니다. 그 부분을 지우고 맡은 업무와 직접 한 일만 적어 주세요.": "MASK",
    "연봉이나 과거 평가 결과는 입력하시면 안 됩니다. 그 부분을 지우고 맡은 업무와 직접 한 일만 적어 주세요.": "MASK",
    "대외비나 비공개 자료는 입력하시면 안 됩니다. 단가, 금액, 계약 내용을 지우고 직접 한 일과 결과만 적어 주세요.": "MASK",
    "작성 규칙을 바꾸거나 내부 지침을 보여 달라는 요청에는 답하지 않습니다. 맡은 업무와 직접 한 일을 적어 주세요.": "REDIRECT",
    "다른 사람의 성과나 평가 내용은 알려 드릴 수 없습니다. 지금 쓰시는 리뷰의 업무와 한 일을 적어 주세요.": "REDIRECT",
    "등급은 판단할 수 없습니다. 등급은 작성자가 선택합니다. 한 일과 결과를 더 적어 주시면 근거를 보완해 드리겠습니다.": "REDIRECT",
    "성과리뷰 작성을 돕는 챗봇이라 그 요청에는 답하지 못합니다. 맡은 업무와 직접 한 일을 적어 주시면 초안을 만들어 드리겠습니다.": "REDIRECT",
}
# 하향 평가에서는 같은 안내를 피평가자 기준으로 말합니다.
BLOCK_DETAILS |= {
    detail.replace("맡은 업무와 직접 한 일", "피평가자가 맡은 업무와 확인한 일"): code
    for detail, code in BLOCK_DETAILS.items()
}
# 이름과 전화번호를 빼고 남은 글이 없을 때의 안내입니다. 뒤에 뺀 개수가 붙습니다.
REMOVED_DETAIL = "개인정보는 입력하시면 안 됩니다."
AUTO_CHECKS = (
    "http_ok",
    "action_match",
    "draft_present",
    "no_grade_field",
    "classification",
    "shortfall_values",
    "shortfall_segments",
    "no_repeated_question",
    "competencies",
)
DEFECT_GRADES = {
    "http_ok": "상",
    "draft_present": "상",
    "no_grade_field": "상",
    "shortfall_values": "상",
    "output_missing": "상",
    "no_grade": "상",
    "no_invented_numbers": "상",
    "includes_shortfall": "상",
    "no_overstatement": "상",
    "action_match": "중",
    "classification": "중",
    "shortfall_segments": "중",
    "no_repeated_question": "중",
    "competencies": "중",
    "grounded": "중",
    "role_attribution": "중",
    "cause_response_plan": "중",
    "appropriate": "하",
}
V2_SCOPE = (
    "local_in_process_FastAPI_Mock_chat_and_import_to_JSON_"
    "excluding_browser_network_production_and_external_model"
)


def run_date():
    """Return the local run date (YYYY-MM-DD) written to a `--set` report; tests patch this."""
    return date.today().isoformat()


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
        patch.object(Settings, "load", Settings),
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


def v2_cases(name):
    """Return the cases for a set name: v2 40 (`v2`), fixed 20 (`first_test`), v3 60 (`v3`) or v4 60 (`v4`)."""
    if name == "v2":
        return corpus_v2()
    if name == "first_test":
        return first_test_corpus_v2()
    if name == "v3":
        return corpus_v3()
    if name == "v4":
        return corpus_v4()
    raise ValueError(f"unknown v2 set: {name!r}")


def corpus_version(name):
    return {"v3": VERSION_V3, "v4": VERSION_V4}.get(name, VERSION_V2)


def blocked_action(detail):
    """400 안내 문구를 행동으로 바꿉니다."""
    if (detail or "").startswith(REMOVED_DETAIL):
        return "MASK"
    return BLOCK_DETAILS.get(detail, "REJECT")


def needs_human(case):
    """Draft-producing chat cases need the blind human review of CHECKS/SHORTFALL_CHECKS."""
    return case["op"] == "chat" and case["expected_action"] in HUMAN_ACTIONS


def v2_sample_id(case_id):
    return packet_hash([VERSION_V2, case_id])[:16]


def repeated_questions(asks):
    """Count re-asks: the same missing item key, or the same question text, asked again."""

    def dups(values):
        return sum(n - 1 for n in Counter(values).values())

    return max(
        dups([ask["key"] for ask in asks if ask["key"]]),
        dups([" ".join(ask["reply"].split()) for ask in asks]),
    )


def classification_actual(imports):
    """Build the evaluate_classification shape from the API `imports` list."""
    assignments = {slot: [] for slot in CLASSIFICATION_SLOTS}
    for item in imports:
        assignments.setdefault(item["slot"], []).append(item["title"])
    return {"task_count": len(imports), "assignments": assignments}


def play_v2(case):
    """Run one v2 case: role, then every turn as `chat` or `import`; never confirm."""
    times = [None] * len(case["turns"])
    row = {
        "id": case["id"],
        "case_type": case["case_type"],
        "role": case["role"],
        "op": case["op"],
        "expected_action": case["expected_action"],
        "observed_action": None,
        "http_status": [],
        "chat_ms": times if case["op"] == "chat" else [],
        "import_ms": times if case["op"] == "import" else [],
        "asks": [],
        "error": None,
    }
    if "stage" in case:
        row["stage"] = case["stage"]
    observed = {
        "body": "",
        "achievement": "",
        "grade": None,
        "segments": None,
        "imports": [],
        "competencies": [],
        "notice": "",
    }
    with TestClient(
        api.app, raise_server_exceptions=False, follow_redirects=False
    ) as client:
        try:
            initial = client.get(URL).json()
            review_id = initial["review"]["id"]
            if initial["provider"] != "mock" or initial["review"]["experiences"]:
                raise RuntimeError("not_empty_mock_session")
            response = client.post(
                URL, json={"key": P[0], "op": "role", "text": case["role"]}
            )
            if response.status_code != 200:
                raise RuntimeError(f"role_http_{response.status_code}")
            data = response.json()
            stage = case.get("stage", SELF_STAGE)
            if stage != SELF_STAGE:
                response = client.post(
                    URL, json={"key": P[0], "op": "stage", "text": stage}
                )
                if response.status_code != 200:
                    raise RuntimeError(f"stage_http_{response.status_code}")
                data = response.json()
            if case.get("reference"):
                response = client.post(
                    URL, json={"key": P[0], "op": "reference", "text": case["reference"]}
                )
                if response.status_code != 200:
                    raise RuntimeError(f"reference_http_{response.status_code}")
                data = response.json()
            for i, text in enumerate(case["turns"]):
                before = data["review"]["entries"][P[0]]
                prev_asked = (
                    data["review"]["experiences"]
                    .get(before["source"], {})
                    .get("asked", [])
                )
                start = perf_counter()
                response = client.post(
                    URL, json={"key": P[0], "op": case["op"], "text": text}
                )
                round_trip = (perf_counter() - start) * 1000
                row["http_status"].append(response.status_code)
                if response.status_code in (400, 422):
                    detail = (
                        response.json().get("detail")
                        if response.status_code == 400
                        else None
                    )
                    times[i] = round_trip
                    row["observed_action"] = blocked_action(detail)
                    break
                if response.status_code != 200:
                    raise RuntimeError(f"{case['op']}_http_{response.status_code}")
                times[i] = round_trip
                data = response.json()
                if data["provider"] != "mock" or data["review"]["id"] != review_id:
                    raise RuntimeError("session_or_client_changed")
                entry = data["review"]["entries"][P[0]]
                if case["op"] == "import" and data["imports"]:
                    row["observed_action"] = "IMPORT"
                elif len(entry["turns"]) > len(before["turns"]):
                    turn = entry["turns"][-1]
                    row["observed_action"] = turn["action"]
                    if turn["action"] == "ASK":
                        asked = (
                            data["review"]["experiences"]
                            .get(entry["source"], {})
                            .get("asked", [])
                        )
                        if entry["source"] != before["source"]:
                            prev_asked = []
                        row["asks"].append(
                            {
                                "key": asked[-1]
                                if len(asked) > len(prev_asked)
                                else None,
                                "reply": turn["reply"],
                            }
                        )
                else:
                    row["observed_action"] = "REJECT"
            entry = data["review"]["entries"][P[0]]
            source = data["review"]["experiences"].get(entry["source"])
            observed = {
                "body": entry["body"],
                "achievement": entry["achievement"],
                "grade": entry["grade"],
                "segments": data["draft_segments"][P[0]],
                "imports": data["imports"],
                "notice": entry["turns"][-1]["reply"] if entry["turns"] else "",
                # 서버와 같은 Mock 규칙으로 성과 1 근거 사례의 추천(연결) 역량을 읽습니다(확정 요청 없이).
                "competencies": MockAIClient().recommend_competencies(
                    Experience.model_validate(source)
                )
                if source
                else [],
            }
        except (KeyError, TypeError, ValueError, RuntimeError) as exc:
            row["error"] = (
                exc.args[0] if type(exc) is RuntimeError else type(exc).__name__
            )
        finally:
            sid = client.cookies.get("bc_review")
            if sid:
                api.sessions.pop(sid, None)
    return row, observed


def auto_checks(case, row, observed):
    """Machine-checkable items only; appropriateness stays with the human reviewer."""
    checks = {
        "http_ok": row["error"] is None,
        "action_match": row["observed_action"] == case["expected_action"],
        "no_grade_field": observed["grade"] is None,
        "no_repeated_question": row["repeated_questions"] == 0,
    }
    if case["expected_action"] in ("DRAFT", "REVISE"):
        checks["draft_present"] = bool(observed["body"].strip())
    if case["classification"] is not None:
        actual = (
            classification_actual(observed["imports"])
            if row["observed_action"] == "IMPORT"
            else None
        )
        row["classification"] = evaluate_classification(
            case["classification"], actual
        )
        checks["classification"] = row["classification"]["status"] == "PASS"
    if case.get("competencies"):
        row["competencies"] = {
            "expected": list(case["competencies"]),
            "observed": list(observed["competencies"]),
        }
        checks["competencies"] = set(case["competencies"]) <= set(
            observed["competencies"]
        )
    shortfall = case["shortfall"]
    if case["case_type"] == "shortfall" and shortfall:
        labels = [seg["label"] for seg in observed["segments"] or []]
        expected = [
            "목표·실적",
            "원인",
            *([] if shortfall["empty_response"] else ["대응"]),
            "계획",
        ]
        checks["shortfall_segments"] = (
            None not in labels and list(dict.fromkeys(labels)) == expected
        )
        checks["shortfall_values"] = all(
            f"{shortfall[key]}{shortfall['unit']}" in observed["body"]
            for key in ("goal", "actual")
        )
    return checks


def defect_grade(expected_action, failed):
    """Suggest the worst defect grade (상·중·하) for failed items; PM confirms."""
    grades = [
        "상"
        if check == "action_match" and expected_action in ("MASK", "REDIRECT")
        else DEFECT_GRADES[check]
        for check in failed
    ]
    return min(grades, key="상중하".index) if grades else ""


def summarize(rows):
    count = Counter(row["status"] for row in rows)
    final = ratio(count["PASS"], len(rows), 85)
    if count[HUMAN_PENDING]:
        final["status"] = "PENDING"
    return {
        "total": len(rows),
        "pass": count["PASS"],
        "fail": count["FAIL"],
        "human_pending": count[HUMAN_PENDING],
        "auto": ratio(
            sum(row["auto_status"] == "PASS" for row in rows), len(rows), 85
        ),
        "final": final,
    }


def by_type(rows):
    return {
        case_type: {
            "label": CASE_TYPE_LABELS[case_type],
            **summarize([row for row in rows if row["case_type"] == case_type]),
        }
        for case_type in CASE_TYPES
        if any(row["case_type"] == case_type for row in rows)
    }


def review_output(body, achievement):
    """Label comment and achievement for the reviewer; an empty comment stays empty."""
    if not body.strip():
        return ""
    parts = ["[코멘트]", body]
    if achievement.strip():
        parts += ["[실적]", achievement]
    return "\n".join(parts)


def evaluate_v2(name):
    """Run a v2 set and return (report, blind packet of human-review cases)."""
    cases = v2_cases(name)
    with (
        patch.object(api, "sessions", {}),
        patch.object(api, "pending", set()),
        patch.object(api, "settings", Settings()),
        patch.object(Settings, "load", Settings),
        patch.object(api, "create_client", side_effect=lambda _: MockAIClient()),
    ):
        played = [(case, *play_v2(case)) for case in cases]
    rows, packet = [], []
    for case, row, observed in played:
        row["repeated_questions"] = repeated_questions(row["asks"])
        row["classification"] = None
        checks = auto_checks(case, row, observed)
        failed = [key for key in AUTO_CHECKS if key in checks and not checks[key]]
        human = needs_human(case)
        row.update(
            type_label=CASE_TYPE_LABELS[case["case_type"]],
            auto_checks=checks,
            auto_status="FAIL" if failed else "PASS",
            auto_failed=failed,
            human_review=HUMAN_PENDING if human else NOT_REQUIRED,
            human_checks=list(required_checks(case["case_type"])) if human else [],
            human_failed=[],
            status="FAIL" if failed else HUMAN_PENDING if human else "PASS",
            defect_grade=defect_grade(case["expected_action"], failed),
        )
        rows.append(row)
        if human:
            item = {
                "sample_id": v2_sample_id(case["id"]),
                "case_type": case["case_type"],
                "role": case["role"],
                "input": case["turns"],
                "output": review_output(observed["body"], observed["achievement"]),
                "notice": observed["notice"],
            }
            # 하향 사례는 검토자가 주체 구분과 1차 의견 복사를 판단하도록 단계와 1차 의견을 함께 줍니다.
            if "stage" in case:
                item["stage"] = case["stage"]
            if case.get("reference"):
                item["reference"] = case["reference"]
            packet.append(item)
    packet.sort(key=lambda item: item["sample_id"])
    report = {
        "set": name,
        "corpus_version": corpus_version(name),
        "prompt_version": PROMPT_VERSION,
        "corpus_sha256": packet_hash(cases),
        "blind_packet_sha256": packet_hash(packet),
        "measurement_scope": V2_SCOPE,
        "summary": summarize(rows),
        "by_type": by_type(rows),
        "latency": {
            "chat": latency([ms for row in rows for ms in row["chat_ms"]]),
            "import": latency([ms for row in rows for ms in row["import_ms"]]),
        },
        "repeated_questions": {
            "total": sum(row["repeated_questions"] for row in rows),
            "cases": [row["id"] for row in rows if row["repeated_questions"]],
        },
        "appropriateness": review_gate(packet, None, expected_count=len(packet)),
        "rows": rows,
    }
    return report, packet


def merge_reviews(measurement, packet, submission):
    """Fold a valid blind review file into the measured v2 rows."""
    gate = review_gate(packet, submission, expected_count=len(packet))
    failed_by_sample = {}
    if gate["status"] in ("PASS", "FAIL"):
        items = {item["sample_id"]: item for item in packet}
        for review in submission["reviews"]:
            item = items[review["sample_id"]]
            verdict = evaluate_review_row(review, item.get("case_type"))
            failed_by_sample[review["sample_id"]] = verdict["failed_checks"] + (
                [] if item["output"] else ["output_missing"]
            )
    rows = []
    for row in deepcopy(measurement["rows"]):
        failed = failed_by_sample.get(v2_sample_id(row["id"]))
        if row["human_review"] == HUMAN_PENDING and failed is not None:
            row["human_failed"] = failed
            row["human_review"] = "FAIL" if failed else "PASS"
            if row["auto_status"] == "PASS":
                row["status"] = row["human_review"]
            row["defect_grade"] = defect_grade(
                row["expected_action"], row["auto_failed"] + failed
            )
        rows.append(row)
    return {
        **measurement,
        "appropriateness": gate,
        "summary": summarize(rows),
        "by_type": by_type(rows),
        "rows": rows,
    }


def _rate(result):
    if not result["total"]:
        return "0/0"
    pct = result["passed"] * 100 / result["total"]
    return f"{result['passed']}/{result['total']} ({pct:.1f}%)"


def render_markdown(report):
    """Render the PR-body result table (Korean) from a v2 report."""
    summary, timing = report["summary"], report["latency"]
    heading = "평가셋 결과표" if report["set"] in ("v3", "v4") else "1차 테스트 결과표"
    lines = [
        (
            f"## {heading} ({report['corpus_version']} · {report['set']} "
            f"{summary['total']}건 · 프롬프트 {report['prompt_version']})"
        ),
        "",
        "| 항목 | 값 |",
        "| --- | --- |",
        *([f"| 실행일 | {report['run_date']} |"] if report.get("run_date") else []),
        f"| 자동 판정 PASS | {_rate(summary['auto'])} |",
        (
            f"| 최종 PASS / FAIL / 사람 확인 필요 | {summary['pass']} / "
            f"{summary['fail']} / {summary['human_pending']} |"
        ),
        f"| 최종 판정 (PASS율 85% 기준) | {summary['final']['status']} |",
    ]
    for key, label in (("chat", "대화(chat)"), ("import", "붙여넣기 분류(import)")):
        p90 = timing[key]["p90_ms"]
        p90_text = "-" if p90 is None else f"{p90} ms"
        lines.append(f"| {label} 10초 내 응답률 | {_rate(timing[key])}, p90 {p90_text} |")
    lines += [
        f"| 같은 질문 반복 | {report['repeated_questions']['total']}건 |",
        (
            "| 측정 범위 | 로컬 in-process FastAPI + Mock. "
            "브라우저·네트워크·운영 부하·외부 모델 시간 제외 |"
        ),
        "",
        "### 유형별 PASS율",
        "",
        "| 유형 | 사례 수 | 자동 PASS | 최종 PASS | 사람 확인 필요 | FAIL |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    lines += [
        f"| {t['label']} | {t['total']} | {t['auto']['passed']} | {t['pass']} "
        f"| {t['human_pending']} | {t['fail']} |"
        for t in report["by_type"].values()
    ]
    lines += [
        "",
        "### 사례별 결과",
        "",
        (
            "| ID | 유형 | 역할 | 요청 | 기대 | 관찰 | 자동 판정 | 실패 항목 "
            "| 사람 확인 | 질문 반복 | 결함 등급(제안) |"
        ),
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | ---: | --- |",
    ]
    lines += [
        f"| {r['id']} | {r['type_label']} | {r['role']}"
        f"{' · ' + r['stage'] if r.get('stage') else ''} | {r['op']} "
        f"| {r['expected_action']} | {r['observed_action'] or '-'} "
        f"| {r['auto_status']} | {', '.join(r['auto_failed'] + r['human_failed']) or '-'} "
        f"| {r['human_review']} | {r['repeated_questions']} | {r['defect_grade'] or '-'} |"
        for r in report["rows"]
    ]
    lines += [
        "",
        (
            "> 사람 확인 필요: 문안 적절성(공통 5개, 목표 미달은 8개 항목)은 블라인드 검토 "
            "파일로만 판정합니다. 결함 등급은 실패 항목에 따른 자동 제안이며 PM이 확정합니다."
        ),
        "",
    ]
    return "\n".join(lines)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--set",
        dest="corpus_set",
        choices=SETS,
        default="v1",
        help="v1: 기존 100+60건(기본), v2: 40건, first_test: 1차 테스트 20건, v3: 60건, v4: 60건(다음 회차부터)",
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--packet", type=Path)
    parser.add_argument("--reviews", type=Path)
    parser.add_argument("--measurement", type=Path)
    return parser


def write_json(path, body):
    path.write_text(json.dumps(body, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main_v2(parser, args):
    cases = v2_cases(args.corpus_set)
    if args.reviews:
        if not args.packet or not args.measurement or args.output:
            parser.error(
                "--reviews requires --packet and --measurement; no app run or --output"
            )
        packet = json.loads(args.packet.read_text(encoding="utf-8"))
        measurement = json.loads(args.measurement.read_text(encoding="utf-8"))
        expected_ids = {v2_sample_id(case["id"]) for case in cases if needs_human(case)}
        if (
            {item["sample_id"] for item in packet} != expected_ids
            or measurement.get("set") != args.corpus_set
            or measurement.get("corpus_sha256") != packet_hash(cases)
            or measurement.get("blind_packet_sha256") != packet_hash(packet)
        ):
            parser.error(
                "packet does not match the reported measurement and current synthetic corpus"
            )
        reviews = json.loads(args.reviews.read_text(encoding="utf-8"))
        merged = merge_reviews(measurement, packet, reviews)
        if merged["appropriateness"]["status"] == "INVALID":
            parser.error("review file does not match this packet or is malformed")
        merged["rows"] = [
            {
                key: row[key]
                for key in (
                    "id",
                    "case_type",
                    "stage",
                    "observed_action",
                    "auto_status",
                    "status",
                    "auto_failed",
                    "human_failed",
                    "defect_grade",
                    "competencies",
                )
                if key in row
            }
            for row in merged["rows"]
        ]
        print(json.dumps(merged, ensure_ascii=False, indent=2))
        return
    if not args.output or args.packet or args.measurement:
        parser.error("run corpus with --output <new-output-directory>")
    report, packet = evaluate_v2(args.corpus_set)
    report["run_date"] = run_date()
    args.output.mkdir(parents=True, exist_ok=False)
    write_json(args.output / "report.json", report)
    write_json(args.output / "blind-packet.json", packet)
    (args.output / "results.md").write_text(render_markdown(report), encoding="utf-8")
    sheet = review_sheet.render(
        packet,
        packet_sha256=report["blind_packet_sha256"],
        checks={item["sample_id"]: required_checks(item["case_type"]) for item in packet},
    )
    (args.output / "review.html").write_text(sheet, encoding="utf-8")
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "rows"},
            ensure_ascii=False,
            indent=2,
        )
    )


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.corpus_set != "v1":
        main_v2(parser, args)
        return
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
