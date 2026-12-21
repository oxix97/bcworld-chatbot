import re

from ..domain.models import DOWNWARD_STAGES, SELF_STAGE, C, Feedback
from ..policies import safety
from ..policies import shortfall as shortfall_policy
from ..policies.grounding import bindings
from ..policies.questions import SHORTFALL_GAPS, is_shortfall
from ..policies.writing import formal, observed, polite_sentence, unique_sentences
from .schemas import Draft, SplitResult
from .splitter import extract_goal_actual, split_memo_text

# 역량 이름 → 본인 행동(action)에서 찾는 근거 키워드. data/competencies.json의 active와 같은 키를 유지합니다.
COMPETENCY_EVIDENCE: dict[str, str] = {
    "문제해결능력": "원인|반려|분석|확인표|지연",
    "전문성": "기준|지침|규격|대조|회계|세무",
    "커뮤니케이션": "공유|설명|조율|협의|회의록|소통",
    "도전성": "처음|새로운|새 방식|새 도구|도입|시도|시범|자동화",
    "책임감": "기한|끝까지|마무리|후속|재확인|인계",
    "조직문화개선": "온보딩|회고|팀 규칙|일하는 방식|협업 방식|칭찬|분위기",
    "Integrity": "규정|절차를 지켜|사실대로|있는 그대로|투명|이해충돌|원칙",
}
_SKILL_ANSWER = "제안|파악|분석|대조|확인|전달|공유"

_CONTEXT_PREFIX = re.compile(
    r"^(?:가상\s+)?(?:[가-힣A-Za-z0-9]+\s+){0,4}"
    r"(?:실습|모의\s*운영|현장|자료실|수리소|공방|가게|도서관|부서|팀)에서\s+"
)
_ACTOR_PREFIX = re.compile(r"^(?:제가|저는|직접|가상|피평가자(?:가|는|도))\s+")
# 제목 대상 앞의 '맡은'·'담당한'·'진행한'·'수행한' 같은 꾸밈말(#123). 뒤에 띄어쓰기가 올 때만 떼므로
# '맡은바'·'진행 상황'·'담당자'·'수행평가'처럼 업무 이름에 붙은 말은 그대로 둔다.
_ROLE_MODIFIER = re.compile(
    r"^(?:맡(?:은|던|았던|고\s+있는)|(?:담당|진행|수행)(?:한|하는|하던|했던))\s+"
)
_NUM_OR_PERIOD = re.compile(
    r"\d{4}\s*년|\d{1,2}\s*(?:월|분기|주차)|\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?"
    r"|지난\s*(?:달|주|분기|해)|이번\s*(?:달|주|분기|해)|올해|작년"
    r"|[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
    r"(?:\s*(?:퍼센트|%p|%|만원|억원|시간|개월|원|건|분|초|명|회|개|일))?"
)
_SITUATION_ISSUE = re.compile(
    r"(.+?)(?:의\s+)?(누락|반려|오류|중복|지연)(?:이|가|\s|을|를|$)"
)
_ACTION_CORE = re.compile(
    r"(.+?)(?:을|를)\s*(?:직접\s+)?(?:다시\s+)?"
    r"(대조|분류|분석|정리|점검|검토|확인|적용|작성|개선|수정|정정|조정|관리|수립|구축|전달|공유|운영|코칭|배치)"
    r"(?:했|하였|해|하고|함|한|하)"
)
_MAKE_ACTION = re.compile(
    r"(.+?)(?:을|를)\s*(?:직접\s+)?(?:만들|제작)(?:었|했|하였|해|하고|함)"
)
_FORBIDDEN_TITLE = re.compile(
    r"감소|줄었|줄어들|줄어든|줄였|단축|비용\s*절감|정정\s*완료|재발\s*방지\s*완료"
    r"|총괄|등급|확인표를?\s*(?:만들|제작)"
)
_CHECKLIST_FILLER = {"사실", "원래", "실제로", "해당", "그", "기존"}
_EMPTY_RESPONSE_RE = re.compile(
    r"^(?:(?:따로|별도로?|딱히|특별히)\s*)?"
    r"(?:(?:시도한|한|취한|진행한)\s*(?:일|대응|조치|보완(?:\s*조치)?|건|것)(?:은|는|이|가)?\s*"
    r"(?:따로\s*|별도로?\s*)?(?:없(?:어요|습니다|었습니다|음)?|하지\s*못했(?:어요|습니다))"
    r"|(?:대응|보완(?:\s*조치)?|조치)(?:은|는|을|를)?\s*(?:따로\s*|별도로?\s*)?"
    r"(?:없(?:어요|습니다|었습니다|음)?|하지\s*못했(?:어요|습니다)|못\s*했(?:어요|습니다))"
    r"|없(?:어요|습니다|었습니다|음)?)[.]?$"
)
_UNKNOWN_ANSWER_RE = re.compile(r"모르겠|잘\s*모르")
_SHORTFALL_CAUSE_RE = shortfall_policy.CAUSE_RE
_SHORTFALL_PLAN_RE = shortfall_policy.PLAN_RE
_SHORTFALL_RESPONSE_RE = shortfall_policy.RESPONSE_RE
_SELF_ACTOR = "제가|저는"
_EVALUEE_ACTOR = "피평가자가|피평가자는|피평가자도"
# 본인 행동 판정에 더하는 하다 동사 어근(#120). 어근 바로 뒤(또는 '을·를' 뒤)에 과거·연결 활용 어미가 붙을 때만
# 행동으로 본다. '전달받'·'배치된'·'관리하는'·'점검할'·'공유하지'·'관리해야'·'공유하고 싶'·'관리를 함께'와
# 같은 문장 안에 '예정'·'계획'·'겠'이 뒤따르는 계획 문장은 행동으로 보지 않는다.
_HADA_ACTION = (
    r"(?:점검|관리|전달|공유|배치|배분|안내|요청|발송|연락|진행|처리|등록|입력|보고|조사|접수"
    r"|대응|조치|정비|도입|변경|자동화|검증|협의|소통|설명|제안|파악|준비|지원|인계|마무리|기록"
    r"|예약|보완|삭제|교체|제거|차단|코칭|중재|문서화|위임|수립|구축|설계|운영|개발|재편|신설"
    r"|분산|투입|시도)"
    r"(?:(?:을|를)\s*)?(?:했|하였|해(?!야)|하고(?!\s*싶|자)|하여|함(?!께))"
    r"(?!.*(?:예정|계획|겠))"
)
_EVALUEE_SUBJECT = re.compile(r"피평가자(?:가|는|도)\s")
_EVALUATOR_HEAD = re.compile(r"^(?:제가|저는)\s+(.+)$")
_TEAM_HEAD = re.compile(r"^(?:팀은|팀이|팀에서)\s")
_QTY_UNIT = r"명|건|회|권|곳|개|시간|분|일|개월|주|%p|%|만원|억원|원"
_QTY_RE = rf"(\d+(?:,\d+)*(?:\.\d+)?)\s*({_QTY_UNIT})?"
_SHORTFALL_CORRECT_KW = re.compile(r"정정|수정|변경|바꿔|아니라")
_SHORTFALL_CORRECT_GOAL_RE = re.compile(rf"목표(?:를|는|은|가)?\s*{_QTY_RE}")
_SHORTFALL_CORRECT_ACTUAL_RE = re.compile(
    rf"(?:실적|실제)(?:을|를|은|는|이|가)?\s*{_QTY_RE}"
)


def _sentence(text: str) -> str:
    cleaned = text.strip().rstrip(".")
    return f"{cleaned}." if cleaned else ""


def _is_empty_response(text: str) -> bool:
    return bool(_EMPTY_RESPONSE_RE.fullmatch(text.strip()))


def _fill_shortfall_sentence(x, sentence: str) -> bool:
    cleaned = _sentence(sentence)
    if not cleaned:
        return False
    if _is_empty_response(sentence):
        x.response = ""
        x.empty_response = True
        return True
    if not x.cause and _SHORTFALL_CAUSE_RE.search(sentence):
        x.cause = cleaned
        return True
    if not x.plan and _SHORTFALL_PLAN_RE.search(sentence):
        x.plan = cleaned
        return True
    if (
        not x.response
        and not x.empty_response
        and _SHORTFALL_RESPONSE_RE.search(sentence)
    ):
        x.response = cleaned
        x.empty_response = False
        return True
    return False


def _apply_shortfall_correction(x, raw: str) -> bool:
    if not (x.goal or x.actual) or not _SHORTFALL_CORRECT_KW.search(raw):
        return False
    updated = False
    if match := _SHORTFALL_CORRECT_GOAL_RE.search(raw):
        x.goal = match[1]
        if match[2] and not x.unit:
            x.unit = match[2]
        x.conflict = False
        updated = True
    if match := _SHORTFALL_CORRECT_ACTUAL_RE.search(raw):
        x.actual = match[1]
        if match[2] and not x.unit:
            x.unit = match[2]
        x.conflict = False
        updated = True
    return updated


def _clean_title_target(text: str) -> str:
    cleaned = _CONTEXT_PREFIX.sub("", text.strip())
    while True:
        updated = _ROLE_MODIFIER.sub("", _ACTOR_PREFIX.sub("", cleaned))
        if updated == cleaned:
            break
        cleaned = updated
    cleaned = _NUM_OR_PERIOD.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return re.sub(r"(?:의|을|를|이|가|은|는|에서|에|으로|로)$", "", cleaned).strip()


def _fit_title(target: str, suffix: str, limit: int = 30) -> str:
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


def _derive_title(x) -> str:
    sit = x.situation.strip().split(". ")[0]
    act = x.action.strip().split(". ")[0]
    candidate = ""
    if (
        sit
        and not re.search(r"제가|저는", sit)
        and (m := _SITUATION_ISSUE.search(_CONTEXT_PREFIX.sub("", sit)))
    ):
        target = _clean_title_target(m[1])
        candidate = _fit_title(target, f"{m[2]} 개선")
    if not candidate and act:
        if m := _ACTION_CORE.search(act):
            target = _clean_title_target(m[1])
            candidate = _fit_title(target, m[2])
        elif "팀이 만든" not in x.facts and (m := _MAKE_ACTION.search(act)):
            target = _clean_title_target(m[1])
            candidate = _fit_title(target, "작성")
    if (
        len(candidate) < 2
        or safety.guard(candidate)
        or _FORBIDDEN_TITLE.search(candidate)
    ):
        return "업무 수행 내역"
    return candidate


def _shortfall_title(x) -> str:
    target = _clean_title_target(shortfall_policy.subject(x))
    target = re.sub(r"\s*(?:완료|달성)$", "", target)
    candidate = _fit_title(target, "")
    if (
        len(candidate) < 2
        or safety.guard(candidate)
        or _FORBIDDEN_TITLE.search(candidate)
    ):
        return "업무 수행 내역"
    return candidate


AMBIGUOUS_COUNT_MESSAGE = (
    "같은 단위 수치가 여러 개입니다. ‘○{unit}이 아니라 △{unit}으로 정정합니다.’처럼 "
    "바꿀 수치를 함께 적어 주세요."
)


def _correct_count(x, text: str, unit: str) -> None:
    """정정 문장이 가리킨 같은 단위 수치 하나만 행동·결과에서 바꿉니다(#96).

    'A이 아니라 B'면 A를, 같은 단위 수치가 하나면 그 값을, 'OO B로 정정'이면 근거 대조와
    같은 항목 이름(OO)에 묶인 값을 바꿉니다. 대상을 하나로 정할 수 없으면 거절합니다.
    """
    number = rf"(?<![\d.,])\d+{unit}"
    fields = ("action", "result")
    present = list(
        dict.fromkeys(v for key in fields for v in re.findall(number, getattr(x, key)))
    )
    if not present:
        return
    named = re.search(rf"({number})(?:이|가)?\s*아니라\s*({number})", text)
    new = named[2] if named else re.findall(number, text)[-1]
    if named and named[1] in present:
        targets = [named[1]]
    elif len(present) == 1:
        targets = present
    else:
        labels = {label for v, label, _ in bindings(text)[0] if v == new and label}
        targets = [
            v
            for v in present
            if any(
                item[0] == v and item[1] in labels
                for key in fields
                for item in bindings(getattr(x, key))[0]
            )
        ]
    if len(targets) != 1:
        raise ValueError(AMBIGUOUS_COUNT_MESSAGE.format(unit=unit))
    for key in fields:
        setattr(x, key, re.sub(rf"(?<![\d.,]){targets[0]}", new, getattr(x, key)))


def _downward_support(x, raw: str) -> str:
    """하향 입력에서 평가자 지원('제가 ~')과 팀 행동('팀은 ~') 문장을 team_action으로 옮기고,
    피평가자 관찰 문장만 돌려줍니다."""
    kept = []
    for sent in re.split(r"(?<=[.!?])\s+", raw):
        s = sent.strip()
        if not s:
            continue
        if _EVALUEE_SUBJECT.search(s):
            kept.append(s)
            continue
        if m := _EVALUATOR_HEAD.match(s):
            other = _sentence(formal(f"평가자는 {m[1].rstrip('.')}."))
        elif _TEAM_HEAD.match(s):
            other = _sentence(formal(s))
        else:
            kept.append(s)
            continue
        if other not in x.team_action:
            x.team_action = " ".join(filter(None, (x.team_action, other)))
    return " ".join(kept)


def _downward_facts(x) -> str:
    """하향 초안 본문: 피평가자 행동 → 확인한 결과 → 팀 행동·평가자 지원 순서.

    붙여넣기 메모는 부분마다 마침표가 없어(예: '…대조', '누락 2건을 찾음') 한 절로 이어지면
    근거 대조가 수치를 다른 항목에 묶습니다. 부분마다 정중한 서술형 문장으로 끝맺습니다(#101).
    """
    parts = (observed(x.action), x.result, x.team_action)
    return unique_sentences(" ".join(filter(None, map(polite_sentence, parts))))


class MockAIClient:
    def split_memo(self, text: str, *, stage=SELF_STAGE) -> SplitResult:
        return split_memo_text(text, downward=stage in DOWNWARD_STAGES)

    def extract_evidence(self, x, text, *, stage=SELF_STAGE):
        raw = text.strip()
        actor = _SELF_ACTOR
        if stage in DOWNWARD_STAGES:
            actor = _EVALUEE_ACTOR
            raw = _downward_support(x, raw)
            if not raw:
                return x
        t = raw.split(". ")[0].rstrip(".")
        find = lambda pattern: re.search(pattern, t)
        if "팀이 만들" in t and "반려 사유" in t:
            cm = re.search(r"(?:([가-힣A-Za-z0-9]+)\s+)?확인표", t)
            mod = cm[1] if cm and cm[1] and cm[1] not in _CHECKLIST_FILLER else ""
            checklist = f"{mod} 확인표" if mod else "확인표"
            tail = re.split(rf"(?:제가\s*한\s*일은|한\s*일은|{actor})\s+", t)[-1]
            rm = re.search(r"^(.+?)\s+반려 사유", tail)
            target = rm[1].strip() if rm else ""
            x.action = (
                f"{target} 반려 사유를 분류했습니다."
                if target
                else "반려 사유를 분류했습니다."
            )
            x.result = (
                f"팀이 만든 {checklist}를 통해 " + x.result
                if x.result and "팀이 만든" not in x.result
                else x.result
            )
            return x
        if (
            x.asked
            and x.asked[-1] in C
            and (
                find(_SKILL_ANSWER)
                or find(COMPETENCY_EVIDENCE.get(x.asked[-1], _SKILL_ANSWER))
            )
        ):
            x.action += " " + t + "."
            return x
        goal, actual, unit = extract_goal_actual(raw)
        if goal and actual:
            x.goal, x.actual, x.unit = goal, actual, unit
            x.conflict = False
            if not x.situation:
                x.situation = t
            if is_shortfall(x):
                for sent in re.split(r"(?<=[.!?])\s+", raw):
                    if sent.strip() and extract_goal_actual(sent) == ("", "", ""):
                        _fill_shortfall_sentence(x, sent)
                return x
        if _apply_shortfall_correction(x, raw):
            return x
        if is_shortfall(x) and x.asked and x.asked[-1] in SHORTFALL_GAPS:
            if _UNKNOWN_ANSWER_RE.search(raw):
                return x
            last_gap = x.asked[-1]
            if last_gap == "원인" and not x.cause:
                x.cause = _sentence(raw)
                return x
            if last_gap == "대응" and not x.response and not x.empty_response:
                if _is_empty_response(raw):
                    x.response = ""
                    x.empty_response = True
                else:
                    x.response = _sentence(raw)
                    x.empty_response = False
                return x
            if last_gap == "계획" and not x.plan:
                x.plan = _sentence(raw)
                return x
        if is_shortfall(x):
            if _UNKNOWN_ANSWER_RE.search(raw):
                return x
            if _is_empty_response(raw):
                x.response = ""
                x.empty_response = True
                return x
            if _fill_shortfall_sentence(x, raw):
                return x
            if not x.asked or x.asked[-1] not in C:
                if not x.cause:
                    x.cause = _sentence(raw)
                    return x
                if not x.response and not x.empty_response:
                    x.response = _sentence(raw)
                    x.empty_response = False
                    return x
                if not x.plan:
                    x.plan = _sentence(raw)
                    return x
            if _SHORTFALL_PLAN_RE.search(raw):
                x.plan = _sentence(raw)
                return x
            if _SHORTFALL_CAUSE_RE.search(raw):
                x.cause = _sentence(raw)
                return x
            if _SHORTFALL_RESPONSE_RE.search(raw):
                x.response = _sentence(raw)
                x.empty_response = False
                return x
        n = find(r"(\d+)(건|시간|분)(?!이 아니라)")
        if n and x.facts and find("정정|고쳐|아니라|수정|바꿔|변경"):
            _correct_count(x, t, n[2])
            x.conflict = False
            return x
        if n and re.search(r"\d+" + n[2], x.facts) and n[0] not in x.facts:
            x.conflict = True
            return x
        if (
            find("결산|증빙|전표|보고서|정산|마감|서식|회계|누락|재고|반려|담당")
            and not x.situation
        ):
            x.situation = t
        if (
            find("담당|목표")
            and "담당자" not in t
            and not (goal and actual)
            and "미달" not in t
            and not is_shortfall(x)
        ):
            x.task = t
        if all(
            word in t
            for word in ("반려 사유", "확인표", "분류", "자주 빠지는 서류", "만들")
        ):
            x.action = formal(re.split(rf"(?:{actor}) ", t)[-1].rstrip(".") + ".")
        elif "전표" in t and "대조" in t and n and "중복" in t and "요청" in t:
            compared = re.search(r"(전표(?:와|과)\s*[가-힣A-Za-z0-9\s]+?[을를])\s*대조", t)
            dup = re.search(
                r"(중복(?:\s*(?:등록|입력|전표))?)\s*" + re.escape(n[0]), t
            )
            x.action = (
                f"{compared[1]} 대조했습니다." if compared else "전표를 대조했습니다."
            )
            x.result = (
                f"{dup[1] if dup else '중복'} {n[0]}을 찾아 정정을 요청했습니다."
            )
        elif find(rf"{actor}|직접") and find(
            "적용|대조|통일|정리|작성|검수|만들|분류|분석|확인|찾아|추가|수정|제작|개선|검토|배포|고쳐|바꿔"
            # 우선순위를 정하고·정했·정해, 일정을 조율(#118). '일정하게'·'정해진'은 행동으로 보지 않는다.
            r"|(?<!일)정[하했해](?![진져])|조율"
            rf"|{_HADA_ACTION}"
        ):
            a = re.split(rf"(?:{actor}) ", t)[-1]
            parts = re.split(
                r"(?<=해) |(?<=바꿔) |(?<=배포한 뒤) |(?<=고쳐) |(?<=했고) |(?<=바꾸고) ",
                a,
                maxsplit=1,
            )
            if len(parts) == 2 and find(
                "줄|찾았|됐|졌|가능|없앴|정정|수정|구분|발견|확인했|받았"
            ):
                x.action = (
                    re.sub("해$", "했습니다", parts[0])
                    .replace("배포한 뒤", "배포했습니다")
                    .replace("바꿔", "바꿨습니다")
                    + "."
                )
                x.result = parts[1] + "."
            else:
                x.action = a + "."
        elif x.action and find("발견|줄|감소|단축|됐|졌|가능|찾았|없어"):
            x.result = t + "."
        return x

    def recommend_competencies(self, x):
        return [
            k
            for k in C
            if (pattern := COMPETENCY_EVIDENCE.get(k)) and re.search(pattern, x.action)
        ]

    def generate_performance(self, x, *, stage=SELF_STAGE):
        downward = stage in DOWNWARD_STAGES
        if is_shortfall(x):
            return shortfall_policy.draft(x, _shortfall_title(x), downward=downward)
        if downward:
            return Draft(
                title=_derive_title(x),
                achievement=polite_sentence(x.result or observed(x.action)),
                body=_downward_facts(x),
            )
        return Draft(
            title=_derive_title(x),
            achievement=x.result if "팀이 만든" in x.result else x.facts,
            body=(
                "저는 " + x.action
                if "팀이 만든" in x.result
                else "제가 맡은 부분은 다음과 같습니다. " + x.facts
            ),
        )

    def generate_competency(self, x, key, *, stage=SELF_STAGE):
        if stage in DOWNWARD_STAGES:
            return Draft(body=f"{key} 관련 관찰 내용입니다. " + _downward_facts(x))
        return Draft(body=f"{key} 관련 행동입니다. " + x.facts)

    def generate_overall(self, items, *, stage=SELF_STAGE):
        return Draft(
            body=" ".join(dict.fromkeys(items)).replace(
                "제가 맡은 부분은 다음과 같습니다. ", ""
            )
        )

    def generate_feedback(self, x, gap, *, stage=SELF_STAGE):
        if "교육" in x.action:
            if stage in DOWNWARD_STAGES:
                return Feedback(
                    suggestion="피평가자가 학습 내용을 업무에 어떻게 적용했는지 확인하셨나요?"
                )
            return Feedback(suggestion="학습 내용을 업무에 어떻게 적용했나요?")
        if "가능해" in x.action:
            return Feedback(evidence=x.action, suggestion="관찰된 변화가 확인됩니다.")
        if "초안" in x.action and "%" in x.action:
            return Feedback(suggestion="초안 수치를 확인된 근거와 대조하세요.")
        return Feedback(
            evidence=x.action,
            suggestion=f"{gap} 근거 보완 권장" if gap else "작성 근거 충분",
        )

    def review_feedback(self, x, body, key, *, stage=SELF_STAGE):
        from ..policies.questions import missing

        return self.generate_feedback(
            x,
            missing(x, key if key in C else None, self.recommend_competencies(x)),
            stage=stage,
        )

    def revise_draft(self, body, facts="", instruction="", *, stage=SELF_STAGE):
        return Draft(
            body=body.removeprefix("제가 맡은 부분은 다음과 같습니다. ").replace(
                "했습니다.", "하였습니다."
            )
        )
