"""가짜 임베딩 응답입니다. 같은 글에는 늘 같은 벡터를 냅니다(#234)."""

import hashlib
import json

import httpx


def vector(text, dimensions=8):
    return [b / 255 + 0.01 for b in hashlib.sha256(text.encode()).digest()[:dimensions]]


def reply(vectors):
    """vectors는 (index, 벡터) 목록입니다. NaN과 무한대도 그대로 보냅니다."""
    data = [{"object": "embedding", "index": i, "embedding": v} for i, v in vectors]
    return httpx.Response(200, content=json.dumps({"object": "list", "data": data}))


def answer(request):
    texts = json.loads(request.content)["input"]
    return reply([(i, vector(text)) for i, text in enumerate(texts)])
