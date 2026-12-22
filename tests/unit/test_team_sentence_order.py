"""셀프 초안에서 팀이 한 일이 본인이 맡은 일로 읽히지 않게 합니다(#203). 모두 지어낸 가상 사례입니다."""

import pytest

from review_chatbot.domain.models import C, O, P
from review_chatbot.services.review import ReviewService

INTRO = "제가 맡은 부분은 다음과 같습니다."
TEAM = "팀은 안내문을 배포했습니다."
CHAT = f"제가 가상 신청서를 점검했습니다. {TEAM} 누락이 줄었습니다."
SPLIT_OWN = "제가 가상 신청서를 대조했고 팀은 안내문을 배포했습니다."
SPLIT_TEAM = "우리 팀이 안내문을 배포했고 제가 가상 신청서를 대조해 누락 3건을 찾았습니다."
CHECKED = "가상 신청서를 점검했습니다."


def draft(text, op="chat", key=P[0]):
    s = ReviewService()
    s.run(key, op, text=text)
    return s


def experience(s, key=P[0]):
    return s.r.experiences[s.r.entries[key].source]


@pytest.mark.parametrize(
    ("op", "text", "body"),
    [
        ("chat", CHAT, f"{TEAM} {INTRO} {CHECKED} 누락이 줄었습니다."),
        ("chat", f"{TEAM} 제가 {CHECKED}", f"{TEAM} {INTRO} {CHECKED}"),
        ("import", SPLIT_OWN, f"{TEAM} {INTRO} 제가 가상 신청서를 대조했습니다."),
        (
            "import",
            SPLIT_TEAM,
            (
                f"우리 팀이 안내문을 배포했습니다. {INTRO} 제가 가상 신청서를 대조했습니다. "
                "누락 3건을 찾았습니다."
            ),
        ),
    ],
)
def test_team_sentence_comes_before_own_part(op, text, body):
    assert draft(text, op).r.entries[P[0]].body == body


@pytest.mark.parametrize(
    ("text", "field", "sentence"),
    [
        (SPLIT_OWN, "action", "제가 가상 신청서를 대조했습니다."),
        (SPLIT_TEAM, "team_action", "우리 팀이 안내문을 배포했습니다."),
    ],
)
def test_split_clause_is_closed_in_evidence(text, field, sentence):
    assert getattr(experience(draft(text, "import")), field) == sentence


def test_draft_without_team_is_unchanged():
    s = draft(f"제가 {CHECKED} 누락이 줄었습니다.")
    assert s.r.entries[P[0]].body == f"{INTRO} {CHECKED} 누락이 줄었습니다."


def test_role_correction_keeps_team_before_own_part():
    s = draft("제가 반려 사유를 분류하고 확인표를 만들었습니다.")
    s.run(P[0], text="사실 확인표는 팀이 만들었습니다. 저는 반려 사유만 분류했습니다.")
    assert s.r.entries[P[0]].body == (
        f"사실 확인표는 팀이 만들었습니다. {INTRO} 반려 사유만 분류했습니다."
    )


def test_team_number_before_intro_passes_evidence_check():
    s = draft(
        "제가 가상 신청서 40건을 점검했습니다. 팀은 안내문 12부를 배포했습니다. 누락이 줄었습니다."
    )
    assert s.r.entries[P[0]].body.startswith(f"팀은 안내문 12부를 배포했습니다. {INTRO} ")


def competency(s):
    s.run(P[0], "confirm")
    s.run(C[0], "link", source=P[0])
    s.run(C[0], text="누락 원인을 분석했습니다.")
    return s.r.entries[C[0]].body


def test_competency_draft_puts_team_sentence_last():
    body = competency(draft(CHAT))
    assert body.startswith(f"{C[0]} 관련 행동입니다. {CHECKED}")
    assert body.endswith(TEAM)


def test_revise_removes_intro_after_team_sentence():
    s = draft(CHAT)
    s.run(P[0], text="표현 수정해 주세요")
    proposal = s.r.entries[P[0]].proposal
    assert "제가 맡은 부분은" not in proposal and proposal.count("팀은 안내문을") == 1


def test_overall_has_no_intro_and_one_team_sentence():
    s = draft(CHAT)
    competency(s)
    s.run(P[0], "accept")
    s.run(C[0], "accept")
    s.run(O, "overall")
    body = s.r.entries[O].body
    assert "제가 맡은 부분은" not in body and body.count("팀은 안내문을") == 1


def test_overall_after_team_sentence_is_edited_out_is_unchanged():
    s = draft(CHAT)
    competency(s)
    s.run(P[0], "edit", f"{INTRO} {CHECKED} 누락이 줄었습니다.")
    s.run(P[0], "confirm")
    s.run(C[0], "confirm")
    s.run(O, "overall")
    # develop(5e8bb24)에서 확인한 값입니다. 본문에 빠진 문장이 있으면 실적 전체를 앞에 붙입니다.
    assert s.r.entries[O].body == (
        f"{C[0]} 사례 · {TEAM} {CHECKED} 누락 원인을 분석했습니다. 누락이 줄었습니다."
    )


def test_downward_draft_is_unchanged():
    s = ReviewService()
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", "하향 1차")
    s.run(P[0], text=f"피평가자가 {CHECKED} {TEAM} 누락이 줄었습니다.")
    body = s.r.entries[P[0]].body
    assert body.startswith("피평가자는 ") and body.endswith(TEAM)
