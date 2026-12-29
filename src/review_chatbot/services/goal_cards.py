"""목표 하나가 성과 하나인 리뷰의 명령입니다(#306).

ReviewService.run이 되돌릴 수 있게 복사한 리뷰를 넘깁니다. 실패하면 그 복사본을 버립니다."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from ..ai.config import ProviderError
from ..ai.goal_reading import goal_lines, parse_copied, read_goal
from ..domain.models import (
    ASK_PLACE,
    MAX_GOALS,
    OFF_GOAL,
    UNUSED_SLOT,
    C,
    Experience,
    Goal,
    O,
    Overall,
    P,
    Performance,
)
from ..policies import safety

if TYPE_CHECKING:
    from .review import ReviewService

OPS = ("goals_read", "goals", "leave", "reopen", "confirm_all")
READ_WITHOUT_AI = "AI로 읽지 못해 간단히 나눴습니다. 칸을 확인해 주세요."
GOAL_CELLS = ("text", "name", "baseline", "target", "unit", "due")
# 바뀌면 판정과 앱이 만든 문장이 달라지는 칸입니다.
JUDGED_CELLS = ("target", "unit", "direction", "kind")


def run(
    s: ReviewService,
    k: str,
    op: str,
    text: str,
    goals: list[Goal] | None,
) -> None:
    if op == "goals_read":
        read_goals(s, text)
    elif op == "goals":
        set_goals(s, goals or [])
    elif op == "leave":
        leave(s, k)
    elif op == "reopen":
        reopen(s, k)
    elif op == "confirm_all":
        confirm_all(s, text.splitlines())


def _notify(s: ReviewService, notice: str) -> None:
    if notice and notice not in s.notice:
        s.notice = f"{s.notice} {notice}".strip()


def _screened(s: ReviewService, text: str) -> str:
    """이름과 전화번호를 뺀 글입니다. 막을 정보가 있으면 명령 전체를 거절합니다."""
    kept, code, notice = safety.screen(text, downward=s.downward)
    if code:
        raise ValueError(notice or "민감정보를 제거하고 다시 입력하세요.")
    _notify(s, notice)
    return kept


# 목표


def read_goals(s: ReviewService, text: str) -> None:
    """목표 글을 읽어 목록 뒤에 더합니다. AI가 실패해도 목표를 적을 수 있습니다."""
    text = _screened(s, text)
    goals = parse_copied(text)
    lines = [] if goals else goal_lines(text)
    if not (goals or lines):
        raise ValueError("목표를 입력하세요.")
    _check_count(len(s.r.goals) + len(goals or lines))
    if goals is None:
        try:
            goals = s.ai.read_goals(lines)
        except ProviderError:
            goals = [read_goal(line) for line in lines]
            _notify(s, READ_WITHOUT_AI)
    _replace_goals(s, [*s.r.goals, *goals])


def set_goals(s: ReviewService, goals: list[Goal]) -> None:
    """목록 전체를 바꿉니다. 바뀐 칸만 민감정보를 봅니다."""
    _check_count(len(goals))
    before = {goal.id: goal for goal in s.r.goals}
    for goal in goals:
        for cell in GOAL_CELLS:
            value = getattr(goal, cell)
            if value and value != getattr(before.get(goal.id), cell, ""):
                setattr(goal, cell, _screened(s, value))
    _replace_goals(s, goals)


def _check_count(count: int) -> None:
    if count > MAX_GOALS:
        raise ValueError(f"목표는 {MAX_GOALS}개까지 적을 수 있습니다.")


def _replace_goals(s: ReviewService, goals: list[Goal]) -> None:
    r = s.r
    if goals and not r.uses_goals and _is_written(s):
        raise ValueError("이미 작성한 성과가 있습니다. 새 리뷰를 시작한 뒤 목표를 적어 주세요.")
    if not all(goal.name for goal in goals):
        raise ValueError("목표의 이름을 입력하세요.")
    ids = {goal.id for goal in goals}
    if len(ids) < len(goals) or ids & {OFF_GOAL, UNUSED_SLOT, ASK_PLACE}:
        raise ValueError("목표 목록을 확인하세요.")
    before = {goal.id: goal for goal in r.goals}
    r.goals = goals
    for line in r.lines:
        if line.place in before and line.place not in ids:
            line.place = ASK_PLACE
    sync(s)
    for goal in goals:
        old = before.get(goal.id)
        if old and any(getattr(old, cell) != getattr(goal, cell) for cell in JUDGED_CELLS):
            _judge_again(s, goal)


def _is_written(s: ReviewService) -> bool:
    """목표 없이 쓰던 리뷰인지 봅니다."""
    return bool(s.r.import_ids) or any(s.r.entries[k] != Performance() for k in s.r.slots)


def _judge_again(s: ReviewService, goal: Goal) -> None:
    """목표값이나 방향을 고친 성과의 문장을 다시 만듭니다. AI는 부르지 않습니다."""
    x = _work_of(s, goal.id)
    _fill_goal(x, goal)
    s._recheck(x)
    if not x.conflict or x.analysis:
        for key in s._used_by(x):
            s.render(key, x)


# 성과 칸


def _work_of(s: ReviewService, owner: str) -> Experience:
    return next(x for x in s.r.experiences.values() if x.goal_id == owner)


def _fill_goal(x: Experience, goal: Goal) -> None:
    x.goal, x.unit, x.direction = goal.target, goal.unit, goal.direction


def sync(s: ReviewService) -> None:
    """성과 항목과 업무를 목표와 줄에 맞춥니다. 이미 맞으면 아무것도 바꾸지 않습니다."""
    r = s.r
    owners: dict[str, Goal | None] = {goal.id: goal for goal in r.goals}
    if any(line.place == OFF_GOAL for line in r.lines):
        owners[OFF_GOAL] = None
    slots = {cast(Performance, r.entries[k]).goal_id: k for k in r.slots}
    if not owners and "" in slots:
        return
    for owner, k in slots.items():
        if owner and owner not in owners:
            _release(s, k)

    renamed = {slots[owner]: f"성과 {n}" for n, owner in enumerate(owners, 1) if owner in slots}
    cards = {
        f"성과 {n}": r.entries[slots[owner]] if owner in slots else Performance(goal_id=owner)
        for n, owner in enumerate(owners, 1)
    }
    r.entries = {
        **(cards or {k: Performance() for k in P}),
        **{k: r.entries[k] for k in (*C, O)},
    }
    overall = cast(Overall, r.entries[O])
    sources = {renamed.get(k, k) for k in overall.sources if k in renamed or k in C}
    overall.sources = [k for k in r.entries if k in sources]

    for k, (owner, goal) in zip(cards, owners.items(), strict=True):
        entry = cast(Performance, r.entries[k])
        if not entry.source:
            x = Experience(goal_id=owner, off_goal=goal is None)
            if goal:
                _fill_goal(x, goal)
            r.experiences[x.id] = x
            entry.source = x.id
        if goal:
            x = r.experiences[entry.source]
            entry.title = x.title = x.goal_name = goal.name
    # 지운 목표의 업무는 역량이 쓰고 있을 때만 남깁니다.
    used = {entry.source for entry in r.entries.values()}
    for x in [x for x in r.experiences.values() if x.goal_id and x.id not in used]:
        del r.experiences[x.id]


def _release(s: ReviewService, k: str) -> None:
    """없어질 성과를 근거로 쓴 역량과 종합을 다시 보게 합니다."""
    for x in s.works(k):
        for key in s._used_by(x):
            # 확정하지 않은 글은 종합에 쓰지 않았습니다.
            if s.r.entries[key].status == "CONFIRMED":
                s.invalidate(key)


# 적지 않음과 한 번에 확정


def _check_can_leave(k: str) -> None:
    if k == O:
        raise ValueError("성과나 역량만 적지 않음으로 둘 수 있습니다.")


def leave(s: ReviewService, k: str) -> None:
    _check_can_leave(k)
    if s.r.entries[k].status == "CONFIRMED":
        s.invalidate(k)
    s.r.entries[k].status = "SKIPPED"


def reopen(s: ReviewService, k: str) -> None:
    _check_can_leave(k)
    if s.r.entries[k].status == "SKIPPED":
        s.r.entries[k].status = "EDITING"


def confirm_all(s: ReviewService, names: list[str]) -> None:
    """고른 역량을 모두 확정합니다. 하나라도 확정할 수 없으면 아무것도 확정하지 않습니다."""
    chosen = {name.strip() for name in names if name.strip()}
    if not chosen:
        raise ValueError("확정할 역량을 고르세요.")
    if not chosen <= set(C):
        raise ValueError("활성 역량 중에서 고르세요.")
    for name in C:
        if name in chosen:
            try:
                s.change(name, "accept", "", "")
            except ValueError as error:
                raise ValueError(f"{name}: {error}") from None
