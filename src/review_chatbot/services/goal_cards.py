"""목표 하나가 성과 하나인 리뷰의 명령입니다(#306).

ReviewService.run이 되돌릴 수 있게 복사한 리뷰를 넘깁니다. 실패하면 그 복사본을 버립니다."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from typing import TYPE_CHECKING, cast

from ..ai.config import ProviderError
from ..ai.goal_reading import (
    goal_lines,
    goal_text,
    parse_copied,
    read_cell,
    read_goal,
    read_typed,
)
from ..ai.goal_sections import goal_key, memo_unit, work_parts
from ..domain.models import (
    ASK_PLACE,
    GOAL_TEXT_MAX,
    LINE_TEXT_MAX,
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
    WorkLine,
)
from ..policies import goal_items, safety, shortfall
from ..policies.ai_grounding import FactError
from ..policies.questions import (
    achievement_rate,
    is_shortfall,
    outcome,
    shortfall_values,
)

if TYPE_CHECKING:
    from .review import ReviewService

OPS = ("goals_read", "goals", "sort", "lines", "leave", "reopen", "confirm_all", "actual")
READ_WITHOUT_AI = "AI로 읽지 못해 간단히 나눴습니다. 칸을 확인해 주세요."
NOT_SORTED = "AI로 나누지 못했습니다. 한 일마다 목표를 골라 주세요."
NOT_REPLACED = "실적은 고쳤지만 한 일이나 답에 옛 수치가 남아 있습니다. 같은 실적이면 그 글도 고쳐 주세요."
CLAIM_NOTE = (
    "'목표 달성'이라고 적으셨는데 수치로는 미달입니다. 목표나 실적이 맞는지 확인해 주세요."
)
CLAIM_WAITS = "'목표 달성'이라고 적으신 말은 목표와 실적을 확인할 때까지 초안에서 뺍니다."
CLAIM_OFF_GOAL = "'목표 달성'이라고 적으신 말은 목표 외 업무라 초안에서 뺍니다."
# 카드 분석 때 외부로 보내는 글입니다. 메모(3,000자)를 붙여넣고 줄을 더 적기에 넉넉한 길이입니다.
LINES_TEXT_MAX = 10_000
GOAL_CELLS = ("text", "name", "baseline", "target", "unit", "due")
# 바뀌면 판정과 앱이 만든 문장이 달라지는 칸입니다.
JUDGED_CELLS = ("target", "unit", "direction", "kind", "guessed")


def run(
    s: ReviewService,
    k: str,
    op: str,
    text: str,
    goals: list[Goal] | None,
    lines: list[WorkLine] | None,
) -> None:
    if op == "goals_read":
        read_goals(s, text)
    elif op == "goals":
        set_goals(s, goals or [])
    elif op == "sort":
        sort_work(s, text)
    elif op == "lines":
        set_lines(s, lines or [])
    elif op == "leave":
        leave(s, k)
    elif op == "reopen":
        reopen(s, k)
    elif op == "confirm_all":
        confirm_all(s, text.splitlines())
    elif op == "actual":
        set_actual(s, k, text)


def _notify(s: ReviewService, notice: str) -> None:
    if notice and notice not in s.notice:
        s.notice = f"{s.notice} {notice}".strip()


def _screened(s: ReviewService, text: str, *, work: bool = False) -> str:
    """이름과 전화번호를 뺀 글입니다. 막을 정보가 있으면 명령 전체를 거절합니다.

    work이면 한 일이라 무관한 요청도 빼고 하향 평가의 업무 글 검사도 합니다."""
    kept, code, notice = safety.screen(text, downward=s.downward, requests=work)
    if code:
        raise ValueError(notice or "민감정보를 제거하고 다시 입력하세요.")
    _notify(s, notice)
    if work:
        if s.downward and safety.trait_claim(kept):
            raise ValueError(safety.TRAIT_MESSAGE)
        _notify(s, s.work_guide(kept))
    return kept


def _check_not_mixed(s: ReviewService) -> None:
    """목표 없이 쓰던 리뷰에 목표나 줄을 더하면 이미 쓴 성과가 사라집니다."""
    written = s.r.import_ids or any(s.r.entries[k] != Performance() for k in s.r.slots)
    if written and not s.r.uses_goals:
        raise ValueError("이미 작성한 성과가 있습니다. 새 리뷰를 시작한 뒤 목표를 적어 주세요.")


# 목표


def read_goals(s: ReviewService, text: str) -> None:
    """목표 글을 읽어 목록 뒤에 더합니다. AI가 실패해도 목표를 적을 수 있습니다."""
    text = _screened(s, text)
    goals = parse_copied(text)
    lines = [] if goals else goal_lines(text)
    if not (goals or lines):
        raise ValueError("목표를 입력하세요.")
    _check_count(len(s.r.goals) + len(goals or lines))
    _replace_goals(s, [*s.r.goals, *(goals or _read_lines(s, lines))])


def _read_lines(s: ReviewService, lines: list[str]) -> list[Goal]:
    try:
        return s.ai.read_goals(lines)
    except ProviderError:
        _notify(s, READ_WITHOUT_AI)
        return [read_goal(line) for line in lines]


def set_goals(s: ReviewService, goals: list[Goal]) -> None:
    """목록 전체를 바꿉니다. 바뀐 칸만 민감정보를 봅니다. 목표값과 기준값 칸에는 숫자만 둡니다."""
    _check_count(len(goals))
    before = {goal.id: goal for goal in s.r.goals}
    for goal in goals:
        for cell in GOAL_CELLS:
            value = getattr(goal, cell)
            if value and value != getattr(before.get(goal.id), cell, ""):
                setattr(goal, cell, _screened(s, value))
        _split_cells(goal)
    _replace_goals(s, goals)


def _split_cells(goal: Goal) -> None:
    """'2시간'이라고 적은 칸을 숫자와 단위로 나눕니다."""
    units: set[str] = set()
    for cell, name, advice in (
        ("target", "목표값", "수치가 없는 목표는 비워 두세요."),
        ("baseline", "기준값", "모르면 비워 두세요."),
    ):
        if not (value := getattr(goal, cell)):
            continue
        read = read_cell(value, goal.unit)
        # 단위 칸이 하나라 기준값의 단위는 목표값과 같아야 합니다.
        if not read or len(units | {read[1]} - {""}) > 1:
            raise ValueError(f"{name}에는 숫자만 적어 주세요. {advice}")
        setattr(goal, cell, read[0])
        units |= {read[1]} - {""}
    goal.unit = next(iter(units), goal.unit)


def _check_count(count: int) -> None:
    if count > MAX_GOALS:
        raise ValueError(f"목표는 {MAX_GOALS}개까지 적을 수 있습니다.")


def _replace_goals(s: ReviewService, goals: list[Goal]) -> None:
    r = s.r
    if goals:
        _check_not_mixed(s)
    if not all(goal.name for goal in goals):
        raise ValueError("목표의 이름을 입력하세요.")
    ids = {goal.id for goal in goals}
    if len(ids) < len(goals) or ids & {OFF_GOAL, UNUSED_SLOT, ASK_PLACE}:
        raise ValueError("목표 목록을 확인하세요.")
    before, results = {goal.id: goal for goal in r.goals}, s._goal_results()
    r.goals = goals
    for line in r.lines:
        if line.place in before and line.place not in ids:
            line.place = ASK_PLACE
    sync(s)
    for goal in goals:
        old = before.get(goal.id)
        if old and any(getattr(old, cell) != getattr(goal, cell) for cell in JUDGED_CELLS):
            _judge_again(s, goal)
    # 목표의 이름이나 수가 바뀌면 종합의 앱 문장도 따라 바뀝니다.
    overall, new_results = r.entries[O], s._goal_results()
    if results and results in overall.body:
        overall.body = goal_items.with_result(overall.body, results, new_results)
    if results and results in overall.proposal:
        overall.proposal = goal_items.with_result(overall.proposal, results, new_results)


def _judge_again(s: ReviewService, goal: Goal) -> None:
    """목표값이나 방향을 고친 성과의 문장을 다시 만듭니다. AI는 부르지 않습니다."""
    k, x = _card_of(s, goal.id)
    before = x.model_copy()
    _fill_goal(x, goal)
    changed = (x.unit, x.goal_kind) != (before.unit, before.goal_kind)
    if x.analysis and (changed or not (x.goal and x.actual)):
        # 단위나 종류가 달라지면 저장해 둔 실적 후보에서 다시 고릅니다.
        goal_items.fill_actual(before, x)
    elif changed and not x.actual_by_user:
        x.actual, x.actual_guessed, x.short_number = "", False, 0
    if changed and x.actual_by_user and x.actual:
        # 옛 단위로 적은 값이라 새 단위로도 맞는지 묻습니다.
        x.actual_guessed = True
    if goal_items.equals_target(x) and not x.actual_by_user:
        x.actual_guessed = True
    _write_judgement(s, x, before)
    s.ask_next(k)


def _write_judgement(s: ReviewService, x: Experience, before: Experience) -> None:
    """판정이 바뀐 성과의 문장을 다시 만듭니다. AI는 부르지 않습니다.

    직접 고쳤거나 AI 수정을 적용한 글은 두고 앱 문장만 바꿉니다. 이룸과 미달이 뒤집혔으면 바꾼 글을 제안으로 줍니다.
    다시 분석하거나 AI가 고친 제안을 아직 고르지 않았으면 그 제안도 남기고 두 글의 앱 문장을 모두 바꿉니다."""
    old, new = shortfall.goal_actual_sentence(before), shortfall.goal_actual_sentence(x)
    if old == new and goal_items.may_claim(before) == goal_items.may_claim(x):
        return
    written = {
        k: (s.r.entries[k].body, s.r.entries[k].proposal)
        for k in s._used_by(x)
        if _is_rewritten(s, k, before)
    }
    s._recheck(x)
    if x.analysis:
        goal_items.drop_claims(x)
        goal_items.use_own_words(x, goal_items.dropped_lines(x), downward=s.downward)
    if not x.conflict or x.analysis:
        try:
            _render_all(s, x)
        except FactError:
            if not x.analysis:
                raise
            # AI를 부르지 않는 길이므로 새 판정과 맞지 않는 AI 문장은 사용자의 문장으로 바꿉니다.
            goal_items.use_own_words(x, range(1, len(x.memo_units) + 1), downward=s.downward)
            _render_all(s, x)
    flipped = {outcome(before), outcome(x)} == {"이룸", "미달"}
    for k, (body, proposal) in written.items():
        e = s.r.entries[k]
        # 역량에는 앱 문장을 넣지 않습니다.
        put = goal_items.with_card_result if k in s.r.slots else lambda text, _: text
        text = put(body, new)
        if proposal and put(proposal, "") != goal_items.without_claims(before, put(body, "")):
            proposal = put(proposal, new)
            if flipped:
                proposal = goal_items.without_claims(x, proposal)
            e.body, e.proposal = text, "" if proposal == text else proposal
            continue
        if flipped or proposal or not e.edited:
            text = goal_items.without_claims(x, text)
        keep = (flipped or proposal) and text != body
        e.body, e.proposal = (body, text) if keep else (text, "")


def settled(x: Experience, text: str, shown: str) -> str:
    """shown에 보이던 앱 문장이 옛 판정이면 text에서도 지금 앱 문장으로 바꿉니다. 판정이 없으면 뺍니다."""
    app, old = shortfall.goal_actual_sentence(x), goal_items.card_result(shown)
    # 다시 분석하는 동안은 새 문장을 넣을 자리로 남깁니다.
    stale = (app or x.analysis) and old and old != app and old in text
    return goal_items.with_card_result(text, app) if stale else text


def settle_results(s: ReviewService) -> None:
    """제안을 고르지 않고 닫으면 본문에 옛 판정이 남으므로 지금 판정에 맞춥니다."""
    for k in s.r.slots:
        e = s.r.entries[k]
        x = s.r.experiences.get(e.source)
        if x and x.goal_id and not e.proposal:
            e.body = settled(x, e.body, e.body)


def _is_rewritten(s: ReviewService, k: str, x: Experience) -> bool:
    """직접 고쳤거나 AI 수정을 적용한 글인지 봅니다."""
    e = s.r.entries[k]
    if not e.body or e.edited or not x.analysis:
        return bool(e.body)
    if k in s.r.slots:
        return e.body != s._performance_draft(x).body
    return e.body != s.competency_draft(k, x).body


def _render_all(s: ReviewService, x: Experience) -> None:
    for key in s._used_by(x):
        s.render(key, x)


# 한 일


def sort_work(s: ReviewService, text: str) -> None:
    """붙여넣은 한 일을 줄마다 목표에 둡니다. 목표를 알 수 없는 줄은 사용자가 고릅니다."""
    _check_not_mixed(s)
    text = _screened(s, text, work=True)
    goals = [*s.r.goals]
    places = {goal_key(name): goal.id for goal in goals for name in (goal.text, goal.name) if name}
    parts = work_parts(text, places)
    if not parts:
        raise ValueError("정리할 실적 메모를 입력하세요.")
    _check_line_length([part.text for part in parts])

    # 목록에 없는 목표를 적은 순서대로 모읍니다.
    named = {
        key: part.goal
        for part in reversed(parts)
        if part.goal != OFF_GOAL and (key := goal_key(part.goal)) and key not in places
    }
    new = [*reversed(named.items())]
    added, left_out = new[: MAX_GOALS - len(goals)], new[MAX_GOALS - len(goals) :]
    if added:
        # 이름표만 남은 '목표: (1)'은 읽을 줄이 없어 적은 그대로 둡니다.
        read = _read_lines(s, [next(iter(goal_lines(name)), name) for _, name in added])
        goals += read
        places |= {key: goal.id for (key, _), goal in zip(added, read, strict=True)}
    if left_out:
        _notify(
            s,
            f"목표는 {MAX_GOALS}개까지 적을 수 있어 {len(left_out)}개는 더하지 않았습니다:"
            f" {goal_items.listed([name for _, name in left_out])}.",
        )

    lines, asked = [], []
    for part in parts:
        if not part.text:
            continue
        line = WorkLine(text=part.text, place=ASK_PLACE, periods=part.periods[:GOAL_TEXT_MAX])
        lines.append(line)
        if not part.is_work:
            line.place = UNUSED_SLOT
        elif part.goal == OFF_GOAL:
            line.place = OFF_GOAL
        elif part.goal:
            line.place = places.get(goal_key(part.goal), ASK_PLACE)
        else:
            asked.append(line)
    _check_length(lines)
    if goals and asked:
        _ask_places(s, goals, asked)

    for k in s.r.slots:
        _start_over(s, k)
    s.r.lines = lines
    _replace_goals(s, goals)


def _ask_places(s: ReviewService, goals: list[Goal], lines: list[WorkLine]) -> None:
    """AI가 하나로 고른 줄만 그 목표에 둡니다. 나머지는 ASK_PLACE 그대로입니다."""
    try:
        answers = s.ai.sort_lines(goals, [line.text for line in lines], **s.stage_kw())
    except ProviderError:
        _notify(s, NOT_SORTED)
        return
    places = {0: OFF_GOAL, **{n: goal.id for n, goal in enumerate(goals, 1)}}
    counts = Counter(answer.number for answer in answers)
    for answer in answers:
        if 1 <= answer.number <= len(lines) and counts[answer.number] == 1:
            lines[answer.number - 1].place = places.get(answer.goal, ASK_PLACE)


def _check_line_length(texts: list[str]) -> None:
    if any(len(text) > LINE_TEXT_MAX for text in texts):
        raise ValueError(f"한 줄은 {LINE_TEXT_MAX:,}자까지 적을 수 있습니다. 줄을 나눠 적어 주세요.")


def _check_length(lines: list[WorkLine]) -> None:
    if sum(len(line.text) for line in lines) > LINES_TEXT_MAX:
        raise ValueError(f"한 일은 모두 합쳐 {LINES_TEXT_MAX:,}자까지 적을 수 있습니다.")


def _start_over(s: ReviewService, k: str) -> None:
    """카드의 줄, 답, 대화, 초안을 지웁니다. 연결한 역량이 깨지지 않게 업무의 id는 그대로 둡니다."""
    for x in s.works(k):
        s._recheck(x)
        s._clear_performance(k)
        s.r.experiences[x.id] = _new_work(s, x.goal_id).model_copy(
            update={"id": x.id, "revision": x.revision}
        )
        s.r.entries[k].source = x.id


def set_lines(s: ReviewService, lines: list[WorkLine]) -> None:
    """목록 전체를 바꿉니다. 바뀐 글만 검사하고, 기간은 서버가 읽은 값만 씁니다."""
    _check_not_mixed(s)
    before = {line.id: line for line in s.r.lines}
    places = {goal.id for goal in s.r.goals} | {OFF_GOAL, UNUSED_SLOT, ASK_PLACE}
    if len({line.id for line in lines}) < len(lines) or any(
        line.place not in places for line in lines
    ):
        raise ValueError("한 일 목록을 확인하세요.")
    _check_length(lines)
    for line in lines:
        old = before.get(line.id)
        line.periods = old.periods if old else ""
        if not old or line.text != old.text:
            line.text = _screened(s, line.text, work=True)
    s.r.lines = lines
    sync(s)


def lines_with_answer(s: ReviewService, k: str, text: str) -> list[WorkLine] | None:
    """줄이 없는 카드에 답한 말은 한 일이므로 줄로 더한 목록입니다. 다른 성과의 답이면 없습니다.

    '모르겠습니다'처럼 한 일이 아닌 답이면 비어 있습니다."""
    x = s.r.experiences.get(s.r.entries[k].source)
    if k not in s.r.slots or not x or not x.goal_id or x.memo_units or not text.strip():
        return None
    if goal_items.is_no_answer(text):
        # 한 일이 아니라 건너뛰기입니다.
        return []
    texts = [line.strip() for line in text.splitlines() if line.strip()]
    _check_line_length(texts)
    return [*s.r.lines, *(WorkLine(text=line, place=x.goal_id) for line in texts)]


# 성과 칸


def _card_of(s: ReviewService, owner: str) -> tuple[str, Experience]:
    """목표의 성과 이름과 업무입니다."""
    k = next(k for k in s.r.slots if cast(Performance, s.r.entries[k]).goal_id == owner)
    return k, s.r.experiences[s.r.entries[k].source]


def _new_work(s: ReviewService, owner: str) -> Experience:
    x = Experience(goal_id=owner, off_goal=owner == OFF_GOAL)
    _fill_goal(x, next((goal for goal in s.r.goals if goal.id == owner), None))
    return x


def _fill_goal(x: Experience, goal: Goal | None) -> None:
    if goal:
        x.goal, x.unit, x.direction = goal.target, goal.unit, goal.direction
        x.goal_kind, x.goal_guessed = goal.kind, goal.guessed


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
        restored = None
        if not entry.source:
            # 지웠다가 되살린 목표는 역량이 쓰고 있어 남겨 둔 업무를 다시 씁니다.
            restored = next((x for x in r.experiences.values() if x.goal_id == owner), None)
            x = restored or _new_work(s, owner)
            r.experiences[x.id] = x
            entry.source = x.id
        x = r.experiences[entry.source]
        if goal:
            entry.title = x.title = x.goal_name = goal.name
        _put_lines(s, k, x, goal, [line for line in r.lines if line.place == owner])
        if restored:
            _fill_goal(x, goal)
            s._recheck(x)
            if not x.conflict:
                s.render(k, x)
    # 지운 목표의 업무는 역량이 쓰고 있을 때만 남깁니다.
    used = {entry.source for entry in r.entries.values()}
    for x in [x for x in r.experiences.values() if x.goal_id and x.id not in used]:
        del r.experiences[x.id]


def _put_lines(
    s: ReviewService, k: str, x: Experience, goal: Goal | None, lines: list[WorkLine]
) -> None:
    """카드의 줄이 바뀌었으면 업무의 원문을 바꾸고 다시 분석하게 합니다. 앞의 답은 남깁니다."""
    texts = [line.text for line in lines]
    periods = " ".join(sorted({p for line in lines for p in line.periods.split()}))
    quotes = [unit.quote for unit in x.memo_units]
    if texts == quotes and (not quotes or x.said[len(quotes)] == periods):
        return
    entry = s.r.entries[k]
    if entry.status == "SKIPPED" and (len(texts) > len(quotes) or not set(texts) <= set(quotes)):
        # 적지 않기로 한 카드에 줄을 더하면 다시 쓰는 것입니다.
        entry.status = "EDITING"
    # said는 줄, 기간, 답의 순서입니다. 답으로 정정한 줄은 고친 글 그대로 둡니다.
    said = dict(zip(quotes, x.said, strict=False))
    answers = x.said[len(quotes) + 1 :] if quotes else x.said
    lost = set(quotes) - set(texts)
    if x.short_number:
        # 실적을 읽은 줄이 빠지면 실적도 없습니다. 직접 적은 실적은 줄 번호가 없어 남습니다.
        quote = quotes[x.short_number - 1]
        x.short_number = texts.index(quote) + 1 if quote in texts else 0
        if not x.short_number:
            x.actual, x.actual_guessed = "", False
    elif not texts or lost & _chosen_from(x):
        x.actual, x.actual_guessed = "", False
    elif lost and x.actual and not x.analysis:
        # 줄이 먼저 바뀌어 후보를 지웠으면 어느 줄에서 고른 값인지 모르므로 맞는지 묻습니다.
        x.actual_guessed = True
    if not x.actual:
        x.actual_by_user = False
    x.memo_units = [memo_unit(text) for text in texts]
    x.said = [*(said.get(text, text) for text in texts), periods, *answers] if texts else answers
    x.source_quote = "\n".join(texts)
    if s.ai.uses_user_text:
        _fill_goal(x, goal)
        if not goal:
            x.title = cast(Performance, entry).title = ""
    _read_again(s, k, x)


def _chosen_from(x: Experience) -> set[str]:
    """여러 후보에서 고른 실적이나 합계이면 그 후보가 적힌 줄입니다."""
    if not x.actual or not any(_same(x.actual, value) for value in goal_items.choices(x)):
        return set()
    return {x.memo_units[n - 1].quote for n, _ in goal_items.candidates(x) if n}


def _read_again(s: ReviewService, k: str, x: Experience) -> None:
    """줄에서 읽은 것을 비워 다시 분석하게 합니다. 앞의 답은 남깁니다."""
    if x.analysis and not s.ai.uses_user_text:
        # Mock은 이유로 받은 답을 칸에만 남기므로 줄에서 옮긴 칸만 지웁니다.
        for cell in goal_items.WORK_CELLS:
            setattr(x, cell, "")
    x.items, x.actuals, x.analysis = [], [], None
    if s.ai.uses_user_text:
        # AI가 줄과 답에서 읽은 칸은 줄이 바뀌면 다시 읽습니다.
        for cell in goal_items.READ_CELLS:
            setattr(x, cell, "")
        x.empty_response = x.conflict = False
    s._recheck(x)
    if not x.conflict:
        s.render(k, x)
    s.ask_next(k)


def _release(s: ReviewService, k: str) -> None:
    """없어질 성과를 근거로 쓴 역량과 종합을 다시 보게 합니다."""
    for x in s.works(k):
        for key in s._used_by(x):
            # 확정하지 않은 글은 종합에 쓰지 않았습니다.
            if s.r.entries[key].status == "CONFIRMED":
                s.invalidate(key)


# 실적과 카드


def set_actual(s: ReviewService, k: str, value: str) -> None:
    """실적을 고치거나 후보를 고릅니다. 줄의 옛 수치를 바꿨을 때만 다시 분석합니다."""
    e = s.r.entries[k]
    x = s.r.experiences.get(e.source)
    if k not in s.r.slots or not x or not (x.goal_id and x.goal and x.memo_units):
        raise ValueError("목표값과 한 일이 있는 성과에만 실적을 적을 수 있습니다.")
    number = read_typed(_screened(s, value), x.unit) if value.strip() else ""
    if number is None:
        unit = f" 단위는 {x.unit}입니다." if x.unit else ""
        raise ValueError(f"실적에는 숫자만 적어 주세요.{unit}")
    before = x.model_copy()
    # 보이는 값과 같으면 확인이나 고르기이므로 줄을 바꾸지 않습니다.
    seen = [v for v in (x.actual, *goal_items.choices(x)) if v and number and _same(v, number)]
    replaced = not seen and _replace_actual(s, x, number)
    if seen:
        number = seen[0]
        if number != x.actual:
            x.short_number = next((n for n, r in goal_items.candidates(x) if r.value == number), 0)
    elif not replaced:
        x.short_number = 0
    x.actual, x.actual_guessed, x.actual_by_user = number, False, True
    if e.status == "SKIPPED":
        e.status = "EDITING"
    if replaced or x.conflict:
        # 수치가 충돌한 카드는 적은 실적으로 다시 읽습니다.
        x.conflict = False
        _read_again(s, k, x)
    else:
        _write_judgement(s, x, before)
        s.ask_next(k)
    # '두 시간 반'처럼 앱이 읽지 못한 줄도 바꾸지 못한 것입니다.
    kept = bool(before.short_number) and not replaced
    if number and not seen and (kept or goal_items.still_says(x, before.actual)):
        _notify(s, NOT_REPLACED)


def _same(value: str, other: str) -> bool:
    return Decimal(value.replace(",", "")) == Decimal(other.replace(",", ""))


def _replace_actual(s: ReviewService, x: Experience, number: str) -> bool:
    """실적을 읽은 줄이나 답의 옛 수치를 바꿉니다.

    확인을 기다리던 값이거나, 후보가 여럿이거나, 같은 수가 든 답이 여럿이면 어느 것이 실적인지 몰라 그대로 둡니다."""
    if not number or x.actual_guessed or len(goal_items.candidates(x)) > 1:
        return False
    n, units = x.short_number, len(x.memo_units)
    places = [n - 1] if n else range(units + 1, len(x.said))
    said = [goal_items.renumbered(x, t, number) if i in places else t for i, t in enumerate(x.said)]
    if sum(new != old for new, old in zip(said, x.said, strict=True)) != 1:
        return False
    x.said = said
    if n:
        line = [line for line in s.r.lines if line.place == x.goal_id][n - 1]
        line.text = goal_items.renumbered(x, line.text, number)
        x.memo_units[n - 1] = memo_unit(line.text)
        x.source_quote = "\n".join(unit.quote for unit in x.memo_units)
    return True


def _gap(x: Experience) -> tuple[str, str]:
    """미달한 카드의 차이와 어느 쪽인지입니다('0.5시간', '많'). 차이가 없으면 비어 있습니다."""
    goal, actual, unit = cast(tuple[float, float, str], shortfall_values(x))
    gap = Decimal(str(actual)) - Decimal(str(goal))
    if not gap:
        return "", ""
    # 비율끼리의 차이는 %p입니다.
    unit = "%p" if unit == "%" else unit
    return f"{abs(gap).normalize():,f}{unit}", "많" if gap > 0 else "적"


def question(x: Experience, gap: str, *, downward: bool) -> str:
    """목표와 실적을 짚어 이유와 계획을 묻는 문장입니다. 다른 질문이면 비어 있습니다."""
    if gap not in ("원인", "계획") or not is_shortfall(x):
        return ""
    target, actual = shortfall.card_values(x)
    if gap == "계획":
        target += "을" if target[-1] in "상만" else "를"
        if downward:
            return f"다음에 {target} 맞추려고 피평가자가 밝힌 계획은 무엇인가요?"
        return f"다음에 {target} 맞추려면 무엇을 바꾸실 계획인가요?"
    difference, side = _gap(x)
    missed = "목표를 이루지 못한"
    if difference:
        missed = f"목표보다 {difference} {'많았던' if side == '많' else '적었던'}"
    ask = "이유로 확인하신 사실은" if downward else "이유는"
    who = "피평가자의 실적이 " if downward else ""
    return f"목표는 {target}인데 실적은 {actual}입니다. {who}{missed} {ask} 무엇인가요?"


def _gap_text(x: Experience) -> str:
    judged = outcome(x)
    if judged != "미달":
        return "목표를 이뤘습니다" if judged else ""
    difference, side = _gap(x)
    if not difference:
        return "목표값과 같아 목표를 이루지 못했습니다"
    return f"목표보다 {difference} {side}습니다"


def _rate_text(x: Experience) -> str:
    """낮을수록 좋은 목표의 달성률은 사람마다 계산이 달라 보여 주지 않습니다."""
    rate = achievement_rate(x)
    if not rate or x.direction not in ("이상", "초과") or not rate["goal"]:
        return ""
    # 반올림한 100%가 미달과 함께 나오지 않게 합니다.
    value = min(rate["rate"], 99.9) if rate["shortfall"] and x.direction == "이상" else rate["rate"]
    return f"달성률 {Decimal(str(value)).normalize():,f}%"


def _notes(x: Experience) -> list[str]:
    notes = []
    if goals := goal_items.other_goals(x):
        only_new = ". 초안에는 고친 목표만 썼습니다" if goal_items.drops_old_goal(x) else ""
        written = shortfall.with_josa(", ".join(goals))
        notes.append(f"메모에는 목표가 {written} 적혀 있습니다{only_new}")
    if actuals := goal_items.other_actuals(x):
        notes.append(f"한 일에는 실적이 {shortfall.with_josa(', '.join(actuals))} 적혀 있습니다")
    if goal_items.claim_dropped(x):
        if is_shortfall(x):
            notes.append(CLAIM_NOTE)
        else:
            notes.append(CLAIM_OFF_GOAL if x.off_goal else CLAIM_WAITS)
    return notes


def cards(s: ReviewService) -> dict[str, dict]:
    """화면이 받는 성과별 카드입니다. 칸은 web/src/api.ts의 Card와 같습니다."""
    goals = {goal.id: goal for goal in s.r.goals}
    found = {}
    for k in s.r.slots:
        x = s.r.experiences.get(s.r.entries[k].source)
        if not x or not x.goal_id:
            continue
        goal = goals.get(x.goal_id)
        # 목표값이 없으면 견줄 실적도 없습니다.
        actual = x.actual if x.goal else ""
        lines = [line for line in s.r.lines if line.place == x.goal_id]
        views = goal_items.view(x, downward=s.downward)
        found[k] = {
            "goal_id": x.goal_id,
            "goal_text": goal_text(goal) if goal else "",
            "outcome": outcome(x),
            "gap_text": _gap_text(x),
            "rate_text": _rate_text(x),
            "actual": actual,
            "unit": x.unit,
            "actual_guessed": bool(actual) and x.actual_guessed,
            "needs_actual": bool(x.goal) and not actual,
            "actual_hint": goal_items.actual_hint(x),
            "choices": [
                {"value": value, "label": label} for value, label in goal_items.choices(x).items()
            ],
            "notes": _notes(x),
            "lines": [{"id": line.id, **v} for line, v in zip(lines, views, strict=True)],
        }
    return found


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
