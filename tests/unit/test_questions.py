import pytest

from review_chatbot.domain.models import Experience
from review_chatbot.policies.questions import (
    SHORTFALL_GAPS,
    achievement_rate,
    has_multiple_tasks,
    is_shortfall,
    missing,
    parse_quantity,
    shortfall_values,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("40", (40.0, "")),
        ("40명", (40.0, "명")),
        ("40 명", (40.0, "명")),
        ("1,200건", (1200.0, "건")),
        ("95.5%", (95.5, "%")),
        ("100퍼센트", (100.0, "%")),
        ("10%p", (10.0, "%p")),
        ("0명", (0.0, "명")),
        ("４０명", (40.0, "명")),
        ("", None),
        ("   ", None),
        ("목표 미달", None),
        ("40명 중 28명", None),
    ],
)
def test_parse_quantity(raw, expected):
    assert parse_quantity(raw) == expected


@pytest.mark.parametrize(
    ("goal", "actual", "unit", "expected_values", "expected_shortfall"),
    [
        ("40", "28", "명", (40.0, 28.0, "명"), True),
        ("40명", "28명", "", (40.0, 28.0, "명"), True),
        ("40명", "28명", "명", (40.0, 28.0, "명"), True),
        ("40명", "0명", "", (40.0, 0.0, "명"), True),
        ("1,000건", "850건", "건", (1000.0, 850.0, "건"), True),
        ("95.5%", "82.3%", "%", (95.5, 82.3, "%"), True),
        ("40", "40", "명", (40.0, 40.0, "명"), False),
        ("40", "45", "명", (40.0, 45.0, "명"), False),
        ("40", "", "명", None, False),
        ("", "28", "명", None, False),
        ("0", "0", "명", None, False),
        ("-10", "-20", "명", None, False),
        ("40", "-5", "명", None, False),
        ("40명", "28건", "", None, False),
        ("40명", "28명", "건", None, False),
        ("상반기 목표", "진행 중", "", None, False),
    ],
)
def test_shortfall_values_and_is_shortfall(
    goal, actual, unit, expected_values, expected_shortfall
):
    x = Experience(goal=goal, actual=actual, unit=unit)
    assert shortfall_values(x) == expected_values
    assert is_shortfall(x) is expected_shortfall


def test_missing_shortfall_order_and_priority():
    assert SHORTFALL_GAPS == ("원인", "대응", "계획")

    x = Experience(goal="40", actual="28", unit="명")
    assert missing(x, None, []) == "원인"

    x.cause = "사전 공지가 늦었습니다."
    assert missing(x, None, []) == "대응"

    x.response = "미응답 대상자에게 개별 안내를 보냈습니다."
    assert missing(x, None, []) == "계획"

    x.plan = "다음 행사에서는 3주 전부터 안내하겠습니다."
    assert missing(x, None, []) is None

    empty_resp = Experience(
        goal="20",
        actual="14",
        unit="회",
        cause="점검 시간이 부족했습니다.",
        response="",
        empty_response=True,
    )
    assert missing(empty_resp, None, []) == "계획"

    empty_resp.plan = "교대 직후 점검 시간을 배정하겠습니다."
    assert missing(empty_resp, None, []) is None


def test_missing_non_shortfall_unchanged():
    achieved = Experience(goal="40명", actual="40명")
    assert missing(achieved, None, []) == "업무"
    achieved.situation = "가상 안내 설명회 운영"
    assert missing(achieved, None, []) == "행동"
    achieved.action = "사전 안내를 발송했습니다."
    assert missing(achieved, None, []) == "결과"
    achieved.result = "40명이 참석했습니다."
    assert missing(achieved, None, []) is None

    regular = Experience()
    assert missing(regular, None, []) == "업무"
    regular.situation = "가상 전표 점검"
    assert missing(regular, None, []) == "행동"
    regular.action = "기준표로 전표를 검토했습니다."
    assert missing(regular, "전문성", []) == "전문성"
    regular.action = "세무 지침 기준을 적용해 거래처별 전표를 대조했습니다."
    assert missing(regular, "전문성", ["전문성"]) == "결과"
    regular.result = "오류 2건을 바로잡았습니다."
    assert missing(regular, "전문성", ["전문성"]) is None


def test_missing_shortfall_with_skill():
    x = Experience(
        goal="40",
        actual="28",
        unit="명",
        situation="가상 안내 설명회 모집",
        action="미달 원인을 분석해 사전 안내 절차를 보완했습니다.",
        cause="행사 일주일 전에만 공지를 올렸습니다.",
        response="개별 안내를 재발송했습니다.",
        plan="다음 분기에는 3주 전부터 공지하겠습니다.",
    )
    assert missing(x, "문제해결능력", []) == "문제해결능력"
    assert missing(x, "문제해결능력", ["문제해결능력"]) is None


@pytest.mark.parametrize(
    ("goal", "actual", "unit", "expected"),
    [
        (
            "40",
            "28",
            "명",
            {"goal": 40.0, "actual": 28.0, "unit": "명", "rate": 70.0, "shortfall": True},
        ),
        (
            "40명",
            "28명",
            "",
            {"goal": 40.0, "actual": 28.0, "unit": "명", "rate": 70.0, "shortfall": True},
        ),
        (
            "40",
            "28",
            "",
            {"goal": 40.0, "actual": 28.0, "unit": "", "rate": 70.0, "shortfall": True},
        ),
        (
            "1,000건",
            "850건",
            "건",
            {
                "goal": 1000.0,
                "actual": 850.0,
                "unit": "건",
                "rate": 85.0,
                "shortfall": True,
            },
        ),
        (
            "30",
            "22",
            "명",
            {"goal": 30.0, "actual": 22.0, "unit": "명", "rate": 73.3, "shortfall": True},
        ),
        (
            "3",
            "2",
            "건",
            {"goal": 3.0, "actual": 2.0, "unit": "건", "rate": 66.7, "shortfall": True},
        ),
        (
            "95.5%",
            "82.3%",
            "%",
            {"goal": 95.5, "actual": 82.3, "unit": "%", "rate": 86.2, "shortfall": True},
        ),
        (
            "100퍼센트",
            "70퍼센트",
            "",
            {
                "goal": 100.0,
                "actual": 70.0,
                "unit": "%",
                "rate": 70.0,
                "shortfall": True,
            },
        ),
        (
            "400",
            "1",
            "건",
            {"goal": 400.0, "actual": 1.0, "unit": "건", "rate": 0.3, "shortfall": True},
        ),
        (
            "2000",
            "3",
            "건",
            {"goal": 2000.0, "actual": 3.0, "unit": "건", "rate": 0.2, "shortfall": True},
        ),
        (
            "800",
            "1",
            "건",
            {"goal": 800.0, "actual": 1.0, "unit": "건", "rate": 0.1, "shortfall": True},
        ),
        (
            "800",
            "3",
            "건",
            {"goal": 800.0, "actual": 3.0, "unit": "건", "rate": 0.4, "shortfall": True},
        ),
        (
            "40",
            "0",
            "명",
            {"goal": 40.0, "actual": 0.0, "unit": "명", "rate": 0.0, "shortfall": True},
        ),
        (
            "40",
            "40",
            "명",
            {
                "goal": 40.0,
                "actual": 40.0,
                "unit": "명",
                "rate": 100.0,
                "shortfall": False,
            },
        ),
        (
            "40",
            "45",
            "명",
            {
                "goal": 40.0,
                "actual": 45.0,
                "unit": "명",
                "rate": 112.5,
                "shortfall": False,
            },
        ),
        (
            "10000",
            "9999",
            "건",
            {
                "goal": 10000.0,
                "actual": 9999.0,
                "unit": "건",
                "rate": 100.0,
                "shortfall": True,
            },
        ),
    ],
)
def test_achievement_rate_valid_and_rounding(goal, actual, unit, expected):
    assert achievement_rate(Experience(goal=goal, actual=actual, unit=unit)) == expected


@pytest.mark.parametrize(
    ("goal", "actual", "unit"),
    [
        ("", "", ""),
        ("40", "", "명"),
        ("", "28", "명"),
        ("0", "0", "명"),
        ("0", "10", "명"),
        ("-10", "5", "명"),
        ("40", "-5", "명"),
        ("40명", "28건", ""),
        ("40명", "28명", "건"),
        ("상반기 목표", "진행 중", ""),
        ("40명 중 28명", "28명", ""),
    ],
)
def test_achievement_rate_returns_none_for_invalid_inputs(goal, actual, unit):
    assert achievement_rate(Experience(goal=goal, actual=actual, unit=unit)) is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("제가 재료 대여 신청서를 점검했습니다. 또 다른 업무로 제가 설명회 참석자를 모집했습니다.", True),
        ("제가 신청서를 점검했습니다. 다른 업무로는 설명회 참석자를 모집했습니다.", True),
        ("제가 신청서를 점검했습니다.\n그리고 별도 업무로 제가 설명회 안내문을 작성했습니다.", True),
        ("피평가자가 신청서를 점검했습니다. 또 다른 업무로 피평가자가 참석자를 모집했습니다.", True),
        ("제가 신청서를 점검했습니다. 다른 업무에서도 같은 기준을 썼습니다.", False),
        ("또 다른 업무로 제가 설명회 참석자를 모집했습니다.", False),
        ("제가 신청서를 점검했습니다. 다른 업무 담당자에게 결과를 공유했습니다.", False),
        ("제가 신청서를 점검했습니다. 누락 항목을 별도로 표시했습니다.", False),
        ("제가 반려 사유를 분석했습니다. 제가 확인표를 만들었습니다.", False),
        ("다른 업무로 바빠 착수가 늦었습니다.", False),
        ("제가 신청서를 점검했습니다. 또 다른 업무로 설명회 참석자를 모집했습니다.", True),
        ("제가 신청서를 점검했습니다. 다른 업무로 제가 설명회 참석자를 모집했습니다.", True),
        ("신청이 몰렸습니다. 다른 업무로 인력이 빠져 착수가 늦었습니다.", False),
        ("제가 신청서를 점검했습니다. 다른 일로 바쁜 팀원을 대신해 정리했습니다.", False),
        ("제가 신청서를 점검했습니다. 다른 업무로 확대 적용했습니다.", False),
        ("제가 원인을 확인했습니다. 다른 업무는 중단하고 이 일에 집중했습니다.", False),
        ("제가 신청서를 점검했습니다. 다른 업무도 함께 맡아 일정이 밀렸습니다.", False),
    ],
)
def test_has_multiple_tasks(text, expected):
    assert has_multiple_tasks(text) is expected
