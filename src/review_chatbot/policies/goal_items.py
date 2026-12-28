"""목표 단위 성과의 원문 단위와 세부 실적을 읽습니다(#289).

said의 자리는 [*원문 단위, 기간, *답]입니다. 번호 n의 원문은 늘 said[n-1]입니다."""

from ..ai.schemas import WorkItem
from ..domain.models import Experience


def used(x: Experience) -> list[WorkItem]:
    """있는 번호만, 번호마다 먼저 나온 세부 실적 하나를 번호 순서로 돌려줍니다."""
    first: dict[int, WorkItem] = {}
    for item in x.items:
        if 1 <= item.number <= len(x.memo_units):
            first.setdefault(item.number, item)
    return [first[number] for number in sorted(first)]


def shared_text(x: Experience) -> str:
    """모든 번호가 함께 근거로 쓰는 글입니다: 기간, 사용자의 답, 기여."""
    return "\n".join(filter(None, (*x.said[len(x.memo_units) :], *x.unread, x.contribution)))


def source_of(x: Experience, number: int) -> str:
    """그 번호의 문장과 대조할 글입니다. 다른 번호의 원문은 넣지 않습니다."""
    return "\n".join(filter(None, (x.said[number - 1], shared_text(x))))
