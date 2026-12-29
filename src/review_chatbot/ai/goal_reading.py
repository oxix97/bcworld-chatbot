"""목표 글을 기준값, 목표값, 방향으로 읽고 복사한 글을 그대로 되읽습니다(#306). AI를 부르지 않습니다."""

import re
from itertools import pairwise
from typing import Literal, get_args

from ..domain.enums import Direction, GoalKind
from ..domain.models import GOAL_NAME_MAX, GOAL_TEXT_MAX, Goal
from ..policies.ai_grounding import Quantity, _cell, _goals, _plain, quantities
from ..policies.grounding import token
from ..policies.questions import read_limit
from .schemas import GoalDraft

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

_NUMBER_UNIT_RE = re.compile(r"([\d,.]+)(\D*)")

_DIRECTIONS: dict[str, Direction] = {name: name for name in get_args(Direction)}
_KINDS: dict[str, GoalKind] = {name: name for name in get_args(GoalKind)}
COPY_HEAD = "[성과 목표]"
_CHANGE_WORDS: dict[GoalKind, str] = {"도달할 값": "", "줄인 양": " 줄이기", "늘린 양": " 늘리기"}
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


def _as_written(q: Quantity, text: str) -> tuple[str, str]:
    """적은 그대로의 수와 단위입니다. '1억 2천만원'처럼 둘로 나눌 수 없으면 풀어 쓴 수입니다."""
    if match := _NUMBER_UNIT_RE.fullmatch(text[q.start : q.end]):
        return match[1], "".join(match[2].split())
    return f"{q.value.normalize():,f}", q.unit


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
) -> Goal:
    """고른 수치로 목표를 만듭니다. direction과 kind는 원문에서 확인하지 못한 AI의 답입니다."""
    text = _plain(line)
    goal = Goal(text=line, name=name[:GOAL_NAME_MAX], due=due)
    if baseline:
        goal.baseline, goal.unit = _as_written(baseline, text)
    if not target:
        return goal
    baseline_unit = goal.unit
    goal.target, goal.unit = _as_written(target, text)
    unit, written = _written_direction(target, text)
    goal.unit = goal.unit or unit
    if baseline_unit not in ("", goal.unit):
        # 단위 칸이 하나라 '5천만원에서 1억원'의 기준값은 적을 수 없습니다.
        goal.baseline = ""
    if amount := _CHANGE_AMOUNT_RE.match(text, target.end):
        kind = "줄인 양" if amount[1] else "늘린 양"
    if not baseline and not _REACHED_VALUE_RE.match(text, target.end):
        goal.kind = _KINDS.get(kind, "도달할 값")
    goal.direction = written or _guessed_direction(goal.kind, baseline, target, direction, text)
    # 다른 수치도 있으면 잘못 골랐을 수 있어 확인받습니다.
    goal.guessed = not written or any(q not in (baseline, target) for q in _undated(text))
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
    found = _undated(text)
    baseline, target = _from_to(found, text) or (None, _only_target(found, text))
    return _goal(line, line, baseline, target, due[1] if due else "")


def _ai_quantity(value: str, unit: str, found: list[Quantity]) -> Quantity | None:
    """AI가 답한 수와 단위가 원문에 있으면 원문의 수치입니다."""
    cell = _cell(value, unit)
    if len(cell) != 1:
        return None
    [answered] = cell
    return next(
        (q for q in found if q.value == answered.value and answered.unit in (q.unit, "")), None
    )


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
    """AI의 답에서 원문에 있는 것만 남깁니다. 수치와 단위는 원문에 적은 그대로 씁니다."""
    text = _plain(line)
    found = quantities(text)
    name = " ".join(draft.name.split())
    return _goal(
        line,
        name if _name_is_from(name, text) else line,
        _ai_quantity(draft.baseline, draft.unit, found),
        _ai_quantity(draft.target, draft.unit, found),
        _ai_due(draft.due, text),
        draft.direction,
        draft.kind,
    )


def _target_text(goal: Goal) -> str:
    return f"{goal.target}{goal.unit} {goal.direction}{_CHANGE_WORDS[goal.kind]}"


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
        # 칸을 나누는 글자와 줄바꿈이 칸 안에 있으면 되읽을 수 없습니다.
        cells = [" ".join(cell.replace("|", "/").split()) for cell in cells]
        lines.append(f"{number}. {' | '.join(cells)}")
    return "\n".join(lines)


def _split_unit(text: str) -> tuple[str, str]:
    match = _NUMBER_UNIT_RE.fullmatch(text)
    return (match[1], match[2]) if match else (text, "")


def _parse_line(line: str) -> Goal | None:
    if not (match := re.fullmatch(r"\d+\.\s*(.*)", line)):
        return None
    name, *rest = [" ".join(cell.split()) for cell in match[1].split("|")]
    cells = dict(cell.partition(" ")[::2] for cell in rest)
    too_long = len(name) > GOAL_NAME_MAX or any(len(cell) > GOAL_TEXT_MAX for cell in rest)
    if too_long or not cells.keys() <= {"기준", "목표", "기한"}:
        return None
    goal = Goal(text=match[1][:GOAL_TEXT_MAX], name=name, due=cells.get("기한", ""))
    baseline = cells.get("기준", "")
    if "목표" not in cells:
        goal.baseline, goal.unit = _split_unit(baseline)
        return goal
    if not (target := _COPIED_TARGET_RE.fullmatch(cells["목표"])):
        return None
    goal.target, goal.unit = _split_unit(target[1])
    goal.baseline = baseline.removesuffix(goal.unit)
    goal.direction = _DIRECTIONS[target[2]]
    goal.kind = next(kind for kind, word in _CHANGE_WORDS.items() if word == (target[3] or ""))
    return goal


def parse_copied(text: str) -> list[Goal] | None:
    """copied_text가 만든 글이면 목표 목록이고, 아니면 None입니다."""
    head, *lines = [line.strip() for line in text.splitlines() if line.strip()] or [""]
    goals = [goal for line in lines if (goal := _parse_line(line))]
    return goals if head == COPY_HEAD and goals and len(goals) == len(lines) else None
