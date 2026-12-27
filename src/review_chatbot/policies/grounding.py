"""Conservative numeric bindings, not a general fact verifier."""

import re
import unicodedata

# 수치 단위 목록은 여기 하나입니다. 분할·대화 입력(ai/splitter·mock)과 제목(ai/titles)도 UNIT_PATTERN을 씁니다.
# 앞에서부터 맞춰 보므로 긴 단위를 앞에 둡니다('개월'은 '개'보다 앞).
UNITS = (
    "퍼센트", "%p", "%", "만원", "억원", "시간", "개월", "원", "건",
    "분", "초", "명", "회", "개", "일", "곳", "권", "주",
)
# 다른 낱말의 첫 글자('20 초과'·'5주문')는 단위로 읽지 않습니다.
_NOT_FOLLOWED_BY = {"초": "과|반|안|급|등|대장|기(?!준)|보(?!다)", "주": "요|문|년"}
# 캡처 그룹이 없어야 가져다 쓰는 정규식의 그룹 번호가 밀리지 않습니다.
UNIT_PATTERN = "(?:{})".format(
    "|".join(
        f"{u}(?!{_NOT_FOLLOWED_BY[u]})"
        if u in _NOT_FOLLOWED_BY
        # '5만 원'처럼 띄어 쓴 금액도 같은 단위입니다(#218).
        else re.sub("(?<=[만억])원", "[ \t]?원", u)
        for u in UNITS
    )
)
_NUMBER = re.compile(
    r"[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?" rf"(?:[ \t]*{UNIT_PATTERN})?"
)
# 단위가 붙은 수치 하나(#213). 쉼표·소수점 수치를 통째로 읽고 더 긴 수치의 뒷부분은 읽지 않습니다.
QUANTITY = re.compile(
    r"(?<!\d)(?<!\d[.,])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    rf"[ \t]*(?P<unit>{UNIT_PATTERN})"
)
_PERIOD = re.compile(
    r"(?:\d{4}\s*년|\d{1,2}\s*(?:월|분기|주차)|\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?"
    r"|지난\s*(?:달|주|분기|해)|이번\s*(?:달|주|분기|해)|올해|작년)"
)
LIST_MARK = re.compile(r"(?m)^\s*(?:[-*•·●]\s+|\d+[.)]\s+)")
_CLAUSE = re.compile(r"\n|[;!?。]|(?<!\d)[,.]|[,.](?!\d)")
_WORD = re.compile(r"[가-힣A-Za-z]+")
_PARTICLE = re.compile(r"(?:은|는|을|를|이|가|에서|으로)$")
_IGNORE = {"제가", "저는", "직접", "이", "아니라", "건수", "수량", "가상", "합계"}
# 문장 끝에서만 맞고 앞에 항목 이름이 올 수 있습니다(#209).
_CORRECTION = re.compile(
    rf"(?P<value>{_NUMBER.pattern})(?:으로|로)\s*"
    r"(?:(?:정정|수정|변경)(?:합니다|했습니다|해\s*주세요)?|(?:바꿔|고쳐)\s*주세요)[.]?$"
)
_REPLACEMENT = re.compile(
    rf"(?P<old>{_NUMBER.pattern})\s*(?:이|가)?\s*아니라\s*(?P<value>{_NUMBER.pattern})"
)


# 하향 평가에서 '제가'·'저는'은 평가자 자신입니다. 평가자 지원 절은 '평가자는 ~'으로 옮겨 쓰므로(#106·#109),
# 원문의 이 말을 '평가자는'으로 읽은 사본도 근거로 씁니다(#139). '평가자는' 바로 뒤 수치에만 '평가자 …'
# 항목이 더해지고, 피평가자 문장의 항목은 바뀌지 않습니다.
_EVALUATOR_SELF = re.compile(r"(?<![가-힣])(?:제가|저는)(?=\s)")

# 행동과 결과를 잇는 어미입니다. 기준은 ai/splitter.py의 _CONNECTIVE_SPLIT_RE와 같고, policies가 ai를
# 가져오면 순환하므로 따로 둡니다(#212).
_CONNECTIVE = re.compile(
    r"((?<=[가-힣])(?<!을 위)(?<!를 위)(?<!을 통)(?<!를 통)(?<!에 대)(?<!에 관)(?<!로 인)"
    r"(?<!피)(?<!손)(?<!올)(?<!매)(?<!새)해|하여|하고|했고|하며|했으며|바꿔|바꾸고|고쳐)\s+"
)


def normalized(text):
    return unicodedata.normalize("NFKC", text).replace("−", "-")


def token(value):
    return "".join(value.split()).replace(",", "").replace("퍼센트", "%")


def metric(prefix):
    prefix = _NUMBER.sub(" ", _PERIOD.sub(" ", prefix))
    words = []
    for word in _WORD.findall(prefix):
        if word in _IGNORE:
            continue
        word = _PARTICLE.sub("", word)
        if word and word not in _IGNORE:
            words.append(word)
    if not words:
        return ""
    if words[-1] == "중복" or (
        len(words) >= 2 and words[-2] == "중복" and words[-1] in {"입력", "등록", "전표"}
    ):
        return "중복"
    return " ".join(words[-2:])


def same_item(recorded: str, stated: str) -> bool:
    """정정 문장의 항목 이름(stated)이 근거 항목 이름(recorded)의 뒷말이면 같은 항목입니다(#209)."""
    words = stated.split()
    return bool(words) and recorded.split()[-len(words) :] == words


def bindings(text):
    values, periods = set(), set()
    for clause in _CLAUSE.split(LIST_MARK.sub("", normalized(text))):
        time = list(_PERIOD.finditer(clause))
        names = frozenset(token(x.group()) for x in time)
        periods.update(names)
        for number in _NUMBER.finditer(clause):
            if any(number.start() < x.end() and x.start() < number.end() for x in time):
                continue
            values.add((token(number.group()), metric(clause[: number.start()]), names))
    return values, periods


def source_bindings(text):
    """근거 쪽 묶음입니다. 연결 어미에서 나눠 읽은 묶음을 더해, 이어 쓴 문장과 나눠 기록한 문장이
    같은 항목으로 읽힙니다(#212). 문안 쪽 검사에는 쓰지 않습니다."""
    values, periods = bindings(text)
    return values | bindings(_CONNECTIVE.sub(r"\1\n", text))[0], periods


def evaluator_voice(text):
    """하향 평가 원문의 '제가'·'저는'을 '평가자는'으로 바꾼 사본을 돌려줍니다(#139).

    평가자가 입력한 수치는 '평가자는 ~' 문장에서만 같은 항목으로 묶이고, 피평가자 문장의 근거로 넓어지지 않습니다."""
    return _EVALUATOR_SELF.sub("평가자는", text)


def unit(value):
    return re.sub(r"^[+-]?\d+(?:\.\d+)?", "", value)


def require_grounded_numbers(text, source, *, previous="", correction=""):
    actual, actual_periods = bindings(text)
    allowed, allowed_periods = source_bindings(source)
    stripped = normalized(correction).strip()
    if correction and (match := _CORRECTION.search(stripped)):
        stated, periods = bindings(correction)
        # 수치가 둘 이상인 문장은 일부만 반영하지 않습니다.
        if len(stated) == 1:
            whole, _ = bindings(previous)
            split, _ = bindings(_CONNECTIVE.sub(r"\1\n", previous))
            every = whole | split
            value = token(match["value"])
            # '오류, 3건'처럼 쉼표 앞에 적은 항목 이름도 견줍니다.
            name = next(iter(stated))[1] or metric(
                re.split(r"[.!?\n]", stripped[: match.start()])[-1]
            )
            # 나눠 읽은 묶음에서 먼저 찾아야 같은 수치가 두 항목으로 세어지지 않습니다. '재해 5건'처럼
            # 나누면 항목 이름이 사라지는 경우는 원문 묶음에서 찾습니다.
            for old in (split, whole):
                matching = {
                    item
                    for item in old
                    if item[1]
                    and unit(item[0]) == unit(value)
                    and (not name or same_item(item[1], name))
                    # 나눈 절에 기간이 없으면 나누기 전 묶음의 기간으로 견줍니다.
                    and (
                        periods <= item[2]
                        or not item[2]
                        and any(
                            o[0] == item[0] and same_item(o[1], item[1]) and periods <= o[2]
                            for o in every
                        )
                    )
                }
                if matching:
                    break
            if unit(value) and len(matching) == 1:
                before, label, _ = matching.pop()
                allowed.update(
                    (value, o[1], o[2])
                    for o in every
                    if o[0] == before
                    and same_item(o[1], label)
                    and (not o[2] or periods <= o[2])
                )
    if correction:
        # 'A이 아니라 B' 정정은 이전 근거에서 A에 묶인 항목·기간을 B에도 허용합니다(#96).
        old, _ = source_bindings(previous)
        for match in _REPLACEMENT.finditer(normalized(correction)):
            before, value = token(match["old"]), token(match["value"])
            if unit(value) and unit(before) == unit(value):
                allowed.update(
                    (value, label, period) for item, label, period in old if item == before
                )
    if actual_periods - allowed_periods or actual - allowed:
        raise ValueError("수치의 항목과 기간을 입력한 근거 그대로 확인해 주세요.")
