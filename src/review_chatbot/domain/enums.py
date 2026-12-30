from typing import Literal

Action = Literal[
    "ASK", "DRAFT", "PARTIAL", "REVISE", "FEEDBACK", "MASK", "REDIRECT", "IMPORT"
]
Quality = Literal["EMPTY", "PARTIAL", "SUFFICIENT"]
# SKIPPED는 사용자가 적지 않기로 한 항목입니다(#306).
Status = Literal["EDITING", "CONFIRMED", "NEEDS_REVIEW", "SKIPPED"]
# 목표의 방향입니다. 이하·미만은 낮을수록 좋은 목표입니다(#305).
Direction = Literal["이상", "초과", "이하", "미만"]
Outcome = Literal["이룸", "미달", ""]
# 목표값이 뜻하는 것입니다. '비용 20% 절감'의 20%는 줄인 양입니다(#306).
GoalKind = Literal["도달할 값", "줄인 양", "늘린 양"]
EvidenceSource = Literal["memo", "answer"]
