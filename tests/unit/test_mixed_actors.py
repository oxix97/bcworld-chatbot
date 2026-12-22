"""한 문장에 섞인 다른 사람의 일은 팀 행동으로 나눕니다(#211). 모두 지어낸 가상 사례입니다."""

import pytest

from review_chatbot.domain.models import P
from review_chatbot.services.review import ReviewService

I = "제가 맡은 부분은 다음과 같습니다."


def record(op, text, *, stage=""):
    s = ReviewService()
    if stage:
        s.run(P[0], "role", "직책자")
        s.run(P[0], "stage", stage)
    s.run(P[0], op, text)
    entry = s.r.entries[P[0]]
    return s.r.experiences[entry.source], entry.body


@pytest.mark.parametrize(
    ("op", "text", "body"),
    [
        (
            "chat",
            "제가 가상 회의록을 정리하고 팀은 공유 폴더를 구축했습니다.",
            f"팀은 공유 폴더를 구축했습니다. {I} 가상 회의록을 정리했습니다.",
        ),
        (
            "chat",
            "팀은 공유 폴더를 구축했고 저는 가상 회의록을 정리했습니다.",
            f"팀은 공유 폴더를 구축했습니다. {I} 가상 회의록을 정리했습니다.",
        ),
        (
            "chat",
            "동료가 양식을 바꿨고 저는 목록을 정리했습니다. 문의가 줄었습니다.",
            f"동료가 양식을 바꿨습니다. {I} 목록을 정리했습니다. 문의가 줄었습니다.",
        ),
        (
            "chat",
            "김 대리님이 양식을 만들었고 제가 목록을 정리했습니다. 문의가 줄었습니다.",
            f"김 대리님이 양식을 만들었습니다. {I} 목록을 정리했습니다. 문의가 줄었습니다.",
        ),
        (
            "chat",
            "지수가 양식을 만들었고 제가 목록을 정리했습니다. 문의가 줄었습니다.",
            f"{I} 목록을 정리했습니다. 문의가 줄었습니다.",
        ),
        (
            "chat",
            "저는 자료를 모았고 담당자는 놓친 항목을 정리했습니다.",
            f"담당자는 놓친 항목을 정리했습니다. {I} 자료를 모았습니다.",
        ),
        (
            "import",
            "저는 목록을 정리했고 동료가 양식을 바꿨습니다.",
            f"동료가 양식을 바꿨습니다. {I} 저는 목록을 정리했습니다.",
        ),
        (
            "import",
            "저는 자료를 모았는데 팀장님이 보고서를 작성했습니다.",
            f"팀장님이 보고서를 작성했습니다. {I} 저는 자료를 모았습니다.",
        ),
    ],
)
def test_other_persons_work_is_not_own(op, text, body):
    assert record(op, text)[1] == body


@pytest.mark.parametrize("op", ["chat", "import"])
@pytest.mark.parametrize(
    "text",
    [
        "피평가자가 목록을 정리하고 팀은 안내문을 배포했습니다.",
        "팀은 안내문을 배포했고 피평가자는 목록을 정리했습니다.",
    ],
)
def test_downward_evaluee_work(op, text):
    body = record(op, text, stage="하향 1차")[1]
    assert body == "피평가자는 목록을 정리했습니다. 팀은 안내문을 배포했습니다."


@pytest.mark.parametrize("op", ["chat", "import"])
@pytest.mark.parametrize(
    "text",
    [
        "저는 자료를 모으고 담당자가 놓친 항목을 정리했습니다.",
        "제가 팀원들이 쓴 문서를 검토하고 업체에서 받은 자료를 정리했습니다.",
        "저는 자료를 모으고 팀에서 만든 양식을 정리했습니다.",
    ],
)
def test_other_person_only_in_modifier_stays_own(op, text):
    x = record(op, text)[0]
    assert x.team_action == ""
    assert "정리했습니다" in x.action


def test_unfinished_team_work_is_not_own():
    x = record("chat", "저는 목록을 정리하고 팀은 안내문을 배포할 예정입니다.")[0]
    assert "팀은" not in x.action


def test_own_only_sentence_is_unchanged():
    x = record("chat", "제가 문의가 많은 항목을 정리하고 안내문을 만들었습니다.")[0]
    assert x.action == "문의가 많은 항목을 정리하고 안내문을 만들었습니다."


@pytest.mark.parametrize(
    "modified",
    [
        "담당자가 직접 만든 양식을",
        "팀에서 새로 만든 양식을",
        "담당자가 어제 만든 양식을",
        "담당자가 적어 둔 메모를",
        "담당자가 직접 적어 둔 메모를",
        "동료가 해 준 메모를",
        "동료가 바꾼 양식을",
        "업체에서 지난주 보낸 자료를",
    ],
)
@pytest.mark.parametrize("op", ["chat", "import"])
def test_modifier_with_words_between_stays_own(op, modified):
    x = record(op, f"저는 자료를 모으고 {modified} 정리했습니다.")[0]
    assert x.team_action == ""
    assert f"{modified} 정리했습니다" in x.action


@pytest.mark.parametrize(
    "other",
    [
        "동료가 직접 양식을 만들었습니다.",
        "동료가 먼저 양식을 바꿨습니다.",
        "팀이 공유 폴더를 구축했습니다.",
        "동료가 문서를 만들어 배포했습니다.",
        "팀은 새로 만든 양식을 배포했습니다.",
    ],
)
@pytest.mark.parametrize("op", ["chat", "import"])
def test_subject_followed_by_object_is_split(op, other):
    x = record(op, f"저는 목록을 정리했고 {other}")[0]
    assert x.team_action == other
    assert other.rstrip(".") not in x.action


def test_modifier_stays_action_in_multi_sentence_chat():
    text = "저는 자료를 모으고 담당자가 놓친 항목을 정리했습니다. 문의가 줄었습니다."
    x = record("chat", text)[0]
    assert x.action == "자료를 모으고 담당자가 놓친 항목을 정리했습니다."


@pytest.mark.parametrize(
    ("stage", "text", "team", "action"),
    [
        (
            "",
            "선배가 점검표를 작성했고 저는 가상 재고를 대조했습니다.",
            "선배가 점검표를 작성했습니다.",
            "저는 가상 재고를 대조했습니다.",
        ),
        (
            "",
            "담당자는 양식을 바꿨고 저는 목록을 정리했습니다.",
            "담당자는 양식을 바꿨습니다.",
            "저는 목록을 정리했습니다.",
        ),
        (
            "하향 1차",
            "동료가 양식을 바꿨고 피평가자는 목록을 정리했습니다.",
            "동료가 양식을 바꿨습니다.",
            "피평가자는 목록을 정리했습니다.",
        ),
    ],
)
def test_pasted_other_subject_first_is_not_a_topic(stage, text, team, action):
    x = record("import", text, stage=stage)[0]
    assert (x.team_action, x.action) == (team, action)


@pytest.mark.parametrize(
    ("text", "situation"),
    [
        ("가상 문의 분류는 제가 정리했고 동료가 양식을 만들었습니다.", "가상 문의 분류"),
    ],
)
def test_pasted_topic_is_unchanged(text, situation):
    x = record("import", text)[0]
    assert x.situation == situation
    assert "지수" not in x.action


@pytest.mark.parametrize(
    ("text", "action", "result", "team"),
    [
        ("저는 목록을 정리했고 팀은 안내문을 배포할 예정입니다.", "목록을 정리했습니다.", "", ""),
        (
            "저는 목록을 정리했고 팀장님은 다음 주에 검토할 계획입니다.",
            "목록을 정리했습니다.",
            "",
            "",
        ),
        (
            "저는 목록을 정리했고 팀은 안내문을 배포할 예정입니다. 문의가 줄었습니다.",
            "목록을 정리했습니다.",
            "문의가 줄었습니다.",
            "",
        ),
        (
            "동료가 양식을 바꿨고 저는 목록을 정리할 예정입니다.",
            "",
            "",
            "동료가 양식을 바꿨습니다.",
        ),
        ("저는 목록을 정리하고 팀은 안내문을 배포할 예정입니다.", "", "", ""),
        # 질문이 섞이면 나누면서 끝맺은 '정리하고'도 근거가 아닙니다.
        ("저는 목록을 정리하고 동료가 확인했나요?", "", "", ""),
    ],
)
def test_only_the_unfinished_clause_is_dropped(text, action, result, team):
    x = record("chat", text)[0]
    assert (x.action, x.result, x.team_action) == (action, result, team)


# 이슈 #218: 본인 주어가 없는 줄과, 목적어 앞에 형용사가 오는 문장에서도 다른 사람의 일을 나눕니다.
@pytest.mark.parametrize("stage", ["", "하향 1차"])
@pytest.mark.parametrize(
    "text",
    [
        "동료가 양식을 바꿨습니다.",
        "동료는 양식을 바꿨습니다.",
        "팀장님이 양식을 바꿨습니다.",
        "동료가 어제 급한 요청을 처리했습니다.",
        "팀장이 오래된 양식을 바꿨습니다.",
    ],
)
def test_pasted_line_about_others_is_not_own_action(stage, text):
    x, body = record("import", text, stage=stage)
    assert (x.team_action, x.action, x.result) == (text, "", "")
    assert body == ""


@pytest.mark.parametrize(
    "text",
    [
        "절차를 정비함. 담당자가 바로 찾을 수 있게 됨.",
        "양식을 배포함. 직원이 문의를 덜 하게 됨.",
        "담당자가 놓친 요청을 처리했습니다.",
        "담당자가 직접 적어 둔 요청을 처리했습니다.",
    ],
)
def test_pasted_line_naming_others_without_their_action_is_kept(text):
    x = record("import", text)[0]
    assert (x.team_action, x.action) == ("", text)


@pytest.mark.parametrize("op", ["chat", "import"])
def test_adjective_before_object_does_not_hide_the_other_actor(op):
    text = "저는 자료를 모으고 동료가 어제 급한 요청을 처리했습니다."
    x, body = record(op, text)
    assert x.team_action == "동료가 어제 급한 요청을 처리했습니다."
    assert body.endswith("자료를 모았습니다.") and "요청" not in x.action


@pytest.mark.parametrize(
    ("text", "team", "action"),
    [
        (
            "지수가 양식을 만들었고 제가 목록을 정리했습니다.",
            "지수가 양식을 만들었습니다.",
            "제가 목록을 정리했습니다.",
        ),
        (
            "지수가 양식을 만들었고 저는 목록을 정리했습니다.",
            "지수가 양식을 만들었습니다.",
            "저는 목록을 정리했습니다.",
        ),
        (
            "양식 정비: 지수가 새로 배포했고 제가 목록을 정리했습니다.",
            "지수가 새로 배포했습니다.",
            "제가 목록을 정리했습니다.",
        ),
        # 사람이 한 일이 아니면 나누지 않습니다.
        (
            "문의가 줄었고 제가 목록을 정리했습니다.",
            "",
            "문의가 줄었고 제가 목록을 정리했습니다.",
        ),
        (
            "지수가 만든 양식을 고쳤고 제가 목록을 정리했습니다.",
            "",
            "지수가 만든 양식을 고쳤고 제가 목록을 정리했습니다.",
        ),
    ],
)
def test_pasted_unlisted_name_before_own_subject(text, team, action):
    x = record("import", text)[0]
    assert (x.team_action, x.action) == (team, action)
