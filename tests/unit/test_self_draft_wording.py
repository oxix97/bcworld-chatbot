"""셀프 초안과 종합평가의 문장을 확인합니다(#261). 예시는 모두 가상 사례입니다."""

import re

import pytest

from review_chatbot.domain.models import C, O, P
from review_chatbot.policies.shortfall import plan_sentence
from review_chatbot.policies.writing import formal, polite_sentence
from review_chatbot.services.review import ReviewService

INTRO = "제가 맡은 부분은 다음과 같습니다."
MEMO = (
    "가상 물안개 천문관 하반기 업무 기록\n"
    "- 망원경 고장 접수 정비: 제가 고장 원인을 분석하고 접수 기록을 대조해 빠진 기록 7건을 찾음\n"
    "- 안내 조 회고 운영: 제가 안내 조 회고를 새로운 방식으로 시범 운영하고 정한 내용을 조원에게 공유함."
    " 교대 시간의 혼선이 줄었음"
)


def imported(memo=MEMO):
    s = ReviewService()
    s.run(P[0], "import", memo)
    return s


def confirmed(memo=MEMO):
    """성과와 추천 역량을 확정하고 종합평가를 만든 상태입니다."""
    s = imported(memo)
    slots = [p for p in P if s.r.entries[p].source]
    for p in slots:
        s.run(p, "confirm")
    for p in slots:
        for skill in s.ai.recommend_competencies(s.r.experiences[s.r.entries[p].source]):
            s.run(skill, "link", source=p)
            s.run(skill, "confirm")
    s.run(O, "overall")
    return s


@pytest.mark.parametrize("write", [formal, polite_sentence])
@pytest.mark.parametrize(
    "memo,expected",
    [
        ("빠진 기록 7건을 찾음.", "빠진 기록 7건을 찾았습니다."),
        ("교대 시간의 혼선이 줄었음", "교대 시간의 혼선이 줄었습니다."),
        ("가상 신청이 늘었음.", "가상 신청이 늘었습니다."),
        ("안내문 순서를 바꿨음.", "안내문 순서를 바꿨습니다."),
        ("확인표를 만들었음.", "확인표를 만들었습니다."),
        # 원래 바꾸던 말은 그대로입니다.
        ("목록을 정리하였음.", "목록을 정리했습니다."),
        ("안내가 완료되었음.", "안내가 완료됐습니다."),
        ("보관 기준이 있음.", "보관 기준이 있습니다."),
        # 근거 검사와 어긋나므로 '줄임'은 바꾸지 않습니다(#101).
        ("대기 시간을 줄임.", "대기 시간을 줄임."),
        ("가상 별 보기 모음.", "가상 별 보기 모음."),
    ],
)
def test_nominal_past_is_closed_politely(write, memo, expected):
    assert write(memo) == expected


def test_every_sentence_in_pasted_self_drafts_is_polite():
    s = confirmed()
    skills = s.confirmed(C)
    assert len(skills) >= 2
    for key in (*P, *skills, O):
        entry = s.r.entries[key]
        text = f"{getattr(entry, 'achievement', '')} {entry.body}".strip()
        sentences = re.split(r"(?<=\.)\s+", text)
        assert all(part.endswith("니다.") for part in sentences), (key, text)


def test_draft_that_names_the_writer_has_no_intro():
    s = imported()
    assert s.r.entries[P[0]].body == (
        "제가 고장 원인을 분석하고 접수 기록을 대조했습니다. 빠진 기록 7건을 찾았습니다."
    )
    assert s.r.entries[P[1]].body.startswith("제가 안내 조 회고를 ")


@pytest.mark.parametrize(
    "memo,expected",
    [
        ("가상 신청서를 대조함", f"{INTRO} 가상 신청서를 대조했습니다."),
        ("저도 가상 신청서 3건을 분석함", f"{INTRO} 저도 가상 신청서 3건을 분석했습니다."),
        # 남의 일과 꾸미는 절의 주어는 그대로 둡니다.
        (
            "피평가자가 자료 12건을 제출함. 제가 자료를 분석함",
            f"{INTRO} 피평가자가 자료 12건을 제출했습니다. 제가 자료를 분석했습니다.",
        ),
        ("제가 만든 양식을 조원이 사용함", "제가 만든 양식을 조원이 사용했습니다."),
    ],
)
def test_actors_in_the_memo_are_kept(memo, expected):
    assert imported(f"- 자료 검토: {memo}").r.entries[P[0]].body == expected


def test_team_material_draft_does_not_repeat_the_actor():
    s = imported("- 확인표 정비: 제가 확인표를 점검해 팀이 만든 자료의 누락 3건을 찾음")
    assert s.r.entries[P[0]].body == "제가 확인표를 점검했습니다."


@pytest.mark.parametrize(
    "plan,expected",
    [
        ("사전 교육을 받음", "사전 교육을 받겠습니다."),
        ("안내 담당을 맡음", "안내 담당을 맡겠습니다."),
        ("빠진 자료를 찾음", "빠진 자료를 찾겠습니다."),
        ("중복 신청을 막음", "중복 신청을 막겠습니다."),
        ("중복 신청을 없앰", "중복 신청을 없애겠습니다."),
        ("신청 현황을 점검함", "신청 현황을 점검하겠습니다."),
    ],
)
def test_plan_is_not_written_as_done(plan, expected):
    assert plan_sentence(f"다음 분기에는 {plan}") == f"다음 분기에는 {expected}"


@pytest.mark.parametrize(
    "done", ["재발 방지 계획을 승인받았습니다.", "개선 계획 점검을 맡았습니다.", "계획의 빈틈을 찾았습니다."]
)
def test_done_work_about_a_plan_stays_done(done):
    assert plan_sentence(done) == done


def test_shortfall_draft_keeps_plan_in_the_future():
    s = imported(
        "- 신청 처리: 목표 30건 중 25건을 처리해 미달함. 인력 부족이 원인임. 다음 분기에는 사전 교육을 받음"
    )
    assert s.r.entries[P[0]].body.endswith("다음 분기에는 사전 교육을 받겠습니다.")


def test_overall_starts_with_work_and_says_each_fact_once():
    body = confirmed().r.entries[O].body
    assert body.startswith("제가 고장 원인을 분석하고 ")
    assert "사례 ·" not in body and INTRO not in body
    assert not any(skill in body for skill in C)
    for fact in ("고장 원인을 분석", "빠진 기록 7건", "안내 조 회고를", "혼선이 줄었습니다"):
        assert body.count(fact) == 1, body


@pytest.mark.parametrize("op", ["revise", "overall"])
@pytest.mark.parametrize(
    "own",
    [
        "제가 가상 신청서를 대조",
        "저는 회의에서 받은 신청서를 대조",
        "제가 평가 기준을 정리",
    ],
)
@pytest.mark.parametrize("ending", ["함", "했다"])
def test_own_work_after_team_sentence_keeps_its_actor(op, own, ending):
    """팀 문장 뒤의 본인 행동이 팀의 일로 읽히거나 두 번 나오지 않아야 합니다."""
    memo = f"- 신청서 점검: 팀은 안내문을 배포함. {own}{ending}. 누락이 줄었음"
    if op == "overall":
        body = confirmed(memo).r.entries[O].body
    else:
        s = imported(memo)
        s.run(P[0], text="표현 수정해 주세요")
        body = s.r.entries[P[0]].proposal or s.r.entries[P[0]].body
    assert re.search(rf"팀은 안내문을 배포(?:했|하였)습니다\. {own}", body), body
    assert body.count(own.split(maxsplit=1)[1]) == 1, body
