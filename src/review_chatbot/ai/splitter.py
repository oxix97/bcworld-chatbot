import re

from ..domain.models import GOAL_NAME_MAX
from ..policies import ai_grounding
from ..policies.grounding import (
    UNIT_PATTERN,
    bindings,
    evaluator_voice,
    normalized,
    token,
)
from ..policies.grounding import unit as grounding_unit
from ..policies.questions import compare, read_direction, read_limit, read_unit
from ..policies.safety import _TITLE, OBSERVED_REDUCTION, guard
from ..policies.shortfall import CAUSE_RE, CLAUSE_RE, PLAN_RE, RESPONSE_RE
from ..policies.writing import ends_with_memo_verb, formal, polite_sentence
from .schemas import SplitCase, SplitResult
from .titles import (
    ACTION_CORE,
    DONE_ACTION,
    FORBIDDEN_TITLE,
    MAKE_ACTION,
    ROLE_MODIFIER,
    ROLE_MODIFIER_WORDS,
    clean_title_target,
    fit_title,
)

# 하향 평가에서 평가자 지원 절('제가 ~'·'저는 ~')을 찾습니다. 대화 경로 Mock _downward_support
# (ai/mock.py의 _EVALUEE_SUBJECT·_EVALUATOR_HEAD)와 같은 기준이니 한쪽을 바꾸면 다른 쪽도 봅니다(#106).
EVALUEE_SUBJECT_RE = re.compile(r"피평가자(?:가|는|도)\s")
EVALUATOR_HEAD_RE = re.compile(r"^(?:제가|저는)\s+(.+)$", re.DOTALL)
# 붙여넣기에서 평가자를 3인칭으로 쓴 절('평가자는 ~'·'평가자가 ~', #109)입니다. '^'로 절 첫머리에 묶어
# '피평가자는'·'피평가자가'는 잡지 않습니다. 대화 경로(_downward_support)는 이 규칙을 쓰지 않습니다.
EVALUATOR_NAMED_HEAD_RE = re.compile(r"^평가자(?:는|가)\s+(.+)$", re.DOTALL)


def evaluator_support(clause: str) -> str:
    """평가자 지원 절이면 '평가자는 ~' 문장으로 옮겨 돌려주고, 아니면 빈 문자열을 돌려줍니다.

    피평가자 주어가 함께 있거나 '제가'·'저는'(#106)·'평가자는'·'평가자가'(#109)로 시작하지 않는 절은 옮기지 않습니다."""
    s = clause.strip()
    if EVALUEE_SUBJECT_RE.search(s):
        return ""
    if not (m := EVALUATOR_HEAD_RE.match(s) or EVALUATOR_NAMED_HEAD_RE.match(s)):
        return ""
    return polite_sentence(f"평가자는 {m[1].strip().rstrip('.')}")

_BULLET_RE = re.compile(r"^\s*(?:[-*•·●]\s+|\d+[.)]\s+)")
# '올해 목표: ~'·'목표: ~'·'[목표 A] ~'처럼 목표만 적은 줄입니다(#260).
_GOAL_LABEL = r"[^\[\]:]{0,20}?목표(?:\s?[A-Za-z0-9]{1,2})?"
_GOAL_LINE_RE = re.compile(rf"^(?:\[({_GOAL_LABEL})\]\s*:?|{_GOAL_LABEL}\s*:)\s*(.*)$")
_AMOUNT_RE = re.compile(r"\d[\d,.~]*\s?\S{0,3}")
_SHORTFALL_WORD_RE = re.compile(r"미달|미치지\s*못|그쳤|그침")
# 목표 줄 바로 아래에 이어 적은 실적입니다.
_ACTUAL_LINE_RE = re.compile(rf"^\s*(?:실제|실적|달성)|{_SHORTFALL_WORD_RE.pattern}")
_HEADER_VERB_RE = re.compile(
    r"했습니다|했어요|하였|찾음|줄임|작성함|완료|개선함|교체함|제거함|해소함"
    r"|차단|막았|발견|보완함|삭제함|정리함"
)
_HEADER_SUFFIX_RE = re.compile(
    r"(?:메모|목록|기록|정리|일지|보고|보고서|요약|내역|현황|실적)[.]?$"
)
# 제목 줄이 아닌 문장의 끝입니다('안내문을 고침', '연차를 사용함'). '개요', '모음'은 제목에 씁니다.
_SENTENCE_END_RE = re.compile(r"(?:[다함됨침김림]|(?<!개)요|(?<!모)[음임])[.!]?$")
_COLON_RE = re.compile(r"^([^:\n]{2,40}):\s*(.+)$", re.DOTALL)
# 주제 조사 '은·는'과 꾸미는 어미('찾는 자료'·'받은 신청서', #221)를 끝 글자로 가립니다.
# 받침 뒤의 '는'은 늘 어미이고, 나머지는 표에 있는 말만 어미로 봅니다.
# shortcut: '요금 인하는'처럼 '하'로 끝나는 명사는 주제로 떼지 않아 문장이 통째로 남습니다.
_CODA_SYLLABLES = "".join(chr(c) for c in range(0xAC00, 0xD7A4) if (c - 0xAC00) % 28)
_NOT_MODIFIER = (
    rf"(?<![{_CODA_SYLLABLES}하되쓰에])"
    r"(?<!만드|보내|나오|어오|나가|바꾸|고치|나누|세우|모으|옮기|늘리|알리|줄이|어지| 주|이라|이다|하다|있다|없다|했다|렵다)"
)
_TOPIC_PARTICLE = rf"(?:(?<![받찾많높좋같늦넣않묶읽얻잃놓쌓])은|{_NOT_MODIFIER}는)"
# 목적어가 든 앞부분('표지를 배포해 문의는')은 업무 이름이 아니라 절입니다.
_TOPIC_RE = re.compile(
    r"^(?!(?:제가|저는|내가|나는|팀이|팀은|팀에서|우리는|본인은)(?:\s|$))"
    r"((?:(?![을를]\s).){2,25}?)"
    rf"(?:\s+(?:작업|업무)(?:은|는|에서는|에서)|{_TOPIC_PARTICLE}|에서는)\s+(.+)$",
    re.DOTALL,
)
PERSONAL_ACTOR_RE = re.compile(r"(?:^|[\s,])(?:내가|나는|제가|저는|본인이|직접)(?=\s|$)")
TEAM_ACTOR_RE = re.compile(
    r"(?:^|[\s,])(?:팀이|팀에서|팀은|팀원이|팀원들이|팀 공통)(?=\s|$)"
)
# TEAM_ACTOR_RE가 놓치는 다른 주어입니다. 본인 주어 없는 문장이 본인 행동이 되지 않게 합니다.
OTHER_ACTOR = (
    r"(?:(?:(?:팀|팀원|팀장|동료|선배|후배|파트장|부서|대리|과장|차장|부장|사원|주임|매니저"
    r"|직원|인원|담당자|업체)(?:님)?(?:들)?(?:\s\S{1,3}\s?명)?|[가-힣]+\s?님)"
    r"(?:\s(?:모두|전체|전원)(?:이|가|은|는|도)?|이|가|은|는|도|에서|에서는|께서|께서는)"
    r"|우리(?:는|가))(?=\s)"
)
# '담당자가 놓친'·'담당자가 직접 적어 둔'처럼 주어 뒤가 꾸미는 꼴이면 꾸미는 절의 주어입니다.
# 꾸미는 낱말 앞에는 목적어가 아닌 낱말 하나와 '~어/아' 낱말 하나까지 올 수 있습니다.
# '은·는'으로 끝난 주어는 문장의 주어입니다.
# '동료가 어제 급한 요청을 …'처럼 목적어를 꾸미는 형용사는 표에 있는 말만 가립니다(#218).
# shortcut: 끝 글자로만 봅니다. 표에 없는 형용사는 꾸미는 절이 됩니다. 형태소 분석을 들이면 좁힙니다.
_ADJECTIVE = (
    r"(?:급한|긴급한|시급한|오래된|낡은|새로운|중요한|복잡한|간단한|다양한|비슷한|어려운|많은|잦은)"
)
NOT_MODIFYING = (
    r"(?!(?:(?<=이)|(?<=가)|(?<=에서)|(?<=께서))"
    r"(?:\s+\S+(?<![을를]))?(?:\s+\S*[어아해워와여려겨져쳐춰줘둬봐놔써켜혀꿔])?"
    rf"\s+(?!{_ADJECTIVE}\s)"
    r"\S*(?<!에)(?<!에서)(?<!로)[은는던한된친든쓴준낸온본둔린힌킨진긴꾼눈춘](?=\s))"
)
_TEAM_SUBJECT = r"(?:팀이|팀에서|팀은|팀원이|팀원들이)"
_OTHER_SUBJECT_RE = re.compile(
    rf"(?:^|[\s,])(?:{OTHER_ACTOR}|{_TEAM_SUBJECT}(?=\s)){NOT_MODIFYING}"
)
# 평가자가 피평가자를 부를 때도 쓰는 주어입니다(#271). '대리가 밀린 전표를'과 '대리가 작성한 전표를'은
# 가릴 수 없어 둘 다 찾습니다. '책임이'는 직급이 아닌 뜻이 많아 뺍니다.
_TITLE_SUBJECT_RE = re.compile(
    r"(?:대리|과장|(?<!주)차장|부장|팀장|실장|부서장|주임|매니저|직원|팀원|(?:신입|경력|영업)사원"
    rf"|(?<![가-힣A-Za-z0-9])(?!책임[이은])(?:{_TITLE}))님?"
    r"(?:이|가|은|는|께서는?|\s?혼자서?|\s?본인이)(?=[\s,])"
)
_OWN_SUBJECT = r"(?:내가|나는|제가|저는|본인이|피평가자(?:가|는|도))(?=\s)"
_OWN_SUBJECT_RE = re.compile(rf"(?:^|[\s,]){_OWN_SUBJECT}")
_ACTOR_SPLIT_RE = re.compile(
    r"(?:(?<=고)|(?<=며)|(?<=는데)|(?<=지만)|(?<=으나))\s+"
    rf"(?=(?:{_OWN_SUBJECT}|{_TEAM_SUBJECT}{NOT_MODIFYING}"
    rf"|{OTHER_ACTOR}{NOT_MODIFYING}))"
)
_UNLISTED_SUBJECT_RE = re.compile(
    rf"(?:\S+\s)?[가-힣]*(?!같이|많이|없이)[가-힣](?:이|가|께서)(?=\s){NOT_MODIFYING}"
)
_CHANGED_RE = re.compile(r"됨|됐|되었|졌|줄었|늘었")
# 나눈 앞 절이 '…했고'·'…하고'로 끊기지 않게 끝맺습니다(#203·#207).
# 과거형 글자: 받침 ㅆ(종성 20)인 음절. '있'·'겠'은 뺍니다.
_PAST_SYLLABLES = "".join(
    c for c in map(chr, range(0xAC00 + 20, 0xD7A4, 28)) if c not in "있겠"
)
# 받침 ㅁ(종성 16)인 음절. 메모체 끝맺음('정리함'·'바꿈')에 씁니다.
_MIEUM_SYLLABLES = "".join(map(chr, range(0xAC00 + 16, 0xD7A4, 28)))
_OPEN_PAST_RE = re.compile(rf"([{_PAST_SYLLABLES}])(?:고|으며|며|는데|지만|으나)$")
# 현재형 연결은 표에 있는 동사만 과거형으로 바꿔 없는 말을 만들지 않습니다.
# '줄이'는 넣지 않습니다. 안전 검사(policies/safety.py)가 입력에 없는 감소 표현 '줄였'을 거절합니다.
_PAST_STEMS = {
    "하": "했",
    "만들": "만들었",
    "찾": "찾았",
    "바꾸": "바꿨",
    "고치": "고쳤",
    "나누": "나눴",
    "맡": "맡았",
    "세우": "세웠",
    "모으": "모았",
    "옮기": "옮겼",
    "늘리": "늘렸",
    "알리": "알렸",
    "보내": "보냈",
    "막": "막았",
    "않": "않았",
}
_OPEN_PRESENT_RE = re.compile(rf"({'|'.join(_PAST_STEMS)})(?:고|으며|며)$")
_OBJECT_RE = re.compile(r"[가-힣0-9)][을를]\s")
# 목표 이름 자리에 이미 한 일이나 실적이 적힌 경우입니다. 메모체 끝맺음('…을 바꿈')은 목적어가 있을 때만
# 봅니다. '보관함'·'모임' 같은 명사는 목표로 둡니다.
_DONE_GOAL_RE = re.compile(
    rf"[{_PAST_SYLLABLES}](?!던)|(?:찾음|줄임)$|[을를]\s.*[{_MIEUM_SYLLABLES}]$|^직접\s"
)
_ACTUAL_IN_GOAL_RE = re.compile(
    rf"[(,/]\s*(?:달성|결과)\D{{0,6}}\d|\d\s*(?:{UNIT_PATTERN})만\s|실적\s*/\s*목표"
)
# '중임'·'있음'은 is_past가 과거형으로 보므로 여기서 거릅니다.
_UNDONE_RE = re.compile(r"예정|계획(?:이|임|입)|겠|려고|기로|해야|중임|있음")
_NUM = r"(\d+(?:,\d+)*(?:\.\d+)?)"
_QTY = rf"{_NUM}\s*({UNIT_PATTERN})?"
_GOAL_ACTUAL_PATTERNS = (
    re.compile(
        rf"목표\s*{_QTY}\s*(?:중|대비|→|->|~|에서)\s*(?:(?:실제|실적)\s*)?{_QTY}"
    ),
    re.compile(
        rf"{_QTY}\s*목표(?:에|에서|[ ,/]+)(?:(?:실제|실적)\s*)?{_QTY}(?:만)?\s*"
        r"(?:달성|완료|참석|처리|진행|이수|보수|검토|미달)"
    ),
    re.compile(
        rf"{_QTY}\s*목표(?:에|에서|[ ,/]+)(?:실제|실적)\s*(?:[가-힣]+\s*)?(?:은|는|이|가)?\s*{_QTY}"
    ),
    re.compile(
        rf"목표(?:가|는|은)?\s*{_QTY}.*?(?:실제|실적)\s*(?:[가-힣]+\s*)?(?:은|는|이|가)?\s*{_QTY}"
    ),
)
RESULT_SIGNAL_RE = re.compile(
    r"줄임|줄였|줄었|감소|찾음|찾았|발견|삭제|차단|막았|해소|제거|교체|보완"
    r"|단축|없앴|정정|수정|됐|졌|가능|확인했|받았"
)
# 행동 절과 결과 절을 나누는 연결 어미입니다. 떼어 낸 행동 절을 '~했습니다.'로 끝맺으므로(#136) 연결 어미가
# 아닌 '해'에서는 나누지 않습니다: '위해·통해·대해·관해·인해'(shortfall.CLAUSE_RE와 같은 기준)와
# '해'로 끝나는 명사 '피해·손해·올해·매해·새해'('피했습니다' 같은 없는 말 방지).
_CONNECTIVE_SPLIT_RE = re.compile(
    r"(?<=[가-힣])(?<!을 위)(?<!를 위)(?<!을 통)(?<!를 통)(?<!에 대)(?<!에 관)(?<!로 인)"
    r"((?<!피)(?<!손)(?<!올)(?<!매)(?<!새)해|하고|하여|바꿔|고쳐|배포한 뒤|바꾸고)\s+"
)
# 떼어 낸 행동 절을 문장으로 끝맺는 과거 정중형입니다('대조해 ~' → '대조했습니다.', #136).
_CONNECTIVE_PAST = {
    "해": "했습니다",
    "하고": "했습니다",
    "하여": "했습니다",
    "바꿔": "바꿨습니다",
    "바꾸고": "바꿨습니다",
    "고쳐": "고쳤습니다",
    "배포한 뒤": "배포했습니다",
}
# 전후 수치 변화('8영업일 → 5영업일')입니다.
_BEFORE_AFTER_RE = re.compile(r"\d[\d,.]*\s*[가-힣A-Za-z%]*\s*(?:→|->)\s*\d")
# 전후 수치 앞에 쉼표로 이은 말이나 목적어가 있으면 한 일이 함께 적힌 줄입니다.
_LEADING_ACTIVITY_RE = re.compile(r"[가-힣],\s|[을를]\s+[가-힣]")
_VAGUE_IMPROVE_RE = re.compile(r"(?:개선|해결)(?:했|하였|함)")
CONCRETE_VERB_RE = re.compile(
    r"분석|분류|제작|만들|작성|배포|공유|정리|대조|검토|확인|도입|변경|자동화"
    r"|수정|추가|적용|점검|검증|정비|설계|교육|협의|구축|개발|통일|배치|조율"
    r"|조정|재편|재배치|문서화|코칭|기록|메모|예약|전달|보완|차단|삭제|교체"
    r"|제거|찾음|찾았|줄임|줄였|막았"
)
_COMPLETED_VERB_RE = re.compile(
    r"했습니다|했어요|하였|찾음|찾았|줄임|줄였|작성|완료|개선|교체|제거|해소"
    r"|차단|막았|발견|보완|삭제|정리|통일|배치|조율|조정|재편|재배치|문서화"
    r"|코칭|대조|분석|분류|검수|만들"
)
_NON_WORK_TODO_RE = re.compile(r"(?:필요|예정|해야|할\s*것|할\s*일|확인\s*요망)[.]?$")
_NON_WORK_MEAL_RE = re.compile(r"점심|저녁|식사|회식|간식")
_DAY = r"(?:\d{1,2}[./]\s?\d{1,2}\.?|\d{1,2}월(?:\s?\d{1,2}일)?|\d{1,2}일)"
# '7/10 연차', '- 7/17 팀 회식'처럼 휴가나 회식만 적은 줄입니다. '휴가 신청서를 확인함'은 업무입니다(#319).
_DAY_OFF_RE = re.compile(
    rf"(?:{_DAY}(?:\s*[~-]\s*{_DAY})?\s*)?(?:(?:오전|오후|여름|겨울|팀|부서)\s*)?"
    r"(?:연차|월차|반차|휴가|병가|회식)(?:\s*(?:휴가|사용함?|다녀옴|참석함?))?\.?"
)
_SHORTFALL_PREFIX_RE = re.compile(r"^(.+?),\s*(.+)$", re.DOTALL)
_TASK_ROLE_RE = re.compile(r"담당|맡았|책임")
_FORBIDDEN_CLAIMS = ("정정 완료", "비용 절감", "단축", "총괄", "재발 방지 완료")


def _shortfall_fields(text: str) -> tuple[str, str, str]:
    """미달 업무의 나머지 절을 원인·대응·계획으로 나눕니다.

    대화 경로(Mock _fill_shortfall_sentence)와 같은 키워드(CAUSE_RE·PLAN_RE·RESPONSE_RE)를 씁니다.
    앞쪽 원인 절, 뒤쪽 계획 절을 떼고 남은 가운데를 대응으로 봅니다. 연결 어미에서 끊은 절은 '함'으로 맺습니다."""
    text = text.strip().rstrip(".")
    cuts = list(CLAUSE_RE.finditer(text))
    starts = [0, *(m.end() for m in cuts)]
    ends = [*(m.start() for m in cuts), len(text)]
    pieces = [text[s:e] for s, e in zip(starts, ends, strict=True)]
    n = len(pieces)
    c = 0
    while c < n and CAUSE_RE.search(pieces[c]):
        c += 1
    p = n
    while p > c and PLAN_RE.search(pieces[p - 1]):
        p -= 1

    def span(i: int, j: int) -> str:
        if i >= j:
            return ""
        part = text[starts[i] : ends[j - 1]].strip()
        return part if j == n else part + "함"

    cause, response, plan = span(0, c), span(c, p), span(p, n)
    if response and not RESPONSE_RE.search(response):
        response = ""
    return cause, response, plan


def _collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", normalized(text)).strip()


def extract_goal_actual(text: str) -> tuple[str, str, str]:
    """원문 텍스트에서 명시된 목표·실적 숫자와 공통 단위를 추출합니다."""
    for pattern in _GOAL_ACTUAL_PATTERNS:
        match = pattern.search(text)
        if match:
            goal = match.group(1).strip()
            goal_unit = (match.group(2) or "").strip()
            actual = match.group(3).strip()
            actual_unit = (match.group(4) or "").strip()
            unit = goal_unit if goal_unit and goal_unit == actual_unit else ""
            goal_end = match.end(2 if goal_unit else 1)
            limit_unit, limit = read_limit(text[goal_end:], goal_unit)
            if limit and not unit:
                # 낮을수록 좋은 목표는 단위를 칸마다 적힌 그대로 붙여, 서로 다르면 견주지 않게 합니다(#305).
                if not goal_unit:
                    goal_end = text.index(limit_unit, goal_end) + len(limit_unit)
                actual_unit = actual_unit or read_unit(text[match.end(3) :])
                actual_end = text.index(actual_unit, match.end(3)) + len(actual_unit)
                return text[match.start(1) : goal_end], text[match.start(3) : actual_end], ""
            return goal, actual, unit
    return "", "", ""


def is_past(sentence: str) -> bool:
    words = re.sub(r"[^가-힣\s]", " ", sentence).split()
    if not words:
        return False
    last = words[-1]
    return last.endswith(("함", "음", "임")) or any(ch in _PAST_SYLLABLES for ch in last)


def close_clause(clause: str) -> str:
    """연결 어미로 끝난 절을 '…습니다.'로 끝맺습니다. 바꿀 수 없으면 그대로 돌려줍니다."""
    if (closed := _OPEN_PAST_RE.sub(r"\1습니다.", clause)) != clause:
        return closed
    # 목적어도 행동 동사도 없으면 동사가 아닐 수 있습니다('동료하고').
    if not (_OBJECT_RE.search(clause) or CONCRETE_VERB_RE.search(clause)):
        return clause
    return _OPEN_PRESENT_RE.sub(lambda m: f"{_PAST_STEMS[m[1]]}습니다.", clause)


def close_clauses(clauses: list[str], sentence: str) -> list[str]:
    """한 문장을 나눈 절을 끝맺습니다. 뒤 절이 끝난 일일 때만 '…하고'도 끝난 일로 봅니다(#207)."""
    if is_past(clauses[-1]) and not _UNDONE_RE.search(sentence):
        return [close_clause(c) for c in clauses]
    return [_OPEN_PAST_RE.sub(r"\1습니다.", c) for c in clauses]


def names_other(text: str) -> bool:
    """팀이나 다른 사람이 주어이면 참입니다. 꾸미는 말에만 나오면 거짓입니다."""
    return bool(_OTHER_SUBJECT_RE.search(text))


def names_by_title(text: str) -> bool:
    """피평가자 주어 없이 직급을 주어로 적은 문장이 있으면 참입니다. 누구인지는 판단하지 않습니다(#271)."""
    return any(
        _TITLE_SUBJECT_RE.search(s) and not EVALUEE_SUBJECT_RE.search(s)
        for s in re.split(r"(?<=[.!?])\s+|\n", text)
    )


def names_own(text: str) -> bool:
    """셀프 주어나 피평가자 주어가 있으면 참입니다."""
    return bool(_OWN_SUBJECT_RE.search(text))


def acted(clause: str) -> bool:
    """절이 한 일을 적었으면 참입니다. '찾을 수 있게 됨'·'문의가 줄었고'는 일의 결과입니다."""
    last = clause.split()[-1]
    return not _CHANGED_RE.search(last) and bool(
        _OBJECT_RE.search(clause) or CONCRETE_VERB_RE.search(last)
    )


def _others_work(clause: str) -> bool:
    """본인 주어 없이 다른 사람이 한 일만 적은 절이면 참입니다(#218)."""
    return names_other(clause) and not names_own(clause) and acted(clause)


def _unlisted_work(clause: str) -> bool:
    """'지수가 양식을 만들었고'처럼 목록에 없는 주어가 한 일이면 참입니다(#218).

    사물도 주어가 되므로('제도가 누락을 막았고') 본인 주어와 함께 적은 줄에서만 씁니다."""
    return (
        bool(_UNLISTED_SUBJECT_RE.match(clause))
        and not PERSONAL_ACTOR_RE.search(clause)
        and not names_own(clause)
        and acted(clause)
    )


def split_actor_clauses(text: str) -> list[str]:
    """한 문장에 다른 사람의 주어와 본인 주어가 함께 있으면 연결 어미 기준으로 절을 나눕니다."""
    clauses: list[str] = []
    for sentence in re.split(r"(?<=[.!?])\s+", text.strip()):
        part = sentence.strip()
        if not part:
            continue
        pieces = [p.strip() for p in _ACTOR_SPLIT_RE.split(part) if p.strip()]
        if names_own(part) and (names_other(part) or _unlisted_work(pieces[0])):
            clauses.extend(close_clauses(pieces, part))
        else:
            clauses.append(part)
    return clauses


def _is_header(line: str, total_lines: int) -> bool:
    if total_lines < 2:
        return False
    stripped = line.strip()
    if _BULLET_RE.match(stripped) or ":" in stripped:
        return False
    if _HEADER_VERB_RE.search(stripped):
        return False
    return bool(_HEADER_SUFFIX_RE.search(stripped))


def _is_non_work(block: str) -> bool:
    stripped = block.strip()
    if not stripped or _DAY_OFF_RE.fullmatch(_BULLET_RE.sub("", stripped)):
        return True
    if _BULLET_RE.match(stripped) or ":" in stripped:
        return False
    if _NON_WORK_TODO_RE.search(stripped) and not _COMPLETED_VERB_RE.search(stripped):
        return True
    return bool(
        _NON_WORK_MEAL_RE.search(stripped) and not _COMPLETED_VERB_RE.search(stripped)
    )


def _starts_new_work(prev: str, sent: str) -> bool:
    if _COLON_RE.match(sent) or _TOPIC_RE.match(sent):
        return True
    prev_has_work = bool(
        CONCRETE_VERB_RE.search(prev) or RESULT_SIGNAL_RE.search(prev)
    )
    if not prev_has_work:
        return False
    return bool(
        re.match(
            r"^(?:제가|저는|내가|나는|팀이|팀에서|팀은|팀원들이|본인이|우리는)\b",
            sent,
        )
    )


def _split_line_sentences(line: str) -> list[str]:
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", line.strip()) if s.strip()]
    if len(sentences) <= 1:
        return sentences
    blocks = [sentences[0]]
    for sent in sentences[1:]:
        if _starts_new_work(blocks[-1], sent):
            blocks.append(sent)
        else:
            blocks[-1] = f"{blocks[-1]} {sent}"
    return blocks


def _is_done(text: str) -> bool:
    """이미 한 일을 적은 글이면 참입니다. 끝의 괄호와 문장 부호는 빼고 봅니다."""
    core = re.sub(r"(?:\s*\([^()]*\)|[.!?\s])+$", "", text)
    if names_own(core) or _DONE_GOAL_RE.search(core):
        return True
    # '참여율 높임'은 목표로도 적는 말이라 한 일로 보지 않습니다(#323).
    return formal(core) != core and not ends_with_memo_verb(core)


def _split_goal_line(line: str) -> tuple[str | None, str]:
    """줄을 (목표 이름, 뒤에 이어 쓴 업무)로 나눕니다. 목표 줄이 아니면 (None, 줄)입니다(#260).

    실적이나 이미 한 일이 함께 적힌 줄은 업무가 사라지지 않게 목표 줄로 보지 않습니다."""
    goal_line, *rest = re.split(r"(?<=[^\d\s][.!?])\s+", _BULLET_RE.sub("", line))
    if not (match := _GOAL_LINE_RE.match(goal_line)):
        return None, line
    name = match[2].strip("*. ")
    plain = re.sub(r"[\[\]:~]", " ", line)
    _, colon, detail = name.partition(": ")
    if (
        extract_goal_actual(plain) != ("", "", "")
        or _SHORTFALL_WORD_RE.search(plain)
        or _ACTUAL_IN_GOAL_RE.search(goal_line)
        or _is_done(name)
        # '[목표 A] 업무명: 내용'은 업무 앞에 목표 꼬리표를 붙인 줄입니다.
        or (colon and not _AMOUNT_RE.fullmatch(detail))
    ):
        return None, line
    if _AMOUNT_RE.fullmatch(name):
        # '모집 목표: 50명'은 무엇의 수인지 알 수 있게 줄 전체를 이름으로 씁니다.
        name = goal_line.rstrip(". ")
    # '…한다. 연말까지 100명을 뽑는다.'처럼 이어 쓴 목표 문장입니다.
    while rest and re.search(r"다[.!]?$", rest[0]) and not _is_done(rest[0]):
        name = f"{name}. {rest.pop(0).rstrip('.! ')}"
    return name[:GOAL_NAME_MAX].strip(), " ".join(rest)


def _is_inline_goal(line: str, below: str, bulleted: bool) -> bool:
    """목표 줄이 업무에 이어 적은 '목표: 50명'이고 바로 아래에 실적이 있는지 봅니다.

    앞에 이을 업무가 있는지는 부르는 쪽이 봅니다."""
    return (
        bulleted
        and not _BULLET_RE.match(line)
        and not _BULLET_RE.match(below)
        and bool(_ACTUAL_LINE_RE.search(below))
    )


def _segment_blocks(text: str, *, keep_all: bool = False) -> list[tuple[str, str]]:
    """메모를 (업무 글, 그 업무에 적용되는 목표 줄) 목록으로 나눕니다.

    목표 줄은 다음 목표 줄까지 그 아래 업무에 적용하고, 업무 아래 들여 쓴 목표 줄은 그 업무에만 적용합니다.
    keep_all이면 머리말과 업무 외로 보고 빼는 줄도 남깁니다."""
    raws = [raw for raw in text.splitlines() if raw.strip()]
    lines: list[tuple[str, str | None, int]] = []
    for raw in raws:
        goal, work = _split_goal_line(raw.strip())
        lines.append((work, goal, len(raw) - len(raw.lstrip())))
    works = [work for work, _, _ in lines if work]
    # 메모의 첫 줄이면 목표 줄까지, 목표 줄 아래면 업무만 세어 한 줄뿐인 업무를 머리말로 지우지 않습니다.
    total = len(lines) if lines and lines[0][1] is None else len(works)
    header = works[0] if works and _is_header(works[0], total) else ""
    bulleted = any(_BULLET_RE.match(work) for work in works)

    blocks: list[tuple[str, str]] = []
    current = ""
    # 바로 위 업무의 들여쓰기입니다. 이어 붙일 업무가 없으면(처음, 새 목표 줄 뒤) None입니다.
    work_indent: int | None = None
    for i, (work, goal, indent) in enumerate(lines):
        below = raws[i + 1] if i + 1 < len(raws) else ""
        if (
            goal is not None
            and work_indent is not None
            and _is_inline_goal(raws[i], below, bulleted)
        ):
            # 업무에 이어 적은 '목표: 50명' 바로 아래에 실적이 있으면 미달을 읽을 수 있게 업무 글에 둡니다.
            goal, work = None, raws[i].strip()
        if goal is not None:
            if work_indent is not None and indent > work_indent and not work:
                blocks[-1] = blocks[-1][0], raws[i].strip()
            else:
                current, work_indent = raws[i].strip(), None
        if not work:
            continue
        if work == header:
            header = ""
            if keep_all:
                blocks.append((work, current))
        elif bulleted and work_indent is not None and not _BULLET_RE.match(work):
            block, linked = blocks[-1]
            blocks[-1] = f"{block}\n{work}", linked
        else:
            parts = [work] if bulleted else _split_line_sentences(work)
            blocks.extend((part, current) for part in parts)
            work_indent = indent
    return [b for b in blocks if keep_all or not _is_non_work(b[0])]


# 주제형(_TOPIC_RE) 앞부분을 제목으로 쓰지 않는 경우(#130): 피평가자 주어('피평가자는 ~'·'피평가자가 맡은 ~')로
# 시작하거나, 꾸밈말로 시작하거나('맡은 가상 반품 처리는 ~'), '맡은'·'담당하는'의 '은'·'는'에서 잘린 경우입니다.
_TOPIC_ACTOR_RE = re.compile(r"^피평가자(?:가|는|도)?(?:\s|$)")
_TOPIC_MODIFIER_END_RE = re.compile(rf"(?:^|\s){ROLE_MODIFIER_WORDS}$")


def _plain_topic(match: re.Match) -> bool:
    head = match.group(1).strip()
    cut = match.string[match.start(1) : match.end(1) + 1]
    # 다른 주어와 본인 주어가 섞인 줄은 주어가 든 앞부분을 주제로 떼지 않습니다(#211).
    topic = match.string[: match.start(2)]
    sentence = re.split(r"(?<=[.!?])\s+", match.string)[0]
    mixed = names_own(match.string) and (
        names_other(match.string) or _unlisted_work(_ACTOR_SPLIT_RE.split(sentence)[0])
    )
    return not (
        (mixed and (names_other(topic) or names_own(topic)))
        # '동료는 양식을 바꿨습니다'에서 '동료'를 떼면 남은 말이 본인 행동이 됩니다(#218).
        or (names_other(topic) and _others_work(sentence))
        or _TOPIC_ACTOR_RE.match(head)
        or ROLE_MODIFIER.match(head)
        or _TOPIC_MODIFIER_END_RE.search(cut)
    )


def memo_title(body: str) -> str:
    """머리말 없는 붙여넣기 줄에서 업무 이름 제목을 만듭니다(#130).

    대화 경로 Mock 제목과 같은 규칙(titles.py)으로 행위자·꾸밈말·수치를 떼고, 목표 문장은 '목표' 앞 업무명,
    그 밖에는 '~을 대조했'·'~을 만들었' 같은 행동의 대상과 동사로 만듭니다. 만들 수 없으면 빈 문자열을
    돌려주고, 화면은 초안 제목이나 '업무 수행 내역'을 씁니다. 수치를 넣지 않으므로 제목 근거 검증에 걸리지
    않습니다(#131)."""
    first = re.split(r"(?<=[.!?])\s+", body.strip())[0]
    candidate = ""
    if "목표" in first and extract_goal_actual(first) != ("", "", ""):
        target = clean_title_target(first.split("목표", 1)[0])
        candidate = fit_title(re.sub(r"\s*(?:완료|달성)$", "", target), "")
    elif m := ACTION_CORE.search(first) or DONE_ACTION.search(first):
        candidate = fit_title(clean_title_target(m[1]), m[2])
    elif "팀이 만든" not in first and (m := MAKE_ACTION.search(first)):
        candidate = fit_title(clean_title_target(m[1]), "작성")
    if len(candidate) < 2 or guard(candidate) or FORBIDDEN_TITLE.search(candidate):
        return ""
    return candidate


def split_action_and_result(clause: str) -> tuple[str, str]:
    """결과 신호가 있는 마지막 연결 어미에서 행동 절과 결과 절을 나눕니다.

    행동 절은 연결 어미를 과거 정중형으로 바꿔 문장으로 끝맺습니다('제가 목록을 대조해 차이를 찾았습니다'
    → '제가 목록을 대조했습니다.' + '차이를 찾았습니다'). 끝맺지 않으면 뒤에 붙는 문장과 한 문장으로
    이어집니다(#136)."""
    split_points = list(_CONNECTIVE_SPLIT_RE.finditer(clause))
    for match in reversed(split_points):
        right = clause[match.end() :].strip()
        if right and RESULT_SIGNAL_RE.search(right):
            left = clause[: match.start()].strip()
            if left:
                return f"{left}{_CONNECTIVE_PAST[match[1]]}.", right
    return clause.strip(), ""


# '추가 정비가 필요합니다'는 행동 동사 낱말이 있어도 한 일이 아닙니다(#222).
_NEED_RE = re.compile(r"필요(?:합니다|했습니다|하다|함)?[.]?$")


def _continues_result(clause: str) -> bool:
    """결과 바로 뒤 문장이 행위자도 행동 동사도 없으면 결과를 이어 설명하는 문장으로 봅니다(#136).

    예: '…차이를 찾았습니다. 차이는 입력 누락이었습니다.'의 둘째 문장. 행동으로 두면 초안에서
    결과 앞으로 옮겨져 입력한 순서가 바뀝니다."""
    return not (
        PERSONAL_ACTOR_RE.search(clause)
        or EVALUEE_SUBJECT_RE.search(clause)
        or (CONCRETE_VERB_RE.search(clause) and not _NEED_RE.search(clause))
    )


# 수치 없이 미달 사실만 맺는 문장('미달했습니다.'·'목표에 미치지 못했습니다.')입니다(#152).
_SHORTFALL_STATEMENT_RE = re.compile(r"(?:미달|미치지\s*못|그쳤|그쳐)[가-힣]*[.]?$")


# 목표나 실적 하나만 적고 끝나는 문장('제출률 목표는 95%였습니다.'·'실적 88%.')입니다.
# '목표 고객 방문 30건'·'실제로 방문한 고객은 55명'처럼 다른 수치를 적은 문장은 활동일 수 있어 잡지 않습니다.
_QUANTITY_STATEMENT_RE = re.compile(
    rf"(?:^|\s)(?:목표|실적|실제(?!로\s+\S+[한된]\s))\S*\s(?:(?:\S+\s){{0,3}}\S+[은는이가]\s)?{_NUM}\s*{UNIT_PATTERN}"
    r"(?:이었습니다|였습니다|입니다|이었음|였음|임)?[.]?$"
)


def not_own_action(clause: str, follows_result: bool) -> bool:
    """목표 미달 사례에서 본인 행동·결과로 두지 않는 절이면 참입니다(#151·#152).

    목표·실적 수치가 든 절('…목표 40명 중 실제 28명만 참석해 미달함')은 goal·actual로만 두고, 행위자도
    행동 동사도 없이 미달 사실만 맺는 문장('미달했습니다.')도 두지 않습니다. 결과 뒤가 아닌 자리에서
    행위자도 행동 동사도 없는 원인·계획 문장('원인은 서류 누락이었습니다')은 원인·계획 칸에만 둡니다.
    결과 바로 뒤 설명 문장은 지금처럼 결과에 잇고(#136), 행위자나 행동 동사가 있는 대응 절
    ('제가 … 다시 전달함')은 지금처럼 본인 행동이자 대응입니다."""
    if extract_goal_actual(clause) != ("", "", "") or _QUANTITY_STATEMENT_RE.search(clause):
        return True
    if not _continues_result(clause):
        return False
    return bool(_SHORTFALL_STATEMENT_RE.search(clause)) or (
        not follows_result and bool(CAUSE_RE.search(clause) or PLAN_RE.search(clause))
    )


def _only_before_after(clause: str) -> bool:
    """행위자도 행동도 적지 않고 전후 수치 변화만 적은 절이면 참입니다(#156)."""
    match = _BEFORE_AFTER_RE.search(clause)
    return (
        match is not None
        and _continues_result(clause)
        and not _LEADING_ACTIVITY_RE.search(clause[: match.start()])
    )


def _parse_case(raw_block: str, downward: bool = False) -> SplitCase:
    source_quote = raw_block.strip()
    body = _BULLET_RE.sub("", source_quote).strip()

    colon_match = _COLON_RE.match(body)
    # 하향에서 '평가자는 ~'으로 시작하는 문장은 주제형(_TOPIC_RE)으로 '평가자'를 제목으로 떼지 않습니다(#109).
    evaluator = (
        EVALUATOR_NAMED_HEAD_RE.match(body) if downward and not colon_match else None
    )
    topic_match = _TOPIC_RE.match(body) if not (colon_match or evaluator) else None
    if topic_match and (
        not _plain_topic(topic_match)
        # 주제를 떼면 목표·실적을 읽을 수 없는 문장은 떼지 않습니다(#156).
        or (
            extract_goal_actual(body) != ("", "", "")
            and extract_goal_actual(topic_match[2]) == ("", "", "")
        )
    ):
        topic_match = None
    if colon_match:
        title = colon_match.group(1).strip()
        content = colon_match.group(2).strip()
        situation = title
    elif topic_match:
        title = topic_match.group(1).strip()
        content = topic_match.group(2).strip()
        situation = title
    else:
        title = memo_title(evaluator[1] if evaluator else body)
        content = body
        situation = ""

    clauses = split_actor_clauses(content)
    # 하향 평가에서 평가자 지원 절의 목표·실적은 피평가자의 목표·실적이 아닙니다(#139).
    evaluee_clauses = [c for c in clauses if not (downward and evaluator_support(c))]
    evaluee_text = content if len(evaluee_clauses) == len(clauses) else " ".join(evaluee_clauses)
    goal, actual, unit = extract_goal_actual(evaluee_text)
    # 목표 미달 사례의 목표·실적 절은 goal·actual로만 두고 본인 행동·결과에 넣지 않습니다(#151·#152).
    # 초안은 목표·실적을 정형 문장(goal_actual_sentence)으로 쓰고, 역량 추천은 본인 행동만 봅니다.
    direction = read_direction(evaluee_text, goal, unit)
    shortfall = compare(goal, actual, unit, direction) == "미달"
    task_parts: list[str] = []
    team_parts: list[str] = []
    action_parts: list[str] = []
    result_parts: list[str] = []
    shortfall_texts: list[str] = []

    # 본인 주어와 섞인 줄은 다른 사람 절을 모두 팀 행동으로 옮깁니다(#211). 다른 사람만 나오는 줄은 한 일을
    # 적은 절만 옮깁니다(#218). 목표 미달 사례는 원인·대응일 수 있어 그대로 둡니다.
    has_own = names_own(content)
    after_result = False
    for clause in clauses:
        follows_result, after_result = after_result, False
        if downward and (support := evaluator_support(clause)):
            team_parts.append(support)
            continue
        has_personal = bool(PERSONAL_ACTOR_RE.search(clause))
        if (
            (TEAM_ACTOR_RE.search(clause) and not has_personal)
            or (has_own and names_other(clause) and not names_own(clause))
            or (has_own and _unlisted_work(clause))
            or (not shortfall and _others_work(clause))
        ):
            team_parts.append(clause)
            continue

        if _VAGUE_IMPROVE_RE.search(clause) and not CONCRETE_VERB_RE.search(clause):
            if not situation:
                situation = clause
            continue

        if (
            _TASK_ROLE_RE.search(clause)
            and "담당자" not in clause
            and extract_goal_actual(clause) == ("", "", "")
            and not CONCRETE_VERB_RE.search(clause.replace("담당", ""))
        ):
            task_parts.append(clause)
            continue

        working = clause
        shortfall_match = _SHORTFALL_PREFIX_RE.match(working)
        if shortfall_match:
            prefix = shortfall_match.group(1).strip()
            rest = shortfall_match.group(2).strip()
            prefix_has_shortfall = (
                extract_goal_actual(prefix) != ("", "", "") or "미달" in prefix
            )
            if prefix_has_shortfall and (
                CONCRETE_VERB_RE.search(rest) or _CONNECTIVE_SPLIT_RE.search(rest)
            ):
                if not shortfall:
                    result_parts.append(prefix)
                working = rest

        if extract_goal_actual(working) == ("", "", "") and "미달" not in working:
            shortfall_texts.append(working)
        if shortfall and not_own_action(working, follows_result):
            # 목표·실적 절과 행위자·행동 동사 없는 원인·계획 문장은 본인 행동·결과가 아닙니다(#151·#152).
            # 원인·계획 문장은 위 shortfall_texts로 원인·대응·계획 칸에만 들어갑니다.
            continue
        act, res = split_action_and_result(working)
        if not res and not shortfall and _only_before_after(act):
            # 뒤 문장의 활동까지 결과로 잇지 않도록 after_result는 켜지 않습니다.
            result_parts.append(act)
        elif not res and (
            (follows_result and _continues_result(act))
            or (
                action_parts
                and not has_personal
                and RESULT_SIGNAL_RE.search(act)
                and not CONCRETE_VERB_RE.search(RESULT_SIGNAL_RE.sub("", act))
            )
        ):
            result_parts.append(act)
            after_result = True
        else:
            if act:
                action_parts.append(act)
            if res:
                result_parts.append(res)
                after_result = True

    case = SplitCase(
        title=title,
        situation=situation,
        task=" ".join(task_parts),
        team_action=" ".join(team_parts),
        action=" ".join(action_parts),
        result=" ".join(result_parts),
        goal=goal,
        actual=actual,
        unit=unit,
        source_quote=source_quote,
    )
    if shortfall:
        for text in shortfall_texts:
            for field, value in zip(
                ("cause", "response", "plan"), _shortfall_fields(text), strict=True
            ):
                if value and not getattr(case, field):
                    setattr(case, field, value)
    return case


def split_memo_text(text: str, *, downward: bool = False) -> SplitResult:
    """실적 메모를 독립된 업무 단위 SplitCase 목록으로 나눕니다.

    downward=True(하향 평가)면 평가자 지원 절을 '평가자는 ~'으로 옮겨 team_action에 둡니다(#106)."""
    blocks = _segment_blocks(text)
    if not blocks:
        return SplitResult(cases=[], reject=False)
    return SplitResult(
        cases=[
            _parse_case(block, downward).model_copy(
                update={"goal_name": _split_goal_line(goal_line)[0] or ""}
            )
            for block, goal_line in blocks
        ],
        reject=False,
    )


def _quote_in_source(quote: str, source_text: str) -> bool:
    stripped = quote.strip()
    if not stripped:
        return False
    norm_source = _collapse_ws(source_text)
    if _collapse_ws(stripped) in norm_source:
        return True
    lines = [_collapse_ws(line) for line in stripped.splitlines() if line.strip()]
    return bool(lines) and all(line in norm_source for line in lines)


def _goal_periods(line: str) -> set[str]:
    """목표 줄의 이름표('올해 목표')에 적은 기간입니다. 목표 내용의 기간은 기한일 수 있어 뺍니다(#280)."""
    line = _BULLET_RE.sub("", line)
    match = _GOAL_LINE_RE.match(line)
    return ai_grounding.periods(line[: match.start(2)]) if match else set()


def _in_quote(line: str, quoted: list[str]) -> bool:
    # 글자가 없는 '-' 줄은 모든 '- …' 인용에 들어 있어 뺍니다.
    return bool(re.search(r"\w", line)) and any(line in q or q in line for q in quoted)


def _quote_goal_lines(source_text: str, quote: str) -> list[str]:
    """인용이 든 업무마다 그 업무에 적용되는 목표 줄입니다. 목표 줄이 없는 업무는 빈 문자열입니다."""
    quoted = [_collapse_ws(line) for line in quote.splitlines() if line.strip()]
    found = []
    # AI는 Mock이 빼는 줄도 업무로 나눌 수 있어 모든 줄에서 찾습니다.
    for block, goal_line in _segment_blocks(normalized(source_text), keep_all=True):
        # 세부 줄 하나만 같은 다른 업무의 목표는 쓰지 않습니다.
        first = _collapse_ws(block.splitlines()[0])
        if _in_quote(first, quoted) or _collapse_ws(quote) in _collapse_ws(block):
            found.append(goal_line)
    return found


# 목표 외 업무를 묶는 제목 줄입니다. '기타 문의 40건을 처리함'처럼 한 일을 적은 줄은 아닙니다.
_OFF_GOAL_HEAD_RE = re.compile(
    r"\W*(?:목표\s*(?:외|이외)|기타|그\s*[밖외])(?:의)?"
    r"(?:\s*(?:업무|일|과제|활동|사항|실적))?(?:\s*\([^()]*\))?\W*"
)


def has_goal_line(source_text: str, name: str) -> bool:
    """메모에 이 이름의 목표 줄이 있는지 봅니다."""
    return _collapse_ws(name) in {
        _collapse_ws(_split_goal_line(line.strip())[0] or "")
        for line in normalized(source_text).splitlines()
    }


def _goal_indent(line: str) -> int | None:
    """업무를 이어 쓰지 않은 목표 줄이면 들여쓰기 칸 수입니다."""
    goal, work = _split_goal_line(line.strip())
    return len(line) - len(line.lstrip()) if goal and not work else None


def _certain_goals(text: str) -> str:
    """어느 업무의 것인지 알 수 없는 목표를 빈 목표 줄 '목표:'로 바꾼 메모입니다(#287).

    업무 없이 이어 적은 목표는 짝을 알 수 없고, 목표 외 업무 제목 아래의 업무에는 목표가 없습니다."""
    lines = [line for line in text.splitlines() if line.strip()]
    indents = [_goal_indent(line) for line in lines]
    for i, (line, indent) in enumerate(zip(lines, indents, strict=True)):
        # 업무 아래 들여 쓴 목표는 들여쓰기가 달라 다음 목표 줄과 이어진 것으로 보지 않습니다.
        if indent is not None and indent in indents[max(i - 1, 0) : i] + indents[i + 1 : i + 2]:
            lines[i] = " " * indent + "목표:"
        elif _OFF_GOAL_HEAD_RE.fullmatch(_BULLET_RE.sub("", line)):
            lines[i] = "목표:"
    return "\n".join(lines)


def linked_goal(source_text: str, quote: str) -> str:
    """인용한 업무의 목표 줄이 한 가지일 때 그 목표 이름입니다. 정할 수 없으면 비웁니다(#287)."""
    names = {
        _collapse_ws(_split_goal_line(line)[0] or "")
        for line in _quote_goal_lines(_certain_goals(normalized(source_text)), quote)
    }
    return names.pop() if len(names) == 1 else ""


def heading_periods(source_text: str, quote: str) -> str:
    """업무의 제목 줄과 목표 줄에 적은 기간입니다(#276·#280).

    제목은 다음 제목이 나올 때까지 그 아래 업무에, 목표 줄은 _segment_blocks가 정한 업무에 해당합니다."""
    quoted = [_collapse_ws(line) for line in quote.splitlines() if line.strip()]

    above: set[str] = set()
    group: set[str] = set()
    found: set[str] = set()
    for line in filter(None, map(_collapse_ws, source_text.splitlines())):
        goal = _split_goal_line(line)[0]
        if _in_quote(line, quoted):
            found |= above | group
        elif goal == "" and not _BULLET_RE.match(line):
            # '올해 목표:'만 적은 줄은 그 아래에 나눠 적은 목표를 묶는 제목입니다.
            group = _goal_periods(line)
        elif not (
            _BULLET_RE.match(line)
            or ":" in line.rstrip(":")
            or goal
            or _is_non_work(line)
            or _SENTENCE_END_RE.search(line)
        ):
            above = ai_grounding.periods(line) or above
    for goal_line in _quote_goal_lines(source_text, quote):
        found |= _goal_periods(goal_line)
    return " ".join(sorted(found))


def _numeric_part(value: str) -> str:
    return value[: len(value) - len(grounding_unit(value))] if grounding_unit(value) else value


def _check_quantity_grounding(
    goal: str,
    actual: str,
    unit_val: str,
    source_quote: str,
    allowed_numbers: set[str],
    allowed_periods: set[str],
) -> None:
    norm_quote = _collapse_ws(source_quote)
    unit_tok = token(unit_val) if unit_val.strip() else ""
    if unit_tok:
        if _collapse_ws(unit_val) not in norm_quote:
            raise ValueError("수치의 항목과 기간을 입력한 근거 그대로 확인해 주세요.")
        if not any(grounding_unit(a_num) == unit_tok for a_num in allowed_numbers):
            raise ValueError("수치의 항목과 기간을 입력한 근거 그대로 확인해 주세요.")

    for value in (goal, actual):
        if not value.strip():
            continue
        vals, periods = bindings(value)
        if periods - allowed_periods or not vals:
            raise ValueError("수치의 항목과 기간을 입력한 근거 그대로 확인해 주세요.")
        if _collapse_ws(value) not in norm_quote:
            raise ValueError("수치의 항목과 기간을 입력한 근거 그대로 확인해 주세요.")
        for num, _, _ in vals:
            val_unit = grounding_unit(num)
            if unit_tok and not val_unit:
                matched = f"{num}{unit_tok}" in allowed_numbers
            elif val_unit:
                matched = num in allowed_numbers
            else:
                matched = any(_numeric_part(a_num) == num for a_num in allowed_numbers)
            if not matched:
                raise ValueError("수치의 항목과 기간을 입력한 근거 그대로 확인해 주세요.")


def _check_field_grounding(
    value: str,
    allowed_bindings: set[tuple[str, str, frozenset[str]]],
    allowed_periods: set[str],
) -> None:
    if not value.strip():
        return
    vals, periods = bindings(value)
    if periods - allowed_periods:
        raise ValueError("수치의 항목과 기간을 입력한 근거 그대로 확인해 주세요.")
    for num, label, val_periods in vals:
        matched = any(
            num == a_num
            and val_periods <= a_periods
            and (label == a_label or (label != "" and a_label.endswith(" " + label)))
            for a_num, a_label, a_periods in allowed_bindings
        )
        if not matched:
            raise ValueError("수치의 항목과 기간을 입력한 근거 그대로 확인해 주세요.")


class NoWorkError(ValueError):
    """메모에 실제로 수행한 업무가 없다는 답입니다."""


def validate_split_result(
    result: SplitResult,
    source_text: str,
    *,
    downward: bool = False,
    ai_written: bool = False,
) -> SplitResult:
    """분할 추출 결과가 원문 메모의 사실·수치·주체·안전 정책을 지키는지 검증합니다.

    downward=True(하향 평가)면 원문의 '제가'·'저는'을 '평가자는'으로 읽은 사본도 수치 근거로 씁니다(#139).
    ai_written=True면 바꿔 쓴 문장을 받는 AI용 사실 검사를 씁니다(#230)."""
    if result.reject:
        raise NoWorkError("실제로 수행한 업무를 입력하세요.")

    for case in result.cases:
        if not _quote_in_source(case.source_quote, source_text):
            raise ValueError("원문에 없는 내용이 포함되어 있습니다.")

        fields = (
            case.title,
            case.situation,
            case.task,
            case.team_action,
            case.action,
            case.result,
            case.goal,
            case.actual,
            case.unit,
            case.cause,
            case.response,
            case.plan,
            case.source_quote,
            case.goal_name,
        )
        for val in fields:
            if val and guard(val):
                raise ValueError("민감정보나 허용되지 않는 요청을 제거하세요.")

        if "팀이 만든" in case.source_quote and re.search(
            r"확인표를?\s*(?:만들|제작)", case.action
        ):
            raise ValueError("제작 주체를 확인하세요.")

        written = [
            part
            for part in (
                case.title,
                case.situation,
                case.task,
                case.team_action,
                case.action,
                case.result,
                case.cause,
                case.response,
                case.plan,
            )
            if part
        ]
        if ai_written:
            facts = f"{heading_periods(source_text, case.source_quote)}\n{case.source_quote}"
            for part in written:
                ai_grounding.check_facts(part, facts, downward=downward)
            ai_grounding.check_goal_fields(
                case.goal, case.actual, case.unit, case.source_quote
            )
            continue

        non_quote_text = " ".join(written)
        if re.search(r"감소|줄었|줄어들|줄어든|줄였", non_quote_text) and not (
            OBSERVED_REDUCTION.search(case.source_quote)
        ):
            raise ValueError("근거를 먼저 확인하세요.")

        for claim in _FORBIDDEN_CLAIMS:
            if claim in non_quote_text and claim not in case.source_quote:
                raise ValueError("근거를 먼저 확인하세요.")

        allowed_bindings: set[tuple[str, str, frozenset[str]]] = set()
        allowed_periods: set[str] = set()
        quotes = [case.source_quote]
        if downward:
            quotes.append(evaluator_voice(case.source_quote))
        for quote in quotes:
            quote_bindings, quote_periods = bindings(quote)
            allowed_bindings |= quote_bindings
            allowed_periods |= quote_periods
            quote_body = _BULLET_RE.sub("", quote).strip()
            if colon_quote := _COLON_RE.match(quote_body):
                content_bindings, content_periods = bindings(colon_quote.group(2))
                allowed_bindings |= content_bindings
                allowed_periods |= content_periods
        allowed_numbers = {num for num, _, _ in allowed_bindings}
        _check_quantity_grounding(
            case.goal,
            case.actual,
            case.unit,
            case.source_quote,
            allowed_numbers,
            allowed_periods,
        )
        for val in (
            case.title,
            case.situation,
            case.task,
            case.team_action,
            case.action,
            case.result,
            case.cause,
            case.response,
            case.plan,
        ):
            _check_field_grounding(val, allowed_bindings, allowed_periods)

    return result
