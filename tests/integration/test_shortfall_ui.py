"""목표 미달성 작성 가이드 UI(#48) 계약 검증.

웹에는 별도 테스트 러너가 없어 소스 문자열·정규식과 실제 API 응답으로 계약을 확인한다.
"""

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from review_chatbot.ai.prompts import SHORTFALL_CHIPS
from review_chatbot.api import app
from review_chatbot.domain.models import P

URL = "/api/review"
WEB = Path(__file__).resolve().parents[2] / "web" / "src"
API_TS = (WEB / "api.ts").read_text(encoding="utf-8")
MAIN_TSX = (WEB / "main.tsx").read_text(encoding="utf-8")
STYLE_CSS = (WEB / "style.css").read_text(encoding="utf-8")


def send(client, key, op, text="", source=""):
    response = client.post(
        URL, json={"key": key, "op": op, "text": text, "source": source}
    )
    assert response.status_code == 200, response.text
    return response.json()


def block(source: str, start: str, end: str) -> str:
    """start 이후 첫 end까지의 소스 구간을 반환한다."""
    head = source.index(start)
    return source[head : source.index(end, head)]


def test_web_api_types_and_preview_include_achievement_rates():
    rate = block(API_TS, "export type AchievementRate", "};")
    for field in (
        "goal: number",
        "actual: number",
        "unit: string",
        "rate: number",
        "shortfall: boolean",
        'direction?: "이상" | "초과" | "이하" | "미만"',
    ):
        assert field in rate
    assert "achievement_rates: Record<string, AchievementRate | null>" in API_TS
    experience = block(API_TS, "export type Experience", "};")
    for field in (
        "goal",
        "actual",
        "unit",
        "cause",
        "response",
        "empty_response",
        "plan",
    ):
        assert re.search(rf"\b{field}\??:", experience), field

    preview = json.loads((WEB / "preview.json").read_text(encoding="utf-8"))
    initial = TestClient(app).get(URL).json()
    assert preview["achievement_rates"] == initial["achievement_rates"]
    assert preview["examples"] == {}


def test_web_shortfall_guide_uses_server_rate_and_excludes_rate_from_draft():
    for phrase in (
        "목표 대비 실적",
        "입력한 수치로 계산",
        "data.achievement_rates",
        "미달 원인",
        "대응 노력",
        "개선 계획",
        "미달성 작성 체크리스트",
        "미달성 작성 요령",
        "AI가 지키는 원칙",
        "숨기거나",
        "부풀리지",
    ):
        assert phrase in MAIN_TSX, phrase
    # 달성률은 서버 값만 표시하고 화면에서 actual / goal로 다시 계산하지 않는다.
    assert not re.search(r"actual\s*/\s*(?:\w+\.)?goal", MAIN_TSX)

    # 생성 문안과 복사본 구성 함수는 달성률을 참조하지 않는다.
    review_text = block(MAIN_TSX, "function ReviewText", "function StartScreen")
    assert "achievement_rates" not in review_text
    assert "rateInfo" not in review_text
    assert ".rate" not in review_text

    for selector in (
        ".achievementCard",
        ".achievementBar",
        ".shortfallSteps",
        ".shortfallChecklist",
        ".shortfallGuide",
        ".shortfallPrinciples",
    ):
        assert selector in STYLE_CSS, selector


def test_web_hides_the_rate_of_a_lower_is_better_goal():
    """낮을수록 좋은 목표는 달성률 칸과 막대를 빼고 '2시간 이하 → 2.5시간'으로 씁니다(#305)."""
    card = block(MAIN_TSX, "function AchievementCard", "function ShortfallStepper")
    assert 'const limit = rateInfo.direction === "이하" || rateInfo.direction === "미만"' in card
    # 달성률 칸, 그리고 막대와 안내문입니다.
    # 계산하지 않으므로 '입력한 수치로 계산' 배지도 뺍니다.
    assert card.count("{!limit && ") == 3
    assert card.index("{!limit && ") < card.index("calcBadge") < card.index("metricRate")
    assert card.rindex("{!limit && (") < card.index("achievementBar") < card.index("achievementNote")
    assert "formatGoal(rateInfo)" in card
    # 달성률 칸이 빠져도 남은 칸이 너비를 나눠 가집니다.
    assert "grid-auto-flow: column" in block(STYLE_CSS, ".achievementMetrics {", "}")
    fact = block(MAIN_TSX, "function classifyGoalActual", "function classifyFacts")
    # goal 칸에 단위까지 적힌 목표('3영업일')에 단위를 또 붙이지 않게 서버가 읽은 수치를 씁니다.
    assert "목표 ${formatGoal(rateInfo)} · 실적 ${formatQuantity(rateInfo.actual, rateInfo.unit)}" in fact
    aside = block(MAIN_TSX, "function ShortfallAside", "const OFF_GOAL")
    assert "`${formatGoal(rateInfo)} → ${formatQuantity(rateInfo.actual, rateInfo.unit)}`" in aside

    client = TestClient(app)
    client.get(URL)
    res = send(client, P[0], "import", "월 마감 처리: 목표 2시간 이하, 실적 2.5시간. 제가 점검표를 만들었습니다.")
    assert res["achievement_rates"][P[0]] == {
        "goal": 2.0,
        "actual": 2.5,
        "unit": "시간",
        "rate": 125.0,
        "shortfall": True,
        "direction": "이하",
    }


def test_web_shortfall_chips_match_backend_prompts():
    chips = block(MAIN_TSX, "const answerChips", "function ConfirmedEvidenceBox")
    for gap, expected in SHORTFALL_CHIPS.items():
        body = block(chips, f"    {gap}: [", "    ],")
        texts = re.findall(r'text:\s*"([^"]+)"', body)
        assert tuple(texts) == expected, gap
    assert "따로 시도한 일은 없어요." in SHORTFALL_CHIPS["대응"]


def test_shortfall_ui_api_roundtrip_with_chips_and_achievement_rates():
    client = TestClient(app)
    client.get(URL)

    def experience(res):
        entry = res["review"]["entries"][P[0]]
        return entry, res["review"]["experiences"][entry["source"]]

    res = send(
        client,
        P[0],
        "chat",
        "가상 하늘빛 우체국 안내 설명회 모집 목표 40명 → 실제 28명",
    )
    entry, exp = experience(res)
    assert res["achievement_rates"][P[0]] == {
        "goal": 40.0,
        "actual": 28.0,
        "unit": "명",
        "rate": 70.0,
        "shortfall": True,
    }
    assert res["remaining_questions"][P[0]] == 3
    assert exp["asked"] == ["원인"]

    res = send(client, P[0], "chat", SHORTFALL_CHIPS["원인"][0])
    entry, exp = experience(res)
    assert exp["cause"] == SHORTFALL_CHIPS["원인"][0]
    assert exp["asked"] == ["원인", "대응"]
    assert res["remaining_questions"][P[0]] == 2

    res = send(client, P[0], "chat", SHORTFALL_CHIPS["대응"][2])
    entry, exp = experience(res)
    assert exp["empty_response"] is True
    assert exp["response"] == ""
    assert exp["asked"] == ["원인", "대응", "계획"]
    assert res["remaining_questions"][P[0]] == 1

    res = send(client, P[0], "chat", SHORTFALL_CHIPS["계획"][0])
    entry, exp = experience(res)
    assert entry["turns"][-1]["action"] == "DRAFT"
    assert res["remaining_questions"][P[0]] == 0
    assert res["achievement_rates"][P[0]]["rate"] == 70.0
    for text in (entry["title"], entry["achievement"], entry["body"]):
        assert "%" not in text
        assert "따로 시도한" not in text

    res = send(client, P[0], "chat", "실적을 45명으로 정정합니다.")
    assert res["achievement_rates"][P[0]] == {
        "goal": 40.0,
        "actual": 45.0,
        "unit": "명",
        "rate": 112.5,
        "shortfall": False,
    }


def test_web_shortfall_ui_preserves_start_screen_and_shortfall_guard():
    for name in ("function StartScreen", "function PasteScreen"):
        assert name in MAIN_TSX
    assert 'mode === "paste"' in MAIN_TSX or "pasting" in MAIN_TSX
    # 미달 UI는 서버의 shortfall 불리언으로만 표시한다(rate < 100 같은 재판정 금지).
    assert "const isShortfall = Boolean(rateInfo?.shortfall)" in MAIN_TSX
    assert not re.search(r"rate\s*<\s*100", MAIN_TSX)
    for component in ("<AchievementCard", "<ShortfallStepper", "<ShortfallAside"):
        at = MAIN_TSX.index(component)
        assert "{isShortfall && rateInfo && (" in MAIN_TSX[max(0, at - 300) : at]
