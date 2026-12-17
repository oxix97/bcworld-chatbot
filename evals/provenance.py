import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SPLITS = ("development", "validation", "paraphrase")


def approved_dataset(split):
    if split not in SPLITS:
        raise SystemExit("출처 검증 대기: 승인된 평가 분할이 아닙니다.")
    try:
        manifest = json.loads((ROOT / "provenance.json").read_text(encoding="utf-8"))
        record = manifest["eval_splits"][split]
        if record["status"] != "verified_synthetic":
            raise SystemExit("출처 검증 대기: 합성 출처를 확인하기 전에는 평가를 실행하지 않습니다.")
        data = (ROOT / "datasets" / f"{split}.jsonl").read_bytes()
        expected = record["sha256"]
    except (OSError, ValueError, TypeError, KeyError):
        raise SystemExit("출처 검증 대기: 검증 기록을 읽을 수 없습니다.") from None
    if hashlib.sha256(data).hexdigest() != expected:
        raise SystemExit("출처 검증 대기: 평가 파일이 검증된 버전과 일치하지 않습니다.")
    return data
