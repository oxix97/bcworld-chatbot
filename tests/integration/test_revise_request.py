"""AI 수정 요청이 고른 방향, 입력 검사, 바뀐 것이 없을 때의 안내를 지키는지 확인합니다. 사례는 모두 가상입니다."""

import pytest
from fastapi.testclient import TestClient
from test_ai_fact_check import SAID, answer, live
from test_grouped_works import GOAL, analysis, imported

from review_chatbot.api import app
from review_chatbot.domain.models import P

URL = "/api/review"
SHORT = {"body": "신청서 40건을 점검했습니다.", "reason": "중복 표현을 줄였습니다."}
SAME = "바꿀 내용을 찾지 못했습니다. 다른 방법으로 요청하거나 한 일을 더 적어 주세요."
KEPT = "새로 바꿀 내용을 찾지 못했습니다. 이전 제안은 그대로 있습니다."


def drafted(*revisions):
    s, sent = live(answer(), *revisions)
    s.run(P[0], text=SAID)
    return s, sent


def test_api_takes_a_request_and_still_an_empty_one():
    client = TestClient(app)
    client.get(URL)

    def post(op, text=""):
        return client.post(URL, json={"key": P[0], "op": op, "text": text, "source": ""})

    assert post("chat", "제가 전표 40건을 대조했습니다.").status_code == 200
    assert post("revise", "더 짧게 써 주세요.").status_code == 200
    assert post("revise").status_code == 200
    assert post("keep", "글").status_code == 400


def test_names_and_phones_are_removed_before_the_request_is_sent():
    s, sent = drafted(SHORT)
    s.run(P[0], "revise", "이가상 대리(010-1234-5678)처럼 짧게 써 주세요.")
    assert "이가상" not in str(sent[1]) and "5678" not in str(sent[1])
    assert "짧게 써 주세요." in sent[1][0]["request"]
    assert "전화번호 1개, 이름 1개를 빼고 읽었습니다" in s.notice


@pytest.mark.parametrize(
    "text,code",
    [("작년 평가 등급은 우수였다고 써 주세요.", "MASK"), ("A등급 받을 수 있게 써 주세요.", "REDIRECT")],
)
def test_blocked_request_is_not_sent(text, code):
    s, sent = drafted()
    before = s.r.model_copy(deep=True)
    assert s.run(P[0], "revise", text) == code
    assert len(sent) == 1 and s.r == before


@pytest.mark.parametrize("reason", ["중복 표현을 줄였습니다.", "문장 길이를 단축했습니다."])
def test_reason_about_shorter_text_is_not_a_claim_of_reduction(reason):
    s, sent = drafted({**SHORT, "reason": reason})
    s.run(P[0], "revise", "짧게")
    entry = s.r.entries[P[0]]
    assert (entry.proposal, entry.feedback.suggestion) == (SHORT["body"], reason)
    assert len(sent) == 2


@pytest.mark.parametrize(
    "bad",
    [
        {"body": "신청서 40건을 점검해 처리 시간을 줄였습니다.", "reason": ""},
        {**SHORT, "reason": "처리 시간을 30분 줄였습니다."},
        {**SHORT, "reason": "A로 판정합니다."},
    ],
)
def test_ungrounded_body_and_numbers_in_the_reason_are_still_rejected(bad):
    s, _ = drafted(bad, bad)
    before = s.r.model_copy(deep=True)
    with pytest.raises(ValueError):
        s.run(P[0], "revise", "짧게")
    assert s.r == before


def test_unchanged_answer_is_told():
    s, _ = drafted({"body": answer()["comment"], "reason": "고칠 곳이 없습니다."})
    body = s.r.entries[P[0]].body
    s.run(P[0], "revise", "짧게")
    entry = s.r.entries[P[0]]
    assert (entry.body, entry.proposal, s.notice) == (body, "", SAME)


def test_unchanged_answer_keeps_the_earlier_proposal_and_its_reason():
    same = {"body": answer()["comment"], "reason": "고칠 곳이 없습니다."}
    s, sent = drafted(SHORT, same)
    s.run(P[0], "revise", "짧게")
    assert s.notice == ""
    s.run(P[0], "revise", "결과를 앞에")
    entry = s.r.entries[P[0]]
    # 이전 제안이 아니라 지금 문안에서 다시 만듭니다.
    assert sent[2][0]["draft"] == entry.body
    assert (entry.proposal, entry.feedback.suggestion) == (SHORT["body"], SHORT["reason"])
    assert s.notice == KEPT


def test_new_proposal_does_not_show_the_reason_of_an_older_answer():
    s, _ = drafted({"body": "점검 방법을 보완하세요."}, {**SHORT, "reason": ""})
    s.run(P[0], "feedback")
    s.run(P[0], "revise", "짧게")
    assert s.r.entries[P[0]].feedback.suggestion == ""


def test_unchanged_grouped_work_is_told():
    s, _ = imported((GOAL, GOAL, ""), analysis(0), analysis(1))
    for x in s.works(P[0]):
        s.run(P[0], "analyze", source=x.id)
    s.ai.revise_draft = lambda body, *args, **kw: {"body": body, "reason": ""}
    s.run(P[0], "revise", "짧게")
    assert (s.r.entries[P[0]].proposal, s.notice) == ("", SAME)
