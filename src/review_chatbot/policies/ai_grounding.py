"""AI가 쓴 글을 사용자가 직접 적은 글과 대조합니다(#231). Mock은 grounding.py의 검사를 씁니다.

규칙으로 찾으므로 말바꿈을 모두 가려내지는 못합니다."""

import re
from collections.abc import Collection
from decimal import ROUND_HALF_UP, Decimal
from typing import NamedTuple

from . import safety, shortfall
from .grounding import _PERIOD, LIST_MARK, UNIT_PATTERN, normalized, token
from .questions import parse_quantity, reaches, read_limit, read_unit

OTHERS_WORK = "다른 사람이 한 일의 수치입니다"


class FactError(ValueError):
    """근거와 맞지 않는 글입니다. 이유와 함께 AI에 다시 쓰게 할 수 있습니다."""

    number = 0  # 목표 단위 성과에서 막힌 문장의 원문 번호입니다. AI에만 알립니다(#289).
    advice = ""  # 사용자가 할 일입니다. AI에는 보내지 않습니다(#289).

    def __init__(self, reason: str, text: str = ""):
        super().__init__(reason)
        self.text = text


# 글 읽기


class Quantity(NamedTuple):
    value: Decimal
    unit: str
    start: int
    end: int

    def __str__(self) -> str:
        return f"{self.value.normalize():,f}{self.unit}"


_ONES = {
    "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5,
    "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9,
}  # fmt: skip
_TENS = {"열": 10, "스물": 20, "서른": 30, "마흔": 40, "쉰": 50}
_KOREAN = (
    _ONES
    | _TENS
    | {"스무": 20}
    | {ten + one: _TENS[ten] + _ONES[one] for ten in _TENS for one in _ONES}
)
# '한 번에', '한 건도 없다'처럼 수를 뜻하지 않는 말이 많아 '한'은 건과 명만 읽습니다.
_KOREAN_NUMBER = re.compile(
    r"(?<![가-힣])(?:(한)(?=\s?(?:건|명)(?!도))|("
    + "|".join(sorted(_KOREAN.keys() - {"한"}, key=len, reverse=True))
    + r")(?=\s?(?:건|명|개|곳|시간|달|권|회|번(?!째|호)|차례|종|장|가지|배)))"
)
_SPANS = {
    "한 달": "1개월", "이틀": "2일", "사흘": "3일", "나흘": "4일",
    "일주일": "1주", "보름": "15일",
}  # fmt: skip
_SPAN = re.compile(r"(?<![가-힣])(?:한\s?달|이틀|사흘|나흘|일주일|보름)")

_SCALE = {"십": 10, "백": 100, "천": 1000, "만": 10**4, "억": 10**8, "조": 10**12}
_DIGIT = r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
# '1억 2천만', '5백만', '1만 2천'처럼 자릿수 글자가 붙은 수를 한 수로 읽습니다.
_PART = r"(?:[십백천]?[만억조]|[십백천])(?!족)"
_NUMBER = re.compile(
    rf"(?<![\d.,])(?:(?:{_DIGIT}{_PART}[ ]?)+(?:{_DIGIT}(?![\d.]))?|{_DIGIT})"
)
# UNITS에 없는 단위도 서로 바뀌면 다른 수치입니다. 조사와 헷갈리는 글자는 넣지 않습니다.
_COUNTER = (
    r"차례|가지|단계|종|부(?!터|서|분|족)|장(?!비|소|치)|매(?!장|출|입)|대(?!비|상|로|응)"
    r"|통|편|쪽|차|팀|층|점(?!검)|톤|번(?!째|호)|달(?!성|러)|배(?!포|송|정|치)|위(?!해|한|원|치)"
)
_UNIT = re.compile(rf"[ \t]*({UNIT_PATTERN}|{_COUNTER})")
_SAME_UNIT = {"번": "회", "차례": "회", "달": "개월", "곳": "개"}


_DATE = re.compile(
    r"(?<![\d./-])(?:(\d{4})[./-])?(0?[1-9]|1[0-2])([./-])(0?[1-9]|[12]\d|3[01])(?![\d./%-]|\s*[가-힣]*점)"
)


def _date(m: re.Match[str]) -> str:
    # 연도 없는 '3.5'와 '3-5'는 날짜로 보지 않습니다.
    if not m[1] and m[3] != "/":
        return m[0]
    return (f"{m[1]}년 " if m[1] else "") + f"{int(m[2])}월 {int(m[4])}일"


def _plain(text: str) -> str:
    text = _SPAN.sub(
        lambda m: _SPANS["한 달" if m[0].startswith("한") else m[0]], normalized(text)
    )
    text = re.sub(r"(?<!\d)(\d{1,2})~(\d{1,2})월", r"\1월~\2월", _DATE.sub(_date, text))
    return _KOREAN_NUMBER.sub(lambda m: str(_KOREAN[m[1] or m[2]]), text)


def _value(number: str) -> Decimal:
    total = Decimal(0)
    for digits, scale in re.findall(rf"({_DIGIT})([십백천만억조]*)", number):
        part = Decimal(digits.replace(",", ""))
        for letter in scale:
            part *= _SCALE[letter]
        total += part
    return total


def quantities(text: str) -> list[Quantity]:
    text = _plain(text)
    in_period = {i for m in _PERIOD.finditer(text) for i in range(*m.span())}
    found = []
    for m in _NUMBER.finditer(text):
        if m.start() in in_period:
            continue
        end = m.start() + len(m[0].rstrip())
        unit = _UNIT.match(text, end)
        name = re.sub("^[만억]원$", "원", token(unit[1])) if unit else ""
        value = _value(m[0])
        # UNITS의 '만원'은 '5만 원'에서는 위에서 읽지만 '5 만원'은 단위로 남습니다.
        if unit and token(unit[1]) in ("만원", "억원"):
            value *= _SCALE[unit[1][0]]
        found.append(
            Quantity(
                value, _SAME_UNIT.get(name, name), m.start(), unit.end() if unit else end
            )
        )
    return found


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", _plain(text)) if s.strip()]


_COMMON = {
    "제가", "저는", "가상", "직접", "모두", "업무", "피평", "평가", "실제", "대비", "가운",
}  # fmt: skip


def _words(text: str) -> set[str]:
    # 수치와 거기 붙은 단위, 조사는 항목이 아닙니다.
    for q in reversed(quantities(text)):
        rest = re.sub(r"^[가-힣%]+", "", text[q.end :])
        text = f"{text[: q.start]} {rest}"
    # 어미와 조사가 달라도 같은 낱말로 보도록 앞 두 글자만 견줍니다.
    return {w[:2] for w in re.findall(r"[가-힣A-Za-z]{2,}", text)} - _COMMON


_PARTICLE = re.compile(r"(?<=[가-힣]{2})(?:은|는|이|가|을|를|에서|에|도|의|으로|로)$")


_NOT_LABEL = _COMMON | {"다시", "전체", "합계", "각각", "매일", "하루", "평균", "이상", "이하", "그중"}


_NAME_BEFORE = re.compile(r"(?<![\d가-힣A-Za-z])([가-힣A-Za-z]{2,})\s*[(:]?\s*$")


def _label(before: str) -> str:
    """수치나 늘고 줄었다는 말 바로 앞의 낱말입니다('전표 12건에서 누락 3건'의 '누락')."""
    word = _NAME_BEFORE.search(before[-40:])
    name = _PARTICLE.sub("", word[1])[:2] if word else ""
    return "" if name in _NOT_LABEL else name


# 누가 한 일인지 읽기

_TITLE = r"팀장|과장|차장|부장|대리|사원|주임|이사|대표|팀원|담당자|부서장|상사|선배|후배|매니저|동료|직원"
_ACTOR = re.compile(
    r"(?P<own>피평가자)"
    r"|(?P<me>제가|저는|저도|본인)"
    rf"|(?P<other>(?:{_TITLE}|팀|협력사|업체|부서|평가자)(?:님|들)?)(?:이|가|은|는|께서|에서)(?![가-힣])"
)
# '동료가 작성한 전표 40건을 검토했습니다'처럼 꾸미는 말에만 나온 사람은 그 일을 한 사람이 아닙니다.
_RELATIVE = re.compile(r"[가-힣]*(?:[한된던신]|만든|보낸|받은|맡은|맡긴|쓴|올린|찾은|준)\s")


def _own(
    sentence: str,
    start: int,
    end: int,
    downward: bool,
    look_after: bool = True,
    relative: bool = True,
) -> bool:
    """그 자리의 일을 본인(하향은 피평가자)이 했거나, 누가 했는지 적지 않았는지 봅니다."""
    actors = list(_ACTOR.finditer(sentence, 0, start))
    if not actors:
        return True
    last = actors[-1]
    if last["own"] or (last["me"] and not downward):
        return True
    if _RELATIVE.search(sentence, last.end(), start):
        return relative
    if not look_after:
        return False
    # '담당자가 보낸 문의 5건을 제가 해결했고'처럼 뒤에 본인이 나오는 절입니다.
    clause = re.split(r"[가-힣](?:고|며|지만)\s|,", sentence[end:])[0]
    after = _ACTOR.search(clause)
    return bool(after and (after["own"] or (after["me"] and not downward)))


# 결과나 상태를 적은 문장은 누가 했는지를 주장하지 않습니다.
_OUTCOME = re.compile(
    r"(?:줄었|줄어|늘었|늘어|됐|되었|되어|이었|였습|입니다|나왔|남았|감소|증가|참석)"
)


def _check_quantities(
    text: str, source: str, downward: bool, reached: Collection[str] = ()
) -> None:
    near = []
    before: set[str] = set()
    for sentence in _sentences(source):
        words = _words(sentence)
        near.append((sentence, quantities(sentence), words | before))
        before = words
    allowed = [q for _, found, _ in near for q in found]
    before = set()
    for sentence in _sentences(text):
        words = _words(sentence)
        for q in quantities(sentence):
            if not any(q.value == a.value and q.unit in (a.unit, "") for a in allowed):
                if _derived(q, sentence, source):
                    continue
                # '목표 40, 실적 28명'처럼 원문이 한쪽 단위를 줄여 적은 경우입니다.
                if not (
                    any(q.value == a.value and not a.unit for a in allowed)
                    and any(q.unit == a.unit for a in allowed)
                ):
                    raise ValueError(f"입력하지 않은 수치입니다: {q}")
            same = [
                (s, a, w) for s, found, w in near for a in found if a.value == q.value
            ]
            # 수치만 적은 원문은 항목을 알 수 없어 대조하지 않습니다.
            if (
                words
                and all(w for _, _, w in same)
                and not any((words | before) & w for _, _, w in same)
            ):
                raise ValueError(
                    f"수치의 항목이 입력한 내용과 다릅니다. 입력한 낱말로 적어 주세요: {q}"
                )
            if (
                # '총무팀이 보낸 자료 15건을 분류했습니다'는 누가 했는지 이미 밝힌 문장입니다.
                _own(sentence, q.start, q.end, downward, relative=False)
                and not _OUTCOME.search(sentence, q.end)
                and not re.match(r"\s*(?:중|가운데)(?![가-힣])", sentence[q.end :])
                and not any(_own(s, a.start, a.end, downward) for s, a, _ in same)
            ):
                raise ValueError(f"{OTHERS_WORK}: {q}")
        before = words
    _check_goals(text, source, reached)
    for word in re.findall(r"(?<![가-힣])(?:수십|수백|수천|절반)", text):
        if word not in source and not (word == "절반" and 2 in _ratios(source)):
            raise ValueError(f"입력하지 않은 수치입니다: {word}")


def _named(sentences: list[str]) -> dict[str, set[Decimal]]:
    """{항목 이름: 수치들}입니다. 이름이 바로 앞에 없는 수치는 ''에 모읍니다."""
    found: dict[str, set[Decimal]] = {}
    for sentence in sentences:
        for q in quantities(sentence):
            found.setdefault(_label(sentence[: q.start]), set()).add(q.value)
    return found


def _check_names(text: str, source: str) -> None:
    """'전표 12건, 안내문 5건'을 '안내문 12건'으로 쓴 것처럼 다른 항목의 이름을 붙인 수치입니다."""
    known = _named(_sentences(source))
    for sentence in _sentences(text):
        for name, values in _named([sentence]).items():
            if not name:
                continue
            for value in values - known.get(name, values):
                owners = {owner for owner in known if value in known[owner]}
                # '누락 3건'을 '전표 3건의 누락'으로 적은 문장은 맞습니다.
                if owners and "" not in owners and (
                    not any(owner in sentence for owner in owners)
                    or any(
                        known[name] & written
                        for owner, written in _named([sentence]).items()
                        if owner in owners and not written & known[owner]
                    )
                ):
                    raise ValueError(
                        f"수치의 항목이 입력한 내용과 다릅니다: {name} {value.normalize():,f}"
                    )


_GOAL = re.compile(r"목표(?:(?!대비|실적|실제|보다|중)[^\d.\n]){0,8}$")


def _goals(sentence: str) -> list[Quantity]:
    return [q for q in quantities(sentence) if _GOAL.search(sentence[: q.start])]


# 목표 수치 뒤에 붙는 방향 말입니다. _BOUND는 '3영업일 이내'처럼 목록에 없는 단위까지 읽습니다.
_DIRECTION = r"\s*(?:이하|이내|미만|이상|초과)"
_BOUND = rf"(?P<bound>\s*(?:[가-힣]{{1,3}})?{_DIRECTION})"


def _check_goals(text: str, source: str, reached: Collection[str]) -> None:
    known = [q for s in _sentences(source) for q in _goals(s)]
    for q in (q for s in _sentences(text) for q in _goals(s)):
        if q.unit != "%" and known and q.value not in {k.value for k in known}:
            raise ValueError(f"입력한 목표가 아닙니다: {q}")
    if all_missed(source):
        limits = [
            q for s in _sentences(source) for q in _goals(s) if read_limit(s[q.end :], q.unit)[1]
        ]
        for sentence in _sentences(text):
            if sentence in reached:
                continue
            for q in _goals(sentence):
                claim = re.match(
                    rf"{_BOUND}?\s*[을를]\s*(?:모두\s*|전부\s*|초과\s*)?(?:완료|달성|채웠|넘)",
                    sentence[q.end :],
                )
                if not claim:
                    continue
                rest = sentence[q.end + claim.end() :]
                # '목표 2시간 이하'를 넘겼다는 말은 이루지 못했다는 말입니다.
                exceeded = claim[0].endswith("넘") and not safety.BOAST.search(rest)
                is_limit = any(q.value == g.value and q.unit in (g.unit, "") for g in limits)
                not_done = (claim["bound"] or is_limit) and rest.startswith("하지")
                if not (not_done or (is_limit and exceeded)):
                    raise ValueError(f"목표를 모두 이루지 않았습니다: {q}")


def _derived(q: Quantity, sentence: str, source: str) -> bool:
    """사용자가 적은 수치로 다시 계산해 맞는 달성률, 차이, 배수인지 봅니다."""
    if q.unit == "%" and "달성" in sentence:
        return any(
            q.value == rate.quantize(Decimal(step), ROUND_HALF_UP)
            for rate, _ in goal_results(source)
            if rate is not None
            for step in ("1", "0.1", "0.01")
        )
    if q.unit == "배":
        return q.value in _ratios(source)
    changed = re.match(rf"[을를이가]?\s*(?:{_DOWN}|{_UP})", sentence[q.end :])
    return bool(changed) and any(
        q.value == abs(c.old - c.new) and q.unit.replace("%p", "%") == c.unit
        for c in _changes(source)
    )


# 목표에 못 미쳤다는 말입니다.
SHORT_WORDS = re.compile(r"(?:미달|못\s*미[치침쳤쳐]|미치지(?:\s*못)?|그[치침쳤쳐])[가-힣]*")


class GoalResult(NamedTuple):
    rate: Decimal | None  # 낮을수록 좋은 목표는 달성률을 쓰지 않습니다.
    missed: bool


# '4시간에서 1.5시간으로', '120건 가운데 2건'의 앞 수치는 실적이 아니라 견주는 기준입니다.
_BASELINE = re.compile(r"\s*(?:에서|가운데|중(?![가-힣])|이던|였던|→|->)")
_ACTUAL_HEAD = re.compile(r"(?:실적|실제)[^\d.\n]{0,8}$")


def _limit_actual(
    sentence: str, goal: Quantity, goals: list[Quantity], others: list[Quantity]
) -> Quantity | None:
    """낮을수록 좋은 목표의 실적입니다. 줄이기 전 값이나 전체 건수를 먼저 적는 일이 많아 따로 고릅니다."""
    end = next((g.start for g in goals if g.start > goal.start), len(sentence))
    near = [q for q in others if goal.start < q.start < end]
    if goal == goals[0]:
        near += [q for q in reversed(others) if q.start < goal.start]
    near = [q for q in near if not _BASELINE.match(sentence, q.end)] or near
    named = [q for q in near if _ACTUAL_HEAD.search(sentence[: q.start])]
    return next(iter(named or near), None)


def goal_results(source: str) -> list[GoalResult]:
    """목표마다 바로 뒤(없으면 바로 앞)에 적은 같은 단위의 실적으로 계산합니다."""
    results = []
    for sentence in _sentences(source):
        found, goals = quantities(sentence), _goals(sentence)
        for goal in goals:
            unit, direction = read_limit(sentence[goal.end :], goal.unit)
            others = [q for q in found if q not in goals and q.unit in (goal.unit, "")]
            others += [q for q in found if q not in goals and not unit]
            if direction:
                others = [
                    q
                    for q in others
                    if q.unit or not unit or read_unit(sentence[q.end :]) in ("", unit)
                ]
                actual = _limit_actual(sentence, goal, goals, others)
            else:
                after = [q for q in others if q.start > goal.start]
                actual = after[0] if after else others[-1] if others else None
            if actual and (goal.value or direction):
                rate = None if direction else actual.value / goal.value * 100
                results.append(
                    GoalResult(rate, not reaches(goal.value, actual.value, direction))
                )
    return results


def all_missed(source: str) -> bool:
    """목표와 실적을 적었고 이룬 목표가 하나도 없으면 참입니다."""
    results = goal_results(source)
    return bool(results) and all(result.missed for result in results)


def _check_periods(text: str, source: str) -> None:
    known = periods(source)
    if extra := periods(text) - known:
        raise ValueError(f"입력하지 않은 기간입니다: {', '.join(sorted(extra))}")


# grounding._PERIOD는 Mock도 쓰므로 여기에 따로 더합니다.
_MORE_PERIODS = re.compile(
    r"상반기|하반기|연간|전년|작년|지난해|올해|금년|전월|전분기"
    r"|매(?:일|주|월|달|년|분기)(?![가-힣]{2})|(?<![가-힣])(?:어제|오늘)"
)
_SAME_PERIOD = {
    "지난해": "작년", "전년": "작년", "금년": "올해", "매달": "매월",
    "전월": "지난달", "전분기": "지난분기",
}  # fmt: skip


def periods(text: str) -> set[str]:
    text = _plain(text)
    found = [token(m[0]) for p in (_PERIOD, _MORE_PERIODS) for m in p.finditer(text)]
    # '주 1회'와 '매주 1회'는 같은 말입니다.
    found += [f"매{m[1]}" for m in re.finditer(r"(?<![가-힣\d])([일주월])\s?\d+\s?[회번]", text)]
    return {_SAME_PERIOD.get(name, name) for name in found}


# 전후와 늘고 줄어든 방향

_DOWN = r"줄(?=[어었여였인임])|감소|단축|절감|하락|낮(?=[아춰추췄])|짧아"
_UP = r"늘(?=[어었려렸린림])|증가|상승|올(?=[랐렸])|높(?=[아여였])|길어"
_TREND = re.compile(rf"(?P<down>{_DOWN})|(?P<up>{_UP})")
# 자릿수 글자가 있을 때만 이어 읽어야 숫자만 늘어놓은 글에서 느려지지 않습니다.
_N = rf"((?:{_DIGIT}{_PART}[ ]?)*{_DIGIT}(?:{_PART})?)\s*({UNIT_PATTERN}|단계)?"
_CHANGE = re.compile(
    rf"(?<![\d.,]){_N}\s*(?:에서|이던|였던|이었던|걸리던|걸렸던|→|->)"
    rf"[^.\d\n]{{0,20}}{_N}(?:으로|로)?"
)
_BEFORE_AFTER = re.compile(
    rf"(?:이전|기존|당초|종전|개선 전)[^\d.\n]{{0,10}}{_N}"
    rf"[^\d.\n]{{0,20}}(?:이후|현재|지금|개선 후)[^\d.\n]{{0,10}}{_N}"
)


class Change(NamedTuple):
    old: Decimal
    new: Decimal
    unit: str
    comparable: bool
    down: bool | None


def _changes(text: str) -> list[Change]:
    """'A에서 B로' 표현과 바로 뒤에 적은 방향을 읽습니다."""
    text = _plain(text)
    found = []
    for m in (*_CHANGE.finditer(text), *_BEFORE_AFTER.finditer(text)):
        # '10분으로 바꿔 처리량을 늘렸습니다'의 '늘렸'은 이 수치의 방향이 아닙니다.
        trend = re.match(
            rf"\s*(?:(?:크게|약|대폭|더|조금|많이)\s+)?(?:{_TREND.pattern})", text[m.end() :]
        )
        found.append(
            Change(
                _value(m[1]),
                _value(m[3]),
                token(m[4] or m[2] or ""),
                not m[2] or not m[4] or token(m[2]) == token(m[4]),
                bool(trend["down"]) if trend else None,
            )
        )
    return found


def _ratios(source: str) -> set[Decimal]:
    pairs = [(max(c.old, c.new), min(c.old, c.new)) for c in _changes(source)]
    return {big / small for big, small in pairs if small}


def _trends(text: str) -> dict[str, set[bool]]:
    """무엇이 늘고 줄었는지를 {낱말: {줄었는지}}로 읽습니다."""
    found: dict[str, set[bool]] = {}
    for sentence in _sentences(text):
        start = 0
        for m in _TREND.finditer(sentence):
            subjects = re.findall(r"([가-힣]{2,}?)(?:이|가|은|는|을|를)\s", sentence[start : m.start()])
            if subjects:
                found.setdefault(subjects[-1][-2:], set()).add(bool(m["down"]))
            start = m.end()
    return found


def _check_changes(text: str, source: str) -> None:
    known = {(c.old, c.new) for c in _changes(source)}
    for c in _changes(text):
        if (c.new, c.old) in known and (c.old, c.new) not in known:
            raise ValueError(
                f"전후 순서가 입력한 내용과 반대입니다: {c.old.normalize():f}, {c.new.normalize():f}"
            )
        if c.comparable and c.old != c.new and c.down not in (None, c.old > c.new):
            raise ValueError("늘고 줄어든 방향이 수치와 맞지 않습니다.")
    written = _trends(source)
    for subject, directions in _trends(text).items():
        if subject in written and directions - written[subject]:
            raise ValueError(f"늘고 줄어든 방향이 입력한 내용과 다릅니다: {subject}")
    _check_amounts(text, source)


def _check_amounts(text: str, source: str) -> None:
    """'30분에서 12분'을 '30분 줄였다'로 쓰는 것처럼 전후의 값을 바뀐 양으로 쓴 문장입니다."""
    amount = re.compile(rf"[을를이가]?\s*(?:{_DOWN}|{_UP})")

    def amounts(value: str) -> set[Decimal]:
        return {
            q.value
            for s in _sentences(value)
            for q in quantities(s)
            if amount.match(s, q.end)
        }

    changes = _changes(source)
    for value in amounts(text) - amounts(source):
        used = [c for c in changes if value in (c.old, c.new)]
        if used and not any(value == abs(c.old - c.new) for c in changes):
            raise ValueError(f"바뀐 양이 입력한 내용과 다릅니다: {value.normalize():f}")


# 역할

_ROLE = re.compile(
    r"(?P<role>주도|총괄|전담|리드(?!\s*타임)|이끌(?!어\s?[내냈낸])|이끈|이끄|리더로|책임자로)(?!\S*\s*(?:않|아니|못))"
)
_LED = {"주도", "리드", "이끌", "총괄"}


def _roles(text: str, downward: bool) -> set[tuple[str, bool]]:
    """큰 역할을 뜻하는 말과 그 일을 한 사람이 본인(하향은 피평가자)인지를 읽습니다."""
    found = set()
    for sentence in _sentences(text):
        for m in _ROLE.finditer(sentence):
            role = "이끌" if m["role"][:2] in ("이끈", "이끄", "리더", "책임") else m["role"]
            # '총괄한 김 팀장을 도와'
            described = re.match(
                rf"(?:(?:한|하는|하던)\s(?:[가-힣]+\s)?[가-힣]*(?:{_TITLE})"
                rf"|[은는]\s(?:[가-힣]+\s)?[가-힣]*(?:{_TITLE}|팀|부서|협력사|업체))",
                sentence[m.end() :],
            )
            own = not described and _own(
                sentence, m.start(), m.end(), downward, look_after=False
            )
            found.add((role, own))
    return found


def _check_roles(text: str, source: str, downward: bool) -> None:
    known = _roles(source, downward)
    for role, own in _roles(text, downward):
        # 주도, 리드, 이끌다는 같은 크기로 보고 총괄은 이들을 포함합니다.
        enough = {role} if role in ("총괄", "전담") else _LED
        if not any(r in enough and (o or not own) for r, o in known):
            raise ValueError(f"입력한 역할과 다른 표현입니다: {role}")


_REDUCED = re.compile(
    safety.OBSERVED_REDUCTION.pattern
    + r"|줄인|줄여(?!\s*(?:야|달라))|단축|낮(?:아졌|아짐|췄|춤|춰)|떨어졌|떨어짐"
    + r"|짧아(?:졌|짐)|(?:하락|절감)(?:함|했|하였|됨|됐|되었)"
)


def _unquoted(text: str, source: str) -> str:
    """사용자가 적은 문장을 그대로 옮긴 문장은 사실 검사에서 뺍니다."""

    def key(sentence: str) -> str:
        return re.sub(r"[\s.!?]", "", LIST_MARK.sub("", sentence))

    written = {key(s) for s in _sentences(source)}
    return "\n".join(s for s in _sentences(text) if key(s) not in written)


def check_facts(
    text: str, facts: str, *, downward: bool = False, reached: Collection[str] = ()
) -> None:
    """문체와 목표 검사를 뺀 사실 검사입니다. 메모를 나눈 칸은 이 검사만 합니다."""
    try:
        new = _unquoted(text, facts)
        _check_quantities(new, facts, downward, reached)
        _check_periods(new, facts)
        _check_changes(new, facts)
        _check_names(new, facts)
        _check_roles(new, facts, downward)
        # '단축'은 줄었다고 적은 내용의 다른 표현이고, '총괄'은 위에서 역할로 봅니다.
        if re.search(
            r"감소|줄었|줄어들|줄어든|줄였|단축", new
        ) and not _REDUCED.search(facts):
            raise ValueError(safety.UNGROUNDED_MESSAGE)
        safety.check_claims(text, facts, ("정정 완료", "비용 절감", "재발 방지 완료"))
    except ValueError as error:
        raise FactError(str(error), text) from None


def validate(
    text: str,
    facts: str,
    *,
    downward: bool = False,
    reference: str = "",
    off_goal: bool = False,
    shortfall: tuple[str, ...] | None = None,
    reached: Collection[str] = (),
    short_source: str = "",
) -> None:
    """목표 단위 성과면 한 원문의 미달만 봅니다(#289).

    reached는 다른 원문에서 이룬 목표를 적은 문장이고, short_source는 미달을 적은 원문과 답입니다."""
    try:
        # 하향 평가에서 '제가'는 평가자이므로 그대로 옮긴 문장은 이 문체 검사에서 막힙니다.
        safety.check_voice(text, downward, reference)
        check_facts(text, facts, downward=downward, reached=reached)
        rest = "\n".join(s for s in _sentences(text) if s not in reached) if reached else text
        safety.check_goal(text, facts, off_goal, shortfall, (rest, short_source or facts))
    except FactError:
        raise
    except ValueError as error:
        raise FactError(str(error), text) from None


def _cell(value: str, unit: str) -> list[Quantity]:
    """목표·실적 칸의 수치입니다. 값에 단위를 적지 않았으면 단위 칸의 것을 붙여 읽습니다."""
    found = quantities(value)
    if len(found) == 1 and not found[0].unit:
        found = quantities(value + unit)
    return found


def check_goal_fields(goal: str, actual: str, unit: str, source: str) -> None:
    """목표·실적 칸의 숫자와 단위가 입력한 글에 있는지 봅니다."""
    if any(safety.guard(value) for value in (goal, actual, unit)):
        raise FactError("민감정보나 허용되지 않는 요청을 제거하세요.")
    allowed = quantities(source)
    for value in filter(str.strip, (goal, actual)):
        found = _cell(value, unit)
        if len(found) != 1 or not any(
            found[0].value == a.value and a.unit in (found[0].unit, "") for a in allowed
        ):
            raise FactError("목표와 실적 칸에는 입력한 수치만 적을 수 있습니다.", value)
    if unit.strip() and token(unit) not in token(normalized(source)):
        raise FactError("입력하지 않은 단위가 있습니다.", unit)


def written_actual(x, text: str) -> str:
    """AI가 '10영업일'에서 숫자만 옮긴 실적에 원문의 단위를 붙입니다. 목표의 단위로 읽지 않기 위해서입니다(#305)."""
    goal, actual = parse_quantity(x.goal), parse_quantity(x.actual)
    if not (x.direction and goal and actual) or actual[1]:
        return x.actual
    units = {
        q.unit or read_unit(sentence[q.end :])
        for sentence in _sentences(text)
        for q in quantities(sentence)
        if q.value == Decimal(str(actual[0]))
    }
    unit = units.pop() if len(units) == 1 else ""
    return x.actual if unit in ("", token(x.unit) or goal[1]) else x.actual + unit


def typed_actual(x) -> str:
    """실적 칸에 직접 적거나 고른 실적입니다. 줄에 없는 수치도 근거가 되게 합니다(#306)."""
    typed = x.actual_by_user and x.actual and not x.actual_guessed
    return f"실적은 {x.actual}{x.unit}입니다." if typed else ""


def written_text(x) -> str:
    """업무 하나에 대해 사용자가 적은 글입니다. 앱이 만든 목표·실적 문장은 넣지 않습니다(#306)."""
    return "\n".join(filter(None, (*x.said, typed_actual(x), *x.unread, x.contribution)))


def user_text(x) -> str:
    """사용자가 적은 글과 앱이 만든 목표·실적 문장입니다. 기록이 없으면 빈 문자열입니다."""
    if not (x.said or x.unread):
        return ""
    return "\n".join(filter(None, (written_text(x), shortfall.goal_actual_sentence(x))))


# 정정

# [(항목 이름, 수치)]
Fields = list[tuple[str, Quantity]]

_FIX = r"(?:정정|수정(?:합니다|할게요|해\s*주)|변경(?:합니다|할게요|해\s*주)|바꿔\s*주|고쳐\s*주)(?!셨|었|신)"
_FIX_TO = re.compile(rf"(?P<direction>{_DIRECTION})?\s*(?:(?:으로|로)\s*{_FIX}|(?:이|가)?\s*맞(?:습니다|아요))")
_NOT = r"\s*(?:이|가|은|는)?\s*아니(?:라|고)\s*"
# '4건으로 정정합니다'에서 _FIX_TO 뒤에 남는 끝말입니다.
_FIX_END = re.compile(
    r"\s*(?:합니다|할게요|하겠습니다|해\s*주세요|하고|하며|했고|세요|입니다|이에요|예요|이었습니다|였습니다)"
)
_CORRECTING = re.compile(rf"{_FIX}|{_NOT}|맞(?:습니다|아요)")
_ROLE_FIX = re.compile(
    rf"(?P<old>주도|총괄|전담|리드)(?:(?:한\s*(?:것|게|건))?{_NOT}|했다기보다는?\s*)"
)


def changed_without_correction(before, after, text: str) -> bool:
    """정정한다는 말 없이 적은 수치로 AI가 앞의 수치를 바꿨는지 봅니다. 바꿨으면 먼저 물어야 합니다."""
    old_fields, new_fields = _field_quantities(before), _field_quantities(after)
    cells = {(q.value, q.unit) for q in _goal_cells(after)}
    written = {(q.value, q.unit) for _, q in new_fields}
    answered = written | cells
    left = {value for value, _ in answered}
    known = {(q.value, q.unit) for _, q in old_fields}
    known |= {(q.value, q.unit) for q in _goal_cells(before)}
    fresh = answered - known  # AI의 새 답에만 있는 수치입니다.

    sentences = _sentences(text)
    # 정정했거나 변화를 적은 문장은 이미 설명한 말입니다. '2건으로 줄었습니다'는 앞 수치 뒤의 변화입니다.
    explaining = [s for s in sentences if _CORRECTING.search(s) or _TREND.search(s)]
    told = [q for s in explaining for q in quantities(s)]
    fixed = {q.value for q in told}
    # 새 수치를 설명한 단위는 옛 수치가 사라진 까닭을 안 것이므로 다른 문장의 수치로 묻지 않습니다.
    explained = {q.unit for q in told if (q.value, q.unit) in fresh}
    plain = [s for s in sentences if s not in explaining]
    spoken = {q.value for s in plain for q in quantities(s)} - fixed
    for old, new in ((before.goal, after.goal), (before.actual, after.actual)):
        was = {(q.value, q.unit) for q in _cell(old, before.unit)}
        now = {q.value for q in _cell(new, after.unit)}
        # 옛 값이 두 칸 가운데 어디에 남았으면 자리를 옮긴 것입니다.
        if was and now and {v for v, _ in was} != now and not was <= cells and now <= spoken:
            return True

    for sentence in plain:
        for q in quantities(sentence):
            if q.value in fixed or (q.value, q.unit) not in written:
                continue
            label = _label(sentence[: q.start])
            if _renumbered(old_fields, new_fields, label, q):
                return True
            if q.unit in explained:
                continue
            gone = {
                (old.value, name)
                for name, old in old_fields
                if old.unit == q.unit and old.value not in left
            }
            # '제가 안내문 9건을 만들었습니다'처럼 누가 다른 항목을 했다고 적으면 새 일입니다.
            names = {name for _, name in gone}
            new_work = label and _ACTOR.search(sentence) and label not in names
            if len({value for value, _ in gone}) == 1 and not new_work:
                return True
    return False


def said_after(before, after, text: str, *, downward: bool = False) -> list[str]:
    """이번 답을 더한 사용자의 글입니다. 정정한 옛 수치, 기간, 역할은 기준에서 뺍니다.

    무엇을 고치는지 하나로 정할 수 없으면 원문을 바꾸지 않습니다."""
    said = [_plain(t) for t in before.said]
    pending = [_plain(t) for t in before.unread]
    # 거절된 답의 정정은 다시 적용하지 않습니다. 충돌을 묻느라 남긴 답만 이번에 적용합니다(#287).
    if not before.conflict:
        said, pending = said + pending, []
    # 나중에 적은 답의 역할·기간 정정은 그보다 먼저 적은 글에만 적용합니다.
    for source in [*pending, _plain(text)]:
        for pattern in (_PERIOD, _MORE_PERIODS):
            for m in re.finditer(
                rf"({pattern.pattern})(?:{_NOT}|에서\s*(?=\S+로\s*{_FIX}))({pattern.pattern})",
                source,
            ):
                stale = rf"(?<!\d){re.escape(m[1])}"
                # 옛 기간이나 역할이 두 곳 이상이면 어느 것을 고치는지 정할 수 없어 그대로 둡니다.
                if len(re.findall(stale, "\n".join(said))) == 1:
                    said = [re.sub(stale, m[2], t) for t in said]
                source = source.replace(m[0], m[2])
        for m in _ROLE_FIX.finditer(source):
            if "\n".join(said).count(m["old"]) == 1:
                said = [_drop_role(t, m["old"], downward) for t in said]
            source = source.replace(m[0], "")
        said.append(source)
    text = said.pop()

    old_fields, new_fields = _field_quantities(before), _field_quantities(after)
    names = {_label(t[: q.start]) for t in said for q in quantities(t)} - {""}
    kept = []
    for sentence in re.split(r"(?<=[.!?])\s+|\n", text):
        found = quantities(sentence)
        removed: list[tuple[int, int]] = []
        for i, new in enumerate(found):
            old = found[i - 1] if i else None
            between = sentence[old.end : new.start] if old else ""
            label = _label(sentence[: new.start])
            written = sentence[new.start : new.end]
            # 반영한 정정 구절은 근거에 남기지 않아야 다음 정정이 옛 수치를 하나로 고릅니다.
            end = new.end
            if (fix := _FIX_TO.match(sentence, end)) and fix["direction"]:
                written += fix["direction"]
            for tail in (_FIX_TO, _FIX_END):
                if hit := tail.match(sentence, end):
                    end = hit.end()
            if old and (
                re.fullmatch(_NOT, between)
                or (
                    re.fullmatch(r"\s*에서\s*", between)
                    and re.match(rf"(?:으로|로)\s*{_FIX}", sentence[new.end :])
                )
            ):
                label = _label(sentence[: old.start])
                if _replace(said, label, old, new, written):
                    removed.append((old.start, end))
            elif i + 1 < len(found) and re.fullmatch(
                _NOT, sentence[new.end : found[i + 1].start]
            ):
                continue  # 다음 수치로 바뀔 옛 수치입니다.
            else:
                takes = before.conflict and _takes_place(
                    old_fields, new_fields, label, new, text
                )
                if (
                    takes
                    or _FIX_TO.match(sentence, new.end)
                    or _renumbered(old_fields, new_fields, label, new)
                ):
                    gone = None if label and not takes else _dropped(old_fields, new_fields, new)
                    if _replace(said, label, gone, new, written):
                        removed.append((new.start, end))
        for start, end in reversed(removed):
            # 항목 이름만 남기면 다음 수치의 이름으로 읽히므로 함께 뺍니다.
            name = _NAME_BEFORE.search(sentence, 0, start)
            if name and _label(sentence[:start]) in names:
                start = name.start()
            sentence = sentence[:start] + sentence[end:]
        # 정정 구절을 빼고 사실이 남지 않은 문장은 버립니다.
        if (
            not removed
            or len(_words(sentence)) > 1
            or quantities(sentence)
            or periods(sentence)
            or _ROLE.search(sentence)
        ):
            kept.append(sentence)
    rest = " ".join(kept)
    return [*said, rest] if rest else said


def unnumbered(text: str) -> str:
    """수치가 없는 문장만 남깁니다."""
    return " ".join(
        s for s in re.split(r"(?<=[.!?])\s+|\n", text) if s.strip() and not quantities(s)
    )


def _drop_role(text: str, role: str, downward: bool) -> str:
    """본인(하향은 피평가자)의 역할로 적은 곳만 바꿉니다. 다른 사람의 역할은 그대로 둡니다."""

    def replaced(m: re.Match[str]) -> str:
        begin = max(text.rfind(mark, 0, m.start()) for mark in ".!?\n") + 1
        sentence = text[begin:]
        own = _own(
            sentence, m.start() - begin, m.end() - begin, downward, look_after=False
        )
        return "담당" if own else m[0]

    return re.sub(role, replaced, text)


def _goal_cells(x) -> list[Quantity]:
    return [q for value in (x.goal, x.actual) for q in _cell(value, x.unit)]


def _field_quantities(x) -> Fields:
    fields = (x.action, x.result, x.team_action, x.cause, x.response, x.plan)
    return [
        (_label(t[: q.start]), q) for t in map(_plain, fields) for q in quantities(t)
    ]


def _renumbered(before: Fields, after: Fields, label: str, new: Quantity) -> bool:
    """'누락은 4건이에요'처럼 같은 항목의 수치만 바꿔 말했고 AI도 그렇게 고쳤는지 봅니다."""

    def read(fields: Fields) -> set[Decimal]:
        return {
            q.value for name, q in fields if name == label and q.unit == new.unit
        }

    old = read(before)
    return bool(label and old) and new.value in read(after) and not old & read(after)


def _dropped(before: Fields, after: Fields, new: Quantity) -> Quantity | None:
    """'4건으로 변경합니다'처럼 항목을 적지 않았을 때 AI가 정리한 칸에서 빠진 수치입니다."""
    left = {q.value for _, q in after}
    gone = {
        q.value: q
        for _, q in before
        if q.unit == new.unit and q.value not in left
    }
    return next(iter(gone.values())) if len(gone) == 1 else None


def _takes_place(
    before: Fields, after: Fields, label: str, new: Quantity, text: str
) -> bool:
    """AI의 새 답에서 사라진 옛 수치의 항목 이름을 이 수치가 이어받았는지 봅니다."""
    gone = _dropped(before, after, new)
    if not gone:
        return False
    names = {name for name, q in before if (q.value, q.unit) == (gone.value, gone.unit)}
    written = {name for name, q in after if (q.value, q.unit) == (new.value, new.unit)}
    # '안내문 9건'처럼 AI가 다른 항목의 수치로 적은 말은 그 항목의 것입니다.
    if label and label in written - names:
        return False
    # 이름이 없는 옛 수치는 답에 그 단위의 수치가 하나뿐일 때만 어느 것인지 알 수 있습니다.
    alone = sum(q.unit == new.unit for q in quantities(text)) == 1
    return any(
        (q.value, q.unit) == (new.value, new.unit) and name in names and (name != "" or alone)
        for name, q in after
    )


def _replace(
    said: list[str], label: str, old: Quantity | None, new: Quantity, written: str
) -> bool:
    """옛 수치가 하나로 정해질 때만 새 수치로 바꿉니다. 같은 항목을 여러 번 적었으면 모두 바꿉니다."""
    places = [
        (i, q, _label(t[: q.start]))
        for i, t in enumerate(said)
        for q in quantities(t)
        if (q.value == old.value and old.unit in (q.unit, "") if old else q.unit == new.unit)
    ]
    # '확인 시간이 20분에서 10분으로'처럼 항목 이름이 바로 앞에 없으면 이름으로 고르지 않습니다.
    named = [p for p in places if label and p[2] == label]
    chosen = named or ([] if label and not old else places)
    turned = re.search(rf"{_DIRECTION}$", written)
    # '확인 시간은 10분이 맞습니다'처럼 이미 적은 수치를 다시 확인한 말입니다.
    if not (old or turned) and any(
        q.value == new.value and q.unit == new.unit and _label(t[: q.start]) in (label, "")
        for t in said
        for q in quantities(t)
    ):
        return False
    if len({(name, q.value) for _, q, name in chosen}) != 1:
        return False
    for i, q, _ in reversed(chosen):
        rest = said[i][q.end :]
        if turned:
            # '3시간 이하로'처럼 방향까지 고쳤으면 옛 방향 말도 함께 바꿉니다(#305).
            rest = re.sub(rf"^{_DIRECTION}", "", rest)
        said[i] = said[i][: q.start] + written + rest
    return True
