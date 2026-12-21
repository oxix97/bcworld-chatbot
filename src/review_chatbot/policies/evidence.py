from ..domain.enums import EvidenceSource
from ..domain.models import Experience
from . import questions

EVIDENCE_FIELDS: tuple[str, ...] = (
    "situation",
    "task",
    "team_action",
    "action",
    "result",
    "goal",
    "actual",
    "cause",
    "response",
    "plan",
)
MAX_QUESTIONS = 3


def field_sources(x: Experience) -> dict[str, EvidenceSource]:
    return {
        field: x.evidence_sources.get(field, "memo")
        for field in EVIDENCE_FIELDS
        if getattr(x, field, "")
    }


def mark_memo(x: Experience) -> Experience:
    x.evidence_sources = sync_sources(None, x, "memo")
    return x


def sync_sources(
    before: Experience | None,
    after: Experience,
    origin: EvidenceSource,
) -> dict[str, EvidenceSource]:
    sources = field_sources(before) if before else dict(after.evidence_sources)
    for field in EVIDENCE_FIELDS:
        prev = getattr(before, field, "") if before else ""
        curr = getattr(after, field, "")
        if not curr:
            sources.pop(field, None)
        elif curr != prev or field not in sources:
            sources[field] = origin
    return sources


def missing_gaps(x: Experience, skill: str | None, recs: list[str]) -> list[str]:
    first = questions.missing(x, skill, recs)
    shortfall = questions.is_shortfall(x)
    gaps: list[str] = []
    if shortfall:
        if not x.cause:
            gaps.append("원인")
        if not x.response and not x.empty_response:
            gaps.append("대응")
        if not x.plan:
            gaps.append("계획")
        if not skill:
            return gaps
    if not (x.situation or x.action):
        gaps.append("업무")
    if not x.action:
        gaps.append("행동")
    if skill and (skill not in recs or first == skill):
        gaps.append(skill)
    if not shortfall and not x.result:
        gaps.append("결과")
    if first and first not in gaps:
        gaps.insert(0, first)
    return gaps


def remaining_questions(
    x: Experience,
    skill: str | None,
    recs: list[str],
    *,
    active_ask: bool = False,
) -> int:
    if x.conflict:
        return 0
    first = questions.missing(x, skill, recs)
    gaps = missing_gaps(x, skill, recs)
    unasked = [gap for gap in gaps if gap not in x.asked]
    budget = max(0, MAX_QUESTIONS - len(x.asked))
    future = min(len(unasked), budget)
    active = (
        active_ask
        and bool(gaps)
        and (
            (first is not None and first in x.asked)
            or (bool(x.asked) and x.asked[-1] in gaps)
        )
    )
    return (1 + future) if active else future
