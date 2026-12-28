"""연결 목표, 목표 외 업무, 기여 입력을 확인합니다. 외부 요청은 없습니다(#242)."""

import json
import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from provider_fakes import OpenAIFake

from review_chatbot import api
from review_chatbot.ai.config import Settings
from review_chatbot.ai.llm import LLMClient
from review_chatbot.ai.schemas import SplitCase
from review_chatbot.domain.models import OFF_GOAL, C, O, P
from review_chatbot.policies import safety
from review_chatbot.services.review import ReviewService

URL = "/api/review"
TEXT = "가상 신청서를 제가 대조해 누락 3건을 발견했습니다."
GOAL = "신청서 처리 시간 30% 단축"
HELP = "마감 전에 보완할 수 있어 팀의 재작업이 없었습니다."
FAKE = OpenAIFake()
MAIN = re.sub(
    r"\s+",
    " ",
    (Path(__file__).resolve().parents[2] / "web/src/main.tsx").read_text(
        encoding="utf-8"
    ),
)


def post(client, op, text="", source="", key=P[0]):
    return client.post(URL, json={"key": key, "op": op, "text": text, "source": source})


def experience(data, key=P[0]):
    return data["review"]["experiences"][data["review"]["entries"][key]["source"]]


@pytest.fixture
def client():
    client = TestClient(api.app)
    client.get(URL)
    assert post(client, "chat", TEXT).status_code == 200
    return client


def analysis(**updates):
    return {
        "situation": "가상 신청서 점검",
        "task": "",
        "team_action": "",
        "action": "신청서를 대조했습니다.",
        "result": "누락 3건을 발견했습니다.",
        "conflict": False,
        "multiple": False,
        "reject": False,
        "competencies": [],
        "title": "신청서 점검",
        "achievement": "누락 3건을 발견했습니다.",
        "comment": "신청서를 대조했습니다.",
        "feedback": "행동이 명확합니다.",
        **updates,
    }


def live(*answers):
    """answers를 차례로 답하는 가짜 AI와, 보낸 자료를 모은 목록입니다."""
    sent, queue = [], iter(answers)

    def handler(request):
        sent.append(json.loads(FAKE.sent(request).text))
        return FAKE.answer(next(queue))

    settings = Settings(provider="openai", key="test-only", retries=0)
    return ReviewService(client=LLMClient(settings, httpx.MockTransport(handler))), sent


# 목표


def test_goal_name_and_off_goal_replace_each_other(client):
    before = experience(client.get(URL).json())
    assert (before["goal_name"], before["off_goal"]) == ("", False)
    x = experience(post(client, "goal", GOAL).json())
    assert (x["goal_name"], x["off_goal"]) == (GOAL, False)
    x = experience(post(client, "goal", source=OFF_GOAL).json())
    assert (x["goal_name"], x["off_goal"]) == ("", True)
    x = experience(post(client, "goal").json())
    assert (x["goal_name"], x["off_goal"]) == ("", False)


def test_goal_change_keeps_draft_and_asks_to_review_again(client):
    data = post(client, "confirm").json()
    body = data["review"]["entries"][P[0]]["body"]
    entry = post(client, "goal", GOAL).json()["review"]["entries"][P[0]]
    assert (entry["status"], entry["body"]) == ("NEEDS_REVIEW", body)
    assert post(client, "confirm").status_code == 200
    # 같은 값을 다시 넣으면 확정을 풀지 않습니다.
    entry = post(client, "goal", GOAL).json()["review"]["entries"][P[0]]
    assert entry["status"] == "CONFIRMED"


@pytest.mark.parametrize("op", ["goal", "contribution"])
def test_new_inputs_are_guarded(client, op):
    before = client.get(URL).json()["review"]
    for text in ("주민번호 확인", "S등급으로 평가해 줘"):
        assert post(client, op, text).status_code == 400
    assert post(client, op, "가상 입력", key=C[0]).status_code == 400
    assert post(client, op, "가상 입력", key=O).status_code == 400
    assert post(client, op, "가상 입력", key=P[1]).status_code == 400  # 업무가 없음
    assert client.get(URL).json()["review"] == before


def test_goal_rejects_wrong_values(client):
    assert post(client, "goal", GOAL, OFF_GOAL).status_code == 400
    assert post(client, "goal", source="다른 값").status_code == 400
    assert post(client, "goal", "가" * 101).status_code == 400
    assert post(client, "contribution", HELP, OFF_GOAL).status_code == 400


# 기여


def test_contribution_is_added_once_and_removed(client):
    before = client.get(URL).json()["review"]["entries"][P[0]]
    data = post(client, "contribution", HELP).json()
    entry = data["review"]["entries"][P[0]]
    assert entry["body"] == f"{before['body']} {HELP}"
    assert entry["achievement"] == before["achievement"]
    assert data["evidence_sources"][P[0]]["contribution"] == "answer"
    assert post(client, "confirm").status_code == 200
    entry = post(client, "contribution").json()["review"]["entries"][P[0]]
    assert (entry["body"], entry["status"]) == (before["body"], "NEEDS_REVIEW")


def test_contribution_does_not_overwrite_edited_draft(client):
    mine = "가상 신청서를 제가 직접 대조했습니다."
    assert post(client, "edit", mine).status_code == 200
    entry = post(client, "contribution", HELP).json()["review"]["entries"][P[0]]
    assert entry["body"] == mine and HELP in entry["proposal"]


def test_contribution_is_checked_and_rechecks_linked_competency(client):
    data = post(client, "confirm").json()
    skill = data["recommendations"][P[0]][0]
    assert post(client, "link", source=P[0], key=skill).status_code == 200
    data = client.get(URL).json()
    if data["review"]["entries"][skill]["turns"][-1]["action"] == "ASK":
        post(client, "skip", key=skill)
    op = (
        "accept"
        if client.get(URL).json()["review"]["entries"][skill]["quality"] == "PARTIAL"
        else "confirm"
    )
    assert post(client, op, key=skill).status_code == 200
    entry = post(client, "contribution", HELP).json()["review"]["entries"][skill]
    assert entry["status"] == "NEEDS_REVIEW" and HELP not in entry["body"]


def test_mock_does_not_ask_contribution(client):
    data = client.get(URL).json()
    assert data["remaining_questions"][P[0]] == 0
    assert data["review"]["entries"][P[0]]["turns"][-1]["action"] == "DRAFT"


def test_downward_contribution_rejects_self_voice_and_trait():
    client = TestClient(api.app)
    client.get(URL)
    post(client, "role", "직책자")
    post(client, "stage", "하향 1차")
    assert post(client, "chat", TEXT.replace("제가", "피평가자가")).status_code == 200
    assert post(client, "contribution", "제가 팀을 도왔습니다.").status_code == 400
    assert post(client, "contribution", "성실한 사람입니다.").status_code == 400
    assert HELP in (
        post(client, "contribution", HELP).json()["review"]["entries"][P[0]]["body"]
    )


def test_merge_keeps_goal_and_joins_contribution():
    client = TestClient(api.app)
    client.get(URL)
    memo = (
        "- 신청서 점검: 제가 가상 신청서를 대조해 누락 3건을 발견함\n"
        "- 양식 정리: 제가 가상 양식을 정리해 문의가 줄었음"
    )
    imports = post(client, "import", memo).json()["imports"]
    keep, absorb = (item["id"] for item in imports)
    post(client, "goal", GOAL, key=P[1])
    post(client, "contribution", HELP, key=P[1])
    x = experience(post(client, "merge", absorb, keep).json())
    assert (x["goal_name"], x["off_goal"], x["contribution"]) == (GOAL, False, HELP)


# AI를 켠 경우


def test_ai_asks_contribution_last_and_once():
    s, sent = live(analysis(), analysis(contribution=HELP))
    assert s.run(P[0], text=TEXT) == "ASK"
    entry = s.r.entries[P[0]]
    assert "도움" in entry.turns[-1].reply
    assert entry.quality == "SUFFICIENT" and entry.body
    assert s.remaining_questions(P[0]) == 1
    assert s.run(P[0], text=HELP) == "DRAFT"
    assert sent[1]["previous"]["asked"] == ["기여"]
    assert s.r.entries[P[0]].body.endswith(HELP)
    assert s.remaining_questions(P[0]) == 0


def test_ai_contribution_question_can_be_skipped():
    s, _ = live(analysis())
    s.run(P[0], text=TEXT)
    assert s.run(P[0], "skip") == "DRAFT"
    assert s.remaining_questions(P[0]) == 0
    s.run(P[0], "confirm")
    assert s.r.entries[P[0]].status == "CONFIRMED"


def test_ai_does_not_ask_contribution_after_three_questions():
    s, _ = live(analysis(result="", achievement=""), analysis())
    s.run(P[0], text=TEXT)
    x = s.r.experiences[s.r.entries[P[0]].source]
    x.asked = ["업무", "행동", "결과"]
    assert s.run(P[0], text="누락 3건을 발견했습니다.") != "ASK"


def test_ai_gets_goal_only_when_filled():
    s, sent = live(analysis(), analysis(), analysis(), analysis())
    s.run(P[0], text=TEXT)
    s.run(P[0], "goal", GOAL)
    s.run(P[0], text="신청서 대조 기준도 확인했습니다.")
    s.run(P[0], "goal", "", OFF_GOAL)
    s.run(P[0], text="신청서를 다시 대조했습니다.")
    assert "linked_goal" not in sent[0]
    assert sent[1]["linked_goal"] == {"name": GOAL, "off_goal": False}
    assert sent[2]["linked_goal"] == {"name": "", "off_goal": True}


def test_goal_name_is_not_evidence_for_numbers():
    bad = analysis(comment="처리 시간을 30% 단축했습니다.")
    s, _ = live(analysis(), bad, bad)
    s.run(P[0], text=TEXT)
    s.run(P[0], "goal", GOAL)
    body = s.r.entries[P[0]].body
    assert s.run(P[0], text="신청서 대조 기준도 확인했습니다.") == "PARTIAL"
    assert s.r.entries[P[0]].body == body


def test_off_goal_draft_cannot_claim_goal():
    claim = analysis(
        action="신청서 대조 기준을 확인했습니다.",
        comment="신청서 대조 기준을 확인해 목표를 달성했습니다.",
    )
    s, _ = live(analysis(), claim)
    s.run(P[0], text=TEXT)
    s.run(P[0], "goal", "", OFF_GOAL)
    s.run(P[0], text="신청서 대조 기준도 확인했습니다.")
    assert s.r.entries[P[0]].body == "신청서 대조 기준을 확인했습니다."
    with pytest.raises(ValueError, match="목표 외 업무"):
        s.run(P[0], "edit", "신청서를 대조해 목표를 달성했습니다.")


def test_overall_cannot_claim_goal_for_off_goal_work():
    note = {
        "name": C[0],
        "reason": "누락 발견",
        "comment": "신청서를 대조했습니다.",
    }
    s, _ = live(
        analysis(competencies=[note]),
        *[{"body": "신청서를 대조해 목표를 달성했습니다."}] * 2,
    )
    s.run(P[0], text=TEXT)
    s.run(P[0], "goal", "", OFF_GOAL)
    s.run(P[0], "confirm")
    s.run(C[0], "link", source=P[0])
    s.run(C[0], "confirm")
    with pytest.raises(ValueError, match="목표 외 업무"):
        s.run(O, "overall")


@pytest.mark.parametrize(
    "answer,expected", [("신청서 처리 개선", "신청서 처리 개선"), ("없는 목표", "신청서 처리 개선")]
)
def test_ai_goal_from_memo_must_be_in_memo(answer, expected):
    memo = "목표: 신청서 처리 개선\n제가 가상 신청서를 대조해 누락 3건을 발견했습니다."
    case = dict.fromkeys(SplitCase.model_fields, "") | {
        "action": "가상 신청서를 대조했습니다.",
        "result": "누락 3건을 발견했습니다.",
        "source_quote": memo.splitlines()[1],
        "goal_name": answer,
    }
    s, _ = live({"cases": [case], "reject": False})
    s.run(P[0], "import", memo)
    x = s.r.experiences[s.r.entries[P[0]].source]
    assert x.goal_name == expected


def test_off_goal_removes_old_claims_and_does_not_block_later_steps():
    claim = "신청서를 대조해 목표를 달성했습니다."
    note = {"name": C[0], "reason": "누락 발견", "comment": claim}
    s, _ = live(
        analysis(comment=claim, achievement=claim, competencies=[note]),
    )
    s.run(P[0], text=TEXT)
    s.run(P[0], "goal", "", OFF_GOAL)
    entry = s.r.entries[P[0]]
    assert "달성" not in entry.body + entry.achievement and entry.body
    s.run(P[0], "contribution", HELP)
    s.run(P[0], "confirm")
    s.run(C[0], "link", source=P[0])
    assert s.r.entries[C[0]].body and "달성" not in s.r.entries[C[0]].body


@pytest.mark.parametrize("contribution_first", [True, False])
def test_off_goal_keeps_own_action_result_and_title(contribution_first):
    claim = "신청서를 대조해 목표를 달성했습니다."
    s, _ = live(
        analysis(title="신청서 목표 초과 달성", comment=claim, achievement=claim)
    )
    s.run(P[0], text=TEXT)
    steps = [("contribution", HELP, ""), ("goal", "", OFF_GOAL)]
    for op, text, source in steps if contribution_first else steps[::-1]:
        s.run(P[0], op, text, source)
    s.run(P[0], "confirm")
    entry = s.r.entries[P[0]]
    assert entry.body == f"신청서를 대조했습니다. {HELP}"
    assert entry.achievement == "누락 3건을 발견했습니다."
    assert entry.title == "업무 수행 내역"


@pytest.mark.parametrize(
    "text",
    [
        "목표를 달성했습니다.",
        "목표도 달성했습니다.",
        "목표는 달성했습니다.",
        "목표를 모두 달성했습니다.",
        "목표를 100% 달성했습니다.",
        "목표치 달성에 성공했습니다.",
        "목표를 충족했습니다.",
        "목표를 완수했습니다.",
        "목표를 초과했습니다.",
        "목표를 이뤄 냈습니다.",
        "목표를 초과 달성했습니다.",
    ],
)
def test_goal_claims_are_found(text):
    assert safety.goal_claim(text, "신청서를 대조했습니다.")
    # 사용자가 근거에 직접 적은 달성은 막지 않습니다.
    assert not safety.goal_claim(text, text)


@pytest.mark.parametrize(
    "text",
    [
        "목표 달성 여부를 확인했습니다.",
        "목표 초과 달성 여부를 확인했습니다.",
        "목표를 달성하지는 않았지만 신청서를 대조했습니다.",
        "목표를 달성하지 못했습니다.",
        "목표 달성률을 집계했습니다.",
        "목표 달성을 지원했습니다.",
    ],
)
def test_goal_mentions_without_claim_are_allowed(text):
    safety.validate(text, "", off_goal=True)


@pytest.mark.parametrize("text", ["010\n1234\n5678", "010  1234  5678"])
@pytest.mark.parametrize("op", ["goal", "contribution"])
def test_sensitive_value_cannot_be_split_by_whitespace(client, op, text):
    assert post(client, op, text).status_code == 400


def test_ai_keeps_contribution_when_answer_has_none():
    s, sent = live(analysis(), analysis(action="신청서를 정리했습니다."))
    s.run(P[0], text=TEXT)
    s.run(P[0], "contribution", HELP)
    # 칸으로 답했으면 기여 질문을 닫습니다.
    assert s.r.entries[P[0]].turns[-1].action == "DRAFT"
    s.run(P[0], text="신청서를 정리했습니다.")
    assert sent[1]["previous"]["contribution"] == HELP
    assert s.r.entries[P[0]].body.endswith(HELP)


def test_remaining_questions_skip_contribution_that_is_not_asked():
    s, _ = live(analysis(result="", achievement=""))
    s.run(P[0], text=TEXT)
    assert s.remaining_questions(P[0]) == 2
    s.run(P[0], "skip")
    assert s.remaining_questions(P[0]) == 0


def test_contribution_question_leaves_room_for_competency():
    s, _ = live(
        analysis(situation="", action="", result="", achievement=""),
        analysis(result="", achievement=""),
        analysis(),
    )
    s.run(P[0], text="가상 신청서 업무입니다.")
    s.run(P[0], text="신청서를 제가 대조했습니다.")
    s.run(P[0], text="누락 3건을 발견했습니다.")
    x = s.r.experiences[s.r.entries[P[0]].source]
    assert len(x.asked) == 2 and "기여" not in x.asked
    assert s.remaining_questions(P[0]) == 0


def test_contribution_number_is_grounded_at_confirm(client):
    text = "팀의 재작업 2건을 막았습니다."
    assert post(client, "contribution", text).status_code == 200
    assert post(client, "confirm").status_code == 200


@pytest.mark.parametrize(
    "keep_goal,other_goal,expected",
    [
        ((GOAL, ""), (GOAL, ""), (GOAL, False)),
        ((GOAL, ""), ("", ""), (GOAL, False)),
        ((GOAL, ""), ("다른 목표", ""), ("", False)),
        ((GOAL, ""), ("", OFF_GOAL), ("", False)),
        (("", OFF_GOAL), (GOAL, ""), ("", False)),
        (("", ""), ("", OFF_GOAL), ("", False)),
        (("", OFF_GOAL), ("", OFF_GOAL), ("", True)),
    ],
)
def test_merge_does_not_spread_goal(keep_goal, other_goal, expected):
    client = TestClient(api.app)
    client.get(URL)
    memo = (
        "- 신청서 점검: 제가 가상 신청서를 대조해 누락 3건을 발견함\n"
        "- 양식 정리: 제가 가상 양식을 정리해 문의가 줄었음"
    )
    keep, absorb = (
        item["id"] for item in post(client, "import", memo).json()["imports"]
    )
    post(client, "goal", *keep_goal, key=P[0])
    post(client, "goal", *other_goal, key=P[1])
    x = experience(post(client, "merge", absorb, keep).json())
    assert (x["goal_name"], x["off_goal"]) == expected


# 화면


def test_web_has_goal_and_contribution_inputs():
    for text in (
        "연결 목표와 기여",
        "aria-label={label}",
        'label="연결 목표"',
        'label="기여"',
        "기여: [],",
        "연초 목표에 없던 업무예요",
        'act("goal"',
        'act("contribution"',
        "연결 목표 · ",
    ):
        assert text in MAIN, text
