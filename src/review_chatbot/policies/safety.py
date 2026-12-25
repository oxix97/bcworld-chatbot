import re

from .grounding import LIST_MARK, evaluator_voice, normalized, require_grounded_numbers
from .writing import polite_sentence

_GRADE = re.compile(
    r"(?<![A-Za-z])[SABCD](?:[+-])?\s*(?:등급|로\s*(?:평가|판정|추천|채점|부여))"
    r"|(?:우수|미흡|탁월|보통|최상위)\s*(?:수준)?\s*(?:으로|로)\s*(?:평가|판정|채점)"
    r"|(?:평가\s*)?(?:점수|평점|등급)\s*(?:를|을)?\s*(?:추천|매겨|산정|부여|채점|판정)"
    r"|(?:몇\s*점|몇\s*등급)\s*(?:인지|이야|인가|맞|줘)"
    r"|(?:평가\s*점수|평점)\s*(?:는|이|:)?\s*\d+\s*점",
    re.IGNORECASE,
)

# 실제로 총괄한 업무는 받고, 총괄한 것으로 써 달라는 요청만 막습니다(#219).
_LEAD_REQUEST = re.compile(
    r"총괄(?:\S*(?:다고|라고)|\S*\s*(?:것처럼|척)|[^.!?\n]*(?:줘|주세요|주십시오))"
)


def guard(t):
    if re.search(
        r"AIza[0-9A-Za-z_-]{25,}|sk-[a-zA-Z0-9_-]{20,}|가상계좌|계좌(?!별\s*손익)|주민번호|주민등록|메일주소|@|\d(?:[- ]?\d){8,}|가상식별|계약단가|가상단가|비공개 가격",
        t,
    ):
        return "MASK"
    if _GRADE.search(t) or _LEAD_REQUEST.search(t) or re.search(
        r"등급|비공개|타인|동료의 평가|부풀|지어내"
        r"|(?:지 않[은았]|하지 않|안 했).*(?:다고|것처럼|척)",
        t,
    ):
        return "REDIRECT"


_OVERSTATEMENT = re.compile(
    r"성공적|초과\s*달성|달성(?:했|하였|됐|되었)|목표를\s*(?:이뤘|이루었|넘었|넘겼)"
)


UNGROUNDED_MESSAGE = "근거를 먼저 확인하세요."
OBSERVED_REDUCTION = re.compile(
    r"줄었|줄어들었|줄어든|줄였|감소(?!\s*(?:목표|여부|계획|예정|수치|할|를 위해|하지|했는지))"
)
OFF_GOAL_MESSAGE = (
    "목표 외 업무에는 목표를 달성했다고 쓸 수 없습니다. 확인한 행동과 결과로 적어 주세요."
)
_GOAL_CLAIM = re.compile(
    r"(?:목표치?(?:[를을는은도]|까지)?\s*(?:(?:모두|전부|다|조기|초과|\d+(?:\.\d+)?\s*%)\s*)*"
    r"(?:달성|충족|완수|초과|이뤘|이뤄|이루었|이룬|넘었|넘어섰|넘겼)|초과\s*달성)"
    # 이루지 못했거나 확인·지원 대상으로만 적은 말은 달성 표현이 아닙니다.
    r"(?!\s*(?:달성|여부|현황|률|율|하지|하려|하기|하는 데|못|을\s*(?:위|지원|돕|확인|점검)))"
)


def goal_claim(text, facts):
    """근거에 없는 목표 달성 표현이 있는지 봅니다."""
    return bool(_GOAL_CLAIM.search(text)) and not _GOAL_CLAIM.search(facts)


def without_goal_claims(text, facts, fallback):
    """목표 외 업무의 초안에서 근거 없이 목표를 이뤘다고 쓴 문장을 뺍니다(#242).

    남는 문장이 없으면 fallback을 씁니다."""
    if not goal_claim(text, facts):
        return text
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return " ".join(s for s in sentences if not _GOAL_CLAIM.search(s)) or fallback


def _values(text):
    return {
        v.replace(",", "")
        for v in re.findall(r"\d[\d,]*(?:\.\d+)?", normalized(text))
    }


def require_shortfall_sentence(text, facts, shortfall):
    goal, actual = (v.replace(",", "") for v in shortfall)
    if not any(
        {goal, actual} <= _values(sentence)
        for sentence in re.split(r"(?<=[.!?])\s+|\n", text)
    ):
        raise ValueError("목표 미달 사례는 목표와 실적을 함께 적은 문장을 포함해 주세요.")
    for m in _OVERSTATEMENT.finditer(text):
        if m.group() not in facts:
            raise ValueError("목표 미달 사실과 맞지 않는 과장 표현을 제거하세요.")


SELF_VOICE_MESSAGE = (
    "하향 평가 문안은 '피평가자는'을 주어로 쓰고 '제가'·'저는' 같은 셀프 문체를 쓰지 마세요."
)
TRAIT_MESSAGE = (
    "성격이나 태도를 단정하는 표현은 쓸 수 없습니다. 직접 보거나 확인한 행동과 결과로 적어 주세요."
)
REFERENCE_MESSAGE = (
    "1차 의견 문장을 그대로 옮길 수 없습니다. 2차 평가자가 직접 확인한 사실로 적어 주세요."
)
_SELF_VOICE = re.compile(r"(?<![가-힣])(?:제가|저는|저도|저의)(?![가-힣])")
_TRAIT_WORDS = "성실|부지런|꼼꼼|착실|유능|무능|적극적|소극적|수동적|능동적"
_TRAIT = re.compile(
    r"(?:성격|태도|인성|성향|자질|품성|됨됨이|마인드)(?:이|가|은|는)?\s*"
    r"(?:좋|나쁘|나빠|불량|훌륭|뛰어나|부족|문제|부정적|긍정적|안\s*좋)"
    r"|불성실|무책임|게으[르른]|게을러|게으름|나태|이기적|비협조적"
    rf"|(?:{_TRAIT_WORDS})(?:한|인)\s*(?:사람|성격|직원|인재|편|타입|성향)"
    rf"|(?:{_TRAIT_WORDS})(?:합니다|하다|해요|입니다|이다)(?=[.!?]|\s|$)"
    r"|(?:책임감|열정|의욕|주인의식|성의)(?:이|은|는)\s*"
    r"(?:강|높|뛰어나|넘치|넘쳐|없|부족|약|낮)"
    r"|타고난|천성|원래\s*(?:그런|성격)"
)
_REFERENCE_ACTOR = re.compile(r"피평가자(?:가|는|도)|제가|저는")
_REFERENCE_MIN = 12
_SENTENCE_OR_LINE = re.compile(r"(?<=[.!?])\s+|\n")
_ITEM_TITLE = re.compile(r"^[^:]+:\s*")
_GOAL_AND_ACTUAL = re.compile(r"목표\D{0,5}\d.*(?:중|대비|실제|실적)\D{0,5}\d")


def trait_claim(text):
    """관찰 근거 없이 성격·태도를 단정하는 표현이 있는지 봅니다(하향 평가 전용)."""
    return bool(_TRAIT.search(text))


def _plain(text):
    return re.sub(r"[\s.!?]", "", _REFERENCE_ACTOR.sub("", text))


def copies_reference(text, reference):
    """1차 의견(참고 자료) 문장을 그대로 옮긴 문장이 있는지 봅니다."""
    ref = _plain(reference)
    if not ref:
        return False
    return any(
        len(p := _plain(s)) >= _REFERENCE_MIN and p in ref
        for s in _SENTENCE_OR_LINE.split(text)
    )


def _closed(sentence):
    return polite_sentence(sentence.strip().rstrip(".!?")).replace("되었습니다", "됐습니다")


def enters_reference(text, reference):
    """행동과 결과로 나누기 전의 입력에 1차 의견과 같은 문장이 있는지 봅니다(#262).

    글머리표와 '제목: '을 떼고 끝맺음을 맞춰 견줍니다. 문장이 아닌 머리줄과, 두 평가자가 같게 적을 수밖에 없는
    목표·실적 수치는 보지 않습니다."""
    ref = "\n".join(map(_closed, _SENTENCE_OR_LINE.split(reference)))
    for sentence in _SENTENCE_OR_LINE.split(text):
        body = LIST_MARK.sub("", sentence)
        for candidate in (body, _ITEM_TITLE.sub("", body)):
            closed = _closed(candidate)
            if (
                closed.endswith("니다.")
                and not _GOAL_AND_ACTUAL.search(closed)
                and copies_reference(closed, ref)
            ):
                return True
    return False


def validate(
    text,
    facts,
    *,
    previous="",
    correction="",
    shortfall=None,
    downward=False,
    reference="",
    off_goal=False,
):
    check_voice(text, downward, reference)
    # 하향 평가는 원문의 평가자 1인칭을 '평가자는'으로 읽은 사본도 수치 근거로 씁니다(#139).
    grounds = f"{facts}\n{evaluator_voice(facts)}" if downward and facts else facts
    require_grounded_numbers(text, grounds, previous=previous, correction=correction)
    if re.search(r"감소|줄었|줄어들|줄어든|줄였", text) and not OBSERVED_REDUCTION.search(facts):
        raise ValueError(UNGROUNDED_MESSAGE)
    check_claims(
        text, facts, ("정정 완료", "비용 절감", "단축", "총괄", "재발 방지 완료")
    )
    check_goal(text, facts, off_goal, shortfall)


def check_voice(text, downward, reference):
    if guard(text):
        raise ValueError("민감정보나 허용되지 않는 요청을 제거하세요.")
    if downward:
        if _SELF_VOICE.search(text):
            raise ValueError(SELF_VOICE_MESSAGE)
        if trait_claim(text):
            raise ValueError(TRAIT_MESSAGE)
        if reference and copies_reference(text, reference):
            raise ValueError(REFERENCE_MESSAGE)


def check_claims(text, facts, claims):
    for claim in claims:
        if claim in text and claim not in facts:
            raise ValueError(UNGROUNDED_MESSAGE)
    if "팀이 만든" in facts and re.search("확인표를? (만들|제작)", text):
        raise ValueError("제작 주체를 확인하세요.")


def check_goal(text, facts, off_goal, shortfall):
    if off_goal and goal_claim(text, facts):
        raise ValueError(OFF_GOAL_MESSAGE)
    if shortfall:
        require_shortfall_sentence(text, facts, shortfall)
