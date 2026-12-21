"""Contextual questions are not evidence or evaluation criteria."""

import re

from ..ai.prompts import DOWNWARD_QUESTIONS, QUESTIONS
from ..domain.models import DOWNWARD_STAGES, SELF_STAGE

_TOPICS = (
    (
        r"코칭|멘토링|일대일|1\s*[:대]\s*1",
        "코칭에서 다룰 과제나 합의한 목표는 무엇이었나요?",
        "코칭에서 본인이 직접 어떤 피드백이나 연습 방법을 제안했나요?",
        "코칭 이후 실제 업무나 행동에서 확인한 변화는 무엇인가요?",
    ),
    (
        r"리스크|위험|인력|팀원\s*배치|인원|일정\s*지연|병목|부재",
        "담당한 인력 문제나 일정 리스크는 무엇이었나요?",
        "리스크 대응으로 본인이 직접 어떤 배치나 대응 순서를 결정했나요?",
        "리스크 대응 뒤 실제 일정이나 업무 진행에서 확인된 변화는 무엇인가요?",
    ),
    (
        r"다른\s*팀|타\s*부서|부서\s*간|팀\s*간|협업|유관\s*부서|이해관계자",
        "부서 간 협업에서 조율해야 했던 의제나 역할은 무엇이었나요?",
        "협업 과정에서 본인이 직접 무엇을 합의하거나 어떤 의사결정을 조율했나요?",
        "협업 이후 실제로 합의된 사항이나 업무 인계에서 확인한 변화는 무엇인가요?",
    ),
    (
        r"프로세스|문서|매뉴얼|절차|표준화|체크리스트|가이드|인계",
        "기존 절차나 문서에서 해결할 필요가 있었던 문제는 무엇이었나요?",
        "본인이 직접 정비한 절차나 문서의 구체적인 항목은 무엇이었나요?",
        "새 절차나 문서를 실제로 적용한 뒤 확인한 변화는 무엇인가요?",
    ),
    (
        r"리딩|리더십|우선순위|팀\s*목표|팀\s*운영|업무\s*배분|팀\s*방향",
        "팀 운영에서 직접 맡은 우선순위 결정이나 목표는 무엇이었나요?",
        "팀 리딩에서 본인이 직접 어떤 우선순위를 정하고 실행을 조율했나요?",
        "우선순위 변경 뒤 팀 결과에서 관찰한 변화는 무엇인가요?",
    ),
)
_STAGES = {"업무": 1, "행동": 2, "결과": 3}
_FALLBACK = {
    "업무": "팀 운영에서 본인이 맡은 책임이나 해결할 과제는 무엇이었나요?",
    "행동": "팀이 한 일과 구분해 본인이 직접 내린 판단이나 조치는 무엇이었나요?",
    "결과": "본인의 조치 뒤 팀 업무에서 실제로 확인한 변화는 무엇인가요?",
}
_SELF_ACTION = re.compile(
    r"(?:제가|저는)\s+([^.!?;\n]*(?:배치|조율|조정|배분|코칭|중재|문서화|위임|공유)"
    r"(?:했(?:습니다|어요)|하였(?:습니다|어요)))\.?"
)


def role_question(role, gap, latest, turns, *, stage=SELF_STAGE):
    if stage in DOWNWARD_STAGES:
        return DOWNWARD_QUESTIONS[gap]
    if role != "직책자" or gap not in _STAGES:
        return QUESTIONS[gap]
    for text in (latest, *(turn.message for turn in reversed(turns))):
        for topic in _TOPICS:
            if re.search(topic[0], text):
                return topic[_STAGES[gap]]
    return _FALLBACK[gap]


def explicit_lead_action(text):
    match = _SELF_ACTION.fullmatch(text.strip())
    if not match or re.search(r"팀이|팀에서|팀원이|동료가", match[1]):
        return ""
    return match[1] + "."
