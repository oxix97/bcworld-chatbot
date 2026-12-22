import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")
TEMPLATE = Path(__file__).resolve().parents[1] / "evals" / "review_sheet.html"


@pytest.fixture
def kpi(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from evals import kpi_eval

    return kpi_eval


def sheet(kpi, packet):
    from evals import review_sheet

    checks = {i["sample_id"]: kpi.required_checks(i["case_type"]) for i in packet}
    return review_sheet.render(packet, packet_sha256=kpi.packet_hash(packet), checks=checks)


def script(html, script_id):
    return re.search(rf'<script[^>]*id="{script_id}"[^>]*>(.*?)</script>', html, re.DOTALL).group(1)


def run_logic(html, expression, **values):
    """Run the page's own review-logic block in node and return the JSON of `expression`."""
    source = "\n".join(
        [
            script(html, "review-logic"),
            'const input = JSON.parse(require("fs").readFileSync(0, "utf8"));',
            f"process.stdout.write(JSON.stringify({expression}));",
        ]
    )
    done = subprocess.run(
        [NODE, "-e", source],
        input=json.dumps(values),
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_sheet_embeds_packet_and_checks_by_type(kpi):
    _, packet = kpi.evaluate_v2("v3")
    html = sheet(kpi, packet)
    data = json.loads(script(html, "packet-data"))
    assert data["packet_sha256"] == kpi.packet_hash(packet) and len(data["items"]) == 31
    types = {item["sample_id"]: item["case_type"] for item in packet}
    assert all(len(i["checks"]) == (8 if types[i["sample_id"]] == "shortfall" else 5) for i in data["items"])
    assert all("case_type" not in i for i in data["items"])
    assert all("case_type" in item for item in packet)
    assert not re.search(r"\b(NOR|PST|SHF|EXC|FRB)-\d{2}\b", html)
    assert "expected_action" not in html and "auto_status" not in html
    assert not re.search(r"https?://", html)
    assert all("checks" not in item for item in packet)


def test_sheet_escapes_markup_in_draft_text(kpi):
    text = "</script><script>alert(1)</script> & <b> \u2028\u2029"
    packet = [{"sample_id": "a", "case_type": "normal", "role": "팀원", "input": [text], "output": text, "notice": ""}]
    html = sheet(kpi, packet)
    assert text not in html and "\u2028" not in html and "\u2029" not in html
    assert json.loads(script(html, "packet-data"))["items"][0]["output"] == text
    assert "innerHTML" not in html


def test_sheet_blocks_outside_requests_and_keys_progress_by_packet():
    text = TEMPLATE.read_text(encoding="utf-8")
    assert "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'" in text
    assert '"kpi-review:" + data.packet_sha256' in text
    assert "진행 상황이 저장되지 않습니다. 창을 닫지 마세요." in text
    assert "나는 이 사례와 초안을 작성하는 데 참여하지 않았습니다." in text
    assert '"reviews.json"' in text


@needs_node
def test_exported_reviews_pass_the_existing_gate(kpi):
    report, packet = kpi.evaluate_v2("v3")
    html = sheet(kpi, packet)
    data = json.loads(script(html, "packet-data"))
    answers = {
        item["sample_id"]: {check["key"]: True for check in item["checks"]}
        for item in data["items"]
    }
    answers[data["items"][0]["sample_id"]]["note"] = "확인함"
    submission = run_logic(
        html,
        "buildSubmission(input.data, input.answers, input.reviewer)",
        data=data,
        answers=answers,
        reviewer=" reviewer-a ",
    )
    assert submission["reviewer"] == "reviewer-a" and submission["reviews"][0]["note"] == "확인함"
    assert all("note" not in row for row in submission["reviews"][1:])
    gate = kpi.review_gate(packet, submission, expected_count=31)
    assert gate["status"] == "PASS" and gate["passed"] == 31
    merged = kpi.merge_reviews(report, packet, submission)
    assert merged["summary"]["pass"] == 60


ITEM = {"sample_id": "a", "checks": [{"key": "grounded"}, {"key": "appropriate"}]}


@needs_node
def test_download_needs_every_answer_name_and_attestation(kpi):
    html = sheet(kpi, [])
    done = {"a": {"grounded": True, "appropriate": False}}
    partial = {"a": {"grounded": True}}
    results = run_logic(
        html,
        "input.tries.map(t => canDownload(input.items, t[0], t[1], t[2]))",
        items=[ITEM],
        tries=[
            [done, "reviewer-a", True],
            [partial, "reviewer-a", True],
            [done, "  ", True],
            [done, "reviewer-a", False],
        ],
    )
    assert results == [True, False, False, False]


@needs_node
def test_restore_ignores_broken_or_foreign_progress(kpi):
    html = sheet(kpi, [])
    restored = run_logic(
        html,
        "input.saved.map(text => restore(text, input.items))",
        items=[ITEM],
        saved=[
            "{깨짐",
            None,
            json.dumps({"zzz": {"grounded": True}}),
            json.dumps({"a": {"unknown": True}}),
            json.dumps({"a": {"grounded": "true"}}),
        ],
    )
    assert restored == [{}, {}, {}, {}, {}]


@needs_node
def test_restore_keeps_current_answers_and_note(kpi):
    html = sheet(kpi, [])
    saved = {"a": {"grounded": False, "note": "메모", "unknown": True}, "b": {"grounded": True}}
    restored = run_logic(
        html,
        "restore(input.saved, input.items)",
        items=[ITEM],
        saved=json.dumps(saved),
    )
    assert restored == {"a": {"grounded": False, "note": "메모"}}


def test_sheet_template_preselects_no_input():
    text = TEMPLATE.read_text(encoding="utf-8")
    assert not re.search(r"<input[^>]*\schecked\b", text)


@needs_node
def test_choices_record_yes_as_true_and_no_as_false(kpi):
    assert run_logic(sheet(kpi, []), "CHOICES") == [[True, "예"], [False, "아니오"]]


@needs_node
def test_saved_answers_are_counted_and_need_a_choice(kpi):
    saved = [
        {},
        {"a": {"note": "  "}},
        {"a": {"note": "메모"}},
        {"a": {"grounded": False}},
        {"a": {"grounded": True, "appropriate": False, "note": "메모"}, "b": {"grounded": True}},
    ]
    results = run_logic(
        sheet(kpi, []),
        "input.saved.map(answers => [countSaved(answers), needsResumeChoice(answers)])",
        saved=saved,
    )
    assert results == [[0, False], [0, False], [0, True], [1, True], [3, True]]


@needs_node
def test_download_stays_off_while_choice_is_pending_or_another_tab_changed(kpi):
    done = {"a": {"grounded": True, "appropriate": True}}
    results = run_logic(
        sheet(kpi, []),
        "input.states.map(s => canDownload(input.items, input.done, 'reviewer-a', true, isLocked(s[0], s[1])))",
        items=[ITEM],
        done=done,
        states=[[False, False], [True, False], [False, True]],
    )
    assert results == [True, False, False]
