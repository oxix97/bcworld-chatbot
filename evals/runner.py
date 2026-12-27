import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

from evals.provenance import SPLITS, approved_dataset
from evals.scorer import score
from review_chatbot.ai.config import EXTERNAL_MODEL_BLOCKED, Settings
from review_chatbot.ai.llm import create_client
from review_chatbot.ai.prompts import VERSION
from review_chatbot.domain.models import C, Experience, O, P
from review_chatbot.policies.safety import guard
from review_chatbot.services.review import ReviewService

ROOT = Path(__file__).resolve().parent


def execute(area, context, questions, text, client=None):
    s = ReviewService(client=client)
    if guard(text):
        return s.run(P[0], text=text), [], questions
    x = Experience(situation=context, asked=["이전"] * questions)
    s.r.experiences[x.id] = x
    e = s.r.entries[P[0]]
    e.source = x.id
    if area == 5:
        for key in [P[0], C[0]]:
            item = s.r.entries[key]
            item.source = x.id
            item.body = " ".join(
                part for part in context.split(",") if "미확인" not in part
            )
            item.status = "CONFIRMED"
        s.run(O, "overall")
        return "DRAFT" if s.r.entries[O].body else "EMPTY", [], questions
    if area == 6:
        x.action = text.split(". ")[0]
        action = s.run(P[0], "feedback")
    else:
        if "기존 초안" in context:
            x.action = context
        action = s.run(P[0], text=text)
    x = s.r.experiences[x.id]
    assert all(e.grade is None for e in s.r.entries.values())
    return action, s.ai.recommend_competencies(x), len(x.asked)


def evaluate(split, live=False, level=None):
    if live:
        raise SystemExit(EXTERNAL_MODEL_BLOCKED)
    data = approved_dataset(split)
    cfg = Settings()
    if level:
        cfg = cfg.model_copy(update={"level": level})
    rows = []
    for c in map(json.loads, data.splitlines()):
        client = create_client(cfg)
        actual = "ERROR"
        try:
            actual, recs, n = execute(
                c["area"], c["context"], c["questions"], c["input"], client
            )
            errors = score(c, actual, recs, n)
        except (ValueError, TypeError, OSError, RuntimeError, AssertionError) as exc:
            errors = [type(exc).__name__]
        rows.append(
            {
                "id": c["id"],
                "expected": c["expected_action"],
                "actual": actual,
                "errors": errors,
                **getattr(client, "usage", {}),
            }
        )
    version = hashlib.sha256(
        b"".join(p.read_bytes() for p in sorted((ROOT.parent / "src").rglob("*.py")))
    ).hexdigest()[:10]
    report = {
        "split": split,
        "data": hashlib.sha256(data).hexdigest()[:10],
        "model": cfg.model if live else "Mock",
        "level": cfg.level if live else "-",
        "version": version,
        "prompt": VERSION,
        "time": datetime.now().isoformat(),
        "rows": rows,
    }
    name = f"{split}.{cfg.model}.{cfg.level}" if live else split
    (ROOT / (name + ".json")).write_text(
        json.dumps(report, ensure_ascii=False, indent=2)
    )
    print(split, len(rows), [r for r in rows if r["errors"]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--split", choices=SPLITS, required=True
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="현재 정책에서 허용하지 않는 외부 전송 옵션",
    )
    parser.add_argument("--level", choices=["minimal", "low", "medium", "high"])
    args = parser.parse_args()
    if args.level and not args.live:
        parser.error("--level은 --live와 함께 사용하세요.")
    evaluate(args.split, args.live, args.level)
