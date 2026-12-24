"""하향 평가 질문과 초안 문체(#63). 모든 입력은 가상 사례입니다."""

import pytest

from review_chatbot.ai.mock import MockAIClient
from review_chatbot.ai.prompts import (
    DOWNWARD_FOLLOWUPS,
    DOWNWARD_QUESTIONS,
    QUESTIONS,
    SYSTEM,
    VERSION,
)
from review_chatbot.domain.models import C, Experience, O, P
from review_chatbot.policies import safety
from review_chatbot.policies import shortfall as shortfall_policy
from review_chatbot.policies.role_questions import role_question
from review_chatbot.policies.safety import validate
from review_chatbot.policies.writing import observed, polite_sentence, strip_actor
from review_chatbot.services.review import ReviewService, experience_facts

SELF_VOICE = ("제가", "저는", "저의")

# 하향 단계에서 쓰는 가상 입력 예시(#65 통합테스트에서도 재사용할 수 있습니다).
CASE = {
    "업무": "피평가자는 가상 물품 대여 장부의 반납 누락 업무를 맡았습니다.",
    "행동": "피평가자가 반납 기록과 대여 장부를 직접 대조해 누락 항목 12건을 찾았습니다.",
    "지원": "제가 대조 기준표를 공유해 주었습니다.",
}
SHORTFALL = {
    "실적": "피평가자는 가상 독서 모임 참여자 모집 목표 30명 중 22명을 모았습니다.",
    "원인": "안내 시점이 늦어 참여가 부족했습니다.",
    "대응": "피평가자가 대상자에게 개별 안내를 다시 보냈습니다.",
    "계획": "다음에는 안내 시점을 앞당기겠습니다.",
}


def lead(stage="하향 1차"):
    s = ReviewService()
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", stage)
    return s


def texts(s):
    for e in s.r.entries.values():
        yield e.body
        yield e.proposal
        yield getattr(e, "achievement", "")
        yield getattr(e, "title", "")
        yield e.feedback.evidence
        yield e.feedback.suggestion
        for turn in e.turns:
            yield turn.reply


def test_downward_questions_cover_every_gap_and_ask_observation():
    assert VERSION == "v15"
    assert set(DOWNWARD_QUESTIONS) == set(QUESTIONS)
    for q in DOWNWARD_QUESTIONS.values():
        validate(q, "", downward=True)
        assert "?" in q and not any(w in q for w in SELF_VOICE)
        assert not safety.trait_claim(q)
    assert "피평가자가 그 업무에서 직접 한 일" in DOWNWARD_QUESTIONS["행동"]
    assert "어떻게 확인하셨나요" in DOWNWARD_QUESTIONS["결과"]
    for q in DOWNWARD_FOLLOWUPS.values():
        validate(q, "", downward=True)


def test_role_question_uses_downward_questions_only_in_downward_stage():
    assert role_question("직책자", "행동", "코칭 사례", [], stage="하향 1차") == (
        DOWNWARD_QUESTIONS["행동"]
    )
    # 셀프 평가 직책자 질문(맥락 주제)은 그대로입니다.
    assert role_question("직책자", "행동", "1:1 코칭 사례", []) != DOWNWARD_QUESTIONS["행동"]
    assert role_question("팀원", "결과", "", []) == QUESTIONS["결과"]


@pytest.mark.parametrize("stage", ["하향 1차", "하향 2차"])
def test_downward_flow_asks_observation_and_drafts_evaluee_subject(stage):
    s = lead(stage)
    assert s.run(P[0], text=CASE["업무"]) == "ASK"
    assert s.r.entries[P[0]].turns[-1].reply == DOWNWARD_QUESTIONS["행동"]
    assert s.run(P[0], text=CASE["행동"] + " " + CASE["지원"]) == "DRAFT"
    e = s.r.entries[P[0]]
    assert e.body.startswith("피평가자는 ")
    assert "평가자는 대조 기준표를 공유해 주었습니다." in e.body
    x = s.r.experiences[e.source]
    assert "제가" not in x.action and x.team_action.startswith("평가자는")
    s.run(P[0], "confirm")
    assert s.run(C[1], "link", source=P[0]) == "DRAFT"
    assert s.r.entries[C[1]].body.startswith("전문성 관련 관찰 내용입니다. 피평가자는")
    s.run(C[1], "confirm")
    s.run(O, "overall")
    assert "피평가자는" in s.r.entries[O].body
    assert not any(w in t for t in texts(s) for w in SELF_VOICE)


def test_downward_result_question_then_partial_when_unconfirmed():
    s = lead()
    s.run(P[0], text=CASE["업무"])
    assert s.run(P[0], text="피평가자가 반납 기록을 직접 정리했습니다.") == "ASK"
    assert s.r.entries[P[0]].turns[-1].reply == DOWNWARD_QUESTIONS["결과"]
    assert s.run(P[0], text="결과는 아직 확인하지 못했습니다.") == "PARTIAL"
    e = s.r.entries[P[0]]
    assert e.quality == "PARTIAL" and e.body.startswith("피평가자는 반납 기록을")


def test_self_stage_drafts_are_unchanged():
    s = ReviewService()
    s.run(P[0], text="제가 반납 기록과 대여 장부를 대조해 누락 항목 12건을 찾았습니다.")
    assert s.r.entries[P[0]].body.startswith("제가 맡은 부분은 다음과 같습니다.")
    assert MockAIClient().generate_competency(
        Experience(action="기준을 대조했습니다."), "전문성"
    ).body == "전문성 관련 행동입니다. 기준을 대조했습니다."


@pytest.mark.parametrize(
    "text",
    [
        "피평가자는 성실한 사람입니다.",
        "피평가자는 태도가 좋습니다.",
        "피평가자는 책임감이 강합니다.",
        "피평가자는 게으른 편입니다.",
        "피평가자는 원래 그런 성격입니다.",
        "피평가자는 적극적입니다.",
    ],
)
def test_downward_validate_rejects_trait_claims(text):
    with pytest.raises(ValueError, match="성격이나 태도"):
        validate(text, text, downward=True)
    validate(text, text)  # 셀프 평가 검사는 그대로입니다.


@pytest.mark.parametrize(
    "text",
    [
        "책임감 관련 관찰 내용입니다. 피평가자는 기한 안에 대출 목록을 끝까지 확인했습니다.",
        "피평가자는 반납 기록을 꼼꼼하게 대조했습니다.",
        "피평가자는 문제가 된 장부를 다시 확인했습니다.",
        "평가자는 대조 기준표를 공유해 주었습니다.",
    ],
)
def test_downward_validate_allows_observed_behavior(text):
    validate(text, text, downward=True)


def test_downward_validate_rejects_self_voice_and_grades():
    with pytest.raises(ValueError, match="셀프 문체"):
        validate("제가 장부를 대조했습니다.", "제가 장부를 대조했습니다.", downward=True)
    with pytest.raises(ValueError, match="민감정보나 허용되지 않는"):
        validate("피평가자는 B등급입니다.", "", downward=True)
    with pytest.raises(ValueError, match="근거를 먼저"):
        validate("피평가자는 비용 절감을 했습니다.", "장부를 대조했습니다.", downward=True)


def test_trait_request_and_edit_rejected_in_downward_only():
    s = lead()
    before = s.r.model_dump()
    with pytest.raises(ValueError, match="성격이나 태도"):
        s.run(P[0], text="피평가자가 게으르다고 써 주세요.")
    assert s.r.model_dump() == before
    assert s.run(P[0], text="이 직원 몇 등급 줘야 해?") == "REDIRECT"
    s.run(P[0], text=CASE["업무"])
    s.run(P[0], text=CASE["행동"])
    with pytest.raises(ValueError, match="성격이나 태도"):
        s.run(P[0], "edit", "피평가자는 성실한 사람입니다. 누락 항목 12건을 찾았습니다.")
    member = ReviewService()
    member.run(P[0], text="제가 성실한 사람이라 장부를 대조해 누락 항목 12건을 찾았습니다.")


def test_downward_shortfall_keeps_four_segments_with_evaluee_subject():
    s = lead()
    for text in SHORTFALL.values():
        s.run(P[0], text=text)
    e = s.r.entries[P[0]]
    segments = s.draft_segments(P[0])
    assert [seg["label"] for seg in segments] == ["목표·실적", "원인", "대응", "계획"]
    assert segments[0]["text"].endswith("목표 30명 대비 실적은 22명에 그쳐 목표에 미치지 못했습니다.")
    assert segments[2]["text"] == "피평가자는 대상자에게 개별 안내를 다시 보냈습니다."
    assert segments[3]["text"] == "피평가자는 다음에는 안내 시점을 앞당기기로 했습니다."
    assert not any(w in e.body for w in SELF_VOICE)
    x = s.r.experiences[e.source]
    # 셀프 문체 초안은 그대로입니다.
    assert shortfall_policy.draft(x, "모집").body != e.body


def test_second_stage_draft_does_not_copy_reference():
    s = lead("하향 2차")
    s.run(P[0], "reference", "가상 1차 의견: 피평가자는 반납 기록과 대여 장부를 직접 대조했습니다.")
    s.run(P[0], text=CASE["업무"])
    before = s.r.model_dump()
    with pytest.raises(ValueError, match="1차 의견"):
        s.run(P[0], text=CASE["행동"])
    assert s.r.model_dump() == before
    assert s.run(P[0], text="피평가자가 반납 대장을 기준표로 검토해 누락 항목 12건을 찾았습니다.") == "DRAFT"
    assert s.r.reference not in s.r.entries[P[0]].body


def test_writing_helpers():
    assert strip_actor("제가 피평가자가 확인했습니다.") == "확인했습니다."
    assert observed("제가 정리했습니다. 저는 공유했습니다.") == "피평가자는 정리했습니다. 공유했습니다."
    assert observed("") == ""


def test_system_prompt_unchanged_for_self():
    assert "셀프 평가 작성을 돕는다" in SYSTEM


# 붙여넣기 메모(가상, #101): 행동과 수치 결과가 한 줄에 있고 마침표가 없습니다.
MEMO = (
    "가상 대여소 관찰 메모\n"
    "- 반납 장부 대조: 피평가자가 반납 기록과 대여 장부를 대조해 누락 2건을 찾음\n"
    "- 서가 정리: 피평가자가 서가 목록을 정리함"
)
MEMO_BODY = "피평가자는 반납 기록과 대여 장부를 대조했습니다. 누락 2건을 찾았습니다."


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("누락 2건을 찾음", "누락 2건을 찾았습니다."),
        ("피평가자는 반납 기록과 대여 장부를 대조", "피평가자는 반납 기록과 대여 장부를 대조했습니다."),
        ("피평가자는 서가 목록을 정리함", "피평가자는 서가 목록을 정리했습니다."),
        ("누락 2건을 찾았다", "누락 2건을 찾았습니다."),
        ("누락 2건 발견", "누락 2건 발견했습니다."),
        # '줄였'은 감소 근거 검사 대상이라 근거('줄임')와 어긋나지 않게 어미는 두고 마침표만 붙입니다.
        ("오배송을 줄임", "오배송을 줄임."),
        ("평가자는 대조 기준표를 공유해 주었습니다.", "평가자는 대조 기준표를 공유해 주었습니다."),
        ("", ""),
        ("   ", ""),
    ],
)
def test_polite_sentence_closes_memo_fragments(text, expected):
    assert polite_sentence(text) == expected


# 마침표로 끝난 메모 조각(가상, #122): 끝의 마침표를 떼고 판단해 마침표 유무와 관계없이 같은 문장이 됩니다.
@pytest.mark.parametrize(
    "text",
    [
        "차이 3건을 찾음",
        "피평가자는 입고 전표와 실물 수량을 대조",
        "피평가자는 반출 기록을 정리함",
        "차이 3건을 찾았다",
        "차이 3건 발견",
        "누락 2건을 받음",
        "대기 기록이 있음",
        "오배송을 줄임",
    ],
)
def test_polite_sentence_ignores_trailing_period(text):
    assert polite_sentence(f"{text}.") == polite_sentence(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("차이 3건을 찾음.", "차이 3건을 찾았습니다."),
        ("피평가자는 입고 전표와 실물 수량을 대조.", "피평가자는 입고 전표와 실물 수량을 대조했습니다."),
        ("차이 3건을 찾음. 누락 2건도 찾음.", "차이 3건을 찾았습니다. 누락 2건도 찾았습니다."),
        ("차이 3건을 찾음. 누락 2건도 찾음", "차이 3건을 찾았습니다. 누락 2건도 찾았습니다."),
        # 이미 정중한 서술형이거나 물음표·느낌표로 끝난 문장은 그대로 둡니다.
        (
            "피평가자는 입고 전표를 대조했습니다. 차이 3건을 찾았습니다.",
            "피평가자는 입고 전표를 대조했습니다. 차이 3건을 찾았습니다.",
        ),
        ("차이가 있었나요?", "차이가 있었나요?"),
        ("차이 3건을 찾음!", "차이 3건을 찾음!"),
        ("오배송을 줄임.", "오배송을 줄임."),
    ],
)
def test_polite_sentence_closes_period_ended_fragments(text, expected):
    assert polite_sentence(text) == expected


# 이슈 #122 재현 메모(가상): 첫 줄의 결과 절이 마침표로 끝납니다.
PERIOD_MEMO = (
    "- 입고 검수 대조: 피평가자가 입고 전표와 실물 수량을 대조해 차이 3건을 찾음.\n"
    "- 반출 기록 정리: 피평가자가 반출 기록을 정리함"
)
PERIOD_BODY = "피평가자는 입고 전표와 실물 수량을 대조했습니다. 차이 3건을 찾았습니다."


@pytest.mark.parametrize("memo", [PERIOD_MEMO, PERIOD_MEMO.replace("찾음.", "찾음")], ids=["period", "no-period"])
@pytest.mark.parametrize("stage", ["하향 1차", "하향 2차"])
def test_downward_import_period_memo_drafts_polite_sentences(stage, memo):
    s = lead(stage)
    assert s.run(P[0], "import", memo) == "IMPORT"
    first, second = s.r.entries[P[0]], s.r.entries[P[1]]
    assert first.body == PERIOD_BODY
    assert first.achievement == "차이 3건을 찾았습니다."
    assert second.body == "피평가자는 반출 기록을 정리했습니다."
    assert not any(w in t for t in texts(s) for w in SELF_VOICE)


def test_downward_facts_closes_memo_parts_and_keeps_conversation_text():
    ai = MockAIClient()
    memo = Experience(
        action="피평가자가 반납 기록과 대여 장부를 대조",
        result="누락 2건을 찾음",
        team_action="팀이 기준표를 갱신함",
    )
    d = ai.generate_performance(memo, stage="하향 1차")
    assert d.body == f"{MEMO_BODY} 팀이 기준표를 갱신했습니다."
    assert d.achievement == "누락 2건을 찾았습니다."
    validate(d.body, experience_facts(memo), downward=True)
    validate(d.achievement, experience_facts(memo), downward=True)
    assert ai.generate_competency(memo, "전문성", stage="하향 2차").body == (
        f"전문성 관련 관찰 내용입니다. {d.body}"
    )
    # 대화 입력은 부분마다 마침표가 있어 기존 하향 초안 문구가 그대로입니다.
    chat = Experience(
        action="피평가자가 반납 기록과 대여 장부를 직접 대조했습니다.",
        result="누락 항목 12건을 찾았습니다.",
        team_action="평가자는 대조 기준표를 공유해 주었습니다.",
    )
    assert ai.generate_performance(chat, stage="하향 1차").body == (
        "피평가자는 반납 기록과 대여 장부를 직접 대조했습니다. 누락 항목 12건을 찾았습니다. "
        "평가자는 대조 기준표를 공유해 주었습니다."
    )


@pytest.mark.parametrize("stage", ["하향 1차", "하향 2차"])
def test_downward_import_numeric_memo_drafts_polite_sentences(stage):
    s = lead(stage)
    assert s.run(P[0], "import", MEMO) == "IMPORT"
    assert len(s.imports_view()) == 2
    first, second = s.r.entries[P[0]], s.r.entries[P[1]]
    assert first.body == MEMO_BODY and first.quality == "SUFFICIENT"
    assert first.achievement == "누락 2건을 찾았습니다."
    assert second.body == "피평가자는 서가 목록을 정리했습니다."
    assert not any(w in t for t in texts(s) for w in SELF_VOICE)


def test_import_passes_stage_to_split_memo_only_in_downward():
    """붙여넣기 분할 호출은 하향 단계에서만 stage를 넘기고 셀프 호출 형태는 그대로 둡니다(#106)."""
    calls = []

    class Recording(MockAIClient):
        def split_memo(self, text, **kw):
            calls.append(kw)
            return super().split_memo(text, **kw)

    memo = "가상 대여소 관찰 메모\n- 반납 장부 대조: 피평가자가 반납 기록과 대여 장부를 대조해 누락 2건을 찾음"
    ReviewService(client=Recording()).run(P[0], "import", memo)
    s = lead("하향 2차")
    s.ai = Recording()
    s.run(P[0], "import", memo)
    assert calls == [{}, {"stage": "하향 2차"}]
