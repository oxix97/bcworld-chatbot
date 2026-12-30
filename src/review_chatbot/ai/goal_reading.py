"""목표 글을 기준값, 목표값, 방향으로 읽고 복사한 글을 그대로 되읽습니다(#306). AI를 부르지 않습니다.

AI가 읽은 값은 읽은 표현을 앱의 규칙으로도 읽어 견줍니다. 앱이 확인하지 못한 값은 버리지 않고 사용자에게 묻습니다.
새 표현을 만나면 읽는 규칙을 늘리지 않고 tests/unit/test_goal_phrasings.py에 더합니다."""

import re
from decimal import Decimal
from itertools import pairwise
from typing import Literal, NamedTuple, get_args

from ..domain.enums import Direction, GoalKind
from ..domain.models import GOAL_NAME_MAX, GOAL_TEXT_MAX, Goal
from ..policies.ai_grounding import (
    _BASELINE,
    _DOWN,
    _GOAL,
    _UP,
    Quantity,
    _goals,
    _plain,
    quantities,
)
from ..policies.grounding import normalized, token
from ..policies.questions import CHANGE_WORDS, read_limit, read_unit
from .schemas import ActualValue, GoalDraft

# 글머리표, 번호, 표의 번호 칸, '목표:'입니다. '매출 목표:'처럼 뜻이 있는 이름표는 남깁니다.
_MARKS_RE = re.compile(
    r"(?:\s*(?:[-–*•·●▪○■□](?!\d)|\(?\d{1,2}(?:\)|\.(?!\d)|\t)|[①-⑳]"
    r"|\[?(?:성과\s*)?목표(?:\s?\d{1,2}\s*(?:[):\]]|\.(?!\d))|\s*[:\]])\s*:?))*"
)
_DUE_RE = re.compile(
    r"((?:(?:\d{4}년|올해|내년)\s*)?(?:\d{1,2}월(?:\s*\d{1,2}일)?|[1-4]\s?분기|[상하]반기|연말)(?:\s*[초말])?)"
    r"\s*(?:까지|이내|안에|내에)"
)
_LESS = r"줄[이여인일임]|단축|절감|감소|감축|축소|낮[추춰춘출춤]"
_MORE = r"높[이여인일임]|늘[리려린릴림]|올[리려린릴림]|증가|증대|향상|확대|상승"
# '20% 절감', '20% 이상 절감'처럼 수치 바로 뒤에 적은 말만 봅니다. '20%로 절감'은 도달할 값입니다.
_CHANGE_AMOUNT_RE = re.compile(rf"\s*(?:이상|초과)?[을를]?\s*(?:({_LESS})|{_MORE})")
_LOWER_IS_BETTER_RE = re.compile(rf"{_LESS}|이내|누락|오류|지연|사고|불량")
_REACHED_VALUE_RE = re.compile(r"\s*(?:이하|이내|미만|(?:이상|초과)?\s*(?:으로|로|까지))")

# 단위에는 'm2'처럼 글자 뒤에 붙은 숫자만 있을 수 있습니다.
_NUMBER_UNIT_RE = re.compile(r"([\d,.]+)((?:\D|(?<=[A-Za-z])\d)*)")
# '초과 근무', '이상 징후'는 방향 말이 아닙니다.
_DIRECTION_WORD_RE = re.compile(
    r"이상(?!\s?(?:징후|현상|유무|여부|없))|초과(?!\s?근[무로])|이하|이내|미만"
)

# 같은 마디에서 방향을 뒤집는 말입니다('2시간 초과하지 않기'). 뜻은 풀지 않고 확인받습니다.
_TURNED_RE = re.compile(r"[^.,()\n]*?(?:않|못|없애|말(?:기|\s*것)|금지|방지)")

# 앱이 수의 일부만 읽은 자리를 찾습니다. 뜻은 읽지 않고, 못 읽은 것으로 봅니다.
_NUMERAL = "[영공일이삼사오육칠팔구십백천만억조]"
_TIME = "(?:시간|분|초|일|주|개월|달|년)"
_HALF_AFTER_RE = re.compile(r"\s*반(?![품장영복려응기납송환드대입])")
_NUMERAL_AFTER_RE = re.compile(rf"\s*(?:{_NUMERAL}?[십백천만억조]|여(?=\s?[건명개시일회]))")
_NUMERAL_BEFORE_RE = re.compile(
    rf"(?<![가-힣])(?:{_NUMERAL}*[십백천만억조]|열|스물|서른|마흔|쉰|예순|일흔|여든|아흔)\s*$"
)
_TIME_AFTER_RE = re.compile(rf"\s*(?:\d[\d,.]*|{_NUMERAL}+)\s*{_TIME}")
_TIME_BEFORE_RE = re.compile(rf"(?:\d|(?<![가-힣])(?:한|{_NUMERAL}+))\s*{_TIME}\s*$")
# '2천 5백만'은 2천만이 아니라 2천으로 읽힙니다.
_SPLIT_SCALE_RE = re.compile(r"[십백천]\s*\d.*[만억조]")

_DIRECTIONS: dict[str, Direction] = {name: name for name in get_args(Direction)}
_KINDS: dict[str, GoalKind] = {name: name for name in get_args(GoalKind)}
COPY_HEAD = "[성과 목표]"
ASK_CELL = "확인 필요"
_COPIED_TARGET_RE = re.compile(rf"(.+) ({'|'.join(_DIRECTIONS)})( 줄이기| 늘리기)?")


def goal_lines(text: str) -> list[str]:
    """목표를 한 줄씩 나눕니다. 글자가 없는 줄과 이름표만 적은 줄은 뺍니다."""
    lines = [" ".join(_MARKS_RE.sub("", line, count=1).split()) for line in text.splitlines()]
    lines = [line for line in lines if re.search(r"\w", line)]
    if any(len(line) > GOAL_TEXT_MAX for line in lines):
        raise ValueError(f"목표는 한 줄에 {GOAL_TEXT_MAX}자까지 적을 수 있습니다.")
    return lines


def _undated(text: str) -> list[Quantity]:
    """기한에 든 수를 뺀 수치입니다."""
    due = _DUE_RE.search(text)
    return [q for q in quantities(text) if not (due and due.start() <= q.start < due.end())]


def _is_whole(q: Quantity, text: str) -> bool:
    """앱이 표현을 끝까지 읽었는지 봅니다. '두 시간 반', '1시간 30분', '1억 이천만원'은 일부만 읽습니다."""
    before, after = text[: q.start], text[q.end :]
    is_time = re.fullmatch(_TIME, q.unit)
    return not (
        _HALF_AFTER_RE.match(after)
        or _NUMERAL_BEFORE_RE.search(before)
        or (not q.unit and _NUMERAL_AFTER_RE.match(after))
        or (is_time and (_TIME_AFTER_RE.match(after) or _TIME_BEFORE_RE.search(before)))
        or _SPLIT_SCALE_RE.search(text[q.start : q.end])
    )


def _as_written(q: Quantity, text: str) -> tuple[str, str]:
    """적은 그대로의 수와 단위입니다. '1억 2천만원'처럼 둘로 나눌 수 없으면 풀어 쓴 수입니다."""
    if match := _NUMBER_UNIT_RE.fullmatch(text[q.start : q.end]):
        return match[1], "".join(match[2].split())
    return f"{q.value.normalize():,f}", q.unit


def read_cell(value: str, unit: str) -> tuple[str, str] | None:
    """칸 전체를 수 하나로 읽은 (수, 단위)입니다. '2시간'은 나누고, '두 시간 반'이나 '약 2'는 읽지 않습니다."""
    text = _plain(value).strip()
    unit = unit.strip()
    found = quantities(text)
    if len(found) != 1 or (found[0].start, found[0].end) != (0, len(text)) or unit[:1].isdigit():
        return None
    if not _is_whole(found[0], text):
        return None
    number, own = _as_written(found[0], text)
    if not own or not unit:
        return number, own or unit
    if own[-1] in "십백천만억조":
        # '30억'과 '원'은 '30억원'입니다.
        return number, unit if unit.startswith(own) else own + unit
    return (number, unit) if _amount(number, own) == _amount(number, unit) else None


def _amount(number: str, unit: str) -> tuple[Decimal, str]:
    q = quantities(number + unit)[0]
    return q.value, q.unit


def _places(quote: str, text: str) -> list[tuple[int, int]]:
    """AI가 옮긴 표현이 원문에 있는 자리입니다. 띄어쓰기는 보지 않고, 자리는 _plain으로 읽은 글의 것입니다."""
    raw = normalized(text)
    letters = "".join(normalized(quote).split())
    if not letters:
        return []
    end = len(_plain(raw))
    return [
        (len(_plain(raw[: m.start()])), end - len(_plain(raw[m.end() :])))
        for m in re.finditer(r"\s*".join(map(re.escape, letters)), raw)
    ]


def _read_at(place: tuple[int, int], text: str) -> Quantity | None:
    """그 자리에서 앱이 끝까지 읽은 수치 하나입니다. 일부만 읽었거나 여럿이면 없습니다."""
    found = [q for q in _undated(text) if q.start < place[1] and place[0] < q.end]
    return found[0] if len(found) == 1 and _is_whole(found[0], text) else None


def _is_same(q: Quantity, cell: tuple[str, str], text: str) -> bool:
    """앱이 읽은 수치가 AI의 답과 같은지 봅니다."""
    number, unit = cell
    value, known_unit = _amount(number, unit)
    if q.value != value:
        return False
    if not unit:
        # AI가 단위를 빠뜨렸으면 원문의 단위를 씁니다. 앱이 모르는 단위가 붙어 있으면 다르게 읽은 것입니다.
        after = text[q.end :]
        return bool(q.unit) or not (after[:1].isalpha() and read_unit(after))
    if q.unit:
        return q.unit == known_unit
    # 앱이 모르는 단위는 원문의 글자와 견줍니다.
    return token(text[q.start :]).startswith(token(number + unit))


def confirmed(value: str, unit: str, quote: str, source: str) -> bool | None:
    """AI가 읽은 값을 앱도 원문에서 같게 읽는지 봅니다. 목표값과 실적에 함께 씁니다.

    None이면 표현이 원문에 없거나 값이 숫자가 아니므로 쓰지 않습니다. False이면 앱이 못 읽거나 다르게 읽었으므로
    값을 남기고 사용자에게 묻습니다."""
    text = _plain(source)
    cell, places = read_cell(value, unit), _places(quote, source)
    if not cell or not places:
        return None
    # 표현이 여러 번 나오면 어느 것인지 모르므로 모두 같아야 합니다.
    read = [_read_at(place, text) for place in places]
    return all(q is not None and _is_same(q, cell, text) for q in read)


# 실적


# '1.5시간 단축', '25% 줄었음'처럼 바뀐 양을 적은 말입니다.
_CHANGED_RE = re.compile(
    rf"\s*(?:이상|초과)?\s*[을를이가]?\s*(?:({_LESS}|{_DOWN})|{_MORE}|{_UP})"
)


class Reading(NamedTuple):
    """목표와 견줄 수 있는 실적입니다."""

    value: str  # 목표의 단위로 적은 수입니다.
    sure: bool
    starts: list[int]  # 원문에서 읽은 자리입니다.
    is_goal: bool  # '목표 40명'처럼 목표로 적은 수치입니다.


def _unit_name(unit: str) -> str:
    """앱이 모르는 단위는 글자 그대로 견줍니다."""
    return _amount("1", unit)[1] or token(unit)


def _in_unit(number: str, unit: str, goal_unit: str) -> str | None:
    """목표의 단위로 적은 수입니다. 단위가 다르면 없습니다."""
    value = _amount(number, unit)[0]
    if goal_unit:
        if _unit_name(unit) != _unit_name(goal_unit):
            return None
        value /= _amount("1", goal_unit)[0]
    if value == _amount(number, "")[0]:
        return number
    return f"{value.normalize():,f}" if goal_unit else None


def read_typed(value: str, goal_unit: str) -> str | None:
    """실적 칸에 적은 글을 목표의 단위로 읽은 수입니다. 숫자 하나로 읽지 못하면 없습니다."""
    cell = read_cell(value, goal_unit)
    return _in_unit(*cell, goal_unit) if cell else None


def _written_kind(q: Quantity, text: str) -> GoalKind:
    changed = _CHANGED_RE.match(text, q.end)
    if not changed:
        return "도달할 값"
    return "줄인 양" if changed[1] else "늘린 양"


def read_actual(actual: ActualValue, source: str, goal_unit: str, kind: GoalKind) -> Reading | None:
    """원문에 있는 것을 확인한(confirmed) 실적을 목표와 견줄 수 있게 읽습니다. 단위가 다르면 없습니다."""
    text, places = _plain(source), _places(actual.quote, source)
    cell = read_cell(actual.value, actual.unit)
    if not cell or not places:
        return None
    q = _read_at(places[0], text)
    unit = cell[1] or (q.unit if q else "")
    # 단위를 모르면 목표와 같은 단위인지 사용자에게 묻습니다.
    unknown = bool(goal_unit) and not unit
    value = cell[0] if unknown else _in_unit(cell[0], unit, goal_unit)
    if value is None:
        return None
    sure = (
        bool(confirmed(actual.value, actual.unit, actual.quote, source))
        and not unknown
        # 같은 표현이 여러 번 나오면 하나를 빠뜨렸을 수 있습니다.
        and len(places) == 1
        and q is not None
        and _written_kind(q, text) == kind
        # '43명 미만이 참여'는 실제 값이 아닙니다.
        and not _written_direction(q, text)[1]
    )
    found = quantities(text)
    starts = [
        next((q.start for q in found if q.start < end and start < q.end), start)
        for start, end in places
    ]
    return Reading(value, sure, starts, bool(_GOAL.search(text[: starts[0]])))


def comparable(source: str, goal_unit: str) -> list[Quantity]:
    """목표와 단위가 같은 수치입니다. 목표로 적은 수치와 '10명 중'처럼 견주는 기준은 뺍니다."""
    text = _plain(source)
    return [
        q
        for q in _undated(text)
        if (q.unit or token(read_unit(text[q.end :]))) == _unit_name(goal_unit)
        and not _GOAL.search(text[: q.start])
        and not _BASELINE.match(text, q.end)
    ]


def unread(source: str, goal_unit: str, quotes: list[str]) -> list[Quantity]:
    """목표와 단위가 같은 수치 가운데 읽은 표현(quotes)에 들지 않은 것입니다."""
    places = [place for quote in quotes for place in _places(quote, source)]
    return [
        q
        for q in comparable(source, goal_unit)
        if not any(q.start < end and start < q.end for start, end in places)
    ]


def find_actuals(source: str, goal_unit: str) -> list[tuple[str, str, GoalKind, str]]:
    """규칙으로 읽은 실적의 (수, 단위, 종류, 표현)입니다. 목표와 단위가 같은 수치가 하나일 때만 읽습니다."""
    text, found = _plain(source), comparable(source, goal_unit)
    if len(found) != 1 or not _is_whole(found[0], text):
        return []
    q = found[0]
    number, unit = _as_written(q, text)
    unlisted = "" if unit else read_unit(text[q.end :])
    quote = text[q.start : q.end] + unlisted
    return [
        (
            number,
            unit or unlisted,
            _written_kind(q, text),
            # '이틀'처럼 숫자로 바꿔 읽은 표현은 원문에 없으므로 줄 전체를 표현으로 씁니다.
            quote if _places(quote, source) else source,
        )
    ]


# '3시간에서 2시간 이하로', '기준 3시간'처럼 이름에 남은 기준값과 목표값입니다.
_VALUE_END_RE = re.compile(
    r"[^\d\n]{0,8}?(?:이상|초과|이하|이내|미만)(?:으로|로|까지|을|를|의)?(?![가-힣])"
    r"|\s*(?:에서|→|->|~)"
)

_VALUE_LABEL_RE = re.compile(r"(?:기준|목표)(?:값|치)?\s*:?\s*$")


def name_without_values(name: str, target: str, unit: str) -> str:
    """AI에 보낼 목표 이름입니다. 규칙으로 읽은 목표는 이름이 원문 그대로라 목표값이 들어 있습니다."""
    text = whole = _plain(name)
    known = _amount(target, unit)[0] if target else None
    for q in reversed(quantities(whole)):
        before = _VALUE_LABEL_RE.sub("", whole[: q.start])
        end = _VALUE_END_RE.match(whole, q.end)
        labeled = before != whole[: q.start]
        # 앱이 일부만 읽은 수도 목표값입니다.
        if not (q.value == known or end or labeled) and _is_whole(q, whole):
            continue
        stop = end.end() if end else q.end + len("" if q.unit else read_unit(whole[q.end :]))
        rest = re.sub(r"^(?:으로|로|까지|을|를|의)(?![가-힣])", "", text[stop:])
        text = f"{before} {rest}"
    if unit and text == whole:
        # 앱이 읽지 못해 목표값을 직접 적은 '삼십 건'도 뺍니다.
        text = re.sub(rf"(?<![가-힣]){_NUMERAL}+\s*{re.escape(unit)}(?![가-힣])", " ", text)
    text = _DIRECTION_WORD_RE.sub(" ", text)
    return " ".join(re.sub(r"\(\s*\)", " ", text).split()).strip(" ,:·-")


_CHANGE_WORD_RE = re.compile(rf"\s*(?:{_LESS}|{_MORE})[가-힣]*$")


def result_name(name: str, target: str, unit: str, kind: GoalKind) -> tuple[str, str]:
    """실적과 함께 쓸 (목표 이름, 바뀐 양의 말)입니다. '비용 20% 절감'은 ('비용', '절감')입니다."""
    name = name_without_values(name, target, unit)
    if kind == "도달할 값":
        return name, ""
    return _CHANGE_WORD_RE.sub("", name), "절감" if kind == "줄인 양" else "증가"


def _written_direction(target: Quantity, text: str) -> tuple[str, Direction | Literal[""]]:
    """목표값 바로 뒤에 적은 (단위, 방향)입니다. '3영업일 이내'처럼 목록에 없는 단위도 읽습니다."""
    after = text[target.end :]
    if match := re.match(r"\s*(이상|초과)", after):
        return target.unit, "이상" if match[1] == "이상" else "초과"
    return read_limit(after, target.unit)


def _guessed_direction(
    kind: GoalKind, baseline: Quantity | None, target: Quantity, direction: str, text: str
) -> Direction:
    """원문에 방향이 없을 때 짐작합니다. direction은 AI의 답입니다."""
    if not target.value:
        # '0원 이상'이면 실적이 몇이든 이룬 것이 됩니다.
        return "이하"
    if kind != "도달할 값":
        return "이상"
    if baseline and baseline.value != target.value:
        return "이하" if target.value < baseline.value else "이상"
    if answered := _DIRECTIONS.get(direction):
        return answered
    return "이하" if _LOWER_IS_BETTER_RE.search(text) else "이상"


def _goal(
    line: str,
    name: str,
    baseline: Quantity | None,
    target: Quantity | None,
    due: str,
    direction: str = "",
    kind: str = "",
    unread: tuple[str, str] | None = None,
) -> Goal:
    """고른 수치로 목표를 만듭니다. direction과 kind는 원문에서 확인하지 못한 AI의 답입니다.

    unread는 앱이 원문에서 확인하지 못한 목표값의 (수, 단위)입니다."""
    text = _plain(line)
    goal = Goal(text=line, name=name[:GOAL_NAME_MAX], due=due)
    if baseline:
        goal.baseline, goal.unit = _as_written(baseline, text)
    if not target:
        # 수치나 방향을 적었는데 목표값을 못 읽었으면 확인받습니다.
        rest = _DUE_RE.sub(" ", text, count=1)
        goal.guessed = bool(quantities(rest) or _DIRECTION_WORD_RE.search(rest))
        return goal
    baseline_unit = goal.unit
    goal.target, goal.unit = unread or _as_written(target, text)
    unit, written = _written_direction(target, text)
    goal.unit = goal.unit or unit
    if baseline_unit not in ("", goal.unit):
        # 단위 칸이 하나라 '5천만원에서 1억원'의 기준값은 적을 수 없습니다.
        goal.baseline = ""
        goal.guessed = True
    if amount := _CHANGE_AMOUNT_RE.match(text, target.end):
        kind = "줄인 양" if amount[1] else "늘린 양"
    if not baseline and not _REACHED_VALUE_RE.match(text, target.end):
        goal.kind = _KINDS.get(kind, "도달할 값")
    answered = _DIRECTIONS.get(direction, written)
    # '10시간 초과 금지'처럼 원문의 낱말과 뜻이 다를 수 있어, AI의 답이 다르면 그 답을 보여 주고 묻습니다.
    goal.direction = (written and answered) or _guessed_direction(
        goal.kind, baseline, target, direction, text
    )
    goal.guessed = bool(
        goal.guessed
        or unread
        or not written
        or _TURNED_RE.match(text, target.end)
        or answered != written
        # 다른 수치도 있으면 잘못 골랐을 수 있어 확인받습니다.
        or any(q not in (baseline, target) for q in _undated(text))
    )
    return goal


def _from_to(found: list[Quantity], text: str) -> tuple[Quantity, Quantity] | None:
    """'3시간에서 2시간', '3→2시간'처럼 적은 기준값과 목표값입니다."""
    for before, after in pairwise(found):
        if before.unit in (after.unit, "") and re.match(r"\s*(?:에서|→|->)", text[before.end :]):
            return before, after
    return None


def _only_target(found: list[Quantity], text: str) -> Quantity | None:
    """방향을 적은 수, '목표'라고 한 수, 단위가 있는 수, 모든 수의 순서로 찾습니다."""
    goals = {q.start for q in _goals(text)}
    for candidates in (
        [q for q in found if _written_direction(q, text)[1]],
        [q for q in found if q.start in goals],
        [q for q in found if q.unit],
        found,
    ):
        if candidates:
            # 여러 개면 어느 것이 목표값인지 알 수 없습니다.
            return candidates[0] if len(candidates) == 1 else None
    return None


def read_goal(line: str) -> Goal:
    """규칙으로 읽습니다. 못 읽은 칸은 비우고, 틀린 칸은 사용자가 고칩니다."""
    text = _plain(line)
    due = _DUE_RE.search(text)
    found = [q for q in _undated(text) if _is_whole(q, text)]
    baseline, target = _from_to(found, text) or (None, _only_target(found, text))
    return _goal(line, line, baseline, target, due[1] if due else "")


def _name_is_from(name: str, text: str) -> bool:
    """AI가 지은 이름의 낱말과 수가 모두 원문에 있는지 봅니다."""
    plain_name = _plain(name)
    number = r"\d+(?:[.,]\d+)*"
    return (
        bool(name)
        and all(word in token(text) for word in re.findall(r"[^\W\d]+", plain_name))
        and set(re.findall(number, plain_name)) <= set(re.findall(number, text))
    )


def _ai_due(value: str, text: str) -> str:
    """AI가 답한 기한이 원문에 있을 때만 씁니다. '12월'에서 '2월'을 잘라 온 것은 뺍니다."""
    due = _plain(value)
    key = token(due)
    if not (key and re.search(rf"(?<!\d){re.escape(key)}(?!\d)", token(text))):
        return ""
    return " ".join(due.split())


def checked_goal(draft: GoalDraft, line: str) -> Goal:
    """AI의 답을 원문과 대조합니다. 앱도 같게 읽은 수치는 원문에 적은 그대로 쓰고, 아니면 확인받습니다."""
    text = _plain(line)
    name = " ".join(draft.name.split())
    target, unread = _checked_target(draft, line, text)
    baseline = None
    if cell := read_cell(draft.baseline, draft.unit):
        baseline = next(
            (q for q in quantities(text) if _is_whole(q, text) and _is_same(q, cell, text)), None
        )
    goal = _goal(
        line,
        name if _name_is_from(name, text) else line,
        baseline,
        target,
        _ai_due(draft.due, text),
        draft.direction,
        draft.kind,
        unread,
    )
    if target and not goal.unit:
        # 앱이 모르는 단위도 원문의 글자와 같은 것을 확인했습니다.
        goal.unit = draft.unit.strip()
    # AI가 읽은 값을 비웠으면 말없이 버리지 않고 확인받습니다.
    if (draft.target.strip() and not target) or (draft.baseline.strip() and not baseline):
        goal.guessed = True
    return goal


def _checked_target(
    draft: GoalDraft, line: str, text: str
) -> tuple[Quantity | None, tuple[str, str] | None]:
    """AI가 읽은 목표값의 자리와, 앱이 확인하지 못한 (수, 단위)입니다."""
    sure = confirmed(draft.target, draft.unit, draft.quote, line)
    if sure is None:
        return None, None
    place = _places(draft.quote, line)[0]
    if sure:
        return _read_at(place, text), None
    cell = read_cell(draft.target, draft.unit)
    assert cell is not None
    # 방향은 표현 안에서 마지막에 적은 말이나 표현 바로 뒤의 말입니다.
    words = list(_DIRECTION_WORD_RE.finditer(text, *place))
    end = words[-1].start() if words else place[1]
    return Quantity(*_amount(*cell), place[0], end), cell


def _target_text(goal: Goal) -> str:
    return f"{goal.target}{goal.unit} {goal.direction}{CHANGE_WORDS[goal.kind]}"


def goal_text(goal: Goal) -> str:
    """'2시간 이하 (기준 3시간)', '20% 이상 줄이기'입니다. 목표값이 없으면 비어 있습니다."""
    if not goal.target:
        return ""
    baseline = f" (기준 {goal.baseline}{goal.unit})" if goal.baseline else ""
    return _target_text(goal) + baseline


def copied_text(goals: list[Goal]) -> str:
    """사용자가 복사해 두었다가 붙여넣을 글입니다. parse_copied가 되읽습니다."""
    if not goals:
        return ""
    lines = [COPY_HEAD]
    for number, goal in enumerate(goals, 1):
        cells = [goal.name]
        if goal.baseline:
            cells.append(f"기준 {goal.baseline}{goal.unit}")
        if goal.target:
            cells.append(f"목표 {_target_text(goal)}")
        if goal.due:
            cells.append(f"기한 {goal.due}")
        if goal.guessed:
            cells.append(ASK_CELL)
        # 칸을 나누는 글자와 줄바꿈이 칸 안에 있으면 되읽을 수 없습니다.
        cells = [" ".join(cell.replace("|", "/").split()) for cell in cells]
        lines.append(f"{number}. {' | '.join(cells)}")
    return "\n".join(lines)


def _split_unit(text: str) -> tuple[str, str] | None:
    """복사한 글의 '2시간'이나 '5로트'입니다. 사용자가 고쳐 적은 '두 시간'도 수로 읽습니다."""
    match = _NUMBER_UNIT_RE.fullmatch(text)
    if match and _is_whole(quantities(text)[0], _plain(text)):
        return read_cell(match[1], match[2])
    return read_cell(text, "")


def _parse_line(line: str) -> Goal | None:
    if not (match := re.fullmatch(r"\d+\.\s*(.*)", line)):
        return None
    name, *rest = [" ".join(cell.split()) for cell in match[1].split("|")]
    guessed = ASK_CELL in rest
    cells = dict(cell.partition(" ")[::2] for cell in rest if cell != ASK_CELL)
    too_long = len(name) > GOAL_NAME_MAX or any(len(cell) > GOAL_TEXT_MAX for cell in rest)
    if too_long or not cells.keys() <= {"기준", "목표", "기한"}:
        return None
    text = match[1][:GOAL_TEXT_MAX]
    goal = Goal(text=text, name=name, due=cells.get("기한", ""), guessed=guessed)
    if "기준" in cells:
        if not (baseline := _split_unit(cells["기준"])):
            return None
        goal.baseline, goal.unit = baseline
    if "목표" in cells:
        words = _COPIED_TARGET_RE.fullmatch(cells["목표"])
        target = _split_unit(words[1]) if words else None
        if not words or not target or (goal.baseline and goal.unit != target[1]):
            return None
        goal.target, goal.unit = target
        goal.direction = _DIRECTIONS[words[2]]
        goal.kind = next(kind for kind, word in CHANGE_WORDS.items() if word == (words[3] or ""))
    return goal


def parse_copied(text: str) -> list[Goal] | None:
    """copied_text가 만든 글이면 목표 목록이고, 아니면 None입니다."""
    head, *lines = [line.strip() for line in text.splitlines() if line.strip()] or [""]
    goals = [goal for line in lines if (goal := _parse_line(line))]
    return goals if head == COPY_HEAD and goals and len(goals) == len(lines) else None
