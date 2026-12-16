from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import C, O, P
from review_chatbot.examples import EXAMPLES


def test_web():
    client = TestClient(app)
    url = "/api/review"
    initial = client.get(url).json()["review"]["id"]

    def run(key, op="chat", text="", source="", expected=200):
        result = client.post(
            url, json={"key": key, "op": op, "text": text, "source": source}
        )
        assert result.status_code == expected, result.text
        return result.json()

    run(P[0], text="가상계좌", expected=400)
    assert not client.get(url).json()["review"]["experiences"]
    for i in range(2):
        for text in EXAMPLES[i][: 4 if not i else 1]:
            run(P[i], text=text)
        run(P[i], "confirm")
        linked = run(C[i], "link", source=P[i])
        if not i:
            assert linked["review"]["entries"][C[i]]["turns"][-1]["action"] == "ASK"
            run(C[i], text="분류 결과를 분석해 누락 원인을 파악했습니다.")
            run(P[i], "confirm")
        run(C[i], "grade", "A")
        run(C[i], "confirm")
    run(O, "overall")
    assert run(O, "confirm")["count"] == 2
    result = run(P[1], text=EXAMPLES[1][1])
    assert result["count"] == 1
    assert result["review"]["entries"][O]["status"] == "NEEDS_REVIEW"
    run(P[1], "confirm")
    run(C[1], "confirm")
    assert "1건" in run(O, "overall")["review"]["entries"][O]["body"]
    assert not TestClient(app).get(url).json()["review"]["experiences"]
    assert client.delete(url).json()["review"]["id"] != initial
