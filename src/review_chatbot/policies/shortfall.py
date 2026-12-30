"""목표 미달 사례 초안의 구간(목표·실적 → 원인 → 대응 → 계획) 구성과 라벨."""

import re
from typing import TypedDict, cast

from ..ai.schemas import Draft
from ..ai.titles import ACTOR_PREFIX, ROLE_MODIFIER
from .questions import CHANGE_WORDS, is_shortfall, outcome, shortfall_values
from .writing import (
    ends_with_memo_verb,
    formal,
    memo_will,
    observed_own_sentences,
    observed_sentences,
    polite_sentence,
    sentence_key,
    strip_actor,
)

SEGMENT_LABELS = ("목표·실적", "원인", "대응", "계획")
# 미달 문장을 원인·계획·대응으로 나누는 키워드. 대화(Mock extract_evidence)와 메모 분할(splitter)이 함께 씁니다.
CAUSE_RE = re.compile(r"원인|때문|부족|지연|겹쳐|몰려|어려웠|늦어|못해")
PLAN_RE = re.compile(
    r"하겠습니다|하겠어요|계획|예정|다음\s*(?:분기|달|번|행사|에는)|앞으로는"
)
RESPONSE_RE = re.compile(
    r"제가|저는|피평가자가|피평가자는|직접|대응|조치|재발송|연락|재조율|재배열|재편|분산|투입|적용|신설"
)
# 미달 문장 뒤 절을 '~하고/~해/~하여'에서 나눕니다. '위해·통해·대해·관해·인해'는 연결 어미가 아니라 제외합니다.
CLAUSE_RE = re.compile(
    r"(?<=[가-힣])(?<!을 위)(?<!를 위)(?<!을 통)(?<!를 통)(?<!에 대)(?<!에 관)(?<!로 인)"
    r"(?:하고|해|하여)\s+"
)
# 분할이 행동 절을 끝맺을 때 없애는 연결 어미까지, 겹침을 비교할 때만 더 나눕니다.
_SLOT_CLAUSE_RE = re.compile(CLAUSE_RE.pattern + r"|(?:바꿔|바꾸고|고쳐|배포한 뒤)\s+")
# 분할이 끝맺음을 바꾼 같은 절('적용해' → '적용했습니다.')을 알아보려고 떼는 종결입니다.
_CLAUSE_END = re.compile(r"\s*(?:했습니다|하였습니다|바꿨습니다|고쳤습니다|했음|함)?\.?$")
_TITLE_FRAGMENT = re.compile(
    r"[했였었았]|(?:해|해서|하여|하며|하고|아서|어서|는데|지만|으나|은|는|에는)$"
)
# 명사형('보냄')과 말로 한 과거형('보냈습니다')을 같은 절로 비교합니다.
_PAST_TO_NOUN = (
    ("냈습니다", "냄"),
    ("렸습니다", "림"),
    ("웠습니다", "움"),
    ("쳤습니다", "침"),
    ("았습니다", "음"),
    ("었습니다", "음"),
)
_BULLET = re.compile(r"^(?:[-*•·●]|\d+[.)])\s+")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_TRAILING_QTY = re.compile(r"\d[\d,]*(?:\.\d+)?\s*(?:%p|[가-힣A-Za-z%]*)\s*$")
_TRAILING_JOSA = re.compile(r"(?:의|에서|에|은|는|이|가|을|를|:|,|\s)+$")
_NUMBER = re.compile(r"\s*([+-]?\d[\d,]*(?:\.\d+)?)")
_POLITE_ENDINGS = (
    ("하려고 합니다", "하겠습니다"),
    ("하려고 해요", "하겠습니다"),
    ("겠어요", "겠습니다"),
    ("이에요", "입니다"),
    ("었어요", "었습니다"),
    ("았어요", "았습니다"),
    ("였어요", "였습니다"),
    ("없어요", "없습니다"),
    ("있어요", "있습니다"),
    ("해요", "합니다"),
)
_RIEUL_STEMS = {"들", "열", "늘", "걸", "놀", "알", "밀", "풀"}
# '앞당기겠다고 했습니다', '앞당기기로 했습니다'는 이미 계획을 적은 말입니다.
_PLAN_PAST = re.compile(r"(?<!다고 )(?<!기로 )했(?:습니다|어요)?\.$")
# formal은 '받음'을 '받았습니다'로 끝맺으므로 계획의 메모체는 먼저 바꿉니다(#261).
_PLAN_MEMO = re.compile(r"(?:(찾|받|맡|막)음|없앰)\.?$")
_WILL_END = re.compile(r"겠습니다\.$")


class DraftSegment(TypedDict):
    label: str | None
    text: str


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text.strip()) if s.strip()]


def _will(text: str) -> str:
    """'앞당길게요'·'할게요'를 '앞당기겠습니다'·'하겠습니다'로 바꿉니다."""
    if not text.endswith("게요") or len(text) < 3:
        return text
    last = text[-3]
    code = ord(last) - 0xAC00
    if not 0 <= code < 11172 or code % 28 != 8:
        return text
    stem = last if last in _RIEUL_STEMS else chr(ord(last) - 8)
    return f"{text[:-3]}{stem}겠습니다"


def polite(sentence: str) -> str:
    """한 문장을 정중한 서술형('~습니다.')으로 맞춥니다. 숫자와 내용은 바꾸지 않습니다."""
    text = formal(sentence.strip()).rstrip(".").strip()
    if not text:
        return ""
    converted = _will(text)
    if converted == text:
        for old, new in _POLITE_ENDINGS:
            if text.endswith(old):
                converted = text[: -len(old)] + new
                break
    return f"{converted}."


def plan_sentence(sentence: str) -> str:
    """아직 하지 않은 계획을 완료형이 아닌 '~하겠습니다.'로 씁니다."""
    text = _PLAN_MEMO.sub(lambda m: f"{m[1] or '없애'}겠습니다.", sentence.strip())
    core = text.rstrip(".")
    if ends_with_memo_verb(core):
        text = memo_will(core)
    text = polite(text)
    return _PLAN_PAST.sub("하겠습니다.", text) if text else ""


def _written_name(x, after: str = "목표") -> str:
    """원문이 행위자·꾸밈말을 뺀 '제목 목표'로 시작할 때만 제목을 업무명으로 씁니다(#156).

    제목은 첫 문장의 행동으로 만들거나 기간을 지운 것일 수 있어 그대로 믿지 않습니다.
    after는 원문에서 제목 뒤에 올 수 있는 말입니다."""
    if not x.title or _TITLE_FRAGMENT.search(x.title):
        return ""
    head = _BULLET.sub("", x.source_quote.strip())
    while True:
        updated = ROLE_MODIFIER.sub("", ACTOR_PREFIX.sub("", head))
        if updated == head:
            break
        head = updated
    return x.title if re.match(rf"{re.escape(x.title)}\s*(?:{after})", head) else ""


# '두 곳'은 _plain이 숫자로 읽지만 '한 곳'은 읽지 않아 역할 말과 함께 여기서 봅니다.
_UNSURE_TITLE = re.compile(r"(?<![가-힣])한\s|주도|총괄|전담|리드|책임")
_CORRECTED = re.compile(r"아니라|아니고|아닙|아니에|말고|정정|잘못")


def _may_have_changed(x) -> bool:
    """업무명이 뒤에 적은 답과 다를 수 있으면 참입니다(#287).

    업무명은 정정해도 바뀌지 않으므로 수치, 기간, 역할이 들었거나 정정하는 말을 적었으면 옛 값일 수 있습니다."""
    # ai_grounding이 이 모듈을 가져다 쓰므로 함수 안에서 가져옵니다.
    from .ai_grounding import _plain, periods

    return bool(
        re.search(r"\d", _plain(x.title))  # '두 곳' 같은 한글 수도 숫자로 읽습니다.
        or periods(x.title)
        or _UNSURE_TITLE.search(x.title)
        or _CORRECTED.search(" ".join(x.said))
    )


def subject(x) -> str:
    """목표·실적 문장의 앞부분(업무명)을 사례의 상황·업무·제목에서 찾습니다."""
    # 메모만 있으면 업무명은 사용자가 적은 그대로라, 달라졌을 수 있는 경우가 아니면 상황보다 먼저 씁니다(#287).
    # 가져온 업무의 said는 원문 인용으로 끝납니다. 뒤에 답이 쌓였으면 정정하는 말이 없어도 이름이 달라졌을 수 있습니다.
    only_memo = not x.said or x.said[-1] == x.source_quote
    if only_memo and not _may_have_changed(x) and (name := _written_name(x, ":|목표")):
        return name
    # 머리말 없는 붙여넣기 줄은 업무명이 title에만 있습니다(#156).
    for source in (x.situation, x.task, _written_name(x)):
        sentences = _sentences(source)
        if not sentences:
            continue
        first = sentences[0]
        head = first.split("목표", 1)[0] if "목표" in first else ""
        if not head and not re.search(r"\d", first):
            head = first.rstrip(".")
        head = _TRAILING_JOSA.sub("", _TRAILING_QTY.sub("", head)).strip()
        if head and not re.search(r"\d", head):
            return head
    return ""


def _number(value: str) -> str:
    match = _NUMBER.match(value)
    return match[1] if match else value.strip()


def own_case(x):
    """목표 단위 성과면 미달을 적은 원문만 담은 업무를, 아니면 x를 그대로 돌려줍니다(#289)."""
    # 메모를 나눈 SplitCase에는 원문 단위 칸이 없습니다.
    units = getattr(x, "memo_units", None)
    if not (units and x.short_number and is_shortfall(x)):
        return x
    n = x.short_number
    item = next((i for i in x.items if i.number == n), None)
    return x.model_copy(
        update={
            "memo_units": [],
            "title": units[n - 1].name,
            "source_quote": x.said[n - 1],
            # subject는 원문으로 끝나는 said를 메모만 있는 업무로 봅니다.
            "said": [*x.said[len(units) + 1 :], x.said[n - 1]],
            "unread": [],
            "situation": "",
            "task": "",
            "action": item.action if item else "",
            "result": item.result if item else "",
            "team_action": item.team_action if item else "",
        }
    )


def with_josa(value: str) -> str:
    """'2.5시간으로', '3%로'처럼 받침에 맞는 조사를 붙입니다."""
    last = value[-1]
    coda = (ord(last) - ord("가")) % 28 if "가" <= last <= "힣" else 0
    # 받침이 없거나 ㄹ(8)이면 '로'입니다. 숫자는 영·삼·육만 '으로'입니다.
    josa = "으로" if last in "036" or coda not in (0, 8) else "로"
    return value + josa


def goal_actual_sentence(x) -> str:
    """구조화된 목표·실적으로 만든 정형 문장. 계산된 달성률은 넣지 않습니다."""
    if getattr(x, "goal_id", ""):
        return _card_sentence(x)
    x = own_case(x)
    if not is_shortfall(x):
        return ""
    _, _, unit = cast(tuple[float, float, str], shortfall_values(x))
    head = subject(x)
    # 앞부분이 끝맺은 문장이면 목표 문장과 잇지 않고 끊습니다.
    if head.endswith("니다"):
        head += "."
    prefix = f"{head} " if head else ""
    if x.direction:
        return (
            f"{prefix}목표 {_number(x.goal)}{unit} {x.direction} 대비 실적은"
            f" {with_josa(_number(x.actual) + unit)} 목표에 미치지 못했습니다."
        )
    return (
        f"{prefix}목표 {_number(x.goal)}{unit} 대비 실적은 {_number(x.actual)}{unit}에 그쳐"
        " 목표에 미치지 못했습니다."
    )


# 카드의 결과 문장 꼴입니다. 실적이 바뀌면 앞서 글에 넣은 문장은 지금 문장과 글자가 달라 꼴로 찾습니다.
# 단위에는 '만 원'처럼 빈칸도 들어갑니다. 목표와 실적의 단위가 같을 때만 앱 문장이고, 말을 더했으면 사용자의 글입니다.
CARD_SENTENCE = re.compile(
    r"목표 [+-]?\d[\d,.]*(?P<unit>.*) (?:이상|이하|초과|미만)(?: 줄이기| 늘리기)?"
    r" 대비 실적은 [+-]?\d[\d,.]*(?P=unit)(?:으로|로) 목표(?:를 달성했습니다|에 미치지 못했습니다)\."
)


def _card_sentence(x) -> str:
    """목표 카드의 결과 문장입니다. 업무명은 제목에 있고, 이룬 목표도 씁니다(#306)."""
    judged = outcome(x)
    if not judged:
        return ""
    target, actual = card_values(x)
    end = "목표를 달성했습니다." if judged == "이룸" else "목표에 미치지 못했습니다."
    return f"목표 {target} 대비 실적은 {with_josa(actual)} {end}"


def card_values(x) -> tuple[str, str]:
    """판정한 카드의 ('2시간 이하', '2.5시간')입니다."""
    _, _, unit = cast(tuple[float, float, str], shortfall_values(x))
    target = f"{_number(x.goal)}{unit} {x.direction}{CHANGE_WORDS[x.goal_kind]}"
    return target, _number(x.actual) + unit


def downward_plan(sentence: str) -> str:
    """피평가자의 계획을 3인칭으로: '앞당기겠습니다.' → '앞당기기로 했습니다.'"""
    return _WILL_END.sub("기로 했습니다.", sentence)


def _activities(x) -> list[str]:
    """본인 행동 중 원인·대응·계획에 아직 들지 않은 절입니다(#156)."""
    def stem(clause: str) -> str:
        text = _CLAUSE_END.sub("", strip_actor(clause))
        for past, noun in _PAST_TO_NOUN:
            text = text.replace(past, noun)
        return text

    # 짧은 활동('확인함')이 다른 문장의 일부로 보이지 않게 절 전체가 같을 때만 겹침입니다.
    used = {
        stem(clause)
        for slot in (x.cause, x.response, x.plan)
        for sentence in _sentences(slot)
        for clause in _SLOT_CLAUSE_RE.split(sentence)
    }

    kept: list[str] = []
    for sentence in _sentences(x.action):
        clauses = CLAUSE_RE.split(sentence)
        rest = [c if i == len(clauses) - 1 else f"{c}함" for i, c in enumerate(clauses)]
        rest = [c for c in rest if stem(c) not in used]
        if len(rest) == len(clauses):
            rest = [sentence]
        kept += [polite_sentence(polite(c)) for c in rest]
    # 아직 하지 않은 일은 활동이 아닙니다.
    return [s for s in kept if not _WILL_END.search(s)]


def _reasons(x, downward: bool) -> list[tuple[str | None, str]]:
    """미달의 원인·대응·계획 문장입니다."""
    parts: list[tuple[str | None, str]]
    if downward:
        parts = [("원인", polite(strip_actor(s))) for s in _sentences(x.cause)]
        if not x.empty_response:
            parts += [
                ("대응", s)
                for s in observed_sentences(polite(s) for s in _sentences(x.response))
            ]
        parts += [
            ("계획", s)
            for s in observed_sentences(
                downward_plan(plan_sentence(s)) for s in _sentences(x.plan)
            )
        ]
        return parts
    parts = [("원인", polite(s)) for s in _sentences(x.cause)]
    if not x.empty_response:
        parts += [("대응", polite(s)) for s in _sentences(x.response)]
    return parts + [("계획", plan_sentence(s)) for s in _sentences(x.plan)]


def draft_parts(x, *, downward: bool = False) -> list[tuple[str | None, str]]:
    if getattr(x, "goal_id", "") and x.items:
        # 카드의 활동은 줄마다 쓰므로 여기에 넣지 않습니다(#306).
        main = goal_actual_sentence(x)
        reasons = _reasons(x, downward) if is_shortfall(x) else []
        return [(label, text) for label, text in [("목표·실적", main), *reasons] if text]
    x = own_case(x)
    if not is_shortfall(x):
        return []
    # 업무명이 따로 끊긴 문장이면 구간 이름을 붙이지 않습니다.
    *lead, main = _sentences(goal_actual_sentence(x))
    parts: list[tuple[str | None, str]] = [(None, s) for s in lead] + [("목표·실적", main)]
    activities = _activities(x)
    if downward:
        activities = observed_own_sentences(activities)
    parts += [(None, s) for s in activities]
    parts += _reasons(x, downward)
    return [(label, text) for label, text in parts if text]


def draft(x, title: str, *, downward: bool = False) -> Draft:
    """미달 사례 초안: 실적에는 목표·실적 문장, 셀프 코멘트에는 네 구간을 순서대로 둡니다.

    하향 평가(downward=True)는 대응·계획 구간의 첫 문장을 '피평가자는'으로 시작합니다."""
    parts = draft_parts(x, downward=downward)
    return Draft(
        title=title or "업무 수행 내역",
        achievement=goal_actual_sentence(x),
        body=" ".join(text for _, text in parts),
    )


def segments(body: str, x, *, downward: bool = False) -> list[DraftSegment] | None:
    parts = draft_parts(x, downward=downward)
    if not parts or not body.strip():
        return None
    labels = {sentence_key(text): label for label, text in parts}
    return [
        {"label": labels.get(sentence_key(s)), "text": s} for s in _sentences(body)
    ]


def required_values(x) -> tuple[str, str, str] | None:
    """미달 업무의 (목표, 실적, 방향)입니다."""
    return (_number(x.goal), _number(x.actual), x.direction) if is_shortfall(x) else None
