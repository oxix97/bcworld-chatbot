"""목표 단위 성과의 원문 단위와 세부 실적을 읽어 초안을 만들고 빠진 것을 찾습니다(#289).

said의 자리는 [*원문 단위, 기간, *답]입니다. 번호 n의 원문은 늘 said[n-1]입니다."""

import re
from collections import Counter
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal

from ..ai.goal_reading import Reading, confirmed, read_actual, unread
from ..ai.schemas import ActualValue, Draft, WorkItem
from ..domain.models import Experience
from . import safety, shortfall
from .ai_grounding import (
    _CORRECTING,
    _GOAL,
    _MORE_PERIODS,
    SHORT_WORDS,
    FactError,
    Quantity,
    _cell,
    _goals,
    _own,
    _plain,
    _sentences,
    _words,
    all_missed,
    check_facts,
    quantities,
    typed_actual,
    user_text,
    written_text,
)
from .grounding import _PERIOD, LIST_MARK
from .questions import LIMITS, is_shortfall, outcome, shortfall_values
from .writing import closed, formal, polite_sentence, sentence_key, unique_sentences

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

# 세부 실적 하나에서 글을 적는 칸입니다.
LINE_CELLS = ("action", "result", "team_action", "achievement", "comment")
# 업무에서 AI가 줄과 답을 읽어 채우는 칸입니다. WORK_CELLS는 줄에서 옮긴 칸입니다.
WORK_CELLS = ("situation", "task", "team_action", "action", "result")
READ_CELLS = (*WORK_CELLS, "cause", "response", "plan")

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
    if not x.short_number:
        # 카드의 실적을 답에서 읽었거나 사용자가 직접 적었습니다(#306).
        return "\n".join(filter(None, (_card_answers(x), typed_actual(x))))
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


# 목표를 이뤘다는 말(#306)


_GOAL_NAME_END = r"(?:치|량)?(?:[를을은는도]|까지)?\s*"
_CLAIM = re.compile(
    rf"목표(?:{_GOAL_NAME_END}(?:모두\s*|전부\s*)?완료|(?:[^.!?\n]|(?<=\d)\.(?=\d)){{0,20}}?(?P<verb>(?<!미)달성|충족|완수|도달"
    r"|초과(?!\s*근[무로])|이[뤘뤄룬룸]|이루었|채(?:웠|워|운|움)|넘(?:겼|겨|긴|김|었|어|은|는|음|게)|웃[도돌돈돎]|상회))"
    r"|초과\s*달성"
)
# 이루지 못했거나, 앞으로 이루려 하거나, 이뤘는지 살펴본 말입니다.
_NOT_YET = re.compile(
    r"\s*(?:하지|하려|하기|하고자|하도록|하겠|하면|하는\s*데|할(?!\s*수\s*있었)|해야|야\s|될|되지|되도록|못|안\s"
    r"|여부|현황|률|율|예정|계획|가능|방안|전략|기준|목표|실패|지연|미달"
    r"|[을를]\s*(?:위|지원|돕|확인|점검|목표|못)|에\s*(?:필요|실패)|[은이]\s*(?:어려|불가))"
)
_HELPED = re.compile(r"목표[^.!?\n]{0,20}달성에[^.!?\n]{0,12}(?:도움|기여|보탬|이바지)")
_ALL_GOALS = re.compile(r"모두|모든|전부|전체")
_EXCEEDED = re.compile("넘|초과|웃|상회")
NOT_REACHED = "목표를 이뤘는지 확인되지 않았습니다. 목표를 이뤘다는 말을 빼고 확인한 내용만 적어 주세요."
_BOUND = r"\s*(?:이상|이하|이내|초과|미만)?\s*"
# 목표값을 실적과 견주거나 목표를 설명하는 말입니다. '목표 기준 40명이 참여'는 실적처럼 읽힙니다.
_TARGET_TALK = re.compile(
    rf"{_BOUND}(?:대비|보다|중(?![가-힣])|가운데|에\s*(?:못|미치|이르지|그)|,\s*(?:실적|실제)"
    r"|[을를이가]?\s*(?:모두\s*|초과\s*)?(?:달성|넘|채[우웠워운]|충족|이루|이뤘|완수)"
    r"|이었|였|입니|이고|이며|으?로\s*(?:정|잡|세|설정)|[을를이가]\s*목표)"
)


def claims_goal(sentence: str) -> bool:
    """목표를 이뤘다고 말하는 문장인지 봅니다. '목표 40명 이상을 달성', '충족', '초과 달성'도 찾습니다."""
    return any(not _NOT_YET.match(sentence, m.end()) for m in _CLAIM.finditer(sentence))


def may_claim(x: Experience) -> bool:
    """판정이 이룸이거나, 판정할 수 없는 목표에 사용자가 이뤘다고 적었을 때만 참입니다."""
    if x.off_goal or x.goal_guessed or x.actual_guessed:
        return False
    if judged := outcome(x):
        return judged == "이룸"
    return _wrote_claim(x)


def _wrote_claim(x: Experience) -> bool:
    return any(claims_goal(s) and not _HELPED.search(s) for s in _sentences(written_text(x)))


def _helped(x: Experience, sentence: str) -> bool:
    """'팀 목표 달성에 도움이 됐다'고 사용자가 적은 말입니다. 이 목표를 이뤘다는 말이 아닙니다."""
    return bool(_HELPED.search(sentence) and _HELPED.search(written_text(x)))


def without_claims(x: Experience, text: str) -> str:
    """이 업무에 쓸 수 없는 달성 표현이 든 문장을 뺍니다."""
    if may_claim(x):
        return text
    kept = [
        " ".join(s for s in _SENTENCE.split(line) if not claims_goal(s) or _helped(x, s))
        for line in text.split("\n")
    ]
    return "\n".join(kept)


def contribution(x: Experience) -> str:
    """초안에 쓸 기여입니다. 카드에서는 쓸 수 없는 달성 표현을 뺍니다."""
    return without_claims(x, x.contribution) if x.goal_id else x.contribution


def drop_claims(x: Experience) -> None:
    """AI가 정리한 칸에서 쓸 수 없는 달성 표현을 뺍니다.

    사용자가 이뤘다고 적은 줄의 문장은 두고 초안에서만 뺍니다. 목표나 실적을 확인하면 다시 쓸 수 있습니다."""
    x.claim_dropped = not may_claim(x) and _wrote_claim(x)
    for item in used(x):
        if not any(map(claims_goal, _sentences(source_of(x, item.number)))):
            for cell in LINE_CELLS:
                setattr(item, cell, without_claims(x, getattr(item, cell)))
    for cell in READ_CELLS:
        setattr(x, cell, without_claims(x, getattr(x, cell)))
    if not x.goal_name:
        x.title = without_claims(x, x.title)
    if a := x.analysis:
        for cell in (*READ_CELLS, "title", "achievement", "comment", "feedback", "contribution"):
            setattr(a, cell, without_claims(x, getattr(a, cell)))
        for note in a.competencies.values():
            note.comment = without_claims(x, note.comment)
            note.reason = without_claims(x, note.reason) if note.comment else ""


def _label_names(x: Experience) -> set[str]:
    return _names(x.goal_name) or _names(written_text(x))


def allows_claim(sentence: str, works: list[Experience]) -> bool:
    """이 문장이 목표를 이뤘다고 말해도 되는지 봅니다.

    이루지 못한 목표와 섞여 있으면 이룬 목표의 말인지 확인될 때만 참입니다."""
    able = [x for x in works if may_claim(x)]
    others = [x for x in works if not may_claim(x)]
    if not able:
        return False
    names = _names(sentence)
    able_names = set[str]().union(*(_label_names(x) | _names(written_text(x)) for x in able))
    other_names = set[str]().union(*map(_label_names, others))
    if names & (other_names - able_names):
        return False
    if not any(x.goal_id and not x.off_goal for x in others):
        return True
    if _ALL_GOALS.search(sentence):
        return False
    able_actuals = [q for x in able for q in _cell(x.actual, x.unit)]
    other_actuals = [q for x in others for q in _cell(x.actual, x.unit)]
    numbered = any(
        _has(q, able_actuals) and not _has(q, other_actuals) for q in quantities(sentence)
    )
    return bool(names & (able_names - other_names)) or numbered


def _is_target(sentence: str, q: Quantity) -> bool:
    """사용자가 목표로 적은 수치인지 봅니다."""
    before, after = sentence[: q.start], sentence[q.end :]
    return bool(_GOAL.search(before) or re.match(r"[^\d.,\n]{0,10}목표", after))


def _describes_target(sentence: str, q: Quantity) -> bool:
    """이 수치를 실적이 아니라 목표값으로 설명하는 말인지 봅니다."""
    before, after = sentence[: q.start], sentence[q.end :]
    if _GOAL.search(before) and _TARGET_TALK.match(after):
        return True
    # '목표를 40명으로 높게 잡아', '40명 목표에는'도 목표를 설명하는 말입니다.
    if re.search(r"목표(?:치|값)?[을를은는이가]\s*$", before) and re.match(r"\s*으?로\s", after):
        return True
    return bool(re.match(rf"{_BOUND}[을를이가]?\s*목표", after))


def _own_key(sentence: str) -> str:
    return re.sub(r"^(?:제가|저는|평가자는)\s*", "", sentence_key(polite_sentence(sentence)))


def check_goal_talk(text: str, works: list[Experience]) -> None:
    """목표값을 실적처럼 썼거나, 이루지 못한 목표를 이뤘다고 쓴 글을 막습니다. 목표 카드가 없으면 보지 않습니다."""
    cards = [x for x in works if x.goal_id]
    if not cards:
        return
    judged = {s for x in cards for s in _sentences(shortfall.goal_actual_sentence(x))}
    written = [s for x in works for s in _sentences(written_text(x))]
    own = set(map(_own_key, written))
    actuals = [q for s in written for q in quantities(s) if not _is_target(s, q)]
    targets = [q for x in cards for q in _cell(x.goal, x.unit)]
    missed_limits = {x.direction in LIMITS for x in cards if outcome(x) == "미달"}
    for sentence in _sentences(text):
        if sentence in judged:
            continue
        # '2시간 이하' 목표를 넘겼다는 말은 이루지 못했다는 말입니다.
        over_limit = missed_limits == {True} and all(
            _EXCEEDED.match(m["verb"] or m[0])
            and not safety.BOAST.search(sentence[m.end() :])
            and "달성" not in m[0]
            for m in _CLAIM.finditer(sentence)
        )
        if (
            claims_goal(sentence)
            and not over_limit
            and not any(_helped(x, sentence) for x in works)
            and not allows_claim(sentence, works)
        ):
            raise FactError(NOT_REACHED, sentence)
        if _own_key(sentence) in own:
            continue
        for q in quantities(sentence):
            if _has(q, targets) and not _has(q, actuals) and not _describes_target(sentence, q):
                raise FactError(f"목표값을 실적처럼 적었습니다. 실제 수치로 적어 주세요: {q}", sentence)


# 카드의 실적과 줄(#306)


def _card_answers(x: Experience) -> str:
    return "\n".join(filter(None, (*x.said[len(x.memo_units) :], *x.unread)))


def fill_actual(before: Experience, x: Experience, heard: str = "") -> None:
    """AI가 실적으로 본 값이 원문에 있는지 확인하고, 하나로 정해질 때만 실적 칸에 넣습니다.

    앱이 확인하지 못한 값은 남기고 사용자에게 묻습니다. heard는 이번 답이고, 정정이 아니면 앞의 실적을 지우지 않습니다."""
    answers = _card_answers(x)
    if heard not in answers:
        answers = f"{answers}\n{heard}"
    kept = _readings(x, answers)
    # 한 번 확인하지 못한 값은 사용자가 확인할 때까지 묻습니다. 버린 값이 있어도 묻습니다.
    unsure = x.actual_guessed or len(kept) < len(x.actuals)
    x.actuals = [actual for actual, _ in kept]
    found = _distinct([(a.number, r) for a, r in kept if r])
    if x.actual_by_user and not _CORRECTING.search(heard):
        # 직접 적은 값은 바꾸지 않습니다. 다시 읽은 줄의 수치와 다르면 맞는지 묻습니다.
        x.actual, x.short_number = before.actual, before.short_number
        differs = not heard and x.actual and found and not _is_among(x.actual, found)
        x.actual_guessed = before.actual_guessed or bool(differs)
        return
    single = found[0] if len(found) == 1 and x.goal else None

    if heard and before.actual and _still_written(before, x, heard):
        changed = single and _cell(single[1].value, x.unit) != _cell(before.actual, before.unit)
        if not (changed and _CORRECTING.search(heard)):
            x.actual, x.actual_guessed = before.actual, before.actual_guessed
            x.short_number = before.short_number
            return
        unsure = True
    x.actual_by_user = False
    if single is None:
        x.actual, x.actual_guessed, x.short_number = "", False, 0
        return
    number, reading = single
    x.actual, x.short_number = reading.value, number
    x.actual_guessed = unsure or not reading.sure or reading.is_goal or _left_unread(x)


def _readings(x: Experience, answers: str) -> list[tuple[ActualValue, Reading | None]]:
    """원문에 있는 것을 확인한 실적입니다. 단위나 종류가 달라 목표와 견줄 수 없으면 Reading이 없습니다."""
    kept: list[tuple[ActualValue, Reading | None]] = []
    for actual in x.actuals:
        n = actual.number if 1 <= actual.number <= len(x.memo_units) else 0
        for number, source in ((n, x.said[n - 1] if n else answers), (0, answers)):
            if confirmed(actual.value, actual.unit, actual.quote, source) is not None:
                reading = read_actual(actual, source, x.unit, x.goal_kind)
                actual = actual.model_copy(update={"number": number})
                kept.append((actual, reading if actual.kind == x.goal_kind else None))
                break
    if any(r and not r.is_goal for _, r in kept):
        # 목표로 적은 수치를 함께 답했습니다.
        kept = [(a, r) for a, r in kept if not (r and r.is_goal)]
    return kept


def candidates(x: Experience) -> list[tuple[int, Reading]]:
    """목표와 견줄 수 있는 실적 후보와 그 줄의 번호입니다. 답에서 읽었으면 0입니다."""
    readings = _readings(x, _card_answers(x)) if x.goal else []
    return _distinct([(a.number, r) for a, r in readings if r])


def _total(found: list[tuple[int, Reading]]) -> Decimal:
    return sum((quantities(r.value)[0].value for _, r in found), Decimal(0))


def _is_among(value: str, found: list[tuple[int, Reading]]) -> bool:
    """후보 하나나 합계와 같은 값인지 봅니다."""
    number = quantities(value)[0].value
    return number == _total(found) or any(number == quantities(r.value)[0].value for _, r in found)


def choices(x: Experience) -> dict[str, str]:
    """후보가 여럿일 때 사용자가 고를 {값: 보여 줄 말}입니다. 비율은 더하지 않습니다."""
    found = candidates(x)
    if len(found) < 2:
        return {}
    labels = {r.value: f"{r.value}{x.unit}" for _, r in found}
    if "%" not in x.unit:
        total = f"{_total(found).normalize():,f}"
        labels.setdefault(total, f"합계 {total}{x.unit}")
    return labels


def actual_hint(x: Experience) -> str:
    """실적 칸이 비었을 때 무엇을 적을지 알리는 말입니다."""
    if not x.goal or x.actual or choices(x):
        return ""
    if x.goal_kind != "도달할 값":
        return f"{x.goal_kind}을 적어 주세요"
    if any(a.kind != x.goal_kind for a in x.actuals):
        return "바뀐 양 말고 실제 값을 적어 주세요"
    written = {f"{a.value}{a.unit}" for a in x.actuals if a.unit}
    if len(written) != 1:
        return ""
    return (
        f"한 일에는 {shortfall.with_josa(written.pop())} 적혀 있습니다."
        f" {shortfall.with_josa(x.unit)} 적어 주세요."
    )


def other_goals(x: Experience) -> list[str]:
    """줄에 목표로 적은, 목록과 다른 목표값입니다."""
    goal = _cell(x.goal, x.unit)
    found = [
        sentence[q.start : q.end]
        for text in x.said[: len(x.memo_units)]
        for sentence in _sentences(text)
        for q in _goals(sentence)
        if goal and q.unit == goal[0].unit and q.value != goal[0].value
    ]
    return list(dict.fromkeys(found))


def renumbered(x: Experience, text: str, number: str) -> str:
    """글에 하나뿐인 지금의 실적을 새 수치로 바꾼 글입니다. 없거나 여럿이면 그대로입니다."""
    plain, old = _plain(text), _cell(x.actual, x.unit)
    found = [q for q in quantities(plain) if _has(q, old)]
    if len(found) != 1:
        return text
    [q] = found
    written, new = plain[q.start : q.end], number + (x.unit if q.unit else "")
    if text.count(written) == 1:
        return text.replace(written, new)
    return plain[: q.start] + new + plain[q.end :]


def _distinct(found: list[tuple[int, Reading]]) -> list[tuple[int, Reading]]:
    """같은 자리를 두 번 읽은 답과, 줄의 값을 되풀이한 답을 하나로 셉니다."""
    kept: dict[tuple[str, int, int], tuple[int, Reading]] = {}
    seen: Counter[tuple[str, int, tuple[int, ...]]] = Counter()
    for number, r in found:
        # 같은 표현이 여러 번 나오면 답한 순서대로 다른 자리로 봅니다.
        same = (r.value, number, tuple(r.starts))
        start = r.starts[min(seen[same], len(r.starts) - 1)] if number else 0
        seen[same] += 1
        kept.setdefault((r.value, number, start), (number, r))
    in_lines = {value for value, number, _ in kept if number}
    return [v for (value, number, _), v in kept.items() if number or value not in in_lines]


def _left_unread(x: Experience) -> bool:
    """카드의 줄에 AI가 말하지 않은 같은 단위의 수치가 있는지 봅니다. AI가 실적 하나를 빠뜨렸을 수 있습니다."""
    # 답에서 읽은 실적은 정정한 줄에도 같은 수치로 남아 있습니다.
    known = [] if x.short_number else _cell(x.actual, x.unit)
    return any(
        not _has(q, known)
        for n in range(1, len(x.memo_units) + 1)
        for q in unread(x.said[n - 1], x.unit, [a.quote for a in x.actuals if a.number == n])
    )


def _still_written(before: Experience, x: Experience, heard: str) -> bool:
    """앞의 실적을 읽은 글이 그대로이거나, 그 수치가 아직 적혀 있는지 봅니다."""
    n = before.short_number
    old = before.said[n - 1] if n else _card_answers(before)
    new = x.said[n - 1] if n else _card_answers(x)
    return old in new or any(
        _has(q, quantities(new)) for q in _cell(before.actual, before.unit)
    )


def own_item(x: Experience, number: int, text: str, *, downward: bool = False) -> WorkItem:
    """사용자가 적은 글을 정중한 문장으로만 바꾼 정리입니다. 수치가 있으면 결과로도 봅니다."""
    sentence = polite_sentence(LIST_MARK.sub("", text))
    if downward:
        sentence = safety.evaluator_voice(sentence)
    plain = _plain(text)
    mine = _own(plain, len(plain), len(plain), downward)
    is_actual = bool(number) and number == x.short_number
    # 실적을 읽은 줄의 수치는 앱 문장이 쓰므로 결과로 다시 쓰지 않습니다.
    result = sentence if quantities(text) and not is_actual else ""
    return WorkItem(
        number=number,
        action=sentence if mine and not is_actual else "",
        result=result,
        team_action="" if mine else sentence,
        achievement=result,
        comment="" if result else sentence,
        unfinished=False,
    )


def own_words(x: Experience, number: int, *, downward: bool = False) -> WorkItem:
    return own_item(x, number, x.said[number - 1], downward=downward)


def use_own_words(x: Experience, numbers: Iterable[int], *, downward: bool = False) -> None:
    """그 줄의 정리를 사용자가 적은 문장으로 바꿉니다."""
    items = {item.number: item for item in used(x)}
    items |= {n: own_words(x, n, downward=downward) for n in numbers}
    x.items = [items[n] for n in sorted(items)]
    join_items(x)


def add_to_item(item: WorkItem, other: WorkItem) -> None:
    for cell in LINE_CELLS:
        setattr(item, cell, closed(getattr(item, cell), getattr(other, cell)))


def own_sentences(x: Experience, *, downward: bool = False) -> str:
    """줄을 정중한 문장으로 바꾼 글입니다. 끝맺음만 바꾼 문장이 근거 대조에 막히지 않게 근거에 더합니다."""
    numbers = range(1, len(x.memo_units) + 1)
    return "\n".join(own_sentence(x, n, downward=downward) for n in numbers)


def own_sentence(x: Experience, number: int, *, downward: bool = False) -> str:
    """사용자가 적은 줄 하나를 정중한 문장으로 바꾼 글입니다."""
    item = own_words(x, number, downward=downward)
    return item.achievement or item.comment


def join_items(x: Experience) -> None:
    """줄마다 정리한 행동과 결과를 업무의 칸으로 옮깁니다."""
    for cell in ("team_action", "action", "result"):
        text = without_claims(x, closed(*(getattr(item, cell) for item in used(x))))
        setattr(x, cell, text)
        if x.analysis:
            setattr(x.analysis, cell, text)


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
    """초안에 쓸 문장을 쓰는 순서대로 돌려줍니다. 미달을 적은 원문이 먼저입니다.

    목표 카드는 줄의 문장만 번호 순서로 돌려주고, 앱 문장과 미달의 이유는 _compose가 앞뒤에 붙입니다(#306)."""
    texts: Texts = {}
    if is_shortfall(x) and not x.goal_id:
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
        pair = (achievement, unique_sentences(comment, exclude=achievement))
        texts[item.number] = _card_line(x, item.number, *pair) if x.goal_id else pair
    return texts


def _card_line(x: Experience, number: int, achievement: str, comment: str) -> tuple[str, str]:
    """카드의 한 줄에서 앱 문장을 되풀이하거나 쓸 수 없는 달성 표현을 뺀 문장입니다(#306)."""
    judged = shortfall.goal_actual_sentence(x)
    allowed = may_claim(x)
    lost = False

    def kept(text: str) -> str:
        nonlocal lost
        left = []
        for sentence in _SENTENCE.split(text):
            claim = not allowed and claims_goal(sentence) and not _helped(x, sentence)
            if claim or (judged and _repeats_result(x, number, sentence)):
                lost = lost or _tells_more(x, sentence)
            else:
                left.append(sentence)
        return " ".join(left)

    pair = (kept(achievement), kept(comment))
    # 남은 문장이 없어도 뺀 내용이 앱 문장에 모두 있으면 빠진 줄이 아닙니다.
    covered = judged and not any(pair) and (achievement or comment) and not lost
    return (judged, "") if covered else pair


def _tells_more(x: Experience, sentence: str) -> bool:
    """목표 이름과 달성 표현 말고도 다른 내용이 있는 문장인지 봅니다. _beside_shortfall과 같은 기준입니다."""
    words = _words(SHORT_WORDS.sub(" ", sentence)) - _words(x.goal_name)
    return len({w for w in words if not _NOT_NAME.match(w)}) > 1


def _repeats_result(x: Experience, number: int, sentence: str) -> bool:
    """실적을 읽은 줄에서 앱 문장과 같은 수치만 되풀이한 문장인지 봅니다."""
    if x.short_number not in (0, number) or _tells_more(x, sentence):
        return False
    goal, actual = _cell(x.goal, x.unit), _cell(x.actual, x.unit)
    found = quantities(sentence)
    return any(_has(q, actual) for q in found) and all(
        _has(q, goal + actual) or _calculated(x, q, _plain(sentence)) for q in found
    )


def _compose(x: Experience, texts: Texts, *, downward: bool = False) -> tuple[str, str]:
    """(주요 실적, 셀프 코멘트)입니다. 원문이 다르면 같은 실적 문장도 지우지 않습니다."""
    achievements = [a for a, _ in texts.values()]
    comments = [c for _, c in texts.values()]
    if x.goal_id:
        judged = shortfall.goal_actual_sentence(x)
        achievements = [judged, *(a for a in achievements if a != judged)]
        lines = " ".join(filter(None, (*achievements, *comments)))
        reasons = [text for _, text in shortfall.draft_parts(x, downward=downward)[1:]]
        # 이유를 줄에도 적었으면 한 번만 씁니다.
        comments = [judged, *comments, *(r for r in reasons if not _repeats(r, lines))]
    achievement = "\n".join(filter(None, achievements))
    body = unique_sentences(" ".join(filter(None, comments)))
    return achievement, body or closed(x.action) or x.facts


def draft(x: Experience, *, downward: bool = False) -> Draft:
    achievement, body = _compose(x, _texts(x, downward=downward), downward=downward)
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
    # 카드의 이유는 미달일 때만 초안에 있습니다(#306).
    reasons = (x.cause, x.response, x.plan) if not x.goal_id or is_shortfall(x) else ()
    shared = (shortfall.goal_actual_sentence(x), *reasons, x.contribution)
    text = "\n".join((*works, *filter(None, shared)))
    return without_claims(x, text) if x.goal_id else text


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


def dropped_lines(x: Experience) -> list[int]:
    """초안에서 통째로 빠진 원문 번호입니다."""
    return _dropped(x, _texts(x))


def dropped_count(x: Experience) -> int:
    return len(dropped_lines(x))


def has_text(x: Experience) -> bool:
    """초안에 쓸 줄이 하나라도 있는지 봅니다."""
    return any(any(pair) for pair in _texts(x).values())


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
            if x.goal_id and count[n]:
                reasons.append(f"원문 {n}번은 목표를 이뤘다는 말을 빼고 한 일만 적습니다.")
        elif count[n] > 1:
            reasons.append(f"원문 {n}번이 두 번 나왔습니다. 번호마다 하나만 씁니다.")
    # 이룬 카드의 초안에는 이유를 쓰지 않으므로 이유로 읽은 답은 빠진 것이 아닙니다(#306).
    unused = (x.cause, x.response, x.plan) if x.goal_id and not is_shortfall(x) else ()
    for n, values in missing_values(x, "\n".join((_written(x, texts), *unused))).items():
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
