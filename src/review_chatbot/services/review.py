import re

from ..ai.client import AIClient
from ..ai.mock import MockAIClient
from ..ai.prompts import QUESTIONS
from ..ai.schemas import Draft
from ..domain.models import WRITING_ROLES, C, Experience, O, P, Review, Turn
from ..policies import completion, questions, safety
from ..policies import evidence as evidence_policy
from ..policies.role_questions import explicit_lead_action, role_question
from ..policies.writing import contains_result, formal, unique_sentences

_ACTIVITY_LIST = re.compile(r"^\s*(?:[-*•]\s+|\d+[.)]\s+)\S")
_ACTIVITY_SHORT = re.compile(
    r"(?:[가-힣A-Za-z]+\s+){0,3}"
    r"(?:교육|도입|준비|정리|검토|점검|협의|지원|배포|작성|확인|시험|테스트|분석|분류|대조|코칭)[.]?"
)


def activity_only(text):
    if _ACTIVITY_SHORT.fullmatch(text.strip()):
        return True
    rows = [row for row in text.splitlines() if row.strip()]
    return len(rows) >= 2 and all(_ACTIVITY_LIST.match(row) for row in rows) and not re.search(
        r"제가|저는|직접|했|하였|했습니다|됐|되었습니다|달성|증가|감소|발견", text
    )


def checked_feedback(feedback, facts):
    safety.validate(feedback.evidence, facts)
    safety.validate(feedback.suggestion, facts)
    return feedback


def experience_facts(x):
    return "\n".join(
        filter(
            None,
            (
                x.situation,
                x.task,
                x.team_action,
                x.action,
                x.result,
                x.cause,
                x.response,
                x.plan,
            ),
        )
    )


def evidence(entry):
    achievement = getattr(entry, "achievement", "")
    if achievement and achievement not in entry.body:
        return achievement + " " + entry.body
    return entry.body


class RoleChangeLocked(RuntimeError):
    pass


class ReviewService:
    def __init__(self, r=None, client: AIClient | None = None):
        self.r = r or Review()
        self.ai = client or MockAIClient()

    def confirmed(self, keys):
        return [k for k in keys if self.r.entries[k].status == "CONFIRMED"]

    def evidence_sources(self, k: str):
        x = self.r.experiences.get(self.r.entries[k].source)
        return evidence_policy.field_sources(x) if x else {}

    def remaining_questions(self, k: str) -> int:
        e = self.r.entries[k]
        x = self.r.experiences.get(e.source)
        if not x or k == O or e.status == "CONFIRMED":
            return 0
        return evidence_policy.remaining_questions(
            x,
            k if k in C else None,
            self.ai.recommend_competencies(x),
            active_ask=bool(e.turns and e.turns[-1].action == "ASK"),
        )

    def achievement_rate(self, k: str) -> questions.AchievementRate | None:
        if k == O:
            return None
        x = self.r.experiences.get(self.r.entries[k].source)
        return questions.achievement_rate(x) if x else None

    def run(self, k, op="chat", text="", source=""):
        if op == "role":
            if text not in WRITING_ROLES:
                raise ValueError("팀원 또는 직책자 작성 역할을 선택하세요.")
            if text == self.r.user.role:
                return
            if not self.r.role_change_allowed:
                raise RoleChangeLocked("작성 내용이 있어 역할을 바꿀 수 없습니다. 기존 사례를 유지합니다.")
            self.r.user.role = text
            return
        if op in ("chat", "edit", "revise"):
            if op != "revise" and not text.strip():
                return
            if code := safety.guard(text):
                return code
        work = ReviewService(self.r.model_copy(deep=True), self.ai)
        result = work.change(k, op, text.strip(), source)
        self.r = work.r
        return result

    def invalidate(self, k):
        e = self.r.entries[k]
        if e.status == "CONFIRMED":
            e.status = "NEEDS_REVIEW"
        o = self.r.entries[O]
        if k != O and o.body:
            o.status = "NEEDS_REVIEW"

    def change(self, k, op, t, source):
        r = self.r
        e = r.entries[k]
        x = r.experiences.get(e.source)
        if op == "keep":
            if e.status == "NEEDS_REVIEW":
                raise ValueError("정정된 근거를 반영하거나 문안을 직접 편집하세요.")
            e.proposal = ""
            return
        if op == "grade":
            e.grade = t or None
            return
        if op == "overall":
            keys = self.confirmed(P + C)
            if not self.confirmed(P) or not self.confirmed(C):
                raise ValueError("성과와 역량을 각각 하나 이상 확인하세요.")
            items = {}
            for key in keys:
                entry = r.entries[key]
                if key in C and entry.source in items:
                    if r.experiences[entry.source].analysis:
                        items[entry.source] += f"\n{key} · {entry.body}"
                    else:
                        items[entry.source] = f"{key} 사례 · " + items[entry.source]
                else:
                    items[entry.source] = evidence(entry)
            d = Draft.model_validate(self.ai.generate_overall(list(items.values())))
            d.body = unique_sentences(d.body)
            for key in self.confirmed(P):
                entry = r.entries[key]
                x = r.experiences[entry.source]
                if (
                    x.team_action
                    and x.team_action in entry.achievement
                    and not any(
                        actor in d.body for actor in ("팀이", "팀에서", "팀은", "팀의")
                    )
                ):
                    missing = x.team_action
                    if x.result and not contains_result(d.body, x.result):
                        missing = entry.achievement
                    d.body = missing + " " + d.body
            safety.validate(d.body, "\n".join(items.values()))
            e.sources = keys
            e.status = "EDITING"
            e.quality = "SUFFICIENT" if len(keys) == 4 else "PARTIAL"
            return self.offer(e, formal(d.body))
        if op in ("confirm", "accept", "edit", "apply", "revise"):
            if k == O and e.status == "NEEDS_REVIEW":
                raise ValueError("종합을 다시 생성하세요.")
            if k != O and x is None:
                raise ValueError("근거를 먼저 추가하세요.")
            facts = (
                x.facts if x else " ".join(evidence(r.entries[i]) for i in e.sources)
            )
            if op in ("confirm", "accept"):
                if e.quality == "EMPTY":
                    raise ValueError("근거를 먼저 추가하세요.")
                completion.check(e, x, op == "accept")
                safety.validate(e.body, facts)
                if e.status != "CONFIRMED":
                    self.invalidate(k)
                e.status = "CONFIRMED"
                return
            if op == "revise":
                revision = Draft.model_validate(self.ai.revise_draft(e.body, facts, t))
                t = formal(revision.body)
                safety.validate(t, facts)
                if revision.reason:
                    safety.validate(revision.reason, facts)
                    e.feedback.suggestion = revision.reason
                if t != e.body:
                    e.proposal = t
                return "REVISE"
            if op == "apply":
                t = e.proposal
            if not t or not facts:
                raise ValueError("먼저 근거를 작성하세요.")
            safety.validate(t, facts)
            self.invalidate(k)
            e.body = t
            e.edited = op == "edit"
            e.proposal = ""
            return
        if k == O:
            raise ValueError("성과나 역량에서 근거를 수정하세요.")
        if op == "link":
            if k not in C or source not in self.confirmed(P):
                raise ValueError("확인된 성과를 선택하세요.")
            x = r.experiences[r.entries[source].source]
            if e.source == x.id and (
                e.body or (e.turns and e.turns[-1].action == "ASK")
            ):
                return
        if op == "new" or not x:
            x = Experience()
            r.experiences[x.id] = x
        if e.source != x.id:
            self.invalidate(k)
            e.source = x.id
            e.turns = []
            e.body = e.proposal = ""
            e.edited = False
            e.grade = None
            e.status = "EDITING"
            if op == "new":
                e.quality = "EMPTY"
                e.feedback = type(e.feedback)()
                return
        if (
            op == "chat"
            and not x.action
            and not e.turns
            and activity_only(t)
            and "행동" not in x.asked
            and len(x.asked) < 3
        ):
            x.asked = [*x.asked, "행동"]
            e.turns.append(
                Turn(
                    message=t,
                    action="ASK",
                    reply=role_question(r.user.role, "행동", t, e.turns)
                    if r.user.role == "직책자"
                    else "목록에서 본인이 직접 한 활동 하나를 골라, 무엇을 어떻게 했는지 말씀해 주세요.",
                )
            )
            return "ASK"
        before = x.model_copy(deep=True)
        if op == "chat":
            if any(word in t for word in ("피드백해", "피드백 해", "피드백 요청")):
                op = "feedback"
            elif e.body and any(
                word in t for word in ["표현 수정", "다듬", "다시 써", "간결하게"]
            ):
                return self.change(k, "revise", t, "")
        if op == "chat":
            if e.turns and e.turns[-1].message == t:
                return e.turns[-1].action
            x = Experience.model_validate(self.ai.extract_evidence(x, t))
            if r.user.role == "직책자" and not x.action:
                x.action = explicit_lead_action(t)
            previous = experience_facts(before)
            evidence_input = "\n".join(filter(None, (previous, t)))
            for fact in (
                x.situation,
                x.task,
                x.team_action,
                x.action,
                x.result,
                x.cause,
                x.response,
                x.plan,
            ):
                safety.validate(fact, evidence_input, previous=previous, correction=t)
            for meta in (x.goal, x.actual, x.unit):
                if meta and safety.guard(meta):
                    raise ValueError("민감정보나 허용되지 않는 요청을 제거하세요.")
            if (
                before.analysis
                and x.model_dump(exclude={"analysis"})
                == before.model_dump(exclude={"analysis"})
                and x.analysis
                and (before.analysis.problem, before.analysis.expertise)
                == (x.analysis.problem, x.analysis.expertise)
            ):
                x.analysis = before.analysis
            if x.id != before.id:
                raise ValueError("사례 오류")
            r.experiences[x.id] = x
        changed = x != before
        if changed:
            if op == "chat":
                x.evidence_sources = evidence_policy.sync_sources(before, x, "answer")
            x.revision += 1
            for key, item in r.entries.items():
                if item.source == x.id:
                    self.invalidate(key)
                    # A prior answer no longer covers a skill whose evidence was withdrawn.
                    if (
                        key in C
                        and key in x.asked
                        and before.action != x.action
                        and item.quality == "SUFFICIENT"
                        and questions.missing(x, key, self.ai.recommend_competencies(x))
                        == key
                    ):
                        x.asked.remove(key)
                    if not x.conflict or x.analysis:
                        self.render(key, x)
                        if key != k and key in C and self.needs_question(key, x):
                            reply = self.ask_skill(key, x, before.action)
                            item.turns.append(
                                Turn(
                                    message="연결된 사례 정정",
                                    action="ASK",
                                    reply=reply,
                                )
                            )
        elif op not in ("chat", "feedback", "skip") or (
            not e.body and op in ("chat", "skip")
        ):
            self.render(k, x)
        gap = questions.missing(
            x, k if k in C else None, self.ai.recommend_competencies(x)
        )
        action = "PARTIAL" if gap else "DRAFT"
        reply = "확인된 내용만 검토해 주세요."
        revised_shortfall = any(
            getattr(before, field) and getattr(before, field) != getattr(x, field)
            for field in (
                "goal",
                "actual",
                "unit",
                "cause",
                "response",
                "plan",
                "empty_response",
            )
        )
        if x.conflict:
            action, reply = (
                "PARTIAL",
                "수치가 충돌합니다. 정확한 값을 ‘정확한 건수로 정정’처럼 입력하세요.",
            )
        elif op == "feedback":
            e.feedback = checked_feedback(self.ai.review_feedback(x, e.body, k), experience_facts(x))
            action, reply = "FEEDBACK", e.feedback.suggestion
        elif (
            changed
            and gap not in C
            and (
                (
                    before.action
                    and (
                        before.action != x.action
                        or (before.result and before.result != x.result)
                    )
                )
                or revised_shortfall
            )
        ):
            action, reply = "REVISE", "정정된 근거와 연결 문안을 확인하세요."
        elif (
            gap
            and gap not in x.asked
            and len(x.asked) < 3
            and op != "skip"
            and "모르" not in t
        ):
            action = "ASK"
            if gap in C:
                reply = self.ask_skill(gap, x, before.action)
            else:
                x.asked = [*x.asked, gap]
                reply = role_question(r.user.role, gap, t, e.turns)
        elif gap:
            reply = "추가 작성하거나 현재 근거를 검토하세요."
        safety.validate(reply, experience_facts(x))
        e.turns.append(
            Turn(
                message=t
                or {
                    "link": "기존 사례 활용",
                    "skip": "건너뛰기",
                    "feedback": "피드백 요청",
                }.get(op, op),
                action=action,
                reply=reply,
            )
        )
        return action

    def needs_question(self, k, x):
        return (
            k in C
            and k not in x.asked
            and len(x.asked) < 3
            and questions.missing(x, k, self.ai.recommend_competencies(x)) == k
        )

    def ask_skill(self, k, x, previous_action):
        x.asked = [*x.asked, k]
        if "전달" in previous_action and "전달" not in x.action:
            return "앞서 말씀하신 전달 업무도 직접 하셨나요? 직접 수행한 내용만 다시 적어 주세요. 추가 행동이 없다면 건너뛰세요."
        if k == C[0] and "분류" in x.action:
            return (
                "분류한 결과를 바탕으로 원인을 파악하거나 직접 제안한 조치가 있었나요?"
            )
        return QUESTIONS[k]

    def render(self, k, x):
        e = self.r.entries[k]
        rec = self.ai.recommend_competencies(x)
        gap = questions.missing(x, k if k in C else None, rec)
        e.feedback = checked_feedback(self.ai.generate_feedback(x, gap), experience_facts(x))
        e.quality = "PARTIAL" if gap else "SUFFICIENT"
        has_evidence = bool(x.action) or (
            k in P
            and questions.is_shortfall(x)
            and bool(x.cause or x.response or x.plan)
        )
        if not has_evidence or (k in C and k not in rec) or self.needs_question(k, x):
            if e.edited:
                e.quality = "EMPTY"
                e.proposal = ""
                return
            e.quality = "EMPTY"
            e.body = e.proposal = ""
            return
        d = Draft.model_validate(
            self.ai.generate_performance(x)
            if k in P
            else self.ai.generate_competency(x, k)
        )
        for generated in (d.title, d.body, d.achievement):
            safety.validate(generated, experience_facts(x))
        if k in P:
            e.title, e.achievement = d.title, formal(d.achievement)
        self.offer(e, formal(d.body))

    def offer(self, e, body):
        if e.edited and e.body != body:
            e.proposal = body
        else:
            e.body, e.proposal = body, ""
