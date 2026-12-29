from typing import Literal

Action = Literal[
    "ASK", "DRAFT", "PARTIAL", "REVISE", "FEEDBACK", "MASK", "REDIRECT", "IMPORT"
]
Quality = Literal["EMPTY", "PARTIAL", "SUFFICIENT"]
Status = Literal["EDITING", "CONFIRMED", "NEEDS_REVIEW"]
# 목표의 방향입니다. 이하·미만은 낮을수록 좋은 목표입니다(#305).
Direction = Literal["이상", "초과", "이하", "미만"]
Outcome = Literal["이룸", "미달", ""]
EvidenceSource = Literal["memo", "answer"]
