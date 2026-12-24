"""등록한 가상 사례 70개의 구성과 내용입니다(#233). 글이 좋은지는 사람이 검수합니다."""

import ast
import json
import re
from collections import Counter
from pathlib import Path

import pytest

from review_chatbot.domain.models import C
from review_chatbot.policies.safety import goal_claim, guard, trait_claim
from review_chatbot.rag.cases import load_cases

ROOT = Path(__file__).resolve().parents[1]
CASES = load_cases()
MIN_SENTENCE = 12


def plain(text):
    return re.sub(r"[\W_]", "", text)


def sentences(text):
    parts = (plain(s) for s in re.split(r"(?<=[.!?])\s+|\n", text))
    return {s for s in parts if len(s) >= MIN_SENTENCE}


def eval_material():
    """평가 문항의 문장과 배경 이름입니다. 파일은 읽기만 합니다."""
    tree = ast.parse((ROOT / "evals/kpi_cases.py").read_text(encoding="utf-8"))
    texts = [
        n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    for file in (ROOT / "evals/datasets").glob("*.jsonl"):
        texts += [json.loads(line)["input"] for line in file.read_text(encoding="utf-8").splitlines()]
    worlds = [
        name
        for n in tree.body
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ("_WORLDS", "_HELD_WORLDS")
        for name in ast.literal_eval(n.value)
    ]
    return set().union(*map(sentences, texts)), {plain(w) for w in worlds}


def mixed(content, material):
    lines, worlds = material
    text = plain(content)
    return any(w in text for w in worlds) or any(
        mine in line or line in mine for mine in sentences(content) for line in lines
    )


def test_every_competency_has_the_same_mix():
    counts = Counter((c.competency, c.role, c.stage) for c in CASES)
    expected = {}
    for skill in C:
        expected[skill, "팀원", "셀프 평가"] = 4
        expected[skill, "직책자", "셀프 평가"] = 2
        expected[skill, "직책자", "하향 1차"] = 4
    assert counts == expected and len(CASES) == 70


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_case_follows_the_writing_rules(case):
    text = case.content
    assert 80 <= len(text) <= 160
    assert 2 <= len(re.findall(r"[.!?](?=\s|$)", text)) <= 3
    assert not re.search(r"\d|%", text)
    assert guard(text) is None
    assert not goal_claim(text, "") and not trait_claim(text)
    if case.stage == "하향 1차":
        assert not re.search(r"(?:^|\s)(?:저는|제가|제)\s", text)


def test_eval_questions_are_not_mixed_in():
    material = eval_material()
    lines, worlds = material
    assert len(lines) > 100 and len(worlds) == 16
    assert [c.id for c in CASES if mixed(c.content, material)] == []


@pytest.mark.parametrize(
    "content",
    [
        "물방울 우체국에서 안내문을 고쳤습니다.",
        "유리새 기록소에서 안내문을 고쳤습니다.",
        "공방 일을 도왔습니다. 제가 증빙 목록을 직접 대조했습니다.",
        "정산 오류가 자꾸 나서 제가 원인별로 표를 만들었습니다.",
    ],
    ids=["배경 이름", "따로 둔 배경 이름", "KPI 문항", "평가 데이터"],
)
def test_mixed_eval_question_is_found(content):
    assert mixed(content, eval_material())
