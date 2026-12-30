import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, NotRequired, TypedDict

from ..domain.enums import Direction, GoalKind, Outcome
from .grounding import UNIT_PATTERN

SHORTFALL_GAPS = ("원인", "대응", "계획")
# 얼마나 바꿀지를 적은 목표값 뒤에 붙이는 말입니다('20% 이상 줄이기').
CHANGE_WORDS: dict[GoalKind, str] = {"도달할 값": "", "줄인 양": " 줄이기", "늘린 양": " 늘리기"}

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


def _values(goal: str, actual: str, unit: str, direction: str) -> tuple[float, float, str] | None:
    if not goal or not actual:
        return None
    g = parse_quantity(goal)
    a = parse_quantity(actual)
    if g is None or a is None:
        return None
    goal_num, goal_unit = g
    actual_num, actual_unit = a
    # 목표 0은 방향을 적었을 때만 견줍니다('누락 0건 이하').
    if goal_num < 0 or actual_num < 0 or (goal_num == 0 and not direction):
        return None
    units = {u for u in (goal_unit, actual_unit, _normalize_unit(unit)) if u}
    if len(units) > 1:
        return None
    return goal_num, actual_num, next(iter(units), "")


def _direction(x) -> str:
    # 메모를 나눈 SplitCase에는 방향 칸이 없습니다.
    return getattr(x, "direction", "")


def shortfall_values(x) -> tuple[float, float, str] | None:
    # 사용자가 확인하지 않은 목표나 실적으로는 판정하지 않습니다(#306). SplitCase에는 이 칸이 없습니다.
    if getattr(x, "goal_guessed", False) or getattr(x, "actual_guessed", False):
        return None
    return _values(x.goal, x.actual, x.unit, _direction(x))


def reaches(goal: float | Decimal, actual: float | Decimal, direction: str) -> bool:
    """실적이 목표를 이뤘는지 봅니다. 방향이 비어 있으면 높을수록 좋은 목표입니다."""
    if direction == "이하":
        return actual <= goal
    if direction == "미만":
        return actual < goal
    if direction == "초과":
        return actual > goal
    return actual >= goal


def compare(goal: str, actual: str, unit: str, direction: str = "") -> Outcome:
    """단위가 다르거나 수치가 아니면 판정하지 않습니다."""
    return _judge(_values(goal, actual, unit, direction), direction)


def _judge(values: tuple[float, float, str] | None, direction: str) -> Outcome:
    if values is None:
        return ""
    return "이룸" if reaches(values[0], values[1], direction) else "미달"


def outcome(x) -> Outcome:
    return _judge(shortfall_values(x), _direction(x))


def is_shortfall(x) -> bool:
    return outcome(x) == "미달"


Limit = Literal["이하", "미만", ""]
LIMITS = ("이하", "미만")
_LIMIT = re.compile(r"\s*([가-힣]{1,3}?)?\s*(이하|이내|미만)")
# '2시간 이하 목표', '2시간 이내를 목표로'처럼 뒤에 적기도 합니다.
_LIMIT_THEN_GOAL = re.compile(_LIMIT.pattern + r"[을를]?\s*목표")


def read_limit(rest: str, unit: str) -> tuple[str, Limit]:
    """수치 바로 뒤의 글이 낮을수록 좋은 목표라는 말로 시작하면 (단위, 방향)입니다.

    unit을 못 읽었으면 '3영업일 이내'처럼 목록에 없는 짧은 단위도 읽습니다."""
    match = _LIMIT.match(rest)
    if not match or (unit and match[1]):
        return unit, ""
    return unit or match[1] or "", "미만" if match[2] == "미만" else "이하"


# '3입니다', '3으로'의 끝말은 단위가 아닙니다. '3로트'의 '로'처럼 뒤에 글자가 이어지면 단위입니다.
_ENDING = r"(?:(?:입니|이에|이었|였|이고|이며)[가-힣]*|이|으?로|에|을|를|만에)(?![가-힣])"
_WRITTEN_UNIT = re.compile(rf"\s*(?!{_ENDING})([가-힣A-Za-z]+?)(?={_ENDING}|[^가-힣A-Za-z]|$)")


def read_unit(rest: str) -> str:
    """수치 바로 뒤에 적은, 목록에 없는 단위입니다('10영업일', '8천만원'). 없으면 ''입니다.

    '3 달성'처럼 단위가 아닌 말도 읽지만, 모르는 말이면 견주지 않는 편이 맞습니다(#305)."""
    match = _WRITTEN_UNIT.match(rest)
    return match[1] if match else ""


# ai_grounding._GOAL처럼 '목표' 바로 뒤의 수치만 목표로 봅니다. '목표 대비 2시간'은 목표가 아닙니다.
_GOAL_HEAD = r"목표(?:(?!대비|실적|실제|보다|중)[^\d.\n]){0,8}"
_FIXED = r"(?:(?:으로|로)\s*(?:정정|수정|변경|바꿔|고쳐)|(?:이|가)?\s*맞)"
_Word = Literal["이하", "미만", "이상", "정정", ""]
# '2시간 이상 걸림'은 목표를 고친 말이 아닙니다.
_TURNED_BACK = re.compile(rf"\s*(?:이상|초과)\s*(?:{_FIXED}|입니다|이에요)")


def _goal_words(text: str, goal: str, unit: str, corrected: bool = False) -> list[_Word]:
    """목표 수치를 적은 자리마다 뒤에 붙은 말입니다: 이하, 미만, 이상, 정정(수치만 고침), ''.

    corrected면 '3시간이 맞습니다'처럼 '목표'라는 말 없이 고친 수치도 봅니다."""
    parsed = parse_quantity(goal)
    if parsed is None:
        return []
    text = _normalize_unit(text)
    name = parsed[1] or _normalize_unit(unit)
    units = r"\s*".join(map(re.escape, name.replace(" ", ""))) if name else UNIT_PATTERN
    words: list[_Word] = []
    for m in re.finditer(
        rf"({_GOAL_HEAD})?(아니(?:라|고)\s*)?(?<![\d.,])(\d[\d,]*(?:\.\d+)?)\s*({units})?", text
    ):
        if float(m[3].replace(",", "")) != parsed[0]:
            continue
        rest = text[m.end() :]
        known = m[4] or name
        limit = read_limit(rest, known)[1]
        unlisted = "" if known else "[가-힣]{0,3}?"
        fixed = m[2] or re.match(
            rf"\s*{unlisted}\s*(?:이하|이내|미만|이상|초과)?\s*{_FIXED}", rest
        )
        is_goal = m[1] or (limit and _LIMIT_THEN_GOAL.match(rest))
        if not (is_goal or (corrected and fixed)):
            continue
        if limit:
            words.append(limit)
        elif _TURNED_BACK.match(rest):
            words.append("이상")
        else:
            words.append("정정" if fixed else "")
    return words


def _last_direction(words: list[_Word]) -> Limit | None:
    """마지막에 적은 방향입니다. '이상'이면 ''이고, 방향을 적지 않았으면 None입니다."""
    for word in reversed(words):
        if word == "이하" or word == "미만":
            return word
        if word == "이상":
            return ""
    return None


def read_direction(text: str, goal: str, unit: str) -> Limit:
    """목표 수치 바로 뒤에 적은 말만 읽습니다. 고쳐 적었으면 나중에 적은 말을 씁니다(#305)."""
    return _last_direction(_goal_words(text, goal, unit)) or ""


def updated_direction(before, x, answer: str, earlier: str = "") -> Direction | Literal[""]:
    """목표 칸을 새로 채운 업무의 방향입니다.

    같은 목표면 이번 답(answer)이 방향을 고칠 때만 바뀝니다. 목표가 바뀌었으면 이번 답, 앞의 글(earlier)
    순서로 새 수치를 적은 자리의 말을 따르고, 수치만 고쳐 말한 답일 때만 앞의 방향을 남깁니다."""
    old, new = parse_quantity(before.goal), parse_quantity(x.goal)
    same_unit = not (before.unit and x.unit) or before.unit == x.unit
    kept: Direction | Literal[""] = before.direction if same_unit else ""
    same_goal = bool(old and new and old[0] == new[0] and same_unit)
    # 앞에 목표가 없었으면 '조를 40명 이하로 수정했습니다'는 목표를 고친 말이 아닙니다.
    words = _goal_words(answer, x.goal, x.unit, corrected=bool(old) and not same_goal)
    if not (words or same_goal):
        words = _goal_words(earlier, x.goal, x.unit)
    direction = _last_direction(words)
    if direction is not None:
        return direction
    return kept if same_goal or (words and set(words) == {"정정"}) else ""


class AchievementRate(TypedDict):
    goal: float
    actual: float
    unit: str
    rate: float
    shortfall: bool
    direction: NotRequired[str]  # 방향을 읽은 목표에만 있습니다.


def achievement_rate(x) -> AchievementRate | None:
    parsed = shortfall_values(x)
    if parsed is None:
        return None
    goal_num, actual_num, unit = parsed
    raw = Decimal(str(actual_num)) / Decimal(str(goal_num)) * 100 if goal_num else Decimal(0)
    rate = float(raw.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    result: AchievementRate = {
        "goal": goal_num,
        "actual": actual_num,
        "unit": unit,
        "rate": rate,
        "shortfall": is_shortfall(x),
    }
    if direction := _direction(x):
        result["direction"] = direction
    return result


def knows_work(x) -> bool:
    """무슨 업무인지 아는지 봅니다. 목표 카드는 목표가 업무입니다(#306)."""
    return bool(x.goal_id or x.situation or x.action or x.duties)


def knows_result(x) -> bool:
    """결과를 적었는지 봅니다. 목표 카드는 목표와 견줄 실적도 결과입니다(#306)."""
    return bool(x.result or (x.goal_id and x.goal and x.actual))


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
    if not knows_work(x):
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
    if not shortfall and not knows_result(x):
        return "결과"
