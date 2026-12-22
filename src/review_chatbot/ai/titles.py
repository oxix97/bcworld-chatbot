"""성과 제목 대상을 다듬는 규칙입니다.

대화 경로 Mock 제목(mock.py의 _derive_title·_shortfall_title)과 머리말 없는 붙여넣기 줄의 제목
(splitter.py의 memo_title, #130)이 같은 규칙을 씁니다. 한쪽만 바꾸지 않도록 이 모듈에 둡니다.
"""

import re

from ..policies.grounding import UNIT_PATTERN

CONTEXT_PREFIX = re.compile(
    r"^(?:가상\s+)?(?:[가-힣A-Za-z0-9]+\s+){0,4}"
    r"(?:실습|모의\s*운영|현장|자료실|수리소|공방|가게|도서관|부서|팀)에서\s+"
)
ACTOR_PREFIX = re.compile(r"^(?:제가|저는|직접|가상|피평가자(?:가|는|도))\s+")
# 제목 대상 앞의 '맡은'·'담당한'·'진행한'·'수행한' 같은 꾸밈말(#123). 뒤에 띄어쓰기가 올 때만 떼므로
# '맡은바'·'진행 상황'·'담당자'·'수행평가'처럼 업무 이름에 붙은 말은 그대로 둔다.
ROLE_MODIFIER_WORDS = r"(?:맡(?:은|던|았던|고\s+있는)|(?:담당|진행|수행)(?:한|하는|하던|했던))"
ROLE_MODIFIER = re.compile(rf"^{ROLE_MODIFIER_WORDS}\s+")
NUM_OR_PERIOD = re.compile(
    r"\d{4}\s*년|\d{1,2}\s*(?:월|분기|주차)|\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?"
    r"|지난\s*(?:달|주|분기|해)|이번\s*(?:달|주|분기|해)|올해|작년"
    r"|[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    rf"(?:\s*{UNIT_PATTERN})?"
)
_TITLE_VERBS = (
    r"(대조|분류|분석|정리|점검|검토|확인|적용|작성|개선|수정|정정|조정|관리|수립|구축|전달|공유|운영|코칭|배치"
    r"|정비|배포|통일|도입|제안|교체|표준화|안내)"
)
# 목적어는 '을·를'까지 잡습니다. clean_title_target이 조사를 하나만 떼어 '차이'·'회의'가 잘리지 않습니다(#222).
ACTION_CORE = re.compile(
    rf"(.+?(?:을|를))\s*(?:직접\s+)?(?:다시\s+)?{_TITLE_VERBS}"
    r"(?:했|하였|해|하고|함|한|하)"
)
# '분실 도서 목록 정비 완료'처럼 명사로 끝낸 줄입니다.
DONE_ACTION = re.compile(rf"^(.+?)\s+{_TITLE_VERBS}\s*완료[.]?$")
MAKE_ACTION = re.compile(
    r"(.+?(?:을|를))\s*(?:직접\s+)?(?:만들|제작)(?:었|했|하였|해|하고|함)"
)
FORBIDDEN_TITLE = re.compile(
    r"감소|줄었|줄어들|줄어든|줄였|단축|비용\s*절감|정정\s*완료|재발\s*방지\s*완료"
    r"|총괄|등급|확인표를?\s*(?:만들|제작)"
)


def clean_title_target(text: str) -> str:
    cleaned = CONTEXT_PREFIX.sub("", text.strip())
    while True:
        updated = ROLE_MODIFIER.sub("", ACTOR_PREFIX.sub("", cleaned))
        if updated == cleaned:
            break
        cleaned = updated
    cleaned = NUM_OR_PERIOD.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return re.sub(r"(?:의|을|를|이|가|은|는|에서|에|으로|로)$", "", cleaned).strip()


def fit_title(target: str, suffix: str, limit: int = 30) -> str:
    full = f"{target} {suffix}".strip()
    if len(full) <= limit or not target:
        return full[:limit].strip()
    words = target.split()
    kept: list[str] = []
    for word in reversed(words):
        candidate = " ".join([word, *kept])
        if len(f"{candidate} {suffix}".strip()) > limit:
            break
        kept.insert(0, word)
    return f"{' '.join(kept)} {suffix}".strip() if kept else suffix[:limit].strip()
