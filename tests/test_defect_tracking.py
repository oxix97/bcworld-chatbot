"""결함 이슈 양식과 해결률 집계 문서가 같은 라벨·기능·사례 ID를 쓰는지 확인합니다(#68)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / ".github" / "ISSUE_TEMPLATE" / "bug_report.md"
DOC = ROOT / "docs" / "kpi-validation.md"
SPEC = ROOT / "docs" / "core-features-spec.md"
LABELS = {"결함:상", "결함:중", "결함:하"}
SECTION = "## 결함 이슈표 운영과 해결률 집계"
HEADING = re.compile(r"^## .+$", re.MULTILINE)
FEATURE = re.compile(r"^### (F[123])\. (.+?) \(", re.MULTILINE)
GRADE_DEFINITIONS = (
    "흐름 중단, 잘못된 등급·수치 노출",
    "잘못된 질문·분류, 우회 가능",
    "문구·표시 오류",
)


def section(text, heading):
    start = text.index(heading)
    end = text.find("\n## ", start + len(heading))
    return text[start:] if end == -1 else text[start:end]


def test_bug_report_template_has_defect_fields():
    text = TEMPLATE.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    assert "\nlabels: bug\n" in text
    headings = HEADING.findall(text)
    for name in ("결함 등급", "관련 기능", "재현 평가셋 사례 ID", "발견 회차"):
        assert sum(name in heading for heading in headings) == 1, name
    assert set(re.findall(r"결함:[상중하]", text)) == LABELS
    for definition in GRADE_DEFINITIONS:
        assert definition in text, definition


def test_template_features_match_core_features_spec():
    spec = dict(FEATURE.findall(SPEC.read_text(encoding="utf-8")))
    assert set(spec) == {"F1", "F2", "F3"}
    text = TEMPLATE.read_text(encoding="utf-8")
    for feature, name in spec.items():
        assert f"- [ ] {feature} {name}" in text, feature


def test_template_case_id_example_exists_in_eval_set(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT))
    from evals.kpi_cases import corpus_v2

    ids = {case["id"] for case in corpus_v2()}
    examples = re.findall(r"예: `([A-Z]{3}-\d{2})`", TEMPLATE.read_text(encoding="utf-8"))
    assert examples
    assert set(examples) <= ids


def test_resolution_doc_counts_the_template_labels():
    part = section(DOC.read_text(encoding="utf-8"), SECTION)
    assert set(re.findall(r"결함:[상중하]", part)) == LABELS
    assert 'gh issue list --label "결함:$g" --state all --limit 500' in part
    assert "NOT_PLANNED" in part
    for definition in GRADE_DEFINITIONS:
        assert definition in part, definition
    assert "6주차 50% 이상, 7주차 80% 이상" in part
