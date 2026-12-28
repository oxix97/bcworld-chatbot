"""목표 단위 성과의 원문 단위와 세부 실적을 읽어 초안을 만들고 빠진 것을 찾습니다(#289).

said의 자리는 [*원문 단위, 기간, *답]입니다. 번호 n의 원문은 늘 said[n-1]입니다."""

import re
from collections import Counter
from collections.abc import Iterable

from ..ai.schemas import Draft, WorkItem
from ..domain.models import Experience
from . import safety, shortfall
from .ai_grounding import (
    _CORRECTING,
    _MORE_PERIODS,
    Quantity,
    _plain,
    _sentences,
    quantities,
)
from .grounding import _PERIOD, LIST_MARK
from .questions import is_shortfall
from .writing import closed, formal, unique_sentences

QUOTE_MAX = 40
_BRACKET = re.compile(r"\[[^\[\]\n]{1,12}\]")
_GOAL_LABEL = re.compile(r"\[\s*(?:목표|성과)\s*(?:[A-Za-z]|\d{1,2})?\s*\]")
_DATE = re.compile(r"\d{1,2}월\s*\d{1,2}일(?:\s*[~-]\s*\d{1,2}일)?")

# {번호: (실적 문장, 코멘트 문장)}
Texts = dict[int, tuple[str, str]]


def used(x: Experience) -> list[WorkItem]:
    """있는 번호만, 번호마다 먼저 나온 세부 실적 하나를 번호 순서로 돌려줍니다."""
    first: dict[int, WorkItem] = {}
    for item in x.items:
        if 1 <= item.number <= len(x.memo_units):
            first.setdefault(item.number, item)
    return [first[number] for number in sorted(first)]


def shared_text(x: Experience) -> str:
    """모든 번호가 함께 근거로 쓰는 글입니다: 기간, 사용자의 답, 기여."""
    return "\n".join(filter(None, (*x.said[len(x.memo_units) :], *x.unread, x.contribution)))


def source_of(x: Experience, number: int) -> str:
    """그 번호의 문장과 대조할 글입니다. 다른 번호의 원문은 넣지 않습니다."""
    return "\n".join(filter(None, (x.said[number - 1], shared_text(x))))


# 초안


def _texts(x: Experience, *, downward: bool = False) -> Texts:
    """초안에 쓸 문장을 쓰는 순서대로 돌려줍니다. 미달을 적은 원문이 먼저입니다."""
    texts: Texts = {}
    if is_shortfall(x):
        d = shortfall.draft(x, "", downward=downward)
        texts[x.short_number] = (d.achievement, d.body)
    for item in used(x):
        if item.unfinished or item.number in texts:
            continue
        # AI가 문장 하나를 비워도 적은 결과와 행동은 초안에서 빠지지 않게 합니다.
        found, action = closed(item.team_action, item.result), closed(item.action)
        achievement = found and (closed(item.achievement) or found)
        comment = closed(item.comment) or ("" if found else action or closed(item.achievement))
        if x.off_goal:
            facts = source_of(x, item.number)
            achievement = safety.without_goal_claims(achievement, facts, found)
            comment = safety.without_goal_claims(comment, facts, action)
        texts[item.number] = (achievement, unique_sentences(comment, exclude=achievement))
    return texts


def _compose(x: Experience, texts: Texts) -> tuple[str, str]:
    """(주요 실적, 셀프 코멘트)입니다. 원문이 다르면 같은 실적 문장도 지우지 않습니다."""
    achievement = "\n".join(filter(None, (a for a, _ in texts.values())))
    body = " ".join(filter(None, (c for _, c in texts.values())))
    return achievement, body or closed(x.action) or x.facts


def draft(x: Experience, *, downward: bool = False) -> Draft:
    achievement, body = _compose(x, _texts(x, downward=downward))
    title = x.title or (x.analysis.title.strip() if x.analysis else "") or "업무 수행 내역"
    return Draft(title=title, achievement=achievement, body=body)


# 빠진 것


def _dropped(x: Experience, texts: Texts) -> list[int]:
    """초안에 문장이 하나도 없는 원문 번호입니다. 끝나지 않은 일은 뺍니다."""
    unfinished = {item.number for item in used(x) if item.unfinished}
    return [
        n
        for n in range(1, len(x.memo_units) + 1)
        if n not in unfinished and not any(texts.get(n, ()))
    ]


def _has(q: Quantity, others: Iterable[Quantity]) -> bool:
    return any(q.value == o.value and (q.unit == o.unit or not q.unit or not o.unit) for o in others)


def _masks(source: str) -> list[tuple[str, str]]:
    """'[N]건', '[금액]'처럼 가린 값과 바로 뒤의 단위입니다. '[목표 A]'와 줄 첫머리의 '[홍보] '는 이름표입니다."""
    found = []
    for line in source.splitlines():
        for m in _BRACKET.finditer(line):
            # 목표 아래 '1분기' 줄은 그 아래 원문의 앞에 붙어 있습니다.
            before = _MORE_PERIODS.sub("", _PERIOD.sub("", LIST_MARK.sub("", line[: m.start()])))
            after = line[m.end() :]
            if _GOAL_LABEL.fullmatch(m[0]) or (not before.strip() and after[:1].isspace()):
                continue
            number = quantities(f"1{after}")[:1]
            found.append((m[0], number[0].unit if number and number[0].start == 0 else ""))
    # 단위가 있는 자리부터 답의 수치와 짝을 맞춥니다.
    return sorted(found, key=lambda mask: not mask[1])


def missing_values(x: Experience, text: str) -> dict[int, list[str]]:
    """초안에 없는 수치와 가린 값을 {원문 번호: 값}으로 돌려줍니다. 번호 0은 사용자의 답입니다.

    기간, 끝나지 않은 일, 통째로 빠진 원문의 값은 넣지 않습니다."""
    text = _plain(text)
    in_text, texts = quantities(text), _texts(x)
    units = len(x.memo_units)
    answers = [s for answer in x.said[units + 1 :] for s in _sentences(answer)]
    told = [q for s in answers for q in quantities(s)]
    fixes = [q for s in answers if _CORRECTING.search(s) for q in quantities(s)]
    plain_answers = "\n".join(s for s in answers if not _CORRECTING.search(s))

    found: dict[int, list[str]] = {}
    for n, source in (*enumerate(map(_plain, x.said[:units]), 1), (0, plain_answers)):
        own = " ".join(texts.get(n, ()))
        if n and not own.strip():
            continue
        bare = _plain(_DATE.sub(" ", _BRACKET.sub(" ", LIST_MARK.sub("", source))))
        known = quantities(bare)
        # 원문에는 없고 답에서 온 수치입니다. 가린 값이나 정정한 옛 수치의 자리에 쓴 것입니다.
        new = [q for q in quantities(own) if not _has(q, known)]
        filled = [q.unit for q in new if _has(q, told)]
        fixed = {q.unit for q in new if _has(q, fixes)}
        lost = []
        for mask, unit in _masks(source):
            if mask in text:
                continue
            if (hit := next((u for u in filled if unit in ("", u)), None)) is None:
                lost.append(mask)
            else:
                filled.remove(hit)
        lost += [
            bare[q.start : q.end].strip()
            for q in known
            if not _has(q, in_text) and q.unit not in fixed
        ]
        if lost:
            found[n] = list(dict.fromkeys(lost))
    return found


def _written(x: Experience, texts: Texts) -> str:
    return "\n".join((*_compose(x, texts), x.contribution))


def problems(x: Experience, *, downward: bool = False) -> list[str]:
    """AI에 한 번 다시 쓰게 할 이유입니다. 수치가 충돌하면 먼저 맞는 값을 물으므로 비어 있습니다."""
    if x.conflict:
        return []
    texts = _texts(x, downward=downward)
    count, dropped = Counter(item.number for item in x.items), _dropped(x, texts)
    reasons = []
    for n in range(1, len(x.memo_units) + 1):
        if n in dropped or not count[n]:
            reasons.append(f"원문 {n}번의 실적 문장과 코멘트 문장이 모두 비었습니다.")
        elif count[n] > 1:
            reasons.append(f"원문 {n}번이 두 번 나왔습니다. 번호마다 하나만 씁니다.")
    for n, values in missing_values(x, _written(x, texts)).items():
        where = f"원문 {n}번의" if n else "답의"
        reasons += [f"{where} {value}이(가) 문장에 없습니다." for value in values]
    return reasons


def missing_items(x: Experience, text: str) -> list[str]:
    """초안에 넣지 못했다고 화면에 알릴 내용입니다."""
    dropped, lost = _dropped(x, _texts(x)), missing_values(x, text)
    found = []
    for n, unit in enumerate(x.memo_units, 1):
        quote = " ".join(unit.quote.split())
        if len(quote) > QUOTE_MAX:
            quote = f"{quote[: QUOTE_MAX - 1]}…"
        if n in dropped:
            found.append(quote)
        elif n in lost:
            found.append(f"{', '.join(lost[n])} ({quote})")
    if 0 in lost:
        found.append(f"{', '.join(lost[0])} (답변)")
    return found


def view(x: Experience, *, downward: bool = False) -> list[dict]:
    """원문마다 AI가 정리한 문장과 상태입니다."""
    texts = _texts(x, downward=downward)
    dropped, lost = _dropped(x, texts), missing_values(x, _written(x, texts))
    lines = []
    for n, unit in enumerate(x.memo_units, 1):
        text = formal(unique_sentences(" ".join(texts.get(n, ()))))
        if x.analysis is None:
            status = "pending"
        elif n in dropped or n in lost:
            status = "missing"
        else:
            status = "included" if text else "unfinished"
        lines.append(
            {"quote": unit.quote, "text": text, "status": status, "values": lost.get(n, [])}
        )
    return lines
