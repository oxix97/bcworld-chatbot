"""메모를 목표별 구간과 원문 단위로 나눕니다(#289). AI를 부르지 않습니다."""

import re
from collections.abc import Collection
from dataclasses import dataclass, field

from ..domain.models import GOAL_NAME_MAX, LINE_TEXT_MAX, OFF_GOAL
from ..policies import ai_grounding
from ..policies.writing import _HADA_STEM
from .schemas import MemoUnit
from .splitter import (
    _ACTUAL_LINE_RE,
    _BULLET_RE,
    _COLON_RE,
    _GOAL_LINE_RE,
    _OFF_GOAL_HEAD_RE,
    _SENTENCE_END_RE,
    _collapse_ws,
    _goal_periods,
    _in_quote,
    _is_header,
    _is_inline_goal,
    _is_non_work,
    _split_goal_line,
    memo_title,
)

# '성과 1. 이름', '[성과 1] 이름', '목표 1. 이름'이나 번호만 적은 '성과 1'입니다.
_TITLE_LINE_RE = re.compile(
    r"^(?:\[\s*성과\s?\d{1,2}\s*\]\s*:?|(?:성과|목표)\s?\d{1,2}(?:\s*[.:)]|\s*$))\s*(.*)$"
)
# '1분기', '2026년 상반기 실적', '3월 업무'처럼 기간만 적은 소제목입니다.
_PERIOD_LINE_RE = re.compile(
    r"\W*((?:\d{4}년\s*)?(?:[1-4](?:\s?(?:분기)?\s*[~-]\s*[1-4])?\s?분기|상반기|하반기"
    r"|\d{1,2}(?:월?\s*[~-]\s*\d{1,2})?월))(?:\s*(?:(?:주요|핵심|담당)\s+)?(?:업무|실적|성과))?\W*"
)
_PERIOD_KIND_RE = re.compile(r"분기|반기|월")
# splitter._BULLET_RE는 목표 없는 메모도 함께 쓰므로, 목표로 나눌 때만 더 읽는 글머리표입니다.
_MORE_BULLETS_RE = re.compile(r"^[–▪○■□]\s+")
_CIRCLED_BULLET_RE = re.compile(r"^[①-⑳]\s*")
# 미달한 업무 다음 줄에 이어 적은 원인, 대응, 계획입니다.
_REASON_LINE_RE = re.compile(r"(?:원인|대응|대책|조치|(?:(?:향후|개선)\s*)?계획)\s*:")
# 수치를 가린 '목표 [N]명 중 [N]명'이나 '40명 중 28명'입니다.
_OUT_OF_RE = re.compile(r"목표|[\d\]]\s*[가-힣]{0,3}\s*(?:중|가운데)\s.*[\d\[]")
_GREETING_RE = re.compile(
    r"(?:안녕하(?:세요|십니까)|(?:늘\s)?감사(?:합|드립)니다|수고(?:하세요|하십니다|하셨습니다)"
    r"|잘\s?부탁(?:드립|합)니다)\W*"
)
# 글머리표 없는 메모의 제목 줄 끝말입니다. '상반기 업무 정리'처럼 기간 바로 뒤에 올 때만 제목인 말과,
# '연간 운영 성과'처럼 앞말과 상관없이 제목인 말, '2026년 상반기'처럼 연도와 함께 끝나는 기간입니다.
_PERIOD_TITLE_RE = re.compile(
    r"(\S+)\s+(?:(?:주요|핵심|담당)\s+)?(?:업무|실적|성과)(?:\s*(?:정리|기록|보고서?|요약|메모|내역|현황))?$"
)
_TITLE_END_RE = re.compile(
    r"(?:실적|성과)$|(?<!\d)\d{4}년(?:\s*(?:[1-4]\s?분기|[상하]반기|연간))?$"
)
# 글머리표 메모에서 글머리표 없이 적은 업무의 끝말입니다. '업무 정리', '실적 정리'는 제목입니다.
_WORK_END_RE = re.compile(
    rf"\S\s*(?:{_HADA_STEM.pattern}|(?:확보|지원|교육|개발|기획|발송|답변|모집|개편|신설|설치|통합|이전|전환"
    r"|절감|단축|처리|응대|접수|구매|구입|등록|진행|실시|수행|참여|폐기|회수|이관|연동|완료|해결)$)"
)
_TITLE_WORK_RE = re.compile(r"(?:업무|실적|성과)\s*[가-힣]+$")


@dataclass
class GoalSection:
    name: str  # 목표 이름입니다. 번호만 적은 성과는 비어 있습니다.
    units: list[MemoUnit]
    periods: str  # 머리말과 목표 줄 이름표에 적은 기간입니다.


@dataclass
class GoalMemo:
    sections: list[GoalSection]  # 적은 순서입니다.
    rest: str  # 목표 위 업무와 목표 외 업무입니다(머리말 포함). 업무가 없으면 비어 있습니다.


@dataclass
class _Work:
    indent: int
    lines: list[str]
    raws: list[str]
    counts: bool = True  # 머리말과 업무 외 줄은 거짓입니다.
    bulleted: bool = False


@dataclass
class _Section:
    name: str
    own: set[str]  # 목표 줄에 적은 기간입니다.
    above: set[str]  # 머리말과 목표 위의 소제목에 적은 기간입니다.
    key: str  # 같은 목표를 합칠 때 씁니다. 이름 없는 성과끼리는 합치지 않습니다.
    works: list[_Work] = field(default_factory=list)
    continued: bool = False  # 목표 안에서 기간이 바뀌어 나눈 구간입니다.

    @property
    def periods(self) -> set[str]:
        return self.own | self.above


def _split_title_line(line: str) -> tuple[str | None, str]:
    """성과 제목 줄을 (이름, 뒤에 이어 쓴 업무)로 나눕니다. 제목이 아니면 (None, 줄)입니다."""
    if not (match := _TITLE_LINE_RE.match(_BULLET_RE.sub("", line))):
        return None, line
    if not match[1]:
        return "", ""
    # 이미 한 일이나 실적을 적은 줄인지는 목표 줄과 같은 기준으로 봅니다.
    for title in (match[1], f"목표: {match[1]}"):
        name, work = _split_goal_line(title)
        if name is not None:
            return name, work
    return None, line


def _split_line(line: str) -> tuple[str | None, str]:
    name, work = _split_goal_line(line)
    return (name, work) if name is not None else _split_title_line(line)


def _is_bulleted(lines: list[str]) -> bool:
    return any(_BULLET_RE.match(work) for work in (_split_line(line)[1] for line in lines))


def _is_heading(line: str, total: int, bulleted: bool, *, first: bool) -> bool:
    """업무가 아니라 머리말이나 소제목이면 참입니다."""
    if bulleted and not _TITLE_WORK_RE.search(line) and _WORK_END_RE.search(line):
        return False
    if bulleted and first and _is_header(line, total):
        return True
    if (
        _BULLET_RE.match(line)
        or ":" in line
        or ai_grounding.quantities(line)
        or _SENTENCE_END_RE.search(line)
    ):
        return False
    # 글머리표가 없으면 애매한 줄은 업무로 봅니다. 머리말로 잘못 보면 실적이 안내 없이 사라집니다.
    after_period = _PERIOD_TITLE_RE.search(line)
    return bool(
        bulleted
        or _PERIOD_LINE_RE.fullmatch(line)
        or _TITLE_END_RE.search(line)
        or (after_period and ai_grounding.periods(after_period[1]))
    )


def _plain_line(raw: str) -> str:
    return _MORE_BULLETS_RE.sub("- ", raw.strip())


def _memo_lines(text: str) -> list[str]:
    """글자가 있는 줄입니다. 인사말뿐인 줄은 뺍니다."""
    return [
        line.rstrip()
        for line in text.splitlines()
        if re.search(r"\w", line)
        and not _GREETING_RE.fullmatch(_BULLET_RE.sub("", _plain_line(line)))
    ]


def _is_number_goal(line: str, name: str, below: str) -> bool:
    """이름 없이 '목표: 50명'처럼 수치만 적은 목표면 참입니다."""
    if not _GOAL_LINE_RE.match(name):  # 수치뿐이면 줄 전체가 이름입니다.
        return False
    label = name.split("목표", 1)[0]
    for period in (ai_grounding._PERIOD, ai_grounding._MORE_PERIODS):
        label = period.sub("", label)
    # '매출 목표: 30억' 아래에 글머리표 업무가 이어지면 이름이 있는 목표의 제목입니다.
    heads = not _BULLET_RE.match(line) and _BULLET_RE.match(below)
    return not (heads and re.search(r"\w", label))


def _next_periods(old: set[str], line: str) -> set[str]:
    """다음 기간 소제목이 나온 뒤의 기간입니다. 앞의 분기, 반기, 월은 빼고 연도는 남깁니다."""
    new = ai_grounding.periods(line)
    if not new:
        return old
    year = any(p.endswith("년") for p in new)
    return new | {
        p for p in old if not (_PERIOD_KIND_RE.search(p) or (year and p.endswith("년")))
    }


def _is_short(work: _Work) -> bool:
    """목표에 못 미친 업무이면 참입니다. 수치로 알 수 없으면 미달을 말하는 표현을 봅니다."""
    text = " ".join(work.lines)
    if results := ai_grounding.goal_results(text):
        return any(result.missed for result in results)
    return bool(ai_grounding.SHORT_WORDS.search(text) and _OUT_OF_RE.search(text))


def memo_unit(quote: str) -> MemoUnit:
    colon = _COLON_RE.match(quote)
    return MemoUnit(name=colon[1].strip() if colon else memo_title(quote), quote=quote)


def goal_sections(text: str) -> GoalMemo | None:
    """메모를 목표마다 나눕니다. 목표가 없거나 어느 업무의 목표인지 알 수 없으면 None입니다."""
    raws = _memo_lines(text)
    lines = [_plain_line(raw) for raw in raws]
    bulleted = _is_bulleted(lines)
    above: set[str] = set()  # 머리말과 목표 위의 소제목에 적은 기간
    group: set[str] = set()  # '올해 목표:'처럼 아래 목표를 묶는 줄의 기간
    rest: list[_Work] = []
    sections: list[_Section] = []
    current: _Section | None = None  # 새 업무를 담을 목표입니다. 없으면 rest에 담습니다.
    bucket = home = rest  # 새 업무를 담을 곳, 바로 위 업무가 든 곳
    work: _Work | None = None  # 바로 위 업무
    above_goals = True
    period, period_indent = "", 0  # 기간만 적은 줄과 그 아래 첫 업무의 들여쓰기
    after_title = False  # 바로 위가 이름만 적은 '성과 1' 줄

    def add_section(name: str, periods: set[str]) -> _Section:
        key = _collapse_ws(name) or f"\n{len(sections)}"
        sections.append(_Section(name, periods | group, above, key))
        return sections[-1]

    for i, (raw, line) in enumerate(zip(raws, lines, strict=True)):
        indent = len(raw) - len(raw.lstrip())
        below = lines[i + 1] if i + 1 < len(lines) else ""
        name, body = _split_goal_line(line)
        titled = name is None
        if titled:
            name, body = _split_title_line(line)
        joins, after_title = after_title, False
        plain = _BULLET_RE.sub("", body)
        inside = bool(work and indent > work.indent)

        if name is not None and not titled:
            only_number = _is_number_goal(line, name, below)
            if work and (
                _is_inline_goal(line, below, bulleted)
                or (
                    only_number
                    and (inside or (work.bulleted and not _BULLET_RE.match(line)))
                )
            ):
                # 업무에 이어 적은 목표와 실적은 그 업무의 미달 내용입니다.
                work.lines.append(line)
                work.raws.append(raw)
                continue
            if (
                only_number
                and (any(w.counts for w in bucket) or _ACTUAL_LINE_RE.search(_BULLET_RE.sub("", below)))
            ) or (work and re.search(r"\d", name) and _is_inline_goal(line, below, not bulleted)):
                return None

        if name is not None:
            above_goals = False
            periods = _goal_periods(line)
            if joins and not (titled and _BULLET_RE.sub("", line).lstrip("[ ").startswith("성과")):
                # '성과 1' 바로 아래의 목표 줄은 같은 제목입니다.
                sections[-1].name = name or sections[-1].name
                sections[-1].key = _collapse_ws(name) or sections[-1].key
                sections[-1].own |= periods
            elif inside and not body:
                # 업무 아래 들여 쓴 목표는 그 업무에만 적용합니다.
                assert work
                home.pop()
                home = add_section(name, periods).works if name else rest
                home.append(work)
                continue
            elif name or titled:
                current = add_section(name, periods)
                bucket = current.works
                after_title = titled and not body
            else:
                group = periods
                current, bucket = None, rest
                rest.append(_Work(indent, [line], [raw], counts=False))
            work, period = None, ""
            if not body:
                continue
        elif _OFF_GOAL_HEAD_RE.fullmatch(plain):
            above_goals = False
            current, bucket, work, period = None, rest, None, ""
            continue
        elif not inside and (heading := _PERIOD_LINE_RE.fullmatch(plain)):
            kind = _PERIOD_KIND_RE.search(heading[1])
            heads_goal = _split_line(below)[0] is not None
            if heads_goal or (
                not _BULLET_RE.match(line)
                and (current is None or any(kind and kind[0] in p for p in above))
            ):
                if (
                    heads_goal
                    or current is None
                    or next(s.works for s in reversed(sections) if not s.continued)
                ):
                    # 목표 위의 기간은 다음 기간이 나올 때까지의 목표와 목표 외 업무에 적용합니다.
                    # 목표 이름 바로 아래에서 나눈 기간은 그 목표에만 적용합니다.
                    above = _next_periods(above, heading[1])
                    rest.append(_Work(indent, [line], [raw], counts=False))
                if current and not heads_goal:
                    current = _Section(
                        current.name,
                        current.own,
                        _next_periods(current.above, heading[1]),
                        current.key,
                        continued=True,
                    )
                    sections.append(current)
                    bucket = current.works
                work, period = None, ""
                continue
            if current:
                period, period_indent, work = heading[1], -1, None
                continue
        elif (
            above_goals
            and not inside
            and _is_heading(line, len(lines), bulleted, first=i == 0)
        ):
            above = _next_periods(above, line)
            rest.append(_Work(indent, [line], [raw], counts=False))
            work = None
            continue

        if work and (
            indent > work.indent
            or (
                _is_short(work)
                if _REASON_LINE_RE.match(plain)
                else work.bulleted and not _BULLET_RE.match(body)
            )
        ):
            work.lines.append(body)
            work.raws.append(raw)
        else:
            if period_indent < 0:
                period_indent = indent
            elif indent < period_indent:
                period = ""
            work = _Work(
                indent,
                [f"{period} {plain}" if period else plain],
                [raw if name is None else body],
                counts=not _is_non_work(body),
                bulleted=bool(_BULLET_RE.match(body)),
            )
            bucket.append(work)
            home = bucket

    # 목표 바로 아래에서 기간을 나누면 첫 구간은 비어 있습니다.
    split_goals = {s.key for s in sections if s.continued and s.works}
    if not sections or not all(s.works or s.continued or s.key in split_goals for s in sections):
        return None
    merged: dict[str, list[_Section]] = {}
    for s in sections:
        if s.works:
            merged.setdefault(s.key, []).append(s)
    return GoalMemo(
        sections=[_merge(same) for same in merged.values()],
        rest="\n".join(raw for w in rest for raw in w.raws)
        if any(w.counts for w in rest)
        else "",
    )


def _merge(same: list[_Section]) -> GoalSection:
    """같은 목표를 하나로 합칩니다. 서로 다른 기간은 그 기간의 원문 앞에만 붙입니다."""
    shared = set.intersection(*(s.periods for s in same))
    for s in same:
        for work in s.works:
            if own := s.periods - shared - ai_grounding.periods(work.lines[0]):
                work.lines[0] = f"{' '.join(sorted(own))} {work.lines[0]}"
    units = [memo_unit("\n".join(w.lines)) for s in same for w in s.works]
    return GoalSection(same[0].name, units, " ".join(sorted(shared)))


def unused_lines(text: str, quotes: list[str]) -> list[str]:
    """AI가 어느 업무에도 넣지 않은 업무 줄입니다. 목표, 제목, 인사말, 업무 외 기록은 뺍니다."""
    lines = [_plain_line(line) for line in _memo_lines(text)]
    bulleted = _is_bulleted(lines)
    quoted = [_collapse_ws(q) for quote in quotes for q in quote.splitlines() if q.strip()]
    found = []
    for i, line in enumerate(lines):
        body = _split_line(line)[1]
        plain = _BULLET_RE.sub("", body)
        if (
            not body
            or _OFF_GOAL_HEAD_RE.fullmatch(plain)
            or _PERIOD_LINE_RE.fullmatch(plain)
            or _is_non_work(plain)
            or _is_heading(body, len(lines), bulleted, first=i == 0)
            # AI의 인용에는 글머리표가 있을 수도, 없을 수도 있습니다.
            or _in_quote(_collapse_ws(body), quoted)
            or _in_quote(_collapse_ws(plain), quoted)
        ):
            continue
        found.append(plain)
    return found


# 목표 목록이 있는 리뷰에 붙여넣은 한 일(#306)


@dataclass
class WorkPart:
    goal: str  # 바로 위 목표 줄의 이름입니다. 목표 외 업무 제목 아래면 OFF_GOAL이고, 모르면 비어 있습니다.
    text: str  # 아래에 줄이 없는 목표면 비어 있습니다.
    periods: str  # 머리말과 목표 줄 이름표에 적은 기간 가운데 text에 없는 것입니다.
    is_work: bool  # 머리말, 인사말, 업무 외 줄은 거짓입니다.


@dataclass
class _Span:
    """기간 소제목과, 그 아래 줄에 적용하는 기간입니다."""

    name: str
    periods: set[str]
    indent: int
    part: WorkPart
    nested: bool | None = None  # 아래 줄을 들여 썼는지입니다. 아래 줄을 보기 전에는 모릅니다.


def goal_key(text: str) -> str:
    """메모의 목표 줄과 목록의 목표를 견줄 때 쓰는 이름입니다."""
    return _collapse_ws(_split_line(text.strip())[0] or text).strip("*.:[] ")


def _whole_goal_line(line: str) -> tuple[str | None, str]:
    """목표 줄을 (이름, 뒤에 이어 쓴 업무)로 나눕니다. 너무 긴 이름은 자르지 않고 줄 전체를 씁니다."""
    name, body = _split_line(line)
    if name and len(name) >= GOAL_NAME_MAX:
        plain = _BULLET_RE.sub("", line)
        match = _GOAL_LINE_RE.match(plain) or _TITLE_LINE_RE.match(plain)
        return (match[match.lastindex or 0] if match else plain).strip(), ""
    return name, body


def _only_letters(text: str) -> str:
    return re.sub(r"\W", "", text)


def work_parts(text: str, known: Collection[str] = ()) -> list[WorkPart]:
    """한 일을 적은 순서대로 한 줄씩 나눕니다. goal_sections와 달리 어떤 줄도 버리지 않습니다.

    known은 목록에 있는 목표의 goal_key입니다."""
    rows = [(raw, bool(re.search(r"\w", raw))) for raw in text.splitlines()]
    raws = [raw for raw, has_text in rows if has_text]
    after_blank = [
        i > 0 and not rows[i - 1][1] for i, (_, has_text) in enumerate(rows) if has_text
    ]
    lines = [_CIRCLED_BULLET_RE.sub("- ", _plain_line(raw)) for raw in raws]
    bulleted = _is_bulleted(lines)
    headings = [_PERIOD_LINE_RE.fullmatch(_BULLET_RE.sub("", line)) for line in lines]
    parts: list[WorkPart] = []
    joined_headings: list[WorkPart] = []  # 아래 줄에 붙여 따로 남기지 않을 기간 소제목
    goal = ""
    above_goals = True
    above: set[str] = set()  # 머리말에 적은 기간
    own: set[str] = set()  # 목표 줄에 적은 기간
    group: set[str] = set()  # '올해 목표:'처럼 아래 목표를 묶는 줄의 기간
    span: _Span | None = None
    outer: _Span | None = None  # 목표가 바뀌어도 이어지는 기간 소제목
    work: WorkPart | None = None  # 바로 위 업무
    work_indent, work_bulleted = 0, False
    after_target = False  # 바로 위가 업무에 이어 적은 '목표: 50명'

    def add(text: str, *, is_work: bool) -> WorkPart:
        applied = above | own | (span.periods if span else set())
        periods = " ".join(sorted(applied - ai_grounding.periods(text)))
        parts.append(WorkPart(goal, text, periods, is_work))
        return parts[-1]

    for i, (raw, line) in enumerate(zip(raws, lines, strict=True)):
        indent = len(raw) - len(raw.lstrip())
        plain = _BULLET_RE.sub("", line)
        below = lines[i + 1] if i + 1 < len(lines) else ""
        inside = bool(work and indent > work_indent)
        if _GREETING_RE.fullmatch(plain):
            add(plain, is_work=False)
            continue
        if span:
            if span.nested is None:
                span.nested = indent > span.indent
            elif span.nested and indent <= span.indent:
                span = outer = None

        name, body = _whole_goal_line(line)
        is_known = goal_key(name or plain) in known
        if (
            name is None
            and is_known
            and not _BULLET_RE.match(line)
            and (_BULLET_RE.match(below) or line.endswith((":", "]")))
        ):
            # 이름표 없이 목표 이름만 적은 소제목입니다.
            name, body = plain, ""
        is_target = False
        if name and not is_known:
            is_target = _is_number_goal(line, name, below) or (
                work is not None
                and _is_inline_goal(line, below, bulleted or bool(re.search(r"\d", name)))
            )
        if is_target:
            # '목표: 50명'은 새 목표가 아니라 바로 위 업무의 내용입니다.
            name, body = None, line

        if name is not None:
            if name:
                # 아래에 줄이 없는 목표도 남깁니다. 줄이 있으면 마지막에 뺍니다.
                parts.append(WorkPart(name, "", "", False))
            if name and inside and not body and work:
                # 업무 아래 들여 쓴 목표는 그 업무에만 적용합니다.
                work.goal = name
                continue
            above_goals = False
            work, span = None, outer
            goal = name
            if name:
                own = _goal_periods(line) | group
            else:
                group = own = _goal_periods(line)
                add(plain, is_work=False)
            if not body:
                continue
            plain = body
        elif _OFF_GOAL_HEAD_RE.fullmatch(plain):
            work, span, own = None, outer, set()
            goal = OFF_GOAL if "목표" in plain or not above_goals else ""
            add(plain, is_work=False)
            continue
        elif not inside and (heading := headings[i]):
            part = add(plain, is_work=False)
            work = None
            is_bare = _only_letters(plain) == _only_letters(heading[1])
            if i == 0 and not is_bare and sum(map(bool, headings)) == 1:
                # '2026년 상반기 실적' 하나뿐이면 메모 전체의 제목입니다.
                above = _next_periods(above, plain)
                continue
            before = outer.periods if outer else set()
            span = _Span(heading[1], _next_periods(before, heading[1]), indent, part)
            kind = _PERIOD_KIND_RE.search(heading[1])
            # 목표 위, 목표 줄 바로 위, 앞 소제목과 단위(분기, 반기, 월)가 같은 소제목은 다음 목표에도 이어집니다.
            if (
                not goal
                or _split_line(below)[0] is not None
                or (kind and any(kind[0] in p for p in before))
            ):
                outer = span
            continue
        elif (
            above_goals
            and not inside
            and len(lines) > 1
            and (after_blank[i] or not (work and work_bulleted))
            and _is_heading(line, len(lines), bulleted, first=i == 0)
        ):
            add(plain, is_work=False)
            above = _next_periods(above, plain)
            work = None
            continue

        joins = (
            inside
            or is_target
            or _REASON_LINE_RE.match(plain)
            or (after_target and _ACTUAL_LINE_RE.search(plain))
            or (work_bulleted and not _BULLET_RE.match(body))
        )
        after_target = is_target
        if work and joins and len(work.text) + len(body) < LINE_TEXT_MAX:
            work.text += f"\n{body}"
            continue
        # 앞에 붙이면 한 줄의 한도를 넘는 긴 줄에는 기간을 periods에만 둡니다.
        if span and len(span.name) + len(plain) < LINE_TEXT_MAX:
            named = ai_grounding.periods(span.name)
            if not named or not named <= ai_grounding.periods(plain):
                plain = f"{span.name} {plain}"
            if _only_letters(span.part.text) == _only_letters(span.name):
                joined_headings.append(span.part)
        work = add(plain, is_work=not _is_non_work(body))
        work_indent, work_bulleted = indent, bool(_BULLET_RE.match(body))

    # 내용이 같은 다른 항목까지 빠지지 않게 ==이 아니라 is로 견줍니다.
    parts = [part for part in parts if not any(part is joined for joined in joined_headings)]
    with_lines = {part.goal for part in parts if part.text}
    return [part for part in parts if part.text or part.goal not in with_lines]
