"""목표 단위 성과의 원문 단위와 세부 실적을 읽어 초안을 만들고 빠진 것을 찾습니다(#289).

said의 자리는 [*원문 단위, 기간, *답]입니다. 번호 n의 원문은 늘 said[n-1]입니다."""

import re
from collections import Counter
from collections.abc import Callable, Iterable
from decimal import ROUND_HALF_UP, Decimal

from ..ai.goal_reading import Reading, confirmed, read_actual, result_name, unread
from ..ai.schemas import ActualValue, Draft, WorkItem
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
from .writing import (
    closed,
    formal,
    observed,
    polite_sentence,
    sentence_key,
    unique_sentences,
)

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
_MONTH_HEAD = re.compile(r"((?:1[0-2]|[1-9])월|[1-4]분기)((?:에|의)?\s+(?!\d).+)")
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
    if x.goal_id:
        # 정중하게 바꾼 문장이 근거와 글자가 달라 막히지 않게 함께 넣습니다(#306).
        line = x.said[x.short_number - 1] if x.short_number else ""
        return "\n".join(filter(None, (line, _card_answers(x), typed_actual(x), own_sentences(x))))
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


# 목표 이야기(#306)


NOT_REACHED = "목표를 이뤘는지 확인되지 않았습니다. 목표를 이뤘다는 말을 빼고 확인한 내용만 적어 주세요."
TARGET_AS_ACTUAL = "목표값을 실적처럼 적었습니다. 목표값이면 앞에 '목표'를 적어 주세요"
# 사용자가 목표를 이뤘다고 끝맺은 말입니다. 틀려도 사용자의 글이 남는 쪽이므로 새 표현을 더하지 않습니다.
_REACHED = re.compile(
    r"목표(?:[^.!?\n]|(?<=\d)\.(?=\d)){0,20}?"
    r"(?:(?<!미)(?:달성|충족|완수)\s*(?:했|하였|함|됐|되었|됨|완료|(?=[.,)]|$))"
    r"|이[뤘룸]|이루었|채[웠움]|(?P<over>넘(?:겼|김)))"
    # '달성했는지 확인함', '달성했다고 봄', '달성함으로써'는 끝맺은 말이 아닙니다.
    r"(?!는|던|다[가-힣]|으로)"
)
_UNCLEAR = re.compile("못|않|미달|부족|모자|어[려렵]|늦|아[니닙닌]|실패|그[쳤침]|%|절반|일부")
# AI가 스스로 내리면 안 되는 판정입니다. 사용자의 글에 있는 말이면 쓸 수 있습니다.
_VERDICTS = ("달성", "미달", "충족")
# 이유 칸과 그 칸을 묻는 질문입니다.
REASON_GAPS = {"cause": "원인", "response": "대응", "plan": "계획"}


def clearly_claims(sentence: str, direction: str) -> bool:
    """사용자의 문장이 목표를 이뤘다고 분명히 말하는지 봅니다. AI가 쓴 글에는 쓰지 않습니다."""
    claim = _REACHED.search(sentence)
    if not claim or _UNCLEAR.search(sentence, claim.start()):
        return False
    # '2시간 이하' 목표를 넘겼다는 말은 이루지 못했다는 말입니다.
    return not (claim["over"] and direction in LIMITS)


def may_claim(x: Experience) -> bool:
    """판정이 이룸이거나, 판정할 수 없는 목표에 사용자가 이뤘다고 적었을 때만 참입니다."""
    if x.off_goal or x.goal_guessed or x.actual_guessed:
        return False
    if judged := outcome(x):
        return judged == "이룸"
    return _wrote_claim(x)


def _wrote_claim(x: Experience) -> bool:
    # Mock은 이유로 받은 답을 칸에만 남깁니다.
    written = "\n".join((written_text(x), x.cause, x.response, x.plan))
    return any(clearly_claims(s, x.direction) for s in _sentences(written))


def claim_dropped(x: Experience) -> bool:
    """사용자가 적은 '목표 달성'을 초안에서 뺐는지 봅니다."""
    return bool(x.analysis) and not may_claim(x) and _wrote_claim(x)


def _filtered(text: str, keep: Callable[[str], bool]) -> str:
    """keep이 참인 문장만 남긴 글입니다. 줄은 그대로 둡니다."""
    return "\n".join(
        " ".join(s for s in _SENTENCE.split(line) if keep(s)) for line in text.split("\n")
    )


def without_claims(x: Experience, text: str) -> str:
    """미달이거나 확인 전인 카드에서 목표를 이뤘다고 적은 사용자의 문장을 뺍니다. 뺀 것은 카드에서 알립니다."""
    if not x.goal_id or may_claim(x):
        return text
    return _filtered(text, lambda s: not clearly_claims(s, x.direction))


def _own_key(sentence: str) -> str:
    return re.sub(r"^(?:제가|저는|평가자는)\s*", "", sentence_key(polite_sentence(sentence)))


def _own_keys(source: str) -> set[str]:
    return set(map(_own_key, _sentences(source)))


def _in_name(x: Experience) -> list[Quantity]:
    """이름에 든 목표값과 같은 단위의 수입니다. 목표값 칸만 고치면 이름에 옛 목표값이 남습니다."""
    goal = _cell(x.goal, x.unit)
    return [q for q in quantities(x.goal_name) if goal and q.unit == goal[0].unit]


def _target_as_actual(
    sentence: str, source: str, works: list[Experience], others: Iterable[Quantity] = ()
) -> Quantity | None:
    """문장에 든 목표값이나 others의 수입니다. 실적이거나 사용자가 source에 '목표'라는 말 없이 적은 수는 아닙니다."""
    known = [q for s in _sentences(source) if "목표" not in s for q in quantities(s)]
    known += [q for x in works if not x.actual_guessed for q in _cell(x.actual, x.unit)]
    targets = [*others, *(q for x in works for q in _cell(x.goal, x.unit))]
    return next((q for q in quantities(sentence) if _has(q, targets) and not _has(q, known)), None)


def is_goal_talk(sentence: str, source: str, works: list[Experience]) -> bool:
    """AI가 쓰면 안 되는 목표 이야기인지 봅니다. 목표를 이뤘는지는 앱만 말합니다.

    source는 그 문장의 근거인 사용자의 글입니다. 사용자의 문장을 정중하게만 바꿨으면 아닙니다."""
    if _own_key(sentence) in _own_keys(source):
        return False
    return (
        "목표" in sentence
        or any(word in sentence and word not in source for word in _VERDICTS)
        # 이름에는 '2개 지역'처럼 목표값이 아닌 수도 있어 AI의 글에서만 봅니다.
        or _target_as_actual(sentence, source, works, [q for x in works for q in _in_name(x)])
        is not None
    )


def without_goal_talk(text: str, source: str, works: list[Experience]) -> str:
    return _filtered(text, lambda s: not is_goal_talk(s, source, works)).strip()


def _in_user_words(
    x: Experience, text: str, sentences: list[str], *, least: int, common: Iterable[str] = ()
) -> str:
    """AI의 목표 이야기를 낱말이 가장 많이 겹치는 사용자의 문장으로 바꿉니다.

    겹치는 낱말이 least개보다 적으면 뺍니다. common은 어느 문장인지 알려 주지 않는 낱말입니다."""
    source, kept = written_text(x), []
    for sentence in _SENTENCE.split(text):
        if is_goal_talk(sentence, source, [x]):
            words = _names(sentence) - set(common)
            best = max(sentences, key=lambda s: len(_names(s) & words), default="")
            sentence = best if len(_names(best) & words) >= least else ""
        kept.append(sentence)
    return unique_sentences(" ".join(filter(None, kept)))


# 답 전체가 이 말이면 알려 준 것이 없습니다.
_NO_ANSWER = re.compile(
    r"(?:(?:잘|아직)\s*)?(?:모르겠(?:습니다|어요|네요|음|다)|모름)"
    r"|(?:(?:따로|딱히|특별히|해당)\s*)?없(?:습니다|어요|음|다)"
)


def is_no_answer(text: str) -> bool:
    return bool(_NO_ANSWER.fullmatch(text.strip(" .!~\n")))


def use_user_words(
    before: Experience, x: Experience, told: dict[str, str], *, downward: bool = False
) -> None:
    """AI가 정리한 카드에서 목표 이야기를 사용자가 적은 문장으로 바꿉니다.

    told는 {물은 칸: 그 질문의 답}입니다. 답이 한 문장이면 겹치는 낱말이 없어도 그 문장을 쓰고, 여러 문장에서
    겹치는 문장을 찾지 못한 칸은 비우고 다시 묻게 합니다."""
    # AI가 이번에 채운 기여는 사용자의 글이 아니므로 근거에서 뺍니다.
    own = x.model_copy(update={"contribution": before.contribution})
    talking = [
        item.number
        for item in used(x)
        if any(
            is_goal_talk(sentence, source_of(own, item.number), [x])
            for cell in LINE_CELLS
            for sentence in _SENTENCE.split(getattr(item, cell))
        )
    ]
    use_own_words(x, talking, downward=downward)

    source = written_text(own)
    written = _sentences("\n".join((*x.said, *x.unread)))
    for cell, gap in (REASON_GAPS | {"contribution": "기여", "situation": ""}).items():
        text = getattr(x, cell)
        if text == getattr(before, cell) or not text:
            continue
        answer = [s for s in _sentences(told.get(gap, "")) if s in written]
        sentences = [polite_sentence(LIST_MARK.sub("", s)) for s in answer or written]
        kept = _in_user_words(own, text, sentences, least=1, common=_names(x.goal_name))
        if not kept and len(answer) == 1 and not is_no_answer(answer[0]):
            [kept] = sentences
        if not kept and gap in x.asked:
            x.asked = [item for item in x.asked if item != gap]
        for target in filter(None, (x, x.analysis)):
            setattr(target, cell, kept)

    if not (a := x.analysis):
        return
    a.title = without_goal_talk(a.title, source, [x])
    if not x.goal_name:
        x.title = without_goal_talk(x.title, source, [x])
    a.feedback = without_goal_talk(a.feedback, source, [x])
    actions = _own_actions(x, downward=downward)
    for note in a.competencies.values():
        note.comment = _in_user_words(own, note.comment, actions, least=3)
        reason = without_goal_talk(note.reason, source, [x])
        note.reason = (reason or note.comment) if note.comment else ""


def _own_actions(x: Experience, *, downward: bool) -> list[str]:
    """본인(하향은 피평가자)이 한 일을 적은 줄의 정중한 문장입니다. 팀이 한 줄은 넣지 않습니다."""
    found = []
    for n, text in enumerate(x.said[: len(x.memo_units)], 1):
        plain = _plain(text)
        if _own(plain, len(plain), len(plain), downward):
            sentence = own_sentence(x, n, downward=downward)
            found.append(observed(sentence) if downward else sentence)
    return found


def drop_claims(x: Experience) -> None:
    """역량 문안에서 쓸 수 없는 사용자의 달성 문장을 뺍니다. 줄, 이유, 기여의 문장은 초안을 쓸 때 뺍니다."""
    for note in x.analysis.competencies.values() if x.analysis else ():
        note.comment = without_claims(x, note.comment)
        note.reason = without_claims(x, note.reason) if note.comment else ""


def check_goal_talk(text: str, works: list[Experience], source: str) -> None:
    """직접 고치거나 확정할 글에서 분명히 틀린 목표 이야기를 막습니다. 목표 카드가 없으면 보지 않습니다.

    source는 사용자가 적은 글입니다."""
    cards = [x for x in works if x.goal_id]
    if not cards:
        return
    reached = any(map(may_claim, cards))
    own = _own_keys(source)
    actuals = [q for x in cards for q in _cell(x.actual, x.unit)]
    for sentence in _sentences(text):
        if not reached and all(clearly_claims(sentence, x.direction) for x in cards):
            raise FactError(NOT_REACHED, sentence)
        if (
            _own_key(sentence) in own
            or "목표" in sentence
            or any(_has(q, actuals) for q in quantities(sentence))
        ):
            continue
        if target := _target_as_actual(sentence, source, cards):
            raise FactError(f"{TARGET_AS_ACTUAL}: {target}", sentence)


def goal_talk_notice(text: str, before: str, works: list[Experience], source: str, app: str) -> str:
    """직접 고친 글에 새로 적은 목표 이야기가 있으면 맞는지 확인해 달라고 알립니다. 표현은 가리지 않습니다."""
    cards = [x for x in works if x.goal_id]
    known = _own_keys(source) | _own_keys(before)
    made = {s for t in (app, *map(shortfall.goal_actual_sentence, cards)) for s in _sentences(t)}
    if not cards or not any(
        "목표" in s and s not in made and _own_key(s) not in known for s in _sentences(text)
    ):
        return ""
    judged = Counter(filter(None, map(outcome, cards)))
    if len(judged) > 1:
        result = f" 수치로는 이룸 {judged['이룸']}건, 미달 {judged['미달']}건입니다."
    else:
        result = "".join(f" 수치로는 {word}입니다." for word in judged)
    return f"고친 글에 목표 이야기가 있습니다.{result} 맞는지 확인해 주세요."


def take_goal_talk(text: str, app: str) -> tuple[str, list[tuple[str, str]]]:
    """'목표'가 든 문장을 뺀 글과, 뺀 (바로 뒤에 있던 다른 문장, 문장)입니다. 앱 문장(app)은 버립니다."""
    text = text.replace(app, "")
    sentences = [s for line in text.split("\n") for s in _SENTENCE.split(line.strip()) if s]
    held = [
        (next((other for other in sentences[n:] if "목표" not in other), ""), sentence)
        for n, sentence in enumerate(sentences, 1)
        if "목표" in sentence
    ]
    return _filtered(text, lambda s: "목표" not in s).strip(), held


def put_back(text: str, held: list[tuple[str, str]]) -> str:
    """빼 둔 문장을, 바로 뒤에 있던 문장과 낱말이 가장 많이 겹치는 문장 앞에 되돌립니다. 없으면 맨 뒤이고, 이미 있으면 그대로입니다."""
    for after, sentence in held:
        if _own_key(sentence) in _own_keys(text):
            # 사용자가 요청에 적은 문장을 AI가 옮겨 적었습니다.
            continue
        words = _words(after)
        others = [
            s for line in text.split("\n") for s in _SENTENCE.split(line) if "목표" not in s
        ]
        best = max(others, key=lambda s: len(_words(s) & words), default="")
        if _words(best) & words:
            text = text.replace(best, f"{sentence} {best}", 1)
        else:
            text = f"{text} {sentence}"
    return text


def is_card_result(sentence: str) -> bool:
    """문장 하나가 통째로 카드의 앱 문장인지 봅니다. 수치는 지금과 달라도 됩니다."""
    return bool(shortfall.CARD_SENTENCE.fullmatch(sentence.strip()))


def card_result(text: str) -> str:
    """카드의 글에 든 첫 앱 문장입니다."""
    return next(filter(is_card_result, _sentences(text)), "")


def _tidy(text: str) -> str:
    return "\n".join(" ".join(line.split()) for line in text.split("\n")).strip()


def with_result(text: str, old: str, new: str) -> str:
    """글의 앱 문장을 새 문장으로 바꿉니다. 앱 문장이 없었으면 맨 앞에 넣습니다."""
    return _tidy(text.replace(old, new) if old and old in text else f"{new} {text}")


def with_card_result(text: str, new: str) -> str:
    """카드의 글에서 with_result처럼 바꿉니다. 실적이나 목표가 바뀌기 전에 넣은 앱 문장도 꼴로 찾아 하나만 남깁니다."""
    old = card_result(text)
    head, _, tail = text.partition(old) if old else ("", "", text)
    head, tail = (_filtered(part, lambda s: not is_card_result(s)) for part in (head, tail))
    return _tidy(f"{head} {new} {tail}")


def overall_results(works: list[Experience], total: int) -> str:
    """종합의 맨 앞에 두는 목표 대비 결과입니다. 판정한 카드만 셉니다. total은 목표값이 있는 목표의 수입니다."""
    reached, missed = (
        [_result(x) for x in works if x.goal_id and outcome(x) == judged]
        for judged in ("이룸", "미달")
    )
    count = len(reached) + len(missed)
    if reached and missed:
        return (
            f"수치 목표 {count}건 가운데 {len(reached)}건을 달성했습니다({', '.join(reached)})."
            f" {len(missed)}건은 이루지 못했습니다({', '.join(missed)})."
        )
    if reached:
        every = "모두 " if 1 < count == total else ""
        return f"수치 목표 {count}건을 {every}달성했습니다({', '.join(reached)})."
    return f"수치 목표 {count}건을 이루지 못했습니다({', '.join(missed)})." if missed else ""


def _result(x: Experience) -> str:
    """'신입 교육 참여 43명', '비용 25% 절감'입니다."""
    name, change = result_name(x.goal_name, x.goal, x.unit, x.goal_kind)
    return " ".join(filter(None, (name, shortfall.card_values(x)[1], change)))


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
    x.actual_guessed = (
        unsure or not reading.sure or reading.is_goal or _left_unread(x) or equals_target(x)
    )


def equals_target(x: Experience) -> bool:
    """실적이 목표값과 같으면 목표나 정원을 실적으로 읽었을 수 있어 확인을 요청합니다."""
    goal = _cell(x.goal, x.unit)
    return any(_has(q, goal) for q in _cell(x.actual, x.unit))


def _readings(x: Experience, answers: str) -> list[tuple[ActualValue, Reading | None]]:
    """원문에 있는 것을 확인한 실적입니다. 단위나 종류가 달라 목표와 견줄 수 없으면 Reading이 없습니다."""
    kept: list[tuple[ActualValue, Reading | None]] = []
    unfinished = {item.number for item in x.items if item.unfinished}
    for actual in x.actuals:
        n = actual.number if 1 <= actual.number <= len(x.memo_units) else 0
        for number, source in ((n, x.said[n - 1] if n else answers), (0, answers)):
            if confirmed(actual.value, actual.unit, actual.quote, source) is not None:
                reading = read_actual(actual, source, x.unit, x.goal_kind)
                if reading and (actual.of != "이룬 값" or number in unfinished):
                    reading = reading._replace(sure=False)
                actual = actual.model_copy(update={"number": number})
                kept.append((actual, reading if actual.kind == x.goal_kind else None))
                break
    if any(r and not r.is_goal and a.of == "이룬 값" for a, r in kept):
        # 이룬 값이 있으면 목표, 정원, 다른 기간, 다른 팀의 수는 실적 후보가 아닙니다.
        kept = [(a, r if a.of == "이룬 값" else None) for a, r in kept]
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
    if len(written) != 1 or not x.unit or any(a.unit == x.unit for a in x.actuals):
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
        and not _is_gap(x, q, sentence)
    ]
    return list(dict.fromkeys(found))


def _is_gap(x: Experience, q: Quantity, sentence: str) -> bool:
    """'목표까지 12명이 부족함'의 12명처럼 모자란 양인지 봅니다. '목표 40명에 미달함'의 40명은 목표값입니다."""
    named = sentence[: q.start].rstrip().endswith("목표")
    short = re.match(r"[이가]?\s*(?:부족|미달|모자)", sentence[q.end :])
    return _calculated(x, q, sentence) or bool(short and not named)


def other_actuals(x: Experience) -> list[str]:
    """줄에 실적으로 적은, 실적 칸과 다른 값입니다."""
    if not x.actual or _is_among(x.actual, candidates(x)):
        return []
    found = [r for a, r in _readings(x, "") if r and a.of == "이룬 값" and not r.is_goal]
    return list(dict.fromkeys(f"{r.value}{x.unit}" for r in found))


def still_says(x: Experience, value: str) -> bool:
    """옛 실적과 같은 수가 줄이나 답에 남아 있는지 봅니다."""
    old = _cell(value, x.unit)
    # Mock은 이유로 받은 답을 칸에만 남깁니다.
    texts = (*x.said, *x.unread, x.contribution, x.cause, x.response, x.plan)
    return any(_has(q, old) for text in texts for q in quantities(_plain(text)))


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
    action = sentence
    result = sentence if quantities(text) else ""
    if number and number == x.short_number:
        # 실적을 적은 문장만 결과입니다. 앱 문장과 겹치면 _card_line이 빼고, 앱 문장이 없으면 남습니다(#338).
        actual = _cell(x.actual, x.unit)
        result = (
            _filtered(sentence, lambda s: any(_has(q, actual) for q in quantities(s))) or sentence
        )
        action = _filtered(sentence, lambda s: s not in result)
    return WorkItem(
        number=number,
        action=action if mine else "",
        result=result,
        team_action="" if mine else sentence,
        achievement=result,
        comment=action if action != result else "",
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
    """줄과 답을 정중한 문장으로 바꾼 글입니다. 끝맺음만 바꾼 문장이 근거 대조에 막히지 않게 근거에 더합니다."""
    numbers = range(1, len(x.memo_units) + 1)
    answers = [*_sentences(_card_answers(x)), *_sentences(x.contribution)]
    return "\n".join(
        (*(own_sentence(x, n, downward=downward) for n in numbers), *map(polite_sentence, answers))
    )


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

    def kept(text: str) -> str:
        return _filtered(text, lambda s: not _repeats_result(x, number, s)) if judged else text

    pair = kept(achievement), kept(comment)
    if (achievement or comment) and not any(pair):
        # 뺀 내용이 앱 문장에 모두 있으므로 빠진 줄이 아닙니다.
        return judged, ""
    return without_claims(x, pair[0]), without_claims(x, pair[1])


def _tells_more(x: Experience, sentence: str) -> bool:
    """목표 이름과 달성 표현 말고도 다른 내용이 있는 문장인지 봅니다."""
    # '참여했습니다' 같은 마지막 서술어는 세지 않습니다.
    told = sentence.strip().rsplit(" ", 1)[0]
    words = _words(SHORT_WORDS.sub(" ", told)) - _words(x.goal_name)
    return any(not _NOT_NAME.match(w) for w in words)


def _repeats_result(x: Experience, number: int, sentence: str) -> bool:
    """실적을 읽은 줄에서 앱 문장과 같은 수치만 되풀이한 문장인지 봅니다."""
    if x.short_number not in (0, number) or _tells_more(x, sentence):
        return False
    # 고치기 전의 목표값을 적은 문장도 앱 문장과 어긋나므로 뺍니다.
    goals = [q for goal in (x.goal, *other_goals(x)) for q in _cell(goal, x.unit)]
    actual, found = _cell(x.actual, x.unit), quantities(sentence)
    return any(_has(q, actual) for q in found) and all(
        _has(q, goals + actual) or _calculated(x, q, _plain(sentence)) for q in found
    )


def drops_old_goal(x: Experience) -> bool:
    """고치기 전의 목표값과 실적만 되풀이한 문장을 초안에서 뺐는지 봅니다."""
    old = [q for goal in other_goals(x) for q in _cell(goal, x.unit)]
    return bool(shortfall.goal_actual_sentence(x)) and any(
        _repeats_result(x, n, s) and any(_has(q, old) for q in quantities(s))
        for n, text in enumerate(x.said[: len(x.memo_units)], 1)
        for s in _sentences(text)
    )


def _join_months(comments: list[str]) -> list[str]:
    """'1월 표를 작성했습니다.', '2월 표를 작성했습니다.'처럼 달만 다른 문장을 한 문장으로 씁니다(#319).

    수치가 있으면 합친 것인지 달마다인지 알 수 없어 그대로 둡니다."""
    months: dict[str, list[str]] = {}
    for comment in comments:
        head = _MONTH_HEAD.fullmatch(comment)
        if head and not quantities(head[2]) and len(_sentences(comment)) == 1:
            months.setdefault(head[2], []).append(head[1])
        else:
            months.setdefault(comment, []).append("")
    return [", ".join(dict.fromkeys(found)) + rest for rest, found in months.items()]


def _compose(x: Experience, texts: Texts, *, downward: bool = False) -> tuple[str, str]:
    """(주요 실적, 셀프 코멘트)입니다. 원문이 다르면 같은 실적 문장도 지우지 않습니다."""
    achievements = [a for a, _ in texts.values()]
    comments = _join_months([c for _, c in texts.values()])
    if x.goal_id:
        judged = shortfall.goal_actual_sentence(x)
        achievements = [judged, *(a for a in achievements if a != judged)]
        lines = " ".join(filter(None, (*achievements, *comments)))
        reasons = [text for _, text in shortfall.draft_parts(x, downward=downward)[1:]]
        # 이유를 줄에도 적었으면 한 번만 씁니다.
        comments = [judged, *comments, *(r for r in reasons if not _repeats(r, lines))]
        comments = [without_claims(x, c) if c != judged else c for c in comments]
    achievement = "\n".join(filter(None, achievements))
    body = unique_sentences(" ".join(filter(None, comments)))
    return achievement, body or closed(x.action) or without_claims(x, x.facts)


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
    judged = "" if x.goal_id else shortfall.goal_actual_sentence(x)
    text = "\n".join((*works, *filter(None, (judged, *reasons, x.contribution))))
    # 카드의 목표 이야기는 보내지 않습니다.
    return take_goal_talk(text, "")[0] if x.goal_id else text


# 빠진 것


def clearly_dropped(x: Experience, number: int) -> bool:
    """사용자가 적은 달성 표현을 빼면 남는 문장이 없는 줄인지 봅니다."""
    return not without_claims(x, own_sentence(x, number)).strip()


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
    judged = shortfall.goal_actual_sentence(x) if x.goal_id else ""
    # 앱 문장이 있는지는 글을 고르기(_plain) 전에 봅니다.
    has_result = bool(judged) and judged in text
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
        if n and has_result:
            # 앱 문장이 대신하는 문장의 수치는 빠진 것이 아닙니다.
            source = "\n".join(s for s in _sentences(source) if not _repeats_result(x, n, s))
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
            # 사용자가 적은 달성 표현뿐이라 뺀 줄은 다시 써도 같습니다.
            if not (x.goal_id and count[n] and clearly_dropped(x, n)):
                reasons.append(f"원문 {n}번의 실적 문장과 코멘트 문장이 모두 비었습니다.")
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
