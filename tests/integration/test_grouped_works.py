"""한 목표에 업무를 여러 건 묶는 흐름을 확인합니다. 외부 요청은 없습니다(#242)."""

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
from review_chatbot.domain.models import OFF_GOAL, UNUSED_SLOT, C, O, P
from review_chatbot.services.review import ReviewService

URL = "/api/review"
MEMO = (
    "- 신청서 점검: 제가 가상 신청서 40건을 대조해 누락 3건을 발견함\n"
    "- 양식 정리: 제가 가상 양식 12종을 검토해 오류 5건을 발견함\n"
    "- 안내문 배포: 제가 가상 안내문 7부를 확인해 오타 2건을 발견함\n"
    "- 설명회 모집: 가상 설명회 모집 목표 40명 중 실제 28명만 참석해 미달했으나,"
    " 제가 안내 문안을 보완해 다시 전달함"
)
GOAL = "신청 업무 개선"
FAKE = OpenAIFake()
MAIN = re.sub(
    r"\s+",
    " ",
    (Path(__file__).resolve().parents[2] / "web/src/main.tsx").read_text(
        encoding="utf-8"
    ),
)


def post(client, op, text="", source="", key=P[0], status=200):
    res = client.post(URL, json={"key": key, "op": op, "text": text, "source": source})
    assert res.status_code == status, res.text
    return res.json()


def paragraphs(data, key=P[0]):
    """초안을 {업무 제목: 본문}으로 나눕니다."""
    body = data["review"]["entries"][key]["body"]
    return dict(part.split("\n", 1) for part in body.split("\n\n"))


@pytest.fixture
def client():
    client = TestClient(api.app)
    client.get(URL)
    post(client, "import", MEMO)
    return client


@pytest.fixture
def ids(client):
    return {i["title"]: i["id"] for i in client.get(URL).json()["imports"]}


def group(client, ids, *titles, key=P[0]):
    """titles의 첫 업무를 대표로 배정하고 나머지를 묶습니다."""
    data = post(client, "assign", source=ids[titles[0]], key=key)
    for title in titles[1:]:
        data = post(client, "group", source=ids[title], key=key)
    return data


def test_grouped_drafts_do_not_mix(client, ids):
    data = group(client, ids, "신청서 점검", "양식 정리", "안내문 배포")
    entry = data["review"]["entries"][P[0]]
    assert entry["source"] == ids["신청서 점검"]
    assert entry["extras"] == [ids["양식 정리"], ids["안내문 배포"]]
    assert entry["title"] == "신청서 점검 외 2건"
    parts = paragraphs(data)
    assert list(parts) == ["신청서 점검", "양식 정리", "안내문 배포"]
    for title, own, others in (
        ("신청서 점검", "3건", ("12종", "5건", "7부")),
        ("양식 정리", "12종", ("40건", "3건", "7부")),
        ("안내문 배포", "7부", ("40건", "12종", "5건")),
    ):
        assert own in parts[title]
        assert not any(other in parts[title] for other in others)
    slots = {i["title"]: i["slot"] for i in data["imports"]}
    assert slots["양식 정리"] == slots["안내문 배포"] == P[0]
    assert data["draft_segments"][P[0]] is None
    post(client, "confirm")


def test_group_limit_and_wrong_requests(client, ids):
    group(client, ids, "신청서 점검", "양식 정리", "안내문 배포")
    before = client.get(URL).json()["review"]
    post(client, "group", source=ids["설명회 모집"], status=400)
    post(client, "group", source="없는 업무", status=400)
    post(client, "group", status=400)
    post(client, "group", source=ids["설명회 모집"], key=C[0], status=400)
    post(client, "group", source=ids["양식 정리"])  # 이미 묶인 업무
    assert client.get(URL).json()["review"] == before


def test_ungroup_and_change_lead(client, ids):
    group(client, ids, "신청서 점검", "양식 정리")
    data = post(client, "assign", source=ids["양식 정리"])
    entry = data["review"]["entries"][P[0]]
    assert (entry["source"], entry["extras"]) == (
        ids["양식 정리"],
        [ids["신청서 점검"]],
    )
    assert list(paragraphs(data)) == ["양식 정리", "신청서 점검"]
    # 대표를 빼면 남은 업무가 대표가 됩니다.
    data = post(client, "assign", source=ids["양식 정리"], key=UNUSED_SLOT)
    entry = data["review"]["entries"][P[0]]
    assert (entry["source"], entry["extras"]) == (ids["신청서 점검"], [])
    assert entry["title"] == "신청서 점검" and "\n" not in entry["body"]


def test_assigning_new_lead_moves_whole_group_to_unused(client, ids):
    group(client, ids, "신청서 점검", "양식 정리")
    data = post(client, "assign", source=ids["안내문 배포"])
    assert data["review"]["entries"][P[0]]["extras"] == []
    slots = {i["title"]: i["slot"] for i in data["imports"]}
    assert slots["신청서 점검"] == slots["양식 정리"] == UNUSED_SLOT


def test_group_shares_goal(client, ids):
    group(client, ids, "신청서 점검", "양식 정리")
    data = post(client, "goal", GOAL)
    works = data["review"]["experiences"]
    assert works[ids["신청서 점검"]]["goal_name"] == GOAL
    assert works[ids["양식 정리"]]["goal_name"] == GOAL
    # 목표가 빈 업무를 묶으면 그 성과의 목표를 따릅니다.
    data = post(client, "group", source=ids["안내문 배포"])
    assert data["review"]["experiences"][ids["안내문 배포"]]["goal_name"] == GOAL


@pytest.mark.parametrize("other", [("다른 목표", ""), ("", OFF_GOAL)])
def test_group_rejects_different_goal(client, ids, other):
    post(client, "assign", source=ids["신청서 점검"])
    post(client, "assign", source=ids["양식 정리"], key=P[1])
    post(client, "goal", GOAL)
    post(client, "goal", *other, key=P[1])
    before = client.get(URL).json()["review"]
    post(client, "group", source=ids["양식 정리"], status=400)
    assert client.get(URL).json()["review"] == before


def test_edit_checks_each_work_with_its_own_facts(client, ids):
    data = group(client, ids, "신청서 점검", "양식 정리")
    body = data["review"]["entries"][P[0]]["body"]
    # 결과를 서로 바꾸면 두 업무의 근거를 합친 대조로는 잡지 못합니다.
    swapped = (
        body.replace("누락 3건", "@").replace("오류 5건", "누락 3건").replace("@", "오류 5건")
    )
    assert swapped != body
    before = client.get(URL).json()["review"]
    for text in (
        swapped,
        swapped.replace("대조했습니다. ", "대조했습니다.\n\n"),
        swapped.replace("\n\n", "\n\n\n"),
        swapped.replace("신청서 점검\n", "신청서 점검 \n"),
        swapped.replace("\n", "\r\n"),
        swapped.replace("양식 정리\n", ""),
        body.replace("양식 정리\n", ""),  # 제목이 없으면 어느 업무인지 알 수 없습니다.
    ):
        post(client, "edit", text, status=400)
    assert client.get(URL).json()["review"] == before
    # 본문에 빈 줄이 있어도 업무별로 나눕니다.
    post(client, "edit", body.replace("대조했습니다. ", "대조했습니다.\n\n"))
    # 제목을 남기고 표현만 고친 문안은 받습니다.
    post(client, "edit", body.replace("제가 맡은 부분은 다음과 같습니다. ", ""))
    post(client, "confirm")


def test_changing_group_rechecks_confirmed_draft(client, ids):
    group(client, ids, "신청서 점검")
    post(client, "confirm")
    data = post(client, "group", source=ids["양식 정리"])
    assert data["review"]["entries"][P[0]]["status"] == "NEEDS_REVIEW"
    post(client, "confirm")
    data = post(client, "assign", source=ids["양식 정리"], key=UNUSED_SLOT)
    assert data["review"]["entries"][P[0]]["status"] == "NEEDS_REVIEW"


def test_edited_draft_is_kept_as_is_when_grouping(client, ids):
    group(client, ids, "신청서 점검")
    mine = "제가 가상 신청서 40건을 대조했습니다. 누락 3건을 발견했습니다."
    post(client, "edit", mine)
    entry = post(client, "group", source=ids["양식 정리"])["review"]["entries"][P[0]]
    assert entry["body"] == mine and "양식 정리\n" in entry["proposal"]
    post(client, "apply")
    post(client, "confirm")


def test_same_titles_are_numbered(client, ids):
    memo = (
        "- 점검: 제가 가상 신청서 40건을 대조해 누락 3건을 발견함\n"
        "- 점검: 제가 가상 양식 12종을 검토해 오류 5건을 발견함"
    )
    first, second = post(client, "import", memo)["imports"]
    assert first["title"] == second["title"]
    data = post(client, "group", source=second["id"])
    assert list(paragraphs(data)) == ["점검", "점검 (2)"]
    post(client, "confirm")


def test_group_rejects_work_without_evidence():
    s = ReviewService()
    s.run(P[0], "import", MEMO)
    other = s.r.experiences[s.r.entries[P[1]].source]
    other.action = other.result = ""
    with pytest.raises(ValueError, match="묶을 수 없습니다"):
        s.run(P[0], "group", source=other.id)


def test_chat_work_stays_lead(client, ids):
    post(client, "assign", source=ids["신청서 점검"], key=UNUSED_SLOT)
    post(client, "chat", "가상 창고 라벨을 제가 정리해 오류 9건을 발견했습니다.")
    data = post(client, "group", source=ids["양식 정리"])
    lead = data["review"]["entries"][P[0]]["source"]
    post(client, "assign", source=ids["양식 정리"], status=400)
    # 새 메모가 이 성과를 채우지 않아도 예전 묶음은 풉니다.
    data = post(client, "group", source=ids["안내문 배포"], key=P[1])
    assert data["review"]["entries"][P[0]]["source"] == lead


def test_changing_lead_starts_new_chat(client, ids):
    group(client, ids, "신청서 점검", "양식 정리")
    post(client, "skip")
    data = post(client, "assign", source=ids["양식 정리"])
    assert data["review"]["entries"][P[0]]["turns"] == []


def test_shortfall_work_in_group(client, ids):
    data = group(client, ids, "신청서 점검", "설명회 모집")
    entry = data["review"]["entries"][P[0]]
    assert entry["quality"] == "PARTIAL"
    parts = paragraphs(data)
    assert "28명" in parts["설명회 모집"] and "28명" not in parts["신청서 점검"]
    # 미달 문장을 빼고 확정할 수 없습니다.
    without = re.sub(r"설명회 모집 목표 40명.*?못했습니다\. ", "", entry["body"])
    assert without != entry["body"]
    post(client, "edit", without, status=400)
    post(client, "accept")
    item = next(i for i in data["imports"] if i["title"] == "설명회 모집")
    assert item["expected_questions"] == 0 and item["missing_fields"]


def test_merge_inside_group(client, ids):
    group(client, ids, "신청서 점검", "양식 정리", "안내문 배포")
    post(client, "goal", GOAL)
    data = post(client, "merge", ids["신청서 점검"], ids["양식 정리"])
    entry = data["review"]["entries"][P[0]]
    assert (entry["source"], entry["extras"]) == (
        ids["양식 정리"],
        [ids["안내문 배포"]],
    )
    assert "40건" in paragraphs(data)["양식 정리"]


def test_merge_with_different_goal_keeps_group_goal(client, ids):
    group(client, ids, "신청서 점검", "양식 정리")
    post(client, "goal", GOAL)
    post(client, "assign", source=ids["안내문 배포"], key=P[1])
    post(client, "goal", "다른 목표", key=P[1])
    before = client.get(URL).json()["review"]
    post(client, "merge", ids["안내문 배포"], ids["양식 정리"], status=400)
    assert client.get(URL).json()["review"] == before
    post(client, "goal", key=P[1])
    data = post(client, "merge", ids["안내문 배포"], ids["양식 정리"])
    works = data["review"]["experiences"]
    assert {works[ids[t]]["goal_name"] for t in ("신청서 점검", "양식 정리")} == {GOAL}


def test_merge_takes_place_of_grouped_work(client, ids):
    group(client, ids, "신청서 점검", "양식 정리")
    data = post(client, "merge", ids["양식 정리"], ids["안내문 배포"])
    entry = data["review"]["entries"][P[0]]
    assert (entry["source"], entry["extras"]) == (
        ids["신청서 점검"],
        [ids["안내문 배포"]],
    )


def test_new_import_drops_old_group(client, ids):
    group(client, ids, "신청서 점검", "양식 정리")
    data = post(client, "import", "제가 가상 창고 라벨 9개를 정리해 오류를 고쳤습니다.")
    entries = data["review"]["entries"]
    assert entries[P[0]]["extras"] == entries[P[1]]["extras"] == []


def test_overall_keeps_works_apart(client, ids):
    group(client, ids, "신청서 점검", "양식 정리")
    post(client, "confirm")
    skill = client.get(URL).json()["recommendations"][P[0]][0]
    post(client, "link", source=P[0], key=skill)
    data = post(client, "skip", key=skill)
    quality = data["review"]["entries"][skill]["quality"]
    post(client, "accept" if quality == "PARTIAL" else "confirm", key=skill)
    body = post(client, "overall", key=O)["review"]["entries"][O]["body"]
    assert body.index("신청서 점검 업무입니다.") < body.index("40건")
    assert body.index("양식 정리 업무입니다.") < body.index("12종")
    assert body.count("5건") == 1


def test_downward_group():
    client = TestClient(api.app)
    client.get(URL)
    post(client, "role", "직책자")
    post(client, "stage", "하향 1차")
    imports = post(client, "import", MEMO.replace("제가", "피평가자가"))["imports"]
    ids = {i["title"]: i["id"] for i in imports}
    data = group(client, ids, "신청서 점검", "양식 정리")
    assert not re.search(r"제가|저는", data["review"]["entries"][P[0]]["body"])
    post(client, "confirm")


# AI를 켠 경우

NAMES = ("신청서 점검", "양식 정리", "안내문 배포")
LINES = (
    "제가 신청서를 대조해 누락 3건을 발견했습니다.",
    "제가 양식을 정리해 문의 5건을 해결했습니다.",
    "제가 안내문 7부를 작성했습니다.",
)


def case(i, goal=""):
    return dict.fromkeys(SplitCase.model_fields, "") | {
        "title": NAMES[i],
        "action": LINES[i].removeprefix("제가 "),
        "source_quote": LINES[i],
        "goal_name": goal,
    }


def analysis(i, **updates):
    own = LINES[i].removeprefix("제가 ")
    return {
        "situation": "",
        "task": "",
        "team_action": "",
        "action": own,
        "result": own,
        "conflict": False,
        "multiple": False,
        "reject": False,
        "competencies": [],
        "title": NAMES[i],
        "achievement": own,
        "comment": own,
        "feedback": "행동이 명확합니다.",
        **updates,
    }


def live(*answers):
    sent, queue = [], iter(answers)

    def handler(request):
        sent.append(json.loads(FAKE.sent(request).text))
        return FAKE.answer(next(queue))

    settings = Settings(provider="openai", key="test-only", retries=0)
    return ReviewService(client=LLMClient(settings, httpx.MockTransport(handler))), sent


def imported(goals, *answers):
    # 목표가 없는 업무 줄은 목표 줄보다 위에 둡니다. 아래에 두면 그 목표가 채워집니다(#287).
    lines = list(zip(goals, LINES, strict=True))
    goal_lines = [f"목표: {g}" for g in dict.fromkeys(goals) if g]
    if goal_lines:
        # 어느 업무의 목표인지 알 수 없는 메모라야 AI가 나눈 업무를 묶습니다(#289).
        goal_lines.append("목표: 쓰지 않는 목표")
    memo = "\n".join(
        [line for goal, line in lines if not goal]
        + goal_lines
        + [line for goal, line in lines if goal]
    )
    cases = [case(i, goal) for i, goal in enumerate(goals)]
    s, sent = live({"cases": cases, "reject": False}, *answers)
    s.run(P[0], "import", memo)
    return s, sent


def titles(s, key):
    return [x.title for x in s.works(key)]


def test_ai_import_groups_works_with_same_goal():
    s, _ = imported((GOAL, "안내 개선", GOAL))
    assert titles(s, P[0]) == [NAMES[0], NAMES[2]]
    assert titles(s, P[1]) == [NAMES[1]]


def test_ai_import_fills_next_slot_when_group_is_full():
    cases = [
        case(0, GOAL) | {"title": f"점검 {n}"} for n in ("가", "나", "다", "라")
    ]
    s, _ = live({"cases": cases, "reject": False})
    s.run(P[0], "import", f"목표: {GOAL}\n목표: {GOAL}\n{LINES[0]}")
    assert [len(s.works(p)) for p in P] == [3, 1]


def test_ai_import_without_goal_is_not_grouped():
    s, _ = imported(("", "", ""))
    assert [len(s.works(p)) for p in P] == [1, 1]


def test_ai_analyzes_each_work_separately():
    s, sent = imported((GOAL, GOAL, GOAL), analysis(0), analysis(1), analysis(2))
    works = s.works(P[0])
    assert s.pending_analysis() == [P[0]]
    assert s.pending_works() == [x.id for x in works]
    for x in works:
        s.run(P[0], "analyze", source=x.id)
    assert s.pending_analysis() == s.pending_works() == []
    for i, message in enumerate(sent[1:]):
        text = json.dumps(message, ensure_ascii=False)
        assert LINES[i] in text
        assert not any(LINES[j] in text for j in range(3) if j != i)


FOUND = {
    "action": "신청서를 대조했습니다.",
    "comment": "신청서를 대조했습니다.",
    "result": "누락 3건을 발견했습니다.",
    "achievement": "누락 3건을 발견했습니다.",
}
NO_RESULT = {"result": "", "achievement": ""}


@pytest.mark.parametrize(
    ("lead", "other", "expected"),
    [
        (FOUND, NO_RESULT, f"{NAMES[0]}: 누락 3건을 발견했습니다."),
        (NO_RESULT, NO_RESULT, ""),
        # 실적이 셀프 코멘트와 같은 문장이면 실적을 비웁니다.
        ({}, {}, ""),
    ],
)
def test_ai_group_achievement_skips_works_without_one(lead, other, expected):
    """실적이 없는 업무는 제목만 있는 줄로 남기지 않습니다(#279)."""
    s, _ = imported((GOAL, GOAL, ""), analysis(0, **lead), analysis(1, **other))
    for x in s.works(P[0]):
        s.run(P[0], "analyze", source=x.id)
    entry = s.r.entries[P[0]]
    assert entry.achievement == expected
    assert f"{NAMES[1]}\n" in entry.body
    s.run(P[0], "accept")
    assert s.r.entries[P[0]].achievement == expected


def test_ai_answer_with_other_works_number_is_rejected():
    s, _ = imported(
        (GOAL, GOAL, ""), *[analysis(0, comment="문의 5건을 해결했습니다.")] * 2
    )
    before = s.r.model_copy(deep=True)
    with pytest.raises(ValueError):
        s.run(P[0], "analyze", source=s.works(P[0])[0].id)
    assert s.r == before


def test_ai_conflict_in_grouped_work_blocks_confirm():
    s, _ = imported((GOAL, GOAL, ""), analysis(0), analysis(1, conflict=True))
    for x in s.works(P[0]):
        s.run(P[0], "analyze", source=x.id)
    assert NAMES[1] not in s.r.entries[P[0]].body
    # 답이 대표 업무에 적히지 않도록 어느 업무인지, 무엇을 할지 알립니다.
    reply = s.r.entries[P[0]].turns[-1].reply
    assert NAMES[1] in reply and "대표로 바꾼 뒤" in reply
    with pytest.raises(ValueError, match="함께 묶은 업무"):
        s.run(P[0], "accept")


def test_ai_revises_each_work_separately():
    revised = [
        {"body": f"{LINES[i].removeprefix('제가 ')} 확인도 마쳤습니다.", "reason": ""}
        for i in range(2)
    ]
    s, sent = imported((GOAL, GOAL, ""), analysis(0), analysis(1), *revised)
    for x in s.works(P[0]):
        s.run(P[0], "analyze", source=x.id)
    s.run(P[0], "revise", "간결하게")
    assert "3건" in sent[3]["draft"] and "5건" not in json.dumps(sent[3])
    assert "5건" in sent[4]["draft"] and "3건" not in json.dumps(sent[4])
    proposal = s.r.entries[P[0]].proposal
    assert [p.split("\n")[0] for p in proposal.split("\n\n")] == list(NAMES[:2])


def test_ai_revision_with_other_works_number_is_rejected():
    s, _ = imported(
        (GOAL, GOAL, ""),
        analysis(0),
        analysis(1),
        {"body": LINES[0].removeprefix("제가 "), "reason": ""},
        *[{"body": "신청서를 대조해 누락 3건을 발견했습니다.", "reason": ""}] * 2,
    )
    for x in s.works(P[0]):
        s.run(P[0], "analyze", source=x.id)
    before = s.r.model_copy(deep=True)
    with pytest.raises(ValueError):
        s.run(P[0], "revise", "간결하게")
    assert s.r == before


def test_off_goal_applies_to_every_work_in_group():
    claim = "안내문 7부를 작성해 목표를 달성했습니다."
    s, _ = imported(
        (GOAL, "", GOAL), analysis(0), analysis(2, comment=claim, achievement=claim)
    )
    for x in s.works(P[0]):
        s.run(P[0], "analyze", source=x.id)
    s.run(P[0], "goal", "", OFF_GOAL)
    entry = s.r.entries[P[0]]
    assert all(x.off_goal for x in s.works(P[0]))
    assert "달성" not in entry.body + entry.achievement and "7부" in entry.body


# 화면


def test_web_can_group_works():
    for text in (
        "에 함께 묶기",
        "대표로 바꾸기",
        "묶음에서 빼기",
        'act("group"',
        "disabled={locked || !inSlot || grouped}",
        "묶은 업무 바꾸기",
        "질문은 대표 업무에 대해서만 합니다.",
        "pending_works",
    ):
        assert text in MAIN, text


def split_goals(memo, cases):
    """AI가 메모를 cases로 나눴을 때 {업무명: 연결 목표}입니다. 배정은 test_goal_performance.py에서 봅니다."""
    s, _ = live({"cases": cases, "reject": False})
    return {c.title: c.goal_name for c in s.ai.split_memo("\n".join(memo)).cases}


def test_ai_import_fills_missing_goal_from_the_goal_line():
    cases = [case(0, GOAL), case(1), case(2, NAMES[2])]
    found = split_goals([f"올해 목표: {GOAL}", *LINES], cases)
    assert found == dict.fromkeys(NAMES, GOAL)


def test_ai_import_keeps_the_goal_the_ai_chose():
    cases = [case(0, GOAL), case(1, "안내 개선"), case(2)]
    found = split_goals([f"목표: {GOAL}", *LINES[:2], "목표: 안내 개선", LINES[2]], cases)
    assert found == {NAMES[0]: GOAL, NAMES[1]: "안내 개선", NAMES[2]: "안내 개선"}


TASKS = {
    "안내문 정비": "- 안내문 정비: 제가 안내문을 새로 작성함",
    "상자 보관": "- 상자 보관: 제가 빈 상자를 정리함",
    "별자리 교실": "- 별자리 교실: 제가 별자리 교실을 안내함",
}


def task_cases(**goals):
    """AI가 업무마다 goals의 목표를 적은 답입니다."""
    return [
        dict.fromkeys(SplitCase.model_fields, "")
        | {
            "title": name,
            "action": line.split(": ")[1],
            "source_quote": line,
            "goal_name": goals[name.replace(" ", "_")],
        }
        for name, line in TASKS.items()
        if name.replace(" ", "_") in goals
    ]


def linked(memo, **goals):
    """AI가 업무마다 goals의 목표를 적었을 때 가져온 (업무명: 연결 목표)와 성과별 업무입니다."""
    s, _ = live({"cases": task_cases(**goals), "reject": False})
    s.run(P[0], "import", "\n".join(memo))
    found = {s.r.experiences[i].title: s.r.experiences[i].goal_name for i in s.r.import_ids}
    return found, [titles(s, k) for k in P]


def test_goal_named_like_the_work_is_kept_when_the_memo_has_that_goal_line():
    memo = ("목표: 안내문 정비", "목표: 행사 운영", TASKS["안내문 정비"], TASKS["별자리 교실"])
    found, slots = linked(memo, 안내문_정비="안내문 정비", 별자리_교실="행사 운영")
    assert found == {"안내문 정비": "안내문 정비", "별자리 교실": "행사 운영"}
    assert slots == [["안내문 정비"], ["별자리 교실"]]


@pytest.mark.parametrize("copied", ["", "상자 보관"], ids=["blank", "work-name"])
@pytest.mark.parametrize(
    "heading",
    ["목표 외 업무", "목표 외 업무:", "[목표 외 업무]", "기타 업무", "2. 기타 업무", "2) 목표 외 업무"],
)
def test_work_under_an_off_goal_heading_gets_no_goal(heading, copied):
    memo = ("올해 목표: 관람 안내 개선", TASKS["안내문 정비"], heading, TASKS["상자 보관"])
    found = split_goals(memo, task_cases(안내문_정비="", 상자_보관=copied))
    assert found == {"안내문 정비": "관람 안내 개선", "상자 보관": ""}


@pytest.mark.parametrize(
    "goal_lines",
    [
        ("목표: 관람 안내 개선", "목표: 행사 운영"),
        ("[목표 A] 관람 안내 개선", "[목표 B] 행사 운영"),
    ],
    ids=["labelled", "bracketed"],
)
def test_goals_listed_before_the_works_fill_nothing(goal_lines):
    memo = (*goal_lines, *TASKS.values())
    found, slots = linked(
        memo, 안내문_정비="관람 안내 개선", 상자_보관="", 별자리_교실="행사 운영"
    )
    assert found == {"안내문 정비": "관람 안내 개선", "상자 보관": "", "별자리 교실": "행사 운영"}
    # 목표가 빈 업무는 다른 업무와 묶지 않고 다음 성과에 둡니다.
    assert slots == [["안내문 정비"], ["상자 보관"]]


def test_work_name_copied_as_the_goal_is_replaced_by_the_goal_line():
    memo = ("올해 목표: 관람 안내 개선", TASKS["상자 보관"])
    found = split_goals(memo, task_cases(상자_보관="상자 보관"))
    assert found == {"상자 보관": "관람 안내 개선"}
