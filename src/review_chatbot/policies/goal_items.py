"""목표 단위 성과의 원문 단위와 세부 실적을 읽어 초안을 만들고 빠진 것을 찾습니다(#289).

said의 자리는 [*원문 단위, 기간, *답]입니다. 번호 n의 원문은 늘 said[n-1]입니다."""

import re
from collections import Counter
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

from ..ai.schemas import Draft, WorkItem
from ..domain.models import Experience
from . import safety, shortfall
from .ai_grounding import (
    _CORRECTING,
    _MORE_PERIODS,
    SHORT_WORDS,
    FactError,
    Quantity,
    _cell,
    _goals,
    _plain,
    _sentences,
    _words,
    all_missed,
    check_facts,
    quantities,
    user_text,
)
from .grounding import _PERIOD, LIST_MARK
from .questions import is_shortfall, shortfall_values
from .writing import closed, formal, sentence_key, unique_sentences

QUOTE_MAX = 40
# 안내에 이름과 줄을 몇 개까지 적을지입니다.
NOTICE_NAMES = 3
_BRACKET = re.compile(r"\[[^\[\]\n]{1,12}\]")
_GOAL_LABEL = re.compile(r"\[\s*(?:목표|성과)\s*(?:[A-Za-z]|\d{1,2})?\s*\]")
_MONTH_DAY = r"\d{1,2}\.\s?\d{1,2}\.(?!\d)"
# 수치가 아닌 숫자입니다: 날짜, 연도, 시각, 분기, 영문 이름('B2B', 'A4').
_NOT_VALUE = re.compile(
    r"\d{1,2}월\s*\d{1,2}일(?:\s*[~-]\s*\d{1,2}일)?"
    r"|(?<![\d.])\d{2,4}\.(\s?)\d{1,2}\.\1\d{1,2}(?![\d%])\.?"
    # '만족도 4.5.'와 헷갈리므로 '3.5.'은 줄 첫머리에 있거나 뒤에 조사가 붙을 때만 날짜로 봅니다.
    rf"|(?:(?m:^)\s*{_MONTH_DAY}|(?<![\d.]){_MONTH_DAY}(?=\s*[~(]|에|부터|까지))"
    rf"(?:\s?~\s?{_MONTH_DAY})?"
    r"|['‘’]\d{2}년도?|(?<!\d)\d{1,2}:\d{2}(?!\d)"
    r"|(?<!\d)[1-4](?:\s?[~-]\s?[1-4])?\s?(?:분기|Q(?![A-Za-z]))"
    r"|[A-Za-z]+\d+[A-Za-z\d]*"
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_CIRCLED = re.compile(r"[①-⓿]")
# 가린 값에는 단위나 조사가 바로 붙습니다. '[홍보]안내문'은 이름표입니다.
_VALUE_NAME = re.compile(r"\[\s*(?:[A-Za-z○*]{1,3}|숫자|수치|수량|금액|비율)\s*\]")
_JOSA = r"(?:을|를|이|가|은|는|과|와|의|에|에서|에게|으로|로|도|만)(?![가-힣])"
# 목표를 이뤘다는 말과, 원문에 그 일을 이뤘다고 적은 말입니다. '달성을 위해', '달성 예정', '달성한 게 아님'은
# 이룬 일이 아닙니다.
_DONE = (
    r"(?:함|했|하였|하여|하며|한\s(?!(?:것|게|건)[이은]?\s*아[니닙님])|하고(?!자)|해(?!야)|됨|됐|되었"
    r"|\s*(?:[.,()]|완료|$))"
)
# 이뤘다는 말을 더할 때는 ai_grounding._check_goals와 safety._OVERSTATEMENT, _GOAL_CLAIM도 함께 봅니다.
_CLAIMS = (
    (re.compile("성공적"), re.compile("성공적")),
    (
        re.compile("초과|넘"),
        re.compile(rf"(?m)초과\s*(?:달성|모집|확보)?{_DONE}|넘(?:김|음|겼|었|어)"),
    ),
    (
        re.compile("달성|완료|이뤘|이루었|채웠"),
        re.compile(rf"(?m)(?<!미)(?:달성|완료|초과){_DONE}|이룸|이뤘|이루었|채움|채웠|넘(?:김|음|겼|었)"),
    ),
)

_ALL_DONE = re.compile(r"(?:모두|전부)\s*(?:모집|확보|채)")
# 어느 업무의 목표인지 알려 주지 않는 낱말입니다.
_NOT_NAME = re.compile("목표|실적|달성|초과|성공|완료|미달|이[뤘루룸뤄]|채[웠움워]|넘")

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


def _names(text: str) -> set[str]:
    """어느 업무를 말하는지 견줄 낱말입니다. 기간과 '목표', '달성' 같은 말은 뺍니다."""
    text = _MORE_PERIODS.sub(" ", _PERIOD.sub(" ", _plain(text)))
    return {w for w in _words(text) if not _NOT_NAME.match(w)}


def _answers(x: Experience) -> list[str]:
    return [s for answer in (*x.said[len(x.memo_units) + 1 :], *x.unread) for s in _sentences(answer)]


def short_source(x: Experience) -> str:
    """미달을 적은 원문과, 그 업무를 말한 답입니다. 다른 업무를 이뤘다는 답은 넣지 않습니다."""
    source = x.said[x.short_number - 1]
    return "\n".join((source, *(s for s in _answers(x) if _names(s) & _names(source))))


def _short_numbers(x: Experience) -> set[int]:
    """목표에 못 미친 수치를 적은 원문 번호입니다. AI가 목표·실적 칸을 비워도 원문에서 찾습니다."""
    numbers = {x.short_number} if is_shortfall(x) else set()
    for n in range(1, len(x.memo_units) + 1):
        if all_missed(x.said[n - 1]):
            numbers.add(n)
    return numbers - {0}


def _missed(x: Experience) -> list[str]:
    """목표에 못 미친 수치를 적은 글입니다. 목표 단위가 아니면 업무 전체의 글입니다."""
    if x.memo_units:
        return [x.said[n - 1] for n in _short_numbers(x)]
    source = user_text(x)
    return [source] if is_shortfall(x) or all_missed(source) else []


def reached(
    x: Experience, text: str, *, others: Iterable[Experience] = (), downward: bool = False
) -> set[str]:
    """미달을 적지 않은 원문 하나로 확인되는 목표 달성 문장입니다. 다른 원문의 미달과 견주지 않습니다.

    others는 종합평가처럼 text의 근거로 함께 쓴 다른 업무입니다. 그 업무의 미달도 이룬 것으로 보지 않습니다."""
    claiming = [s for s in _sentences(text) if any(claim.search(s) for claim, _ in _CLAIMS)]
    if not claiming:
        return set()
    works = [x, *others]
    missed_sources = [source for work in works for source in _missed(work)]
    if not missed_sources:
        return set()
    written = {
        i.number: {
            sentence_key(s)
            for s in _sentences(closed(i.team_action, i.action, i.result, i.achievement, i.comment))
        }
        for i in used(x)
    }
    goals = [q for work in works for q in _cell(work.goal, work.unit)] + [
        q for source in missed_sources for s in _sentences(source) for q in _goals(s)
    ]
    period = x.said[len(x.memo_units)]
    missed = set[str]().union(*map(_names, missed_sources))
    answers = [s for s in _answers(x) if not _names(s) & missed]

    def proved(sentence: str, n: int) -> bool:
        own, names, numbers = x.said[n - 1], _names(sentence), quantities(sentence)
        # 답은 이 문장과 다른 업무를 말한 것이면 근거로 쓰지 않습니다.
        told = [s for s in answers if not _names(s) or _names(s) & names]
        source = _plain("\n".join((own, *told)))
        same = sentence_key(sentence) in written.get(n, ())
        if not (same or numbers) or any(
            claim.search(sentence) and not done.search(source) for claim, done in _CLAIMS
        ):
            return False
        known = quantities(_plain(own))
        if any(_has(q, goals) and not _has(q, known) for q in numbers):
            return False
        # 미달한 업무의 낱말이 들었거나, 이 원문에만 있는 낱말이 없어 어느 업무인지 알 수 없는 문장입니다.
        if names & missed - _names(source):
            return False
        if not names & _names(source) - missed and all("%" in q.unit for q in numbers):
            return False
        if not same:
            try:
                check_facts(sentence, f"{source}\n{period}", downward=downward)
            except FactError:
                return False
        return True

    rest = set(range(1, len(x.memo_units) + 1)) - _short_numbers(x)
    return {s for s in claiming if any(proved(s, n) for n in rest)}


# 초안


def _calculated(x: Experience, q: Quantity, text: str) -> bool:
    """목표와 실적으로 맞게 계산한 달성률이나 모자란 양(이하·미만이면 넘은 양)이면 참입니다."""
    if not (is_shortfall(x) and (values := shortfall_values(x))):
        return False
    goal, actual = (Decimal(str(value)) for value in values[:2])
    before, after = text[: q.start], text[q.end :]
    if goal and q.unit == "%" and (re.search(r"달성[률율]?\D{0,6}$", before) or re.match(r"\s*달성", after)):
        rate = actual / goal * 100
        return any(q.value == rate.quantize(Decimal(d), ROUND_HALF_UP) for d in ("1", "0.1", "0.01"))
    gap = "부족|미달|차이" + ("|초과|넘" if x.direction in ("이하", "미만") else "")
    return (
        q.value == abs(goal - actual)
        and q.unit.replace("%p", "%") in ("", quantities(f"1{values[2]}")[0].unit)
        and bool(
            re.match(rf"\S{{0,2}}\s*(?:{gap}|모자)", after)
            or re.search(rf"(?:{gap})\D{{0,4}}$", before)
        )
    )


def _beside_shortfall(x: Experience) -> str:
    """미달을 적은 원문의 다른 결과와 팀 행동입니다. 미달을 되풀이하거나 목표를 이뤘다는 문장은 뺍니다."""
    item = next((i for i in used(x) if i.number == x.short_number), None)
    if item is None:
        return ""
    goal, actual = _cell(x.goal, x.unit), _cell(x.actual, x.unit)
    known = _words(x.memo_units[x.short_number - 1].name) | {"목표", "실적"}
    kept = []
    for sentence in _SENTENCE.split(closed(item.team_action, item.result)):
        found = quantities(sentence)
        again = all(any(_has(q, found) for q in cell) for cell in (goal, actual)) and all(
            _has(q, goal + actual) or _calculated(x, q, _plain(sentence)) for q in found
        )
        # '발송을 완료했습니다'의 '완료'는 목표나 목표 수치와 함께 적었을 때만 목표를 이뤘다는 말입니다.
        about_goal = "목표" in sentence or any(_has(q, goal) for q in found)
        claim = sentence if about_goal else sentence.replace("완료", "")
        reached_goal = _ALL_DONE.search(claim) or any(c.search(claim) for c, _ in _CLAIMS)
        # 수치, 업무 이름, 미달 표현 말고 낱말이 둘은 있어야 다른 내용입니다.
        others = _words(SHORT_WORDS.sub(" ", sentence)) - known
        if not (again or reached_goal) and len(others) > 1:
            kept.append(sentence)
    return " ".join(kept)


def _repeats(text: str, other: str) -> bool:
    """text가 other에 적은 낱말과 수치뿐이면 참입니다('안내문 정비'와 '안내문을 정비했습니다')."""
    known = quantities(other)
    return _words(text) <= _words(other) and all(_has(q, known) for q in quantities(text))


def _texts(x: Experience, *, downward: bool = False) -> Texts:
    """초안에 쓸 문장을 쓰는 순서대로 돌려줍니다. 미달을 적은 원문이 먼저입니다."""
    texts: Texts = {}
    if is_shortfall(x):
        d = shortfall.draft(x, "", downward=downward)
        body = d.body.removeprefix(d.achievement)
        texts[x.short_number] = (
            d.achievement,
            closed(d.achievement, _beside_shortfall(x), body),
        )
    for item in used(x):
        if item.unfinished or item.number in texts:
            continue
        # AI가 문장 하나를 비워도 적은 결과와 행동은 초안에서 빠지지 않게 합니다.
        found, action = closed(item.team_action, item.result), closed(item.action)
        achievement = found and (closed(item.achievement) or found)
        comment = closed(item.comment)
        if not found and (comment or not _repeats(item.achievement, action)):
            comment = closed(comment or action, item.achievement)
        comment = comment or action
        if x.off_goal:
            facts = source_of(x, item.number)
            achievement = safety.without_goal_claims(achievement, facts, found)
            comment = safety.without_goal_claims(comment, facts, action)
        texts[item.number] = (achievement, unique_sentences(comment, exclude=achievement))
    return texts


def _compose(x: Experience, texts: Texts) -> tuple[str, str]:
    """(주요 실적, 셀프 코멘트)입니다. 원문이 다르면 같은 실적 문장도 지우지 않습니다."""
    achievement = "\n".join(filter(None, (a for a, _ in texts.values())))
    body = unique_sentences(" ".join(filter(None, (c for _, c in texts.values()))))
    return achievement, body or closed(x.action) or x.facts


def draft(x: Experience, *, downward: bool = False) -> Draft:
    achievement, body = _compose(x, _texts(x, downward=downward))
    title = x.title or (x.analysis.title.strip() if x.analysis else "") or "업무 수행 내역"
    return Draft(title=title, achievement=achievement, body=body)


def adds_answer(before: Experience, after: Experience, answer: str) -> bool:
    """다시 분석한 문장에 앞에는 없던 답의 낱말이 있으면 참입니다. 말만 바꿔 쓴 답과 가립니다."""
    old, new = (
        _words(" ".join(t for i in used(x) for t in (i.achievement, i.comment)))
        for x in (before, after)
    )
    return bool((new - old) & _words(answer))


def facts(x: Experience) -> str:
    """AI 수정에 보낼 근거입니다. 번호마다 서로 다른 실적입니다."""
    works = [
        f"{i.number}. {closed(i.team_action, i.action, i.result) or closed(i.achievement, i.comment)}"
        for i in used(x)
        if not i.unfinished
    ]
    shared = (shortfall.goal_actual_sentence(x), x.cause, x.response, x.plan, x.contribution)
    return "\n".join((*works, *filter(None, shared)))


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


def _values(text: str) -> str:
    """수치만 견주도록 날짜와 이름에 든 숫자를 지운 글입니다."""
    text = _NOT_VALUE.sub(" ", _plain(_CIRCLED.sub(" ", text)))
    return re.sub(r"%\s?포인트", "%p", text)


def _masks(source: str) -> list[tuple[str, str]]:
    """'[N]건', '[금액]'처럼 가린 값과 바로 뒤의 단위입니다. '[목표 A]'와 줄 첫머리의 '[홍보] '는 이름표입니다."""
    found = []
    for line in source.splitlines():
        for m in _BRACKET.finditer(line):
            # 목표 아래 '1분기' 줄은 그 아래 원문의 앞에 붙어 있습니다.
            before = _BRACKET.sub("", LIST_MARK.sub("", line[: m.start()]))
            before = _MORE_PERIODS.sub("", _PERIOD.sub("", before))
            after = line[m.end() :]
            number = quantities(f"1{after}")[:1]
            unit = number[0].unit if number and number[0].start == 0 else ""
            end = number[0].end - 1 if unit else 0
            attached = not after[:1].isspace() and (
                _VALUE_NAME.fullmatch(m[0])
                or re.match(_JOSA, after[end:])
                or (unit and not re.match("[가-힣]", after[end:]))
            )
            if _GOAL_LABEL.fullmatch(m[0]) or not (before.strip() or attached):
                continue
            found.append((m[0], unit))
    # 단위가 있는 자리부터 답의 수치와 짝을 맞춥니다.
    return sorted(found, key=lambda mask: not mask[1])


def missing_values(x: Experience, text: str) -> dict[int, list[str]]:
    """초안에 없는 수치와 가린 값을 {원문 번호: 값}으로 돌려줍니다. 번호 0은 사용자의 답입니다.

    기간, 끝나지 않은 일, 통째로 빠진 원문의 값은 넣지 않습니다."""
    text = _plain(text)
    in_text, texts = quantities(_values(text)), _texts(x)
    units = len(x.memo_units)
    answers = [s for answer in x.said[units + 1 :] for s in _sentences(answer)]
    told = [q for s in answers for q in quantities(s)]
    fixes = [q for s in answers if _CORRECTING.search(s) for q in quantities(s)]
    plain_answers = "\n".join(s for s in answers if not _CORRECTING.search(s))

    found: dict[int, list[str]] = {}
    for n, source in (*enumerate(x.said[:units], 1), (0, plain_answers)):
        own = " ".join(texts.get(n, ()))
        if n and not own.strip():
            continue
        # 글자를 지운 자리가 이어져 다른 수로 읽히지 않게 한 번 더 고릅니다.
        bare = _plain(_values(_BRACKET.sub(" ", LIST_MARK.sub("", source))))
        known = quantities(bare)
        # 원문에는 없고 답에서 온 수치입니다. 가린 값이나 정정한 옛 수치의 자리에 쓴 것입니다.
        new = [q for q in quantities(_values(own)) if not _has(q, known)]
        filled = [q.unit for q in new if _has(q, told)]
        fixed = {q.unit for q in new if _has(q, fixes)}
        lost = []
        for mask, unit in _masks(_plain(source)):
            if mask in text:
                continue
            if (hit := next((u for u in filled if unit in ("", u)), None)) is None:
                lost.append(mask)
            else:
                filled.remove(hit)
        lost += [
            bare[q.start : q.end].strip()
            for q in known
            if not _has(q, in_text)
            and q.unit not in fixed
            and not (n == x.short_number and _calculated(x, q, bare))
        ]
        if lost:
            found[n] = list(dict.fromkeys(lost))
    return found


def reverted_value(before: Experience, after: Experience, heard: str, *, downward: bool = False) -> str:
    """앞선 답에서 정정한 수치가 앞의 정리에는 있었는데 새 정리에서 없어졌으면 그 수치입니다.

    이번 답(heard)이 정정했으면 보지 않습니다. 같은 단위의 수치를 말했으면 앞의 정리에도 이번 답에도
    없던 같은 단위의 수치가 새로 나왔을 때만 봅니다."""
    if _CORRECTING.search(heard):
        return ""
    old, new = (
        quantities(_values("\n".join(t for pair in _texts(x, downward=downward).values() for t in pair)))
        for x in (before, after)
    )
    told = quantities(heard)
    units = {q.unit for q in told} - {q.unit for q in new if not _has(q, [*old, *told])}
    for answer in before.said[len(before.memo_units) + 1 :]:
        for sentence in map(_values, filter(_CORRECTING.search, _sentences(answer))):
            for q in quantities(sentence):
                if q.unit not in units and _has(q, old) and not _has(q, new):
                    return sentence[q.start : q.end].strip()
    return ""


def drop_advice(value: str) -> str:
    """되돌아간 정정으로 막힌 수치를 빼는 방법입니다."""
    last = value[-1]
    coda = last in "013678" or ("가" <= last <= "힣" and (ord(last) - ord("가")) % 28)
    return f"빼려면 ‘{value}{'은' if coda else '는'} 뺍니다’처럼 수치를 적어 주세요."


def _written(x: Experience, texts: Texts) -> str:
    return "\n".join((*_compose(x, texts), x.contribution))


def dropped_count(x: Experience) -> int:
    """초안에서 통째로 빠진 원문의 수입니다."""
    return len(_dropped(x, _texts(x)))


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


def clipped(text: str) -> str:
    """화면 안내에 쓰도록 한 줄로 줄인 글입니다."""
    text = " ".join(text.split())
    return text if len(text) <= QUOTE_MAX else f"{text[: QUOTE_MAX - 1]}…"


def listed(names: list[str]) -> str:
    """화면 안내에 늘어놓은 이름이나 줄입니다."""
    shown = ", ".join(clipped(name).rstrip(".") for name in names[:NOTICE_NAMES])
    more = len(names) - NOTICE_NAMES
    return f"{shown} 외 {more}건" if more > 0 else shown


def _left_out(x: Experience, texts: Texts, text: str) -> set[int]:
    """AI 수정이 통째로 뺀 원문 번호입니다. 그 번호에만 있는 낱말이 글에 하나도 없습니다."""
    written = {n: _names(formal(" ".join(pair))) for n, pair in texts.items()}
    names = {n: _names(x.said[n - 1]) | written.get(n, set()) for n in range(1, len(x.memo_units) + 1)}
    found, in_text = set(), _names(text)
    for n, words in written.items():
        own = names[n].difference(*(names[other] for other in names if other != n))
        # 정리한 문장에 그 번호만의 낱말이 없으면 빠졌는지 판단할 수 없습니다.
        if own & words and not own & in_text:
            found.add(n)
    return found


def missing_items(x: Experience, text: str) -> list[str]:
    """초안에 넣지 못했다고 화면에 알릴 내용입니다."""
    texts, lost = _texts(x), missing_values(x, text)
    dropped = {*_dropped(x, texts), *_left_out(x, texts, text)}
    found = []
    for n, unit in enumerate(x.memo_units, 1):
        quote = clipped(unit.quote)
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
