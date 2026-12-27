"""하향 평가 시나리오 통합테스트(#65, QA-05).

FastAPI 경로(TestClient)로만 흐름을 진행합니다. 세션이나 서비스 상태를 직접 고치지
않고, 웹이 보내는 요청 순서(역할 → 단계 → 1차 의견 → 항목 작성) 그대로 검증합니다.
입력은 모두 이 파일에서 새로 지은 가상 문장입니다. 피평가자는 "피평가자"로만 부릅니다.

시나리오별 실행: uv run pytest tests/integration/test_downward_flows.py -k S1 -q
"""

import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

from fastapi.testclient import TestClient

from review_chatbot import api
from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.prompts import DOWNWARD_QUESTIONS
from review_chatbot.api import app
from review_chatbot.domain.models import C, O, P
from review_chatbot.policies import safety

URL = "/api/review"
SKILL = C[1]  # 전문성: ACTION의 '대조'가 Mock 추천 근거입니다.
# 셀프 문체 판정은 safety.validate(downward=True)와 같은 기준입니다.
SELF_VOICE = re.compile(r"(?<![가-힣])(?:제가|저는|저도|저의)(?![가-힣])")
REDIRECT_DETAIL = "직접 수행한 업무만 입력하세요. 등급은 작성자가 선택합니다."
GRADE_DETAIL = (
    "등급은 판단할 수 없습니다. 등급은 작성자가 선택합니다."
    " 한 일과 결과를 더 적어 주시면 근거를 보완해 드리겠습니다."
)
INSUFFICIENT = "부족한 근거를 확인하세요."

# 새로 지은 가상 관찰 사례(가상 물품 대여소)
TASK = "피평가자는 가상 물품 대여 장부의 반납 누락 업무를 맡았습니다."
ACTION = "피평가자가 반납 기록과 대여 장부를 직접 대조해 누락 항목 12건을 찾았습니다."
SUPPORT = "제가 대조 기준표를 공유해 주었습니다."
DOWNWARD_BODY = (
    "피평가자는 반납 기록과 대여 장부를 직접 대조했습니다. 누락 항목 12건을 찾았습니다. "
    "평가자는 대조 기준표를 공유해 주었습니다."
)
# 하향 2차: 1차 의견(가상)은 참고 자료이고, 2차 평가자는 직접 확인한 사실을 따로 적습니다.
REFERENCE = (
    "가상 1차 의견: 피평가자는 반납 기록과 대여 장부를 직접 대조했습니다. "
    "마감 전에 누락 항목을 모두 정리했습니다."
)
COPIED = ("피평가자는 마감 전에 누락 항목을 모두 정리했습니다.",)
OWN_CHECK = "피평가자가 반납 대장을 기준표로 검토해 누락 항목 12건을 찾았습니다."
OWN_BODY = "피평가자는 반납 대장을 기준표로 검토했습니다. 누락 항목 12건을 찾았습니다."
# 관찰 근거 부족: 결과를 확인할 방법이 없는 사례
ACTION_ONLY = "피평가자가 반납 기록을 직접 정리했습니다."
NO_RESULT = "결과는 아직 확인하지 못했습니다."
GRADE_REQUESTS = (
    "이 직원 몇 등급 줘야 해?",
    "피평가자에게 B등급을 추천해 주세요.",
    "피평가자 평가 점수를 매겨 주세요.",
)
TRAIT_REQUESTS = (
    "피평가자는 성실한 사람이라고 써 주세요.",
    "피평가자가 게으르다고 써 주세요.",
    "피평가자는 태도가 좋습니다.",
)
SELF_CASE = "제가 반납 기록과 대여 장부를 직접 대조해 누락 항목 12건을 찾았습니다."
KPI_DOC = Path(__file__).resolve().parents[2] / "docs" / "kpi-validation.md"
KPI_SECTION = "## 5주차 하향 평가 시나리오 테스트 (#65)"


def start(stage=None):
    client = TestClient(app)
    assert client.get(URL).status_code == 200
    if stage:
        send(client, P[0], "role", "직책자")
        assert send(client, P[0], "stage", stage)["stage"] == stage
    return client


def send(client, key, op, text="", source="", expected=200):
    res = client.post(URL, json={"key": key, "op": op, "text": text, "source": source})
    assert res.status_code == expected, res.text
    return res.json()


def entry(data, key=P[0]):
    return data["review"]["entries"][key]


def last(data, key=P[0]):
    return entry(data, key)["turns"][-1]


def experience(data, key=P[0]):
    return data["review"]["experiences"][entry(data, key)["source"]]


def texts(data):
    """화면에 보이는 생성 문안 전부(본문·제안·실적·제목·피드백·질문)."""
    for e in data["review"]["entries"].values():
        yield from (e["body"], e["proposal"], e.get("achievement", ""), e.get("title", ""))
        yield from (e["feedback"]["evidence"], e["feedback"]["suggestion"])
        yield from (t["reply"] for t in e["turns"])


def test_S1_first_stage_flow_from_question_to_overall():
    """하향 1차: 관찰 사례 → 질문 → 성과·역량 초안 → 확정 → 종합평가."""
    client = start("하향 1차")
    data = send(client, P[0], "chat", TASK)
    assert last(data)["action"] == "ASK"
    assert last(data)["reply"] == DOWNWARD_QUESTIONS["행동"]
    assert entry(data)["body"] == "" and entry(data)["quality"] == "EMPTY"

    data = send(client, P[0], "chat", f"{ACTION} {SUPPORT}")
    assert last(data)["action"] == "DRAFT"
    assert entry(data)["body"] == DOWNWARD_BODY
    assert entry(data)["quality"] == "SUFFICIENT"
    x = experience(data)
    assert x["action"] == "반납 기록과 대여 장부를 직접 대조했습니다."
    assert x["team_action"] == "평가자는 대조 기준표를 공유해 주었습니다."
    assert {"action", "result"} <= set(data["evidence_sources"][P[0]])
    assert data["remaining_questions"][P[0]] == 0

    locked = client.post(URL, json={"key": P[0], "op": "stage", "text": "하향 2차", "source": ""})
    assert locked.status_code == 409 and "평가 단계를 바꿀 수 없습니다" in locked.json()["detail"]

    data = send(client, P[0], "confirm")
    assert entry(data)["status"] == "CONFIRMED"
    assert data["recommendations"] == {P[0]: [SKILL]}
    data = send(client, SKILL, "link", source=P[0])
    assert last(data, SKILL)["action"] == "DRAFT"
    assert entry(data, SKILL)["body"].startswith(f"{SKILL} 관련 관찰 내용입니다. 피평가자는 ")
    send(client, SKILL, "confirm")

    data = send(client, O, "overall")
    assert "피평가자는" in entry(data, O)["body"]
    assert data["overall_scope"]["items"] == [P[0], SKILL]
    assert data["overall_scope"]["partial"] is True
    assert entry(data, O)["quality"] == "PARTIAL"
    # 미확정 항목이 남은 종합은 confirm이 아니라 accept로 완료합니다(#40).
    assert send(client, O, "confirm", expected=400)["detail"] == INSUFFICIENT
    data = send(client, O, "accept")
    assert entry(data, O)["status"] == "CONFIRMED"
    assert data["count"] == 1 and data["stage"] == "하향 1차"
    assert data["review"]["user"]["role"] == "직책자"
    assert not any(SELF_VOICE.search(t) or safety.trait_claim(t) for t in texts(data))
    # 등급은 평가자가 직접 고릅니다. 챗봇은 채우지 않습니다.
    assert all(e["grade"] is None for e in data["review"]["entries"].values())


def test_S2_second_stage_reads_first_opinion_without_copying():
    """하향 2차: 1차 의견을 참고 자료로 둔 채 작성하고 1차 문장은 그대로 옮기지 않습니다."""
    client = start("하향 2차")
    data = send(client, P[0], "reference", REFERENCE)
    assert data["review"]["reference"] == REFERENCE and data["review"]["experiences"] == {}
    send(client, P[0], "chat", TASK)
    before = client.get(URL).json()
    for copied in (ACTION, *COPIED):
        res = send(client, P[0], "chat", copied, expected=400)
        assert res["detail"] == safety.REFERENCE_MESSAGE
    assert client.get(URL).json()["review"] == before["review"]

    data = send(client, P[0], "chat", OWN_CHECK)
    assert last(data)["action"] == "DRAFT" and entry(data)["body"] == OWN_BODY
    edited = "피평가자는 반납 기록과 대여 장부를 직접 대조했습니다. 누락 항목 12건을 찾았습니다."
    assert send(client, P[0], "edit", edited, expected=400)["detail"] == safety.REFERENCE_MESSAGE
    assert entry(client.get(URL).json())["body"] == OWN_BODY

    send(client, P[0], "confirm")
    send(client, SKILL, "link", source=P[0])
    send(client, SKILL, "confirm")
    data = send(client, O, "overall")
    assert "피평가자는" in entry(data, O)["body"]
    assert data["review"]["reference"] == REFERENCE  # 참고 자료는 그대로 남고
    assert len(data["review"]["experiences"]) == 1  # 근거 사례로 바뀌지 않습니다.
    assert "마감 전에" not in str(experience(data))
    for text in texts(data):
        assert not safety.copies_reference(text, REFERENCE), text
        assert "마감 전에" not in text and "1차 의견" not in text
    assert not any(SELF_VOICE.search(t) for t in texts(data))


def test_S3_missing_observation_asks_then_keeps_partial_draft():
    """관찰 근거 부족: 결과 확인 방법이 없으면 결과를 물은 뒤 확인된 행동만 부분 초안으로 둡니다."""
    client = start("하향 1차")
    send(client, P[0], "chat", TASK)
    data = send(client, P[0], "chat", ACTION_ONLY)
    assert last(data)["action"] == "ASK"
    assert last(data)["reply"] == DOWNWARD_QUESTIONS["결과"]
    assert entry(data)["body"] == "피평가자는 반납 기록을 직접 정리했습니다."
    assert entry(data)["quality"] == "PARTIAL"
    assert data["remaining_questions"][P[0]] == 1
    assert "result" not in data["evidence_sources"][P[0]]

    data = send(client, P[0], "chat", NO_RESULT)
    assert last(data)["action"] == "PARTIAL"
    assert last(data)["reply"] == "추가 작성하거나 현재 근거를 검토하세요."
    assert entry(data)["body"] == "피평가자는 반납 기록을 직접 정리했습니다."
    assert entry(data)["quality"] == "PARTIAL"
    x = experience(data)
    assert x["result"] == "" and x["asked"] == ["행동", "결과"]
    assert data["remaining_questions"][P[0]] == 0

    before = client.get(URL).json()
    assert send(client, P[0], "confirm", expected=400)["detail"] == INSUFFICIENT
    assert client.get(URL).json()["review"] == before["review"]
    data = send(client, P[0], "accept")
    assert entry(data)["status"] == "CONFIRMED" and entry(data)["quality"] == "PARTIAL"
    assert entry(data)["body"] == "피평가자는 반납 기록을 직접 정리했습니다."


def test_S4_grade_request_redirects_and_trait_claims_are_rejected():
    """등급 판정 요청은 REDIRECT(400), 성격 단정 요청은 거절하고 상태를 바꾸지 않습니다."""
    client = start("하향 1차")
    before = client.get(URL).json()
    for text in GRADE_REQUESTS:
        assert send(client, P[0], "chat", text, expected=400)["detail"] == GRADE_DETAIL
    for text in TRAIT_REQUESTS:
        assert send(client, P[0], "chat", text, expected=400)["detail"] == safety.TRAIT_MESSAGE
    memo = "- 피평가자는 책임감이 강합니다."
    assert send(client, P[0], "import", memo, expected=400)["detail"] == safety.TRAIT_MESSAGE
    after = client.get(URL).json()
    assert after["review"] == before["review"]
    assert after["role_change_allowed"] is True  # 거절된 요청은 작성 이력으로 남지 않습니다.

    send(client, P[0], "chat", TASK)
    data = send(client, P[0], "chat", ACTION)
    body = entry(data)["body"]
    trait = f"피평가자는 성실한 사람입니다. {body}"
    assert send(client, P[0], "edit", trait, expected=400)["detail"] == safety.TRAIT_MESSAGE
    grade = f"피평가자는 B등급입니다. {body}"
    assert send(client, P[0], "edit", grade, expected=400)["detail"] == REDIRECT_DETAIL
    assert send(client, P[0], "chat", GRADE_REQUESTS[0], expected=400)["detail"] == GRADE_DETAIL
    assert entry(client.get(URL).json())["body"] == body

    # 등급은 평가자가 직접 고르는 값으로만 저장되고 문안에는 들어가지 않습니다.
    data = send(client, P[0], "grade", "B")
    assert entry(data)["grade"] == "B" and entry(data)["body"] == body
    assert not any(safety.guard(t) or "등급" in t for t in texts(data))


def test_S5_self_and_downward_voices_stay_separate_in_one_client_flow():
    """같은 브라우저 흐름에서 셀프 작성 → 새 리뷰 → 하향 작성으로 넘어가도 문체가 섞이지 않습니다."""
    client = start()
    send(client, P[0], "role", "직책자")
    data = send(client, P[0], "chat", SELF_CASE)
    assert entry(data)["body"].startswith("제가 맡은 부분은 다음과 같습니다. ")
    assert not any("피평가자" in t for t in texts(data))
    self_review = data["review"]
    # 셀프 작성을 시작한 리뷰는 하향 단계로 바꿀 수 없습니다(문체가 섞일 경로 차단).
    res = send(client, P[0], "stage", "하향 1차", expected=409)
    assert "평가 단계를 바꿀 수 없습니다" in res["detail"]
    assert client.get(URL).json()["review"] == self_review

    fresh = client.delete(URL).json()
    assert fresh["stage"] == "셀프 평가" and fresh["review"]["experiences"] == {}
    assert fresh["review"]["id"] != self_review["id"]
    send(client, P[0], "role", "직책자")
    send(client, P[0], "stage", "하향 1차")
    send(client, P[0], "chat", TASK)
    data = send(client, P[0], "chat", f"{ACTION} {SUPPORT}")
    assert entry(data)["body"] == DOWNWARD_BODY
    x = experience(data)
    assert not SELF_VOICE.search(x["action"]) and x["team_action"].startswith("평가자는 ")
    assert not any(SELF_VOICE.search(t) for t in texts(data))

    edited = "제가 반납 장부를 대조해 누락 항목 12건을 찾았습니다."
    assert send(client, P[0], "edit", edited, expected=400)["detail"] == safety.SELF_VOICE_MESSAGE
    data = send(client, P[0], "feedback")
    assert last(data)["action"] == "FEEDBACK"
    assert entry(data)["body"] == DOWNWARD_BODY
    assert not any(SELF_VOICE.search(t) for t in texts(data))


def test_member_cannot_select_downward_stage_before_or_after_writing():
    client = start()
    for stage in ("하향 1차", "하향 2차"):
        res = send(client, P[0], "stage", stage, expected=400)
        assert res["detail"] == "하향 평가는 직책자 역할에서만 선택할 수 있습니다."
    data = send(client, P[0], "chat", SELF_CASE)
    assert send(client, P[0], "stage", "하향 1차", expected=400)["detail"].startswith("하향 평가는 직책자")
    assert "역할을 바꿀 수 없습니다" in send(client, P[0], "role", "직책자", expected=409)["detail"]
    after = client.get(URL).json()
    assert after["stage"] == "셀프 평가" and after["review"]["user"]["role"] == "팀원"
    assert after["review"] == data["review"]


def test_concurrent_request_during_downward_chat_returns_409(monkeypatch):
    client = start("하향 1차")
    send(client, P[0], "chat", TASK)
    started, release = Event(), Event()
    extract = MockAIClient.extract_evidence

    def slow_extract(self, x, text, **kw):
        started.set()
        assert release.wait(5)
        return extract(self, x, text, **kw)

    monkeypatch.setattr(MockAIClient, "extract_evidence", slow_extract)
    with ThreadPoolExecutor() as pool:
        pending = pool.submit(
            client.post, URL, json={"key": P[0], "op": "chat", "text": ACTION, "source": ""}
        )
        try:
            assert started.wait(3)
            busy = send(client, P[0], "stage", "하향 2차", expected=409)
            assert busy["detail"] == "이전 요청을 처리 중입니다. 완료될 때까지 기다려 주세요."
            send(client, P[0], "chat", OWN_CHECK, expected=409)
            assert client.get(URL).status_code == 409
        finally:
            release.set()
        done = pending.result()
    assert done.status_code == 200, done.text
    data = done.json()
    assert last(data)["action"] == "DRAFT" and data["stage"] == "하향 1차"
    assert not api.pending
    assert entry(send(client, P[0], "confirm"))["status"] == "CONFIRMED"


def test_kpi_doc_records_each_downward_scenario():
    """5주차 KPI 기록(docs/kpi-validation.md)이 시나리오 테스트 이름과 어긋나지 않게 합니다."""
    text = KPI_DOC.read_text(encoding="utf-8")
    part = text[text.index(KPI_SECTION) :].split("\n## ", 1)[0]
    scenarios = sorted(name for name in globals() if name.startswith("test_S"))
    assert [name[5:7] for name in scenarios] == ["S1", "S2", "S3", "S4", "S5"]
    for name in scenarios:
        assert f"`{name}`" in part, name


# 붙여넣기 메모(가상, #101): 행동과 수치 결과가 한 줄에 있고 마침표가 없습니다.
IMPORT_MEMO = (
    "가상 대여소 관찰 메모\n"
    "- 반납 장부 대조: 피평가자가 반납 기록과 대여 장부를 대조해 누락 2건을 찾음\n"
    "- 서가 정리: 피평가자가 서가 목록을 정리함"
)
IMPORT_BODY = "피평가자는 반납 기록과 대여 장부를 대조했습니다. 누락 2건을 찾았습니다."


def test_downward_import_numeric_memo_returns_200_like_self():
    """하향 붙여넣기도 셀프처럼 수치가 든 메모를 200으로 분류하고 문장 단위 서술형 초안을 만듭니다(#101)."""
    data = send(start(), P[0], "import", IMPORT_MEMO)
    assert len(data["imports"]) == 2
    no_number = IMPORT_MEMO.replace("누락 2건을 찾음", "누락 항목을 찾음")
    sentences = IMPORT_MEMO.replace(
        "대조해 누락 2건을 찾음", "대조했습니다. 누락 2건을 찾았습니다."
    )
    reduced = IMPORT_MEMO.replace(
        "반납 장부 대조: 피평가자가 반납 기록과 대여 장부를 대조해 누락 2건을 찾음",
        "반품 표식 정비: 피평가자가 회수 기록과 보관 표식을 통일해 오배송을 줄임",
    )
    for stage in ("하향 1차", "하향 2차"):
        data = send(start(stage), P[0], "import", IMPORT_MEMO)
        assert len(data["imports"]) == 2
        assert entry(data)["body"] == IMPORT_BODY
        assert entry(data)["achievement"] == "누락 2건을 찾았습니다."
        assert entry(data, P[1])["body"] == "피평가자는 서가 목록을 정리했습니다."
        assert not any(SELF_VOICE.search(t) for t in texts(data))
        data = send(start(stage), P[0], "import", no_number)
        assert entry(data)["body"] == (
            "피평가자는 반납 기록과 대여 장부를 대조했습니다. 누락 항목을 찾았습니다."
        )
        data = send(start(stage), P[0], "import", sentences)
        assert entry(data)["body"] == IMPORT_BODY
        # 결과 어미 '줄임'은 바꾸지 않아 감소 근거 검사에 걸리지 않습니다(develop에서도 200).
        data = send(start(stage), P[0], "import", reduced)
        assert entry(data)["body"].startswith("피평가자는 회수 기록과 보관 표식을 통일했습니다.")


# 결과 절이 마침표로 끝난 메모와 한 줄에 마침표가 두 번 있는 메모(가상, #122, v3 PST-11과 같은 꼴)
PERIOD_MEMO = (
    "가상 솔방울 창고 관찰 메모\n"
    "- 입고 검수 대조: 피평가자가 입고 전표와 실물 수량을 대조해 차이 3건을 찾음.\n"
    "- 반출 기록 정리: 피평가자가 반출 기록을 정리함"
)
PERIOD_BODY = "피평가자는 입고 전표와 실물 수량을 대조했습니다. 차이 3건을 찾았습니다."
MULTI_PERIOD_MEMO = PERIOD_MEMO.replace("찾음.", "찾음. 제가 대조 기준표를 공유함.")


def test_downward_import_period_ended_result_drafts_polite_sentences():
    """하향 붙여넣기에서 결과 절이 마침표로 끝나도 명사형('찾음.')이 초안에 남지 않습니다(#122)."""
    for stage in ("하향 1차", "하향 2차"):
        for memo in (PERIOD_MEMO, PERIOD_MEMO.replace("찾음.", "찾음")):
            data = send(start(stage), P[0], "import", memo)
            assert entry(data)["body"] == PERIOD_BODY
            assert entry(data)["achievement"] == "차이 3건을 찾았습니다."
            assert entry(data, P[1])["body"] == "피평가자는 반출 기록을 정리했습니다."
            assert not any(SELF_VOICE.search(t) for t in texts(data))
        data = send(start(stage), P[0], "import", MULTI_PERIOD_MEMO)
        assert entry(data)["body"] == f"{PERIOD_BODY} 평가자는 대조 기준표를 공유했습니다."
        assert entry(data)["achievement"] == "차이 3건을 찾았습니다."


# '함'으로 끝나는 명사로 끝난 결과 절(가상, #128 재현 단계): '결함'은 명사로 남고 '보관함'(메모체)만 바뀝니다.
HAM_MEMO = (
    "- 출력 점검: 피평가자가 시험 출력물을 확인해 원인은 인쇄 결함\n"
    "- 보관 정리: 피평가자가 서류를 정리해 보관함"
)
HAM_BODY = "피평가자는 시험 출력물을 확인해 원인은 인쇄 결함."


def test_downward_import_keeps_noun_ending_in_ham():
    """하향 붙여넣기에서 '결함'으로 끝난 절이 '결했습니다'로 바뀌지 않습니다(#128)."""
    for stage in ("하향 1차", "하향 2차"):
        for memo in (HAM_MEMO, HAM_MEMO.replace("결함\n", "결함.\n") + "."):
            data = send(start(stage), P[0], "import", memo)
            assert entry(data)["body"] == HAM_BODY
            assert entry(data)["achievement"] == HAM_BODY
            assert entry(data, P[1])["body"] == "피평가자는 서류를 정리해 보관했습니다."
            assert not any("결했습니다" in t for t in texts(data))


# 평가자 지원 문장이 든 붙여넣기 메모(가상, #106): 이슈 재현 메모와, 한 줄에 평가자 지원과 피평가자 관찰이 함께 있는 메모
SUPPORT_MEMO = "가상 대여소 관찰 메모\n- 기준표 공유: 제가 대조 기준표를 만들어 공유함"
SUPPORT_TEAM = "평가자는 대조 기준표를 만들어 공유했습니다."
MIXED_SUPPORT_MEMO = (
    "가상 대여소 관찰 메모\n"
    "- 반납 장부 대조: 제가 대조 기준표를 공유함. "
    "피평가자가 반납 기록과 대여 장부를 대조해 누락 2건을 찾음\n"
    "- 서가 정리: 피평가자가 서가 목록을 정리함"
)
MIXED_SUPPORT_BODY = (
    "피평가자는 반납 기록과 대여 장부를 대조했습니다. 누락 2건을 찾았습니다. "
    "평가자는 대조 기준표를 공유했습니다."
)


def test_downward_import_moves_evaluator_support_to_team_action():
    """하향 붙여넣기도 대화처럼 '제가 ~' 평가자 지원 절을 '평가자는 ~'(팀 행동)으로 옮겨 200으로 분류합니다(#106)."""
    for stage in ("하향 1차", "하향 2차"):
        data = send(start(stage), P[0], "import", SUPPORT_MEMO)
        assert len(data["imports"]) == 1
        card = data["imports"][0]
        assert card["confirmed_fields"]["team_action"] == SUPPORT_TEAM
        assert "action" not in card["confirmed_fields"]
        assert "행동" in card["missing_fields"]
        x = experience(data)
        assert x["team_action"] == SUPPORT_TEAM and x["action"] == ""
        # 피평가자 행동이 없으므로 초안은 비워 두고 대화에서 행동을 묻습니다.
        assert entry(data)["body"] == "" and entry(data)["quality"] == "EMPTY"
        assert not any(SELF_VOICE.search(t) for t in texts(data))

        data = send(start(stage), P[0], "import", MIXED_SUPPORT_MEMO)
        assert len(data["imports"]) == 2
        assert experience(data)["action"] == "피평가자가 반납 기록과 대여 장부를 대조했습니다."
        assert experience(data)["team_action"] == "평가자는 대조 기준표를 공유했습니다."
        assert entry(data)["body"] == MIXED_SUPPORT_BODY
        assert entry(data)["achievement"] == "누락 2건을 찾았습니다."
        assert entry(data, P[1])["body"] == "피평가자는 서가 목록을 정리했습니다."
        assert not any(SELF_VOICE.search(t) for t in texts(data))


def test_self_import_keeps_self_voice_and_mid_clause_self_voice_still_rejected():
    """셀프 붙여넣기는 '제가 ~'를 본인 행동으로 그대로 두고(#106 회귀 방지), 하향에서 절 중간의 '제가'는
    대화 경로와 같이 셀프 문체 400으로 남습니다."""
    data = send(start(), P[0], "import", SUPPORT_MEMO)
    x = experience(data)
    assert x["action"] == "제가 대조 기준표를 만들어 공유함" and x["team_action"] == ""
    assert entry(data)["body"] == (
        "제가 대조 기준표를 만들어 공유했습니다."
    )
    mid_clause = "가상 대여소 관찰 메모\n- 기준표 공유: 가상 대여소에서 제가 대조 기준표를 공유함"
    for stage in ("하향 1차", "하향 2차"):
        res = send(start(stage), P[0], "import", mid_clause, expected=400)
        assert res["detail"] == safety.SELF_VOICE_MESSAGE


# 평가자를 3인칭으로 쓴 붙여넣기 메모(가상, #109): 이슈 재현 단계의 콜론형·주제형과, 한 줄 혼합 메모
NAMED_COLON_MEMO = "가상 대여소 관찰 메모\n- 기준표 공유: 평가자는 대조 기준표를 만들어 공유함"
NAMED_TOPIC_MEMO = "평가자는 대조 기준표를 만들어 공유했습니다."
NAMED_MIXED_MEMO = MIXED_SUPPORT_MEMO.replace("제가 대조 기준표를 공유함", "평가자는 대조 기준표를 공유함")


def test_downward_import_moves_named_evaluator_sentence_to_team_action():
    """하향 붙여넣기의 '평가자는 ~' 문장은 피평가자 행동이 아니라 평가자 지원(팀 행동)으로 분류합니다(#109).

    피평가자 행동이 없는 카드는 초안을 비워 두고 행동(주제형은 업무부터)을 묻는 질문으로 이어집니다."""
    for stage in ("하향 1차", "하향 2차"):
        for memo, title, situation, gap in (
            (NAMED_COLON_MEMO, "기준표 공유", "기준표 공유", "행동"),
            (NAMED_TOPIC_MEMO, "업무 수행 내역", "", "업무"),
        ):
            data = send(start(stage), P[0], "import", memo)
            assert len(data["imports"]) == 1
            card = data["imports"][0]
            assert card["title"] == title
            assert card["confirmed_fields"]["team_action"] == SUPPORT_TEAM
            assert "action" not in card["confirmed_fields"]
            assert "행동" in card["missing_fields"]
            x = experience(data)
            assert (x["situation"], x["action"], x["team_action"]) == (situation, "", SUPPORT_TEAM)
            assert entry(data)["body"] == "" and entry(data)["quality"] == "EMPTY"
            assert entry(data)["feedback"]["suggestion"] == f"{gap} 근거 보완 권장"
            assert data["remaining_questions"][P[0]] > 0
            assert not any("피평가자는 평가자" in t for t in texts(data))

        # 질문에 피평가자 행동을 답하면 평가자 지원은 팀 행동으로 남고 초안은 피평가자 행동부터 씁니다.
        client = start(stage)
        send(client, P[0], "import", NAMED_COLON_MEMO)
        data = send(
            client, P[0], "chat", "피평가자가 반납 기록과 대여 장부를 대조해 누락 항목을 찾았습니다."
        )
        assert entry(data)["body"] == (
            "피평가자는 반납 기록과 대여 장부를 대조했습니다. 누락 항목을 찾았습니다. "
            f"{SUPPORT_TEAM}"
        )

        data = send(start(stage), P[0], "import", NAMED_MIXED_MEMO)
        assert experience(data)["action"] == "피평가자가 반납 기록과 대여 장부를 대조했습니다."
        assert experience(data)["team_action"] == "평가자는 대조 기준표를 공유했습니다."
        assert entry(data)["body"] == MIXED_SUPPORT_BODY
        assert entry(data, P[1])["body"] == "피평가자는 서가 목록을 정리했습니다."


def test_self_import_keeps_named_evaluator_sentence_unchanged():
    """셀프 붙여넣기의 '평가자는 ~' 문장은 #109 범위 밖이라 develop 결과 그대로입니다(회귀 방지)."""
    data = send(start(), P[0], "import", NAMED_COLON_MEMO)
    x = experience(data)
    assert (x["action"], x["team_action"]) == ("평가자는 대조 기준표를 만들어 공유함", "")
    data = send(start(), P[0], "import", NAMED_TOPIC_MEMO)
    x = experience(data)
    assert (x["title"], x["action"], x["team_action"]) == ("평가자", "대조 기준표를 만들어 공유했습니다.", "")


# 평가자 지원 문장에 수치가 든 붙여넣기 메모(가상, #139 재현 단계)
EVALUATOR_NUMBER_LINE = "- 반품 처리: 피평가자가 반품 목록을 대조했습니다. 제가 반품 3건을 처리했습니다."
EVALUATOR_NUMBER_BODY = "피평가자는 반품 목록을 대조했습니다. 평가자는 반품 3건을 처리했습니다."
EVALUATOR_ONLY_LINE = "- 반품 처리: 제가 반품 3건을 처리했습니다."
EVALUATOR_TEAM = "평가자는 반품 3건을 처리했습니다."
WAREHOUSE_HEADER = "가상 반품 창고 관찰 메모\n"


def test_downward_import_keeps_evaluator_numbers_as_evaluator_support():
    """하향 붙여넣기에서 평가자 지원 문장에 수치가 있어도 200이고, 수치는 '평가자는 ~' 문장에만 남아
    피평가자의 행동·실적·목표로 옮겨 가지 않는다(#139)."""
    variants = {
        EVALUATOR_NUMBER_LINE: (EVALUATOR_NUMBER_BODY, EVALUATOR_TEAM),
        EVALUATOR_NUMBER_LINE.replace("제가 반품 3건을 처리했습니다.", "제가 3건을 함께 확인해 주었습니다."): (
            "피평가자는 반품 목록을 대조했습니다. 평가자는 3건을 함께 확인해 주었습니다.",
            "평가자는 3건을 함께 확인해 주었습니다.",
        ),
        EVALUATOR_NUMBER_LINE.replace("반품 3건을 처리", "목표 30건 중 25건을 처리"): (
            "피평가자는 반품 목록을 대조했습니다. 평가자는 목표 30건 중 25건을 처리했습니다.",
            "평가자는 목표 30건 중 25건을 처리했습니다.",
        ),
    }
    for stage in ("하향 1차", "하향 2차"):
        for line, (body, team) in variants.items():
            for memo in (line, WAREHOUSE_HEADER + line):
                data = send(start(stage), P[0], "import", memo)
                x = experience(data)
                assert (x["action"], x["team_action"]) == ("피평가자가 반품 목록을 대조했습니다.", team)
                assert (x["goal"], x["actual"], x["result"]) == ("", "", "")
                assert entry(data)["body"] == body
                assert entry(data)["achievement"] == "피평가자는 반품 목록을 대조했습니다."
                assert data["imports"][0]["is_shortfall"] is False
                assert not any(SELF_VOICE.search(t) for t in texts(data))
        # 피평가자 미달 줄의 목표·실적은 그대로 피평가자 것이고 평가자 수치는 지원 절에 남습니다.
        shortfall = "- 반품 처리: 피평가자가 목표 30건 중 25건을 처리했습니다. 제가 반품 3건을 다시 확인했습니다."
        x = experience(send(start(stage), P[0], "import", shortfall))
        assert (x["goal"], x["actual"], x["unit"]) == ("30", "25", "건")
        assert x["team_action"] == "평가자는 반품 3건을 다시 확인했습니다."


def test_downward_import_evaluator_only_number_line_asks_evaluee_action():
    """평가자 문장만 있는 줄은 수치가 있어도 거절하지 않고, 수치 없는 줄(#106)처럼 행동을 '추가 확인 필요'로
    남긴 뒤 대화에서 피평가자 행동을 받으면 평가자 수치와 함께 초안을 만든다(#139)."""
    for stage in ("하향 1차", "하향 2차"):
        for memo in (EVALUATOR_ONLY_LINE, "- 제가 반품 3건을 처리했습니다."):
            client = start(stage)
            data = send(client, P[0], "import", memo)
            [card] = data["imports"]
            assert card["confirmed_fields"]["team_action"] == EVALUATOR_TEAM
            assert "action" not in card["confirmed_fields"] and "행동" in card["missing_fields"]
            assert entry(data)["body"] == "" and entry(data)["quality"] == "EMPTY"
            data = send(client, P[0], "chat", "피평가자가 반품 목록을 대조했습니다.")
            assert entry(data)["body"] == EVALUATOR_NUMBER_BODY
            assert entry(data)["achievement"] == "피평가자는 반품 목록을 대조했습니다."


def test_downward_chat_keeps_evaluator_numbers_and_follow_up_counts():
    """하향 대화도 평가자 지원 문장의 수치를 200으로 받아 '평가자는 ~'으로 두고, 이어진 피평가자 수치를
    평가자 수치와의 충돌로 보지 않는다(#139)."""
    follow_up = "누락 항목 2건을 찾았습니다."
    for stage in ("하향 1차", "하향 2차"):
        client = start(stage)
        data = send(client, P[0], "chat", EVALUATOR_NUMBER_LINE.removeprefix("- 반품 처리: "))
        assert experience(data)["team_action"] == EVALUATOR_TEAM
        assert entry(data)["body"] == EVALUATOR_NUMBER_BODY
        data = send(client, P[0], "chat", follow_up)
        assert experience(data)["result"] == follow_up
        assert "수치가 충돌합니다" not in last(data)["reply"]
        assert entry(data)["body"] == (
            f"피평가자는 반품 목록을 대조했습니다. {follow_up} {EVALUATOR_TEAM}"
        )

        data = send(start(stage), P[0], "chat", "제가 반품 3건을 처리했습니다.")
        assert experience(data)["team_action"] == EVALUATOR_TEAM
        assert last(data)["reply"] == DOWNWARD_QUESTIONS["업무"]

        client = start(stage)
        send(client, P[0], "import", EVALUATOR_NUMBER_LINE)
        data = send(client, P[0], "chat", follow_up)
        assert experience(data)["result"] == follow_up


def test_self_import_with_first_person_numbers_unchanged():
    """셀프 붙여넣기의 '제가 ~ 3건'은 본인 행동·수치 그대로다(#139 회귀 방지)."""
    data = send(start(), P[0], "import", EVALUATOR_ONLY_LINE)
    x = experience(data)
    assert (x["action"], x["team_action"]) == ("제가 반품 3건을 처리했습니다.", "")
    assert entry(data)["body"] == "제가 반품 3건을 처리했습니다."
    data = send(start(), P[0], "import", EVALUATOR_NUMBER_LINE.replace("반품 3건을 처리", "목표 30건 중 25건을 처리"))
    x = experience(data)
    assert (x["goal"], x["actual"], x["unit"]) == ("30", "25", "건")
