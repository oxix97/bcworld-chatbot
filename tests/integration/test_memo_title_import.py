"""머리말('업무명:') 없는 붙여넣기 줄의 성과 제목과 수치 메모 분류(#130·#131).

FastAPI 경로(TestClient)와 Mock으로 확인합니다. 모두 이 파일에서 새로 지은 가상 문장입니다.
"""

import pytest
from fastapi.testclient import TestClient

from review_chatbot.api import app
from review_chatbot.domain.models import P

URL = "/api/review"
SELF = ("팀원", None)
DOWN = ("직책자", "하향 1차")
SHORTFALL_BODY = "반품 처리 목표 30건 대비 실적은 22건에 그쳐 목표에 미치지 못했습니다."


def send(client, op, text="", expected=200):
    res = client.post(URL, json={"key": P[0], "op": op, "text": text, "source": ""})
    assert res.status_code == expected, res.text
    return res.json()


def start(role, stage):
    client = TestClient(app)
    client.get(URL)
    send(client, "role", role)
    if stage:
        send(client, "stage", stage)
    return client


def entry(data):
    return data["review"]["entries"][P[0]]


# 이슈 #130 재현 표: 분류 카드·성과 1 제목은 업무 이름만 남고, 잘린 제목이 초안 본문에 들어가지 않는다.
@pytest.mark.parametrize(
    ("who", "line", "title", "body"),
    [
        (DOWN, "- 피평가자가 맡은 가상 반품 처리 목표는 30건이었는데 실제 처리는 22건이었습니다.", "반품 처리", SHORTFALL_BODY),
        (SELF, "- 제가 맡은 가상 반품 처리 목표는 30건이었는데 실제 처리는 22건이었습니다.", "반품 처리", SHORTFALL_BODY),
        (DOWN, "- 피평가자가 담당한 반품 목록을 대조해 차이를 찾았습니다.", "반품 목록 대조", None),
        (SELF, "- 제가 반품 목록을 대조해 차이를 찾았습니다.", "반품 목록 대조", None),
    ],
)
def test_headerless_paste_title_is_work_name_through_api(who, line, title, body):
    data = send(start(*who), "import", line)
    assert [item["title"] for item in data["imports"]] == [title]
    assert entry(data)["title"] == title
    assert "맡 " not in entry(data)["body"] and "피평가자가 맡" not in entry(data)["body"]
    if body:
        assert entry(data)["body"] == body


# 이슈 #131 재현 표: 입력한 수치를 그대로 쓴 머리말 없는 한 줄은 거절되지 않고 초안까지 만들어진다.
@pytest.mark.parametrize(
    ("who", "line"),
    [
        (SELF, "- 제가 반품 목록을 대조해 차이 3건을 찾았습니다."),
        (DOWN, "- 피평가자가 반품 목록을 대조해 차이 3건을 찾았습니다."),
        (SELF, "제가 반품 목록을 대조해 차이 3건을 찾았습니다."),
        (SELF, "1. 제가 반품 목록을 대조해 차이 3건을 찾았습니다.\n2. 제가 입고 일지를 정리했습니다."),
    ],
)
def test_headerless_paste_with_number_is_classified_through_api(who, line):
    data = send(start(*who), "import", line)
    assert data["imports"][0]["title"] == "반품 목록 대조"
    assert data["imports"][0]["slot"] == P[0]
    assert data["imports"][0]["confirmed_fields"]["result"] == "차이 3건을 찾았습니다."
    assert entry(data)["title"] == "반품 목록 대조"
    assert "차이 3건을 찾았습니다." in entry(data)["body"]


def test_mixed_headerless_and_header_lines_keep_header_titles():
    memo = (
        "- 피평가자가 맡은 가상 반품 처리 목표는 30건이었는데 실제 처리는 22건이었습니다.\n"
        "- 반품 목록 대조: 피평가자가 반품 목록을 대조해 차이 3건을 찾았습니다.\n"
        "- 피평가자는 가상 고객 문의 20건에 답변했습니다."
    )
    data = send(start(*DOWN), "import", memo)
    assert [item["title"] for item in data["imports"]] == ["반품 처리", "반품 목록 대조", "업무 수행 내역"]
    assert entry(data)["body"] == SHORTFALL_BODY
