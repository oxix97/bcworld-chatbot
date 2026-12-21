import re

from ..domain.models import C, Feedback
from ..policies import safety
from ..policies.writing import formal
from .schemas import Draft, SplitResult
from .splitter import split_memo_text

_CONTEXT_PREFIX = re.compile(
    r"^(?:가상\s+)?(?:[가-힣A-Za-z0-9]+\s+){0,4}"
    r"(?:실습|모의\s*운영|현장|자료실|수리소|공방|가게|도서관|부서|팀)에서\s+"
)
_ACTOR_PREFIX = re.compile(r"^(?:제가|저는|직접|가상)\s+")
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


def _clean_title_target(text: str) -> str:
    cleaned = _CONTEXT_PREFIX.sub("", text.strip())
    while True:
        updated = _ACTOR_PREFIX.sub("", cleaned)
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


class MockAIClient:
    def split_memo(self, text: str) -> SplitResult:
        return split_memo_text(text)

    def extract_evidence(self, x, text):
        t = text.strip().split(". ")[0].rstrip(".")
        find = lambda pattern: re.search(pattern, t)
        if "팀이 만들" in t and "반려 사유" in t:
            cm = re.search(r"(?:([가-힣A-Za-z0-9]+)\s+)?확인표", t)
            mod = cm[1] if cm and cm[1] and cm[1] not in _CHECKLIST_FILLER else ""
            checklist = f"{mod} 확인표" if mod else "확인표"
            tail = re.split(r"(?:제가\s*한\s*일은|한\s*일은|제가|저는)\s+", t)[-1]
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
            and x.asked[-1] in ("문제해결능력", "전문성")
            and find("제안|파악|분석|대조|확인|전달|공유")
        ):
            x.action += " " + t + "."
            return x
        n = find(r"(\d+)(건|시간|분)(?!이 아니라)")
        if n and x.facts and find("정정|고쳐|아니라|수정|바꿔|변경"):
            value = re.findall(r"\d+" + n[2], t)[-1]
            for key in ["action", "result"]:
                old = getattr(x, key)
                setattr(
                    x, key, re.sub(r"\d+" + n[2] + r"(?!.*\d+" + n[2] + ")", value, old)
                )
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
        if find("담당|목표") and "담당자" not in t:
            x.task = t
        if all(
            word in t
            for word in ("반려 사유", "확인표", "분류", "자주 빠지는 서류", "만들")
        ):
            x.action = formal(re.split("제가 |저는 ", t)[-1].rstrip(".") + ".")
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
        elif find("제가|저는|직접") and find(
            "적용|대조|통일|정리|작성|검수|만들|분류|분석|확인|찾아|추가|수정|제작|개선|검토|배포|고쳐|바꿔"
        ):
            a = re.split("제가 |저는 ", t)[-1]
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
            for k, p in zip(
                C, ["원인|반려|분석|확인표|지연", "기준|지침|규격|대조|회계|세무"]
            )
            if re.search(p, x.action)
        ]

    def generate_performance(self, x):
        return Draft(
            title=_derive_title(x),
            achievement=x.result if "팀이 만든" in x.result else x.facts,
            body=(
                "저는 " + x.action
                if "팀이 만든" in x.result
                else "제가 맡은 부분은 다음과 같습니다. " + x.facts
            ),
        )

    def generate_competency(self, x, key):
        return Draft(body=f"{key} 관련 행동입니다. " + x.facts)

    def generate_overall(self, items):
        return Draft(
            body=" ".join(dict.fromkeys(items)).replace(
                "제가 맡은 부분은 다음과 같습니다. ", ""
            )
        )

    def generate_feedback(self, x, gap):
        if "교육" in x.action:
            return Feedback(suggestion="학습 내용을 업무에 어떻게 적용했나요?")
        if "가능해" in x.action:
            return Feedback(evidence=x.action, suggestion="관찰된 변화가 확인됩니다.")
        if "초안" in x.action and "%" in x.action:
            return Feedback(suggestion="초안 수치를 확인된 근거와 대조하세요.")
        return Feedback(
            evidence=x.action,
            suggestion=f"{gap} 근거 보완 권장" if gap else "작성 근거 충분",
        )

    def review_feedback(self, x, body, key):
        from ..policies.questions import missing

        return self.generate_feedback(
            x, missing(x, key if key in C else None, self.recommend_competencies(x))
        )

    def revise_draft(self, body, facts="", instruction=""):
        return Draft(
            body=body.removeprefix("제가 맡은 부분은 다음과 같습니다. ").replace(
                "했습니다.", "하였습니다."
            )
        )
