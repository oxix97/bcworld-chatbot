"""시험용 가상 사례입니다. 승인 기록은 시험 안에서만 붙입니다(#235)."""

import json
from pathlib import Path

from review_chatbot.rag.cases import fingerprint


def row(
    id="PS-SELF-M-01",
    content="가상 공방의 접수 기록을 다시 살폈습니다.",
    *,
    role="팀원",
    stage="셀프 평가",
    competency="문제해결능력",
    status="승인",
) -> dict:
    review = {"status": status}
    if status != "미승인":
        review |= {"reviewer": "사용자", "date": "2026-12-24"}
    if status == "승인":
        review["sha256"] = fingerprint(id, role, stage, competency, content)
    return {
        "id": id,
        "role": role,
        "stage": stage,
        "competency": competency,
        "content": content,
        "review": review,
    }


def write(path: Path, *rows: dict) -> Path:
    lines = [json.dumps(r, ensure_ascii=False) + "\n" for r in rows]
    path.write_text("".join(lines), encoding="utf-8")
    return path
