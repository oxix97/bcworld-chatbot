"""메모를 목표별 구간과 원문 단위로 나눕니다(#289). AI를 부르지 않습니다."""

import re
from dataclasses import dataclass, field

from ..policies import ai_grounding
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
_PERIOD_LINE_RE = re.compile(
    r"\W*(?:\d{4}년\s*)?(?:[1-4]\s?분기|상반기|하반기|\d{1,2}월(?:\s*[~-]\s*\d{1,2}월)?)\W*"
)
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


@dataclass
class _Section:
    name: str
    periods: set[str]
    works: list[_Work] = field(default_factory=list)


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


def _memo_lines(text: str) -> list[str]:
    """글자가 있는 줄입니다. 인사말뿐인 줄은 뺍니다."""
    return [
        line.rstrip()
        for line in text.splitlines()
        if re.search(r"\w", line) and not _GREETING_RE.fullmatch(_BULLET_RE.sub("", line).strip())
    ]


def _unit(work: _Work) -> MemoUnit:
    quote = "\n".join(work.lines)
    colon = _COLON_RE.match(quote)
    return MemoUnit(name=colon[1].strip() if colon else memo_title(quote), quote=quote)


def goal_sections(text: str) -> GoalMemo | None:
    """메모를 목표마다 나눕니다. 목표가 없거나 어느 업무의 목표인지 알 수 없으면 None입니다."""
    raws = _memo_lines(text)
    lines = [raw.strip() for raw in raws]
    bulleted = _is_bulleted(lines)
    header: set[str] = set()  # 머리말의 기간
    group: set[str] = set()  # '올해 목표:'처럼 아래 목표를 묶는 줄의 기간
    rest: list[_Work] = []
    sections: list[_Section] = []
    bucket = home = rest  # 새 업무를 담을 곳, 바로 위 업무가 든 곳
    work: _Work | None = None  # 바로 위 업무
    above_goals = True
    period, period_indent = "", 0  # 기간만 적은 줄과 그 아래 첫 업무의 들여쓰기
    after_title = False  # 바로 위가 이름만 적은 '성과 1' 줄

    for i, (raw, line) in enumerate(zip(raws, lines, strict=True)):
        indent = len(raw) - len(raw.lstrip())
        below = lines[i + 1] if i + 1 < len(lines) else ""
        name, body = _split_goal_line(line)
        titled = name is None
        if titled:
            name, body = _split_title_line(line)
        joins, after_title = after_title, False

        if name is not None and not titled:
            only_amount = bool(_GOAL_LINE_RE.match(name)) and bool(
                _ACTUAL_LINE_RE.search(_BULLET_RE.sub("", below))
            )
            if work and (
                _is_inline_goal(line, below, bulleted)
                or (only_amount and indent > work.indent)
            ):
                # 업무에 이어 적은 목표와 실적은 그 업무의 미달 내용입니다.
                work.lines.append(line)
                work.raws.append(raw)
                continue
            if only_amount or (
                work and re.search(r"\d", name) and _is_inline_goal(line, below, not bulleted)
            ):
                return None

        if name is not None:
            above_goals = False
            periods = _goal_periods(line)
            if joins and not (titled and _BULLET_RE.sub("", line).lstrip("[ ").startswith("성과")):
                # '성과 1' 바로 아래의 목표 줄은 같은 제목입니다.
                sections[-1].name = name or sections[-1].name
                sections[-1].periods |= periods
            elif work and indent > work.indent and not body:
                # 업무 아래 들여 쓴 목표는 그 업무에만 적용합니다.
                home.pop()
                if name:
                    sections.append(_Section(name, periods | group))
                    home = sections[-1].works
                else:
                    home = rest
                home.append(work)
                continue
            elif name or titled:
                sections.append(_Section(name, periods | group))
                bucket = sections[-1].works
                after_title = titled and not body
            else:
                group = periods
                bucket = rest
                rest.append(_Work(indent, [line], [raw], counts=False))
            work, period = None, ""
            if not body:
                continue
        elif _OFF_GOAL_HEAD_RE.fullmatch(_BULLET_RE.sub("", line)):
            above_goals = False
            bucket, work, period = rest, None, ""
            continue
        elif (
            above_goals
            and not (work and indent > work.indent)
            and _is_heading(line, len(lines), bulleted, first=i == 0)
        ):
            header |= ai_grounding.periods(line)
            rest.append(_Work(indent, [line], [raw], counts=False))
            work = None
            continue

        if work and indent > work.indent:
            work.lines.append(body)
            work.raws.append(raw)
        elif bucket is not rest and _PERIOD_LINE_RE.fullmatch(_BULLET_RE.sub("", body)):
            period, period_indent = _BULLET_RE.sub("", body).strip(), -1
            work = None
        elif work and bulleted and not _BULLET_RE.match(body):
            work.lines.append(body)
            work.raws.append(raw)
        else:
            if period_indent < 0:
                period_indent = indent
            elif indent < period_indent:
                period = ""
            quote = _BULLET_RE.sub("", body)
            work = _Work(
                indent,
                [f"{period} {quote}" if period else quote],
                [raw if name is None else body],
                counts=not _is_non_work(body),
            )
            bucket.append(work)
            home = bucket

    if not sections or not all(s.works for s in sections):
        return None
    merged: dict[str, _Section] = {}
    for n, s in enumerate(sections):
        # 이름 없는 성과끼리는 합치지 않습니다.
        same = merged.setdefault(_collapse_ws(s.name) or f"\n{n}", s)
        if same is not s:
            same.works += s.works
            same.periods |= s.periods
    return GoalMemo(
        sections=[
            GoalSection(
                s.name, [_unit(w) for w in s.works], " ".join(sorted(s.periods | header))
            )
            for s in merged.values()
        ],
        rest="\n".join(raw for w in rest for raw in w.raws)
        if any(w.counts for w in rest)
        else "",
    )


def unused_lines(text: str, quotes: list[str]) -> list[str]:
    """AI가 어느 업무에도 넣지 않은 업무 줄입니다. 목표, 제목, 인사말, 업무 외 기록은 뺍니다."""
    lines = [line.strip() for line in _memo_lines(text)]
    bulleted = _is_bulleted(lines)
    quoted = [_collapse_ws(q) for quote in quotes for q in quote.splitlines() if q.strip()]
    found = []
    for i, line in enumerate(lines):
        body = _split_line(line)[1]
        plain = _BULLET_RE.sub("", body)
        if not (
            not body
            or _OFF_GOAL_HEAD_RE.fullmatch(plain)
            or _PERIOD_LINE_RE.fullmatch(plain)
            or _is_non_work(plain)
            or _is_heading(body, len(lines), bulleted, first=i == 0)
            # AI의 인용에는 글머리표가 있을 수도, 없을 수도 있습니다.
            or _in_quote(_collapse_ws(body), quoted)
            or _in_quote(_collapse_ws(plain), quoted)
        ):
            found.append(plain)
    return found
