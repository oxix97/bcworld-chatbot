from typing import Literal

Action = Literal["ASK", "DRAFT", "PARTIAL", "REVISE", "FEEDBACK", "MASK", "REDIRECT"]
Quality = Literal["EMPTY", "PARTIAL", "SUFFICIENT"]
Status = Literal["EDITING", "CONFIRMED", "NEEDS_REVIEW"]
EvidenceSource = Literal["memo", "answer"]
