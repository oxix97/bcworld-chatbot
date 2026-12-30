"""시간만 늘리는 extend 명령과 1시간 만료를 확인합니다. 로그인과 저장을 넣으면 함께 지웁니다."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from review_chatbot import api

URL = "/api/review"
KEY = "성과 1"
EXPIRY = Path(__file__).resolve().parents[2] / "web" / "src" / "goal" / "expiry.ts"
MINUTE = 60


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(api, "monotonic", lambda: now[0])
    monkeypatch.setattr(api, "sessions", {})
    return now


@pytest.fixture
def client(clock):
    client = TestClient(api.app)
    client.get(URL)
    send(client, "goals_read", "월 마감 시간을 5시간에서 3시간 이하로 줄이기")
    send(client, "sort", "점검표를 만들어 2.5시간에 끝냄")
    return client


def send(client, op, text="", expected=200):
    response = client.post(URL, json={"key": KEY, "op": op, "text": text, "source": ""})
    assert response.status_code == expected, response.text
    return response


def test_extend_keeps_the_review_past_an_hour(client, clock):
    before = client.get(URL).json()["review"]
    for _ in range(12):
        clock[0] += 59 * MINUTE
        assert send(client, "extend").json()["review"] == before
    clock[0] += 59 * MINUTE
    assert send(client, "analyze").json()["review"]["goals"] == before["goals"]


def test_extend_does_not_open_a_new_review_after_expiry(client, clock):
    # GET은 만료된 뒤 말없이 빈 리뷰를 만들어 시간을 늘리는 데 쓸 수 없습니다.
    clock[0] += 60 * MINUTE + 1
    response = send(client, "extend", expected=409)
    assert response.headers["X-Review-Expired"] == "1"
    assert api.sessions == {}


def test_extend_during_another_request_is_not_expiry(client, monkeypatch):
    monkeypatch.setattr(api, "pending", {client.cookies["bc_review"]})
    response = send(client, "extend", expected=409)
    assert "X-Review-Expired" not in response.headers


def test_extend_takes_no_text(client):
    send(client, "extend", "글", expected=400)


def test_screen_counts_the_same_hour_as_the_server():
    limit = re.search(r"now - ts > (\d+)", Path(api.__file__).read_text(encoding="utf-8"))
    screen = re.search(r"LIMIT = (\d+) \* MINUTE", EXPIRY.read_text(encoding="utf-8"))
    assert int(limit[1]) == int(screen[1]) * MINUTE


def test_dictated_text_also_keeps_the_review():
    # 받아쓰기로 들어온 글은 keydown 없이 input만 옵니다.
    screen = EXPIRY.read_text(encoding="utf-8")
    assert 'const USES = ["click", "keydown", "input"];' in screen
    assert "USES.forEach((name) => document.addEventListener(name, use));" in screen


def test_hidden_empty_tab_gives_up_its_place():
    # 빈 리뷰를 1시간마다 다시 열면 열어만 둔 탭이 100개 한도를 차지합니다.
    screen = EXPIRY.read_text(encoding="utf-8")
    assert 'if (check() === "over" && (holdsText() || !document.hidden)) renewOnce();' in screen


def test_one_click_does_not_send_two_requests():
    # 버튼의 요청과 연장이 함께 나가면 만료를 두 번 처리해, 새로 연 리뷰를 잠급니다.
    screen = EXPIRY.read_text(encoding="utf-8")
    assert "if (Date.now() - lastTried() >= MINUTE) void renew();" in screen
    app = " ".join(EXPIRY.with_name("GoalApp.tsx").read_text(encoding="utf-8").split())
    assert "if (err instanceof SessionExpired) { endReview(err.message); return answer?.done(); }" in app
    assert app.count("expire(true)") == 1


def test_warning_says_the_time_was_extended():
    # Tab으로 '계속 쓰기'에 가도 시간이 늘어납니다. 경고가 말없이 사라지면 초점을 잃고 늘었는지도 모릅니다.
    screen = EXPIRY.read_text(encoding="utf-8")
    assert "if (warned) onExtended();" in screen
    app = EXPIRY.with_name("GoalApp.tsx").read_text(encoding="utf-8")
    assert 'tell("1시간 더 쓸 수 있습니다.")' in app
