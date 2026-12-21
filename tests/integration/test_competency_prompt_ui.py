"""#145 역량 화면 첫 질문의 역량명 뒤 목적격 조사('을'/'를') 계약 검증.

웹에는 별도 테스트 러너가 없어 web/src/main.tsx 소스 문자열·규칙과 실제 API 응답으로
셀프·하향 단계의 활성 역량 전체(Integrity 포함) 첫 질문 문구를 확인한다.
입력은 모두 이 파일에서 지은 가상 사례다.
"""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import STAGES, C, P

URL = "/api/review"
WEB = Path(__file__).resolve().parents[2] / "web" / "src"
MAIN_TSX = (WEB / "main.tsx").read_text(encoding="utf-8")

# 모두 가상 사례입니다.
FIRST_PERFORMANCE = {
    True: "피평가자가 직접 가상 종이공방 신청서 반려 사유를 분류해 누락 항목을 찾았습니다.",
    False: "제가 직접 가상 종이공방 신청서 반려 사유를 분류해 누락 항목을 찾았습니다.",
}
EXPECTED_PARTICLES = {
    "문제해결능력": "을",
    "전문성": "을",
    "커뮤니케이션": "을",
    "도전성": "을",
    "책임감": "을",
    "조직문화개선": "을",
    "Integrity": "를",
}


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace('{" "}', " "))


def block(source: str, start: str, end: str) -> str:
    head = source.index(start)
    return source[head : source.index(end, head)]


def app_source() -> str:
    return MAIN_TSX[MAIN_TSX.index("function App()") :]


def parse_overrides(source: str = MAIN_TSX) -> dict[str, str]:
    body = block(source, "const OBJECT_PARTICLE_OVERRIDES", "};")
    return dict(re.findall(r'(\w+)\s*:\s*"([을를])"', body))


def object_particle(word: str, overrides: dict[str, str]) -> str:
    """main.tsx objectParticle과 같은 규칙으로 '을'/'를'을 고른다."""
    trimmed = word.strip()
    if not trimmed:
        return "을"
    override = overrides.get(trimmed.lower())
    if override:
        return override
    code = ord(trimmed[-1])
    if 0xAC00 <= code <= 0xD7A3:
        return "을" if (code - 0xAC00) % 28 != 0 else "를"
    return "를" if re.search(r"[aeiouy]$", trimmed, re.IGNORECASE) else "을"


def question_branch() -> str:
    question = block(flat(app_source()), '<p className="questionText">', "</p>")
    return block(question, ": skill ?", ": downward")


def render_competency_question(skill_key: str, downward: bool) -> str:
    """main.tsx의 ': skill ?' 분기에서 조사를 붙인 첫 질문 문구를 만든다."""
    overrides = parse_overrides()
    branch = question_branch()
    expected_expr = (
        '(downward ? "피평가자가 " : "") + key + objectParticle(key) + '
        '" 보여 준 사례를 선택하거나 직접 입력해 주세요."'
    )
    assert expected_expr in branch, branch
    prefix = "피평가자가 " if downward else ""
    particle = object_particle(skill_key, overrides)
    return f"{prefix}{skill_key}{particle} 보여 준 사례를 선택하거나 직접 입력해 주세요."


def send(client: TestClient, key: str, op: str, text: str = "", source: str = "") -> dict:
    res = client.post(URL, json={"key": key, "op": op, "text": text, "source": source})
    assert res.status_code == 200, res.text
    return res.json()


def test_competency_first_question_uses_object_particle_helper():
    """#145 역량 첫 질문은 '을'을 고정으로 붙이지 않고 objectParticle(key)로 조사를 고른다."""
    assert '"을 보여 준 사례를 선택하거나 직접 입력해 주세요."' not in MAIN_TSX
    assert "const OBJECT_PARTICLE_OVERRIDES" in MAIN_TSX
    helper = flat(block(MAIN_TSX, "const objectParticle =", "export type StartMethod"))
    for token in (
        "const trimmed = word.trim();",
        'if (!trimmed) return "을";',
        "OBJECT_PARTICLE_OVERRIDES[trimmed.toLowerCase()]",
        "0xac00",
        "0xd7a3",
        '(code - 0xac00) % 28 !== 0 ? "을" : "를"',
        '/[aeiouy]$/i.test(trimmed) ? "를" : "을"',
    ):
        assert token in helper, token
    branch = question_branch()
    assert (
        '(downward ? "피평가자가 " : "") + key + objectParticle(key) + '
        '" 보여 준 사례를 선택하거나 직접 입력해 주세요."'
    ) in branch


def test_object_particle_handles_all_active_competencies_and_edge_cases():
    """#145 활성 역량 7개(Integrity 포함)와 받침 유무·영문·빈 문자열 경계 사례를 검증한다."""
    overrides = parse_overrides()
    assert overrides.get("integrity") == "를"
    assert set(C) == set(EXPECTED_PARTICLES)
    for skill, expected in EXPECTED_PARTICLES.items():
        assert object_particle(skill, overrides) == expected, skill
    # 받침 없는·있는 한글, 영문 대소문자·공백, 빈 문자열 경계
    cases = (
        ("배려", "를"),
        ("자기주도", "를"),
        ("협업", "을"),
        ("리더십", "을"),
        ("integrity", "를"),
        ("INTEGRITY", "를"),
        (" Integrity ", "를"),
        ("Agility", "를"),
        ("Leadership", "을"),
        ("", "을"),
        ("   ", "을"),
    )
    for word, expected in cases:
        assert object_particle(word, overrides) == expected, word


@pytest.mark.parametrize("stage", STAGES)
def test_competency_first_question_copy_for_self_and_downward_stages(stage):
    """#145 재현: 성과 확정 후 대화 기록이 없는 역량 진입 시 셀프·하향 모두 받침에 맞는 조사가 붙는다."""
    downward = stage != STAGES[0]
    with TestClient(app) as client:
        client.get(URL)
        if downward:
            send(client, P[0], "role", "직책자")
            send(client, P[0], "stage", stage)
        send(client, P[0], "chat", FIRST_PERFORMANCE[downward])
        data = send(client, P[0], "confirm")

    active_keys = list(data["criteria"]["active"])
    assert active_keys == C
    entries = data["review"]["entries"]
    prefix = "피평가자가 " if downward else ""

    for skill in active_keys:
        assert entries[skill]["turns"] == [] and entries[skill]["source"] == ""
        prompt = render_competency_question(skill, downward)
        expected = (
            f"{prefix}{skill}{EXPECTED_PARTICLES[skill]} "
            "보여 준 사례를 선택하거나 직접 입력해 주세요."
        )
        assert prompt == expected
        assert "Integrity을" not in prompt


def test_no_other_competency_key_hardcodes_korean_particle():
    """web/src/main.tsx에 역량명(key) 뒤 한국어 조사를 고정으로 붙인 곳이 남지 않는다."""
    particles = r"(?:을|를|이|가|은|는|과|와)"
    assert not re.search(rf'\bkey\s*\+\s*["\']{particles}', MAIN_TSX)
    assert not re.search(rf"\$\{{key\}}{particles}", MAIN_TSX)
    assert not re.search(rf"\{{key\}}{particles}", MAIN_TSX)
