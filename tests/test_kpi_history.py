"""누적 결과표(#67): 회차 기록, 사례 ID 기준 누적, 회귀 표, 커밋한 회차 기록."""

import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HISTORY = ROOT / "evals" / "history"


@pytest.fixture
def hist(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from evals import kpi_history

    return kpi_history


def _row(case_id, status="PASS", auto="PASS", action="DRAFT", **extra):
    return {
        "id": case_id,
        "case_type": "normal",
        "observed_action": action,
        "auto_status": auto,
        "status": status,
        "failed": [],
        "defect_grade": "",
        **extra,
    }


def _run(run_date, rows, name="v3"):
    return {
        "run_date": run_date,
        "set": name,
        "corpus_version": "synthetic-kpi-v3",
        "prompt_version": "v11",
        "rows": rows,
    }


def test_record_keeps_ids_and_verdicts_without_timings_or_text(hist):
    from evals import kpi_eval

    report, _ = kpi_eval.evaluate_v2("first_test")
    record = hist.load_run({**report, "run_date": "2026-12-21"}, source="테스트")
    assert list(record) == [
        "run_date", "set", "corpus_version", "prompt_version", "source", "rows",
    ]
    assert record["set"] == "first_test" and record["corpus_version"] == "synthetic-kpi-v2"
    assert len(record["rows"]) == 20
    assert set(record["rows"][0]) == {
        "id", "case_type", "observed_action", "auto_status", "status", "failed", "defect_grade",
    }
    text = json.dumps(record, ensure_ascii=False)
    assert "chat_ms" not in text and "asks" not in text and "latency" not in text


def test_record_needs_iso_run_date_and_valid_rows(hist):
    run = _run("2026-12-21", [_row("NOR-01")])
    with pytest.raises(ValueError):
        hist.load_run({k: v for k, v in run.items() if k != "run_date"})
    assert hist.load_run({k: v for k, v in run.items() if k != "run_date"}, run_date="2026-12-22")[
        "run_date"
    ] == "2026-12-22"
    with pytest.raises(ValueError):
        hist.load_run(run, run_date="2026/12/21")
    with pytest.raises(ValueError):
        hist.load_run(_run("2026-12-21", [_row("NOR-01"), _row("NOR-01")]))
    with pytest.raises(ValueError):
        hist.load_run(_run("2026-12-21", [_row("NOR-01", status="보류")]))
    with pytest.raises(ValueError):
        hist.load_run(_run("2026-12-21", []))


def test_record_reads_review_merge_rows(hist):
    merged_row = {
        "id": "SHF-03",
        "case_type": "shortfall",
        "observed_action": "DRAFT",
        "status": "FAIL",
        "auto_failed": [],
        "human_failed": ["no_overstatement"],
        "defect_grade": "상",
    }
    row = hist.load_run(_run("2026-12-21", [merged_row]))["rows"][0]
    assert row["auto_status"] == "PASS" and row["status"] == "FAIL"
    assert row["failed"] == ["no_overstatement"] and row["defect_grade"] == "상"


def test_cumulative_counts_each_case_once_with_latest_run(hist):
    first = _run("2026-12-21", [_row("A", status="사람 확인 필요"), _row("B")], "first_test")
    second = _run("2026-12-28", [_row("A"), _row("C", status="FAIL", auto="FAIL")])
    result = hist.cumulative([hist.load_run(first), hist.load_run(second)], min_cases=3)
    assert result["executions"] == 4
    assert result["summary"]["total"] == 3
    assert (result["summary"]["pass"], result["summary"]["fail"], result["summary"]["human_pending"]) == (2, 1, 0)
    assert result["summary"]["auto"]["passed"] == 2
    assert result["need"] == 3 and result["status"] == "FAIL"
    assert [item["id"] for item in result["failures"]] == ["C"]
    assert [run["number"] for run in result["runs"]] == [1, 2]


@pytest.mark.parametrize(
    ("passed", "pending", "total", "status"),
    [(43, 7, 50, "PASS"), (42, 8, 50, "PENDING"), (42, 0, 50, "FAIL"), (49, 0, 49, "FAIL"), (51, 0, 60, "PASS"), (50, 10, 60, "PENDING")],
)
def test_completion_needs_min_cases_and_85_percent_final_pass(hist, passed, pending, total, status):
    rows = (
        [_row(f"P{i}") for i in range(passed)]
        + [_row(f"H{i}", status="사람 확인 필요") for i in range(pending)]
        + [_row(f"F{i}", status="FAIL") for i in range(total - passed - pending)]
    )
    result = hist.cumulative([hist.load_run(_run("2026-12-21", rows))])
    assert result["need"] == -(-total * 85 // 100)
    assert result["status"] == status


def test_regression_table_pairs_previous_and_latest_results(hist):
    runs = [
        _run("2026-12-21", [_row("A"), _row("B", status="사람 확인 필요"), _row("C"), _row("D")]),
        _run("2026-12-28", [_row("A"), _row("B"), _row("C", status="FAIL", auto="FAIL", action="ASK")]),
    ]
    result = hist.cumulative([hist.load_run(run) for run in runs])
    changes = {item["id"]: item["change"] for item in result["regressions"]}
    assert changes == {"A": "같음", "B": "바뀜", "C": "회귀"}
    text = hist.render_table(result)
    assert "| C | 1 | DRAFT | PASS | PASS | 2 | ASK | FAIL | FAIL | 회귀 |" in text
    assert "다시 실행한 사례 3건 · 바뀐 사례 2건 · 회귀 1건" in text


def test_cumulative_rejects_runs_out_of_date_order(hist):
    runs = [hist.load_run(_run("2026-12-28", [_row("A")])), hist.load_run(_run("2026-12-21", [_row("A")]))]
    with pytest.raises(ValueError):
        hist.cumulative(runs)


def test_cli_record_then_table(hist, tmp_path, capsys):
    report = tmp_path / "report.json"
    report.write_text(json.dumps(_run("2026-12-21", [_row("A")])), encoding="utf-8")
    hist.main(["record", str(report), "--source", "테스트"])
    record = json.loads(capsys.readouterr().out)
    assert record["source"] == "테스트" and record["rows"][0]["id"] == "A"
    saved = tmp_path / "01.json"
    saved.write_text(json.dumps(record), encoding="utf-8")
    hist.main(["table", str(saved), "--min-cases", "1"])
    text = capsys.readouterr().out
    assert text.startswith("## 누적 결과표 (회차 1개 · 누적 사례 1건)")
    assert "| 1 | 2026-12-21 | v3 | synthetic-kpi-v3 | v11 | 1 | 1/1 (100.0%) | 1 / 0 / 0 | 1/1 (100.0%) |" in text
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"rows": []}), encoding="utf-8")
    with pytest.raises(SystemExit):
        hist.main(["table", str(bad)])


def _ledger(hist):
    paths = sorted(HISTORY.glob("*.json"))
    return paths, [hist.load_run(json.loads(p.read_text(encoding="utf-8"))) for p in paths]


def test_first_week_record_matches_issue_58_result(hist):
    from evals.kpi_cases import FIRST_TEST_IDS, first_test_corpus_v2

    paths, runs = _ledger(hist)
    assert paths[0].name == "01-2026-12-21-first_test.json"
    first = runs[0]
    assert (first["set"], first["corpus_version"], first["prompt_version"]) == (
        "first_test", "synthetic-kpi-v2", "v8",
    )
    assert [row["id"] for row in first["rows"]] == list(FIRST_TEST_IDS)
    types = {case["id"]: case["case_type"] for case in first_test_corpus_v2()}
    assert all(row["case_type"] == types[row["id"]] for row in first["rows"])
    summary = hist.cumulative([first])["runs"][0]["summary"]
    assert summary["auto"]["passed"] == 20
    assert (summary["pass"], summary["fail"], summary["human_pending"]) == (8, 0, 12)


def test_ledger_reaches_50_cases_with_downward_and_seven_competencies(hist):
    from evals.kpi_eval import corpus_version, v2_cases

    paths, runs = _ledger(hist)
    assert len(paths) >= 2
    for path, run in zip(paths, runs, strict=True):
        number, run_date = path.stem.split("-", 1)[0], path.stem.split("-", 1)[1][:10]
        assert number.isdigit() and run_date == run["run_date"], path.name
        assert run["corpus_version"] == corpus_version(run["set"]), path.name
        assert [row["id"] for row in run["rows"]] == [case["id"] for case in v2_cases(run["set"])]
    result = hist.cumulative(runs)
    assert result["summary"]["total"] >= 50
    assert sum(result["downward"].values()) >= 15
    active = json.loads((ROOT / "data" / "competencies.json").read_text(encoding="utf-8"))["active"]
    assert set(result["competencies"]) == set(active)
    assert result["status"] != "FAIL"


@pytest.mark.parametrize(
    ("passed", "pending", "failed", "status"),
    [(17, 0, 3, "PASS"), (16, 4, 0, "PENDING"), (16, 0, 4, "FAIL"), (16, 0, 0, "PENDING"), (0, 0, 0, "PENDING")],
)
def test_first_test_subset_uses_latest_result_of_20_cases(hist, passed, pending, failed, status):
    from evals.kpi_cases import FIRST_TEST_IDS

    states = ["PASS"] * passed + [hist.HUMAN_PENDING] * pending + ["FAIL"] * failed
    rows = [_row(i, s) for i, s in zip(FIRST_TEST_IDS, states, strict=False)] + [_row("NOR-12", "FAIL")]
    result = hist.cumulative([_run("2026-12-22", rows)])
    assert result["first_test"] == {
        "total": 20, "executed": len(states), "pass": passed,
        "human_pending": pending, "need": 17, "status": status,
    }


@pytest.mark.parametrize(("first", "second", "passed"), [("PASS", "FAIL", 0), ("FAIL", "PASS", 1)])
def test_first_test_subset_prefers_the_second_run_over_the_first(hist, first, second, passed):
    from evals.kpi_cases import FIRST_TEST_IDS

    case_id = FIRST_TEST_IDS[0]
    result = hist.cumulative(
        [_run("2026-12-21", [_row(case_id, first)]), _run("2026-12-22", [_row(case_id, second)])]
    )
    assert (result["first_test"]["executed"], result["first_test"]["pass"]) == (1, passed)

def test_table_shows_first_test_subset_from_ledger(hist):
    _, runs = _ledger(hist)
    # 1·2회차 기준: 이후 회차(사람 검토 반영)가 추가되면 값이 달라진다.
    text = hist.render_table(hist.cumulative(runs[:2]))
    assert "| 1차 테스트 20건 최신 결과 (PASS 17건 이상) | PENDING (PASS 8 / 사람 확인 필요 12 / 실행 20건) |" in text


def test_kpi_doc_describes_cumulative_run_procedure():
    text = (ROOT / "docs" / "kpi-validation.md").read_text(encoding="utf-8")
    part = text[text.index("## 누적 실행과 결과표 (#67)") :].split("\n## ", 1)[0]
    for phrase in (
        "evals.kpi_history record",
        "evals.kpi_history table",
        "evals/history/",
        "--run-date",
        "--min-cases",
        "사람 확인 필요",
        "최신",
    ):
        assert phrase in part, phrase
