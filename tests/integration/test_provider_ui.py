"""화면이 서버가 알려 준 제공자 이름을 보여 주는지 소스로 확인합니다(#228)."""

import re
from pathlib import Path

from fastapi.testclient import TestClient

from review_chatbot import api

WEB = Path(__file__).resolve().parents[2] / "web" / "src"
MAIN = (WEB / "main.tsx").read_text(encoding="utf-8")
API = (WEB / "api.ts").read_text(encoding="utf-8")


def test_api_returns_mock_name():
    data = TestClient(api.app).get("/api/review").json()
    assert data["provider_name"] == "Mock"


def test_web_does_not_fix_provider_name():
    source = (MAIN + API).lower()
    assert "gemini" not in source and "openai" not in source


def test_web_shows_name_from_server():
    source = re.sub(r"\s+", " ", MAIN)
    assert (
        "{data.provider_name || data.provider}에 전송됩니다. 가상 사례만 입력하세요."
        in source
    )
    assert source.count('data.provider !== "mock" && (') == 2


def test_response_time_is_next_to_model_name():
    source = re.sub(r"\s+", " ", MAIN)
    assert "가상 사례만 입력하세요. <ResponseTime />" in source
    assert source.count("<ResponseTime />") == 1


def test_response_time_is_on_every_step_of_the_new_screen():
    source = re.sub(r"\s+", " ", (WEB / "goal" / "GoalApp.tsx").read_text(encoding="utf-8"))
    assert '{data.provider !== "mock" && ( <div className="goal-time">' in source
    assert source.count("<ResponseTime />") == 1


def test_web_accepts_missing_provider_name():
    assert "provider: string;" in API
    assert "provider_name?: string;" in API


def test_paste_notice_follows_provider():
    source = re.sub(r"\s+", " ", MAIN)
    assert (
        "실제 직원·거래처 정보는 넣지 말고 가상 사례만 입력하세요.{\" \"} "
        "{sentTo ? `${sentTo}에 전송됩니다.` : \"외부 모델로 전송하지 않습니다.\"}"
    ) in source
    assert source.count("외부 모델로 전송하지 않습니다.") == 1
    assert (
        'sentTo={ data.provider === "mock" ? "" : data.provider_name || data.provider }'
        in source
    )


def test_failed_chat_returns_to_its_item():
    source = re.sub(r"\s+", " ", MAIN)
    act = source[source.index("async function act(") :]
    failed = act[act.index("catch (err)") : act.index("finally")]
    # go가 입력창과 안내를 비우므로 이 순서여야 합니다.
    # 예시 버튼으로 보낸 때에도 쓰던 글을 지키도록 보낸 글이 아니라 입력창의 글을 되돌립니다.
    steps = ['if (op === "chat") {', "go(k);", "type(input);", "msg((err as Error).message);"]
    positions = [failed.index(step) for step in steps]
    assert positions == sorted(positions)


def test_final_edit_is_locked_while_waiting():
    source = re.sub(r"\s+", " ", MAIN)
    assert '<textarea aria-label="최종 코멘트 편집" disabled={busy}' in source
