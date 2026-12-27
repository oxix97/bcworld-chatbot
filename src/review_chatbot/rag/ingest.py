"""승인된 가상 사례를 색인합니다. --apply가 없으면 미리 보기만 합니다(#235).

uv run python -m review_chatbot.rag.ingest [--apply]"""

import argparse
import sys
from collections import Counter
from pathlib import Path

import psycopg
from pydantic import ValidationError

from ..ai.config import ProviderError
from .cases import CASES, CaseError, approved, load_cases
from .config import EmbeddingSettings, RagSettings
from .embedder import create_embedder
from .embedding_providers import EMBEDDING_PROVIDERS
from .store import StoreError, connect, create_tables, replace_cases


def missing_settings(rag: RagSettings, embedding: EmbeddingSettings | None) -> list[str]:
    missing = [] if rag.database_url.get_secret_value() else ["RAG_DATABASE_URL"]
    if embedding is None:
        return missing
    if not embedding.live:
        missing.append("AI_LIVE")
    if not embedding.provider:
        missing.append("EMBEDDING_PROVIDER")
    elif not embedding.key.get_secret_value():
        missing.append(EMBEDDING_PROVIDERS[embedding.provider].key_env)
    return missing


def run(apply: bool, path: Path) -> None:
    cases = load_cases(path)
    chosen = approved(cases)
    status = Counter(case.review.status for case in cases)
    print(
        f"사례 {len(cases)}건: 승인 {status['승인']}, 미승인 {status['미승인']}, 반려 {status['반려']}"
    )
    print(f"색인할 사례 {len(chosen)}건")
    for (role, stage), count in Counter((case.role, case.stage) for case in chosen).items():
        print(f"  {role} · {stage} {count}건")

    rag = RagSettings.load()
    # 색인을 비울 때는 임베딩 설정이 없거나 잘못돼도 막지 않습니다.
    embedding = EmbeddingSettings.load() if chosen else None
    if embedding:
        used = f"{embedding.provider} · {embedding.model}" if embedding.provider else "설정 없음"
        print(f"임베딩: {used}")
    missing = missing_settings(rag, embedding)
    problem = f"--apply에 필요한 설정이 없습니다: {', '.join(missing)}"

    if not apply:
        if missing:
            print(problem)
        if not chosen:
            print("승인된 사례가 없습니다. --apply를 붙이면 지금 색인을 비웁니다.")
        print(
            "미리 보기입니다. 아무것도 보내거나 저장하지 않았습니다. 저장하려면 --apply를 붙이세요."
        )
        return
    if missing:
        raise StoreError(f"{problem}.")

    # 앱의 검색을 켜기 전에 색인을 준비할 수 있게 RAG_ENABLED는 보지 않습니다.
    with connect(rag.model_copy(update={"enabled": True})) as conn:
        # DB를 쓸 수 없으면 사례를 보내기 전에 여기에서 멈춥니다.
        create_tables(conn)
        if embedding is None:
            replace_cases(conn, "", [], None)
            print("승인된 사례가 없어 색인을 비웠습니다.")
            return
        embedder = create_embedder(embedding)
        assert embedder  # 빠진 설정은 위에서 걸렀습니다.
        result = embedder.embed([case.content for case in chosen], "case")
        replace_cases(conn, embedding.provider, chosen, result)
    print(f"{len(chosen)}건을 색인했습니다. ({used} · {result.dimensions}차원)")


def main(argv: list[str] | None = None, path: Path = CASES) -> int:
    parser = argparse.ArgumentParser(description="승인된 가상 사례를 검색용 DB에 색인합니다.")
    parser.add_argument(
        "--apply", action="store_true", help="임베딩을 보내고 저장합니다. 없으면 미리 보기만 합니다."
    )
    args = parser.parse_args(argv)
    try:
        run(args.apply, path)
        return 0
    except (CaseError, ProviderError, StoreError) as error:
        reason = str(error)  # 값이 들어 있지 않은 고정 문구입니다.
    except ValidationError as error:
        fields = [".".join(map(str, e["loc"])) for e in error.errors(include_input=False)]
        reason = f"설정값을 확인하세요: {', '.join(fields)}."
    except psycopg.Error as error:
        reason = f"DB 오류입니다. ({type(error).__name__})"
    except (OSError, UnicodeDecodeError) as error:
        reason = f"사례 파일을 읽지 못했습니다. ({type(error).__name__})"
    print(f"색인하지 못했습니다. {reason} 이전 색인을 그대로 씁니다.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
