import re
from collections.abc import Callable
from functools import partial
from typing import Any, TypeVar, cast

from pydantic import ValidationError

from ..ai.client import AIClient
from ..ai.config import ProviderError
from ..ai.goal_sections import GoalSection, goal_sections, unused_lines
from ..ai.mock import MockAIClient
from ..ai.prompts import DOWNWARD_FOLLOWUPS, DOWNWARD_QUESTIONS, QUESTIONS
from ..ai.schemas import Draft, SplitCase, SplitResult, WorkItem
from ..ai.splitter import (
    NoWorkError,
    heading_periods,
    names_by_title,
    validate_split_result,
)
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
    WORKS_MAX,
    WRITING_ROLES,
    C,
    Entry,
    Experience,
    Feedback,
    O,
    Overall,
    P,
    Performance,
    Review,
    Turn,
)
from ..policies import completion, goal_items, questions, safety
from ..policies import evidence as evidence_policy
from ..policies import shortfall as shortfall_policy
from ..policies.ai_grounding import (
    _CORRECTING,
    OTHERS_WORK,
    FactError,
    changed_without_correction,
    said_after,
    unnumbered,
    user_text,
    written_text,
)
from ..policies.grounding import LIST_MARK
from ..policies.role_questions import explicit_lead_action, role_question
from ..policies.writing import (
    closed,
    contains_result,
    formal,
    observed,
    polite_sentence,
    unique_sentences,
)
from . import goal_cards

T = TypeVar("T")

# 일괄 추천 상태(#39). 순서가 화면 정렬 순서입니다(바로 가능 → 질문 필요 → 근거 없음).
RECOMMENDATION_STATUS = {"ready": "바로 가능", "ask": "질문 필요", "none": "근거 없음"}

SECTION_MESSAGE = (
    "묶은 업무의 제목 줄은 순서대로 그대로 두고, 제목 아래에 그 업무의 내용만 적어 주세요."
    " 업무를 빼려면 업무별 분류 화면에서 ‘묶음에서 빼기’를 누르세요."
)
GOAL_WORK_MESSAGE = (
    "목표로 정리한 성과에는 다른 업무를 합치거나 묶을 수 없습니다."
    " 메모에서 그 목표 아래로 옮겨 다시 붙여넣어 주세요."
)
# 목표를 적은 리뷰에서는 쓰지 않는 붙여넣기 명령입니다(#306).
PASTE_OPS = ("import", "assign", "merge", "group", "goal")
PASTE_MESSAGE = "목표를 적은 리뷰에서는 쓸 수 없는 기능입니다. 목표와 한 일을 고쳐 주세요."
# 적지 않음으로 둔 항목에 다시 적는 명령입니다.
WRITING_OPS = ("chat", "link", "new", "skip", "edit", "apply", "revise")
# 사용자가 글을 적어 보내는 요청입니다.
SCREENED = ("chat", "import", "edit", "reference", "goal", "contribution", "revise")
DRAFT_REPLY = "확인된 내용만 검토해 주세요."
KEPT_REPLY = "답변은 받았지만 초안에 반영하지 못했습니다. 기존 초안은 그대로입니다. "
TITLE_GUIDE = (
    "피평가자가 한 일이면 ‘피평가자가’로 적어 주세요."
    " 직급으로 적으면 다른 사람이 한 일로 읽을 수 있습니다."
)
SAME_DRAFT = "바꿀 내용을 찾지 못했습니다. 다른 방법으로 요청하거나 한 일을 더 적어 주세요."
SAME_DRAFT_KEPT = "새로 바꿀 내용을 찾지 못했습니다. 이전 제안은 그대로 있습니다."
NOTHING_TO_REVISE = "고칠 문장이 없습니다."
GOAL_TALK_KEPT = "목표가 든 문장은 바꾸지 않았습니다."
EMPTY_OVERALL = "종합 글을 만들지 못했습니다. 다시 시도해 주세요."
CONFLICT_REPLY = "수치가 충돌합니다. 맞는 값을 ‘누락은 9건으로 정정합니다.’처럼 입력하세요."

_ACTIVITY_LIST = re.compile(r"^\s*(?:[-*•]\s+|\d+[.)]\s+)\S")
_ACTIVITY_SHORT = re.compile(
    r"(?:[가-힣A-Za-z]+\s+){0,3}"
    r"(?:교육|도입|준비|정리|검토|점검|협의|지원|배포|작성|확인|시험|테스트|분석|분류|대조|코칭)[.]?"
)


def chat_intent(e: Entry, text: str) -> str:
    """대화로 적은 글이 피드백이나 수정 요청인지 봅니다."""
    if any(word in text for word in ("피드백해", "피드백 해", "피드백 요청")):
        return "feedback"
    if e.body and any(
        word in text for word in ("표현 수정", "다듬", "다시 써", "간결하게")
    ):
        return "revise"
    return "chat"


def activity_only(text):
    if _ACTIVITY_SHORT.fullmatch(text.strip()):
        return True
    rows = [row for row in text.splitlines() if row.strip()]
    return len(rows) >= 2 and all(_ACTIVITY_LIST.match(row) for row in rows) and not re.search(
        r"제가|저는|직접|했|하였|했습니다|됐|되었습니다|달성|증가|감소|발견", text
    )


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


def confirm_facts(x, *, downward=False):
    """확정하거나 고친 문안과 대조할 업무 하나의 근거입니다. 셀프 코멘트는 맡은 업무로 시작합니다(#268)."""
    return "\n".join(
        filter(
            None,
            (
                "" if downward else x.task,
                x.facts,
                x.contribution,
                shortfall_policy.goal_actual_sentence(x),
            ),
        )
    )


def has_performance_evidence(x) -> bool:
    if x.goal_id and x.items:
        return goal_items.has_text(x)
    if x.goal_id and x.memo_units and not x.analysis:
        # 다시 분석할 카드의 앱 문장만 초안으로 보여 주지 않습니다(#306).
        return bool(x.action)
    # 붙여넣기 메모의 목표 미달 줄은 목표·실적 절을 본인 행동에 넣지 않으므로(#152) 메모 원문에서
    # 확인한 목표·실적만으로도 성과 초안을 만듭니다. 대화 경로(원문 없음)는 지금처럼 원인·대응·계획을 기다립니다.
    # 결과만 적은 붙여넣기 줄은 결과 문장 초안을 보여 주고 본인 행동은 계속 묻습니다(#156).
    return bool(
        x.action
        or (
            questions.is_shortfall(x)
            and (x.cause or x.response or x.plan or x.source_quote)
        )
        or (x.source_quote and x.result)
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
        # 마지막 요청에서 뺀 것이나 막은 이유를 알리는 안내입니다.
        self.notice = ""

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

    def settled(self, k: str) -> bool:
        """확정했거나 적지 않기로 한 항목입니다(#306)."""
        return self.r.entries[k].status in ("CONFIRMED", "SKIPPED")

    def works(self, k: str) -> list[Experience]:
        """항목이 쓰는 업무입니다. 성과는 대표 업무가 먼저이고 함께 묶은 업무가 뒤에 옵니다."""
        e = self.r.entries[k]
        ids = [e.source, *(e.extras if isinstance(e, Performance) else [])]
        return [self.r.experiences[i] for i in ids if i in self.r.experiences]

    def _slot_of(self, exp_id: str) -> str | None:
        return next((p for p in self.r.slots if exp_id in [x.id for x in self.works(p)]), None)

    def _used_by(self, x: Experience) -> list[str]:
        return [k for k in self.r.entries if x.id in [w.id for w in self.works(k)]]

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
        if self._is_card(x) and not x.analysis:
            # 분석하기 전에는 무엇을 물을지 모릅니다(#306).
            return 0
        return evidence_policy.remaining_questions(
            x,
            k if k in C else None,
            self.ai.recommend_competencies(x),
            active_ask=bool(e.turns and e.turns[-1].action == "ASK"),
            ask_contribution=self.asks_contribution and k in self.r.slots,
        )

    def achievement_rate(self, k: str) -> questions.AchievementRate | None:
        if k == O:
            return None
        x = self.r.experiences.get(self.r.entries[k].source)
        return questions.achievement_rate(x) if x else None

    def draft_segments(self, k: str) -> list[shortfall_policy.DraftSegment] | None:
        if k not in self.r.slots:
            return None
        e = self.r.entries[k]
        x = self.r.experiences.get(e.source)
        if len(self.works(k)) > 1:
            return None
        return shortfall_policy.segments(e.body, x, downward=self.downward) if x else None

    def overall_scope(self) -> dict | None:
        o = cast(Overall, self.r.entries[O])
        if not o.sources:
            return None
        pending = [
            k
            for k in self.r.slots + C
            if k not in o.sources and self.r.entries[k].status != "SKIPPED"
        ]
        return {
            "items": list(o.sources),
            "pending": pending,
            "partial": bool(pending),
        }

    def competency_recommendations(self) -> dict | None:
        """성과를 모두 확정하거나 적지 않기로 하면 활성 역량 전체의 연결 추천과 상태를 한 번에 계산합니다(#39).

        역량마다 그 역량을 추천한 확정 성과 중 근거 필드가 가장 많은 사례 하나를 고릅니다(같으면 성과 순서).
        질문 한도(사례당 3번)는 같은 사례를 고른 역량끼리 공유하므로, `link_all`과 같은 순서(C)로
        질문을 배정하고 한도를 넘는 역량은 질문 없이 부분 초안(`partial`)으로 둡니다.
        """
        if not (self.confirmed(self.r.slots) and all(map(self.settled, self.r.slots))):
            return None
        cases = [
            (p, self.r.experiences[self.r.entries[p].source]) for p in self.confirmed(self.r.slots)
        ]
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
                    "title": (
                        x.title
                        if len(self.works(p)) > 1 and x.title
                        else cast(Performance, self.r.entries[p]).title or x.title
                    ),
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

    def run(self, k, op="chat", text="", source="", *, goals=None, lines=None):
        self.notice = ""
        if (
            op == "chat"
            and chat_intent(self.r.entries[k], text) == "chat"
            and (added := goal_cards.lines_with_answer(self, k, text)) is not None
        ):
            op, lines = ("lines", added) if added else ("skip", None)
        if op in goal_cards.OPS:
            work = ReviewService(self.r.model_copy(deep=True), self.ai)
            goal_cards.run(work, k, op, text, goals, lines)
            goal_cards.settle_results(work)
            self.notice, self.r = work.notice, work.r
            return
        if op in PASTE_OPS and self.r.uses_goals:
            raise ValueError(PASTE_MESSAGE)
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
        if op == "import" and not text.strip():
            raise ValueError("정리할 실적 메모를 입력하세요.")
        if op in ("chat", "edit") and not text.strip():
            return
        # 피드백과 표현 수정 요청은 업무 글이 아니라 무관한 요청인지 보지 않습니다.
        new_work = op == "import" or (
            op == "chat" and chat_intent(self.r.entries[k], text) == "chat"
        )
        if op in SCREENED:
            # 여기서부터는 뺀 글만 씁니다. 기록, 초안, 외부 요청에 뺀 값이 남지 않습니다(#240).
            text, code, self.notice = safety.screen(
                text, downward=self.downward, requests=new_work
            )
            if code:
                return code
        if (
            op in ("chat", "edit", "import", "contribution")
            and self.downward
            and safety.trait_claim(text)
        ):
            raise ValueError(safety.TRAIT_MESSAGE)
        guide = self.work_guide(text) if new_work else ""
        work = ReviewService(self.r.model_copy(deep=True), self.ai)
        try:
            result = work.change(k, op, text.strip(), source)
        except ValidationError:
            raise
        except ValueError as error:
            if self.downward and str(error).startswith(OTHERS_WORK):
                guide = TITLE_GUIDE
            if op != "chat" or not new_work or not isinstance(error, FactError):
                if guide:
                    # AI에 보내는 이유에는 넣지 않습니다. 남의 일을 피평가자의 일로 고쳐 쓸 수 있습니다(#271).
                    raise ValueError(f"{str(error).rstrip('.')}. {guide}") from None
                raise
            # 사용자의 답은 버리지 않고 초안만 그대로 둡니다(#231).
            work = ReviewService(self.r.model_copy(deep=True), self.ai)
            reason = f"{error}. {error.advice}" if error.advice else str(error)
            result = work._keep_answer(k, text.strip(), reason)
        goal_cards.settle_results(work)
        self.notice = " ".join(filter(None, (self.notice, work.notice, guide)))
        self.r = work.r
        return result

    def work_guide(self, text: str) -> str:
        """하향 평가에 새로 적은 업무 글에 1차 의견이 있으면 막고, 직급으로 적은 주어가 있으면 안내합니다."""
        if not self.downward:
            return ""
        # 행동과 결과로 나눈 뒤에는 같은 문장이 남지 않아 나누기 전에 대조합니다(#262).
        if safety.enters_reference(text, self.r.reference):
            raise ValueError(safety.REFERENCE_MESSAGE)
        return TITLE_GUIDE if names_by_title(text) else ""

    def _keep_answer(self, k: str, text: str, reason: str) -> str:
        e = self.r.entries[k]
        if e.source not in self.r.experiences:
            x = Experience()
            self.r.experiences[x.id] = x
            e.source = x.id
        x = self.r.experiences[e.source]
        x.unread = list(dict.fromkeys([*x.unread, text]))
        e.turns.append(Turn(message=text, action="PARTIAL", reply=KEPT_REPLY + reason))
        return "PARTIAL"

    def missing_items(self, k: str) -> list[str]:
        """목표 단위 성과의 초안이나 수정 제안에 넣지 못한 내용입니다. 직접 고친 글은 보지 않습니다(#289)."""
        e = self.r.entries[k]
        x = self.r.experiences.get(e.source)
        if not (isinstance(e, Performance) and x and x.memo_units and x.analysis) or x.conflict:
            return []
        if e.edited and not e.proposal:
            return []
        return goal_items.missing_items(x, f"{e.achievement}\n{e.proposal or e.body}")

    def imports_view(self) -> list[dict]:
        slot_by_id = {x.id: p for p in self.r.slots for x in self.works(p)}
        items: list[dict] = []
        for exp_id in self.r.import_ids:
            x = self.r.experiences.get(exp_id)
            if x is None:
                continue
            slot = slot_by_id.get(x.id, UNUSED_SLOT)
            recs = self.ai.recommend_competencies(x)
            entry_title = (
                getattr(self.r.entries[slot], "title", "")
                if slot in self.r.slots
                else ""
            )
            # 분석 전의 목표 단위 성과는 원문만 알아 무엇을 물을지 아직 모릅니다(#289).
            waiting = bool(x.memo_units) and x.analysis is None
            if waiting:
                expected_questions = 0
            elif slot not in self.r.slots:
                expected_questions = evidence_policy.remaining_questions(
                    x,
                    None,
                    recs,
                    active_ask=False,
                    ask_contribution=self.asks_contribution,
                )
            elif self.r.entries[slot].source == x.id:
                expected_questions = self.remaining_questions(slot)
            else:
                # 함께 묶은 업무는 대표로 바꿔야 질문합니다.
                expected_questions = 0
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
                    "missing_fields": (
                        [] if waiting else evidence_policy.missing_gaps(x, None, recs)
                    ),
                    "source_quote": x.source_quote,
                    "expected_questions": expected_questions,
                    "is_shortfall": questions.is_shortfall(x),
                    "items": goal_items.view(x, downward=self.downward) if x.memo_units else [],
                }
            )
        return items

    def _clear_performance(self, slot: str) -> None:
        self.invalidate(slot)
        e = cast(Performance, self.r.entries[slot])
        e.source = ""
        e.extras = []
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

    def _bind_performance(
        self, slot: str, x: Experience, extras: list[str] | None = None
    ) -> None:
        self._clear_performance(slot)
        e = cast(Performance, self.r.entries[slot])
        e.source, e.extras = x.id, extras or []
        self.render(slot, x)

    def _regroup(self, slot: str, ids: list[str]) -> None:
        """묶은 업무를 ids 순서로 바꿉니다. 직접 고친 문안과 등급은 남깁니다."""
        e = cast(Performance, self.r.entries[slot])
        if e.source != ids[0]:
            e.turns = []
        e.source, e.extras = ids[0], ids[1:]
        self.invalidate(slot)
        self.render(slot, self.r.experiences[ids[0]])

    def _detach(self, exp_id: str) -> None:
        """업무를 성과에서 뺍니다. 대표를 빼면 다음 업무가 대표가 됩니다."""
        slot = self._slot_of(exp_id)
        if slot is None:
            return
        rest = [x.id for x in self.works(slot) if x.id != exp_id]
        if rest:
            self._regroup(slot, rest)
        else:
            self._clear_performance(slot)

    def _rank_import(self, x: Experience) -> tuple[int, int, int]:
        return (
            # 목표 미달 사례는 본인 행동이 없어도 목표·실적이 근거입니다(#152 전 배정 순서 유지).
            # 결과만 있는 줄도 결과 없는 줄보다 뒤로 밀지 않습니다(#156).
            1 if (x.action or x.result or questions.is_shortfall(x)) else 0,
            1 if (x.result or questions.is_shortfall(x)) else 0,
            1 if self.ai.recommend_competencies(x) else 0,
        )

    def _memo_work(self, case: SplitCase, text: str) -> Experience:
        """메모에서 나눈 업무 하나입니다."""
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
            direction=questions.read_direction(case.source_quote, case.goal, case.unit),
            cause=case.cause,
            response=case.response,
            plan=case.plan,
            source_quote=case.source_quote,
            goal_name=case.goal_name,
            said=[
                t for t in (heading_periods(text, case.source_quote), case.source_quote) if t
            ],
        )
        if x.task and not (self.downward or self.ai.uses_user_text):
            x.duties = dict.fromkeys(re.split(r"(?<=[.!?])\s+", x.task), True)
        return evidence_policy.mark_memo(x)

    def _goal_work(self, section: GoalSection) -> Experience:
        """메모의 목표 하나로 만든 성과입니다. 내용은 분석한 뒤에 채웁니다(#289)."""
        quotes = [unit.quote for unit in section.units]
        return Experience(
            title=section.name,
            goal_name=section.name,
            memo_units=section.units,
            source_quote="\n".join(quotes),
            said=[*quotes, section.periods],
        )

    def _import_memo(self, k: str, text: str) -> str:
        if k not in P:
            raise ValueError("성과 항목에서 실적 메모를 정리하세요.")
        memo = goal_sections(text) if self.ai.uses_user_text else None
        goals = [self._goal_work(section) for section in memo.sections] if memo else []
        # 목표 아래 업무는 앱이 나눴으므로 나머지만 AI에 보냅니다. 비어 있으면 부르지 않습니다.
        loose = memo.rest if memo else text
        try:
            split_result = SplitResult.model_validate(
                self.ai.split_memo(loose, **self.stage_kw())
            )
            validate_split_result(
                split_result,
                loose,
                downward=self.downward,
                ai_written=self.ai.uses_user_text,
            )
        except NoWorkError:
            # 목표 밖의 글에 업무가 없어도 목표 성과는 그대로 만듭니다.
            if not goals:
                raise
            split_result = SplitResult(cases=[])
        if not (goals or split_result.cases):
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
        created = [self._memo_work(case, loose) for case in split_result.cases]
        self.r.experiences |= {x.id: x for x in (*goals, *created)}
        self.r.import_ids = [x.id for x in (*goals, *created)]
        ranked = sorted(
            range(len(created)),
            key=lambda i: tuple(-v for v in self._rank_import(created[i])),
        )
        # 메모에 적힌 목표가 같은 업무만 묶습니다. 목표가 없으면 업무마다 따로 배정합니다(#242).
        # Mock은 목표가 같아도 묶지 않습니다(#260).
        groups: dict[str, list[int]] = {}
        for i in ranked:
            goal = created[i].goal_name if self.ai.uses_user_text else ""
            groups.setdefault(goal or created[i].id, []).append(i)
        units: list[list[int]] = []
        overflow: list[list[int]] = []
        for lead, *others in groups.values():
            extras = [i for i in others if has_performance_evidence(created[i])]
            units.append([lead, *extras[: WORKS_MAX - 1]])
            if rest := extras[WORKS_MAX - 1 :]:
                overflow.append(rest[:WORKS_MAX])
        # 한 성과에 다 묶지 못한 업무는 빈 성과가 있을 때만 이어서 배정합니다.
        free = max(0, len(P) - len(goals))
        chosen = sorted([*units, *overflow][:free], key=lambda unit: unit[0])
        # 메모의 목표를 적은 순서대로 먼저 배정합니다(#289).
        bound: list[tuple[Experience, list[str]]] = [(x, []) for x in goals]
        bound += [(created[lead], [created[i].id for i in extras]) for lead, *extras in chosen]
        for slot, (x, ids) in zip(P, bound, strict=False):
            self._bind_performance(slot, x, ids)
        for slot in P[len(bound) :]:
            e = cast(Performance, self.r.entries[slot])
            if e.source in previous_imports:
                self._clear_performance(slot)
            elif e.extras:
                self._regroup(slot, [e.source])
        self.notice = self._import_notice(
            loose if self.ai.uses_user_text else "",
            [case.source_quote for case in split_result.cases],
        )
        return "IMPORT"

    def _import_notice(self, sent: str, quotes: list[str]) -> str:
        """성과에 배정하지 못한 업무와 AI가 어느 업무에도 넣지 않은 줄을 알립니다(#289).

        sent는 AI가 나눈 글입니다."""
        notices = []
        if unused := [
            x.title or LIST_MARK.sub("", x.source_quote) or "업무 수행 내역"
            for x in map(self.r.experiences.__getitem__, self.r.import_ids)
            if self._slot_of(x.id) is None
        ]:
            # 빈 성과가 있으면 자리가 모자라서 빠진 것이 아닙니다.
            full = all(self.works(p) for p in self.r.slots)
            reason = f"성과는 {len(self.r.slots)}개까지 쓸 수 있어 " if full else ""
            names = goal_items.listed(unused)
            notices.append(f"{reason}{len(unused)}건은 '{UNUSED_SLOT}'에 두었습니다: {names}.")
        if lines := unused_lines(sent, quotes):
            notices.append(f"업무로 정리하지 못한 줄 {len(lines)}건: {goal_items.listed(lines)}.")
        return " ".join(notices)

    def pending_analysis(self) -> list[str]:
        """붙여넣은 업무와 목표 카드 가운데 분석이 남은 성과입니다. Mock은 목표 카드만 분석합니다."""
        waiting = set(self.pending_works())
        return [p for p in self.r.slots if any(x.id in waiting for x in self.works(p))]

    def pending_works(self) -> list[str]:
        """AI 분석이 남은 업무 ID입니다. 묶은 업무도 하나씩 따로 분석합니다(#242)."""
        return [
            x.id
            for p in self.r.slots
            for x in self.works(p)
            if self._is_pasted(x)
            and self.r.entries[p].status != "SKIPPED"
            and self.ai.needs_analysis(x)
        ]

    def _is_pasted(self, x: Experience) -> bool:
        """붙여넣은 글로 만든 업무인지 봅니다. 목표 카드는 한 일이 있어야 합니다(#306)."""
        return x.id in self.r.import_ids or bool(x.goal_id and x.memo_units)

    def _is_card(self, x: Experience | None) -> bool:
        """줄이 있는 목표 카드인지 봅니다(#306)."""
        return bool(x and x.goal_id and x.memo_units)

    def _basis(self, x: Experience, facts: str) -> str:
        """초안과 대조할 근거입니다. AI가 쓴 글은 사용자가 적은 글과 대조합니다(#231)."""
        known = (user_text(x) if self.ai.uses_user_text else "") or facts
        if x.goal_id and (judged := shortfall_policy.goal_actual_sentence(x)):
            # 앱 문장에는 이름이 없지만 사용자는 목표 이름과 함께 적을 수 있습니다.
            known += f"\n{x.goal_name}: {judged}"
        if self._is_card(x):
            known += f"\n{self._polite(x)}"
        return known

    def _polite(self, x: Experience) -> str:
        """카드에 적은 글을 정중한 문장으로 바꾼 것입니다. 끝맺음만 바꾼 문장이 막히지 않게 근거에 더합니다."""
        text = goal_items.own_sentences(x, downward=self.downward)
        if not self.ai.uses_user_text:
            # Mock은 이유로 받은 답을 said가 아니라 칸에 적힌 그대로 남깁니다.
            text = closed(text, *map(polite_sentence, (x.cause, x.response, x.plan)))
        return text

    def _written(self, x: Experience) -> str:
        """AI가 정리한 글과 대조할 근거입니다. 카드에서는 앱 문장을 빼야 목표값을 실적으로 쓴 글이 막힙니다(#306)."""
        if not self._is_card(x):
            return user_text(x)
        written = [written_text(x), self._polite(x)]
        if not self.ai.uses_user_text:
            written += [x.cause, x.response, x.plan]
        return "\n".join(filter(None, written))

    def _ask(
        self,
        call: Callable[[], T],
        check: Callable[[T], object],
        gaps: Callable[[T], tuple[int, list[str]]] = lambda _: (0, []),
    ) -> T:
        """AI의 답을 검사하고, 막히거나 빠진 것(gaps)이 있으면 이유를 모아 한 번만 다시 쓰게 합니다(#231).

        막힌 답은 쓰지 않습니다. 빠진 것만 있으면 다시 쓰지 못해도 그 답을 씁니다(#289).
        gaps는 (통째로 빠진 실적의 수, 이유)이고 앞의 수가 작은 답을 먼저 고릅니다."""

        def attempt() -> tuple[T | None, FactError | None, tuple[int, list[str]]]:
            answer = None
            error = None
            try:
                answer = call()
                check(answer)
            except FactError as caught:
                error = caught
            return answer, error, gaps(answer) if answer is not None else (0, [])

        first, error, (dropped, lost) = attempt()
        reasons = [*lost]
        if error:
            where = f"원문 {error.number}번 문장: " if error.number else ""
            reasons.insert(0, f"{where}{error}")
        rejected = error.text if error else ""
        if self.r.uses_goals:
            # 다시 쓰게 할 때도 앱 문장과 목표가 든 문장은 보내지 않습니다(#306).
            rejected = goal_items.take_goal_talk(rejected, self._goal_results())[0]
        if reasons and self.ai.retry(FactError("\n".join(reasons), rejected)):
            try:
                second, second_error, (still_dropped, still_lost) = attempt()
            except ProviderError:
                pass
            except ValueError:
                # 다시 물은 답이 입력을 거절해도 쓸 수 있는 첫 답은 버리지 않습니다.
                if error:
                    raise
            else:
                better = (still_dropped, len(still_lost)) <= (dropped, len(lost))
                if second_error is None and (error or better):
                    return cast(T, second)
                if error:
                    error = second_error
        if error:
            raise error from None
        return cast(T, first)

    def _ask_case(
        self, call: Callable[[], Experience], check: Callable[[Experience], object]
    ) -> Experience:
        """업무 하나를 정리합니다. 카드는 다시 물어도 막히거나 빠진 줄만 사용자의 문장으로 씁니다(#306)."""
        answers: list[Experience] = []

        def remembered() -> Experience:
            answers.append(call())
            return answers[-1]

        error = None
        try:
            x = self._ask(remembered, check, self._gaps)
        except FactError as caught:
            if not (answers and self._is_card(answers[-1])):
                raise
            x, error = answers[-1], caught
        if not self._is_card(x) or x.conflict:
            return x
        fixed = x.model_copy(deep=True)
        if self._use_own_words(fixed):
            try:
                check(fixed)
                return fixed
            except FactError as caught:
                # 처음 답도 막혔으면 줄을 바꾼 뒤에도 남은 이유를 알립니다.
                if error:
                    error = caught
        if error:
            raise error from None
        return x

    def _use_own_words(self, x: Experience) -> bool:
        """막히거나 빠진 줄은 사용자의 문장으로 바꾸고, 막힌 역량 문안은 비웁니다."""
        lines = {*goal_items.dropped_lines(x)}
        lines |= {i.number for i in goal_items.used(x) if self._line_error(x, i)}
        goal_items.use_own_words(x, lines, downward=self.downward)
        facts = self._written(x)
        blocked = False
        for note in x.analysis.competencies.values() if x.analysis else ():
            if not all(self._is_grounded(x, text, facts) for text in (note.reason, note.comment)):
                note.reason, note.comment, blocked = "", "", True
        return bool(lines) or blocked

    def _gaps(self, x: Experience) -> tuple[int, list[str]]:
        """목표 단위 성과의 초안에서 빠진 것입니다. 다른 업무는 빠진 것을 찾지 않습니다."""
        if not x.memo_units:
            return 0, []
        if x.conflict:
            # 충돌한 답에는 초안이 없으므로 쓸 수 있는 첫 답을 대신하지 못합니다.
            return len(x.memo_units) + 1, []
        return goal_items.dropped_count(x), goal_items.problems(x, downward=self.downward)

    def _validate(
        self, x: Experience | None, text: str, facts: str, **checks: Any
    ) -> None:
        """글을 근거와 대조합니다. x가 없으면 종합평가이고, 그 맨 앞의 앱 문장은 보지 않습니다(#306).

        목표 단위면 다른 원문에서 이룬 목표는 미달과 견주지 않습니다(#289)."""
        if not x:
            text = text.replace(self._goal_results(), "")
        if not self.ai.uses_user_text:
            # Mock은 원문 번호를 읽지 않습니다. 줄이 있는 목표 카드도 업무 전체와 대조합니다(#306).
            self.ai.validate(text, facts, **checks)
            return
        works = [x] if x else self._overall_works()
        if reached := {
            sentence
            for w in works
            if w.memo_units
            for sentence in goal_items.reached(
                w, text, others=[o for o in works if o is not w], downward=self.downward
            )
        }:
            checks["reached"] = reached
        if x and x.memo_units and checks.get("shortfall"):
            checks["short_source"] = goal_items.short_source(x)
        self.ai.validate(text, facts, **checks)

    def _check_feedback(self, feedback: Feedback, x: Experience) -> None:
        facts = self._basis(x, experience_facts(x))
        self._validate(x, feedback.evidence, facts, **self.checks())
        self._validate(x, feedback.suggestion, facts, **self.checks())

    def _check_analysis(
        self,
        before: Experience,
        x: Experience,
        said: list[str],
        unread: list[str],
        heard: str = "",
    ) -> None:
        """AI가 정리한 업무를 사용자가 적은 글과 대조합니다. 새로 적은 기여는 근거로 쓰지 않습니다.

        heard는 이번에 반영하는 답입니다."""
        x.said, x.unread = said, unread
        if x.conflict:
            return
        if self._is_card(x):
            goal_items.fill_actual(before, x, heard)
            if self.ai.uses_user_text:
                told = self._told(before, heard)
                goal_items.use_user_words(before, x, told, downward=self.downward)
                self._keep_competencies(before, x, heard)
            goal_items.drop_claims(x)
        if x.memo_units:
            self._clear_unusable(before, x, heard)
        known = x.model_copy(update={"contribution": before.contribution})
        if x.memo_units:
            self._check_items(known)
            if value := goal_items.reverted_value(before, x, heard, downward=self.downward):
                error = FactError(f"앞서 정정한 수치가 빠졌습니다: {value}")
                error.advice = goal_items.drop_advice(value)
                raise error
        facts = self._written(known)
        self._check_facts(x, facts)
        a = x.analysis
        if a is None:
            return
        for text in (a.title, a.achievement, a.comment):
            self._validate(x, text, facts, **self.checks())
        self._validate(x, a.feedback, facts, **self.checks())
        for note in a.competencies.values():
            self._validate(x, note.reason, facts, **self.checks())
            self._validate(x, note.comment, facts, **self.checks())
        if x.memo_units and has_performance_evidence(x):
            # 초안에 쓸 수 없는 답도 다시 쓰게 하려고 미리 만들어 봅니다.
            self._performance_draft(x)

    def _keep_competencies(self, before: Experience, x: Experience, heard: str) -> None:
        """새 답만 더한 분석에서 AI가 빠뜨린 역량은 앞에서 찾은 근거를 남깁니다(#306).

        줄이 바뀌면 앞의 정리를 지우므로 남길 것도 없습니다. 정정하는 답이면 앞의 근거가 틀렸을 수 있어 남기지 않습니다."""
        if not (before.analysis and x.analysis) or _CORRECTING.search(heard):
            return
        teams = {item.number for item in goal_items.used(before) if item.team_action}
        if any(item.team_action and item.number not in teams for item in goal_items.used(x)):
            # 새 답으로 다른 팀이 한 일이 된 줄이 있으면 앞의 근거도 틀렸을 수 있습니다.
            return
        facts = self._written(x.model_copy(update={"contribution": before.contribution}))
        notes = x.analysis.competencies
        for key, note in before.analysis.competencies.items():
            missing = key not in notes or not notes[key].reason
            if missing and all(self._is_grounded(x, t, facts) for t in (note.reason, note.comment)):
                notes[key] = note.model_copy()

    def _told(self, x: Experience, heard: str) -> dict[str, str]:
        """{물은 칸: 그 질문에 바로 이어 적은 답}입니다. heard는 아직 대화에 없는 이번 답입니다."""
        told: dict[str, str] = {}
        for key in self._used_by(x):
            turns = self.r.entries[key].turns
            answers = [*(turn.message for turn in turns[1:]), heard]
            told |= {t.gap: answer for t, answer in zip(turns, answers, strict=False) if t.gap}
        return told

    def _check_items(self, x: Experience) -> None:
        """세부 실적의 글을 자기 원문하고만 대조해 다른 원문과 섞인 답을 찾습니다(#289)."""
        for i in goal_items.used(x):
            if error := self._line_error(x, i):
                error.number = i.number
                raise error

    def _line_error(self, x: Experience, i: WorkItem) -> FactError | None:
        source = goal_items.source_of(x, i.number)
        card = self._is_card(x)
        if card:
            source += f"\n{goal_items.own_sentence(x, i.number, downward=self.downward)}"
        for cell in goal_items.LINE_CELLS:
            text = getattr(i, cell)
            if card:
                # 쓸 수 없는 달성 표현은 초안에서 빼므로 보지 않습니다.
                text = goal_items.without_claims(x, text)
            try:
                self._validate(x, text, source, **self.checks())
            except FactError as error:
                return error
        return None

    def _clear_unusable(self, before: Experience, x: Experience, heard: str) -> None:
        """없어도 초안을 쓸 수 있는 칸이 근거와 맞지 않으면 다시 묻지 않고 그 칸만 비웁니다(#289).

        미달의 원인·대응·계획과 카드의 상황·기여는 앞서 확인한 내용이 있으면 되돌리고, 없으면 질문이 다시 묻습니다.
        정정하는 답이면 앞의 내용이 틀렸을 수 있으므로 되돌리지 않습니다.
        AI 제목은 목표 이름이 있으면 쓰지 않습니다."""
        names = ["cause", "response", "plan"]
        source = goal_items.source_of(x, x.short_number)
        if x.goal_id:
            # 카드의 이유는 판정과 관계없이 모든 줄에서 읽습니다. AI가 이번에 채운 기여는 근거가 아닙니다(#306).
            names += ["situation", "contribution"]
            source = self._written(x.model_copy(update={"contribution": before.contribution}))
            if x.analysis and not self._is_grounded(x, x.analysis.feedback, source):
                x.analysis.feedback = ""
        if x.goal_id or questions.is_shortfall(x):
            fixing = _CORRECTING.search(heard)
            for name in names:
                if not self._is_grounded(x, getattr(x, name), source):
                    known = "" if fixing else getattr(before, name)
                    kept = known if self._is_grounded(x, known, source) else ""
                    for target in filter(None, (x, x.analysis)):
                        setattr(target, name, kept)
        if x.goal_name and x.analysis and not self._is_grounded(x, x.analysis.title, user_text(x)):
            x.analysis.title = ""

    def _is_grounded(self, x: Experience, text: str, facts: str) -> bool:
        try:
            self._validate(x, text, facts, **self.checks())
        except FactError:
            return False
        return True

    def _check_facts(self, x: Experience, facts: str, **correction: Any) -> None:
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
            self._validate(x, fact, facts, **correction, **self.checks())
        for meta in (x.goal, x.actual, x.unit):
            if "총괄" in meta or safety.guard(meta):
                raise ValueError("민감정보나 허용되지 않는 요청을 제거하세요.")

    def _analyze_import(self, k: str, exp_id: str = "") -> None:
        waiting = [x.id for x in self.works(k) if x.id in self.pending_works()]
        named = self.r.experiences.get(exp_id)
        if exp_id and not (named and self._is_pasted(named)):
            raise ValueError("분류된 업무를 찾을 수 없습니다.")
        if not waiting or (exp_id and exp_id not in waiting):
            return
        before = self.r.experiences[exp_id or waiting[0]]
        x = self._ask_case(
            lambda: self.ai.analyze_case(
                before.model_copy(deep=True), **self.stage_kw()
            ),
            lambda answer: self._check_analysis(
                before, answer, before.said, before.unread
            ),
        )
        self.r.experiences[x.id] = x
        used = self._used_by(x)
        for key in used:
            self.invalidate(key)
        if x.conflict:
            if self._is_card(x):
                self.ask_next(k)
            reply = CONFLICT_REPLY
            if x.id != self.r.entries[k].source:
                self.render(k, x)
                reply = (
                    f"함께 묶은 ‘{x.title or '업무 수행 내역'}’ 업무의 수치가 충돌합니다."
                    " 업무별 분류 화면에서 이 업무를 대표로 바꾼 뒤 맞는 값을 알려 주세요."
                )
            self.r.entries[k].turns.append(
                Turn(message="업무 분석", action="PARTIAL", reply=reply)
            )
            return
        if x.memo_units:
            x.evidence_sources = evidence_policy.sync_sources(before, x, "memo")
        x.revision += 1
        for key in used:
            self.render(key, x)
        if self._is_card(x):
            self.ask_next(k)

    def _assign_import(self, target_slot: str, exp_id: str) -> None:
        if target_slot not in IMPORT_SLOTS:
            raise ValueError("배정할 성과 슬롯을 확인하세요.")
        if (
            not exp_id
            or exp_id not in self.r.import_ids
            or exp_id not in self.r.experiences
        ):
            raise ValueError("분류된 업무를 찾을 수 없습니다.")
        if target_slot != UNUSED_SLOT and target_slot == self._slot_of(exp_id):
            # 묶은 업무를 같은 성과에 다시 배정하면 대표가 됩니다.
            lead = self.r.entries[target_slot].source
            if lead == exp_id:
                return
            if lead not in self.r.import_ids:
                raise ValueError("대화로 적은 업무가 대표인 성과에서는 대표를 바꿀 수 없습니다.")
            others = [x.id for x in self.works(target_slot) if x.id != exp_id]
            self._regroup(target_slot, [exp_id, *others])
            return
        self._detach(exp_id)
        if target_slot != UNUSED_SLOT:
            self._bind_performance(target_slot, self.r.experiences[exp_id])

    def _group_import(self, slot: str, exp_id: str) -> None:
        """업무를 성과의 대표 업무와 같은 목표로 묶습니다(#242)."""
        if exp_id not in self.r.import_ids or exp_id not in self.r.experiences:
            raise ValueError("분류된 업무를 찾을 수 없습니다.")
        works = self.works(slot)
        if not works:
            return self._assign_import(slot, exp_id)
        if exp_id in [x.id for x in works]:
            return
        x = self.r.experiences[exp_id]
        if any(w.memo_units for w in (*works, x)):
            raise ValueError(GOAL_WORK_MESSAGE)
        if len(works) >= WORKS_MAX:
            raise ValueError(f"한 성과에는 업무를 {WORKS_MAX}건까지 묶을 수 있습니다.")
        if x.conflict or not has_performance_evidence(x):
            raise ValueError(
                "내용이 부족하거나 수치가 맞지 않는 업무는 묶을 수 없습니다. 성과에 따로 배정해 먼저 채워 주세요."
            )
        goals = {(w.goal_name, w.off_goal) for w in (*works, x)} - {("", False)}
        if len(goals) > 1:
            raise ValueError(
                "연결 목표가 다른 업무는 한 성과에 묶을 수 없습니다. 목표를 먼저 맞춰 주세요."
            )
        self._detach(exp_id)
        self._regroup(slot, [*(w.id for w in works), exp_id])
        if goals:
            self._share_goal(slot, *goals.pop())

    def _merge_imports(self, k: str, keep_id: str, absorb_id: str) -> None:
        if k not in self.r.slots:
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
        if target.memo_units or other.memo_units:
            raise ValueError(GOAL_WORK_MESSAGE)
        joined = self._slot_of(keep_id) or self._slot_of(absorb_id)
        in_group = joined is not None and len(self.works(joined)) > 1
        goals = {(x.goal_name, x.off_goal) for x in (target, other)} - {("", False)}
        if in_group and len(goals) > 1:
            raise ValueError(
                "묶은 업무와 연결 목표가 다른 업무는 합칠 수 없습니다. 목표를 먼저 맞춰 주세요."
            )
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
            target.direction = other.direction
        # 목표가 서로 다르면 한쪽 목표의 성과로 번지지 않게 비우고 다시 고르게 합니다(#242).
        names = {target.goal_name, other.goal_name} - {""}
        any_off_goal = target.off_goal or other.off_goal
        target.off_goal = target.off_goal and other.off_goal
        target.goal_name = names.pop() if len(names) == 1 and not any_off_goal else ""
        target.empty_response = (
            target.empty_response or other.empty_response
        ) and not bool(target.response)
        target.said = [*target.said, *other.said]
        target.unread = [*target.unread, *other.unread]
        target.duties = target.duties | other.duties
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

        keep_slot, absorb_slot = self._slot_of(keep_id), self._slot_of(absorb_id)
        # 이 카드가 어느 성과에도 없으면 합쳐지는 업무의 자리를 이어받습니다.
        inherited = [
            keep_id if x.id == absorb_id else x.id
            for x in (self.works(absorb_slot) if absorb_slot and not keep_slot else [])
        ]
        if len(inherited) < 2:
            self._detach(absorb_id)
        for key in C:
            if self.r.entries[key].source in (keep_id, absorb_id):
                self.r.entries[key].source = keep_id
                self.invalidate(key)
                self.render(key, target)
        self.r.import_ids = [i for i in self.r.import_ids if i != absorb_id]
        self.r.experiences.pop(absorb_id, None)
        target_slot = keep_slot or absorb_slot
        if target_slot is not None:
            if len(inherited) > 1:
                self._regroup(target_slot, inherited)
            elif keep_slot is None:
                self._bind_performance(target_slot, target)
            else:
                self.invalidate(target_slot)
                self.render(target_slot, target)
            if len(self.works(target_slot)) > 1:
                self._share_goal(target_slot, *(goals.pop() if goals else ("", False)))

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
        x = self.r.experiences.get(self.r.entries[k].source) if k in self.r.slots else None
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
        if (x.goal_name, x.off_goal) != (name, off_goal):
            self._share_goal(k, name, off_goal)

    def _share_goal(self, slot: str, name: str, off_goal: bool) -> None:
        """한 성과에 묶은 업무는 연결 목표가 같습니다."""
        for x in self.works(slot):
            if (x.goal_name, x.off_goal) == (name, off_goal):
                continue
            x.goal_name, x.off_goal = name, off_goal
            if x.memo_units:
                x.title = name or (x.analysis.title if x.analysis else "")
                e = cast(Performance, self.r.entries[slot])
                if e.title:
                    e.title = x.title or "업무 수행 내역"
            self._recheck(x)
            if off_goal:
                self._drop_goal_claims(x)

    def _drop_goal_claims(self, x: Experience) -> None:
        """이미 만든 초안에서 목표 달성 표현을 뺍니다. 직접 고친 문안은 두고 확정할 때 알립니다."""
        added = f" {formal(polite_sentence(x.contribution))}" if x.contribution else ""
        for key in self._used_by(x):
            e = self.r.entries[key]
            if not e.body:
                continue
            if key in self.r.slots and (len(self.works(key)) > 1 or x.memo_units):
                # 묶은 초안은 업무별로, 목표 단위 초안은 원문별로 다시 만듭니다. 직접 고친 문안은 그대로 둡니다.
                body, proposal = e.body, e.proposal
                # 앱이 만든 초안과 다르면 적용한 AI 수정입니다(#289).
                revised = x.memo_units and body != self._performance_draft(
                    x.model_copy(update={"off_goal": False})
                ).body
                self.render(key, x)
                if e.edited:
                    e.proposal = proposal
                elif revised and e.body:
                    e.body = safety.without_goal_claims(body, user_text(x), e.body)
                if x.memo_units and e.body:
                    # 적용하지 않은 제안도 남깁니다. 본문과 같아지면 제안이 아닙니다(#289).
                    proposal = safety.without_goal_claims(proposal, user_text(x), "")
                    e.proposal = proposal if proposal != e.body else ""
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
            self.ai.validate(text, text, **self.checks())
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
        for key in self._used_by(x):
            self.invalidate(key)

    def _work_drafts(self, k: str) -> list[tuple[str, Experience, Draft]]:
        """묶은 업무를 (제목, 업무, 초안)으로 돌려줍니다. 근거가 없거나 수치가 어긋난 업무는 뺍니다."""
        drafts: list[tuple[str, Experience, Draft]] = []
        lead = self.r.entries[k].source
        for x in self.works(k):
            if not has_performance_evidence(x) or (x.conflict and x.id != lead):
                continue
            d = self._performance_draft(x)
            used = {heading for heading, _, _ in drafts}
            heading, count = d.title, 1
            while heading in used:
                count += 1
                heading = f"{d.title} ({count})"
            drafts.append((heading, x, d))
        return drafts

    def _sections(self, k: str, text: str) -> list[tuple[str, Experience, str]] | None:
        """묶은 초안을 업무별로 나눕니다. 묶지 않았거나 제목 줄이 다르면 None입니다."""
        if len(self.works(k)) < 2:
            return None
        works = [(heading, x) for heading, x, _ in self._work_drafts(k)]
        # 본문에도 빈 줄이 있을 수 있어 제목 줄을 차례로 찾아 나눕니다.
        bodies: list[list[str]] = []
        for line in text.strip().splitlines():
            if len(bodies) < len(works) and line.strip() == works[len(bodies)][0]:
                bodies.append([])
            elif bodies:
                bodies[-1].append(line)
            else:
                return None
        parts = ["\n".join(lines).strip() for lines in bodies]
        if len(parts) < len(works) or not all(parts):
            return None
        return [(*work, part) for work, part in zip(works, parts, strict=True)]

    def _check_performance(self, k: str, text: str) -> None:
        """성과 문안을 근거와 대조합니다. 묶은 초안은 업무마다 그 업무의 근거만 씁니다."""
        works = self.works(k)
        if len(works) == 1:
            return self._check_work(works[0], text)
        sections = self._sections(k, text)
        if sections is None:
            raise ValueError(SECTION_MESSAGE)
        for _, x, body in sections:
            self._check_work(x, body)

    def _check_work(self, x: Experience, text: str) -> None:
        self._validate(
            x,
            text,
            self._basis(x, confirm_facts(x, downward=self.downward)),
            shortfall=shortfall_policy.required_values(x),
            off_goal=x.off_goal,
            **self.checks(),
        )

    def _revised(
        self,
        x: Experience | None,
        revise: Callable[[], Any],
        basis: str,
        check: Callable[[str], None],
    ) -> Draft:
        def checked(revision: Draft) -> None:
            check(formal(revision.body))
            if revision.reason:
                reason = safety.edit_reason(revision.reason)
                self._validate(x, reason, basis, **self.checks())

        return self._ask(lambda: Draft.model_validate(revise()), checked)

    def _revise_beside_goals(
        self, k: str, x: Experience | None, request: str, basis: str, check: Callable[[str], None]
    ) -> Draft | None:
        """목표가 든 문장은 AI에 보내지 않고 고친 글의 제자리에 되돌립니다(#306). 보낼 문장이 없으면 None입니다."""
        body = self.r.entries[k].body
        works = [x] if x else self._overall_works()
        app = shortfall_policy.goal_actual_sentence(x) if x else self._goal_results()
        draft, held = goal_items.take_goal_talk(body, app)
        if not draft:
            return None
        source = "\n".join((draft, *map(written_text, works)))
        if x:
            facts = goal_items.facts(x) or written_text(x)
        else:
            facts = "\n".join(self._confirmed_texts().values())
        # 실적이 바뀌기 전에 넣은 앱 문장은 되돌리지 않고 지금 앱 문장으로 바꿉니다.
        stale = [pair for pair in held if x and goal_items.is_card_result(pair[1])]
        held = [pair for pair in held if pair not in stale]
        had_app = bool(app) and (app in body or bool(stale))

        def revise() -> Draft:
            revision = Draft.model_validate(
                self.ai.revise_draft(draft, facts, request, **self.stage_kw(), goals=True)
            )
            text, reason = formal(revision.body), revision.reason
            if self.ai.uses_user_text:
                text = goal_items.without_goal_talk(text, source, works)
                reason = goal_items.without_goal_talk(reason, source, works)
            if not text:
                return Draft(body=body)
            text = goal_items.put_back(text, held)
            return Draft(body=f"{app} {text}" if had_app else text, reason=reason)

        revision = self._revised(x, revise, basis, check)
        if held:
            revision.reason = " ".join(filter(None, (revision.reason, GOAL_TALK_KEPT)))
        return revision

    def _revise_group(self, k: str, body: str, request: str) -> tuple[str, str]:
        """묶은 초안은 업무마다 따로 AI에 보내 서로의 내용이 섞이지 않게 합니다."""
        sections = self._sections(k, body)
        if sections is None:
            raise ValueError(SECTION_MESSAGE)
        parts, reasons = [], []
        for heading, x, text in sections:
            facts = confirm_facts(x, downward=self.downward)
            revision = self._revised(
                x,
                partial(self.ai.revise_draft, text, facts, request, **self.stage_kw()),
                self._basis(x, facts),
                partial(self._check_work, x),
            )
            if revision.reason:
                reasons.append(revision.reason)
            revised = " ".join(formal(revision.body).split())
            parts.append(f"{heading}\n{revised}")
        return "\n\n".join(parts), " ".join(dict.fromkeys(reasons))

    def _overall_works(self) -> list[Experience]:
        """종합평가의 근거가 된 업무입니다."""
        keys = cast(Overall, self.r.entries[O]).sources
        return list({x.id: x for key in keys for x in self.works(key)}.values())

    def _goal_results(self) -> str:
        """종합의 맨 앞에 두는 앱 문장입니다. 종합에 쓴 성과만 셉니다(#306)."""
        keys = [k for k in cast(Overall, self.r.entries[O]).sources if k in self.r.slots]
        works = [x for k in keys for x in self.works(k)]
        return goal_items.overall_results(works, sum(bool(goal.target) for goal in self.r.goals))

    def _confirmed_texts(self) -> dict[str, str]:
        """종합의 근거로 AI에 보낼 업무별 확정한 글입니다. 목표 카드의 앱 문장은 뺍니다(#306)."""
        items: dict[str, str] = {}
        for key in cast(Overall, self.r.entries[O]).sources:
            entry = self.r.entries[key]
            x = self.r.experiences[entry.source]
            if key in C and x.id in items:
                body = self._beside_result(x, entry.body)
                if x.analysis and body:
                    items[x.id] += f"\n{key} · {body}"
            else:
                texts = self._overall_items(key)
                items |= {i: self._beside_result(x, text) for i, text in texts.items()}
        return {i: text for i, text in items.items() if text.strip() or not self.r.uses_goals}

    def _beside_result(self, x: Experience, text: str) -> str:
        """목표 카드면 지금과 앞서 넣은 앱 문장을 뺀, AI에 보낼 글입니다(#306)."""
        if not x.goal_id:
            return text
        return goal_items.with_card_result(text, "")

    def _team_sources(self, k: str) -> list[tuple[str, str, str]]:
        """종합평가에 팀이 한 일이 빠졌는지 볼 (팀 행동, 결과, 주요 실적)입니다."""
        entry = cast(Performance, self.r.entries[k])
        if len(self.works(k)) > 1:
            return [(x.team_action, x.result, d.achievement) for _, x, d in self._work_drafts(k)]
        x = self.r.experiences[entry.source]
        if not x.memo_units:
            return [(x.team_action, x.result, entry.achievement)]
        # 목표 단위의 주요 실적은 원문마다 한 줄입니다(#289).
        return [
            (closed(i.team_action), i.result, line)
            for i in goal_items.used(x)
            for line in entry.achievement.splitlines()
            if formal(closed(i.team_action)) in line
        ]

    def _overall_items(self, k: str) -> dict[str, str]:
        """종합평가에 넘길 근거를 업무별로 나눕니다."""
        entry = self.r.entries[k]
        sections = self._sections(k, entry.body)
        if not sections:
            return {entry.source: evidence(entry)}
        drafts = {x.id: d for _, x, d in self._work_drafts(k)}
        return {
            # 제목을 문장으로 끊어야 수치 대조가 제목을 항목 이름으로 읽지 않습니다.
            x.id: f"{heading} 업무입니다. "
            + evidence(Performance(achievement=drafts[x.id].achievement, body=body))
            for heading, x, body in sections
        }

    def invalidate(self, k):
        e = self.r.entries[k]
        if e.status == "CONFIRMED":
            # NEEDS_REVIEW인 종합은 다시 만들어야 합니다. 종합의 글만 고쳤으면 근거는 그대로라 다시 확정하면 됩니다.
            e.status = "EDITING" if k == O else "NEEDS_REVIEW"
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
            return self._analyze_import(k, source)
        if op == "group":
            return self._group_import(k, source)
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
        if e.status == "SKIPPED" and op in WRITING_OPS:
            e.status = "EDITING"
        if op == "keep":
            if e.status == "NEEDS_REVIEW":
                raise ValueError("정정된 근거를 반영하거나 문안을 직접 편집하세요.")
            e.proposal = ""
            return
        if op == "grade":
            e.grade = t or None
            return
        if op == "overall":
            keys = self.confirmed(self.r.slots + C)
            if not self.confirmed(self.r.slots) or not self.confirmed(C):
                raise ValueError("성과와 역량을 각각 하나 이상 확인하세요.")
            # 막히면 run이 바뀐 내용을 모두 버립니다.
            e.sources = keys
            items = self._confirmed_texts()
            facts = "\n".join(items.values())
            overall_checks = {
                **self.checks(),
                "off_goal": any(
                    r.experiences[r.entries[key].source].off_goal for key in keys
                ),
            }

            def summarized() -> str:
                options: dict[str, Any] = self.stage_kw()
                if r.uses_goals:
                    options["goals"] = True
                texts = list(items.values())
                body = Draft.model_validate(self.ai.generate_overall(texts, **options)).body
                if r.uses_goals and self.ai.uses_user_text:
                    # 역량 문안은 앞에 역량 이름을 붙여 보내므로 문안을 따로 더합니다.
                    source = "\n".join((facts, *(r.entries[key].body for key in keys if key in C)))
                    return goal_items.without_goal_talk(body, source, self._overall_works())
                return body

            def check_summary(body: str) -> None:
                # Mock은 지금처럼 팀 문장까지 더한 뒤 한 번만 봅니다.
                if self.ai.uses_user_text:
                    self._validate(None, body, facts, **overall_checks)

            body = unique_sentences(self._ask(summarized, check_summary)) if items else ""
            for key in self.confirmed(self.r.slots):
                for team_action, result, achievement in self._team_sources(key):
                    # 실적은 정중체로 바꿔 두므로 팀 문장도 같은 문체로 비교합니다.
                    team = formal(team_action)
                    if (
                        team
                        and team in achievement
                        and not contains_result(body, team)
                        and not any(
                            actor in body
                            for actor in ("팀이", "팀에서", "팀은", "팀의")
                        )
                    ):
                        missing = team
                        if result and not contains_result(body, result):
                            missing = achievement
                        body = missing + " " + body
            self._validate(None, body, facts, **overall_checks)
            body = " ".join(filter(None, (self._goal_results(), body)))
            if not body:
                raise ValueError(EMPTY_OVERALL)
            e.status = "EDITING"
            e.quality = "PARTIAL" if self.overall_scope()["partial"] else "SUFFICIENT"
            return self.offer(e, formal(body))
        if op in ("confirm", "accept", "edit", "apply", "revise"):
            if k == O and e.status == "NEEDS_REVIEW":
                raise ValueError("종합을 다시 생성하세요.")
            if k != O and x is None:
                raise ValueError("근거를 먼저 추가하세요.")
            app = "" if x else self._goal_results()
            facts = (
                confirm_facts(x, downward=self.downward)
                if x
                else " ".join((*(evidence(r.entries[i]) for i in e.sources), app))
            )
            if x and self._is_card(x):
                # 분석하지 못한 카드도 적은 줄을 근거로 직접 쓸 수 있습니다(#306).
                facts = facts or written_text(x)
            basis = self._basis(x, facts) if x else facts
            checks = {**self.checks(), "off_goal": bool(x and x.off_goal)}

            works = self.works(k) if x else self._overall_works()
            written = "\n".join((*map(written_text, works), "" if x else facts))

            def check(text):
                if k in self.r.slots:
                    self._check_performance(k, text)
                else:
                    self._validate(x, text, basis, **checks)

            def check_accepted(text):
                """사용자가 받아들일 글입니다. 이미 있던 글의 수는 직접 고칠 때만 다시 봅니다."""
                known = written if op == "edit" else f"{written}\n{e.body}"
                goal_items.check_goal_talk(text, works, known)
                check(text)

            if op in ("confirm", "accept"):
                if k in self.r.slots and self._is_card(x) and not (x.analysis or e.edited):
                    raise ValueError("분석이 끝난 뒤 확정하세요.")
                if e.quality == "EMPTY":
                    raise ValueError("근거를 먼저 추가하세요.")
                if any(w.conflict for w in self.works(k)[1:]):
                    raise ValueError(
                        "함께 묶은 업무에 서로 맞지 않는 수치가 있습니다. 그 업무를 대표로 바꿔 맞는 값을 알려 주세요."
                    )
                completion.check(e, x, op == "accept")
                check_accepted(e.body)
                if e.status != "CONFIRMED":
                    self.invalidate(k)
                e.status = "CONFIRMED"
                return
            if op == "revise":
                before = [e.body, e.proposal]
                if len(self.works(k)) > 1:
                    t, reason = self._revise_group(k, e.body, t)
                    # 묶은 초안은 업무 안의 줄바꿈을 공백으로 바꿔 돌려주므로 공백 차이는 보지 않습니다.
                    same = t.split() in [text.split() for text in before]
                else:
                    beside_goals = x.goal_id if x else r.uses_goals
                    if beside_goals:
                        revision = self._revise_beside_goals(k, x, t, basis, check)
                        if not revision:
                            self.notice = NOTHING_TO_REVISE
                            return "REVISE"
                    else:
                        if x and x.memo_units:
                            facts = goal_items.facts(x) or facts
                        revise = partial(self.ai.revise_draft, e.body, facts, t, **self.stage_kw())
                        revision = self._revised(x, revise, basis, check)
                    t, reason = formal(revision.body), revision.reason
                    same = t in before
                if same:
                    self.notice = SAME_DRAFT_KEPT if e.proposal else SAME_DRAFT
                else:
                    e.proposal, e.feedback.suggestion = t, reason
                return "REVISE"
            if op == "apply":
                t = e.proposal
            if op == "edit" and x and x.goal_id:
                # 화면에 있던 옛 앱 문장을 그대로 두고 고친 글은 막지 않습니다.
                t = goal_cards.settled(x, t, e.body)
            if not t or not facts:
                raise ValueError("먼저 근거를 작성하세요.")
            check_accepted(t)
            if op == "edit" and (
                told := goal_items.goal_talk_notice(t, e.body, works, written, app)
            ):
                self.notice = told
            self.invalidate(k)
            e.body = t
            if e.quality == "EMPTY" and self._is_card(x):
                e.quality = "PARTIAL"
            e.edited = op == "edit"
            e.proposal = ""
            return
        if k == O:
            raise ValueError("성과나 역량에서 근거를 수정하세요.")
        if op == "link":
            if k not in C or source not in self.confirmed(self.r.slots):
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
            if self.ai.uses_user_text:
                x.said = [*x.said, t]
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
            op = chat_intent(e, t)
            if op == "revise":
                return self.change(k, "revise", t, "")
        if op == "chat":
            if (
                e.turns
                and e.turns[-1].message == t
                and not x.unread
                # 충돌을 물은 뒤에는 같은 말도 답입니다.
                and not (x.conflict and self.ai.uses_user_text)
            ):
                return e.turns[-1].action
            if self.ai.uses_user_text:
                # 앞서 반영하지 못한 답도 함께 보냅니다.
                heard = "\n".join(dict.fromkeys([*x.unread, t]))
                known = x.model_copy(
                    update={"said": [*x.said, *x.unread], "unread": []}
                )

                def extract() -> Experience:
                    answer = self.ai.extract_evidence(
                        known.model_copy(deep=True), heard, **self.stage_kw()
                    )
                    if not (known.conflict or answer.conflict) and changed_without_correction(
                        known, answer, heard
                    ):
                        # AI가 충돌로 보지 않아도 어느 수치가 맞는지 먼저 묻습니다.
                        return known.model_copy(deep=True, update={"conflict": True})
                    return answer

                def check_answer(answer: Experience) -> None:
                    if answer.conflict:
                        # 어느 수치가 맞는지 모르므로 수치를 적은 문장은 근거에 더하지 않습니다.
                        said = before.said
                        unread = list(
                            dict.fromkeys(filter(None, [*before.unread, unnumbered(t)]))
                        )
                    else:
                        said = said_after(before, answer, t, downward=self.downward)
                        unread = []
                    self._check_analysis(before, answer, said, unread, heard)

                x = self._ask_case(extract, check_answer)
            else:
                x = Experience.model_validate(
                    self.ai.extract_evidence(x, t, **self.stage_kw())
                )
                if self._is_card(x) and x.analysis:
                    goal_items.fill_actual(before, x, t)
            if (
                isinstance(self.ai, MockAIClient)
                and r.user.role == "직책자"
                and not self.downward
                and not x.action
            ):
                x.action = explicit_lead_action(t)
            if not self.ai.uses_user_text:
                previous = experience_facts(before)
                evidence_input = "\n".join(filter(None, (self._basis(before, previous), t)))
                if before.duties and x.task == before.task:
                    # 바꾸지 않은 업무의 수치는 '6건으로 정정합니다'가 가리킬 후보가 아닙니다(#268).
                    previous = experience_facts(before.model_copy(update={"task": ""}))
                self._check_facts(x, evidence_input, previous=previous, correction=t)
            if (
                before.analysis
                and x.model_dump(exclude={"analysis"})
                == before.model_dump(exclude={"analysis"})
                and x.analysis
                and active_reasons(before.analysis) == active_reasons(x.analysis)
                # 새 문장이 답을 담았거나 앞의 문장에 빠진 것이 더 많으면 새 문장을 씁니다(#289).
                and not goal_items.adds_answer(before, x, " ".join([*before.unread, t]))
                and self._gaps(before.model_copy(update={"said": x.said, "unread": x.unread}))
                <= self._gaps(x)
            ):
                x.analysis, x.items = before.analysis, before.items
            if x.id != before.id:
                raise ValueError("사례 오류")
            r.experiences[x.id] = x
        changed = x != before.model_copy(
            update={"said": x.said, "unread": x.unread}
        )
        if changed:
            if op == "chat":
                x.evidence_sources = evidence_policy.sync_sources(before, x, "answer")
            x.revision += 1
            for key, item in r.entries.items():
                if key in self._used_by(x):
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
        reply = DRAFT_REPLY
        # 목표 단위에서 이번에 비운 칸은 정정했다는 안내보다 먼저 다시 묻습니다(#289).
        emptied = x.memo_units and {
            "원인": before.cause, "대응": before.response, "계획": before.plan
        }.get(gap or "")  # fmt: skip
        revised_shortfall = any(
            getattr(before, field) and getattr(before, field) != getattr(x, field)
            for field in (
                "goal",
                "actual",
                "unit",
                "direction",
                "cause",
                "response",
                "plan",
                "empty_response",
            )
        )
        if x.conflict:
            action, reply = "PARTIAL", CONFLICT_REPLY
        elif op == "feedback":
            # 묶은 초안은 대표 업무의 문안만 봅니다.
            sections = self._sections(k, e.body)
            body = self._beside_result(x, sections[0][2] if sections else e.body)

            def reviewed() -> Feedback:
                feedback = self.ai.review_feedback(x, body, k, **self.stage_kw())
                if x.goal_id and self.ai.uses_user_text:
                    said = goal_items.without_goal_talk(feedback.suggestion, written_text(x), [x])
                    feedback.suggestion = said or DRAFT_REPLY
                return feedback

            e.feedback = self._ask(reviewed, lambda feedback: self._check_feedback(feedback, x))
            action, reply = "FEEDBACK", e.feedback.suggestion
        elif (
            changed
            and gap not in C
            and not emptied
            # 카드에서는 정정했다는 안내보다 다음 질문이 먼저입니다(#306).
            and not x.goal_id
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
                k in self.r.slots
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
                reply = self.gap_question(x, gap, t, e.turns)
        elif (
            not gap
            and op == "chat"
            and k in self.r.slots
            and self.asks_contribution
            and not x.contribution
            and "기여" not in x.asked
            and len(x.asked) < evidence_policy.CONTRIBUTION_LIMIT
        ):
            x.asked = [*x.asked, "기여"]
            action = "ASK"
            reply = self.gap_question(x, "기여", t, e.turns)
        elif gap:
            reply = "추가 작성하거나 현재 근거를 검토하세요."
        # 충돌 안내의 예시 수치(#263)와 카드의 질문에 넣은 목표값(#306)은 앱이 만든 문구라 대조하지 않습니다.
        if reply != CONFLICT_REPLY and not (x.goal_id and action == "ASK"):
            self._validate(
                x, reply, self._basis(x, experience_facts(x)), **self.checks()
            )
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
                gap=x.asked[-1] if action == "ASK" else "",
            )
        )
        return action

    def gap_question(self, x: Experience, gap: str, latest: str, turns: list[Turn]) -> str:
        """빠진 항목 하나를 묻는 문장입니다. 목표 카드의 이유와 계획은 목표와 실적을 짚어 묻습니다(#306)."""
        user = self.r.user
        pointed = goal_cards.question(x, gap, downward=self.downward) if x.goal_id else ""
        return pointed or role_question(
            user.role, gap, latest, turns, stage=user.evaluation_type
        )

    def ask_next(self, k: str) -> None:
        """목표 카드가 지금 물을 것 하나를 마지막 대화로 남깁니다(#306).

        답하지 않은 질문은 판정이 바뀌면 거두거나 고쳐 쓰고, 거둔 질문은 세 번 한도에 세지 않습니다."""
        e = self.r.entries[k]
        x = self.r.experiences[e.source]
        # 반영하지 못한 답 앞의 질문은 화면에 그대로 있습니다.
        turn = next((t for t in reversed(e.turns) if not t.reply.startswith(KEPT_REPLY)), None)
        if turn and turn.action != "ASK":
            turn = None
        if turn:
            x.asked = [item for item in x.asked if item != turn.gap]
        gap = None
        if x.analysis and not x.conflict:
            gap = questions.missing(x, None, self.ai.recommend_competencies(x))
            if not gap and turn and turn.gap == "기여" and not x.contribution:
                gap = "기여"
        if gap and gap not in x.asked and len(x.asked) < evidence_policy.MAX_QUESTIONS:
            x.asked = [*x.asked, gap]
            if not turn:
                turn = Turn(message="업무 분석", action="ASK", reply="")
                e.turns.append(turn)
            turn.gap = gap
            turn.reply = self.gap_question(x, gap, x.source_quote, e.turns)
        elif turn:
            turn.action, turn.gap, turn.reply = "DRAFT", "", DRAFT_REPLY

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
        if k in self.r.slots:
            # 묶은 업무가 바뀌어도 질문과 피드백은 대표 업무를 기준으로 합니다.
            x = self.r.experiences[e.source]
        rec = self.ai.recommend_competencies(x)
        gap = questions.missing(x, k if k in C else None, rec)
        e.feedback = self.ai.generate_feedback(x, gap, **self.stage_kw())
        self._check_feedback(e.feedback, x)
        e.quality = "PARTIAL" if gap else "SUFFICIENT"
        has_evidence = has_performance_evidence(x) if k in self.r.slots else bool(x.action)
        if not has_evidence or (k in C and k not in rec) or self.needs_question(k, x):
            if x.goal_id and isinstance(e, Performance):
                # 근거가 없어진 실적 문장이 카드에 남지 않게 합니다(#306).
                e.achievement = ""
            if e.edited:
                e.quality = "PARTIAL" if k in self.r.slots and self._is_card(x) else "EMPTY"
                e.proposal = ""
                return
            e.quality = "EMPTY"
            e.body = e.proposal = ""
            return
        if k in C:
            return self.offer(e, self.competency_draft(k, x).body)
        works = self.works(k)
        if len(works) == 1:
            d = self._performance_draft(x)
            e.title, e.achievement = d.title, d.achievement
            return self.offer(e, d.body)
        drafts = self._work_drafts(k)
        if len(drafts) < len(works) or any(
            questions.missing(w, None, self.ai.recommend_competencies(w))
            for w in works
        ):
            e.quality = "PARTIAL"
        e.title = f"{drafts[0][2].title} 외 {len(works) - 1}건"
        # 실적이 없는 업무는 제목만 있는 줄이 남지 않게 뺍니다(#279).
        e.achievement = "\n".join(
            f"{h}: {d.achievement}" for h, _, d in drafts if d.achievement
        )
        self.offer(e, "\n\n".join(f"{h}\n{d.body}" for h, _, d in drafts))

    def competency_draft(self, k: str, x: Experience) -> Draft:
        d = Draft.model_validate(self.ai.generate_competency(x, k, **self.stage_kw()))
        return self._checked_draft(x, d)

    def _performance_draft(self, x: Experience) -> Draft:
        """업무 하나로 만든 성과 초안입니다."""
        d = Draft.model_validate(self.ai.generate_performance(x, **self.stage_kw()))
        d.title = x.title or d.title
        return self._checked_draft(x, d, performance=True)

    def _checked_draft(self, x: Experience, d: Draft, *, performance=False) -> Draft:
        if x.off_goal:
            d = self._without_goal_claims(x, d)
        contribution = goal_items.without_claims(x, x.contribution)
        if performance and contribution:
            added = unique_sentences(polite_sentence(contribution), exclude=d.body)
            d.body = f"{d.body} {added}".strip()
        facts = self._basis(x, experience_facts(x))
        checks = {**self.checks(), "off_goal": x.off_goal}
        # 목표 이름은 사용자가 적은 말이라 제목으로 쓸 때만 근거와 대조하지 않습니다(#289).
        if not ((x.memo_units or x.goal_id) and d.title == x.goal_name):
            self._validate(x, d.title, facts, **checks)
        shortfall = shortfall_policy.required_values(x) if performance else None
        self._validate(x, d.body, facts, shortfall=shortfall, **checks)
        # 목표 단위의 주요 실적에는 다른 원문의 문장도 있어 본문처럼 과장 표현을 봅니다(#289).
        self._validate(
            x, d.achievement, facts, shortfall=shortfall if x.memo_units else None, **checks
        )
        return Draft(
            title=d.title, achievement=formal(d.achievement), body=formal(d.body)
        )

    def offer(self, e, body):
        if e.edited and e.body != body:
            e.proposal = body
        else:
            e.body, e.proposal = body, ""
