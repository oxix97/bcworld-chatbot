import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from provider_fakes import FAKES

from review_chatbot import api
from review_chatbot.ai import llm
from review_chatbot.ai.config import ProviderError, Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.ai.schemas import Message
from review_chatbot.domain.models import C, O, P
from review_chatbot.services.review import ReviewService

FAKE = FAKES[0]


@pytest.fixture(autouse=True, params=FAKES, ids=lambda fake: fake.provider.name)
def fake(request, monkeypatch):
    """이 파일의 모든 테스트를 제공자 형식마다 한 번씩 실행합니다."""
    monkeypatch.setitem(globals(), "FAKE", request.param)


def note(name, reason="", comment=""):
    return {name: {"reason": reason, "comment": comment}}


def analysis(**updates):
    return {
        "situation": "결산",
        "task": "",
        "action": "원인을 분석했습니다.",
        "result": "누락을 발견했습니다.",
        "conflict": False,
        "multiple": False,
        "reject": False,
        "competencies": note(C[0], "원인 분석", "원인을 분석했습니다."),
        "title": "결산 오류 분석",
        "achievement": "누락을 발견했습니다.",
        "comment": "원인을 분석했습니다. 누락을 발견했습니다.",
        "feedback": "개인 행동이 명확합니다.",
        **updates,
    }


def response(obj):
    if isinstance(obj.get("competencies"), dict):
        notes = [{"name": k, **v} for k, v in obj["competencies"].items()]
        obj = {**obj, "competencies": notes}
    return FAKE.answer(obj)


def corrected(a, old="2건", new="1건"):
    """모든 칸의 수치를 정정한 AI 답입니다."""
    return json.loads(json.dumps(a, ensure_ascii=False).replace(old, new))


def client_for(*answers):
    queue = iter(answers)

    def handler(req):
        assert "test-only" not in str(req.url)
        sent = FAKE.sent(req)
        assert any("test-only" in value for value in req.headers.values())
        assert sent.level == "medium"
        assert sent.schema["type"] == "object"
        item = next(queue)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, int):
            return httpx.Response(item, text="test-only")
        if isinstance(item, httpx.Response):
            return item
        return response(item)

    return LLMClient(
        Settings(provider=FAKE.provider.name, key="test-only", retries=1),
        httpx.MockTransport(handler),
    )


def test_flow(monkeypatch):
    ai = client_for(
        analysis(),
        {"body": "원인 분석이 구체적입니다."},
        {"body": "누락을 발견했습니다.", "reason": "결과를 강조했습니다."},
        {"body": "누락을 발견했습니다."},
    )
    monkeypatch.setattr(api, "settings", ai.config)
    monkeypatch.setattr(api, "create_client", lambda _: ai)
    client = TestClient(api.app)
    url = "/api/review"
    first = client.get(url).json()
    assert first["provider"] == FAKE.provider.name
    assert first["provider_name"] == FAKE.provider.label
    assert first["level"] == "medium"

    def send(k, op, text="", source=""):
        r = client.post(url, json={"key": k, "op": op, "text": text, "source": source})
        assert (
            r.status_code == 200
            and "test-only" not in r.text
            and "hidden" not in r.text
        )
        return r.json()

    send(P[0], "chat", "결산 때 제가 원인을 분석해서 누락을 발견했습니다.")
    send(P[0], "feedback")
    send(P[0], "revise")
    send(P[0], "apply")
    assert send(P[0], "confirm")["recommendations"][P[0]] == [C[0]]
    send(C[0], "link", source=P[0])
    send(C[0], "confirm")
    data = send(O, "overall")
    assert "누락" in data["review"]["entries"][O]["body"]
    assert client.get(url).json()["usage"]["attempts"] == 4
    assert ai.usage["thinking_tokens"] == 8


def test_questions_and_retry(monkeypatch, caplog):
    caplog.set_level("INFO", logger="review_chatbot.ai.llm")
    monkeypatch.setattr("review_chatbot.ai.llm.sleep", lambda _: None)
    s = ReviewService(
        client=client_for(
            429,
            analysis(
                result="",
                comment="원인을 분석했습니다.",
                achievement="원인을 분석했습니다.",
            ),
        )
    )
    assert s.run(P[0], text="결산 때 제가 원인을 분석했습니다.") == "ASK"
    assert s.r.entries[P[0]].turns[-1].reply == "그 뒤 어떤 변화가 있었나요?"
    assert s.ai.usage["attempts"] == 2
    assert "attempt=1 status=429" in caplog.text
    assert "attempt=2 status=200 elapsed_ms=" in caplog.text
    assert "purpose=analysis" in caplog.text
    assert "test-only" not in caplog.text and "결산" not in caplog.text
    item = s.r.entries[P[0]]
    assert item.body == "원인을 분석했습니다." and not item.achievement


@pytest.mark.parametrize(
    "bad",
    [
        {},
        400,
        analysis(multiple=True),
        analysis(reject=True),
    ],
)
def test_safe_failure(bad):
    s = ReviewService(client=client_for(analysis(), bad))
    s.run(P[0], text="제가 결산 원인을 분석해 누락을 발견했습니다.")
    s.run(P[0], "edit", "원인을 분석했습니다.")
    before = s.r.model_dump()
    with pytest.raises((ProviderError, ValueError)) as err:
        s.run(P[0], text="사실 정정")
    assert "test-only" not in str(err.value)
    assert s.r.model_dump() == before


def blocked_twice(bad):
    """사실 검사에 두 번 막히는 가짜 AI입니다."""
    return client_for(bad, bad)


def assert_only_answer_kept(s, text):
    """막힌 답은 초안과 사실 칸에 들어가지 않고 사용자의 답만 남습니다(#231)."""
    assert s.run(P[0], text=text) == "PARTIAL"
    entry = s.r.entries[P[0]]
    assert (entry.body, entry.proposal, entry.achievement) == ("", "", "")
    assert entry.turns[-1].message == text
    x = s.r.experiences[entry.source]
    assert not (x.facts or x.goal or x.actual or x.unit or x.analysis)
    assert x.unread == [text]


def rejected_answer_keeps_state(bad, message):
    s = ReviewService(client=client_for(analysis(), bad))
    s.run(P[0], text="제가 결산 원인을 분석해 누락을 발견했습니다.")
    before = s.r.model_dump()
    with pytest.raises(ProviderError, match=message):
        s.run(P[0], text="사실 정정")
    assert s.r.model_dump() == before


def test_duplicate_competency_keeps_state():
    same = {"name": C[0], "reason": "원인 분석", "comment": "원인을 분석했습니다."}
    rejected_answer_keeps_state(
        analysis(competencies=[same, same]), "기존 내용을 유지"
    )


def test_cut_off_answer_keeps_state():
    rejected_answer_keeps_state(FAKE.cut_off(), "중단")


def test_cut_off_answer_still_counts_tokens():
    ai = client_for(FAKE.cut_off())
    with pytest.raises(ProviderError, match="중단"):
        ai.ask("test", {}, Message)
    tokens = ("input_tokens", "output_tokens", "thinking_tokens")
    assert [ai.usage[name] for name in tokens] == [10, 4, 2]


def test_schema_error_is_not_reported_as_bad_answer(monkeypatch):
    def broken(_):
        raise KeyError("properties")

    monkeypatch.setattr(llm, "wire_schema", broken)
    ai = client_for()
    with pytest.raises(KeyError):
        ai.ask("test", {}, Message)
    assert ai.usage["attempts"] == 0


def test_overloaded_status_is_retried(monkeypatch):
    monkeypatch.setattr("review_chatbot.ai.llm.sleep", lambda _: None)
    ai = client_for(529, {"body": "원인 분석이 구체적입니다."})
    assert ai.ask("test", {}, Message).body == "원인 분석이 구체적입니다."
    assert ai.usage["attempts"] == 2


def test_configured_key_is_sent_only_in_header():
    seen = []

    def handler(req):
        assert any("fake-config-key" in value for value in req.headers.values())
        seen.append(f"{req.url} {req.content.decode()}")
        return response({"body": "원인 분석이 구체적입니다."})

    cfg = Settings(provider=FAKE.provider.name, key="fake-config-key")
    LLMClient(cfg, httpx.MockTransport(handler)).ask("test", {}, Message)
    assert len(seen) == 1 and "fake-config-key" not in seen[0]


def test_common_client_names_no_provider():
    source = Path(llm.__file__).read_text(encoding="utf-8").lower()
    names = ("gemini", "gpt", "openai", "grok", "claude")
    assert not [name for name in names if name in source]


def test_timeout_and_mask(monkeypatch):
    monkeypatch.setattr("review_chatbot.ai.llm.sleep", lambda _: None)
    s = ReviewService(
        client=client_for(
            httpx.ReadTimeout("test-only"), httpx.ReadTimeout("test-only")
        )
    )
    assert s.run(P[0], text="가상계좌") == "MASK"
    assert not s.ai.usage["attempts"]
    with pytest.raises(ProviderError, match="시간 초과"):
        s.run(P[0], text="결산을 개선했어요")
    assert not s.r.experiences and s.ai.usage["attempts"] == 2


def test_conflict_does_not_replace_facts():
    s = ReviewService(
        client=client_for(
            analysis(), analysis(conflict=True, result="다른 결과입니다.")
        )
    )
    s.run(P[0], text="결산 원인을 분석해 누락을 발견했습니다.")
    before = s.r.entries[P[0]].body
    s.run(P[0], "confirm")
    assert s.run(P[0], text="다른 결과입니다.") == "PARTIAL"
    assert s.r.entries[P[0]].body == before
    with pytest.raises(ValueError):
        s.run(P[0], "accept")


@pytest.mark.parametrize("codes", [(429, 200), (429, 429), (503,), (200,)])
def test_quota_switch(codes):
    calls = []

    def handler(req):
        sent = FAKE.sent(req)
        calls.append(sent.model)
        assert sent.level == "medium"
        code = codes[len(calls) - 1]
        return response(analysis()) if code == 200 else httpx.Response(code)

    cfg = Settings(
        provider=FAKE.provider.name,
        model="gpt-6.1-terra",
        fallback="gpt-6-luna",
        retries=0,
    )
    ai = LLMClient(cfg, httpx.MockTransport(handler))
    from review_chatbot.ai.schemas import Analysis

    if codes[-1] == 200:
        assert ai.ask("test", {}, Analysis).action
    else:
        with pytest.raises(ProviderError):
            ai.ask("test", {}, Analysis)
    assert calls == [cfg.model, cfg.fallback][: len(codes)]
    assert ai.last_model == calls[-1]


def test_correct_count_keeps_link():
    a = analysis(
        action="전표와 증빙을 대조했습니다.",
        result="중복 전표 2건을 발견했습니다.",
        comment="중복 전표 2건을 발견했습니다.",
        achievement="중복 전표 2건 발견",
        competencies=note(C[1], "전표 대조", "증빙과 전표를 대조했습니다."),
    )
    s = ReviewService(client=client_for(a, corrected(a)))
    s.run(P[1], text=a["action"] + a["result"])
    s.run(P[1], "confirm")
    s.run(C[1], "link", source=P[1])
    s.run(C[1], "confirm")
    s.run(
        P[1],
        text="앞서 말씀드린 중복 전표는 2건이 아니라 1건입니다. 확인해 보니 나머지 1건은 정상 거래였습니다.",
    )
    assert "1건" in s.r.entries[P[1]].achievement
    assert s.r.entries[C[1]].status == "NEEDS_REVIEW"
    assert s.r.entries[C[1]].body == a["competencies"][C[1]]["comment"]
    s.run(C[1], "confirm")


def test_correct_role():
    a = analysis(action="반려 사유를 분류하고 확인표를 만들었습니다.")
    team = "확인표 제작은 팀이 담당했습니다."
    b = analysis(
        team_action=team,
        action="반려 사유를 분류했습니다.",
        achievement=f"{team} {a['result']}",
        comment="저는 반려 사유를 분류했습니다.",
    )
    s = ReviewService(client=client_for(a, b))
    s.run(P[0], text=a["action"] + a["result"])
    s.run(P[0], text="확인표는 팀이 만들었고 저는 반려 사유 분류만 맡았어요.")
    item = s.r.entries[P[0]]
    assert "팀이 담당" in item.achievement and a["result"] in item.achievement
    assert item.body == "저는 반려 사유를 분류했습니다."
    assert next(iter(s.r.experiences.values())).team_action == team


def test_vague_improvement_requires_action():
    a = analysis(
        situation="전표가 자주 반려되는 문제를 개선했습니다.",
        action="",
        result="",
        competencies={},
        title="",
        achievement="",
        comment="",
        feedback="",
    )
    s = ReviewService(client=client_for(a))
    assert s.run(P[0], text="전표가 자주 반려되는 문제를 개선했습니다.") == "ASK"
    assert not s.r.entries[P[0]].body
    x = next(iter(s.r.experiences.values()))
    assert x.asked == ["행동"]
    assert x.analysis is not None


def test_reduced_without_numbers():
    from review_chatbot.policies.safety import validate

    validate("반려 감소", "반려가 줄었습니다.")
    validate("반려가 줄었습니다.", "반려 감소")
    for facts in [
        "반려 감소 목표",
        "감소 여부는 모릅니다",
        "감소하지 않았습니다",
        "반려 사유를 분석했습니다.",
    ]:
        with pytest.raises(ValueError):
            validate("반려가 줄었습니다.", facts)
    with pytest.raises(ValueError):
        validate("반려가 30% 감소했습니다.", "반려가 줄었습니다.")


def test_503_retry_preserves_state(monkeypatch):
    monkeypatch.setattr("review_chatbot.ai.llm.sleep", lambda _: None)
    s = ReviewService(client=client_for(503, analysis(), 503, 503))
    s.run(P[0], text="결산 원인을 분석해 누락을 발견했습니다.")
    before = s.r.model_copy(deep=True)
    with pytest.raises(ProviderError, match="잠시 후"):
        s.run(P[0], text="결과 보완")
    assert s.r == before and s.ai.usage["attempts"] == 4


def test_second_retry_recovers(monkeypatch):
    waits = []
    monkeypatch.setattr("review_chatbot.ai.llm.sleep", waits.append)
    client = client_for(503, 503, analysis())
    client.config.retries = 2
    s = ReviewService(client=client)
    s.run(P[0], text="결산 원인을 분석해 누락을 발견했습니다.")
    assert client.usage["attempts"] == 3 and waits == [0.5, 1.0]
    assert len(s.r.entries[P[0]].turns) == 1


def test_linked_skill_asks_before_drafting():
    original = analysis(
        action="반려 사유를 분석하고 확인표를 제작했습니다.",
        result="반려가 줄었습니다.",
        achievement="반려가 줄었습니다.",
        comment="반려 사유를 분석함",
    )
    team = "확인표 제작은 팀이 담당했습니다."
    classified = "반려 사유를 분류했습니다."
    role = analysis(
        team_action=team,
        action=classified,
        result=original["result"],
        achievement=f"{team} {original['result']}",
        comment=classified,
        competencies=note(C[0], "반려 사유 분류", classified),
    )
    followup = analysis(
        team_action=team,
        action="저는 반려 사유를 분류하고 누락 항목을 팀에 전달했습니다.",
        result=role["result"],
        achievement=role["achievement"],
        comment="저는 반려 사유를 분류하고 누락 항목을 팀에 전달함",
        competencies=note(C[0], "원인 분석", "분류 결과를 팀에 전달함"),
    )
    s = ReviewService(client=client_for(original, role, followup))
    s.run(P[0], text=original["action"] + original["result"])
    assert s.r.entries[P[0]].body.endswith("했습니다.")
    s.run(P[0], "confirm")
    s.run(C[0], "link", source=P[0])
    s.run(C[0], "confirm")
    s.run(P[0], text="확인표는 팀이 만들었고 저는 반려 사유 분류만 맡았어요.")
    item = s.r.entries[C[0]]
    assert not item.body and item.turns[-1].action == "ASK"
    assert "줄었습니다" in s.r.entries[P[0]].achievement
    with pytest.raises(ValueError):
        s.run(C[0], "confirm")
    s.run(C[0], text="분류 결과에서 누락 항목을 팀에 전달했습니다.")
    assert (
        s.r.entries[P[0]].achievement
        == "확인표 제작은 팀이 담당했습니다. 반려가 줄었습니다."
    )
    assert s.r.entries[C[0]].body == "분류 결과를 팀에 전달했습니다."
    assert s.r.entries[P[0]].status == "NEEDS_REVIEW"


def test_weak_expertise():
    a = analysis(
        action="전표를 검토했습니다.",
        competencies=note(C[1], "검토", "전표를 검토함"),
    )
    s = ReviewService(client=client_for(a))
    s.run(P[1], text=a["action"] + a["result"])
    s.run(P[1], "confirm")
    assert s.run(C[1], "link", source=P[1]) == "ASK"
    assert not s.r.entries[C[1]].body
    assert "기준" in s.r.entries[C[1]].turns[-1].reply


@pytest.mark.parametrize("op", ["chat", "edit"])
def test_finance_term_and_sensitive_data(op):
    from review_chatbot.policies.safety import guard

    term = "계좌별 손익을 대조했습니다."
    assert guard(term) is None
    s = ReviewService(client=client_for())
    before = s.r.model_dump()
    for secret in [
        "계좌번호 [가상계좌-A]",
        "000-000-000",
        "주민번호",
        "test@example.invalid",
        "계좌별 잔액",
        "계좌별 손익 123456789",
        "계약단가",
    ]:
        assert s.run(P[0], op, term + secret) == "MASK"
    assert s.ai.usage["attempts"] == 0 and s.r.model_dump() == before


def test_separate_work_only_after_choice():
    s = ReviewService(client=client_for(analysis(), analysis(multiple=True)))
    s.run(P[0], text="원인을 분석해 누락을 발견했습니다.")
    before = s.r.model_dump()
    with pytest.raises(ValueError, match="먼저 작성"):
        s.run(P[0], text="자산 실사와 채용 면접을 진행했습니다.")
    assert s.r.model_dump() == before


@pytest.mark.parametrize(
    "comment",
    [
        "",
        "중복 전표 2건을 발견했습니다.",
        "전표를 대조했습니다. 중복 전표 2건을 발견했습니다.",
    ],
)
def test_performance_separates_action_and_result_after_correction(comment):
    a = analysis(
        action="전표를 대조했습니다.",
        result="중복 전표 2건을 발견했습니다.",
        achievement="중복 전표 2건을 발견했습니다.",
        comment=comment,
    )
    s = ReviewService(client=client_for(a, corrected(a)))
    s.run(P[1], text=a["action"] + a["result"])
    s.run(P[1], text="중복 전표는 2건이 아니라 1건입니다.")
    item = s.r.entries[P[1]]
    assert item.achievement == "중복 전표 1건을 발견했습니다."
    assert item.body == a["action"]
    assert s.ai.usage["attempts"] == 2


@pytest.mark.parametrize("include_result", [False, True])
def test_overall_restores_only_missing_team_evidence(include_result):
    result = "담당자가 제출 전에 누락 서류를 발견할 수 있게 됐습니다."
    team = "확인표 제작은 팀이 담당했습니다."
    action = "반려 사유를 분석했습니다."
    summary = action + " " + action
    if include_result:
        summary += " 확인표 제작을 통해 담당자가 제출 전에 누락 서류를 발견할 수 있게 되었습니다."
    a = analysis(
        team_action=team,
        action=action,
        result=result,
        achievement=f"{team} {result}",
        comment=action,
    )
    s = ReviewService(client=client_for(a, {"body": summary}))
    s.run(P[0], text="확인표는 팀이 만들었습니다. " + action + result)
    s.run(P[0], "confirm")
    s.run(C[0], "link", source=P[0])
    s.run(C[0], "confirm")
    s.run(O, "overall")
    body = s.r.entries[O].body
    assert body.count(team) == 1
    assert body.count("누락 서류") == 1
    assert body.count(action) == 1


def test_overall_restores_team_evidence_in_formal_style():
    team = "안내문 인쇄는 팀이 담당했음."
    action = "반려 사유를 분석했습니다."
    a = analysis(
        team_action=team,
        action=action,
        achievement=f"{team} 누락을 발견했음.",
        comment=action,
    )
    s = ReviewService(client=client_for(a, {"body": action}))
    s.run(P[0], text=team + " " + action + " " + a["result"])
    s.run(P[0], "confirm")
    s.run(C[0], "link", source=P[0])
    s.run(C[0], "confirm")
    s.run(O, "overall")
    body = s.r.entries[O].body
    assert body.count("안내문 인쇄는 팀이 담당했습니다.") == 1
    assert body.count(action) == 1


@pytest.mark.parametrize(
    "stage, team",
    [
        ("셀프 평가", "동료가 안내문을 인쇄했음."),
        ("셀프 평가", "동료가 안내문을 인쇄했습니다."),
        ("하향 1차", "평가자는 대조 기준을 안내했습니다."),
    ],
)
def test_overall_does_not_repeat_team_evidence_in_the_answer(stage, team):
    downward = stage != "셀프 평가"
    action = "피평가자는 반려 사유를 분석했습니다." if downward else "반려 사유를 분석했습니다."
    written = team.replace("했음.", "했습니다.")
    a = analysis(
        team_action=team,
        action="반려 사유를 분석했습니다.",
        achievement=f"{team} 누락을 발견했습니다.",
        comment=action,
        competencies=note(C[0], "원인 분석", action),
    )
    ai = client_for(a, {"body": f"{action} {written}"})
    s = downward_service(ai) if downward else ReviewService(client=ai)
    s.run(P[0], text=f"{team} {action} {a['result']}")
    s.run(P[0], "confirm")
    s.run(C[0], "link", source=P[0])
    s.run(C[0], "confirm")
    s.run(O, "overall")
    assert s.r.entries[O].body.count(written) == 1


def test_mock_overall_does_not_repeat_team_evidence():
    s = ReviewService()
    memo = "- 양식 정비: 팀원들이 확인표를 제작함. 제가 직접 반려 원인을 파악해 양식을 고침."
    s.run(P[0], "import", memo)
    s.run(P[0], "accept")
    s.run(C[0], "link", source=P[0])
    s.run(C[0], "accept")
    s.run(O, "overall")
    assert s.r.entries[O].body.count("팀원들이 확인표를 제작했습니다.") == 1


def test_role_correction_prompt_covers_title_and_task():
    from review_chatbot.ai.prompts import EXTRACT

    assert (
        "역할을 정정하면 팀이 한 일은 team_action으로 옮기고 action, comment, competencies에서 빼며, "
        "title과 task는 본인이 한 일에 맞게 고친다."
    ) in EXTRACT


def test_same_two_sentences_split_without_losing_result():
    action = "전표를 대조했습니다."
    result = "중복 전표 1건을 발견했습니다."
    both = action + " " + result
    a = analysis(action=action, result=result, achievement=both, comment=both)
    s = ReviewService(client=client_for(a))
    s.run(P[0], text=both)
    item = s.r.entries[P[0]]
    assert (item.achievement, item.body) == (result, action)


def test_overall_keeps_distinct_counts():
    from review_chatbot.policies.writing import contains_result, unique_sentences

    assert not contains_result("11건을 발견했습니다.", "1건을 발견했습니다.")
    text = "1건을 발견했습니다. 11건을 발견했습니다."
    assert unique_sentences(text) == text


def test_role_change_reopens_answered_skill_after_question_limit():
    original = analysis(
        action="반려 사유를 분류했습니다.",
        competencies=note(C[0], "분류", "원인을 분석했습니다."),
    )
    answer = "영수증 누락이 반복된다는 점을 파악해 팀에 전달했습니다."
    detailed = analysis(
        action=original["action"] + " " + answer,
        comment=answer,
        competencies=note(C[0], "원인 분석", answer),
    )
    team = "확인표 제작은 팀이 담당했습니다."
    achievement = f"{team} {original['result']}"
    role = analysis(
        team_action=team,
        action=original["action"],
        achievement=achievement,
        comment=original["action"],
        competencies=note(C[0], "반려 사유 분류", original["action"]),
    )
    reconfirmed = {**detailed, "team_action": team, "achievement": achievement}
    s = ReviewService(client=client_for(original, detailed, role, reconfirmed))
    s.run(P[0], text=original["action"] + original["result"])
    x = next(iter(s.r.experiences.values()))
    x.asked = ["행동", "결과"]
    s.run(P[0], "confirm")
    assert s.run(C[0], "link", source=P[0]) == "ASK"
    s.run(C[0], text=answer)
    s.run(P[0], "confirm")
    s.run(C[0], "confirm")
    s.run(P[0], text="확인표는 팀이 만들었고 저는 반려 사유 분류만 맡았어요.")
    skill = s.r.entries[C[0]]
    assert not skill.body and skill.turns[-1].action == "ASK"
    assert "전달" in skill.turns[-1].reply
    assert s.r.experiences[x.id].asked == ["행동", "결과", C[0]]
    with pytest.raises(ValueError):
        s.run(C[0], "accept")
    partial = ReviewService(s.r.model_copy(deep=True), s.ai)
    assert partial.run(C[0], "skip") == "PARTIAL"
    assert "전달" not in partial.r.entries[C[0]].body
    partial.run(C[0], "accept")
    s.run(C[0], text=answer)
    assert "팀이 담당" in s.r.entries[P[0]].achievement
    assert original["result"] in s.r.entries[P[0]].achievement
    for key in (P[0], C[0]):
        assert "전달" in s.r.entries[key].body
        s.run(key, "confirm")


def test_split_memo_returns_three_grounded_cases(caplog):
    caplog.set_level("INFO", logger="review_chatbot.ai.llm")
    memo = (
        "가상 하늘빛 우체국 상반기 업무 메모\n"
        "- 증빙 목록 대조: 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음\n"
        "- 반품 표식 정비: 회수 기록과 보관 표식을 통일해 오배송을 줄임\n"
        "- 비품 위치 확인: 창고 선반 라벨 위치만 메모함"
    )
    payload = {
        "cases": [
            {
                "title": "증빙 목록 대조",
                "situation": "증빙 목록 대조",
                "task": "",
                "team_action": "",
                "action": "신청서와 증빙 40건을 대조",
                "result": "누락 3건을 사전에 찾음",
                "goal": "",
                "actual": "",
                "unit": "",
                "source_quote": "- 증빙 목록 대조: 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음",
            },
            {
                "title": "반품 표식 정비",
                "situation": "반품 표식 정비",
                "task": "",
                "team_action": "",
                "action": "회수 기록과 보관 표식을 통일",
                "result": "오배송을 줄임",
                "goal": "",
                "actual": "",
                "unit": "",
                "source_quote": "- 반품 표식 정비: 회수 기록과 보관 표식을 통일해 오배송을 줄임",
            },
            {
                "title": "비품 위치 확인",
                "situation": "비품 위치 확인",
                "task": "",
                "team_action": "",
                "action": "창고 선반 라벨 위치만 메모함",
                "result": "",
                "goal": "",
                "actual": "",
                "unit": "",
                "source_quote": "- 비품 위치 확인: 창고 선반 라벨 위치만 메모함",
            },
        ],
        "reject": False,
    }
    ai = client_for(payload)
    result = ai.split_memo(memo)

    assert len(result.cases) == 3
    assert [c.title for c in result.cases] == [
        "증빙 목록 대조",
        "반품 표식 정비",
        "비품 위치 확인",
    ]
    assert ai.usage["attempts"] == 1
    assert "purpose=split" in caplog.text
    assert "test-only" not in caplog.text
    assert "하늘빛" not in caplog.text


def test_split_memo_empty_and_no_task_memo():
    ai = client_for({"cases": [], "reject": False})
    assert ai.split_memo("   \n  ").cases == []
    assert ai.usage["attempts"] == 0

    no_task_memo = "2026년 가상 메모\n회의실 예약 확인 필요\n점심 식사 장소 공유"
    result = ai.split_memo(no_task_memo)
    assert result.cases == []
    assert result.reject is False
    assert ai.usage["attempts"] == 1


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"cases": [], "reject": True},
        {
            "cases": [
                {
                    "title": "증빙 목록 대조",
                    "action": "신청서 99건을 대조함",
                    "source_quote": "- 증빙 목록 대조: 신청서 40건을 대조함",
                }
            ],
            "reject": False,
        },
        {
            "cases": [
                {
                    "title": "증빙 목록 대조",
                    "result": "달성률 73%",
                    "source_quote": "- 증빙 목록 대조: 신청서 40건을 대조함",
                }
            ],
            "reject": False,
        },
        {
            "cases": [
                {
                    "title": "증빙 목록 대조",
                    "action": "신청서 40건을 대조함",
                    "source_quote": "원문에 없는 문장",
                }
            ],
            "reject": False,
        },
        {
            "cases": [
                {
                    "title": "증빙 목록 대조",
                    "result": "A등급으로 평가됨",
                    "source_quote": "- 증빙 목록 대조: 신청서 40건을 대조함",
                }
            ],
            "reject": False,
        },
        {},
    ],
)
def test_split_memo_rejects_ungrounded_or_forbidden_output(bad_payload):
    memo = "- 증빙 목록 대조: 신청서 40건을 대조함"
    ai = client_for(bad_payload)
    with pytest.raises((ValueError, ProviderError)):
        ai.split_memo(memo)


@pytest.mark.parametrize(
    "cells", [{"goal": "40", "actual": "20", "unit": "건"}, {"goal": "40", "unit": "명"}]
)
def test_split_memo_empties_goal_cells_not_in_the_memo(cells):
    memo = "- 증빙 목록 대조: 신청서 40건을 대조함"
    case = {"title": "증빙 목록 대조", "source_quote": memo, **cells}
    got = client_for({"cases": [case], "reject": False}).split_memo(memo).cases[0]
    assert (got.goal, got.actual, got.unit) == ("", "", "")


def test_split_memo_blocks_mask_before_transport():
    ai = client_for({"cases": [], "reject": False})
    with pytest.raises(ValueError, match="민감정보"):
        ai.split_memo("- 정산 대조: [가상계좌-9012] 입금 확인")
    assert ai.usage["attempts"] == 0


def test_split_memo_returns_shortfall_goal_actual_unit():
    memo = "- 설명회 참석자 모집: 목표 30명 중 22명만 참석해 미달했으나 사전 리마인드를 적용함"
    ai = client_for(
        {
            "cases": [
                {
                    "title": "설명회 참석자 모집",
                    "situation": "설명회 참석자 모집",
                    "action": "사전 리마인드를 적용함",
                    "result": "목표 30명 중 22명만 참석해 미달했으나",
                    "goal": "30",
                    "actual": "22",
                    "unit": "명",
                    "source_quote": memo,
                }
            ],
            "reject": False,
        }
    )
    result = ai.split_memo(memo)
    assert len(result.cases) == 1
    case = result.cases[0]
    assert (case.goal, case.actual, case.unit) == ("30", "22", "명")


def test_import_allows_multiple_tasks_while_chat_still_rejects():
    memo = (
        "가상 하늘빛 우체국 상반기 업무 메모\n"
        "- 증빙 목록 대조: 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음\n"
        "- 반품 표식 정비: 회수 기록과 보관 표식을 통일해 오배송을 줄임\n"
        "- 비품 위치 확인: 창고 선반 라벨 위치만 메모함"
    )
    split_payload = {
        "cases": [
            {
                "title": "증빙 목록 대조",
                "situation": "증빙 목록 대조",
                "task": "",
                "team_action": "",
                "action": "신청서와 증빙 40건을 대조",
                "result": "누락 3건을 사전에 찾음",
                "goal": "",
                "actual": "",
                "unit": "",
                "source_quote": "- 증빙 목록 대조: 신청서와 증빙 40건을 대조해 누락 3건을 사전에 찾음",
            },
            {
                "title": "반품 표식 정비",
                "situation": "반품 표식 정비",
                "task": "",
                "team_action": "",
                "action": "회수 기록과 보관 표식을 통일",
                "result": "오배송을 줄임",
                "goal": "",
                "actual": "",
                "unit": "",
                "source_quote": "- 반품 표식 정비: 회수 기록과 보관 표식을 통일해 오배송을 줄임",
            },
            {
                "title": "비품 위치 확인",
                "situation": "비품 위치 확인",
                "task": "",
                "team_action": "",
                "action": "창고 선반 라벨 위치만 메모함",
                "result": "",
                "goal": "",
                "actual": "",
                "unit": "",
                "source_quote": "- 비품 위치 확인: 창고 선반 라벨 위치만 메모함",
            },
        ],
        "reject": False,
    }
    s_import = ReviewService(client=client_for(split_payload))
    assert s_import.run(P[0], "import", memo) == "IMPORT"
    imports = s_import.imports_view()
    assert len(imports) == 3
    assert [item["slot"] for item in imports] == [P[0], P[1], "사용 안 함"]
    assert s_import.r.entries[P[0]].title == "증빙 목록 대조"
    assert s_import.r.entries[P[0]].body
    assert s_import.r.entries[P[1]].title == "반품 표식 정비"
    assert s_import.r.entries[P[1]].body

    s_chat = ReviewService(client=client_for(analysis(multiple=True)))
    with pytest.raises(ValueError, match="먼저 작성"):
        s_chat.run(P[0], text="자산 실사와 채용 면접을 진행했습니다.")


def test_shortfall_extract_flow_and_questions():
    t1 = "가상 하늘빛 우체국 안내 설명회 참석자 모집 목표가 40명이었는데 실제 참석자는 28명이었습니다."
    t2 = "원인은 행사 일주일 전에만 공지를 올려 일정 조율이 어려웠던 점이었습니다."
    t3 = "제가 참석 대상자에게 사전 안내를 재발송하고 미응답자에게 개별 연락을 했습니다."
    t4 = "다음 분기에는 행사 3주 전부터 사전 신청 안내를 발송하겠습니다."

    base = {
        "situation": "가상 하늘빛 우체국 안내 설명회 참석자 모집",
        "task": "",
        "action": "",
        "result": "",
        "conflict": False,
        "multiple": False,
        "reject": False,
        "competencies": {},
        "title": "안내 설명회 모집 개선",
        "achievement": "",
        "comment": "",
        "feedback": "목표와 실적, 미달 원인을 확인했습니다.",
        "goal": "40",
        "actual": "28",
        "unit": "명",
        "cause": "",
        "response": "",
        "empty_response": False,
        "plan": "",
    }
    answers = iter(
        [
            base,
            {**base, "cause": t2},
            {**base, "cause": t2, "response": t3},
            {
                **base,
                "cause": t2,
                "response": t3,
                "plan": t4,
                "comment": f"{t2} {t3} {t4}",
                "achievement": t2,
            },
        ]
    )
    seen_previous = []

    def handler(req):
        sent = FAKE.sent(req)
        schema_props = sent.schema["properties"]
        for field in (
            "goal",
            "actual",
            "unit",
            "cause",
            "response",
            "empty_response",
            "plan",
        ):
            assert field in schema_props
        seen_previous.append(json.loads(sent.text)["previous"])
        return response(next(answers))

    ai = LLMClient(
        Settings(provider=FAKE.provider.name, key="test-only", retries=1),
        httpx.MockTransport(handler),
    )
    s = ReviewService(client=ai)
    actions = [s.run(P[0], text=t) for t in (t1, t2, t3, t4)]
    assert actions == ["ASK", "ASK", "ASK", "DRAFT"]
    assert len(seen_previous) == 4
    for field in (
        "goal",
        "actual",
        "unit",
        "cause",
        "response",
        "empty_response",
        "plan",
    ):
        assert field in seen_previous[0]
    assert seen_previous[1]["goal"] == "40"
    assert seen_previous[1]["actual"] == "28"
    assert seen_previous[1]["unit"] == "명"

    entry = s.r.entries[P[0]]
    exp = s.r.experiences[entry.source]
    assert exp.asked == ["원인", "대응", "계획"]
    assert (exp.goal, exp.actual, exp.unit) == ("40", "28", "명")
    assert exp.task == ""
    assert exp.cause == t2
    assert exp.response == t3
    assert exp.empty_response is False
    assert exp.plan == t4
    assert entry.quality == "SUFFICIENT"
    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"


def test_shortfall_empty_response_flow():
    t1 = "가상 솔바람 전시장 점검 체크리스트 완료 목표는 20회였는데 실제 완료는 14회였습니다."
    t2 = "원인은 전시 교대 일정이 잦아 점검 시간 확보가 어려웠기 때문입니다."
    t3 = "따로 시도한 일은 없어요."
    t4 = "다음 달부터는 교대 직후 10분 점검 시간을 고정으로 배정하겠습니다."

    base = {
        "situation": "가상 솔바람 전시장 점검 체크리스트 완료",
        "task": "",
        "action": "",
        "result": "",
        "conflict": False,
        "multiple": False,
        "reject": False,
        "competencies": {},
        "title": "전시장 점검 개선",
        "achievement": "",
        "comment": "",
        "feedback": "목표 미달 원인과 계획을 확인했습니다.",
        "goal": "20",
        "actual": "14",
        "unit": "회",
        "cause": "",
        "response": "",
        "empty_response": False,
        "plan": "",
    }
    s = ReviewService(
        client=client_for(
            base,
            {**base, "cause": t2},
            {**base, "cause": t2, "response": "", "empty_response": True},
            {
                **base,
                "cause": t2,
                "response": "",
                "empty_response": True,
                "plan": t4,
            },
        )
    )
    actions = [s.run(P[0], text=t) for t in (t1, t2, t3, t4)]
    assert actions == ["ASK", "ASK", "ASK", "DRAFT"]
    entry = s.r.entries[P[0]]
    exp = s.r.experiences[entry.source]
    assert exp.empty_response is True
    assert exp.response == ""
    assert entry.quality == "SUFFICIENT"
    assert "따로 시도한" not in entry.body
    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"


@pytest.mark.parametrize(
    "bad_updates",
    [
        {"goal": "99"},
        {"unit": "건"},
        {"cause": "달성률 75%로 미달했습니다."},
        {"goal": "S등급"},
        {"unit": "010-1234-5678"},
    ],
)
def test_shortfall_rejects_invalid_or_ungrounded_fields(bad_updates):
    fields = {
        "action": "",
        "result": "",
        "achievement": "",
        "comment": "",
        "competencies": {},
        "goal": "40",
        "actual": "28",
        "unit": "명",
        **bad_updates,
    }
    s = ReviewService(client=blocked_twice(analysis(**fields)))
    assert_only_answer_kept(s, "목표 40명 → 실제 28명")


def test_shortfall_rejects_response_marked_as_empty():
    bad = analysis(empty_response=True, response="개별 연락했습니다.")
    s = ReviewService(client=client_for(bad))
    before = s.r.model_dump()
    with pytest.raises(ValueError):
        s.run(P[0], text="목표 40명 → 실제 28명")
    assert s.r.model_dump() == before


SHF_T1 = "가상 하늘빛 우체국 안내 설명회 참석자 모집 목표가 40명이었는데 실제 참석자는 28명이었습니다."
SHF_T2 = "원인은 행사 일주일 전에만 공지를 올려 일정 조율이 어려웠던 점이었습니다."
SHF_T3 = "제가 참석 대상자에게 사전 안내를 재발송하고 미응답자에게 개별 연락을 했습니다."
SHF_T4 = "다음 분기에는 행사 3주 전부터 사전 신청 안내를 발송하겠습니다."


def shortfall_analysis(**updates):
    return analysis(
        **{
            "situation": "가상 하늘빛 우체국 안내 설명회 참석자 모집",
            "action": "",
            "result": "",
            "competencies": {},
            "title": "안내 설명회 참석자 모집",
            "achievement": "",
            "comment": "",
            "feedback": "목표와 실적을 확인했습니다.",
            "goal": "40",
            "actual": "28",
            "unit": "명",
            "cause": "",
            "response": "",
            "empty_response": False,
            "plan": "",
            **updates,
        }
    )


def test_shortfall_draft_uses_fields_not_model_comment():
    done = {"cause": SHF_T2, "response": SHF_T3, "plan": SHF_T4}
    s = ReviewService(
        client=client_for(
            shortfall_analysis(),
            shortfall_analysis(cause=SHF_T2),
            shortfall_analysis(cause=SHF_T2, response=SHF_T3),
            shortfall_analysis(
                **done,
                comment="목표를 성공적으로 달성했습니다.",
                achievement="목표를 성공적으로 달성했습니다.",
            ),
        )
    )
    actions = [s.run(P[0], text=t) for t in (SHF_T1, SHF_T2, SHF_T3, SHF_T4)]
    assert actions == ["ASK", "ASK", "ASK", "DRAFT"]
    e = s.r.entries[P[0]]
    assert e.title == "안내 설명회 참석자 모집"
    assert "성공적" not in e.body and "성공적" not in e.achievement
    assert e.achievement == (
        "가상 하늘빛 우체국 안내 설명회 참석자 모집 목표 40명 대비 실적은 28명에 그쳐"
        " 목표에 미치지 못했습니다."
    )
    labels = [seg["label"] for seg in s.draft_segments(P[0])]
    assert labels == ["목표·실적", "원인", "대응", "계획"]
    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"


def test_shortfall_empty_response_draft_has_no_response_segment():
    empty = {"cause": SHF_T2, "response": "", "empty_response": True}
    s = ReviewService(
        client=client_for(
            shortfall_analysis(),
            shortfall_analysis(cause=SHF_T2),
            shortfall_analysis(**empty),
            shortfall_analysis(**empty, plan=SHF_T4),
        )
    )
    for t in (SHF_T1, SHF_T2, "따로 시도한 일은 없어요.", SHF_T4):
        s.run(P[0], text=t)
    labels = [seg["label"] for seg in s.draft_segments(P[0])]
    assert labels == ["목표·실적", "원인", "계획"]
    assert "따로 시도한" not in s.r.entries[P[0]].body


def capturing_client(*answers):
    """요청의 지침을 기록하는 MockTransport 클라이언트입니다. 외부 전송은 없습니다."""
    queue = iter(answers)
    sent = []

    def handler(req):
        sent.append(FAKE.sent(req).system)
        return response(next(queue))

    ai = LLMClient(
        Settings(provider=FAKE.provider.name, key="test-only", retries=0),
        httpx.MockTransport(handler),
    )
    return ai, sent


def downward_service(ai):
    s = ReviewService(client=ai)
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", "하향 1차")
    return s


def test_downward_sends_downward_prompts_and_keeps_self_prompt():
    from review_chatbot.ai.prompts import (
        DOWNWARD_EXTRACT,
        DOWNWARD_OVERALL,
        DOWNWARD_REVISE,
        DOWNWARD_SYSTEM,
        SYSTEM,
    )

    action = "피평가자는 반납 기록을 대조했습니다."
    a = analysis(
        situation="가상 대여 장부 반납 누락",
        action="반납 기록을 대조했습니다.",
        result="누락 항목을 찾았습니다.",
        achievement="누락 항목을 찾았습니다.",
        comment=action,
        competencies=note(C[1], "기록 대조", action),
        feedback="확인 방법을 보완하면 좋습니다.",
    )
    ai, sent = capturing_client(
        a,
        {"body": "피평가자는 반납 기록을 직접 대조했습니다.", "reason": "주어를 유지했습니다."},
        {"body": action + " 누락 항목을 찾았습니다."},
    )
    s = downward_service(ai)
    s.run(P[0], text="피평가자가 반납 기록을 대조해 누락 항목을 찾았습니다.")
    assert s.r.entries[P[0]].body == action
    s.run(P[0], "revise")
    s.run(P[0], "apply")
    s.run(P[0], "confirm")
    s.run(C[1], "link", source=P[0])
    s.run(C[1], "confirm")
    s.run(O, "overall")
    assert all(t.startswith(DOWNWARD_SYSTEM) for t in sent)
    assert DOWNWARD_EXTRACT in sent[0]
    assert DOWNWARD_REVISE in sent[1]
    assert DOWNWARD_OVERALL in sent[2]
    self_ai, self_sent = capturing_client(analysis())
    ReviewService(client=self_ai).run(P[0], text="결산 때 제가 원인을 분석해서 누락을 발견했습니다.")
    assert self_sent[0].startswith(SYSTEM) and "하향 평가" not in self_sent[0]


@pytest.mark.parametrize(
    "updates",
    [
        {"comment": "제가 원인을 분석했습니다."},
        {"comment": "피평가자는 성실한 사람입니다. 원인을 분석했습니다."},
        {"feedback": "피평가자는 태도가 좋습니다."},
        {"achievement": "B등급 수준으로 평가했습니다."},
    ],
)
def test_downward_rejects_self_voice_trait_and_grade(updates):
    s = downward_service(blocked_twice(analysis(**updates)))
    assert_only_answer_kept(s, "피평가자가 결산 원인을 분석해 누락을 발견했습니다.")


def test_split_memo_carries_shortfall_cause_response_plan():
    """#95: 분할 응답 스키마에 cause·response·plan이 있고, import가 그대로 사례에 옮긴다."""
    from review_chatbot.ai.schemas import SplitResult

    props = SplitResult.model_json_schema()["$defs"]["SplitCase"]["properties"]
    assert {"cause", "response", "plan"} <= set(props)

    memo = (
        "- 설명회 참석자 모집: 목표 30명 중 22명만 참석해 미달했으나, "
        "일정 공지가 늦은 원인을 파악하고 사전 리마인드를 적용함"
    )
    payload = {
        "cases": [
            {
                "title": "설명회 참석자 모집",
                "situation": "설명회 참석자 모집",
                "action": "일정 공지가 늦은 원인을 파악하고 사전 리마인드를 적용함",
                "result": "목표 30명 중 22명만 참석해 미달했으나",
                "goal": "30",
                "actual": "22",
                "unit": "명",
                "cause": "일정 공지가 늦은 원인을 파악함",
                "response": "사전 리마인드를 적용함",
                "plan": "",
                "source_quote": memo,
            }
        ],
        "reject": False,
    }
    s = ReviewService(client=client_for(payload))
    assert s.run(P[0], "import", memo) == "IMPORT"
    item = s.imports_view()[0]
    assert item["missing_fields"] == ["계획"]
    x = s.r.experiences[item["id"]]
    assert (x.cause, x.response, x.plan) == (
        "일정 공지가 늦은 원인을 파악함",
        "사전 리마인드를 적용함",
        "",
    )
    assert x.evidence_sources["cause"] == "memo"


def test_split_memo_rejects_ungrounded_shortfall_fields():
    memo = "- 설명회 참석자 모집: 목표 30명 중 22명만 참석해 미달했으나, 사전 리마인드를 적용함"
    case = {
        "title": "설명회 참석자 모집",
        "goal": "30",
        "actual": "22",
        "unit": "명",
        "response": "참석자 99명에게 리마인드를 적용함",
        "source_quote": memo,
    }
    ai = client_for({"cases": [case], "reject": False})
    with pytest.raises((ValueError, ProviderError)):
        ai.split_memo(memo)


def test_split_memo_accepts_stage_like_other_calls():
    """하향 단계 붙여넣기도 같은 호출 형태(stage 키워드)를 받습니다(#106)."""
    ai = client_for({"cases": [], "reject": False})
    assert ai.split_memo("   \n  ", stage="하향 1차").cases == []
    assert ai.usage["attempts"] == 0


def drafted(a):
    s = ReviewService(client=client_for(a))
    s.run(P[0], text=a["action"] + a["result"])
    return s


@pytest.mark.parametrize("key", C)
def test_every_competency_is_recommended_and_drafted(key):
    comment = f"{key} 기준에 맞게 원인을 분석했습니다."
    s = drafted(analysis(competencies=note(key, "원인 분석", comment)))
    x = next(iter(s.r.experiences.values()))
    assert s.ai.recommend_competencies(x) == [key]
    s.run(P[0], "confirm")
    s.run(key, "link", source=P[0])
    assert s.r.entries[key].body == comment


def test_ungrounded_number_in_any_competency_is_rejected():
    a = analysis(competencies=note(C[2], "공유", "99건을 팀에 공유했습니다."))
    s = ReviewService(client=blocked_twice(a))
    assert_only_answer_kept(s, a["action"] + a["result"])


def test_count_correction_updates_every_competency():
    a = analysis(
        action="전표와 증빙을 대조했습니다.",
        result="중복 전표 2건을 발견했습니다.",
        comment="중복 전표 2건을 발견했습니다.",
        achievement="중복 전표 2건 발견",
        competencies={
            **note(C[1], "중복 전표 2건 대조", "중복 전표 2건을 대조했습니다."),
            **note(C[4], "후속 확인", "중복 전표 2건을 확인했습니다."),
        },
    )
    s = ReviewService(client=client_for(a, corrected(a)))
    s.run(P[0], text=a["action"] + a["result"])
    s.run(P[0], text="중복 전표는 2건이 아니라 1건입니다.")
    notes = next(iter(s.r.experiences.values())).analysis.competencies
    assert notes[C[1]].reason == "중복 전표 1건 대조"
    assert [n.comment for n in notes.values()] == [
        "중복 전표 1건을 대조했습니다.",
        "중복 전표 1건을 확인했습니다.",
    ]


@pytest.mark.parametrize("key", C)
def test_reason_without_comment_is_rejected(key):
    s = ReviewService(client=client_for(analysis(competencies=note(key, "근거"))))
    before = s.r.model_dump()
    with pytest.raises(ProviderError):
        s.run(P[0], text="결산 때 제가 원인을 분석해서 누락을 발견했습니다.")
    assert s.r.model_dump() == before


def test_unknown_competency_is_not_recommended():
    s = drafted(
        analysis(
            competencies={
                **note("없는역량", "근거", "원인을 분석했습니다."),
                **note(C[2], "공유", "원인을 분석했습니다."),
            }
        )
    )
    x = next(iter(s.r.experiences.values()))
    assert s.ai.recommend_competencies(x) == [C[2]]


def test_empty_or_unknown_competency_notes_do_not_invalidate_confirmed():
    a = analysis(competencies={})
    b = analysis(competencies={**note(C[0]), **note("없는역량", "근거", "문안")})
    s = ReviewService(client=client_for(a, b))
    s.run(P[0], text=a["action"] + a["result"])
    s.run(P[0], "confirm")
    before = next(iter(s.r.experiences.values()))
    s.run(P[0], text=a["action"])
    assert s.ai.usage["attempts"] == 2
    after = next(iter(s.r.experiences.values()))
    assert after.revision == before.revision


TEAM = "안내문 인쇄는 팀이 맡았습니다."


def test_team_action_comes_from_the_answer():
    a = analysis(team_action=TEAM, achievement=f"{TEAM} 누락을 발견했습니다.")
    s = drafted(a)
    assert next(iter(s.r.experiences.values())).team_action == TEAM
    assert s.r.entries[P[0]].achievement == a["achievement"]


@pytest.mark.parametrize(
    "first, text",
    [
        ({"action": "반려 사유를 분류했습니다."}, "확인표는 팀이 만들었고 저는 반려 사유 분류만 맡았어요."),
        ({"result": "중복 전표 2건을 발견했습니다.", "achievement": ""}, "중복 전표는 2건이 아니라 1건입니다."),
        ({}, "확인표는 팀이 만들었습니다."),
    ],
)
def test_answer_is_not_rewritten_by_sentence_rules(first, text):
    answer = analysis(
        team_action=TEAM,
        action="서류를 정리했습니다.",
        result="빠진 서류를 찾았습니다.",
        achievement=f"{TEAM} 빠진 서류를 찾았습니다.",
        comment="서류를 정리했습니다.",
    )
    s = ReviewService(client=client_for(analysis(**first), answer))
    s.run(P[0], text="결산 때 반려 사유와 중복 전표 2건을 확인했습니다.")
    s.run(P[0], text=text)
    x, e = next(iter(s.r.experiences.values())), s.r.entries[P[0]]
    assert (x.team_action, x.action, x.result) == (TEAM, answer["action"], answer["result"])
    assert (e.body, e.achievement) == (answer["comment"], answer["achievement"])


def test_lead_rule_does_not_fill_an_empty_action():
    empty = analysis(action="", result="", competencies={}, title="", achievement="", comment="")
    for answer, code in ((empty, "ASK"), (analysis(conflict=True), "PARTIAL")):
        s = ReviewService(client=client_for(answer))
        s.run(P[0], "role", "직책자")
        assert s.run(P[0], text="제가 업무 순서를 조율했습니다.") == code
        assert next(iter(s.r.experiences.values())).action == ""


@pytest.mark.parametrize("stage", ["셀프 평가", "하향 1차"])
def test_split_sends_the_prompt_of_the_stage(stage):
    from review_chatbot.ai.prompts import DOWNWARD_SYSTEM, SYSTEM

    ai, sent = capturing_client({"cases": [], "reject": False})
    ai.split_memo("가상 메모", stage=stage)
    downward = stage != "셀프 평가"
    assert sent[0].startswith(DOWNWARD_SYSTEM if downward else SYSTEM)
    assert ("개인 수행은 action에" in sent[0]) is not downward


def test_repeated_records_become_one_case():
    memo = "- 4월 반납함 점검 12회\n- 5월 20일 팀 회식\n- 5월 반납함 점검 9회"
    quote = "- 4월 반납함 점검 12회\n- 5월 반납함 점검 9회"
    case = {
        "title": "반납함 점검",
        "situation": "4월부터 5월까지 반납함 점검",
        "action": "4월 반납함 점검 12회, 5월 반납함 점검 9회",
        "source_quote": quote,
    }
    result = client_for({"cases": [case], "reject": False}).split_memo(memo)
    assert [c.source_quote for c in result.cases] == [quote]


MEMO = (
    "- 신청서 점검: 제가 신청서 40건을 점검해 누락 3건을 찾았습니다.\n"
    "- 안내문 정비: 인쇄는 팀이 맡았고 제가 안내문 문구를 고쳤습니다.\n"
    "- 비품 정리: 제가 선반 라벨을 붙였습니다."
)
TASKS = {
    "신청서 점검": "신청서 40건을 점검",
    "안내문 정비": "안내문 문구를 고침",
    "비품 정리": "선반 라벨을 붙임",
}


def task_answer(title, action, skill, **updates):
    return analysis(
        **{
            "situation": title,
            "title": title,
            "action": action,
            "result": "",
            "achievement": "",
            "comment": action,
            "competencies": note(skill, title, action),
            **updates,
        }
    )


CHECK = task_answer(
    "신청서 점검",
    "신청서 40건을 점검했습니다.",
    C[1],
    result="누락 3건을 찾았습니다.",
    achievement="누락 3건을 찾았습니다.",
)
# 사용자가 이미 나눈 업무이므로 multiple=True여도 거절하지 않습니다.
NOTICE = task_answer(
    "안내문 정비",
    "안내문 문구를 고쳤습니다.",
    C[2],
    team_action=TEAM,
    achievement=TEAM,
    multiple=True,
)
SHELF = task_answer("비품 정리", "선반 라벨을 붙였습니다.", C[4])


def imported(*answers):
    cases = [
        {"title": t, "situation": t, "action": a, "source_quote": line}
        for (t, a), line in zip(TASKS.items(), MEMO.splitlines(), strict=True)
    ]
    s = ReviewService(client=client_for({"cases": cases, "reject": False}, *answers))
    s.run(P[0], "import", MEMO)
    assert s.pending_analysis() == P
    return s


def task_id(s, title):
    return next(i["id"] for i in s.imports_view() if i["title"] == title)


@pytest.mark.parametrize("heading", ["가상 종이공방 하반기 업무 기록"])
def test_period_above_the_work_is_grounded_for_split_and_analysis(heading):
    """제목 줄의 기간은 나누기와 업무별 분석에서 모두 근거입니다(#276).

    목표 줄의 기간(#280)은 test_goal_performance.py에서 봅니다."""
    line = MEMO.splitlines()[0]
    case = {
        "title": "신청서 점검",
        "situation": "하반기 신청서 점검",
        "action": "신청서 40건을 점검",
        "source_quote": line,
    }
    body = "하반기에 신청서 40건을 점검했습니다."
    answer = {**CHECK, "situation": "하반기 신청서 점검", "comment": body}
    s = ReviewService(client=client_for({"cases": [case], "reject": False}, answer))
    s.run(P[0], "import", f"{heading}\n{line}")
    s.run(P[0], "analyze")
    assert s.r.entries[P[0]].body == body


def test_imported_tasks_are_analyzed_one_by_one():
    s = imported(CHECK, NOTICE)
    s.run(P[0], "analyze")
    assert s.pending_analysis() == [P[1]]
    s.run(P[1], "analyze")
    assert s.pending_analysis() == []
    first, second = (s.r.experiences[s.r.entries[p].source] for p in P)
    assert s.ai.recommend_competencies(first) == [C[1]]
    assert s.r.entries[P[0]].body == CHECK["comment"]
    assert s.evidence_sources(P[0]) == {k: "memo" for k in ("situation", "action", "result")}
    assert (second.team_action, s.r.entries[P[1]].achievement) == (TEAM, TEAM)


@pytest.mark.parametrize("bad", [400, {**CHECK, "result": "누락 99건을 찾았습니다."}])
def test_failed_analysis_keeps_split_and_can_be_retried(bad):
    # 사실 검사에 막힌 답은 한 번 다시 묻습니다.
    s = imported(*([bad] if bad == 400 else [bad, bad]), NOTICE, CHECK)
    before = s.r.model_copy(deep=True)
    with pytest.raises((ProviderError, ValueError)):
        s.run(P[0], "analyze")
    assert s.r == before
    s.run(P[1], "analyze")
    assert s.pending_analysis() == [P[0]]
    s.run(P[0], "analyze")
    assert s.pending_analysis() == []


def test_only_new_tasks_are_analyzed_after_reassigning():
    s = imported(CHECK, NOTICE, SHELF)
    for p in P:
        s.run(p, "analyze")
    s.run(P[1], "assign", source=task_id(s, "신청서 점검"))
    assert s.pending_analysis() == []
    assert s.r.entries[P[1]].body == CHECK["comment"]
    attempts = s.ai.usage["attempts"]
    s.run(P[1], "analyze")
    assert s.ai.usage["attempts"] == attempts
    s.run(P[0], "assign", source=task_id(s, "비품 정리"))
    assert s.pending_analysis() == [P[0]]
    s.run(P[0], "analyze")
    assert s.pending_analysis() == []
    assert s.ai.usage["attempts"] == attempts + 1


def test_merged_conflict_is_explained_and_resolved_by_an_answer():
    s = imported(CHECK, analysis(conflict=True), CHECK)
    s.run(P[0], "analyze")
    s.run(P[0], "merge", task_id(s, "비품 정리"), task_id(s, "신청서 점검"))
    assert s.pending_analysis() == P
    s.run(P[0], "analyze")
    assert s.pending_analysis() == P
    assert "수치가 충돌합니다" in s.r.entries[P[0]].turns[-1].reply
    with pytest.raises(ValueError):
        s.run(P[0], "accept")
    s.run(P[0], text="신청서 40건을 점검했습니다.")
    assert s.pending_analysis() == [P[1]]
    assert s.r.entries[P[0]].body == CHECK["comment"]


def test_conflict_reopens_and_merge_analyzes_again():
    s = imported(analysis(conflict=True), CHECK)
    s.run(P[0], "accept")
    s.run(P[0], "analyze")
    assert s.r.entries[P[0]].status == "NEEDS_REVIEW"
    s.run(P[0], "merge", task_id(s, "비품 정리"), task_id(s, "신청서 점검"))
    s.run(P[0], "analyze")
    assert not s.r.experiences[s.r.entries[P[0]].source].conflict
    assert s.r.entries[P[0]].body == CHECK["comment"]


def test_late_analysis_reopens_a_confirmed_performance():
    s = imported(CHECK)
    s.run(P[0], "accept")
    s.run(P[0], "analyze")
    assert s.r.entries[P[0]].status == "NEEDS_REVIEW"


def test_analysis_does_not_copy_the_first_opinion():
    opinion = "신청서 처리 절차를 새로 정리해 업무 흐름을 바꿨습니다."
    memo = "- 신청서 점검: 피평가자가 신청서를 점검했습니다."
    case = {
        "title": "신청서 점검",
        "situation": "신청서 점검",
        "action": "신청서를 점검했습니다.",
        "source_quote": memo,
    }
    copied = task_answer(
        "신청서 점검",
        "신청서를 점검했습니다.",
        C[1],
        situation=opinion,
        comment="피평가자는 신청서를 점검했습니다.",
    )
    ai, _ = capturing_client({"cases": [case], "reject": False}, copied, copied)
    s = downward_service(ai)
    s.run(P[0], "stage", "하향 2차")
    s.run(P[0], "reference", opinion)
    s.run(P[0], "import", memo)
    before = s.r.model_copy(deep=True)
    with pytest.raises(ValueError, match="1차 의견"):
        s.run(P[0], "analyze")
    assert s.r == before
