"""검색이 꺼진 앱은 DB 라이브러리를 불러오지 않습니다(#232)."""

import os
import subprocess
import sys


def test_app_runs_without_touching_the_database():
    code = """
import sys
sys.modules["psycopg"] = None  # 불러오려 하면 ImportError가 납니다.
from review_chatbot.ai import config as ai
from review_chatbot.rag import config as rag, search, store
ai.dotenv_values = lambda *args, **kwargs: {}
from fastapi.testclient import TestClient
from review_chatbot.api import app
with TestClient(app) as client:
    opened = client.get("/api/review")
    text = "제가 가상 신청서 40건을 점검해 누락 3건을 발견했습니다."
    sent = client.post("/api/review", json={"key": "성과 1", "op": "chat", "text": text})
    print(client.get("/health").status_code, opened.status_code, sent.status_code)
print(rag.RagSettings.load().ready)
searcher = search.create_searcher(rag.RagSettings.load(), rag.EmbeddingSettings.load())
print(type(searcher).__name__)
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("RAG_", "AI_", "EMBEDDING_"))}
    result = subprocess.run(
        [sys.executable, "-c", code],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.stdout.split() == ["200", "200", "200", "False", "NoSearch"], result.stderr
