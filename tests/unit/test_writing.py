"""초안 문장 끝맺음(`policies/writing.py`의 `formal`)에서 '함'으로 끝나는 명사를 남기는지 봅니다(#128).

모든 입력은 가상 사례입니다.
"""

import re

import pytest

from review_chatbot.ai.splitter import split_memo_text
from review_chatbot.domain.models import P
from review_chatbot.policies.shortfall import plan_sentence
from review_chatbot.policies.writing import formal, polite_sentence
from review_chatbot.services.review import ReviewService

# '결함'·'포함'처럼 '함' 앞이 하다 동사 어근이 아닌 낱말이 '했습니다'로 바뀐 꼴
BROKEN = re.compile(r"(?<![가-힣])(?:결|포|미포|명|우편|사물|서류|공구)했습니다")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # '함'으로 끝나는 명사는 그대로 둡니다.
        ("원인은 인쇄 결함", "원인은 인쇄 결함"),
        ("원인은 인쇄 결함.", "원인은 인쇄 결함."),
        ("신규 항목을 목록에 포함", "신규 항목을 목록에 포함"),
        ("누락 항목 미포함", "누락 항목 미포함"),
        ("거래처 명함", "거래처 명함"),
        ("반송 우편은 우편함", "반송 우편은 우편함"),
        ("작업대 공구함", "작업대 공구함"),
        # 상자 이름은 같은 문장 앞에 목적어('~을'·'~를')가 없으면 명사로 둡니다.
        ("보관함", "보관함"),
        ("2층 보관함", "2층 보관함"),
        # 메모체 종결은 지금처럼 정중한 서술형으로 바꿉니다.
        ("서가 목록을 정리함", "서가 목록을 정리했습니다."),
        ("대조 기준표를 공유함", "대조 기준표를 공유했습니다."),
        ("신규 항목을 목록에 포함함", "신규 항목을 목록에 포함했습니다."),
        ("출력 오류를 해결함", "출력 오류를 해결했습니다."),
        ("반납 절차를 설명함", "반납 절차를 설명했습니다."),
        ("대상자에게 개별 연락을 함", "대상자에게 개별 연락을 했습니다."),
        ("창고 선반 라벨 위치만 메모함", "창고 선반 라벨 위치만 메모했습니다."),
        ("서류를 정리해 보관함", "서류를 정리해 보관했습니다."),
        ("개선안을 건의함", "개선안을 건의했습니다."),
        # 문장·줄마다 따로 판단합니다. 앞 문장의 목적어는 뒤 문장의 상자 이름에 쓰지 않습니다.
        (
            "원인은 인쇄 결함. 시험 출력물을 다시 확인함.",
            "원인은 인쇄 결함. 시험 출력물을 다시 확인했습니다.",
        ),
        ("서류를 정리함. 2층 보관함", "서류를 정리했습니다. 2층 보관함"),
        ("서류를 정리함\n2층 보관함", "서류를 정리했습니다.\n2층 보관함"),
    ],
)
def test_formal_keeps_nouns_ending_in_ham(text, expected):
    assert formal(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("원인은 인쇄 결함", "원인은 인쇄 결함."),
        ("원인은 인쇄 결함.", "원인은 인쇄 결함."),
        ("신규 항목을 목록에 포함", "신규 항목을 목록에 포함."),
        ("피평가자는 서류를 정리해 보관함", "피평가자는 서류를 정리해 보관했습니다."),
    ],
)
def test_polite_sentence_closes_ham_noun_with_period(text, expected):
    assert polite_sentence(text) == expected


# 이슈 #128 재현 메모(가상): 첫 줄은 '결함'(명사), 둘째 줄은 '보관함'(메모체)으로 끝납니다.
ISSUE_MEMO = (
    "- 출력 점검: 피평가자가 시험 출력물을 확인해 원인은 인쇄 결함\n"
    "- 보관 정리: 피평가자가 서류를 정리해 보관함"
)
ISSUE_PERIOD_MEMO = ISSUE_MEMO.replace("결함\n", "결함.\n") + "."


def _texts(s):
    for e in s.r.entries.values():
        yield e.body
        yield e.proposal
        yield getattr(e, "achievement", "")


@pytest.mark.parametrize("memo", [ISSUE_MEMO, ISSUE_PERIOD_MEMO], ids=["no-period", "period"])
@pytest.mark.parametrize("stage", ["하향 1차", "하향 2차"])
def test_downward_import_keeps_ham_noun(stage, memo):
    s = ReviewService()
    s.run(P[0], "role", "직책자")
    s.run(P[0], "stage", stage)
    assert s.run(P[0], "import", memo) == "IMPORT"
    first, second = s.r.entries[P[0]], s.r.entries[P[1]]
    assert first.body == "피평가자는 시험 출력물을 확인해 원인은 인쇄 결함."
    assert first.achievement == first.body
    assert second.body == "피평가자는 서류를 정리해 보관했습니다."
    assert not any(BROKEN.search(t) for t in _texts(s))


@pytest.mark.parametrize("memo", [ISSUE_MEMO, ISSUE_PERIOD_MEMO], ids=["no-period", "period"])
def test_self_import_keeps_ham_noun(memo):
    s = ReviewService()
    memo = memo.replace("피평가자가", "제가")
    assert s.run(P[0], "import", memo) == "IMPORT"
    assert s.r.entries[P[0]].body == (
        "제가 시험 출력물을 확인해 원인은 인쇄 결함."
    )
    assert s.r.entries[P[1]].body == (
        "제가 서류를 정리해 보관했습니다."
    )
    assert not any(BROKEN.search(t) for t in _texts(s))


def test_shortfall_cause_keeps_ham_noun():
    s = ReviewService()
    for t in (
        "가상 안내 설명회 목표 40명 → 실제 28명",
        "원인은 안내문 인쇄 결함",
        "제가 대상자에게 개별 연락을 함",
        "다음에는 인쇄 전 결함을 점검하겠습니다.",
    ):
        s.run(P[0], text=t)
    assert s.r.entries[P[0]].body == (
        "가상 안내 설명회 목표 40명 대비 실적은 28명에 그쳐 목표에 미치지 못했습니다. "
        "원인은 안내문 인쇄 결함. 제가 대상자에게 개별 연락을 했습니다. "
        "다음에는 인쇄 전 결함을 점검하겠습니다."
    )
    assert [g["label"] for g in s.draft_segments(P[0])] == ["목표·실적", "원인", "대응", "계획"]


# 메모체로 끝난 문장(가상, #323)입니다.
@pytest.mark.parametrize(
    "memo,expected",
    [
        # ㄻ 받침
        ("안내문을 새로 만듦", "안내문을 새로 만들었습니다."),
        ("처리 시간이 1시간 줄어듦", "처리 시간이 1시간 줄어들었습니다."),
        ("설명회를 3회 엶", "설명회를 3회 열었습니다."),
        # 모음에 ㅁ이 붙은 말
        ("비용을 25% 줄임", "비용을 25% 줄였습니다."),
        ("교육을 2회 마침", "교육을 2회 마쳤습니다."),
        ("참여 인원이 28명에 그침", "참여 인원이 28명에 그쳤습니다."),
        ("매출을 올림", "매출을 올렸습니다."),
        ("접수 업무를 옆 조에 맡김", "접수 업무를 옆 조에 맡겼습니다."),
        ("완료율을 향상시킴", "완료율을 향상시켰습니다."),
        ("마감 기준을 밝힘", "마감 기준을 밝혔습니다."),
        ("월 마감을 2시간에 끝냄", "월 마감을 2시간에 끝냈습니다."),
        ("참여자가 43명으로 늘어남", "참여자가 43명으로 늘어났습니다."),
        ("답변이 빨라짐", "답변이 빨라졌습니다."),
        ("점검 순서를 바꿈", "점검 순서를 바꿨습니다."),
        ("빈자리를 채움", "빈자리를 채웠습니다."),
        ("오류율을 낮춤", "오류율을 낮췄습니다."),
        ("신입에게 절차를 알려 줌", "신입에게 절차를 알려 줬습니다."),
        ("안내 글을 직접 씀", "안내 글을 직접 썼습니다."),
        ("현장을 다녀옴", "현장을 다녀왔습니다."),
        ("접수 기록을 살펴봄", "접수 기록을 살펴봤습니다."),
        # '음'으로 끝난 말
        ("동의를 얻음", "동의를 얻었습니다."),
        ("협약 3건을 맺음", "협약 3건을 맺었습니다."),
        ("자료를 한곳에 쌓음", "자료를 한곳에 쌓았습니다."),
        # 명사로도 쓰는 말은 앞에 목적어가 있을 때만 바꿉니다.
        ("변경된 일정을 알림", "변경된 일정을 알렸습니다."),
        ("담당 구역을 나눔", "담당 구역을 나눴습니다."),
        ("문의 30건을 유형별로 묶음", "문의 30건을 유형별로 묶었습니다."),
        ("마감 일정을 맞춤", "마감 일정을 맞췄습니다."),
        # 여러 문장과 마침표
        ("안내문을 만듦. 문의가 줄어듦.", "안내문을 만들었습니다. 문의가 줄어들었습니다."),
    ],
)
def test_memo_verbs_are_closed_politely(memo, expected):
    assert formal(memo) == expected
    assert polite_sentence(memo) == expected


@pytest.mark.parametrize(
    "memo",
    [
        "신규 지침", "제도를 담은 지침", "운영 방침", "안내 책임", "업무를 돕는 모임", "다음 주 아침",
        "변경 일정 알림", "담당 구역 나눔", "문의 유형 묶음", "신입 맞춤", "소수점 반올림", "고객 말씀",
        "신입 교육을 맡은 담당자임", "시범 운영 중임", "지난해 봄", "작년 봄", "세 가지 다짐", "첫 만남",
        "교육 도움", "조율이 어려움", "현장 느낌", "흐름", "작업 이름", "일과 삶", "앎", "가상 그림",
        "운영 시스템", "교육 프로그램", "접수 폼", "가상 안내 팀", "효과가 좋음", "문의가 많음", "오류가 아님",
        "인원이 모자람", "담당 업무와 다름", "효과가 있는 것으로 보임", "새로 고침", "화면 줄바꿈",
    ],
)  # fmt: skip
def test_nouns_and_states_keep_their_ending(memo):
    assert formal(memo) == memo
    assert polite_sentence(memo) == f"{memo}."


@pytest.mark.parametrize(
    "memo",
    ["교육 목표 40명을 채움", "다음에는 안내를 2주 앞당김", "내년에는 교육을 4회로 늘림", "앞으로 답변 시간을 줄임"],
)  # fmt: skip
def test_goals_and_plans_are_not_written_as_done(memo):
    assert formal(memo) == memo


@pytest.mark.parametrize(
    "plan,expected",
    [
        ("안내를 2주 앞당김", "안내를 2주 앞당기겠습니다."),
        ("점검표를 새로 만듦.", "점검표를 새로 만들겠습니다."),
        ("담당 구역을 나눔", "담당 구역을 나누겠습니다."),
        ("점검 항목을 넣음", "점검 항목을 넣겠습니다."),
        ("참여자 의견을 들음", "참여자 의견을 듣겠습니다."),
        ("다음에는 안내를 2주 앞당김", "다음에는 안내를 2주 앞당기겠습니다."),
    ],
)
def test_plans_in_memo_verbs_stay_plans(plan, expected):
    assert plan_sentence(plan) == expected


@pytest.mark.parametrize("goal", ["교육 참여율 높임", "답변 시간 단축", "재고 비움"])
def test_goal_line_in_memo_verb_is_still_a_goal(goal):
    result = split_memo_text(f"가상 업무 메모\n목표: {goal}\n- 교육 자료 정비: 제가 교육 자료를 정리함")
    assert [(c.goal_name, c.action) for c in result.cases] == [(goal, "제가 교육 자료를 정리함")]


def test_self_draft_closes_memo_verbs():
    s = ReviewService()
    s.run(P[0], "import", (
        "가상 하반기 업무 메모\n"
        "- 신입 교육 안내: 제가 신입 교육 안내문을 새로 만듦. 참여 인원이 28명에서 43명으로 늘어남\n"
        "- 월 마감 점검: 제가 전표 점검표를 정리해 처리 시간을 3시간에서 2시간으로 줄임"
    ))  # fmt: skip
    first, second = s.r.entries[P[0]], s.r.entries[P[1]]
    assert first.achievement == "신입 교육 안내문을 새로 만들었습니다."
    assert "참여 인원이 28명에서 43명으로 늘어났습니다." in first.body
    assert second.achievement == "처리 시간을 3시간에서 2시간으로 줄였습니다."
    for key in P[:2]:
        # 바꾼 말도 근거 검사를 지나 확정됩니다.
        s.run(key, "accept")
        assert s.r.entries[key].status == "CONFIRMED"
