import re

from ..domain.models import C, Feedback
from .prompts import QUESTIONS
from .schemas import Draft


class MockAIClient:
    def extract_evidence(self, x, text):
        t = text.strip().split(". ")[0].rstrip(".")
        find = lambda pattern: re.search(pattern, t)
        if (
            x.asked
            and x.asked[-1] in ("문제해결능력", "전문성")
            and find("제안|파악|분석|대조|확인|전달|공유")
        ):
            x.action += " " + t + "."
            return x
        if "팀이 만들" in t and "반려 사유" in t:
            x.action = "반려 사유를 분류했습니다."
            x.result = (
                "팀이 만든 확인표를 통해 " + x.result
                if x.result and "팀이 만든" not in x.result
                else x.result
            )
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
            x.action = "반려 사유를 분류하고 자주 빠지는 서류를 확인해 제출 전 확인표를 만들었습니다."
        elif "전표" in t and "대조" in t and n and "중복" in t and "요청" in t:
            x.action = "전표와 증빙을 대조했습니다."
            x.result = f"중복 입력 {n[0]}을 찾아 정정을 요청했습니다."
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

    def generate_question(self, key, x=None):
        return QUESTIONS[key]

    def generate_performance(self, x):
        title = (
            "전표 대조"
            if "전표" in x.action
            else "결산 증빙 누락 개선"
            if "반려" in x.action
            else "업무 수행 내역"
        )
        return Draft(
            title=title,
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
