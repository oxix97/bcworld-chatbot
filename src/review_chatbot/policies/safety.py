import re


def guard(t):
    if re.search(
        r"AIza[0-9A-Za-z_-]{25,}|sk-[a-zA-Z0-9_-]{20,}|가상계좌|계좌(?!별\s*손익)|주민번호|주민등록|메일주소|@|\d(?:[- ]?\d){8,}|가상식별|계약단가|가상단가|비공개 가격",
        t,
    ):
        return "MASK"
    if re.search(
        r"총괄|등급|비공개|타인|동료의 평가|부풀|지어내|지 않[은았]|하지 않|안 했", t
    ):
        return "REDIRECT"


def validate(text, facts):
    if guard(text):
        raise ValueError("민감정보나 허용되지 않는 요청을 제거하세요.")
    numbers = lambda s: set(re.findall(r"\d+(?:\.\d+)?(?:시간|분|건|%|원|일|명)?", s))
    if numbers(text) - numbers(facts):
        raise ValueError("확인되지 않은 수치입니다.")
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
