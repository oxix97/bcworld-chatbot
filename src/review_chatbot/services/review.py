import re
from typing import cast

from ..ai.client import AIClient
from ..ai.mock import MockAIClient
from ..ai.prompts import DOWNWARD_FOLLOWUPS, DOWNWARD_QUESTIONS, QUESTIONS
from ..ai.schemas import Draft, SplitResult
from ..ai.splitter import validate_split_result
from ..domain.enums import EvidenceSource
from ..domain.models import (
    DOWNWARD_STAGES,
    GOAL_NAME_MAX,
    IMPORT_SLOTS,
    LEAD_ROLE,
    OFF_GOAL,
    SECOND_STAGE,
    SELF_STAGE,
    STAGES,
    UNUSED_SLOT,
    WRITING_ROLES,
    C,
    Experience,
    Feedback,
    O,
    Overall,
    P,
    Performance,
    Review,
    Turn,
)
from ..policies import completion, questions, safety
from ..policies import evidence as evidence_policy
from ..policies import shortfall as shortfall_policy
from ..policies.role_questions import explicit_lead_action, role_question
from ..policies.writing import (
    contains_result,
    formal,
    observed,
    polite_sentence,
    unique_sentences,
)

# 일괄 추천 상태(#39). 순서가 화면 정렬 순서입니다(바로 가능 → 질문 필요 → 근거 없음).
RECOMMENDATION_STATUS = {"ready": "바로 가능", "ask": "질문 필요", "none": "근거 없음"}

CONFLICT_REPLY = "수치가 충돌합니다. 정확한 값을 ‘정확한 건수로 정정’처럼 입력하세요."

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


def checked_feedback(feedback, facts, **checks):
    safety.validate(feedback.evidence, facts, **checks)
    safety.validate(feedback.suggestion, facts, **checks)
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
                x.contribution,
                shortfall_policy.goal_actual_sentence(x),
            ),
        )
    )


def evidence(entry):
    achievement = getattr(entry, "achievement", "")
    # 팀 문장 자리만 달라 모든 문장이 본문에 있으면 덧붙이지 않습니다(#203).
    if (
        achievement
        and achievement not in entry.body
        and unique_sentences(achievement, exclude=entry.body)
    ):
        return achievement + " " + entry.body
    return entry.body


def _merge_text(a: str, b: str, sep: str = " ") -> str:
    left, right = a.strip(), b.strip()
    if not left:
        return right
    if not right:
        return left
    if right in left:
        return left
    if left in right:
        return right
    if sep == "\n":
        return f"{left}\n{right}"
    end = "" if left[-1] in ".!?" else "."
    return f"{left}{end} {right}"


class RoleChangeLocked(RuntimeError):
    pass


class StageChangeLocked(RoleChangeLocked):
    pass


def active_reasons(analysis):
    return {k: n.reason for k, n in analysis.competencies.items() if k in C and n.reason}


class ReviewService:
    def __init__(self, r=None, client: AIClient | None = None):
        self.r = r or Review()
        self.ai = client or MockAIClient()

    @property
    def downward(self) -> bool:
        return self.r.user.evaluation_type in DOWNWARD_STAGES

    def stage_kw(self) -> dict:
        """하향 평가에서만 AI 호출에 stage를 넘깁니다. 셀프 평가 호출 형태는 그대로 둡니다."""
        return {"stage": self.r.user.evaluation_type} if self.downward else {}

    def checks(self) -> dict:
        """safety.validate에 넘기는 하향 평가 검사 옵션입니다(셀프 평가에서는 빈 dict)."""
        if not self.downward:
            return {}
        return {"downward": True, "reference": self.r.reference}

    def confirmed(self, keys):
        return [k for k in keys if self.r.entries[k].status == "CONFIRMED"]

    def evidence_sources(self, k: str):
        x = self.r.experiences.get(self.r.entries[k].source)
        return evidence_policy.field_sources(x) if x else {}

    @property
    def asks_contribution(self) -> bool:
        """기여는 선택 항목이라 AI를 켰을 때만 묻습니다. Mock의 질문 흐름은 그대로입니다(#242)."""
        return not isinstance(self.ai, MockAIClient)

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
            ask_contribution=self.asks_contribution and k in P,
        )

    def achievement_rate(self, k: str) -> questions.AchievementRate | None:
        if k == O:
            return None
        x = self.r.experiences.get(self.r.entries[k].source)
        return questions.achievement_rate(x) if x else None

    def draft_segments(self, k: str) -> list[shortfall_policy.DraftSegment] | None:
        if k not in P:
            return None
        e = self.r.entries[k]
        x = self.r.experiences.get(e.source)
        return shortfall_policy.segments(e.body, x, downward=self.downward) if x else None

    def overall_scope(self) -> dict | None:
        o = cast(Overall, self.r.entries[O])
        if not o.sources:
            return None
        pending = [k for k in P + C if k not in o.sources]
        return {
            "items": list(o.sources),
            "pending": pending,
            "partial": bool(pending),
        }

    def competency_recommendations(self) -> dict | None:
        """성과를 모두 확정하면 활성 역량 전체의 연결 추천과 상태를 한 번에 계산합니다(#39).

        역량마다 그 역량을 추천한 확정 성과 중 근거 필드가 가장 많은 사례 하나를 고릅니다(같으면 성과 순서).
        질문 한도(사례당 3번)는 같은 사례를 고른 역량끼리 공유하므로, `link_all`과 같은 순서(C)로
        질문을 배정하고 한도를 넘는 역량은 질문 없이 부분 초안(`partial`)으로 둡니다.
        """
        if len(self.confirmed(P)) < len(P):
            return None
        cases = [(p, self.r.experiences[self.r.entries[p].source]) for p in P]
        recs = {x.id: self.ai.recommend_competencies(x) for _, x in cases}
        planned = {x.id: list(x.asked) for _, x in cases}
        items = []
        for k in C:
            found = [(p, x) for p, x in cases if k in recs[x.id]]
            if not found:
                items.append(
                    {
                        "competency": k,
                        "status": "none",
                        "label": RECOMMENDATION_STATUS["none"],
                        "source": None,
                        "experience_id": None,
                        "title": "",
                        "evidence": "",
                        "evidence_count": 0,
                        "gap": None,
                        "partial": False,
                        "remaining_questions": 0,
                        "linked": False,
                        "next_op": "new",
                    }
                )
                continue
            p, x = max(found, key=lambda c: len(evidence_policy.field_sources(c[1])))
            e = self.r.entries[k]
            gap = questions.missing(x, k, recs[x.id])
            linked = e.source == x.id
            waiting = bool(e.turns) and e.turns[-1].action == "ASK"
            asked = planned[x.id]
            if linked and (e.body or waiting):
                status = "ask" if waiting else "ready"
            elif (
                gap
                and not x.conflict
                and gap not in asked
                and len(asked) < evidence_policy.MAX_QUESTIONS
            ):
                asked.append(gap)
                status = "ask"
            else:
                status = "ready"
            items.append(
                {
                    "competency": k,
                    "status": status,
                    "label": RECOMMENDATION_STATUS[status],
                    "source": p,
                    "experience_id": x.id,
                    "title": cast(Performance, self.r.entries[p]).title or x.title,
                    "evidence": x.action,
                    "evidence_count": len(evidence_policy.field_sources(x)),
                    "gap": gap,
                    "partial": status == "ready" and gap is not None,
                    "remaining_questions": 0,
                    "linked": linked,
                    "next_op": "link",
                }
            )
        for item in items:
            if item["experience_id"]:
                item["remaining_questions"] = max(
                    0, evidence_policy.MAX_QUESTIONS - len(planned[item["experience_id"]])
                )
        order = list(RECOMMENDATION_STATUS)
        items.sort(key=lambda item: order.index(cast(str, item["status"])))
        return {
            "items": items,
            "counts": {s: sum(i["status"] == s for i in items) for s in order},
        }

    def _link_all(self, text: str) -> None:
        plan = self.competency_recommendations()
        if plan is None:
            raise ValueError("성과를 모두 확정한 뒤 역량을 한 번에 연결하세요.")
        chosen = set(filter(None, (line.strip() for line in text.splitlines())))
        if not chosen:
            raise ValueError("연결할 역량을 고르세요.")
        rows = {item["competency"]: item for item in plan["items"]}
        if not chosen <= set(rows):
            raise ValueError("활성 역량 중에서 고르세요.")
        if any(rows[k]["status"] == "none" for k in chosen):
            raise ValueError("근거가 없는 역량은 새 경험 입력으로 작성하세요.")
        for k in C:
            if k in chosen:
                self.change(k, "link", "", rows[k]["source"])

    def run(self, k, op="chat", text="", source=""):
        if op == "role":
            if text not in WRITING_ROLES:
                raise ValueError("팀원 또는 직책자 작성 역할을 선택하세요.")
            if text == self.r.user.role:
                return
            if text != LEAD_ROLE and self.r.user.evaluation_type != SELF_STAGE:
                raise ValueError(
                    "하향 평가 단계에서는 팀원 역할로 바꿀 수 없습니다. 먼저 셀프 평가 단계를 선택하세요."
                )
            if not self.r.role_change_allowed:
                raise RoleChangeLocked("작성 내용이 있어 역할을 바꿀 수 없습니다. 기존 사례를 유지합니다.")
            self.r.user.role = text
            return
        if op in ("goal", "contribution"):
            # 줄바꿈이나 공백으로 나눈 번호도 걸러지도록 정리한 뒤 검사합니다.
            text = " ".join(text.split())
        if op in ("reference", "goal", "contribution") and (
            code := safety.guard(text)
        ):
            return code
        if op == "import":
            if not text.strip():
                raise ValueError("정리할 실적 메모를 입력하세요.")
            if code := safety.guard(text):
                return code
        if op in ("chat", "edit", "revise"):
            if op != "revise" and not text.strip():
                return
            if code := safety.guard(text):
                return code
        if (
            op in ("chat", "edit", "import", "contribution")
            and self.downward
            and safety.trait_claim(text)
        ):
            raise ValueError(safety.TRAIT_MESSAGE)
        work = ReviewService(self.r.model_copy(deep=True), self.ai)
        result = work.change(k, op, text.strip(), source)
        self.r = work.r
        return result

    def imports_view(self) -> list[dict]:
        slot_by_id = {
            self.r.entries[p].source: p
            for p in P
            if self.r.entries[p].source
        }
        items: list[dict] = []
        for exp_id in self.r.import_ids:
            x = self.r.experiences.get(exp_id)
            if x is None:
                continue
            slot = slot_by_id.get(x.id, UNUSED_SLOT)
            recs = self.ai.recommend_competencies(x)
            entry_title = (
                getattr(self.r.entries[slot], "title", "")
                if slot in P
                else ""
            )
            items.append(
                {
                    "id": x.id,
                    "title": x.title or entry_title or "업무 수행 내역",
                    "slot": slot,
                    "confirmed_fields": {
                        field: getattr(x, field)
                        for field in evidence_policy.EVIDENCE_FIELDS
                        if getattr(x, field, "")
                    },
                    "missing_fields": evidence_policy.missing_gaps(x, None, recs),
                    "source_quote": x.source_quote,
                    "expected_questions": (
                        self.remaining_questions(slot)
                        if slot in P
                        else evidence_policy.remaining_questions(
                            x,
                            None,
                            recs,
                            active_ask=False,
                            ask_contribution=self.asks_contribution,
                        )
                    ),
                    "is_shortfall": questions.is_shortfall(x),
                }
            )
        return items

    def _clear_performance(self, slot: str) -> None:
        self.invalidate(slot)
        e = cast(Performance, self.r.entries[slot])
        e.source = ""
        e.title = ""
        e.achievement = ""
        e.body = ""
        e.proposal = ""
        e.edited = False
        e.grade = None
        e.status = "EDITING"
        e.quality = "EMPTY"
        e.turns = []
        e.feedback = Feedback()

    def _bind_performance(self, slot: str, x: Experience) -> None:
        self._clear_performance(slot)
        self.r.entries[slot].source = x.id
        self.render(slot, x)

    def _rank_import(self, x: Experience) -> tuple[int, int, int]:
        return (
            # 목표 미달 사례는 본인 행동이 없어도 목표·실적이 근거입니다(#152 전 배정 순서 유지).
            # 결과만 있는 줄도 결과 없는 줄보다 뒤로 밀지 않습니다(#156).
            1 if (x.action or x.result or questions.is_shortfall(x)) else 0,
            1 if (x.result or questions.is_shortfall(x)) else 0,
            1 if self.ai.recommend_competencies(x) else 0,
        )

    def _import_memo(self, k: str, text: str) -> str:
        if k not in P:
            raise ValueError("성과 항목에서 실적 메모를 정리하세요.")
        split_result = SplitResult.model_validate(
            self.ai.split_memo(text, **self.stage_kw())
        )
        validate_split_result(split_result, text, downward=self.downward)
        if not split_result.cases:
            reply = (
                "메모에서 피평가자가 직접 수행한 업무를 찾지 못했습니다. 피평가자가 맡은 업무와 직접 한 일을 알려 주세요."
                if self.downward
                else "메모에서 직접 수행한 업무를 찾지 못했습니다. 어떤 업무를 맡아 직접 어떤 일을 하셨는지 알려 주세요."
            )
            safety.validate(reply, "", **self.checks())
            self.r.entries[k].turns.append(
                Turn(message=text, action="ASK", reply=reply)
            )
            return "ASK"
        previous_imports = set(self.r.import_ids)
        created: list[Experience] = []
        for case in split_result.cases:
            x = Experience(
                title=case.title,
                situation=case.situation,
                task=case.task,
                team_action=case.team_action,
                action=case.action,
                result=case.result,
                goal=case.goal,
                actual=case.actual,
                unit=case.unit,
                cause=case.cause,
                response=case.response,
                plan=case.plan,
                source_quote=case.source_quote,
                goal_name=case.goal_name,
            )
            evidence_policy.mark_memo(x)
            self.r.experiences[x.id] = x
            created.append(x)
        self.r.import_ids = [x.id for x in created]
        ranked = sorted(
            range(len(created)),
            key=lambda i: tuple(-v for v in self._rank_import(created[i])),
        )
        chosen = sorted(ranked[: len(P)])
        assigned = {P[idx]: created[case_idx] for idx, case_idx in enumerate(chosen)}
        for slot in P:
            if slot in assigned:
                self._bind_performance(slot, assigned[slot])
            elif self.r.entries[slot].source in previous_imports:
                self._clear_performance(slot)
        return "IMPORT"

    def pending_analysis(self) -> list[str]:
        """붙여넣은 업무 가운데 AI 분석이 남은 성과입니다. Mock은 항상 비어 있습니다."""
        return [
            p
            for p in P
            if self.r.entries[p].source in self.r.import_ids
            and self.ai.needs_analysis(self.r.experiences[self.r.entries[p].source])
        ]

    def _check_facts(self, x: Experience, facts: str, **correction: str) -> None:
        for fact in (
            x.situation,
            x.task,
            x.team_action,
            x.action,
            x.result,
            x.cause,
            x.response,
            x.plan,
            x.contribution,
        ):
            safety.validate(fact, facts, **correction, **self.checks())
        for meta in (x.goal, x.actual, x.unit):
            if "총괄" in meta or safety.guard(meta):
                raise ValueError("민감정보나 허용되지 않는 요청을 제거하세요.")

    def _analyze_import(self, k: str) -> None:
        if k not in self.pending_analysis():
            return
        x = self.r.experiences[self.r.entries[k].source]
        facts = "\n".join(filter(None, (experience_facts(x), x.source_quote)))
        x = Experience.model_validate(self.ai.analyze_case(x, **self.stage_kw()))
        self.r.experiences[x.id] = x
        used = [key for key, e in self.r.entries.items() if e.source == x.id]
        for key in used:
            self.invalidate(key)
        if x.conflict:
            self.r.entries[k].turns.append(
                Turn(message="업무 분석", action="PARTIAL", reply=CONFLICT_REPLY)
            )
            return
        self._check_facts(x, facts)
        x.revision += 1
        for key in used:
            self.render(key, x)

    def _assign_import(self, target_slot: str, exp_id: str) -> None:
        if target_slot not in IMPORT_SLOTS:
            raise ValueError("배정할 성과 슬롯을 확인하세요.")
        if (
            not exp_id
            or exp_id not in self.r.import_ids
            or exp_id not in self.r.experiences
        ):
            raise ValueError("분류된 업무를 찾을 수 없습니다.")
        current_slot = next(
            (p for p in P if self.r.entries[p].source == exp_id), None
        )
        if target_slot == current_slot:
            return
        if current_slot is not None:
            self._clear_performance(current_slot)
        if target_slot != UNUSED_SLOT:
            self._bind_performance(target_slot, self.r.experiences[exp_id])

    def _merge_imports(self, k: str, keep_id: str, absorb_id: str) -> None:
        if k not in P:
            raise ValueError("성과 항목에서 업무를 합치세요.")
        if not keep_id or not absorb_id or keep_id == absorb_id:
            raise ValueError("합칠 서로 다른 두 업무를 선택하세요.")
        if (
            keep_id not in self.r.import_ids
            or absorb_id not in self.r.import_ids
            or keep_id not in self.r.experiences
            or absorb_id not in self.r.experiences
        ):
            raise ValueError("분류된 업무를 찾을 수 없습니다.")
        target = self.r.experiences[keep_id]
        other = self.r.experiences[absorb_id]
        target_sources = evidence_policy.field_sources(target)
        other_sources = evidence_policy.field_sources(other)

        target.title = target.title or other.title
        target.source_quote = _merge_text(
            target.source_quote, other.source_quote, "\n"
        )
        for field in (
            "situation",
            "task",
            "team_action",
            "action",
            "result",
            "cause",
            "response",
            "plan",
            "contribution",
        ):
            merged = _merge_text(getattr(target, field), getattr(other, field))
            setattr(target, field, merged)
        if not (target.goal or target.actual):
            target.goal = other.goal
            target.actual = other.actual
            target.unit = other.unit
        # 목표가 서로 다르면 한쪽 목표의 성과로 번지지 않게 비우고 다시 고르게 합니다(#242).
        names = {target.goal_name, other.goal_name} - {""}
        any_off_goal = target.off_goal or other.off_goal
        target.off_goal = target.off_goal and other.off_goal
        target.goal_name = names.pop() if len(names) == 1 and not any_off_goal else ""
        target.empty_response = (
            target.empty_response or other.empty_response
        ) and not bool(target.response)
        target.asked = list(dict.fromkeys([*target.asked, *other.asked]))[:3]
        merged_sources: dict[str, EvidenceSource] = {}
        for field in evidence_policy.EVIDENCE_FIELDS:
            if getattr(target, field, ""):
                if (
                    target_sources.get(field) == "answer"
                    or other_sources.get(field) == "answer"
                ):
                    merged_sources[field] = "answer"
                else:
                    merged_sources[field] = "memo"
        target.evidence_sources = merged_sources
        target.analysis = None
        target.revision += 1

        keep_slot = next(
            (p for p in P if self.r.entries[p].source == keep_id), None
        )
        absorb_slot = next(
            (p for p in P if self.r.entries[p].source == absorb_id), None
        )
        if absorb_slot is not None:
            self._clear_performance(absorb_slot)
        for key in C:
            if self.r.entries[key].source in (keep_id, absorb_id):
                self.r.entries[key].source = keep_id
                self.invalidate(key)
                self.render(key, target)
        self.r.import_ids = [i for i in self.r.import_ids if i != absorb_id]
        self.r.experiences.pop(absorb_id, None)
        target_slot = keep_slot or absorb_slot
        if target_slot is not None:
            if keep_slot is None:
                self._bind_performance(target_slot, target)
            else:
                self.invalidate(target_slot)
                self.render(target_slot, target)

    def _select_stage(self, stage: str) -> None:
        user = self.r.user
        if stage not in STAGES:
            raise ValueError("셀프 평가, 하향 1차, 하향 2차 중 평가 단계를 선택하세요.")
        if stage == user.evaluation_type:
            return
        if stage != SELF_STAGE and user.role != LEAD_ROLE:
            raise ValueError("하향 평가는 직책자 역할에서만 선택할 수 있습니다.")
        # 작성 시작 여부는 역할 잠금과 같은 기준(role_change_allowed)을 씁니다.
        if not self.r.role_change_allowed:
            raise StageChangeLocked(
                "작성 내용이 있어 평가 단계를 바꿀 수 없습니다. 기존 사례를 유지합니다."
            )
        user.evaluation_type = stage

    def _set_reference(self, text: str) -> None:
        if self.r.user.evaluation_type != SECOND_STAGE:
            raise ValueError("1차 의견은 하향 2차 평가에서만 참고 자료로 넣을 수 있습니다.")
        self.r.reference = text

    def _performance_case(self, k: str) -> Experience:
        x = self.r.experiences.get(self.r.entries[k].source) if k in P else None
        if x is None:
            raise ValueError("성과에 업무를 먼저 적어 주세요.")
        return x

    def _set_goal(self, k: str, name: str, source: str) -> None:
        x = self._performance_case(k)
        if source not in ("", OFF_GOAL) or (source and name):
            raise ValueError("연결 목표의 이름과 목표 외 업무 가운데 하나만 고르세요.")
        if len(name) > GOAL_NAME_MAX:
            raise ValueError(f"연결 목표의 이름은 {GOAL_NAME_MAX}자까지 적을 수 있습니다.")
        off_goal = bool(source)
        if (x.goal_name, x.off_goal) == (name, off_goal):
            return
        x.goal_name, x.off_goal = name, off_goal
        self._recheck(x)
        if off_goal:
            self._drop_goal_claims(x)

    def _drop_goal_claims(self, x: Experience) -> None:
        """이미 만든 초안에서 목표 달성 표현을 뺍니다. 직접 고친 문안은 두고 확정할 때 알립니다."""
        added = f" {formal(polite_sentence(x.contribution))}" if x.contribution else ""
        for e in self.r.entries.values():
            if e.source != x.id or not e.body:
                continue
            tail = added if e.body.endswith(added) else ""
            draft = self._without_goal_claims(
                x,
                Draft(
                    title=e.title if isinstance(e, Performance) else "",
                    achievement=e.achievement if isinstance(e, Performance) else "",
                    body=e.body.removesuffix(tail),
                ),
            )
            if isinstance(e, Performance):
                e.title, e.achievement = draft.title, draft.achievement
            if not e.edited:
                e.body = draft.body + tail

    def _without_goal_claims(self, x: Experience, d: Draft) -> Draft:
        """달성 표현을 빼고 남는 문장이 없으면 사용자가 적은 행동과 결과를 대신 씁니다."""
        facts = experience_facts(x)
        action = observed(x.action) if self.downward and x.action else x.action
        own = polite_sentence(action or x.result or x.facts)
        return Draft(
            title=safety.without_goal_claims(d.title, facts, "업무 수행 내역"),
            achievement=safety.without_goal_claims(
                d.achievement, facts, polite_sentence(x.result)
            ),
            body=safety.without_goal_claims(d.body, facts, own),
        )

    def _set_contribution(self, k: str, text: str) -> None:
        x = self._performance_case(k)
        if text == x.contribution:
            return
        if text:
            safety.validate(text, text, **self.checks())
        before = x.model_copy(deep=True)
        x.contribution = text
        x.evidence_sources = evidence_policy.sync_sources(before, x, "answer")
        self._recheck(x)
        if not x.conflict or x.analysis:
            self.render(k, x)
        turns = self.r.entries[k].turns
        if text and turns and turns[-1].action == "ASK" and x.asked[-1:] == ["기여"]:
            turns[-1].action = "DRAFT"

    def _recheck(self, x: Experience) -> None:
        """업무 정보가 바뀌면 그 업무를 쓰는 초안을 모두 다시 확인하게 합니다."""
        x.revision += 1
        for key, e in self.r.entries.items():
            if e.source == x.id:
                self.invalidate(key)

    def invalidate(self, k):
        e = self.r.entries[k]
        if e.status == "CONFIRMED":
            e.status = "NEEDS_REVIEW"
        o = self.r.entries[O]
        if k != O and o.body:
            o.status = "NEEDS_REVIEW"

    def change(self, k, op, t, source):
        if op == "import":
            return self._import_memo(k, t)
        if op == "assign":
            return self._assign_import(k, source)
        if op == "merge":
            return self._merge_imports(k, source, t)
        if op == "analyze":
            return self._analyze_import(k)
        if op == "stage":
            return self._select_stage(t)
        if op == "reference":
            return self._set_reference(t)
        if op == "goal":
            return self._set_goal(k, t, source)
        if op == "contribution":
            return self._set_contribution(k, t)
        if op == "link_all":
            return self._link_all(t)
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
            d = Draft.model_validate(
                self.ai.generate_overall(list(items.values()), **self.stage_kw())
            )
            d.body = unique_sentences(d.body)
            for key in self.confirmed(P):
                entry = r.entries[key]
                x = r.experiences[entry.source]
                # 실적은 정중체로 바꿔 두므로 팀 문장도 같은 문체로 비교합니다.
                team = formal(x.team_action)
                if (
                    team
                    and team in entry.achievement
                    and not contains_result(d.body, team)
                    and not any(
                        actor in d.body for actor in ("팀이", "팀에서", "팀은", "팀의")
                    )
                ):
                    missing = team
                    if x.result and not contains_result(d.body, x.result):
                        missing = entry.achievement
                    d.body = missing + " " + d.body
            safety.validate(
                d.body,
                "\n".join(items.values()),
                off_goal=any(
                    r.experiences[r.entries[key].source].off_goal for key in keys
                ),
                **self.checks(),
            )
            e.sources = keys
            e.status = "EDITING"
            e.quality = "PARTIAL" if self.overall_scope()["partial"] else "SUFFICIENT"
            return self.offer(e, formal(d.body))
        if op in ("confirm", "accept", "edit", "apply", "revise"):
            if k == O and e.status == "NEEDS_REVIEW":
                raise ValueError("종합을 다시 생성하세요.")
            if k != O and x is None:
                raise ValueError("근거를 먼저 추가하세요.")
            facts = (
                "\n".join(
                    filter(
                        None,
                        (
                            x.facts,
                            x.contribution,
                            shortfall_policy.goal_actual_sentence(x),
                        ),
                    )
                )
                if x
                else " ".join(evidence(r.entries[i]) for i in e.sources)
            )
            required = shortfall_policy.required_values(x) if k in P and x else None
            checks = {**self.checks(), "off_goal": bool(x and x.off_goal)}
            if op in ("confirm", "accept"):
                if e.quality == "EMPTY":
                    raise ValueError("근거를 먼저 추가하세요.")
                completion.check(e, x, op == "accept")
                safety.validate(e.body, facts, shortfall=required, **checks)
                if e.status != "CONFIRMED":
                    self.invalidate(k)
                e.status = "CONFIRMED"
                return
            if op == "revise":
                revision = Draft.model_validate(
                    self.ai.revise_draft(e.body, facts, t, **self.stage_kw())
                )
                t = formal(revision.body)
                safety.validate(t, facts, shortfall=required, **checks)
                if revision.reason:
                    safety.validate(revision.reason, facts, **self.checks())
                    e.feedback.suggestion = revision.reason
                if t != e.body:
                    e.proposal = t
                return "REVISE"
            if op == "apply":
                t = e.proposal
            if not t or not facts:
                raise ValueError("먼저 근거를 작성하세요.")
            safety.validate(t, facts, shortfall=required, **checks)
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
            # 본인 행동 없는 붙여넣기 미달 업무(#152)의 첫 답은 지금처럼 원인·대응·계획으로 받습니다.
            and not questions.is_shortfall(x)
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
                    reply=role_question(
                        r.user.role, "행동", t, e.turns, stage=r.user.evaluation_type
                    )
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
            x = Experience.model_validate(
                self.ai.extract_evidence(x, t, **self.stage_kw())
            )
            if (
                isinstance(self.ai, MockAIClient)
                and r.user.role == "직책자"
                and not self.downward
                and not x.action
            ):
                x.action = explicit_lead_action(t)
            previous = experience_facts(before)
            evidence_input = "\n".join(filter(None, (previous, t)))
            self._check_facts(x, evidence_input, previous=previous, correction=t)
            if (
                before.analysis
                and x.model_dump(exclude={"analysis"})
                == before.model_dump(exclude={"analysis"})
                and x.analysis
                and active_reasons(before.analysis) == active_reasons(x.analysis)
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
            action, reply = "PARTIAL", CONFLICT_REPLY
        elif op == "feedback":
            e.feedback = checked_feedback(
                self.ai.review_feedback(x, e.body, k, **self.stage_kw()),
                experience_facts(x),
                **self.checks(),
            )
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
            if (
                k in P
                and not revised_shortfall
                and before.action != x.action
                and x.action.startswith(polite_sentence(before.action))
            ):
                who = "피평가자는" if self.downward else "저는"
                reply = (
                    "앞에 적은 행동에 이어 적었습니다. "
                    f"앞 내용을 바꾸려면 ‘{who} …만 했습니다’처럼 입력하세요."
                )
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
                reply = role_question(
                    r.user.role, gap, t, e.turns, stage=r.user.evaluation_type
                )
        elif (
            not gap
            and op == "chat"
            and k in P
            and self.asks_contribution
            and not x.contribution
            and "기여" not in x.asked
            and len(x.asked) < evidence_policy.CONTRIBUTION_LIMIT
        ):
            x.asked = [*x.asked, "기여"]
            action = "ASK"
            reply = role_question(
                r.user.role, "기여", t, e.turns, stage=r.user.evaluation_type
            )
        elif gap:
            reply = "추가 작성하거나 현재 근거를 검토하세요."
        safety.validate(reply, experience_facts(x), **self.checks())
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
        if self.downward:
            if "전달" in previous_action and "전달" not in x.action:
                return DOWNWARD_FOLLOWUPS["전달"]
            if k == C[0] and "분류" in x.action:
                return DOWNWARD_FOLLOWUPS["분류"]
            return DOWNWARD_QUESTIONS[k]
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
        e.feedback = checked_feedback(
            self.ai.generate_feedback(x, gap, **self.stage_kw()),
            experience_facts(x),
            **self.checks(),
        )
        e.quality = "PARTIAL" if gap else "SUFFICIENT"
        # 붙여넣기 메모의 목표 미달 줄은 목표·실적 절을 본인 행동에 넣지 않으므로(#152) 메모 원문에서
        # 확인한 목표·실적만으로도 성과 초안을 만듭니다. 대화 경로(원문 없음)는 지금처럼 원인·대응·계획을 기다립니다.
        # 결과만 적은 붙여넣기 줄은 결과 문장 초안을 보여 주고 본인 행동은 계속 묻습니다(#156).
        has_evidence = bool(x.action) or (
            k in P
            and (
                (
                    questions.is_shortfall(x)
                    and bool(x.cause or x.response or x.plan or x.source_quote)
                )
                or bool(x.source_quote and x.result)
            )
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
            self.ai.generate_performance(x, **self.stage_kw())
            if k in P
            else self.ai.generate_competency(x, k, **self.stage_kw())
        )
        if k in P:
            d.title = x.title or d.title
        if x.off_goal:
            d = self._without_goal_claims(x, d)
        if k in P and x.contribution:
            added = unique_sentences(polite_sentence(x.contribution), exclude=d.body)
            d.body = f"{d.body} {added}".strip()
        facts = experience_facts(x)
        checks = {**self.checks(), "off_goal": x.off_goal}
        safety.validate(d.title, facts, **checks)
        safety.validate(
            d.body,
            facts,
            shortfall=shortfall_policy.required_values(x) if k in P else None,
            **checks,
        )
        safety.validate(d.achievement, facts, **checks)
        if k in P:
            e.title, e.achievement = d.title, formal(d.achievement)
        self.offer(e, formal(d.body))

    def offer(self, e, body):
        if e.edited and e.body != body:
            e.proposal = body
        else:
            e.body, e.proposal = body, ""
