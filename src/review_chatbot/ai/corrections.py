"""Handle unambiguous corrections without regenerating unrelated evidence."""

import re

from ..domain.models import C
from .schemas import Analysis, CompetencyNote


def correct(previous: Analysis | None, text: str) -> Analysis | None:
    if not previous:
        return None
    counts = set(re.findall(r"\d+건", previous.action + " " + previous.result))
    match = re.fullmatch(
        r"(?:앞서 말씀드린 )?(?:중복\s*(?:전표|입력)|전표\s*중복)(?:\s*건수)?[은는]?\s*"
        r"(?:(\d+건)이 아니라 )?(\d+건)(?:입니다|이에요|으로 (?:정정|수정)(?:해 주세요)?|으로 변경)"
        r"[.]?(?: 확인해 보니 나머지 (\d+)건은 정상 거래였습니다[.]?)?",
        text,
    )
    if match and len(counts) == 1 and "중복" in previous.action + previous.result:
        old = next(iter(counts))
        stated, new, remainder = match.groups()
        if (
            stated
            and stated != old
            or remainder
            and int(old[:-1]) != int(new[:-1]) + int(remainder)
        ):
            raise ValueError("기존 건수와 정정할 건수를 확인하세요.")
        def replace(value):
            return re.sub(r"(?<!\d)" + old, new, value)

        updates = {
            k: replace(v) for k, v in previous.model_dump().items() if isinstance(v, str)
        }
        updates["competencies"] = {
            k: CompetencyNote(reason=replace(n.reason), comment=replace(n.comment))
            for k, n in previous.competencies.items()
        }
        return previous.model_copy(update={**updates, "conflict": False})

    role = re.fullmatch(
        r"(체크리스트|확인표)는 팀이 (?:만들었고|제작했고|작성했고)[ ,]+저는 (반려 사유) (분류|분석)만 맡았(?:어요|습니다)[.]?",
        text,
    )
    if role and "반려" in previous.action + previous.situation:
        action = (
            f"{role[1]} 제작은 팀이 담당했고 저는 {role[2]} {role[3]}만 맡았습니다."
        )
        return previous.model_copy(
            update={
                "action": action,
                "task": role[2] + " " + role[3],
                "conflict": False,
                "title": role[2] + " " + role[3],
                "achievement": f"{role[1]} 제작은 팀이 담당했습니다. {previous.result}".strip(),
                "comment": f"저는 {role[2]}를 {role[3]}했습니다.",
                "competencies": {
                    C[0]: CompetencyNote(
                        reason=role[2] + " " + role[3],
                        comment=f"저는 {role[2]}를 {role[3]}했습니다.",
                    )
                },
                "feedback": "팀과 개인의 역할을 구분했습니다.",
            }
        )
    return None
