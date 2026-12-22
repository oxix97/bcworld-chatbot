"""붙여넣기 메모의 미달 원인·대응·계획 추출(#95).

FastAPI 경로(TestClient)와 Mock으로 메모에 이미 적힌 원인·대응을 다시 묻지 않는지 확인합니다.
PST-08은 평가셋 사례이고, 웹 예시는 web/src/main.tsx의 PASTE_DEMO_EXAMPLE, 하향 메모는 이 파일에서 새로 지은 가상 문장입니다.
"""

import re
from pathlib import Path
from runpy import run_path

import pytest
from fastapi.testclient import TestClient

from review_chatbot.ai.prompts import QUESTIONS
from review_chatbot.api import app
from review_chatbot.domain.models import P

ROOT = Path(__file__).resolve().parents[2]
URL = "/api/review"
MAIN_TSX = (ROOT / "web" / "src" / "main.tsx").read_text(encoding="utf-8")
# tests/integration에서는 evals 패키지 경로가 잡히지 않아 파일을 직접 실행해 읽는다.
CORPUS_V2 = run_path(str(ROOT / "evals" / "kpi_cases.py"))["corpus_v2"]
SHORTFALL_LABELS = ["목표·실적", "원인", "대응", "계획"]
DOWNWARD_MEMO = (
    "가상 별빛 공방 관찰 메모\n"
    "- 체험 신청자 모집: 목표 30명 중 22명만 신청해 미달했으나, 피평가자가 홍보 일정이 늦은 원인을 파악하고 미신청 대상자에게 안내를 재발송함\n"
    "- 서가 정리: 피평가자가 서가 목록을 정리함"
)
SELF_VOICE = re.compile(r"(?<![가-힣])(?:제가|저는|저도|저의)(?![가-힣])")


def send(client, key, op, text="", source=""):
    res = client.post(URL, json={"key": key, "op": op, "text": text, "source": source})
    assert res.status_code == 200, res.text
    return res.json()


def start(role):
    client = TestClient(app)
    client.get(URL)
    send(client, P[0], "role", role)
    return client


def item_by_title(data, title):
    return next(item for item in data["imports"] if item["title"] == title)


def experience(data, slot):
    entry = data["review"]["entries"][slot]
    return entry, data["review"]["experiences"][entry["source"]]


def paste_demo_text():
    found = re.search(r"export const PASTE_DEMO_EXAMPLE = \[(.*?)\]\.join", MAIN_TSX, re.DOTALL)
    assert found is not None
    return "\n".join(re.findall(r'"([^"]*)"', found.group(1)))


def test_pst08_memo_cause_and_response_are_not_asked_again():
    memo = next(c for c in CORPUS_V2() if c["id"] == "PST-08")["turns"][0]
    client = start("직책자")
    data = send(client, P[0], "import", memo)
    item = item_by_title(data, "설명회 참석자 모집")
    assert item["slot"] == P[0]
    assert item["is_shortfall"] is True
    fields = item["confirmed_fields"]
    assert "일정 공지가 늦은 원인" in fields["cause"]
    assert "사전 리마인드를 적용" in fields["response"]
    assert "plan" not in fields
    assert item["missing_fields"] == ["계획"]
    assert item["expected_questions"] == 1
    assert data["remaining_questions"][P[0]] == 1
    sources = data["evidence_sources"][P[0]]
    assert sources["cause"] == "memo" and sources["response"] == "memo"

    data = send(client, P[0], "chat", "다음에는 일정 공지를 앞당겨 올리겠습니다.")
    entry, x = experience(data, P[0])
    assert x["plan"] == "다음에는 일정 공지를 앞당겨 올리겠습니다."
    assert "원인" not in x["asked"] and "대응" not in x["asked"]
    assert all(t["reply"] not in (QUESTIONS["원인"], QUESTIONS["대응"]) for t in entry["turns"])
    assert data["remaining_questions"][P[0]] == 0
    assert [s["label"] for s in data["draft_segments"][P[0]]] == SHORTFALL_LABELS


def test_paste_demo_example_response_is_not_asked_again():
    client = start("팀원")
    data = send(client, P[0], "import", paste_demo_text())
    item = item_by_title(data, "실습 안내 설명회 모집")
    assert item["slot"] == P[1]
    assert item["confirmed_fields"]["response"] == "제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함"
    assert "cause" not in item["confirmed_fields"]
    assert item["missing_fields"] == ["원인", "계획"]
    assert item["expected_questions"] == 2
    assert data["evidence_sources"][P[1]]["response"] == "memo"

    data = send(client, P[1], "chat", "사전 안내 시점이 늦어 참여가 부족했습니다.")
    entry, _ = experience(data, P[1])
    assert entry["turns"][-1]["action"] == "ASK"
    assert entry["turns"][-1]["reply"] == QUESTIONS["계획"]
    assert data["remaining_questions"][P[1]] == 1


def test_downward_import_extracts_evaluee_shortfall_cause_and_response():
    client = start("직책자")
    send(client, P[0], "stage", "하향 1차")
    data = send(client, P[0], "import", DOWNWARD_MEMO)
    item = item_by_title(data, "체험 신청자 모집")
    assert item["slot"] == P[0]
    assert "홍보 일정이 늦은 원인" in item["confirmed_fields"]["cause"]
    assert item["confirmed_fields"]["response"] == "미신청 대상자에게 안내를 재발송함"
    assert item["missing_fields"] == ["계획"]
    assert item["expected_questions"] == 1
    body = data["review"]["entries"][P[0]]["body"]
    assert "피평가자는 미신청 대상자에게 안내를 재발송했습니다." in body
    assert not SELF_VOICE.search(body)


def test_shortfall_memo_counted_in_places_is_imported():
    """단위가 '곳'인 목표 미달 문장 붙여넣기를 거절하지 않는다(#158)."""
    client = start("팀원")
    memo = "신규 거래처 발굴 목표는 20곳이었는데 실제 발굴은 13곳이었습니다."
    data = send(client, P[0], "import", memo)
    item = data["imports"][0]
    assert item["title"] == "신규 거래처 발굴"
    assert item["is_shortfall"] is True
    _, exp = experience(data, P[0])
    assert (exp["goal"], exp["actual"], exp["unit"]) == ("20", "13", "곳")


@pytest.mark.parametrize(
    ("memo", "unit"),
    [
        ("설비 운영 목표는 20개월이었는데 실제 운영은 13개월이었습니다.", "개월"),
        ("설비 운영 목표 20개월 대비 실제 13개월.", "개월"),
        ("설비 운영 목표는 20초였는데 실제 운영은 13초였습니다.", "초"),
        ("설비 운영 목표는 20퍼센트였는데 실제 운영은 13퍼센트였습니다.", "%"),
    ],
)
def test_shortfall_memo_unit_reaches_draft(memo, unit):
    """개월·초·퍼센트 미달 문장이 거절되지 않고 초안에 단위가 남는다(#160)."""
    client = start("팀원")
    data = send(client, P[0], "import", memo)
    assert data["imports"][0]["is_shortfall"] is True
    for answer in (
        "부품 입고가 늦어 일정이 지연되었습니다.",
        "제가 작업 순서를 다시 조정했습니다.",
        "다음에는 입고 일정을 먼저 확인하겠습니다.",
    ):
        data = send(client, P[0], "chat", answer)
    body = data["review"]["entries"][P[0]]["body"]
    assert f"목표 20{unit} 대비 실적은 13{unit}에 그쳐" in body
