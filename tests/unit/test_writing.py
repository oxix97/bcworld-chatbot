"""초안 문장 끝맺음(`policies/writing.py`의 `formal`)에서 '함'으로 끝나는 명사를 남기는지 봅니다(#128).

모든 입력은 가상 사례입니다.
"""

import re

import pytest

from review_chatbot.domain.models import P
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
        "제가 맡은 부분은 다음과 같습니다. 제가 시험 출력물을 확인해 원인은 인쇄 결함."
    )
    assert s.r.entries[P[1]].body == (
        "제가 맡은 부분은 다음과 같습니다. 제가 서류를 정리해 보관했습니다."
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
