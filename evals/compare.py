"""Paired, interleaved Low/Medium evaluation. Run explicitly with --live."""

import argparse
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from time import monotonic

from review_chatbot.ai.config import ProviderError

from .runner import ROOT, VERSION, Settings, create_client, execute, score


def run_case(cfg, case, level):
    client = create_client(cfg.model_copy(update={"level": level}))
    start = monotonic()
    action = "ERROR"
    try:
        action, recs, count = execute(
            case["area"], case["context"], case["questions"], case["input"], client
        )
        errors = score(case, action, recs, count)
    except ProviderError as exc:
        errors = [str(exc)]
    except (ValueError, TypeError, AssertionError, RuntimeError, OSError) as exc:
        errors = [type(exc).__name__]
    return {
        "id": case["id"],
        "expected": case["expected_action"],
        "actual": action,
        "errors": errors,
        "wall_ms": round((monotonic() - start) * 1000),
        **client.usage,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument(
        "--split", choices=["development", "validation", "paraphrase"], required=True
    )
    parser.add_argument("--workers", type=int, choices=range(1, 7), default=1)
    args = parser.parse_args()
    cfg = Settings.load()
    if cfg.provider != "gemini" or not cfg.key.get_secret_value():
        raise SystemExit("Gemini 설정 필요")
    data = (ROOT / "datasets" / (args.split + ".jsonl")).read_bytes()
    version = hashlib.sha256(
        b"".join(p.read_bytes() for p in sorted((ROOT.parent / "src").rglob("*.py")))
    ).hexdigest()[:10]
    levels = ["low", "medium"]
    rows = {k: [] for k in levels}
    with ThreadPoolExecutor(args.workers) as pool:
        jobs = {}
        for i, c in enumerate(map(json.loads, data.splitlines())):
            for level in levels[:: (-1) ** i]:
                jobs[pool.submit(run_case, cfg, c, level)] = level
        for job in as_completed(jobs):
            if job.cancelled():
                continue
            level = jobs[job]
            row = job.result()
            rows[level].append(row)
            if any("HTTP 429" in msg for msg in row["errors"]):
                for pending in jobs:
                    pending.cancel()
            print(
                level,
                row["id"],
                row["actual"],
                row["errors"],
                row["wall_ms"],
                flush=True,
            )
            report = {
                "split": args.split,
                "data": hashlib.sha256(data).hexdigest()[:10],
                "model": cfg.model,
                "level": level,
                "version": version,
                "prompt": VERSION,
                "time": datetime.now().isoformat(),
                "rows": sorted(rows[level], key=lambda x: x["id"]),
            }
            (ROOT / f"{args.split}.{cfg.model}.{level}.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2)
            )


if __name__ == "__main__":
    main()
