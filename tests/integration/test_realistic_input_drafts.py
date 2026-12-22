"""실무 문체 가상 입력에서 빠지거나 거절되던 사실(#156)."""

import pytest
from fastapi.testclient import TestClient

from review_chatbot.ai.mock import MockAIClient
from review_chatbot.api import app
from review_chatbot.domain.models import Experience, P
from review_chatbot.policies import shortfall
from review_chatbot.policies.writing import observed_own_sentences

URL = "/api/review"
COLLECT = (
    "장기 미수채권 회수 목표는 12건이었는데 실제 회수는 8건이었습니다. "
    "거래처별 회수 일정을 관리하고 월 1회 영업팀과 회수 회의를 진행했습니다."
)


def _send(client, op, text, key=P[0]):
    res = client.post(URL, json={"key": key, "op": op, "text": text})
    assert res.status_code == 200, res.text
    return res.json()


def _experience(data, key=P[0]):
    review = data["review"]
    return review["experiences"][review["entries"][key]["source"]]


def test_goal_sentence_is_not_cut_into_a_topic():
    client = TestClient(app)
    client.get(URL)
    x = _experience(_send(client, "import", COLLECT))
    assert (x["goal"], x["actual"], x["unit"]) == ("12", "8", "건")


ACTION = "거래처별 회수 일정을 관리하고 월 1회 영업팀과 회수 회의를 진행했습니다."
CAUSE = "원인은 거래처의 자금 사정으로 입금이 지연된 것이었습니다."
RESPONSE = "제가 거래처에 분할 입금을 다시 연락했습니다."
PLAN = "다음 분기에는 월초에 일정을 확정하겠습니다."


def _body(data):
    return data["review"]["entries"][P[0]]["body"]


def _chat(client, *turns):
    for text in turns:
        data = _send(client, "chat", text)
    return data


def test_chat_keeps_activity_sentence_once():
    client = TestClient(app)
    client.get(URL)
    data = _chat(client, COLLECT + " 미달했습니다. 팀은 회수 현황표를 공유했습니다.", CAUSE, RESPONSE, PLAN)
    body = _body(data)
    assert body.count(ACTION) == 1
    assert "팀은" not in body and "미달했습니다." not in body
    labels = [(s["label"], s["text"]) for s in data["draft_segments"][P[0]]]
    assert labels[1] == (None, ACTION)
    assert [label for label, _ in labels] == ["목표·실적", None, "원인", "대응", "계획"]


def test_paste_shortfall_keeps_activity_without_calling_it_response():
    client = TestClient(app)
    client.get(URL)
    _send(client, "import", COLLECT)
    data = _chat(client, CAUSE, "따로 시도한 일 없음", PLAN)
    assert _body(data).count(ACTION) == 1
    segments = data["draft_segments"][P[0]]
    assert [s["label"] for s in segments] == ["목표·실적", None, "원인", "계획"]


def test_paste_response_sentence_is_not_repeated_as_activity():
    client = TestClient(app)
    client.get(URL)
    data = _send(
        client,
        "import",
        "- 안내 설명회 모집: 목표 40명 중 실제 28명만 참석해 미달했으나, "
        "제가 미응답 대상자에게 사전 안내 문안을 보완해 다시 전달함",
    )
    assert _body(data).count("다시 전달했습니다") == 1


def test_activity_sharing_a_sentence_with_the_cause_is_kept_once():
    client = TestClient(app)
    client.get(URL)
    data = _send(
        client,
        "import",
        "- 안내 설명회 모집: 목표 40명 중 실제 28명만 참석했으며, 공지 인력이 부족해 안내 메일을 두 차례 전달함",
    )
    body = _body(data)
    assert body.count("안내 메일을 두 차례 전달했습니다.") == 1
    assert body.count("부족") == 1


def test_downward_activity_follows_observed_style():
    x_turns = (
        "피평가자의 안내 설명회 모집 목표는 40명이었는데 실제 참석은 28명이었습니다. "
        "참석 대상 명단을 정리했습니다. 제가 안내 문안을 검토했습니다."
    )
    ai = MockAIClient()
    x = Experience()
    ai.extract_evidence(x, x_turns, stage="하향 1차")
    body = ai.generate_performance(x, stage="하향 1차").body
    assert "피평가자는 참석 대상 명단을 정리했습니다." in body
    assert "검토" not in body


CLOSING = (
    "1. 월 결산 마감 익월 8영업일 → 5영업일로 3영업일 단축\n"
    "2. 부서별 증빙 제출 일정표를 운영하고 미제출 부서를 주 1회 확인하여 증빙 누락 월평균 14건 → 3건으로 감소\n"
    "3. 결산 점검표를 새로 작성하여 팀 내 공유"
)


def test_before_after_line_is_a_result_and_gets_a_performance_slot():
    client = TestClient(app)
    client.get(URL)
    data = _send(client, "import", CLOSING)
    assert [item["slot"] for item in data["imports"]] == ["성과 1", "성과 2", "사용 안 함"]
    first = _experience(data)
    assert first["action"] == ""
    assert "5영업일" in first["result"]


CARD = "법인카드 증빙 기한 내 제출률 목표 95%, 실적 88%로 목표 미달. 제출 안내 메일을 월 2회 발송함."


def test_paste_shortfall_draft_names_the_work():
    client = TestClient(app)
    client.get(URL)
    body = _body(_send(client, "import", CARD))
    assert body.startswith("법인카드 증빙 기한 내 제출률 목표 95% 대비 ")
    assert "제출 안내 메일을 월 2회 발송했습니다." in body


@pytest.mark.parametrize("title", ["실적이 부진해", "3분기 모집", ""])
def test_title_fragment_or_number_is_not_used_as_work_name(title):
    x = Experience(title=title, goal="10", actual="7", unit="건")
    assert shortfall.goal_actual_sentence(x).startswith("목표 10건 대비 ")


@pytest.mark.parametrize(
    ("action", "cause"),
    [
        ("확인함.", "원인은 거래처 확인 지연이었습니다."),
        ("결과를 공유했습니다.", "원인은 결과를 공유하는 절차의 부족이었습니다."),
        ("회수 일정을 확인해 안내함.", "원인은 회수 일정을 확인하지 못한 것이었습니다."),
        ("함.", "원인은 인력 부족이었습니다."),
    ],
)
def test_short_activity_is_not_treated_as_part_of_another_sentence(action, cause):
    x = Experience(goal="10", actual="7", unit="건", action=action, cause=cause)
    labels = [label for label, _ in shortfall.draft_parts(x)]
    assert labels == ["목표·실적", None, "원인"]


def test_clause_rewritten_by_the_splitter_is_not_repeated():
    x = Experience(
        goal="10",
        actual="7",
        unit="건",
        action="제가 안내 문구를 바꿨습니다.",
        response="제가 안내 문구를 바꿔 문의를 줄임",
    )
    labels = [label for label, _ in shortfall.draft_parts(x)]
    assert labels == ["목표·실적", "대응"]


def test_downward_activities_name_the_evaluee_once():
    x = Experience(
        goal="10",
        actual="7",
        unit="건",
        action="제가 일정을 관리함. 회의를 진행했습니다.",
        empty_response=True,
    )
    parts = shortfall.draft_parts(x, downward=True)
    assert parts[1:] == [
        (None, "피평가자는 일정을 관리했습니다."),
        (None, "회의를 진행했습니다."),
    ]


@pytest.mark.parametrize(
    "line",
    [
        "주간 자금수지 예측표 신설, 예측 오차 12% → 5%로 개선",
        "주 1회 재고 실사 진행, 재고 차이율 4% → 1%로 감소",
        "부서별 마감 일정 안내 및 미제출 부서 독려, 지연 제출 15건 → 4건",
        "서버 비용 일일 모니터링 체계 수립, 월 비용 300만원 → 210만원 절감",
        "수기 대장 전산 이관, 조회 시간 30분 → 2분으로 단축",
        "협력사 평가 절차 운영, 납기 지연 11건 → 6건으로 감소",
        "제가 고객 문의 우선순위를 정하고 담당자를 지정해 평균 응답 시간 9시간 → 3시간",
        "- 반품 처리: 접수 창구를 하나로 합쳐 처리 기간 7일 → 3일로 단축",
    ],
)
def test_before_after_line_with_an_action_still_drafts(line):
    client = TestClient(app)
    client.get(URL)
    data = _send(client, "import", line)
    assert _experience(data)["action"]
    assert _body(data)


def test_downward_before_after_line_with_an_evaluee_still_drafts():
    case = MockAIClient().split_memo(
        "피평가자가 배차 일정을 옮겨 대기 시간 50분 → 20분", stage="하향 1차"
    ).cases[0]
    assert case.action and not case.result


@pytest.mark.parametrize(
    "memo",
    [
        "월 결산 문의 14건 → 5건으로 감소. 안내 메일을 월 2회 발송함.",
        (
            "채용 지원자 목표 200명, 실적 150명으로 미달. 게시 채널 2개 → 5개로 확대. "
            "안내 메일을 월 2회 발송함."
        ),
    ],
)
def test_sentence_after_before_after_line_stays_an_activity(memo):
    client = TestClient(app)
    client.get(URL)
    data = _send(client, "import", memo)
    assert "발송" in _experience(data)["action"]
    assert "발송" in _body(data)


@pytest.mark.parametrize(
    "memo",
    [
        "제출 안내 메일을 정리했습니다. 법인카드 증빙 제출률 목표 95%, 실적 88%로 미달했습니다.",
        "- 거래처 연락처를 정리함. 미수금 회수 목표 12건, 실적 8건으로 미달.",
        "지난 분기의 교육 이수 목표 30명, 실적 21명으로 미달. 교육 자료를 배포함.",
        "2분기까지 계약 갱신 목표 30건, 실적 21건으로 미달. 계약 목록을 갱신함.",
        "1월부터 3월까지 신규 계약 목표 30건, 실적 21건으로 미달. 제안서를 배포함.",
        "2025년에 진행한 신규 계약 목표 30건, 실적 21건으로 미달. 제안서를 배포함.",
        "3월 말까지 재고 정리 목표 30건, 실적 21건으로 미달. 재고표를 갱신함.",
    ],
)
def test_work_name_that_was_not_written_before_the_goal_is_not_used(memo):
    client = TestClient(app)
    client.get(URL)
    assert _body(_send(client, "import", memo)).startswith("목표 ")


def test_merged_lines_do_not_borrow_the_other_line_title():
    client = TestClient(app)
    client.get(URL)
    data = _send(
        client,
        "import",
        "- 거래처 연락처를 정리함.\n- 미수금 회수 목표 12건, 실적 8건으로 미달.",
    )
    first, second = (item["id"] for item in data["imports"])
    res = client.post(URL, json={"key": P[0], "op": "merge", "text": second, "source": first})
    assert _body(res.json()).startswith("목표 ")


@pytest.mark.parametrize(
    "line",
    [
        "- 제가 맡은 가상 반품 처리 목표 30건, 실적 22건으로 미달.",
        "1. 피평가자가 담당한 반품 처리 목표 30건, 실적 22건으로 미달.",
    ],
)
def test_actor_and_modifier_before_the_work_name_are_allowed(line):
    client = TestClient(app)
    client.get(URL)
    assert _body(_send(client, "import", line)).startswith("반품 처리 목표 ")


@pytest.mark.parametrize("head", ["실적이 부진해", "인력이 부족해서"])
def test_reason_written_right_before_the_goal_is_not_a_work_name(head):
    client = TestClient(app)
    client.get(URL)
    data = _send(client, "import", f"{head} 목표 10건, 실적 7건으로 미달.")
    assert _body(data).startswith("목표 ")


DOWN_GOAL = "피평가자의 신규 계약 목표는 40건이었는데 실제 계약은 31건이었습니다. "


@pytest.mark.parametrize("goal", [DOWN_GOAL, DOWN_GOAL.replace("피평가자의 ", "")])
def test_team_sentences_in_chat_are_not_own_action(goal):
    ai = MockAIClient()
    x = Experience()
    ai.extract_evidence(
        x,
        goal + "우리 팀은 제안서를 함께 작성했습니다. 팀원들이 고객 명단을 정리했습니다.",
        stage="하향 1차" if "피평가자" in goal else "셀프 평가",
    )
    assert x.action == ""


def test_own_clause_next_to_a_team_clause_is_kept():
    x = Experience()
    MockAIClient().extract_evidence(
        x,
        "신규 계약 목표는 40건이었는데 실제 계약은 31건이었습니다. "
        "제가 고객에게 다시 연락했습니다. 팀은 견적을 공유했고 저는 방문 일정을 기록했습니다.",
    )
    assert x.action == "저는 방문 일정을 기록했습니다."


@pytest.mark.parametrize(
    "other",
    [
        "고객사가 납기 일정을 두 번 바꿨습니다.",
        "시장 상황이 좋지 않았습니다.",
        "이번 분기 주요 고객사가 일정을 바꿨습니다.",
    ],
)
def test_downward_sentence_with_another_subject_is_left_as_written(other):
    ai = MockAIClient()
    x = Experience()
    ai.extract_evidence(x, DOWN_GOAL + other + " 방문 일정을 매주 기록했습니다.", stage="하향 1차")
    for body in (
        ai.generate_performance(x, stage="하향 1차").body,
        ai.generate_competency(x, "책임감", stage="하향 1차").body,
    ):
        assert f"피평가자는 {other}" not in body
        assert other in body
        assert "피평가자는 방문 일정을 매주 기록했습니다." in body


def test_downward_pasted_sentence_with_another_subject_is_left_as_written():
    client = TestClient(app)
    client.get(URL)
    _send(client, "role", "직책자")
    _send(client, "stage", "하향 1차")
    data = _send(client, "import", "- 신규 계약: 목표 40건, 실적 31건으로 미달. 고객사가 예산을 줄임.")
    assert "피평가자는 고객사가" not in _body(data)


@pytest.mark.parametrize(
    ("first", "answer"),
    [
        ("미이수자에게 안내 메일을 보냈습니다.", "제가 미이수자에게 안내 메일을 보냈습니다."),
        ("미이수자에게 안내 메일을 보냄.", "미이수자에게 안내 메일을 보냈습니다."),
    ],
)
def test_activity_repeated_as_the_response_answer_is_written_once(first, answer):
    client = TestClient(app)
    client.get(URL)
    op = "import" if first.endswith("보냄.") else "chat"
    _send(client, op, f"교육 이수율 목표 90%, 실적 72%로 미달. {first}")
    data = _chat(client, "참석 인력이 부족했습니다.", answer)
    assert _body(data).count("안내 메일을 보") == 1
    assert "대응" in [s["label"] for s in data["draft_segments"][P[0]]]


RESULT_ONLY = "월 결산 문의 14건 → 5건으로 감소"


def _entry(data):
    return data["review"]["entries"][P[0]]


@pytest.mark.parametrize("stage", [None, "하향 1차"])
def test_result_only_line_shows_a_result_draft_and_still_asks_action(stage):
    client = TestClient(app)
    client.get(URL)
    if stage:
        _send(client, "role", "직책자")
        _send(client, "stage", stage)
    data = _send(client, "import", RESULT_ONLY)
    assert "14건 → 5건" in _body(data)
    assert _experience(data)["action"] == ""
    assert "행동" in data["imports"][0]["missing_fields"]
    assert data["remaining_questions"][P[0]] > 0
    # 인식하지 못한 답과 건너뛰기 뒤에도 '현재 내용으로 완료'가 됩니다.
    _send(client, "chat", "자주 묻는 질문을 정리해서 공유했습니다.")
    _send(client, "skip", "")
    assert _entry(_send(client, "accept", ""))["status"] != "EDITING"


def test_result_only_draft_takes_the_answered_action():
    client = TestClient(app)
    client.get(URL)
    _send(client, "import", RESULT_ONLY)
    body = _body(_send(client, "chat", "제가 자주 묻는 질문을 정리했습니다."))
    assert "자주 묻는 질문을 정리했습니다." in body
    assert "14건 → 5건" in body


def test_concrete_work_before_a_number_change_is_an_action():
    case = MockAIClient().split_memo("재고 실사 절차 정비 후 차이율 4% → 1%").cases[0]
    assert case.action and not case.result


GOAL = "교육 이수율 목표는 90%였는데 실제 이수율은 72%였습니다. "


@pytest.mark.parametrize(
    "sentences",
    [
        "나머지는 잘 모르겠습니다.",
        "다음에는 인력을 확보할 계획입니다. 교육 자료를 배포할 예정입니다.",
    ],
    ids=["unknown-answer", "second-plan"],
)
def test_unknown_answer_and_second_plan_are_not_activities(sentences):
    x = Experience()
    MockAIClient().extract_evidence(x, GOAL + sentences)
    assert x.action == ""


def test_promise_in_action_is_not_listed_as_an_activity():
    x = Experience(goal="10", actual="7", unit="건", action="다음에는 안내를 앞당기겠습니다.")
    assert [label for label, _ in shortfall.draft_parts(x)] == ["목표·실적"]


def test_shorter_sentence_contained_in_an_earlier_one_is_kept():
    x = Experience()
    MockAIClient().extract_evidence(x, GOAL + "교육 자료를 발송했습니다. 자료를 발송했습니다.")
    assert x.action == "교육 자료를 발송했습니다. 자료를 발송했습니다."


def test_activity_said_before_the_goal_is_written_once_and_not_as_the_work_name():
    client = TestClient(app)
    client.get(URL)
    _send(client, "chat", "제출 안내 메일을 정리했습니다. 법인카드 증빙 제출률 목표 95%, 실적 88%로 미달했습니다.")
    body = _body(_send(client, "chat", CAUSE))
    assert body.startswith("법인카드 증빙 제출률 목표 95% 대비 실적은 88%에 그쳐")
    assert body.count("제출 안내 메일을 정리했습니다.") == 1


@pytest.mark.parametrize(
    ("sentence", "kept"),
    [
        ("증빙 제출률 목표는 95%였습니다.", False),
        ("실제 제출률은 88%였습니다.", False),
        ("실제 신규 계약 건수는 31건이었습니다.", False),
        ("실적 88%.", False),
        ("실제로는 31건이었습니다.", False),
        ("실제로 방문한 고객은 55명이었습니다.", True),
        ("목표 고객 방문 30건.", True),
        ("안내 메일을 월 2회 보냈습니다.", True),
    ],
)
def test_goal_or_actual_statement_alone_is_not_an_activity(sentence, kept):
    x = Experience()
    MockAIClient().extract_evidence(x, "증빙 제출률 목표 95%, 실적 88%로 미달했습니다. " + sentence)
    assert bool(x.action) is kept


def test_goal_and_actual_in_two_sentences_are_written_once():
    client = TestClient(app)
    client.get(URL)
    _send(client, "chat", "증빙 제출률 목표는 95%였습니다. 실제 제출률은 88%였습니다. 안내 메일을 월 2회 보냈습니다.")
    body = _body(_send(client, "chat", CAUSE))
    assert (body.count("95%"), body.count("88%")) == (1, 1)
    assert "안내 메일을 월 2회 보냈습니다." in body


def test_situation_said_before_an_achieved_goal_is_kept():
    x = Experience()
    MockAIClient().extract_evidence(
        x, "재고 누락이 잦았습니다. 재고 실사 목표 12건, 실적 13건으로 달성했습니다."
    )
    assert x.situation == "재고 누락이 잦았습니다"


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("피평가자가 평가 기준을 대조했습니다.", "피평가자는 평가 기준을 대조했습니다."),
        ("피평가자가 많은 고객을 만났습니다.", "피평가자는 많은 고객을 만났습니다."),
        ("안내 메일을 보냈습니다.", "피평가자는 안내 메일을 보냈습니다."),
        ("고객사가 예산을 줄였습니다.", "고객사가 예산을 줄였습니다."),
        ("고객사에서 예산을 줄였습니다.", "고객사에서 예산을 줄였습니다."),
        ("고객사도 예산을 줄였습니다.", "고객사도 예산을 줄였습니다."),
    ],
)
def test_evaluee_is_named_only_for_their_own_work(sentence, expected):
    assert observed_own_sentences([sentence]) == [expected]


def test_pasted_list_with_a_led_task_is_accepted():
    client = TestClient(app)
    client.get(URL)
    memo = "1. 가상 도서관 행사 일정표 총괄 작성·검토\n2. 서가 안내 표지 양식 3종 통일"
    data = _send(client, "import", memo)
    assert len(data["imports"]) == 2
    assert any("총괄" in x["action"] + x["result"] for x in data["review"]["experiences"].values())


def test_led_task_in_chat_reaches_the_draft():
    client = TestClient(app)
    client.get(URL)
    data = _chat(
        client,
        "가상 도서관 행사 준비 업무를 맡았습니다.",
        "제가 행사 일정을 총괄해 작성했습니다.",
        "행사 전에 겹친 일정 2건을 발견했습니다.",
    )
    assert "총괄해 작성했습니다" in _body(data)
