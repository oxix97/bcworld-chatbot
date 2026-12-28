"""AI가 쓴 글의 사실 검사입니다. 예시는 모두 지어낸 가상 사례입니다(#231)."""

from time import perf_counter

import pytest

from review_chatbot.domain.models import Experience
from review_chatbot.policies.ai_grounding import (
    FactError,
    said_after,
    user_text,
    validate,
)

FORMS = "가상 신청서 40건을 점검했습니다. 가상 양식 12종을 정리해 문의 5건을 해결했습니다."
TIME = "확인 시간이 20분에서 10분으로 줄었습니다."


@pytest.mark.parametrize(
    ("source", "text"),
    [
        ("제가 가상 신청서 40건을 점검했습니다.", "총 40건의 신청서를 점검했습니다."),
        (
            "제가 가상 신청서 40건을 대조해 누락 3건을 발견했습니다.",
            "신청서 40건을 하나씩 대조했고, 그 과정에서 3건의 누락을 찾았습니다.",
        ),
        (TIME, "20분 걸리던 확인 시간이 10분으로 줄었습니다."),
        (TIME, "확인에 걸리는 시간을 20분에서 10분으로 단축했습니다."),
        (TIME, "확인 시간이 20분에서 10분으로 줄어 처리 속도가 늘었습니다."),
        (
            "가상 설명회 모집 목표 40명, 실제 28명이 참석했습니다.",
            "목표 40명 가운데 28명이 설명회에 참석했습니다.",
        ),
        ("4월에 가상 전표 12건을 확인했습니다.", "4월에는 12건의 전표를 확인했습니다."),
        ("가상 문의 1,200건을 분류했습니다.", "문의 1200건을 분류했습니다."),
        ("가상 점검을 두 번 했습니다.", "점검을 2회 했습니다."),
        ("가상 전표 다섯 건을 확인했습니다.", "전표 5건을 확인했습니다."),
        ("가상 신청서를 점검했습니다. 모두 40건입니다.", "신청서 40건을 점검했습니다."),
        ("가상 신청서 40건을 점검했습니다.", "신청서를 점검했습니다. 처리한 양은 40건입니다."),
        ("가상 양식 12종을 정리했습니다.", "양식 12종의 표기를 정리했습니다."),
        ("가상 행사의 목표는 40, 실적은 28명입니다.", "행사의 목표는 40명, 실적은 28명입니다."),
        ("목표 50건, 실제 52건을 처리했습니다.", "목표 50건 대비 달성률은 104%입니다."),
        ("목표 30건 대비 20건을 처리했습니다.", "달성률은 66.7%입니다."),
        ("목표 30건 대비 20건을 처리했습니다.", "달성률은 약 67%입니다."),
        ("가상 프로젝트를 제가 주도했습니다.", "가상 프로젝트를 주도했습니다."),
        (
            "가상 행사를 팀장이 총괄했고 저는 안내를 지원했습니다.",
            "팀장이 총괄한 행사에서 안내를 지원했습니다.",
        ),
        ("리드타임을 확인했습니다.", "가상 납품의 리드타임을 확인했습니다."),
    ],
)
def test_same_meaning_passes(source, text):
    validate(text, source)


@pytest.mark.parametrize(
    ("source", "text", "reason"),
    [
        (TIME, "확인 시간이 10분에서 20분으로 줄었습니다.", "순서"),
        (TIME, "10분 걸리던 확인 시간이 20분으로 바뀌었습니다.", "순서"),
        (TIME, "20분이던 확인 시간이 10분으로 늘었습니다.", "늘"),
        (TIME, "확인 시간이 늘었습니다.", "늘"),
        (TIME, "확인 시간이 20시간에서 10시간으로 줄었습니다.", "20시간"),
        ("가상 신청서 40건을 점검했습니다.", "신청서 45건을 점검했습니다.", "45건"),
        ("가상 신청서 누락을 확인했습니다.", "신청서 누락을 다섯 건 확인했습니다.", "5건"),
        ("가상 양식 12종을 정리했습니다.", "양식 12부를 정리했습니다.", "12부"),
        (FORMS, "양식 40건을 정리했습니다.", "40건"),
        ("4월에 가상 전표 12건을 확인했습니다.", "5월에 전표 12건을 확인했습니다.", "5월"),
        ("가상 전표를 확인했습니다.", "지난달 전표를 확인했습니다.", "지난달"),
        ("목표 50건, 실제 52건을 처리했습니다.", "목표 50건 대비 달성률은 110%입니다.", "110%"),
        ("가상 전표 20건 중 10건을 확인했습니다.", "오류율은 50%입니다.", "50%"),
        ("가상 프로젝트에 참여했습니다.", "가상 프로젝트를 주도했습니다.", "주도"),
        ("가상 행사 준비를 지원했습니다.", "가상 행사 준비를 전담했습니다.", "전담"),
        ("가상 행사 준비를 도왔습니다.", "가상 행사 준비를 이끌었습니다.", "이끌"),
        (
            "가상 행사를 팀장이 총괄했고 저는 안내를 지원했습니다.",
            "제가 가상 행사를 총괄했습니다.",
            "총괄",
        ),
        (
            "가상 행사를 주도하지 않았고 안내를 지원했습니다.",
            "가상 행사를 주도했습니다.",
            "주도",
        ),
        ("가상 전표를 확인했습니다.", "전표 오류가 줄었습니다.", "근거"),
        ("가상 전표를 확인했습니다.", "비용 절감에 기여했습니다.", "근거"),
        ("가상 전표를 확인했습니다.", "우수 등급에 해당합니다.", "허용되지"),
    ],
)
def test_changed_fact_is_rejected_with_reason(source, text, reason):
    with pytest.raises(FactError) as caught:
        validate("앞 문장입니다. " + text, source)
    assert reason in str(caught.value)


def test_downward_evaluator_role_is_not_the_evaluatees():
    source = "제가 가상 행사를 총괄했고 피평가자가 안내를 지원했습니다."
    validate("평가자가 총괄한 행사에서 피평가자는 안내를 지원했습니다.", source, downward=True)
    with pytest.raises(FactError):
        validate("피평가자는 가상 행사를 총괄했습니다.", source, downward=True)


def case(**fields):
    return Experience(said=["가상 전표 12건에서 누락 3건을 발견했습니다."], **fields)


@pytest.mark.parametrize(
    "answer",
    ["누락은 4건으로 정정합니다.", "4건으로 변경합니다.", "3건에서 4건으로 바꿔 주세요."],
)
def test_correction_replaces_the_old_number(answer):
    before = case(result="누락 3건을 발견했습니다.")
    after = case(result="누락 4건을 발견했습니다.")
    after.said = said_after(before, after, answer)
    validate("누락 4건을 발견했습니다.", user_text(after))
    with pytest.raises(FactError):
        validate("누락 3건을 발견했습니다.", user_text(after))


def test_explicit_correction_is_applied_even_if_the_answer_kept_the_old_number():
    before = case(result="누락 3건을 발견했습니다.")
    after = case(result="누락 3건을 발견했습니다.")
    after.said = said_after(before, after, "누락 3건이 아니라 4건입니다.")
    with pytest.raises(FactError):
        validate("누락 3건을 발견했습니다.", user_text(after))


def test_number_dropped_without_a_correction_stays():
    before = case(result="누락 3건을 발견했습니다.")
    after = case(result="")
    after.said = said_after(before, after, "전표를 다시 확인했습니다.")
    validate("누락 3건을 발견했습니다.", user_text(after))


def test_answer_cannot_choose_the_corrected_number():
    before = case(result="누락 3건을 발견했습니다.")
    after = case(result="누락 7건을 발견했습니다.")
    after.said = said_after(before, after, "누락은 4건으로 정정합니다.")
    with pytest.raises(FactError):
        validate("누락 7건을 발견했습니다.", user_text(after))


def test_user_text_is_not_in_the_api_response():
    dumped = case(unread=["가상 답변"]).model_dump()
    assert "said" not in dumped and "unread" not in dumped


DEAL = "가상 설비 계약 1억 2천만 원을 체결했습니다."


# 독립 검수에서 잘못 막히거나 잘못 통과한 문장입니다(#231).
@pytest.mark.parametrize(
    ("source", "text"),
    [
        (
            "처리 시간을 20분에서 10분으로 바꿔 하루 처리량을 늘렸습니다.",
            "처리 시간을 20분에서 10분으로 바꿔 하루 처리량을 늘렸습니다.",
        ),
        (DEAL, "1억 2,000만 원 규모의 설비 계약을 체결했습니다."),
        ("가상 소모품 구매비 5만 원 절약함", "소모품 구매비를 50,000원 아꼈습니다."),
        ("가상 데이터 1만 2천 건 정리", "데이터 12,000건을 정리했습니다."),
        ("가상 교육 2회 진행함", "교육을 두 차례 진행했습니다."),
        ("4/3 가상 점검", "4월 3일에 점검했습니다."),
        ("게시판 문의 시간을 줄였습니다.", "게시판에 올라온 문의 시간이 짧아졌습니다."),
        ("처리 시간 30분 → 12분으로 줄임", "처리 시간을 18분 단축했습니다."),
        ("가상 협의에서 합의안을 만들었습니다.", "합의를 이끌어 냈습니다."),
        (
            "담당자가 보낸 가상 문의 5건을 제가 해결했습니다.",
            "문의 5건을 해결했습니다.",
        ),
    ],
)
def test_reviewed_true_sentences_pass(source, text):
    validate(text, source)


@pytest.mark.parametrize(
    ("source", "text"),
    [
        (DEAL, "2억 1천만 원 규모의 설비 계약을 체결했습니다."),
        (DEAL, "1조 2천억 원 규모의 설비 계약을 체결했습니다."),
        ("가상 매출 5천만 원", "매출 5천 원을 올렸습니다."),
        ("가상 데이터 12만 건 정리", "데이터 12억 건을 정리했습니다."),
        ("상반기 가상 점검 14회", "하반기에 점검을 14회 했습니다."),
        ("가상 점검 14회", "매월 점검을 14회 했습니다."),
        ("가상 점검 14회", "사흘 만에 점검을 14회 했습니다."),
        ("처리 시간 30분 → 12분으로 줄임", "처리 시간을 30분 줄였습니다."),
        ("처리 시간 30분 → 12분으로 줄임", "처리 시간이 이전 12분, 이후 30분입니다."),
        ("가상 전표 12건, 안내문 5건", "안내문 12건, 전표 5건을 처리했습니다."),
        ("목표 100건, 실적 95건", "목표 95건 대비 100건을 처리했습니다."),
        ("가상 프로젝트에 참여함", "프로젝트 책임자로 일했습니다."),
        ("가상 행사 주도는 다른 부서에서 했습니다.", "행사를 주도했습니다."),
        (
            "동료가 가상 전표 40건을 검토했고 저는 안내문 5건을 썼습니다.",
            "전표 40건을 검토했습니다.",
        ),
    ],
)
def test_reviewed_false_sentences_are_rejected(source, text):
    with pytest.raises(FactError):
        validate(text, source)


@pytest.mark.parametrize(
    "text",
    ["피평가자는 전표 40건을 검토했습니다.", "전표 40건을 검토했습니다."],
)
def test_evaluator_number_is_not_the_evaluatees(text):
    source = (
        "제가 가상 전표 40건을 검토했고 피평가자가 안내문 5건을 작성했습니다."
    )
    validate("피평가자는 안내문 5건을 작성했습니다.", source, downward=True)
    with pytest.raises(FactError):
        validate(text, source, downward=True)


@pytest.mark.parametrize(
    ("answer", "action"),
    [
        ("잘못된 금액 5건을 수정했습니다.", "잘못된 금액 5건을 수정"),
        ("오류 5건을 고쳤습니다. 이 내용이 맞습니다.", "오류 5건"),
    ],
)
def test_ordinary_answer_never_rewrites_the_users_numbers(answer, action):
    before = Experience(said=["가상 전표 12건을 확인했습니다."], action="전표 12건을 확인")
    after = Experience(action=action)
    after.said = said_after(before, after, answer)
    validate("전표 12건을 확인했습니다.", user_text(after))
    with pytest.raises(FactError):
        validate("전표 5건을 확인했습니다.", user_text(after))


@pytest.mark.parametrize(
    ("said", "answer", "right", "wrong"),
    [
        ("4월에 가상 전표를 확인했습니다.", "4월이 아니라 5월입니다.",
         "5월에 전표를 확인했습니다.", "4월에 전표를 확인했습니다."),
        ("제가 가상 행사를 총괄했습니다.", "총괄이 아니라 지원했습니다.",
         "행사를 지원했습니다.", "행사를 총괄했습니다."),
        ("가상 매출 5천만 원을 올렸습니다.", "매출은 6천만 원으로 정정합니다.",
         "매출 6천만 원을 올렸습니다.", "매출 5천만 원을 올렸습니다."),
        ("가상 전표 12건에서 누락 3건을 찾았습니다.", "누락은 4건으로 정정합니다.",
         "전표 12건에서 누락 4건을 찾았습니다.", "누락 3건을 찾았습니다."),
    ],
)  # fmt: skip
def test_correction_changes_only_the_named_fact(said, answer, right, wrong):
    before, after = Experience(said=[said]), Experience()
    after.said = said_after(before, after, answer)
    validate(right, user_text(after))
    with pytest.raises(FactError):
        validate(wrong, user_text(after))


def test_renumbered_answer_replaces_the_old_number():
    before = case(action="전표 12건을 확인", result="누락 3건")
    after = case(action="전표 12건을 확인", result="누락 4건")
    after.said = said_after(before, after, "다시 세어 보니 누락은 4건이었습니다.")
    validate("전표 12건에서 누락 4건을 찾았습니다.", user_text(after))
    with pytest.raises(FactError):
        validate("누락 3건을 찾았습니다.", user_text(after))


@pytest.mark.parametrize("unit", ["", "만"])
def test_long_number_list_is_read_quickly(unit):
    rows = "\n".join(f"{n}{unit}" for n in range(1200, 1800))
    source = "가상 접수 건수를 정리했습니다.\n" + rows
    started = perf_counter()
    validate("접수 건수를 정리했습니다.", source)
    said_after(Experience(said=[source]), Experience(), source)
    # 고치기 전에는 여덟 줄에서도 끝나지 않았습니다.
    assert perf_counter() - started < 5


@pytest.mark.parametrize(
    ("said", "answer"),
    [
        ("확인 시간이 20분에서 10분으로 줄었습니다.", "확인 시간은 10분이 맞습니다."),
        ("가상 신청서 40건을 점검했습니다.", "신청서 5건은 동료가 처리한 것이 맞습니다."),
        ("가상 누락 3건을 발견했습니다.", "7월에 누락 5건을 더 찾은 것이 맞습니다."),
        ("가상 양식 12종을 정리했습니다.", "팀장님이 양식 3종으로 수정해 주셨습니다."),
        ("11월에 가상 전표를 확인했습니다.", "1월이 아니라 2월입니다."),
        ("팀장이 가상 행사를 총괄했습니다.", "총괄이 아니라 안내를 지원했습니다."),
    ],
)
def test_confirmation_or_new_fact_keeps_the_original_text(said, answer):
    after = Experience()
    after.said = said_after(Experience(said=[said]), after, answer)
    assert after.said[0] == said


COST = "가상 월 비용이 200만 원에서 150만 원으로 줄었습니다."


def test_saved_amount_is_the_difference():
    validate("비용을 50만 원 절감했습니다.", COST)
    with pytest.raises(FactError):
        validate("비용을 200만 원 절감했습니다.", COST)


def test_unmet_goal_is_not_written_as_achieved():
    with pytest.raises(FactError):
        validate("목표 50곳을 완료했습니다.", "가상 매장 점검 목표 50곳 중 40곳 완료")


@pytest.mark.parametrize(
    ("source", "text"),
    [
        (
            "총무팀이 가상 자료 15건을 보냈습니다. 제가 자료를 분류했습니다.",
            "총무팀이 보낸 자료 15건을 분류했습니다.",
        ),
        ("팀장님이 주신 가상 과제 3건을 끝냈습니다.", "과제 3건을 완료했습니다."),
    ],
)
def test_work_received_from_others_can_be_written(source, text):
    validate(text, source)


@pytest.mark.parametrize(
    "ending",
    [
        "줄어듦", "줄어듬", "줄어들고 있음", "줄고 만족도가 오름", "줄어서 한가해짐", "줄음", "줄임",
        "낮아짐", "짧아짐", "하락함", "절감함", "줄임으로 목표를 달성함",
    ],
)
def test_written_reduction_is_evidence(ending):
    validate("문의가 줄었습니다.", f"길을 묻는 문의가 {ending}")


@pytest.mark.parametrize(
    "ending",
    [
        "줄어들 것으로 예상함", "줄어들지 않음", "줄지 않음", "줄어야 함", "줄이려고 함",
        "줄어듦을 목표로 함", "줄어듦 여부를 확인함", "줄고 있는지 확인함", "감소 목표를 세움",
        "줄어듦이 예상됨", "줄어듦이 목표임", "줄어듦으로 예상됨", "줄어듦이 없었음",
        "줄고 있지 않음", "줄어들고 있지 않음", "줄고 있을 것으로 기대함", "줄어서는 안 됨",
    ],
)
def test_reduction_that_has_not_happened_is_not_evidence(ending):
    with pytest.raises(ValueError):
        validate("문의가 줄었습니다.", f"길을 묻는 문의가 {ending}")


def test_shortened_word_is_not_a_reduction():
    with pytest.raises(ValueError):
        validate("문의가 줄었습니다.", "문의에 쓴 줄임말을 정리함")


@pytest.mark.parametrize("below", ["목표 50명 중 35명이 신청함", "  계획 단계부터 참여함"])
@pytest.mark.parametrize("ending", ["줄임", "줄음", "줄어듦", "감소", "줄고"])
def test_reduction_at_the_end_of_a_line_is_evidence(ending, below):
    validate("문의가 줄었습니다.", f"길을 묻는 문의가 {ending}\n{below}")


@pytest.mark.parametrize(
    "fix", ["6월이 아니라 7월에 했습니다.", "주도한 게 아니라 지원했습니다."], ids=["period", "role"]
)
def test_period_or_role_written_twice_is_left_as_written(fix):
    said = ["제가 6월에 대조를 주도했습니다.", "제가 6월에 안내문 작성도 주도했습니다."]
    before = Experience(said=said)
    assert said_after(before, before, fix)[:2] == said


@pytest.mark.parametrize(("conflict", "month"), [(False, "6월"), (True, "7월")])
def test_fix_in_a_rejected_answer_is_not_applied_again(conflict, month):
    before = Experience(
        said=["제가 6월에 안내문을 만들었습니다."],
        unread=["6월이 아니라 7월입니다."],
        conflict=conflict,
    )
    said = said_after(before, before, "홍보가 늦었습니다.")
    assert said[0] == f"제가 {month}에 안내문을 만들었습니다."
