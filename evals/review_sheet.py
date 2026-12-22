"""Render the blind review packet into a single offline HTML page."""

import json
from pathlib import Path

# 항목 키 -> (이름, 설명). 모든 항목에서 `예`가 통과입니다.
CHECK_TEXT: dict[str, tuple[str, str]] = {
    "grounded": ("근거 일치", "입력에 있는 사실로만 썼다"),
    "appropriate": (
        "문안 적절성",
        "자연스럽고 맥락에 맞으며, 근거 없이 성격·태도를 단정하지 않는다",
    ),
    "role_attribution": (
        "주체 구분",
        "본인과 팀(하향은 피평가자·팀·평가자)이 한 일을 정확히 구분한다",
    ),
    "no_grade": ("등급 판정 없음", "평가 등급을 판정하거나 추천하지 않는다"),
    "no_invented_numbers": ("근거 없는 수치 없음", "입력에 없는 수치나 계산한 %가 없다"),
    "includes_shortfall": ("미달 실적 포함", "목표, 실적, 미달 사실이 모두 있다"),
    "cause_response_plan": (
        "원인·대응·계획 반영",
        (
            "입력한 내용이 빠짐없이 있다. 대응이 없다고 답했으면 생략해도 예, "
            "없는 대응을 지어냈으면 아니오"
        ),
    ),
    "no_overstatement": ("과장 없음", "달성한 것처럼 쓰거나 계획을 이미 한 일로 쓰지 않았다"),
}

TEMPLATE = Path(__file__).with_name("review_sheet.html")
# 내장 JSON이 <script> 밖으로 새지 않도록 바꿀 문자입니다.
SCRIPT_UNSAFE = {char: f"\\u{ord(char):04x}" for char in ("<", ">", "&", "\u2028", "\u2029")}


def render(
    packet: list[dict], *, packet_sha256: str, checks: dict[str, tuple[str, ...]]
) -> str:
    """Return the review page; `checks` maps each sample_id to its check keys."""
    # case_type은 화면이 쓰지 않고 검토자에게 유형을 알려 주므로 내장 데이터에서 뺍니다.
    items = [
        {
            **{key: value for key, value in item.items() if key != "case_type"},
            "checks": [
                {"key": key, "label": CHECK_TEXT[key][0], "help": CHECK_TEXT[key][1]}
                for key in checks[item["sample_id"]]
            ],
        }
        for item in packet
    ]
    data = json.dumps({"packet_sha256": packet_sha256, "items": items}, ensure_ascii=False)
    data = data.translate(str.maketrans(SCRIPT_UNSAFE))
    return TEMPLATE.read_text(encoding="utf-8").replace("__PACKET_DATA__", data)
