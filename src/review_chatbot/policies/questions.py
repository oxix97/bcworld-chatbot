import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from typing import TypedDict

SHORTFALL_GAPS = ("원인", "대응", "계획")

MULTIPLE_TASKS_MESSAGE = (
    "서로 다른 업무가 함께 있습니다. 먼저 작성할 업무 하나를 남겨 보내세요. "
    "여러 업무는 시작 화면의 ‘기존 실적 자료로 시작하기’에서 한 번에 정리할 수 있습니다."
)

_QUANTITY = re.compile(
    r"^\s*([+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*(%p|[가-힣A-Za-z%]*)\s*$"
)

# 둘째 문장부터 "또 다른 업무로/로는/도", "다른 업무로는", "다른 업무로 제가/피평가자가"로 시작할 때만
# 여러 업무로 봅니다(별도·별개, 일·과제 포함). 한 업무의 원인 설명을 거절하지 않도록 좁혔습니다(#187).
_OTHER_TASK_RE = re.compile(
    r"(?<=[.!?\n])\s*(?:[-*•]\s*|\d+[.)]\s*)?(?:(?:그리고|또한|아울러)\s*,?\s*)?"
    r"(?:또\s*다른\s*(?:업무|일|과제)(?:로는|로|도)\s"
    r"|(?:또\s*)?(?:다른|별도(?:의)?|별개(?:의)?)\s*(?:업무|일|과제)"
    r"(?:로는\s|로\s+(?:제가|저는|피평가자가|피평가자는)\s))"
)


def has_multiple_tasks(text: str) -> bool:
    return _OTHER_TASK_RE.search(text) is not None


def _normalize_unit(unit: str) -> str:
    return unicodedata.normalize("NFKC", unit).strip().replace("퍼센트", "%")


def parse_quantity(value: str) -> tuple[float, str] | None:
    normalized = unicodedata.normalize("NFKC", value).replace("−", "-")
    match = _QUANTITY.fullmatch(normalized)
    if not match:
        return None
    return float(match[1].replace(",", "")), _normalize_unit(match[2])


def shortfall_values(x) -> tuple[float, float, str] | None:
    if not x.goal or not x.actual:
        return None
    g = parse_quantity(x.goal)
    a = parse_quantity(x.actual)
    if g is None or a is None:
        return None
    goal_num, goal_unit = g
    actual_num, actual_unit = a
    if goal_num <= 0 or actual_num < 0:
        return None
    units = {u for u in (goal_unit, actual_unit, _normalize_unit(x.unit)) if u}
    if len(units) > 1:
        return None
    return goal_num, actual_num, next(iter(units), "")


def is_shortfall(x) -> bool:
    parsed = shortfall_values(x)
    return parsed is not None and parsed[1] < parsed[0]


class AchievementRate(TypedDict):
    goal: float
    actual: float
    unit: str
    rate: float
    shortfall: bool


def achievement_rate(x) -> AchievementRate | None:
    parsed = shortfall_values(x)
    if parsed is None:
        return None
    goal_num, actual_num, unit = parsed
    raw = (Decimal(str(actual_num)) / Decimal(str(goal_num))) * Decimal(100)
    rate = float(raw.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    return {
        "goal": goal_num,
        "actual": actual_num,
        "unit": unit,
        "rate": rate,
        "shortfall": actual_num < goal_num,
    }


def missing(x, skill, recs):
    shortfall = is_shortfall(x)
    if shortfall:
        if not x.cause:
            return "원인"
        if not x.response and not x.empty_response:
            return "대응"
        if not x.plan:
            return "계획"
        if not skill:
            return None
    if not (x.situation or x.action or x.duties):
        return "업무"
    if not x.action:
        return "행동"
    if skill and skill not in recs:
        return skill
    personal = x.action.rsplit("저는 ", 1)[-1]
    if (
        skill == "문제해결능력"
        and "분류" in personal
        and not re.search(
            "분석|제안|파악|조치|개선안|발견|확인|공유|전달|만들|제작|배포", personal
        )
    ):
        return skill
    if skill == "전문성" and re.fullmatch(
        r"(?:제가 |저는 )?(?:업무|전표|자료|증빙)(?:를|을)?\s*(?:검토|대조|확인)(?:했습니다|했어요|함)[.]?",
        personal,
    ):
        return skill
    if not shortfall and not x.result:
        return "결과"
