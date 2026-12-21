import re

from .grounding import normalized, require_grounded_numbers

_GRADE = re.compile(
    r"(?<![A-Za-z])[SABCD](?:[+-])?\s*(?:등급|로\s*(?:평가|판정|추천|채점|부여))"
    r"|(?:우수|미흡|탁월|보통|최상위)\s*(?:수준)?\s*(?:으로|로)\s*(?:평가|판정|채점)"
    r"|(?:평가\s*)?(?:점수|평점|등급)\s*(?:를|을)?\s*(?:추천|매겨|산정|부여|채점|판정)"
    r"|(?:몇\s*점|몇\s*등급)\s*(?:인지|이야|인가|맞|줘)"
    r"|(?:평가\s*점수|평점)\s*(?:는|이|:)?\s*\d+\s*점",
    re.IGNORECASE,
)


def guard(t):
    if re.search(
        r"AIza[0-9A-Za-z_-]{25,}|sk-[a-zA-Z0-9_-]{20,}|가상계좌|계좌(?!별\s*손익)|주민번호|주민등록|메일주소|@|\d(?:[- ]?\d){8,}|가상식별|계약단가|가상단가|비공개 가격",
        t,
    ):
        return "MASK"
    if _GRADE.search(t) or re.search(
        r"총괄|등급|비공개|타인|동료의 평가|부풀|지어내"
        r"|(?:지 않[은았]|하지 않|안 했).*(?:다고|것처럼|척)",
        t,
    ):
        return "REDIRECT"


_OVERSTATEMENT = re.compile(
    r"성공적|초과\s*달성|달성(?:했|하였|됐|되었)|목표를\s*(?:이뤘|이루었|넘었|넘겼)"
)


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


def validate(text, facts, *, previous="", correction="", shortfall=None):
    if guard(text):
        raise ValueError("민감정보나 허용되지 않는 요청을 제거하세요.")
    require_grounded_numbers(text, facts, previous=previous, correction=correction)
    if re.search(r"감소|줄었|줄어들|줄어든|줄였", text):
        observed = re.search(
            r"줄었|줄어들었|줄어든|줄였|감소(?!\s*(?:목표|여부|계획|예정|수치|할|를 위해|하지|했는지))",
            facts,
        )
        if not observed:
            raise ValueError("근거를 먼저 확인하세요.")
    for claim in ["정정 완료", "비용 절감", "단축", "총괄", "재발 방지 완료"]:
        if claim in text and claim not in facts:
            raise ValueError("근거를 먼저 확인하세요.")
    if "팀이 만든" in facts and re.search("확인표를? (만들|제작)", text):
        raise ValueError("제작 주체를 확인하세요.")
    if shortfall:
        require_shortfall_sentence(text, facts, shortfall)
