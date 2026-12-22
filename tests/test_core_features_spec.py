"""핵심 기능 명세의 판정이 코드·요약표와 어긋나지 않는지 확인합니다(#55)."""

import re
from pathlib import Path
from typing import get_args

import pytest

from review_chatbot.api import Command
from review_chatbot.domain.models import Experience

ROOT = Path(__file__).resolve().parents[1]
TEXT = (ROOT / "docs" / "core-features-spec.md").read_text(encoding="utf-8")
VERDICTS = ("구현됨", "일부", "없음")
ROWS = re.findall(r"^\| (SP-\d\d) \|.*?\| \*\*(구현됨|일부|없음)\*\* \|", TEXT, re.MULTILINE)
SUMMARY = re.findall(r"^\| \*\*(구현됨|일부|없음)\*\* \| (\d+)건 \| [\d.]+% \| (.*?) \|$", TEXT, re.MULTILINE)


def test_spec_lists_fifteen_items_once():
    assert [sp for sp, _ in ROWS] == [f"SP-{n:02d}" for n in range(1, 16)]


def test_summary_matches_table():
    assert [verdict for verdict, _, _ in SUMMARY] == list(VERDICTS)
    for verdict, count, items in SUMMARY:
        expected = [sp for sp, value in ROWS if value == verdict]
        assert int(count) == len(expected)
        assert re.findall(r"SP-\d\d", items) == expected


@pytest.mark.parametrize("sp, ops", [("SP-03", {"import"}), ("SP-04", {"assign", "merge"})])
def test_available_operations_are_not_marked_missing(sp, ops):
    assert ops <= set(get_args(Command.model_fields["op"].annotation))
    assert dict(ROWS)[sp] != "없음"


def test_shortfall_fields_are_not_marked_missing():
    assert {"goal", "actual", "unit", "cause", "response", "plan"} <= set(Experience.model_fields)
    assert dict(ROWS)["SP-06"] != "없음"


def test_cited_tests_exist():
    sources = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "tests").rglob("*.py"))
    files = {p.stem for p in (ROOT / "tests").rglob("*.py")}
    known = files | set(re.findall(r"def (test_\w+)", sources))
    assert set(re.findall(r"\b(test_\w+)\b", TEXT)) - known == set()
