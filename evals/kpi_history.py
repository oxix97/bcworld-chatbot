"""Build the cumulative KPI result table (#67) from per-run records.

`record` turns one `--set` run (`report.json`, or the `--reviews` merge printed to stdout)
into a small run record without timings or draft text. `table` reads run records (or
reports) oldest first and prints the per-run table, the cumulative table counted once per
case ID (latest run wins) and the regression table for case IDs that were run again.
"""

import argparse
import json
import re

from review_chatbot.domain.models import DOWNWARD_STAGES

from .kpi_cases import FIRST_TEST_IDS
from .kpi_eval import HUMAN_PENDING, _rate, ratio, summarize

MIN_CASES = 50
THRESHOLD_PCT = 85
FIRST_TEST_NEED = 17
HEADER_KEYS = ("run_date", "set", "corpus_version", "prompt_version")
STATUSES = ("PASS", "FAIL", HUMAN_PENDING)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def normalize_row(row):
    """Keep only what the cumulative tables need from a report, merge or record row."""
    if not isinstance(row, dict):
        raise TypeError("run row must be an object")
    case_id, status = row.get("id"), row.get("status")
    if not isinstance(case_id, str) or not case_id:
        raise ValueError("run row needs an id")
    if status not in STATUSES:
        raise ValueError(f"unknown status for {case_id}: {status!r}")
    if "auto_status" in row:
        auto_status = row["auto_status"]
    elif isinstance(row.get("auto_failed"), list):
        auto_status = "FAIL" if row["auto_failed"] else "PASS"
    else:
        raise ValueError(f"run row needs auto_status or auto_failed: {case_id}")
    if auto_status not in ("PASS", "FAIL"):
        raise ValueError(f"unknown auto_status for {case_id}: {auto_status!r}")
    failed = row.get("failed")
    if failed is None:
        failed = list(row.get("auto_failed") or []) + list(row.get("human_failed") or [])
    out = {
        "id": case_id,
        "case_type": row.get("case_type"),
        "observed_action": row.get("observed_action"),
        "auto_status": auto_status,
        "status": status,
        "failed": list(failed),
        "defect_grade": row.get("defect_grade") or "",
    }
    if row.get("stage"):
        out["stage"] = row["stage"]
    competencies = row.get("competencies")
    if isinstance(competencies, dict):
        competencies = competencies.get("expected")
    if competencies:
        out["competencies"] = list(competencies)
    return out


def load_run(data, *, run_date=None, source=None):
    """Return a run record from a report, a `--reviews` merge or an existing record."""
    if not isinstance(data, dict):
        raise TypeError("run file must be a JSON object")
    header = {key: data.get(key) for key in HEADER_KEYS}
    if run_date:
        header["run_date"] = run_date
    missing = [key for key, value in header.items() if not isinstance(value, str) or not value]
    if missing:
        raise ValueError(f"run file is missing {', '.join(missing)} (use record --run-date)")
    if not DATE.fullmatch(header["run_date"]):
        raise ValueError(f"run_date must be YYYY-MM-DD: {header['run_date']!r}")
    rows = data.get("rows")
    if not isinstance(rows, list) or not rows:
        raise ValueError("run file needs rows")
    rows = [normalize_row(row) for row in rows]
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("duplicate case id in one run")
    source = source or data.get("source")
    return {**header, **({"source": source} if source else {}), "rows": rows}


def first_test_subset(latest_by_id):
    """Judge the first-test cases (#58) by their latest results; unexecuted ones can still pass."""
    total, need = len(FIRST_TEST_IDS), FIRST_TEST_NEED
    rows = [latest_by_id[case_id] for case_id in FIRST_TEST_IDS if case_id in latest_by_id]
    passed = sum(row["status"] == "PASS" for row in rows)
    pending = sum(row["status"] == HUMAN_PENDING for row in rows)
    if passed >= need:
        status = "PASS"
    elif passed + pending + (total - len(rows)) < need:
        status = "FAIL"
    else:
        status = "PENDING"
    return {
        "total": total,
        "executed": len(rows),
        "pass": passed,
        "human_pending": pending,
        "need": need,
        "status": status,
    }


def cumulative(runs, *, min_cases=MIN_CASES):
    """Count each case ID once with its latest run; keep earlier runs for regression."""
    dates = [run["run_date"] for run in runs]
    if not runs or dates != sorted(dates):
        raise ValueError("give at least one run, oldest first")
    history = {}
    for number, run in enumerate(runs, 1):
        for row in run["rows"]:
            history.setdefault(row["id"], []).append((number, row))
    latest = [entries[-1][1] for entries in history.values()]
    summary = summarize(latest)
    total, passed, pending = summary["total"], summary["pass"], summary["human_pending"]
    need = -(-total * THRESHOLD_PCT // 100)
    if total >= min_cases and passed >= need:
        status = "PASS"
    elif total < min_cases or passed + pending < need:
        status = "FAIL"
    else:
        status = "PENDING"
    regressions = []
    for case_id, entries in history.items():
        if len(entries) < 2:
            continue
        (before_no, before), (after_no, after) = entries[-2], entries[-1]
        keys = ("observed_action", "auto_status", "status")
        if (before["auto_status"] == "PASS" and after["auto_status"] == "FAIL") or (
            before["status"] == "PASS" and after["status"] == "FAIL"
        ):
            change = "회귀"
        elif all(before[key] == after[key] for key in keys):
            change = "같음"
        else:
            change = "바뀜"
        regressions.append(
            {"id": case_id, "before": (before_no, before), "after": (after_no, after), "change": change}
        )
    return {
        "runs": [
            {"number": number, **{k: run[k] for k in HEADER_KEYS}, "summary": summarize(run["rows"])}
            for number, run in enumerate(runs, 1)
        ],
        "executions": sum(len(run["rows"]) for run in runs),
        "summary": summary,
        "final": ratio(passed, total, THRESHOLD_PCT),
        "need": need,
        "min_cases": min_cases,
        "status": status,
        "first_test": first_test_subset({case_id: entries[-1][1] for case_id, entries in history.items()}),
        "downward": {
            stage: sum(row.get("stage") == stage for row in latest) for stage in DOWNWARD_STAGES
        },
        "competencies": sorted({c for row in latest for c in row.get("competencies", [])}),
        "regressions": regressions,
        "failures": [
            {"id": case_id, "run": entries[-1][0], **entries[-1][1]}
            for case_id, entries in history.items()
            if entries[-1][1]["status"] == "FAIL"
        ],
    }


def render_table(result):
    """Render the cumulative result table (Korean markdown) for the issue comment."""
    summary, final = result["summary"], result["final"]
    first = result["first_test"]
    lines = [
        f"## 누적 결과표 (회차 {len(result['runs'])}개 · 누적 사례 {summary['total']}건)",
        "",
        "### 회차별 결과",
        "",
        "| 회차 | 날짜 | 세트 | 세트 버전 | 프롬프트 | 사례 수 | 자동 PASS | 최종 PASS / FAIL / 사람 확인 필요 | 최종 PASS율 |",
        "| ---: | --- | --- | --- | --- | ---: | --- | --- | --- |",
    ]
    lines += [
        f"| {run['number']} | {run['run_date']} | {run['set']} | {run['corpus_version']} "
        f"| {run['prompt_version']} | {run['summary']['total']} | {_rate(run['summary']['auto'])} "
        f"| {run['summary']['pass']} / {run['summary']['fail']} / {run['summary']['human_pending']} "
        f"| {_rate(run['summary']['final'])} |"
        for run in result["runs"]
    ]
    downward = result["downward"]
    stages = " · ".join(f"{stage} {count}" for stage, count in downward.items())
    competencies = result["competencies"]
    lines += [
        "",
        "### 누적 (사례 ID 중복 제외, 사례마다 가장 최근 회차 결과)",
        "",
        "| 항목 | 값 |",
        "| --- | --- |",
        f"| 누적 실행 건수(다시 실행 포함) | {result['executions']}건 |",
        f"| 누적 사례 수 | {summary['total']}건 (기준 {result['min_cases']}건 이상) |",
        f"| 자동 판정 PASS | {_rate(summary['auto'])} |",
        (
            f"| 최종 PASS / FAIL / 사람 확인 필요 | {summary['pass']} / "
            f"{summary['fail']} / {summary['human_pending']} |"
        ),
        f"| 최종 PASS율 | {_rate(final)} |",
        (
            f"| 완료 조건 (누적 {result['min_cases']}건 이상, 최종 PASS율 {THRESHOLD_PCT}% 이상 "
            f"= PASS {result['need']}건 이상) | {result['status']} |"
        ),
        (
            f"| 1차 테스트 {first['total']}건 최신 결과 (PASS {first['need']}건 이상) | {first['status']} "
            f"(PASS {first['pass']} / 사람 확인 필요 {first['human_pending']} / 실행 {first['executed']}건) |"
        ),
        f"| 하향 사례 | {sum(downward.values())}건 ({stages}) |",
        f"| 정답 연결 역량 | {len(competencies)}개{' (' + ', '.join(competencies) + ')' if competencies else ''} |",
    ]
    regressions = result["regressions"]
    changed = sum(item["change"] != "같음" for item in regressions)
    worse = sum(item["change"] == "회귀" for item in regressions)
    lines += [
        "",
        f"### 회귀 확인 (다시 실행한 사례 {len(regressions)}건 · 바뀐 사례 {changed}건 · 회귀 {worse}건)",
        "",
    ]
    if regressions:
        lines += [
            "| ID | 이전 회차 | 이전 행동 | 이전 자동 | 이전 최종 | 최신 회차 | 최신 행동 | 최신 자동 | 최신 최종 | 변화 |",
            "| --- | ---: | --- | --- | --- | ---: | --- | --- | --- | --- |",
        ]
        for item in regressions:
            cells = []
            for number, row in (item["before"], item["after"]):
                cells += [
                    str(number),
                    row["observed_action"] or "-",
                    row["auto_status"],
                    row["status"],
                ]
            lines.append(f"| {item['id']} | {' | '.join(cells)} | {item['change']} |")
    else:
        lines.append("다시 실행한 사례가 없습니다.")
    lines += ["", "### 최신 결과 FAIL 사례 (결함 이슈표 #68 등록 대상)", ""]
    if result["failures"]:
        lines += [
            "| ID | 회차 | 실패 항목 | 결함 등급(제안) |",
            "| --- | ---: | --- | --- |",
        ]
        lines += [
            f"| {row['id']} | {row['run']} | {', '.join(row['failed']) or '-'} | {row['defect_grade'] or '-'} |"
            for row in result["failures"]
        ]
    else:
        lines.append("없음")
    lines += [
        "",
        (
            "> 사람 확인 필요는 PASS로 세지 않습니다. 최종 PASS율은 누적 사례 수를 분모로 합니다. "
            "같은 사례 ID는 가장 최근 회차 결과로 한 번만 셉니다. 결함 등급은 자동 제안이며 PM이 확정합니다."
        ),
        "",
    ]
    return "\n".join(lines)


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    record = commands.add_parser("record", help="실행 결과 하나를 회차 기록(JSON)으로 출력")
    record.add_argument("run", type=argparse.FileType("r", encoding="utf-8"))
    record.add_argument("--run-date", help="리포트에 run_date가 없을 때 실행일(YYYY-MM-DD)")
    record.add_argument("--source", help="기록 출처(예: 이슈 댓글, 기준 커밋)")
    table = commands.add_parser("table", help="회차 기록을 오래된 순서로 받아 누적 결과표 출력")
    table.add_argument("runs", nargs="+", type=argparse.FileType("r", encoding="utf-8"))
    table.add_argument("--min-cases", type=int, default=MIN_CASES)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "record":
            with args.run as handle:
                body = load_run(json.load(handle), run_date=args.run_date, source=args.source)
            print(json.dumps(body, ensure_ascii=False, indent=2))
            return
        runs = []
        for handle in args.runs:
            with handle:
                runs.append(load_run(json.load(handle)))
        print(render_table(cumulative(runs, min_cases=args.min_cases)), end="")
    except (ValueError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
